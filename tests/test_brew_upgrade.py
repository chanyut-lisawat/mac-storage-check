"""ตรวจคำเตือนหลังอัปเดต Homebrew: ถ้า Python ที่รันโปรแกรมนี้ถูกอัปเดตทับ ต้องบอกให้เปิดโปรแกรมใหม่

ทุกคำสั่งถูกจำลอง ไม่มีการรัน brew จริง
รัน: python3 -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import tools
from storagecheck.i18n import set_lang


class BrewUpgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.python = Path(tmp.name, "python3")         # แทนไฟล์ของ Python ที่กำลังรันอยู่
        self.python.write_text("")
        self.outdated = "node\n"
        self.ran = []
        for p in (mock.patch.object(tools, "find_binary", lambda name: "/bin/brew"),
                  mock.patch.object(tools, "run_cmd", self.fake_run),
                  mock.patch.object(tools, "RUNNING_PYTHON_FILES", (str(self.python),))):
            p.start()
            self.addCleanup(p.stop)
        set_lang("en")
        self.addCleanup(set_lang, "th")

    def fake_run(self, cmd, timeout=None, stdout_only=False):
        self.ran.append(cmd[1:])
        if cmd[1:] == ["outdated"]:
            return 0, self.outdated.strip()
        if cmd[1:] == ["upgrade"]:
            if self.replace_python:
                os.unlink(self.python)
            return 0, "upgraded"
        return 0, ""

    replace_python = False

    def test_no_warning_when_python_was_not_touched(self):
        text, count = tools.brew_upgrade(True)
        self.assertEqual(count, 1)
        self.assertNotIn("restart", text.lower())

    def test_warns_to_restart_when_the_running_python_files_are_gone(self):
        self.outdated = "python@3.15\nnode\n"
        self.replace_python = True
        text, _ = tools.brew_upgrade(True)
        self.assertIn("Restart", text)
        self.assertTrue(text.startswith("⚠"))

    def test_softer_warning_when_a_homebrew_python_was_upgraded(self):
        self.outdated = "python@3.15\n"
        text, _ = tools.brew_upgrade(True)
        self.assertIn("restart", text.lower())

    def test_dry_run_runs_no_upgrade_and_gives_no_warning(self):
        self.outdated = "python@3.15\n"
        text, _ = tools.brew_upgrade(False)
        self.assertNotIn(["upgrade"], self.ran)
        self.assertNotIn("⚠", text)


if __name__ == "__main__":
    unittest.main()
