# -*- coding: utf-8 -*-
import copy
import unittest

from d2pt import grids
from tests.helpers import make_grid

OPTS = {"max_per_role": 5, "all_heroes_width": 500, "max_screen_width": 1080, "role_width": 500,
        "all_heroes_x": 480, "all_heroes_height": 570, "synergy_col_width": 220,
        "synergy_gap": 10, "synergy_start_x": 75}


class GridTests(unittest.TestCase):
    def test_clean_name_and_patch(self):
        self.assertEqual(grids.clean_config_name("Dota2ProTracker 7.42a - Hard Support"), "Hard Support")
        self.assertEqual(grids.extract_patch("Dota2ProTracker 7.42a - Carry"), "7.42a")
        self.assertEqual(grids.extract_patch("Dota2ProTracker 7.40 - Carry"), "7.40")
        self.assertIsNone(grids.extract_patch("Something"))

    def test_merge_hero_lists_puts_shared_first(self):
        self.assertEqual(grids.merge_hero_lists([1, 2, 3], [3, 4, 1]), [1, 3, 2, 4])

    def test_prepare_trims_heroes_and_synergy_rows_together(self):
        raw = make_grid([1, 2, 3, 4, 5, 6, 7])["configs"]
        out = grids.prepare_source(raw, OPTS, [])
        carry = out[1]["categories"]
        self.assertEqual(len(carry[0]["hero_ids"]), 5)
        self.assertEqual(len(carry), 1 + 5 * 4)
        self.assertTrue(all(len(c["hero_ids"]) == 5 for c in out[0]["categories"] if c["category_name"] == "Carry"))

    def test_prepare_does_not_modify_input(self):
        raw = make_grid([1, 2, 3, 4, 5, 6, 7])["configs"]
        before = copy.deepcopy(raw)
        grids.prepare_source(raw, OPTS, [])
        self.assertEqual(raw, before)

    def test_layout_clamps_all_heroes_to_screen(self):
        raw = make_grid([1, 2, 3])["configs"]
        o = dict(OPTS, all_heroes_width=700)  # 480 + 700 выходит за экран 1080
        cat = [c for c in grids.prepare_source(raw, o, [])[0]["categories"] if c["category_name"] == "All Heroes"][0]
        self.assertEqual(cat["x_position"] + cat["width"], 1080 - 20)

    def test_filter_configs(self):
        raw = make_grid([1, 2, 3])["configs"]
        for cfg in raw:
            cfg["config_name"] = grids.clean_config_name(cfg["config_name"])
        self.assertEqual([c["config_name"] for c in grids.filter_configs(raw, ["Carry"])], ["Carry"])
        self.assertEqual(len(grids.filter_configs(raw, [])), 2)

    def test_combined_merges_two_sources(self):
        raw = {"a": make_grid([1, 2, 3, 4, 5, 6, 7]), "b": make_grid([3, 2, 9, 8, 1, 10, 11])}
        out = grids.build_combined(raw, ["a", "b"], OPTS, [])
        carry_all_roles = [c for c in out[0]["categories"] if c["category_name"] == "Carry"][0]
        self.assertEqual(len(carry_all_roles["hero_ids"]), 5)
        self.assertEqual(set(carry_all_roles["hero_ids"]) - {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11}, set())
        top = out[1]["categories"][0]["hero_ids"]
        self.assertEqual(top[:3], [2, 3, 1])  # герои, которые есть в обоих списках, идут первыми
        self.assertEqual(len(out[1]["categories"]), 1 + len(top) * 4)
        self.assertEqual(out[0]["config_name"], "All Roles")

    def test_combined_does_not_modify_input(self):
        raw = {"a": make_grid([1, 2, 3]), "b": make_grid([3, 2, 1])}
        before = copy.deepcopy(raw)
        grids.build_combined(raw, ["a", "b"], OPTS, [])
        self.assertEqual(raw, before)


if __name__ == "__main__":
    unittest.main()
