#!/usr/bin/env bash

set -eo pipefail
cd "$(dirname "$0")"

export OLLAMA_HOST=127.0.0.1:11434
export OLLAMA_NO_CLOUD=1

LOGDIR="artifacts/local/launcher"
mkdir -p "$LOGDIR"

K=(kubectl --context kind-opspilot -n opspilot)
pids=()

cleanup() {
  for pid in "${pids[@]}"; do
    kill "$pid" 2>/dev/null || true
  done

  for pid in "${pids[@]}"; do
    wait "$pid" 2>/dev/null || true
  done
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

wait_for() {
  local limit="$1"
  shift

  for ((i=0; i<limit; i++)); do
    if "$@"; then
      return 0
    fi
    sleep 1
  done

  return 1
}

start_bg() {
  local name="$1"
  shift

  "$@" >"$LOGDIR/$name.log" 2>&1 &
  pids+=("$!")
}

docker_ready() {
  docker info >/dev/null 2>&1
}

cluster_ready() {
  "${K[@]}" --request-timeout=3s get nodes >/dev/null 2>&1
}

port_busy() {
  lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
}

local_curl() {
  curl --noproxy '*' -fsS --max-time 3 "$@" 2>/dev/null
}

monitor_ready() {
  local_curl http://127.0.0.1:8000/api/status |
    python3 -c 'import sys,json; d=json.load(sys.stdin); sys.exit(0 if d.get("target")=="http://demo-api:8001/health" and "incidents" in d else 1)' >/dev/null 2>&1
}

ollama_ready() {
  local_curl http://127.0.0.1:11434/api/tags |
    python3 -c 'import sys,json; d=json.load(sys.stdin); sys.exit(0 if isinstance(d.get("models"),list) else 1)' >/dev/null 2>&1
}

dashboard_ready() {
  local_curl http://127.0.0.1:8002/ |
    grep -F 'AI incident diagnosis' >/dev/null
}

for cmd in docker kind kubectl ollama python3 curl lsof open; do
  command -v "$cmd" >/dev/null || fail "Install $cmd first."
done

[ -f scripts/ai_console.py ] || fail "AI dashboard is missing."

echo "========================================"
echo "         Starting OpsPilot"
echo "========================================"

echo "[1/4] Starting Docker and Kubernetes..."

if ! docker_ready; then
  open -a Docker
  wait_for 180 docker_ready || fail "Docker did not become ready."
fi

if [ "$(docker inspect -f '{{.State.Running}}' opspilot-control-plane 2>/dev/null || true)" = "false" ]; then
  docker start opspilot-control-plane >/dev/null
fi

if ! kind get clusters | grep -Fxq opspilot; then
  bash scripts/deploy-kind.sh
fi

wait_for 120 cluster_ready || fail "Kubernetes API unavailable."

"${K[@]}" wait --for=condition=Ready nodes --all --timeout=120s

if ! "${K[@]}" get deployment/demo-api deployment/monitor >/dev/null 2>&1; then
  bash scripts/deploy-kind.sh
fi

for app in demo-api monitor; do
  replicas=$("${K[@]}" get "deployment/$app" -o jsonpath='{.spec.replicas}')

  if [ "$replicas" = "0" ]; then
    echo "Restoring $app to one replica."
    "${K[@]}" scale "deployment/$app" --replicas=1
  elif [ "$replicas" != "1" ]; then
    fail "$app requests $replicas replicas; expected one."
  fi

  "${K[@]}" rollout status "deployment/$app" --timeout=180s
done

echo "[2/4] Starting port-forward..."

if ! monitor_ready; then
  port_busy 8000 && fail "Port 8000 is occupied."

  start_bg port-forward \
    "${K[@]}" port-forward --address 127.0.0.1 svc/monitor 8000:8000

  wait_for 45 monitor_ready || fail "Check $LOGDIR/port-forward.log"
else
  echo "Reusing the existing port-forward."
fi

echo "[3/4] Starting Ollama..."

if ! ollama_ready; then
  port_busy 11434 && fail "Port 11434 is occupied."

  start_bg ollama ollama serve

  wait_for 45 ollama_ready || fail "Check $LOGDIR/ollama.log"
fi

if ! ollama list | grep -E '^qwen2[.]5:0[.]5b[[:space:]]' >/dev/null; then
  ollama pull qwen2.5:0.5b
fi

echo "[4/4] Starting AI dashboard..."

if ! dashboard_ready; then
  port_busy 8002 && fail "Port 8002 is occupied."

  start_bg dashboard python3 -m scripts.ai_console

  wait_for 45 dashboard_ready || fail "Check $LOGDIR/dashboard.log"
fi

open http://127.0.0.1:8002/

echo "========================================"
echo " OpsPilot started successfully!"
echo " http://127.0.0.1:8002/"
echo " Press Ctrl+C to stop the launcher."
echo " Logs: $LOGDIR"
echo "========================================"

while true; do
  for pid in "${pids[@]}"; do
    kill -0 "$pid" 2>/dev/null || fail "A launcher process stopped."
  done

  sleep 2
done
