"""ตรวจว่าแถวไฟล์ใหญ่ที่ API ส่งออกมีระดับความเสี่ยงและคำอธิบายจากสมุด (ทั้งสองภาษา ให้หน้าเว็บสลับภาษาได้ทันที)

ใช้ผลสแกนปลอม จึงไม่สแกนดิสก์จริง
รัน: python3 -m unittest discover tests
"""

import http.client
import json
import plistlib
import sys
import tempfile
import threading
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gui

H = gui.scan.HOME
AERIAL = str(H / "Library/Application Support/com.apple.wallpaper/aerials/videos/ABC.mov")
UNKNOWN = str(H / "Movies/clip.mov")


class LargeFileRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = gui.ThreadingHTTPServer(("127.0.0.1", 0), gui.Handler)
        cls.port = cls.server.server_address[1]
        cls.patches = [mock.patch.object(gui, "PORT", cls.port)]
        for p in cls.patches:
            p.start()
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        for p in cls.patches:
            p.stop()

    def post(self, route):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", route, body="{}", headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        data = json.loads(r.read())
        conn.close()
        return data

    def last_scan(self):
        saved = {"time": "2026-12-18T13:04:36", "folders": [], "cache": [],
                 "files": [{"size": 1, "path": AERIAL, "category": "review", "locked": False,
                            "kind": "video", "last_access": None},
                           {"size": 1, "path": UNKNOWN, "category": "review", "locked": False,
                            "kind": "video", "last_access": None}]}
        with mock.patch.object(gui.scan, "load_last_scan", return_value=saved):
            return self.post("/api/last")["files"]

    def test_known_file_has_risk_and_explanation_in_both_languages(self):
        row = self.last_scan()[0]
        self.assertEqual(row["risk"], "regenerates")
        self.assertEqual(row["explain"]["app"], "macOS")
        self.assertTrue(row["explain"]["text"]["th"]["what"])
        self.assertTrue(row["explain"]["text"]["en"]["loss"])
        self.assertFalse(row["explain"]["app_missing"])

    def test_newly_installed_app_shows_up_on_the_next_request(self):
        apps = tempfile.TemporaryDirectory()
        self.addCleanup(apps.cleanup)
        derived = str(H / "Library/Developer/Xcode/DerivedData/App-abc")
        saved = {"time": "2026-12-18T13:04:36", "folders": [], "cache": [],
                 "files": [{"size": 1, "path": derived, "category": "review", "locked": False,
                            "kind": "other", "last_access": None}]}
        with mock.patch.object(gui.scan, "load_last_scan", return_value=saved), \
                mock.patch("storagecheck.safety.APP_DIRS", (Path(apps.name),)):
            self.assertTrue(self.post("/api/last")["files"][0]["explain"]["app_missing"])
            contents = Path(apps.name) / "Xcode.app" / "Contents"
            contents.mkdir(parents=True)
            with open(contents / "Info.plist", "wb") as f:
                plistlib.dump({"CFBundleIdentifier": "com.apple.dt.Xcode"}, f)
            self.assertFalse(self.post("/api/last")["files"][0]["explain"]["app_missing"])

    def test_unknown_file_has_review_risk_and_no_explanation(self):
        row = self.last_scan()[1]
        self.assertEqual(row["risk"], "review")
        self.assertIsNone(row["explain"])

    def assert_rows_explained(self, rows):
        self.assertTrue(rows)
        for row in rows:
            self.assertIn("risk", row, row["path"])
            self.assertIn("explain", row, row["path"])

    def test_cache_and_folder_rows_from_last_scan(self):
        saved = {"time": "2026-12-18T13:04:36", "files": [],
                 "folders": [{"size": 1, "name": "Library/Application Support",
                              "path": str(H / "Library/Application Support")}],
                 "cache": [{"size": 1, "path": str(H / "Library/Caches/com.some.app"), "category": "cache",
                            "locked": False, "kind": "other", "last_access": None}]}
        with mock.patch.object(gui.scan, "load_last_scan", return_value=saved):
            d = self.post("/api/last")
        self.assert_rows_explained(d["cache"])
        self.assert_rows_explained(d["folders"])
        self.assertEqual(d["cache"][0]["risk"], "regenerates")

    def test_duplicate_rows(self):
        a, b = str(H / "Movies/a.mov"), str(H / "Movies/b.mov")
        with mock.patch.object(gui.scan, "cached_rows", return_value=[]), \
             mock.patch.object(gui.scan, "find_duplicates", return_value=[(1, [a, b])]), \
             mock.patch.object(gui.scan, "find_folder_duplicates", return_value=[(1, [a, b], a)]), \
             mock.patch.object(gui.scan, "keeper", return_value=a), \
             mock.patch.object(gui.scan, "remember_duplicates"):      # ห้ามเขียนผลปลอมลงผลสแกนจริง
            self.assert_rows_explained(self.post("/api/duplicates")["items"])
            self.assert_rows_explained(self.post("/api/folder_duplicates")["items"])

    def test_browse_rows(self):
        with mock.patch.object(gui.scan, "dir_sizes", return_value={}):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            body = json.dumps({"path": str(H / "Library")})
            conn.request("POST", "/api/children", body=body, headers={"Content-Type": "application/json"})
            d = json.loads(conn.getresponse().read())
            conn.close()
        self.assert_rows_explained(d["items"])


if __name__ == "__main__":
    unittest.main()
