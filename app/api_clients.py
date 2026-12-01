"""Official bibliographic API connectors used by the MIRIPS review app.

Only bibliographic metadata is downloaded. API credentials are supplied by
the interface and never written to exports or audit files.
"""

from __future__ import annotations

import csv
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from defusedxml import ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterable


ProgressCallback = Callable[[str], None]
EUROPE_PMC_PAGE_SIZE = 100
EUROPE_PMC_TIMEOUT_SECONDS = 30
SUPPORTED_PROVIDERS = (
    "PubMed",
    "Europe PMC",
    "Scopus",
    "Embase",
    "Web of Science",
)

CSV_FIELDS = (
    "Title",
    "Abstract",
    "Authors",
    "Year",
    "Journal",
    "DOI",
    "PMID",
    "Publication Types",
    "URL",
    "Source Record ID",
)

SCOPUS_STANDARD_FIELDS = (
    "Publication Date",
    "Scopus EID",
    "Open Access",
    "Cited By Count",
    "Affiliation",
    "Links",
    "PubMed Enrichment",
)


class ApiSearchError(RuntimeError):
    """An actionable API-search failure safe to display to the reviewer."""


@dataclass(frozen=True)
class ApiCredentials:
    ncbi_email: str = ""
    ncbi_api_key: str = ""
    elsevier_api_key: str = ""
    elsevier_inst_token: str = ""
    wos_api_key: str = ""


@dataclass(frozen=True)
class ApiSearchResult:
    provider: str
    path: Path
    strategy_path: Path
    query: str
    total_available: int
    downloaded: int
    searched_at: str
    endpoint: str
    notes: str = ""


def default_queries(as_of: date | None = None) -> dict[str, str]:
    """Return provider-specific versions of the approved MIRIPS concept."""

    today = as_of or date.today()
    pubmed_end = today.strftime("%Y/%m/%d")
    year_end = today.year
    cancer_plain = (
        '"gastric cancer" OR "gastric carcinoma" OR "stomach cancer" OR '
        '"gastric neoplasm" OR "gastric neoplasms"'
    )
    mirna_plain = 'microRNA OR microRNAs OR miRNA OR miRNAs OR "miR-"'
    diagnostic_plain = (
        'diagnos* OR biomarker* OR "liquid biopsy" OR plasma OR serum OR blood OR '
        'circulating OR exosom* OR "extracellular vesicle" OR "extracellular vesicles"'
    )
    pubmed = (
        '(("Stomach Neoplasms"[Mesh] OR "gastric cancer"[Title/Abstract] OR '
        '"gastric carcinoma"[Title/Abstract] OR "stomach cancer"[Title/Abstract] OR '
        '"gastric neoplasm"[Title/Abstract] OR "gastric neoplasms"[Title/Abstract]) '
        'AND ("MicroRNAs"[Mesh] OR microRNA[Title/Abstract] OR microRNAs[Title/Abstract] '
        'OR miRNA[Title/Abstract] OR miRNAs[Title/Abstract] OR "miR-"[Title/Abstract]) '
        'AND (diagnos*[Title/Abstract] OR biomarker*[Title/Abstract] OR '
        '"liquid biopsy"[Title/Abstract] OR plasma[Title/Abstract] OR serum[Title/Abstract] '
        'OR blood[Title/Abstract] OR circulating[Title/Abstract] OR exosom*[Title/Abstract] '
        'OR "extracellular vesicle"[Title/Abstract] OR '
        '"extracellular vesicles"[Title/Abstract])) '
        'NOT (animals[MeSH Terms] NOT humans[MeSH Terms]) '
        f'AND ("2000/01/01"[Date - Publication] : "{pubmed_end}"[Date - Publication])'
    )
    europe_pmc = (
        f"(TITLE_ABS:({cancer_plain}) AND TITLE_ABS:({mirna_plain}) "
        f"AND TITLE_ABS:({diagnostic_plain})) "
        f"AND FIRST_PDATE:[2000-01-01 TO {today.isoformat()}]"
    )
    scopus = (
        f"TITLE-ABS-KEY(({cancer_plain}) AND ({mirna_plain}) AND ({diagnostic_plain})) "
        "AND PUBYEAR > 1999"
    )
    embase = (
        "('gastric cancer':ti,ab,kw OR 'gastric carcinoma':ti,ab,kw OR "
        "'stomach cancer':ti,ab,kw OR 'gastric neoplasm':ti,ab,kw) AND "
        "(microrna:ti,ab,kw OR micrornas:ti,ab,kw OR mirna:ti,ab,kw OR "
        "mirnas:ti,ab,kw) AND (diagnos*:ti,ab,kw OR biomarker*:ti,ab,kw OR "
        "'liquid biopsy':ti,ab,kw OR plasma:ti,ab,kw OR serum:ti,ab,kw OR "
        "blood:ti,ab,kw OR circulating:ti,ab,kw OR exosom*:ti,ab,kw OR "
        "'extracellular vesicle':ti,ab,kw) "
        f"AND [2000-{year_end}]/py"
    )
    wos = (
        f"TS=(({cancer_plain}) AND ({mirna_plain}) AND ({diagnostic_plain})) "
        f"AND PY=(2000-{year_end})"
    )
    return {
        "PubMed": pubmed,
        "Europe PMC": europe_pmc,
        "Scopus": scopus,
        "Embase": embase,
        "Web of Science": wos,
    }


