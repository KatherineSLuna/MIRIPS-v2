"""CustomTkinter interface for MIRIPS evidence review."""

from __future__ import annotations

import os
import json
import threading
import webbrowser
from datetime import date
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from .api_clients import (
    ApiCredentials,
    default_queries,
    search_and_save,
    test_embase_connection,
    test_scopus_connection,
    test_wos_connection,
)
from .credential_store import clear_api_credentials, load_api_credentials, save_api_credentials
from .importer import SourceSpec
from .background import BackgroundWork
from .results_ui import ResultsWork
from .version import APP_NAME
from .migration import copy_legacy_review
from .duplicate_ui import DuplicateReview
from .review_dialogs import ExclusionReasonDialog, ReviewDialog
from .review_navigation import ReviewNavigation
from .project import ReviewProject
from .overview_ui import ProjectWork
from .workspace_ui import Workspace
from .theme import COLORS, configure_ttk, configure_control_colours, font, mono_font
from .widgets import (
    ArticlePanel,
    RecordTable,
    StatusChip,
    SurfaceCard,
    primary_button,
    quiet_button,
)


REVIEW_NAME = 'miRNA and gastric cancer'
REVIEW_FOLDER_NAME = "v2_revision_mirna_cancer_gastrico"
SOURCE_OPTIONS = ("PubMed", "Europe PMC", "Scopus", "Embase", "Web of Science", 'Other')
DATABASE_URLS = {
    "Scopus": "https://www.scopus.com",
    "Embase": "https://www.embase.com",
    "Web of Science": "https://www.webofscience.com",
}
ELSEVIER_API_KEY_URL = "https://dev.elsevier.com/apikey/manage"
ELSEVIER_API_ACCESS_URL = "https://dev.elsevier.com/api_key_settings.html"
ELSEVIER_API_SUPPORT_URL = "https://dev.elsevier.com/support.html"
CLARIVATE_APPLICATIONS_URL = "https://developer.clarivate.com/applications"
WOS_EXPANDED_URL = "https://developer.clarivate.com/apis/wos"
WOS_STARTER_URL = "https://developer.clarivate.com/apis/wos-starter"
EMBASE_ACCESS_REQUEST = (
    "Request access to the Embase Search and Retrieval API. "
    "Institution: Universidad de Guadalajara. "
    "Use case: non-commercial systematic review of microRNA biomarkers for gastric cancer; "
    "retrieve bibliographic metadata and abstracts for deduplication and human screening; "
    "no full-text retrieval."
)
FULLTEXT_LABELS = {
    'Pending': "PENDING",
    'Requested': "REQUESTED",
    'Not found': "NOT_FOUND",
    'Retrieved': "OBTAINED",
}
KNOWN_MIRIPS_V1_RECORDS = 142
SCREENING_CRITERIA_GUIDE = """Legacy criteria: human gastric cancer research measuring circulating miRNA in eligible blood-derived matrices with diagnostic assessment.

Exclude only against the documented protocol. Prognostic, therapeutic or mechanistic endpoints alone are insufficient. A diagnostic component may still be eligible."""


class ApiSearchCancelled(RuntimeError):
    """Stop a background API search without displaying an error dialog."""


