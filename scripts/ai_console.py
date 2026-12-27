import json
import subprocess
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .analyze_incident import build_evidence, request_json

ROOT = Path(__file__).resolve().parents[1]
MODEL = "qwen2.5:0.5b"
TARGET = "http://demo-api:8001/health"

CHECKS = {
    "replicas": "Inspect desired and available deployment replicas.",
    "pods": "Inspect pod readiness, restarts and recent events.",
    "endpoints": "Inspect Service selectors and ready EndpointSlices.",
    "logs": "Inspect application logs for errors.",
    "connectivity": "Check HTTP connectivity from the monitor."
}

HYPOTHESES = {
    "unavailable": "The application may be unavailable.",
    "routing": "Service routing or network connectivity may be affected.",
    "http_error": "The application may be returning HTTP errors.",
    "zero_replicas": "No replicas are requested by the deployment.",
    "no_endpoints": "No ready backend endpoints are observed."
}

LIMITATION = (
    "Current Kubernetes state is not a historical snapshot. "
    "AI suggestions are not confirmed root causes."
)


def kube_get(*args):
    result = subprocess.run(
        [
            "kubectl", "--context", "kind-opspilot",
            "-n", "opspilot", "get", *args, "-o", "json"
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=15
    )
    return json.loads(result.stdout)


def summarize_context(deployment, slices, pods):
    endpoints = [
        e for s in slices.get("items", [])
        for e in s.get("endpoints", [])
    ]

    return {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "desired_replicas": deployment["spec"].get("replicas", 1),
        "available_replicas": deployment.get("status", {}).get(
            "availableReplicas", 0
        ),
        "ready_endpoints": sum(
            e.get("conditions", {}).get("ready") is True
            for e in endpoints
        ),
        "pod_count": len(pods.get("items", [])),
        "container_restarts": sum(
            c.get("restartCount", 0)
            for p in pods.get("items", [])
            for c in p.get("status", {}).get("containerStatuses", [])
        ),
        "scope": "current state only"
    }


def collect_context():
    return summarize_context(
        kube_get("deployment/demo-api"),
        kube_get(
            "endpointslices", "-l",
            "kubernetes.io/service-name=demo-api"
        ),
        kube_get("pods", "-l", "app=demo-api")
    )


def allowed_hypotheses(evidence, context):
    options = ["unavailable", "routing"]

    if any(
        code != "no_http_response"
        for code in evidence["retained_failure_status_counts"]
    ):
        options.append("http_error")

    if context is not None and evidence["incident_state"] == "open":
        if context["desired_replicas"] == 0:
            options.append("zero_replicas")
        if context["ready_endpoints"] == 0:
            options.append("no_endpoints")

    return options


def observed_finding(evidence, context):
    if context is None:
        return "HTTP evidence only; infrastructure state was not collected."

    if evidence["incident_state"] != "open":
        return (
            "The incident is resolved. Current Kubernetes state "
            "cannot establish its historical cause."
        )

    if context["desired_replicas"] == 0 and context["ready_endpoints"] == 0:
        return (
            "The deployment currently requests zero replicas and has "
            "no ready endpoints. This explains the lack of backends."
        )

    if context["ready_endpoints"] == 0:
        return "No explicitly ready backend endpoints are currently observed."

    return "Backend endpoints are currently present. Further investigation is needed."


def analyze(incident_id=None, include_context=True, status_port=8000):
    status = request_json(status_port, "/api/status")
    evidence = build_evidence(status, incident_id)
    context = None

    if include_context:
        if status["target"] != TARGET:
            raise ValueError(
                "Kubernetes context is supported only for the demo API."
            )
        context = collect_context()

    options = allowed_hypotheses(evidence, context)

    choices = {
        "hypotheses": options,
        "checks": list(CHECKS)
    }

    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            key: {
                "type": "array",
                "minItems": 1,
                "maxItems": 3,
                "items": {"type": "string", "enum": values}
            }
            for key, values in choices.items()
        },
        "required": list(choices)
    }

    start = time.monotonic()

    value = request_json(
        11434,
        "/api/generate",
        {
            "model": MODEL,
            "stream": False,
            "keep_alive": 0,
            "format": schema,
            "system": (
                "Select 1-3 relevant hypotheses and read-only checks "
                "from the permitted IDs. Do not invent IDs or infer "
                "historical causes from current state."
            ),
            "prompt": json.dumps({
                "http_evidence": evidence,
                "kubernetes": context,
                "hypotheses": {
                    k: HYPOTHESES[k] for k in options
                },
                "checks": CHECKS
            }),
            "options": {
                "temperature": 0,
                "num_ctx": 2048,
                "num_predict": 180,
                "seed": 42
            }
        },
        timeout=180
    )

    if value.get("done") is not True or value.get("done_reason") == "length":
        raise ValueError("Model did not return a complete report.")

    selected = json.loads(value["response"])

    if not isinstance(selected, dict) or set(selected) != set(choices):
        raise ValueError("Unexpected AI response structure.")

    for key, allowed in choices.items():
        items = selected[key]

        if (
            not isinstance(items, list)
            or not 1 <= len(items) <= 3
            or any(
                not isinstance(i, str) or i not in allowed
                for i in items
            )
        ):
            raise ValueError("Model selected an unsupported recommendation.")

    return {
        "evidence": evidence,
        "kubernetes": context,
        "finding": observed_finding(evidence, context),
        "model": MODEL,
        "generation_seconds": round(time.monotonic() - start, 3),
        "ai_analysis": {
            "possible_causes": [
                HYPOTHESES[i]
                for i in dict.fromkeys(selected["hypotheses"])
            ],
            "next_checks": [
                CHECKS[i]
                for i in dict.fromkeys(selected["checks"])
            ]
        },
        "limitation": LIMITATION
    }


