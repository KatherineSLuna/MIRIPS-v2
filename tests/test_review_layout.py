"""Mapped-window regression: withdrawn Tk windows do not exercise layout loops."""
import subprocess
import sys
import unittest
from pathlib import Path


class ReviewLayoutTests(unittest.TestCase):
    def test_titles_do_not_resize_panes_or_starve_the_event_loop(self):
        # A separate process makes a regression fail within a bounded timeout,
        # even when an endless Configure/wrap feedback loop starves Tk events.
        script = r'''
import os, sys, time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path("tests").resolve()))
for key, folder in (("TCL_LIBRARY", "tcl8.6"), ("TK_LIBRARY", "tk8.6")):
    os.environ.setdefault(key, str(Path(sys.base_prefix) / "tcl" / folder))
from test_audit import AuditTests
from app.ui import MIRIPSApp
fixture = AuditTests()
fixture.setUp()
warning_patch = patch("app.ui.messagebox.showwarning")
warning = warning_patch.start()
app = MIRIPSApp(initial_project=fixture.project.folder)
app.geometry("1180x760")
errors = []
app.report_callback_exception = lambda typ, value, tb: errors.append(str(value))
try:
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not app._startup_finished:
        app.update()
        time.sleep(.015)
    assert app._startup_finished, "Startup callback did not finish"
    fixture.attach()
    for stage in ("screening", "final"):
        app.navigate(stage)
        app.update()
        table, panel = app._review_widgets(stage)
        initial = (table.winfo_width(), panel.winfo_width())
        for title in ("PRUEBA: biomarcadores en muestras de suero",
                      "PRUEBA: análisis independiente de cohortes",
                      "High-Throughput Sequencing of miRNAs Reveals a Tissue Signature in Gastric Cancer and Suggests Novel Potential Biomarkers.",
                      "Short title") * 4:
            record = dict(panel.current_record, title=title)
            panel.show_record(record, "screening_status" if stage == "screening" else "final_status")
            app.update()
            assert initial == (table.winfo_width(), panel.winfo_width()), "Article changed pane widths"
        assert panel.title.winfo_height() < panel.winfo_height()
    assert not errors, errors
    assert warning.call_count == 1, warning.call_count
    print("MAPPED_LAYOUT_OK")
finally:
    for callback in app.tk.call("after", "info"):
        app.tk.call("after", "cancel", callback)
    app.destroy()
    warning_patch.stop()
    fixture.tearDown()
'''
        result = subprocess.run([sys.executable, "-c", script],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=25)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("MAPPED_LAYOUT_OK", result.stdout)
