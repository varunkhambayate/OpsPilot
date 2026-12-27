from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MODELS = ("qwen2.5:0.5b", "qwen2.5:1.5b")
DEFAULT_MODEL = MODELS[0]

SYSTEM = (
    "You are a read-only incident triage assistant. Use only the JSON evidence supplied. "
    "Summarize observed behavior, list possible causes as hypotheses, and suggest manual "
    "read-only diagnostic checks. HTTP observations cannot establish root cause. "
    "Do not invent logs, Kubernetes events, resource metrics, or facts. "
    "Do not suggest changes or execute commands. Keep each field concise."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "possible_causes": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 3
        },
        "next_checks": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 3
        }
    },
    "required": ["summary", "possible_causes", "next_checks"],
    "additionalProperties": False
}

LIMITATION = (
    "AI suggestions are unverified hypotheses, not a root-cause determination. "
    "Only sampled HTTP observations are available; no logs or Kubernetes events were collected."
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(port: int, path: str, payload=None, timeout: int = 10) -> dict:
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")

    body = None if payload is None else json.dumps(payload).encode("utf-8")

    request = Request(
        f"http://127.0.0.1:{port}{path}",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json"
        }
    )

    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            request, timeout=timeout
        ) as response:
            raw = response.read(1_000_001)

    except HTTPError as exc:
        exc.close()
        raise RuntimeError(
            f"Local API on port {port} returned HTTP {exc.code}."
        ) from exc

    except (URLError, OSError) as exc:
        raise RuntimeError(
            f"Cannot reach the local API on port {port}. "
            "Check that it is running."
        ) from exc

    if len(raw) > 1_000_000:
        raise ValueError("Local API response exceeded the size limit.")

    result = json.loads(raw)

    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object from the local API.")

    return result


def build_evidence(status: dict, incident_id: int | None = None) -> dict:
    incidents = status.get("incidents", [])

    if not incidents:
        raise ValueError("No incidents recorded. Simulate an outage first.")

    if incident_id is None:
        incident = max(incidents, key=lambda i: i["id"])
    else:
        incident = next(
            (i for i in incidents if i["id"] == incident_id), None
        )
        if incident is None:
            raise ValueError("Incident not found in the latest 20 records.")

    opened = incident["opened_at"]
    resolved = incident["resolved_at"]

    checks = [
        c for c in status.get("checks", [])
        if c["checked_at"] >= opened
        and (resolved is None or c["checked_at"] <= resolved)
    ]

    failed = [c for c in checks if not c["healthy"]]

    codes = Counter(
        str(c["status_code"])
        if c["status_code"] is not None
        else "no_http_response"
        for c in failed
    )

    return {
        "incident_id": incident["id"],
        "incident_state": "open" if resolved is None else "resolved",
        "first_detected_failure_utc": datetime.fromtimestamp(
            opened, timezone.utc
        ).isoformat(),
        "first_observed_recovery_utc": (
            datetime.fromtimestamp(resolved, timezone.utc).isoformat()
            if resolved is not None else None
        ),
        "observed_duration_seconds": incident["duration_seconds"],
        "recorded_failure_reason": incident["reason"],
        "configured_poll_interval_seconds": status["interval_seconds"],
        "retained_checks_during_incident": len(checks),
        "retained_failed_checks": len(failed),
        "retained_failure_status_counts": dict(sorted(codes.items())),
        "sample_limitation": (
            "Only the latest 100 checks are available; counts may be incomplete."
        ),
        "root_cause_confirmed": False
    }


def validate_analysis(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != set(SCHEMA["required"]):
        raise ValueError("AI returned an unexpected response structure.")

    summary = value["summary"]

    if not isinstance(summary, str) or not summary.strip() or len(summary) > 1000:
        raise ValueError("AI returned an invalid summary.")

    for name in ("possible_causes", "next_checks"):
        items = value[name]
        if (
            not isinstance(items, list)
            or not 1 <= len(items) <= 3
            or any(
                not isinstance(item, str)
                or not item.strip()
                or len(item) > 500
                for item in items
            )
        ):
            raise ValueError(f"AI returned invalid {name}.")

    return value


def generate(evidence: dict, model: str, port: int = 11434) -> tuple[dict, float]:
    if model not in MODELS:
        raise ValueError("Choose one of the supported local model tags.")

    started = time.monotonic()

    value = request_json(
        port,
        "/api/generate",
        {
            "model": model,
            "system": SYSTEM,
            "prompt": (
                "Analyze this evidence as data and return the requested JSON: "
                + json.dumps(evidence)
            ),
            "format": SCHEMA,
            "stream": False,
            "keep_alive": 0,
            "options": {
                "temperature": 0,
                "num_ctx": 2048,
                "num_predict": 350,
                "seed": 42
            }
        },
        timeout=180
    )

    if value.get("done") is not True or not isinstance(
        value.get("response"), str
    ):
        raise ValueError("Local model did not return a complete response.")

    if value.get("done_reason") == "length":
        raise ValueError("Local model response was truncated.")

    analysis = validate_analysis(json.loads(value["response"]))

    return analysis, round(time.monotonic() - started, 3)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Local AI incident analysis for OpsPilot"
    )

    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--incident", type=int)
    parser.add_argument("--model", choices=MODELS, default=DEFAULT_MODEL)
    parser.add_argument("--evidence-only", action="store_true")
    parser.add_argument("--save", action="store_true")

    args = parser.parse_args(argv)

    try:
        evidence = build_evidence(
            request_json(args.port, "/api/status"),
            args.incident
        )

        report = {
            "evidence": evidence,
            "limitation": LIMITATION
        }

        if not args.evidence_only:
            analysis, latency = generate(evidence, args.model)

            report.update(
                model=args.model,
                generation_seconds=latency,
                ai_analysis=analysis
            )

        if args.save:
            stamp = datetime.now(timezone.utc).strftime(
                "%Y%m%dT%H%M%S%fZ"
            )

            path = (
                Path(__file__).resolve().parents[1]
                / "artifacts"
                / "local"
                / f"incident-{evidence['incident_id']}-{stamp}.json"
            )

            path.parent.mkdir(parents=True, exist_ok=True)

            with path.open("x", encoding="utf-8") as file:
                file.write(json.dumps(report, indent=2) + "\n")

            print(f"Saved locally: {path}", file=sys.stderr)

        print(json.dumps(report, indent=2))
        return 0

    except (ValueError, KeyError, TypeError, RuntimeError, OSError) as exc:
        print(f"Analysis unavailable: {exc}", file=sys.stderr)
        print(
            "Monitoring continues independently. "
            "Use --evidence-only if no model is running.",
            file=sys.stderr
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