def _clean(value: object) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split())


def _as_list(value: object) -> list[object]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _first(*values: object) -> str:
    for value in values:
        if isinstance(value, dict):
            for key in ("content", "value", "display_name", "full_name", "name"):
                candidate = _clean(value.get(key))
                if candidate:
                    return candidate
        elif isinstance(value, list):
            candidate = _first(*value)
            if candidate:
                return candidate
        else:
            candidate = _clean(value)
            if candidate:
                return candidate
    return ""


def _joined(values: Iterable[object]) -> str:
    cleaned = [_first(value) for value in values]
    return "; ".join(dict.fromkeys(value for value in cleaned if value))


def _year(value: object) -> str:
    match = re.search(r"\b(19|20)\d{2}\b", _clean(value))
    return match.group(0) if match else ""


def _normal_row(
    *,
    title: object = "",
    abstract: object = "",
    authors: object = "",
    year: object = "",
    journal: object = "",
    doi: object = "",
    pmid: object = "",
    publication_types: object = "",
    url: object = "",
    source_record_id: object = "",
) -> dict[str, str]:
    return {
        "Title": _clean(title),
        "Abstract": _clean(abstract),
        "Authors": _clean(authors),
        "Year": _year(year),
        "Journal": _clean(journal),
        "DOI": _clean(doi).removeprefix("https://doi.org/").removeprefix("doi:"),
        "PMID": re.sub(r"\D", "", _clean(pmid)),
        "Publication Types": _clean(publication_types),
        "URL": _clean(url),
        "Source Record ID": _clean(source_record_id),
    }


def _request_bytes(
    provider: str,
    endpoint: str,
    params: dict[str, object],
    *,
    headers: dict[str, str] | None = None,
    method: str = "GET",
    timeout: int = 30,
) -> bytes:
    encoded = urllib.parse.urlencode(params, doseq=True).encode("utf-8")
    request_headers = {"Accept": "application/json", **(headers or {})}
    if method.upper() == "POST":
        request = urllib.request.Request(endpoint, data=encoded, headers=request_headers, method="POST")
    else:
        request = urllib.request.Request(
            endpoint + "?" + encoded.decode("utf-8"), headers=request_headers, method="GET"
        )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            chunks, size, started = [], 0, time.monotonic()
            while True:
                if time.monotonic() - started > 60:
                    raise ApiSearchError(f"{provider}: response timed out.")
                chunk = response.read(65536)
                if not chunk:
                    return b"".join(chunks)
                size += len(chunk)
                if size > 30 * 1024 * 1024:
                    raise ApiSearchError(f"{provider}: response exceeds size limit.")
                chunks.append(chunk)
    except urllib.error.HTTPError as error:
        if error.code in {401, 403}:
            raise ApiSearchError(
                f"{provider} denied access; check key and entitlements."
            ) from error
        if error.code == 429:
            raise ApiSearchError(
                f"{provider} reached its rate limit; retry later."
            ) from error
        raise ApiSearchError(
            f"{provider} did not finish (HTTP {error.code}). Retry later."
        ) from error
    except urllib.error.URLError as error:
        raise ApiSearchError(
            f"Could not connect to {provider}. Check your connection and retry."
        ) from error
    except TimeoutError as error:
        raise ApiSearchError(
            f"{provider} exceeded {timeout} segundos en responder. "
            'Search stopped.'
        ) from error


def _request_json(
    provider: str,
    endpoint: str,
    params: dict[str, object],
    *,
    headers: dict[str, str] | None = None,
    method: str = "GET",
    timeout: int = 30,
) -> dict[str, object]:
    raw = _request_bytes(
        provider,
        endpoint,
        params,
        headers=headers,
        method=method,
        timeout=timeout,
    )
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ApiSearchError(f"{provider} returned an unreadable response.") from error
    if not isinstance(payload, dict):
        raise ApiSearchError(f"{provider} returned an unexpected response.")
    return payload


def _xml_text(element: ET.Element | None) -> str:
    return _clean(" ".join(element.itertext())) if element is not None else ""


