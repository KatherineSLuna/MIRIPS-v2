"""One results workspace, not a tab for every analytical CSV."""
from __future__ import annotations

import threading
import gc
import os
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.font import Font

import customtkinter as ctk

from . import results
from .mirips_core.io import read_csv
from .mirips_core.reference import GOLDEN_OUTPUTS
from .theme import COLORS, font
from .widgets import primary_button, quiet_button

VIEWS = {
    'Legacy MIRIPS': "MIRIPS_TOTAL",
    'Publication support': "PUBLICATION_ADJUSTED_MIRIPS",
    'Geographic coverage': "GEOGRAPHIC_ROBUSTNESS_CLASS",
    'Publication robustness': "LOPO_STRUCTURAL_ROBUSTNESS",
    'Robustness selection': "CORE_ROBUST_CLINICAL_SHORTLIST",
}
LABELS = {
    "YES": 'Yes', "NO": "No", "NA": 'Unavailable', "ROBUST": 'Robust',
    "MODERATE": 'Moderate', "FRAGILE": 'Fragile', "NOT_EVALUABLE_MISSING_DATA": 'Missing data',
    "INCOMPLETE_GEOGRAPHY": 'Missing geography', "SINGLE_PUBLICATION": 'One report',
    "TWO_PUBLICATIONS_ONLY": 'Two reports', "ASIA_CONCENTRATED": 'Asia-concentrated',
    "BROAD_CROSS_CONTINENT": 'Broad coverage', "BROAD_BUT_ASIA_DOMINANT": 'Broad; Asia-dominant',
    "CROSS_CONTINENT_LIMITED": 'Limited coverage', "NO_SUPPORT_PUBLICATION": 'No support',
    "NON_ASIA_REGIONAL_SUPPORT": 'Non-Asia support',
}
MENU_STYLE = dict(fg_color=COLORS["surface_alt"], button_color=COLORS["surface_alt"],
    button_hover_color=COLORS["teal_soft"], text_color=COLORS["ink"],
    dropdown_fg_color=COLORS["surface"], dropdown_hover_color=COLORS["teal_soft"],
    dropdown_text_color=COLORS["ink"])
TABLE_TITLES = dict(zip(GOLDEN_OUTPUTS, (
    'Score · main', 'Score · high confidence', 'Components', 'Score changes',
    'Publications · main', 'Publications · high confidence', 'Main / high confidence', 'Support changes',
    'Geography · main', 'Geography · high confidence', 'Mexico / Latin America', 'Geographic changes',
    'LOPO · main', 'LOPO · high confidence', 'Publication removal detail', 'Robustness changes',
    'Integration · main', 'Integration · high confidence', 'Robustness selection', 'Integration audit',
    'Ranking', 'Publication sensitivity', 'Robustness profiles',
    'Legacy rules', 'Top 20', 'Profiles',
    'All candidates', 'Main and high confidence', 'Table sources', 'Table audit',
)))


def display(value):
    value = str(value) if value is not None else ""
    return LABELS.get(value, value or "—")


def delta(before, after):
    if before in ("", None, "NA") or after in ("", None, "NA"):
        return "—"
    try:
        value = float(after) - float(before)
        return f"{value:+g}" if value else "0"
    except (TypeError, ValueError):
        return 'Unchanged' if before == after else 'Changed'


