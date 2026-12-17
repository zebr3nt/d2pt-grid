# -*- coding: utf-8 -*-
import json
import os
import unittest

from d2pt import paths, settings, steam
from tests.helpers import SandboxCase


def sets(title="CMB 7.42a", names=("All Roles", "Carry")):
    return [{"title": title, "label": "CMB", "configs": [{"config_name": n, "categories": []} for n in names]}]


class SteamTests(SandboxCase):
    def test_normalize_id64(self):
        self.assertEqual(settings.normalize_steam_id("76561199791060464"), "1830794736")
        self.assertEqual(settings.normalize_steam_id(" 1830794736 "), "1830794736")
        self.assertEqual(settings.normalize_steam_id(None), "")

    def test_install_keeps_foreign_grids_and_replaces_old_d2pt(self):
        steam.merge_into_account(sets("WR"), self.cfg_dir, "1830794736")
        steam.merge_into_account(sets("CMB 7.42a"), self.cfg_dir, "1830794736")
        self.assertEqual(self.names(), ["<3", "D2PT CMB 7.42a — All Roles", "D2PT CMB 7.42a — Carry"])

    def test_install_makes_backup_and_respects_limit(self):
        self.write_config({"backup_limit": 2})
        for i in range(4):
            steam.merge_into_account(sets(f"S{i}"), self.cfg_dir, "1830794736")
            os.utime(self.grid_file, (1_700_000_000 + i * 100,) * 2)
        self.assertLessEqual(len(os.listdir(paths.backup_dir())), 2)

    def test_broken_file_is_not_overwritten(self):
        with open(self.grid_file, "w") as f:
            f.write("{bad")
        with self.assertRaises(Exception):
            steam.merge_into_account(sets(), self.cfg_dir, "1830794736")
        with open(self.grid_file) as f:
            self.assertEqual(f.read(), "{bad")

    def test_file_with_bom_is_read(self):
        with open(self.grid_file, "w", encoding="utf-8-sig") as f:
            json.dump({"version": 3, "configs": [{"config_name": "<3", "categories": []}]}, f)
        steam.merge_into_account(sets(), self.cfg_dir, "1830794736")
        self.assertEqual(self.names()[0], "<3")

    def test_dry_run_writes_nothing(self):
        self.write_config({"dry_run": True})
        steam.merge_into_account(sets(), self.cfg_dir, "1830794736")
        self.assertEqual(self.names(), ["<3"])
        self.assertFalse(os.path.exists(paths.backup_dir()))

    def test_clean_removes_only_d2pt(self):
        steam.merge_into_account(sets(), self.cfg_dir, "1830794736")
        self.assertTrue(steam.clean_d2pt_from_steam())
        self.assertEqual(self.names(), ["<3"])

    def test_select_accounts(self):
        self.assertEqual([a["steam_id"] for a in steam.select_accounts()], ["1830794736"])
        self.write_config({"steam_id": "111"})
        self.assertEqual(steam.select_accounts(), [])
        self.write_config({"steam_id": ""})
        self.assertEqual(len(steam.select_accounts()), 1)

    def test_restore_backup_roundtrip(self):
        steam.merge_into_account(sets("OLD"), self.cfg_dir, "1830794736")
        os.utime(self.grid_file, (1_700_000_000,) * 2)
        steam.merge_into_account(sets("NEW"), self.cfg_dir, "1830794736")  # бэкап содержит OLD
        backups = steam.list_backups("1830794736")
        old = next(b for b in backups if b["d2pt"] == 2)
        steam.restore_backup(old["path"], "1830794736")
        self.assertTrue(all(n.startswith("<3") or "OLD" in n for n in self.names()))
        self.assertGreaterEqual(len(steam.list_backups()), 2)  # текущее состояние тоже сохранено

    def test_restore_rejects_garbage_and_unknown_account(self):
        os.makedirs(paths.backup_dir())
        bad = os.path.join(paths.backup_dir(), "1830794736_x.json")
        with open(bad, "w") as f:
            json.dump({"nope": 1}, f)
        with self.assertRaises(ValueError):
            steam.restore_backup(bad, "1830794736")
        with self.assertRaises(ValueError):
            steam.restore_backup(bad, "999")

    def test_persona_names(self):
        os.makedirs(os.path.join(self.steam, "config"))
        with open(os.path.join(self.steam, "config", "loginusers.vdf"), "w", encoding="utf-8") as f:
            f.write('"users"\n{\n\t"76561199791060464"\n\t{\n\t\t"AccountName"\t\t"x"\n'
                    '\t\t"PersonaName"\t\t"Zebr"\n\t}\n}\n')
        self.assertEqual(steam.read_persona_names(self.steam), {"1830794736": "Zebr"})


if __name__ == "__main__":
    unittest.main()
