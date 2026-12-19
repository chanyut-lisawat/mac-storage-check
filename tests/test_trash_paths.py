"""ตรวจว่าการย้ายไปถังขยะคืนตำแหน่งในถังขยะของแต่ละรายการ (เตรียมไว้ให้ประวัติและการย้ายกลับ)

เทสต์ปกติไม่แตะถังขยะจริง เทสต์กับถังขยะจริงรันเมื่อตั้ง STORAGECHECK_REAL_TRASH=1 เท่านั้น
(ใช้ไฟล์ทดลองที่สร้างเอง แล้วย้ายกลับด้วย os.rename)
รัน: python3 -m unittest discover tests
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_trash import FakeTrash
from storagecheck import ledger, safety
from storagecheck.platforms import macos


class ParseOutput(unittest.TestCase):
    """ผลจาก osascript เป็น file URL หนึ่งบรรทัดต่อรายการ"""

    def test_urls_become_paths_in_order(self):
        out = "file:///Users/me/.Trash/a%20b.txt\nfile:///Users/me/.Trash/folder/\n"
        self.assertEqual(macos._trash_paths(out, 2), ["/Users/me/.Trash/a b.txt", "/Users/me/.Trash/folder"])

    def test_renamed_duplicate_and_odd_characters(self):
        out = "file:///Users/me/.Trash/x.txt%2021-13-57-540.txt\nfile:///Users/me/.Trash/%E0%B8%81%0A.txt\n"
        self.assertEqual(macos._trash_paths(out, 2),
                         ["/Users/me/.Trash/x.txt 21-13-57-540.txt", "/Users/me/.Trash/ก\n.txt"])

    def test_wrong_count_or_error_is_a_failure(self):
        self.assertIsNone(macos._trash_paths("file:///Users/me/.Trash/a\n", 2))
        self.assertIsNone(macos._trash_paths("", 1))
        self.assertIsNone(macos._trash_paths("file:///Users/me/.Trash/a\nERR nope\n", 2))


class WithFakeTrash(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.realpath(tmp.name)
        self.home = os.path.join(root, "home")
        self.bin = os.path.join(root, "Trash")
        os.makedirs(os.path.join(self.home, "a"))
        os.makedirs(os.path.join(self.home, "b"))
        os.makedirs(self.bin)
        self.fake = FakeTrash(self.bin)
        for p in (mock.patch.object(safety, "HOME", Path(self.home)), mock.patch.object(safety, "trash", self.fake),
                  mock.patch.object(ledger, "LOG_FILE", Path(root, "trash_log.json"))):     # ห้ามเขียนประวัติจริง
            p.start()
            self.addCleanup(p.stop)

    def make(self, rel, text="x"):
        p = os.path.join(self.home, rel)
        with open(p, "w") as f:
            f.write(text)
        return p

    def test_fake_trash_moves_and_renames_duplicates(self):
        a, b = self.make("a/same.txt", "a"), self.make("b/same.txt", "b")
        got = self.fake([a, b])
        self.assertEqual([os.path.basename(g) for g in got], ["same.txt", "same 2.txt"])
        self.assertEqual([Path(g).read_text() for g in got], ["a", "b"])
        self.assertFalse(os.path.exists(a) or os.path.exists(b))

    def test_move_to_trash_still_answers_true_or_false(self):
        a = self.make("a/one.txt")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIs(safety.move_to_trash([a]), True)
            self.assertIs(safety.move_to_trash([a]), False)        # หายไปแล้ว ด่านเดิมปฏิเสธ

    def test_platform_failure_means_false(self):
        a = self.make("a/one.txt")
        with mock.patch.object(safety, "trash", return_value=None), contextlib.redirect_stdout(io.StringIO()):
            self.assertIs(safety.move_to_trash([a]), False)


@unittest.skipUnless(os.environ.get("STORAGECHECK_REAL_TRASH") == "1", "แตะถังขยะจริง: ตั้ง STORAGECHECK_REAL_TRASH=1")
class RealTrash(unittest.TestCase):
    def test_files_folder_symlinks_and_duplicate_names(self):
        tmp = tempfile.TemporaryDirectory(prefix="scexp-")
        self.addCleanup(tmp.cleanup)
        d = os.path.realpath(tmp.name)
        tag = os.path.basename(d)
        os.makedirs(os.path.join(d, "a"))
        os.makedirs(os.path.join(d, "b"))
        os.makedirs(os.path.join(d, "folder"))
        items = [os.path.join(d, "a", f"{tag}.txt"), os.path.join(d, "b", f"{tag}.txt"),
                 os.path.join(d, "folder"), os.path.join(d, "live"), os.path.join(d, "dangling"),
                 os.path.join(d, "dirlink")]
        target = os.path.join(d, "target.txt")
        for p in (items[0], items[1], target, os.path.join(d, "folder", "x")):
            Path(p).write_text(p)
        os.symlink(target, items[3])
        os.symlink(os.path.join(d, "missing"), items[4])
        target_dir = os.path.join(d, "target_dir")
        os.makedirs(target_dir)
        Path(target_dir, "keep.txt").write_text("keep")
        os.symlink(target_dir, items[5])
        got = macos.trash(items)
        self.assertIsNotNone(got)
        try:
            self.assertEqual(len(got), len(items))
            self.assertNotEqual(got[0], got[1])                     # ชื่อซ้ำถูกตั้งชื่อใหม่
            for src, dst in zip(items, got):
                self.assertFalse(os.path.lexists(src))
                self.assertTrue(os.path.lexists(dst))
            self.assertTrue(os.path.exists(target))                 # ย้ายตัวลิงก์ ไม่แตะปลายทาง
            self.assertTrue(os.path.exists(os.path.join(target_dir, "keep.txt")))   # ลิงก์ไปโฟลเดอร์ก็เช่นกัน
            self.assertTrue(os.path.islink(got[5]))
        finally:
            for src, dst in zip(items, got):
                if os.path.lexists(dst) and not os.path.lexists(src):
                    os.rename(dst, src)
        self.assertTrue(os.path.islink(items[3]) and os.path.islink(items[4]) and os.path.islink(items[5]))
        self.assertEqual(Path(items[1]).read_text(), items[1])


if __name__ == "__main__":
    unittest.main()
