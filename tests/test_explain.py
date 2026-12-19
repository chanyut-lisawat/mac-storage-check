"""ตรวจสมุดอธิบาย: explain(path) บอกว่าเป็นของแอปไหน คืออะไร ลบแล้วเสียอะไร และระดับความเสี่ยง

รัน: python3 -m unittest discover tests
"""

import contextlib
import io
import json
import os
import plistlib
import sys
import tempfile
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import safety
from storagecheck.i18n import set_lang

H = safety.HOME
AERIAL = str(H / "Library/Application Support/com.apple.wallpaper/aerials/videos/ABC.mov")


class Explain(unittest.TestCase):
    def setUp(self):
        set_lang("en")

    def tearDown(self):
        set_lang("th")

    def test_aerial_videos_regenerate(self):
        e = safety.explain(AERIAL)
        self.assertEqual(e["risk"], "regenerates")
        self.assertEqual(e["app"], "macOS")

    def test_browser_updater_cache_regenerates(self):
        path = str(H / "Library/Application Support/Google/GoogleUpdater/crx_cache/abc123")
        self.assertEqual(safety.risk(path), "regenerates")

    def test_flashcard_collection_is_personal(self):
        self.assertEqual(safety.risk(str(H / "Library/Application Support/Anki2/User 1/collection.anki2")), "personal")

    def test_icloud_drive_folder_itself_cannot_be_trashed(self):
        self.assertTrue(safety.is_never(str(H / "Library/Mobile Documents")))

    def test_hugging_face_folder_with_login_token_needs_review(self):
        self.assertEqual(safety.risk(str(H / ".cache/huggingface")), "review")
        self.assertEqual(safety.risk(str(H / ".cache/huggingface/token")), "review")

    def test_common_developer_and_personal_folders(self):
        self.assertEqual(safety.risk(str(H / "Library/Developer/Xcode/DerivedData/App-abc/Build")), "rebuildable")
        self.assertEqual(safety.risk(str(H / ".cache/huggingface/hub/models--bert-base/blobs/x")), "rebuildable")
        self.assertEqual(safety.risk(str(H / "Library/Application Support/MobileSync/Backup/0000")), "personal")
        self.assertEqual(safety.risk(str(H / "Library/Mobile Documents/com~apple~CloudDocs/a.pdf")), "never")
        self.assertEqual(safety.explain(str(H / "Library/Mobile Documents/com~apple~CloudDocs"))["app"], "iCloud Drive")

    def test_text_follows_language(self):
        en = safety.explain(AERIAL)["what"]
        set_lang("th")
        self.assertNotEqual(safety.explain(AERIAL)["what"], en)
        self.assertEqual(safety.explain(AERIAL, "en")["what"], en)


