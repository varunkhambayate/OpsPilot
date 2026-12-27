# OpsPilot v0.3 — AI Incident Diagnosis

## Features
- Local Qwen 2.5 0.5B model through Ollama.
- HTTP incident analysis.
- Kubernetes replica, endpoint and pod metadata.
- AI hypotheses and validated diagnostic recommendations.
- Exportable JSON reports.
- Comparison of HTTP-only and Kubernetes-aware triage.

## Run
Keep the Kubernetes monitor port-forward on port 8000.
Start Ollama locally on port 11434.

Run:

    python3 -m scripts.ai_console

Open http://127.0.0.1:8002.

## Limitations
AI hypotheses are not verified root causes.
Current Kubernetes state cannot establish the historical
cause of an already resolved incident.
Analysis is read-only and does not perform remediation.
