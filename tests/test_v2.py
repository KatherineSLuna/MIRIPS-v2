"""Research-data-independent tests for matching and one-time migration."""
import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app.importer import prepare_initial_import, SourceSpec
from app.project import ReviewProject
from app.migration import copy_legacy_review
from test_workflow import HISTORICAL, PUBMED, SCOPUS


class Version2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.history, self.source = self.root / "history.csv", self.root / "source.csv"
        self.history.write_text(HISTORICAL, encoding="utf-8")
        self.source.write_text(SCOPUS, encoding="utf-8")
        self.project = ReviewProject.create(self.root / "v1", "SYNTHETIC V1")
        self.project.append_search_batch(*prepare_initial_import(self.history, [SourceSpec("Scopus", self.source)], expected_historical_count=2))
        self.record = self.project.list_records("possible_duplicates")[0]

    def tearDown(self):
        self.temp.cleanup()

    def test_historical_pmid_resolves_to_real_record(self):
        candidates = self.project.duplicate_candidates(self.record["record_id"])
        self.assertEqual(1, len(candidates))
        self.assertEqual("99000002", candidates[0]["pmid"])
        self.assertEqual(1, candidates[0]["historical_origin"])
        self.assertIn("pilot study", candidates[0]["title"])

    def test_resolution_records_exact_compared_id(self):
        candidate = self.project.duplicate_candidates(self.record["record_id"])[0]
        self.project.resolve_duplicate(self.record["record_id"], "EXISTING", matched_id=candidate["record_id"])
        saved = self.project.get_record(self.record["record_id"])
        self.assertEqual(candidate["record_id"], saved["duplicate_of_id"])
        with self.project.connection() as db:
            audit = db.execute("SELECT detail FROM activity WHERE event_type='DUPLICATE_RESOLVED'").fetchone()[0]
        self.assertIn(candidate["record_id"], audit)

    def test_unrelated_record_cannot_be_used_to_confirm_duplicate(self):
        with self.assertRaises(ValueError):
            self.project.resolve_duplicate(self.record["record_id"], "EXISTING", matched_id="NOT_A_CANDIDATE")
        self.assertEqual("POSSIBLE_DUPLICATE", self.project.get_record(self.record["record_id"])["duplicate_status"])

    def test_multiple_candidates_are_all_resolved_and_choice_is_required(self):
        with self.project.connection() as db:
            db.execute("UPDATE records SET matched_historical_id='99000001 | 99000002' WHERE record_id=?", (self.record["record_id"],))
        self.assertEqual(2, len(self.project.duplicate_candidates(self.record["record_id"])))
        with self.assertRaises(ValueError):
            self.project.resolve_duplicate(self.record["record_id"], "EXISTING")

    def test_prior_batch_record_ids_are_resolved(self):
        path = self.root / "pubmed.csv"
        path.write_text(PUBMED, encoding="utf-8")
        self.project.append_search_batch(*prepare_initial_import(self.history, [SourceSpec("PubMed", path)], expected_historical_count=2))
        new = self.project.list_records("screening")[0]
        with self.project.connection() as db:
            db.execute("UPDATE records SET matched_historical_id=? WHERE record_id=?", (new["record_id"], self.record["record_id"]))
        self.assertEqual(new["record_id"], self.project.duplicate_candidates(self.record["record_id"])[0]["record_id"])

    def test_missing_candidate_is_not_invented(self):
        with self.project.connection() as db:
            db.execute("UPDATE records SET matched_historical_id='999999999' WHERE record_id=?", (self.record["record_id"],))
        self.assertEqual([], self.project.duplicate_candidates(self.record["record_id"]))
        with self.assertRaises(ValueError):
            self.project.resolve_duplicate(self.record["record_id"], "EXISTING")

    def test_migration_is_independent_and_keeps_v1_decisions(self):
        self.project.resolve_duplicate(self.record["record_id"], "TREAT_AS_NEW")
        self.project.save_reason('screening','SYNTHETIC','Synthetic exclusion')
        self.project.save_screening_decision(self.record["record_id"], "EXCLUDE", "Reviewer", "SYNTHETIC")
        legacy_path = self.project.folder / "fulltexts" / "original.txt"
        legacy_path.parent.mkdir()
        legacy_path.write_text("Synthetic text", encoding="utf-8")
        with self.project.connection() as db:
            db.execute("UPDATE records SET fulltext_path=? WHERE record_id=?", (str(legacy_path), self.record["record_id"]))
        before = hashlib.sha256(self.project.db_path.read_bytes()).hexdigest()
        target = self.root / "v2"
        self.assertTrue(copy_legacy_review(self.project.folder, target))
        self.assertEqual(before, hashlib.sha256(self.project.db_path.read_bytes()).hexdigest())
        new = ReviewProject(target)
        item = new.get_record(self.record["record_id"])
        self.assertEqual("EXCLUDE", item["screening_status"])
        self.assertTrue(Path(item["fulltext_path"]).resolve().is_relative_to(target.resolve()))
        new.save_screening_decision(self.record["record_id"], "INCLUDE", "V2 Reviewer")
        self.assertEqual("EXCLUDE", self.project.get_record(self.record["record_id"])["screening_status"])
        self.assertFalse(copy_legacy_review(self.project.folder, target))
        self.assertEqual("INCLUDE", new.get_record(self.record["record_id"])["screening_status"])

    def test_note_does_not_change_decision_or_fulltext(self):
        self.project.resolve_duplicate(self.record["record_id"], "TREAT_AS_NEW")
        self.project.save_review_note(self.record["record_id"], "screening", "Revisar población")
        item = self.project.get_record(self.record["record_id"])
        self.assertEqual("PENDING", item["screening_status"])
        self.assertEqual("NOT_TRACKED", item["fulltext_status"])
        self.assertEqual("Revisar población", item["screening_comment"])

    def test_migration_rebases_documents_with_noncanonical_source_path(self):
        path = self.project.folder / "fulltexts" / "original.txt"
        path.parent.mkdir()
        path.write_text("Synthetic text", encoding="utf-8")
        with self.project.connection() as db:
            db.execute("UPDATE records SET fulltext_path=? WHERE record_id=?", (str(path), self.record["record_id"]))
        alias = self.project.folder / ".." / self.project.folder.name
        target = self.root / "v2"
        self.assertTrue(copy_legacy_review(alias, target))
        copied = ReviewProject(target).get_record(self.record["record_id"])
        self.assertEqual((target / "fulltexts" / "original.txt").resolve(), Path(copied["fulltext_path"]).resolve())


if __name__ == "__main__":
    unittest.main()
