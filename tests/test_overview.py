"""ตรวจการวัดทั้ง volume และการจัดหมวด ด้วยโครงโฟลเดอร์ปลอมใน temp

รัน: python3 -m unittest tests.test_overview
"""

import os
import sys
import tempfile
import threading
import types
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import overview
from storagecheck.platforms import disk_bytes


def write(path, n=8192):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(n))
    return disk_bytes(os.lstat(path))


class Measure(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)

    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def test_counts_each_file_once_and_sums_per_folder(self):
        a = write(self.p("d", "a"))
        b = write(self.p("d", "sub", "b"), 20000)
        os.link(self.p("d", "a"), self.p("d", "hard"))
        os.symlink(self.p("d", "sub"), self.p("link"))
        r = overview.measure(self.root)
        self.assertEqual(r["total"], a + b)
        self.assertEqual(r["sizes"][self.root], a + b)
        self.assertEqual(r["sizes"][self.p("d", "sub")], b)
        self.assertEqual(r["unreadable"], [])

    def test_counts_folders_the_file_scan_skips(self):
        n = write(self.p("node_modules", "x")) + write(self.p(".git", "y"))
        self.assertEqual(overview.measure(self.root)["total"], n)

    def test_unreadable_folder_is_listed(self):
        write(self.p("locked", "x"))
        os.chmod(self.p("locked"), 0)
        self.addCleanup(os.chmod, self.p("locked"), 0o700)
        r = overview.measure(self.root)
        self.assertEqual(r["unreadable"], [self.p("locked")])
        self.assertEqual(r["total"], 0)

    def test_other_volume_is_not_entered(self):
        write(self.p("Volumes", "External", "big"))
        real = overview._stat

        def fake(entry):
            st = real(entry)
            if entry.name == "External":
                return types.SimpleNamespace(st_mode=st.st_mode, st_dev=st.st_dev + 1, st_flags=0)
            return st

        with mock.patch.object(overview, "_stat", fake):
            self.assertEqual(overview.measure(self.root)["total"], 0)

    def test_dataless_folder_is_not_entered(self):
        write(self.p("cloud", "x"))
        ino = os.lstat(self.p("cloud")).st_ino
        with mock.patch.object(overview, "is_dataless", lambda st: st.st_ino == ino):
            self.assertEqual(overview.measure(self.root)["total"], 0)

    def test_file_that_vanishes_is_skipped(self):
        kept = write(self.p("kept"))
        write(self.p("gone"))
        real = overview._stat

        def fake(entry):
            if entry.name == "gone":
                raise FileNotFoundError
            return real(entry)

        with mock.patch.object(overview, "_stat", fake):
            r = overview.measure(self.root)
        self.assertEqual((r["total"], r["unreadable"]), (kept, []))

    def test_cancel(self):
        cancel = threading.Event()
        cancel.set()
        self.assertIsNone(overview.measure(self.root, cancel=cancel))


class Build(unittest.TestCase):
    ROOT, HOME = "/data", "/Users/me"

    def facts(self, data_used):
        return {"total": 2000, "free": 2000 - data_used - 200, "used": data_used + 200, "data_used": data_used,
                "system_used": 150, "other_volumes": [{"name": "Update", "size": 10}], "overhead": 40,
                "important_free": 900}

    def measured(self):
        sizes = {"/data": 500, "/data/Users": 300, "/data/Users/me": 250, "/data/Applications": 100,
                 "/data/Library": 60, "/data/private": 20, "/data/opt": 5}
        return {"total": 500, "sizes": sizes, "unreadable": [f"/data/x{i}" for i in range(150)]}

    def rows(self, report):
        return {r["id"]: r for r in report["rows"]}

    def test_rows_add_up_to_used(self):
        r = overview.build(self.facts(600), self.measured(), self.ROOT, self.HOME)
        self.assertEqual(sum(x["size"] for x in r["rows"]), r["used"])
        rows = self.rows(r)
        self.assertEqual({k: v["size"] for k, v in rows.items()},
                         {"home": 250, "users": 50, "applications": 100, "library": 60, "private": 20, "opt": 5,
                          "other_data": 15, "system": 150, "volume": 10, "overhead": 40, "invisible": 100})
        self.assertEqual(rows["home"]["path"], "/data/Users/me")
        self.assertEqual(rows["volume"]["name"], "Update")
        self.assertIsNone(rows["system"]["path"])
        self.assertIsNone(rows["invisible"]["path"])
        self.assertFalse(r["exceeded"])
        self.assertEqual((r["unreadable_count"], len(r["unreadable"])), (150, 100))
        self.assertEqual(r["command"], "sudo du -xhd3 /System/Volumes/Data 2>/dev/null | sort -rh | head -30")
        self.assertEqual(r["important_free"], 900)

    def test_measuring_more_than_used_is_flagged(self):
        r = overview.build(self.facts(450), self.measured(), self.ROOT, self.HOME)
        self.assertEqual(self.rows(r)["invisible"]["size"], 0)
        self.assertTrue(r["exceeded"])


if __name__ == "__main__":
    unittest.main()
