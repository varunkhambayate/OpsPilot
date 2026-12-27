"""Destructive-to-demo-only smoke test for the dedicated local kind cluster.

Run after deploy-kind.sh. Temporarily scale demo-api to zero, restore it,
verify actual HTTP monitoring, delete individual pods, and verify persistence.
No additional Python packages or port-forward required.
"""
import json
import subprocess
import time

K = ["kubectl", "--context", "kind-opspilot", "-n", "opspilot"]


def kubectl(*args):
    return subprocess.check_output(K + list(args), text=True, timeout=90)


def until(label, fn, timeout=90):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            result = fn()
            if result:
                print(f"PASS: {label}", flush=True)
                return result
        except (subprocess.SubprocessError, ValueError, KeyError) as exc:
            last = exc
        time.sleep(1)
    raise RuntimeError(f"Timed out: {label}. Last error: {last}")


def status():
    # Query the real API from inside the monitor container.
    return json.loads(kubectl("exec", "deployment/monitor", "--", "python", "-c",
        "import urllib.request; print(urllib.request.urlopen("
        "'http://127.0.0.1:8000/api/status', timeout=3).read().decode())"))


def pod(app):
    items = json.loads(kubectl("get", "pods", "-l", f"app={app}", "-o", "json"))["items"]
    for p in items:
        if p["metadata"].get("deletionTimestamp"):
            continue
        if any(c["type"] == "Ready" and c["status"] == "True"
               for c in p.get("status", {}).get("conditions", [])):
            return p["metadata"]["name"]
    return None


def healthy():
    s = status()
    return s if (s["state"] == "healthy" and s["active_incidents"] == 0
                 and not s["monitor_error"]) else None


def replace_pod(app):
    old = until(f"{app} pod ready", lambda: pod(app))
    kubectl("delete", "pod", old, "--wait=false")
    return until(f"Kubernetes replaced {app} pod",
                 lambda: (p if (p := pod(app)) and p != old else None))


def main():
    before = until("demo service healthy", healthy)
    baseline = before["total_incidents"]
    try:
        kubectl("scale", "deployment/demo-api", "--replicas=0")

        def failed():
            s = status()
            if s["state"] != "unhealthy" or s["active_incidents"] != 1:
                return None
            if s["total_incidents"] != baseline + 1:
                return None
            return next((i for i in s["incidents"] if i["resolved_at"] is None), None)

        incident = until("real outage opened one incident", failed)
        time.sleep(7)
        still_open = failed()
        assert still_open and still_open["id"] == incident["id"], "Duplicate/missing incident"
        print("PASS: ongoing outage did not create duplicates", flush=True)
    finally:
        kubectl("scale", "deployment/demo-api", "--replicas=1")
    recovered = until("service recovered and incident closed", healthy)
    assert recovered["total_incidents"] == baseline + 1
    resolved = next(i for i in recovered["incidents"]
                    if i["id"] == incident["id"] and i["resolved_at"] is not None)
    print("PASS: outage preserved as resolved incident", flush=True)

    # Pod deletion is a separate self-healing demonstration. It may be too
    # brief for OpsPilot's polling interval, so do not expect another incident.
    replace_pod("demo-api")
    until("demo healthy after pod replacement", healthy)
    replace_pod("monitor")

    def persisted():
        s = status()
        return any(i["id"] == resolved["id"]
                   and i["opened_at"] == resolved["opened_at"]
                   and i["resolved_at"] == resolved["resolved_at"]
                   and i["reason"] == resolved["reason"] for i in s["incidents"])

    until("incident survived monitor pod replacement (PVC)", persisted)
    print("Kubernetes smoke test passed.", flush=True)


if __name__ == "__main__":
    main()
