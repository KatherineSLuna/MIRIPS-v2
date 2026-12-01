"""Regression tests for explicitly authorized post-identity screening batches."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from app.project import ReviewProject


def candidate(scientific_id: str, *, identity_status: str = "NEW_SCIENTIFIC_UNIT"):
    return {
        "scientific_unit_id": scientific_id,
        "identity_status": identity_status,
        "identity_hold": "NO",
        "title": f"Synthetic candidate {scientific_id}",
        "abstract": "Synthetic complete abstract.",
        "authors": "Reviewer Test",
        "year": "2026",
        "journal": "Synthetic Journal",
        "document_type": "Article",
        "publication_status": "final",
        "pmid": "",
        "doi": "",
        "pmcid": "PMC-SYNTHETIC",
        "sources": "SCOPUS | WOS",
        "pubmed_id": "",
        "scopus_eid": "2-s2.0-SYNTHETIC",
        "embase_pui": "",
        "embase_accession": "",
        "wos_ut": "WOS:SYNTHETIC",
        "europe_pmc_id": "",
        "preferred_version": scientific_id,
        "all_version_ids": scientific_id,
        "has_alternative_versions": "NO",
        "provenance": "SCOPUS:SYNTHETIC | WOS:SYNTHETIC",
        "assistant_prescreen_decision": "LIKELY_ELIGIBLE",
        "current_prescreen_status": "HIGH_PRIORITY",
    }


class ManualScreeningBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = ReviewProject.create(self.root / "review", "Synthetic review", profile='MIRIPS_LEGACY')
        self.source = self.root / "authorized.csv"
        self.source.write_text("scientific_unit_id\nRUNIT-1\nRUNIT-2\n", encoding="utf-8")
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()

    def tearDown(self):
        self.temp.cleanup()

    def test_batch_starts_pending_and_preserves_only_bibliographic_provenance(self):
        result = self.project.create_manual_screening_batch(
            "AUTHORIZED-TEST", [candidate("RUNIT-1"), candidate("RUNIT-2")],
            self.source, self.digest,
        )
        self.assertEqual(2, result["tasks"])
        records = self.project.list_records("screening")
        self.assertEqual(["RUNIT-1", "RUNIT-2"], [row["scientific_unit_id"] for row in records])
        self.assertEqual({"PENDING"}, {row["screening_status"] for row in records})
        self.assertEqual({""}, {row["final_status"] for row in records})
        self.assertEqual({"NEW_RECORD"}, {row["historical_status"] for row in records})
        self.assertEqual("2-s2.0-SYNTHETIC", records[0]["scopus_eid"])
        self.assertEqual("WOS:SYNTHETIC", records[0]["wos_ut"])
        self.assertNotIn("assistant_prescreen_decision", records[0])
        self.assertNotIn("current_prescreen_status", records[0])

    def test_batch_exclusion_requires_a_human_structured_reason(self):
        self.project.create_manual_screening_batch(
            "AUTHORIZED-TEST", [candidate("RUNIT-1")], self.source, self.digest
        )
        with self.assertRaisesRegex(ValueError, "explicit reason"):
            self.project.save_screening_decision("RUNIT-1", "EXCLUDE", "Reviewer")
        self.project.save_screening_decision(
            "RUNIT-1", "EXCLUDE", "Reviewer", "NON_BLOOD_MATRIX", "Human note"
        )
        saved = self.project.get_record("RUNIT-1")
        self.assertEqual("EXCLUDE", saved["screening_status"])
        self.assertEqual("NON_BLOOD_MATRIX", saved["exclusion_reason"])

    def test_batch_rejects_duplicate_ids_historical_and_identity_holds(self):
        duplicated = [candidate("RUNIT-1"), candidate("RUNIT-1")]
        with self.assertRaisesRegex(ValueError, "exactly once"):
            self.project.create_manual_screening_batch(
                "DUPLICATED", duplicated, self.source, self.digest
            )
        with self.assertRaisesRegex(ValueError, "Unresolved batch"):
            self.project.create_manual_screening_batch(
                "HISTORICAL", [candidate("RUNIT-H", identity_status="HISTORICAL")],
                self.source, self.digest,
            )
        held = candidate("RUNIT-HOLD")
        held["identity_hold"] = "YES"
        with self.assertRaisesRegex(ValueError, "Identity review"):
            self.project.create_manual_screening_batch(
                "HELD", [held], self.source, self.digest
            )


if __name__ == "__main__":
    unittest.main()
