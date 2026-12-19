"""ตรวจว่า /api/trash ไม่ย้ายข้อมูลส่วนตัว (risk personal) ถ้าคำขอไม่ได้ยืนยันเพิ่ม

จำลองการย้ายไปถังขยะและการแก้ผลสแกน จึงไม่มีไฟล์ใดถูกย้ายจริง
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
PERSONAL = str(H / "Library/Application Support/Anki2/User 1/collection.anki2")
ORDINARY = str(H / "Movies/clip.mov")


class TrashPersonal(unittest.TestCase):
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

    def setUp(self):
        # หยุดทีละตัว ไม่ใช้ stopall เพราะจะหยุดการจำลอง PORT ของทั้ง class ไปด้วย
        for name in ("move_to_trash", "clear_index", "prune_last_scan"):
            patcher = mock.patch.object(gui.scan, name, return_value=True)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.moved = self.move_to_trash

    def trash(self, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", "/api/trash", body=json.dumps(body), headers={"Content-Type": "application/json"})
        data = json.loads(conn.getresponse().read())
        conn.close()
        return data

    def test_personal_without_confirmation_is_refused(self):
        r = self.trash({"paths": [ORDINARY, PERSONAL]})
        self.assertFalse(r["ok"])
        self.assertEqual(r["code"], "api.trash.personal_unconfirmed")
        self.moved.assert_not_called()

    def test_folder_holding_personal_data_is_refused_and_listed(self):
        folder = str(H / "Library/Application Support")
        r = self.trash({"paths": [folder]})
        self.assertEqual(r["code"], "api.trash.personal_unconfirmed")
        self.assertEqual(r["personal"], [folder])
        self.moved.assert_not_called()

    def test_personal_with_confirmation_is_moved(self):
        r = self.trash({"paths": [PERSONAL], "confirm_personal": True})
        self.assertTrue(r["ok"])
        self.moved.assert_called_once()

    def test_ordinary_items_need_no_extra_confirmation(self):
        self.assertTrue(self.trash({"paths": [ORDINARY]})["ok"])


if __name__ == "__main__":
    unittest.main()
