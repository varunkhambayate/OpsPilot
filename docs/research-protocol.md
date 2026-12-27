# Research direction — early pilot, not a published paper

## Tentative title

**OpsPilot: A Lightweight HTTP Availability Monitor for Reproducible Incident Detection**

## Problem and question

Small engineering teams need timely, reliable visibility into HTTP outages without
a heavy monitoring stack. How does the configured probe interval affect the
observed time to detect a controlled service failure and subsequent recovery in a
lightweight local monitoring system?

## Method

The MVP runs a real independent Python HTTP service and a FastAPI monitor on
loopback. In each trial, the experiment:
1. Confirms the target is healthy.
2. Records the time just before stopping the target process.
3. Waits for OpsPilot to observe a failure and open an incident.
4. Holds the outage for a defined duration after detection.
5. Records the time just before restarting the process.
6. Waits for the first successful check and verifies that the incident is resolved.
7. Records stop-trigger-to-detection, restart-trigger-to-detection, observed
   incident duration, and the total incident count.

Measured time includes process startup/shutdown and probe scheduling delay;
it is not equivalent to exact network failure detection latency. The configured
interval is a sleep delay after each check, so the actual inter-check interval
includes probe execution time. All trial data are local and synthetic; no customer
or employer data are used.

## Initial pilot

See `../artifacts/pilot/outage_experiment.csv`. Three controlled process outages
were run in the development environment (Linux, Python 3.12), with a nominal
0.5-second interval, a 0.5-second timeout and a 1.5-second post-detection hold.

- Mean stop trigger to first detected failure: **0.447 seconds**
- Mean restart trigger to detected recovery: **0.442 seconds**
- Every trial produced exactly one incident, and all three resolved.

These observations are illustrative pilot results from one local run, not a
generalizable scientific result or an SLA. They were not measured on the user's
MacBook. No manual investigation comparison was performed.

## Follow-up controlled study

- Repeat at multiple intervals (e.g. 0.5, 1, 5 and 10 seconds) with at least
  20 randomized-phase trials per condition.
- Record machine, OS, Python version, probe timeout and load.
- Compare median and 95th-percentile detection/recovery delays, incident accuracy,
  and monitoring CPU/memory overhead.
- Add a sustained-failure vs single-failure detection policy and measure its
  tradeoff between false alarms and detection delay.
- Include brief transient faults, HTTP 503 responses, refusal, and timeout.
- Retain raw CSVs, experiment scripts, and versioned source. Document
  failures, confidence intervals, limitations, and reproducibility instructions.
- Survey related monitoring and incident management work before claiming novelty.
  Ask a university researcher or supervisor for feedback on the research question,
  methodology, and the appropriate publication venue.

## Publishing plan

1. Publish a clean versioned GitHub repository after choosing a license and reviewing
   the source and measured data.
2. Archive the tested software and reproducible research artifacts on a recognized
   research-output repository (e.g. Zenodo) after reviewing its terms and metadata.
3. Draft a short research report after the full study. A repository upload or DOI
   is not peer review; a formal paper requires a meaningful research contribution,
   appropriate related work, credible evaluation, and acceptance by the venue.

## Kubernetes extension (v0.2, planned experiment)

The local single-node kind deployment enables a second study: compare detection
and recovery under controlled process outages versus Kubernetes workload
outages. First run the Kubernetes smoke test to establish correctness. Then
record separate scenarios: intentional scale-to-zero and restore, and deletion
of a single demo pod while desired replicas remains one. Measure from command
trigger to first failing probe and first successful probe; for pod replacement,
record pod readiness time and whether continuous HTTP availability was
interrupted. A short outage can fall between polls: report missed detections
rather than inventing duration values. Also validate persistence of the
resolved incident through monitor pod replacement. Keep Kubernetes version,
resource settings, image tag, poll interval and raw observations with results.
The previous three pilot trials are process-based, not Kubernetes results.