def _parse_pubmed_xml(raw: bytes) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as error:
        raise ApiSearchError('PubMed returned invalid XML.') from error
    rows: list[dict[str, str]] = []
    for item in root.findall(".//PubmedArticle"):
        citation = item.find("MedlineCitation")
        article = citation.find("Article") if citation is not None else None
        pmid = _xml_text(citation.find("PMID") if citation is not None else None)
        title = _xml_text(article.find("ArticleTitle") if article is not None else None)
        abstract_parts: list[str] = []
        if article is not None:
            for part in article.findall("Abstract/AbstractText"):
                text = _xml_text(part)
                label = _clean(part.attrib.get("Label", ""))
                if text:
                    abstract_parts.append(f"{label}: {text}" if label else text)
        authors: list[str] = []
        if article is not None:
            for author in article.findall("AuthorList/Author"):
                collective = _xml_text(author.find("CollectiveName"))
                if collective:
                    authors.append(collective)
                    continue
                last = _xml_text(author.find("LastName"))
                fore = _xml_text(author.find("ForeName")) or _xml_text(author.find("Initials"))
                name = " ".join(part for part in (last, fore) if part)
                if name:
                    authors.append(name)
        journal = _xml_text(article.find("Journal/Title") if article is not None else None)
        pub_date = article.find("Journal/JournalIssue/PubDate") if article is not None else None
        year = ""
        if pub_date is not None:
            year = _xml_text(pub_date.find("Year")) or _xml_text(pub_date.find("MedlineDate"))
        doi = ""
        for identifier in item.findall("PubmedData/ArticleIdList/ArticleId"):
            if identifier.attrib.get("IdType", "").casefold() == "doi":
                doi = _xml_text(identifier)
                break
        if not doi and article is not None:
            for identifier in article.findall("ELocationID"):
                if identifier.attrib.get("EIdType", "").casefold() == "doi":
                    doi = _xml_text(identifier)
                    break
        types = _joined(
            _xml_text(value)
            for value in (article.findall("PublicationTypeList/PublicationType") if article is not None else [])
        )
        rows.append(
            _normal_row(
                title=title,
                abstract=" ".join(abstract_parts),
                authors="; ".join(authors),
                year=year,
                journal=journal,
                doi=doi,
                pmid=pmid,
                publication_types=types,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
                source_record_id=pmid,
            )
        )
    return rows


def _pubmed_date(element: ET.Element | None) -> str:
    if element is None:
        return ""
    medline = _xml_text(element.find("MedlineDate"))
    if medline:
        return medline
    parts = [
        _xml_text(element.find(name))
        for name in ("Year", "Month", "Day")
    ]
    return "-".join(part for part in parts if part)


def _parse_pubmed_enrichment_xml(raw: bytes) -> list[dict[str, str]]:
    """Reuse the PubMed parser and retain date semantics needed for comparison."""

    rows = _parse_pubmed_xml(raw)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as error:
        raise ApiSearchError('PubMed returned invalid XML.') from error
    dates: dict[str, dict[str, str]] = {}
    for item in root.findall(".//PubmedArticle"):
        citation = item.find("MedlineCitation")
        article = citation.find("Article") if citation is not None else None
        pmid = _xml_text(citation.find("PMID") if citation is not None else None)
        if not pmid:
            continue
        electronic = ""
        if article is not None:
            for value in article.findall("ArticleDate"):
                if value.attrib.get("DateType", "").casefold() == "electronic":
                    electronic = _pubmed_date(value)
                    break
        history_dates: dict[str, str] = {}
        for value in item.findall("PubmedData/History/PubMedPubDate"):
            status = value.attrib.get("PubStatus", "").casefold()
            if status:
                history_dates[status] = _pubmed_date(value)
        journal_date = _pubmed_date(
            article.find("Journal/JournalIssue/PubDate") if article is not None else None
        )
        dates[pmid] = {
            "PubMed Electronic Publication Date": electronic or history_dates.get("epublish", ""),
            "PubMed Print Publication Date": history_dates.get("ppublish", ""),
            "PubMed Journal Publication Date": journal_date,
        }
    for row in rows:
        row.update(dates.get(row["PMID"], {}))
    return rows


def fetch_pubmed_records_by_pmids(
    pmids: Iterable[str],
    credentials: ApiCredentials | None = None,
) -> tuple[list[dict[str, str]], int, str]:
    """Fetch explicit PubMed identities without running a second literature search."""

    normalized = list(
        dict.fromkeys(
            value
            for pmid in pmids
            if (value := re.sub(r"\D", "", _clean(pmid)))
        )
    )
    if not normalized:
        return [], 0, "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    active = credentials or ApiCredentials()
    endpoint = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    common: dict[str, object] = {"db": "pubmed", "tool": "MIRIPS_Evidence_Review"}
    if active.ncbi_email.strip():
        common["email"] = active.ncbi_email.strip()
    if active.ncbi_api_key.strip():
        common["api_key"] = active.ncbi_api_key.strip()
    rows: list[dict[str, str]] = []
    calls = 0
    for start in range(0, len(normalized), 200):
        raw = _request_bytes(
            "PubMed",
            endpoint,
            {
                **common,
                "id": ",".join(normalized[start:start + 200]),
                "rettype": "abstract",
                "retmode": "xml",
            },
            method="POST",
            headers={"Accept": "application/xml", "User-Agent": "MIRIPS-Evidence-Review/1.0"},
        )
        calls += 1
        rows.extend(_parse_pubmed_enrichment_xml(raw))
    return rows, calls, endpoint


