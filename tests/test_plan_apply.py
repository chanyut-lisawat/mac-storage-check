"""ตรวจการทำตามแผนคืนพื้นที่: plan.vet ตรวจซ้ำก่อนย้าย และ /api/plan_apply ย้ายเป็นกลุ่มเดียว

ใช้ home ถังขยะ และไฟล์ประวัติชั่วคราว ถังขยะจำลองย้ายไฟล์เข้าโฟลเดอร์ชั่วคราวจริง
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
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gui
from fake_trash import FakeTrash
from storagecheck import ledger, plan, safety


class TempHome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.home = os.path.join(self.root, "home")
        self.bin = os.path.join(self.root, "Trash")
        os.makedirs(self.home)
        os.makedirs(self.bin)
        for p in (mock.patch.object(safety, "HOME", Path(self.home)),
                  mock.patch.object(safety, "trash", FakeTrash(self.bin)),
                  mock.patch.object(safety, "TRASH_DIRS", (self.bin,)),
                  mock.patch.object(ledger, "LOG_FILE", Path(self.root, "trash_log.json"))):
            p.start()
            self.addCleanup(p.stop)

    def make(self, rel, size=10):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"x" * size)
        return p

    def item(self, path, size=1000, risk="review", **extra):
        return {"path": path, "size": size, "source": "large", "risk": risk, **extra}


class Vet(TempHome):
    def test_selected_items_that_still_exist_go_through(self):
        a, b = self.make("a.bin"), self.make("b.bin")
        ok, skipped = plan.vet([a, b], [self.item(a), self.item(b)])
        self.assertEqual((ok, skipped), ([a, b], []))

    def test_path_not_in_the_plan_is_refused(self):
        a, other = self.make("a.bin"), self.make("other.bin")
        ok, skipped = plan.vet([a, other], [self.item(a)])
        self.assertEqual(ok, [a])
        self.assertEqual(skipped, [{"path": other, "reason": "not_in_plan"}])

    def test_personal_items_are_not_applied_from_the_plan(self):
        a = self.make("Documents/a.pdf")
        ok, skipped = plan.vet([a], [self.item(a, risk="personal")])
        self.assertEqual((ok, skipped), ([], [{"path": a, "reason": "personal"}]))

    def test_path_gone_since_the_scan_is_skipped(self):
        a = self.make("a.bin")
        gone = os.path.join(self.home, "gone.bin")
        ok, skipped = plan.vet([a, gone], [self.item(a), self.item(gone)])
        self.assertEqual(ok, [a])
        self.assertEqual(skipped, [{"path": gone, "reason": "missing"}])

    def test_spare_copy_whose_kept_copy_is_gone_is_skipped(self):
        spare = self.make("copy.bin")
        kept = os.path.join(self.home, "orig.bin")
        ok, skipped = plan.vet([spare], [self.item(spare, keeps=kept)])
        self.assertEqual((ok, skipped), ([], [{"path": spare, "reason": "keeper_missing"}]))

    def test_spare_copy_is_skipped_when_its_kept_copy_is_also_selected(self):
        spare, kept = self.make("copy.bin"), self.make("big/orig.bin")
        folder = os.path.dirname(kept)
        ok, skipped = plan.vet([spare, folder], [self.item(spare, keeps=kept), self.item(folder)])
        self.assertEqual(ok, [folder])
        self.assertEqual(skipped, [{"path": spare, "reason": "keeper_selected"}])

    def test_spare_folder_is_skipped_when_something_inside_its_kept_folder_is_selected(self):
        data_bin = self.make("A/proj/data.bin")
        keep, spare = os.path.dirname(data_bin), os.path.dirname(self.make("B/proj/data.bin"))
        ok, skipped = plan.vet([spare, data_bin], [self.item(spare, keeps=keep), self.item(data_bin)])
        self.assertEqual(ok, [data_bin])
        self.assertEqual(skipped, [{"path": spare, "reason": "keeper_selected"}])

    def test_items_going_with_a_selected_folder_are_not_reported_as_skipped(self):
        spare = self.make("cache/copy.bin")
        folder = os.path.dirname(spare)
        gone_keeper = os.path.join(self.home, "orig.bin")
        ok, skipped = plan.vet([spare, folder], [self.item(spare, keeps=gone_keeper), self.item(folder)])
        self.assertEqual((ok, skipped), ([folder], []))

    def test_dangling_link_is_not_a_kept_copy(self):
        spare = self.make("copy.bin")
        kept = os.path.join(self.home, "orig.bin")
        os.symlink(os.path.join(self.home, "nowhere"), kept)
        ok, skipped = plan.vet([spare], [self.item(spare, keeps=kept)])
        self.assertEqual(skipped, [{"path": spare, "reason": "keeper_missing"}])

    def test_item_inside_a_selected_folder_is_moved_once_with_the_folder(self):
        inner = self.make("cache/x/inner.bin")
        folder = os.path.join(self.home, "cache")
        ok, skipped = plan.vet([inner, folder, folder], [self.item(inner), self.item(folder)])
        self.assertEqual((ok, skipped), ([folder], []))


class Candidates(TempHome):
    def test_path_under_a_link_into_a_never_folder_is_not_offered(self):
        keychains = os.path.join(self.home, "Library/Keychains")
        os.makedirs(keychains)
        os.symlink(keychains, os.path.join(self.home, "kc"))
        sneaky = os.path.join(self.home, "kc/login.keychain-db")
        self.assertEqual(plan.candidates({"files": [{"path": sneaky, "size": 5}], "cache": []}), [])


class PlanApplyApi(TempHome):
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
        super().setUp()
        self.a, self.b = self.make("a.bin", 5000), self.make("b.bin", 7000)
        self.scan = {"time": "2026-12-19T10:00:00",
                     "files": [{"path": self.a, "size": 5000}, {"path": self.b, "size": 7000}], "cache": []}
        self.pruned = mock.Mock()
        for p in (mock.patch.object(gui.scan, "load_last_scan", lambda: self.scan),
                  mock.patch.object(gui.scan, "prune_last_scan", self.pruned),
                  mock.patch.object(gui.scan, "clear_index")):
            p.start()
            self.addCleanup(p.stop)

    def post(self, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", "/api/plan_apply", body=json.dumps(body), headers={"Content-Type": "application/json"})
        data = json.loads(conn.getresponse().read())
        conn.close()
        return data

    def test_moves_everything_as_one_plan_batch_and_reports_free_space(self):
        r = self.post({"paths": [self.a, self.b]})
        self.assertTrue(r["ok"])
        self.assertEqual(r["moved"], [self.a, self.b])
        self.assertEqual(r["skipped"], [])
        self.assertEqual(r["expected"], 12000)
        self.assertIsInstance(r["free_before"], int)
        self.assertIsInstance(r["free_after"], int)
        self.assertFalse(os.path.exists(self.a) or os.path.exists(self.b))
        batches = ledger.batches()
        self.assertEqual(len(batches), 1)
        self.assertEqual(batches[0]["source"], "plan")
        self.assertEqual([i["original"] for i in batches[0]["items"]], [self.a, self.b])
        self.pruned.assert_called_once_with([self.a, self.b])

    def test_missing_path_is_skipped_and_the_rest_still_moves(self):
        os.unlink(self.b)
        r = self.post({"paths": [self.a, self.b]})
        self.assertTrue(r["ok"])
        self.assertEqual(r["moved"], [self.a])
        self.assertEqual(r["skipped"], [{"path": self.b, "reason": "missing"}])
        self.assertEqual(r["expected"], 5000)

    def test_path_outside_the_plan_is_never_moved(self):
        secret = self.make("Documents/secret.txt")
        r = self.post({"paths": [secret]})
        self.assertFalse(r["ok"])
        self.assertEqual(r["code"], "api.plan_apply.nothing_left")
        self.assertEqual(r["skipped"], [{"path": secret, "reason": "not_in_plan"}])
        self.assertTrue(os.path.exists(secret))
        self.assertEqual(ledger.batches(), [])

    def test_rows_inside_a_moved_folder_are_pruned_from_the_scan_too(self):
        inner = self.make("big/inner.bin", 3000)
        folder = os.path.dirname(inner)
        self.scan["files"] += [{"path": folder, "size": 3000}, {"path": inner, "size": 3000}]
        r = self.post({"paths": [folder, inner]})
        self.assertEqual(r["moved"], [folder])
        self.assertEqual(sorted(self.pruned.call_args[0][0]), sorted([folder, inner]))

    def test_failed_move_says_why(self):
        with mock.patch.object(safety, "trash", return_value=None):
            r = self.post({"paths": [self.a]})
        self.assertFalse(r["ok"])
        self.assertEqual(r["code"], "api.plan_apply.move_failed")
        self.assertTrue(os.path.exists(self.a))
        self.pruned.assert_not_called()

    def test_bad_bodies(self):
        for bad in (None, [], "x", [1]):
            self.assertEqual(self.post({"paths": bad})["code"], "api.plan_apply.none_selected", bad)

    def test_no_scan_yet(self):
        self.scan = None
        self.assertEqual(self.post({"paths": [self.a]})["code"], "api.plan_apply.no_scan")


if __name__ == "__main__":
    unittest.main()
