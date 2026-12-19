"""ตรวจประวัติการย้ายไปถังขยะ: move_to_trash บันทึกกลุ่มพร้อมแหล่งที่มา ขนาด และตำแหน่งในถังขยะ

ใช้ home และถังขยะชั่วคราว ถังขยะจำลองย้ายไฟล์เข้าโฟลเดอร์ชั่วคราวจริง จึงไม่แตะถังขยะจริง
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
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_trash import FakeTrash
from storagecheck import ledger, safety
from storagecheck.i18n import set_lang


class TempHomeAndTrash(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.realpath(tmp.name)
        self.home = os.path.join(root, "home")
        self.bin = os.path.join(root, "Trash")
        self.log = Path(root, "cache", "trash_log.json")
        os.makedirs(os.path.join(self.home, "a"))
        os.makedirs(self.bin)
        self.fake = FakeTrash(self.bin)
        for p in (mock.patch.object(safety, "HOME", Path(self.home)),
                  mock.patch.object(safety, "trash", self.fake),
                  mock.patch.object(safety, "TRASH_DIRS", (self.bin,)),
                  mock.patch.object(ledger, "LOG_FILE", self.log)):
            p.start()
            self.addCleanup(p.stop)

    def make(self, rel, size=10):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"x" * size)
        return p

    def trash(self, paths, source=None):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ok = safety.move_to_trash(paths) if source is None else safety.move_to_trash(paths, source)
        self.output = out.getvalue()
        return ok


class Record(TempHomeAndTrash):
    def test_batch_with_source_trash_location_and_size(self):
        a = self.make("a/one.bin", 5000)
        folder = os.path.dirname(self.make("a/dir/inner.bin", 9000))
        self.assertTrue(self.trash([a, folder], "large"))
        [batch] = ledger.batches()
        self.assertEqual(batch["source"], "large")
        self.assertEqual([i["original"] for i in batch["items"]], [a, folder])
        self.assertEqual([i["trashed"] for i in batch["items"]],
                         [os.path.join(self.bin, "one.bin"), os.path.join(self.bin, "dir")])
        sizes = [i["size"] for i in batch["items"]]
        self.assertGreaterEqual(sizes[0], 5000)
        self.assertGreaterEqual(sizes[1], 9000)
        self.assertEqual([i["kind"] for i in batch["items"]], ["file", "folder"])
        self.assertEqual(ledger.reclaimed_total(), sum(sizes))

    def test_renamed_duplicate_in_trash_is_recorded(self):
        a, b = self.make("a/same.txt"), self.make("b/same.txt")
        self.trash([a])
        self.trash([b])
        newest, older = ledger.batches()
        self.assertEqual(older["items"][0]["trashed"], os.path.join(self.bin, "same.txt"))
        self.assertEqual(newest["items"][0]["trashed"], os.path.join(self.bin, "same 2.txt"))

    def test_default_source_is_unknown(self):
        self.trash([self.make("a/x")])
        self.assertEqual(ledger.batches()[0]["source"], "unknown")

    def test_failed_move_records_nothing(self):
        a = self.make("a/x")
        with mock.patch.object(safety, "trash", return_value=None):
            self.assertFalse(self.trash([a]))
        self.assertFalse(self.trash([os.path.join(self.home, "missing")]))    # ด่านเดิมปฏิเสธ
        self.assertEqual(ledger.batches(), [])

    def test_keeps_the_latest_200_batches(self):
        with mock.patch.object(ledger, "MAX_BATCHES", 3):
            for i in range(5):
                self.trash([self.make(f"a/f{i}")], "cache")
            got = [b["items"][0]["original"] for b in ledger.batches()]
        self.assertEqual(got, [os.path.join(self.home, f"a/f{i}") for i in (4, 3, 2)])
        self.assertEqual(ledger.MAX_BATCHES, 200)


class Reclaimed(TempHomeAndTrash):
    def restore(self, ids):
        with contextlib.redirect_stdout(io.StringIO()):
            return safety.restore(ids)

    def test_restore_takes_the_size_back_off_once(self):
        a, b = self.make("a/a.bin", 5000), self.make("a/b.bin", 9000)
        self.trash([a], "cache")
        self.trash([b], "cache")
        total = ledger.reclaimed_total()
        first = ledger.batches()[1]["items"][0]
        self.assertEqual(self.restore([first["id"]]), {first["id"]: "restored"})
        self.assertEqual(ledger.reclaimed_total(), total - first["size"])
        self.restore([first["id"]])                                    # ซ้ำ: ไม่หักอีก
        self.assertEqual(ledger.reclaimed_total(), total - first["size"])

    def test_failed_restore_does_not_change_the_total(self):
        a = self.make("a/a.bin", 5000)
        self.trash([a], "cache")
        total = ledger.reclaimed_total()
        item = ledger.batches()[0]["items"][0]
        self.make("a/a.bin", 10)                                       # ที่เดิมมีไฟล์อยู่แล้ว
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "destination_exists"})
        self.assertEqual(ledger.reclaimed_total(), total)

    def test_total_survives_trimming_old_batches(self):
        with mock.patch.object(ledger, "MAX_BATCHES", 2):
            for i in range(4):
                self.trash([self.make(f"a/f{i}", 5000)], "cache")
            self.assertEqual(len(ledger.batches()), 2)
            each = ledger.batches()[0]["items"][0]["size"]
            self.assertEqual(ledger.reclaimed_total(), 4 * each)


class Cli(TempHomeAndTrash):
    def test_trash_log_lists_batches_with_source_and_state(self):
        set_lang("en")
        self.addCleanup(set_lang, "th")
        a = self.make("a/report.pdf", 5000)
        self.trash([a], "cli")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ledger.mode_trash_log()
        text = out.getvalue()
        self.assertIn("1 time", text)
        self.assertIn("command line", text)
        self.assertIn("In the Trash", text)
        self.assertIn(a, text)
        self.assertIn("Reclaimed", text)
        self.assertIn("empty the Trash", text)

    def test_trash_log_shows_the_ids_restore_takes(self):
        a = self.make("a/report.pdf", 5000)
        self.trash([a], "cli")
        batch = ledger.batches()[0]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ledger.mode_trash_log()
        text = out.getvalue()
        self.assertIn(batch["id"], text)
        self.assertIn(batch["items"][0]["id"], text)

    def test_trash_log_when_empty(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ledger.mode_trash_log()
        self.assertTrue(out.getvalue().strip())


class Broken(TempHomeAndTrash):
    def test_corrupt_log_is_kept_aside_and_trashing_still_works(self):
        self.log.parent.mkdir(parents=True)
        self.log.write_text("{not json", encoding="utf-8")
        a = self.make("a/x")
        self.assertTrue(self.trash([a]))
        self.assertFalse(os.path.exists(a))
        self.assertEqual(len(ledger.batches()), 1)
        self.assertEqual(self.log.with_suffix(".bad").read_text(encoding="utf-8"), "{not json")

    def test_valid_json_with_damaged_items_is_treated_as_corrupt(self):
        self.log.parent.mkdir(parents=True)
        bad = {"version": 1, "reclaimed_total": "lots", "batches": [{"id": "x", "items": [{"size": 1}]}]}
        self.log.write_text(json.dumps(bad), encoding="utf-8")
        self.assertEqual(ledger.batches(), [])
        self.assertTrue(self.trash([self.make("a/x")]))
        self.assertEqual(len(ledger.batches()), 1)
        self.assertTrue(self.log.with_suffix(".bad").exists())

    def test_temporary_read_error_does_not_throw_the_log_away(self):
        self.trash([self.make("a/x")])
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("busy")):
            with self.assertRaises(OSError):
                ledger.batches()
        self.assertFalse(self.log.with_suffix(".bad").exists())
        self.assertEqual(len(ledger.batches()), 1)

    def test_unwritable_log_does_not_stop_trashing(self):
        a = self.make("a/x")
        with mock.patch.object(ledger, "_save", side_effect=OSError("disk full")):
            self.assertTrue(self.trash([a]))
        self.assertFalse(os.path.exists(a))
        self.assertIn("disk full", self.output)


class LiveState(TempHomeAndTrash):
    def test_in_trash_back_in_place_and_gone(self):
        a, b, c = self.make("a/1"), self.make("a/2"), self.make("a/3")
        self.trash([a, b, c])
        items = ledger.batches()[0]["items"]
        os.rename(items[1]["trashed"], b)                    # ผู้ใช้ใช้ Put Back ของ Finder เอง
        os.unlink(items[2]["trashed"])                       # ผู้ใช้ล้างถังขยะ
        states = [i["state"] for i in ledger.batches()[0]["items"]]
        self.assertEqual(states, ["in_trash", "back", "gone"])

    def test_log_file_is_versioned_json(self):
        self.trash([self.make("a/1")], "snapshot")
        data = json.loads(self.log.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertNotIn("state", data["batches"][0]["items"][0])          # สถานะสดไม่ถูกเก็บ


if __name__ == "__main__":
    unittest.main()
