"""ตรวจ API ของภาพรวมทั้งดิสก์: งานเบื้องหลัง การยกเลิก และขอบเขต path (วัดเฉพาะโฟลเดอร์ปลอมใน temp)

รัน: python3 -m unittest tests.test_gui_overview
"""

import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gui

from storagecheck import overview

FACTS = {"total": 10**9, "free": 10**8, "used": 9 * 10**8, "data_used": 8 * 10**8, "system_used": 10**8,
         "other_volumes": [], "overhead": 0, "important_free": None}


class OverviewApi(unittest.TestCase):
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
        base = os.path.realpath(tmp.name)
        self.root = os.path.join(base, "data")
        os.makedirs(os.path.join(self.root, "Applications", "sub"))
        for name, n in (("Applications/a", 20000), ("Applications/sub/b", 5000)):
            with open(os.path.join(self.root, name), "wb") as f:
                f.write(os.urandom(n))
        os.symlink(base, os.path.join(self.root, "escape"))
        self.cache = Path(base) / "cache" / "overview.json"
        for p in (mock.patch.object(overview, "DATA_ROOT", self.root),
                  mock.patch.object(overview, "CACHE_FILE", self.cache),
                  mock.patch.object(overview, "disk_facts", return_value=FACTS)):
            p.start()
            self.addCleanup(p.stop)
        overview.reset()
        self.addCleanup(self.wait)
        self.addCleanup(overview.cancel)

    def post(self, route, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", route, body=json.dumps(body or {}), headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        data = json.loads(r.read())
        conn.close()
        return r.status, data

    def wait(self):
        for _ in range(500):
            status = overview.status()
            if status["state"] != "running":
                return status
            time.sleep(0.01)
        self.fail("measurement did not finish")

    def blocking_measure(self):
        """measure ที่ค้างจนกว่าจะปล่อยหรือถูกยกเลิก"""
        release, calls = threading.Event(), []

        def fake(root, on_progress=None, cancel=None):
            calls.append(root)
            while not release.wait(0.01):
                if cancel.is_set():
                    return None
            return {"total": 0, "sizes": {}, "unreadable": []}

        return release, calls, mock.patch.object(overview, "measure", fake)

    def test_start_then_report(self):
        self.assertEqual(self.post("/api/overview_start")[0], 200)
        self.wait()
        status = self.post("/api/overview_status")[1]
        self.assertEqual((status["state"], status["expected"]), ("idle", FACTS["data_used"]))
        self.assertIn("applications", [r["id"] for r in status["report"]["rows"]])
        self.assertEqual(json.loads(self.cache.read_text())["used"], FACTS["used"])

    def test_second_start_while_running_is_ignored(self):
        release, calls, patch = self.blocking_measure()
        with patch:
            self.post("/api/overview_start")
            self.post("/api/overview_start")
            self.assertEqual(self.post("/api/overview_status")[1]["state"], "running")
            release.set()
            self.wait()
        self.assertEqual(len(calls), 1)

    def test_cancel_keeps_the_old_report(self):
        self.post("/api/overview_start")
        old = self.wait()["report"]
        _release, _calls, patch = self.blocking_measure()
        with patch:
            self.post("/api/overview_start")
            self.post("/api/overview_cancel")
            status = self.wait()
        self.assertEqual((status["state"], status["report"]), ("idle", old))

    def test_unreadable_disk_figures_are_an_error(self):
        with mock.patch.object(overview, "disk_facts", return_value=None):
            self.post("/api/overview_start")
            self.assertEqual(self.wait()["state"], "error")

    def test_corrupt_cache_means_never_measured(self):
        self.cache.parent.mkdir(parents=True)
        for text in ("{not json", "[1, 2]"):
            self.cache.write_text(text)
            self.assertIsNone(self.post("/api/overview_status")[1]["report"], text)

    def test_old_shaped_cache_means_never_measured(self):
        self.post("/api/overview_start")
        good = self.wait()["report"]
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        bad = [{"rows": []}, {**good, "rows": [None]}, {**good, "rows": [{"id": "home"}]},
               {k: v for k, v in good.items() if k != "unreadable"}, {**good, "used": "1"}]
        for report in bad:
            overview.reset()
            self.cache.write_text(json.dumps(report))
            self.assertIsNone(self.post("/api/overview_status")[1]["report"], report)

    def test_start_right_after_cancel_runs_a_new_measurement(self):
        release, calls = threading.Event(), []

        def fake(root, on_progress=None, cancel=None):
            calls.append(root)
            if len(calls) == 1:
                release.wait(5)                 # งานเก่ายังไม่ทันรู้ว่าถูกยกเลิก
                return None
            return {"total": 0, "sizes": {}, "unreadable": []}

        with mock.patch.object(overview, "measure", fake):
            self.post("/api/overview_start")
            self.post("/api/overview_cancel")
            self.post("/api/overview_start")
            status = self.wait()
            release.set()
        self.assertEqual(len(calls), 2)
        self.assertEqual(status["state"], "idle")
        self.assertIsNotNone(status["report"])

    def test_drill_after_restart_reuses_saved_sizes(self):
        self.post("/api/overview_start")
        self.wait()
        overview.reset()                        # เหมือนปิดแล้วเปิดแอปใหม่
        with mock.patch.object(overview, "measure", side_effect=AssertionError("walked again")):
            items = self.post("/api/overview_children", {"path": os.path.join(self.root, "Applications")})[1]["items"]
        self.assertGreater({x["name"]: x["size"] for x in items}["sub"], 0)

    def test_a_new_drill_stops_the_previous_walk(self):
        started, first = threading.Event(), []

        def fake(root, on_progress=None, cancel=None):
            if not started.is_set():
                started.set()
                return None if cancel.wait(5) else {"total": 1, "sizes": {}, "unreadable": []}
            return {"total": 1, "sizes": {}, "unreadable": []}

        apps = os.path.join(self.root, "Applications")
        with mock.patch.object(overview, "measure", fake):
            t = threading.Thread(target=lambda: first.append(self.post("/api/overview_children", {"path": apps})))
            t.start()
            self.assertTrue(started.wait(5))
            self.assertEqual(self.post("/api/overview_children", {"path": apps})[0], 200)
            t.join(5)
        self.assertEqual((first[0][0], first[0][1]["code"]), (400, "api.overview.superseded"))

    def test_unreadable_folders_say_so(self):
        locked = os.path.join(self.root, "Applications", "sub")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        inside = self.post("/api/overview_children", {"path": locked})[1]
        self.assertTrue(inside["unreadable"])
        outer = self.post("/api/overview_children", {"path": os.path.dirname(locked)})[1]
        self.assertFalse(outer["unreadable"])
        self.assertEqual({x["name"]: x["unreadable"] for x in outer["items"]}, {"a": False, "sub": True})

    def test_children_with_and_without_a_finished_measurement(self):
        apps = os.path.join(self.root, "Applications")
        live = self.post("/api/overview_children", {"path": apps})[1]
        self.post("/api/overview_start")
        self.wait()
        cached = self.post("/api/overview_children", {"path": apps})[1]
        self.assertEqual(live, cached)
        self.assertEqual([(x["name"], x["is_dir"]) for x in cached["items"]], [("a", False), ("sub", True)])
        self.assertEqual(cached["parent"], self.root)
        self.assertIsNone(self.post("/api/overview_children", {"path": self.root})[1]["parent"])

    def test_children_outside_the_volume_are_refused(self):
        for path in ("/etc", self.root + "/..", os.path.join(self.root, "escape"), self.root + "x", None, 5):
            code, data = self.post("/api/overview_children", {"path": path})
            self.assertEqual((code, data["code"]), (400, "api.overview.not_allowed"), path)

    def test_reveal_and_trash_stay_inside_home(self):
        self.assertFalse(self.post("/api/reveal", {"path": "/Library"})[1]["ok"])
        with mock.patch("storagecheck.platforms.macos.trash") as trash:
            self.assertFalse(self.post("/api/trash", {"paths": ["/Library"]})[1]["ok"])
        trash.assert_not_called()


if __name__ == "__main__":
    unittest.main()
