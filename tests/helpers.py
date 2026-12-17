# -*- coding: utf-8 -*-
import json
import os
import shutil
import tempfile
import unittest

from d2pt import paths, settings, log


def make_grid(heroes, patch="7.42a"):
    """Минимальная копия формата D2PT: All Roles + одна позиционная сетка с синергиями."""
    roles = ["Carry", "Mid", "Offlane", "Support", "Hard Support"]
    all_roles = {
        "config_name": f"Dota2ProTracker {patch} - All Roles",
        "categories": [
            {"category_name": r, "x_position": 0, "y_position": i * 95, "width": 455, "height": 75,
             "hero_ids": list(heroes)} for i, r in enumerate(roles)
        ] + [{"category_name": "All Heroes", "x_position": 500, "y_position": 0, "width": 600,
              "height": 600, "hero_ids": list(range(1, 30))}],
    }
    cats = [{"category_name": "Top Heroes Pos 1", "x_position": 0, "y_position": 0, "width": 65,
             "height": 525, "hero_ids": list(heroes)}]
    for i, hid in enumerate(heroes):
        for j, name in enumerate(["Best with", "Worst with", "Best against", "Worst against"]):
            cats.append({"category_name": name, "x_position": 75 + j * 290, "y_position": 20 + i * 75,
                         "width": 280, "height": 55, "hero_ids": [hid + 100 + j, hid + 200 + j]})
    carry = {"config_name": f"Dota2ProTracker {patch} - Carry", "categories": cats}
    return {"version": 3, "configs": [all_roles, carry]}


class SandboxCase(unittest.TestCase):
    """Подменяет папку программы и Steam временными, сеть не используется."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._old_dir = paths.APP_DIR
        paths.APP_DIR = os.path.join(self.tmp, "app")
        os.makedirs(paths.APP_DIR)
        self.steam = os.path.join(self.tmp, "steam")
        self.cfg_dir = os.path.join(self.steam, "userdata", "1830794736", "570", "remote", "cfg")
        os.makedirs(self.cfg_dir)
        self.grid_file = os.path.join(self.cfg_dir, "hero_grid_config.json")
        self.write_grid({"version": 3, "configs": [{"config_name": "<3", "categories": []}]})
        self.write_config({})
        log.start_run("test")

    def tearDown(self):
        paths.APP_DIR = self._old_dir
        settings.reload_settings()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_config(self, extra):
        cfg = {"steam_root": self.steam, "steam_id": "1830794736"}
        cfg.update(extra)
        with open(paths.config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        settings.reload_settings()

    def write_grid(self, data):
        with open(self.grid_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def read_grid(self):
        with open(self.grid_file, encoding="utf-8") as f:
            return json.load(f)

    def names(self):
        return [c["config_name"] for c in self.read_grid()["configs"]]

    def put_cache(self, src, data):
        with open(paths.cache_file(src, settings.SETTINGS["patch"]), "w", encoding="utf-8") as f:
            json.dump(data, f)
