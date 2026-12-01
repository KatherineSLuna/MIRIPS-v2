from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from app import fulltext, evidence, api_clients
from app.importer import SourceSpec, prepare_initial_import, preserve_sources
from app.project import ReviewProject
from screening.deduplication import deduplicate
from test_workflow import HISTORICAL, PUBMED

requires_legacy_assets=unittest.skipUnless((evidence.assets_folder()/evidence.TRACE_NAME).is_file(),
    'Optional private legacy scoring assets are not distributed')

XML = b'''<article><front><article-meta>
<article-id pub-id-type="pmid">99001001</article-id>
<article-id pub-id-type="doi">10.9999/mirips.synthetic.delta</article-id>
<title-group><article-title>ARTICULO SINTETICO DE PRUEBA</article-title></title-group>
</article-meta></front><body><sec><title>Results</title>
<p>In our synthetic cohort, serum miR-21 was increased. The individual AUC was 0.83 in 50 patients and 60 controls.</p>
<table-wrap id="t1"><label>Table 1</label><caption><p>Synthetic diagnostic results</p></caption>
<table><tr><th>miRNA</th><th>AUC</th></tr><tr><td>miR-21</td><td>0.83</td></tr></table></table-wrap>
</sec></body></article>'''


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.history = self.root / "history.csv"
        self.source = self.root / "source.csv"
        self.history.write_text(HISTORICAL, encoding="utf-8")
        self.source.write_text(PUBMED, encoding="utf-8")
        self.project = ReviewProject.create(self.root / "review", "AUDITORIA SINTETICA", "Revisora de prueba", profile='MIRIPS_LEGACY')
        self.prepare(self.source)
        self.record = self.project.list_records("screening")[0]
        self.rid = self.record["record_id"]

    def tearDown(self):
        self.temp.cleanup()

    def prepare(self, path):
        self.project.append_search_batch(*prepare_initial_import(self.history, [SourceSpec("PubMed", path)], expected_historical_count=2))

    def attach(self):
        self.project.save_screening_decision(self.rid, "INCLUDE", "Revisora de prueba")
        path = self.root / "article.xml"
        path.write_bytes(XML)
        result = fulltext.attach_document(self.project.folder, self.rid, path)
        self.project.update_fulltext(self.rid, result.status, result.path, result.source)
        self.project.save_final_decision(self.rid, "INCLUDE", "Revisora de prueba")
        return result

    def data(self, **changes):
        data = {key: next(iter(choices.values())) if choices else "" for key, _, choices in evidence.FIELDS}
        data.update(canonical_miRNA="miR-21", COHORT_CLUSTER_ID="SYNTHETIC_INDEPENDENT_COHORT",
                    SOURCE_PHASE_ID="P1", N_EFF="50", COHORT_AUC_AGGREGATE="0.83",
                    COUNTS_TO_SUPPORT_EFFECTIVE="YES", DIRECTION="UP", source_location="Results · Table 1",
                    source_excerpt="The individual AUC was 0.83 in 50 patients and 60 controls.",
                    identity_confirmed=True, independence_confirmed=True, article_complete=True)
        return {**data, **changes}

    def export(self):
        folder = self.project.export_all(self.root / "out")[0].parent
        return folder, json.loads((folder / "estado_calculo_MIRIPS.json").read_text(encoding="utf-8"))

    def test_xml_tables_and_suggestions_are_literal(self):
        doc = fulltext.read_xml(XML)
        self.assertEqual("99001001", doc.identifiers["pmid"])
        self.assertTrue(any("miR-21 | 0.83" in b["text"] for b in doc.blocks))
        suggested = fulltext.suggest_evidence(doc)
        self.assertIn("miR-21", suggested["mirna_mentions"])
        self.assertTrue(all(not s["verified"] for s in suggested["snippets"]))
        self.assertNotIn("COHORT_AUC_AGGREGATE", suggested)

    def test_xml_metadata_only_and_entities_are_rejected(self):
        for raw in (b"<article><front/></article>", b'<!DOCTYPE x [<!ENTITY x "EXPAND">]><article><body><p>&x;</p></body></article>'):
            with self.assertRaises(fulltext.FulltextError):
                fulltext.read_xml(raw)

    def test_official_retrieval_verifies_identity(self):
        lookup = json.dumps({"resultList": {"result": [{"pmid": "99001001", "pmcid": "PMC123"}]}}).encode()
        with patch("app.fulltext._get", side_effect=[lookup, XML]):
            result = fulltext.retrieve_fulltext(self.record, self.project.folder)
        self.assertEqual("OBTAINED", result.status)
        self.assertTrue(result.document["identity_verified"])
        self.assertTrue(Path(result.path).is_file())

    def test_retrieval_falls_back_to_current_pmc_oai(self):
        lookup = b'{"resultList":{"result":[{"pmid":"99001001","pmcid":"PMC123"}]}}'
        with patch("app.fulltext._get", side_effect=[lookup, fulltext.FulltextError("offline"), XML]) as get:
            result = fulltext.retrieve_fulltext(self.record, self.project.folder)
        self.assertEqual("OBTAINED", result.status)
        self.assertIn("/api/oai/v1/mh/", get.call_args[0][0])

    def test_wrong_document_is_not_attached(self):
        with self.assertRaisesRegex(fulltext.FulltextError, "Wrong identity"):
            fulltext._validate_identity(fulltext.read_xml(XML), {"pmid": "99999999"})

    def test_no_oa_and_cancel_and_missing_identifier(self):
        with patch("app.fulltext._get", return_value=b'{"resultList":{"result":[]}}'):
            self.assertEqual("NOT_FOUND", fulltext.retrieve_fulltext(self.record, self.project.folder).status)
        with self.assertRaises(fulltext.RetrievalCancelled):
            fulltext.retrieve_fulltext(self.record, self.project.folder, cancelled=lambda: True)
        self.assertEqual("NOT_FOUND", fulltext.retrieve_fulltext({"record_id": "r"}, self.project.folder).status)

    def test_pdf_scan_is_preserved_and_marked_for_ocr(self):
        from pypdf import PdfWriter
        path = self.root / "scan.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(path)
        result = fulltext.attach_document(self.project.folder, self.rid, path)
        self.assertTrue(any("NECESITA_OCR" in w for w in result.document["warnings"]))
        self.assertEqual([], result.document["blocks"])

    def test_non_document_attachment_is_rejected(self):
        path = self.root / "bad.exe"
        path.write_bytes(b"MZ")
        with self.assertRaises(fulltext.FulltextError):
            fulltext.read_document(path)

    def test_repeat_include_does_not_reset_text_or_final(self):
        self.attach()
        self.project.save_screening_decision(self.rid, "INCLUDE", "Revisora de prueba")
        record = self.project.get_record(self.rid)
        self.assertEqual("OBTAINED", record["fulltext_status"])
        self.assertEqual("INCLUDE", record["final_status"])
        self.project.save_screening_decision(self.rid, "EXCLUDE", "Revisora", "NON_GASTRIC_CANCER")
        self.assertEqual("", self.project.get_record(self.rid)["final_status"])

    def test_late_download_after_exclusion_does_not_reopen_review(self):
        result = self.attach()
        self.project.save_screening_decision(self.rid, "EXCLUDE", "Revisora", "NON_GASTRIC_CANCER")
        self.project.update_fulltext(self.rid, "OBTAINED", result.path)
        self.assertEqual([], self.project.list_records("final_review"))

    @requires_legacy_assets
    def test_pending_and_draft_extraction_blocks_updated_score(self):
        self.attach()
        folder, status = self.export()
        self.assertEqual("PENDING_EXTRACTION", status["status"])
        self.assertFalse((folder / "MIRIPS_actualizado_MAIN.csv").exists())
        evidence.save_evidence(self.project, self.rid, self.data(), "Reviewer", confirm=False)
        self.assertEqual("PENDING_EXTRACTION", self.export()[1]["status"])

    @requires_legacy_assets
    def test_confirmed_extension_preserves_original_and_recalculates(self):
        self.attach()
        identity = evidence.save_evidence(self.project, self.rid, self.data(canonical_miRNA="hsa-miR-21"), "Reviewer", confirm=True)
        folder, status = self.export()
        self.assertEqual("READY", status["status"])
        self.assertEqual(1, status["confirmed_rows"])
        original = evidence.read_csv(folder / "MIRIPS_original_v1_MAIN.csv")
        reference = evidence.read_csv(evidence.assets_folder() / "MIRIPS_SCORE_MAIN_EXTENDED146_DEFINITIVE_v1.csv")
        self.assertEqual(reference, original)
        updated = evidence.read_csv(folder / "MIRIPS_actualizado_MAIN.csv")
        old21 = next(r for r in original if r["canonical_miRNA"] == "miR-21")
        new21 = next(r for r in updated if r["canonical_miRNA"] == "miR-21")
        self.assertEqual(int(old21["K_TESTED"]) + 1, int(new21["K_TESTED"]))
        self.assertEqual(int(old21["N_EFF_TOTAL"]) + 50, int(new21["N_EFF_TOTAL"]))
        self.assertEqual(evidence.read_csv(folder / "MIRIPS_original_v1_HIGH_CONFIDENCE.csv"), evidence.read_csv(folder / "MIRIPS_actualizado_HIGH_CONFIDENCE.csv"))
        evidence.save_evidence(self.project, self.rid, self.data(), "Reviewer", confirm=False, evidence_id=identity)
        self.assertEqual("PENDING_EXTRACTION", self.export()[1]["status"])
        with self.project.connection() as connection:
            self.assertEqual(2, connection.execute("SELECT COUNT(*) FROM evidence_history").fetchone()[0])

    @requires_legacy_assets
    def test_whole_article_completion_is_explicit(self):
        self.attach()
        evidence.save_evidence(self.project, self.rid, self.data(article_complete=False), "Reviewer", confirm=True)
        self.assertEqual("PENDING_EXTRACTION", self.export()[1]["status"])

    @requires_legacy_assets
    def test_duplicate_cohort_and_invalid_measurements_block_confirmation(self):
        self.attach()
        for invalid in ({"N_EFF": "-1"}, {"COHORT_AUC_AGGREGATE": "83"}, {"N_EFF": "NaN"}, {"identity_confirmed": False}):
            with self.assertRaises(ValueError):
                evidence.save_evidence(self.project, self.rid, self.data(**invalid), "Reviewer", confirm=True)
        evidence.save_evidence(self.project, self.rid, self.data(), "Reviewer", confirm=True)
        with self.assertRaisesRegex(ValueError, "Potential duplicate"):
            evidence.save_evidence(self.project, self.rid, self.data(), "Reviewer", confirm=True)

    @requires_legacy_assets
    def test_missing_or_changed_file_blocks_score(self):
        result = self.attach()
        evidence.save_evidence(self.project, self.rid, self.data(), "Reviewer", confirm=True)
        Path(result.path).write_bytes(XML + b" ")
        self.assertEqual("PENDING_EXTRACTION", self.export()[1]["status"])

    @requires_legacy_assets
    def test_archived_article_is_not_in_new_score_but_stays_auditable(self):
        self.attach()
        evidence.save_evidence(self.project, self.rid, self.data(), "Reviewer", confirm=True)
        self.project.archive_new_record(self.rid, "test")
        folder, status = self.export()
        self.assertEqual(0, status["included_articles"])
        self.assertEqual(1, len(json.loads((folder / "evidencia_clinica.json").read_text(encoding="utf-8"))))

    @requires_legacy_assets
    def test_backup_restores_document_and_database_in_another_folder(self):
        result = self.attach()
        evidence.save_evidence(self.project, self.rid, self.data(), "Reviewer", confirm=True)
        preserved = preserve_sources([SourceSpec("PubMed", self.source)], self.project.folder)
        archive = self.project.backup()
        restored_folder = self.root / "restored"
        with zipfile.ZipFile(archive) as handle:
            handle.extractall(restored_folder)
            self.assertTrue(any(n.startswith("imports/") for n in handle.namelist()))
        restored = ReviewProject(restored_folder)
        restored_path = restored.get_record(self.rid)["fulltext_path"]
        self.assertTrue(Path(restored_path).resolve().is_relative_to(restored_folder.resolve()))
        self.assertEqual(hashlib.sha256(XML).hexdigest(), hashlib.sha256(Path(restored_path).read_bytes()).hexdigest())
        self.assertTrue(fulltext.load_extraction(restored_path))
        folder = restored.export_all(self.root / "restored-out")[0].parent
        self.assertEqual("READY", json.loads((folder / "estado_calculo_MIRIPS.json").read_text(encoding="utf-8"))["status"])

    def test_legacy_external_documents_are_included_in_backup(self):
        self.project.save_screening_decision(self.rid, "INCLUDE", "Reviewer")
        path = self.root / "legacy.txt"
        path.write_text("Legacy externally stored document", encoding="utf-8")
        self.project.update_fulltext(self.rid, "OBTAINED", str(path))
        destination = self.root / "restored"
        with zipfile.ZipFile(self.project.backup()) as archive:
            archive.extractall(destination)
        restored = ReviewProject(destination)
        self.assertTrue(Path(restored.get_record(self.rid)["fulltext_path"]).resolve().is_relative_to(destination.resolve()))

    def test_csv_locked_does_not_undo_saved_decision(self):
        with patch.object(Path, "replace", side_effect=PermissionError("Excel locked")):
            self.project.save_screening_decision(self.rid, "INCLUDE", "Reviewer")
        self.assertEqual("INCLUDE", self.project.get_record(self.rid)["screening_status"])
        self.assertTrue(self.project.csv_warning)
        self.project.sync_working_csv()
        self.assertFalse(self.project.csv_warning)

    def test_migration_creates_readable_prechange_backup(self):
        self.project.set_meta("schema_version", "4")
        reopened = ReviewProject(self.project.folder)
        backups = list((reopened.folder / "backups").glob("antes_migracion_*.db"))
        self.assertEqual(1, len(backups))
        with closing(sqlite3.connect(backups[0])) as connection:
            self.assertEqual("4", connection.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0])

    def test_cross_batch_doi_to_pmid_enrichment_preserves_decision(self):
        doi_only = self.root / "doi.csv"
        doi_only.write_text(PUBMED.replace("99001001,", ","), encoding="utf-8")
        other = ReviewProject.create(self.root / "other", "DOI first")
        other.append_search_batch(*prepare_initial_import(self.history, [SourceSpec("Scopus", doi_only)], expected_historical_count=2))
        before = other.list_records("screening")[0]
        other.save_screening_decision(before["record_id"], "EXCLUDE", "Reviewer", "POPULATION")
        other.append_search_batch(*prepare_initial_import(self.history, [SourceSpec("PubMed", self.source)], expected_historical_count=2))
        self.assertEqual(1, len(other.list_records("screening")))
        after = other.get_record(before["record_id"])
        self.assertEqual("99001001", after["pmid"])
        self.assertEqual("EXCLUDE", after["screening_status"])

    def test_conflicting_identifiers_and_transitive_bridges_are_not_merged(self):
        base = self.project._bibliographic(self.record)
        conflict = replace(base, doi="10.9999/different", source_record_id="conflict")
        bridge = replace(base, doi="", source_record_id="bridge")
        results, _ = deduplicate([bridge, base, conflict], [])
        self.assertEqual(2, len(results))
        self.assertEqual(2, len({r.record.record_id for r in results}))
        self.assertTrue(all(r.duplicate_status == "POSSIBLE_DUPLICATE" for r in results))
        conflict_file = self.root / "conflict.csv"
        conflict_file.write_text(PUBMED.replace("mirips.synthetic.delta", "different"), encoding="utf-8")
        self.prepare(conflict_file)
        self.assertEqual(1, len(self.project.list_records("possible_duplicates")))
        self.assertEqual("10.9999/mirips.synthetic.delta", self.project.get_record(self.rid)["doi"])

    def test_core_metadata_includes_journal_and_zero_search_is_auditable(self):
        rows, _, _ = api_clients._parse_europe_pmc_payload({"hitCount": 1, "resultList": {"result": [{"title": "Test", "journalInfo": {"journal": {"title": "Nested journal"}}}]}})
        self.assertEqual("Nested journal", rows[0]["Journal"])
        with patch.dict(api_clients.SEARCHERS, {"PubMed": lambda *args: ([], 0, "https://example.org/api")}):
            result = api_clients.search_and_save("PubMed", "test", self.root / "search")
        self.assertEqual(0, result.downloaded)
        self.assertTrue(result.strategy_path.exists())


if __name__ == "__main__":
    unittest.main()
