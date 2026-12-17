# -*- coding: utf-8 -*-
import json
import os
import tempfile


def atomic_write_json(path, data):
    """Пишет JSON во временный файл рядом и подменяет целевой, чтобы не оставить половину файла."""
    dir_name = os.path.dirname(path) or "."
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".tmp", dir=dir_name, delete=False
    ) as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        tmp = f.name
    os.replace(tmp, path)


def read_json(path):
    # utf-8-sig: файл с BOM (после правки в Блокноте) тоже читается
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)
