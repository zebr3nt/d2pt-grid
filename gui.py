# -*- coding: utf-8 -*-
"""
D2PT Grid — графический конфигуратор.
Редактирует config.json рядом со script.py и умеет запускать сам скрипт,
показывая лог в реальном времени.

Запуск: python gui.py  (или двойной клик, если есть pythonw)
"""

import json
import os
import queue
import subprocess
import sys
import threading
from tkinter import ttk, messagebox
from datetime import datetime
import tkinter as tk

# === DPI-AWARENESS (Windows) ===
# Без этого Windows сама растягивает уже отрисованное окно под масштаб экрана
# (125%/150% и т.п.), из-за чего текст и элементы выглядят размытыми.
# Сообщаем системе, что приложение само умеет рисовать под нужный DPI.
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()  # запасной вариант для старых Windows
        except Exception:
            pass

# === АВТОУСТАНОВКА sv_ttk (тема в стиле Windows 11, light/dark) ===
# Требует Python 3.7+. На более старых версиях (например 3.6) просто отключаем
# кастомную тему и остаёмся на стандартном виде tkinter — работать всё равно будет.
sv_ttk = None
if sys.version_info >= (3, 7):
    try:
        import sv_ttk
    except Exception:
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "sv-ttk", "--quiet"])
            import sv_ttk
        except Exception:
            sv_ttk = None

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.json")
SCRIPT_PATH = os.path.join(SCRIPT_DIR, "script.py")
STATE_PATH = os.path.join(SCRIPT_DIR, ".gui_state.json")
ICON_PATH = os.path.join(SCRIPT_DIR, "d2pt_grid.png")

# Полный набор настроек с дефолтами — то же самое, что DEFAULTS в script.py,
# плюс grid_sources и patch, которые раньше нельзя было задать через config.json.
DEFAULT_CONFIG = {
    "steam_id": "",
    "grid_sources": ["matches_wr", "d2ptrating"],
    "patch": "latest",
    "max_per_role": 7,
    "install_configs": ["All Roles", "Carry", "Mid", "Offlane", "Support", "Hard Support"],
    "short_labels": {"matches_wr": "WR", "d2ptrating": "RT"},
    "combined_label": "CMB",
    "cache_ttl_hours": 1,
    "backup_limit": 10,
    "dry_run": False,
    "all_heroes_width": 760,
    "role_width": 500,
    "all_heroes_height": 450,
    "all_heroes_x": 520,
    "synergy_col_width": 220,
    "synergy_gap": 10,
    "synergy_start_x": 75,
    "max_screen_width": 1080,
}

ALL_SOURCES = ["matches_wr", "d2ptrating"]
ALL_ROLE_CONFIGS = ["All Roles", "Carry", "Mid", "Offlane", "Support", "Hard Support"]

# Цвета для виджетов, которые sv_ttk не умеет красить сам (обычный tk.Spinbox, tk.Text).
PALETTE = {
    "light": {"bg": "#ffffff", "fg": "#1a1a1a", "muted": "#6b6b6b",
              "log_bg": "#f5f5f5", "log_fg": "#1a1a1a", "insert": "#1a1a1a"},
    "dark": {"bg": "#2b2b2b", "fg": "#e8e8e8", "muted": "#9a9a9a",
             "log_bg": "#1e1e1e", "log_fg": "#d0d0d0", "insert": "#d0d0d0"},
}