def _search_pubmed(
    query: str,
    limit: int,
    credentials: ApiCredentials,
    progress: ProgressCallback,
) -> tuple[list[dict[str, str]], int, str]:
    endpoint = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    common: dict[str, object] = {"db": "pubmed", "tool": "MIRIPS_Evidence_Review"}
    if credentials.ncbi_email.strip():
        common["email"] = credentials.ncbi_email.strip()
    if credentials.ncbi_api_key.strip():
        common["api_key"] = credentials.ncbi_api_key.strip()
    search = _request_json(
        "PubMed",
        endpoint,
        {**common, "term": query, "retmode": "json", "retmax": 0, "usehistory": "y"},
        method="POST",
        headers={"User-Agent": "MIRIPS-Evidence-Review/1.0"},
    )
    result = search.get("esearchresult", {})
    if not isinstance(result, dict):
        raise ApiSearchError('PubMed returned no expected result block.')
    total = int(result.get("count", 0) or 0)
    target = min(total, limit)
    if target > 9999:
        raise ApiSearchError('PubMed limit: 9,999. Split dates or import a complete export.')
    if not target:
        return [], total, endpoint
    webenv = _clean(result.get("webenv"))
    query_key = _clean(result.get("querykey"))
    if not webenv or not query_key:
        raise ApiSearchError('PubMed returned no retrieval identifier.')
    rows: list[dict[str, str]] = []
    fetch_endpoint = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    for start in range(0, target, 200):
        size = min(200, target - start)
        progress(f"PubMed: downloading {start + 1}–{start + size} of {target}…")
        raw = _request_bytes(
            "PubMed",
            fetch_endpoint,
            {
                **common,
                "query_key": query_key,
                "WebEnv": webenv,
                "retstart": start,
                "retmax": size,
                "rettype": "xml",
                "retmode": "xml",
            },
            method="POST",
            headers={"Accept": "application/xml", "User-Agent": "MIRIPS-Evidence-Review/1.0"},
        )
        rows.extend(_parse_pubmed_xml(raw))
        time.sleep(0.11 if credentials.ncbi_api_key.strip() else 0.34)
    return rows[:target], total, fetch_endpoint


def _parse_europe_pmc_payload(payload: dict[str, object]) -> tuple[list[dict[str, str]], int, str]:
    total = int(payload.get("hitCount", payload.get("totalHits", 0)) or 0)
    result_list = payload.get("resultList", {})
    raw_results = result_list.get("result", []) if isinstance(result_list, dict) else []
    rows: list[dict[str, str]] = []
    for item in _as_list(raw_results):
        if not isinstance(item, dict):
            continue
        full_urls = item.get("fullTextUrlList", {})
        links = full_urls.get("fullTextUrl", []) if isinstance(full_urls, dict) else []
        first_url = ""
        for link in _as_list(links):
            if isinstance(link, dict) and _clean(link.get("url")):
                first_url = _clean(link.get("url"))
                break
        pmid = _clean(item.get("pmid") or (item.get("id") if item.get("source") == "MED" else ""))
        record_id = _first(item.get("id"), pmid, item.get("doi"))
        rows.append(
            _normal_row(
                title=item.get("title"),
                abstract=item.get("abstractText"),
                authors=item.get("authorString"),
                year=_first(item.get("firstPublicationDate"), item.get("pubYear")),
                journal=item.get("journalTitle") or item.get("journalInfo", {}).get("journal", {}).get("title", ""),
                doi=item.get("doi"),
                pmid=pmid,
                publication_types=_joined(_as_list(item.get("pubTypeList", {}).get("pubType", [])))
                if isinstance(item.get("pubTypeList"), dict)
                else item.get("pubType"),
                url=first_url or (f"https://europepmc.org/article/MED/{pmid}" if pmid else ""),
                source_record_id=record_id,
            )
        )
    return rows, total, _clean(payload.get("nextCursorMark"))


def _search_europe_pmc(
    query: str,
    limit: int,
    _credentials: ApiCredentials,
    progress: ProgressCallback,
) -> tuple[list[dict[str, str]], int, str]:
    endpoint = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    cursor = "*"
    rows: list[dict[str, str]] = []
    total = 0
    while len(rows) < limit:
        if total:
            target = min(total, limit)
            remaining = target - len(rows)
            if remaining <= 0:
                break
            page_size = min(EUROPE_PMC_PAGE_SIZE, remaining)
            progress(
                f"Europe PMC: downloading {len(rows) + 1}–{len(rows) + page_size} "
                f"de {target}…"
            )
        else:
            page_size = min(EUROPE_PMC_PAGE_SIZE, limit - len(rows))
            progress('Europe PMC: checking record count…')
        payload = _request_json(
            "Europe PMC",
            endpoint,
            {
                "query": query,
                "format": "json",
                "resultType": "core",
                # A core record contains the abstract and every metadata field.
                # Blocks of 1,000 can take minutes or time out before the first
                # progress update; 100 keeps the interface responsive.
                "pageSize": page_size,
                "cursorMark": cursor,
            },
            timeout=EUROPE_PMC_TIMEOUT_SECONDS,
        )
        page, total, next_cursor = _parse_europe_pmc_payload(payload)
        rows.extend(page)
        progress(f"Europe PMC: {len(rows)} of {min(total, limit)} records downloaded…")
        if not page or not next_cursor or next_cursor == cursor or len(rows) >= total:
            break
        cursor = next_cursor
    return rows[:limit], total, endpoint


