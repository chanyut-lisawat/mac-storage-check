"""พื้นที่ที่คืนได้จริงเมื่อไฟล์เป็น clone ของ APFS (issue #17)

สร้าง clone จริงด้วย `cp -c` ในโฟลเดอร์ชั่วคราว ถ้าโฟลเดอร์นั้นไม่ใช่ APFS (สร้าง clone ไม่ได้) เทสต์ข้ามไป
รัน: python3 -m unittest discover tests
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import clones, duplicates
from storagecheck.i18n import set_lang
from storagecheck.platforms import macos
from storagecheck.plan import candidates, plan

MB = 1024 ** 2


def tr_reclaim(n):
    from storagecheck.i18n import tr
    from storagecheck.util import gb
    return tr("cli.dups_shared", reclaim=gb(n).strip())
SIZE = 2 * MB


def disk(p):
    return os.lstat(p).st_blocks * 512


class CloneLab(unittest.TestCase):
    """โฟลเดอร์ชั่วคราวที่มีไฟล์ต้นฉบับ (orig) ขนาด SIZE"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        src, probe = self.write("probe-src.bin", b"x" * 4096), self.path("probe.bin")
        supported = (subprocess.run(["cp", "-c", src, probe], capture_output=True).returncode == 0
                     and macos.clone_info(probe) is not None)
        for p in (src, probe):
            if os.path.exists(p):
                os.unlink(p)
        if not supported:
            self.skipTest("temporary folder does not support APFS clones")
        self.orig = self.write("orig.bin")

    def path(self, name):
        return os.path.join(self.dir, name)

    def write(self, name, data=None):
        p = self.path(name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(os.urandom(SIZE) if data is None else data)
        return p

    def clone(self, src, name):
        p = self.path(name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        subprocess.run(["cp", "-c", src, p], check=True)
        return p

    def copy(self, src, name):
        p = self.path(name)
        subprocess.run(["cp", src, p], check=True)
        return p


class CloneInfo(CloneLab):
    def test_plain_file_keeps_its_blocks_to_itself(self):
        info = macos.clone_info(self.orig)
        self.assertFalse(info["may_share"])
        self.assertEqual(info["private"], SIZE)

    def test_clone_shares_every_block(self):
        c = self.clone(self.orig, "c.bin")
        info = macos.clone_info(c)
        self.assertTrue(info["shares_all"])
        self.assertEqual(info["private"], 0)
        self.assertEqual(info["refcnt"], 2)
        self.assertEqual(info["clone_id"], macos.clone_info(self.orig)["clone_id"])

    def test_missing_file_gives_none(self):
        self.assertIsNone(macos.clone_info(self.path("nope.bin")))


class Reclaim(CloneLab):
    def test_deleting_clones_while_the_original_stays_frees_nothing(self):
        a, b = self.clone(self.orig, "a.bin"), self.clone(self.orig, "b.bin")
        self.assertEqual(clones.reclaim_split([[a], [b]]), [0, 0])

    def test_edited_clone_frees_only_what_was_changed(self):
        e = self.clone(self.orig, "e.bin")
        with open(e, "r+b") as f:
            f.seek(SIZE // 2)
            f.write(os.urandom(MB // 4))
        self.assertEqual(clones.reclaim_split([[e]]), [MB // 4])

    def test_whole_clone_family_in_the_set_frees_one_copy(self):
        keep = self.copy(self.orig, "keep.bin")           # ฉบับที่เก็บเป็น copy ธรรมดา ไม่แชร์กับกลุ่ม
        b = self.clone(self.orig, "b.bin")
        got = clones.reclaim_split([[self.orig], [b]])
        self.assertEqual(sum(got), disk(self.orig))
        self.assertTrue(os.path.exists(keep))

    def test_plain_copy_frees_its_full_size(self):
        c = self.copy(self.orig, "c.bin")
        self.assertEqual(clones.reclaim_split([[c]]), [disk(c)])

    def test_folder_unit_adds_up_its_files(self):
        a = self.clone(self.orig, "dir/a.bin")
        p = self.write("dir/plain.bin")
        self.assertEqual(clones.reclaim_split([clones.files_under(self.path("dir"))]), [disk(p)])
        self.assertEqual(sorted(clones.files_under(self.path("dir"))), sorted([a, p]))
        self.assertEqual(clones.files_under(self.orig), [self.orig])

    def test_unsupported_file_system_falls_back_to_disk_size(self):
        a = self.clone(self.orig, "a.bin")
        with mock.patch.object(clones, "clone_info", return_value=None):
            self.assertEqual(clones.reclaim_split([[a]]), [disk(a)])

    def test_hard_links_do_not_make_a_clone_family_look_complete(self):
        b = self.clone(self.orig, "b.bin")
        b2 = self.path("b2.bin")
        os.link(b, b2)                  # ชื่อที่สองของไฟล์เดียวกัน: ต้นฉบับยังถือ block ไว้
        self.assertEqual(sum(clones.reclaim_split([[b], [b2]])), 0)

    def test_file_gone_meanwhile_counts_as_nothing(self):
        self.assertEqual(clones.reclaim_split([[self.path("gone.bin")]]), [0])


class Annotate(CloneLab):
    def test_duplicate_rows_get_the_real_reclaim_and_a_shared_flag(self):
        b = self.clone(self.orig, "b.bin")
        plain_keep = self.write("k.bin")
        plain_spare = self.copy(plain_keep, "k2.bin")
        rows = [{"size": SIZE, "path": self.orig, "keep": True, "group": 0},
                {"size": SIZE, "path": b, "keep": False, "group": 0},
                {"size": SIZE, "path": plain_keep, "keep": True, "group": 1},
                {"size": SIZE, "path": plain_spare, "keep": False, "group": 1}]
        out = {r["path"]: r for r in clones.annotate(rows)}
        self.assertEqual(out[b]["reclaim"], 0)
        self.assertTrue(out[b]["shared"])
        self.assertNotIn("reclaim", out[plain_spare])      # ไฟล์ปกติไม่เปลี่ยน
        self.assertNotIn("shared", out[self.orig])         # ฉบับที่เก็บไว้ไม่ถูกลบ ไม่ต้องคำนวณ

    def test_no_single_row_claims_a_clone_family_it_cannot_free_alone(self):
        keep = self.copy(self.orig, "keep.bin")           # ฉบับที่เก็บไว้เป็น copy ธรรมดา
        b, c = self.clone(self.orig, "b.bin"), self.clone(self.orig, "c.bin")
        os.unlink(self.orig)                              # เหลือ b กับ c เป็น clone ของกันและกัน
        rows = [{"size": SIZE, "path": keep, "keep": True, "group": 0},
                {"size": SIZE, "path": b, "keep": False, "group": 0},
                {"size": SIZE, "path": c, "keep": False, "group": 0}]
        out = {r["path"]: r for r in clones.annotate(rows)}
        # ติ๊กแค่ b แล้วย้ายไม่ได้อะไรคืน เพราะ c ยังถือ block ไว้: ทุกแถวต้องไม่สัญญาเกิน
        self.assertEqual((out[b]["reclaim"], out[c]["reclaim"]), (0, 0))

    def test_rows_without_groups_are_counted_one_by_one(self):
        b = self.clone(self.orig, "b.bin")
        out = clones.annotate([{"size": SIZE, "path": b}])
        self.assertEqual(out[0]["reclaim"], 0)
        self.assertTrue(out[0]["shared"])


class FamilyLogic(unittest.TestCase):
    """ตรรกะของกลุ่ม clone โดยจำลอง clone_info จึงรันได้แม้โฟลเดอร์ชั่วคราวไม่ใช่ APFS"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.files = []
        for name in "abc":
            p = os.path.join(tmp.name, name)
            with open(p, "wb") as f:
                f.write(b"x" * 8192)
            self.files.append(p)
        self.info = {}
        patcher = mock.patch.object(clones, "clone_info", lambda p: self.info.get(p))
        patcher.start()
        self.addCleanup(patcher.stop)

    def family(self, paths, refcnt, clone_id=7):
        for p in paths:
            self.info[p] = {"private": 0, "clone_id": clone_id, "may_share": True, "shares_all": True, "refcnt": refcnt}

    def test_complete_family_frees_one_copy(self):
        a, b, _ = self.files
        self.family([a, b], refcnt=2)
        self.assertEqual(sum(clones.reclaim_split([[a], [b]])), disk(a))

    def test_member_outside_the_set_keeps_the_blocks(self):
        a, b, _ = self.files
        self.family([a, b], refcnt=3)
        self.assertEqual(sum(clones.reclaim_split([[a], [b]])), 0)

    def test_unknown_files_keep_their_disk_size(self):
        _, _, c = self.files
        self.assertEqual(clones.reclaim_split([[c]]), [disk(c)])


class TrashLedger(CloneLab):
    """ยอด "คืนพื้นที่ไปแล้ว" ต้องไม่นับ clone ที่ต้นฉบับยังอยู่"""

    def test_trashing_a_clone_adds_only_what_it_frees(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from fake_trash import FakeTrash
        from storagecheck import ledger, safety
        home, trash_dir = self.path("home"), self.path("Trash")
        os.makedirs(home)
        os.makedirs(trash_dir)
        orig = self.write("home/orig.bin")
        b = self.clone(orig, "home/b.bin")
        for p in (mock.patch.object(safety, "HOME", Path(home)),
                  mock.patch.object(safety, "trash", FakeTrash(trash_dir)),
                  mock.patch.object(safety, "TRASH_DIRS", (trash_dir,)),
                  mock.patch.object(ledger, "LOG_FILE", Path(self.path("trash_log.json")))):
            p.start()
            self.addCleanup(p.stop)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(safety.move_to_trash([b], "duplicate"))
        self.assertEqual(ledger.reclaimed_total(), 0)
        self.assertEqual(ledger.batches()[0]["items"][0]["size"], disk(orig))    # ประวัติยังบอกขนาดไฟล์


class PlanUsesRealReclaim(unittest.TestCase):
    def test_clone_does_not_help_reach_the_target(self):
        home = str(Path.home())
        spare, kept, film = (f"{home}/Movies/{n}" for n in ("a.mov", "b.mov", "c.mov"))
        data = {"files": [{"size": 50, "path": film}],
                "duplicates": [{"size": 100, "path": spare, "keep": False, "group": 0, "reclaim": 0, "shared": True},
                               {"size": 100, "path": kept, "keep": True, "group": 0}]}
        items = candidates(data)
        by_path = {i["path"]: i for i in items}
        self.assertEqual(by_path[spare]["size"], 0)
        self.assertTrue(by_path[spare]["shared"])
        self.assertEqual(by_path[spare]["file_size"], 100)
        p = plan(100, items)
        self.assertEqual(p["selected_total"], 50)
        self.assertNotIn(spare, [x for s in p["steps"] for x in s["selected"]])


class GuiRows(CloneLab):
    """แถวที่เซิร์ฟเวอร์ส่งให้หน้าเว็บและเก็บไว้ให้แผน (ไม่สแกนดิสก์จริง)"""

    def setUp(self):
        super().setUp()
        import gui
        self.gui = gui
        self.remembered = {}
        for name, value in (("cached_rows", lambda *a, **k: []),
                            ("remember_duplicates", lambda key, items: self.remembered.__setitem__(key, items))):
            patcher = mock.patch.object(gui.scan, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_duplicate_rows_carry_reclaim_to_the_page_and_the_plan(self):
        b = self.clone(self.orig, "b.bin")
        with mock.patch.object(self.gui.scan, "find_duplicates", lambda atimes, rows: [(SIZE, sorted([self.orig, b]))]), \
                mock.patch.object(self.gui.scan, "keeper", lambda paths: self.orig):
            rows = {r["path"]: r for r in self.gui.api_duplicates({})["items"]}
        self.assertEqual((rows[b]["reclaim"], rows[b]["shared"]), (0, True))
        self.assertEqual({r["path"]: r.get("reclaim") for r in self.remembered["duplicates"]}, {self.orig: None, b: 0})

    def test_item_trashed_while_annotating_is_not_saved_back(self):
        b = self.clone(self.orig, "b.bin")
        real = clones.annotate

        def annotate_then_trash(items):
            out = real(items)
            os.unlink(b)                # เหมือนผู้ใช้ย้าย b ไปถังขยะระหว่างคำนวณ
            return out

        with mock.patch.object(self.gui.scan, "find_duplicates", lambda atimes, rows: [(SIZE, sorted([self.orig, b]))]), \
                mock.patch.object(self.gui.scan, "keeper", lambda paths: self.orig), \
                mock.patch.object(self.gui.clones, "annotate", annotate_then_trash):
            self.gui.api_duplicates({})
        self.assertEqual([r["path"] for r in self.remembered["duplicates"]], [self.orig])

    def test_folder_duplicate_rows_carry_reclaim(self):
        a = self.clone(self.orig, "one/x.bin")
        self.clone(self.orig, "two/x.bin")
        one, two = self.path("one"), self.path("two")
        with mock.patch.object(self.gui.scan, "find_folder_duplicates", lambda rows: [(SIZE, [one, two], two)]):
            rows = {r["path"]: r for r in self.gui.api_folder_duplicates({})["items"]}
        self.assertEqual(rows[one]["reclaim"], 0)
        self.assertTrue(os.path.exists(a))

    def test_large_file_that_is_a_clone_is_marked_after_a_scan(self):
        b = self.clone(self.orig, "b.bin")
        saved = {}
        with mock.patch.object(self.gui.scan, "scan", lambda atimes, rows: ([(SIZE, b), (SIZE, self.orig)], {})), \
                mock.patch.object(self.gui.scan, "cache_candidates", lambda: []), \
                mock.patch.object(self.gui.scan, "save_last_scan", saved.update), \
                mock.patch.object(self.gui, "disk_now", lambda: {}):
            self.gui.api_scan({})
        rows = {r["path"]: r for r in saved["files"]}
        self.assertEqual(rows[b]["reclaim"], 0)
        self.assertTrue(rows[self.orig]["shared"])


class CliReport(CloneLab):
    def test_duplicates_report_shows_what_really_comes_back(self):
        set_lang("en")
        self.addCleanup(set_lang, "th")
        b = self.clone(self.orig, "b.bin")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            duplicates._report_and_apply([(SIZE, sorted([self.orig, b]), self.orig)], duplicates.DUP_KEYS, False)
        text = out.getvalue()
        self.assertIn("shares disk space", text)
        self.assertIn(tr_reclaim(0), text)


if __name__ == "__main__":
    unittest.main()
