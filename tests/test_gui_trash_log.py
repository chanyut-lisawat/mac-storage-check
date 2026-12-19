"""ตรวจรูปร่างของ /api/trash_log และการส่งแหล่งที่มาจากหน้าเว็บเข้า move_to_trash

ใช้ไฟล์ประวัติชั่วคราวและจำลองการย้ายไปถังขยะ จึงไม่มีไฟล์ใดถูกย้ายจริง
รัน: python3 -m unittest discover tests
"""

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gui
from storagecheck import ledger


class TrashLogApi(unittest.TestCase):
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
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        patcher = mock.patch.object(ledger, "LOG_FILE", Path(self.root, "trash_log.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, route, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", route, body=json.dumps(body), headers={"Content-Type": "application/json"})
        data = json.loads(conn.getresponse().read())
        conn.close()
        return data

    def test_batches_newest_first_with_live_state_and_total(self):
        in_trash = Path(self.root, "in_trash.txt")
        in_trash.write_text("x")
        ledger.record("cache", [{"original": "/nowhere/a", "trashed": str(in_trash), "size": 4096, "kind": "file"}])
        ledger.record("large", [{"original": "/nowhere/b", "trashed": "/nowhere/trash/b", "size": 8192, "kind": "file"}])
        r = self.post("/api/trash_log", {})
        self.assertEqual([b["source"] for b in r["batches"]], ["large", "cache"])
        self.assertEqual(r["batches"][1]["items"][0]["state"], "in_trash")
        self.assertEqual(r["batches"][0]["items"][0]["state"], "gone")
        self.assertEqual(r["reclaimed_total"], 4096 + 8192)

    def test_empty_log(self):
        self.assertEqual(self.post("/api/trash_log", {}), {"batches": [], "reclaimed_total": 0})

    def test_web_trash_passes_its_source(self):
        with mock.patch.object(gui.scan, "move_to_trash", return_value=True) as move, \
                mock.patch.object(gui.scan, "clear_index"), mock.patch.object(gui.scan, "prune_last_scan"):
            path = str(gui.scan.HOME / "Movies/clip.mov")
            self.post("/api/trash", {"paths": [path], "source": "duplicate"})
            self.assertEqual(move.call_args.args[1], "duplicate")
            self.post("/api/trash", {"paths": [path], "source": "<script>"})
            self.assertEqual(move.call_args.args[1], "unknown")

    def test_reclaimed_total_alone(self):
        with mock.patch.object(gui.ledger, "reclaimed_total", return_value=12345):
            self.assertEqual(self.post("/api/reclaimed", {}), {"reclaimed_total": 12345})

    def test_restore_returns_each_result_and_clears_the_index(self):
        with mock.patch.object(gui.scan, "restore", return_value={"b-0": "restored", "b-1": "destination_exists"}) as rs, \
                mock.patch.object(gui.scan, "clear_index") as clear:
            r = self.post("/api/restore", {"ids": ["b"]})
        rs.assert_called_once_with(["b"])
        clear.assert_called_once()
        self.assertEqual(r["results"], {"b-0": "restored", "b-1": "destination_exists"})
        self.assertEqual(r["restored"], 1)

    def test_restore_needs_a_list_of_ids(self):
        for bad in (None, "b", [1], []):
            r = self.post("/api/restore", {"ids": bad})
            self.assertEqual(r["code"], "api.restore.none_selected", bad)

    def test_snapshot_delete_is_recorded_as_snapshot(self):
        with mock.patch.object(gui.scan, "list_snapshots", return_value=[{"name": "s.json"}]), \
                mock.patch.object(gui.scan, "move_to_trash", return_value=True) as move:
            self.post("/api/snapshot_delete", {"snapshot": "s.json"})
        self.assertEqual(move.call_args.args[1], "snapshot")


if __name__ == "__main__":
    unittest.main()
