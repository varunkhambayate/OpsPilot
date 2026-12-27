# Initial controlled outage pilot

Run: 3 trials, 0.5 s configured interval, 0.5 s timeout, 1.5 s hold after detection.

Environment: Linux 6.18.64 x86_64; Python 3.12.16; FastAPI 0.141.1; Uvicorn 0.52.1.
This is one local run, not a benchmark of the user's M2 laptop.

Reproduce:

```bash
python scripts/outage_experiment.py --trials 3 --interval 0.5 --output artifacts/local/outage_experiment.csv
```

All three outages had one incident each and recovered. The CSV contains actual measured
values. See the research protocol for measurement definitions and limitations.
