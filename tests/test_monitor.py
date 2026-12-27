import http.server
import tempfile
import threading
import time
import unittest
from pathlib import Path

from opspilot.monitor import Check, Store, probe, validate_target


class TestHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/ok")
        elif self.path == "/fail":
            self.send_response(503)
        else:
            self.send_response(200)
        self.end_headers()

    def log_message(self, *_):
        pass


class ProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def test_real_http_success(self):
        check = probe(self.base + "/ok")
        self.assertTrue(check.healthy)
        self.assertEqual(check.status_code, 200)
        self.assertGreaterEqual(check.latency_ms, 0)

    def test_real_http_503(self):
        check = probe(self.base + "/fail")
        self.assertFalse(check.healthy)
        self.assertEqual(check.status_code, 503)
        self.assertEqual(check.error, "HTTP 503")

    def test_redirect_is_not_healthy(self):
        check = probe(self.base + "/redirect")
        self.assertFalse(check.healthy)
        self.assertEqual(check.status_code, 302)

    def test_invalid_targets(self):
        for url in ("file:///etc/passwd", "ftp://example.com", "http://u:p@localhost/",
                    "http://localhost/?token=secret", "http://localhost/#fragment"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_target(url)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "monitor.db"
        self.store = Store(self.db_path)
        self.target = "http://localhost/health"

    def tearDown(self):
        self.temp.cleanup()

    def record(self, t, healthy):
        self.store.record(self.target, Check(t, healthy, 200 if healthy else 503, 2.0,
                                            None if healthy else "HTTP 503"))

    def test_empty_snapshot(self):
        snapshot = self.store.snapshot(self.target)
        self.assertEqual(snapshot["state"], "unknown")
        self.assertIsNone(snapshot["success_percent"])
        self.assertEqual(snapshot["active_incidents"], 0)

    def test_failure_dedup_recovery_and_sample_ratio(self):
        self.record(1000, True)
        self.record(1005, False)
        self.record(1010, False)
        snap = self.store.snapshot(self.target)
        self.assertEqual(snap["state"], "unhealthy")
        self.assertEqual(snap["total_incidents"], 1)
        self.assertEqual(snap["active_incidents"], 1)
        self.record(1015, True)
        snap = self.store.snapshot(self.target)
        self.assertEqual(snap["state"], "healthy")
        self.assertEqual(snap["active_incidents"], 0)
        self.assertEqual(snap["success_percent"], 50.0)
        self.assertEqual(snap["mean_observed_recovery_seconds"], 10)
        self.assertEqual(snap["incidents"][0]["resolved_at"], 1015)

    def test_open_incident_survives_restart(self):
        self.record(1000, False)
        self.store = Store(self.db_path)
        self.record(1005, False)
        self.record(1010, True)
        self.assertEqual(self.store.snapshot(self.target)["total_incidents"], 1)
        self.assertEqual(self.store.snapshot(self.target)["active_incidents"], 0)

    def test_second_outage_creates_new_incident(self):
        for t, ok in [(1000, False),(1005, True),(1010, False),(1015, True)]:
            self.record(t, ok)
        self.assertEqual(self.store.snapshot(self.target)["total_incidents"], 2)

    def test_targets_are_isolated(self):
        self.record(1000, False)
        other = "http://localhost:9000/health"
        self.store.record(other, Check(1005, True, 200, 1))
        self.assertEqual(self.store.snapshot(other)["active_incidents"], 0)
        self.assertEqual(self.store.snapshot(self.target)["active_incidents"], 1)


if __name__ == "__main__":
    unittest.main()
