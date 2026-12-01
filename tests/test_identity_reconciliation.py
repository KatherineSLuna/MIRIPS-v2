from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.global_staging import NORMALIZED_FIELDS, SourceExport, build_global_staging
from app.identity_reconciliation import reconcile_staging
from app.review_queues import (
    ACCEPTED_SCREENING_COUNTS,
    IDENTITY_ACTIONS,
    prepare_review_queues,
    validate_screening_counts,
)


class IdentityReconciliationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.history = self.root / "historical.csv"
        with self.history.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["PMID", "Título", "Año", "Revista", "DOI", "PMCID", "Autores", "Resumen"])
            writer.writeheader()
            for index in range(2299):
                title = ("Serum microRNA signature for early gastric cancer detection in patients"
                         if index == 1 else f"Historical article {index}")
                writer.writerow({
                    "PMID": str(88000001 + index), "Título": title,
                    "Año": "2020", "Revista": "Historical Journal",
                    "DOI": f"10.8800/history.{index}", "PMCID": f"PMC{7700000 + index}",
                    "Autores": "Rivera A; Chen B", "Resumen": "Previously screened",
                })

    def tearDown(self) -> None:
        self.temp.cleanup()

    def row(self, provider: str, source_id: str, title: str, *, pmid: str = "", doi: str = "",
            status: str = "PEER_REVIEWED", internal: str = "", year: str = "2025",
            journal: str = "Clinical Journal", authors: str = "Rivera A; Chen B") -> dict[str, str]:
        return {
            "Provider": provider, "Internal Source": internal or provider,
            "Source Record ID": source_id, "PMID": pmid, "PMCID": "", "DOI": doi,
            "Title": title, "Abstract": "Human serum microRNA measured by qRT-PCR for gastric cancer diagnosis with ROC AUC.",
            "Authors": authors, "Year": year, "Journal": journal,
            "Publication Types": "Preprint" if status == "PREPRINT" else "Journal Article",
            "URL": "", "Publication Status": status, "First Publication Date": year + "-01-01",
            "Raw Metadata JSON": json.dumps({"provider": provider}),
        }

    def export(self, provider: str, rows: list[dict[str, str]]) -> SourceExport:
        path = self.root / f"{provider.lower()}.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=NORMALIZED_FIELDS); writer.writeheader(); writer.writerows(rows)
        return SourceExport(provider, path, f"QUERY {provider}", "https://example.test", expected_count=len(rows), supplementary=provider == "EUROPE_PMC")

    def build(self):
        historical_title = "Historical article 0"
        duplicate_title = "Blood microRNA panel for gastric cancer diagnosis"
        final_title = "Circulating exosomal microRNA panel for gastric cancer diagnosis"
        conflict_title = "Serum microRNA profile in gastric cancer"
        hold_title = "Serum microRNA signature for early gastric cancer detection in patients"
        hold_similar = "Serum microRNA signature for early gastric cancer detection among patients"
        exports = [
            self.export("PUBMED", [
                self.row("PUBMED", "88000001", historical_title, pmid="88000001", doi="10.8800/history.0", year="2020", journal="Historical Journal"),
                self.row("PUBMED", "FINAL", final_title, pmid="88100001", doi="10.8800/final", year="2025"),
                self.row("PUBMED", "88000002", hold_title, pmid="88000002", doi="10.8800/history.1", year="2020", journal="Historical Journal"),
                self.row("PUBMED", "C1", conflict_title, pmid="88110001", doi="10.8800/conflict-a"),
            ]),
            self.export("EMBASE", [self.row("EMBASE", "E-DUP", duplicate_title)]),
            self.export("SCOPUS", [self.row("SCOPUS", "C2", conflict_title, pmid="88110002", doi="10.8800/conflict-b")]),
            self.export("WOS", [
                self.row("WOS", "W-HIST", historical_title, year="2020", journal="Historical Journal"),
                self.row("WOS", "W-DUP", duplicate_title),
                self.row("WOS", "W-HOLD", hold_similar, year="2021", journal="Another Journal"),
            ]),
            self.export("EUROPE_PMC", [
                self.row("EUROPE_PMC", "PPR-1", "Circulating exosomal microRNA panel for early gastric cancer diagnosis", doi="10.8800/preprint", status="PREPRINT", internal="PPR", year="2024"),
            ]),
        ]
        staging_report = build_global_staging(historical_path=self.history, exports=exports, staging_root=self.root / "staging")
        staging_db = Path(staging_report["staging_directory"]) / "staging.sqlite"
        report = reconcile_staging(staging_db=staging_db, historical_path=self.history, output_root=self.root / "reconciliation")
        output = self.root / "reconciliation" / f"RECON-{report['fingerprint'][:16].upper()}"
        return staging_db, output, report

    def test_reconciliation_preserves_provenance_holds_and_conflicts(self) -> None:
        staging_db, output, report = self.build()
        self.assertEqual(2, report["historical"]["unique_reidentified"])
        self.assertEqual(2297, report["historical"]["zero_units"])
        self.assertGreaterEqual(report["historical"]["multiple_units"], 1)
        self.assertGreaterEqual(report["historical"]["historical_records_on_hold"], 1)
        self.assertGreaterEqual(report["duplicate_reconciliation"]["CONFIRMED_SAME_SCIENTIFIC_UNIT"], 1)
        self.assertGreaterEqual(report["duplicate_reconciliation"]["CONFIRMED_VERSION_OF_SAME_WORK"], 1)
        self.assertGreaterEqual(report["duplicate_reconciliation"]["CONFIRMED_DISTINCT"], 1)
        self.assertEqual(0, report["promoted_to_screening"])
        with sqlite3.connect(output / "reconciliation.sqlite") as connection:
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM promotions").fetchone()[0])
            historical_duplicates = connection.execute("""
                SELECT COUNT(*) FROM (
                  SELECT rum.reconciled_unit_id FROM reconciled_unit_members rum
                  JOIN reconciled_units ru USING(reconciled_unit_id)
                  WHERE ru.identity_status='ALREADY_SCREENED_HISTORICAL'
                  GROUP BY rum.reconciled_unit_id HAVING COUNT(*)>1
                )
            """).fetchone()[0]
            self.assertGreaterEqual(historical_duplicates, 1)
            version_count = connection.execute("""
                SELECT MAX(n) FROM (SELECT reconciled_unit_id,COUNT(*) n FROM reconciled_unit_versions GROUP BY reconciled_unit_id)
            """).fetchone()[0]
            self.assertGreaterEqual(version_count, 2)
        self.assertTrue(staging_db.is_file())

    def test_recalculation_is_idempotent_and_prisma_uses_unique_history(self) -> None:
        staging_db, output, first = self.build()
        before = hashlib.sha256((output / "reconciliation.sqlite").read_bytes()).hexdigest()
        second = reconcile_staging(staging_db=staging_db, historical_path=self.history, output_root=self.root / "reconciliation")
        self.assertEqual(first, second)
        self.assertEqual(before, hashlib.sha256((output / "reconciliation.sqlite").read_bytes()).hexdigest())
        self.assertEqual(2, first["prisma"]["historical_articles_reidentified"])
        self.assertGreater(first["prisma"]["historical_linked_provisional_units"], 2)
        self.assertEqual(2184, first["europe_pmc"]["previous_provisional_units"])

    def test_review_queues_exclude_history_and_unresolved_identity(self) -> None:
        staging_db, reconciliation_dir, reconciliation = self.build()
        report = prepare_review_queues(staging_db=staging_db, reconciliation_dir=reconciliation_dir)
        queue_dir = reconciliation_dir / "review_queues" / f"QUEUE-{report['fingerprint'][:16].upper()}"
        with sqlite3.connect(queue_dir / "review_queues.sqlite") as connection:
            queue_rows = connection.execute(
                "SELECT reconciled_unit_id,queue,suggestion_is_decision,human_decision FROM scientific_screening_queue"
            ).fetchall()
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM promotions").fetchone()[0])
        with sqlite3.connect(reconciliation_dir / "reconciliation.sqlite") as connection:
            statuses = dict(connection.execute("SELECT reconciled_unit_id,identity_status FROM reconciled_units"))
        self.assertEqual(reconciliation["identity_review_components"], report["identity_components"])
        self.assertEqual(reconciliation["identity_hold_units"], report["identity_units"])
        self.assertEqual(reconciliation["identity_statuses"]["NEW_SCIENTIFIC_UNIT"], len(queue_rows))
        self.assertTrue(all(statuses[row[0]] == "NEW_SCIENTIFIC_UNIT" for row in queue_rows))
        self.assertTrue(all(row[2] == 0 and row[3] is None for row in queue_rows))
        self.assertEqual(len(queue_rows), sum(report["screening_queue_counts"].values()))

    def test_provisional_exclusions_versions_and_provenance_remain_reviewable(self) -> None:
        staging_db, reconciliation_dir, _ = self.build()
        report = prepare_review_queues(staging_db=staging_db, reconciliation_dir=reconciliation_dir)
        queue_dir = reconciliation_dir / "review_queues" / f"QUEUE-{report['fingerprint'][:16].upper()}"
        with (queue_dir / "scientific_screening_queue.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        rapid = [row for row in rows if row["queue"] == "RAPID_CONFIRMATION"]
        self.assertTrue(all(row["decision_status"] == "PENDING_HUMAN_DECISION" for row in rapid))
        self.assertTrue(all(row["suggestion_is_decision"] == "NO" and not row["human_decision"] for row in rapid))
        versioned = [row for row in rows if "10.8800/preprint" in row["provenance"] or "PPR-1" in row["provenance"]]
        self.assertEqual(1, len(versioned))
        self.assertEqual("PEER_REVIEWED", versioned[0]["publication_status"])
        self.assertGreaterEqual(int(versioned[0]["alternative_version_count"]), 1)
        version_details = json.loads(versioned[0]["publication_version_details"])
        self.assertEqual(2, len(version_details))
        self.assertTrue(any(detail["preferred"] for detail in version_details))
        self.assertEqual({"PREPRINT", "PEER_REVIEWED"}, {
            status for detail in version_details for status in detail["publication_statuses"]
        })
        with sqlite3.connect(queue_dir / "review_queues.sqlite") as connection:
            providers = {row[0] for row in connection.execute(
                "SELECT provider FROM screening_queue_provenance WHERE task_id=?", (versioned[0]["task_id"],)
            )}
        self.assertEqual({"PUBMED", "EUROPE_PMC"}, providers)

    def test_identity_queue_allows_only_identity_actions(self) -> None:
        staging_db, reconciliation_dir, _ = self.build()
        report = prepare_review_queues(staging_db=staging_db, reconciliation_dir=reconciliation_dir)
        queue_dir = reconciliation_dir / "review_queues" / f"QUEUE-{report['fingerprint'][:16].upper()}"
        with (queue_dir / "identity_review_queue.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(report["identity_components"], len(rows))
        self.assertTrue(all(row["allowed_actions"].split(" | ") == list(IDENTITY_ACTIONS) for row in rows))
        self.assertTrue(all(not row["human_action"] for row in rows))
        self.assertNotIn("INCLUDE", rows[0]["allowed_actions"])
        self.assertNotIn("EXCLUDE", rows[0]["allowed_actions"])

    def test_accepted_three_queue_partition_is_exactly_3004(self) -> None:
        validate_screening_counts(ACCEPTED_SCREENING_COUNTS, ACCEPTED_SCREENING_COUNTS)
        self.assertEqual(3004, sum(ACCEPTED_SCREENING_COUNTS.values()))
        with self.assertRaises(ValueError):
            validate_screening_counts({**ACCEPTED_SCREENING_COUNTS, "RAPID_CONFIRMATION": 2199}, ACCEPTED_SCREENING_COUNTS)


if __name__ == "__main__":
    unittest.main()
