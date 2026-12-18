"""ตรวจว่าเซิร์ฟเวอร์รับ POST เฉพาะจากหน้าเว็บของตัวเอง (กันเว็บอื่นในเบราว์เซอร์และ DNS rebinding)

ยิงไปที่ route ที่ไม่มีอยู่จริง: ผ่านด่านได้ 404 ไม่ผ่านได้ 403 จึงไม่มีการทำงานจริงใด ๆ
รัน: python3 -m unittest discover tests
"""

import http.client
import sys
import threading
import unittest

from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gui


class OriginCheck(unittest.TestCase):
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

    def post(self, headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest("POST", "/api/no-such-route", skip_host=True)
        for k, v in headers.items():
            conn.putheader(k, v)
        body = b"{}"
        conn.putheader("Content-Length", str(len(body)))
        conn.endheaders(body)
        status = conn.getresponse().status
        conn.close()
        return status

    def own(self, **extra):
        return {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json", **extra}

    def test_own_page_passes(self):
        self.assertEqual(self.post(self.own()), 404)
        self.assertEqual(self.post(self.own(Origin=f"http://127.0.0.1:{self.port}")), 404)
        self.assertEqual(self.post(self.own(Host=f"localhost:{self.port}",
                                            Origin=f"http://localhost:{self.port}")), 404)
        self.assertEqual(self.post(self.own(**{"Content-Type": "application/json; charset=utf-8"})), 404)

    def test_other_origin_refused(self):
        self.assertEqual(self.post(self.own(Origin="https://evil.example")), 403)
        self.assertEqual(self.post(self.own(Origin="null")), 403)

    def test_rebinding_host_refused(self):
        self.assertEqual(self.post(self.own(Host=f"evil.example:{self.port}")), 403)
        self.assertEqual(self.post({"Content-Type": "application/json"}), 403)   # ไม่มี Host

    def test_simple_request_content_type_refused(self):
        # text/plain และ form ส่งข้ามเว็บได้โดยเบราว์เซอร์ไม่ถามก่อน (no preflight)
        self.assertEqual(self.post(self.own(**{"Content-Type": "text/plain"})), 403)
        self.assertEqual(self.post(self.own(**{"Content-Type": "application/x-www-form-urlencoded"})), 403)
        headers = self.own()
        del headers["Content-Type"]
        self.assertEqual(self.post(headers), 403)


if __name__ == "__main__":
    unittest.main()