class BookData(unittest.TestCase):
    """ข้อมูลในสมุดจริงต้องครบและไม่ขัดกับกฎความปลอดภัยเดิม"""

    def setUp(self):
        self.entries = json.loads(safety.EXPLAIN_FILE.read_text(encoding="utf-8"))["entries"]

    def test_book_covers_at_least_20_entries(self):
        self.assertGreaterEqual(len(self.entries), 20)

    def test_sources_are_links(self):
        for e in self.entries:
            if e.get("source"):
                self.assertTrue(e["source"].startswith("https://"), e["id"])

    def test_every_entry_has_both_languages(self):
        for e in self.entries:
            for lang in ("th", "en"):
                self.assertTrue(e["text"][lang]["what"] and e["text"][lang]["loss"], f"{e['id']} {lang}")

    def test_risk_is_a_known_level(self):
        for e in self.entries:
            self.assertIn(e["risk"], safety.RISKS, e["id"])

    def test_ids_and_patterns_are_unique(self):
        ids = [e["id"] for e in self.entries]
        patterns = [m for e in self.entries for m in e["match"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(patterns), len(set(patterns)))

    def test_no_entry_downgrades_a_never_path(self):
        for e in self.entries:
            for m in e["match"]:
                if safety.is_never(str(H / m)):
                    self.assertEqual(e["risk"], "never", e["id"])

    def test_bundle_ids_are_lists_of_strings(self):
        for e in self.entries:
            if "bundle_id" in e:
                self.assertTrue(e["bundle_id"] and all(isinstance(b, str) and b for b in e["bundle_id"]), e["id"])

    def test_lower_than_review_has_a_source(self):
        for e in self.entries:
            if e["risk"] in ("regenerates", "rebuildable"):
                self.assertTrue(e.get("source"), e["id"])


def entry(id, match, risk="review", **extra):
    text = {"what": f"{id} what", "loss": f"{id} loss"}
    return {"id": id, "match": match, "app": id, "risk": risk, "text": {"th": text, "en": text}, **extra}


class Matching(unittest.TestCase):
    """กติกาการจับคู่ ใช้สมุดชั่วคราวเพื่อไม่ผูกกับข้อมูลจริง"""

    def use(self, *entries):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = Path(d.name) / "explain.json"
        f.write_text(json.dumps({"version": 1, "entries": list(entries)}), encoding="utf-8")
        patcher = mock.patch.object(safety, "EXPLAIN_FILE", f)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_longer_pattern_wins(self):
        self.use(entry("app", ["Library/App"]), entry("app_cache", ["Library/App/CachedData"]))
        self.assertEqual(safety.explain(str(H / "Library/App/CachedData/x.bin"))["id"], "app_cache")
        self.assertEqual(safety.explain(str(H / "Library/App/User/x.db"))["id"], "app")

    def test_matches_whole_segments_only(self):
        self.use(entry("steam", ["Library/Steam"]))
        self.assertIsNone(safety.explain(str(H / "Library/SteamVR/big.bin")))
        self.assertEqual(safety.explain(str(H / "Library/Steam"))["id"], "steam")

    def test_wildcard_inside_a_segment(self):
        self.use(entry("hf", [".cache/huggingface/hub/models--*"]))
        self.assertEqual(safety.explain(str(H / ".cache/huggingface/hub/models--bert/blob"))["id"], "hf")

    def test_unknown_and_outside_home(self):
        self.use(entry("app", ["Library/App"]))
        self.assertIsNone(safety.explain(str(H / "Movies/clip.mov")))
        self.assertIsNone(safety.explain("/Library/App/x"))

    def test_broken_book_means_no_explanations(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = Path(d.name) / "explain.json"
        f.write_text('{"entries": [,]}', encoding="utf-8")
        for path in (f, Path(d.name) / "missing.json"):
            with mock.patch.object(safety, "EXPLAIN_FILE", path):
                self.assertIsNone(safety.explain(str(H / "Library/App/x")))
                self.assertEqual(safety.risk(str(H / "Movies/clip.mov")), "review")

    def test_missing_language_falls_back_to_thai(self):
        e = entry("app", ["Library/App"])
        del e["text"]["en"]
        self.use(e)
        self.assertEqual(safety.explain(str(H / "Library/App/x"), "en")["what"], "app what")

    def test_resolved_home_path_still_matches(self):
        # หน้าเรียกดูสร้าง path จาก realpath ของ home ซึ่งต่างจาก HOME ถ้า home อยู่หลัง symlink
        self.use(entry("app", ["Library/App"]))
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        real = Path(d.name) / "real_home"
        real.mkdir()
        link = Path(d.name) / "home_link"
        link.symlink_to(real)
        with mock.patch.object(safety, "HOME", link):
            self.assertEqual(safety.explain(str(Path(os.path.realpath(link)) / "Library/App/x"))["id"], "app")

    def test_risk_comes_from_the_book(self):
        self.use(entry("cards", ["Library/Cards"], risk="personal"))
        self.assertEqual(safety.risk(str(H / "Library/Cards/collection.db")), "personal")

    def test_never_wins_over_the_book(self):
        self.use(entry("bad", ["Library/Keychains"], risk="regenerates"))
        path = str(H / "Library/Keychains/login.keychain-db")
        self.assertEqual(safety.risk(path), "never")
        self.assertEqual(safety.explain(path)["risk"], "never")

    def test_book_never_blocks_moving_to_trash(self):
        self.use(entry("vault", ["Library/Vault"], risk="never"))
        path = str(H / "Library/Vault")
        self.assertTrue(safety.is_never(path))
        with mock.patch.object(safety, "trash") as trash, contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(safety.move_to_trash([path]))
        trash.assert_not_called()

    def test_folder_holding_personal_data_counts_as_personal(self):
        self.use(entry("cards", ["Library/App Support/Cards"], risk="personal"))
        self.assertTrue(safety.holds_personal(str(H / "Library/App Support")))
        self.assertTrue(safety.holds_personal(str(H / "Library/App Support/Cards/deck.db")))
        self.assertFalse(safety.holds_personal(str(H / "Library/Other")))
        self.assertFalse(safety.holds_personal(str(H / "Movies")))

    def test_risk_without_an_entry(self):
        self.use()
        self.assertEqual(safety.risk(str(H / "Library/Caches/com.some.app/x")), "regenerates")
        self.assertEqual(safety.risk(str(H / "Movies/clip.mov")), "review")


def fake_app(folder, name, bundle_id):
    """แอปปลอมที่มีแค่ Info.plist พอให้อ่าน bundle id ได้"""
    contents = Path(folder) / f"{name}.app" / "Contents"
    contents.mkdir(parents=True)
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": bundle_id}, f)


class AppMissing(unittest.TestCase):
    """ป้าย "แอปนี้ถูกลบไปแล้ว": ใช้สมุดและโฟลเดอร์ Applications ชั่วคราว"""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.apps = Path(d.name) / "Applications"
        self.user_apps = Path(d.name) / "UserApplications"
        self.apps.mkdir()
        self.user_apps.mkdir()
        book = Path(d.name) / "explain.json"
        book.write_text(json.dumps({"version": 1, "entries": [
            entry("tool", ["Library/Tool"], bundle_id=["com.example.tool", "com.example.tool.new"]),
            entry("plain", ["Library/Plain"]),
        ]}), encoding="utf-8")
        for patcher in (mock.patch.object(safety, "EXPLAIN_FILE", book),
                        mock.patch.object(safety, "APP_DIRS", (self.apps, self.user_apps))):
            patcher.start()
            self.addCleanup(patcher.stop)
        safety.forget_installed_apps()
        self.addCleanup(safety.forget_installed_apps)

    def missing(self, rel):
        return safety.explain(str(H / rel))["app_missing"]

    def test_no_matching_app_installed(self):
        fake_app(self.apps, "Other", "com.example.other")
        self.assertTrue(self.missing("Library/Tool/data"))

    def test_app_installed_in_system_folder(self):
        fake_app(self.apps, "Tool", "com.example.tool")
        self.assertFalse(self.missing("Library/Tool/data"))

    def test_any_listed_bundle_id_counts_including_user_folder_and_subfolders(self):
        fake_app(self.user_apps / "Utilities", "Tool", "com.example.tool.new")
        self.assertFalse(self.missing("Library/Tool/data"))

    def test_entry_without_bundle_id_is_never_missing(self):
        self.assertFalse(self.missing("Library/Plain/data"))

    def test_broken_info_plist_is_ignored(self):
        broken = self.apps / "Broken.app" / "Contents"
        broken.mkdir(parents=True)
        (broken / "Info.plist").write_bytes(b"not a plist")
        bad_xml = self.apps / "BadXml.app" / "Contents"
        bad_xml.mkdir(parents=True)
        (bad_xml / "Info.plist").write_bytes(b'<?xml version="1.0"?><plist><dict><key>a</key>\x01</dict>')
        self.assertTrue(self.missing("Library/Tool/data"))


if __name__ == "__main__":
    unittest.main()