PANEL = """
<section class="panel">
  <h2>AI incident diagnosis</h2>
  <p>Local AI model · Read-only Kubernetes context</p>

  <label>
    Incident ID
    <input id="ai-id" type="number" min="1" placeholder="Latest">
  </label>

  <label>
    <input id="ai-context" type="checkbox" checked>
    Include Kubernetes context
  </label>

  <button id="ai-run"
    style="background:#115e59;color:white;padding:10px 18px;border:0;border-radius:6px;cursor:pointer">
    Analyze incident
  </button>

  <button id="ai-save" disabled>Save JSON</button>

  <p id="ai-status" role="status">Ready for analysis</p>

  <div id="ai-result" hidden>
    <p id="ai-finding" style="font-weight:650"></p>

    <h3>AI hypotheses</h3>
    <ul id="ai-causes"></ul>

    <h3>Recommended diagnostic checks</h3>
    <ul id="ai-checks"></ul>

    <details>
      <summary>Observed evidence and limitations</summary>
      <pre id="ai-evidence"
        style="white-space:pre-wrap;overflow-wrap:anywhere"></pre>
    </details>
  </div>
</section>

<script>
(() => {
  let report;

  const e = id => document.getElementById(id);

  function list(id, values) {
    e(id).replaceChildren(
      ...values.map(v => {
        const li = document.createElement("li");
        li.textContent = v;
        return li;
      })
    );
  }

  e("ai-run").onclick = async () => {
    e("ai-run").disabled = true;
    e("ai-save").disabled = true;
    e("ai-result").hidden = true;
    report = null;

    e("ai-status").textContent = "Analyzing with local Ollama...";

    try {
      const id = e("ai-id").value;

      const response = await fetch("/api/analyze", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          incident_id: id ? Number(id) : null,
          include_context: e("ai-context").checked
        })
      });

      const data = await response.json();

      if (!response.ok) {
        throw Error(data.error || "Analysis failed");
      }

      report = data;
      e("ai-finding").textContent = data.finding;

      list("ai-causes", data.ai_analysis.possible_causes);
      list("ai-checks", data.ai_analysis.next_checks);

      e("ai-status").textContent =
        "Incident #" + data.evidence.incident_id +
        " · " + data.model +
        " · " + data.generation_seconds + " seconds";

      e("ai-evidence").textContent = JSON.stringify({
        evidence: data.evidence,
        kubernetes: data.kubernetes,
        limitation: data.limitation
      }, null, 2);

      e("ai-result").hidden = false;
      e("ai-save").disabled = false;

    } catch (error) {
      e("ai-status").textContent = error.message;
    } finally {
      e("ai-run").disabled = false;
    }
  };

  e("ai-save").onclick = () => {
    if (!report) return;

    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(report, null, 2)], {
        type: "application/json"
      })
    );

    a.download =
      "opspilot-incident-" + report.evidence.incident_id + ".json";

    a.click();
    URL.revokeObjectURL(a.href);
  };
})();
</script>
"""


