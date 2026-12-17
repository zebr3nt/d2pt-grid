# -*- coding: utf-8 -*-
"""Сетевые запросы и кэш. Кэш умеет условные запросы (ETag / Last-Modified) и отдаёт старые данные при сбое сети."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

from . import fsutil, paths
from .log import log, warn
from .settings import SETTINGS

try:
    import requests
except ImportError:
    if getattr(sys, "frozen", False):
        raise
    log("Installing 'requests'...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "requests", "--quiet"])
    import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://dota2protracker.com/meta-hero-grids",
}


def http_get(url, extra_headers=None, timeout=15, retries=3):
    headers = dict(HEADERS)
    headers.update(extra_headers or {})
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            if r.status_code == 304:
                return r
            r.raise_for_status()
            return r
        except Exception:
            if attempt == retries - 1:
                raise
            wait = 2 ** attempt
            log(f"Retry {attempt + 1}/{retries} after {wait}s: {url}")
            time.sleep(wait)


def fetch_json(url, timeout=15, retries=3):
    return http_get(url, timeout=timeout, retries=retries).json()


# === КЭШ ===
def _patch():
    return SETTINGS.get("patch") or "latest"


def _ttl(forever_ok):
    # конкретный патч (не "latest") не меняется, его незачем скачивать повторно
    if forever_ok and _patch() != "latest":
        return None
    return timedelta(hours=SETTINGS.get("cache_ttl_hours", 1))


def load_cached(src, allow_stale=False, forever_ok=False):
    path = paths.cache_file(src, _patch())
    if not os.path.exists(path):
        return None
    try:
        if not allow_stale:
            ttl = _ttl(forever_ok)
            if ttl is not None:
                age = datetime.now() - datetime.fromtimestamp(os.path.getmtime(path))
                if age > ttl:
                    return None
        return fsutil.read_json(path)
    except Exception:
        return None


def _load_meta(src):
    try:
        return fsutil.read_json(paths.cache_meta_file(src, _patch()))
    except Exception:
        return {}


def save_cache(src, data, response_headers=None):
    try:
        with open(paths.cache_file(src, _patch()), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        meta = {}
        for key, header in (("etag", "ETag"), ("last_modified", "Last-Modified")):
            value = (response_headers or {}).get(header)
            if value:
                meta[key] = value
        meta_path = paths.cache_meta_file(src, _patch())
        if meta:
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(meta, f)
        elif os.path.exists(meta_path):
            os.remove(meta_path)
    except Exception as e:
        warn(f"Cache save failed: {e}")


def fetch_with_cache(src, url, is_valid, forever_ok=False):
    """Свежий кэш, иначе условный запрос, иначе скачивание, иначе (при сбое сети) старый кэш."""
    cached = load_cached(src, forever_ok=forever_ok)
    if cached is not None and is_valid(cached):
        log(f"Using cached: {src}")
        return cached

    stale = load_cached(src, allow_stale=True)
    if stale is not None and not is_valid(stale):
        stale = None

    extra = {}
    if stale is not None:
        meta = _load_meta(src)
        if meta.get("etag"):
            extra["If-None-Match"] = meta["etag"]
        if meta.get("last_modified"):
            extra["If-Modified-Since"] = meta["last_modified"]

    log(f"Downloading: {url}")
    try:
        resp = http_get(url, extra)
        if resp.status_code == 304 and stale is not None:
            log(f"Not modified: {src}")
            os.utime(paths.cache_file(src, _patch()), None)  # кэш снова считается свежим
            return stale
        data = resp.json()
        if not is_valid(data):
            raise ValueError("сервер вернул неожиданные данные")
    except Exception as e:
        if stale is not None:
            warn(f"Не удалось скачать '{src}' ({e}). Использую старый кэш.")
            return stale
        raise
    save_cache(src, data, resp.headers)
    return data
