"""Scientific regression tests; all new records are synthetic and temporary."""
import json
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app import results, evidence
from app.analysis_pipeline import analysis_assets, run_pipeline, canonical_hash
from app.mirips_core.io import read_csv
from app.extended_core.geographic_robustness import _configuration, _geographic_class, LATAM_COUNTRIES
import test_audit


class ComparisonUnitTests(unittest.TestCase):
    def test_missing_updated_is_not_a_zero_or_a_change(self):
        base = {key: [{"canonical_miRNA": "miR-1", "MIRIPS_TOTAL": "0"}] for key in ("MAIN", "HIGH_CONFIDENCE")}
        row = results.compare(base, None)["MAIN"][0]
        self.assertEqual({}, row["after"])
        self.assertEqual([], row["changed"])
        self.assertEqual("Original", row["state"])

    def test_unknown_country_is_not_an_extra_continent(self):
        self.assertEqual("UNRESOLVED", _configuration({"CHINA", "UNKNOWN COUNTRY"})[1])
        self.assertEqual("LATIN_AMERICA", _configuration({"BRAZIL"})[1])
        self.assertIn("BRAZIL", LATAM_COUNTRIES)


@unittest.skipUnless((analysis_assets() / "reference").is_dir(), "Local research assets are not distributed in Git")
class FullAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_audit.AuditTests()
        self.fixture.setUp()
        self.project = self.fixture.project

    def tearDown(self):
        self.fixture.tearDown()

    def confirm(self, **changes):
        self.fixture.attach()
        return evidence.save_evidence(self.project, self.fixture.rid, self.fixture.data(**changes), "Synthetic reviewer", True)

    def test_all_30_originals_reproduced_without_source_changes(self):
        reference = analysis_assets()
        before = {str(p): canonical_hash(p) for p in reference.rglob("*") if p.is_file()}
        report = results.calculate(self.project)
        self.assertEqual("ORIGINAL_ONLY", report["state"])
        self.assertEqual(30, len(report["files"]["original"]))
        self.assertEqual(248, len(report["comparison"]["MAIN"]))
        self.assertTrue(all(not r["after"] for r in report["comparison"]["MAIN"]))
        self.assertEqual(before, {str(p): canonical_hash(Path(p)) for p in before})
        self.assertFalse(results.load_latest(self.project)["stale"])

    def test_new_evidence_changes_results_and_keeps_original(self):
        self.confirm(COUNTRIES_EFFECTIVE_FOR_SCORE="MEXICO", SITE_EFFECTIVE_FOR_SCORE="SYNTHETIC_SITE")
        report = results.calculate(self.project)
        self.assertEqual("READY", report["state"])
        self.assertEqual(30, len(report["files"]["actualizado"]))
        row = next(r for r in report["comparison"]["MAIN"] if r["miRNA"] == "miR-21")
        self.assertIn("MIRIPS_TOTAL", row["changed"])
        self.assertEqual(int(row["before"]["K_SUPPORT_PUBLICATIONS"]) + 1, int(row["after"]["K_SUPPORT_PUBLICATIONS"]))
        hc = next(r for r in report["comparison"]["HIGH_CONFIDENCE"] if r["miRNA"] == "miR-21")
        self.assertEqual(hc["before"]["MIRIPS_TOTAL"], hc["after"]["MIRIPS_TOTAL"])
        destination = results.export_zip(self.project, report, self.fixture.root / "analysis.zip")
        with zipfile.ZipFile(destination) as archive:
            self.assertEqual(30, len([n for n in archive.namelist() if n.startswith("original/")]))
            self.assertEqual(30, len([n for n in archive.namelist() if n.startswith("actualizado/")]))
            self.assertFalse(any(n.endswith((".pdf", ".db")) for n in archive.namelist()))
        with self.assertRaises(FileExistsError):
            results.export_zip(self.project, report, destination)

    def test_new_mirna_without_hc_and_missing_data_are_explicit(self):
        self.confirm(canonical_miRNA="miR-99999", N_EFF="NA")
        report = results.calculate(self.project)
        row = next(r for r in report["comparison"]["MAIN"] if r["miRNA"] == "miR-99999")
        self.assertEqual("Nuevo", row["state"])
        self.assertEqual({}, row["before"])
        self.assertEqual("NOT_EVALUABLE_MISSING_DATA", row["after"]["LOPO_STRUCTURAL_ROBUSTNESS"])
        self.assertNotIn("miR-99999", [r["miRNA"] for r in report["comparison"]["HIGH_CONFIDENCE"]])
        root = Path(report["folder"]) / "actualizado" / "manuscript"
        comparison = read_csv(root / "MIRIPS_MANUSCRIPT_SUPPLEMENT_MAIN_HC_COMPARISON_v1.csv")
        new = next(r for r in comparison if r["canonical_miRNA"] == "miR-99999")
        self.assertEqual("", new["HC_MIRIPS"])
        self.assertEqual("NO_HC_EVIDENCE", new["SEMANTIC_DIFFERENCE"])
        manifest = read_csv(root / "MIRIPS_MANUSCRIPT_FIGURE_TABLE_MANIFEST_v1.csv")
        self.assertEqual("249", next(r for r in manifest if r["ARTIFACT_ID"] == "SUPPLEMENT_MASTER")["ROW_COUNT"])

    def test_included_but_unextracted_blocks_updated_not_original(self):
        self.fixture.attach()
        report = results.calculate(self.project)
        self.assertEqual("PENDING_EXTRACTION", report["state"])
        self.assertEqual(1, len(report["pending"]))
        self.assertNotIn("actualizado", report["files"])
        self.assertEqual(248, len(report["comparison"]["MAIN"]))

    def test_changes_make_cache_stale_and_block_zip(self):
        report = results.calculate(self.project)
        self.fixture.attach()
        self.assertTrue(results.load_latest(self.project)["stale"])
        with self.assertRaisesRegex(ValueError, "Stale results"):
            results.export_zip(self.project, report, self.fixture.root / "stale.zip")

    def test_concurrent_change_does_not_publish_a_result(self):
        with patch("app.results.input_fingerprint", side_effect=["before", "after"]):
            with self.assertRaisesRegex(ValueError, "Project changed"):
                results.calculate(self.project)
        self.assertIsNone(results.load_latest(self.project))

    def test_tampered_result_is_not_exported(self):
        report = results.calculate(self.project)
        path = Path(report["folder"]) / report["files"]["original"][0]
        path.write_text("CORRUPTED SYNTHETIC TEST", encoding="utf-8")
        self.assertTrue(results.load_latest(self.project)["stale"])
        destination = self.fixture.root / "bad.zip"
        with self.assertRaisesRegex(ValueError, "Analysis file changed"):
            results.export_zip(self.project, report, destination)
        self.assertFalse(destination.exists())
