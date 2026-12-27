"""Run a single monitor worker and expose a read-only dashboard/API."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .monitor import Store, probe, validate_target

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    target = validate_target(os.getenv("OPSPILOT_TARGET", "http://127.0.0.1:8001/health"))
    interval = float(os.getenv("OPSPILOT_INTERVAL", "5"))
    timeout = float(os.getenv("OPSPILOT_TIMEOUT", "3"))
    if not 0.2 <= interval <= 3600 or not 0.1 <= timeout <= 30:
        raise ValueError("interval must be 0.2–3600s and timeout 0.1–30s")
    app.state.target = target
    app.state.interval = interval
    app.state.store = Store(os.getenv("OPSPILOT_DB", str(ROOT / "data" / "opspilot.db")))
    app.state.monitor_error = False

    async def monitor():
        previous = None
        while True:
            try:
                observation = await asyncio.to_thread(probe, target, timeout)
                await asyncio.to_thread(app.state.store.record, target, observation)
                app.state.monitor_error = False
                if observation.healthy != previous:
                    log.info("Target state changed: %s (%s)",
                             "healthy" if observation.healthy else "unhealthy",
                             observation.status_code or observation.error)
                previous = observation.healthy
            except Exception:
                app.state.monitor_error = True
                log.exception("Monitoring check failed")
            await asyncio.sleep(interval)

    task = asyncio.create_task(monitor())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="OpsPilot", version=__version__, lifespan=lifespan,
              docs_url="/docs", redoc_url=None)
app.mount("/assets", StaticFiles(directory=ROOT / "web"), name="assets")


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/health")
def health(request: Request):
    """Health of the monitor itself; the monitored service can be unhealthy."""
    from fastapi.responses import JSONResponse
    unhealthy = request.app.state.monitor_error
    return JSONResponse({"status": "degraded" if unhealthy else "ok"},
                        status_code=503 if unhealthy else 200)


@app.get("/api/status")
def status(request: Request):
    payload = request.app.state.store.snapshot(request.app.state.target)
    payload["interval_seconds"] = request.app.state.interval
    payload["monitor_error"] = request.app.state.monitor_error
    return payload
