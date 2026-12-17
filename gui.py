# -*- coding: utf-8 -*-
"""
D2PT Grid - графический конфигуратор.
Редактирует config.json и запускает обновление сеток прямо в этом процессе (журнал виден в реальном времени).
Запуск: D2PT_Grid.pyw или `pythonw gui.py`. С аргументами --auto / --clean работает как консольный скрипт.
"""
import copy
import json
import os
import queue
import re
import subprocess
import sys
import threading
import traceback
from datetime import datetime

if "--auto" in sys.argv or "--clean" in sys.argv:
    from d2pt.runner import main as _cli_main
    _cli_main()
    sys.exit(0)

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from d2pt import autoupdate, fsutil, log as d2log, paths, runner, steam
from d2pt import settings as d2settings
from d2pt.settings import DEFAULTS, LAYOUT_KEYS

if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

sv_ttk = None
try:
    import sv_ttk
except Exception:
    if not getattr(sys, "frozen", False):
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "sv-ttk", "--quiet"])
            import sv_ttk
        except Exception:
            sv_ttk = None

ALL_SOURCES = ["matches_wr", "d2ptrating"]
ALL_ROLE_CONFIGS = ["All Roles", "Carry", "Mid", "Offlane", "Support", "Hard Support"]
ALL_ACCOUNTS = "Все аккаунты"

MMR_BRACKETS = ["any", "auto", "herald", "guardian", "crusader", "archon",
                "legend", "ancient", "divine", "immortal"]
MMR_BRACKET_LABELS = {
    "any": "Не использовать",
    "auto": "Автоматически (по Steam ID)",
    "herald": "Herald", "guardian": "Guardian", "crusader": "Crusader",
    "archon": "Archon", "legend": "Legend", "ancient": "Ancient",
    "divine": "Divine", "immortal": "Immortal",
}
MMR_BRACKET_LABELS_REV = {v: k for k, v in MMR_BRACKET_LABELS.items()}

LAYOUT_SCOPES = {"Все сетки": "all", "WR": "matches_wr", "RT": "d2ptrating", "CMB": "combined"}

LAYOUT_FIELDS = [
    ("all_heroes_width", "Ширина блока «All Heroes»"),
    ("all_heroes_height", "Высота блока «All Heroes»"),
    ("all_heroes_x", "Позиция X блока «All Heroes»"),
    ("role_width", "Ширина колонок ролей"),
    ("synergy_col_width", "Ширина колонок синергии"),
    ("synergy_gap", "Отступ между колонками синергии"),
    ("synergy_start_x", "Позиция X синергии"),
    ("max_screen_width", "Максимальная ширина экрана"),
    ("mmr_width", "Ширина блока сетки по ММР (общая)"),
    ("mmr_height", "Высота блока сетки по ММР (общая)"),
]

PALETTE = {
    "light": {"bg": "#ffffff", "fg": "#1a1a1a", "muted": "#6b6b6b",
              "log_bg": "#f5f5f5", "log_fg": "#1a1a1a", "insert": "#1a1a1a", "canvas": "#e9e9e9"},
    "dark": {"bg": "#2b2b2b", "fg": "#e8e8e8", "muted": "#9a9a9a",
             "log_bg": "#1e1e1e", "log_fg": "#d0d0d0", "insert": "#d0d0d0", "canvas": "#1e1e1e"},
}

PREVIEW_COLORS = {
    "Best with": "#2f9e5b", "Worst with": "#c0453f",
    "Best against": "#1f8a8a", "Worst against": "#b8742a",
    "All Heroes": "#6b7280",
}


def detect_windows_theme():
    if sys.platform != "win32":
        return "light"
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return "light" if value else "dark"
    except Exception:
        return "light"


def load_config():
    cfg = copy.deepcopy(DEFAULTS)
    path = paths.config_path()
    if os.path.exists(path):
        try:
            cfg.update(fsutil.read_json(path))
        except Exception as e:
            messagebox.showwarning("D2PT Grid", f"Не удалось прочитать config.json:\n{e}\n"
                                   "Будут использованы значения по умолчанию.")
    return cfg


def open_folder(path):
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        messagebox.showerror("D2PT Grid", f"Не удалось открыть папку:\n{e}")


