from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Callable

from .bridge import load_config
from .config_manager import (
    SOURCE_MODES, STARTUP_PRESETS, GroupLightingProfile, StartupItem,
    bridge_effect_mappings,
    discover_lwireless_groups, effect_mappings_to_json, fan_groups_from_config,
    fan_groups_to_json, group_lighting_profiles_from_config,
    group_lighting_profiles_to_json, read_json, startup_pipeline_from_config,
    startup_pipeline_to_json, write_json,
)
from .gcc_source import parse_gcc_state
from .lconnect_api import (
    DEFAULT_EFFECT_MAPPINGS, EFFECT_CATALOG, FanGroup, LConnectApi,
    effect_catalog_for, normalize_effect_mappings,
)

APP_TITLE = "SBMD RGB Stack Control Center"
APP_VERSION = "v0.7.0 beta 1"
MODE_LABELS = {"static": "Static", "pulse": "Pulse", "flash": "Flash", "double_flash": "Double Flash", "cycle": "Cycle", "rainbow": "Rainbow", "off": "OFF"}
ROUTE_LABELS = {"merged": "Merged sequence", "parallel": "Parallel groups"}
OFF_BEHAVIOR_LABELS = {
    "blackout": "Blackout L-Connect",
    "mapped": "Run mapped L-Connect effect",
}
ROUTE_HELP = {
    "merged": "ONE COMMAND  •  strongest cross-group sync  •  11 native effects",
    "parallel": "OFFICIAL PER-MAC ROUTE  •  Entire or split Inner + Outer  •  17 effects per zone catalog",
}
DIRECTION_LABELS = {0: "Right / clockwise  →", 1: "Left / counter-clockwise  ←"}
DIRECTION_FROM_LABEL = {label: value for value, label in DIRECTION_LABELS.items()}
NO_DIRECTION_LABEL = "Not used by effect"
ZONE_MODE_LABELS = {
    "entire": "Entire fan",
    "inner": "Inner only",
    "outer": "Outer only",
    "split": "Split — Inner + Outer",
}
ZONE_MODE_FROM_LABEL = {label: value for value, label in ZONE_MODE_LABELS.items()}
TIMING_FIELDS = (
    ("initial_delay_seconds", "Login delay"),
    ("lconnect_ready_timeout_seconds", "L-Connect timeout"),
    ("deepcool_service_timeout_seconds", "DeepCool timeout"),
    ("deepcool_usb_error_threshold", "USB error limit"),
)

BG, PANEL, PANEL_ALT, FIELD = "#080A0F", "#10141D", "#171D28", "#0B111C"
BORDER, CYAN, MAGENTA, VIOLET = "#2B3546", "#00F0FF", "#FF2A9F", "#8B5CF6"
YELLOW, AMBER = "#FCEE09", "#FFB800"
TEXT, MUTED, GOOD, DANGER = "#F7F8FA", "#8D9AAF", "#62F6A8", "#FF4D6D"


def _round_rect(canvas: tk.Canvas, box: tuple[int, int, int, int], radius: int, **options: object) -> int:
    x1, y1, x2, y2 = box
    radius = max(2, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    points = (
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    )
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **options)


class StatusCard(tk.Canvas):
    """Rounded material status surface with a restrained neon edge."""

    def __init__(self, parent: tk.Widget, label: str, value: tk.StringVar, accent: str) -> None:
        super().__init__(parent, height=126, bg=BG, highlightthickness=0, bd=0)
        self.label, self.value, self.accent = label, value, accent
        self.bind("<Configure>", self._render)
        value.trace_add("write", lambda *_args: self._render())

    def _render(self, _event: tk.Event | None = None) -> None:
        width, height = max(40, self.winfo_width()), max(40, self.winfo_height())
        self.delete("all")
        _round_rect(self, (7, 9, width - 3, height - 2), 16, fill="#03050A", outline="")
        _round_rect(self, (3, 4, width - 7, height - 7), 16, fill=PANEL, outline=BORDER, width=1)
        _round_rect(self, (4, 5, 10, height - 8), 3, fill=self.accent, outline="")
        self.create_text(25, 31, anchor="w", text=self.label, fill=self.accent, font=("Cascadia Mono", 9, "bold"))
        self.create_text(25, 64, anchor="nw", text=self.value.get(), fill=TEXT, width=max(40, width - 52), font=("Segoe UI", 10))
        self.create_text(width - 24, 25, anchor="e", text="◆", fill=self.accent, font=("Segoe UI Symbol", 7))


class CyberButton(tk.Canvas):
    """Small dependency-free rounded material button for primary actions."""

    def __init__(self, parent: tk.Widget, text: str, command: Callable[[], None], *, kind: str = "normal", width: int | None = None) -> None:
        self.label, self.command, self.kind = text, command, kind
        calculated = max(108, 18 + len(text) * 8) if width is None else width
        super().__init__(parent, width=calculated, height=42, bg=BG, highlightthickness=0, bd=0, cursor="hand2", takefocus=1)
        self.hover = False
        self.bind("<Configure>", self._render)
        self.bind("<Enter>", lambda _event: self._set_hover(True))
        self.bind("<Leave>", lambda _event: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda _event: self.command())
        self.bind("<Return>", lambda _event: self.command())
        self.bind("<space>", lambda _event: self.command())

    def _set_hover(self, value: bool) -> None:
        self.hover = value
        self._render()

    def _render(self, _event: tk.Event | None = None) -> None:
        width, height = max(40, self.winfo_width()), max(28, self.winfo_height())
        if self.kind == "primary":
            fill, foreground, border = ("#FFF84A" if self.hover else YELLOW), "#080A0F", YELLOW
        elif self.kind == "danger":
            fill, foreground, border = ("#4A1623" if self.hover else "#2A121A"), "#FF9AAF", DANGER
        else:
            fill, foreground, border = (PANEL_ALT if self.hover else PANEL), TEXT, (CYAN if self.hover else BORDER)
        self.delete("all")
        _round_rect(self, (4, 6, width - 2, height - 1), 11, fill="#020307", outline="")
        _round_rect(self, (1, 2, width - 5, height - 5), 11, fill=fill, outline=border, width=1)
        self.create_text((width - 4) // 2, (height - 4) // 2, text=self.label, fill=foreground, font=("Segoe UI Semibold", 9))


def _color_rule_text(
    effect_key: str,
    application_mode: str,
    *,
    group_scope: str = "entire",
) -> str:
    minimum, maximum = EFFECT_CATALOG[effect_key].color_range(application_mode)
    if maximum == 0:
        return "native palette"
    if minimum == maximum:
        return f"{minimum} color" if minimum == 1 else f"{minimum} colors"
    return f"{minimum}–{maximum} colors"


def _direction_label(mapping: object, fallback: int = 0) -> str:
    value = getattr(mapping, "direction", None)
    return DIRECTION_LABELS[1 if (fallback if value is None else value) else 0]


class StartupEditor:
    def __init__(self, parent: tk.Tk, item: StartupItem | None) -> None:
        self.result: StartupItem | None = None
        self.window = tk.Toplevel(parent)
        self.window.title("Startup pipeline item")
        self.window.configure(bg=PANEL)
        self.window.transient(parent)
        self.window.grab_set()
        self.window.geometry("720x390")
        current = item or StartupItem("custom", "Custom RGB app", "app", True, "", (), 10)
        self.id_var = tk.StringVar(value=current.id)
        self.name_var = tk.StringVar(value=current.name)
        self.kind_var = tk.StringVar(value=current.kind)
        self.enabled_var = tk.BooleanVar(value=current.enabled)
        self.path_var = tk.StringVar(value=current.path)
        self.process_var = tk.StringVar(value=", ".join(current.process_names))
        self.delay_var = tk.StringVar(value=str(current.settle_seconds))
        body = ttk.Frame(self.window, padding=22)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="PIPELINE ITEM", style="Eyebrow.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        for row, label in enumerate(("Name", "Handler", "Executable", "Process names", "Settle delay"), start=1):
            ttk.Label(body, text=label).grid(row=row, column=0, sticky="w", pady=8)
        ttk.Entry(body, textvariable=self.name_var).grid(row=1, column=1, columnspan=2, sticky="ew", pady=8)
        ttk.Combobox(body, textvariable=self.kind_var, values=("app", "lconnect", "gcc", "deepcool", "bridge"), state="readonly").grid(row=2, column=1, sticky="ew", pady=8)
        ttk.Checkbutton(body, text="Enabled", variable=self.enabled_var).grid(row=2, column=2, sticky="e")
        ttk.Entry(body, textvariable=self.path_var).grid(row=3, column=1, sticky="ew", pady=8)
        ttk.Button(body, text="Browse…", command=self._browse).grid(row=3, column=2, padx=(8, 0))
        ttk.Entry(body, textvariable=self.process_var).grid(row=4, column=1, columnspan=2, sticky="ew", pady=8)
        ttk.Entry(body, textvariable=self.delay_var, width=9).grid(row=5, column=1, sticky="w", pady=8)
        ttk.Label(body, text="seconds after this item", style="PanelMuted.TLabel").grid(row=5, column=1, sticky="w", padx=(90, 0))
        ttk.Label(body, text="Process names are comma-separated without .exe. Special handlers keep the L-Connect API and DeepCool service checks.", style="PanelMuted.TLabel", wraplength=630).grid(row=6, column=0, columnspan=3, sticky="w", pady=(8, 14))
        controls = ttk.Frame(body, style="Panel.TFrame")
        controls.grid(row=7, column=0, columnspan=3, sticky="e")
        ttk.Button(controls, text="Cancel", command=self.window.destroy).pack(side="left", padx=6)
        ttk.Button(controls, text="SAVE ITEM", style="Accent.TButton", command=self._save).pack(side="left", padx=6)
        body.columnconfigure(1, weight=1)

    def _browse(self) -> None:
        selected = filedialog.askopenfilename(parent=self.window, title="Select executable", filetypes=(("Executable", "*.exe"), ("All files", "*.*")))
        if selected:
            self.path_var.set(selected)

    def _save(self) -> None:
        try:
            raw = {
                "id": re.sub(r"[^a-z0-9_-]+", "_", self.id_var.get().casefold()).strip("_") or "custom",
                "name": self.name_var.get().strip(), "kind": self.kind_var.get(),
                "enabled": self.enabled_var.get(), "path": self.path_var.get().strip(),
                "process_names": [x.strip() for x in self.process_var.get().split(",") if x.strip()],
                "settle_seconds": int(self.delay_var.get()),
            }
            self.result = startup_pipeline_from_config({"startup_pipeline": [raw]})[0]
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self.window)
            return
        self.window.destroy()

    def show(self) -> StartupItem | None:
        self.window.wait_window()
        return self.result