class Handler(BaseHTTPRequestHandler):

    def send_data(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def json(self, code, data):
        self.send_data(code, json.dumps(data).encode())

    def local_host(self):
        return self.headers.get("Host") in (
            "127.0.0.1:8002",
            "localhost:8002"
        )

    def do_GET(self):
        self.path = self.path.split('?', 1)[0]
        if not self.local_host():
            return self.json(403, {"error": "Only local access is supported."})

        try:
            if self.path == "/":
                page = (ROOT / "web/index.html").read_text()
                page = page.replace("<footer>", PANEL + "<footer>")
                self.send_data(200, page.encode(), "text/html")

            elif self.path == "/api/status":
                self.json(200, request_json(8000, "/api/status"))

            elif self.path in (
                "/assets/style.css",
                "/assets/dashboard.js"
            ):
                name = self.path.rsplit("/", 1)[-1]

                kind = (
                    "text/css" if name.endswith(".css")
                    else "application/javascript"
                )

                self.send_data(
                    200,
                    (ROOT / "web" / name).read_bytes(),
                    kind
                )

            elif self.path == "/docs":
                self.send_response(303)
                self.send_header(
                    "Location", "http://127.0.0.1:8000/docs"
                )
                self.end_headers()

            else:
                self.json(404, {"error": "Not found"})

        except (ValueError, RuntimeError, OSError):
            self.json(503, {
                "error": "Cannot reach OpsPilot. Check port-forward."
            })

    def do_POST(self):
        if not self.local_host():
            return self.json(403, {"error": "Only local access is supported."})

        if self.path != "/api/analyze":
            return self.json(404, {"error": "Not found"})

        if self.headers.get("Origin") not in (
            "http://127.0.0.1:8002",
            "http://localhost:8002"
        ):
            return self.json(403, {"error": "Local dashboard required."})

        if self.headers.get_content_type() != "application/json":
            return self.json(415, {"error": "Expected JSON"})

        try:
            size = int(self.headers.get("Content-Length", "0"))

            if not 1 <= size <= 1024:
                raise ValueError("Invalid request size.")

            data = json.loads(self.rfile.read(size))

            if set(data) != {"incident_id", "include_context"}:
                raise ValueError("Invalid request fields.")

            incident_id = data["incident_id"]

            if incident_id is not None and (
                type(incident_id) is not int or incident_id < 1
            ):
                raise ValueError("Invalid incident ID.")

            if type(data["include_context"]) is not bool:
                raise ValueError("Invalid context option.")

            self.json(200, analyze(
                incident_id,
                data["include_context"]
            ))

        except (
            ValueError, KeyError, TypeError, RuntimeError,
            OSError, subprocess.SubprocessError
        ) as exc:
            self.json(400, {
                "error": "Analysis unavailable: " + str(exc)[:200]
            })


if __name__ == "__main__":
    print("AI dashboard: http://127.0.0.1:8002", flush=True)

    ThreadingHTTPServer(
        ("127.0.0.1", 8002), Handler
    ).serve_forever()
