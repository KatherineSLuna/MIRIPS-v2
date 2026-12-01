from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.global_staging import NORMALIZED_FIELDS, SourceExport, build_global_staging


class GlobalStagingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.history = self.root / "historical.csv"
        with self.history.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["PMID", "Título", "Año", "Revista", "DOI", "PMCID", "Autores", "Resumen"])
            writer.writeheader()
            for index in range(2299):
                writer.writerow({
                    "PMID": str(99000001 + index), "Título": f"Historical article {index}",
                    "Año": "2020", "Revista": "Historical Journal",
                    "DOI": f"10.9999/historical.{index}", "PMCID": f"PMC{8800000 + index}",
                    "Autores": "History A; Archive B", "Resumen": "Previously screened",
                })
        self.productive = self.root / "mirips_review.db"
        self.productive.write_bytes(b"PRODUCTIVE-DB-MUST-NOT-CHANGE")
        self.productive_hash = hashlib.sha256(self.productive.read_bytes()).hexdigest()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _row(self, provider: str, source_id: str, title: str, *, pmid: str = "", doi: str = "",
             pmcid: str = "", internal: str = "", status: str = "PEER_REVIEWED",
             authors: str = "Rivera A; Chen B", year: str = "2025") -> dict[str, str]:
        return {
            "Provider": provider, "Internal Source": internal or provider,
            "Source Record ID": source_id, "PMID": pmid, "PMCID": pmcid, "DOI": doi,
            "Title": title, "Abstract": "Human serum microRNA measured by qRT-PCR for gastric cancer diagnosis with ROC AUC.",
            "Authors": authors, "Year": year, "Journal": "Clinical Journal",
            "Publication Types": "Preprint" if status == "PREPRINT" else "Journal Article",
            "URL": "", "Publication Status": status, "First Publication Date": year + "-01-01",
            "Raw Metadata JSON": json.dumps({"source": internal or provider}),
        }

    def _write(self, provider: str, rows: list[dict[str, str]], name: str | None = None) -> SourceExport:
        path = self.root / (name or provider.lower() + ".csv")
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=NORMALIZED_FIELDS)
            writer.writeheader(); writer.writerows(rows)
        return SourceExport(provider, path, f"QUERY {provider}", f"https://example.test/{provider}", expected_count=len(rows), supplementary=provider == "EUROPE_PMC")

    def _exports(self) -> list[SourceExport]:
        shared = "A five-database serum microRNA diagnostic study in gastric cancer"
        final = "Circulating exosomal microRNA panel for gastric cancer diagnosis"
        two_preprints = "Blood microRNAs as diagnostic markers of gastric cancer"
        possible_a = "Plasma microRNA signature for early gastric cancer detection in patients"
        possible_b = "Plasma microRNA signature for early gastric cancer detection among patients"
        return [
            self._write("PUBMED", [
                self._row("PUBMED", "99000001", "Historical article 0", pmid="99000001", doi="10.9999/historical.0", pmcid="PMC8800000", internal="MED"),
                self._row("PUBMED", "99010000", shared, pmid="99010000", doi="10.9999/shared"),
                self._row("PUBMED", "99010000", shared, pmid="99010000", doi="10.9999/shared"),
                self._row("PUBMED", "99020000", final, pmid="99020000", doi="10.9999/final"),
            ]),
            self._write("EMBASE", [self._row("EMBASE", "E1", shared, pmid="99010000", doi="10.9999/shared")]),
            self._write("SCOPUS", [self._row("SCOPUS", "2-s2.0-1", shared, pmid="99010000", doi="10.9999/shared")]),
            self._write("WOS", [self._row("WOS", "WOS:1", shared, pmid="99010000", doi="10.9999/shared")], "wos_final_0001-0001.csv"),
            self._write("EUROPE_PMC", [
                self._row("EUROPE_PMC", "MED-H", "Historical article 0", pmid="99000001", doi="10.9999/historical.0", pmcid="PMC8800000", internal="MED"),
                self._row("EUROPE_PMC", "MED-F", shared, pmid="99010000", doi="10.9999/shared", internal="MED"),
                self._row("EUROPE_PMC", "PPR-FINAL", final, doi="10.9999/preprint", internal="PPR", status="PREPRINT", year="2024"),
                self._row("EUROPE_PMC", "PPR-A", two_preprints, doi="10.9999/pre-a", internal="PPR", status="PREPRINT", year="2023"),
                self._row("EUROPE_PMC", "PPR-B", two_preprints, doi="10.9999/pre-b", internal="PPR", status="PREPRINT", year="2024"),
                self._row("EUROPE_PMC", "PPR-C", possible_a, doi="10.9999/pre-c", internal="PPR", status="PREPRINT"),
                self._row("EUROPE_PMC", "PPR-D", possible_b, doi="10.9999/pre-d", internal="PPR", status="PREPRINT"),
            ]),
        ]

    def test_isolated_staging_preserves_provenance_versions_and_history(self) -> None:
        exports = self._exports(); root = self.root / "isolated-staging"
        report = build_global_staging(historical_path=self.history, exports=exports, staging_root=root)
        db = Path(report["staging_directory"]) / "staging.sqlite"
        self.assertTrue(db.is_file())
        self.assertEqual(0, report["promoted_to_screening"])
        self.assertEqual(1, report["units_by_source_count"]["5"])
        self.assertGreaterEqual(report["multiple_publication_versions"], 2)
        self.assertGreaterEqual(report["possible_version_matches"], 1)
        self.assertEqual(self.productive_hash, hashlib.sha256(self.productive.read_bytes()).hexdigest())
        with sqlite3.connect(db) as connection:
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM promotions").fetchone()[0])
            self.assertEqual(7, connection.execute("SELECT COUNT(*) FROM source_occurrences WHERE provider='EUROPE_PMC'").fetchone()[0])
            self.assertEqual(2, connection.execute("SELECT COUNT(*) FROM source_occurrences WHERE provider='PUBMED' AND source_record_id='99010000'").fetchone()[0])
            source = connection.execute("SELECT internal_source,pmcid,publication_status FROM source_occurrences WHERE source_record_id='MED-H'").fetchone()
            self.assertEqual(("MED", "PMC8800000", "PEER_REVIEWED"), source)
            self.assertEqual(1, connection.execute("SELECT COUNT(*) FROM scientific_units WHERE historical_status='ALREADY_SCREENED_HISTORICAL'").fetchone()[0])
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM scientific_units WHERE historical_status='ALREADY_SCREENED_HISTORICAL' AND prescreen_status!='NOT_APPLICABLE'").fetchone()[0])
            unit_for = lambda source_id: connection.execute("""
                SELECT suv.unit_id FROM scientific_unit_versions suv
                JOIN version_occurrences vo ON vo.version_id=suv.version_id
                JOIN source_occurrences so ON so.occurrence_id=vo.occurrence_id
                WHERE so.source_record_id=? LIMIT 1
            """, (source_id,)).fetchone()[0]
            self.assertEqual(unit_for("PPR-A"), unit_for("PPR-B"))
            self.assertNotEqual(unit_for("PPR-C"), unit_for("PPR-D"))
            self.assertEqual(1, connection.execute(
                "SELECT COUNT(*) FROM identity_issues WHERE issue_type='POSSIBLE_VERSION_MATCH'"
            ).fetchone()[0])
            shared_unit = unit_for("99010000")
            self.assertEqual(5, connection.execute(
                "SELECT COUNT(*) FROM unit_sources WHERE unit_id=?", (shared_unit,)
            ).fetchone()[0])
            preferred = connection.execute("""
                SELECT so.publication_status FROM scientific_units su
                JOIN publication_versions pv ON pv.version_id=su.preferred_version_id
                JOIN source_occurrences so ON so.occurrence_id=pv.preferred_occurrence_id
                WHERE su.unit_id IN (
                  SELECT suv.unit_id FROM scientific_unit_versions suv
                  JOIN version_occurrences vo ON vo.version_id=suv.version_id
                  JOIN source_occurrences x ON x.occurrence_id=vo.occurrence_id
                  WHERE x.source_record_id='PPR-FINAL')
            """).fetchone()[0]
            self.assertEqual("PEER_REVIEWED", preferred)

    def test_same_inputs_are_idempotent_and_wos_final_is_the_only_wos_export(self) -> None:
        exports = self._exports(); root = self.root / "staging"
        first = build_global_staging(historical_path=self.history, exports=exports, staging_root=root)
        db = Path(first["staging_directory"]) / "staging.sqlite"
        before = hashlib.sha256(db.read_bytes()).hexdigest()
        second = build_global_staging(historical_path=self.history, exports=exports, staging_root=root)
        self.assertEqual(first, second)
        self.assertEqual(before, hashlib.sha256(db.read_bytes()).hexdigest())
        manifest = json.loads((Path(first["staging_directory"]) / "manifest.json").read_text())
        wos = next(source for source in manifest["sources"] if source["provider"] == "WOS")
        self.assertTrue(Path(wos["path"]).name.startswith("wos_final_"))
        self.assertNotIn("wos_mirips", json.dumps(manifest))


if __name__ == "__main__":
    unittest.main()