class MIRIPSApp(Workspace, ProjectWork, ReviewNavigation, ResultsWork, BackgroundWork, ctk.CTk):
    def __init__(self, initial_project: Path | None = None):
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")
        configure_control_colours()
        super().__init__(fg_color=COLORS["canvas"])
        configure_ttk()
        self.title(APP_NAME)
        self.geometry("1240x800")
        self.minsize(980, 650)
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.project: ReviewProject | None = None
        self._evidence_windows = {}
        self._analysis_report = None
        self.current_page = "summary"
        self.page_container: ctk.CTkFrame | None = None
        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        self.api_queries = default_queries()
        self.api_credentials = load_api_credentials()
        self._query_editor_window: ctk.CTkToplevel | None = None
        self._query_textboxes: dict[str, ctk.CTkTextbox] = {}
        self._scopus_setup_window: ctk.CTkToplevel | None = None
        self._embase_setup_window: ctk.CTkToplevel | None = None
        self._wos_setup_window: ctk.CTkToplevel | None = None
        self._connections_window: ctk.CTkToplevel | None = None
        self._manual_import_window: ctk.CTkToplevel | None = None
        self._export_window: ctk.CTkToplevel | None = None
        self._startup_callback_id: str | None = None
        self._startup_finished = False
        self._original_evidence_notice_shown = False
        self._original_evidence_notice_active = False
        self._original_evidence_selector_active = False
        self._api_cancel_event = threading.Event()
        self._decision_window = None
        self.work_status = ctk.StringVar(value="")
        self._init_background()
        self.protocol("WM_DELETE_WINDOW", self._close)

        if initial_project is None:
            self._welcome()
            self._startup_finished = True
            return
        review_folder = initial_project
        try:
            self.open_project(review_folder)
            if initial_project:
                self.title(APP_NAME + " · " + self.project.name)
        except Exception as error:
            messagebox.showerror(
                'Could not open review',
                f'The selected project could not be opened.\n\n{error}',
            )
            self.after(10, self.destroy)

    @staticmethod
    def _default_review_folder() -> Path:
        root = Path(os.environ.get("APPDATA", Path.home())) / "MIRIPS Evidence Review"
        return root / REVIEW_FOLDER_NAME

    def _clear_root(self) -> None:
        for child in self.winfo_children():
            child.destroy()
        self.nav_buttons.clear()
        self.page_container = None

    def open_project(self, folder: Path) -> None:
        self._remember_review_position()
        self._article_review = None
        self._analysis_report = None
        self._evidence_windows = {}
        if self._startup_callback_id is not None:
            self.after_cancel(self._startup_callback_id)
        self._startup_callback_id = None
        self._startup_finished = False
        self._original_evidence_notice_shown = False
        self._original_evidence_notice_active = False
        self.project = ReviewProject(folder)
        self.api_queries = {provider:'' for provider in default_queries()} if self.project.is_generic else default_queries()
        self.api_queries = {key:'' for key in default_queries()} if self.project.is_generic else default_queries()
        self.title(APP_NAME + ' · ' + self.project.name)
        try:
            saved_queries = json.loads(self.project.get_meta("api_queries", "{}"))
            self.api_queries.update({key: value for key, value in saved_queries.items()
                                     if key in self.api_queries and isinstance(value, str) and value.strip()})
        except (ValueError, AttributeError):
            pass
        self._ensure_known_mirips_articles()
        self._build_shell()
        saved_page = self.project.get_meta("ui_last_page", "summary")
        saved_page = saved_page if saved_page in {"summary", "sources", "results", "review", "screening", "final", "duplicates", "fulltext", "overview", "projects"} else "summary"
        # Build a cheap, safe page before mainloop. In particular, Results starts a
        # worker and must not overlap a startup message box in Tk's nested loop.
        self.navigate("summary", remember=False)
        self._startup_callback_id = self.after(100, lambda page=saved_page: self._finish_startup(page))

    def _finish_startup(self, saved_page: str) -> None:
        """Restore UI state once, after Tk has entered its event loop."""
        self._startup_callback_id = None
        if self._startup_finished or self._closing_requested:
            return
        self._startup_finished = True
        if self._original_evidence_error:
            self.navigate("sources", remember=False)
            self._show_original_evidence_notice()
            return
        self.navigate(saved_page, remember=False)

    def _show_original_evidence_notice(self) -> None:
        """Show at most one startup notice, always from the Tk event loop."""
        if (not self._original_evidence_error or self._original_evidence_notice_shown
                or self._original_evidence_notice_active or self._closing_requested):
            return
        self._original_evidence_notice_shown = True
        self._original_evidence_notice_active = True
        try:
            messagebox.showwarning(
                'Legacy library unavailable',
                self._original_evidence_error
                + '\n\nReselect the authorised CSV.',
                parent=self,
            )
        finally:
            self._original_evidence_notice_active = False

    def _ensure_known_mirips_articles(self) -> None:
        assert self.project is not None
        self._original_evidence_error = ""
        if getattr(self.project,'is_generic',False) and not self.project.get_meta('original_evidence_config'):
            self.project.sync_working_csv()
            return
        try:
            _records, stats = self.project.verified_original_evidence()
            if stats["records"] != KNOWN_MIRIPS_V1_RECORDS:
                raise ValueError('Wrong library count.')
        except (OSError, ValueError) as error:
            self._original_evidence_error = str(error)
        self.project.sync_working_csv()

    def _build_shell(self) -> None:
        self._clear_root()
        shell = ctk.CTkFrame(self, fg_color="transparent")
        shell.grid(row=0, column=0, sticky="nsew")
        shell.grid_rowconfigure(0, weight=1)
        shell.grid_columnconfigure(1, weight=1)

        sidebar = ctk.CTkFrame(
            shell,
            width=196,
            fg_color=COLORS["nav"],
            corner_radius=0,
            border_width=0,
        )
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(7, weight=1)
        sidebar.grid_columnconfigure(0, weight=1)

        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=18, pady=(26, 30))
        brand.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            brand,
            text="M",
            width=42,
            height=42,
            corner_radius=5,
            fg_color=COLORS["accent"],
            text_color=COLORS["white"],
            font=font(14, "bold"),
        ).grid(row=0, column=0, padx=(0, 10))
        ctk.CTkLabel(
            brand,
            text="MIRIPS v2\nReview workspace",
            text_color=COLORS["ink"],
            font=font(12, "bold"),
            justify="left",
            anchor="w",
        ).grid(row=0, column=1, sticky="w")

        nav = (
            ("summary", 'Home'),
            ("sources", 'Bibliographic search'),
            ("review", 'Screening'),
            ("results", 'Results'),
            ("overview", "Screening Overview"),
            ("projects", 'Projects and criteria'),
        )
        for row, (key, label) in enumerate(nav, start=1):
            button = ctk.CTkButton(
                sidebar,
                text=label,
                command=lambda selected=key: self.navigate(selected),
                height=44,
                corner_radius=5,
                anchor="w",
                fg_color="transparent",
                hover_color=COLORS["nav_active"],
                text_color=COLORS["nav_text"],
                font=font(13, "medium"),
            )
            button.grid(row=row, column=0, sticky="ew", padx=14, pady=3)
            self.nav_buttons[key] = button

        ctk.CTkButton(
            sidebar,
            text='Export and backup',
            command=self._open_export_dialog,
            height=40,
            corner_radius=5,
            anchor="w",
            fg_color="transparent",
            hover_color=COLORS["nav_active"],
            text_color=COLORS["nav_text"],
            font=font(10, "bold"),
        ).grid(row=8, column=0, sticky="ew", padx=14, pady=(10, 16))
        ctk.CTkLabel(sidebar, textvariable=self.work_status, wraplength=190,
                     justify="left", anchor="sw", font=font(10), text_color=COLORS["nav_text"]).grid(
                         row=7, column=0, sticky="sew", padx=20, pady=12)

        self.page_container = ctk.CTkFrame(
            shell,
            fg_color=COLORS["surface"],
            corner_radius=0,
            border_width=0,
            border_color=COLORS["border"],
        )
        self.page_container.grid(row=0, column=1, sticky="nsew", padx=0, pady=0)
        self.page_container.grid_rowconfigure(0, weight=1)
        self.page_container.grid_columnconfigure(0, weight=1)

    def navigate(self, page: str, *, remember: bool = True) -> None:
        if not self.project or not self.page_container:
            return
        if remember and self._startup_callback_id is not None:
            self.after_cancel(self._startup_callback_id)
            self._startup_callback_id=None
            self._startup_finished=True
        self._remember_review_position()
        self._article_review = None
        self.current_page = page
        if remember:
            self.project.set_meta("ui_last_page", page)
        review_pages = {"review", "duplicates", "screening", "fulltext", "final"}
        active_page = "review" if page in review_pages else page
        for key, button in self.nav_buttons.items():
            active = key == active_page
            button.configure(
                fg_color=COLORS["nav_active"] if active else "transparent",
                text_color=COLORS["ink"] if active else COLORS["nav_text"],
            )
        for child in self.page_container.winfo_children():
            child.destroy()
        builders = {
            "summary": self._summary_page,
            "sources": self._sources_page,
            "review": self._review_page,
            "duplicates": self._duplicates_page,
            "screening": self._screening_page,
            "fulltext": self._fulltext_page,
            "final": self._final_page,
            "results": self._results_page,
            "overview": self._overview_page,
            "projects": self._projects_page,
        }
        builders[page]()

    def _review_page(self) -> None:
        if not self.project.has_import():
            self._fulltext_page()
            return
        last_stage = self.project.get_meta("ui_review_last_stage", "")
        if last_stage in {"screening", "final", "duplicates", "fulltext"}:
            {"screening": self._screening_page, "final": self._final_page,
             "duplicates": self._duplicates_page, "fulltext": self._fulltext_page}[last_stage]()
            return
        stats = self.project.dashboard_stats()
        if stats["possible"]:
            self._duplicates_page()
        elif stats["screen_pending"]:
            self._screening_page()
        elif stats["fulltext_pending"]:
            self._fulltext_page()
        elif stats["final_pending"]:
            self._final_page()
        elif stats["new"]:
            self._screening_page()
        else:
            self._duplicates_page()

    def _review_stage_bar(self, parent: ctk.CTkFrame, active: str) -> None:
        self.current_page = active
        self.project.set_meta("ui_last_page", active)
        self.project.set_meta("ui_review_last_stage", active)
        stats = self.project.dashboard_stats()
        stages = (
            ("duplicates", 'Duplicate checks', stats["possible"]),
            ("screening", 'Title and abstract', stats["screen_pending"]),
            ("fulltext", 'Full-text retrieval', stats["fulltext_pending"]),
            ("final", 'Eligibility', stats["final_pending"]),
        )
        bar = ctk.CTkFrame(parent, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        bar.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            bar,
            text='Stage',
            text_color=COLORS["muted"],
            font=font(10, "bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        labels: list[str] = []
        targets: dict[str, str] = {}
        active_label = ""
        active_pending = 0
        for page, label, pending in stages:
            display = f"{label} · {pending}" if pending else label
            labels.append(display)
            targets[display] = page
            if page == active:
                active_label = display
                active_pending = pending
        selected_var = ctk.StringVar(value=active_label)
        stage_menu = ctk.CTkOptionMenu(
            bar,
            values=labels,
            variable=selected_var,
            command=lambda value: self.navigate(targets[value]),
            width=220,
            height=38,
            fg_color=COLORS["surface_alt"],
            button_color=COLORS["teal"],
            text_color=COLORS["ink"],
            font=font(10, "bold"),
        )
        stage_menu.grid(row=0, column=1, sticky="w")
        stage_count = ctk.CTkLabel(
            bar,
            text=f"{active_pending} pending" if active_pending else 'Nothing pending',
            text_color=COLORS["amber"] if active_pending else COLORS["green"],
            font=font(10, "bold"),
            anchor="e",
        )
        stage_count.grid(row=0, column=2, sticky="e")
        self._review_stage_widgets = (stage_menu, selected_var, stage_count, targets)

    def _page(self, title: str, subtitle: str) -> ctk.CTkFrame:
        assert self.page_container is not None
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_rowconfigure(1, weight=1)
        page.grid_columnconfigure(0, weight=1)
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 16))
        if self.is_demo:
            ctk.CTkLabel(header,text='DEMONSTRATION  ·  FICTIONAL DATA  ·  OFFLINE',font=font(11,'medium'),
                         text_color=COLORS['teal'],anchor='w').pack(fill='x',pady=(0,8))
        ctk.CTkLabel(
            header,
            text=title,
            text_color=COLORS["ink"],
            font=font(24, "bold"),
            anchor="w",
        ).pack(fill="x")
        if subtitle.strip():
            ctk.CTkLabel(
                header,
                text=subtitle,
                text_color=COLORS["ink_secondary"],
                font=font(11),
                anchor="w",
            ).pack(fill="x", pady=(3, 0))
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=22, pady=(0, 16))
        return body

    def _legacy_summary_page(self) -> None:
        host = self._page('Screening workspace', self.project.name)
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        body = ctk.CTkFrame(host, fg_color="transparent")
        body.grid(row=0, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        stats = self.project.dashboard_stats()
        has_import = self.project.has_import()

        if not has_import:
            eyebrow = 'REVIEW STATUS'
            action = 'Configure sources'
            description = 'Configure criteria and sources.'
            button_text, target = 'Bibliographic search', "sources"
            focus_value, focus_label, focus_color = stats["historical"], "protected records", "teal"
        elif stats["possible"]:
            eyebrow = 'CURRENT QUEUE'
            action = f"Review {stats['possible']} possible matches"
            description = "Review possible matches before treating these records as new publications."
            button_text, target = 'Review matches', "duplicates"
            focus_value, focus_label, focus_color = stats["possible"], 'pending', "amber"
        elif stats["screen_pending"]:
            eyebrow = 'CURRENT QUEUE'
            action = f"Continue with {stats['screen_pending']} titles and abstracts"
            description = "Include, exclude or mark each new record as uncertain according to the protocol."
            button_text, target = "Continue screening", "screening"
            focus_value, focus_label, focus_color = stats["screen_pending"], 'pending', "teal"
        elif stats["fulltext_pending"]:
            eyebrow = 'CURRENT QUEUE'
            action = f"Follow up on {stats['fulltext_pending']} full-text reports"
            description = "Document reports already retrieved and those requiring follow-up."
            button_text, target = "Review retrieval", "fulltext"
            focus_value, focus_label, focus_color = stats["fulltext_pending"], "pending reports", "amber"
        elif stats["final_pending"]:
            eyebrow = 'CURRENT QUEUE'
            action = f"Assess {stats['final_pending']} full-text reports"
            description = "Assess final eligibility against the full text and retain the reason."
            button_text, target = "Assess eligibility", "final"
            focus_value, focus_label, focus_color = stats["final_pending"], "pending decisions", "teal"
        else:
            eyebrow = "REVIEW UP TO DATE"
            action = "All new records have a decision"
            description = "Export the current project or start another search."
            button_text, target = "View results", "export"
            focus_value, focus_label, focus_color = stats["final_include"], "finally included", "green"

        hero = SurfaceCard(body)
        hero.grid(row=0, column=0, sticky="ew")
        hero.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            hero,
            text=eyebrow,
            text_color=COLORS["teal"],
            font=font(10, "bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=(26, 18), pady=(24, 7))
        ctk.CTkLabel(
            hero,
            text=action,
            text_color=COLORS["ink"],
            font=font(23, "bold"),
            anchor="w",
            justify="left",
            wraplength=610,
        ).grid(row=1, column=0, sticky="ew", padx=(26, 18))
        ctk.CTkLabel(
            hero,
            text=description,
            text_color=COLORS["ink_secondary"],
            font=font(11),
            anchor="w",
            justify="left",
            wraplength=610,
        ).grid(row=2, column=0, sticky="ew", padx=(26, 18), pady=(8, 18))
        action_command = self._open_export_dialog if target == "export" else lambda: self.navigate(target)
        primary_button(hero, button_text, action_command, width=164).grid(
            row=3, column=0, sticky="w", padx=(26, 18), pady=(0, 24)
        )

        focus = ctk.CTkFrame(
            hero,
            width=220,
            fg_color=COLORS[f"{focus_color}_soft"] if f"{focus_color}_soft" in COLORS else COLORS["surface_alt"],
            corner_radius=5,
        )
        focus.grid(row=0, column=1, rowspan=4, sticky="ns", padx=(0, 22), pady=22)
        focus.grid_propagate(False)
        ctk.CTkLabel(
            focus,
            text=str(focus_value),
            text_color=COLORS[focus_color],
            font=font(28, "bold"),
        ).pack(pady=(32, 0))
        ctk.CTkLabel(
            focus,
            text=focus_label,
            text_color=COLORS["ink_secondary"],
            font=font(11, "bold"),
        ).pack(pady=(0, 24))

        if has_import:
            summary = SurfaceCard(body)
            summary.grid(row=1, column=0, sticky="ew", pady=(14, 0))
            pending = (
                stats["possible"]
                + stats["screen_pending"]
                + stats["fulltext_pending"]
                + stats["final_pending"]
            )
            metrics = (
                ("New records", stats["new"], "teal"),
                ('Pending', pending, "amber"),
                ("Included", stats["final_include"], "green"),
                ('Protected library', stats["historical"], "ink"),
            )
            for column, (label, value, accent) in enumerate(metrics):
                summary.grid_columnconfigure(column, weight=1)
                metric = ctk.CTkFrame(summary, fg_color="transparent")
                metric.grid(row=0, column=column, sticky="ew", padx=12, pady=14)
                ctk.CTkLabel(
                    metric,
                    text=str(value),
                    text_color=COLORS[accent],
                    font=font(23, "bold"),
                    anchor="w",
                ).pack(fill="x")
                ctk.CTkLabel(
                    metric,
                    text=label,
                    text_color=COLORS["muted"],
                    font=font(9, "bold"),
                    anchor="w",
                ).pack(fill="x")

    def _sources_page(self) -> None:
        body = self._page('Bibliographic search', "")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        scroll = ctk.CTkScrollableFrame(body, fg_color="transparent")
        scroll.grid(row=0, column=0, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)

        corpus_card = SurfaceCard(scroll)
        corpus_card.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        corpus_card.grid_columnconfigure(0, weight=1)
        try:
            _, evidence_stats = self.project.verified_original_evidence()
            evidence_text = (
                f"Verified library: {evidence_stats['records']} publications "
                "(separate library)."
            )
        except (OSError, ValueError) as error:
            evidence_text = str(error)
        ctk.CTkLabel(corpus_card, text=evidence_text, font=font(12), anchor="w", justify="left", wraplength=700).grid(row=0, column=0, sticky="ew", padx=18, pady=(12, 6))
        quiet_button(corpus_card, 'Select legacy CSV…', self._select_original_evidence).grid(row=1, column=0, sticky="w", padx=18, pady=(0, 12))
        try:
            _, corpus_stats = self.project.verified_corpus()
            corpus_text = f"Historical corpus: {corpus_stats['records']:,}. Separate library: {self.project.historical_count()}."
        except (OSError, ValueError) as error:
            corpus_text = str(error)
        ctk.CTkLabel(corpus_card, text=corpus_text, font=font(12), anchor="w", justify="left", wraplength=700).grid(row=2, column=0, sticky="ew", padx=18, pady=(4, 6))
        quiet_button(corpus_card, 'Select historical CSV…', self._select_screening_corpus).grid(row=3, column=0, sticky="w", padx=18, pady=(0, 12))
        quiet_button(corpus_card, 'Export library audit…', self._export_screening_audit).grid(row=4, column=0, sticky="w", padx=18, pady=(0, 12))
        if self.project.is_generic:
            for widget in corpus_card.winfo_children(): widget.destroy()
            ctk.CTkLabel(corpus_card,text='Independent project: import sources and configure criteria. No legacy corpus required.',
                         font=font(12),wraplength=700,justify='left').grid(row=0,column=0,padx=18,pady=16,sticky='ew')

        api_card = SurfaceCard(scroll)
        api_card.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        api_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(api_card, text='BIBLIOGRAPHIC SEARCH', font=font(11, "bold"), text_color=COLORS["teal"], anchor="w").grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(16, 4))
        ctk.CTkLabel(api_card, text='Select providers. Records are imported and compared before screening.', font=font(11), text_color=COLORS["ink_secondary"], anchor="w", wraplength=720, justify="left").grid(row=1, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 12))

        provider_wrap = ctk.CTkFrame(api_card, fg_color="transparent")
        provider_wrap.grid(row=2, column=0, columnspan=2, sticky="ew", padx=18)
        for column in range(3):
            provider_wrap.grid_columnconfigure(column, weight=1)
        self.api_provider_vars = {}
        elsevier_connected = bool(self.api_credentials.elsevier_api_key.strip())
        wos_connected = bool(self.api_credentials.wos_api_key.strip())
        provider_labels = (
            ("PubMed", "PubMed", True),
            ("Europe PMC", "Europe PMC", True),
            ("Scopus", "Scopus", elsevier_connected),
            ("Embase", "Embase", elsevier_connected),
            ("Web of Science", "Web of Science", wos_connected),
        )
        self.api_provider_checkboxes = {}
        for index, (provider, label, available) in enumerate(provider_labels):
            variable = ctk.BooleanVar(value=provider == "PubMed")
            self.api_provider_vars[provider] = variable
            checkbox = ctk.CTkCheckBox(
                provider_wrap,
                text=label if available else f"{label} · not connected",
                variable=variable,
                width=190,
                checkbox_width=20,
                checkbox_height=20,
                corner_radius=5,
                border_color=COLORS["border_strong"],
                fg_color=COLORS["teal"],
                hover_color=COLORS["teal_hover"],
                text_color=COLORS["ink"],
                font=font(10, "bold"),
                state="normal" if available else "disabled",
            )
            checkbox.grid(
                row=index // 3,
                column=index % 3,
                sticky="w",
                padx=(0, 12),
                pady=(0, 8 if index < 3 else 0),
            )
            self.api_provider_checkboxes[provider] = checkbox

        connection_summary = 'PubMed and Europe PMC ready'
        if elsevier_connected:
            connection_summary += ' · Elsevier key saved'
        if wos_connected:
            connection_summary += ' · Clarivate connected'
        connection_bar = ctk.CTkFrame(api_card, fg_color=COLORS["surface_alt"], corner_radius=5)
        connection_bar.grid(row=3, column=0, columnspan=2, sticky="ew", padx=18, pady=(12, 0))
        connection_bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            connection_bar,
            text=connection_summary,
            font=font(10, "bold"),
            text_color=COLORS["ink_secondary"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=12, pady=10)
        quiet_button(
            connection_bar,
            'Configure access',
            self._open_connections,
            width=142,
        ).grid(row=0, column=1, padx=10, pady=7)

        api_actions = ctk.CTkFrame(api_card, fg_color="transparent")
        api_actions.grid(row=4, column=0, columnspan=2, sticky="ew", padx=18, pady=(12, 16))
        api_actions.grid_columnconfigure(0, weight=1)
        self.api_status_label = ctk.CTkLabel(api_actions, text='Queries are retained for traceability.', font=font(10), text_color=COLORS["ink_secondary"], anchor="w", wraplength=420, justify="left")
        self.api_status_label.grid(row=0, column=0, sticky="ew")
        quiet_button(api_actions, 'Edit strategy', self._edit_api_queries, width=132).grid(row=0, column=1, padx=(8, 8))
        self.api_cancel_button = quiet_button(api_actions, 'Cancel', self._cancel_api_search, width=92)
        self.api_cancel_button.grid(row=0, column=2, padx=(0, 8))
        self.api_cancel_button.grid_remove()
        self.api_search_button = primary_button(api_actions, 'Bibliographic search', self._run_api_search, width=142)
        self.api_search_button.grid(row=0, column=3, sticky="e")
        self.api_status_label.configure(text=self._search_message)
        if self._api_busy:
            self.api_search_button.configure(state="disabled", text='Comparing…' if self._api_phase == "import" else 'Searching…')
            if self._api_phase == "search":
                self.api_cancel_button.grid()

        source_card = SurfaceCard(scroll)
        source_card.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        source_card.grid_columnconfigure(0, weight=1)
        self.source_name_var = ctk.StringVar(value="Scopus")
        self.source_file_var = ctk.StringVar(value="")
        self.strategy_file_var = ctk.StringVar(value="")
        ctk.CTkLabel(
            source_card,
            text='Direct access unavailable?',
            font=font(11, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 2))
        ctk.CTkLabel(
            source_card,
            text='Copy the query, use your library access and import the export.',
            font=font(10),
            text_color=COLORS["ink_secondary"],
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 14))
        quiet_button(
            source_card,
            'Manual search / import',
            self._open_manual_import,
            width=220,
        ).grid(row=0, column=1, rowspan=2, padx=(8, 18), pady=12)

        with self.project.connection() as connection:
            rows = connection.execute("SELECT * FROM imports ORDER BY import_id DESC").fetchall()
        if rows:
            list_card = SurfaceCard(scroll)
            list_card.grid(row=3, column=0, sticky="ew")
            list_card.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(list_card, text='IMPORTED SEARCHES', font=font(10, "bold"), text_color=COLORS["muted"], anchor="w").grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 8))
            tree = ttk.Treeview(list_card, columns=("source", "method", "count", "date"), show="headings", height=min(6, len(rows)), style="MIRIPS.Treeview")
            for column, label, width in (("source", "BASE", 210), ("method", "ORIGEN", 110), ("count", "REGISTROS", 100), ("date", "FECHA", 120)):
                tree.heading(column, text=label)
                tree.column(column, width=width, stretch=column == "source")
            for row in rows:
                method = 'Direct search' if row["retrieval_method"] == "API" else 'File'
                tree.insert("", "end", values=(row["source_database"], method, row["records_retrieved"], row["search_date"] or row["retrieval_date"] or "—"))
            tree.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 16))

    def _open_connections(self) -> None:
        if self._connections_window and self._connections_window.winfo_exists():
            self._connections_window.focus()
            return
        window = ctk.CTkToplevel(self)
        self._connections_window = window
        window.title('Institutional access · MIRIPS')
        window.geometry("700x430")
        window.minsize(640, 400)
        window.transient(self)
        window.grab_set()
        window.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            window,
            text='Institutional access',
            font=font(22, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 4))
        ctk.CTkLabel(
            window,
            text='PubMed and Europe PMC are available. Other providers require authorised access.',
            font=font(11),
            text_color=COLORS["ink_secondary"],
            anchor="w",
            justify="left",
            wraplength=635,
        ).grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 16))

        panel = SurfaceCard(window, fg_color=COLORS["surface_alt"])
        panel.grid(row=2, column=0, sticky="ew", padx=26)
        panel.grid_columnconfigure(1, weight=1)
        elsevier_connected = bool(self.api_credentials.elsevier_api_key.strip())
        wos_connected = bool(self.api_credentials.wos_api_key.strip())
        rows = (
            (
                "Scopus",
                'Key saved' if elsevier_connected else 'Not connected',
                COLORS["green"] if elsevier_connected else COLORS["muted"],
                self._open_scopus_setup,
            ),
            (
                "Embase",
                'Key present; test access' if elsevier_connected else 'Not connected',
                COLORS["amber"] if elsevier_connected else COLORS["muted"],
                self._open_embase_setup,
            ),
            (
                "Web of Science",
                'Expanded connected' if wos_connected else 'Not connected',
                COLORS["green"] if wos_connected else COLORS["muted"],
                self._open_wos_setup,
            ),
        )
        for row, (provider, status, color, command) in enumerate(rows):
            ctk.CTkLabel(
                panel,
                text=provider,
                font=font(11, "bold"),
                text_color=COLORS["ink"],
                anchor="w",
                width=150,
            ).grid(row=row, column=0, sticky="w", padx=(16, 8), pady=12)
            ctk.CTkLabel(
                panel,
                text=status,
                font=font(10),
                text_color=color,
                anchor="w",
            ).grid(row=row, column=1, sticky="ew", padx=8, pady=12)
            quiet_button(
                panel,
                "Administrar" if status != 'Not connected' else 'Connect',
                lambda selected=command: self._open_connection_setup(selected),
                width=118,
            ).grid(row=row, column=2, padx=(8, 12), pady=8)

        quiet_button(window, 'Close', window.destroy, width=100).grid(
            row=3, column=0, sticky="e", padx=26, pady=(18, 24)
        )

    def _open_connection_setup(self, command) -> None:
        if self._connections_window and self._connections_window.winfo_exists():
            self._connections_window.grab_release()
            self._connections_window.destroy()
        self._connections_window = None
        command()

    def _open_manual_import(self) -> None:
        if self._manual_import_window and self._manual_import_window.winfo_exists():
            self._manual_import_window.focus()
            return
        window = ctk.CTkToplevel(self)
        self._manual_import_window = window
        window.title('Manual import · MIRIPS')
        window.geometry("760x540")
        window.minsize(700, 500)
        window.transient(self)
        window.grab_set()
        window.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            window,
            text='Add a manual search',
            font=font(22, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 4))
        ctk.CTkLabel(
            window,
            text='Use this for results exported through your library.',
            font=font(11),
            text_color=COLORS["ink_secondary"],
            anchor="w",
            justify="left",
            wraplength=690,
        ).grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 14))

        guided = SurfaceCard(window, fg_color=COLORS["surface_alt"])
        guided.grid(row=2, column=0, sticky="ew", padx=26, pady=(0, 14))
        ctk.CTkLabel(
            guided,
            text='1  COPY QUERY AND OPEN PROVIDER',
            font=font(10, "bold"),
            text_color=COLORS["teal"],
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 8))
        buttons = ctk.CTkFrame(guided, fg_color="transparent")
        buttons.pack(fill="x", padx=16)
        for index, provider in enumerate(DATABASE_URLS):
            quiet_button(
                buttons,
                provider,
                lambda selected=provider: self._open_guided_database(selected),
                width=170,
            ).pack(
                side="left",
                fill="x",
                expand=True,
                padx=(0 if index == 0 else 4, 0 if index == 2 else 4),
            )
        self.guided_search_status = ctk.CTkLabel(
            guided,
            text='The query will be copied.',
            font=font(9),
            text_color=COLORS["ink_secondary"],
            anchor="w",
        )
        self.guided_search_status.pack(fill="x", padx=16, pady=(8, 14))

        form = ctk.CTkFrame(window, fg_color="transparent")
        form.grid(row=3, column=0, sticky="ew", padx=26)
        form.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(form, text='2  IMPORT THE EXPORT', font=font(10, "bold"), text_color=COLORS["teal"], anchor="w").grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        ctk.CTkOptionMenu(form, values=list(SOURCE_OPTIONS), variable=self.source_name_var, width=160, height=38, fg_color=COLORS["surface_alt"], button_color=COLORS["teal"], text_color=COLORS["ink"], font=font(10)).grid(row=1, column=0, padx=(0, 8), pady=4)
        ctk.CTkEntry(form, textvariable=self.source_file_var, placeholder_text='Export file…', height=38, fg_color=COLORS["surface_inset"], border_color=COLORS["border"], font=font(10)).grid(row=1, column=1, sticky="ew", pady=4)
        quiet_button(form, 'Choose file', self._pick_source_file, width=112).grid(row=1, column=2, padx=(8, 0), pady=4)
        ctk.CTkEntry(form, textvariable=self.strategy_file_var, placeholder_text='Strategy or protocol (optional)', height=36, fg_color=COLORS["surface_inset"], border_color=COLORS["border"], font=font(10)).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 4))
        quiet_button(form, "Attach", self._pick_strategy, width=112).grid(row=2, column=2, padx=(8, 0), pady=(6, 4))

        actions = ctk.CTkFrame(window, fg_color="transparent")
        actions.grid(row=4, column=0, sticky="e", padx=26, pady=(18, 24))
        quiet_button(actions, 'Cancel', window.destroy, width=100).pack(side="left", padx=(0, 8))
        self.manual_import_button = primary_button(actions, 'Import and compare', self._add_source, width=154)
        self.manual_import_button.pack(side="left")

    def _pick_source_file(self) -> None:
        value = filedialog.askopenfilename(title='Bibliographic export', filetypes=[('Bibliographic files', "*.csv *.tsv *.ris *.bib *.bibtex *.nbib *.txt"), ("Todos", "*.*")])
        if value:
            self.source_file_var.set(value)

    def _pick_strategy(self) -> None:
        value = filedialog.askopenfilename(title='Search strategy', filetypes=[('Text', "*.txt *.md *.docx *.pdf"), ("Todos", "*.*")])
        if value:
            self.strategy_file_var.set(value)

    def _open_guided_database(self, provider: str) -> None:
        query = self.api_queries[provider]
        self.clipboard_clear()
        self.clipboard_append(query)
        self.update_idletasks()
        self.source_name_var.set(provider)
        self.guided_search_status.configure(
            text=f"{provider} query copied. Use advanced search and export.",
            text_color=COLORS["green"],
        )
        webbrowser.open(DATABASE_URLS[provider])

    def _open_scopus_setup(self) -> None:
        if self._scopus_setup_window and self._scopus_setup_window.winfo_exists():
            self._scopus_setup_window.focus()
            return
        window = ctk.CTkToplevel(self)
        self._scopus_setup_window = window
        window.title('Scopus access')
        window.geometry("660x540")
        window.minsize(600, 500)
        window.transient(self)
        window.grab_set()
        window.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            window,
            text='Connect Scopus',
            font=font(22, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 4))
        ctk.CTkLabel(
            window,
            text='Windows stores keys encrypted; never in CSV.',
            font=font(11),
            text_color=COLORS["ink_secondary"],
            anchor="w",
            justify="left",
            wraplength=595,
        ).grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 16))

        steps = SurfaceCard(window, fg_color=COLORS["surface_alt"])
        steps.grid(row=2, column=0, sticky="ew", padx=26, pady=(0, 16))
        ctk.CTkLabel(
            steps,
            text='1 Sign in to Elsevier.\n2 Request a key.\n3 Paste and test.',
            font=font(11, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
            justify="left",
        ).pack(fill="x", padx=16, pady=(14, 8))
        quiet_button(
            steps,
            'Elsevier portal',
            lambda: webbrowser.open(ELSEVIER_API_KEY_URL),
            width=180,
        ).pack(anchor="w", padx=16, pady=(0, 14))

        form = ctk.CTkFrame(window, fg_color="transparent")
        form.grid(row=3, column=0, sticky="ew", padx=26)
        form.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(form, text='ELSEVIER API KEY', font=font(9, "bold"), text_color=COLORS["muted"], anchor="w").grid(row=0, column=0, sticky="ew")
        key_var = ctk.StringVar(value=self.api_credentials.elsevier_api_key)
        token_var = ctk.StringVar(value=self.api_credentials.elsevier_inst_token)
        key_entry = ctk.CTkEntry(
            form,
            textvariable=key_var,
            show="•",
            height=40,
            placeholder_text='Paste key',
            fg_color=COLORS["surface_inset"],
            border_color=COLORS["border"],
        )
        key_entry.grid(row=1, column=0, sticky="ew", pady=(4, 12))
        ctk.CTkLabel(form, text='INSTITUTIONAL TOKEN · OPTIONAL', font=font(9, "bold"), text_color=COLORS["muted"], anchor="w").grid(row=2, column=0, sticky="ew")
        ctk.CTkEntry(
            form,
            textvariable=token_var,
            show="•",
            height=40,
            placeholder_text='Only if supplied',
            fg_color=COLORS["surface_inset"],
            border_color=COLORS["border"],
        ).grid(row=3, column=0, sticky="ew", pady=(4, 5))
        ctk.CTkLabel(
            form,
            text='Off-campus access may need a token.',
            font=font(9),
            text_color=COLORS["ink_secondary"],
            anchor="w",
        ).grid(row=4, column=0, sticky="ew")

        actions = ctk.CTkFrame(window, fg_color="transparent")
        actions.grid(row=4, column=0, sticky="e", padx=26, pady=(18, 24))
        if self.api_credentials.elsevier_api_key:
            quiet_button(actions, 'Disconnect', self._disconnect_scopus, width=110).pack(side="left", padx=(0, 8))
        quiet_button(actions, 'Cancel', window.destroy, width=100).pack(side="left", padx=(0, 8))
        save_button = primary_button(actions, 'Test and save', lambda: None, width=150)
        save_button.configure(
            command=lambda: self._test_and_save_scopus(
                key_var.get(), token_var.get(), save_button
            )
        )
        save_button.pack(side="left")
        key_entry.focus()

    def _test_and_save_scopus(self, api_key: str, inst_token: str, button: ctk.CTkButton) -> None:
        api_key = api_key.strip()
        inst_token = inst_token.strip()
        if not api_key:
            messagebox.showwarning('Missing key', 'Enter the key first.')
            return
        button.configure(state="disabled", text='Testing…')
        credentials = ApiCredentials(
            ncbi_email=self.api_credentials.ncbi_email,
            ncbi_api_key=self.api_credentials.ncbi_api_key,
            elsevier_api_key=api_key,
            elsevier_inst_token=inst_token,
            wos_api_key=self.api_credentials.wos_api_key,
        )

        def worker() -> None:
            try:
                total, has_sample = test_scopus_connection(
                    credentials,
                    self.api_queries["Scopus"],
                )
                save_api_credentials(credentials)
            except Exception as error:
                self._post(lambda message=str(error): self._scopus_connection_failed(button, message))
                return
            self._post(
                lambda: self._scopus_connection_saved(credentials, total, has_sample),
            )

        threading.Thread(target=worker, daemon=True).start()

    def _scopus_connection_failed(self, button: ctk.CTkButton, error: str) -> None:
        self._safe_button(button, state="normal", text='Test and save')
        messagebox.showerror(
            'Scopus unavailable',
            error
            + "\n\nSi la clave es nueva, prueba dentro de la red de la universidad. Si sigue igual, solicita a la biblioteca o a Elsevier un Institutional Token.",
        )

    def _scopus_connection_saved(
        self,
        credentials: ApiCredentials,
        total: int,
        has_sample: bool,
    ) -> None:
        self.api_credentials = credentials
        if self._scopus_setup_window and self._scopus_setup_window.winfo_exists():
            self._scopus_setup_window.grab_release()
            self._scopus_setup_window.destroy()
        self._scopus_setup_window = None
        messagebox.showinfo(
            'Scopus connected',
            f"Connection succeeded ({total:,} results available)."
            + ("" if has_sample else ' No sample returned.'),
        )
        self.navigate("sources")

    def _open_embase_setup(self) -> None:
        if self._embase_setup_window and self._embase_setup_window.winfo_exists():
            self._embase_setup_window.focus()
            return
        window = ctk.CTkToplevel(self)
        self._embase_setup_window = window
        window.title('Embase access')
        window.geometry("720x650")
        window.minsize(660, 600)
        window.transient(self)
        window.grab_set()
        window.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            window,
            text='Connect Embase',
            font=font(22, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 4))
        ctk.CTkLabel(
            window,
            text='Embase needs separate entitlement.',
            font=font(11),
            text_color=COLORS["ink_secondary"],
            anchor="w",
            justify="left",
            wraplength=655,
        ).grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 14))

        steps = SurfaceCard(window, fg_color=COLORS["surface_alt"])
        steps.grid(row=2, column=0, sticky="ew", padx=26, pady=(0, 14))
        ctk.CTkLabel(
            steps,
            text=(
                "1 Create a key.\n2 Request Embase entitlement.\n3 Test access here."
            ),
            font=font(11, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
            justify="left",
        ).pack(fill="x", padx=16, pady=(14, 8))
        links = ctk.CTkFrame(steps, fg_color="transparent")
        links.pack(fill="x", padx=16, pady=(0, 14))
        quiet_button(
            links,
            'Create / view key',
            lambda: webbrowser.open(ELSEVIER_API_KEY_URL),
            width=142,
        ).pack(side="left", padx=(0, 8))
        quiet_button(
            links,
            'Request access',
            lambda: webbrowser.open(ELSEVIER_API_ACCESS_URL),
            width=142,
        ).pack(side="left", padx=(0, 8))
        quiet_button(
            links,
            'Elsevier support',
            lambda: webbrowser.open(ELSEVIER_API_SUPPORT_URL),
            width=142,
        ).pack(side="left", padx=(0, 8))
        quiet_button(
            links,
            'Copy request',
            self._copy_embase_access_request,
            width=130,
        ).pack(side="left")

        form = ctk.CTkFrame(window, fg_color="transparent")
        form.grid(row=3, column=0, sticky="ew", padx=26)
        form.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(form, text='ELSEVIER API KEY', font=font(9, "bold"), text_color=COLORS["muted"], anchor="w").grid(row=0, column=0, sticky="ew")
        key_var = ctk.StringVar(value=self.api_credentials.elsevier_api_key)
        token_var = ctk.StringVar(value=self.api_credentials.elsevier_inst_token)
        key_entry = ctk.CTkEntry(
            form,
            textvariable=key_var,
            show="•",
            height=40,
            placeholder_text='Paste Elsevier key',
            fg_color=COLORS["surface_inset"],
            border_color=COLORS["border"],
        )
        key_entry.grid(row=1, column=0, sticky="ew", pady=(4, 12))
        ctk.CTkLabel(form, text='INSTITUTIONAL TOKEN · OPTIONAL', font=font(9, "bold"), text_color=COLORS["muted"], anchor="w").grid(row=2, column=0, sticky="ew")
        ctk.CTkEntry(
            form,
            textvariable=token_var,
            show="•",
            height=40,
            placeholder_text='Only if supplied by your library',
            fg_color=COLORS["surface_inset"],
            border_color=COLORS["border"],
        ).grid(row=3, column=0, sticky="ew", pady=(4, 5))
        ctk.CTkLabel(
            form,
            text='Web subscription does not grant API access.',
            font=font(9),
            text_color=COLORS["ink_secondary"],
            anchor="w",
        ).grid(row=4, column=0, sticky="ew")

        actions = ctk.CTkFrame(window, fg_color="transparent")
        actions.grid(row=4, column=0, sticky="e", padx=26, pady=(18, 24))
        if self.api_credentials.elsevier_api_key:
            quiet_button(actions, 'Clear Elsevier key', self._disconnect_scopus, width=150).pack(side="left", padx=(0, 8))
        quiet_button(actions, 'Cancel', window.destroy, width=100).pack(side="left", padx=(0, 8))
        save_button = primary_button(actions, 'Test and save', lambda: None, width=150)
        save_button.configure(
            command=lambda: self._test_and_save_embase(
                key_var.get(), token_var.get(), save_button
            )
        )
        save_button.pack(side="left")
        key_entry.focus()

    def _copy_embase_access_request(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(EMBASE_ACCESS_REQUEST)
        self.update_idletasks()
        messagebox.showinfo(
            'Request copied',
            'Support text copied.',
        )

    def _test_and_save_embase(self, api_key: str, inst_token: str, button: ctk.CTkButton) -> None:
        api_key = api_key.strip()
        inst_token = inst_token.strip()
        if not api_key:
            messagebox.showwarning('Missing key', 'Enter the key first.')
            return
        button.configure(state="disabled", text='Testing…')
        credentials = ApiCredentials(
            ncbi_email=self.api_credentials.ncbi_email,
            ncbi_api_key=self.api_credentials.ncbi_api_key,
            elsevier_api_key=api_key,
            elsevier_inst_token=inst_token,
            wos_api_key=self.api_credentials.wos_api_key,
        )

        def worker() -> None:
            try:
                total, has_sample = test_embase_connection(
                    credentials,
                    self.api_queries["Embase"],
                )
                save_api_credentials(credentials)
            except Exception as error:
                self._post(lambda message=str(error): self._embase_connection_failed(button, message))
                return
            self._post(
                lambda: self._embase_connection_saved(credentials, total, has_sample),
            )

        threading.Thread(target=worker, daemon=True).start()

    def _embase_connection_failed(self, button: ctk.CTkButton, error: str) -> None:
        self._safe_button(button, state="normal", text='Test and save')
        messagebox.showerror(
            'Embase unavailable',
            error
            + '\n\nRequest the separate Embase entitlement.',
        )

    def _embase_connection_saved(
        self,
        credentials: ApiCredentials,
        total: int,
        has_sample: bool,
    ) -> None:
        self.api_credentials = credentials
        if self._embase_setup_window and self._embase_setup_window.winfo_exists():
            self._embase_setup_window.grab_release()
            self._embase_setup_window.destroy()
        self._embase_setup_window = None
        messagebox.showinfo(
            'Embase connected',
            f"Connection succeeded ({total:,} results available)."
            + ("" if has_sample else ' No sample returned.'),
        )
        self.navigate("sources")

    def _open_wos_setup(self) -> None:
        if self._wos_setup_window and self._wos_setup_window.winfo_exists():
            self._wos_setup_window.focus()
            return
        window = ctk.CTkToplevel(self)
        self._wos_setup_window = window
        window.title('Web of Science access')
        window.geometry("720x590")
        window.minsize(660, 550)
        window.transient(self)
        window.grab_set()
        window.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            window,
            text='Connect Web of Science',
            font=font(22, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 4))
        ctk.CTkLabel(
            window,
            text='Expanded is required; Starter is not equivalent.',
            font=font(11),
            text_color=COLORS["ink_secondary"],
            anchor="w",
            justify="left",
            wraplength=655,
        ).grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 14))

        steps = SurfaceCard(window, fg_color=COLORS["surface_alt"])
        steps.grid(row=2, column=0, sticky="ew", padx=26, pady=(0, 14))
        ctk.CTkLabel(
            steps,
            text=(
                "1 Register an application.\n2 Enable Expanded.\n3 Test access here."
            ),
            font=font(11, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
            justify="left",
        ).pack(fill="x", padx=16, pady=(14, 6))
        ctk.CTkLabel(
            steps,
            text='Suggested app ID: mirips-evidence-review',
            font=font(9),
            text_color=COLORS["ink_secondary"],
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 8))
        links = ctk.CTkFrame(steps, fg_color="transparent")
        links.pack(fill="x", padx=16, pady=(0, 14))
        quiet_button(
            links,
            'Register application',
            lambda: webbrowser.open(CLARIVATE_APPLICATIONS_URL),
            width=158,
        ).pack(side="left", padx=(0, 8))
        quiet_button(
            links,
            'View Expanded',
            lambda: webbrowser.open(WOS_EXPANDED_URL),
            width=158,
        ).pack(side="left", padx=(0, 8))
        quiet_button(
            links,
            'Compare Starter',
            lambda: webbrowser.open(WOS_STARTER_URL),
            width=158,
        ).pack(side="left")

        form = ctk.CTkFrame(window, fg_color="transparent")
        form.grid(row=3, column=0, sticky="ew", padx=26)
        form.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(form, text='CLARIVATE API KEY', font=font(9, "bold"), text_color=COLORS["muted"], anchor="w").grid(row=0, column=0, sticky="ew")
        key_var = ctk.StringVar(value=self.api_credentials.wos_api_key)
        key_entry = ctk.CTkEntry(
            form,
            textvariable=key_var,
            show="•",
            height=40,
            placeholder_text='Paste Web of Science Expanded key',
            fg_color=COLORS["surface_inset"],
            border_color=COLORS["border"],
        )
        key_entry.grid(row=1, column=0, sticky="ew", pady=(4, 5))
        ctk.CTkLabel(
            form,
            text='Expanded requires entitlement.',
            font=font(9),
            text_color=COLORS["ink_secondary"],
            anchor="w",
        ).grid(row=2, column=0, sticky="ew")

        actions = ctk.CTkFrame(window, fg_color="transparent")
        actions.grid(row=4, column=0, sticky="e", padx=26, pady=(18, 24))
        if self.api_credentials.wos_api_key:
            quiet_button(actions, 'Disconnect', self._disconnect_wos, width=110).pack(side="left", padx=(0, 8))
        quiet_button(actions, 'Cancel', window.destroy, width=100).pack(side="left", padx=(0, 8))
        save_button = primary_button(actions, 'Test and save', lambda: None, width=150)
        save_button.configure(
            command=lambda: self._test_and_save_wos(key_var.get(), save_button)
        )
        save_button.pack(side="left")
        key_entry.focus()

    def _test_and_save_wos(self, api_key: str, button: ctk.CTkButton) -> None:
        api_key = api_key.strip()
        if not api_key:
            messagebox.showwarning('Missing key', 'Enter the key first.')
            return
        button.configure(state="disabled", text='Testing…')
        credentials = ApiCredentials(
            ncbi_email=self.api_credentials.ncbi_email,
            ncbi_api_key=self.api_credentials.ncbi_api_key,
            elsevier_api_key=self.api_credentials.elsevier_api_key,
            elsevier_inst_token=self.api_credentials.elsevier_inst_token,
            wos_api_key=api_key,
        )

        def worker() -> None:
            try:
                total, has_sample = test_wos_connection(
                    credentials,
                    self.api_queries["Web of Science"],
                )
                save_api_credentials(credentials)
            except Exception as error:
                self._post(lambda message=str(error): self._wos_connection_failed(button, message))
                return
            self._post(
                lambda: self._wos_connection_saved(credentials, total, has_sample),
            )

        threading.Thread(target=worker, daemon=True).start()

    def _wos_connection_failed(self, button: ctk.CTkButton, error: str) -> None:
        self._safe_button(button, state="normal", text='Test and save')
        messagebox.showerror(
            'WoS unavailable',
            error
            + '\n\nCheck Expanded entitlement.',
        )

    def _wos_connection_saved(
        self,
        credentials: ApiCredentials,
        total: int,
        has_sample: bool,
    ) -> None:
        self.api_credentials = credentials
        if self._wos_setup_window and self._wos_setup_window.winfo_exists():
            self._wos_setup_window.grab_release()
            self._wos_setup_window.destroy()
        self._wos_setup_window = None
        messagebox.showinfo(
            'WoS connected',
            f"Connection succeeded ({total:,} results available)."
            + ("" if has_sample else ' No sample returned.'),
        )
        self.navigate("sources")

    @staticmethod
    def _credentials_have_values(credentials: ApiCredentials) -> bool:
        return any(
            (
                credentials.ncbi_email,
                credentials.ncbi_api_key,
                credentials.elsevier_api_key,
                credentials.elsevier_inst_token,
                credentials.wos_api_key,
            )
        )

    def _persist_credentials(self, credentials: ApiCredentials) -> None:
        if self._credentials_have_values(credentials):
            save_api_credentials(credentials)
        else:
            clear_api_credentials()
        self.api_credentials = credentials

    def _disconnect_scopus(self) -> None:
        if not messagebox.askyesno(
            'Clear Elsevier access',
            'Clear saved Elsevier key? Records are retained.',
        ):
            return
        credentials = ApiCredentials(
            ncbi_email=self.api_credentials.ncbi_email,
            ncbi_api_key=self.api_credentials.ncbi_api_key,
            wos_api_key=self.api_credentials.wos_api_key,
        )
        self._persist_credentials(credentials)
        if self._scopus_setup_window and self._scopus_setup_window.winfo_exists():
            self._scopus_setup_window.grab_release()
            self._scopus_setup_window.destroy()
        self._scopus_setup_window = None
        if self._embase_setup_window and self._embase_setup_window.winfo_exists():
            self._embase_setup_window.grab_release()
            self._embase_setup_window.destroy()
        self._embase_setup_window = None
        self.navigate("sources")

    def _disconnect_wos(self) -> None:
        if not messagebox.askyesno(
            'Disconnect WoS',
            'Clear saved Clarivate key? Records are retained.',
        ):
            return
        credentials = ApiCredentials(
            ncbi_email=self.api_credentials.ncbi_email,
            ncbi_api_key=self.api_credentials.ncbi_api_key,
            elsevier_api_key=self.api_credentials.elsevier_api_key,
            elsevier_inst_token=self.api_credentials.elsevier_inst_token,
        )
        self._persist_credentials(credentials)
        if self._wos_setup_window and self._wos_setup_window.winfo_exists():
            self._wos_setup_window.grab_release()
            self._wos_setup_window.destroy()
        self._wos_setup_window = None
        self.navigate("sources")

    def _add_source(self) -> None:
        path = Path(self.source_file_var.get())
        if not path.is_file():
            messagebox.showwarning('Missing file', 'Choose a valid export.')
            return
        strategy = Path(self.strategy_file_var.get()) if self.strategy_file_var.get().strip() else None
        today = date.today().isoformat()
        spec = SourceSpec(
            source_database=self.source_name_var.get(),
            path=path,
            search_date=today,
            retrieval_date=today,
            strategy_path=strategy,
        )
        self.source_file_var.set("")
        self.strategy_file_var.set("")
        self._process_sources([spec])

    def _edit_api_queries(self) -> None:
        if self._query_editor_window and self._query_editor_window.winfo_exists():
            self._query_editor_window.focus()
            return
        window = ctk.CTkToplevel(self)
        self._query_editor_window = window
        window.title('Queries · MIRIPS')
        window.geometry("820x580")
        window.minsize(720, 500)
        window.transient(self)
        window.grid_rowconfigure(1, weight=1)
        window.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            window,
            text='Project queries',
            font=font(18, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=22, pady=(20, 10))
        tabs = ctk.CTkTabview(
            window,
            fg_color=COLORS["surface"],
            segmented_button_selected_color=COLORS["accent_soft"],
            segmented_button_selected_hover_color=COLORS["blue_soft"],
            text_color=COLORS["ink"],
        )
        tabs.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 12))
        self._query_textboxes = {}
        for provider, query in self.api_queries.items():
            tab = tabs.add(provider)
            tab.grid_rowconfigure(1, weight=1)
            tab.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(tab, text=f"Provider syntax: {provider}. Edit before searching.", font=font(10), text_color=COLORS["ink_secondary"], anchor="w").grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 8))
            textbox = ctk.CTkTextbox(tab, wrap="word", fg_color=COLORS["surface_inset"], border_width=1, border_color=COLORS["border"], text_color=COLORS["ink"], font=mono_font(10))
            textbox.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
            textbox.insert("1.0", query)
            self._query_textboxes[provider] = textbox
        actions = ctk.CTkFrame(window, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="e", padx=20, pady=(0, 18))
        quiet_button(actions, 'Cancel', window.destroy, width=100).pack(side="left", padx=(0, 8))
        primary_button(actions, 'Save queries', self._save_api_queries, width=150).pack(side="left")

    def _save_api_queries(self) -> None:
        queries = {}
        for provider, textbox in self._query_textboxes.items():
            query = textbox.get("1.0", "end").strip()
            if not query and not self.project.is_generic:
                messagebox.showwarning('Empty query', f"Query for {provider} cannot be empty.")
                return
            queries[provider] = query
        self.api_queries.update(queries)
        self.project.set_meta("api_queries", json.dumps(self.api_queries, ensure_ascii=False))
        if self._query_editor_window:
            self._query_editor_window.destroy()
        self._query_editor_window = None
        self._query_textboxes = {}
        self._set_search_status('Queries saved.')

    def _run_api_search(self) -> None:
        if self.is_demo:
            messagebox.showinfo('Demonstration project','Online searches are disabled in the fictional training project. Open a research project to search.',parent=self)
            return
        if self._api_busy or self._closing_requested:
            return
        providers = [
            provider for provider, variable in self.api_provider_vars.items() if variable.get()
        ]
        if not providers:
            messagebox.showwarning('Missing provider', 'Select a provider.')
            return
        credentials = self.api_credentials
        queries = dict(self.api_queries)
        if any(not queries.get(provider,'').strip() for provider in providers):
            messagebox.showwarning('Missing queries','Supply each query.',parent=self)
            return
        output_dir = self.project.folder / "api_downloads"
        self._api_cancel_event.clear()
        self._api_busy, self._api_phase = True, "search"
        self.api_search_button.configure(state="disabled", text='Searching…')
        self.api_cancel_button.configure(state="normal", text='Cancel')
        self.api_cancel_button.grid()
        self._set_search_status('Querying providers…')

        def worker() -> None:
            completed = []
            errors: list[str] = []
            cancelled = False

            def report_progress(message: str) -> None:
                if self._api_cancel_event.is_set():
                    raise ApiSearchCancelled()
                self._post(lambda text=message: self._set_search_status(text))

            for provider in providers:
                try:
                    completed.append(
                        search_and_save(
                            provider,
                            queries[provider],
                            output_dir,
                            credentials=credentials,
                            max_results=100000,
                            progress=report_progress,
                        )
                    )
                except ApiSearchCancelled:
                    cancelled = True
                    break
                except Exception as error:
                    errors.append(f"{provider}: {error}")
            if self._api_cancel_event.is_set():
                cancelled = True
            self._post(lambda: self._api_search_finished(completed, errors, cancelled))

        threading.Thread(target=worker, daemon=True).start()

    def _cancel_api_search(self) -> None:
        self._api_cancel_event.set()
        self.api_cancel_button.configure(state="disabled", text='Cancelling…')
        self._set_search_status('Cancelling after response…')

    def _reset_api_search_controls(self) -> None:
        self._api_busy, self._api_phase = False, ""
        if hasattr(self, "api_search_button") and self.api_search_button.winfo_exists():
            self.api_search_button.configure(state="normal", text='Bibliographic search')
        if hasattr(self, "api_cancel_button") and self.api_cancel_button.winfo_exists():
            self.api_cancel_button.grid_remove()
            self.api_cancel_button.configure(state="normal", text='Cancel')

    def _api_search_finished(self, results, errors: list[str], cancelled: bool = False) -> None:
        self._reset_api_search_controls()
        if cancelled:
            self._set_search_status('Cancelled; no records added.')
            return
        if errors:
            messagebox.showwarning(
                'Some providers unavailable',
                'Successful searches retained.\n\n' + "\n".join(errors),
            )
        if not results:
            self._set_search_status('No search added.')
            return
        sources = [
            SourceSpec(
                source_database=result.provider,
                path=result.path,
                search_date=result.searched_at[:10],
                retrieval_date=result.searched_at[:10],
                strategy_path=result.strategy_path,
                requested_format="csv",
                retrieval_method="API",
                query_text=result.query,
                total_available=result.total_available,
                notes=result.notes,
            )
            for result in results
        ]
        self._process_sources(sources)

    def _select_screening_corpus(self):
        if self._api_busy:
            messagebox.showinfo('Search running', 'Wait for import.')
            return
        filename = filedialog.askopenfilename(title="Authorised historical CSV", filetypes=[("CSV", "*.csv")])
        if not filename:
            return
        try:
            report = self.project.configure_screening_corpus(Path(filename))
        except (OSError, ValueError) as error:
            messagebox.showerror('Corpus not configured', str(error))
            return
        messagebox.showinfo('Corpus verified', f"Confirmed matches: {report['confirmed_inside']}; unresolved: {report['not_confirmed']}. Previous decisions retained: {len(report['existing_decisions_preserved'])}.")
        self.navigate("sources")

    def _select_original_evidence(self):
        if self._original_evidence_selector_active:
            return
        if self._api_busy:
            messagebox.showinfo('Search running', 'Wait for import.')
            return
        self._original_evidence_selector_active = True
        try:
            filename = filedialog.askopenfilename(
                title='Authorised legacy CSV',
                filetypes=[("CSV", "*.csv")],
                parent=self,
            )
        finally:
            self._original_evidence_selector_active = False
        if not filename:
            return
        try:
            _records, stats = self.project.configure_original_evidence(Path(filename))
        except (OSError, ValueError) as error:
            messagebox.showerror('Library not configured', str(error))
            return
        self._original_evidence_error = ""
        messagebox.showinfo(
            'Library verified',
            f"Configured {stats['records']} reports with {stats['unique_pmids']} unique PMIDs.",
        )
        self.navigate("sources")

    def _export_screening_audit(self):
        destination = filedialog.askdirectory(title='Local audit folder')
        if not destination:
            return
        try:
            self.project.export_corpus_audit(Path(destination))
        except (OSError, ValueError) as error:
            messagebox.showerror('Audit unavailable', str(error))
            return
        messagebox.showinfo('Audit exported', 'Relationship saved; membership unchanged.')

    def _process_sources(self, sources: list[SourceSpec]) -> None:
        if not sources:
            return
        if self._api_busy or self._closing_requested:
            messagebox.showinfo('Search running', 'Wait for comparison.')
            return
        self._api_busy, self._api_phase = True, "import"
        if hasattr(self, "api_search_button") and self.api_search_button.winfo_exists():
            self.api_search_button.configure(state="disabled", text='Comparing…')
        if hasattr(self, "api_cancel_button") and self.api_cancel_button.winfo_exists():
            self.api_cancel_button.grid_remove()
        if hasattr(self, "manual_import_button") and self.manual_import_button.winfo_exists():
            self.manual_import_button.configure(state="disabled", text='Comparing…')
        self._set_search_status('Comparing sources…')

        def worker() -> None:
            try:
                prepared = self.project.prepare_corpus_sources(
                    sources,
                    progress=lambda message: self._post(lambda m=message: self._set_search_status(m)),
                )
                self.project.append_search_batch(*prepared)
                self._post(self._import_finished)
            except Exception as error:
                self._post(lambda caught=error: self._import_failed(caught))

        threading.Thread(target=worker, daemon=True).start()

    def _import_finished(self) -> None:
        self._reset_api_search_controls()
        self._set_search_status('Comparison complete.')
        if self._manual_import_window and self._manual_import_window.winfo_exists():
            self._manual_import_window.grab_release()
            self._manual_import_window.destroy()
        self._manual_import_window = None
        messagebox.showinfo('Records added', 'Ready for screening.')
        self.navigate("summary")

    def _import_failed(self, error: Exception) -> None:
        self._reset_api_search_controls()
        if hasattr(self, "manual_import_button") and self.manual_import_button.winfo_exists():
            self.manual_import_button.configure(state="normal", text='Import and compare')
        self._set_search_status('Could not add search.')
        messagebox.showerror('Import failed', str(error))

    def _duplicates_page(self) -> None:
        body = self._page('Screening', "")
        if not self.project.has_import():
            self._empty_state(body, 'Configure sources first.', 'Open sources', "sources")
            return
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)
        self._review_stage_bar(body, "duplicates")
        records = self.project.list_records("possible_duplicates")
        if not records:
            self._empty_state(body, 'No matches pending.', 'Continue screening', "screening")
            return
        self.duplicate_view = DuplicateReview(body, self)
        self.duplicate_view.grid(row=1, column=0, columnspan=2, sticky="nsew")

    def _screening_page(self) -> None:
        body = self._page('Screening', "")
        if not self.project.has_import():
            self._empty_state(body, 'Configure sources first.', 'Open sources', "sources")
            return
        body.grid_columnconfigure(0, weight=5, uniform="review_panes")
        body.grid_columnconfigure(1, weight=7, uniform="review_panes")
        body.grid_rowconfigure(1, weight=1)
        self._review_stage_bar(body, "screening")
        archived_count = self.project.dashboard_stats()["archived"]
        saved = self._review_checkpoint("screening")
        records = self.project.list_records("screening", str(saved.get("query", "")))
        if not records and not saved.get("query"):
            self._empty_state(body, 'No new records.', 'Open retrieval', "fulltext")
            return
        table = RecordTable(body, on_select=lambda record_id: self._show_screen_record(record_id, panel), on_search=lambda query: self._reload_table(table, "screening", "screening_status", query))
        table.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        table.set_records(records, "screening_status")
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(8, 0))
        right.grid_propagate(False)
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)
        panel = ArticlePanel(right)
        panel.grid(row=0, column=0, sticky="nsew")
        controls = SurfaceCard(right)
        controls.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        controls.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(controls, text='YOUR DECISION', font=font(11, "bold"), text_color=COLORS["ink"], anchor="w").grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 10))
        self.screen_decision_detail = ctk.CTkLabel(controls, text="", font=font(11), text_color=COLORS["ink_secondary"], anchor="w", justify="left", wraplength=420)
        self.screen_decision_detail.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 5))
        quiet_button(controls, 'View criteria', self._show_screening_criteria, width=138).grid(
            row=2, column=0, sticky="w", padx=18, pady=(2, 5)
        )
        screen_actions = ctk.CTkFrame(controls, fg_color="transparent")
        screen_actions.grid(row=3, column=0, sticky="ew", padx=18, pady=(7, 8))
        screen_actions.grid_columnconfigure((0, 1, 2), weight=1)
        ctk.CTkButton(screen_actions, text='Uncertain', command=lambda: self._save_screen(panel, "UNCERTAIN"), height=44, corner_radius=5, fg_color=COLORS["blue_soft"], hover_color="#CCDDE5", text_color=COLORS["blue"], font=font(10, "bold")).grid(row=0, column=0, sticky="ew", padx=(0, 5))
        ctk.CTkButton(screen_actions, text='Exclude', command=lambda: self._save_screen(panel, "EXCLUDE"), height=44, corner_radius=5, fg_color=COLORS["red_soft"], hover_color="#EBCDC7", text_color=COLORS["red"], font=font(10, "bold")).grid(row=0, column=1, sticky="ew", padx=5)
        primary_button(screen_actions, 'Include', lambda: self._save_screen(panel, "INCLUDE")).grid(row=0, column=2, sticky="ew", padx=(5, 0))
        secondary_actions = ctk.CTkFrame(controls, fg_color="transparent")
        secondary_actions.grid(row=4, column=0, sticky="w", padx=18, pady=(0, 15))
        quiet_button(secondary_actions, 'Open publication', lambda: self._open_record(panel.current_record), width=138).pack(side="left", padx=(0, 7))
        quiet_button(secondary_actions, 'Archive', lambda: self._archive_screen_record(panel), width=88).pack(side="left", padx=(0, 7))
        quiet_button(secondary_actions, f"View archived ({archived_count})", self._open_archived_records, width=132).pack(side="left")
        quiet_button(secondary_actions, 'Note…', lambda: self._edit_note(panel.current_record, "screening"), width=68).pack(side="left", padx=(7, 0))
        quiet_button(secondary_actions, 'Skip', lambda: self._save_screen(panel,"SKIPPED"), width=65).pack(side="left",padx=(7,0))
        self._bind_review_position("screening", table, panel)

    def _show_screen_record(self, record_id: str, panel: ArticlePanel) -> None:
        record = self.project.get_record(record_id)
        panel.show_record(record, "screening_status")
        if record:
            self._show_decision_detail(self.screen_decision_detail, record, "screening")
        self._remember_review_position()

    def _show_decision_detail(self, label, record, stage):
        note = str(record.get("screening_comment" if stage == "screening" else "final_comment", ""))
        text = 'Note: ' + note if note else ""
        label.configure(text=text)
        label.grid() if text else label.grid_remove()

    def _edit_note(self, record, stage):
        if not record:
            return
        key = "screening_comment" if stage == "screening" else "final_comment"
        rid = str(record["record_id"])
        def save(note):
            self.project.save_review_note(rid, stage, note)
            record[key] = note
            self._show_decision_detail(self.screen_decision_detail if stage == "screening" else self.final_decision_detail, record, stage)
        self._decision_window = ReviewDialog(self, str(record["title"]), str(record.get(key, "")), save)

    def _request_decision(self, record, status, stage):
        if status == "EXCLUDE":
            if self._decision_window and self._decision_window.winfo_exists():
                self._decision_window.focus_force()
                return
            self._decision_window = ExclusionReasonDialog(
                self, str(record.get("title", "")), str(record.get("exclusion_reason" if stage=='screening' else 'final_exclusion_reason', "")),
                str(record.get("screening_comment" if stage=='screening' else 'final_comment', "")),
                lambda reason, comment: self._commit_review_decision(
                    record, status, stage, reason, comment
                ),
                stage='screening' if stage=='screening' else 'fulltext',
            )
            return
        self._commit_review_decision(record, status, stage)

    def _show_screening_criteria(self):
        criteria=self.project.get_meta('eligibility_criteria','')
        if not criteria: criteria='Set the protocol criteria in Projects and criteria.' if self.project.is_generic else SCREENING_CRITERIA_GUIDE
        messagebox.showinfo('Project criteria', criteria, parent=self)

    def _save_screen(self, panel: ArticlePanel, status: str) -> None:
        if not panel.current_record:
            return
        try:
            self._request_decision(panel.current_record, status, "screening")
        except Exception as error:
            messagebox.showerror('Could not save', str(error))

    def _archive_screen_record(self, panel: ArticlePanel) -> None:
        if not panel.current_record:
            return
        if not messagebox.askyesno(
            "Archivar registro nuevo",
            "Remove from queue, retaining the database and audit. Continue?",
        ):
            return
        try:
            self.project.archive_new_record(
                str(panel.current_record["record_id"]),
                "Archivado manualmente desde el cribado",
            )
            self.navigate("screening")
        except Exception as error:
            messagebox.showerror('Archive failed', str(error))

    def _open_archived_records(self) -> None:
        records = self.project.list_records("archived")
        window = ctk.CTkToplevel(self)
        window.title('Archived records')
        window.geometry("760x460")
        window.minsize(640, 380)
        window.transient(self)
        window.grid_columnconfigure(0, weight=1)
        window.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(
            window,
            text='Archived, not deleted',
            font=font(18, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 10))
        tree = ttk.Treeview(
            window,
            columns=("title", "year", "reason"),
            show="headings",
            style="MIRIPS.Treeview",
            selectmode="browse",
        )
        for column, label, width in (
            ("title", "ARTÍCULO", 390),
            ("year", "AÑO", 70),
            ("reason", "MOTIVO", 220),
        ):
            tree.heading(column, text=label)
            tree.column(column, width=width, stretch=column in {"title", "reason"})
        for record in records:
            tree.insert(
                "",
                "end",
                iid=str(record["record_id"]),
                values=(record.get("title", 'Untitled'), record.get("year", ""), record.get("archived_reason", "")),
            )
        tree.grid(row=1, column=0, sticky="nsew", padx=20)
        actions = ctk.CTkFrame(window, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="e", padx=20, pady=16)
        quiet_button(actions, 'Close', window.destroy, width=90).pack(side="left", padx=(0, 8))

        def restore_selected() -> None:
            selected = tree.selection()
            if not selected:
                messagebox.showinfo('Select a record', 'Select a report.')
                return
            self.project.restore_new_record(str(selected[0]))
            window.destroy()
            self.navigate("screening")

        primary_button(actions, 'Restore', restore_selected, width=110).pack(side="left")

    def _fulltext_page(self) -> None:
        body = self._page('Screening', "")
        body.grid_rowconfigure(2, weight=1)
        body.grid_columnconfigure(0, weight=1)
        self._review_stage_bar(body, "fulltext")
        initial_mode = 'Pending' if self.project.has_import() else 'Legacy library'
        mode_var = ctk.StringVar(value=initial_mode)
        mode_bar = ctk.CTkFrame(body, fg_color="transparent")
        mode_bar.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        ctk.CTkLabel(mode_bar, text='List', font=font(10, "bold"), text_color=COLORS["muted"]).pack(side="left", padx=(0, 8))
        ctk.CTkOptionMenu(
            mode_bar,
            values=['Pending', 'Retrieved', 'Legacy library'],
            variable=mode_var,
            command=lambda _value: self._render_fulltext_mode(content, mode_var.get()),
            width=190,
            height=38,
            fg_color=COLORS["surface_alt"],
            button_color=COLORS["teal"],
            text_color=COLORS["ink"],
            font=font(10, "bold"),
        ).pack(side="left")
        quiet_button(mode_bar, 'Refresh', lambda: self._render_fulltext_mode(content, mode_var.get()), width=100).pack(side="left", padx=8)
        quiet_button(mode_bar, 'Cancel retrieval', self._cancel_texts, width=120).pack(side="right")
        content = ctk.CTkFrame(body, fg_color="transparent")
        content.grid(row=2, column=0, sticky="nsew")
        self._render_fulltext_mode(content, mode_var.get())

    def _render_fulltext_mode(self, container: ctk.CTkFrame, mode: str) -> None:
        for child in container.winfo_children():
            child.destroy()
        container.grid_columnconfigure(0, weight=5)
        container.grid_columnconfigure(1, weight=7)
        container.grid_rowconfigure(0, weight=1)
        if mode == 'Legacy library':
            stage, status_field = "historical", "fulltext_status"
        elif mode == 'Retrieved':
            stage, status_field = "fulltext_obtained", "fulltext_status"
        else:
            stage, status_field = "fulltext", "fulltext_status"
        records = self.project.list_records(stage)
        if not records:
            self._empty_state(container, 'No records.', 'Return home', "summary")
            return
        table = RecordTable(container, on_select=lambda record_id: self._show_fulltext_record(record_id, panel, mode), on_search=lambda query: self._reload_table(table, stage, status_field, query))
        table.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        table.set_records(records, status_field)
        right = ctk.CTkFrame(container, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)
        panel = ArticlePanel(right)
        panel.grid(row=0, column=0, sticky="nsew")
        controls = SurfaceCard(right)
        controls.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        controls.grid_columnconfigure(0, weight=1)
        if mode == 'Legacy library':
            ctk.CTkLabel(controls, text='PROTECTED LEGACY LIBRARY', font=font(11, "bold"), text_color=COLORS["ink"], anchor="w").grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(16, 4))
            ctk.CTkLabel(controls, text='Add missing reports to follow-up.', font=font(10), text_color=COLORS["ink_secondary"], anchor="w", wraplength=500, justify="left").grid(row=1, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 10))
            self.rescue_note = ctk.CTkEntry(controls, placeholder_text='Follow-up note (optional)…', height=36, fg_color=COLORS["surface_inset"], border_color=COLORS["border"], font=font(10))
            self.rescue_note.grid(row=2, column=0, sticky="ew", padx=(18, 8), pady=(0, 16))
            primary_button(controls, 'Add to follow-up', lambda: self._add_rescue(panel), width=146).grid(row=2, column=1, padx=(0, 18), pady=(0, 16))
        else:
            ctk.CTkLabel(controls, text='RETRIEVAL STATUS', font=font(11, "bold"), text_color=COLORS["ink"], anchor="w").grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(16, 8))
            self.fulltext_status_var = ctk.StringVar(value='Pending')
            ctk.CTkOptionMenu(controls, values=list(FULLTEXT_LABELS), variable=self.fulltext_status_var, width=158, height=36, fg_color=COLORS["surface_alt"], button_color=COLORS["teal"], text_color=COLORS["ink"], font=font(10)).grid(row=1, column=0, sticky="w", padx=18, pady=(0, 6))
            self.fulltext_path_var = ctk.StringVar(value="")
            ctk.CTkEntry(controls, textvariable=self.fulltext_path_var, placeholder_text='PDF or document…', height=36, fg_color=COLORS["surface_inset"], border_color=COLORS["border"], font=font(10)).grid(row=2, column=0, sticky="ew", padx=(18, 8), pady=6)
            quiet_button(controls, 'Choose file', self._pick_fulltext, width=108).grid(row=2, column=1, padx=(0, 18), pady=6)
            self.fulltext_source_var = ctk.StringVar(value="")
            self.fulltext_notes_var = ctk.StringVar(value="")
            ctk.CTkEntry(controls, textvariable=self.fulltext_source_var, placeholder_text='Retrieval source…', height=36, fg_color=COLORS["surface_inset"], border_color=COLORS["border"], font=font(10)).grid(row=3, column=0, sticky="ew", padx=(18, 8), pady=6)
            ctk.CTkEntry(controls, textvariable=self.fulltext_notes_var, placeholder_text='Notes…', height=36, fg_color=COLORS["surface_inset"], border_color=COLORS["border"], font=font(10)).grid(row=4, column=0, sticky="ew", padx=(18, 8), pady=(6, 8))
            quiet_button(controls,'Record attempt',lambda:self._retrieval_action(panel.current_record),width=120).grid(row=5,column=0,padx=18,pady=(0,12),sticky='w')
            quiet_button(controls,'Close non-retrieval',lambda:self._retrieval_action(panel.current_record,True),width=170).grid(row=5,column=1,padx=8,pady=(0,12),sticky='e')
            button_wrap = ctk.CTkFrame(controls, fg_color="transparent")
            button_wrap.grid(row=3, column=1, rowspan=2, padx=(0, 18), pady=(6, 16))
            quiet_button(button_wrap, 'Open link', lambda: self._open_record(panel.current_record), width=112).pack(pady=(0, 6))
            primary_button(button_wrap, 'Save status', lambda: self._save_fulltext(panel), width=112).pack()
            tools_bar = ctk.CTkFrame(controls, fg_color="transparent")
            tools_bar.grid(row=5, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 14))
            quiet_button(tools_bar, 'Retrieve', lambda: self._queue_fulltext(str(panel.current_record["record_id"])) if panel.current_record else None, width=112).pack(side="left", padx=(0, 8))
            primary_button(tools_bar, 'Read and extract', lambda: self._open_evidence(panel.current_record), width=130).pack(side="left")
        table.select_first()

    def _show_fulltext_record(self, record_id: str, panel: ArticlePanel, mode: str) -> None:
        record = self.project.get_record(record_id)
        panel.show_record(record, "fulltext_status")
        if record and mode != 'Legacy library':
            status = str(record.get("fulltext_status", "PENDING"))
            if status not in {"PENDING", "REQUESTED", "NOT_FOUND", "OBTAINED"}:
                status = "PENDING"
            labels_by_status = {value: label for label, value in FULLTEXT_LABELS.items()}
            self.fulltext_status_var.set(labels_by_status[status])
            self.fulltext_path_var.set(str(record.get("fulltext_path", "")))
            self.fulltext_source_var.set(str(record.get("fulltext_source", "")))
            self.fulltext_notes_var.set(str(record.get("fulltext_notes", "")))

    def _add_rescue(self, panel: ArticlePanel) -> None:
        if not panel.current_record:
            return
        try:
            self.project.add_historical_to_rescue(str(panel.current_record["record_id"]), self.rescue_note.get())
            messagebox.showinfo('Added', 'Added to retrieval follow-up.')
            self.navigate("fulltext")
        except Exception as error:
            messagebox.showerror('Could not add', str(error))

    def _pick_fulltext(self) -> None:
        value = filedialog.askopenfilename(title='Full text', filetypes=[('Documents', "*.pdf *.xml *.docx *.txt *.html *.htm")])
        if value:
            self.fulltext_path_var.set(value)
            self.fulltext_status_var.set('Retrieved')

    def _save_fulltext(self, panel: ArticlePanel) -> None:
        if not panel.current_record:
            return
        try:
            if FULLTEXT_LABELS[self.fulltext_status_var.get()] == "OBTAINED":
                if not self.fulltext_path_var.get().strip():
                    raise ValueError("Attach the file to preserve it and extract its data.")
                self._queue_fulltext(str(panel.current_record["record_id"]), self.fulltext_path_var.get(),
                    self.fulltext_source_var.get(), self.fulltext_notes_var.get())
                return
            self.project.update_fulltext(
                str(panel.current_record["record_id"]),
                FULLTEXT_LABELS[self.fulltext_status_var.get()],
                self.fulltext_path_var.get(),
                self.fulltext_source_var.get(),
                self.fulltext_notes_var.get(),
            )
            self.navigate("fulltext")
        except Exception as error:
            messagebox.showerror('Could not save', str(error))

    def _final_page(self) -> None:
        body = self._page('Screening', "")
        body.grid_columnconfigure(0, weight=5, uniform="review_panes")
        body.grid_columnconfigure(1, weight=7, uniform="review_panes")
        body.grid_rowconfigure(1, weight=1)
        self._review_stage_bar(body, "final")
        saved = self._review_checkpoint("final")
        records = self.project.list_records("final_review", str(saved.get("query", ""))) if self.project.has_import() else []
        if not records and not saved.get("query"):
            self._empty_state(body, 'No retrieved reports.', 'Open retrieval', "fulltext")
            return
        table = RecordTable(body, on_select=lambda record_id: self._show_final_record(record_id, panel), on_search=lambda query: self._reload_table(table, "final_review", "final_status", query))
        table.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        table.set_records(records, "final_status")
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(8, 0))
        right.grid_propagate(False)
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)
        panel = ArticlePanel(right)
        panel.grid(row=0, column=0, sticky="nsew")
        controls = SurfaceCard(right)
        controls.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        controls.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(controls, text='FULL-TEXT ELIGIBILITY DECISION', font=font(11, "bold"), text_color=COLORS["ink"], anchor="w").grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 8))
        self.final_decision_detail = ctk.CTkLabel(controls, text="", font=font(11), text_color=COLORS["ink_secondary"], anchor="w", justify="left", wraplength=420)
        self.final_decision_detail.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 5))
        final_actions = ctk.CTkFrame(controls, fg_color="transparent")
        final_actions.grid(row=3, column=0, sticky="ew", padx=18, pady=(7, 8))
        final_actions.grid_columnconfigure((0, 1, 2), weight=1)
        ctk.CTkButton(final_actions, text='Uncertain', command=lambda: self._save_final(panel, "UNCERTAIN"), height=44, corner_radius=5, fg_color=COLORS["blue_soft"], hover_color="#CCDDE5", text_color=COLORS["blue"], font=font(10, "bold")).grid(row=0, column=0, sticky="ew", padx=(0, 5))
        ctk.CTkButton(final_actions, text='Exclude', command=lambda: self._save_final(panel, "EXCLUDE"), height=44, corner_radius=5, fg_color=COLORS["red_soft"], hover_color="#EBCDC7", text_color=COLORS["red"], font=font(10, "bold")).grid(row=0, column=1, sticky="ew", padx=5)
        primary_button(final_actions, 'Include', lambda: self._save_final(panel, "INCLUDE")).grid(row=0, column=2, sticky="ew", padx=(5, 0))
        reading = ctk.CTkFrame(controls, fg_color="transparent")
        reading.grid(row=4, column=0, sticky="ew", padx=18, pady=(0, 15))
        quiet_button(reading, 'Open original', lambda: self._open_fulltext(panel.current_record), width=130).pack(side="left", padx=(0, 8))
        primary_button(reading, 'Legacy evidence form', lambda: self._open_evidence(panel.current_record), width=148).pack(side="left")
        quiet_button(reading, 'Note…', lambda: self._edit_note(panel.current_record, "final"), width=68).pack(side="left", padx=(8, 0))
        self._bind_review_position("final", table, panel)

    def _show_final_record(self, record_id: str, panel: ArticlePanel) -> None:
        record = self.project.get_record(record_id)
        panel.show_record(record, "final_status")
        if record:
            self._show_decision_detail(self.final_decision_detail, record, "final")
        self._remember_review_position()

    def _save_final(self, panel: ArticlePanel, status: str) -> None:
        if not panel.current_record:
            return
        try:
            self._request_decision(panel.current_record, status, "final")
        except Exception as error:
            messagebox.showerror('Could not save', str(error))

    def _open_export_dialog(self) -> None:
        if self._export_window and self._export_window.winfo_exists():
            self._export_window.focus()
            return
        window = ctk.CTkToplevel(self)
        self._export_window = window
        window.title('Export and backup')
        window.geometry("720x430")
        window.minsize(660, 400)
        window.transient(self)
        window.grab_set()
        window.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            window,
            text='Export and backup',
            font=font(22, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=26, pady=(24, 16))

        export_card = SurfaceCard(window)
        export_card.grid(row=1, column=0, sticky="ew", padx=26)
        export_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            export_card,
            text='Analysis and audit',
            font=font(12, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            export_card,
            text='CSV, audit and legacy results.',
            font=font(10),
            text_color=COLORS["ink_secondary"],
            anchor="w",
        ).grid(row=1, column=0, columnspan=2, sticky="ew", padx=18)
        self.export_path_var = ctk.StringVar(value=str(self.project.folder / "exports"))
        ctk.CTkEntry(
            export_card,
            textvariable=self.export_path_var,
            height=38,
            fg_color=COLORS["surface_inset"],
            border_color=COLORS["border"],
            font=font(10),
        ).grid(row=2, column=0, sticky="ew", padx=(18, 8), pady=(14, 8))
        quiet_button(export_card, 'Choose folder', self._pick_export_folder, width=112).grid(
            row=2, column=1, padx=(0, 18), pady=(14, 8)
        )
        actions = ctk.CTkFrame(export_card, fg_color="transparent")
        actions.grid(row=3, column=0, columnspan=2, sticky="w", padx=18, pady=(4, 16))
        primary_button(actions, 'Export files', self._export_files, width=150).pack(side="left")
        quiet_button(actions, 'Open folder', lambda: self._open_folder(self.project.folder / "exports"), width=112).pack(side="left", padx=(8, 0))

        backup = ctk.CTkFrame(window, fg_color="transparent")
        backup.grid(row=2, column=0, sticky="ew", padx=26, pady=(16, 0))
        backup.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            backup,
            text='Complete backup',
            font=font(11, "bold"),
            text_color=COLORS["ink"],
            anchor="w",
        ).grid(row=0, column=0, sticky="ew")
        quiet_button(backup, 'Create backup', self._backup_project, width=132).grid(
            row=0, column=1, padx=(12, 0)
        )
        quiet_button(window, 'Close', window.destroy, width=100).grid(
            row=3, column=0, sticky="e", padx=26, pady=(18, 24)
        )

    def _pick_export_folder(self) -> None:
        value = filedialog.askdirectory(title='Export folder')
        if value:
            self.export_path_var.set(value)

    def _export_files(self) -> None:
        if self._api_busy or self._fulltext_active or self._export_busy:
            messagebox.showinfo('Jobs running', 'Wait or cancel downloads.')
            return
        try:
            files = self.project.export_all(Path(self.export_path_var.get()))
            folder = files[0].parent
            status = json.loads((folder / "estado_calculo_MIRIPS.json").read_text(encoding="utf-8"))
            detail = ('Review data exported; no scoring was performed.' if self.project.is_generic else
                      (f"Pending extraction: {status['pending_articles']}" if status["pending_articles"] else "Legacy ranking exported separately."))
            messagebox.showinfo('Export complete', f"{detail}\n\n{len(files)} files at:\n{folder}")
            self._open_folder(folder)
        except Exception as error:
            messagebox.showerror('Export failed', str(error))

    def _backup_project(self) -> None:
        if self._api_busy or self._fulltext_active or self._export_busy:
            messagebox.showinfo('Jobs running', 'Wait for downloads before backup.')
            return
        try:
            path = self.project.backup()
            messagebox.showinfo('Backup created', str(path))
        except Exception as error:
            messagebox.showerror('Backup failed', str(error))

    def _reload_table(self, table: RecordTable, stage: str, status_field: str, query: str) -> None:
        selected = table.tree.selection()
        records = self.project.list_records(stage, query)
        table.set_records(records, status_field)
        if selected and table.tree.exists(selected[0]):
            table.select_record(str(selected[0]))
        else:
            table.select_first()
        view = getattr(self, "_article_review", None)
        if not records and view and view[1] is table:
            view[2].show_record(None, status_field)
        self._remember_review_position()

    def _empty_state(self, parent, message: str, button_text: str, target: str) -> None:
        card = SurfaceCard(parent)
        card.place(relx=0.5, rely=0.28, anchor="n", relwidth=0.7)
        ctk.CTkLabel(
            card,
            text=message,
            font=font(14, "bold"),
            text_color=COLORS["ink"],
            wraplength=520,
            justify="center",
        ).pack(padx=28, pady=(22, 12))
        primary_button(card, button_text, lambda: self.navigate(target), width=160).pack(pady=(0, 20))

    @staticmethod
    def _open_record(record: dict[str, object] | None) -> None:
        if not record:
            return
        url = str(record.get("url", "")).strip()
        from urllib.parse import urlsplit
        if urlsplit(url).scheme not in {"https", "http"} or not urlsplit(url).netloc:
            url = ""
        if not url and record.get("pmid"):
            url = f"https://pubmed.ncbi.nlm.nih.gov/{record['pmid']}/"
        if not url and record.get("doi"):
            url = f"https://doi.org/{record['doi']}"
        if url:
            webbrowser.open(url)
        else:
            messagebox.showinfo('No link', 'No identifier or link.')

    @staticmethod
    def _open_fulltext(record: dict[str, object] | None) -> None:
        if not record:
            return
        path = Path(str(record.get("fulltext_path", "")))
        if path.is_file() and path.suffix.lower() in {".pdf", ".docx", ".txt", ".xml", ".html", ".htm"}:
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            MIRIPSApp._open_record(record)

    @staticmethod
    def _open_folder(path: Path) -> None:
        if path.is_dir():
            os.startfile(path)  # type: ignore[attr-defined]

    def _close(self) -> None:
        for window in self._evidence_windows.values():
            if window.winfo_exists() and not window.can_close():
                return
        self._remember_review_position()
        if self._api_busy or self._fulltext_active or self._export_busy:
            if messagebox.askyesno('Jobs running', 'Cancel and close? Saved decisions remain.'):
                self._closing_requested = True
                self._api_cancel_event.set()
                self._fulltext_cancel.set()
                self.work_status.set('Finishing before closing…')
            return
        self.destroy()
