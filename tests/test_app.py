import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from opspilot.app import app


class AppTests(unittest.TestCase):
    def test_dashboard_and_read_only_api(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "OPSPILOT_DB": tmp + "/test.db",
            "OPSPILOT_TARGET": "http://127.0.0.1:1/health",
            "OPSPILOT_INTERVAL": "10",
            "OPSPILOT_TIMEOUT": "0.2",
        }):
            with TestClient(app) as client:
                self.assertEqual(client.get("/health").status_code, 200)
                self.assertIn("Service monitor", client.get("/").text)
                self.assertEqual(client.get("/assets/dashboard.js").status_code, 200)
                response = client.get("/api/status")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["target"], "http://127.0.0.1:1/health")
                self.assertEqual(client.post("/api/status").status_code, 405)
