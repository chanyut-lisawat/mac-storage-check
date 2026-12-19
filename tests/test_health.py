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

    def test_disk_reclaim_target_reaches_the_warning_line(self):
        cases = {9: 6, 14: 1, 15: 0, 40: 0}     # ว่าง % ของ 100 -> ต้องคืนกี่หน่วยให้ว่างถึง 15%
        for free, want in cases.items():
            with mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(free=free, total=100)):
                self.assertEqual(health.check_disk()["reclaim_bytes"], want, free)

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

    def test_loginitems(self):
        with cmds({"osascript": (0, "Notion, Raycast")}):
            r = health.check_loginitems()
        self.assertEqual((r["vars"]["n"], r["hint"]), (2, "health.loginitems.hint"))
        with cmds({"osascript": (1, "")}):
            self.assertEqual(health.check_loginitems()["status"], "unknown")

    def test_cpu_groups_helpers_and_skips_top(self):
        sample = ("PID COMMAND CPU\n1 old 99.0\n\nPID    COMMAND          %CPU\n"
                  "10 Brave Browser Helper 30.0\n11 Brave Browser Helper 20.6\n12 mds 40.0\n13 top 90.0\n")
        with cmds({"top": (0, sample), "ps": (0, "10 Brave Browser Helper (Renderer)\n11 Brave Browser Helper (Renderer)")}):
            r = health.check_cpu()
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["vars"]["names"], "Brave Browser Helper (Renderer) ×2 51%, mds 40%")

    def test_cpu_unknown_on_failure(self):
        with cmds({"top": (1, "")}):
            self.assertEqual(health.check_cpu()["status"], "unknown")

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
