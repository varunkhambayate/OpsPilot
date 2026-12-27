"use strict";
const $ = id => document.getElementById(id);
const fmtDate = value => value == null ? "—" : new Date(value * 1000).toLocaleString();
const duration = value => value == null ? "—" : value < 60 ? value.toFixed(1) + " s" : (value/60).toFixed(1) + " min";
const put = (id, value) => { $(id).textContent = value; };
function draw(data) {
  $("notice").hidden = !data.monitor_error;
  $("notice").textContent = "The monitoring process could not record a check.";
  put("target", data.target);
  const state = $("state");
  state.className = "pill " + data.state;
  state.textContent = {healthy:"Healthy",unhealthy:"Unhealthy",unknown:"Waiting for checks"}[data.state];
  put("rate", data.success_percent == null ? "—" : data.success_percent.toFixed(2) + "%");
  put("sample-count", data.sample_count + " of last 100 possible samples");
  put("latency", data.last_check ? data.last_check.latency_ms.toFixed(1) + " ms" : "—");
  put("code", "HTTP status " + (data.last_check?.status_code ?? "—"));
  put("active", data.active_incidents);
  put("total", data.total_incidents + " total recorded");
  put("recovery", duration(data.mean_observed_recovery_seconds));
  put("last-check", data.last_check ? "Last checked " + fmtDate(data.last_check.checked_at) : "Waiting for first sample");
  put("interval", data.interval_seconds);
  const history = data.checks.slice(-50);
  const grid = $("timeline");
  grid.replaceChildren();
  for (let i=0; i<50-history.length; i++) {
    const bar = document.createElement("span"); bar.className="bar"; bar.setAttribute("aria-hidden","true"); grid.append(bar);
  }
  for (const check of history) {
    const bar = document.createElement("span");
    bar.className = "bar " + (check.healthy ? "ok" : "down");
    bar.setAttribute("role","listitem");
    bar.title = fmtDate(check.checked_at) + " · " + (check.healthy ? "Healthy" : check.error || "Failed") + " · " + check.latency_ms + " ms";
    bar.setAttribute("aria-label",bar.title); grid.append(bar);
  }
  const body = $("incidents");
  body.replaceChildren();
  if (!data.incidents.length) {
    const row = body.insertRow(); const cell = row.insertCell(); cell.colSpan=5; cell.textContent="No incidents recorded.";
  }
  for (const incident of data.incidents) {
    const row=body.insertRow();
    row.insertCell().textContent="#" + incident.id + " · " + incident.reason;
    const badge=document.createElement("span");
    badge.className="pill "+(incident.resolved_at==null?"open":"resolved");
    badge.textContent=incident.resolved_at==null?"Open":"Resolved";
    row.insertCell().append(badge);
    row.insertCell().textContent=fmtDate(incident.opened_at);
    row.insertCell().textContent=fmtDate(incident.resolved_at);
    row.insertCell().textContent=duration(incident.duration_seconds);
  }
}
async function refresh() {
  try {
    const response = await fetch("/api/status", {cache:"no-store"});
    if (!response.ok) throw new Error("Status unavailable");
    draw(await response.json());
  } catch {
    $("notice").hidden=false;
    $("notice").textContent="Unable to reach OpsPilot. Check the monitoring process.";
  } finally { setTimeout(refresh,2000); }
}
refresh();
