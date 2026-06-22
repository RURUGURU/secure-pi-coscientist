const healthEl = document.getElementById("health");
const caseSelect = document.getElementById("caseSelect");
const tokenInput = document.getElementById("tokenInput");
const runButton = document.getElementById("runButton");
const reportEl = document.getElementById("report");
const artifactsEl = document.getElementById("artifacts");
const timelineEl = document.getElementById("timeline");
const capabilitiesEl = document.getElementById("capabilities");
const goalTitleInput = document.getElementById("goalTitleInput");
const goalObjectiveInput = document.getElementById("goalObjectiveInput");
const goalMessageInput = document.getElementById("goalMessageInput");
const goalCommandInput = document.getElementById("goalCommandInput");
const goalCommandArgsInput = document.getElementById("goalCommandArgsInput");
const goalEvidenceRefsInput = document.getElementById("goalEvidenceRefsInput");
const resumeReasonInput = document.getElementById("resumeReasonInput");
const dataReviewReasonInput = document.getElementById("dataReviewReasonInput");
const createGoalButton = document.getElementById("createGoalButton");
const proposeStepButton = document.getElementById("proposeStepButton");
const approveStepButton = document.getElementById("approveStepButton");
const runApprovedStepButton = document.getElementById("runApprovedStepButton");
const finalizeReportButton = document.getElementById("finalizeReportButton");
const resumeGoalButton = document.getElementById("resumeGoalButton");
const acknowledgeDataReviewButton = document.getElementById("acknowledgeDataReviewButton");
const refreshGoalButton = document.getElementById("refreshGoalButton");
const goalStateEl = document.getElementById("goalState");
let currentGoal = null;
let currentProposal = null;
let goalEvents = [];
let goalEventCursor = 0;
let seenGoalEventIds = new Set();

async function checkHealth() {
  try {
    const res = await fetch("/api/health");
    const payload = await res.json();
    healthEl.textContent = payload.status === "ok" && payload.auth_required ? "token required" : payload.status === "ok" ? "ready" : "error";
    healthEl.dataset.state = payload.status === "ok" ? "ready" : "error";
  } catch {
    healthEl.textContent = "offline";
    healthEl.dataset.state = "error";
  }
}

function authHeaders() {
  const token = tokenInput.value.trim();
  if (!token) {
    window.sessionStorage.removeItem("pi_agent_web_token");
    return {};
  }
  window.sessionStorage.setItem("pi_agent_web_token", token);
  return {"Authorization": `Bearer ${token}`};
}

function renderArtifacts(paths) {
  const entries = Object.entries(paths || {});
  if (entries.length === 0) {
    artifactsEl.textContent = "No artifacts.";
    return;
  }
  artifactsEl.innerHTML = entries
    .map(([name, path]) => `<div><strong>${escapeHtml(name)}</strong><code>${escapeHtml(path)}</code></div>`)
    .join("");
}

function renderTimeline(events) {
  timelineEl.innerHTML = "";
  for (const event of events || []) {
    const item = document.createElement("li");
    const title = document.createElement("div");
    title.className = "event-title";
    title.textContent = event.event_type;
    const payload = document.createElement("pre");
    payload.textContent = JSON.stringify(event.payload || event.public_payload || {}, null, 2);
    item.append(title, payload);
    timelineEl.append(item);
  }
}

function renderGoal(payload, events) {
  const state = {
    goal: payload?.goal || currentGoal,
    proposal: payload?.proposal || currentProposal,
    last_event_seq: goalEventCursor,
    events: events || goalEvents,
  };
  goalStateEl.textContent = JSON.stringify(state, null, 2);
}

function resetGoalEventStream() {
  goalEvents = [];
  goalEventCursor = 0;
  seenGoalEventIds = new Set();
}

function appendGoalEvents(events) {
  for (const event of events || []) {
    const eventId = String(event.event_id || `${event.seq}:${event.event_type}`);
    if (seenGoalEventIds.has(eventId)) {
      continue;
    }
    seenGoalEventIds.add(eventId);
    goalEvents.push(event);
    const seq = Number(event.seq || 0);
    if (Number.isFinite(seq) && seq > goalEventCursor) {
      goalEventCursor = seq;
    }
  }
}

