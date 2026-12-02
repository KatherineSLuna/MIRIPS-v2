from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app.api_clients import (
    ApiCredentials,
    ApiSearchError,
    EUROPE_PMC_PAGE_SIZE,
    EUROPE_PMC_TIMEOUT_SECONDS,
    _parse_elsevier_payload,
    _parse_pubmed_enrichment_xml,
    _parse_scopus_standard_payload,
    _parse_europe_pmc_payload,
    _parse_pubmed_xml,
    _parse_wos_payload,
    _search_europe_pmc,
    _search_scopus,
    default_queries,
    enrich_scopus_rows_from_pubmed,
    fetch_pubmed_records_by_pmids,
    scopus_pubmed_enrichment_pmids,
    search_and_save,
    test_embase_connection,
    test_scopus_connection,
    test_wos_connection,
)


class ApiClientTests(unittest.TestCase):
    def test_default_queries_are_empty_and_topic_neutral(self):
        queries=default_queries(date(2026,9,24))
        self.assertEqual({'PubMed','Europe PMC','Scopus','Embase','Web of Science'},set(queries))
        self.assertTrue(all(value=='' for value in queries.values()))

    def test_connection_checks_do_not_invent_a_topic_or_call_the_network_without_a_query(self):
        with patch('app.api_clients._request_bytes') as request:
            for connection in (test_scopus_connection,test_embase_connection,test_wos_connection):
                with self.assertRaisesRegex(ApiSearchError,'project query'):
                    connection(ApiCredentials())
            request.assert_not_called()

    def test_pubmed_xml_maps_to_common_schema(self) -> None:
        raw = b"""<?xml version='1.0' encoding='UTF-8'?>
        <PubmedArticleSet><PubmedArticle><MedlineCitation>
        <PMID>12345678</PMID><Article><ArticleTitle>Serum miRNA marker</ArticleTitle>
        <Abstract><AbstractText Label='BACKGROUND'>Gastric cancer study.</AbstractText></Abstract>
        <AuthorList><Author><LastName>Luna</LastName><ForeName>Katherine</ForeName></Author></AuthorList>
        <Journal><Title>Example Journal</Title><JournalIssue><PubDate><Year>2025</Year></PubDate></JournalIssue></Journal>
        <PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>
        </Article></MedlineCitation><PubmedData><ArticleIdList>
        <ArticleId IdType='doi'>10.1000/example</ArticleId>
        </ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>"""
        rows = _parse_pubmed_xml(raw)
        self.assertEqual(1, len(rows))
        self.assertEqual("12345678", rows[0]["PMID"])
        self.assertEqual("10.1000/example", rows[0]["DOI"])
        self.assertIn("BACKGROUND", rows[0]["Abstract"])

    def test_pubmed_enrichment_reuses_parser_and_preserves_date_semantics(self) -> None:
        raw = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation>
        <PMID>12345678</PMID><Article><ArticleTitle>Serum miRNA marker</ArticleTitle>
        <Abstract><AbstractText>Recovered abstract.</AbstractText></Abstract>
        <Journal><Title>Example Journal</Title><JournalIssue><PubDate>
        <Year>2025</Year><Month>Dec</Month></PubDate></JournalIssue></Journal>
        <ArticleDate DateType='Electronic'><Year>2025</Year><Month>11</Month><Day>20</Day></ArticleDate>
        </Article></MedlineCitation><PubmedData><History>
        <PubMedPubDate PubStatus='epublish'><Year>2025</Year><Month>11</Month><Day>20</Day></PubMedPubDate>
        <PubMedPubDate PubStatus='ppublish'><Year>2025</Year><Month>12</Month><Day>1</Day></PubMedPubDate>
        </History><ArticleIdList><ArticleId IdType='doi'>10.1000/example</ArticleId></ArticleIdList>
        </PubmedData></PubmedArticle></PubmedArticleSet>"""

        rows = _parse_pubmed_enrichment_xml(raw)

        self.assertEqual("Recovered abstract.", rows[0]["Abstract"])
        self.assertEqual("2025-11-20", rows[0]["PubMed Electronic Publication Date"])
        self.assertEqual("2025-12-1", rows[0]["PubMed Print Publication Date"])
        self.assertEqual("2025-Dec", rows[0]["PubMed Journal Publication Date"])

    @patch("app.api_clients._request_bytes")
    def test_pubmed_fetch_by_pmids_uses_one_existing_efetch_call(self, request_mock) -> None:
        request_mock.return_value = b"<PubmedArticleSet/>"

        rows, calls, endpoint = fetch_pubmed_records_by_pmids(
            ["12345678", "12345678", "87654321"]
        )

        self.assertEqual([], rows)
        self.assertEqual(1, calls)
        self.assertIn("efetch.fcgi", endpoint)
        self.assertEqual("12345678,87654321", request_mock.call_args.args[2]["id"])
        self.assertEqual("POST", request_mock.call_args.kwargs["method"])

    def test_europe_pmc_maps_to_common_schema(self) -> None:
        payload = {
            "hitCount": 1,
            "nextCursorMark": "next",
            "resultList": {
                "result": [
                    {
                        "id": "MED-1",
                        "pmid": "23456789",
                        "doi": "10.1000/epmc",
                        "title": "Circulating microRNA",
                        "abstractText": "Abstract",
                        "authorString": "A Author; B Author",
                        "firstPublicationDate": "2024-01-01",
                        "journalTitle": "Journal",
                    }
                ]
            },
        }
        rows, total, cursor = _parse_europe_pmc_payload(payload)
        self.assertEqual(1, total)
        self.assertEqual("next", cursor)
        self.assertEqual("23456789", rows[0]["PMID"])

    @patch("app.api_clients._request_json")
    def test_europe_pmc_downloads_core_results_in_small_progressive_blocks(
        self, request_mock
    ) -> None:
        def payload(start: int, count: int, cursor: str) -> dict[str, object]:
            return {
                "hitCount": 150,
                "nextCursorMark": cursor,
                "resultList": {
                    "result": [
                        {"id": f"MED-{index}", "title": f"Article {index}"}
                        for index in range(start, start + count)
                    ]
                },
            }

        request_mock.side_effect = [payload(1, 100, "next"), payload(101, 50, "done")]
        messages: list[str] = []

        rows, total, _endpoint = _search_europe_pmc(
            "gastric cancer AND microRNA",
            200,
            ApiCredentials(),
            messages.append,
        )

        self.assertEqual(150, total)
        self.assertEqual(150, len(rows))
        self.assertEqual(
            EUROPE_PMC_PAGE_SIZE,
            request_mock.call_args_list[0].args[2]["pageSize"],
        )
        self.assertEqual(50, request_mock.call_args_list[1].args[2]["pageSize"])
        self.assertEqual(
            EUROPE_PMC_TIMEOUT_SECONDS,
            request_mock.call_args_list[0].kwargs["timeout"],
        )
        self.assertIn("Europe PMC: 100 of 150 records downloaded…", messages)
        self.assertIn("Europe PMC: 150 of 150 records downloaded…", messages)

    def test_elsevier_payload_maps_scopus_or_embase(self) -> None:
        payload = {
            "search-results": {
                "opensearch:totalResults": "1",
                "entry": [
                    {
                        "dc:title": "Plasma miRNA cohort",
                        "dc:description": "Abstract",
                        "dc:creator": "Rivera A",
                        "prism:coverDate": "2023-04-02",
                        "prism:publicationName": "Clinical Journal",
                        "prism:doi": "10.1000/scopus",
                        "pubmed-id": "34567890",
                        "dc:identifier": "SCOPUS_ID:1",
                    }
                ],
            }
        }
        rows, total = _parse_elsevier_payload(payload)
        self.assertEqual(1, total)
        self.assertEqual("SCOPUS_ID:1", rows[0]["Source Record ID"])
        self.assertEqual("2023", rows[0]["Year"])

    def test_scopus_standard_maps_available_metadata_and_missing_abstract(self) -> None:
        payload = {
            "search-results": {
                "opensearch:totalResults": "6193",
                "entry": [
                    {
                        "dc:title": "Plasma microRNA study",
                        "dc:creator": "Rivera A",
                        "prism:publicationName": "Clinical Journal",
                        "prism:coverDate": "2024-05-03",
                        "prism:doi": "10.1000/standard",
                        "eid": "2-s2.0-123456789",
                        "pubmed-id": "34567890",
                        "subtypeDescription": "Article",
                        "openaccessFlag": True,
                        "citedby-count": "12",
                        "affiliation": [
                            {
                                "affilname": "University Hospital",
                                "affiliation-city": "Guadalajara",
                                "affiliation-country": "Mexico",
                            }
                        ],
                        "link": [
                            {"@ref": "scopus", "@href": "https://example.test/scopus"},
                            {"@ref": "self", "@href": "https://example.test/api"},
                        ],
                    }
                ],
            }
        }

        rows, total = _parse_scopus_standard_payload(payload)

        self.assertEqual(6193, total)
        self.assertEqual(1, len(rows))
        row = rows[0]
        self.assertEqual("Plasma microRNA study", row["Title"])
        self.assertEqual("Rivera A", row["Authors"])
        self.assertEqual("Clinical Journal", row["Journal"])
        self.assertEqual("2024-05-03", row["Publication Date"])
        self.assertEqual("2024", row["Year"])
        self.assertEqual("10.1000/standard", row["DOI"])
        self.assertEqual("2-s2.0-123456789", row["Scopus EID"])
        self.assertEqual("2-s2.0-123456789", row["Source Record ID"])
        self.assertEqual("34567890", row["PMID"])
        self.assertEqual("Article", row["Publication Types"])
        self.assertEqual("True", row["Open Access"])
        self.assertEqual("12", row["Cited By Count"])
        self.assertEqual("University Hospital, Guadalajara, Mexico", row["Affiliation"])
        self.assertIn("scopus=https://example.test/scopus", row["Links"])
        self.assertEqual("", row["Abstract"])
        self.assertEqual("PENDING_BY_PMID", row["PubMed Enrichment"])
        self.assertEqual(["34567890"], scopus_pubmed_enrichment_pmids(rows))

    @patch("app.api_clients._request_json")
    def test_scopus_search_requests_standard_view(self, request_mock) -> None:
        request_mock.return_value = {
            "search-results": {"opensearch:totalResults": "1", "entry": []}
        }

        rows, total, endpoint = _search_scopus(
            'TITLE-ABS-KEY("gastric cancer" AND microRNA)',
            3,
            ApiCredentials(elsevier_api_key="test-key"),
            lambda _message: None,
        )

        self.assertEqual([], rows)
        self.assertEqual(1, total)
        self.assertEqual("https://api.elsevier.com/content/search/scopus", endpoint)
        self.assertEqual("STANDARD", request_mock.call_args.args[2]["view"])
        self.assertNotIn("test-key", str(request_mock.call_args.args[2]))

    def test_scopus_export_preserves_standard_metadata_without_importing(self) -> None:
        payload = {
            "search-results": {
                "opensearch:totalResults": "1",
                "entry": [
                    {
                        "dc:title": "Scopus export sample",
                        "dc:creator": "Rivera A",
                        "prism:coverDate": "2024-05-03",
                        "eid": "2-s2.0-123456789",
                        "pubmed-id": "34567890",
                        "citedby-count": "12",
                    }
                ],
            }
        }
        rows, _total = _parse_scopus_standard_payload(payload)

        def fake_search(query, limit, credentials, progress):
            return rows, 1, "https://api.elsevier.com/content/search/scopus"

        with tempfile.TemporaryDirectory() as temporary, patch.dict(
            "app.api_clients.SEARCHERS", {"Scopus": fake_search}
        ):
            result = search_and_save(
                "Scopus", "TITLE-ABS-KEY(microRNA)", Path(temporary), max_results=1
            )
            header = result.path.read_text(encoding="utf-8-sig").splitlines()[0]
            self.assertIn("Scopus EID", header)
            self.assertIn("Cited By Count", header)
            self.assertIn("PubMed Enrichment", header)
            self.assertEqual(1, result.downloaded)

    def test_scopus_pubmed_enrichment_is_exact_non_destructive_and_rejects_doi_conflict(self) -> None:
        scopus = [
            {
                "Title": "Scopus title one", "Abstract": "", "Authors": "Scopus Author",
                "Year": "2026", "Journal": "Scopus Journal", "DOI": "10.1000/one",
                "PMID": "11111111", "Publication Types": "Article", "URL": "",
                "Source Record ID": "EID-1", "Publication Date": "2026-12-10",
                "PubMed Enrichment": "PENDING_BY_PMID",
            },
            {
                "Title": "Scopus title two", "Abstract": "Scopus abstract", "Authors": "",
                "Year": "2026", "Journal": "", "DOI": "", "PMID": "22222222",
                "Publication Types": "", "URL": "", "Source Record ID": "EID-2",
                "Publication Date": "2026-12-01", "PubMed Enrichment": "",
            },
            {
                "Title": "Scopus title three", "Abstract": "", "Authors": "",
                "Year": "2026", "Journal": "", "DOI": "10.1000/scopus",
                "PMID": "33333333", "Publication Types": "", "URL": "",
                "Source Record ID": "EID-3", "Publication Date": "2026-12-01",
                "PubMed Enrichment": "PENDING_BY_PMID",
            },
        ]
        pubmed = [
            {
                "Title": "PubMed title one", "Abstract": "Recovered one", "Authors": "PubMed Author",
                "Year": "2025", "Journal": "PubMed Journal", "DOI": "10.1000/one",
                "PMID": "11111111", "Publication Types": "Journal Article", "URL": "P1",
                "PubMed Electronic Publication Date": "2025-11-20",
                "PubMed Print Publication Date": "2025-12-1",
                "PubMed Journal Publication Date": "2025-Dec",
            },
            {
                "Title": "Scopus title two", "Abstract": "PubMed replacement forbidden",
                "Authors": "PubMed Author", "Year": "2025", "Journal": "PubMed Journal",
                "DOI": "10.1000/two", "PMID": "22222222", "Publication Types": "Article",
                "URL": "P2", "PubMed Electronic Publication Date": "2025-10-01",
                "PubMed Print Publication Date": "", "PubMed Journal Publication Date": "2025",
            },
            {
                "Title": "Scopus title three", "Abstract": "Must not be merged", "Authors": "",
                "Year": "2025", "Journal": "", "DOI": "10.1000/pubmed",
                "PMID": "33333333", "Publication Types": "", "URL": "",
                "PubMed Electronic Publication Date": "", "PubMed Print Publication Date": "",
                "PubMed Journal Publication Date": "2025",
            },
        ]

        enriched, report = enrich_scopus_rows_from_pubmed(scopus, pubmed)

        self.assertEqual("Recovered one", enriched[0]["Abstract"])
        self.assertEqual("Scopus title one", enriched[0]["Title"])
        self.assertEqual("ENRICHED_BY_PMID", enriched[0]["PubMed Enrichment"])
        self.assertEqual("Scopus abstract", enriched[1]["Abstract"])
        self.assertEqual("MATCHED_PRESERVED_SCOPUS_ABSTRACT", enriched[1]["PubMed Enrichment"])
        self.assertEqual("", enriched[2]["Abstract"])
        self.assertEqual("IDENTIFIER_CONFLICT", enriched[2]["PubMed Enrichment"])
        self.assertEqual(3, report["pmid_matches"])
        self.assertEqual(1, report["doi_matches"])
        self.assertEqual(1, report["doi_conflicts"])
        self.assertEqual(1, report["abstracts_recovered"])
        self.assertEqual(1, report["abstracts_still_empty"])

    def test_wos_payload_maps_full_record(self) -> None:
        payload = {
            "QueryResult": {"RecordsFound": 1},
            "Data": {
                "Records": {
                    "records": {
                        "REC": [
                            {
                                "UID": "WOS:0001",
                                "static_data": {
                                    "summary": {
                                        "titles": {
                                            "title": [
                                                {"type": "item", "content": "Exosomal miRNA"},
                                                {"type": "source", "content": "Biomarker Journal"},
                                            ]
                                        },
                                        "names": {"name": [{"display_name": "Smith J"}]},
                                        "pub_info": {"pubyear": "2022"},
                                        "doctypes": {"doctype": "Article"},
                                    },
                                    "fullrecord_metadata": {
                                        "abstracts": {
                                            "abstract": {"abstract_text": {"p": "Full abstract"}}
                                        }
                                    },
                                },
                                "dynamic_data": {
                                    "cluster_related": {
                                        "identifiers": {
                                            "identifier": [
                                                {"type": "doi", "value": "10.1000/wos"},
                                                {"type": "pmid", "value": "45678901"},
                                            ]
                                        }
                                    }
                                },
                            }
                        ]
                    }
                }
            },
        }
        rows, total = _parse_wos_payload(payload)
        self.assertEqual(1, total)
        self.assertEqual("Exosomal miRNA", rows[0]["Title"])
        self.assertEqual("Full abstract", rows[0]["Abstract"])
        self.assertEqual("WOS:0001", rows[0]["Source Record ID"])

    @patch("app.api_clients._search_embase")
    def test_embase_connection_uses_real_search_path(self, search_mock) -> None:
        search_mock.return_value = ([{"Title": "Result"}], 27, "https://example.test/embase")
        credentials = ApiCredentials(elsevier_api_key="key")

        total, has_sample = test_embase_connection(credentials, "gastric cancer")

        self.assertEqual(27, total)
        self.assertTrue(has_sample)
        self.assertEqual("gastric cancer", search_mock.call_args.args[0])
        self.assertEqual(1, search_mock.call_args.args[1])

    @patch("app.api_clients._search_wos")
    def test_wos_connection_uses_expanded_search_path(self, search_mock) -> None:
        search_mock.return_value = ([{"Title": "Result"}], 31, "https://example.test/wos")
        credentials = ApiCredentials(wos_api_key="key")

        total, has_sample = test_wos_connection(credentials, "TS=(microRNA)")

        self.assertEqual(31, total)
        self.assertTrue(has_sample)
        self.assertEqual("TS=(microRNA)", search_mock.call_args.args[0])
        self.assertEqual(1, search_mock.call_args.args[1])

    def test_saved_api_export_contains_query_but_not_credentials(self) -> None:
        fake_rows = [
            {
                "Title": "Synthetic result",
                "Abstract": "Synthetic abstract",
                "Authors": "A Author",
                "Year": "2026",
                "Journal": "Journal",
                "DOI": "10.1000/synthetic",
                "PMID": "",
                "Publication Types": "Article",
                "URL": "",
                "Source Record ID": "S-1",
            }
        ]

        def fake_search(query, limit, credentials, progress):
            progress("done")
            return fake_rows, 1, "https://official.example/api"

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary)
            with patch.dict("app.api_clients.SEARCHERS", {"PubMed": fake_search}):
                result = search_and_save(
                    "PubMed",
                    "gastric cancer AND microRNA",
                    destination,
                    credentials=ApiCredentials(ncbi_api_key="SECRET-KEY"),
                )
            self.assertTrue(result.path.is_file())
            strategy = result.strategy_path.read_text(encoding="utf-8")
            self.assertIn("gastric cancer AND microRNA", strategy)
            self.assertNotIn("SECRET-KEY", strategy)


if __name__ == "__main__":
    unittest.main()
