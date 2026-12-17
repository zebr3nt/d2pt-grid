# -*- coding: utf-8 -*-
"""Всё, что касается Steam: поиск аккаунтов, бэкапы, установка и удаление сеток, проверка запущенной Dota."""
import filecmp
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime

from . import fsutil, paths
from .log import log, note_installed, warn
from .settings import SETTINGS, STEAM_ID64_BASE, get_steam_id

MARKER = "D2PT"
GRID_FILE = "hero_grid_config.json"


# === ПУТИ И АККАУНТЫ ===
def default_steam_path():
    if sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
            path, _ = winreg.QueryValueEx(key, "SteamPath")
            return os.path.normpath(path)
        except Exception:
            pass
    return r"C:\Program Files (x86)\Steam"


def steam_root():
    configured = str(SETTINGS.get("steam_root") or "").strip()
    return os.path.normpath(configured) if configured else default_steam_path()


def get_steam_accounts(root=None):
    userdata = os.path.join(root or steam_root(), "userdata")
    if not os.path.exists(userdata):
        return []
    accounts = []
    for item in sorted(os.listdir(userdata)):
        cfg_path = os.path.join(userdata, item, "570", "remote", "cfg")
        if item.isdigit() and os.path.isdir(os.path.join(userdata, item)) and os.path.exists(cfg_path):
            accounts.append({"steam_id": item, "cfg_path": cfg_path})
    return accounts


def read_persona_names(root=None):
    """{короткий ID: ник} из config/loginusers.vdf. Нужен только для красивого списка, ошибки не критичны."""
    path = os.path.join(root or steam_root(), "config", "loginusers.vdf")
    names = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        for m in re.finditer(r'"(7656\d{13})"\s*\{(.*?)\n\s*\}', text, re.S):
            persona = re.search(r'"PersonaName"\s+"(.*?)"', m.group(2))
            if persona:
                names[str(int(m.group(1)) - STEAM_ID64_BASE)] = persona.group(1)
    except Exception:
        pass
    return names


def select_accounts():
    accounts = get_steam_accounts()
    if not accounts:
        warn(f"No accounts found in {os.path.join(steam_root(), 'userdata')}")
        return []
    steam_id = get_steam_id()
    if steam_id:
        selected = [a for a in accounts if a["steam_id"] == steam_id]
        if not selected:
            found = ", ".join(a["steam_id"] for a in accounts)
            warn(f"Аккаунт {steam_id} не найден. Доступные Steam ID: {found}")
        return selected
    return accounts


def is_dota_running():
    try:
        if sys.platform == "win32":
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq dota2.exe", "/NH"],
                capture_output=True, text=True, errors="replace", timeout=10,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
            return "dota2.exe" in out.stdout.lower()
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    with open(f"/proc/{pid}/comm", "r") as f:
                        if f.read().strip().lower().startswith("dota2"):
                            return True
                except OSError:
                    continue
    except Exception:
        pass
    return False


# === БЭКАПЫ ===
def is_d2pt_config(cfg):
    return str(cfg.get("config_name", "")).startswith(f"{MARKER} ")


def cleanup_backups(account_id, limit):
    folder = paths.backup_dir()
    try:
        files = [
            os.path.join(folder, f) for f in os.listdir(folder)
            if f.startswith(f"{account_id}_") and f.endswith(".json")
        ]
        if limit < 1 or len(files) <= limit:
            return
        files.sort(key=os.path.getmtime)
        for old in files[:-limit]:
            os.remove(old)
            log(f"Removed old backup: {os.path.basename(old)}")
    except Exception as e:
        warn(f"Backup cleanup failed: {e}")


def backup_grid(grid_file, account_id):
    folder = paths.backup_dir()
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.fromtimestamp(os.path.getmtime(grid_file)).strftime("%Y-%m-%d_%H%M%S")
    name = f"{account_id}_{stamp}.json"
    target = os.path.join(folder, name)
    counter = 1
    while os.path.exists(target):
        if filecmp.cmp(grid_file, target, shallow=False):
            break  # такой бэкап уже есть
        name = f"{account_id}_{stamp}_{counter}.json"
        target = os.path.join(folder, name)
        counter += 1
    else:
        shutil.copy2(grid_file, target)
        log(f"Backup: {name}")
    cleanup_backups(account_id, SETTINGS.get("backup_limit", 10))
    return target