def _entry_link(item: dict[str, object]) -> str:
    for link in _as_list(item.get("link")):
        if isinstance(link, dict) and _clean(link.get("@href")):
            if _clean(link.get("@ref")).casefold() in {"scopus", "self", "full-text"}:
                return _clean(link.get("@href"))
    return ""


def _scopus_affiliations(item: dict[str, object]) -> str:
    values: list[str] = []
    for affiliation in _as_list(item.get("affiliation")):
        if not isinstance(affiliation, dict):
            continue
        parts = [
            _clean(affiliation.get("affilname")),
            _clean(affiliation.get("affiliation-city")),
            _clean(affiliation.get("affiliation-country")),
        ]
        value = ", ".join(part for part in parts if part)
        if value:
            values.append(value)
    return "; ".join(dict.fromkeys(values))


def _scopus_links(item: dict[str, object]) -> str:
    values: list[str] = []
    for link in _as_list(item.get("link")):
        if not isinstance(link, dict):
            continue
        href = _clean(link.get("@href"))
        if not href:
            continue
        reference = _clean(link.get("@ref"))
        values.append(f"{reference}={href}" if reference else href)
    return " | ".join(dict.fromkeys(values))


def _parse_scopus_standard_payload(
    payload: dict[str, object],
) -> tuple[list[dict[str, str]], int]:
    """Map the fields supplied by Scopus Search's STANDARD view explicitly."""

    container = payload.get("search-results", {})
    if not isinstance(container, dict):
        return [], 0
    total = int(container.get("opensearch:totalResults", 0) or 0)
    rows: list[dict[str, str]] = []
    for item in _as_list(container.get("entry")):
        if not isinstance(item, dict):
            continue
        pmid = _first(item.get("pubmed-id"))
        abstract = _first(item.get("dc:description"))
        eid = _first(item.get("eid"), item.get("dc:identifier"))
        publication_date = _first(item.get("prism:coverDate"))
        row = _normal_row(
            title=_first(item.get("dc:title")),
            abstract=abstract,
            # STANDARD exposes the principal creator rather than a complete author list.
            authors=_first(item.get("dc:creator")),
            year=publication_date,
            journal=_first(item.get("prism:publicationName")),
            doi=_first(item.get("prism:doi")),
            pmid=pmid,
            publication_types=_first(
                item.get("subtypeDescription"), item.get("prism:aggregationType")
            ),
            url=_entry_link(item),
            source_record_id=eid,
        )
        row.update(
            {
                "Publication Date": publication_date,
                "Scopus EID": eid,
                "Open Access": _first(item.get("openaccessFlag"), item.get("openaccess")),
                "Cited By Count": _first(item.get("citedby-count")),
                "Affiliation": _scopus_affiliations(item),
                "Links": _scopus_links(item),
                "PubMed Enrichment": (
                    "PENDING_BY_PMID" if row["PMID"] and not row["Abstract"] else ""
                ),
            }
        )
        rows.append(row)
    return rows, total


def scopus_pubmed_enrichment_pmids(rows: Iterable[dict[str, str]]) -> list[str]:
    """Return stable unique PMIDs eligible for later PubMed metadata enrichment."""

    return list(
        dict.fromkeys(
            row["PMID"]
            for row in rows
            if row.get("PubMed Enrichment") == "PENDING_BY_PMID" and row.get("PMID")
        )
    )


def _comparison_text(value: object) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", _clean(value).casefold()).split())


def _comparison_doi(value: object) -> str:
    return (
        _clean(value).casefold()
        .removeprefix("https://doi.org/")
        .removeprefix("doi:")
        .rstrip(".,;:)]}")
    )


