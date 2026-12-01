"""Real Tk widget/worker regression tests using synthetic reviews only."""
import os
import gc
import hashlib
import inspect
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

for key, folder in (("TCL_LIBRARY", "tcl8.6"), ("TK_LIBRARY", "tk8.6")):
    os.environ.setdefault(key, str(Path(sys.base_prefix) / "tcl" / folder))

from app.ui import MIRIPSApp
from app.results_ui import ResultsView
from app.fulltext import RetrievalResult
from app.evidence import FIELDS,assets_folder,TRACE_NAME
from app.historical_corpus import CorpusSpec, EvidenceSpec
from app.widgets import ArticlePanel
import test_audit
from types import SimpleNamespace


class ResultsLayoutRegressionTests(unittest.TestCase):
    def test_results_layout_has_no_self_resizing_configure_callback(self):
        source = inspect.getsource(ResultsView)
        self.assertNotIn('self.status.bind("<Configure>"', source)
        self.assertNotIn("def resize_status", source)
        self.assertNotIn(".update(", source)


class UIAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.startup_warning_patch = patch("app.ui.messagebox.showwarning")
        cls.startup_warning = cls.startup_warning_patch.start()
        cls.evidence_error_patch = patch("app.evidence_ui.messagebox.showerror")
        cls.evidence_error = cls.evidence_error_patch.start()
        cls.shared_app = None

    @classmethod
    def tearDownClass(cls):
        if cls.shared_app is not None:
            for callback in cls.shared_app.tk.call("after", "info"):
                cls.shared_app.tk.call("after", "cancel", callback)
            cls.shared_app.destroy()
            cls.shared_app = None
        cls.evidence_error_patch.stop()
        cls.startup_warning_patch.stop()
        gc.collect()

    def setUp(self):
        self.fixture = test_audit.AuditTests()
        self.fixture.setUp()
        self.startup_warning.reset_mock()
        self.evidence_error.reset_mock()
        if self.shared_app is None:
            type(self).shared_app = MIRIPSApp(initial_project=self.fixture.project.folder)
        else:
            self.shared_app.open_project(self.fixture.project.folder)
        self.app = self.shared_app
        self.app.withdraw()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not self.app._startup_finished:
            self.app.update()
            time.sleep(.015)
        self.assertTrue(self.app._startup_finished, "Startup callback did not finish")
        self.errors = []
        self.app.report_callback_exception = lambda typ, value, tb: self.errors.append(str(value))

    def tearDown(self):
        for window in self.app._evidence_windows.values():
            if window.winfo_exists():
                window.destroy()
        self.app._evidence_windows.clear()
        self.fixture.tearDown()
        self.assertEqual([], self.errors)
        self.fixture = None

    def pump_until(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not predicate():
            self.app.update()
            time.sleep(.015)
        self.assertTrue(predicate(), "Background operation did not finish")

    def test_missing_original_evidence_startup_update_warns_once_without_blocking(self):
        self.assertTrue(self.app._startup_finished)
        self.startup_warning.assert_called_once()
        self.app._show_original_evidence_notice()
        self.startup_warning.assert_called_once()

    def test_original_library_panel_uses_exact_corpus_metadata_without_placeholders(self):
        spec = CorpusSpec(hashlib.sha256(self.fixture.history.read_bytes()).hexdigest(), 2, 2)
        self.app.project.configure_screening_corpus(self.fixture.history, spec)
        with self.app.project.connection() as db:
            before_count = db.execute('SELECT COUNT(*) FROM historical_records').fetchone()[0]
            before_new_count = db.execute('SELECT COUNT(*) FROM records').fetchone()[0]
            db.execute(
                "UPDATE historical_records SET title='', abstract='', authors='', year='', "
                "journal='', doi='' WHERE pmid='99000001'"
            )
        record = next(
            row for row in self.app.project.list_records('historical')
            if row['pmid'] == '99000001'
        )
        panel = ArticlePanel(self.app)
        try:
            panel.grid(row=1, column=0, sticky='nsew')
            panel.show_record(record, 'fulltext_status')
            self.app.update()
            self.assertEqual('Synthetic serum microRNA alpha for gastric disease detection', panel.title.cget('text'))
            self.assertNotIn('Autores unavailables', panel.citation.cget('text'))
            self.assertNotIn('Revista unavailable', panel.citation.cget('text'))
            self.assertIn('Historical alpha', panel.abstract.get('1.0', 'end'))
            self.assertNotIn('Resumen unavailable', panel.abstract.get('1.0', 'end'))
            self.assertIn('ORIGINAL_MIRIPS_EVIDENCE', panel.identifiers.cget('text'))
            self.assertIn('HISTORICAL_SCREENING_CORPUS', panel.identifiers.cget('text'))
        finally:
            panel.destroy()
        with self.app.project.connection() as db:
            self.assertEqual(before_count, db.execute('SELECT COUNT(*) FROM historical_records').fetchone()[0])
            self.assertEqual(before_new_count, db.execute('SELECT COUNT(*) FROM records').fetchone()[0])

    @unittest.skipUnless((assets_folder()/TRACE_NAME).is_file(),'Optional private legacy extraction reference is not distributed')
    def test_all_pages_and_evidence_window_build(self):
        self.fixture.attach()
        for page in ("summary", "sources", "duplicates", "screening", "fulltext", "final", "review"):
            self.app.navigate(page)
            self.app.update()
        self.app._open_evidence(self.app.project.get_record(self.fixture.rid))
        window = self.app._evidence_windows[self.fixture.rid]
        window.withdraw()
        self.assertTrue(window.source.get("1.0", "end").startswith("[Results"))
        data = self.fixture.data()
        for key, _label, choices in FIELDS:
            value = data[key]
            if choices:
                value = next(label for label, code in choices.items() if code == value)
            window.values[key].set(value)
        window.location.set(data["source_location"])
        window.excerpt.insert("1.0", data["source_excerpt"])
        window.identity.set(data["identity_confirmed"])
        window.independence.set(data["independence_confirmed"])
        window.article_complete.set(data["article_complete"])
        window._save(False)
        self.evidence_error.assert_not_called()
        self.assertTrue(window.evidence_id)
        window.destroy()

    @unittest.skipUnless((assets_folder()/TRACE_NAME).is_file(),'Optional private legacy scoring assets are not distributed')
    def test_results_calculation_survives_navigation_and_renders(self):
        self.app.navigate("results")
        self.assertTrue(self.app._export_busy)
        self.app._start_results()  # A second click must not create another job.
        self.app.navigate("summary")
        self.pump_until(lambda: not self.app._export_busy, timeout=20)
        self.assertEqual("", self.app._analysis_error)
        self.assertEqual("ORIGINAL_ONLY", self.app._analysis_report["state"])
        self.app.navigate("results")
        self.pump_until(lambda: not self.app._export_busy, timeout=20)
        view = self.app.results_view
        self.assertEqual(248, len(view.tree.get_children()))
        view.query.set("miR-21")
        view.populate()
        self.assertGreater(len(view.tree.get_children()), 0)
        view.query.set("NO_SYNTHETIC_MATCH")
        view.populate()
        self.assertEqual(0, len(view.tree.get_children()))
        view.query.set("")
        view.view.set("Publication robustness")
        view.populate()
        self.assertEqual(248, len(view.tree.get_children()))

    def test_search_survives_navigation_and_cancel(self):
        self.app.navigate("sources")
        for key, variable in self.app.api_provider_vars.items():
            variable.set(key == "Europe PMC")
        entered, release = threading.Event(), threading.Event()
        calls = []

        def search(*args, **kwargs):
            calls.append(args[0])
            entered.set()
            release.wait(4)
            kwargs["progress"]("Synthetic delayed response")
            raise RuntimeError("Synthetic response")

        with patch("app.ui.search_and_save", side_effect=search):
            self.app._run_api_search()
            self.pump_until(entered.is_set)
            self.app.navigate("summary")
            self.app.navigate("sources")
            self.app._run_api_search()
            self.assertEqual("disabled", self.app.api_search_button.cget("state"))
            self.app._cancel_api_search()
            self.app.navigate("screening")
            release.set()
            self.pump_until(lambda: not self.app._api_busy)
        self.assertEqual(["Europe PMC"], calls)

    def test_background_retrieval_survives_navigation(self):
        self.app.project.save_screening_decision(self.fixture.rid, "INCLUDE", "Reviewer")
        with patch("app.background.retrieve_fulltext", return_value=RetrievalResult("NOT_FOUND", message="Synthetic no OA")):
            self.app._queue_fulltext(self.fixture.rid)
            self.app.navigate("sources")
            self.app.navigate("fulltext")
            self.pump_until(lambda: not self.app._fulltext_active)
        self.assertEqual("NOT_FOUND", self.app.project.get_record(self.fixture.rid)["fulltext_status"])

    def test_connection_error_callback_survives_dialog_close(self):
        self.app.navigate("sources")
        self.app._open_scopus_setup()
        import customtkinter as ctk
        button = ctk.CTkButton(self.app._scopus_setup_window)
        with patch("app.ui.test_scopus_connection", side_effect=RuntimeError("synthetic access error")), patch("app.ui.messagebox.showerror") as show:
            self.app._test_and_save_scopus("NOT_A_REAL_KEY", "", button)
            self.app._scopus_setup_window.destroy()
            self.pump_until(lambda: show.called)
            self.assertIn("synthetic access error", show.call_args[0][1])

    def confirm_exclusion(self, reason='NON_GASTRIC_CANCER'):
        dialog=self.app._decision_window
        selected=next(label for label, rid in dialog.reason_ids.items() if rid == reason)
        dialog.reason.set(selected)
        dialog.submit()
        self.app.update()

    def test_exclude_requires_explicit_reason_without_page_rebuild(self):
        second = self.fixture.root / "second.csv"
        second.write_text("PMID,Title,Authors,Publication Year,Journal/Book,DOI,Abstract\n99001002,Synthetic unrelated follow-up involving antibodies and sequencing,Test A,2026,Test Journal,10.9999/mirips.other,Second synthetic abstract\n", encoding="utf-8")
        self.fixture.prepare(second)
        self.app.navigate("screening")
        table, panel = self.app._review_widgets("screening")
        rid = panel.current_record["record_id"]
        original_rows = table.tree.get_children()
        next_id = table.next_pending(rid, "screening_status")
        self.assertIsNotNone(next_id)
        with patch.object(self.app, "navigate") as navigate, patch("app.ui.ReviewDialog") as dialog:
            self.app._save_screen(panel, "EXCLUDE")
            self.assertEqual('PENDING',self.app.project.get_record(rid)['screening_status'])
            self.confirm_exclusion()
            self.app.update()
            navigate.assert_not_called()
            dialog.assert_not_called()
        self.assertIs(table, self.app._review_widgets("screening")[0])
        self.assertIs(panel, self.app._review_widgets("screening")[1])
        self.assertEqual(original_rows, table.tree.get_children())
        saved = self.app.project.get_record(rid)
        self.assertEqual("EXCLUDE", saved["screening_status"])
        self.assertEqual("NON_GASTRIC_CANCER", saved["exclusion_reason"])
        self.assertEqual("EXCLUDED", table.tree.item(rid, "values")[0])
        if next_id:
            self.assertEqual(next_id, panel.current_record["record_id"])

    def test_review_remembers_selection_filter_and_stage(self):
        self.app.navigate("screening")
        table, panel = self.app._review_widgets("screening")
        table.search_entry.insert(0, "Synthetic")
        table._search(None)
        rows = table.tree.get_children()
        self.assertGreater(len(rows), 0)
        table.select_record(rows[-1])
        selected = rows[-1]
        self.app.navigate("summary")
        self.app.navigate("review")
        restored, panel = self.app._review_widgets("screening")
        self.assertEqual("screening", self.app.current_page)
        self.assertEqual("Synthetic", restored.search_entry.get())
        self.assertEqual(selected, panel.current_record["record_id"])
        self.app._remember_review_position()
        self.assertEqual(selected, self.app._review_checkpoint("screening")["record_id"])

    def test_double_click_does_not_exclude_the_next_article(self):
        second = self.fixture.root / "double-click.csv"
        second.write_text("PMID,Title,Authors,Publication Year,Journal/Book,DOI,Abstract\n99001003,Synthetic independent proteomics experiment and laboratory work,Test A,2026,Test Journal,10.9999/mirips.doubleclick,Second synthetic abstract\n", encoding="utf-8")
        self.fixture.prepare(second)
        self.app.navigate("screening")
        table, panel = self.app._review_widgets("screening")
        rid = panel.current_record["record_id"]
        next_id = table.next_pending(rid, "screening_status")
        self.assertIsNotNone(next_id)
        self.app._save_screen(panel, "EXCLUDE")
        self.app._save_screen(panel, "EXCLUDE")
        self.confirm_exclusion()
        with self.app.project.connection() as db:
            decisions = db.execute("SELECT record_id FROM activity WHERE event_type='SCREENING_DECISION'").fetchall()
        self.assertEqual([rid], [row[0] for row in decisions])
        self.assertEqual("PENDING", self.app.project.get_record(next_id)["screening_status"])

    def test_reopen_restores_article_without_opening_a_decision_dialog(self):
        self.app.navigate("screening")
        table, panel = self.app._review_widgets("screening")
        table.search_entry.insert(0, "99001001")
        table._search(None)
        rid = panel.current_record["record_id"]
        self.app._remember_review_position()
        spec = EvidenceSpec(hashlib.sha256(self.fixture.history.read_bytes()).hexdigest(), 2)
        self.app.project.configure_original_evidence(self.fixture.history, spec)
        with patch("app.ui.ReviewDialog") as dialog, patch("app.ui.KNOWN_MIRIPS_V1_RECORDS", 2):
            self.app.open_project(self.fixture.project.folder)
            self.pump_until(lambda: self.app._startup_finished)
            restored, panel = self.app._review_widgets("screening")
            self.assertEqual("screening", self.app.current_page)
            self.assertEqual("99001001", restored.search_entry.get())
            self.assertEqual(rid, panel.current_record["record_id"])
            dialog.assert_not_called()

    def test_existing_exclusion_reason_is_preserved_without_displaying_it(self):
        with self.app.project.connection() as db:
            db.execute("UPDATE records SET screening_status='EXCLUDE', exclusion_reason='Previous documented reason' WHERE record_id=?",(self.fixture.rid,))
        self.app.navigate("screening")
        table, panel = self.app._review_widgets("screening")
        self.assertEqual("", self.app.screen_decision_detail.cget("text"))
        self.app._save_screen(panel, "EXCLUDE")
        self.app._decision_window.submit()
        self.assertEqual("Previous documented reason", self.app.project.get_record(self.fixture.rid)["exclusion_reason"])

    def test_final_exclude_requires_reason_and_keeps_existing_notes(self):
        self.fixture.attach()
        self.app.project.save_review_note(self.fixture.rid, "final", "Synthetic existing note")
        self.app.navigate("final")
        table, panel = self.app._review_widgets("final")
        with patch.object(self.app, "navigate") as navigate, patch("app.ui.ReviewDialog") as dialog:
            self.app._save_final(panel, "EXCLUDE")
            self.confirm_exclusion('POPULATION')
            navigate.assert_not_called()
            dialog.assert_not_called()
        saved = self.app.project.get_record(self.fixture.rid)
        self.assertEqual("EXCLUDE", saved["final_status"])
        self.assertEqual("POPULATION", saved["final_exclusion_reason"])
        self.assertEqual("Synthetic existing note", saved["final_comment"])

    def test_selection_notifies_reading_pane_only_once(self):
        self.app.navigate("screening")
        table, panel = self.app._review_widgets("screening")
        rid = table.tree.get_children()[0]
        table._last_notified = None
        with patch.object(table, "on_select") as selected:
            table.select_record(rid)
            self.app.update()
            selected.assert_called_once_with(rid)

    def test_empty_search_clears_article_and_cannot_exclude_old_selection(self):
        self.app.navigate("screening")
        table, panel = self.app._review_widgets("screening")
        table.search_entry.insert(0, "NO_SYNTHETIC_MATCH_123")
        table._search(None)
        self.assertIsNone(panel.current_record)
        with patch.object(self.app.project, "save_screening_decision") as save:
            self.app._save_screen(panel, "EXCLUDE")
            save.assert_not_called()

    def test_duplicate_pair_screen_shows_both_actual_titles(self):
        from test_workflow import SCOPUS
        path = self.fixture.root / "scopus.csv"
        path.write_text(SCOPUS, encoding="utf-8")
        self.fixture.prepare(path)
        self.app.navigate("duplicates")
        self.app.update()
        view = self.app.duplicate_view
        self.assertIn("pilot studies", view.current_record["title"])
        self.assertIn("pilot study", view.candidate["title"])
        self.assertEqual("normal", view.same_button.cget("state"))
        self.assertTrue(any("99000002" in label.cget("text") for label in view.wrap_labels))
        for label in view.wrap_labels:
            # Native Tk wrap length must fit the allocated physical width even
            # when Windows or CTk use a non-100% display scale.
            self.assertLessEqual(float(label._label.cget("wraplength")), label.winfo_width())
        view.search.insert(0, "NO_SUCH_ARTICLE")
        view.filter()
        self.assertIsNone(view.current_record)
        self.assertEqual("disabled", view.same_button.cget("state"))


if __name__ == "__main__":
    unittest.main()
