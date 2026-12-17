# -*- coding: utf-8 -*-
import json
import os
import time
import unittest
from unittest import mock

from d2pt import extra, net, paths, runner, steam
from tests.helpers import SandboxCase, make_grid


class RunnerTests(SandboxCase):
    def setUp(self):
        super().setUp()
        self.put_cache("matches_wr", make_grid([1, 2, 3, 4, 5, 6, 7]))
        self.put_cache("d2ptrating", make_grid([3, 2, 9, 8, 1, 10, 11]))
        patcher = mock.patch.object(steam, "is_dota_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_installs_all_sets_in_one_go_with_patch_in_name(self):
        self.assertTrue(runner.run_update())
        titles = {n.split(" — ")[0] for n in self.names() if n != "<3"}
        self.assertEqual(titles, {"D2PT WR 7.42a", "D2PT RT 7.42a", "D2PT CMB 7.42a"})
        self.assertEqual(len(os.listdir(paths.backup_dir())), 1)

    def test_variants_and_patch_label_switches(self):
        self.write_config({"install_variants": ["combined"], "show_patch_in_name": False})
        self.assertTrue(runner.run_update())
        self.assertEqual({n.split(" — ")[0] for n in self.names() if n != "<3"}, {"D2PT CMB"})

    def test_per_grid_layout_override_only_affects_that_grid(self):
        self.write_config({"layout_overrides": {"combined": {"role_width": 333}}})
        runner.run_update()
        width = lambda label: next(c["width"] for c in json.load(open(paths.local_grid_file(label)))["configs"][0]["categories"]
                                   if c["category_name"] == "Carry")
        self.assertEqual((width("CMB"), width("WR"), width("RT")), (333, 500, 500))

    def test_nothing_to_install_is_an_error(self):
        self.write_config({"install_variants": ["combined"], "grid_sources": ["matches_wr"]})
        self.assertFalse(runner.run_update())

    def test_report_written(self):
        runner.run_update()
        rep = json.load(open(paths.report_path(), encoding="utf-8"))
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["patch"], "7.42a")
        self.assertEqual(rep["installed"][0]["account"], "1830794736")

    def test_auto_mode_skips_when_dota_running(self):
        with mock.patch.object(steam, "is_dota_running", return_value=True):
            self.assertTrue(runner.run_update(auto=True))
        self.assertEqual(self.names(), ["<3"])
        self.assertTrue(json.load(open(paths.report_path()))["skipped"])

    def test_manual_mode_warns_but_installs_when_dota_running(self):
        with mock.patch.object(steam, "is_dota_running", return_value=True):
            self.assertTrue(runner.run_update())
        self.assertGreater(len(self.names()), 1)
        self.assertTrue(json.load(open(paths.report_path()))["warnings"])

    def test_stale_cache_used_when_network_fails(self):
        self.write_config({"cache_ttl_hours": 1})
        for src in ("matches_wr", "d2ptrating"):
            old = time.time() - 5 * 3600
            os.utime(paths.cache_file(src, "latest"), (old, old))
        with mock.patch.object(net, "http_get", side_effect=OSError("offline")):
            self.assertTrue(runner.run_update())
        self.assertGreater(len(self.names()), 1)

    def test_pinned_patch_never_hits_network(self):
        self.write_config({"patch": "7.42a"})
        self.put_cache("matches_wr", make_grid([1, 2, 3]))
        self.put_cache("d2ptrating", make_grid([3, 2, 1]))
        for src in ("matches_wr", "d2ptrating"):
            old = time.time() - 999 * 3600
            os.utime(paths.cache_file(src, "7.42a"), (old, old))
        with mock.patch.object(net, "http_get", side_effect=AssertionError("network used")):
            self.assertTrue(runner.run_update())

    def test_conditional_request_reuses_cache_on_304(self):
        self.write_config({"cache_ttl_hours": 1})
        for src in ("matches_wr", "d2ptrating"):
            old = time.time() - 5 * 3600
            os.utime(paths.cache_file(src, "latest"), (old, old))
            with open(paths.cache_meta_file(src, "latest"), "w") as f:
                json.dump({"etag": '"abc"'}, f)
        seen = []

        def fake_get(url, extra=None, **kw):
            seen.append(dict(extra or {}))
            return mock.Mock(status_code=304)

        with mock.patch.object(net, "http_get", side_effect=fake_get):
            self.assertTrue(runner.run_update())
        self.assertTrue(all(h.get("If-None-Match") == '"abc"' for h in seen) and seen)

    def test_favorites_set(self):
        rows = [{"hero_id": "14", "games": 50, "win": 30}, {"hero_id": "1", "games": 50, "win": 20},
                {"hero_id": "2", "games": 2, "win": 2}, {"hero_id": "3", "games": 10, "win": 9}]
        self.assertEqual(extra.pick_favorites(rows, 20, 3), [14, 1, 3])
        self.assertEqual(extra.pick_favorites(rows, 2, 3), [14, 1])
        self.write_config({"favorites_enabled": True, "install_variants": ["combined"], "grid_sources": ["matches_wr"]})
        with open(paths.cache_file("opendota_heroes_1830794736_0", "latest"), "w") as f:
            json.dump(rows, f)
        self.assertTrue(runner.run_update())
        self.assertEqual({n.split(" — ")[0] for n in self.names() if n != "<3"}, {"D2PT FAV"})

    def test_signature_name_resolution(self):
        stats = [{"id": 14, "localized_name": "Pudge"}, {"id": 17, "localized_name": "Storm Spirit"}]
        ids, bad = extra.resolve_hero_names(["pudge", "storm", "Nobody"], stats)
        self.assertEqual((ids, bad), ([14, 17], ["Nobody"]))


if __name__ == "__main__":
    unittest.main()
