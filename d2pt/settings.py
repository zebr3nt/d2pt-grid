# -*- coding: utf-8 -*-
"""Настройки: значения по умолчанию, чтение config.json, настройки отдельных сеток."""
import copy
import os

from . import fsutil, paths
from .log import warn

STEAM_ID64_BASE = 76561197960265728

VARIANTS = ("matches_wr", "d2ptrating", "combined")

# параметры раскладки, которые можно переопределить для каждой сетки отдельно
LAYOUT_KEYS = [
    "all_heroes_width", "all_heroes_height", "all_heroes_x", "role_width",
    "synergy_col_width", "synergy_gap", "synergy_start_x", "max_screen_width",
]
OVERRIDE_KEYS = LAYOUT_KEYS + ["max_per_role"]

DEFAULTS = {
    "steam_id": "",
    "steam_root": "",
    "grid_sources": ["matches_wr", "d2ptrating"],
    "install_variants": ["matches_wr", "d2ptrating", "combined"],
    "patch": "latest",
    "max_per_role": 7,
    "install_configs": ["All Roles", "Carry", "Mid", "Offlane", "Support", "Hard Support"],
    "short_labels": {"matches_wr": "WR", "d2ptrating": "RT"},
    "combined_label": "CMB",
    "show_patch_in_name": True,
    "cache_ttl_hours": 1,
    "backup_limit": 10,
    "dry_run": False,
    "all_heroes_width": 780,
    "role_width": 500,
    "all_heroes_height": 570,
    "all_heroes_x": 480,
    "synergy_col_width": 220,
    "synergy_gap": 10,
    "synergy_start_x": 75,
    "max_screen_width": 1080,
    "layout_overrides": {},
    "mmr_bracket": "any",
    "mmr_min_picks": 30,
    "mmr_width": 920,
    "mmr_height": 700,
    "signature_mode": "off",
    "signature_heroes": [],
    "signature_auto_matches": 20,
    "signature_auto_count": 5,
    "signature_similar_count": 8,
    "signature_width": 300,
    "signature_label": "SIG",
    "favorites_enabled": False,
    "favorites_count": 20,
    "favorites_min_games": 3,
    "favorites_days": 0,
    "favorites_width": 500,
    "favorites_height": 300,
    "favorites_label": "FAV",
    "auto_update_mode": "off",
    "auto_update_time": "12:00",
}

SETTINGS = {}


def normalize_steam_id(value):
    """Принимает и короткий ID (имя папки в userdata), и SteamID64 из ссылки профиля."""
    value = str(value or "").strip()
    if value.isdigit() and int(value) > STEAM_ID64_BASE:
        return str(int(value) - STEAM_ID64_BASE)
    return value


def reload_settings():
    """Перечитывает config.json на месте: остальные модули держат ссылку на тот же словарь."""
    cfg = copy.deepcopy(DEFAULTS)
    problems = []
    path = paths.config_path()
    if os.path.exists(path):
        try:
            user_cfg = fsutil.read_json(path)
            if not isinstance(user_cfg, dict):
                raise ValueError("ожидался JSON-объект")
            for k, v in user_cfg.items():
                if k in DEFAULTS:
                    cfg[k] = v
        except Exception as e:
            problems.append(f"config.json: {e}. Используются значения по умолчанию.")
    SETTINGS.clear()
    SETTINGS.update(cfg)
    for msg in problems:
        warn(msg)
    return SETTINGS


def get_steam_id():
    return normalize_steam_id(os.environ.get("D2PT_STEAM_ID") or SETTINGS.get("steam_id"))


def effective(variant=None):
    """Настройки с учётом переопределений для конкретной сетки (matches_wr / d2ptrating / combined)."""
    eff = dict(SETTINGS)
    overrides = (SETTINGS.get("layout_overrides") or {}).get(variant) or {}
    for k, v in overrides.items():
        if k in OVERRIDE_KEYS:
            eff[k] = v
    return eff


reload_settings()
