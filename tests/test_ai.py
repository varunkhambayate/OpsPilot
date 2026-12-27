import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from scripts.analyze_incident import (
    build_evidence,
    generate,
    validate_analysis,
    main
)


def sample_status():
    return {
        "target": "http://private-target:8001/health",
        "interval_seconds": 5,
        "incidents": [
            {
                "id": 2,
                "opened_at": 20,
                "resolved_at": 30,
                "duration_seconds": 10,
                "reason": "Connection failed or timed out"
            },
            {
                "id": 1,
                "opened_at": 1,
                "resolved_at": 6,
                "duration_seconds": 5,
                "reason": "HTTP 503"
            }
        ],
        "checks": [
            {"checked_at": 1, "healthy": False, "status_code": 503},
            {"checked_at": 19, "healthy": True, "status_code": 200},
            {"checked_at": 20, "healthy": False, "status_code": None},
            {"checked_at": 25, "healthy": False, "status_code": None},
            {"checked_at": 30, "healthy": True, "status_code": 200},
            {"checked_at": 35, "healthy": False, "status_code": 500}
        ]
    }


class EvidenceTests(unittest.TestCase):

    def test_latest_incident(self):
        evidence = build_evidence(sample_status())

        self.assertEqual(evidence["incident_id"], 2)
        self.assertEqual(evidence["retained_checks_during_incident"], 3)
        self.assertEqual(
            evidence["retained_failure_status_counts"],
            {"no_http_response": 2}
        )
        self.assertNotIn("private-target", json.dumps(evidence))
        self.assertFalse(evidence["root_cause_confirmed"])

    def test_older_incident(self):
        evidence = build_evidence(sample_status(), 1)
        self.assertEqual(
            evidence["retained_failure_status_counts"],
            {"503": 1}
        )

    def test_missing_incident(self):
        with self.assertRaises(ValueError):
            build_evidence(sample_status(), 100)

        with self.assertRaises(ValueError):
            build_evidence({"incidents": []})

    def test_missing_samples(self):
        status = sample_status()
        status["checks"] = []
        self.assertEqual(
            build_evidence(status)["retained_checks_during_incident"],
            0
        )

    def test_open_incident(self):
        status = sample_status()
        status["incidents"][0]["resolved_at"] = None

        evidence = build_evidence(status)

        self.assertEqual(evidence["incident_state"], "open")
        self.assertIsNone(evidence["first_observed_recovery_utc"])

    def test_invalid_ai_output(self):
        with self.assertRaises(ValueError):
            validate_analysis({"summary": "Invalid output"})

    def test_evidence_mode(self):
        with patch(
            "scripts.analyze_incident.request_json",
            return_value=sample_status()
        ), patch(
            "scripts.analyze_incident.generate"
        ) as model, patch("builtins.print"):

            self.assertEqual(main(["--evidence-only"]), 0)
            model.assert_not_called()


class MockModelTests(unittest.TestCase):

    def test_model_integration(self):
        captured = {}

        reply = {
            "summary": "HTTP checks failed and recovered.",
            "possible_causes": ["Service may have been unavailable."],
            "next_checks": ["Review Kubernetes pod status."]
        }

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                captured["path"] = self.path

                captured.update(json.loads(
                    self.rfile.read(int(self.headers["Content-Length"]))
                ))

                body = json.dumps({
                    "done": True,
                    "done_reason": "stop",
                    "response": json.dumps(reply)
                }).encode()

                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(
                target=server.serve_forever,
                daemon=True
            )
            thread.start()

            try:
                analysis, latency = generate(
                    build_evidence(sample_status()),
                    "qwen2.5:0.5b",
                    port=server.server_port
                )
            finally:
                server.shutdown()
                thread.join()

        self.assertEqual(analysis, reply)
        self.assertGreaterEqual(latency, 0)
        self.assertEqual(captured["path"], "/api/generate")
        self.assertFalse(captured["stream"])
        self.assertEqual(captured["keep_alive"], 0)

    def test_cloud_model_not_allowed(self):
        with self.assertRaises(ValueError):
            generate({}, "some-cloud-model")


if __name__ == "__main__":
    unittest.main()
