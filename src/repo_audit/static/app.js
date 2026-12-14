"use strict";

const $ = (id) => document.getElementById(id);

const state = {
  config: null,
  session: null,
  plan: null,
  stream: null,
};

const LIVE_TYPES = [
  "plan",
  "plan_expired",
  "plan_rejected",
  "queued",
  "run_start",
  "scan",
  "compaction",
  "model_request",
  "model_response",
  "tool_call",
  "model_error",
  "run_error",
  "run_end",
];

const REPLAY_TYPES = [
  "run_start",
  "scan",
  "compaction",
  "model_request",
  "model_response",
  "tool_call",
  "model_error",
  "run_end",
];

async function api(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!response.ok) {
    const detail = (data && data.detail) || response.statusText || "request failed";
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

function setStatus(message, kind = "") {
  const node = $("status");
  node.textContent = message || "";
  node.className = "status " + kind;
}

function setBadge(mode) {
  const node = $("mode-badge");
  const replay = mode === "replay";
  node.textContent = replay ? "RECORDED REPLAY" : "LIVE";
  node.className = "badge " + (replay ? "badge-replay" : "badge-live");
}

function resetTimeline() {
  $("timeline").replaceChildren();
  $("report").hidden = true;
  $("report").replaceChildren();
}

function addEvent(type, data) {
  const row = document.createElement("div");
  row.className = "event event-" + type;
  const label = document.createElement("span");
  label.className = "event-type";
  label.textContent = type;
  const body = document.createElement("span");
  body.className = "event-body";
  body.textContent = describe(type, data);
  row.append(label, body);
  $("timeline").append(row);
  $("timeline").scrollTop = $("timeline").scrollHeight;
}

function describe(type, data) {
  switch (type) {
    case "plan":
      return `${data.source} · ${data.scope.files} files · ${data.scope.candidates} candidates`;
    case "plan_expired":
      return "the approval window expired; no model was called";
    case "plan_rejected":
      return "the plan was rejected; no model was called";
    case "queued":
      return `waiting for the current audit · position ${data.position}`;
    case "run_start":
      return `${data.mode || "live"} · ${data.source} · ${data.files} files · ${data.model}`;
    case "scan":
      return `${data.candidates.length} candidates · checks ${data.checks_passed}/${data.checks_total}`;
    case "compaction":
      return `~${data.estimated_tokens} tokens · kept ${data.kept_results}, dropped ${data.dropped_results}`;
    case "model_request":
      return `call ${data.call} · ~${data.estimated_tokens} tokens · ${data.remaining_wall_seconds}s left`;
    case "model_response": {
      const calls = (data.tool_calls || []).map((call) => call.name).join(", ");
      return `call ${data.call} · ${calls || "text"} · ${data.prompt_tokens ?? "?"} prompt tokens`;
    }
    case "tool_call":
      return `${data.name} · ${data.ok ? "ok" : "error"} · ${data.duration_ms} ms`;
    case "model_error":
    case "run_error":
      return data.error || "error";
    case "run_end":
      return `${data.stop_reason} · ${data.findings} finding(s) · ${data.duration_seconds}s`;
    default:
      return JSON.stringify(data);
  }
}

function renderScope(plan) {
  const scope = plan.scope;
  const container = $("scope");
  container.replaceChildren();
  container.hidden = false;

  const lines = [
    `Repository: ${plan.source}`,
    `Commit: ${plan.commit || "unknown"}`,
    `Files: ${scope.files} · ${Math.round(scope.bytes / 1024)} KB`,
    `Candidates: ${scope.candidates} · checks ${scope.checks_passed}/${scope.checks_total}`,
    `Budget: ${scope.budget.max_tool_calls} tools · ${scope.budget.max_prompt_tokens} prompt tokens · ${scope.budget.max_wall_seconds}s`,
  ];
  for (const line of lines) {
    const node = document.createElement("p");
    node.textContent = line;
    container.append(node);
  }

  if (plan.candidates && plan.candidates.length) {
    const list = document.createElement("ul");
    for (const candidate of plan.candidates) {
      const item = document.createElement("li");
      item.textContent = `[${candidate.severity}] ${candidate.rule} · ${candidate.path}:${candidate.line_start} · ${candidate.title}`;
      list.append(item);
    }
    container.append(list);
  }
}

function renderReport(report) {
  const container = $("report");
  container.replaceChildren();
  container.hidden = false;

  const heading = document.createElement("h3");
  heading.textContent = `Report · ${report.stop_reason}${report.partial ? " · PARTIAL" : ""}`;
  container.append(heading);

  if (report.mode === "replay") {
    const label = document.createElement("p");
    label.className = "replay-label";
    label.textContent = "Recorded replay — not a live audit.";
    container.append(label);
  }

  if (report.summary) {
    const summary = document.createElement("p");
    summary.textContent = report.summary;
    container.append(summary);
  }

  if (!report.findings.length) {
    const none = document.createElement("p");
    none.className = "muted";
    none.textContent = "No validated findings.";
    container.append(none);
  }

  for (const finding of report.findings) {
    const card = document.createElement("article");
    card.className = "finding severity-" + finding.severity;

    const title = document.createElement("h4");
    title.textContent = `[${finding.severity.toUpperCase()}] ${finding.title}`;

    const where = document.createElement("p");
    where.className = "muted";
    where.textContent = `${finding.category} · ${finding.path}:${finding.line_start}-${finding.line_end}`;

    const snippet = document.createElement("pre");
    snippet.textContent = finding.snippet;

    const fix = document.createElement("p");
    fix.textContent = `Fix: ${finding.recommendation}`;

    card.append(title, where, snippet, fix);
    container.append(card);
  }

  if (report.rejected.length) {
    const rejectedTitle = document.createElement("h4");
    rejectedTitle.textContent = `Rejected findings (${(report.rejected_rate * 100).toFixed(1)}%)`;
    container.append(rejectedTitle);

    const list = document.createElement("ul");
    for (const item of report.rejected) {
      const entry = document.createElement("li");
      entry.textContent = `${item.path || "unknown path"} — ${item.reason}`;
      list.append(entry);
    }
    container.append(list);
  }

  const budget = report.budget;
  const budgetLine = document.createElement("p");
  budgetLine.className = "muted";
  budgetLine.textContent = `Budget: ${budget.tool_calls}/${budget.max_tool_calls} tools · ${budget.prompt_tokens}/${budget.max_prompt_tokens} prompt tokens · ${budget.wall_seconds.toFixed(1)}s`;
  container.append(budgetLine);

  if (report.trace_path) {
    const trace = document.createElement("p");
    trace.className = "muted";
    trace.textContent = `Trace: ${report.trace_path}`;
    container.append(trace);
  }

  const download = document.createElement("button");
  download.type = "button";
  download.className = "ghost";
  download.textContent = "Download report (JSON)";
  download.addEventListener("click", () => downloadReport(report));
  container.append(download);
}

function downloadReport(report) {
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `repo-audit-${report.trace_id}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

function closeStream() {
  if (state.stream) {
    state.stream.close();
    state.stream = null;
  }
}

async function refreshSession() {
  state.session = await api("/api/access/status");
  const authenticated = Boolean(state.session.authenticated);
  $("access-form").hidden = authenticated;
  $("audit-form").hidden = !authenticated;

  if (authenticated) {
    $("session").textContent = `Invitation ${state.session.invite_id} · ${state.session.remaining} audit(s) left`;
  } else if (state.session.reason === "no_session") {
    $("session").textContent = "Enter an invitation code to run a live audit.";
  } else {
    $("session").textContent = `Invitation unavailable: ${state.session.reason}`;
  }
}

function handleLiveEvent(type, data) {
  if (type === "plan") {
    state.plan = data;
    renderScope(data);
    $("approve").disabled = false;
    $("approval").hidden = false;
    setStatus("Review the scope, then approve. No model tokens spent yet.");
    return;
  }

  if (type === "run_start") {
    setBadge(data.mode || "live");
  }
  if (type === "queued") {
    setStatus(data.message || "Waiting for the current audit to finish.");
  }
  addEvent(type, data);

  if (type === "run_end") {
    closeStream();
    $("approval").hidden = true;
    if (data.report) {
      renderReport(data.report);
    }
    setStatus("Audit finished.");
    return;
  }

  if (type === "run_error" || type === "plan_expired" || type === "plan_rejected") {
    closeStream();
    $("approval").hidden = true;
    setStatus(data.error || describe(type, data), "error");
  }
}

function openLiveStream(planId) {
  closeStream();
  const stream = new EventSource(`/api/audit/${encodeURIComponent(planId)}/events`);
  state.stream = stream;
  for (const type of LIVE_TYPES) {
    stream.addEventListener(type, (event) => {
      try {
        handleLiveEvent(type, JSON.parse(event.data));
      } catch {
        setStatus("Malformed event from the server.", "error");
      }
    });
  }
}

function playReplay(trace) {
  closeStream();
  resetTimeline();
  setBadge("replay");
  setStatus("Replaying a recorded trace. No model is called.");

  const stream = new EventSource(`/api/traces/${encodeURIComponent(trace.id)}/events`);
  state.stream = stream;
  for (const type of REPLAY_TYPES) {
    stream.addEventListener(type, (event) => {
      const data = JSON.parse(event.data);
      addEvent(type, data);
      if (type === "run_end") {
        closeStream();
        if (data.report) {
          renderReport(data.report);
        }
        setStatus("Recorded replay finished. No model was called.");
      }
    });
  }
}

async function loadReplays() {
  const data = await api("/api/traces");
  const container = $("replays");
  container.replaceChildren();

  if (!data.traces.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No recorded traces are available.";
    container.append(empty);
    return;
  }

  for (const trace of data.traces) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "replay";

    const title = document.createElement("strong");
    title.textContent = trace.source || trace.id;

    const meta = document.createElement("span");
    meta.textContent = `${trace.model || "unknown model"} · ${trace.stop_reason || "?"} · ${trace.findings} finding(s) · ${trace.duration_seconds ?? "?"}s`;

    button.append(title, meta);
    button.addEventListener("click", () => playReplay(trace));
    container.append(button);
  }
}

$("access-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  try {
    await api("/api/access", { method: "POST", body: new URLSearchParams(new FormData(form)) });
    form.reset();
    await refreshSession();
    setStatus("Invitation accepted.");
  } catch (error) {
    setStatus(error.message, "error");
  }
});

$("audit-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = $("url").value.trim();
  if (!url) {
    return;
  }
  resetTimeline();
  setBadge("live");
  $("approval").hidden = true;
  setStatus("Cloning and scanning…");
  try {
    const plan = await api("/api/audit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    state.plan = plan;
    renderScope(plan);
    openLiveStream(plan.plan_id);
  } catch (error) {
    setStatus(error.message, "error");
  }
});

$("approve").addEventListener("click", async () => {
  if (!state.plan) {
    return;
  }
  $("approval").hidden = true;
  $("approve").disabled = true;
  setStatus("Approved. Running the bounded audit…");
  try {
    await api(`/api/audit/${encodeURIComponent(state.plan.plan_id)}/approve`, { method: "POST" });
  } catch (error) {
    setStatus(error.message, "error");
    closeStream();
  }
});

$("reject").addEventListener("click", async () => {
  if (!state.plan) {
    return;
  }
  $("approval").hidden = true;
  try {
    await api(`/api/audit/${encodeURIComponent(state.plan.plan_id)}/reject`, { method: "POST" });
  } catch (error) {
    setStatus(error.message, "error");
  }
});

async function init() {
  try {
    state.config = await api("/api/config");
    const budget = state.config.budget;
    $("budget-badge").textContent = `${budget.max_tool_calls} tools · ${budget.max_prompt_tokens} tokens · ${budget.max_wall_seconds}s`;
    await refreshSession();
    await loadReplays();
  } catch (error) {
    setStatus("Could not load the API: " + error.message, "error");
  }
}

init();
