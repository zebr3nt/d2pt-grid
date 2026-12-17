# -*- coding: utf-8 -*-
"""Преобразование сеток: имена, объединение, фильтр, раскладка. Не трогает диск и сеть."""
import copy
import re

ROLE_NAMES = {"Carry", "Mid", "Offlane", "Support", "Hard Support"}
TOP_NAMES = {"Top Heroes Pos 1", "Top Heroes Pos 2", "Top Heroes Pos 3",
             "Top Heroes Pos 4", "Top Heroes Pos 5"}
SYN_NAMES = ["Best with", "Worst with", "Best against", "Worst against"]


def clean_config_name(name):
    if " - " in name:
        return name.split(" - ", 1)[-1]
    return name


def extract_patch(name):
    """'Dota2ProTracker 7.42a - Carry' -> '7.42a'"""
    m = re.search(r"\d+\.\d+[a-z]?", name or "")
    return m.group(0) if m else None


def merge_hero_lists(list_a, list_b):
    positions = {}
    for idx, hid in enumerate(list_a):
        positions.setdefault(hid, []).append(idx)
    for idx, hid in enumerate(list_b):
        positions.setdefault(hid, []).append(idx)

    def sort_key(hid):
        pos = positions[hid]
        return (0 if len(pos) > 1 else 1, sum(pos) / len(pos))

    return sorted(positions.keys(), key=sort_key)


def merge_single_category(cat_a, cat_b):
    if not cat_a and not cat_b:
        return None
    if not cat_a:
        return dict(cat_b)
    if not cat_b:
        return dict(cat_a)
    merged = dict(cat_a)
    seen = set()
    merged["hero_ids"] = [
        h for h in cat_a.get("hero_ids", []) + cat_b.get("hero_ids", [])
        if not (h in seen or seen.add(h))
    ]
    return merged


def merge_all_roles_config(cfg_a, cfg_b, o):
    cats_a = {c["category_name"]: c for c in cfg_a.get("categories", [])}
    cats_b = {c["category_name"]: c for c in cfg_b.get("categories", [])}
    all_names = list(cats_a.keys()) + [n for n in cats_b if n not in cats_a]
    max_per = o.get("max_per_role")
    merged_cats = []
    for cat_name in all_names:
        cat_a, cat_b = cats_a.get(cat_name), cats_b.get(cat_name)
        if not cat_a or not cat_b:
            merged_cats.append(dict(cat_a or cat_b))
        elif cat_name in ROLE_NAMES:
            merged = dict(cat_a)
            merged["hero_ids"] = merge_hero_lists(cat_a.get("hero_ids", []), cat_b.get("hero_ids", []))
            if max_per and max_per > 0:
                merged["hero_ids"] = merged["hero_ids"][:max_per]
            merged_cats.append(merged)
        else:
            merged_cats.append(merge_single_category(cat_a, cat_b))
    return {"config_name": cfg_a.get("config_name", ""), "categories": merged_cats}


def merge_position_config(cfg_a, cfg_b, o):
    cats_a = cfg_a.get("categories", [])
    cats_b = cfg_b.get("categories", [])
    if not cats_a or not cats_b:
        return cfg_a if cats_a else cfg_b
    top_a = cats_a[0].get("hero_ids", [])
    top_b = cats_b[0].get("hero_ids", [])

    merged_top = merge_hero_lists(top_a, top_b)
    max_per = o.get("max_per_role")
    if max_per and max_per > 0:
        merged_top = merged_top[:max_per]

    merged_cats = [dict(cats_a[0])]
    merged_cats[0]["hero_ids"] = merged_top

    for m_idx, hero in enumerate(merged_top):
        idx_a = top_a.index(hero) if hero in top_a else -1
        idx_b = top_b.index(hero) if hero in top_b else -1
        for g_idx in range(len(SYN_NAMES)):
            cat_a = cat_b = None
            if idx_a >= 0 and 1 + idx_a * 4 + g_idx < len(cats_a):
                cat_a = cats_a[1 + idx_a * 4 + g_idx]
            if idx_b >= 0 and 1 + idx_b * 4 + g_idx < len(cats_b):
                cat_b = cats_b[1 + idx_b * 4 + g_idx]
            merged_cat = merge_single_category(cat_a, cat_b)
            if merged_cat:
                merged_cat["y_position"] = 20 + m_idx * 75
                merged_cats.append(merged_cat)
    return {"config_name": cfg_a.get("config_name", ""), "categories": merged_cats}


