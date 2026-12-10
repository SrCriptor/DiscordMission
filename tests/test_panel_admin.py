import http.client
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

import panel


class PanelAdminTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_username = os.environ.get("ADMIN_USERNAME")
        cls.old_password = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_USERNAME"] = "test-owner"
        os.environ["ADMIN_PASSWORD"] = "test-password"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), panel.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        if cls.old_username is None:
            os.environ.pop("ADMIN_USERNAME", None)
        else:
            os.environ["ADMIN_USERNAME"] = cls.old_username
        if cls.old_password is None:
            os.environ.pop("ADMIN_PASSWORD", None)
        else:
            os.environ["ADMIN_PASSWORD"] = cls.old_password

    def setUp(self):
        with panel.ADMIN_LOGIN_LOCK:
            panel.ADMIN_LOGIN_FAILURES.clear()
        with panel.ADMIN_SESSION_LOCK:
            panel.ADMIN_SESSIONS.clear()
        panel.ADMIN_EVENTS.clear()
        panel.add_admin_event("12:34:56 ✗ gateway · discord_token=do-not-show")

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=3
        )
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = response.status, response, response.read()
        connection.close()
        return result

    def test_public_view_only_returns_basic_process_status(self):
        status, _, body = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(
            set(json.loads(body)),
            {"status", "bot_process_running", "uptime"},
        )
        status, _, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Processo do bot ativo", page)

    def test_admin_login_unlocks_detailed_status_and_logout_revokes_it(self):
        status, _, page = self.request("GET", "/admin")
        self.assertEqual(status, 200)
        self.assertIn(b'type="password"', page)
        self.assertIn(b'class="login-card"', page)
        self.assertIn(b'id="toggle-password"', page)
        self.assertIn(b"Mission Monitor", page)
        self.assertIn(b'src="/logo.png"', page)
        self.assertIn(b"#5865f2", page)

        body = urlencode({"username": "test-owner", "password": "test-password"})
        status, response, _ = self.request(
            "POST",
            "/admin/login",
            body,
            {"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(status, 303)
        cookie = response.getheader("Set-Cookie")
        self.assertIsNotNone(cookie)
        for flag in ("HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
            self.assertIn(flag, cookie)
        cookie_header = {"Cookie": cookie.split(";", 1)[0]}

        status, _, page = self.request("GET", "/admin", headers=cookie_header)
        self.assertEqual(status, 200)
        self.assertIn(b"Monitor da Live - Discord", page)
        status, _, body = self.request("GET", "/api/status", headers=cookie_header)
        details = json.loads(body)
        self.assertEqual(status, 200)
        self.assertIn("session_hours", details)
        self.assertNotIn("do-not-show", details["events"][0]["msg"])

        self.request("GET", "/admin/logout", headers=cookie_header)
        _, _, body = self.request("GET", "/api/status")
        self.assertNotIn("session_hours", json.loads(body))

    def test_login_throttles_repeated_bad_passwords(self):
        body = urlencode({"username": "test-owner", "password": "wrong"})
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        for _ in range(5):
            self.assertEqual(self.request("POST", "/admin/login", body, headers)[0], 401)
        self.assertEqual(self.request("POST", "/admin/login", body, headers)[0], 429)

    def test_admin_log_redacts_cookie_and_query_credentials(self):
        cookie_log = panel.redact_admin_log(
            "Cookie: panel=private; cf_clearance=also-private"
        )
        query_log = panel.redact_admin_log(
            "GET /?viewer_token=private-token&mode=watch"
        )
        self.assertNotIn("private", cookie_log)
        self.assertNotIn("private-token", query_log)
        self.assertIn("mode=watch", query_log)

    def test_admin_is_disabled_without_both_environment_credentials(self):
        username = os.environ.pop("ADMIN_USERNAME")
        try:
            self.assertEqual(self.request("GET", "/admin")[0], 503)
            self.assertEqual(self.request("GET", "/")[0], 200)
        finally:
            os.environ["ADMIN_USERNAME"] = username


if __name__ == "__main__":
    unittest.main()
