# OpsPilot v0.2 — Kubernetes HTTP uptime and incident monitor

OpsPilot is a small, working site-reliability tool. It addresses a real problem:
when a deployed HTTP service goes offline, engineers need a trustworthy record
of when it failed, whether the failure persists, and when it recovered.

**Scope:** one operator-configured HTTP(S) endpoint, a live dashboard, durable
incident tracking and a reproducible outage experiment. No paid cloud service,
AI API, hosted Kubernetes cluster or database server is needed.

**New in v0.2:** deploy both services into a real local Kubernetes cluster using kind. See [Kubernetes quickstart](docs/kubernetes.md).

## Start here (macOS, including Apple Silicon)

Requires Python 3.12. Check with `python3 --version`; if Python is missing, use
the free Python 3 installer from python.org.

Open Terminal inside the extracted `OpsPilot` directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python demo_service.py
```

Leave this terminal running. Open a second terminal in the same project folder:

```bash
source .venv/bin/activate
python -m uvicorn opspilot.app:app --host 127.0.0.1 --port 8000
```

Open **http://localhost:8000** in your browser. The independent demo service
runs on http://localhost:8001/health.

### Demonstrate a real incident

1. Wait until the dashboard reports **Healthy**.
2. In the first terminal, press Ctrl+C to stop the demo HTTP service.
3. Within a few check cycles, OpsPilot reports **Unhealthy** and opens one incident.
4. Wait several seconds; repeated failures do not open duplicate incidents.
5. In the first terminal, run `python demo_service.py` again.
6. OpsPilot reports **Healthy** and resolves the incident automatically.

The SQLite database persists the checks and incident history in `data/opspilot.db`.
Stopping the monitor itself pauses observation: it cannot detect failures while offline.

### Monitor your own service

Use a health endpoint that you own or are authorized to monitor.

```bash
export OPSPILOT_TARGET=http://127.0.0.1:8080/health
export OPSPILOT_INTERVAL=5
export OPSPILOT_TIMEOUT=3
python -m uvicorn opspilot.app:app --host 127.0.0.1 --port 8000
```

Configuration:
- `OPSPILOT_TARGET`: HTTP(S) health URL, without credentials, query or fragment.
- `OPSPILOT_INTERVAL`: delay in seconds between completed checks (default 5).
- `OPSPILOT_TIMEOUT`: check timeout in seconds (default 3).
- `OPSPILOT_DB`: SQLite database path (default `data/opspilot.db`).

Only HTTP 2xx is healthy; a non-2xx response, failed connection or timeout is
unhealthy. The monitor opens an incident on the first failure and closes it
on the first success. It does not follow redirects.

## Architecture

```mermaid
flowchart LR
    B[Browser dashboard] --> A[FastAPI status API]
    A --> D[(SQLite)]
    M[Periodic health monitor] -->|HTTP GET /health| S[Independent HTTP service]
    M --> D
```

- **FastAPI**: read-only API and static UI; one monitoring worker in application lifespan.
- **SQLite**: atomic health check and incident updates, with one active incident per target.
- **Docker**: optional containerized execution, non-root monitor.
- **Kubernetes (kind)**: two Deployments and internal Services, HTTP health probes, ConfigMap, resource limits and a PVC.
- **GitHub Actions**: automated tests, image build, local Kubernetes deployment and smoke test, ready to run when pushed to a repository.

API documentation: http://localhost:8000/docs

## Automated tests

```bash
python -m unittest discover -s tests -v
```

Tests include live HTTP 200/503 and redirect handling, incident deduplication,
recovery, persistence, target isolation, endpoint validation and API responses.

## Optional Docker (after the Python demo works)

With an independently installed local Docker/Compose environment:

```bash
docker compose up --build -d
docker compose ps
docker compose stop demo
# Wait for the incident in http://localhost:8000
docker compose start demo
docker compose down
```

The two services share an image but run as separate containers; the monitor
persists SQLite in a named volume. Both HTTP ports are bound to loopback.
`docker compose down` preserves data. Do not expose this version to the public
internet: it has no authentication and assumes a single trusted operator.

## Reproducible research experiment

```bash
python scripts/outage_experiment.py --trials 3 --interval 0.5
```

The script really starts and stops a separate HTTP service, observes OpsPilot's
API, verifies exactly one incident per outage and writes measurements to
`artifacts/local/outage_experiment.csv`. The initial pilot observations are
included as data in `artifacts/pilot/outage_experiment.csv`. See
[research protocol](docs/research-protocol.md).

## Limitations and next milestone

- A single configured target and worker; not a multi-tenant SaaS.
- An individual failed check opens an incident, so transient network failures
  can cause false alarms.
- Availability is the percentage of successful recent probes, not a time-weighted SLA.
- Detection and recovery timestamps are observations, not the exact moment an
  outage began or ended. The monitor cannot observe outages while it is stopped.
- The database keeps all check records; a production system needs retention policies.
- The monitor does not use AI or issue remediation commands. Kubernetes reconciles its own workloads; OpsPilot independently observes incidents.
- Kubernetes is a single-node local environment, not high availability; deleting the cluster or PVC can delete history.
- Docker build, Kubernetes deployment, dashboard and all 11 Kubernetes integration checks were verified on an Apple M2 MacBook on December 27, 2026. Hosted GitHub Actions verification is pending.

Next: publish a versioned source release, verify CI, repeat the pilot
across different probe intervals and add a lightweight incident summary only
after the monitoring core is proven. Decide the public repository and release
license before publishing.

## One-command startup

Run `./start.sh` to launch Docker, Kubernetes, Ollama and the AI dashboard automatically.

Open http://127.0.0.1:8002/ to access OpsPilot.
