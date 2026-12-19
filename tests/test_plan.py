"""ตรวจตัวจัดแผนคืนพื้นที่: รับเป้าและรายการ แล้วเลือกจากเสี่ยงน้อยไปมากจนครบเป้า

plan() คืนผลจากข้อมูลล้วน ไม่แตะดิสก์ จึงไม่ต้องจำลองอะไร
รัน: python3 -m unittest discover tests
"""

import sys
import tempfile
import unittest

from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import history, safety
from storagecheck.plan import candidates, is_stale, plan

H = safety.HOME
GB = 10 ** 9


def c(path, size, risk, source="large"):
    return {"path": f"/Users/me/{path}", "size": size, "risk": risk, "source": source}


def picked(p):
    return [path.removeprefix("/Users/me/") for s in p["steps"] for path in s["selected"]]


class Plan(unittest.TestCase):
    def test_lower_risk_first_even_when_riskier_item_is_bigger(self):
        p = plan(5 * GB, [c("big.mov", 50 * GB, "review"), c("cache", 5 * GB, "regenerates", "cache")])
        self.assertEqual(picked(p), ["cache"])
        self.assertEqual(p["selected_total"], 5 * GB)
        self.assertEqual(p["shortfall"], 0)

    def test_steps_follow_risk_order_with_running_total(self):
        p = plan(20 * GB, [c("a", 3 * GB, "review"), c("b", 4 * GB, "rebuildable"),
                           c("c", 2 * GB, "regenerates"), c("d", 1 * GB, "regenerates")])
        self.assertEqual([s["risk"] for s in p["steps"]], ["regenerates", "rebuildable", "review"])
        self.assertEqual([s["subtotal"] for s in p["steps"]], [3 * GB, 4 * GB, 3 * GB])
        self.assertEqual([s["cumulative"] for s in p["steps"]], [3 * GB, 7 * GB, 10 * GB])

    def test_biggest_first_within_a_level_and_stops_at_target(self):
        p = plan(6 * GB, [c("small", 1 * GB, "regenerates"), c("mid", 4 * GB, "regenerates"),
                          c("large", 5 * GB, "regenerates"), c("later", 9 * GB, "review")])
        self.assertEqual(picked(p), ["large", "mid"])
        self.assertEqual(p["selected_total"], 9 * GB)
        step = p["steps"][0]
        self.assertEqual([x["path"] for x in step["items"]][-1], "/Users/me/small")   # แสดงไว้แต่ไม่เลือก
        self.assertEqual(p["steps"][1]["selected"], [])

    def test_shortfall_when_everything_is_not_enough(self):
        p = plan(10 * GB, [c("a", 2 * GB, "regenerates"), c("b", 3 * GB, "review")])
        self.assertEqual(p["selected_total"], 5 * GB)
        self.assertEqual(p["shortfall"], 5 * GB)

    def test_personal_and_never_are_not_picked(self):
        p = plan(100 * GB, [c("anki", 9 * GB, "personal"), c("icloud", 9 * GB, "never"),
                            c("cache", 1 * GB, "regenerates")])
        self.assertEqual(picked(p), ["cache"])
        self.assertEqual([x["path"] for x in p["manual"]], ["/Users/me/anki"])
        self.assertNotIn("never", [s["risk"] for s in p["steps"]])
        self.assertNotIn("personal", [s["risk"] for s in p["steps"]])

    def test_item_inside_a_picked_folder_is_not_counted_twice(self):
        p = plan(100 * GB, [c("Library/Caches/app", 5 * GB, "regenerates", "cache"),
                            c("Library/Caches/app/blob.bin", 2 * GB, "review"),
                            c("Library/Caches/application", 1 * GB, "regenerates", "cache")])
        self.assertEqual(picked(p), ["Library/Caches/app", "Library/Caches/application"])
        self.assertEqual(p["selected_total"], 6 * GB)

    def test_folder_picked_after_an_item_inside_it_counts_only_the_rest(self):
        p = plan(100 * GB, [c("proj/build/big.o", 2 * GB, "regenerates"),
                            c("proj/build", 5 * GB, "rebuildable")])
        self.assertEqual(picked(p), ["proj/build/big.o", "proj/build"])
        self.assertEqual(p["selected_total"], 5 * GB)
        self.assertEqual([s["subtotal"] for s in p["steps"]], [2 * GB, 3 * GB])
        self.assertEqual([x["counted"] for s in p["steps"] for x in s["items"]], [2 * GB, 3 * GB])

    def test_personal_item_inside_a_picked_folder_is_not_offered_separately(self):
        p = plan(100 * GB, [c("stuff", 5 * GB, "regenerates"), c("stuff/diary.db", 1 * GB, "personal")])
        self.assertEqual(p["manual"], [])

    def test_zero_or_negative_target_gives_an_empty_plan(self):
        for target in (0, -5 * GB):
            p = plan(target, [c("cache", 1 * GB, "regenerates")])
            self.assertEqual(picked(p), [])
            self.assertEqual(p["selected_total"], 0)
            self.assertEqual(p["shortfall"], 0)