class ToolTip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tip = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _show(self, _event=None):
        if self.tip or not self.text:
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=self.text, justify="left", padx=7, pady=4,
                 relief="solid", borderwidth=1, font=("Segoe UI", 9)).pack()

    def _hide(self, _event=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


class D2PTGui(tk.Tk):
    def __init__(self):
        super().__init__()
        self.base_title = "D2PT Grid — настройки"
        self.title(self.base_title)
        self._last_run_success = None
        self.geometry("740x700")
        self._load_window_state()
        self._set_app_icon()
        self._dirty = False
        self._running = False
        self._loading = True
        self._loading_scope = False

        if sys.platform == "win32":
            try:
                dpi = ctypes.windll.user32.GetDpiForSystem()
                self.tk.call("tk", "scaling", dpi / 72.0)
            except Exception:
                pass
        self.minsize(720, 620)

        self.cfg = load_config()
        d2settings.SETTINGS.clear()
        d2settings.SETTINGS.update(self.cfg)
        self.log_queue = queue.Queue()
        d2log.set_sink(self.log_queue.put)
        self.theme = detect_windows_theme()
        self.preview_sets = {}
        self._account_labels = {}

        self._themed_widgets = []
        self._action_buttons = []
        self._build_widgets()
        self._load_vars(self.cfg)
        self._attach_traces()
        self._loading = False
        self._apply_theme(self.theme)
        self._update_title()
        self._update_last_run_label()
        self.refresh_accounts()
        self.refresh_backups()
        self._show_last_report()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind_all("<Control-s>", self._shortcut_save)
        self.bind_all("<F5>", self._shortcut_run)
        self._poll_log_queue()

    # ---------- окно ----------
    def _set_app_icon(self):
        try:
            if os.path.exists(paths.icon_path()):
                self._icon_image = tk.PhotoImage(file=paths.icon_path())
                self.iconphoto(True, self._icon_image)
        except Exception:
            pass

    def _load_window_state(self):
        try:
            if os.path.exists(paths.state_path()):
                state = fsutil.read_json(paths.state_path())
                if state.get("geometry"):
                    self.geometry(state["geometry"])
                self._last_run_success = state.get("last_success")
        except Exception:
            pass

    def _save_window_state(self):
        try:
            with open(paths.state_path(), "w", encoding="utf-8") as f:
                json.dump({"geometry": self.geometry(), "last_success": self._last_run_success},
                          f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _update_title(self):
        self.title(("* " if self._dirty else "") + self.base_title)

    def _mark_dirty(self, *_args):
        if not self._running and not self._loading:
            self._dirty = True
            self._update_title()

    def _update_last_run_label(self):
        if self._last_run_success:
            try:
                text = datetime.fromisoformat(self._last_run_success).strftime("Обновлено: %d.%m.%Y %H:%M")
            except Exception:
                text = "Обновлено: " + str(self._last_run_success)
        else:
            text = "Обновлено: ещё не запускалось"
        self.last_run_label.config(text=text)

    def _shortcut_save(self, _event=None):
        if not self._running:
            self.save_config()
        return "break"

    def _shortcut_run(self, _event=None):
        if not self._running:
            self.save_and_run()
        return "break"

    def _on_close(self):
        if self._running:
            if not messagebox.askyesno("D2PT Grid", "Операция ещё выполняется. Закрыть окно?"):
                return
        self._save_window_state()
        self.destroy()

    def _tooltip(self, widget, text):
        ToolTip(widget, text)

    # ---------- тема ----------
    def _apply_theme(self, theme):
        self.theme = theme
        if sv_ttk is not None:
            sv_ttk.set_theme(theme)
        colors = PALETTE[theme]
        for widget, kind in self._themed_widgets:
            try:
                if kind == "spinbox":
                    widget.config(bg=colors["bg"], fg=colors["fg"], buttonbackground=colors["bg"],
                                  insertbackground=colors["insert"], highlightthickness=0, relief="flat")
                elif kind == "log":
                    widget.config(bg=colors["log_bg"], fg=colors["log_fg"], insertbackground=colors["insert"])
                elif kind == "muted_label":
                    widget.config(foreground=colors["muted"])
                elif kind == "canvas":
                    widget.config(bg=colors["canvas"])
            except tk.TclError:
                pass
        self.theme_btn.config(text="Светлая тема" if theme == "dark" else "Тёмная тема")
        self._draw_preview()

    def _toggle_theme(self):
        self._apply_theme("light" if self.theme == "dark" else "dark")

    def _make_spinbox(self, parent, **kwargs):
        sb = tk.Spinbox(parent, relief="flat", highlightthickness=1, **kwargs)
        self._themed_widgets.append((sb, "spinbox"))
        return sb

    def _make_muted_label(self, parent, **kwargs):
        lbl = ttk.Label(parent, **kwargs)
        self._themed_widgets.append((lbl, "muted_label"))
        return lbl

    def _button(self, parent, text, command, **kwargs):
        btn = ttk.Button(parent, text=text, command=command, **kwargs)
        self._action_buttons.append(btn)
        return btn

    # ---------- построение ----------
    def _build_widgets(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=(10, 0))
        ttk.Label(top, text="D2PT Grid", font=("Segoe UI", 13, "bold")).pack(side="left")
        self.last_run_label = self._make_muted_label(top, text="")
        self.last_run_label.pack(side="left", padx=(14, 0))
        self.theme_btn = ttk.Button(top, text="Тёмная тема", command=self._toggle_theme, width=14)
        self.theme_btn.pack(side="right")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        self.notebook = nb
        self.tab_main, self.tab_sources, self.tab_heroes = ttk.Frame(nb), ttk.Frame(nb), ttk.Frame(nb)
        self.tab_layout, self.tab_backups = ttk.Frame(nb), ttk.Frame(nb)
        self.tab_preview, self.tab_log = ttk.Frame(nb), ttk.Frame(nb)
        for tab, title in ((self.tab_main, "Основное"), (self.tab_sources, "Источники"),
                           (self.tab_heroes, "Мои герои"), (self.tab_layout, "Разметка"),
                           (self.tab_backups, "Бэкапы"), (self.tab_preview, "Просмотр"),
                           (self.tab_log, "Лог")):
            nb.add(tab, text=title)

        self._build_main_tab()
        self._build_sources_tab()
        self._build_heroes_tab()
        self._build_layout_tab()
        self._build_backups_tab()
        self._build_preview_tab()
        self._build_log_tab()

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=10, pady=(0, 10))
        self.reset_btn = self._button(bottom, "Сбросить", self.reset_defaults)
        self.reset_btn.pack(side="left")
        self.cache_btn = self._button(bottom, "Очистить кэш", self.clear_cache)
        self.cache_btn.pack(side="left", padx=(6, 0))
        self.clean_steam_btn = self._button(bottom, "Удалить из Steam", self.clean_steam_grids)
        self.clean_steam_btn.pack(side="left", padx=(6, 0))
        self._tooltip(self.clean_steam_btn, "Удаляет все сетки D2PT из папок Steam, не затрагивая ваши собственные.")
        self.save_btn = self._button(bottom, "Сохранить", self.save_config)
        self.save_btn.pack(side="right", padx=(6, 0))
        self.run_btn = self._button(bottom, "Сохранить и запустить", self.save_and_run, width=24)
        self.run_btn.pack(side="right")

    def _build_main_tab(self):
        f = self.tab_main
        pad = {"padx": 8, "pady": 5}

        ttk.Label(f, text="Аккаунт Steam").grid(row=0, column=0, sticky="w", **pad)
        acc = ttk.Frame(f)
        acc.grid(row=0, column=1, sticky="w", **pad)
        self.var_account = tk.StringVar()
        self.account_combo = ttk.Combobox(acc, textvariable=self.var_account, width=30)
        self.account_combo.pack(side="left")
        self.refresh_acc_btn = ttk.Button(acc, text="Найти", width=7, command=self.refresh_accounts)
        self.refresh_acc_btn.pack(side="left", padx=(6, 0))
        self._tooltip(self.account_combo, "Выберите аккаунт из списка или введите Steam ID.\n"
                                          "«Все аккаунты» ставит сетки каждому аккаунту на этом ПК.")

        ttk.Label(f, text="Папка Steam").grid(row=1, column=0, sticky="w", **pad)
        root_row = ttk.Frame(f)
        root_row.grid(row=1, column=1, sticky="w", **pad)
        self.var_steam_root = tk.StringVar()
        ttk.Entry(root_row, textvariable=self.var_steam_root, width=30).pack(side="left")
        ttk.Button(root_row, text="Обзор", width=7, command=self.browse_steam_root).pack(side="left", padx=(6, 0))
        self.root_hint = self._make_muted_label(f, text="", wraplength=520, justify="left")
        self.root_hint.grid(row=2, column=1, sticky="w", padx=8)

        ttk.Label(f, text="Устанавливаемые сетки").grid(row=3, column=0, sticky="nw", **pad)
        role_frame = ttk.Frame(f)
        role_frame.grid(row=3, column=1, sticky="w", **pad)
        self.role_vars = {}
        for i, name in enumerate(ALL_ROLE_CONFIGS):
            var = tk.BooleanVar()
            self.role_vars[name] = var
            ttk.Checkbutton(role_frame, text=name, variable=var).grid(row=i // 3, column=i % 3, sticky="w", padx=2, pady=2)

        ttk.Label(f, text="Героев на роль").grid(row=4, column=0, sticky="w", **pad)
        mpr = ttk.Frame(f)
        mpr.grid(row=4, column=1, sticky="w", **pad)
        self.var_max_per = tk.IntVar(value=7)
        self.lbl_mpr = ttk.Label(mpr, text="7", width=3)
        self.mpr_scale = ttk.Scale(mpr, from_=3, to=12, orient="horizontal", length=180, command=self._on_mpr_change)
        self.mpr_scale.grid(row=0, column=0)
        self.lbl_mpr.grid(row=0, column=1, padx=6)
        self._tooltip(self.mpr_scale, "В сетках WR и RT сайт даёт не больше 7 героев. "
                                      "Значения выше 7 влияют только на объединённую сетку.")

        ttk.Label(f, text="Бэкапов на аккаунт").grid(row=5, column=0, sticky="w", **pad)
        self.var_backup = tk.IntVar(value=10)
        self._make_spinbox(f, from_=1, to=50, textvariable=self.var_backup, width=6).grid(row=5, column=1, sticky="w", **pad)

        ttk.Label(f, text="Кэш живёт, часов").grid(row=6, column=0, sticky="w", **pad)
        self.var_cache_ttl = tk.IntVar(value=1)
        self._make_spinbox(f, from_=0, to=24, textvariable=self.var_cache_ttl, width=6).grid(row=6, column=1, sticky="w", **pad)

        self.var_dry_run = tk.BooleanVar()
        ttk.Checkbutton(f, text="Пробный запуск (dry run) — ничего не меняет в Steam",
                        variable=self.var_dry_run).grid(row=7, column=0, columnspan=2, sticky="w", **pad)
        self.var_show_patch = tk.BooleanVar()
        ttk.Checkbutton(f, text="Добавлять версию патча в название сетки (D2PT CMB 7.42a)",
                        variable=self.var_show_patch).grid(row=8, column=0, columnspan=2, sticky="w", **pad)

        auto = ttk.LabelFrame(f, text="Автообновление (Windows)")
        auto.grid(row=9, column=0, columnspan=2, sticky="ew", padx=8, pady=(10, 4))
        self.var_auto_mode = tk.StringVar(value="off")
        self.var_auto_time = tk.StringVar(value="12:00")
        row = ttk.Frame(auto)
        row.pack(fill="x", padx=6, pady=4)
        ttk.Radiobutton(row, text="Выключено", variable=self.var_auto_mode, value="off").pack(side="left")
        ttk.Radiobutton(row, text="Каждый день в", variable=self.var_auto_mode, value="daily").pack(side="left", padx=(10, 2))
        ttk.Entry(row, textvariable=self.var_auto_time, width=6).pack(side="left")
        ttk.Radiobutton(row, text="При входе в Windows", variable=self.var_auto_mode, value="logon").pack(side="left", padx=(10, 0))
        row2 = ttk.Frame(auto)
        row2.pack(fill="x", padx=6, pady=(0, 6))
        self.auto_btn = self._button(row2, "Применить автообновление", self.apply_autoupdate)
        self.auto_btn.pack(side="left")
        self.auto_note = self._make_muted_label(
            row2, text="" if autoupdate.is_supported() else "Доступно только в Windows")
        self.auto_note.pack(side="left", padx=8)
        if not autoupdate.is_supported():
            self.auto_btn.config(state="disabled")
            self._action_buttons.remove(self.auto_btn)

    def _on_mpr_change(self, value):
        v = round(float(value))
        self.var_max_per.set(v)
        self.lbl_mpr.config(text=str(v))

    def _build_sources_tab(self):
        f = self.tab_sources
        pad = {"padx": 8, "pady": 6}
        ttk.Label(f, text="Источники данных для сетки").grid(row=0, column=0, sticky="w", **pad)
        src_frame = ttk.Frame(f)
        src_frame.grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        self.source_vars = {}
        for i, src in enumerate(ALL_SOURCES):
            var = tk.BooleanVar()
            self.source_vars[src] = var
            ttk.Checkbutton(src_frame, text=src, variable=var).grid(row=i, column=0, sticky="w", pady=2)

        var_box = ttk.LabelFrame(f, text="Какие сетки ставить в Steam")
        var_box.grid(row=2, column=0, columnspan=2, sticky="w", **pad)
        self.variant_vars = {}
        for i, (key, title) in enumerate([("matches_wr", "WR (по винрейту)"), ("d2ptrating", "RT (по рейтингу)"),
                                          ("combined", "CMB (объединённая)")]):
            var = tk.BooleanVar()
            self.variant_vars[key] = var
            ttk.Checkbutton(var_box, text=title, variable=var).grid(row=0, column=i, sticky="w", padx=6, pady=4)

        ttk.Label(f, text="Патч").grid(row=3, column=0, sticky="w", **pad)
        self.var_patch = tk.StringVar()
        patch_row = ttk.Frame(f)
        patch_row.grid(row=3, column=1, sticky="w", **pad)
        ttk.Entry(patch_row, textvariable=self.var_patch, width=16).pack(side="left")
        self._make_muted_label(patch_row, text="latest или номер, например 7.42a").pack(side="left", padx=8)

        ttk.Separator(f, orient="horizontal").grid(row=4, column=0, columnspan=2, sticky="ew", pady=10)
        self.var_label_wr, self.var_label_rt, self.var_label_cmb = tk.StringVar(), tk.StringVar(), tk.StringVar()
        for row, (text, var) in enumerate([("Подпись источника matches_wr", self.var_label_wr),
                                           ("Подпись источника d2ptrating", self.var_label_rt),
                                           ("Подпись объединённой сетки", self.var_label_cmb)], start=5):
            ttk.Label(f, text=text).grid(row=row, column=0, sticky="w", **pad)
            ttk.Entry(f, textvariable=var, width=10).grid(row=row, column=1, sticky="w", **pad)

        ttk.Separator(f, orient="horizontal").grid(row=8, column=0, columnspan=2, sticky="ew", pady=10)
        ttk.Label(f, text="Сетка по ММР").grid(row=9, column=0, sticky="w", **pad)
        self.var_mmr_bracket = tk.StringVar()
        ttk.Combobox(f, textvariable=self.var_mmr_bracket, state="readonly", width=26,
                     values=[MMR_BRACKET_LABELS[b] for b in MMR_BRACKETS]).grid(row=9, column=1, sticky="w", **pad)
        ttk.Label(f, text="Мин. пиков героя для учёта").grid(row=10, column=0, sticky="w", **pad)
        self.var_mmr_min_picks = tk.IntVar(value=30)
        self._make_spinbox(f, from_=0, to=5000, textvariable=self.var_mmr_min_picks, width=8).grid(row=10, column=1, sticky="w", **pad)

    def _build_heroes_tab(self):
        f = self.tab_heroes
        pad = {"padx": 8, "pady": 4}
        sig = ttk.LabelFrame(f, text="Сигнатурки: герои, похожие на ваших")
        sig.pack(fill="x", padx=8, pady=(8, 4))
        self._make_muted_label(sig, text="Имена героев вводите на английском (Pudge, Storm Spirit).",
                               justify="left").grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(sig, text="Режим").grid(row=1, column=0, sticky="nw", **pad)
        self.var_sig_mode = tk.StringVar(value="off")
        mode_frame = ttk.Frame(sig)
        mode_frame.grid(row=1, column=1, sticky="w", **pad)
        for text, value in (("Выключено", "off"), ("Автоматически (по последним матчам)", "auto"), ("Вручную", "manual")):
            ttk.Radiobutton(mode_frame, text=text, variable=self.var_sig_mode, value=value,
                            command=self._update_sig_mode_state).pack(anchor="w")
        ttk.Label(sig, text="Герои (через запятую)").grid(row=2, column=0, sticky="nw", **pad)
        self.var_sig_heroes = tk.StringVar()
        self.sig_heroes_entry = ttk.Entry(sig, textvariable=self.var_sig_heroes, width=34)
        self.sig_heroes_entry.grid(row=2, column=1, sticky="w", **pad)
        self.var_sig_auto_matches, self.var_sig_auto_count = tk.IntVar(value=20), tk.IntVar(value=5)
        self.var_sig_similar_count, self.var_sig_label = tk.IntVar(value=8), tk.StringVar()
        for row, (text, var, lo, hi) in enumerate([("Матчей для авто-подбора", self.var_sig_auto_matches, 5, 100),
                                                   ("Героев из авто-подбора", self.var_sig_auto_count, 1, 15),
                                                   ("Похожих героев на сигнатурку", self.var_sig_similar_count, 3, 20)], start=3):
            ttk.Label(sig, text=text).grid(row=row, column=0, sticky="w", **pad)
            self._make_spinbox(sig, from_=lo, to=hi, textvariable=var, width=6).grid(row=row, column=1, sticky="w", **pad)
        ttk.Label(sig, text="Подпись сетки").grid(row=6, column=0, sticky="w", **pad)
        ttk.Entry(sig, textvariable=self.var_sig_label, width=10).grid(row=6, column=1, sticky="w", **pad)

        fav = ttk.LabelFrame(f, text="Любимые герои (по вашей статистике в OpenDota)")
        fav.pack(fill="x", padx=8, pady=(8, 4))
        self.var_fav_enabled = tk.BooleanVar()
        ttk.Checkbutton(fav, text="Добавить сетку с моими самыми частыми героями",
                        variable=self.var_fav_enabled).grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        self._make_muted_label(fav, text="Нужен указанный Steam ID и открытая история матчей в Dota.",
                               justify="left").grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        self.var_fav_count, self.var_fav_min_games = tk.IntVar(value=20), tk.IntVar(value=3)
        self.var_fav_days, self.var_fav_label = tk.IntVar(value=0), tk.StringVar()
        for row, (text, var, lo, hi) in enumerate([("Сколько героев показывать", self.var_fav_count, 1, 60),
                                                   ("Минимум игр на герое", self.var_fav_min_games, 1, 500),
                                                   ("За последние дней (0 = за всё время)", self.var_fav_days, 0, 3650)], start=2):
            ttk.Label(fav, text=text).grid(row=row, column=0, sticky="w", **pad)
            self._make_spinbox(fav, from_=lo, to=hi, textvariable=var, width=7).grid(row=row, column=1, sticky="w", **pad)
        ttk.Label(fav, text="Подпись сетки").grid(row=5, column=0, sticky="w", **pad)
        ttk.Entry(fav, textvariable=self.var_fav_label, width=10).grid(row=5, column=1, sticky="w", **pad)

    def _update_sig_mode_state(self):
        self.sig_heroes_entry.config(state="normal" if self.var_sig_mode.get() == "manual" else "disabled")

    def _build_layout_tab(self):
        f = self.tab_layout
        pad = {"padx": 8, "pady": 4}
        ttk.Label(f, text="Размеры для").grid(row=0, column=0, sticky="w", **pad)
        scope_row = ttk.Frame(f)
        scope_row.grid(row=0, column=1, sticky="w", **pad)
        self.var_scope = tk.StringVar(value="Все сетки")
        scope_combo = ttk.Combobox(scope_row, textvariable=self.var_scope, state="readonly", width=12,
                                   values=list(LAYOUT_SCOPES))
        scope_combo.pack(side="left")
        scope_combo.bind("<<ComboboxSelected>>", lambda _e: self._load_scope())
        ttk.Button(scope_row, text="Сбросить для этой сетки", command=self._reset_scope).pack(side="left", padx=8)
        self._make_muted_label(f, text="Для WR, RT и CMB можно задать свои размеры. Не заданное берётся из «Все сетки».",
                               justify="left").grid(row=1, column=0, columnspan=2, sticky="w", padx=8)
        self.layout_vars = {}
        for i, (key, label) in enumerate(LAYOUT_FIELDS, start=2):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky="w", **pad)
            var = tk.IntVar(value=int(DEFAULTS.get(key, 0)))
            self.layout_vars[key] = var
            self._make_spinbox(f, from_=0, to=3000, textvariable=var, width=8).grid(row=i, column=1, sticky="w", **pad)

    def _build_backups_tab(self):
        f = self.tab_backups
        bar = ttk.Frame(f)
        bar.pack(fill="x", padx=6, pady=6)
        self._button(bar, "Обновить список", self.refresh_backups).pack(side="left")
        self.restore_btn = self._button(bar, "Восстановить выбранный", self.restore_selected)
        self.restore_btn.pack(side="left", padx=6)
        ttk.Button(bar, text="Открыть папку", command=lambda: open_folder(
            paths.backup_dir() if os.path.isdir(paths.backup_dir()) else paths.APP_DIR)).pack(side="left")
        cols = ("date", "account", "d2pt", "total")
        self.backup_tree = ttk.Treeview(f, columns=cols, show="headings", selectmode="browse", height=12)
        for col, title, width in (("date", "Дата файла", 170), ("account", "Аккаунт", 110),
                                  ("d2pt", "Сеток D2PT", 90), ("total", "Всего сеток", 90)):
            self.backup_tree.heading(col, text=title)
            self.backup_tree.column(col, width=width, anchor="w")
        self.backup_tree.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self._make_muted_label(f, text="Бэкап создаётся перед каждой записью в Steam. Перед восстановлением "
                                       "текущее состояние тоже сохраняется.", justify="left").pack(anchor="w", padx=8, pady=(0, 6))

    def _build_preview_tab(self):
        f = self.tab_preview
        bar = ttk.Frame(f)
        bar.pack(fill="x", padx=6, pady=6)
        self.preview_btn = self._button(bar, "Собрать предпросмотр", self.build_preview)
        self.preview_btn.pack(side="left")
        self.var_prev_set, self.var_prev_cfg = tk.StringVar(), tk.StringVar()
        self.prev_set_combo = ttk.Combobox(bar, textvariable=self.var_prev_set, state="readonly", width=16)
        self.prev_set_combo.pack(side="left", padx=(10, 4))
        self.prev_cfg_combo = ttk.Combobox(bar, textvariable=self.var_prev_cfg, state="readonly", width=16)
        self.prev_cfg_combo.pack(side="left")
        self.prev_set_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_preview_set())
        self.prev_cfg_combo.bind("<<ComboboxSelected>>", lambda _e: self._draw_preview())
        self.canvas = tk.Canvas(f, highlightthickness=0, height=380)
        self.canvas.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        self.canvas.bind("<Configure>", lambda _e: self._draw_preview())
        self._themed_widgets.append((self.canvas, "canvas"))
        self.preview_note = self._make_muted_label(
            f, text="Схема блоков по настройкам из окна (сохранять не нужно). Красным отмечены блоки, "
                    "выходящие за «Максимальную ширину экрана». Это приблизительная схема, не снимок игры.",
            justify="left", wraplength=640)
        self.preview_note.pack(anchor="w", padx=8, pady=(0, 6))

    def _build_log_tab(self):
        f = self.tab_log
        bar = ttk.Frame(f)
        bar.pack(fill="x", padx=6, pady=(6, 0))
        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=170)
        self.progress.pack(side="left")
        self.progress_label = ttk.Label(bar, text="Готово")
        self.progress_label.pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Сохранить лог в файл", command=self.save_log_to_file).pack(side="right")
        self.log_text = tk.Text(f, wrap="word", state="disabled", relief="flat", highlightthickness=1)
        self.log_text.pack(fill="both", expand=True, padx=6, pady=6)
        self.log_text.tag_configure("warning", background="#fff2a8", foreground="#6b5300")
        self.log_text.tag_configure("error", background="#ffd6d6", foreground="#8b0000")
        self.log_text.tag_configure("success", foreground="#087f23")
        self._themed_widgets.append((self.log_text, "log"))

    # ---------- значения ----------
    def _attach_traces(self):
        simple = [self.var_max_per, self.var_backup, self.var_cache_ttl, self.var_dry_run, self.var_show_patch,
                  self.var_patch, self.var_label_wr, self.var_label_rt, self.var_label_cmb,
                  self.var_mmr_bracket, self.var_mmr_min_picks, self.var_sig_mode, self.var_sig_heroes,
                  self.var_sig_auto_matches, self.var_sig_auto_count, self.var_sig_similar_count,
                  self.var_sig_label, self.var_account, self.var_steam_root, self.var_fav_enabled,
                  self.var_fav_count, self.var_fav_min_games, self.var_fav_days, self.var_fav_label,
                  self.var_auto_mode, self.var_auto_time]
        for var in simple + list(self.role_vars.values()) + list(self.source_vars.values()) + list(self.variant_vars.values()):
            var.trace_add("write", self._mark_dirty)
        for key, var in self.layout_vars.items():
            var.trace_add("write", lambda *_a, k=key: self._layout_changed(k))

    def _load_vars(self, cfg):
        """Выставляет все поля окна из словаря настроек (при запуске и при сбросе)."""
        was_loading, self._loading = self._loading, True
        d = lambda key: cfg.get(key, DEFAULTS[key])  # noqa: E731
        self._account_text_for(str(d("steam_id")))
        self.var_steam_root.set(str(d("steam_root") or ""))
        for name, var in self.role_vars.items():
            var.set(name in d("install_configs"))
        self.mpr_scale.set(int(d("max_per_role") or 7))
        self._on_mpr_change(int(d("max_per_role") or 7))
        self.var_backup.set(int(d("backup_limit")))
        self.var_cache_ttl.set(int(d("cache_ttl_hours")))
        self.var_dry_run.set(bool(d("dry_run")))
        self.var_show_patch.set(bool(d("show_patch_in_name")))
        for src, var in self.source_vars.items():
            var.set(src in d("grid_sources"))
        for key, var in self.variant_vars.items():
            var.set(key in d("install_variants"))
        self.var_patch.set(str(d("patch")))
        labels = d("short_labels")
        self.var_label_wr.set(labels.get("matches_wr", "WR"))
        self.var_label_rt.set(labels.get("d2ptrating", "RT"))
        self.var_label_cmb.set(d("combined_label"))
        self.var_mmr_bracket.set(MMR_BRACKET_LABELS.get(d("mmr_bracket"), MMR_BRACKET_LABELS["any"]))
        self.var_mmr_min_picks.set(int(d("mmr_min_picks")))
        self.var_sig_mode.set(d("signature_mode"))
        self.var_sig_heroes.set(", ".join(d("signature_heroes")))
        self.var_sig_auto_matches.set(int(d("signature_auto_matches")))
        self.var_sig_auto_count.set(int(d("signature_auto_count")))
        self.var_sig_similar_count.set(int(d("signature_similar_count")))
        self.var_sig_label.set(d("signature_label"))
        self._update_sig_mode_state()
        self.var_fav_enabled.set(bool(d("favorites_enabled")))
        self.var_fav_count.set(int(d("favorites_count")))
        self.var_fav_min_games.set(int(d("favorites_min_games")))
        self.var_fav_days.set(int(d("favorites_days")))
        self.var_fav_label.set(d("favorites_label"))
        mode = autoupdate.current_mode() if autoupdate.is_supported() else d("auto_update_mode")
        self.var_auto_mode.set(mode if mode in autoupdate.MODES else "off")
        self.var_auto_time.set(str(d("auto_update_time")))
        self.layout_global = {k: int(d(k)) for k in LAYOUT_KEYS}
        self.layout_overrides = copy.deepcopy(d("layout_overrides") or {})
        for key in self.layout_vars:
            if key not in LAYOUT_KEYS:
                self.layout_vars[key].set(int(d(key)))
        self.var_scope.set("Все сетки")
        self._load_scope()
        self._loading = was_loading

    def _scope(self):
        return LAYOUT_SCOPES.get(self.var_scope.get(), "all")

    def _load_scope(self):
        scope = self._scope()
        self._loading_scope = True
        overrides = self.layout_overrides.get(scope, {}) if scope != "all" else {}
        for key in LAYOUT_KEYS:
            self.layout_vars[key].set(int(overrides.get(key, self.layout_global[key])))
        self._loading_scope = False

    def _reset_scope(self):
        scope = self._scope()
        if scope != "all" and self.layout_overrides.pop(scope, None) is not None:
            self._mark_dirty()
        self._load_scope()

    def _layout_changed(self, key):
        if self._loading_scope or self._loading:
            return
        self._mark_dirty()
        if key not in LAYOUT_KEYS:
            return
        try:
            value = int(self.layout_vars[key].get())
        except (tk.TclError, ValueError):
            return
        scope = self._scope()
        if scope == "all":
            self.layout_global[key] = value
        else:
            self.layout_overrides.setdefault(scope, {})[key] = value

    # ---------- аккаунты ----------
    def _sync_steam_root(self):
        d2settings.SETTINGS["steam_root"] = self.var_steam_root.get().strip()

    def _account_text_for(self, steam_id):
        text = self._account_labels.get(steam_id) or steam_id or ALL_ACCOUNTS
        self.var_account.set(text)

    def _steam_id_value(self):
        text = self.var_account.get().strip()
        if not text or text.lower().startswith("все"):
            return ""
        m = re.search(r"\((\d+)\)\s*$", text)
        return m.group(1) if m else "".join(ch for ch in text if ch.isdigit())

    def refresh_accounts(self):
        self._sync_steam_root()
        root = steam.steam_root()
        accounts = steam.get_steam_accounts(root)
        names = steam.read_persona_names(root)
        current = self._steam_id_value()
        self._account_labels = {}
        for acc in accounts:
            sid = acc["steam_id"]
            self._account_labels[sid] = f"{names[sid]} ({sid})" if sid in names else sid
        self.account_combo["values"] = [ALL_ACCOUNTS] + list(self._account_labels.values())
        was, self._loading = self._loading, True
        self._account_text_for(current)
        self._loading = was
        self.root_hint.config(text=f"Найдено: {root}" if accounts else f"Аккаунты не найдены в {root}")

    def browse_steam_root(self):
        path = filedialog.askdirectory(title="Папка Steam", initialdir=self.var_steam_root.get() or steam.steam_root())
        if path:
            self.var_steam_root.set(os.path.normpath(path))
            self.refresh_accounts()

    # ---------- сбор и сохранение ----------
    def _collect_config(self):
        cfg = dict(self.cfg)
        cfg["steam_id"] = self._steam_id_value()
        cfg["steam_root"] = self.var_steam_root.get().strip()
        cfg["install_configs"] = [n for n, v in self.role_vars.items() if v.get()]
        cfg["max_per_role"] = int(self.var_max_per.get())
        cfg["backup_limit"] = int(self.var_backup.get())
        cfg["cache_ttl_hours"] = int(self.var_cache_ttl.get())
        cfg["dry_run"] = bool(self.var_dry_run.get())
        cfg["show_patch_in_name"] = bool(self.var_show_patch.get())
        cfg["grid_sources"] = [s for s, v in self.source_vars.items() if v.get()]
        cfg["install_variants"] = [k for k, v in self.variant_vars.items() if v.get()]
        cfg["patch"] = self.var_patch.get().strip() or "latest"
        cfg["short_labels"] = {"matches_wr": self.var_label_wr.get().strip() or "WR",
                               "d2ptrating": self.var_label_rt.get().strip() or "RT"}
        cfg["combined_label"] = self.var_label_cmb.get().strip() or "CMB"
        cfg["mmr_bracket"] = MMR_BRACKET_LABELS_REV.get(self.var_mmr_bracket.get(), "any")
        cfg["mmr_min_picks"] = int(self.var_mmr_min_picks.get())
        cfg["signature_mode"] = self.var_sig_mode.get()
        cfg["signature_heroes"] = [h.strip() for h in self.var_sig_heroes.get().split(",") if h.strip()]
        cfg["signature_auto_matches"] = int(self.var_sig_auto_matches.get())
        cfg["signature_auto_count"] = int(self.var_sig_auto_count.get())
        cfg["signature_similar_count"] = int(self.var_sig_similar_count.get())
        cfg["signature_label"] = self.var_sig_label.get().strip() or "SIG"
        cfg["favorites_enabled"] = bool(self.var_fav_enabled.get())
        cfg["favorites_count"] = int(self.var_fav_count.get())
        cfg["favorites_min_games"] = int(self.var_fav_min_games.get())
        cfg["favorites_days"] = int(self.var_fav_days.get())
        cfg["favorites_label"] = self.var_fav_label.get().strip() or "FAV"
        cfg["auto_update_mode"] = self.var_auto_mode.get()
        cfg["auto_update_time"] = self.var_auto_time.get().strip() or "12:00"
        for key, var in self.layout_vars.items():
            cfg[key] = self.layout_global[key] if key in LAYOUT_KEYS else int(var.get())
        for key in self.layout_vars:  # проверка, что ни одно поле не пустое
            int(self.layout_vars[key].get())
        cfg["layout_overrides"] = {k: v for k, v in self.layout_overrides.items() if v}
        return cfg

    def _validated_config(self):
        try:
            cfg = self._collect_config()
        except (tk.TclError, ValueError):
            messagebox.showerror("D2PT Grid", "В одном из числовых полей пусто или не число.")
            return None
        if not cfg["grid_sources"]:
            messagebox.showerror("D2PT Grid", "Выберите хотя бы один источник данных.")
            return None
        possible = [v for v in cfg["install_variants"]
                    if (v == "combined" and len(cfg["grid_sources"]) > 1) or v in cfg["grid_sources"]]
        if not possible:
            messagebox.showerror("D2PT Grid", "Нечего ставить: отметьте сетку, для которой включён источник "
                                 "(CMB требует оба источника).")
            return None
        if not cfg["install_configs"]:
            messagebox.showerror("D2PT Grid", "Выберите хотя бы одну сетку для установки.")
            return None
        return cfg

    def save_config(self, silent=False):
        cfg = self._validated_config()
        if cfg is None:
            return None
        try:
            with open(paths.config_path(), "w", encoding="utf-8") as fp:
                json.dump(cfg, fp, indent=4, ensure_ascii=False)
        except Exception as e:
            messagebox.showerror("D2PT Grid", f"Не удалось сохранить config.json:\n{e}")
            return None
        self.cfg = cfg
        self._dirty = False
        self._update_title()
        if not silent:
            messagebox.showinfo("D2PT Grid", "Настройки сохранены.")
        return cfg

    def reset_defaults(self):
        if not messagebox.askyesno("Сброс настроек", "Вернуть все настройки к значениям по умолчанию?"):
            return
        self._load_vars(DEFAULTS)
        self._dirty = True
        self._update_title()

    def clear_cache(self):
        removed = 0
        for fname in os.listdir(paths.APP_DIR):
            if fname.startswith("cache_") and fname.endswith(".json"):
                try:
                    os.remove(os.path.join(paths.APP_DIR, fname))
                    removed += 1
                except Exception:
                    pass
        messagebox.showinfo("D2PT Grid", f"Удалено файлов кэша: {removed}")

    # ---------- фоновые операции ----------
    def _set_actions_state(self, state):
        for button in self._action_buttons:
            button.config(state=state)

    def _run_task(self, title, func, after=None, show_log=True):
        if self._running:
            messagebox.showwarning("D2PT Grid", "Другая операция ещё выполняется.")
            return
        self._clear_log()
        self._append_log(f"=== {title} ===\n")
        if show_log:
            self.notebook.select(self.tab_log)
        self._running = True
        self.progress.start(10)
        self.progress_label.config(text=title + "…")
        self._set_actions_state("disabled")

        def work():
            result = None
            try:
                result = func()
            except Exception as e:
                self.log_queue.put(f"ERROR: {e}\n")
                self.log_queue.put(traceback.format_exc())
            self.log_queue.put(("__DONE__", result, after))

        threading.Thread(target=work, daemon=True).start()

    def _confirm_dota_closed(self):
        if steam.is_dota_running():
            return messagebox.askyesno(
                "Dota 2 запущена",
                "Dota 2 сейчас запущена. Новые сетки появятся после перезапуска игры, а если в игре менять "
                "сетки, она может перезаписать файл.\n\nПродолжить?")
        return True

    def save_and_run(self):
        if self.save_config(silent=True) is None or not self._confirm_dota_closed():
            return
        self._run_task("Обновление сеток", runner.run_update, after=self._after_update)

    def _after_update(self, ok):
        if ok and not self.cfg.get("dry_run"):
            self._last_run_success = datetime.now().isoformat(timespec="seconds")
            self._update_last_run_label()
        self._save_window_state()
        self.refresh_backups()

    def clean_steam_grids(self):
        if not messagebox.askyesno("Удаление сеток", "Удалить все ранее созданные сетки D2PT из профилей Steam?"):
            return
        if self.save_config(silent=True) is None:
            return
        self._run_task("Очистка сеток D2PT из Steam", runner.run_clean, after=lambda _r: self.refresh_backups())

    def apply_autoupdate(self):
        cfg = self.save_config(silent=True)
        if cfg is None:
            return
        try:
            autoupdate.apply(cfg["auto_update_mode"], cfg["auto_update_time"])
        except Exception as e:
            messagebox.showerror("D2PT Grid", f"Не удалось настроить автообновление:\n{e}")
            return
        texts = {"off": "Автообновление выключено.",
                 "daily": f"Сетки будут обновляться каждый день в {autoupdate.valid_time(cfg['auto_update_time'])}, "
                          "если компьютер включён. Если Dota запущена, запуск пропускается.",
                 "logon": "Сетки будут обновляться при входе в Windows."}
        messagebox.showinfo("D2PT Grid", texts[cfg["auto_update_mode"]])

    # ---------- бэкапы ----------
    def refresh_backups(self):
        self.backup_tree.delete(*self.backup_tree.get_children())
        for b in steam.list_backups():
            self.backup_tree.insert("", "end", iid=b["path"], values=(
                b["mtime"].strftime("%d.%m.%Y %H:%M:%S"),
                self._account_labels.get(b["account"], b["account"]),
                "?" if b["d2pt"] is None else b["d2pt"],
                "?" if b["total"] is None else b["total"]))

    def restore_selected(self):
        selected = self.backup_tree.selection()
        if not selected:
            messagebox.showinfo("D2PT Grid", "Выберите бэкап в списке.")
            return
        path = selected[0]
        account = re.match(r"^(\d+)_", os.path.basename(path)).group(1)
        if not messagebox.askyesno("Восстановление",
                                   f"Вернуть сетки из бэкапа {os.path.basename(path)} для аккаунта {account}?\n"
                                   "Текущие сетки перед этим будут сохранены в новый бэкап."):
            return
        if not self._confirm_dota_closed():
            return
        self._sync_steam_root()
        self._run_task("Восстановление бэкапа", lambda: self._restore(path, account),
                       after=lambda _r: self.refresh_backups())

    def _restore(self, path, account):
        steam.restore_backup(path, account)
        return True

    # ---------- предпросмотр ----------
    def build_preview(self):
        cfg = self._validated_config()
        if cfg is None:
            return
        d2settings.SETTINGS.clear()
        d2settings.SETTINGS.update(cfg)
        self._run_task("Сборка предпросмотра", runner.build_sets, after=self._after_preview, show_log=False)

    def _after_preview(self, sets):
        if not sets:
            messagebox.showwarning("D2PT Grid", "Не удалось собрать сетки. Подробности на вкладке «Лог».")
            self.notebook.select(self.tab_log)
            return
        self.preview_sets = {s["title"]: s for s in sets}
        self.prev_set_combo["values"] = list(self.preview_sets)
        self.var_prev_set.set(sets[0]["title"])
        self._on_preview_set()

    def _on_preview_set(self):
        current = self.preview_sets.get(self.var_prev_set.get())
        names = [c["config_name"] for c in current["configs"]] if current else []
        self.prev_cfg_combo["values"] = names
        self.var_prev_cfg.set(names[0] if names else "")
        self._draw_preview()

    def _draw_preview(self):
        c = self.canvas
        c.delete("all")
        current = self.preview_sets.get(self.var_prev_set.get())
        cfg = next((x for x in (current or {}).get("configs", []) if x["config_name"] == self.var_prev_cfg.get()), None)
        if not cfg:
            c.create_text(12, 12, anchor="nw", fill=PALETTE[self.theme]["muted"],
                          text="Нажмите «Собрать предпросмотр»")
            return
        cats = cfg.get("categories", [])
        try:
            screen_w = int(self.layout_global.get("max_screen_width") or 1080)
        except (AttributeError, ValueError):
            screen_w = 1080
        width, height = max(c.winfo_width(), 300), max(c.winfo_height(), 200)
        max_x = max([screen_w] + [k.get("x_position", 0) + k.get("width", 0) for k in cats])
        max_y = max([k.get("y_position", 0) + k.get("height", 0) for k in cats] + [1])
        scale = min((width - 20) / max_x, (height - 20) / max_y)
        ox = oy = 10
        c.create_line(ox + screen_w * scale, oy - 4, ox + screen_w * scale, oy + max_y * scale + 4,
                      fill="#e0a800", dash=(4, 3))
        for k in cats:
            x, y = k.get("x_position", 0), k.get("y_position", 0)
            w, h = k.get("width", 0), k.get("height", 0)
            name = k.get("category_name", "")
            color = PREVIEW_COLORS.get(name, "#3b6fd4" if not name.startswith("Top") else "#7b4fc4")
            outside = x + w > screen_w
            x0, y0, x1, y1 = ox + x * scale, oy + y * scale, ox + (x + w) * scale, oy + (y + h) * scale
            c.create_rectangle(x0, y0, x1, y1, fill=color, outline="#ff3b30" if outside else "#ffffff",
                               width=2 if outside else 1)
            if x1 - x0 > 46 and y1 - y0 > 12:
                c.create_text((x0 + x1) / 2, (y0 + y1) / 2, fill="#ffffff", font=("Segoe UI", 8),
                              text=f"{name} · {len(k.get('hero_ids', []))}")

    # ---------- журнал ----------
    def _show_last_report(self):
        rep = d2log.load_report()
        if rep:
            self._append_log(d2log.format_report(rep) + "\n")

    def _poll_log_queue(self):
        try:
            while True:
                item = self.log_queue.get_nowait()
                if isinstance(item, tuple):
                    _tag, result, after = item
                    self._running = False
                    self.progress.stop()
                    self.progress_label.config(text="Готово")
                    self._set_actions_state("normal")
                    code = "0" if result is not False else "1"
                    self._append_log(f"\n=== Завершено, код выхода: {code} ===\n")
                    if after:
                        try:
                            after(result)
                        except Exception:
                            self._append_log(traceback.format_exc())
                else:
                    self._append_log(item)
        except queue.Empty:
            pass
        self.after(150, self._poll_log_queue)

    def _append_log(self, text):
        self.log_text.config(state="normal")
        upper = text.upper()
        if "ERROR" in upper or "EXCEPTION" in upper or "TRACEBACK" in upper:
            tag = "error"
        elif "WARNING" in upper or "WARN" in upper:
            tag = "warning"
        elif "КОД ВЫХОДА: 0" in upper:
            tag = "success"
        else:
            tag = None
        self.log_text.insert("end", text, tag)
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def save_log_to_file(self):
        path = filedialog.asksaveasfilename(
            title="Сохранить лог", defaultextension=".log",
            filetypes=[("Log files", "*.log"), ("Text files", "*.txt"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.log_text.get("1.0", "end-1c"))
            messagebox.showinfo("D2PT Grid", "Лог сохранён.")
        except Exception as e:
            messagebox.showerror("D2PT Grid", f"Не удалось сохранить лог:\n{e}")

    def _clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")


def main():
    app = D2PTGui()
    app.mainloop()


if __name__ == "__main__":
    main()