def enrich_scopus_rows_from_pubmed(
    scopus_rows: Iterable[dict[str, str]],
    pubmed_rows: Iterable[dict[str, str]],
) -> tuple[list[dict[str, str]], dict[str, object]]:
    """Fill missing Scopus metadata in memory after exact, compatible PMID matches."""

    pubmed_by_pmid = {
        row.get("PMID", ""): row
        for row in pubmed_rows
        if row.get("PMID")
    }
    enriched: list[dict[str, str]] = []
    comparisons: list[dict[str, object]] = []
    fillable = (
        "Title", "Abstract", "Authors", "Year", "Journal", "DOI",
        "Publication Types", "URL",
    )
    for original in scopus_rows:
        row = dict(original)
        scopus_pmid = row.get("PMID", "")
        pubmed = pubmed_by_pmid.get(scopus_pmid)
        comparison: dict[str, object] = {
            "scopus_pmid": scopus_pmid,
            "pubmed_pmid": pubmed.get("PMID", "") if pubmed else "",
            "scopus_doi": row.get("DOI", ""),
            "pubmed_doi": pubmed.get("DOI", "") if pubmed else "",
            "scopus_title": row.get("Title", ""),
            "pubmed_title": pubmed.get("Title", "") if pubmed else "",
            "scopus_publication_date": row.get("Publication Date", ""),
            "pubmed_electronic_date": (
                pubmed.get("PubMed Electronic Publication Date", "") if pubmed else ""
            ),
            "pubmed_print_date": (
                pubmed.get("PubMed Print Publication Date", "") if pubmed else ""
            ),
            "pubmed_journal_date": (
                pubmed.get("PubMed Journal Publication Date", "") if pubmed else ""
            ),
            "pmid_match": bool(pubmed and pubmed.get("PMID") == scopus_pmid),
            "doi_match": None,
            "title_match": None,
            "abstract_recovered": False,
            "compatible": False,
        }
        if not pubmed:
            row["PubMed Enrichment"] = "PMID_NOT_FOUND"
            enriched.append(row)
            comparisons.append(comparison)
            continue
        scopus_doi = _comparison_doi(row.get("DOI", ""))
        pubmed_doi = _comparison_doi(pubmed.get("DOI", ""))
        doi_conflict = bool(scopus_doi and pubmed_doi and scopus_doi != pubmed_doi)
        comparison["doi_match"] = (
            scopus_doi == pubmed_doi if scopus_doi and pubmed_doi else None
        )
        comparison["title_match"] = (
            _comparison_text(row.get("Title", ""))
            == _comparison_text(pubmed.get("Title", ""))
        )
        if doi_conflict:
            row["PubMed Enrichment"] = "IDENTIFIER_CONFLICT"
            enriched.append(row)
            comparisons.append(comparison)
            continue
        comparison["compatible"] = True
        had_abstract = bool(row.get("Abstract", "").strip())
        for field in fillable:
            if not row.get(field, "").strip() and pubmed.get(field, "").strip():
                row[field] = pubmed[field]
        for field in (
            "PubMed Electronic Publication Date",
            "PubMed Print Publication Date",
            "PubMed Journal Publication Date",
        ):
            row[field] = pubmed.get(field, "")
        comparison["abstract_recovered"] = bool(
            not had_abstract and row.get("Abstract", "").strip()
        )
        if had_abstract:
            row["PubMed Enrichment"] = "MATCHED_PRESERVED_SCOPUS_ABSTRACT"
        elif comparison["abstract_recovered"]:
            row["PubMed Enrichment"] = "ENRICHED_BY_PMID"
        else:
            row["PubMed Enrichment"] = "MATCHED_NO_ABSTRACT"
        enriched.append(row)
        comparisons.append(comparison)
    report = {
        "records": len(enriched),
        "pmid_matches": sum(bool(item["pmid_match"]) for item in comparisons),
        "doi_matches": sum(item["doi_match"] is True for item in comparisons),
        "doi_conflicts": sum(item["doi_match"] is False for item in comparisons),
        "title_matches": sum(item["title_match"] is True for item in comparisons),
        "title_discrepancies": sum(item["title_match"] is False for item in comparisons),
        "abstracts_recovered": sum(bool(item["abstract_recovered"]) for item in comparisons),
        "abstracts_still_empty": sum(not row.get("Abstract", "").strip() for row in enriched),
        "comparisons": comparisons,
    }
    return enriched, report


def _parse_elsevier_payload(payload: dict[str, object]) -> tuple[list[dict[str, str]], int]:
    container = payload.get("search-results", payload.get("embase-results", {}))
    if not isinstance(container, dict):
        return [], 0
    total = int(container.get("opensearch:totalResults", container.get("totalResults", 0)) or 0)
    rows: list[dict[str, str]] = []
    for item in _as_list(container.get("entry", container.get("results", []))):
        if not isinstance(item, dict):
            continue
        author_values: list[object] = []
        for author in _as_list(item.get("author")):
            if isinstance(author, dict):
                author_values.append(
                    _first(author.get("authname"), author.get("ce:indexed-name"), author.get("surname"))
                )
        authors = _joined(author_values) or _clean(item.get("dc:creator"))
        source_id = _first(
            item.get("dc:identifier"),
            item.get("eid"),
            item.get("embase-id"),
            item.get("lui"),
        )
        rows.append(
            _normal_row(
                title=_first(item.get("dc:title"), item.get("title")),
                abstract=_first(item.get("dc:description"), item.get("description"), item.get("abstract")),
                authors=authors,
                year=_first(item.get("prism:coverDate"), item.get("publicationYear"), item.get("dc:date")),
                journal=_first(item.get("prism:publicationName"), item.get("source-title")),
                doi=_first(item.get("prism:doi"), item.get("doi")),
                pmid=_first(item.get("pubmed-id"), item.get("pubmed_id"), item.get("pmid")),
                publication_types=_first(
                    item.get("subtypeDescription"), item.get("prism:aggregationType"), item.get("document-type")
                ),
                url=_entry_link(item),
                source_record_id=source_id,
            )
        )
    return rows, total