class ResultsWork:
    def _hold_results_gc(self):
        # Tk fonts/variables in destroyed CTk widget cycles have Tk finalizers.
        # Automatic collection in a numeric worker would call Tcl off-thread.
        # Keep collection on the UI thread during this bounded operation.
        self._results_gc_enabled = gc.isenabled()
        gc.disable()
        gc.collect()

    def _release_results_gc(self):
        gc.collect()
        if getattr(self, "_results_gc_enabled", False):
            gc.enable()
        self._results_gc_enabled = False

    def _results_page(self):
        if self.is_demo:
            from .demo_charts import DemoCharts
            host=self._page('Results — demonstration','Fictional visual preview; no scoring is performed.')
            host.grid_columnconfigure(0,weight=1);host.grid_rowconfigure(0,weight=1)
            self.demo_charts=DemoCharts(host,initial='Results');self.demo_charts.grid(row=0,column=0,sticky='nsew')
            return
        host = self._page('Results', 'Legacy engine: does not reproduce or modify v1.4.6.')
        if self.project.is_generic:
            ctk.CTkLabel(host,text='Screening and statistics are available.\nThe legacy engine is not applied to generic projects.',font=font(14),wraplength=680).pack(pady=40)
            return
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self.results_view = ResultsView(host, self)
        self.results_view.grid(row=0, column=0, sticky="nsew")
        if not self._export_busy:
            self._start_results(check_only=True)

    def _refresh_results(self):
        view = getattr(self, "results_view", None)
        if self.current_page == "results" and view is not None and view.winfo_exists():
            view.refresh()

    def _start_results(self, check_only=False):
        if self._export_busy or self._closing_requested:
            return
        if not check_only and (self._api_busy or self._fulltext_active):
            messagebox.showinfo('Retrieval running', 'Wait for retrieval.')
            return
        self._export_busy = True
        self._hold_results_gc()
        self._analysis_error = ""
        self._analysis_message = 'Checking saved results…' if check_only else 'Calculating…'
        self._refresh_results()
        project = self.project
        def progress(message):
            self._post(lambda text=message: self._results_progress(text))
        def worker():
            try:
                report = results.load_latest(project) if check_only else None
                if report is None:
                    report = results.calculate(project, progress)
                self._post(lambda value=report: self._results_finished(value, ""))
            except Exception as error:
                self._post(lambda text=str(error): self._results_finished(None, text))
        threading.Thread(target=worker, daemon=True).start()

    def _results_progress(self, message):
        self._analysis_message = message
        self.work_status.set(message)
        view = getattr(self, "results_view", None)
        if self.current_page == "results" and view is not None and view.winfo_exists():
            view.status.configure(text=message)

    def _results_finished(self, report, error):
        self._export_busy = False
        self._release_results_gc()
        self._analysis_error = error
        if report is not None:
            self._analysis_report = report
        elif getattr(self, "_analysis_report", None):
            self._analysis_report["stale"] = True
        self.work_status.set('Analysis failed.' if error else 'Results ready.')
        if not self._closing_requested:
            self._refresh_results()

    def _download_results(self):
        report = getattr(self, "_analysis_report", None)
        if not report or self._export_busy:
            return
        directory = filedialog.askdirectory(title='Save analysis')
        if not directory:
            return
        destination = Path(directory) / ("MIRIPS_analisis_" + Path(report["folder"]).name + ".zip")
        self._export_busy = True
        self._hold_results_gc()
        self._analysis_message = 'Preparing ZIP…'
        self._refresh_results()
        def worker():
            try:
                results.export_zip(self.project, report, destination)
                self._post(lambda: finished(""))
            except Exception as error:
                self._post(lambda text=str(error): finished(text))
        def finished(error):
            self._export_busy = False
            self._release_results_gc()
            if not self._closing_requested:
                self._refresh_results()
                if error:
                    messagebox.showerror('Download failed', error)
                else:
                    messagebox.showinfo('Analysis saved', f"Analysis ZIP:\n\n{destination}")
        threading.Thread(target=worker, daemon=True).start()


