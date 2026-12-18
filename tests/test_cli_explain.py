"""ตรวจว่าผลลัพธ์ของ CLI และรายงาน .md/.csv มีชื่อแอปและระดับความเสี่ยงจากสมุด

จำลองการสแกนและใช้โฟลเดอร์ชั่วคราวเก็บรายงาน จึงไม่แตะดิสก์จริง
รัน: python3 -m unittest discover tests
"""

import contextlib
import csv
import io
import sys
import tempfile
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import cli, history, safety
from storagecheck.i18n import set_lang

H = safety.HOME
AERIAL = str(H / "Library/Application Support/com.apple.wallpaper/aerials/videos/ABC.mov")
UNKNOWN = str(H / "Movies/clip.mov")
FAKE_SCAN = ([(500, AERIAL), (100, UNKNOWN)], {"Library/Application Support": 600})


class CliAndReport(unittest.TestCase):
    def setUp(self):
        set_lang("en")
        self.addCleanup(set_lang, "th")

    def test_scan_output_shows_app_and_risk(self):
        out = io.StringIO()
        with mock.patch.object(cli, "scan", return_value=FAKE_SCAN), contextlib.redirect_stdout(out):
            cli.mode_scan()
        lines = out.getvalue().splitlines()
        aerial = next(ln for ln in lines if AERIAL in ln)
        self.assertIn("macOS", aerial)
        self.assertIn("Regenerates", aerial)
        self.assertIn("Your call", next(ln for ln in lines if UNKNOWN in ln))

    def test_report_has_app_and_risk_columns(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        with mock.patch.object(history, "scan", return_value=FAKE_SCAN), \
             mock.patch.object(history, "REPORT_DIR", root / "reports"), \
             mock.patch.object(history, "SNAP_DIR", root / "snapshots"), \
             contextlib.redirect_stdout(io.StringIO()):
            history.mode_report()
        md = next((root / "reports").glob("*.md")).read_text(encoding="utf-8")
        self.assertIn("macOS", next(ln for ln in md.splitlines() if AERIAL in ln))
        with next((root / "reports").glob("*.csv")).open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]["app"], "macOS")
        self.assertEqual(rows[0]["risk"], "regenerates")
        self.assertEqual(rows[1]["app"], "")


if __name__ == "__main__":
    unittest.main()