def _elsevier_headers(credentials: ApiCredentials) -> dict[str, str]:
    if not credentials.elsevier_api_key.strip():
        raise ApiSearchError("Scopus and Embase require an Elsevier key.")
    headers = {
        "Accept": "application/json",
        "X-ELS-APIKey": credentials.elsevier_api_key.strip(),
    }
    if credentials.elsevier_inst_token.strip():
        headers["X-ELS-Insttoken"] = credentials.elsevier_inst_token.strip()
    return headers


def _search_scopus(
    query: str,
    limit: int,
    credentials: ApiCredentials,
    progress: ProgressCallback,
) -> tuple[list[dict[str, str]], int, str]:
    endpoint = "https://api.elsevier.com/content/search/scopus"
    headers = _elsevier_headers(credentials)
    rows: list[dict[str, str]] = []
    total = 0
    start = 0
    while len(rows) < limit:
        progress(f"Scopus: downloading from {start + 1}…")
        payload = _request_json(
            "Scopus",
            endpoint,
            {
                "query": query,
                "start": start,
                "count": min(25, limit - len(rows)),
                "view": "STANDARD",
                "httpAccept": "application/json",
            },
            headers=headers,
        )
        page, total = _parse_scopus_standard_payload(payload)
        rows.extend(page)
        if not page or len(rows) >= total:
            break
        start += len(page)
    return rows[:limit], total, endpoint


def test_scopus_connection(
    credentials: ApiCredentials,
    query: str | None = None,
) -> tuple[int, bool]:
    """Test the same Scopus search path used by the app without saving data."""

    rows, total, _endpoint = _search_scopus(
        query or default_queries()["Scopus"],
        1,
        credentials,
        lambda _message: None,
    )
    return total, bool(rows)


def _search_embase(
    query: str,
    limit: int,
    credentials: ApiCredentials,
    progress: ProgressCallback,
) -> tuple[list[dict[str, str]], int, str]:
    endpoint = "https://api.elsevier.com/content/embase/article"
    headers = _elsevier_headers(credentials)
    rows: list[dict[str, str]] = []
    total = 0
    start = 1
    while len(rows) < limit:
        progress(f"Embase: downloading from {start}…")
        payload = _request_json(
            "Embase",
            endpoint,
            {
                "query": query,
                "start": start,
                "count": min(25, limit - len(rows)),
                "sort": "publicationyear",
                "httpAccept": "application/json",
            },
            headers=headers,
        )
        page, total = _parse_elsevier_payload(payload)
        rows.extend(page)
        if not page or len(rows) >= total:
            break
        start += len(page)
    return rows[:limit], total, endpoint


def test_embase_connection(
    credentials: ApiCredentials,
    query: str | None = None,
) -> tuple[int, bool]:
    """Test the real Embase search route without creating an import file."""

    rows, total, _endpoint = _search_embase(
        query or default_queries()["Embase"],
        1,
        credentials,
        lambda _message: None,
    )
    return total, bool(rows)


def _dict_path(value: object, *keys: str) -> object:
    current = value
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _wos_title(summary: dict[str, object], kind: str) -> str:
    titles = _dict_path(summary, "titles", "title")
    for item in _as_list(titles):
        if isinstance(item, dict) and _clean(item.get("type")).casefold() == kind.casefold():
            return _first(item)
    return _first(titles)


def _parse_wos_payload(payload: dict[str, object]) -> tuple[list[dict[str, str]], int]:
    query_result = payload.get("QueryResult", {})
    total = int(query_result.get("RecordsFound", 0) or 0) if isinstance(query_result, dict) else 0
    records = _dict_path(payload, "Data", "Records", "records", "REC")
    rows: list[dict[str, str]] = []
    for item in _as_list(records):
        if not isinstance(item, dict):
            continue
        summary = _dict_path(item, "static_data", "summary")
        summary = summary if isinstance(summary, dict) else {}
        names = _dict_path(summary, "names", "name")
        authors = _joined(
            _first(name.get("display_name"), name.get("full_name"))
            for name in _as_list(names)
            if isinstance(name, dict)
        )
        identifiers = _dict_path(item, "dynamic_data", "cluster_related", "identifiers", "identifier")
        doi = ""
        pmid = ""
        for identifier in _as_list(identifiers):
            if not isinstance(identifier, dict):
                continue
            id_type = _clean(identifier.get("type")).casefold()
            value = _first(identifier)
            if id_type == "doi":
                doi = value
            elif id_type in {"pmid", "pubmed_id", "medline"}:
                pmid = value
        abstract_value = _dict_path(
            item,
            "static_data",
            "fullrecord_metadata",
            "abstracts",
            "abstract",
            "abstract_text",
            "p",
        )
        abstract = " ".join(_first(value) for value in _as_list(abstract_value) if _first(value))
        pub_info = summary.get("pub_info", {}) if isinstance(summary.get("pub_info"), dict) else {}
        doctypes = _dict_path(summary, "doctypes", "doctype")
        uid = _clean(item.get("UID"))
        rows.append(
            _normal_row(
                title=_wos_title(summary, "item"),
                abstract=abstract,
                authors=authors,
                year=_first(pub_info.get("pubyear"), pub_info.get("sortdate")),
                journal=_wos_title(summary, "source"),
                doi=doi,
                pmid=pmid,
                publication_types=_joined(_as_list(doctypes)),
                url=(f"https://www.webofscience.com/wos/woscc/full-record/{uid}" if uid else ""),
                source_record_id=uid,
            )
        )
    return rows, total


