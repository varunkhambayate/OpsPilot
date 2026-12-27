"""Controlled, repeatable real-process outage experiment. No external traffic."""
from __future__ import annotations

import argparse
import csv
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import mean
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_until(read, accept, timeout=15):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            value = read()
            if accept(value):
                return value
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    raise RuntimeError("Timed out waiting for expected service state")


def get_json(url):
    with urlopen(url, timeout=1) as response:
        return json.load(response)


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--hold", type=float, default=1.5)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/local/outage_experiment.csv")
    args = parser.parse_args()
    if not 1 <= args.trials <= 30 or not 0.2 <= args.interval <= 10 or not 0 <= args.hold <= 60:
        parser.error("Use 1–30 trials, 0.2–10s interval and 0–60s hold")
    demo_port, monitor_port = free_port(), free_port()
    while monitor_port == demo_port:
        monitor_port = free_port()
    demo_url = f"http://127.0.0.1:{demo_port}/health"
    monitor_url = f"http://127.0.0.1:{monitor_port}/api/status"
    demo_env = {**os.environ, "DEMO_HOST":"127.0.0.1", "DEMO_PORT":str(demo_port)}
    rows = []
    demo = monitor = None
    with tempfile.TemporaryDirectory() as temp:
        monitor_env = {**os.environ, "OPSPILOT_TARGET":demo_url, "OPSPILOT_DB":str(Path(temp)/"experiment.db"),
                       "OPSPILOT_INTERVAL":str(args.interval), "OPSPILOT_TIMEOUT":"0.5"}
        def start_demo():
            return subprocess.Popen([sys.executable, "demo_service.py"], cwd=ROOT, env=demo_env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            demo = start_demo()
            wait_until(lambda: get_json(demo_url), lambda x: x["status"] == "ok")
            monitor = subprocess.Popen([sys.executable, "-m", "uvicorn", "opspilot.app:app",
                                        "--host", "127.0.0.1", "--port", str(monitor_port),
                                        "--log-level", "warning"], cwd=ROOT, env=monitor_env)
            wait_until(lambda: get_json(monitor_url), lambda x: x["state"] == "healthy")
            for number in range(1, args.trials+1):
                # Stop the real process. The trigger timestamp precedes termination,
                # so the interval includes OS shutdown and monitoring detection.
                stop_trigger = time.time()
                stop(demo)
                snapshot = wait_until(lambda: get_json(monitor_url),
                                      lambda x: x["state"] == "unhealthy" and x["active_incidents"] == 1)
                incident = snapshot["incidents"][0]
                time.sleep(args.hold)
                start_trigger = time.time()
                demo = start_demo()
                recovered = wait_until(lambda: get_json(monitor_url),
                                       lambda x: x["state"] == "healthy" and x["active_incidents"] == 0)
                final = recovered["incidents"][0]
                assert final["id"] == incident["id"]
                assert recovered["total_incidents"] == number, "Duplicate or missing incident"
                row = {
                    "trial": number,
                    "check_interval_seconds": args.interval,
                    "stop_trigger_to_detection_seconds": round(incident["opened_at"]-stop_trigger, 3),
                    "restart_trigger_to_detection_seconds": round(final["resolved_at"]-start_trigger, 3),
                    "observed_incident_duration_seconds": round(final["resolved_at"]-final["opened_at"], 3),
                    "incident_count_deduplicated": recovered["total_incidents"],
                }
                rows.append(row)
                print(json.dumps(row), flush=True)
        finally:
            stop(monitor)
            stop(demo)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="") as fp:
        writer=csv.DictWriter(fp, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Mean stop-to-detection: {mean(r['stop_trigger_to_detection_seconds'] for r in rows):.3f}s")
    print(f"Mean restart-to-detection: {mean(r['restart_trigger_to_detection_seconds'] for r in rows):.3f}s")
    print("Saved:", args.output)


if __name__ == "__main__":
    main()
