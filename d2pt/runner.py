# -*- coding: utf-8 -*-
"""Сборка сеток и запуск обновления."""
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import grids, paths, steam
from .extra import (MMR_BRACKET_INDEX, build_favorites_config, build_mmr_bracket_config,
                    build_signature_config, detect_mmr_bracket, fetch_opendota_hero_stats,
                    fetch_recent_hero_ids, resolve_hero_names)
from .fsutil import atomic_write_json
from .log import finish_report, log, note_skipped, start_run, warn, REPORT
from .net import fetch_with_cache
from .settings import SETTINGS, VARIANTS, effective, get_steam_id, reload_settings


def download_source(src):
    url = f"https://dota2protracker.com/meta-hero-grids/download?mode={src}&patch={SETTINGS['patch']}"
    data = fetch_with_cache(src, url, lambda d: isinstance(d, dict) and bool(d.get("configs")),
                            forever_ok=True)
    return src, data


def _make_set(key, label, configs, patch=None):
    show = SETTINGS.get("show_patch_in_name", True)
    title = f"{label} {patch}" if (patch and show) else label
    return {"key": key, "label": label, "title": title, "configs": configs}


def build_sets():
    """Собирает все наборы сеток (WR, RT, CMB, ММР, сигнатурки, любимые), ничего не записывая."""
    steam_id = get_steam_id()
    variants = SETTINGS.get("install_variants") or list(VARIANTS)
    allowed = SETTINGS.get("install_configs", [])
    log(f"steam_id={steam_id or 'ALL'}, patch={SETTINGS['patch']}, sources={SETTINGS['grid_sources']}")
    if SETTINGS.get("dry_run"):
        log("=== DRY RUN MODE ===")

    raw = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futures = {ex.submit(download_source, s): s for s in SETTINGS["grid_sources"]}
        for fut in as_completed(futures):
            src = futures[fut]
            try:
                raw[src] = fut.result()[1]
            except Exception as e:
                warn(f"Failed '{src}': {e}")
    sources = [s for s in SETTINGS["grid_sources"] if s in raw]  # стабильный порядок
    sets = []

    patch = None
    for src in sources:
        for cfg in raw[src].get("configs", []):
            patch = patch or grids.extract_patch(cfg.get("config_name", ""))
    REPORT["patch"] = patch

    labels = SETTINGS.get("short_labels", {})
    for src in sources:
        if src not in variants or not raw[src].get("configs"):
            continue
        configs = grids.prepare_source(raw[src]["configs"], effective(src), allowed)
        sets.append(_make_set(src, labels.get(src, src), configs, patch))

    if len(sources) > 1 and "combined" in variants:
        combined = grids.build_combined(raw, sources, effective("combined"), allowed)
        if combined:
            sets.append(_make_set("combined", SETTINGS.get("combined_label", "CMB"), combined, patch))
            log("Built combined config")

    sets += _build_extra_sets(steam_id)
    return sets


def _build_extra_sets(steam_id):
    sets = []

    bracket = (SETTINGS.get("mmr_bracket") or "any").strip().lower()
    if bracket != "any":
        if bracket == "auto":
            if steam_id:
                bracket = detect_mmr_bracket(steam_id)
                if bracket:
                    log(f"Auto-detected MMR bracket: {bracket}")
                else:
                    warn("Не удалось определить ММР автоматически. Источник ММР пропущен.")
            else:
                warn("mmr_bracket=auto требует заданный steam_id. Источник ММР пропущен.")
                bracket = None
        if bracket and bracket in MMR_BRACKET_INDEX:
            try:
                cfg = build_mmr_bracket_config(bracket)
                sets.append(_make_set("mmr", f"MMR-{bracket.capitalize()}", [cfg]))
                log(f"Built MMR bracket config: MMR-{bracket.capitalize()}")
            except Exception as e:
                warn(f"MMR bracket source failed: {e}")

    sig_mode = (SETTINGS.get("signature_mode") or "off").strip().lower()
    if sig_mode in ("auto", "manual"):
        try:
            hero_stats = fetch_opendota_hero_stats()
            ids = []
            if sig_mode == "manual":
                names = SETTINGS.get("signature_heroes", [])
                if names:
                    ids, unresolved = resolve_hero_names(names, hero_stats)
                    if unresolved:
                        warn(f"Не удалось распознать героев: {', '.join(unresolved)}")
            elif steam_id:
                recent = fetch_recent_hero_ids(steam_id, limit=SETTINGS.get("signature_auto_matches", 20))
                ids = recent[:SETTINGS.get("signature_auto_count", 5)]
            else:
                warn("Автоподбор сигнатурок требует заданный steam_id.")
            if ids:
                label = SETTINGS.get("signature_label", "SIG")
                sets.append(_make_set("signature", label, [build_signature_config(ids, hero_stats)]))
                log(f"Built signature heroes config: {label}")
        except Exception as e:
            warn(f"Signature heroes source failed: {e}")

    if SETTINGS.get("favorites_enabled"):
        if not steam_id:
            warn("Любимые герои требуют заданный steam_id. Набор пропущен.")
        else:
            try:
                label = SETTINGS.get("favorites_label", "FAV")
                sets.append(_make_set("favorites", label, [build_favorites_config(steam_id)]))
                log(f"Built favorite heroes config: {label}")
            except Exception as e:
                warn(f"Favorite heroes source failed: {e}")
    return sets


def save_local(sets):
    keep = set()
    for s in sets:
        path = paths.local_grid_file(s["label"])
        keep.add(os.path.abspath(path))
        atomic_write_json(path, {"version": 3, "configs": s["configs"]})
        log(f"Saved local: {path}")
    # старые локальные копии наборов, которые больше не ставятся, не нужны
    try:
        for fname in os.listdir(paths.APP_DIR):
            full = os.path.abspath(os.path.join(paths.APP_DIR, fname))
            if fname.startswith("d2pt_grid_") and fname.endswith(".json") and full not in keep:
                os.remove(full)
    except OSError:
        pass


def run_update(auto=False):
    """Скачивает, собирает и ставит сетки. Возвращает True при успехе."""
    start_run("auto" if auto else "manual")
    reload_settings()
    ok = False
    try:
        if steam.is_dota_running():
            REPORT["dota_running"] = True
            if auto and not SETTINGS.get("dry_run"):
                note_skipped("Dota 2 запущена")
                log("Dota 2 запущена: автообновление пропущено, повторите после выхода из игры.")
                finish_report(True)
                return True
            warn("Dota 2 запущена. Новые сетки появятся после перезапуска игры; "
                 "если менять сетки в самой игре, она может перезаписать файл.")
        sets = build_sets()
        if not sets:
            warn("Нечего устанавливать: проверьте источники и список устанавливаемых сеток.")
        else:
            save_local(sets)
            accounts = steam.select_accounts()
            ok = bool(accounts)
            for acc in accounts:
                try:
                    steam.merge_into_account(sets, acc["cfg_path"], acc["steam_id"])
                except Exception as e:
                    ok = False
                    warn(f"Install failed for account {acc['steam_id']}: {e}")
    except Exception as e:
        warn(f"Failed: {e}")
    finish_report(ok)
    return ok


def run_clean():
    start_run("clean")
    reload_settings()
    ok = steam.clean_d2pt_from_steam()
    finish_report(ok)
    return ok


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    argv = sys.argv[1:] if argv is None else argv
    if "--clean" in argv:
        sys.exit(0 if run_clean() else 1)
    sys.exit(0 if run_update(auto="--auto" in argv) else 1)