function renderCapabilities(capabilities) {
  const rows = capabilities || [];
  if (rows.length === 0) {
    capabilitiesEl.textContent = "No capability status.";
    return;
  }
  capabilitiesEl.innerHTML = rows
    .map((row) => {
      const stage = row.stage ? `<span>${escapeHtml(row.stage)}</span>` : "<span>-</span>";
      return `<div><strong>${escapeHtml(row.name)}</strong>${stage}<code>${escapeHtml(row.status)}</code></div>`;
    })
    .join("");
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function parseCommandArgs() {
  const raw = goalCommandArgsInput.value.trim();
  if (!raw) {
    return {};
  }
  const parsed = JSON.parse(raw);
  if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") {
    throw new Error("command args must be a JSON object");
  }
  return parsed;
}

function parseEvidenceRefs() {
  const raw = goalEvidenceRefsInput.value.trim();
  if (!raw) {
    return [];
  }
  if (raw.startsWith("[")) {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      throw new Error("evidence refs must be an array or comma-separated list");
    }
    return parsed.map((item) => String(item).trim()).filter(Boolean);
  }
  return raw.split(",").map((item) => item.trim()).filter(Boolean);
}

async function runDemo() {
  runButton.disabled = true;
  runButton.textContent = "Running...";
  reportEl.textContent = "Running...";
  timelineEl.innerHTML = "";
  artifactsEl.textContent = "Waiting for artifacts...";
  capabilitiesEl.textContent = "Waiting for capability status...";

  try {
    const res = await fetch("/api/run", {
      method: "POST",
      headers: {"Content-Type": "application/json", ...authHeaders()},
      body: JSON.stringify({
        case: caseSelect.value,
        backend: "llama_cpp",
      }),
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.detail || payload.error || "request failed");
    }
    reportEl.textContent = payload.report;
    renderArtifacts(payload.artifact_paths);
    renderCapabilities(payload.capabilities || payload.addons);
    renderTimeline(payload.events);
  } catch (err) {
    reportEl.textContent = `error=${err.message}`;
    artifactsEl.textContent = "No artifacts.";
    capabilitiesEl.textContent = "No capability status.";
  } finally {
    runButton.disabled = false;
    runButton.textContent = "Run Trace Demo";
  }
}

async function createGoal() {
  createGoalButton.disabled = true;
  try {
    const res = await fetch("/api/goals", {
      method: "POST",
      headers: {"Content-Type": "application/json", ...authHeaders()},
      body: JSON.stringify({
        title: goalTitleInput.value.trim(),
        objective: goalObjectiveInput.value.trim(),
      }),
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.error || "goal create failed");
    }
    currentGoal = payload.goal;
    currentProposal = null;
    resetGoalEventStream();
    await refreshGoalEvents();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    createGoalButton.disabled = false;
  }
}

async function proposeStep() {
  if (!currentGoal) {
    goalStateEl.textContent = "error=create goal first";
    return;
  }
  proposeStepButton.disabled = true;
  try {
    const commandArgs = parseCommandArgs();
    const evidenceRefs = parseEvidenceRefs();
    const res = await fetch(`/api/goals/${currentGoal.goal_id}/messages`, {
      method: "POST",
      headers: {"Content-Type": "application/json", ...authHeaders()},
      body: JSON.stringify({
        message: goalMessageInput.value.trim(),
        command: goalCommandInput.value.trim(),
        command_args: commandArgs,
        evidence_refs: evidenceRefs,
      }),
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.error || "proposal failed");
    }
    currentGoal = payload.goal;
    currentProposal = payload.proposal;
    await refreshGoalEvents();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    proposeStepButton.disabled = false;
  }
}

async function approveStep() {
  if (!currentGoal || !currentProposal) {
    goalStateEl.textContent = "error=no pending proposal";
    return;
  }
  approveStepButton.disabled = true;
  try {
    const res = await fetch(`/api/goals/${currentGoal.goal_id}/approve-proposal`, {
      method: "POST",
      headers: {"Content-Type": "application/json", ...authHeaders()},
      body: JSON.stringify({
        step_id: currentProposal.step_id,
        proposal_hash: currentProposal.proposal_hash,
      }),
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.error || "approval failed");
    }
    currentGoal = payload.goal;
    await refreshGoalEvents();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    approveStepButton.disabled = false;
  }
}

