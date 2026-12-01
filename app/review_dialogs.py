"""Optional notes, opened only at the reviewer's request."""
from tkinter import messagebox
import customtkinter as ctk

from .theme import COLORS, font
from .localisation import reason_label
from .widgets import primary_button, quiet_button


EXCLUSION_REASONS = (
    "NON_ORIGINAL", "REVIEW_METAANALYSIS", "CONFERENCE_ABSTRACT_ONLY",
    "NON_HUMAN", "NON_GASTRIC_CANCER", "NON_MIRNA", "NON_BLOOD_MATRIX",
    "TISSUE_ONLY", "NON_DIAGNOSTIC_ENDPOINT", "PROGNOSIS_ONLY",
    "THERAPY_RESPONSE_ONLY", "TREATMENT_RESISTANCE_ONLY", "PRECLINICAL_ONLY",
    "INSUFFICIENT_INFORMATION", "OTHER",
)


class ReviewDialog(ctk.CTkToplevel):
    def __init__(self, app, title, current, on_save):
        super().__init__(app, fg_color=COLORS["canvas"])
        self.on_save = on_save
        self.title('Record note')
        x = max(0, app.winfo_rootx() + (app.winfo_width() - int(self._apply_window_scaling(540))) // 2)
        y = max(0, app.winfo_rooty() + (app.winfo_height() - int(self._apply_window_scaling(370))) // 2)
        self.geometry(f"540x370+{x}+{y}")
        self.minsize(460, 340)
        self.transient(app)
        self.grab_set()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(self, text='Optional note', font=font(19, "bold"), anchor="w").grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 8))
        # The complete title remains in the reading pane. Bound this contextual
        # preview so unusually long titles cannot hide the editor or buttons.
        preview = title if len(title) <= 180 else title[:177] + "…"
        self.article_label = ctk.CTkLabel(self, text=preview, wraplength=400, justify="left", anchor="w", font=font(12), text_color=COLORS["ink_secondary"])
        self.article_label.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 12))
        self.input = ctk.CTkTextbox(self, wrap="word", font=font(13), fg_color=COLORS["surface"])
        self.input.grid(row=2, column=0, sticky="nsew", padx=24)
        self.input.insert("1.0", current)
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="e", padx=24, pady=20)
        quiet_button(actions, 'Cancel', self.destroy, width=95).pack(side="left", padx=(0, 8))
        self.save_button = primary_button(actions, 'Save note', self.submit, width=170)
        self.save_button.pack(side="left")
        self.after(150, self.input.focus_set)

    def submit(self):
        value = self.input.get("1.0", "end").strip()
        try:
            self.on_save(value)
        except Exception as error:
            messagebox.showerror('Could not save', str(error), parent=self)
            return
        self.destroy()


class ExclusionReasonDialog(ctk.CTkToplevel):
    """Collect an explicit human reason for either selection stage."""

    def __init__(self, app, title, current_reason, current_comment, on_save, stage="screening"):
        super().__init__(app, fg_color=COLORS["canvas"])
        self.on_save = on_save
        self.title('Record exclusion')
        x = max(0, app.winfo_rootx() + (app.winfo_width() - int(self._apply_window_scaling(570))) // 2)
        y = max(0, app.winfo_rooty() + (app.winfo_height() - int(self._apply_window_scaling(470))) // 2)
        self.geometry(f"570x470+{x}+{y}")
        self.minsize(500, 430)
        self.transient(app)
        self.grab_set()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(5, weight=1)
        ctk.CTkLabel(self, text='Exclusion reason', font=font(19, "bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=24, pady=(22, 8)
        )
        preview = title if len(title) <= 180 else title[:177] + "…"
        ctk.CTkLabel(
            self, text=preview, wraplength=500, justify="left", anchor="w",
            font=font(12), text_color=COLORS["ink_secondary"],
        ).grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 14))
        ctk.CTkLabel(self, text='Select an explicit reason', anchor="w", font=font(11, "bold")).grid(
            row=2, column=0, sticky="ew", padx=24, pady=(0, 6)
        )
        options = app.project.reason_options(stage)
        self.reason_ids = {r['reason_id'] + ' — ' + reason_label(r['reason_id'],r['label']): r['reason_id'] for r in options}
        if current_reason and current_reason not in self.reason_ids.values():
            self.reason_ids[current_reason + ' — literal historical reason'] = current_reason
        self.placeholder = 'Select a reason…'
        initial = next((label for label, rid in self.reason_ids.items() if rid == current_reason), self.placeholder)
        self.reason = ctk.StringVar(value=initial)
        ctk.CTkOptionMenu(
            self, values=[self.placeholder, *self.reason_ids], variable=self.reason,
            fg_color=COLORS["surface_alt"], button_color=COLORS["teal"],
            text_color=COLORS["ink"], font=font(10),
        ).grid(row=3, column=0, sticky="ew", padx=24, pady=(0, 14))
        self.comment = ctk.CTkTextbox(
            self, wrap="word", font=font(12), fg_color=COLORS["surface"]
        )
        self.reason_preview = ctk.CTkLabel(self,text=initial,wraplength=490,justify='left',anchor='w',font=font(11))
        self.reason_preview.grid(row=4,column=0,sticky='ew',padx=24,pady=(0,8))
        self.reason.trace_add('write',lambda *_:self.reason_preview.configure(text=self.reason.get()))
        self.comment.grid(row=5, column=0, sticky="nsew", padx=24)
        self.comment.insert("1.0", current_comment)
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=6, column=0, sticky="e", padx=24, pady=20)
        quiet_button(actions, 'Cancel', self.destroy, width=95).pack(side="left", padx=(0, 8))
        primary_button(actions, 'Confirm exclusion', self.submit, width=180).pack(side="left")

    def submit(self):
        try:
            reason = self.reason_ids.get(self.reason.get(), '')
            comment = self.comment.get("1.0", "end").strip()
            if not reason or (reason == 'OTHER' and not comment):
                raise ValueError('Select a reason. Other requires justification.')
            self.on_save(reason, comment)
        except Exception as error:
            messagebox.showerror('Could not save', str(error), parent=self)
            return
        self.destroy()
