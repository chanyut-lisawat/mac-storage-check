"""ตรวจรูปร่างของ /api/plan: แผนจากผลสแกนล่าสุดที่บันทึกไว้ (ไม่สแกนใหม่) พร้อมคำอธิบายจากสมุด

ใช้ผลสแกนปลอม จึงไม่แตะดิสก์จริง
รัน: python3 -m unittest discover tests
"""

import http.client
import json
import sys
import threading
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gui

H = gui.scan.HOME
GB = 1024 ** 3
AERIAL = str(H / "Library/Application Support/com.apple.wallpaper/aerials/videos/ABC.mov")
CLIP = str(H / "Movies/clip.mov")
SAVED = {"time": "2026-12-18T13:04:36", "folders": [],
         "cache": [],
         "files": [{"size": 2 * GB, "path": AERIAL, "category": "review", "locked": False,
                    "kind": "video", "last_access": None},
                   {"size": 8 * GB, "path": CLIP, "category": "review", "locked": False,
                    "kind": "video", "last_access": None}]}


class PlanApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = gui.ThreadingHTTPServer(("127.0.0.1", 0), gui.Handler)
        cls.port = cls.server.server_address[1]
        cls.patch = mock.patch.object(gui, "PORT", cls.port)
        cls.patch.start()
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.patch.stop()

    def post(self, body, saved=SAVED, route="/api/plan"):
        with mock.patch.object(gui.scan, "load_last_scan", return_value=saved), \
                mock.patch.object(gui.scan, "scan", side_effect=AssertionError("must not rescan")):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            conn.request("POST", route, body=json.dumps(body),
                         headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            data = json.loads(r.read())
            conn.close()
        return r.status, data

    def test_plan_from_last_scan_with_explanations_and_scan_time(self):
        status, p = self.post({"target_bytes": 1 * GB})
        self.assertEqual(status, 200)
        self.assertEqual(p["scan_time"], "2026-12-18T13:04:36")
        self.assertIn("stale", p)

    def test_old_scan_is_flagged_stale_but_still_planned(self):
        _, p = self.post({"target_bytes": 1 * GB}, saved={**SAVED, "time": "2020-01-01T00:00:00"})
        self.assertTrue(p["stale"])
        self.assertEqual(p["stale_days"], 7)
        self.assertEqual(p["selected_total"], 2 * GB)
        self.assertEqual(p["selected_total"], 2 * GB)
        first = p["steps"][0]
        self.assertEqual(first["risk"], "regenerates")
        self.assertEqual(first["selected"], [AERIAL])
        self.assertEqual(first["items"][0]["explain"]["app"], "macOS")
        self.assertEqual(first["items"][0]["source"], "large")
        review = p["steps"][1]
        self.assertEqual(review["selected"], [])
        self.assertIsNone(review["items"][0]["explain"])

    def test_shortfall_when_target_is_too_big(self):
        _, p = self.post({"target_bytes": 100 * GB})
        self.assertEqual(p["selected_total"], 10 * GB)
        self.assertEqual(p["shortfall"], 90 * GB)

    def test_duplicates_from_the_saved_results_join_the_plan(self):
        copy, kept = str(H / "Documents/a.zip"), str(H / "Downloads/a.zip")
        saved = {**SAVED, "duplicates": [{"size": 3 * GB, "path": copy, "keep": False, "group": 0},
                                         {"size": 3 * GB, "path": kept, "keep": True, "group": 0}]}
        _, p = self.post({"target_bytes": 100 * GB}, saved=saved)
        items = {x["path"]: x["source"] for s in p["steps"] for x in s["items"]}
        self.assertEqual(items[copy], "duplicate")
        self.assertNotIn(kept, items)
        self.assertEqual(p["searched"], {"duplicates": True, "folder_duplicates": False})

    def test_finding_duplicates_saves_them_for_the_plan(self):
        a, b = str(H / "Documents/a.zip"), str(H / "Downloads/a.zip")
        with mock.patch.object(gui.scan, "cached_rows", return_value=[]), \
                mock.patch.object(gui.scan, "find_duplicates", return_value=[(5, [a, b])]), \
                mock.patch.object(gui.scan, "keeper", return_value=b), \
                mock.patch.object(gui.scan, "remember_duplicates") as remember:
            self.post({}, route="/api/duplicates")
        key, rows = remember.call_args.args
        self.assertEqual(key, "duplicates")
        self.assertEqual({(x["path"], x["keep"]) for x in rows}, {(a, False), (b, True)})

    def test_no_saved_scan(self):
        _, p = self.post({"target_bytes": GB}, saved=None)
        self.assertEqual(p, {"scanned": False})

    def test_bad_target_is_refused(self):
        for bad in ("20GB", None, [1], True, float("nan"), float("inf")):
            _, p = self.post({"target_bytes": bad})
            self.assertFalse(p["ok"], bad)
            self.assertEqual(p["code"], "api.plan.bad_target")


if __name__ == "__main__":
    unittest.main()