class ResultsView(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.calculate = primary_button(actions, 'Calculate legacy comparison', lambda: app._start_results())
        self.calculate.pack(side="left")
        self.download = quiet_button(actions, 'Download analysis', app._download_results)
        self.download.pack(side="left", padx=8)
        self.tables = quiet_button(actions, 'View all tables', self.open_tables)
        self.tables.pack(side="right")
        self.status = ctk.CTkLabel(
            self, text="", anchor="w", justify="left", wraplength=700,
            font=font(13), text_color=COLORS["ink_secondary"],
        )
        self.status.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        filters = ctk.CTkFrame(self, fg_color="transparent")
        filters.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        filters.grid_columnconfigure(2, weight=1)
        self.aset = ctk.StringVar(value="Principal")
        self.view = ctk.StringVar(value='Legacy MIRIPS')
        self.query = ctk.StringVar(value="")
        self.only_changes = ctk.BooleanVar(value=False)
        for column, label in enumerate(("Conjunto", 'Analysis', 'Search miRNA')):
            ctk.CTkLabel(filters, text=label, anchor="w", font=font(12), text_color=COLORS["ink_secondary"]).grid(row=0, column=column, sticky="w", pady=(0, 3))
        ctk.CTkOptionMenu(filters, values=["Principal", 'High confidence'], variable=self.aset,
                         command=lambda _: self.populate(), width=130, font=font(13), **MENU_STYLE).grid(row=1, column=0, padx=(0, 8))
        ctk.CTkOptionMenu(filters, values=list(VIEWS), variable=self.view, command=lambda _: self.populate(),
                         width=205, font=font(13), **MENU_STYLE).grid(row=1, column=1, padx=(0, 8))
        entry = ctk.CTkEntry(filters, textvariable=self.query, placeholder_text='Search miRNA', font=font(13))
        entry.grid(row=1, column=2, sticky="ew")
        entry.bind("<KeyRelease>", lambda _: self.populate())
        self.change_filter = ctk.CTkCheckBox(filters, text='Changes only', variable=self.only_changes,
            command=self.populate, width=112, font=font(12))
        self.change_filter.grid(row=1, column=3, padx=(10, 0))
        holder = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=5)
        holder.grid(row=3, column=0, sticky="nsew")
        holder.grid_columnconfigure(0, weight=1)
        holder.grid_rowconfigure(0, weight=1)
        columns = ("miRNA", "before", "after", "delta", "rank", "change")
        self.tree = ttk.Treeview(holder, columns=columns, show="headings", selectmode="browse", style="MIRIPS.Treeview", height=6)
        for key, label, width in zip(columns, ("miRNA", "Original", "Updated", "Difference", 'Rank before / after', 'Status'), (120, 150, 150, 90, 165, 105)):
            self.tree.heading(key, text=label, command=lambda col=key: self.sort(col))
            self.tree.column(key, width=width, minwidth=80, stretch=True, anchor="w" if key == "miRNA" else "center")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(holder, orient="horizontal", command=self.tree.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.show_detail())
        self.caption = ctk.CTkLabel(self, text="", anchor="w", font=font(12), text_color=COLORS["ink_secondary"])
        self.caption.grid(row=4, column=0, sticky="ew", pady=(5, 3))
        self.detail = ctk.CTkTextbox(self, height=130, font=font(13), wrap="word", fg_color=COLORS["surface_alt"])
        self.detail.grid(row=5, column=0, sticky="ew")
        self.row_map = {}
        self.refresh()

    def refresh(self):
        report = getattr(self.app, "_analysis_report", None)
        busy = self.app._export_busy
        self.calculate.configure(state="disabled" if busy else "normal", text="Calculando…" if busy else 'Calculate legacy comparison')
        self.download.configure(state="normal" if report and not busy and not report.get("stale") else "disabled")
        self.tables.configure(state="normal" if report and not busy and not report.get("stale") else "disabled")
        ready = bool(report and report["state"] == "READY")
        self.change_filter.configure(state="normal" if ready else "disabled")
        if not ready:
            self.only_changes.set(False)
        error = getattr(self.app, "_analysis_error", "")
        if busy:
            text = getattr(self.app, "_analysis_message", "Calculando…")
        elif error:
            text = 'Could not finish: ' + error
        elif not report:
            text = 'Calculate legacy comparison.'
        elif report.get("stale"):
            text = 'Comparison is stale.'
        elif report["state"] == "ORIGINAL_ONLY":
            text = 'Original loaded.'
        elif report["state"] == "PENDING_EXTRACTION":
            text = f"Extraction pending: {len(report['pending'])} included report(s)."
        else:
            changed = sum(bool(row["changed"]) for row in report["comparison"]["MAIN"])
            text = f"{report['included_articles']} included report(s) · {changed} candidates changed · Calculated {report['generated_at'][:16].replace('T', ' ')}"
        self.status.configure(text=text, text_color=COLORS["amber"] if error or (report and (report.get("stale") or report["pending"])) else COLORS["ink_secondary"])
        self.populate()

    def populate(self):
        report = getattr(self.app, "_analysis_report", None)
        selected = self.tree.selection()
        keep = self.row_map.get(selected[0], {}).get("miRNA") if selected else None
        self.tree.delete(*self.tree.get_children())
        self.row_map = {}
        aset = "MAIN" if self.aset.get() == "Principal" else "HIGH_CONFIDENCE"
        rows = report["comparison"][aset] if report else []
        key = VIEWS[self.view.get()]
        for row in rows:
            if self.query.get().strip().lower() not in row["miRNA"].lower() or (self.only_changes.get() and not row["changed"]):
                continue
            before, after = row["before"], row["after"]
            rid = self.tree.insert("", "end", values=(row["miRNA"], display(before.get(key)), display(after.get(key)),
                delta(before.get(key), after.get(key)), f"{display(before.get('RANK'))} / {display(after.get('RANK'))}", row["state"]))
            self.row_map[rid] = row
            if row["miRNA"] == keep:
                self.tree.selection_set(rid)
        count = len(self.row_map)
        self.caption.configure(text=f"{count} of {len(rows)} candidates; select for detail" if count else 'No matches.')
        if count and not self.tree.selection():
            self.tree.selection_set(next(iter(self.row_map)))
        self.show_detail()

    def sort(self, column):
        def key(rid):
            value = self.tree.set(rid, column)
            try:
                return (0, float(value))
            except ValueError:
                return (1, value.casefold())
        descending = getattr(self, "sort_column", None) == column and not getattr(self, "sort_desc", False)
        self.sort_column, self.sort_desc = column, descending
        for index, rid in enumerate(sorted(self.tree.get_children(), key=key, reverse=descending)):
            self.tree.move(rid, "", index)

    def show_detail(self):
        selected = self.tree.selection()
        report = getattr(self.app, "_analysis_report", None)
        row = self.row_map.get(selected[0]) if selected else None
        lines = []
        if row:
            has_updated = bool(row["after"])
            lines.append(f"{row['miRNA']}   ·   " + ('Original → updated' if has_updated else 'Original result'))
            for key, label in results.METRICS.items():
                lines.append(f"{label}: {display(row['before'].get(key))}" + (f" → {display(row['after'].get(key))}" if has_updated else ""))
            components = [key for key in row["before"] | row["after"] if key.startswith("SCORE_")]
            if components:
                lines.append('\nLegacy components')
                lines.extend(f"{key}: {display(row['before'].get(key))}" + (f" → {display(row['after'].get(key))}" if has_updated else "") for key in components)
            lines.extend(['\nSupporting reports', "Original: " + display(row["before"].get("SUPPORT_PMIDS")),
                          'Updated: ' + display(row["after"].get("SUPPORT_PMIDS"))])
            lines.append('\nLegacy prioritisation, not diagnostic validation.')
        if report and report["pending"]:
            lines.append('\nPending extractions')
            lines.extend(f"{item['title']} — {item['reason']}" for item in report["pending"])
        if report:
            lines.extend("\n" + message for message in report["warnings"])
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", "\n".join(lines) or 'Select a candidate.')
        self.detail.configure(state="disabled")

    def open_tables(self):
        report = self.app._analysis_report
        window = ctk.CTkToplevel(self)
        window.title('Analysis tables · MIRIPS')
        window.geometry("1080x640")
        window.minsize(740, 440)
        window.transient(self.app)
        window.grid_columnconfigure(0, weight=1)
        window.grid_rowconfigure(1, weight=1)
        options = {}
        for label, paths in report["files"].items():
            for relative in paths:
                options[label.capitalize() + " / " + TABLE_TITLES.get(Path(relative).name, Path(relative).stem)] = relative
        selector = ctk.StringVar(value=next(iter(options)))
        table = ttk.Treeview(window, show="headings", style="MIRIPS.Treeview")
        table.grid(row=1, column=0, sticky="nsew", padx=(15, 0))
        vs = ttk.Scrollbar(window, orient="vertical", command=table.yview)
        vs.grid(row=1, column=1, sticky="ns")
        hs = ttk.Scrollbar(window, orient="horizontal", command=table.xview)
        hs.grid(row=2, column=0, sticky="ew", padx=15)
        table.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        info = ctk.CTkTextbox(window, height=100, font=font(13), wrap="word")
        info.grid(row=3, column=0, columnspan=2, sticky="ew", padx=15, pady=12)
        rows_by_id = {}
        heading_font = font(12,'bold')
        body_font = font(12)
        def load(_=None):
            table.delete(*table.get_children())
            rows_by_id.clear()
            path = Path(report["folder"]) / options[selector.get()]
            rows = read_csv(path)
            import csv
            with path.open(encoding="utf-8-sig", newline="") as stream:
                fields = next(csv.reader(stream))
            table.configure(columns=fields)
            for field in fields:
                table.heading(field, text=field)
                value_width = max((body_font.measure(str(row.get(field, ""))) for row in rows[:50]), default=0)
                table.column(field, width=max(140, heading_font.measure(field) + 32, min(value_width + 32, 400)), stretch=False)
            for row in rows:
                rid = table.insert("", "end", values=[row.get(field, "") for field in fields])
                rows_by_id[rid] = row
            info.configure(state="normal")
            info.delete("1.0", "end")
            info.insert("1.0", f"{len(rows)} rows. Select for details.")
            info.configure(state="disabled")
        def detail(_):
            selection = table.selection()
            if selection:
                info.configure(state="normal")
                info.delete("1.0", "end")
                info.insert("1.0", "\n".join(f"{k}: {v}" for k, v in rows_by_id[selection[0]].items()))
                info.configure(state="disabled")
        ctk.CTkOptionMenu(window, values=list(options), variable=selector, command=load, font=font(13), **MENU_STYLE).grid(row=0, column=0, columnspan=2, sticky="ew", padx=15, pady=15)
        table.bind("<<TreeviewSelect>>", detail)
        load()
