"""Source beside the adjudication form; no extra navigation page."""
from __future__ import annotations

from tkinter import messagebox
import customtkinter as ctk

from .evidence import FIELDS, list_evidence, save_evidence, assets_folder, TRACE_NAME
from .mirips_core.io import read_csv
from .fulltext import load_extraction
from .theme import COLORS, font
from .widgets import primary_button, quiet_button


class EvidenceWindow(ctk.CTkToplevel):
    def __init__(self, app, record):
        super().__init__(app)
        self.app, self.project, self.record = app, app.project, record
        self.evidence_id = ""
        self.title('Text and evidence · MIRIPS')
        self.geometry("1160x790")
        self.minsize(1000, 650)
        self.transient(app)
        self.grid_columnconfigure((0, 1), weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.extraction = load_extraction(str(record.get("fulltext_path", "")))
        ctk.CTkLabel(self, text=record["title"], font=font(16, "bold"), anchor="w", justify="left", wraplength=1060).grid(row=0, column=0, columnspan=2, sticky="ew", padx=20, pady=(18, 6))
        warnings = self.extraction.get("warnings", [])
        ctk.CTkLabel(self, text=" · ".join(warnings) if warnings else "Select an excerpt and confirm the data for each miRNA and cohort.", font=font(10), text_color=COLORS["ink_secondary"], justify="left", wraplength=1060).grid(row=1, column=0, columnspan=2, sticky="w", padx=20, pady=(0, 10))

        left = ctk.CTkFrame(self, fg_color=COLORS["surface"])
        left.grid(row=2, column=0, sticky="nsew", padx=(20, 6))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(2, weight=1)
        self.filter_var = ctk.StringVar(value="Todo el texto")
        ctk.CTkOptionMenu(left, variable=self.filter_var, values=["Todo el texto", "Fragmentos sugeridos"], command=lambda _: self._render_source()).grid(row=0, column=0, sticky="w", padx=12, pady=12)
        self.find_var = ctk.StringVar()
        find = ctk.CTkEntry(left, textvariable=self.find_var, placeholder_text='Search miRNA, AUC, cohort…')
        find.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        find.bind("<Return>", lambda _: self._render_source())
        self.source = ctk.CTkTextbox(left, wrap="word", font=font(11))
        self.source.grid(row=2, column=0, sticky="nsew", padx=12)
        quiet_button(left, 'Use selection', self._use_selection).grid(row=3, column=0, sticky="ew", padx=12, pady=12)

        self.form = ctk.CTkScrollableFrame(self, fg_color=COLORS["surface"])
        self.form.grid(row=2, column=1, sticky="nsew", padx=(6, 20))
        self.form.grid_columnconfigure((0, 1), weight=1)
        self.row_selector = ctk.CTkOptionMenu(self.form, values=['New evidence'], command=self._select_row)
        self.row_selector.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=10)
        self.values = {}
        trace = read_csv(assets_folder() / TRACE_NAME)
        for index, (key, label, choices) in enumerate(FIELDS):
            row, column = 1 + (index // 2) * 2, index % 2
            ctk.CTkLabel(self.form, text=label, font=font(10), anchor="w", justify="left", wraplength=218, height=38).grid(row=row, column=column, sticky="ew", padx=10, pady=(5, 0))
            var = ctk.StringVar()
            self.values[key] = var
            if choices:
                widget = ctk.CTkOptionMenu(self.form, variable=var, values=list(choices), width=210, font=font(10))
            elif key in {"SITE_EFFECTIVE_FOR_SCORE", "COUNTRIES_EFFECTIVE_FOR_SCORE", "COHORT_CLUSTER_ID"}:
                candidates = sorted({str(r.get(key, "")) for r in trace if r.get(key)})
                widget = ctk.CTkComboBox(self.form, variable=var, values=["", *candidates], width=210, font=font(10))
            else:
                widget = ctk.CTkEntry(self.form, textvariable=var, width=210, font=font(10))
            widget.grid(row=row + 1, column=column, sticky="ew", padx=10, pady=(0, 4))
        end = 1 + ((len(FIELDS) + 1) // 2) * 2
        ctk.CTkLabel(self.form, text='Locator', anchor="w", font=font(10)).grid(row=end, column=0, columnspan=2, sticky="ew", padx=10, pady=(12, 0))
        self.location = ctk.StringVar()
        ctk.CTkEntry(self.form, textvariable=self.location).grid(row=end + 1, column=0, columnspan=2, sticky="ew", padx=10)
        ctk.CTkLabel(self.form, text='Supporting extract', anchor="w", font=font(10)).grid(row=end + 2, column=0, columnspan=2, sticky="ew", padx=10, pady=(8, 0))
        self.excerpt = ctk.CTkTextbox(self.form, height=120, wrap="word", font=font(10))
        self.excerpt.grid(row=end + 3, column=0, columnspan=2, sticky="ew", padx=10)
        self.identity = ctk.BooleanVar()
        self.independence = ctk.BooleanVar()
        self.high_confidence = ctk.BooleanVar()
        self.article_complete = ctk.BooleanVar()
        for index, (var, label) in enumerate([
            (self.identity, 'I verified document identity'),
            (self.independence, 'I checked cohorts and individual AUC'),
            (self.high_confidence, 'Eligible for high-confidence analysis'),
            (self.article_complete, 'All eligible evidence extracted'),
        ]):
            ctk.CTkCheckBox(self.form, variable=var, text=label, font=font(10), checkbox_width=18, checkbox_height=18).grid(row=end + 4 + index, column=0, columnspan=2, sticky="w", padx=10, pady=8)
        self.reviewer = ctk.StringVar(value=self.project.reviewer)
        ctk.CTkEntry(self.form, textvariable=self.reviewer, placeholder_text="Nombre de quien confirma").grid(row=end + 8, column=0, columnspan=2, sticky="ew", padx=10, pady=(4, 20))
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=3, column=0, columnspan=2, sticky="ew", padx=20, pady=16)
        self.feedback = ctk.CTkLabel(bottom, text="", font=font(10), text_color=COLORS["teal"], anchor="w", wraplength=420)
        self.feedback.pack(side="left", fill="x", expand=True)
        quiet_button(bottom, 'Save draft', lambda: self._save(False), width=150).pack(side="left", padx=6)
        primary_button(bottom, 'Confirm evidence', lambda: self._save(True), width=168).pack(side="left")
        self._refresh_rows()
        self._load({})
        self._render_source()
        self.after(150, self.focus)
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _refresh_rows(self):
        self.entries = list_evidence(self.project, self.record["record_id"])
        self.entries_by_label = {f"{i}. {e['data'].get('canonical_miRNA', 'Borrador')} · {'Confirmado' if e['status'] == 'CONFIRMED' else 'Borrador'}": e for i, e in enumerate(self.entries, 1)}
        self.row_selector.configure(values=['New evidence', *self.entries_by_label])

    def _select_row(self, label):
        if not self.can_close():
            self.row_selector.set(next((k for k, e in self.entries_by_label.items() if e["evidence_id"] == self.evidence_id), 'New evidence'))
            return
        entry = self.entries_by_label.get(label, {})
        self.evidence_id = entry.get("evidence_id", "")
        self._load(entry.get("data", {}))

    def can_close(self):
        if self._form_data() == self._saved_form:
            return True
        answer = messagebox.askyesnocancel("Unsaved changes", 'Save a draft before leaving?', parent=self)
        if answer is None:
            return False
        if answer:
            self._save(False)
            return self._form_data() == self._saved_form
        return True

    def _close(self):
        if self.can_close():
            self.destroy()

    def _load(self, data):
        for key, _, choices in FIELDS:
            value = str(data.get(key, ""))
            if choices:
                value = next((label for label, code in choices.items() if code == value), next(iter(choices)))
            self.values[key].set(value)
        self.location.set(data.get("source_location", ""))
        self.excerpt.delete("1.0", "end")
        self.excerpt.insert("1.0", data.get("source_excerpt", ""))
        self.identity.set(bool(data.get("identity_confirmed")))
        self.independence.set(bool(data.get("independence_confirmed")))
        self.high_confidence.set(bool(data.get("high_confidence")))
        self.article_complete.set(bool(data.get("article_complete")))
        self._saved_form = self._form_data()

    def _render_source(self):
        key = "blocks" if self.filter_var.get() == "Todo el texto" else "snippets"
        query = self.find_var.get().strip().casefold()
        blocks = [b for b in self.extraction.get(key, []) if not query or query in b["text"].casefold()]
        text = "\n\n".join(f"[{b['location']}]\n{b['text']}" for b in blocks)
        self.source.configure(state="normal")
        self.source.delete("1.0", "end")
        self.source.insert("1.0", text or 'No extractable text; attach a searchable copy.')
        self.source.configure(state="disabled")

    def _use_selection(self):
        try:
            selected = self.source.get("sel.first", "sel.last")
            preceding = self.source.get("1.0", "sel.first")
        except Exception:
            self.feedback.configure(text="Select the excerpt in the text panel.")
            return
        import re
        locations = re.findall(r"^\[([^\n]+)\]", preceding, re.M)
        self.location.set(locations[-1] if locations else 'Full text · verify locator')
        self.excerpt.delete("1.0", "end")
        self.excerpt.insert("1.0", selected)
        self.feedback.configure(text="Excerpt added; complete and confirm the data on the right.")

    def _form_data(self):
        data = {key: choices[self.values[key].get()] if choices else self.values[key].get().strip()
                for key, _, choices in FIELDS}
        data.update(source_location=self.location.get().strip(), source_excerpt=self.excerpt.get("1.0", "end").strip(),
                    identity_confirmed=self.identity.get(), independence_confirmed=self.independence.get(),
                    high_confidence=self.high_confidence.get(), article_complete=self.article_complete.get())
        return data

    def _save(self, confirm):
        data = self._form_data()
        try:
            self.evidence_id = save_evidence(self.project, self.record["record_id"], data, self.reviewer.get(), confirm, self.evidence_id)
            if self.reviewer.get().strip():
                self.project.set_meta("default_reviewer", self.reviewer.get().strip())
            self._refresh_rows()
            selected = next(label for label, e in self.entries_by_label.items() if e["evidence_id"] == self.evidence_id)
            self.row_selector.set(selected)
            self.feedback.configure(text="Evidencia confirmada." if confirm else 'Draft saved; not scored.')
            self._saved_form = data
        except Exception as error:
            messagebox.showerror('Check evidence', str(error), parent=self)
