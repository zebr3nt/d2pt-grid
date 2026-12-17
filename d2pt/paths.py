# -*- coding: utf-8 -*-
"""Пути к файлам программы. Все пути считаются в момент вызова, чтобы тесты могли подменить APP_DIR."""
import os
import sys


def _detect_app_dir():
    if getattr(sys, "frozen", False):  # собранный PyInstaller .exe
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


APP_DIR = _detect_app_dir()


def _p(*parts):
    return os.path.join(APP_DIR, *parts)


def config_path():
    return _p("config.json")


def log_path():
    return _p("d2pt_grid.log")


def report_path():
    return _p("last_run.json")


def backup_dir():
    return _p("backup")


def state_path():
    return _p(".gui_state.json")


def icon_path():
    return _p("d2pt_grid.png")


def script_path():
    return _p("script.py")


def cache_file(src, patch):
    return _p(f"cache_{src}_{patch}.json")


def cache_meta_file(src, patch):
    return _p(f"cache_{src}_{patch}.meta.json")


def local_grid_file(label):
    safe = label.replace(" ", "_").replace("+", "plus").replace("(", "").replace(")", "")
    return _p(f"d2pt_grid_{safe}.json")
