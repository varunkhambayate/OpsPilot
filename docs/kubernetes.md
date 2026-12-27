# Kubernetes quickstart — local and free

The app is small on purpose: one monitor pod with SQLite, one independent
demo HTTP pod and no cloud credentials. kind (Kubernetes IN Docker) creates
a real single-node Kubernetes cluster locally on macOS, including Apple Silicon.
Use the cluster for development, incident demonstrations and CI, not as a
production/high-availability service.

## 1. Prerequisites on macOS

- Check free space with `df -h ~` before downloading images. Allow several GB
  of free disk space, preferably at least 10 GB of headroom.
- Install [Docker Desktop for Apple silicon](https://docs.docker.com/desktop/setup/install/mac-install/)
  if your macOS version is supported. Personal and educational use is free.
  Start Docker Desktop. In Resources settings, begin with approximately
  2 CPUs and 3 GB memory on the 8 GB MacBook; close other heavy applications.
  This is a starting point, not a measured resource requirement. Do not enable
  Docker Desktop's separate built-in Kubernetes cluster.
- If Homebrew is installed, run `brew install kind kubectl`. Otherwise install
  kind and kubectl following their official instructions:
  [kind quick start](https://kind.sigs.k8s.io/docs/user/quick-start/) and
  [kubectl on macOS](https://kubernetes.io/docs/tasks/tools/install-kubectl-macos/).
- Verify `docker info`, `kind version`, and `kubectl version --client`.
- Python 3.12 is recommended to execute the optional smoke test on your Mac.

## 2. Deploy

Extract the new v0.2 project into a separate directory if you already have
v0.1 locally. Open Terminal inside the extracted OpsPilot directory. Do not
run the old Python or Compose demo on port 8000 at the same time.

```bash
bash scripts/deploy-kind.sh
```

The script creates a cluster named `opspilot` if needed, builds the Docker
image natively for your machine, loads it into the cluster, deploys the
demo workload and waits for readiness, then deploys OpsPilot. It explicitly
uses context `kind-opspilot`, so it does not deploy to an unrelated cluster.

Check your resources:

```bash
kubectl --context kind-opspilot -n opspilot get pods,svc,pvc
```

Expected (not an actual deployment result): two Running/Ready pods, two
ClusterIP Services, and a Bound claim named incident-data. The claim uses
kind's default local storage provisioner. Memory limits are 256 MiB for
the monitor and 128 MiB for the demo, excluding Kubernetes itself.

## 3. Open OpsPilot

```bash
kubectl --context kind-opspilot -n opspilot port-forward svc/monitor 8000:8000
```

Open http://localhost:8000. Keep this terminal open. Port-forward binds to
localhost by default. No public ingress or paid load balancer is created.

## 4. Show a deliberate outage and recovery

In a second terminal:

```bash
kubectl --context kind-opspilot -n opspilot scale deployment/demo-api --replicas=0
```

Wait until the dashboard reports an unhealthy service and one active incident.
Then restore the workload:

```bash
kubectl --context kind-opspilot -n opspilot scale deployment/demo-api --replicas=1
```

Wait until the dashboard reports Healthy and the incident is resolved.
The outage is deliberate: Kubernetes correctly maintains zero replicas until
the desired replica count is changed back to one.

## 5. Show Kubernetes self-healing (a separate test)

```bash
kubectl --context kind-opspilot -n opspilot get pods -l app=demo-api
kubectl --context kind-opspilot -n opspilot delete pod -l app=demo-api
kubectl --context kind-opspilot -n opspilot get pods -l app=demo-api -w
```

Kubernetes replaces the deleted pod because the Deployment still requests
one replica. Stop watching with Ctrl+C. A fast replacement might complete
between OpsPilot's polls; a new incident is not guaranteed.

You can also delete the monitor pod. Re-open the port-forward once the new
pod is ready, and verify that the resolved incident is still in the dashboard.
The volume persists across ordinary pod replacement, not cluster deletion.

## 6. Run the full smoke test

```bash
python3 scripts/k8s_smoke_test.py
```

This changes only the dedicated local cluster's demo and monitor workload:
validates a real service outage, one incident per outage, recovery, Kubernetes
pod replacement and incident persistence. It restores the demo replica
count even if outage verification fails. Afterwards reconnect any dashboard
port-forward that ended during monitor replacement.

The GitHub Actions workflow runs the same deployment and smoke test on a
temporary kind cluster, then deletes that CI cluster. It also runs unit tests.
For personal/public open-source use, standard hosted runners can be free
subject to GitHub's plan and current limits; no cloud Kubernetes account is
required.

## Architecture and key decisions

- Deployment `demo-api`: one pod running a real standalone HTTP service.
- Deployment `monitor`: one pod running FastAPI and the dashboard.
- Service `demo-api`: cluster DNS name and stable internal address for probes.
- Service `monitor`: internal dashboard/API, reachable by local port-forward.
- ConfigMap: monitor interval, timeout, target and DB path.
- PVC `incident-data`: node-local SQLite storage (1 GiB requested; not a hard
  storage quota with kind's local-path storage).
- Startup/readiness/liveness probes on both containers. Monitor probes
  indicate its own health, not the target's health; the monitor remains
  available to report an unhealthy demo service.
- Both containers are non-root, with restricted capabilities and CPU/memory
  requests/limits. No Kubernetes API token is mounted in the pods.
- Recreate strategy for the single SQLite monitor, avoiding overlapping
  monitor replicas during normal deployment updates. This is not a
  distributed database and increasing monitor replicas is unsupported.

## Troubleshooting

```bash
kubectl --context kind-opspilot -n opspilot get events --sort-by=.lastTimestamp
kubectl --context kind-opspilot -n opspilot describe pods
kubectl --context kind-opspilot -n opspilot logs deployment/monitor
kubectl --context kind-opspilot get storageclass
```

If port 8000 is taken, use `port-forward svc/monitor 8080:8000` with the same
context/namespace and open localhost:8080. For a Pending PVC, check the default
StorageClass and events. For ImageNeverPull, rerun the image build and load
steps. Use a new image tag when releasing changed code; reloading the same
tag does not automatically restart existing pods. After changing ConfigMap
values, restart the monitor Deployment for new environment values to apply.

When upgrading an old v0.1 Docker Compose database volume, the image now uses
fixed UID 10001. Back up the DB and migrate file ownership if necessary; do
not delete a previous volume with data you want to keep. New kind claims
are independent of old Compose volumes.

## Stop safely

To pause local work without deleting data, stop the port-forward and quit
Docker Desktop. The local cluster may be available again after you restart
Docker; check its status and do not assume recovery without verification.

Only if you want to remove the entire local test cluster and its incident data:

```bash
kind delete cluster --name opspilot
```

## Verification status

Verified on December 27, 2026:
- Apple M2 MacBook, 8 GB RAM
- Docker 29.3.1
- kind 0.33.0
- Kubernetes 1.37.0
- All 11 Kubernetes integration checks passed
- Incident persistence and pod replacement verified

This is a successful local integration test, not a production benchmark.
Hosted CI verification remains pending.
