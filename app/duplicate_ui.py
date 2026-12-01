"""Show the actual stored candidates beside each retrieved article."""
from difflib import SequenceMatcher
from tkinter import messagebox
import customtkinter as ctk

from screening.bibliography import normalize_text
from .theme import COLORS, font
from .widgets import primary_button, quiet_button, StatusChip


class DuplicateReview(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        self.app, self.project = app, app.project
        self._closing = False
        self._rendering = False
        self.records = self.project.list_records("possible_duplicates", limit=100000)
        self.current_record, self.candidate = None, None
        self.filtered = list(self.records)
        self.index = 0
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        nav = ctk.CTkFrame(self, fg_color="transparent")
        nav.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        nav.grid_columnconfigure(1, weight=1)
        self.prev = quiet_button(nav, "←", lambda: self.step(-1), width=42)
        self.prev.grid(row=0, column=0, padx=(0, 8))
        self.picker = ctk.CTkOptionMenu(nav, values=[""], command=self.choose, dynamic_resizing=False, width=200, font=font(12), fg_color=COLORS["surface_alt"], button_color=COLORS["teal"], text_color=COLORS["ink"])
        self.picker.grid(row=0, column=1, sticky="ew")
        self.next = quiet_button(nav, "→", lambda: self.step(1), width=42)
        self.next.grid(row=0, column=2, padx=(8, 14))
        self.search = ctk.CTkEntry(nav, placeholder_text='Filter title, PMID or DOI', width=215, font=font(11))
        self.search.grid(row=0, column=3, sticky="e")
        self.search.bind("<Return>", lambda _: self.filter())
        self.count = ctk.CTkLabel(self, text="", anchor="w", justify="left", wraplength=650, font=font(11), text_color=COLORS["ink_secondary"])
        self.count.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.candidate_picker = ctk.CTkOptionMenu(self, values=[""], command=self.choose_candidate, dynamic_resizing=False, font=font(11), fg_color=COLORS["surface_alt"], text_color=COLORS["ink"])
        self.candidate_picker.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.comparison = ctk.CTkScrollableFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"])
        self.comparison.grid(row=3, column=0, sticky="nsew")
        self.comparison.grid_columnconfigure((0, 1), weight=1, uniform="pair")
        self.wrap_labels = []
        self.comparison.bind("<Configure>", self._resize, add="+")
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        actions.grid_columnconfigure((0, 1), weight=1)
        self.same_button = quiet_button(actions, 'Same report', lambda: self.resolve("EXISTING"))
        self.same_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.new_button = primary_button(actions, "Es distinto · revisar como nuevo", lambda: self.resolve("TREAT_AS_NEW"))
        self.new_button.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self._fill_picker()

    def _fill_picker(self):
        self.record_labels = {f"{i + 1}. {str(r['title'])[:100] or 'Untitled'}": r for i, r in enumerate(self.filtered)}
        self.picker.configure(values=list(self.record_labels) or ["No matches for that filter"])
        self.index = min(self.index, max(0, len(self.filtered) - 1))
        self.show_current()

    def filter(self):
        query = self.search.get().strip().casefold()
        self.filtered = [r for r in self.records if query in " ".join(str(r.get(k, "")) for k in ("title", "pmid", "doi")).casefold()]
        self.index = 0
        self._fill_picker()

    def choose(self, label):
        selected = self.record_labels.get(label)
        if selected:
            self.index = self.filtered.index(selected)
            self.show_current()

    def step(self, delta):
        self.index = max(0, min(len(self.filtered) - 1, self.index + delta))
        self.show_current()

    def show_current(self):
        self.current_record = self.filtered[self.index] if self.filtered else None
        self.prev.configure(state="normal" if self.index > 0 else "disabled")
        self.next.configure(state="normal" if self.index < len(self.filtered) - 1 else "disabled")
        self.new_button.configure(state="normal" if self.current_record else "disabled")
        if self.current_record:
            self.picker.set(list(self.record_labels)[self.index])
        else:
            self.picker.set("No matches for that filter")
        self.candidates = self.project.duplicate_candidates(str(self.current_record["record_id"])) if self.current_record else []
        self.candidate_labels = {f"Comparar con {i + 1}/{len(self.candidates)} · {str(r['title'])[:100]}": r for i, r in enumerate(self.candidates)}
        self.candidate_picker.configure(values=list(self.candidate_labels) or ["Referencia no disponible"])
        if len(self.candidates) > 1:
            self.candidate_picker.grid()
        else:
            self.candidate_picker.grid_remove()
        self.choose_candidate(next(iter(self.candidate_labels), ""))

    def choose_candidate(self, label):
        self.candidate = self.candidate_labels.get(label)
        if label:
            self.candidate_picker.set(label)
        self.same_button.configure(state="normal" if self.candidate else "disabled")
        self._render()

    def _render(self):
        self._rendering = True
        for child in self.comparison.winfo_children():
            child.destroy()
        self.wrap_labels = []
        record, candidate = self.current_record or {}, self.candidate or {}
        if record and candidate:
            similarity = SequenceMatcher(None, normalize_text(record.get("title", "")), normalize_text(candidate.get("title", "")), autojunk=False).ratio()
            conflicts = [label for key, label in (("pmid", "PMID"), ("doi", "DOI")) if record.get(key) and candidate.get(key) and str(record[key]).casefold() != str(candidate[key]).casefold()]
            message = "Identificadores diferentes: " + ", ".join(conflicts) if conflicts else f"Title similarity: {similarity:.0%} · Check before deciding."
        else:
            message = 'No reference available; no duplicate confirmed automatically.'
        self.count.configure(text=f"{self.index + 1 if record else 0} of {len(self.filtered)} · {message}")
        headers = ("REGISTRO ENCONTRADO", "YA GUARDADO · " + ("CORPUS HISTÓRICO" if candidate.get("library_kind") == "HISTORICAL_SCREENING_CORPUS" else "MIRIPS v1" if candidate.get("historical_origin") else "OTRA BÚSQUEDA"))
        for column, text in enumerate(headers):
            ctk.CTkLabel(self.comparison, text=text, font=font(12, "bold"), text_color=COLORS["teal"], anchor="w").grid(row=0, column=column, sticky="ew", padx=16, pady=16)
        fields = [("title", 'Title'), ("year", 'Year'), ("pmid", "PMID"), ("doi", "DOI"), ("authors", "Autores"), ("journal", "Revista"), ("source_databases", "Fuentes"), ("historical_status", 'Historical relationship'), ("original_mirips_evidence", "Evidencia individual MIRIPS v1"), ("decision_display", 'Saved decision'), ("abstract", 'Abstract')]
        for index, (key, label) in enumerate(fields, 1):
            for column, value in enumerate((record, candidate)):
                if key == "decision_display":
                    text = 'Bibliographic membership; not an eligibility decision' if value.get("historical_origin") else StatusChip._display(str(value.get("final_status") or value.get("screening_status") or value.get("duplicate_status", "")))
                else:
                    text = str(value.get(key, "")) or 'Unavailable'
                different = key in {"title", "year", "pmid", "doi", "authors", "journal"} and record.get(key) and candidate.get(key) and normalize_text(record[key]) != normalize_text(candidate[key])
                cell = ctk.CTkFrame(self.comparison, fg_color=COLORS["amber_soft"] if different else COLORS["surface"], corner_radius=5)
                cell.grid(row=index, column=column, sticky="nsew", padx=8, pady=3)
                cell.grid_columnconfigure(0, weight=1)
                ctk.CTkLabel(cell, text=label, font=font(10, "bold"), anchor="w", text_color=COLORS["ink_secondary"]).grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 0))
                text_label = ctk.CTkLabel(cell, text=text, wraplength=330, justify="left", anchor="nw", font=font(14 if key == "title" else 12, "bold" if key == "title" else "normal"), text_color=COLORS["ink"])
                text_label.grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 10))
                text_label.bind("<Configure>", self._resize, add="+")
                self.wrap_labels.append(text_label)
        for column, value in enumerate((record, candidate)):
            if value:
                quiet_button(self.comparison, 'Open publication', lambda r=value: self.app._open_record(r)).grid(row=len(fields) + 1, column=column, sticky="w", padx=16, pady=14)
        self._rendering = False
        self.after_idle(self._resize)

    def destroy(self):
        self._closing = True
        super().destroy()

    def _resize(self, _event=None):
        if self._closing or self._rendering or not self.winfo_exists():
            return
        # Tk reports physical pixels; CTk expects logical units and applies DPI
        # scaling again. Using physical widths here clips titles at 125%/150%.
        self.count.configure(wraplength=max(200, self._reverse_widget_scaling(self.winfo_width()) - 10))
        for label in self.wrap_labels:
            if label.winfo_exists() and label.winfo_width() > 1:
                label.configure(wraplength=max(80, label._reverse_widget_scaling(label.winfo_width()) - 2))

    def resolve(self, resolution):
        if not self.current_record or (resolution == "EXISTING" and not self.candidate):
            return
        try:
            self.project.resolve_duplicate(str(self.current_record["record_id"]), resolution,
                matched_id=str(self.candidate["record_id"]) if resolution == "EXISTING" else "")
        except Exception as error:
            messagebox.showerror('Could not save', str(error), parent=self)
            return
        self.app.navigate("duplicates")