def merge_two_configs(cfg_a, cfg_b, o):
    if "All Roles" in cfg_a.get("config_name", ""):
        return merge_all_roles_config(cfg_a, cfg_b, o)
    return merge_position_config(cfg_a, cfg_b, o)


def filter_configs(configs, allowed):
    if not allowed:
        return configs
    result = []
    for cfg in configs:
        name = cfg.get("config_name", "")
        clean = clean_config_name(name)
        if "All Roles" in name and "All Roles" in allowed:
            result.append(cfg)
        elif any(clean.startswith(a) for a in allowed if a != "All Roles"):
            result.append(cfg)
    return result


def apply_local_settings(configs, o):
    """Ширина All Heroes и ограничение числа героев. Строки синергии убираются вместе с героем."""
    ah_w = o.get("all_heroes_width")
    max_per = o.get("max_per_role")
    for cfg in configs:
        cats = cfg.get("categories", [])
        if max_per and max_per > 0 and cats and cats[0].get("category_name", "").startswith("Top Heroes Pos"):
            cfg["categories"] = cats[:1 + max_per * 4]
        for cat in cfg.get("categories", []):
            name = cat.get("category_name", "")
            if name == "All Heroes" and ah_w and ah_w > 0:
                cat["width"] = ah_w
            if (name in ROLE_NAMES or name in TOP_NAMES) and max_per and max_per > 0:
                heroes = cat.get("hero_ids", [])
                if len(heroes) > max_per:
                    cat["hero_ids"] = heroes[:max_per]
    return configs


def fix_layout(configs, o):
    max_w = o.get("max_screen_width") or 1080
    role_w = o.get("role_width") or 500
    ah_x = o.get("all_heroes_x") or 520
    ah_h = o.get("all_heroes_height") or 450
    syn_w = o.get("synergy_col_width") or 220
    syn_gap = o.get("synergy_gap") or 10
    syn_start = o.get("synergy_start_x") or 75

    for cfg in configs:
        cats = cfg.get("categories", [])
        if not cats:
            continue
        first = cats[0].get("category_name", "")
        if "All Roles" in cfg.get("config_name", ""):
            for cat in cats:
                name = cat.get("category_name", "")
                if name in ROLE_NAMES:
                    cat["width"] = role_w
                elif name == "All Heroes":
                    cat["x_position"] = ah_x
                    cat["height"] = ah_h
                    if cat["x_position"] + cat.get("width", 0) > max_w:
                        cat["width"] = max_w - cat["x_position"] - 20
        elif "Top Heroes Pos" in first:
            rows = {}
            for c in cats:
                if c.get("category_name") in SYN_NAMES:
                    rows.setdefault(c.get("y_position", 0), []).append(c)
            for row in rows.values():
                row.sort(key=lambda c: c.get("x_position", 0))
                for i, c in enumerate(row):
                    c["width"] = syn_w
                    c["x_position"] = syn_start + i * (syn_w + syn_gap)
                    c["height"] = 55
            if rows:
                n = len(cats[0].get("hero_ids", []))
                cats[0]["height"] = max(525, (n - 1) * 75 + 55 + 20)
    return configs


def prepare_source(raw_configs, o, allowed):
    """Одна сетка источника: копия, короткие имена, фильтр, ограничения, раскладка."""
    configs = copy.deepcopy(raw_configs)
    for cfg in configs:
        cfg["config_name"] = clean_config_name(cfg["config_name"])
    configs = filter_configs(configs, allowed)
    configs = apply_local_settings(configs, o)
    return fix_layout(configs, o)


def build_combined(raw_by_source, sources, o, allowed):
    """Объединённая сетка: первый источник - основа, остальные подмешиваются по одноимённым конфигам."""
    base = raw_by_source[sources[0]]
    combined = []
    for cfg_base in base.get("configs", []):
        base_name = cfg_base.get("config_name", "")
        merged = copy.deepcopy(cfg_base)
        merged["config_name"] = clean_config_name(base_name)
        apply_local_settings([merged], o)
        for other_src in sources[1:]:
            for cfg_other in raw_by_source[other_src].get("configs", []):
                if cfg_other.get("config_name") == base_name:
                    other = copy.deepcopy(cfg_other)
                    other["config_name"] = merged["config_name"]
                    apply_local_settings([other], o)
                    merged = merge_two_configs(merged, other, o)
                    break
        combined.append(merged)
    combined = filter_configs(combined, allowed)
    combined = apply_local_settings(combined, o)
    return fix_layout(combined, o)