def _search_wos(
    query: str,
    limit: int,
    credentials: ApiCredentials,
    progress: ProgressCallback,
) -> tuple[list[dict[str, str]], int, str]:
    if not credentials.wos_api_key.strip():
        raise ApiSearchError("Web of Science requiere una clave con acceso a la API Expanded.")
    endpoint = "https://wos-api.clarivate.com/api/wos"
    headers = {"Accept": "application/json", "X-ApiKey": credentials.wos_api_key.strip()}
    rows: list[dict[str, str]] = []
    total = 0
    first_record = 1
    while len(rows) < limit:
        progress(f"Web of Science: downloading from {first_record}…")
        payload = _request_json(
            "Web of Science",
            endpoint,
            {
                "databaseId": "WOS",
                "usrQuery": query,
                "count": min(100, limit - len(rows)),
                "firstRecord": first_record,
                "optionView": "FR",
            },
            headers=headers,
        )
        page, total = _parse_wos_payload(payload)
        rows.extend(page)
        if not page or len(rows) >= total:
            break
        first_record += len(page)
    return rows[:limit], total, endpoint


def test_wos_connection(
    credentials: ApiCredentials,
    query: str | None = None,
) -> tuple[int, bool]:
    """Test the Web of Science API Expanded route without saving results."""

    rows, total, _endpoint = _search_wos(
        query or default_queries()["Web of Science"],
        1,
        credentials,
        lambda _message: None,
    )
    return total, bool(rows)


SEARCHERS = {
    "PubMed": _search_pubmed,
    "Europe PMC": _search_europe_pmc,
    "Scopus": _search_scopus,
    "Embase": _search_embase,
    "Web of Science": _search_wos,
}


def search_and_save(
    provider: str,
    query: str,
    output_dir: Path,
    *,
    credentials: ApiCredentials | None = None,
    max_results: int = 5000,
    progress: ProgressCallback | None = None,
) -> ApiSearchResult:
    """Search one official API and save a normalized, auditable CSV export."""

    if provider not in SEARCHERS:
        raise ValueError(f"Proveedor no compatible: {provider}")
    if not query.strip():
        raise ValueError(f"Query for {provider} is empty")
    if max_results < 1 or max_results > 100000:
        raise ValueError('Maximum must be 1–100000')
    notify = progress or (lambda _message: None)
    notify(f"{provider}: starting query…")
    rows, total, endpoint = SEARCHERS[provider](
        query.strip(), max_results, credentials or ApiCredentials(), notify
    )
    usable_rows = [row for row in rows if row["Title"] or row["PMID"] or row["DOI"]]
    if not usable_rows and total:
        raise ApiSearchError(
            f"{provider} returned no usable records; check query and access."
        )
    stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
    slug = re.sub(r"[^a-z0-9]+", "_", provider.casefold()).strip("_")
    output_dir = output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{slug}_{stamp}.csv"
    fields = CSV_FIELDS + SCOPUS_STANDARD_FIELDS if provider == "Scopus" else CSV_FIELDS
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(usable_rows)
    notes = ""
    if total > len(usable_rows):
        notes = (
            f"The API reported {total} results; saved {len(usable_rows)} "
            f"Incomplete download (limit: {max_results}); do not screen."
        )
    strategy_path = output_dir / f"{slug}_{stamp}_estrategia.txt"
    strategy_path.write_text(
        f"Base: {provider}\n"
        f"Date and time: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
        f"Official endpoint: {endpoint}\n"
        f"Results reported by the API: {total}\n"
        f"Saved records: {len(usable_rows)}\n"
        f"Limit: {max_results}\n"
        f"Note: {notes or 'Complete according to the API response.'}\n\n"
        f"Query:\n{query.strip()}\n",
        encoding="utf-8",
    )
    notify(f"{provider}: {len(usable_rows)} records ready for comparison.")
    return ApiSearchResult(
        provider=provider,
        path=path,
        strategy_path=strategy_path,
        query=query.strip(),
        total_available=total,
        downloaded=len(usable_rows),
        searched_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        endpoint=endpoint,
        notes=notes,
    )
