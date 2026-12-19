"""ตรวจคำสั่งล้าง cache ในแผน: ประเมินขนาดจากคำสั่งแสดงข้อมูล และรันเฉพาะที่เลือก

ทุกการเรียกคำสั่งถูกจำลอง ไม่มีคำสั่งจริงถูกรัน
รัน: python3 -m unittest discover tests
"""

import http.client
import json
import sys
import threading
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gui
from storagecheck import tools

DOCKER_DF = "Images\t2.5GB (40%)\nContainers\t0B (0%)\nLocal Volumes\t9GB (90%)\nBuild Cache\t1.2GB\n"
BREW_N = "Would remove: /x/foo.tar.gz (10MB)\n==> This operation would free approximately 512MB of disk space.\n"
PIP_INFO = ("Package index page cache location: /x\nPackage index page cache size: 2.0 MB\n"
            "HTTP files location: /y\nHTTP files size: 1500.0 MB\nNumber of HTTP files: 9\n"
            "Locally built wheels size: 0 bytes\n")


class FakeShell:
    """จำลอง find_binary และ run_cmd เก็บทุกคำสั่งที่ถูกเรียก"""

    def __init__(self, installed=("docker", "brew", "/opt/homebrew/bin/pip3", "npm"), docker_up=True):
        self.installed, self.docker_up, self.calls = set(installed), docker_up, []

    def find(self, name):
        return f"/bin/{Path(name).name}" if name in self.installed else None

    def run(self, cmd, timeout=None, stdout_only=False):
        self.calls.append(cmd[1:])
        args = cmd[1:]
        if args == ["info"]:
            return (0, "ok") if self.docker_up else (1, "down")
        if args[:2] == ["system", "df"]:
            return 0, DOCKER_DF
        if args == ["cleanup", "-n", "-s"]:
            return 0, BREW_N
        if args == ["cache", "info"]:
            return 0, PIP_INFO
        return 0, f"ran {' '.join(args)}"


class WithShell(unittest.TestCase):
    def use(self, shell):
        for p in (mock.patch.object(tools, "find_binary", shell.find),
                  mock.patch.object(tools, "run_cmd", shell.run)):
            p.start()
            self.addCleanup(p.stop)
        return shell


CLEAN_ARGS = [t["clean"][1:] for t in tools.CLEANERS]


class Available(WithShell):
    def test_installed_tools_with_estimated_or_unknown_size(self):
        self.use(FakeShell())
        got = {t["id"]: t["bytes"] for t in tools.plan_cleaners()}
        self.assertEqual(got, {"docker_build": None, "docker_dangling": None,
                               "brew_cache": 512 * 1024 ** 2, "pip": 1_502_000_000, "npm": None})

    def test_each_entry_shows_the_command_it_would_run(self):
        self.use(FakeShell(installed=("brew",)))
        [brew] = tools.plan_cleaners()
        self.assertEqual(brew["command"], "/bin/brew cleanup -s")

    def test_listing_never_runs_a_clean_command(self):
        shell = self.use(FakeShell())
        tools.plan_cleaners()
        self.assertFalse([c for c in shell.calls if c in CLEAN_ARGS], shell.calls)

    def test_docker_not_running_is_left_out(self):
        self.use(FakeShell(docker_up=False))
        self.assertNotIn("docker_build", [t["id"] for t in tools.plan_cleaners()])

    def test_unparsable_info_means_unknown_size(self):
        shell = self.use(FakeShell(installed=("brew",)))
        shell.run = lambda cmd, timeout=None, stdout_only=False: (0, "something else")
        tools.run_cmd = shell.run
        self.assertEqual(tools.plan_cleaners()[0]["bytes"], None)


class Parsers(unittest.TestCase):
    def test_nothing_to_free_is_zero_not_unknown(self):
        self.assertEqual(tools._brew_would_free(""), 0)
        self.assertEqual(tools._pip_cache_size("Package index page cache size: 0 bytes\nHTTP files size: 0 bytes"), 0)

    def test_odd_output_is_unknown_without_crashing(self):
        self.assertIsNone(tools._brew_would_free("Error: something . B"))
        self.assertIsNone(tools._pip_cache_size("size: . MB"))


class Clean(WithShell):
    def test_runs_only_the_chosen_commands_and_returns_their_output(self):
        shell = self.use(FakeShell())
        got = tools.run_cleaners(["brew_cache"])
        self.assertEqual([c for c in shell.calls if c in CLEAN_ARGS], [["cleanup", "-s"]])
        self.assertEqual(got, [{"id": "brew_cache", "ok": True, "output": "ran cleanup -s"}])

    def test_unknown_or_missing_tool_runs_nothing(self):
        shell = self.use(FakeShell(installed=("brew",)))
        got = tools.run_cleaners(["rm_everything", "npm"])
        self.assertEqual(shell.calls, [])
        self.assertEqual([r["ok"] for r in got], [False, False])

    def test_docker_volumes_are_never_touched(self):
        for t in tools.CLEANERS:
            self.assertNotIn("volume", t["clean"])
            self.assertNotIn("--volumes", t["clean"])


class Api(WithShell):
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

    def post(self, route, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", route, body=json.dumps(body), headers={"Content-Type": "application/json"})
        data = json.loads(conn.getresponse().read())
        conn.close()
        return data

    def test_list_shape(self):
        self.use(FakeShell(installed=("npm",)))
        r = self.post("/api/plan_tools", {})
        self.assertEqual(r["tools"], [{"id": "npm", "label": tools.tr("cli.tool.npm"),
                                       "command": "/bin/npm cache clean --force", "bytes": None}])

    def test_run_shape(self):
        shell = self.use(FakeShell(installed=("npm",)))
        r = self.post("/api/plan_tools_run", {"ids": ["npm"], "confirm": True})
        self.assertEqual(r["results"], [{"id": "npm", "ok": True, "output": "ran cache clean --force"}])
        self.assertIn(["cache", "clean", "--force"], shell.calls)

    def test_run_needs_a_list_of_ids(self):
        shell = self.use(FakeShell())
        for bad in (None, [], "npm", [1]):
            self.assertEqual(self.post("/api/plan_tools_run", {"ids": bad, "confirm": True})["code"],
                             "api.plan_tools.none_selected")
        self.assertEqual(shell.calls, [])

    def test_run_needs_the_separate_confirmation(self):
        shell = self.use(FakeShell())
        for confirm in (None, False, "yes"):
            r = self.post("/api/plan_tools_run", {"ids": ["npm"], "confirm": confirm})
            self.assertEqual(r["code"], "api.plan_tools.unconfirmed")
        self.assertEqual(shell.calls, [])


if __name__ == "__main__":
    unittest.main()
