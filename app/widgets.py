"""Reusable, task-focused widgets for the review workspace."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

import customtkinter as ctk

from .theme import COLORS, font, mono_font, status_colors


class SurfaceCard(ctk.CTkFrame):
    def __init__(self, master, **kwargs):
        options = {
            "fg_color": COLORS["surface"],
            "corner_radius": 5,
            "border_width": 1,
            "border_color": COLORS["border"],
        }
        options.update(kwargs)
        super().__init__(master, **options)


class StatusChip(ctk.CTkLabel):
    def __init__(self, master, status: str = "", **kwargs):
        background, foreground = status_colors(status)
        super().__init__(
            master,
            text=self._display(status),
            fg_color=background,
            text_color=foreground,
            corner_radius=5,
            padx=10,
            pady=4,
            font=font(10, "bold"),
            **kwargs,
        )

    @staticmethod
    def _display(status: str) -> str:
        labels = {
            "PENDING": 'PENDING',
            "INCLUDE": 'INCLUDED',
            "EXCLUDE": 'EXCLUDED',
            "UNCERTAIN": 'UNCERTAIN',
            "SKIPPED": 'SKIPPED',
            "NEW_RECORD": 'NEW',
            "ALREADY_SCREENED": 'PREVIOUSLY SCREENED',
            "POSSIBLE_DUPLICATE": 'POSSIBLE DUPLICATE',
            "OBTAINED": 'RETRIEVED',
            "REQUESTED": 'REQUESTED',
            "NOT_FOUND": 'NOT FOUND',
            "TO_RESCUE": 'RETRIEVAL FOLLOW-UP',
            "NOT_TRACKED": 'NOT TRACKED',
            "": 'NO DECISION',
        }
        return labels.get(status, status.replace("_", " "))

    def set_status(self, status: str) -> None:
        background, foreground = status_colors(status)
        self.configure(
            text=self._display(status),
            fg_color=background,
            text_color=foreground,
        )


class StatCard(SurfaceCard):
    def __init__(self, master, label: str, value: str = "0", accent: str = "teal", **kwargs):
        super().__init__(master, **kwargs)
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            self,
            text=label.upper(),
            text_color=COLORS["muted"],
            font=font(9, "bold"),
            anchor="w",
            justify="left",
            wraplength=150,
        ).grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 4))
        self.value_label = ctk.CTkLabel(
            self,
            text=value,
            text_color=COLORS.get(accent, COLORS["ink"]),
            font=font(30, "bold"),
            anchor="w",
        )
        self.value_label.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 16))

    def set_value(self, value: object) -> None:
        self.value_label.configure(text=str(value))


class ProgressRail(SurfaceCard):
    STEPS = (
        ("01", 'Search'),
        ("02", 'Duplicates'),
        ("03", 'Title and abstract'),
        ("04", 'Retrieve reports'),
        ("05", 'Eligibility'),
    )

    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        for column in range(3):
            self.grid_columnconfigure(column, weight=1)
        self._items: list[tuple[ctk.CTkLabel, ctk.CTkLabel]] = []
        for index, (number, label) in enumerate(self.STEPS):
            row, column = divmod(index, 3)
            wrap = ctk.CTkFrame(self, width=82, fg_color="transparent")
            wrap.grid(row=row, column=column, sticky="ew", padx=4, pady=8)
            wrap.grid_columnconfigure(0, weight=1)
            number_label = ctk.CTkLabel(
                wrap,
                text=number,
                width=34,
                height=34,
                corner_radius=5,
                fg_color=COLORS["surface_alt"],
                text_color=COLORS["ink_secondary"],
                font=mono_font(10, "bold"),
            )
            number_label.grid(row=0, column=0)
            name_label = ctk.CTkLabel(
                wrap,
                text=label,
                text_color=COLORS["ink_secondary"],
                font=font(10, "bold"),
                anchor="center",
                wraplength=82,
                justify="center",
            )
            name_label.grid(row=1, column=0, pady=(3, 0))
            self._items.append((number_label, name_label))

    def set_active(self, step: int) -> None:
        for index, (number, label) in enumerate(self._items):
            if index < step:
                number.configure(text="✓", fg_color=COLORS["green_soft"], text_color=COLORS["green"])
                label.configure(text_color=COLORS["green"])
            elif index == step:
                number.configure(text=self.STEPS[index][0], fg_color=COLORS["teal"], text_color=COLORS["white"])
                label.configure(text_color=COLORS["ink"])
            else:
                number.configure(text=self.STEPS[index][0], fg_color=COLORS["surface_alt"], text_color=COLORS["muted"])
                label.configure(text_color=COLORS["muted"])


class RecordTable(SurfaceCard):
    """Focused article queue with only the information needed to choose a record."""

    def __init__(
        self,
        master,
        on_select: Callable[[str], None],
        on_search: Callable[[str], None] | None = None,
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self.on_select = on_select
        self.on_search = on_search
        self.records = {}
        self._last_notified = None
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)
        queue_header = ctk.CTkFrame(self, fg_color="transparent")
        queue_header.grid(row=0, column=0, sticky="ew", padx=16, pady=(15, 4))
        queue_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            queue_header,
            text='RECORDS',
            text_color=COLORS["ink"],
            font=font(11, "bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        self.count_label = ctk.CTkLabel(
            queue_header,
            text="0 in this view",
            text_color=COLORS["muted"],
            font=font(9, "bold"),
            anchor="e",
        )
        self.count_label.grid(row=0, column=1, sticky="e")
        search_wrap = ctk.CTkFrame(self, fg_color="transparent")
        search_wrap.grid(row=1, column=0, sticky="ew", padx=14, pady=(6, 10))
        search_wrap.grid_columnconfigure(0, weight=1)
        self.search_entry = ctk.CTkEntry(
            search_wrap,
            placeholder_text='Search records…',
            height=38,
            corner_radius=5,
            fg_color=COLORS["surface_inset"],
            border_color=COLORS["border"],
            text_color=COLORS["ink"],
            font=font(11),
        )
        self.search_entry.grid(row=0, column=0, sticky="ew")
        self.search_entry.bind("<Return>", self._search)
        ctk.CTkButton(
            search_wrap,
            text="⌕",
            width=42,
            height=38,
            corner_radius=5,
            fg_color=COLORS["surface_alt"],
            hover_color=COLORS["border"],
            text_color=COLORS["ink_secondary"],
            font=font(10, "bold"),
            command=lambda: self._search(None),
        ).grid(row=0, column=1, padx=(8, 0))

        tree_wrap = tk.Frame(self, bg=COLORS["surface"], highlightthickness=0)
        tree_wrap.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 12))
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            tree_wrap,
            columns=("status", "title", "year"),
            show="headings",
            style="MIRIPS.Treeview",
            selectmode="browse",
        )
        self.tree.heading("status", text="ESTADO")
        self.tree.heading("title", text="TÍTULO")
        self.tree.heading("year", text="AÑO")
        self.tree.column("status", width=94, minwidth=82, stretch=False)
        self.tree.column("title", width=220, minwidth=130, stretch=True)
        self.tree.column("year", width=50, minwidth=46, stretch=False, anchor="center")
        scrollbar = ttk.Scrollbar(
            tree_wrap,
            orient="vertical",
            command=self.tree.yview,
            style="MIRIPS.Vertical.TScrollbar",
        )
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self._selected)

    def _search(self, _event) -> None:
        if self.on_search:
            self.on_search(self.search_entry.get())

    def _selected(self, _event) -> None:
        selected = self.tree.selection()
        if selected and selected[0] != self._last_notified:
            self._last_notified = str(selected[0])
            self.on_select(self._last_notified)

    def set_records(self, records: list[dict[str, object]], status_field: str) -> None:
        self.tree.delete(*self.tree.get_children())
        self.records = {str(record["record_id"]): record for record in records}
        self._last_notified = None
        self.count_label.configure(text=f"{len(records)} in this view")
        for record in records:
            self.tree.insert(
                "",
                "end",
                iid=str(record["record_id"]),
                values=(
                    StatusChip._display(str(record.get(status_field, ""))),
                    str(record.get("title", "")) or 'Untitled',
                    str(record.get("year", "")),
                ),
            )

    def select_first(self) -> None:
        children = self.tree.get_children()
        if children:
            self.select_record(str(children[0]))

    def select_record(self, record_id: str) -> None:
        if record_id and self.tree.exists(record_id):
            self.tree.selection_set(record_id)
            self.tree.focus(record_id)
            self.tree.see(record_id)
            if self._last_notified != record_id:
                self._last_notified = record_id
                self.on_select(record_id)

    def update_record(self, record: dict, status_field: str) -> None:
        rid = str(record["record_id"])
        if self.tree.exists(rid):
            self.records[rid] = record
            self.tree.item(rid, values=(StatusChip._display(str(record.get(status_field, ""))),
                record.get("title") or 'Untitled', record.get("year", "")))

    def next_pending(self, after: str, status_field: str) -> str | None:
        children = list(self.tree.get_children())
        position = children.index(after) + 1 if after in children else 0
        for rid in children[position:] + children[:position]:
            if rid != after and self.records[rid].get(status_field, "") in ("", "PENDING", "SKIPPED"):
                return rid
        return None


class ArticlePanel(SurfaceCard):
    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(5, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 10))
        top.grid_columnconfigure(0, weight=1)
        self.eyebrow = ctk.CTkLabel(
            top,
            text="ARTÍCULO",
            text_color=COLORS["muted"],
            font=font(10, "bold"),
            anchor="w",
        )
        self.eyebrow.grid(row=0, column=0, sticky="w")
        self.status = StatusChip(top)
        self.status.grid(row=0, column=1, sticky="e")
        self.title = ctk.CTkLabel(
            self,
            text='Select a record',
            text_color=COLORS["ink"],
            font=font(20, "bold"),
            anchor="w",
            justify="left",
            wraplength=440,
        )
        self.title.grid(row=1, column=0, sticky="ew", padx=24, pady=(2, 10))
        self.citation = ctk.CTkLabel(
            self,
            text="",
            text_color=COLORS["ink_secondary"],
            font=font(11),
            anchor="w",
            justify="left",
            wraplength=440,
        )
        self.citation.grid(row=2, column=0, sticky="ew", padx=24)
        self.identifiers = ctk.CTkLabel(
            self,
            text="",
            text_color=COLORS["muted"],
            font=mono_font(9),
            anchor="w",
            justify="left",
            wraplength=440,
        )
        self.identifiers.grid(row=3, column=0, sticky="ew", padx=24, pady=(7, 16))
        # Observe the fixed reading pane, not each label's requested geometry.
        # Label -> wrap -> requested width -> label caused an endless resize loop
        # for certain titles in a mapped Windows window.
        self._wrap_width = None
        self.bind("<Configure>", self._wrap_reading_text, add="+")
        ctk.CTkLabel(
            self,
            text="RESUMEN DEL ARTÍCULO",
            text_color=COLORS["muted"],
            font=font(10, "bold"),
            anchor="w",
        ).grid(row=4, column=0, sticky="ew", padx=24, pady=(0, 7))
        self.abstract = ctk.CTkTextbox(
            self,
            height=120,
            fg_color=COLORS["surface_alt"],
            text_color=COLORS["ink"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=5,
            font=font(12),
            wrap="word",
            activate_scrollbars=True,
        )
        self.abstract.grid(row=5, column=0, sticky="nsew", padx=24, pady=(0, 22))
        self.abstract.configure(state="disabled")
        self.current_record: dict[str, object] | None = None

    def _wrap_reading_text(self, event):
        width = max(80, round(self._reverse_widget_scaling(event.width)) - 50)
        if width == self._wrap_width:
            return
        self._wrap_width = width
        for label in (self.title, self.citation, self.identifiers):
            label.configure(wraplength=width)

    def show_record(self, record: dict[str, object] | None, status_field: str) -> None:
        previous_id = (self.current_record or {}).get("record_id")
        position = self.abstract.yview()[0]
        self.current_record = record
        if not record:
            self.title.configure(text='Select a record')
            self.citation.configure(text="")
            self.identifiers.configure(text="")
            self.status.set_status("")
            self._set_abstract("")
            return
        self.title.configure(text=str(record.get("title", "")) or 'Untitled')
        authors = str(record.get("authors", "")) or 'Authors unavailable'
        journal = str(record.get("journal", "")) or 'Journal unavailable'
        year = str(record.get("year", "")) or 'n.d.'
        self.citation.configure(text=f"{authors}  ·  {journal}  ·  {year}")
        doi = str(record.get("doi", "")) or "—"
        pmid = str(record.get("pmid", "")) or "—"
        source = str(record.get("source_databases", "")) or "—"
        details = [f"PMID {pmid}    DOI {doi}", f"SOURCES {source}"]
        optional = (
            ("PMCID", "pmcid"), ("SCOPUS EID", "scopus_eid"),
            ("EMBASE PUI", "embase_pui"), ("EMBASE ACCESSION", "embase_accession"),
            ("WOS UT", "wos_ut"), ("EUROPE PMC", "europe_pmc_id"),
            ('PUBLICATION STATUS', "publication_status"),
            ('PREFERRED VERSION', "preferred_version"),
            ('RELATED VERSIONS', "all_version_ids"),
            ("PROVENANCE", "provenance"), ('BATCH', "screening_batch_name"),
        )
        details.extend(
            f"{label} {value}" for label, key in optional
            if (value := str(record.get(key, "") or "").strip())
        )
        self.identifiers.configure(text="\n".join(details))
        self.status.set_status(str(record.get(status_field, "")))
        self._set_abstract(str(record.get("abstract", "")) or 'Abstract unavailable.')
        self.abstract.yview_moveto(position if previous_id == record.get("record_id") else 0)

    def _set_abstract(self, text: str) -> None:
        self.abstract.configure(state="normal")
        self.abstract.delete("1.0", "end")
        self.abstract.insert("1.0", text)
        self.abstract.configure(state="disabled")


def primary_button(master, text: str, command: Callable, **kwargs) -> ctk.CTkButton:
    return ctk.CTkButton(
        master,
        text=text,
        command=command,
        height=42,
        corner_radius=5,
        fg_color=COLORS["ink"],
        hover_color=COLORS["accent_hover"],
        text_color=COLORS["white"],
        font=font(13, "medium"),
        **kwargs,
    )


def quiet_button(master, text: str, command: Callable, **kwargs) -> ctk.CTkButton:
    return ctk.CTkButton(
        master,
        text=text,
        command=command,
        height=40,
        corner_radius=5,
        fg_color=COLORS["accent_soft"],
        hover_color=COLORS["surface_alt"],
        text_color=COLORS["ink"],
        font=font(10, "bold"),
        **kwargs,
    )
