"""ตรวจว่าแถวไฟล์ใหญ่ที่ API ส่งออกมีระดับความเสี่ยงและคำอธิบายจากสมุด (ทั้งสองภาษา ให้หน้าเว็บสลับภาษาได้ทันที)

ใช้ผลสแกนปลอม จึงไม่สแกนดิสก์จริง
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

    def test_unknown_file_has_review_risk_and_no_explanation(self):
        row = self.last_scan()[1]
        self.assertEqual(row["risk"], "review")
        self.assertIsNone(row["explain"])


if __name__ == "__main__":
    unittest.main()
