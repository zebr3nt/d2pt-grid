# -*- coding: utf-8 -*-
"""Автообновление только для Windows: ежедневная задача (schtasks) или запуск при входе (папка автозагрузки)."""
import os
import re
import subprocess
import sys

from . import paths

TASK_NAME = "D2PT Grid Auto Update"
STARTUP_FILE = "D2PT Grid Auto Update.vbs"
MODES = ("off", "daily", "logon")
_NO_WINDOW = 0x08000000


def is_supported():
    return sys.platform == "win32"


def valid_time(value):
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(value).strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def pythonw_path():
    exe = sys.executable
    if os.path.basename(exe).lower() == "python.exe":
        candidate = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(candidate):
            return candidate
    return exe


def launch_command():
    """Команда фонового обновления без окна консоли."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--auto"]
    return [pythonw_path(), paths.script_path(), "--auto"]


def schtasks_create_args(time_str):
    cmd = subprocess.list2cmdline(launch_command())
    return ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", cmd,
            "/SC", "DAILY", "/ST", time_str, "/F"]


def startup_dir():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs", "Startup")


def startup_script_text():
    cmd = subprocess.list2cmdline(launch_command()).replace('"', '""')
    return f'CreateObject("WScript.Shell").Run "{cmd}", 0, False\r\n'


def _run(args):
    return subprocess.run(args, capture_output=True, text=True, errors="replace",
                          creationflags=_NO_WINDOW if is_supported() else 0)


def _remove_all():
    if os.path.exists(os.path.join(startup_dir(), STARTUP_FILE)):
        os.remove(os.path.join(startup_dir(), STARTUP_FILE))
    _run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])  # ошибка "нет такой задачи" не важна


def apply(mode, time_str="12:00"):
    if not is_supported():
        raise RuntimeError("Автообновление доступно только в Windows.")
    if mode not in MODES:
        raise ValueError(f"Неизвестный режим: {mode}")
    _remove_all()
    if mode == "daily":
        t = valid_time(time_str)
        if not t:
            raise ValueError("Время должно быть в формате ЧЧ:ММ, например 12:00.")
        res = _run(schtasks_create_args(t))
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout or "schtasks вернул ошибку").strip())
    elif mode == "logon":
        os.makedirs(startup_dir(), exist_ok=True)
        with open(os.path.join(startup_dir(), STARTUP_FILE), "w", encoding="utf-8") as f:
            f.write(startup_script_text())


def current_mode():
    if not is_supported():
        return "off"
    if os.path.exists(os.path.join(startup_dir(), STARTUP_FILE)):
        return "logon"
    try:
        if _run(["schtasks", "/Query", "/TN", TASK_NAME]).returncode == 0:
            return "daily"
    except Exception:
        pass
    return "off"
