"""Visual system for the MIRIPS evidence workspace."""

from __future__ import annotations

import customtkinter as ctk
from tkinter import ttk
import os
from .typography import family_for, configure_default_fonts


COLORS = {
    "canvas": "#F7F8F6",
    "surface": "#FFFFFF",
    "surface_alt": "#DFE4E4",
    "surface_inset": "#F4F6F5",
    "ink": "#1D324D",
    "ink_secondary": "#52616C",
    "muted": "#667480",
    "border": "#DFE4E4",
    "border_strong": "#8994A2",
    "accent": "#5F738C",
    "accent_hover": "#4C607A",
    "accent_soft": "#E8EDF3",
    "teal": "#5F738C",
    "teal_hover": "#4C607A",
    "teal_soft": "#E8EDF3",
    "green": "#5F738C",
    "green_soft": "#E8EDF3",
    "amber": "#7C4935",
    "amber_soft": "#F1EADC",
    "red": "#7C4935",
    "red_soft": "#F1EADC",
    "blue": "#1D324D",
    "blue_soft": "#E2E7EC",
    "white": "#FFFFFF",
    "nav": "#F7F8F6",
    "nav_text": "#52616C",
    "nav_active": "#E8EDF3",
}

FONT_FAMILY = family_for()
MONO_FAMILY = FONT_FAMILY
SPACE = 8

# Legacy role names remain aliases, so stored codes and existing controls do not
# change. No environment option can reintroduce the retired green palette.

def configure_control_colours() -> None:
    """Apply slate defaults to controls that omit explicit colour arguments."""
    roles = {
        'CTkButton': {'fg_color':COLORS['accent'], 'hover_color':COLORS['accent_hover'],
                      'border_color':COLORS['accent'], 'text_color':COLORS['white']},
        'CTkCheckBox': {'fg_color':COLORS['accent'], 'hover_color':COLORS['accent_hover'],
                        'border_color':COLORS['border_strong'], 'checkmark_color':COLORS['white']},
        'CTkRadioButton': {'fg_color':COLORS['accent'], 'hover_color':COLORS['accent_hover']},
        'CTkSwitch': {'progress_color':COLORS['accent'], 'button_color':COLORS['ink'],
                     'button_hover_color':COLORS['accent_hover']},
        'CTkSlider': {'progress_color':COLORS['accent'], 'button_color':COLORS['accent'],
                     'button_hover_color':COLORS['accent_hover']},
        'CTkProgressBar': {'progress_color':COLORS['accent'], 'fg_color':COLORS['surface_alt']},
        'CTkOptionMenu': {'fg_color':COLORS['accent'], 'button_color':COLORS['accent'],
                         'button_hover_color':COLORS['accent_hover'], 'text_color':COLORS['white']},
        'CTkComboBox': {'button_color':COLORS['accent'], 'button_hover_color':COLORS['accent_hover']},
        'CTkSegmentedButton': {'selected_color':COLORS['accent_soft'],
                              'selected_hover_color':COLORS['blue_soft'],
                              'unselected_color':COLORS['surface_alt'],
                              'unselected_hover_color':COLORS['border'],
                              'text_color':COLORS['ink']},
        'DropdownMenu': {'fg_color':COLORS['surface'], 'hover_color':COLORS['accent_soft'],
                         'text_color':COLORS['ink']},
    }
    for component, values in roles.items():
        existing = ctk.ThemeManager.theme.get(component, {})
        for key, value in values.items():
            if key in existing:
                existing[key] = value


def font(size: int, weight: str = "normal") -> ctk.CTkFont:
    original = os.environ.get('MIRIPS_FONT_MODE') == 'original'
    # Minimum legible controls; keep titles restrained.
    if not original:
        size = max(12, size) if size < 20 else min(size, 28)
    return ctk.CTkFont(family=family_for(weight), size=size,
                      weight=weight if original else 'normal')


def mono_font(size: int, weight: str = "normal") -> ctk.CTkFont:
    if os.environ.get('MIRIPS_FONT_MODE') == 'original':
        return ctk.CTkFont(family='Cascadia Mono', size=size, weight=weight)
    return font(size, weight)


def configure_ttk() -> None:
    """Apply the same quiet editorial system to native table widgets."""

    configure_default_fonts(ctk)
    configure_control_colours()
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure('Treeview',font=(FONT_FAMILY,10))
    style.configure('Treeview.Heading',font=(family_for('bold'),10))
    style.configure(
        "MIRIPS.Treeview",
        background=COLORS["surface"],
        fieldbackground=COLORS["surface"],
        foreground=COLORS["ink"],
        borderwidth=0,
        relief="flat",
        rowheight=30,
        font=(FONT_FAMILY, 11),
    )
    style.configure(
        "MIRIPS.Treeview.Heading",
        background=COLORS["surface_alt"],
        foreground=COLORS["ink_secondary"],
        borderwidth=0,
        relief="flat",
        padding=(10, 10),
        font=(family_for('bold'), 10, "normal" if os.environ.get('MIRIPS_FONT_MODE') != 'original' else 'bold'),
    )
    style.map(
        "MIRIPS.Treeview",
        background=[("selected", COLORS["teal_soft"])],
        foreground=[("selected", COLORS["ink"])],
    )
    style.configure(
        "MIRIPS.Vertical.TScrollbar",
        background=COLORS["surface_alt"],
        troughcolor=COLORS["canvas"],
        bordercolor=COLORS["canvas"],
        arrowcolor=COLORS["ink_secondary"],
    )


STATUS_STYLES = {
    "PENDING": (COLORS["amber_soft"], COLORS["amber"]),
    "INCLUDE": (COLORS["green_soft"], COLORS["green"]),
    "EXCLUDE": (COLORS["red_soft"], COLORS["red"]),
    "UNCERTAIN": (COLORS["blue_soft"], COLORS["blue"]),
    "SKIPPED": (COLORS["surface_alt"], COLORS["ink_secondary"]),
    "NEW_RECORD": (COLORS["teal_soft"], COLORS["teal"]),
    "ALREADY_SCREENED": (COLORS["surface_alt"], COLORS["ink_secondary"]),
    "POSSIBLE_DUPLICATE": (COLORS["amber_soft"], COLORS["amber"]),
    "OBTAINED": (COLORS["green_soft"], COLORS["green"]),
    "REQUESTED": (COLORS["blue_soft"], COLORS["blue"]),
    "NOT_FOUND": (COLORS["red_soft"], COLORS["red"]),
    "TO_RESCUE": (COLORS["amber_soft"], COLORS["amber"]),
    "NOT_TRACKED": (COLORS["surface_alt"], COLORS["muted"]),
}


def status_colors(status: str) -> tuple[str, str]:
    return STATUS_STYLES.get(status, (COLORS["surface_alt"], COLORS["ink_secondary"]))
