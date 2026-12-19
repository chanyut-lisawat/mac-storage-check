"""ตรวจการย้ายกลับจากถังขยะ: restore(ids) คืนผลรายตัว และไม่ให้รายการที่ล้มเหลวขวางรายการอื่น

ใช้ home ถังขยะ และไฟล์ประวัติชั่วคราว ถังขยะจำลองย้ายไฟล์เข้าโฟลเดอร์ชั่วคราวจริง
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


class Restore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.realpath(tmp.name)
        self.root = root
        self.home = os.path.join(root, "home")
        self.bin = os.path.join(root, "Trash")
        self.log = Path(root, "trash_log.json")
        os.makedirs(self.home)
        os.makedirs(self.bin)
        for p in (mock.patch.object(safety, "HOME", Path(self.home)),
                  mock.patch.object(safety, "trash", FakeTrash(self.bin)),
                  mock.patch.object(safety, "TRASH_DIRS", (self.bin,)),
                  mock.patch.object(ledger, "LOG_FILE", self.log)):
            p.start()
            self.addCleanup(p.stop)

    def make(self, rel, text="content"):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        Path(p).write_text(text)
        return p

    def trash(self, paths):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(safety.move_to_trash(paths, "large"))
        return ledger.batches()[0]

    def restore(self, ids):
        with contextlib.redirect_stdout(io.StringIO()):
            return safety.restore(ids)

    def test_whole_batch_goes_back_with_its_content(self):
        a, b = self.make("docs/a.txt", "A"), self.make("docs/b.txt", "B")
        batch = self.trash([a, b])
        got = self.restore([batch["id"]])
        self.assertEqual(set(got.values()), {"restored"})
        self.assertEqual((Path(a).read_text(), Path(b).read_text()), ("A", "B"))
        self.assertEqual([i["state"] for i in ledger.batches()[0]["items"]], ["restored", "restored"])

    def test_single_item_by_id(self):
        a, b = self.make("a.txt"), self.make("b.txt")
        batch = self.trash([a, b])
        first = batch["items"][0]["id"]
        self.assertEqual(self.restore([first]), {first: "restored"})
        self.assertTrue(os.path.exists(a))
        self.assertFalse(os.path.exists(b))

    def test_existing_destination_is_never_overwritten(self):
        a = self.make("a.txt", "old")
        item = self.trash([a])["items"][0]
        Path(a).write_text("new file the user made since")
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "destination_exists"})
        self.assertEqual(Path(a).read_text(), "new file the user made since")
        self.assertTrue(os.path.exists(item["trashed"]))

    def test_item_gone_from_trash(self):
        item = self.trash([self.make("a.txt")])["items"][0]
        os.unlink(item["trashed"])
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "missing_in_trash"})

    def edit_log(self, **changes):
        data = json.loads(self.log.read_text(encoding="utf-8"))
        data["batches"][-1]["items"][0].update(changes)
        self.log.write_text(json.dumps(data), encoding="utf-8")

    def test_log_edited_to_point_outside_home_is_refused(self):
        item = self.trash([self.make("a.txt")])["items"][0]
        outside = os.path.join(self.root, "outside.txt")
        self.edit_log(original=outside)
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "refused"})
        self.assertFalse(os.path.exists(outside))

    def test_log_edited_to_take_a_file_from_outside_the_trash_is_refused(self):
        item = self.trash([self.make("a.txt")])["items"][0]
        elsewhere = self.make("elsewhere/secret.txt")
        self.edit_log(trashed=elsewhere)
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "refused"})
        self.assertTrue(os.path.exists(elsewhere))

    def test_never_destination_is_refused(self):
        item = self.trash([self.make("a.txt")])["items"][0]
        self.edit_log(original=os.path.join(self.home, "Library/Keychains/login.keychain-db"))
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "refused"})

    def test_missing_parent_folders_are_created(self):
        a = self.make("deep/er/a.txt", "A")
        item = self.trash([a])["items"][0]
        os.rmdir(os.path.join(self.home, "deep/er"))
        os.rmdir(os.path.join(self.home, "deep"))
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "restored"})
        self.assertEqual(Path(a).read_text(), "A")

    def test_failures_do_not_block_the_rest_of_the_batch(self):
        a, b, c = self.make("a.txt"), self.make("b.txt"), self.make("c.txt")
        batch = self.trash([a, b, c])
        ids = [i["id"] for i in batch["items"]]
        os.unlink(batch["items"][0]["trashed"])
        Path(b).write_text("taken")
        got = self.restore([batch["id"]])
        self.assertEqual(got, {ids[0]: "missing_in_trash", ids[1]: "destination_exists", ids[2]: "restored"})
        self.assertTrue(os.path.exists(c))

    def test_cli_dry_run_moves_nothing_and_yes_restores(self):
        set_lang("en")
        self.addCleanup(set_lang, "th")
        a = self.make("a.txt")
        batch = self.trash([a])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ledger.mode_restore([batch["id"]], apply=False)
        self.assertIn(a, out.getvalue())
        self.assertIn("--yes", out.getvalue())
        self.assertFalse(os.path.exists(a))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ledger.mode_restore([batch["id"]], apply=True)
        self.assertTrue(os.path.exists(a))
        self.assertIn("Restored", out.getvalue())
        self.assertIn(a, out.getvalue())

    def test_rename_never_replaces_something_that_appears_after_the_check(self):
        a = self.make("a.txt", "mine")
        item = self.trash([a])["items"][0]
        real_lexists = os.path.lexists

        def appears_late(p):                    # ที่ปลายทางว่างตอนตรวจ แต่มีไฟล์โผล่มาก่อน rename
            result = real_lexists(p)
            if p == a and not result:
                Path(a).write_text("appeared")
            return result

        with mock.patch.object(safety.os.path, "lexists", side_effect=appears_late):
            self.assertEqual(self.restore([item["id"]]), {item["id"]: "destination_exists"})
        self.assertEqual(Path(a).read_text(), "appeared")
        self.assertEqual(Path(item["trashed"]).read_text(), "mine")

    def test_different_file_now_at_the_same_trash_path_is_refused(self):
        a = self.make("a.txt", "old")
        item = self.trash([a])["items"][0]
        os.unlink(item["trashed"])
        Path(item["trashed"]).write_text("someone else")          # ไฟล์อื่นที่ถูกย้ายไปถังขยะทีหลังด้วยชื่อเดียวกัน
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "missing_in_trash"})
        self.assertFalse(os.path.exists(a))

    def test_restored_item_is_not_restored_again_even_if_the_trash_path_is_reused(self):
        a = self.make("a.txt", "old")
        item = self.trash([a])["items"][0]
        self.restore([item["id"]])
        os.rename(a, item["trashed"])                              # สมมติชื่อในถังขยะถูกใช้ซ้ำ
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "missing_in_trash"})

    def test_never_list_is_checked_after_resolving_a_symlinked_parent(self):
        item = self.trash([self.make("a.txt")])["items"][0]
        keychains = os.path.join(self.home, "Library/Keychains")
        os.makedirs(keychains)
        os.symlink(keychains, os.path.join(self.home, "kc"))
        self.edit_log(original=os.path.join(self.home, "kc/x"))
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "refused"})
        self.assertFalse(os.path.exists(os.path.join(keychains, "x")))

    def test_exclusive_rename_on_the_real_file_system(self):
        from storagecheck.platforms import macos
        src = os.path.join(self.root, "folder")
        os.makedirs(os.path.join(src, "inner"))
        empty = os.path.join(self.root, "empty")
        os.makedirs(empty)
        with self.assertRaises(FileExistsError):
            macos.rename_excl(src, empty)                   # rename ปกติจะแทนที่โฟลเดอร์ว่างได้
        self.assertTrue(os.path.isdir(os.path.join(src, "inner")))
        macos.rename_excl(src, os.path.join(self.root, "moved"))
        self.assertTrue(os.path.isdir(os.path.join(self.root, "moved", "inner")))

    def test_unknown_id_is_refused(self):
        self.assertEqual(self.restore(["nope"]), {"nope": "refused"})

    def test_restoring_twice_does_not_move_anything_again(self):
        item = self.trash([self.make("a.txt")])["items"][0]
        self.restore([item["id"]])
        self.assertEqual(self.restore([item["id"]]), {item["id"]: "missing_in_trash"})


if __name__ == "__main__":
    unittest.main()
