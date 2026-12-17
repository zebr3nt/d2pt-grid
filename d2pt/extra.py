# -*- coding: utf-8 -*-
"""Дополнительные сетки на данных OpenDota: по ММР, «сигнатурки», любимые герои."""
import math

from .log import log, warn
from .net import fetch_json, fetch_with_cache
from .settings import SETTINGS

MMR_BRACKET_INDEX = {
    "herald": 1, "guardian": 2, "crusader": 3, "archon": 4,
    "legend": 5, "ancient": 6, "divine": 7, "immortal": 8,
}
MMR_BRACKET_NAMES = {v: k for k, v in MMR_BRACKET_INDEX.items()}


def fetch_opendota_hero_stats():
    return fetch_with_cache(
        "opendota_herostats",
        "https://api.opendota.com/api/heroStats",
        lambda d: isinstance(d, list) and bool(d),
    )


# === ММР ===
def build_mmr_bracket_config(bracket):
    idx = MMR_BRACKET_INDEX[bracket]
    min_picks = SETTINGS.get("mmr_min_picks", 30)
    rows = []
    for h in fetch_opendota_hero_stats():
        picks = h.get(f"{idx}_pick", 0) or 0
        wins = h.get(f"{idx}_win", 0) or 0
        if picks >= min_picks:
            rows.append((h["id"], wins / picks))
    if not rows:
        raise ValueError(f"OpenDota не вернул данных для бакета '{bracket}' (мало матчей в выборке)")
    rows.sort(key=lambda r: r[1], reverse=True)
    category = {
        "category_name": "All Heroes", "x_position": 0, "y_position": 0,
        "width": SETTINGS.get("mmr_width") or 920,
        "height": SETTINGS.get("mmr_height") or 700,
        "hero_ids": [hid for hid, _ in rows],
    }
    return {"config_name": "All Heroes", "categories": [category]}


def detect_mmr_bracket(account_id):
    try:
        data = fetch_json(f"https://api.opendota.com/api/players/{account_id}")
    except Exception as e:
        warn(f"OpenDota player lookup failed: {e}")
        return None
    rank_tier = data.get("rank_tier")
    if not rank_tier:
        return None
    return MMR_BRACKET_NAMES.get(rank_tier // 10)


# === СИГНАТУРКИ ===
def resolve_hero_names(names, hero_stats):
    idx = {h["localized_name"].strip().lower(): h["id"] for h in hero_stats}
    ids, unresolved = [], []
    for raw in names:
        key = raw.strip().lower()
        if not key:
            continue
        if key in idx:
            ids.append(idx[key])
            continue
        partial = [v for k, v in idx.items() if key in k]
        if len(partial) == 1:
            ids.append(partial[0])
        else:
            unresolved.append(raw)
    return ids, unresolved


def fetch_recent_hero_ids(account_id, limit=20):
    data = fetch_json(f"https://api.opendota.com/api/players/{account_id}/recentMatches")
    ids = []
    for m in data[:limit]:
        hid = m.get("hero_id")
        if hid and hid not in ids:
            ids.append(hid)
    return ids


def hero_similarity(hero_a, hero_b):
    score = 0.0
    if hero_a.get("primary_attr") and hero_a.get("primary_attr") == hero_b.get("primary_attr"):
        score += 1.0
    if hero_a.get("attack_type") and hero_a.get("attack_type") == hero_b.get("attack_type"):
        score += 0.5
    roles_a, roles_b = hero_a.get("roles", []), hero_b.get("roles", [])
    set_a, set_b = set(roles_a), set(roles_b)
    if set_a or set_b:
        score += len(set_a & set_b) / len(set_a | set_b) * 2.5
    if roles_a and roles_b and roles_a[0] == roles_b[0]:
        score += 1.0
    return score


def find_similar_heroes(hero_id, hero_stats, count, exclude_ids):
    target = next((h for h in hero_stats if h["id"] == hero_id), None)
    if not target:
        return []
    scored = []
    for h in hero_stats:
        if h["id"] == hero_id or h["id"] in exclude_ids:
            continue
        s = hero_similarity(target, h)
        if s > 0:
            scored.append((h["id"], s))
    scored.sort(key=lambda x: x[1], reverse=True)
    return [hid for hid, _ in scored[:count]]


def build_signature_config(signature_ids, hero_stats):
    by_id = {h["id"]: h for h in hero_stats}
    count = SETTINGS.get("signature_similar_count", 8)
    width = SETTINGS.get("signature_width") or 300
    exclude = set(signature_ids)
    categories = []
    for i, hid in enumerate(signature_ids):
        hero = by_id.get(hid)
        if not hero:
            continue
        categories.append({
            "category_name": f"Like {hero['localized_name']}",
            "x_position": 0, "y_position": i * 75, "width": width, "height": 55,
            "hero_ids": [hid] + find_similar_heroes(hid, hero_stats, count, exclude),
        })
    if not categories:
        raise ValueError("Не найдено ни одного распознанного героя для сетки по сигнатуркам")
    return {"config_name": "Signature", "categories": categories}


# === ЛЮБИМЫЕ ГЕРОИ ===
def pick_favorites(rows, count, min_games):
    """rows - ответ /players/{id}/heroes. Сортировка: больше игр, затем выше винрейт."""
    items = []
    for r in rows:
        try:
            hid, games, wins = int(r["hero_id"]), int(r.get("games") or 0), int(r.get("win") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if games >= max(1, min_games):
            items.append((hid, games, wins / games))
    items.sort(key=lambda x: (x[1], x[2]), reverse=True)
    return [hid for hid, _g, _w in items[:max(1, count)]]


def build_favorites_config(account_id):
    days = int(SETTINGS.get("favorites_days") or 0)
    url = f"https://api.opendota.com/api/players/{account_id}/heroes"
    if days > 0:
        url += f"?date={days}"
    rows = fetch_with_cache(
        f"opendota_heroes_{account_id}_{days}", url, lambda d: isinstance(d, list)
    )
    hero_ids = pick_favorites(rows, SETTINGS.get("favorites_count", 20), SETTINGS.get("favorites_min_games", 3))
    if not hero_ids:
        raise ValueError("нет героев с нужным числом игр (профиль закрыт или игр слишком мало)")
    width = SETTINGS.get("favorites_width") or 500
    # высота по умолчанию рассчитана на ~7 героев в ряд
    height = SETTINGS.get("favorites_height") or max(75, math.ceil(len(hero_ids) / 7) * 75)
    category = {
        "category_name": "My Heroes", "x_position": 0, "y_position": 0,
        "width": width, "height": height, "hero_ids": hero_ids,
    }
    return {"config_name": "My Heroes", "categories": [category]}
