from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from app.importer import SourceSpec, prepare_initial_import
from app.project import ReviewProject, SCHEMA_VERSION


HISTORICAL = """PMID,Título,Año,Revista,DOI,Autores,Resumen,Estado texto completo
99000001,Synthetic serum microRNA alpha for gastric disease detection,2024,Synthetic Biomarker Journal,10.9999/mirips.synthetic.alpha,Rivera A; Chen B,Historical alpha,obtenido
99000002,Synthetic plasma microRNA beta pilot study,2023,Example Clinical Journal,10.9999/mirips.synthetic.beta,Garcia C; Smith D,Historical beta,unavailable
"""

PUBMED = """PMID,Title,Authors,Publication Year,Journal/Book,DOI,Abstract
99000001,Synthetic serum microRNA alpha for gastric disease detection,Rivera A; Chen B,2024,Synthetic Biomarker Journal,10.9999/mirips.synthetic.alpha,Already screened
99001001,Synthetic circulating microRNA delta diagnostic cohort,Nguyen G; Rossi H,2026,New Synthetic Journal,10.9999/mirips.synthetic.delta,New abstract
"""

SCOPUS = """PubMed ID,Document Title,Authors,Year,Source title,DOI,Abstract,EID
,Synthetic plasma microRNA beta pilot studies,Garcia C; Smith D,2023,Example Clinical Journal,,Ambiguous title,2-s2.0-SYNTHETIC002
"""


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.history = self.root / "historical.csv"
        self.pubmed = self.root / "pubmed.csv"
        self.scopus = self.root / "scopus.csv"
        self.history.write_text(HISTORICAL, encoding="utf-8")
        self.pubmed.write_text(PUBMED, encoding="utf-8")
        self.scopus.write_text(SCOPUS, encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _prepare(self):
        return prepare_initial_import(
            self.history,
            [
                SourceSpec("PubMed", self.pubmed, "2026-09-20", "2026-09-21"),
                SourceSpec("Scopus", self.scopus, "2026-09-20", "2026-09-21"),
            ],
            expected_historical_count=2,
        )

    def test_import_preserves_history_and_routes_new_records(self) -> None:
        historical, results, imports, summary = self._prepare()
        self.assertEqual(2, len(historical))
        self.assertTrue(
            all(
                row["historical_status"] == "PREVIOUSLY_SCREENED_NOT_RESCREENED"
                for row in historical
            )
        )
        self.assertEqual(1, summary["ALREADY_SCREENED"])
        self.assertEqual(1, summary["POSSIBLE_DUPLICATE"])
        self.assertEqual(1, summary["NEW_RECORD"])
        self.assertEqual(1, summary["historical_rescue_suggested"])
        self.assertEqual(2, len(imports))
        self.assertEqual(
            {"ALREADY_SCREENED", "POSSIBLE_DUPLICATE", "NEW_RECORD"},
            {row["duplicate_status"] for row in results},
        )

    def test_review_state_is_resumable_and_exportable(self) -> None:
        project = ReviewProject.create(self.root / "project", "Prueba MIRIPS", "Dra. Test")
        project.replace_initial_import(*self._prepare())

        with project.connection() as connection:
            self.assertEqual(
                2,
                connection.execute("SELECT COUNT(*) FROM historical_records").fetchone()[0],
            )
            self.assertEqual(
                0,
                connection.execute(
                    "SELECT COUNT(*) FROM records WHERE historical_origin = 1"
                ).fetchone()[0],
            )

        historical_rescue = next(
            record for record in project.list_records("historical")
            if record["fulltext_status"] == "TO_RESCUE"
        )
        self.assertEqual("", historical_rescue["screening_status"])
        with self.assertRaisesRegex(ValueError, "read-only"):
            project.save_screening_decision(
                historical_rescue["record_id"], "INCLUDE", "Dra. Test"
            )

        possible = project.list_records("possible_duplicates")[0]
        project.resolve_duplicate(possible["record_id"], "TREAT_AS_NEW", "Revisión manual")

        new_records = project.list_records("screening")
        self.assertEqual(2, len(new_records))
        first = new_records[0]
        project.save_screening_decision(first["record_id"], "INCLUDE", "Dra. Test")
        project.update_fulltext(first["record_id"], "OBTAINED", source="Biblioteca UDG")
        project.save_final_decision(first["record_id"], "INCLUDE", "Dra. Test")

        self.assertEqual(1, project.dashboard_stats()["final_include"])
        self.assertTrue(all(not int(row["historical_origin"]) for row in project.list_records("final_review")))
        exported = project.export_all(self.root / "export")
        self.assertGreaterEqual(len(exported), 9)
        destination = exported[0].parent
        self.assertTrue((destination / "indice_historico_solo_lectura.csv").is_file())
        self.assertTrue((destination / "registros_nuevos.csv").is_file())
        self.assertTrue((destination / "resumen_prisma.json").is_file())
        self.assertTrue(project.backup().is_file())

        with project.connection() as connection:
            schema_version = connection.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).fetchone()[0]
        self.assertEqual(SCHEMA_VERSION, schema_version)

    def test_repeated_batches_preserve_decisions_and_refresh_working_csv(self) -> None:
        project = ReviewProject.create(self.root / "project", "Prueba MIRIPS")
        project.append_search_batch(*self._prepare())

        record = project.list_records("screening")[0]
        record_id = str(record["record_id"])
        project.save_screening_decision(record_id, "INCLUDE", "Dra. Test")

        project.append_search_batch(*self._prepare())
        refreshed = project.get_record(record_id)
        self.assertIsNotNone(refreshed)
        self.assertEqual("INCLUDE", refreshed["screening_status"])
        self.assertGreaterEqual(int(refreshed["raw_record_count"]), 2)

        working_csv = self.root / "project" / "exports" / "estado_actual_screening.csv"
        self.assertTrue(working_csv.is_file())
        with working_csv.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(3, len(rows))
        self.assertNotIn("99000002", {row["pmid"] for row in rows})

        project.archive_new_record(record_id, "No mostrar por ahora")
        self.assertFalse(any(row["record_id"] == record_id for row in project.list_records("screening")))
        self.assertEqual(1, project.dashboard_stats()["archived"])
        with working_csv.open(encoding="utf-8-sig", newline="") as handle:
            archived_rows = list(csv.DictReader(handle))
        archived = next(row for row in archived_rows if row["record_id"] == record_id)
        self.assertEqual("1", archived["archived"])
        self.assertEqual("No mostrar por ahora", archived["archived_reason"])

        project.restore_new_record(record_id)
        self.assertTrue(any(row["record_id"] == record_id for row in project.list_records("screening")))
        self.assertEqual(0, project.dashboard_stats()["archived"])

    def test_private_mirips_library_is_not_a_bundled_asset(self) -> None:
        asset = Path(__file__).resolve().parents[1] / "assets" / "mirips_v1_known_articles.csv"
        self.assertFalse(asset.exists())

    def test_exclusions_require_a_reason_and_keep_the_decision(self) -> None:
        project = ReviewProject.create(self.root / "project", "Prueba MIRIPS")
        project.replace_initial_import(*self._prepare())
        record = project.list_records("screening")[0]
        with self.assertRaises(ValueError):
            project.save_screening_decision(record["record_id"], "EXCLUDE", "Revisora")
        project.save_screening_decision(record["record_id"], "EXCLUDE", "Revisora", "POPULATION")
        saved = project.get_record(record["record_id"])
        self.assertEqual("EXCLUDE", saved["screening_status"])
        self.assertEqual("POPULATION", saved["exclusion_reason"])
        self.assertEqual("Revisora", saved["screening_reviewer"])
        with project.connection() as db:
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM activity WHERE event_type='SCREENING_DECISION' AND record_id=?", (record["record_id"],)).fetchone()[0])

    def test_real_run_rejects_an_incomplete_historical_index(self) -> None:
        with self.assertRaisesRegex(ValueError, "expected 2,299"):
            prepare_initial_import(
                self.history,
                [SourceSpec("PubMed", self.pubmed)],
                expected_historical_count=2299,
            )

    def test_truncated_api_download_cannot_start_screening(self) -> None:
        with self.assertRaisesRegex(ValueError, "incomplete"):
            prepare_initial_import(
                self.history,
                [
                    SourceSpec(
                        "PubMed",
                        self.pubmed,
                        retrieval_method="API",
                        total_available=20,
                    )
                ],
                expected_historical_count=2,
            )


if __name__ == "__main__":
    unittest.main()
