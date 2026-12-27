import json
import unittest
from unittest.mock import patch

from scripts.ai_console import (
    allowed_hypotheses,
    analyze,
    observed_finding,
    summarize_context
)

STATUS = {
    "target": "http://demo-api:8001/health",
    "interval_seconds": 5,
    "incidents": [{
        "id": 1,
        "opened_at": 10,
        "resolved_at": None,
        "duration_seconds": 5,
        "reason": "Connection failed or timed out"
    }],
    "checks": [{
        "checked_at": 10,
        "healthy": False,
        "status_code": None
    }]
}

CONTEXT = {
    "desired_replicas": 0,
    "available_replicas": 0,
    "ready_endpoints": 0
}


class ContextTests(unittest.TestCase):

    def test_context_counts(self):
        result = summarize_context(
            {"spec": {"replicas": 0}},
            {"items": []},
            {"items": []}
        )
        self.assertEqual(result["desired_replicas"], 0)
        self.assertEqual(result["ready_endpoints"], 0)

    def test_current_observation(self):
        evidence = {
            "incident_state": "open",
            "retained_failure_status_counts": {"no_http_response": 2}
        }
        self.assertIn(
            "zero_replicas",
            allowed_hypotheses(evidence, CONTEXT)
        )
        self.assertIn(
            "zero replicas",
            observed_finding(evidence, CONTEXT)
        )

    def test_resolved_not_historical(self):
        evidence = {
            "incident_state": "resolved",
            "retained_failure_status_counts": {}
        }
        self.assertNotIn(
            "zero_replicas",
            allowed_hypotheses(evidence, CONTEXT)
        )
        self.assertIn(
            "historical",
            observed_finding(evidence, CONTEXT)
        )

    @patch("scripts.ai_console.collect_context", return_value=CONTEXT)
    @patch("scripts.ai_console.request_json")
    def test_context_model(self, request, collect):
        request.side_effect = [
            STATUS,
            {
                "done": True,
                "response": json.dumps({
                    "hypotheses": ["zero_replicas"],
                    "checks": ["replicas"]
                })
            }
        ]
        result = analyze()
        self.assertIn("zero replicas", result["finding"])
        self.assertFalse(result["evidence"]["root_cause_confirmed"])

    @patch("scripts.ai_console.collect_context")
    @patch("scripts.ai_console.request_json")
    def test_without_context(self, request, collect):
        request.side_effect = [
            STATUS,
            {
                "done": True,
                "response": json.dumps({
                    "hypotheses": ["unavailable"],
                    "checks": ["connectivity"]
                })
            }
        ]
        result = analyze(include_context=False)
        self.assertIsNone(result["kubernetes"])
        collect.assert_not_called()

    @patch("scripts.ai_console.request_json")
    def test_reject_invented_check(self, request):
        request.side_effect = [
            STATUS,
            {
                "done": True,
                "response": json.dumps({
                    "hypotheses": ["unavailable"],
                    "checks": ["check101"]
                })
            }
        ]
        with self.assertRaises(ValueError):
            analyze(include_context=False)


if __name__ == "__main__":
    unittest.main()
