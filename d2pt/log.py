# -*- coding: utf-8 -*-
"""Журнал и отчёт последнего запуска. В файле журнала хранится только последний запуск."""
import json
import os
from datetime import datetime

from . import paths

_sink = None
REPORT = {}


def set_sink(fn):
    """Куда дополнительно отправлять строки журнала (окно настроек)."""
    global _sink
    _sink = fn


def start_run(mode="manual"):
    REPORT.clear()
    REPORT.update({
        "started": datetime.now().isoformat(timespec="seconds"),
        "mode": mode,
        "ok": None,
        "patch": None,
        "dota_running": False,
        "installed": [],
        "skipped": [],
        "warnings": [],
    })
    try:
        open(paths.log_path(), "w", encoding="utf-8").close()
    except OSError:
        pass


def log(msg):
    line = f"[D2PT Grid] {msg}"
    try:
        print(line)
    except Exception:
        pass
    try:
        with open(paths.log_path(), "a", encoding="utf-8") as lf:
            lf.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {line}\n")
    except Exception:
        pass
    if _sink is not None:
        try:
            _sink(line + "\n")
        except Exception:
            pass


def warn(msg):
    log(f"WARNING: {msg}")
    REPORT.setdefault("warnings", []).append(str(msg))


def note_installed(account_id, title, count):
    REPORT.setdefault("installed", []).append(
        {"account": str(account_id), "set": title, "configs": count}
    )


def note_skipped(text):
    REPORT.setdefault("skipped", []).append(text)


def finish_report(ok):
    REPORT["ok"] = bool(ok)
    REPORT["finished"] = datetime.now().isoformat(timespec="seconds")
    try:
        with open(paths.report_path(), "w", encoding="utf-8") as f:
            json.dump(REPORT, f, indent=2, ensure_ascii=False)
    except OSError:
        pass


def load_report():
    try:
        with open(paths.report_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def format_report(rep):
    """Короткий текст отчёта для окна."""
    if not rep:
        return "Отчёта пока нет: запусков не было."
    lines = [
        f"Последний запуск: {rep.get('started', '?')} ({rep.get('mode', '?')})",
        "Результат: " + ("успешно" if rep.get("ok") else "с ошибками или без установки"),
    ]
    if rep.get("patch"):
        lines.append(f"Патч: {rep['patch']}")
    for item in rep.get("installed", []):
        lines.append(f"  + аккаунт {item['account']}: {item['set']} ({item['configs']} сеток)")
    for item in rep.get("skipped", []):
        lines.append(f"  - пропущено: {item}")
    for item in rep.get("warnings", []):
        lines.append(f"  ! {item}")
    return "\n".join(lines)
