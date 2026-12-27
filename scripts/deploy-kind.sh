#!/usr/bin/env bash
# Deploy only to the dedicated local kind-opspilot cluster.
set -euo pipefail
cd "$(dirname "$0")/.."
for cmd in docker kind kubectl; do
  command -v "$cmd" >/dev/null || { echo "Install $cmd first." >&2; exit 1; }
done
docker info >/dev/null
if ! kind get clusters | grep -Fxq opspilot; then
  kind create cluster --name opspilot --wait 120s
fi
docker build -t opspilot:0.2.0 .
kind load docker-image opspilot:0.2.0 --name opspilot
k=(kubectl --context kind-opspilot)
"${k[@]}" apply -f k8s/namespace.yaml
"${k[@]}" apply -f k8s/demo.yaml
"${k[@]}" -n opspilot rollout status deployment/demo-api --timeout=180s
"${k[@]}" apply -f k8s/monitor.yaml
"${k[@]}" -n opspilot rollout status deployment/monitor --timeout=180s
"${k[@]}" -n opspilot get pods,services,pvc
echo 'Open dashboard: kubectl --context kind-opspilot -n opspilot port-forward svc/monitor 8000:8000'