def list_backups(account_id=None):
    """Бэкапы от новых к старым: [{path, name, account, mtime, d2pt, total}]."""
    folder = paths.backup_dir()
    result = []
    if not os.path.isdir(folder):
        return result
    for fname in os.listdir(folder):
        m = re.match(r"^(\d+)_.*\.json$", fname)
        if not m or (account_id and m.group(1) != str(account_id)):
            continue
        path = os.path.join(folder, fname)
        d2pt = total = None
        try:
            configs = fsutil.read_json(path).get("configs", [])
            total = len(configs)
            d2pt = sum(1 for c in configs if is_d2pt_config(c))
        except Exception:
            pass
        result.append({
            "path": path, "name": fname, "account": m.group(1),
            "mtime": datetime.fromtimestamp(os.path.getmtime(path)),
            "d2pt": d2pt, "total": total,
        })
    result.sort(key=lambda b: b["mtime"], reverse=True)
    return result


def restore_backup(backup_path, account_id):
    """Возвращает файл сеток из бэкапа. Текущее состояние перед этим сохраняется в новый бэкап."""
    account = next((a for a in get_steam_accounts() if a["steam_id"] == str(account_id)), None)
    if account is None:
        raise ValueError(f"Аккаунт {account_id} не найден в {os.path.join(steam_root(), 'userdata')}")
    data = fsutil.read_json(backup_path)  # проверяем, что бэкап читается
    if not isinstance(data, dict) or "configs" not in data:
        raise ValueError("Файл не похож на hero_grid_config.json")
    dest = os.path.join(account["cfg_path"], GRID_FILE)
    if os.path.exists(dest):
        backup_grid(dest, account_id)
    fsutil.atomic_write_json(dest, data)
    log(f"Restored {os.path.basename(backup_path)} for account {account_id}")


# === УСТАНОВКА И УДАЛЕНИЕ ===
def merge_into_account(sets, cfg_path, account_id):
    """Ставит все наборы за одну запись: старые сетки D2PT заменяются, чужие не трогаются."""
    original = os.path.join(cfg_path, GRID_FILE)
    titles = ", ".join(s["title"] for s in sets)
    total = sum(len(s["configs"]) for s in sets)

    if SETTINGS.get("dry_run", False):
        log(f"[DRY RUN] Would install {total} configs for {account_id} ({titles})")
        return

    output = {"version": 3, "configs": []}
    if os.path.exists(original):
        output = fsutil.read_json(original)  # битый файл не перезаписываем
        backup_grid(original, account_id)    # без бэкапа не пишем

    result = [c for c in output.get("configs", []) if not is_d2pt_config(c)]
    for s in sets:
        for cfg in s["configs"]:
            cfg_copy = dict(cfg)
            cfg_copy["config_name"] = f"{MARKER} {s['title']} — {cfg_copy['config_name']}"
            result.append(cfg_copy)

    output["version"] = 3
    output["configs"] = result
    fsutil.atomic_write_json(original, output)
    log(f"Installed for account {account_id}: {total} configs ({titles})")
    note_installed(account_id, titles, total)


def clean_d2pt_from_steam():
    accounts = select_accounts()
    if not accounts:
        return False
    ok = True
    cleaned = 0
    for acc in accounts:
        grid_file = os.path.join(acc["cfg_path"], GRID_FILE)
        if not os.path.exists(grid_file):
            continue
        try:
            data = fsutil.read_json(grid_file)
            configs = data.get("configs", [])
            filtered = [c for c in configs if not is_d2pt_config(c)]
            removed = len(configs) - len(filtered)
            if not removed:
                continue
            if SETTINGS.get("dry_run", False):
                log(f"[DRY RUN] Would remove {removed} D2PT grids for account {acc['steam_id']}")
                continue
            backup_grid(grid_file, acc["steam_id"])
            data["configs"] = filtered
            fsutil.atomic_write_json(grid_file, data)
            cleaned += 1
            log(f"Removed {removed} D2PT grids for account {acc['steam_id']}")
        except Exception as e:
            ok = False
            warn(f"Failed to clean account {acc['steam_id']}: {e}")
    log(f"Cleanup finished. Updated accounts: {cleaned}")
    return ok