def detect_windows_theme():
    """Возвращает 'dark' или 'light' по системной теме Windows. Вне Windows — 'light'."""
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
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            messagebox.showwarning("D2PT Grid", f"Не удалось прочитать config.json:\n{e}\nБудут использованы значения по умолчанию.")
    return cfg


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
        self._load_window_state()
        self._set_app_icon()
        self._dirty = False
        self._last_run_success = None
        self._running = False

        if sys.platform == "win32":
            try:
                import ctypes
                dpi = ctypes.windll.user32.GetDpiForSystem()
                self.tk.call("tk", "scaling", dpi / 72.0)
            except Exception:
                pass

        self.geometry("600x680")
        self.minsize(560, 600)

        self.cfg = load_config()
        self.log_queue = queue.Queue()
        self.proc = None
        self.theme = detect_windows_theme()

        self._themed_widgets = []  # (widget, kind) для ручной перекраски tk-виджетов
        self._build_widgets()
        self._apply_theme(self.theme)
        self._update_title()
        self._update_last_run_label()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind_all("<Control-s>", self._shortcut_save)
        self.bind_all("<F5>", self._shortcut_run)
        self._poll_log_queue()

    # ---------------- Окно / удобство ----------------

    def _set_app_icon(self):
        try:
            if os.path.exists(ICON_PATH):
                self._icon_image = tk.PhotoImage(file=ICON_PATH)
                self.iconphoto(True, self._icon_image)
        except Exception:
            pass

    def _load_window_state(self):
        try:
            if os.path.exists(STATE_PATH):
                with open(STATE_PATH, "r", encoding="utf-8") as f:
                    state = json.load(f)
                geometry = state.get("geometry")
                if geometry:
                    self.geometry(geometry)
                self._last_run_success = state.get("last_success")
        except Exception:
            pass

    def _save_window_state(self):
        try:
            with open(STATE_PATH, "w", encoding="utf-8") as f:
                json.dump({"geometry": self.geometry(), "last_success": self._last_run_success}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _update_title(self):
        self.title(("* " if self._dirty else "") + self.base_title)

    def _mark_dirty(self, *_args):
        if not self._running:
            self._dirty = True
            self._update_title()

    def _update_last_run_label(self):
        if not hasattr(self, "last_run_label"):
            return
        if self._last_run_success:
            try:
                dt = datetime.fromisoformat(self._last_run_success)
                text = dt.strftime("Обновлено: %d.%m.%Y %H:%M")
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
            if not messagebox.askyesno("D2PT Grid", "Скрипт ещё выполняется. Закрыть окно?"):
                return
            try:
                if self.proc is not None:
                    self.proc.terminate()
            except Exception:
                pass
        self._save_window_state()
        self.destroy()

    def _tooltip(self, widget, text):
        ToolTip(widget, text)

    # ---------------- Тема ----------------

    def _apply_theme(self, theme):
        self.theme = theme
        if sv_ttk is not None:
            sv_ttk.set_theme(theme)
        colors = PALETTE[theme]
        for widget, kind in self._themed_widgets:
            try:
                if kind == "spinbox":
                    widget.config(bg=colors["bg"], fg=colors["fg"],
                                  buttonbackground=colors["bg"],
                                  insertbackground=colors["insert"],
                                  highlightthickness=0, relief="flat")
                elif kind == "log":
                    widget.config(bg=colors["log_bg"], fg=colors["log_fg"],
                                  insertbackground=colors["insert"])
                elif kind == "muted_label":
                    widget.config(foreground=colors["muted"])
            except tk.TclError:
                pass
        if hasattr(self, "theme_btn"):
            self.theme_btn.config(text="Светлая тема" if theme == "dark" else "Тёмная тема")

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

    # ---------------- UI ----------------

    def _build_widgets(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=(10, 0))
        ttk.Label(top, text="D2PT Grid", font=("Segoe UI", 13, "bold")).pack(side="left")
        self.last_run_label = self._make_muted_label(top, text="Обновлено: ещё не запускалось")
        self.last_run_label.pack(side="left", padx=(14, 0))
        self.theme_btn = ttk.Button(top, text="Тёмная тема", command=self._toggle_theme, width=14)
        self.theme_btn.pack(side="right")
        self._tooltip(self.theme_btn, "Переключить светлую и тёмную тему.")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=10)

        self.tab_main = ttk.Frame(nb)
        self.tab_sources = ttk.Frame(nb)
        self.tab_layout = ttk.Frame(nb)
        self.tab_log = ttk.Frame(nb)
        nb.add(self.tab_main, text="Основное")
        nb.add(self.tab_sources, text="Источники")
        nb.add(self.tab_layout, text="Разметка")
        nb.add(self.tab_log, text="Лог")
        self.notebook = nb

        self._build_main_tab()
        self._build_sources_tab()
        self._build_layout_tab()
        self._build_log_tab()

        for var in [self.var_max_per, self.var_backup, self.var_cache_ttl, self.var_dry_run,
                    self.var_patch, self.var_label_wr, self.var_label_rt, self.var_label_cmb]:
            var.trace_add("write", self._mark_dirty)
        for var in list(self.role_vars.values()) + list(self.source_vars.values()):
            var.trace_add("write", self._mark_dirty)
        for var in self.layout_vars.values():
            var.trace_add("write", self._mark_dirty)

        # Нижняя панель кнопок — всегда видна
        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=10, pady=(0, 10))
        self.reset_btn = ttk.Button(bottom, text="Сбросить по умолчанию", command=self.reset_defaults)
        self.reset_btn.pack(side="left")
        self.cache_btn = ttk.Button(bottom, text="Очистить кэш", command=self.clear_cache)
        self.cache_btn.pack(side="left", padx=(6, 0))
        self.save_btn = ttk.Button(bottom, text="Сохранить", command=self.save_config)
        self.save_btn.pack(side="right", padx=(6, 0))
        self.run_btn = ttk.Button(bottom, text="Сохранить и запустить", command=self.save_and_run)
        self.run_btn.pack(side="right")
        self._tooltip(self.save_btn, "Сохранить настройки. Ctrl+S")
        self._tooltip(self.run_btn, "Сохранить настройки и запустить скрипт. F5")
        self._tooltip(self.reset_btn, "Вернуть все настройки к исходным значениям.")

    def _build_main_tab(self):
        f = self.tab_main
        pad = {"padx": 8, "pady": 6}

        ttk.Label(f, text="Steam ID (пусто = все аккаунты)").grid(row=0, column=0, sticky="w", **pad)
        self.var_steam_id = tk.StringVar(value=str(self.cfg.get("steam_id", "")))
        self.var_steam_id.trace_add("write", self._steam_id_changed)
        steam_entry = ttk.Entry(f, textvariable=self.var_steam_id, width=24)
        steam_entry.grid(row=0, column=1, sticky="w", **pad)
        self._tooltip(steam_entry, "Steam ID — только цифры. Пустое значение означает все аккаунты.")

        ttk.Label(f, text="Устанавливаемые сетки").grid(row=1, column=0, sticky="nw", **pad)
        role_frame = ttk.Frame(f)
        role_frame.grid(row=1, column=1, sticky="w", **pad)
        self.role_vars = {}
        for i, name in enumerate(ALL_ROLE_CONFIGS):
            var = tk.BooleanVar(value=name in self.cfg.get("install_configs", []))
            self.role_vars[name] = var
            ttk.Checkbutton(role_frame, text=name, variable=var).grid(row=i // 2, column=i % 2, sticky="w", padx=2, pady=2)

        ttk.Label(f, text="Героев на роль").grid(row=2, column=0, sticky="w", **pad)
        mpr_frame = ttk.Frame(f)
        mpr_frame.grid(row=2, column=1, sticky="w", **pad)
        self.var_max_per = tk.IntVar(value=int(self.cfg.get("max_per_role") or 7))
        self.lbl_mpr = ttk.Label(mpr_frame, text=str(self.var_max_per.get()), width=3)
        scale = ttk.Scale(mpr_frame, from_=3, to=12, orient="horizontal", length=180,
                           command=self._on_mpr_change)
        scale.set(self.var_max_per.get())
        scale.grid(row=0, column=0)
        self.lbl_mpr.grid(row=0, column=1, padx=6)

        ttk.Label(f, text="Хранить бэкапов").grid(row=3, column=0, sticky="w", **pad)
        self.var_backup = tk.IntVar(value=int(self.cfg.get("backup_limit", 10)))
        self._make_spinbox(f, from_=1, to=50, textvariable=self.var_backup, width=6).grid(row=3, column=1, sticky="w", **pad)

        ttk.Label(f, text="Кэш живёт, часов").grid(row=4, column=0, sticky="w", **pad)
        self.var_cache_ttl = tk.IntVar(value=int(self.cfg.get("cache_ttl_hours", 1)))
        cache_spin = self._make_spinbox(f, from_=0, to=24, textvariable=self.var_cache_ttl, width=6)
        cache_spin.grid(row=4, column=1, sticky="w", **pad)
        self._tooltip(cache_spin, "Время жизни кэша в часах. 0 — кэш сразу считается устаревшим.")

        self.var_dry_run = tk.BooleanVar(value=bool(self.cfg.get("dry_run", False)))
        ttk.Checkbutton(f, text="Пробный запуск (dry run) — ничего не меняет в Steam",
                         variable=self.var_dry_run).grid(row=5, column=0, columnspan=2, sticky="w", **pad)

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
            var = tk.BooleanVar(value=src in self.cfg.get("grid_sources", []))
            self.source_vars[src] = var
            ttk.Checkbutton(src_frame, text=src, variable=var).grid(row=i, column=0, sticky="w", pady=2)

        self._make_muted_label(f, text="(Если отмечены оба — дополнительно соберётся объединённая\n"
                                        "сетка CMB, честно смешивающая ранги обоих источников.)",
                                justify="left").grid(row=2, column=0, columnspan=2, sticky="w", **pad)

        ttk.Label(f, text="Патч").grid(row=3, column=0, sticky="w", **pad)
        self.var_patch = tk.StringVar(value=str(self.cfg.get("patch", "latest")))
        ttk.Entry(f, textvariable=self.var_patch, width=16).grid(row=3, column=1, sticky="w", **pad)

        ttk.Separator(f, orient="horizontal").grid(row=4, column=0, columnspan=2, sticky="ew", pady=10)

        ttk.Label(f, text="Подпись источника matches_wr").grid(row=5, column=0, sticky="w", **pad)
        self.var_label_wr = tk.StringVar(value=self.cfg.get("short_labels", {}).get("matches_wr", "WR"))
        ttk.Entry(f, textvariable=self.var_label_wr, width=10).grid(row=5, column=1, sticky="w", **pad)

        ttk.Label(f, text="Подпись источника d2ptrating").grid(row=6, column=0, sticky="w", **pad)
        self.var_label_rt = tk.StringVar(value=self.cfg.get("short_labels", {}).get("d2ptrating", "RT"))
        ttk.Entry(f, textvariable=self.var_label_rt, width=10).grid(row=6, column=1, sticky="w", **pad)

        ttk.Label(f, text="Подпись объединённой сетки").grid(row=7, column=0, sticky="w", **pad)
        self.var_label_cmb = tk.StringVar(value=self.cfg.get("combined_label", "CMB"))
        ttk.Entry(f, textvariable=self.var_label_cmb, width=10).grid(row=7, column=1, sticky="w", **pad)

    def _build_layout_tab(self):
        f = self.tab_layout
        pad = {"padx": 8, "pady": 5}
        self._make_muted_label(f, text="Настройки применяются к положению и размеру блоков\n"
                                        "в клиенте Dota (влияют только на внешний вид сетки).",
                                justify="left").grid(row=0, column=0, columnspan=2, sticky="w", **pad)

        fields = [
            ("all_heroes_width", "Ширина блока «All Heroes»"),
            ("all_heroes_height", "Высота блока «All Heroes»"),
            ("all_heroes_x", "Позиция X блока «All Heroes»"),
            ("role_width", "Ширина колонок ролей"),
            ("synergy_col_width", "Ширина колонок синергии"),
            ("synergy_gap", "Отступ между колонками синергии"),
            ("synergy_start_x", "Позиция X синергии"),
            ("max_screen_width", "Максимальная ширина экрана"),
        ]
        self.layout_vars = {}
        for i, (key, label) in enumerate(fields, start=1):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky="w", **pad)
            var = tk.IntVar(value=int(self.cfg.get(key, 0)))
            self.layout_vars[key] = var
            self._make_spinbox(f, from_=0, to=3000, textvariable=var, width=8).grid(row=i, column=1, sticky="w", **pad)

    def _build_log_tab(self):
        f = self.tab_log
        bar = ttk.Frame(f)
        bar.pack(fill="x", padx=6, pady=(6, 0))
        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=170)
        self.progress.pack(side="left")
        self.progress_label = ttk.Label(bar, text="Готово")
        self.progress_label.pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Сохранить лог в файл", command=self.save_log_to_file).pack(side="right")
        self.log_text = tk.Text(f, wrap="word", state="disabled", relief="flat",
                                 highlightthickness=1, borderwidth=0)
        self.log_text.pack(fill="both", expand=True, padx=6, pady=6)
        self.log_text.tag_configure("warning", background="#fff2a8", foreground="#6b5300")
        self.log_text.tag_configure("error", background="#ffd6d6", foreground="#8b0000")
        self.log_text.tag_configure("success", foreground="#087f23")
        self._themed_widgets.append((self.log_text, "log"))

    # ---------------- Логика ----------------

    def _collect_config(self):
        cfg = dict(self.cfg)
        cfg["steam_id"] = self.var_steam_id.get().strip()
        cfg["install_configs"] = [name for name, var in self.role_vars.items() if var.get()]
        cfg["max_per_role"] = int(self.var_max_per.get())
        cfg["backup_limit"] = int(self.var_backup.get())
        cfg["cache_ttl_hours"] = int(self.var_cache_ttl.get())
        cfg["dry_run"] = bool(self.var_dry_run.get())

        cfg["grid_sources"] = [src for src, var in self.source_vars.items() if var.get()]
        cfg["patch"] = self.var_patch.get().strip() or "latest"
        cfg["short_labels"] = {
            "matches_wr": self.var_label_wr.get().strip() or "WR",
            "d2ptrating": self.var_label_rt.get().strip() or "RT",
        }
        cfg["combined_label"] = self.var_label_cmb.get().strip() or "CMB"

        for key, var in self.layout_vars.items():
            cfg[key] = int(var.get())

        return cfg

    def save_config(self, silent=False):
        cfg = self._collect_config()
        if not cfg["grid_sources"]:
            messagebox.showerror("D2PT Grid", "Выберите хотя бы один источник данных на вкладке «Источники».")
            return None
        if not cfg["install_configs"]:
            messagebox.showerror("D2PT Grid", "Выберите хотя бы одну сетку для установки.")
            return None
        steam_id = cfg.get("steam_id", "")
        if steam_id and not steam_id.isdigit():
            messagebox.showerror("D2PT Grid", "Steam ID должен содержать только цифры.")
            return None
        if not steam_id and not messagebox.askyesno(
            "Внимание",
            "Steam ID пустой.\n\nУстановка будет выполнена для ВСЕХ аккаунтов.\n\nПродолжить?"
        ):
            return None
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as fp:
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

    def _steam_id_changed(self, *_args):
        value = self.var_steam_id.get()
        cleaned = "".join(ch for ch in value if ch.isdigit())
        if cleaned != value:
            self.var_steam_id.set(cleaned)
        self._mark_dirty()

    def reset_defaults(self):
        if not messagebox.askyesno("Сброс настроек", "Вернуть все настройки к значениям по умолчанию?"):
            return
        d = DEFAULT_CONFIG
        self.var_steam_id.set(d["steam_id"])
        for name, var in self.role_vars.items():
            var.set(name in d["install_configs"])
        self.var_max_per.set(d["max_per_role"])
        self.var_backup.set(d["backup_limit"])
        self.var_cache_ttl.set(d["cache_ttl_hours"])
        self.var_dry_run.set(d["dry_run"])
        for src, var in self.source_vars.items():
            var.set(src in d["grid_sources"])
        self.var_patch.set(d["patch"])
        self.var_label_wr.set(d["short_labels"]["matches_wr"])
        self.var_label_rt.set(d["short_labels"]["d2ptrating"])
        self.var_label_cmb.set(d["combined_label"])
        for key, var in self.layout_vars.items():
            var.set(d[key])
        self._dirty = True
        self._update_title()

    def clear_cache(self):
        removed = 0
        for fname in os.listdir(SCRIPT_DIR):
            if fname.startswith("cache_") and fname.endswith(".json"):
                try:
                    os.remove(os.path.join(SCRIPT_DIR, fname))
                    removed += 1
                except Exception:
                    pass
        messagebox.showinfo("D2PT Grid", f"Удалено файлов кэша: {removed}")

    def save_and_run(self):
        cfg = self.save_config(silent=True)
        if cfg is None:
            return
        if self.proc is not None:
            messagebox.showwarning("D2PT Grid", "Скрипт уже выполняется.")
            return

        self._clear_log()
        self._append_log("=== Запуск script.py ===\n")
        self.notebook.select(self.tab_log)
        self._running = True
        self.progress.start(10)
        self.progress_label.config(text="Выполняется…")
        self.run_btn.config(state="disabled")
        self.save_btn.config(state="disabled")

        thread = threading.Thread(target=self._run_script_thread, daemon=True)
        thread.start()

    def _run_script_thread(self):
        try:
            self.proc = subprocess.Popen(
                [sys.executable, SCRIPT_PATH],
                cwd=SCRIPT_DIR,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            for line in self.proc.stdout:
                self.log_queue.put(line)
            self.proc.wait()
            code = self.proc.returncode
            self.log_queue.put(f"\n=== Завершено, код выхода: {code} ===\n")
            if code == 0:
                self._last_run_success = datetime.now().isoformat(timespec="seconds")
                self.log_queue.put("__SUCCESS__")
        except Exception as e:
            self.log_queue.put(f"\n=== Ошибка запуска: {e} ===\n")
        finally:
            self.proc = None
            self.log_queue.put("__DONE__")

    def _poll_log_queue(self):
        try:
            while True:
                line = self.log_queue.get_nowait()
                if line == "__SUCCESS__":
                    self._update_last_run_label()
                elif line == "__DONE__":
                    self._running = False
                    self.progress.stop()
                    self.progress_label.config(text="Готово")
                    self.run_btn.config(state="normal")
                    self.save_btn.config(state="normal")
                    self._save_window_state()
                else:
                    self._append_log(line)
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
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(
            title="Сохранить лог", defaultextension=".log",
            filetypes=[("Log files", "*.log"), ("Text files", "*.txt"), ("Все файлы", "*.*")]
        )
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


if __name__ == "__main__":
    app = D2PTGui()
    app.mainloop()