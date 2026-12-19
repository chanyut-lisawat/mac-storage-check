"""ตรวจการหาไฟล์ซ้ำ โฟลเดอร์ซ้ำ การเลือกฉบับที่เก็บไว้ และการตัดรายการออกจากผลสแกนล่าสุด

ใช้โฟลเดอร์ชั่วคราวแทน home และแคช hash จึงไม่แตะไฟล์ของผู้ใช้
รัน: python3 -m unittest discover tests
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import duplicates, hashing, history


def rows_for(root):
    """ดัชนีไฟล์รูปแบบเดียวกับ walk.file_rows แต่เดินเฉพาะโฟลเดอร์ทดสอบ"""
    out = []
    for dirpath, _, names in os.walk(root):
        for n in names:
            p = os.path.join(dirpath, n)
            st = os.lstat(p)
            out.append((p, st.st_size, st.st_blocks * 512, st.st_atime, st.st_mtime, st.st_dev, st.st_ino))
    return out


class TempHome(unittest.TestCase):
    """home ชั่วคราว เกณฑ์ไฟล์ซ้ำ 1 ไบต์ และแคช hash ในโฟลเดอร์ชั่วคราว"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = os.path.realpath(self._tmp.name)
        self.home = os.path.join(root, "home")
        cache = Path(root) / "cache"
        os.makedirs(self.home)
        patches = [
            mock.patch.object(duplicates, "HOME", Path(self.home)),
            mock.patch.object(duplicates, "dup_min_size", return_value=1),
            mock.patch.object(duplicates, "excluded_dirs", return_value=set()),
            mock.patch.object(hashing, "CACHE_DIR", cache),
            mock.patch.object(hashing, "HASH_CACHE_FILE", cache / "hash_cache.json"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def write(self, rel, data, mtime=None):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        Path(p).write_bytes(data)
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p

    def quiet(self, fn, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return fn(*args)


class FindDuplicates(TempHome):
    def test_groups_identical_files_only(self):
        a = self.write("a/one.bin", b"same content" * 100)
        b = self.write("b/two.bin", b"same content" * 100)
        self.write("c/diff.bin", b"diff content" * 100)       # ขนาดเท่ากันแต่เนื้อหาต่าง
        self.write("d/other.bin", b"x" * 10)
        groups = self.quiet(duplicates.find_duplicates, None, rows_for(self.home))
        self.assertEqual(groups, [(1200, sorted([a, b]))])

    def test_same_head_different_tail_is_not_duplicate(self):
        head = b"h" * hashing.HASH_HEAD
        self.write("a.bin", head + b"tail-1")
        self.write("b.bin", head + b"tail-2")
        self.assertEqual(self.quiet(duplicates.find_duplicates, None, rows_for(self.home)), [])

    def test_hard_links_are_not_duplicates(self):
        a = self.write("a.bin", b"data" * 50)
        os.link(a, os.path.join(self.home, "a-link.bin"))
        self.assertEqual(self.quiet(duplicates.find_duplicates, None, rows_for(self.home)), [])

    def test_below_threshold_is_ignored(self):
        self.write("a.bin", b"data" * 50)
        self.write("b.bin", b"data" * 50)
        with mock.patch.object(duplicates, "dup_min_size", return_value=10_000):
            self.assertEqual(self.quiet(duplicates.find_duplicates, None, rows_for(self.home)), [])

    def test_records_atime_before_hashing(self):
        a = self.write("a.bin", b"data" * 50)
        self.write("b.bin", b"data" * 50)
        atimes = {}
        self.quiet(duplicates.find_duplicates, atimes, rows_for(self.home))
        self.assertIn(a, atimes)


class Keeper(TempHome):
    def test_keeps_most_recently_modified(self):
        old = self.write("old.bin", b"x", mtime=1_000_000)
        new = self.write("new.bin", b"x", mtime=2_000_000)
        self.assertEqual(duplicates.keeper([old, new]), new)

    def test_missing_file_does_not_crash(self):
        kept = self.write("kept.bin", b"x", mtime=1_000_000)
        gone = os.path.join(self.home, "gone.bin")
        self.assertEqual(duplicates.keeper([gone, kept]), kept)


class FindFolderDuplicates(TempHome):
    def make_album(self, name, mtime):
        self.write(f"{name}/photo1.jpg", b"p1" * 100, mtime)
        self.write(f"{name}/sub/photo2.jpg", b"p2" * 100, mtime)
        return os.path.join(self.home, name)

    def test_finds_top_level_duplicate_folders_and_keeps_newest(self):
        old = self.make_album("Backup/Album", 1_000_000)
        new = self.make_album("Album", 2_000_000)
        groups = self.quiet(duplicates.find_folder_duplicates, rows_for(self.home))
        # มีแค่กลุ่มระดับบนสุด ไม่รายงาน Album/sub ซ้ำกับ Backup/Album/sub
        self.assertEqual(len(groups), 1)
        size, paths, keep = groups[0]
        self.assertEqual(paths, sorted([old, new]))
        self.assertEqual(keep, new)
        self.assertEqual(size, 400)

    def test_different_content_is_not_duplicate(self):
        self.make_album("A", 1_000_000)
        self.write("B/photo1.jpg", b"p1" * 100)
        self.write("B/sub/photo2.jpg", b"zz" * 100)          # ชื่อและขนาดตรง แต่เนื้อหาต่าง
        self.assertEqual(self.quiet(duplicates.find_folder_duplicates, rows_for(self.home)), [])

    def test_folder_with_never_item_is_skipped(self):
        self.write("A/Keychains/k.db", b"k" * 100)
        self.write("B/Keychains/k.db", b"k" * 100)
        with mock.patch.object(duplicates, "is_never", side_effect=lambda p: "/Keychains/" in p + "/"):
            self.assertEqual(self.quiet(duplicates.find_folder_duplicates, rows_for(self.home)), [])


class ReportAndApply(TempHome):
    def test_dry_run_moves_nothing_and_apply_skips_keeper(self):
        groups = [(10, ["/h/a", "/h/b", "/h/c"], "/h/b")]
        with mock.patch.object(duplicates, "move_to_trash", return_value=True) as move:
            self.quiet(duplicates._report_and_apply, groups, duplicates.DUP_KEYS, False)
            move.assert_not_called()
            self.quiet(duplicates._report_and_apply, groups, duplicates.FOLDER_DUP_KEYS, True)
            move.assert_called_once_with(["/h/a", "/h/c"], "cli")


class PruneLastScan(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        cache = Path(self._tmp.name)
        self.file = cache / "last_scan.json"
        for p in (mock.patch.object(history, "CACHE_DIR", cache), mock.patch.object(history, "LAST_SCAN", self.file)):
            p.start()
            self.addCleanup(p.stop)

    def test_removes_trashed_paths_and_keeps_the_rest(self):
        history.save_last_scan({
            "time": "2026-01-01T00:00:00",
            "files": [{"path": "/h/a", "size": 1}, {"path": "/h/b", "size": 2}],
            "cache": [{"path": "/h/c", "size": 3}],
            "folders": [{"path": "/h/a", "size": 9}],
        })
        history.prune_last_scan(["/h/a", "/h/c"])
        data = json.loads(self.file.read_text(encoding="utf-8"))
        self.assertEqual([x["path"] for x in data["files"]], ["/h/b"])
        self.assertEqual(data["cache"], [])
        self.assertEqual(len(data["folders"]), 1)       # ขนาดโฟลเดอร์ไม่ถูกแก้ ต้องสแกนใหม่
        self.assertFalse(self.file.with_suffix(".tmp").exists())

    def test_duplicate_results_are_kept_with_the_scan_and_pruned_too(self):
        history.save_last_scan({"time": "2026-01-01T00:00:00", "files": [], "cache": []})
        rows = [{"path": "/h/a", "size": 1, "keep": True, "group": 0, "kind": "other"},
                {"path": "/h/b", "size": 1, "keep": False, "group": 0, "kind": "other"}]
        history.remember_duplicates("duplicates", rows)
        history.prune_last_scan(["/h/b"])
        data = history.load_last_scan()
        self.assertEqual(data["duplicates"], [{"path": "/h/a", "size": 1, "keep": True, "group": 0}])

    def test_real_reclaim_of_apfs_clones_is_kept_for_the_plan(self):
        history.save_last_scan({"time": "2026-01-01T00:00:00", "files": [], "cache": []})
        rows = [{"path": "/h/a", "size": 9, "keep": True, "group": 0},
                {"path": "/h/b", "size": 9, "keep": False, "group": 0, "reclaim": 0, "shared": True}]
        history.remember_duplicates("duplicates", rows)
        self.assertEqual(history.load_last_scan()["duplicates"],
                         [{"path": "/h/a", "size": 9, "keep": True, "group": 0},
                          {"path": "/h/b", "size": 9, "keep": False, "group": 0, "reclaim": 0, "shared": True}])

    def test_duplicate_results_without_a_saved_scan_are_not_saved(self):
        history.remember_duplicates("folder_duplicates", [{"path": "/h/a", "size": 1, "keep": True, "group": 0}])
        self.assertFalse(self.file.exists())

    def test_no_saved_scan_is_a_no_op(self):
        history.prune_last_scan(["/h/a"])
        self.assertFalse(self.file.exists())


if __name__ == "__main__":
    unittest.main()
