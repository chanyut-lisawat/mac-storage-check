"""ตรวจคำสั่ง CLI plan <ขนาด>: แสดงแผนอย่างเดียว หรือย้ายที่แผนเลือกไปถังขยะเมื่อใส่ --yes

ใช้ home ถังขยะ ผลสแกน และไฟล์ประวัติชั่วคราว ถังขยะจำลองย้ายไฟล์เข้าโฟลเดอร์ชั่วคราวจริง
รัน: python3 -m unittest discover tests
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_trash import FakeTrash
from storagecheck import cli, history, ledger, plan_cli as plan, safety
from storagecheck.i18n import set_lang

GIB = 1024 ** 3


class ParseSize(unittest.TestCase):
    def test_gb_and_mb_in_the_cli_unit(self):
        self.assertEqual(plan.parse_size("20GB"), 20 * GIB)
        self.assertEqual(plan.parse_size("1.5 gb"), int(1.5 * GIB))
        self.assertEqual(plan.parse_size("500MB"), 500 * 1024 ** 2)
        self.assertEqual(plan.parse_size("20"), 20 * GIB)

    def test_bad_sizes(self):
        for bad in ("", "abc", "20TB", "-5GB", "0GB", "nan", "inf", "1e400GB", "5 G B"):
            self.assertIsNone(plan.parse_size(bad), bad)


class PlanCli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.realpath(tmp.name)
        self.home = os.path.join(root, "home")
        self.bin = os.path.join(root, "Trash")
        os.makedirs(self.home)
        os.makedirs(self.bin)
        self.a, self.b = self.make("a.bin", 5000), self.make("b.bin", 7000)
        self.scan = {"time": datetime.now().isoformat(timespec="seconds"), "cache": [],
                     "files": [{"path": self.a, "size": 3 * GIB}, {"path": self.b, "size": 2 * GIB}]}
        self.pruned = mock.Mock()
        for p in (mock.patch.object(safety, "HOME", Path(self.home)),
                  mock.patch.object(safety, "trash", FakeTrash(self.bin)),
                  mock.patch.object(ledger, "LOG_FILE", Path(root, "trash_log.json")),
                  mock.patch.object(history, "load_last_scan", lambda: self.scan),
                  mock.patch.object(history, "prune_last_scan", self.pruned)):
            p.start()
            self.addCleanup(p.stop)
        set_lang("en")
        self.addCleanup(set_lang, "th")

    def make(self, rel, size):
        p = os.path.join(self.home, rel)
        with open(p, "wb") as f:
            f.write(b"x" * size)
        return p

    def run_plan(self, size, apply):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ok = plan.mode_plan(size, apply)
        return ok, out.getvalue()

    def test_without_yes_only_shows_the_plan(self):
        ok, out = self.run_plan("2GB", apply=False)
        self.assertTrue(ok)
        self.assertIn(self.a, out)
        self.assertIn("--yes", out)
        self.assertTrue(os.path.exists(self.a) and os.path.exists(self.b))
        self.assertEqual(ledger.batches(), [])
        self.pruned.assert_not_called()

    def test_yes_moves_what_the_plan_picked_as_one_plan_batch(self):
        ok, out = self.run_plan("2GB", apply=True)        # 3 GiB ตัวเดียวพอ: แผนเลือกแค่ a
        self.assertTrue(ok)
        self.assertFalse(os.path.exists(self.a))
        self.assertTrue(os.path.exists(self.b))
        [batch] = ledger.batches()
        self.assertEqual(batch["source"], "plan")
        self.assertEqual([i["original"] for i in batch["items"]], [self.a])
        self.pruned.assert_called_once_with([self.a])
        self.assertIn("Free space", out)
        self.assertIn("empty the Trash", out)

    def test_bad_size_does_nothing(self):
        ok, out = self.run_plan("lots", apply=True)
        self.assertFalse(ok)
        self.assertIn("lots", out)
        self.assertTrue(os.path.exists(self.a) and os.path.exists(self.b))
        self.assertEqual(ledger.batches(), [])

    def test_no_scan_yet(self):
        self.scan = None
        ok, out = self.run_plan("2GB", apply=True)
        self.assertFalse(ok)
        self.assertIn("scan", out.lower())

    def test_text_follows_the_language(self):
        _, en = self.run_plan("2GB", apply=False)
        set_lang("th")
        _, th = self.run_plan("2GB", apply=False)
        self.assertNotEqual(en, th)
        self.assertIn("แผน", th)

    def test_yes_refuses_a_stale_scan(self):
        self.scan["time"] = "2020-01-01T00:00:00"
        ok, out = self.run_plan("2GB", apply=True)
        self.assertFalse(ok)
        self.assertTrue(os.path.exists(self.a))
        self.assertEqual(ledger.batches(), [])
        self.assertIn("scan again", out)

    def test_says_so_when_nothing_is_left_after_checking_again(self):
        os.unlink(self.a)
        ok, out = self.run_plan("2GB", apply=True)
        self.assertFalse(ok)
        self.assertIn("Nothing left to move", out)

    def test_points_to_tools_for_irreversible_commands(self):
        _, out = self.run_plan("2GB", apply=False)
        self.assertIn("tools", out)


class Main(unittest.TestCase):
    def run_main(self, argv):
        with mock.patch.object(sys, "argv", ["scan.py", *argv, "--lang", "en"]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                cli.main()
        self.addCleanup(set_lang, "th")
        return e.exception.code

    def test_plan_needs_exactly_one_size(self):
        self.assertEqual(self.run_main(["plan"]), 2)
        self.assertEqual(self.run_main(["plan", "5", "GB"]), 2)

    def test_yes_before_the_size_still_reaches_the_plan(self):
        with mock.patch.object(cli, "mode_plan", return_value=False) as mp:
            self.assertEqual(self.run_main(["plan", "--yes", "5GB"]), 1)
        mp.assert_called_once_with("5GB", True)

    def test_extra_values_are_refused_for_other_modes(self):
        self.assertEqual(self.run_main(["report", "junk"]), 2)


if __name__ == "__main__":
    unittest.main()