class GroupProfileEditor:
    """Edit one per-MAC SLV3 profile, including its physical LED zones."""

    def __init__(
        self,
        parent: tk.Tk,
        group: FanGroup,
        profile: GroupLightingProfile,
    ) -> None:
        self.result: GroupLightingProfile | None = None
        self.window = tk.Toplevel(parent)
        self.window.title(f"RGB profile — {group.name or group.mac}")
        self.window.configure(bg=BG)
        self.window.transient(parent)
        self.window.grab_set()
        self.window.geometry("1220x790")
        self.window.minsize(1120, 700)
        self.zone_mode_var = tk.StringVar(
            value=ZONE_MODE_LABELS.get(profile.zone_mode, ZONE_MODE_LABELS["entire"])
        )
        self.zone_vars: dict[
            str,
            dict[
                str,
                tuple[
                    tk.StringVar,
                    tk.StringVar,
                    tk.StringVar,
                    tk.StringVar,
                    ttk.Combobox,
                ],
            ],
        ] = {}

        header = tk.Canvas(self.window, height=92, bg=PANEL, highlightthickness=0)
        header.pack(fill="x")
        header.create_polygon(0, 0, 260, 0, 220, 92, 0, 92, fill="#151A18", outline="")
        header.create_rectangle(0, 0, 8, 92, fill=YELLOW, outline="")
        header.create_text(28, 29, anchor="w", text="PARALLEL GROUP PROFILE", fill=YELLOW, font=("Cascadia Mono", 10, "bold"))
        header.create_text(28, 59, anchor="w", text=group.name or group.mac, fill=TEXT, font=("Segoe UI", 20, "bold"))
        header.create_text(1190, 35, anchor="e", text=group.mac, fill=CYAN, font=("Cascadia Mono", 10, "bold"))
        header.create_text(1190, 60, anchor="e", text=f"{group.fan_count} FAN{'S' if group.fan_count != 1 else ''}  •  ENTIRE / INNER / OUTER", fill=MUTED, font=("Cascadia Mono", 9))

        body = ttk.Frame(self.window, padding=(24, 20))
        body.pack(fill="both", expand=True)
        mode_bar = ttk.Frame(body)
        mode_bar.pack(fill="x", pady=(0, 12))
        ttk.Label(mode_bar, text="ZONE MODE", style="EyebrowDark.TLabel").pack(side="left")
        zone_box = ttk.Combobox(
            mode_bar,
            textvariable=self.zone_mode_var,
            values=tuple(ZONE_MODE_LABELS.values()),
            state="readonly",
            width=27,
        )
        zone_box.pack(side="left", padx=(12, 18))
        zone_box.bind("<<ComboboxSelected>>", lambda _event: self._zone_mode_changed())
        ttk.Label(
            mode_bar,
            text="Split sends two native commands to the same MAC: Scope=Inner and Scope=Outer.",
            style="Muted.TLabel",
        ).pack(side="left")

        self.zone_notebook = ttk.Notebook(body)
        self.zone_notebook.pack(fill="both", expand=True)
        for zone, label, mappings in (
            ("entire", "ENTIRE FAN", profile.entire),
            ("inner", "INNER LEDS", profile.inner),
            ("outer", "OUTER LEDS", profile.outer),
        ):
            tab = ttk.Frame(self.zone_notebook, padding=(16, 14))
            self.zone_notebook.add(tab, text=label)
            self._build_zone_tab(tab, zone, mappings)

        controls = ttk.Frame(body)
        controls.pack(fill="x", pady=(14, 0))
        CyberButton(controls, "CANCEL", self.window.destroy).pack(side="left", padx=6)
        CyberButton(controls, "SAVE GROUP PROFILE", self._save, kind="primary", width=180).pack(side="left", padx=6)
        self._zone_mode_changed()

    def _build_zone_tab(
        self,
        tab: ttk.Frame,
        zone: str,
        mappings: dict[str, object],
    ) -> None:
        catalog = effect_catalog_for("parallel", group_scope=zone)
        label_to_key = {definition.label: key for key, definition in catalog.items()}
        labels = [definition.label for definition in catalog.values()]
        self.zone_vars[zone] = {}
        ttk.Label(
            tab,
            text=(
                "Complete-frame effects from L-Connect's All catalog."
                if zone == "entire"
                else "Side-zone catalog used by L-Connect for independent inner/outer lighting."
            ),
            style="Muted.TLabel",
        ).grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 12))
        for column, label in enumerate(
            ("GCC SOURCE", "L-CONNECT EFFECT", "COLOR PAYLOAD / PALETTE", "DIRECTION", "RULE")
        ):
            ttk.Label(tab, text=label, style="EyebrowDark.TLabel").grid(
                row=1,
                column=column,
                sticky="w",
                pady=(0, 7),
            )
        for row, source_mode in enumerate(SOURCE_MODES, start=2):
            mapping = mappings[source_mode]
            effect_var = tk.StringVar(value=EFFECT_CATALOG[mapping.effect].label)
            colors_var = tk.StringVar(value=", ".join(mapping.colors))
            direction_var = tk.StringVar(value=_direction_label(mapping))
            rule_var = tk.StringVar(value=_color_rule_text(mapping.effect, "parallel", group_scope=zone))
            ttk.Label(
                tab,
                text=MODE_LABELS[source_mode],
                style="OffSource.TLabel" if source_mode == "off" else "TLabel",
            ).grid(row=row, column=0, sticky="w", pady=6, padx=(0, 18))
            effect_box = ttk.Combobox(
                tab,
                textvariable=effect_var,
                values=labels,
                state="readonly",
            )
            effect_box.grid(row=row, column=1, sticky="ew", padx=(0, 12), pady=6)
            effect_box.bind(
                "<<ComboboxSelected>>",
                lambda _event, selected_zone=zone, source=source_mode: self._effect_changed(selected_zone, source),
            )
            ttk.Entry(tab, textvariable=colors_var).grid(row=row, column=2, sticky="ew", pady=6)
            direction_box = ttk.Combobox(
                tab,
                textvariable=direction_var,
                values=tuple(DIRECTION_LABELS.values()),
                state="readonly",
                width=25,
            )
            direction_box.grid(row=row, column=3, sticky="ew", padx=(12, 0), pady=6)
            ttk.Label(tab, textvariable=rule_var, style="Muted.TLabel").grid(
                row=row,
                column=4,
                sticky="w",
                padx=(12, 0),
            )
            self.zone_vars[zone][source_mode] = (
                effect_var,
                colors_var,
                direction_var,
                rule_var,
                direction_box,
            )
            self._set_direction_state(zone, source_mode, label_to_key)
        tab.columnconfigure(1, weight=2)
        tab.columnconfigure(2, weight=3)

    def _set_direction_state(
        self,
        zone: str,
        source_mode: str,
        label_to_key: dict[str, str] | None = None,
    ) -> None:
        effect_var, _colors_var, direction_var, _rule_var, direction_box = self.zone_vars[zone][source_mode]
        lookup = label_to_key or {
            definition.label: key
            for key, definition in effect_catalog_for("parallel", group_scope=zone).items()
        }
        definition = EFFECT_CATALOG[lookup[effect_var.get()]]
        if definition.supports_direction("parallel", group_scope=zone):
            if direction_var.get() not in DIRECTION_FROM_LABEL:
                direction_var.set(DIRECTION_LABELS[0])
            direction_box.configure(state="readonly", values=tuple(DIRECTION_LABELS.values()))
        else:
            direction_var.set(NO_DIRECTION_LABEL)
            direction_box.configure(state="disabled", values=(NO_DIRECTION_LABEL,))

    def _effect_changed(self, zone: str, source_mode: str) -> None:
        effect_var, colors_var, _direction_var, rule_var, _direction_box = self.zone_vars[zone][source_mode]
        label_to_key = {
            definition.label: key
            for key, definition in effect_catalog_for("parallel", group_scope=zone).items()
        }
        effect_key = label_to_key[effect_var.get()]
        minimum, maximum = EFFECT_CATALOG[effect_key].color_range("parallel")
        current = [value.strip() for value in colors_var.get().split(",") if value.strip()]
        if maximum == 0:
            colors_var.set("")
        elif len(current) < minimum or len(current) > maximum:
            colors_var.set(", ".join("gcc" for _ in range(max(1, minimum))))
        rule_var.set(_color_rule_text(effect_key, "parallel", group_scope=zone))
        self._set_direction_state(zone, source_mode, label_to_key)

    def _zone_mode_changed(self) -> None:
        zone_mode = ZONE_MODE_FROM_LABEL.get(self.zone_mode_var.get(), "entire")
        self.zone_notebook.select(
            {"entire": 0, "inner": 1, "outer": 2, "split": 1}[zone_mode]
        )

    def _save(self) -> None:
        try:
            normalized: dict[str, dict[str, object]] = {}
            for zone, variables in self.zone_vars.items():
                label_to_key = {
                    definition.label: key
                    for key, definition in effect_catalog_for("parallel", group_scope=zone).items()
                }
                raw: dict[str, dict[str, object]] = {}
                for source_mode, (
                    effect_var,
                    colors_var,
                    direction_var,
                    _rule_var,
                    _direction_box,
                ) in variables.items():
                    effect_key = label_to_key[effect_var.get()]
                    item: dict[str, object] = {
                        "effect": effect_key,
                        "colors": [
                            value.strip()
                            for value in colors_var.get().split(",")
                            if value.strip()
                        ],
                    }
                    if EFFECT_CATALOG[effect_key].supports_direction(
                        "parallel",
                        group_scope=zone,
                    ):
                        item["direction"] = DIRECTION_FROM_LABEL[direction_var.get()]
                    raw[source_mode] = item
                normalized[zone] = normalize_effect_mappings(
                    raw,
                    application_mode="parallel",
                    group_scope=zone,
                )
            self.result = GroupLightingProfile(
                zone_mode=ZONE_MODE_FROM_LABEL.get(self.zone_mode_var.get(), "entire"),
                entire=normalized["entire"],
                inner=normalized["inner"],
                outer=normalized["outer"],
            )
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self.window)
            return
        self.window.destroy()

    def show(self) -> GroupLightingProfile | None:
        self.window.wait_window()
        return self.result


