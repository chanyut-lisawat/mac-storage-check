"""ตรวจการอ่านตัวเลขของดิสก์จาก diskutil และ osascript (จำลองคำสั่งทั้งหมด)

รัน: python3 -m unittest tests.test_disk_facts
"""

import plistlib
import subprocess
import sys
import types
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import platforms

INFO = {"APFSContainerReference": "disk9", "DeviceIdentifier": "disk9s5",
        "APFSContainerSize": 1000, "APFSContainerFree": 200}


def volume(name, roles, used, device):
    return {"Name": name, "Roles": roles, "CapacityInUse": used, "DeviceIdentifier": device}


APFS = {"Containers": [
    {"ContainerReference": "disk1", "Volumes": [volume("Firmware", ["Recovery"], 999, "disk1s1")]},
    {"ContainerReference": "disk9", "Volumes": [
        volume("Data", ["Data"], 600, "disk9s5"),
        volume("Sys", ["System"], 100, "disk9s1"),
        volume("VM", ["VM"], 50, "disk9s6"),
        volume("Update", ["Update"], 10, "disk9s4"),
    ]},
]}


def fake_run(diskutil_ok=True, osascript_ok=True):
    def run(cmd, **kwargs):
        assert kwargs.get("timeout") == 20, cmd
        if cmd[0].endswith("osascript"):
            return subprocess.CompletedProcess(cmd, 0 if osascript_ok else 1, b"500\n" if osascript_ok else b"", b"")
        data = INFO if cmd[1] == "info" else APFS
        return subprocess.CompletedProcess(cmd, 0 if diskutil_ok else 1, plistlib.dumps(data), b"")
    return mock.patch("subprocess.run", side_effect=run)


class DiskFacts(unittest.TestCase):
    def test_figures_of_the_data_container_only(self):
        with fake_run():
            f = platforms.disk_facts()
        self.assertEqual((f["total"], f["free"], f["used"]), (1000, 200, 800))
        self.assertEqual(f["data_used"], 600)
        self.assertEqual(f["system_used"], 150)
        self.assertEqual(f["other_volumes"], [{"name": "Update", "size": 10}])
        self.assertEqual(f["overhead"], 40)
        self.assertEqual(f["important_free"], 500)

    def test_diskutil_failure_gives_none(self):
        with fake_run(diskutil_ok=False):
            self.assertIsNone(platforms.disk_facts())

    def test_unreadable_important_free_keeps_the_rest(self):
        with fake_run(osascript_ok=False):
            f = platforms.disk_facts()
        self.assertIsNone(f["important_free"])
        self.assertEqual(f["used"], 800)

    def test_dataless_flag(self):
        self.assertTrue(platforms.is_dataless(types.SimpleNamespace(st_flags=0x40000000 | 0x20)))
        self.assertFalse(platforms.is_dataless(types.SimpleNamespace(st_flags=0x20)))
        self.assertFalse(platforms.is_dataless(types.SimpleNamespace()))


if __name__ == "__main__":
    unittest.main()
