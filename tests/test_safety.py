"""ตรวจด่านป้องกันการลบ: ป้ายประเภท รายการห้ามลบ และการปฏิเสธพาธก่อนย้ายไปถังขยะ

ใช้โฟลเดอร์ชั่วคราวแทน home และจำลอง trash() จึงไม่มีการย้ายไฟล์จริง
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

from storagecheck import ledger, safety


class Classify(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(safety.classify("/Users/a/Library/Caches/com.app/x"), "cache")
        self.assertEqual(safety.classify("/Users/a/.cache/pip/x"), "cache")
        self.assertEqual(safety.classify("/Users/a/Library/Logs/app.log"), "cache")
        self.assertEqual(safety.classify("/Users/a/Movies/clip.mov"), "review")
        self.assertEqual(safety.classify("/Users/a/Library/Keychains/login.keychain-db"), "never")

    def test_never_wins_over_cache(self):
        p = "/Users/a/Library/Containers/com.docker.docker/Data/Caches/x"
        self.assertTrue(safety.is_never(p))
        self.assertEqual(safety.classify(p), "never")


class MoveToTrash(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = os.path.realpath(self._tmp.name)
        self.home = os.path.join(root, "home")
        self.outside = os.path.join(root, "outside")
        os.makedirs(os.path.join(self.home, "docs"))
        os.makedirs(self.outside)
        self.inside_file = self._touch(self.home, "docs", "a.txt")
        self.outside_file = self._touch(self.outside, "b.txt")
        patches = [mock.patch.object(safety, "HOME", Path(self.home)),
                   mock.patch.object(safety, "trash", side_effect=lambda paths: [p + ".trashed" for p in paths]),
                   mock.patch.object(ledger, "LOG_FILE", Path(root, "trash_log.json"))]     # ห้ามเขียนประวัติจริง
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)

    @staticmethod
    def _touch(*parts):
        p = os.path.join(*parts)
        Path(p).write_text("x")
        return p

    def move(self, paths):
        with contextlib.redirect_stdout(io.StringIO()):
            return safety.move_to_trash(paths)

    def test_accepts_file_inside_home(self):
        self.assertTrue(self.move([self.inside_file]))
        safety.trash.assert_called_once_with([self.inside_file])

    def test_empty_list_is_a_no_op(self):
        self.assertTrue(self.move([]))
        safety.trash.assert_not_called()

    def test_refuses_outside_home(self):
        self.assertFalse(self.move([self.outside_file]))
        safety.trash.assert_not_called()

    def test_refuses_dotdot_escape(self):
        sneaky = os.path.join(self.home, "docs", "..", "..", "outside", "b.txt")
        self.assertFalse(self.move([sneaky]))
        safety.trash.assert_not_called()

    def test_refuses_home_itself(self):
        self.assertFalse(self.move([self.home]))
        self.assertFalse(self.move([self.home + os.sep]))
        safety.trash.assert_not_called()

    def test_refuses_sibling_with_same_prefix(self):
        sibling = self.home + "-evil"
        os.makedirs(sibling)
        f = self._touch(sibling, "c.txt")
        self.assertFalse(self.move([f]))
        safety.trash.assert_not_called()

    def test_refuses_path_through_symlinked_parent_outside_home(self):
        link = os.path.join(self.home, "link_out")
        os.symlink(self.outside, link)
        self.assertFalse(self.move([os.path.join(link, "b.txt")]))
        safety.trash.assert_not_called()

    def test_symlink_itself_inside_home_is_allowed(self):
        link = os.path.join(self.home, "link_out")
        os.symlink(self.outside, link)
        self.assertTrue(self.move([link]))      # ย้ายตัวลิงก์ ไม่ได้แตะปลายทาง

    def test_refuses_missing_file(self):
        self.assertFalse(self.move([os.path.join(self.home, "nope.txt")]))
        safety.trash.assert_not_called()

    def test_refuses_never_list(self):
        d = os.path.join(self.home, "Library", "Keychains")
        os.makedirs(d)
        f = self._touch(d, "login.keychain-db")
        self.assertFalse(self.move([f]))
        safety.trash.assert_not_called()

    def test_one_bad_path_refuses_the_whole_batch(self):
        self.assertFalse(self.move([self.inside_file, self.outside_file]))
        safety.trash.assert_not_called()


if __name__ == "__main__":
    unittest.main()