class ControlCenter:
    def __init__(self, window: tk.Tk, package_root: Path) -> None:
        self.window, self.package_root = window, package_root.resolve()
        self.bridge_config_path = self.package_root / "config.json"
        self.startup_config_path = self.package_root / "startup-config.json"
        self.bridge_data, self.startup_data = read_json(self.bridge_config_path), read_json(self.startup_config_path)
        self.effect_vars: dict[str, tuple[tk.StringVar, tk.StringVar, tk.StringVar]] = {}
        self.effect_hint_vars: dict[str, tk.StringVar] = {}
        self.effect_boxes: dict[str, ttk.Combobox] = {}
        self.direction_boxes: dict[str, ttk.Combobox] = {}
        self.timing_vars: dict[str, tk.StringVar] = {}
        self.fan_groups = fan_groups_from_config(self.bridge_data)
        self.group_profiles = group_lighting_profiles_from_config(self.bridge_data)
        self.startup_items = startup_pipeline_from_config(self.startup_data)
        mode = str(self.bridge_data.get("lighting_mode", "merged"))
        self.lighting_mode_var, self.route_help_var = tk.StringVar(value=ROUTE_LABELS.get(mode, ROUTE_LABELS["merged"])), tk.StringVar()
        off_behavior = str(self.bridge_data.get("off_behavior", "blackout")).strip().casefold()
        self.off_behavior_var = tk.StringVar(value=OFF_BEHAVIOR_LABELS.get(off_behavior, OFF_BEHAVIOR_LABELS["blackout"]))
        self.preset_var = tk.StringVar()
        self.status_vars = {key: tk.StringVar(value="SCANNING…") for key in ("lconnect", "gcc", "bridge", "startup", "deepcool")}
        self.activity_var = tk.StringVar(value="SYSTEM READY")
        window.title(APP_TITLE)
        window.geometry("1320x900")
        window.minsize(1080, 760)
        window.configure(bg=BG)
        # Tk defaults to ten visible rows and keeps the previous scroll
        # position, which made the 11-effect Merge catalog look incomplete.
        window.option_add("*TCombobox*Listbox.height", 22)
        self._configure_style()
        self._build_ui()
        self.refresh_status()

    def _configure_style(self) -> None:
        s = ttk.Style(self.window)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=TEXT, fieldbackground=FIELD, bordercolor=BORDER, font=("Segoe UI", 10))
        s.configure("TFrame", background=BG); s.configure("Panel.TFrame", background=PANEL)
        s.configure("TLabel", background=BG, foreground=TEXT); s.configure("Panel.TLabel", background=PANEL, foreground=TEXT)
        s.configure("Muted.TLabel", background=BG, foreground=MUTED); s.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED)
        s.configure("Section.TLabel", background=BG, foreground=TEXT, font=("Segoe UI Semibold", 15))
        s.configure("Eyebrow.TLabel", background=PANEL, foreground=CYAN, font=("Segoe UI Semibold", 9))
        s.configure("EyebrowDark.TLabel", background=BG, foreground=CYAN, font=("Cascadia Mono", 9, "bold"))
        s.configure("OffSource.TLabel", background=BG, foreground=MAGENTA, font=("Segoe UI Semibold", 10))
        s.configure("TButton", background=PANEL_ALT, foreground=TEXT, bordercolor=BORDER, padding=(12, 8))
        s.map("TButton", background=[("active", "#172A49")], bordercolor=[("active", CYAN)])
        s.configure("Accent.TButton", background=YELLOW, foreground=BG, bordercolor=YELLOW, font=("Segoe UI Semibold", 10), padding=(14, 9)); s.map("Accent.TButton", background=[("active", "#FFF84A")])
        s.configure("Danger.TButton", background="#351326", foreground="#FFB4C6", bordercolor=DANGER)
        s.configure("TNotebook", background=BG, borderwidth=0); s.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(16, 10), borderwidth=0)
        s.map("TNotebook.Tab", background=[("selected", PANEL_ALT)], foreground=[("selected", YELLOW)])
        s.configure("Treeview", background=FIELD, fieldbackground=FIELD, foreground=TEXT, rowheight=30, bordercolor=BORDER)
        s.configure("Treeview.Heading", background=PANEL_ALT, foreground=CYAN, relief="flat", font=("Cascadia Mono", 9, "bold")); s.map("Treeview", background=[("selected", "#303526")], foreground=[("selected", YELLOW)])
        s.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT, bordercolor=BORDER, padding=7)
        s.configure("TCombobox", fieldbackground=FIELD, background=PANEL_ALT, foreground=TEXT, arrowcolor=CYAN, bordercolor=BORDER, padding=6); s.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)])
        s.configure("TCheckbutton", background=BG, foreground=TEXT); s.map("TCheckbutton", background=[("active", BG)], indicatorcolor=[("selected", CYAN)])
        s.configure("TLabelframe", background=BG, foreground=CYAN, bordercolor=BORDER); s.configure("TLabelframe.Label", background=BG, foreground=CYAN)

    def _build_ui(self) -> None:
        header = tk.Canvas(self.window, height=116, bg=BG, highlightthickness=0)
        header.pack(fill="x")
        def draw_header(_event: tk.Event | None = None) -> None:
            width = max(820, header.winfo_width())
            header.delete("all")
            header.create_rectangle(0, 0, width, 108, fill=PANEL, outline="")
            header.create_polygon(0, 0, 420, 0, 372, 108, 0, 108, fill="#151A18", outline="")
            header.create_polygon(0, 0, 14, 0, 14, 108, 0, 108, fill=YELLOW, outline="")
            header.create_polygon(14, 0, 21, 0, 21, 76, 14, 91, fill=CYAN, outline="")
            header.create_polygon(width - 285, 0, width, 0, width, 35, width - 305, 35, fill="#0B2025", outline="")
            header.create_text(42, 30, anchor="w", text="SBMD // RGB STACK", fill=YELLOW, font=("Cascadia Mono", 10, "bold"))
            header.create_text(42, 69, anchor="w", text="CONTROL CENTER", fill=TEXT, font=("Segoe UI", 25, "bold"))
            header.create_text(width - 34, 28, anchor="e", text="GCC  →  L-CONNECT", fill=CYAN, font=("Cascadia Mono", 11, "bold"))
            header.create_text(width - 34, 67, anchor="e", text="LIGHTING  /  STARTUP  /  TELEMETRY COEXISTENCE", fill=MUTED, font=("Cascadia Mono", 9))
            _round_rect(header, (width - 184, 80, width - 34, 106), 12, fill="#152319", outline="#2A5137", width=1)
            header.create_text(width - 109, 93, text="●  BRIDGE READY", fill=GOOD, font=("Cascadia Mono", 8, "bold"))
        header.bind("<Configure>", draw_header)
        notebook = ttk.Notebook(self.window); notebook.pack(fill="both", expand=True, padx=18, pady=(0, 8))
        tabs = []
        for name in ("DASHBOARD", "EFFECT MATRIX", "BOOT PIPELINE", "L-WIRELESS", "SYSTEM LOG"):
            tab = ttk.Frame(notebook, padding=18); notebook.add(tab, text=name); tabs.append(tab)
        self.dashboard_tab, self.effects_tab, self.startup_tab, self.fans_tab, self.logs_tab = tabs
        self._build_dashboard(); self._build_effects(); self._build_startup(); self._build_fans(); self._build_logs()
        footer = ttk.Frame(self.window, padding=(20, 4, 20, 12)); footer.pack(fill="x")
        ttk.Label(footer, text="◆", foreground=YELLOW).pack(side="left"); ttk.Label(footer, textvariable=self.activity_var, foreground=MUTED).pack(side="left", padx=(7, 0)); ttk.Label(footer, text=APP_VERSION, foreground=CYAN).pack(side="right")

    def _build_dashboard(self) -> None:
        ttk.Label(self.dashboard_tab, text="LIVE STACK STATUS", style="Section.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        cards = (("L-CONNECT API", "lconnect", CYAN), ("GCC LIGHTING STATE", "gcc", MAGENTA), ("RGB BRIDGE", "bridge", VIOLET), ("WINDOWS STARTUP", "startup", CYAN), ("DEEPCOOL LCD", "deepcool", MAGENTA))
        for index, (label, key, accent) in enumerate(cards):
            row, column = divmod(index, 2)
            card = StatusCard(self.dashboard_tab, label, self.status_vars[key], accent)
            card.grid(row=row + 1, column=column, sticky="nsew", padx=(0, 10) if column == 0 else (10, 0), pady=7)
        self.dashboard_tab.columnconfigure(0, weight=1); self.dashboard_tab.columnconfigure(1, weight=1)
        actions = ttk.Frame(self.dashboard_tab); actions.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(18, 8))
        for label, command, kind in (("REFRESH", self.refresh_status, "normal"), ("START FULL STACK", self.start_stack, "primary"), ("START BRIDGE", self.start_bridge, "normal"), ("STOP BRIDGE", self.stop_bridge, "danger"), ("APPLY GCC ONCE", self.apply_once, "normal")):
            CyberButton(actions, label, command, kind=kind).pack(side="left", padx=(0, 10))
        ttk.Label(self.dashboard_tab, text="DeepCool remains vendor-managed: LCD layout, rotation, sensor service and motherboard RGB sync are preserved.", style="Muted.TLabel").grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def _build_effects(self) -> None:
        top = ttk.Frame(self.effects_tab); top.grid(row=0, column=0, columnspan=5, sticky="ew")
        ttk.Label(top, text="EFFECT ROUTING MATRIX", style="Section.TLabel").pack(side="left")
        route = ttk.Combobox(top, textvariable=self.lighting_mode_var, values=tuple(ROUTE_LABELS.values()), state="readonly", width=22); route.pack(side="right")
        route.bind("<<ComboboxSelected>>", lambda _event: self._route_changed())
        ttk.Label(top, text="APPLICATION MODE", foreground=CYAN).pack(side="right", padx=(0, 10))
        off_box = ttk.Combobox(top, textvariable=self.off_behavior_var, values=tuple(OFF_BEHAVIOR_LABELS.values()), state="readonly", width=28)
        off_box.pack(side="right", padx=(0, 18))
        off_box.bind("<<ComboboxSelected>>", lambda _event: self._off_behavior_changed())
        ttk.Label(top, text="GCC OFF", foreground=MAGENTA).pack(side="right", padx=(0, 10))
        ttk.Label(self.effects_tab, textvariable=self.route_help_var, foreground=MAGENTA).grid(row=1, column=0, columnspan=5, sticky="w", pady=(8, 4))
        ttk.Label(self.effects_tab, text="Every GCC state can select every effect exposed by the active L-Connect route. Use gcc or #RRGGBB, comma-separated.", style="Muted.TLabel").grid(row=2, column=0, columnspan=5, sticky="w", pady=(0, 16))
        for col, label in enumerate(("GCC SOURCE", "L-CONNECT EFFECT", "COLOR PAYLOAD / PALETTE", "DIRECTION", "RULE")):
            ttk.Label(self.effects_tab, text=label, foreground=CYAN).grid(row=3, column=col, sticky="w", pady=(0, 6))
        catalog, mappings = effect_catalog_for(self._lighting_mode()), bridge_effect_mappings(self.bridge_data)
        self.effect_label_to_key = {d.label: key for key, d in catalog.items()}; self.effect_key_to_label = {key: d.label for key, d in catalog.items()}
        labels = [d.label for d in catalog.values()]
        for row, source_mode in enumerate(SOURCE_MODES, start=4):
            mapping = mappings[source_mode]
            effect_var = tk.StringVar(value=EFFECT_CATALOG[mapping.effect].label)
            colors_var = tk.StringVar(value=", ".join(mapping.colors))
            direction_var = tk.StringVar(
                value=_direction_label(mapping, int(self.bridge_data.get("direction", 0)))
            )
            hint_var = tk.StringVar(value=_color_rule_text(mapping.effect, self._lighting_mode()))
            self.effect_vars[source_mode] = (effect_var, colors_var, direction_var)
            self.effect_hint_vars[source_mode] = hint_var
            ttk.Label(self.effects_tab, text=MODE_LABELS[source_mode], style="OffSource.TLabel" if source_mode == "off" else "TLabel").grid(row=row, column=0, sticky="w", pady=6, padx=(0, 18))
            box = ttk.Combobox(self.effects_tab, textvariable=effect_var, values=labels, state="readonly")
            box.grid(row=row, column=1, sticky="ew", padx=(0, 14), pady=6)
            box.bind("<<ComboboxSelected>>", lambda _event, source=source_mode: self._effect_selection_changed(source))
            self.effect_boxes[source_mode] = box
            ttk.Entry(self.effects_tab, textvariable=colors_var).grid(row=row, column=2, sticky="ew", pady=6)
            direction_box = ttk.Combobox(
                self.effects_tab,
                textvariable=direction_var,
                values=tuple(DIRECTION_LABELS.values()),
                state="readonly",
                width=25,
            )
            direction_box.grid(row=row, column=3, sticky="ew", padx=(12, 0), pady=6)
            self.direction_boxes[source_mode] = direction_box
            ttk.Label(self.effects_tab, textvariable=hint_var, style="Muted.TLabel").grid(row=row, column=4, sticky="w", padx=(12, 0))
        control_row = 4 + len(SOURCE_MODES)
        controls = ttk.Frame(self.effects_tab); controls.grid(row=control_row, column=0, columnspan=5, sticky="ew", pady=(20, 0))
        CyberButton(controls, "SAVE MATRIX", self.save_effects).pack(side="left", padx=(0, 10))
        CyberButton(controls, "SAVE + RESTART BRIDGE", lambda: self.save_effects(restart=True), kind="primary", width=190).pack(side="left", padx=10)
        CyberButton(controls, "RESTORE DEFAULTS", self.reset_effects).pack(side="left", padx=10)
        self.effects_tab.columnconfigure(1, weight=2); self.effects_tab.columnconfigure(2, weight=3)
        self._route_changed(initial=True)

    def _lighting_mode(self) -> str:
        return {label: key for key, label in ROUTE_LABELS.items()}.get(self.lighting_mode_var.get(), "merged")

    def _off_behavior(self) -> str:
        return {label: key for key, label in OFF_BEHAVIOR_LABELS.items()}.get(
            self.off_behavior_var.get(),
            "blackout",
        )

    def _off_behavior_changed(self) -> None:
        behavior = self._off_behavior()
        self.activity_var.set(
            "GCC OFF WILL BLACK OUT L-CONNECT — SAVE TO APPLY"
            if behavior == "blackout"
            else "GCC OFF WILL RUN ITS MAPPED EFFECT — SAVE TO APPLY"
        )

    def _effect_selection_changed(self, source_mode: str) -> None:
        effect_var, colors_var, _direction_var = self.effect_vars[source_mode]
        effect_key = self.effect_label_to_key[effect_var.get()]
        minimum, maximum = EFFECT_CATALOG[effect_key].color_range(self._lighting_mode())
        current = [value.strip() for value in colors_var.get().split(",") if value.strip()]
        if maximum == 0:
            colors_var.set("")
        elif len(current) < minimum or len(current) > maximum:
            colors_var.set(", ".join("gcc" for _ in range(max(1, minimum))))
        self.effect_hint_vars[source_mode].set(_color_rule_text(effect_key, self._lighting_mode()))
        self._set_main_direction_state(source_mode)
        self.activity_var.set(f"{MODE_LABELS[source_mode].upper()} ROUTE CHANGED — SAVE TO APPLY")

    def _set_main_direction_state(self, source_mode: str) -> None:
        effect_var, _colors_var, direction_var = self.effect_vars[source_mode]
        effect_key = self.effect_label_to_key[effect_var.get()]
        definition = EFFECT_CATALOG[effect_key]
        box = self.direction_boxes[source_mode]
        if definition.supports_direction(
            self._lighting_mode(),
            group_scope="entire",
        ):
            if direction_var.get() not in DIRECTION_FROM_LABEL:
                direction_var.set(DIRECTION_LABELS[0])
            box.configure(state="readonly", values=tuple(DIRECTION_LABELS.values()))
        else:
            direction_var.set(NO_DIRECTION_LABEL)
            box.configure(state="disabled", values=(NO_DIRECTION_LABEL,))

    def _route_changed(self, *, initial: bool = False) -> None:
        mode, old = self._lighting_mode(), getattr(self, "effect_label_to_key", {})
        self.route_help_var.set(ROUTE_HELP[mode])
        catalog = effect_catalog_for(mode)
        self.effect_label_to_key = {d.label: key for key, d in catalog.items()}; self.effect_key_to_label = {key: d.label for key, d in catalog.items()}
        labels = [d.label for d in catalog.values()]
        for source_mode, box in self.effect_boxes.items():
            box.configure(values=labels)
            effect_var, colors_var, _direction_var = self.effect_vars[source_mode]
            if old.get(effect_var.get()) not in catalog:
                fallback = DEFAULT_EFFECT_MAPPINGS[source_mode]
                effect_var.set(catalog[fallback.effect].label)
                colors_var.set(", ".join(fallback.colors))
            effect_key = self.effect_label_to_key[effect_var.get()]
            self.effect_hint_vars[source_mode].set(_color_rule_text(effect_key, mode))
            self._set_main_direction_state(source_mode)
        if not initial:
            self.activity_var.set("ROUTE CHANGED — SAVE + RESTART TO APPLY")

    def _build_startup(self) -> None:
        ttk.Label(self.startup_tab, text="ORDERED BOOT PIPELINE", style="Section.TLabel").grid(row=0, column=0, columnspan=6, sticky="w")
        ttk.Label(self.startup_tab, text="Apps run top-to-bottom. Place vendor RGB tools before or after GCC according to their SDK dependency.", style="Muted.TLabel").grid(row=1, column=0, columnspan=6, sticky="w", pady=(4, 12))
        self.startup_tree = ttk.Treeview(self.startup_tab, columns=("enabled", "order", "name", "kind", "delay", "path"), show="headings", selectmode="browse", height=11)
        for key, label, width in (("enabled", "ON", 54), ("order", "#", 48), ("name", "APPLICATION", 220), ("kind", "HANDLER", 100), ("delay", "DELAY", 80), ("path", "EXECUTABLE", 500)):
            self.startup_tree.heading(key, text=label); self.startup_tree.column(key, width=width, anchor="center" if key in {"enabled", "order", "kind", "delay"} else "w")
        self.startup_tree.grid(row=2, column=0, columnspan=6, sticky="nsew"); self.startup_tab.rowconfigure(2, weight=1); self.startup_tab.columnconfigure(5, weight=1)
        self._refresh_startup_tree()
        labels = [str(v["name"]) for v in STARTUP_PRESETS.values()]; self.preset_label_to_key = {str(v["name"]): key for key, v in STARTUP_PRESETS.items()}; self.preset_var.set(labels[0])
        bar = ttk.Frame(self.startup_tab); bar.grid(row=3, column=0, columnspan=6, sticky="ew", pady=(12, 5))
        ttk.Combobox(bar, textvariable=self.preset_var, values=labels, state="readonly", width=25).pack(side="left")
        for label, command, kind, width in (
            ("ADD PRESET", self.add_startup_preset, "normal", 112),
            ("ADD CUSTOM", self.add_startup_custom, "normal", 112),
            ("EDIT", self.edit_startup_item, "normal", 84),
            ("ENABLE / DISABLE", self.toggle_startup_item, "normal", 142),
            ("REMOVE", self.remove_startup_item, "danger", 96),
            ("MOVE UP", lambda: self.move_startup_item(-1), "normal", 96),
            ("MOVE DOWN", lambda: self.move_startup_item(1), "normal", 106),
        ):
            CyberButton(bar, label, command, kind=kind, width=width).pack(side="left", padx=3)
        timing = ttk.LabelFrame(self.startup_tab, text="GLOBAL SAFETY TIMERS", padding=12); timing.grid(row=4, column=0, columnspan=6, sticky="ew", pady=(12, 0))
        for i, (key, label) in enumerate(TIMING_FIELDS):
            ttk.Label(timing, text=label).grid(row=0, column=i * 2, sticky="w", padx=(0, 7)); var = tk.StringVar(value=str(self.startup_data.get(key, 0))); self.timing_vars[key] = var; ttk.Entry(timing, textvariable=var, width=7).grid(row=0, column=i * 2 + 1, padx=(0, 18))
        self.deepcool_relaunch_var = tk.BooleanVar(value=bool(self.startup_data.get("deepcool_relaunch_if_early", True)))
        ttk.Checkbutton(timing, text="Clean-relaunch DeepCool when its UI beats its services", variable=self.deepcool_relaunch_var).grid(row=1, column=0, columnspan=8, sticky="w", pady=(10, 0))
        controls = ttk.Frame(self.startup_tab); controls.grid(row=5, column=0, columnspan=6, sticky="ew", pady=(14, 0))
        CyberButton(controls, "SAVE PIPELINE", self.save_startup).pack(side="left", padx=(0, 10))
        CyberButton(controls, "INSTALL LOGIN STARTUP", self.install_startup, kind="primary", width=190).pack(side="left", padx=10)
        CyberButton(controls, "REMOVE LOGIN STARTUP", self.remove_startup, kind="danger", width=190).pack(side="left", padx=10)

    def _build_fans(self) -> None:
        ttk.Label(self.fans_tab, text="L-WIRELESS TARGET GROUPS", style="Section.TLabel").pack(anchor="w")
        ttk.Label(self.fans_tab, text="Parallel mode addresses every MAC directly. Use Entire for one effect over the full frame, or Split for independent Inner and Outer effects, palettes and directions. The L-Connect Merge checkbox may stay in either position.", style="Muted.TLabel").pack(anchor="w", pady=(4, 12))
        self.fan_tree = ttk.Treeview(self.fans_tab, columns=("name", "mac", "fans", "leds", "profile"), show="headings", selectmode="browse", height=14)
        for key, label, width in (("name", "GROUP", 310), ("mac", "MAC", 260), ("fans", "FANS", 70), ("leds", "LEDS", 80), ("profile", "PARALLEL RGB PROFILE", 190)):
            self.fan_tree.heading(key, text=label); self.fan_tree.column(key, width=width, anchor="center" if key in {"fans", "leds"} else "w")
        self.fan_tree.pack(fill="both", expand=True); self._refresh_fan_tree()
        controls = ttk.Frame(self.fans_tab); controls.pack(fill="x", pady=(12, 0))
        for label, command, kind, width in (
            ("DISCOVER FROM LOGS", self.discover_groups, "normal", 170),
            ("ADD", self.add_group, "normal", 90),
            ("EDIT", self.edit_group, "normal", 90),
            ("REMOVE", self.remove_group, "danger", 100),
            ("EDIT RGB PROFILE", self.edit_group_profile, "normal", 150),
            ("USE DEFAULT PROFILE", self.reset_group_profile, "normal", 175),
            ("SAVE + RESTART BRIDGE", lambda: self.save_groups(restart=True), "primary", 195),
        ):
            CyberButton(controls, label, command, kind=kind, width=width).pack(side="left", padx=(0, 7))

    def _build_logs(self) -> None:
        controls = ttk.Frame(self.logs_tab); controls.pack(fill="x", pady=(0, 10))
        CyberButton(controls, "REFRESH LOG", self.refresh_logs).pack(side="left", padx=(0, 8))
        CyberButton(controls, "OPEN LOG FOLDER", self.open_log_folder).pack(side="left")
        self.log_text = tk.Text(self.logs_tab, wrap="none", font=("Cascadia Mono", 9), state="disabled", bg="#030710", fg=GOOD, insertbackground=TEXT, selectbackground=VIOLET, relief="flat", padx=12, pady=12)
        self.log_text.pack(fill="both", expand=True); self.refresh_logs()

    def _background(self, action: str, operation: Callable[[], str], *, refresh: bool = True) -> None:
        self.activity_var.set(action.upper() + "…")
        def worker() -> None:
            try:
                result = operation()
            except Exception as exc:
                self.window.after(0, lambda: self._operation_failed(action, exc)); return
            self.window.after(0, lambda: self._operation_finished(result, refresh))
        threading.Thread(target=worker, daemon=True).start()

    def _operation_failed(self, action: str, exc: Exception) -> None:
        self.activity_var.set(action.upper() + " FAILED"); messagebox.showerror(APP_TITLE, str(exc), parent=self.window)

    def _operation_finished(self, result: str, refresh: bool) -> None:
        self.activity_var.set(result.upper())
        if refresh:
            self.refresh_status(); self.refresh_logs()

    def _powershell(self, script_name: str, *arguments: str) -> str:
        if os.name != "nt": raise RuntimeError("This action is available on Windows only")
        exe = shutil.which("powershell.exe")
        if not exe: raise RuntimeError("Windows PowerShell was not found")
        script = self.package_root / script_name
        process = subprocess.run([exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *arguments], cwd=self.package_root, text=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output = (process.stdout + "\n" + process.stderr).strip()
        if process.returncode: raise RuntimeError(output or f"{script_name} exited with code {process.returncode}")
        return output

    def _python_command(self, *, windowless: bool) -> list[str]:
        names = ("pyw.exe", "pythonw.exe", "py.exe", "python.exe") if windowless else ("py.exe", "python.exe")
        for name in names:
            exe = shutil.which(name)
            if exe: return [exe, "-3"] if Path(exe).name.casefold().startswith(("py.", "pyw.")) else [exe]
        raise RuntimeError("Python 3 was not found in PATH")

    def _bridge_args(self) -> list[str]:
        return ["-m", "gcc_lconnect_bridge.bridge", "--config", str(self.bridge_config_path)]

    def _bridge_running(self) -> bool:
        if os.name != "nt": return False
        marker = str(self.bridge_config_path).replace("'", "''")
        command = f"$marker='{marker}'; $p=Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {{$_.Name -in @('python.exe','pythonw.exe','py.exe','pyw.exe') -and $_.CommandLine -match 'gcc_lconnect_bridge\\.bridge' -and $_.CommandLine.IndexOf($marker,[System.StringComparison]::OrdinalIgnoreCase) -ge 0}}; if($p){{'yes'}}else{{'no'}}"
        process = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command], text=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return process.returncode == 0 and process.stdout.strip() == "yes"

    def refresh_status(self) -> None:
        self.activity_var.set("REFRESHING STATUS…")
        def operation() -> dict[str, str]:
            result: dict[str, str] = {}
            try:
                config = load_config(self.bridge_config_path); controller, source = LConnectApi(config.lconnect_url).discover_lwireless_controller(); result["lconnect"] = f"ONLINE  //  {controller}  //  {source}"
            except Exception as exc: result["lconnect"] = f"NOT READY  //  {exc}"
            try:
                config = load_config(self.bridge_config_path); state = parse_gcc_state(config.gcc_state_path); result["gcc"] = f"{state.mode.upper()} ({state.mode_code})  //  {state.color.hex}  //  SPEED {state.speed_level}  //  BRIGHT {state.brightness_level}"
            except Exception as exc: result["gcc"] = f"UNAVAILABLE  //  {exc}"
            result["bridge"] = "RUNNING" if self._bridge_running() else "STOPPED"
            result["startup"] = "INSTALLED" if self._startup_shortcut_path().exists() else "NOT INSTALLED"
            result["deepcool"] = "VENDOR MANAGED  //  LCD + RGB FLAGS PRESERVED"
            return result
        def worker() -> None:
            status = operation(); self.window.after(0, lambda: self._show_status(status))
        threading.Thread(target=worker, daemon=True).start()

    def _show_status(self, status: dict[str, str]) -> None:
        for key, value in status.items(): self.status_vars[key].set(value)
        self.activity_var.set("STATUS REFRESHED")

    def start_stack(self) -> None:
        if self.save_startup(show_confirmation=False): self._background("Starting full stack", lambda: self._powershell("Start-RGB-Stack.ps1", "-SkipInitialDelay") and "Full stack startup completed")

    def start_bridge(self) -> None:
        def operation() -> str:
            if self._bridge_running(): return "Bridge is already running"
            self._powershell("Stop-Bridge.ps1")
            env = os.environ.copy(); env["PYTHONPATH"] = str(self.package_root / "src")
            subprocess.Popen(self._python_command(windowless=True) + self._bridge_args(), cwd=self.package_root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)); time.sleep(2)
            if not self._bridge_running(): raise RuntimeError("The bridge process did not stay running; inspect bridge.log")
            return "Bridge started"
        self._background("Starting bridge", operation)

    def stop_bridge(self) -> None:
        self._background("Stopping bridge", lambda: self._powershell("Stop-Bridge.ps1") and "Bridge stopped")

    def apply_once(self) -> None:
        def operation() -> str:
            env = os.environ.copy(); env["PYTHONPATH"] = str(self.package_root / "src")
            process = subprocess.run(self._python_command(windowless=False) + self._bridge_args() + ["--once"], cwd=self.package_root, env=env, text=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if process.returncode: raise RuntimeError((process.stdout + "\n" + process.stderr).strip())
            return "Current GCC state applied once"
        self._background("Applying GCC state", operation)

    def save_effects(self, restart: bool = False) -> None:
        mode, raw = self._lighting_mode(), {}
        for source_mode, (effect_var, colors_var, direction_var) in self.effect_vars.items():
            effect_key = self.effect_label_to_key[effect_var.get()]
            item: dict[str, object] = {
                "effect": effect_key,
                "colors": [x.strip() for x in colors_var.get().split(",") if x.strip()],
            }
            if EFFECT_CATALOG[effect_key].supports_direction(mode, group_scope="entire"):
                item["direction"] = DIRECTION_FROM_LABEL[direction_var.get()]
            raw[source_mode] = item
        try:
            mappings = normalize_effect_mappings(raw, application_mode=mode)
            self.bridge_data = read_json(self.bridge_config_path)
            self.bridge_data["lighting_mode"] = mode
            self.bridge_data["off_behavior"] = self._off_behavior()
            self.bridge_data["effect_mappings"] = effect_mappings_to_json(mappings)
            write_json(self.bridge_config_path, self.bridge_data)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self.window); return
        self.activity_var.set("EFFECT MATRIX SAVED")
        if restart:
            def operation() -> str:
                self._powershell("Stop-Bridge.ps1"); env = os.environ.copy(); env["PYTHONPATH"] = str(self.package_root / "src")
                subprocess.Popen(self._python_command(windowless=True) + self._bridge_args(), cwd=self.package_root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)); time.sleep(2)
                if not self._bridge_running(): raise RuntimeError("Mappings were saved, but the bridge did not stay running")
                return "Mappings saved and bridge restarted"
            self._background("Restarting bridge", operation)

    def reset_effects(self) -> None:
        for source_mode, mapping in DEFAULT_EFFECT_MAPPINGS.items():
            effect_var, colors_var, direction_var = self.effect_vars[source_mode]; effect_var.set(EFFECT_CATALOG[mapping.effect].label); colors_var.set(", ".join(mapping.colors)); direction_var.set(DIRECTION_LABELS[0])
            self.effect_hint_vars[source_mode].set(_color_rule_text(mapping.effect, self._lighting_mode()))
            self._set_main_direction_state(source_mode)
        self.off_behavior_var.set(OFF_BEHAVIOR_LABELS["blackout"])
        self.activity_var.set("DEFAULT MATRIX LOADED — SAVE TO APPLY")

    def _selected_startup_index(self) -> int | None:
        selected = self.startup_tree.selection(); return self.startup_tree.index(selected[0]) if selected else None

    def _refresh_startup_tree(self) -> None:
        if not hasattr(self, "startup_tree"): return
        for row in self.startup_tree.get_children(): self.startup_tree.delete(row)
        for index, item in enumerate(self.startup_items, start=1):
            path = "Built into this package" if item.kind == "bridge" else item.path or "Choose executable…"
            self.startup_tree.insert("", "end", values=("●" if item.enabled else "○", index, item.name, item.kind, f"{item.settle_seconds}s", path))

    def _unique_startup_id(self, base: str) -> str:
        existing, candidate, number = {x.id for x in self.startup_items}, base, 2
        while candidate in existing: candidate, number = f"{base}_{number}", number + 1
        return candidate

    def add_startup_preset(self) -> None:
        key = self.preset_label_to_key[self.preset_var.get()]; preset = dict(STARTUP_PRESETS[key]); preset["id"] = self._unique_startup_id(key); preset["enabled"] = bool(preset.get("path")) or preset.get("kind") == "bridge"
        item = startup_pipeline_from_config({"startup_pipeline": [preset]})[0]; self.startup_items.append(item); self._refresh_startup_tree()
        row = self.startup_tree.get_children()[-1]; self.startup_tree.selection_set(row); self.startup_tree.see(row)
        if not item.path and item.kind != "bridge": self.edit_startup_item()

    def add_startup_custom(self) -> None:
        item = StartupEditor(self.window, None).show()
        if item: item.id = self._unique_startup_id(item.id); self.startup_items.append(item); self._refresh_startup_tree()

    def edit_startup_item(self) -> None:
        index = self._selected_startup_index()
        if index is None: messagebox.showinfo(APP_TITLE, "Select a pipeline item first.", parent=self.window); return
        item = StartupEditor(self.window, self.startup_items[index]).show()
        if item: item.id = self.startup_items[index].id; self.startup_items[index] = item; self._refresh_startup_tree()

    def toggle_startup_item(self) -> None:
        index = self._selected_startup_index()
        if index is not None: self.startup_items[index].enabled = not self.startup_items[index].enabled; self._refresh_startup_tree()

    def remove_startup_item(self) -> None:
        index = self._selected_startup_index()
        if index is not None: del self.startup_items[index]; self._refresh_startup_tree()

    def move_startup_item(self, offset: int) -> None:
        index = self._selected_startup_index()
        if index is None or not 0 <= index + offset < len(self.startup_items): return
        target = index + offset; self.startup_items[index], self.startup_items[target] = self.startup_items[target], self.startup_items[index]; self._refresh_startup_tree(); row = self.startup_tree.get_children()[target]; self.startup_tree.selection_set(row); self.startup_tree.see(row)

    def save_startup(self, *, show_confirmation: bool = True) -> bool:
        try:
            data = read_json(self.startup_config_path); valid = startup_pipeline_from_config({"startup_pipeline": startup_pipeline_to_json(self.startup_items)}); data["startup_pipeline"] = startup_pipeline_to_json(valid)
            for key, variable in self.timing_vars.items():
                value, upper = int(variable.get()), 100 if key == "deepcool_usb_error_threshold" else 600
                if not 0 <= value <= upper: raise ValueError(f"{key} must be between 0 and {upper}")
                data[key] = value
            data["deepcool_relaunch_if_early"] = bool(self.deepcool_relaunch_var.get()); write_json(self.startup_config_path, data); self.startup_data = data
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self.window); return False
        self.activity_var.set("BOOT PIPELINE SAVED")
        if show_confirmation: messagebox.showinfo(APP_TITLE, "Startup pipeline was saved.", parent=self.window)
        return True

    def install_startup(self) -> None:
        if self.save_startup(show_confirmation=False): self._background("Installing login startup", lambda: self._powershell("Install-Auto-Startup.ps1") and "Login startup installed")

    def remove_startup(self) -> None:
        self._background("Removing login startup", lambda: self._powershell("Remove-Auto-Startup.ps1") and "Login startup removed")

    def _startup_shortcut_path(self) -> Path:
        return Path(os.environ.get("APPDATA", Path.home())) / "Microsoft/Windows/Start Menu/Programs/Startup/SBMD RGB Stack.lnk"

    def _refresh_fan_tree(self) -> None:
        if not hasattr(self, "fan_tree"): return
        for item in self.fan_tree.get_children(): self.fan_tree.delete(item)
        for group in self.fan_groups:
            configured = self.group_profiles.get(group.mac.casefold())
            profile = (
                f"CUSTOM {configured.zone_mode.upper()}"
                if configured is not None
                else "INHERITED ENTIRE"
            )
            self.fan_tree.insert("", "end", values=(group.name, group.mac, group.fan_count, group.effective_led_count, profile))

    def discover_groups(self) -> None:
        def operation() -> str:
            groups = discover_lwireless_groups(); self.window.after(0, lambda: self._set_discovered_groups(groups)); return f"Discovered {len(groups)} L-Wireless group(s); review and save"
        self._background("Discovering L-Wireless groups", operation, refresh=False)

    def _set_discovered_groups(self, groups: list[FanGroup]) -> None:
        self.fan_groups = groups; self._refresh_fan_tree()

    def _selected_group_index(self) -> int | None:
        selected = self.fan_tree.selection(); return self.fan_tree.index(selected[0]) if selected else None

    def _ask_group(self, current: FanGroup | None = None) -> FanGroup | None:
        name = simpledialog.askstring(APP_TITLE, "Group name:", initialvalue=current.name if current else "", parent=self.window)
        if name is None: return None
        mac = simpledialog.askstring(APP_TITLE, "MAC address (aa:bb:cc:dd:ee:ff):", initialvalue=current.mac if current else "", parent=self.window)
        if mac is None: return None
        count = simpledialog.askinteger(APP_TITLE, "Number of fans (1–4):", initialvalue=current.fan_count if current else 1, minvalue=1, maxvalue=4, parent=self.window)
        if count is None: return None
        led_count = simpledialog.askinteger(APP_TITLE, "Lighting LED count for the complete group:", initialvalue=current.effective_led_count if current else count * 40, minvalue=1, maxvalue=512, parent=self.window)
        if led_count is None: return None
        try: return fan_groups_from_config({"groups": [{"name": name, "mac": mac, "fan_count": count, "led_count": led_count}]})[0]
        except RuntimeError as exc: messagebox.showerror(APP_TITLE, str(exc), parent=self.window); return None

    def add_group(self) -> None:
        group = self._ask_group()
        if group: self.fan_groups.append(group); self._refresh_fan_tree()

    def edit_group(self) -> None:
        index = self._selected_group_index()
        if index is None: messagebox.showinfo(APP_TITLE, "Select a group first.", parent=self.window); return
        old_mac = self.fan_groups[index].mac.casefold()
        group = self._ask_group(self.fan_groups[index])
        if group:
            self.fan_groups[index] = group
            new_mac = group.mac.casefold()
            if new_mac != old_mac and old_mac in self.group_profiles:
                self.group_profiles[new_mac] = self.group_profiles.pop(old_mac)
            self._refresh_fan_tree()

    def remove_group(self) -> None:
        index = self._selected_group_index()
        if index is not None:
            self.group_profiles.pop(self.fan_groups[index].mac.casefold(), None)
            del self.fan_groups[index]
            self._refresh_fan_tree()

    def _parallel_default_profile(self) -> GroupLightingProfile:
        """Convert the current main profile to the group catalog safely."""
        current = bridge_effect_mappings(self.bridge_data)
        parallel_catalog = effect_catalog_for("parallel")
        raw: dict[str, dict[str, object]] = {}
        for source_mode in SOURCE_MODES:
            mapping = current[source_mode]
            fallback = DEFAULT_EFFECT_MAPPINGS[source_mode]
            selected = mapping if mapping.effect in parallel_catalog else fallback
            raw[source_mode] = {
                "effect": selected.effect,
                "colors": list(selected.colors),
            }
        try:
            entire = normalize_effect_mappings(
                raw,
                application_mode="parallel",
                group_scope="entire",
            )
        except Exception:
            entire = normalize_effect_mappings(
                None,
                application_mode="parallel",
                group_scope="entire",
            )
        return GroupLightingProfile(
            zone_mode="entire",
            entire=entire,
            inner=normalize_effect_mappings(
                None,
                application_mode="parallel",
                group_scope="inner",
            ),
            outer=normalize_effect_mappings(
                None,
                application_mode="parallel",
                group_scope="outer",
            ),
        )

    def edit_group_profile(self) -> None:
        index = self._selected_group_index()
        if index is None:
            messagebox.showinfo(APP_TITLE, "Select an L-Wireless group first.", parent=self.window)
            return
        group = self.fan_groups[index]
        profile = self.group_profiles.get(group.mac.casefold()) or self._parallel_default_profile()
        edited = GroupProfileEditor(self.window, group, profile).show()
        if edited is not None:
            self.group_profiles[group.mac.casefold()] = edited
            self._refresh_fan_tree()
            self.activity_var.set(f"CUSTOM PROFILE READY FOR {group.name or group.mac} — SAVE TO APPLY")

    def reset_group_profile(self) -> None:
        index = self._selected_group_index()
        if index is None:
            messagebox.showinfo(APP_TITLE, "Select an L-Wireless group first.", parent=self.window)
            return
        group = self.fan_groups[index]
        if self.group_profiles.pop(group.mac.casefold(), None) is not None:
            self._refresh_fan_tree()
            self.activity_var.set(f"{group.name or group.mac} WILL INHERIT THE DEFAULT PROFILE — SAVE TO APPLY")

    def save_groups(self, *, restart: bool = False) -> None:
        if not self.fan_groups: messagebox.showerror(APP_TITLE, "At least one fan group is required.", parent=self.window); return
        try:
            self.bridge_data = read_json(self.bridge_config_path)
            self.bridge_data["groups"] = fan_groups_to_json(self.fan_groups)
            valid_macs = {group.mac.casefold() for group in self.fan_groups}
            self.group_profiles = {
                mac: profile for mac, profile in self.group_profiles.items()
                if mac in valid_macs
            }
            self.bridge_data["group_lighting_profiles"] = group_lighting_profiles_to_json(self.group_profiles)
            self.bridge_data.pop("group_effect_mappings", None)
            fan_groups_from_config(self.bridge_data)
            group_lighting_profiles_from_config(self.bridge_data)
            write_json(self.bridge_config_path, self.bridge_data)
        except Exception as exc: messagebox.showerror(APP_TITLE, str(exc), parent=self.window); return
        self.activity_var.set("L-WIRELESS GROUPS + RGB PROFILES SAVED")
        if restart:
            def operation() -> str:
                self._powershell("Stop-Bridge.ps1")
                env = os.environ.copy(); env["PYTHONPATH"] = str(self.package_root / "src")
                subprocess.Popen(self._python_command(windowless=True) + self._bridge_args(), cwd=self.package_root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                time.sleep(2)
                if not self._bridge_running():
                    raise RuntimeError("Groups and profiles were saved, but the bridge did not stay running")
                return "Groups and profiles saved; bridge restarted"
            self._background("Restarting bridge", operation)

    def refresh_logs(self) -> None:
        local, sections = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SBMD-GCC-LConnect-Bridge", []
        for name in ("startup.log", "bridge.log"):
            path = local / name
            if not path.exists(): sections.append(f"===== {name} =====\nNo log file yet.\n"); continue
            try: lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError as exc: sections.append(f"===== {name} =====\n{exc}\n"); continue
            sections.append(f"===== {name} (last 180 lines) =====\n" + "\n".join(lines[-180:]))
        if not hasattr(self, "log_text"): return
        self.log_text.configure(state="normal"); self.log_text.delete("1.0", "end"); self.log_text.insert("1.0", "\n\n".join(sections)); self.log_text.configure(state="disabled"); self.log_text.see("end")

    def open_log_folder(self) -> None:
        path = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SBMD-GCC-LConnect-Bridge"; path.mkdir(parents=True, exist_ok=True)
        if os.name == "nt": os.startfile(path)  # type: ignore[attr-defined]
        else: messagebox.showinfo(APP_TITLE, str(path), parent=self.window)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=APP_TITLE); parser.add_argument("--root", type=Path, default=Path.cwd()); args = parser.parse_args(argv)
    window = tk.Tk()
    try: ControlCenter(window, args.root)
    except Exception as exc: messagebox.showerror(APP_TITLE, str(exc), parent=window); window.destroy(); return 1
    window.mainloop(); return 0


if __name__ == "__main__":
    raise SystemExit(main())