async function runApprovedStep() {
  if (!currentGoal || !currentProposal) {
    goalStateEl.textContent = "error=no approved proposal";
    return;
  }
  runApprovedStepButton.disabled = true;
  try {
    const res = await fetch(`/api/goals/${currentGoal.goal_id}/run-approved-step`, {
      method: "POST",
      headers: {"Content-Type": "application/json", ...authHeaders()},
      body: JSON.stringify({
        step_id: currentProposal.step_id,
        proposal_hash: currentProposal.proposal_hash,
      }),
    });
    const payload = await res.json();
    if (!res.ok) {
      if (payload.goal) {
        currentGoal = payload.goal;
        await refreshGoalEvents();
      }
      throw new Error(payload.error || "run approved step failed");
    }
    currentGoal = payload.goal;
    currentProposal = null;
    await refreshGoalEvents();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    runApprovedStepButton.disabled = false;
  }
}

async function finalizeReport() {
  if (!currentGoal) {
    goalStateEl.textContent = "error=create goal first";
    return;
  }
  finalizeReportButton.disabled = true;
  try {
    const res = await fetch(`/api/goals/${currentGoal.goal_id}/finalize-report`, {
      method: "POST",
      headers: {"Content-Type": "application/json", ...authHeaders()},
      body: JSON.stringify({
        title: `${currentGoal.title} final report`,
      }),
    });
    const payload = await res.json();
    if (!res.ok) {
      if (payload.goal) {
        currentGoal = payload.goal;
        await refreshGoalEvents();
      }
      throw new Error(payload.error || "finalize report failed");
    }
    currentGoal = payload.goal;
    reportEl.textContent = JSON.stringify(payload.worker_result.public_report || payload.worker_result, null, 2);
    await refreshGoalEvents();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    finalizeReportButton.disabled = false;
  }
}

async function resumeGoal() {
  if (!currentGoal) {
    goalStateEl.textContent = "error=create goal first";
    return;
  }
  resumeGoalButton.disabled = true;
  try {
    const res = await fetch(`/api/goals/${currentGoal.goal_id}/resume`, {
      method: "POST",
      headers: {"Content-Type": "application/json", ...authHeaders()},
      body: JSON.stringify({
        target_phase: "running",
        reason: resumeReasonInput.value.trim(),
      }),
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.error || "resume failed");
    }
    currentGoal = payload.goal;
    await refreshGoalEvents();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    resumeGoalButton.disabled = false;
  }
}

async function acknowledgeDataReview() {
  if (!currentGoal) {
    goalStateEl.textContent = "error=create goal first";
    return;
  }
  acknowledgeDataReviewButton.disabled = true;
  try {
    const res = await fetch(`/api/goals/${currentGoal.goal_id}/acknowledge-data-review`, {
      method: "POST",
      headers: {"Content-Type": "application/json", ...authHeaders()},
      body: JSON.stringify({
        reason: dataReviewReasonInput.value.trim(),
      }),
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.error || "data review acknowledgement failed");
    }
    currentGoal = payload.goal;
    await refreshGoalEvents();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    acknowledgeDataReviewButton.disabled = false;
  }
}

async function refreshGoalEvents() {
  if (!currentGoal) {
    resetGoalEventStream();
    renderGoal(null, []);
    renderTimeline([]);
    return;
  }
  const res = await fetch(`/api/goals/${currentGoal.goal_id}/events?cursor=${goalEventCursor}`, {
    headers: authHeaders(),
  });
  const payload = await res.json();
  if (!res.ok) {
    throw new Error(payload.error || "event refresh failed");
  }
  appendGoalEvents(payload.events);
  renderGoal({goal: currentGoal, proposal: currentProposal}, goalEvents);
  renderTimeline(goalEvents);
}

runButton.addEventListener("click", runDemo);
createGoalButton.addEventListener("click", createGoal);
proposeStepButton.addEventListener("click", proposeStep);
approveStepButton.addEventListener("click", approveStep);
runApprovedStepButton.addEventListener("click", runApprovedStep);
finalizeReportButton.addEventListener("click", finalizeReport);
resumeGoalButton.addEventListener("click", resumeGoal);
acknowledgeDataReviewButton.addEventListener("click", acknowledgeDataReview);
refreshGoalButton.addEventListener("click", () => {
  refreshGoalEvents().catch((err) => {
    goalStateEl.textContent = `error=${err.message}`;
  });
});
tokenInput.value = window.sessionStorage.getItem("pi_agent_web_token") || "";
checkHealth();
