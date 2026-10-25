"""ตรวจเกณฑ์สถานะของการตรวจสุขภาพเครื่อง โดยจำลองผลคำสั่งระบบ

รัน: python3 -m unittest discover tests
"""

import sys
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storagecheck import health


def disk(pct):
    return mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(free=pct, total=100))


def cmd(code, out):
    return mock.patch.object(health, "run_cmd", return_value=(code, out))


class Thresholds(unittest.TestCase):
    def test_disk(self):
        for pct, want in ((50, "ok"), (14, "warn"), (9, "bad")):
            with disk(pct):
                self.assertEqual(health.check_disk()["status"], want, pct)

    def test_uptime(self):
        with mock.patch.object(health, "_boot_time", return_value=0):
            self.assertEqual(health.check_uptime()["status"], "warn")
        with mock.patch.object(health, "_boot_time", return_value=health.time.time()):
            self.assertEqual(health.check_uptime()["status"], "ok")

    def test_filevault_and_firewall(self):
        with cmd(0, "FileVault is On."):
            self.assertEqual(health.check_filevault()["status"], "ok")
        with cmd(0, "FileVault is Off."):
            self.assertEqual(health.check_filevault()["status"], "bad")
        with cmd(0, "Firewall is disabled. (State = 0)"):
            self.assertEqual(health.check_firewall()["status"], "bad")

    def test_unreadable_is_unknown_not_bad(self):
        with cmd(1, ""):
            self.assertEqual(health.check_filevault()["status"], "unknown")
            self.assertEqual(health.check_uptime()["status"], "unknown")
        with cmd(0, "unexpected output"):
            self.assertEqual(health.check_firewall()["status"], "unknown")

    def test_a_crashing_check_does_not_break_the_rest(self):
        def boom():
            raise OSError

        with mock.patch.object(health, "CHECKS", [("disk", boom), ("uptime", health.check_uptime)]):
            results = health.run_checks()
        self.assertEqual([r["status"] for r in results][0], "unknown")
        self.assertEqual(len(results), 2)


def cmds(table):
    """จำลอง run_cmd ตามชื่อคำสั่ง: table = {ส่วนของชื่อคำสั่ง: (code, out)}"""
    def fake(command, **_kw):
        for part, result in table.items():
            if part in " ".join(command):
                return result
        return (1, "")
    return mock.patch.object(health, "run_cmd", side_effect=fake)


BATT = "-InternalBattery-0 (id=1)\t81%; discharging"


def profile(cycles, cap, cond):
    return f"Cycle Count: {cycles}\nCondition: {cond}\nMaximum Capacity: {cap}%\n"


class MoreChecks(unittest.TestCase):
    def test_battery(self):
        for (cycles, cap, cond), want in (((369, 95, "Normal"), "ok"), ((400, 79, "Normal"), "warn"),
                                          ((1000, 95, "Normal"), "warn"), ((400, 95, "Service Recommended"), "bad")):
            with cmds({"pmset": (0, BATT), "system_profiler": (0, profile(cycles, cap, cond))}):
                self.assertEqual(health.check_battery()["status"], want, (cycles, cap, cond))

    def test_battery_hidden_on_desktop_and_unknown_on_bad_output(self):
        with cmds({"pmset": (0, "Now drawing from 'AC Power'")}):
            self.assertIsNone(health.check_battery())
        with cmds({"pmset": (0, BATT), "system_profiler": (0, "nothing useful")}):
            self.assertEqual(health.check_battery()["status"], "unknown")

    def test_run_checks_skips_hidden_check(self):
        with mock.patch.object(health, "CHECKS", [("battery", lambda: None), ("disk", health.check_disk)]):
            self.assertEqual([r["id"] for r in health.run_checks()], ["disk"])

    def test_timemachine(self):
        self.assertEqual(self._tm("tmutil: No destinations configured.", 1, "")["status"], "warn")
        old = '"2000-01-01 00:00:00 +0000"'
        self.assertEqual(self._tm("Name: Disk", 0, old)["status"], "warn")
        recent = health.datetime.now(health.timezone.utc).strftime('"%Y-%m-%d %H:%M:%S +0000"')
        self.assertEqual(self._tm("Name: Disk", 0, recent)["status"], "ok")
        self.assertEqual(self._tm("Name: Disk", 0, "no dates here")["status"], "unknown")

    @staticmethod
    def _tm(dest_out, dest_code, defaults_out):
        with cmds({"tmutil": (dest_code, dest_out), "defaults": (0, defaults_out)}):
            return health.check_timemachine()

    def test_loginitems(self):
        with cmds({"osascript": (0, "Notion, Raycast")}):
            r = health.check_loginitems()
        self.assertEqual((r["vars"]["n"], r["hint"]), (2, "health.loginitems.hint"))
        with cmds({"osascript": (1, "")}):
            self.assertEqual(health.check_loginitems()["status"], "unknown")

    def test_updates(self):
        with cmds({"softwareupdate": (0, "No new software available.")}):
            self.assertEqual(health.check_updates()["status"], "ok")
        with cmds({"softwareupdate": (0, "* Label: macOS 27.1-27.1\n\tTitle: macOS")}):
            r = health.check_updates()
        self.assertEqual((r["status"], r["vars"]["n"]), ("warn", 1))
        with cmds({"softwareupdate": (-1, "timeout")}):
            self.assertEqual(health.check_updates()["key"], "health.updates.timeout")


if __name__ == "__main__":
    unittest.main()