class Stale(unittest.TestCase):
    NOW = datetime(2026, 12, 19, 12, 0, 0)

    def test_older_than_seven_days_is_stale(self):
        self.assertFalse(is_stale("2026-12-12T12:00:00", self.NOW))     # ครบ 7 วันพอดี ยังไม่เก่า
        self.assertTrue(is_stale("2026-12-12T11:59:59", self.NOW))
        self.assertFalse(is_stale("2026-12-18T13:04:36", self.NOW))

    def test_unknown_time_is_not_flagged(self):
        for bad in (None, "", "yesterday"):
            self.assertFalse(is_stale(bad, self.NOW), bad)


class Candidates(unittest.TestCase):
    """รวบรวมรายการจากผลสแกนล่าสุด: cache และไฟล์ใหญ่ ผ่านด่าน home และห้ามลบเดิม"""

    def test_cache_and_large_files_with_risk_and_source(self):
        data = {"cache": [{"size": 3, "path": str(H / "Library/Caches/com.example.app")}],
                "files": [{"size": 7, "path": str(H / "Movies/clip.mov")}],
                "folders": [{"size": 99, "path": str(H / "Movies")}]}
        got = {x["path"]: (x["source"], x["risk"], x["size"]) for x in candidates(data)}
        self.assertEqual(got, {str(H / "Library/Caches/com.example.app"): ("cache", "regenerates", 3),
                               str(H / "Movies/clip.mov"): ("large", "review", 7)})

    def test_folder_holding_personal_data_counts_as_personal(self):
        folder = str(H / "Library/Application Support/Anki2")
        got = candidates({"cache": [], "files": [{"size": 1, "path": folder}]})
        self.assertEqual([x["risk"] for x in got], ["personal"])

    def test_duplicate_copies_except_the_kept_one(self):
        a, b, c = (str(H / f"Documents/copy{i}.zip") for i in "abc")
        f1, f2 = str(H / "Projects/old"), str(H / "Projects/new")
        data = {"cache": [], "files": [],
                "duplicates": [{"size": 5, "path": a, "keep": False, "group": 0},
                               {"size": 5, "path": b, "keep": True, "group": 0},
                               {"size": 5, "path": c, "keep": False, "group": 0}],
                "folder_duplicates": [{"size": 9, "path": f1, "keep": False, "group": 0},
                                      {"size": 9, "path": f2, "keep": True, "group": 0}]}
        got = {x["path"]: x["source"] for x in candidates(data)}
        self.assertEqual(got, {a: "duplicate", c: "duplicate", f1: "folder_duplicate"})

    def test_group_whose_kept_copy_is_gone_is_left_out(self):
        a, b = (str(H / f"Documents/copy{i}.zip") for i in "ab")
        data = {"duplicates": [{"size": 5, "path": a, "keep": False, "group": 3},
                               {"size": 5, "path": b, "keep": False, "group": 3}]}
        self.assertEqual(candidates(data), [])

    def test_large_file_that_is_also_a_duplicate_is_listed_once_as_duplicate(self):
        a, b = (str(H / f"Movies/clip{i}.mov") for i in "ab")
        data = {"files": [{"size": 5, "path": a}],
                "duplicates": [{"size": 5, "path": a, "keep": False, "group": 0},
                               {"size": 5, "path": b, "keep": True, "group": 0}]}
        self.assertEqual([(x["path"], x["source"]) for x in candidates(data)], [(a, "duplicate")])

    def test_duplicate_inside_a_picked_cache_folder_is_not_counted_twice(self):
        cache = str(H / "Library/Caches/com.example.app")
        dup = cache + "/blob.bin"
        data = {"cache": [{"size": 10, "path": cache}],
                "duplicates": [{"size": 4, "path": dup, "keep": False, "group": 0},
                               {"size": 4, "path": str(H / "Documents/blob.bin"), "keep": True, "group": 0}]}
        p = plan(100, candidates(data))
        self.assertEqual(p["selected_total"], 10)

    def test_kept_copy_that_is_also_a_large_file_is_never_picked_with_its_spare(self):
        spare, kept = str(H / "Documents/a.zip"), str(H / "Downloads/a.zip")
        data = {"files": [{"size": 5, "path": kept}],
                "duplicates": [{"size": 5, "path": spare, "keep": False, "group": 0},
                               {"size": 5, "path": kept, "keep": True, "group": 0}]}
        p = plan(100, candidates(data))
        chosen = [x for s in p["steps"] for x in s["selected"]]
        self.assertFalse(spare in chosen and kept in chosen, chosen)
        self.assertEqual(p["selected_total"], 5)

    def test_kept_copy_inside_a_picked_folder_keeps_its_spare_out(self):
        cache = str(H / "Library/Caches/com.example.app")
        kept, spare = cache + "/blob.bin", str(H / "Documents/blob.bin")
        data = {"cache": [{"size": 10, "path": cache}],
                "duplicates": [{"size": 4, "path": spare, "keep": False, "group": 0},
                               {"size": 4, "path": kept, "keep": True, "group": 0}]}
        p = plan(100, candidates(data))
        chosen = [x for s in p["steps"] for x in s["selected"]]
        self.assertNotIn(spare, chosen)
        self.assertEqual(p["selected_total"], 10)

    def test_file_and_folder_keepers_that_disagree_never_lose_both_copies(self):
        fa, fb = str(H / "Backup/A"), str(H / "Backup/B")
        data = {"duplicates": [{"size": 4, "path": fa + "/x", "keep": True, "group": 0},
                               {"size": 4, "path": fb + "/x", "keep": False, "group": 0}],
                "folder_duplicates": [{"size": 9, "path": fa, "keep": False, "group": 0},
                                      {"size": 9, "path": fb, "keep": True, "group": 0}]}
        p = plan(100, candidates(data))
        chosen = {x for s in p["steps"] for x in s["selected"]}
        self.assertNotEqual(chosen, {fa, fb + "/x"})
        self.assertEqual(len(chosen), 1)

    def test_item_inside_a_kept_folder_is_never_picked_with_the_spare_folder(self):
        keep, spare = str(H / "Work/A/proj"), str(H / "Work/B/proj")
        data = {"files": [{"size": 50, "path": keep + "/data.bin"}],
                "folder_duplicates": [{"size": 60, "path": keep, "keep": True, "group": 0},
                                      {"size": 60, "path": spare, "keep": False, "group": 0}]}
        p = plan(1000, candidates(data))
        chosen = {x for s in p["steps"] for x in s["selected"]}
        self.assertFalse({spare, keep + "/data.bin"} <= chosen, chosen)

    def test_from_saved_results_in_a_temp_folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        with mock.patch.object(history, "CACHE_DIR", folder), \
                mock.patch.object(history, "LAST_SCAN", folder / "last_scan.json"):
            spare, kept = str(H / "Documents/a.zip"), str(H / "Downloads/a.zip")
            history.save_last_scan({"time": "2026-12-18T13:04:36", "files": [], "cache": []})
            history.remember_duplicates("duplicates", [
                {"size": 5, "path": spare, "keep": False, "group": 0, "kind": "archive"},
                {"size": 5, "path": kept, "keep": True, "group": 0, "kind": "archive"}])
            got = candidates(history.load_last_scan())
        self.assertEqual([(x["path"], x["source"]) for x in got], [(spare, "duplicate")])

    def test_outside_home_and_never_are_dropped(self):
        data = {"cache": [], "files": [{"size": 1, "path": "/private/var/x.bin"},
                                       {"size": 1, "path": str(H / "Library/Keychains/login.keychain-db")}]}
        self.assertEqual(candidates(data), [])


if __name__ == "__main__":
    unittest.main()
