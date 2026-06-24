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
const consoleTranscript = document.getElementById("consoleTranscript");
const consoleInput = document.getElementById("consoleInput");
const consoleSendButton = document.getElementById("consoleSendButton");
const consoleApproveRunButton = document.getElementById("consoleApproveRunButton");
const consoleFinalizeButton = document.getElementById("consoleFinalizeButton");
const startGuidedDemoButton = document.getElementById("startGuidedDemoButton");
const continueGuidedFlowButton = document.getElementById("continueGuidedFlowButton");
const agentConversationEl = document.getElementById("agentConversation");
const approvalQueueEl = document.getElementById("approvalQueue");
const guidedDemoPrompt = "안저영상 synthetic manifest를 점검하고 공개 가능한 리포트까지 만들어줘.";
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

function eventPayload(event) {
  return event?.public_payload || event?.payload || {};
}

function compactJson(value) {
  return JSON.stringify(value || {}, null, 2);
}

function describeGoalEvent(event) {
  const payload = eventPayload(event);
  const card = payload.public_card || {};
  const report = payload.public_report || {};
  const publicEvent = payload.public_event || {};
  const eventType = String(event.event_type || "event");
  const command = String(payload.command || card.analysis_type || publicEvent.event_type || "");
  const stepId = payload.step_id ? String(payload.step_id) : "";
  const status = String(card.status || report.status || payload.worker_status || "");

  if (eventType === "goal_created") {
    return {
      actor: "PI",
      title: "Goal created",
      text: String(payload.objective || payload.title || "Goal session started."),
      tone: "neutral",
    };
  }
  if (eventType === "step_proposed") {
    return {
      actor: "PI",
      title: `Proposed ${String(payload.command || "step")}`,
      text: String(payload.summary || "A step is ready for human approval."),
      tone: "pending",
      details: {
        step_id: stepId,
        command_args: payload.command_args,
        evidence_refs: payload.evidence_refs,
      },
    };
  }
  if (eventType === "human_approval_required") {
    return {
      actor: "Human Gate",
      title: "Approval required",
      text: "Review the proposed step before the worker can run it.",
      tone: "pending",
      details: {step_id: stepId, proposal_hash: payload.proposal_hash},
    };
  }
  if (eventType === "proposal_approved") {
    return {
      actor: "Human",
      title: "Step approved",
      text: "The proposed step was approved for execution.",
      tone: "ok",
      details: {step_id: stepId},
    };
  }
  if (eventType === "step_started") {
    return {
      actor: "Secure Worker",
      title: "Step started",
      text: "The approved capability is running inside the worker boundary.",
      tone: "neutral",
      details: {step_id: stepId},
    };
  }
  if (eventType === "step_result_card") {
    return {
      actor: "Secure Worker",
      title: `${command || "Step"} returned ${status || "result"}`,
      text: String(card.summary || "A public result card was released."),
      tone: status === "ok" ? "ok" : status === "needs_review" ? "pending" : "blocked",
      details: card,
    };
  }
  if (eventType === "data_preflight_review_acknowledged") {
    return {
      actor: "Human",
      title: "Data review acknowledged",
      text: String(payload.reason || "The public aggregate caveat was reviewed."),
      tone: "ok",
      details: {preflight_event_id: payload.preflight_event_id},
    };
  }
  if (eventType === "llm_unavailable") {
    return {
      actor: "Local LLM",
      title: "LLM waiting",
      text: "The approved LLM step is waiting for llama.cpp availability.",
      tone: "pending",
      details: payload,
    };
  }
  if (eventType === "llm_public_event") {
    return {
      actor: "Local LLM",
      title: "Public LLM event",
      text: String(publicEvent.summary || publicEvent.title || "A public-safe LLM event was released."),
      tone: "ok",
      details: publicEvent,
    };
  }
  if (eventType === "final_report_ready") {
    return {
      actor: "Reporter",
      title: "Final report ready",
      text: String(report.summary || "The final public report was released."),
      tone: "ok",
      details: report,
    };
  }
  if (eventType.includes("blocked") || eventType.includes("failed") || eventType.includes("unavailable")) {
    return {
      actor: "PI Guard",
      title: `Blocked: ${eventType}`,
      text: String(payload.reason || "The goal needs operator review before continuing."),
      tone: "blocked",
      details: payload,
    };
  }
  return {
    actor: "System",
    title: eventType,
    text: "Public event recorded.",
    tone: "neutral",
    details: payload,
  };
}

function renderAgentConversation(events) {
  const rows = (events || []).map(describeGoalEvent);
  if (rows.length === 0) {
    agentConversationEl.innerHTML = '<div class="empty-state">Send a request to see PI, worker, Sentinel, and reporter events.</div>';
    return;
  }
  agentConversationEl.innerHTML = "";
  for (const row of rows) {
    const item = document.createElement("div");
    item.className = `agent-turn ${row.tone}`;
    const meta = document.createElement("div");
    meta.className = "agent-turn-meta";
    const actor = document.createElement("strong");
    actor.textContent = row.actor;
    const title = document.createElement("span");
    title.textContent = row.title;
    meta.append(actor, title);
    const text = document.createElement("p");
    text.textContent = row.text;
    item.append(meta, text);
    if (row.details && Object.keys(row.details).length > 0) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = "Public payload";
      const pre = document.createElement("pre");
      pre.textContent = compactJson(row.details);
      details.append(summary, pre);
      item.append(details);
    }
    agentConversationEl.append(item);
  }
  agentConversationEl.scrollTop = agentConversationEl.scrollHeight;
}

function latestUnacknowledgedReviewEvent() {
  const acknowledgedIds = new Set();
  for (const event of goalEvents) {
    const payload = eventPayload(event);
    if (event.event_type === "data_preflight_review_acknowledged" && payload.preflight_event_id) {
      acknowledgedIds.add(String(payload.preflight_event_id));
    }
  }
  for (const event of [...goalEvents].reverse()) {
    const payload = eventPayload(event);
    const card = payload.public_card || {};
    if (
      event.event_type === "step_result_card"
      && card.status === "needs_review"
      && card.analysis_type === "dataset_preflight"
      && !acknowledgedIds.has(String(event.event_id || ""))
    ) {
      return event;
    }
  }
  return null;
}

function makeApprovalItem({tone, title, text, action, actionLabel, details}) {
  const item = document.createElement("div");
  item.className = `approval-item ${tone || "pending"}`;
  const heading = document.createElement("strong");
  heading.textContent = title;
  const body = document.createElement("p");
  body.textContent = text;
  item.append(heading, body);
  if (details) {
    const pre = document.createElement("pre");
    pre.textContent = compactJson(details);
    item.append(pre);
  }
  if (action) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.action = action;
    button.textContent = actionLabel;
    item.append(button);
  }
  return item;
}

function renderApprovalQueue() {
  approvalQueueEl.innerHTML = "";
  const items = [];
  if (currentProposal && currentGoal?.phase === "waiting_approval") {
    items.push(makeApprovalItem({
      tone: "pending",
      title: `Step approval: ${currentProposal.command}`,
      text: currentProposal.summary || "Review the proposed command before worker execution.",
      action: "approve-run",
      actionLabel: "Approve Step & Run",
      details: {
        step_id: currentProposal.step_id,
        command_args: currentProposal.command_args,
        evidence_refs: currentProposal.evidence_refs,
      },
    }));
  }
  const reviewEvent = latestUnacknowledgedReviewEvent();
  if (reviewEvent) {
    const payload = eventPayload(reviewEvent);
    const card = payload.public_card || {};
    items.push(makeApprovalItem({
      tone: "pending",
      title: "Special review required",
      text: String(card.summary || "A public aggregate caveat needs human acknowledgement before the report can close."),
      action: "ack-review",
      actionLabel: "Approve Review",
      details: {
        preflight_event_id: reviewEvent.event_id,
        card_id: card.card_id,
        caveats: card.caveats || [],
      },
    }));
  }
  if (currentGoal?.phase === "waiting_for_llm") {
    items.push(makeApprovalItem({
      tone: "pending",
      title: "Local LLM waiting",
      text: "Start llama.cpp, then resume or retry the approved step.",
      details: {llm_status: currentGoal.llm_status},
    }));
  }
  if (currentGoal?.phase === "reviewing" && !reviewEvent) {
    items.push(makeApprovalItem({
      tone: "ok",
      title: "Report can be finalized",
      text: "All current public evidence is ready for the final report.",
      action: "finalize",
      actionLabel: "Finalize Report",
    }));
  }
  if (currentGoal?.phase === "blocked") {
    items.push(makeApprovalItem({
      tone: "blocked",
      title: "Goal blocked",
      text: String(currentGoal.blocked_reason || "Operator review is required before continuing."),
      action: "resume",
      actionLabel: "Resume Goal",
      details: {blocked_reason: currentGoal.blocked_reason},
    }));
  }
  if (items.length === 0) {
    approvalQueueEl.innerHTML = '<div class="empty-state">No approval requests.</div>';
    return;
  }
  for (const item of items) {
    approvalQueueEl.append(item);
  }
}

function renderDerivedViews() {
  renderAgentConversation(goalEvents);
  renderApprovalQueue();
}

function resetGoalEventStream() {
  goalEvents = [];
  goalEventCursor = 0;
  seenGoalEventIds = new Set();
  renderDerivedViews();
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

function addConsoleMessage(role, text, details) {
  const item = document.createElement("div");
  item.className = `console-message ${role}`;
  const label = document.createElement("strong");
  label.textContent = role === "user" ? "You" : "PI";
  const body = document.createElement("p");
  body.textContent = text;
  item.append(label, body);
  if (details !== undefined) {
    const detail = document.createElement("pre");
    detail.textContent = typeof details === "string" ? details : JSON.stringify(details, null, 2);
    item.append(detail);
  }
  consoleTranscript.append(item);
  consoleTranscript.scrollTop = consoleTranscript.scrollHeight;
}

function latestPublicCardRefs() {
  const refsById = new Map();
  for (const event of goalEvents) {
    const card = event?.public_payload?.public_card;
    if (!card || !card.card_id) {
      continue;
    }
    refsById.set(String(card.card_id), {
      id: String(card.card_id),
      type: "DataAnalysisCard",
      summary: String(card.summary || card.title || card.card_id),
      source_event_id: String(event.event_id || ""),
    });
  }
  return Array.from(refsById.values());
}

function buildConsoleProposal(message) {
  const refs = latestPublicCardRefs();
  const lower = message.toLowerCase();
  if (refs.length > 0 && /(hypothesis|가설|제안|llm|다음)/i.test(message)) {
    return {
      message,
      command: "propose_hypothesis",
      command_args: {
        goal: currentGoal?.objective || message,
        evidence_bundle: {refs},
      },
      evidence_refs: refs.map((ref) => ref.id),
    };
  }
  if (/(metric|metrics|auc|성능|지표)/i.test(lower)) {
    return {
      message,
      command: "analyze_metrics",
      command_args: {metrics_id: "baseline-metrics"},
      evidence_refs: refs.length ? refs.map((ref) => ref.id) : ["operator-question"],
    };
  }
  return {
    message,
    command: "analyze_data",
    command_args: {manifest_id: "synthetic-demo"},
    evidence_refs: ["operator-question"],
  };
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

async function createGoalRequest(title, objective) {
  const res = await fetch("/api/goals", {
    method: "POST",
    headers: {"Content-Type": "application/json", ...authHeaders()},
    body: JSON.stringify({title, objective}),
  });
  const payload = await res.json();
  if (!res.ok) {
    throw new Error(payload.error || "goal create failed");
  }
  currentGoal = payload.goal;
  currentProposal = null;
  resetGoalEventStream();
  await refreshGoalEvents();
  return payload;
}

async function proposeStepRequest(plan) {
  const res = await fetch(`/api/goals/${currentGoal.goal_id}/messages`, {
    method: "POST",
    headers: {"Content-Type": "application/json", ...authHeaders()},
    body: JSON.stringify({
      message: plan.message,
      command: plan.command,
      command_args: plan.command_args,
      evidence_refs: plan.evidence_refs,
    }),
  });
  const payload = await res.json();
  if (!res.ok) {
    throw new Error(payload.error || "proposal failed");
  }
  currentGoal = payload.goal;
  currentProposal = payload.proposal;
  await refreshGoalEvents();
  return payload;
}

async function sendConsoleMessage() {
  const message = consoleInput.value.trim();
  if (!message) {
    return;
  }
  consoleSendButton.disabled = true;
  addConsoleMessage("user", message);
  try {
    if (!currentGoal) {
      const title = message.length > 60 ? `${message.slice(0, 57)}...` : message;
      const goalPayload = await createGoalRequest(title, message);
      goalTitleInput.value = goalPayload.goal.title;
      goalObjectiveInput.value = goalPayload.goal.objective;
      addConsoleMessage("assistant", "Goal created.", {goal_id: goalPayload.goal.goal_id});
    }
    const plan = buildConsoleProposal(message);
    const proposalPayload = await proposeStepRequest(plan);
    goalMessageInput.value = plan.message;
    goalCommandInput.value = plan.command;
    goalCommandArgsInput.value = JSON.stringify(plan.command_args, null, 2);
    goalEvidenceRefsInput.value = plan.evidence_refs.join(",");
    addConsoleMessage("assistant", `Proposed ${proposalPayload.proposal.command}.`, proposalPayload.proposal);
    return true;
  } catch (err) {
    addConsoleMessage("assistant", `error=${err.message}`);
    return false;
  } finally {
    consoleSendButton.disabled = false;
  }
}

async function approveAndRunConsoleStep() {
  if (!currentGoal || !currentProposal) {
    addConsoleMessage("assistant", "No pending proposal.");
    return false;
  }
  consoleApproveRunButton.disabled = true;
  try {
    await approveCurrentProposal();
    const runPayload = await runCurrentProposal();
    const workerResult = runPayload.worker_result || {};
    const publicCard = workerResult.public_card || {};
    if (publicCard.status === "needs_review") {
      addConsoleMessage("assistant", "Worker returned a public aggregate caveat. Review the Approval Queue before finalizing.", workerResult);
    } else {
      addConsoleMessage("assistant", `Ran ${workerResult.command || "approved step"}.`, workerResult);
    }
    return true;
  } catch (err) {
    addConsoleMessage("assistant", `error=${err.message}`);
    return false;
  } finally {
    consoleApproveRunButton.disabled = false;
  }
}

async function finalizeConsoleReport() {
  if (!currentGoal) {
    addConsoleMessage("assistant", "Create a goal first.");
    return false;
  }
  consoleFinalizeButton.disabled = true;
  try {
    const payload = await finalizeCurrentReport();
    addConsoleMessage("assistant", "Final report ready.", payload.worker_result.public_report || payload.worker_result);
    return true;
  } catch (err) {
    addConsoleMessage("assistant", `error=${err.message}`);
    return false;
  } finally {
    consoleFinalizeButton.disabled = false;
  }
}

async function startGuidedDemo() {
  startGuidedDemoButton.disabled = true;
  try {
    if (currentGoal?.phase === "completed") {
      currentGoal = null;
      currentProposal = null;
      resetGoalEventStream();
      reportEl.textContent = "Finalize a goal to see the report.";
      addConsoleMessage("assistant", "Starting a new guided flow.");
    }
    if (currentGoal && currentGoal.phase !== "completed") {
      addConsoleMessage("assistant", "A goal is already active. Use Continue Guided Flow for the next step.");
      return false;
    }
    consoleInput.value = guidedDemoPrompt;
    addConsoleMessage("assistant", "Starting the synthetic guided flow.");
    return await sendConsoleMessage();
  } finally {
    startGuidedDemoButton.disabled = false;
  }
}

async function continueGuidedFlow() {
  continueGuidedFlowButton.disabled = true;
  try {
    if (!currentGoal) {
      return await startGuidedDemo();
    }
    if (currentProposal && currentGoal.phase === "waiting_approval") {
      const didRun = await approveAndRunConsoleStep();
      if (didRun && currentGoal?.phase === "reviewing" && !latestUnacknowledgedReviewEvent()) {
        return await finalizeConsoleReport();
      }
      return didRun;
    }
    if (latestUnacknowledgedReviewEvent()) {
      const didAcknowledge = await acknowledgeLatestReviewFromQueue();
      if (didAcknowledge && currentGoal?.phase === "reviewing") {
        return await finalizeConsoleReport();
      }
      return didAcknowledge;
    }
    if (currentGoal.phase === "reviewing") {
      return await finalizeConsoleReport();
    }
    if (currentGoal.phase === "blocked") {
      addConsoleMessage("assistant", "The goal is blocked. Review the Approval Queue before resuming.");
      return false;
    }
    if (currentGoal.phase === "completed") {
      addConsoleMessage("assistant", "This guided flow is already complete.");
      return true;
    }
    addConsoleMessage("assistant", `Waiting at phase=${currentGoal.phase}.`);
    return false;
  } finally {
    continueGuidedFlowButton.disabled = false;
  }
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
    await createGoalRequest(goalTitleInput.value.trim(), goalObjectiveInput.value.trim());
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
    await proposeStepRequest({
      message: goalMessageInput.value.trim(),
      command: goalCommandInput.value.trim(),
      command_args: commandArgs,
      evidence_refs: evidenceRefs,
    });
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    proposeStepButton.disabled = false;
  }
}

async function approveCurrentProposal() {
  if (!currentGoal || !currentProposal) {
    throw new Error("no pending proposal");
  }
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
  return payload;
}

async function approveStep() {
  if (!currentGoal || !currentProposal) {
    goalStateEl.textContent = "error=no pending proposal";
    return;
  }
  approveStepButton.disabled = true;
  try {
    await approveCurrentProposal();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    approveStepButton.disabled = false;
  }
}

async function runCurrentProposal() {
  if (!currentGoal || !currentProposal) {
    throw new Error("no approved proposal");
  }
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
  return payload;
}

async function runApprovedStep() {
  if (!currentGoal || !currentProposal) {
    goalStateEl.textContent = "error=no approved proposal";
    return;
  }
  runApprovedStepButton.disabled = true;
  try {
    await runCurrentProposal();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    runApprovedStepButton.disabled = false;
  }
}

async function finalizeCurrentReport() {
  if (!currentGoal) {
    throw new Error("create goal first");
  }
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
  return payload;
}

async function finalizeReport() {
  finalizeReportButton.disabled = true;
  try {
    await finalizeCurrentReport();
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    finalizeReportButton.disabled = false;
  }
}

async function resumeGoalRequest(reason) {
  if (!currentGoal) {
    throw new Error("create goal first");
  }
  const res = await fetch(`/api/goals/${currentGoal.goal_id}/resume`, {
    method: "POST",
    headers: {"Content-Type": "application/json", ...authHeaders()},
    body: JSON.stringify({
      target_phase: "running",
      reason,
    }),
  });
  const payload = await res.json();
  if (!res.ok) {
    throw new Error(payload.error || "resume failed");
  }
  currentGoal = payload.goal;
  await refreshGoalEvents();
  return payload;
}

async function resumeGoal() {
  resumeGoalButton.disabled = true;
  try {
    await resumeGoalRequest(resumeReasonInput.value.trim());
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    resumeGoalButton.disabled = false;
  }
}

async function acknowledgeDataReviewRequest(reason) {
  if (!currentGoal) {
    throw new Error("create goal first");
  }
  const res = await fetch(`/api/goals/${currentGoal.goal_id}/acknowledge-data-review`, {
    method: "POST",
    headers: {"Content-Type": "application/json", ...authHeaders()},
    body: JSON.stringify({reason}),
  });
  const payload = await res.json();
  if (!res.ok) {
    throw new Error(payload.error || "data review acknowledgement failed");
  }
  currentGoal = payload.goal;
  await refreshGoalEvents();
  return payload;
}

async function acknowledgeDataReview() {
  acknowledgeDataReviewButton.disabled = true;
  try {
    await acknowledgeDataReviewRequest(dataReviewReasonInput.value.trim());
  } catch (err) {
    goalStateEl.textContent = `error=${err.message}`;
  } finally {
    acknowledgeDataReviewButton.disabled = false;
  }
}

async function acknowledgeLatestReviewFromQueue() {
  const reviewEvent = latestUnacknowledgedReviewEvent();
  if (!reviewEvent) {
    addConsoleMessage("assistant", "No pending public aggregate review.");
    return false;
  }
  try {
    const payload = await acknowledgeDataReviewRequest("operator approved public aggregate review in UI");
    addConsoleMessage("assistant", "Special review approved.", payload.event);
    return true;
  } catch (err) {
    addConsoleMessage("assistant", `error=${err.message}`);
    return false;
  }
}

async function resumeFromApprovalQueue() {
  try {
    const payload = await resumeGoalRequest(resumeReasonInput.value.trim() || "operator resumed from approval queue");
    addConsoleMessage("assistant", "Goal resumed.", payload.goal);
    return true;
  } catch (err) {
    addConsoleMessage("assistant", `error=${err.message}`);
    return false;
  }
}

async function refreshGoalEvents() {
  if (!currentGoal) {
    resetGoalEventStream();
    renderGoal(null, []);
    renderTimeline([]);
    renderDerivedViews();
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
  renderDerivedViews();
}

runButton.addEventListener("click", runDemo);
startGuidedDemoButton.addEventListener("click", startGuidedDemo);
continueGuidedFlowButton.addEventListener("click", continueGuidedFlow);
consoleSendButton.addEventListener("click", sendConsoleMessage);
consoleApproveRunButton.addEventListener("click", approveAndRunConsoleStep);
consoleFinalizeButton.addEventListener("click", finalizeConsoleReport);
approvalQueueEl.addEventListener("click", (event) => {
  const action = event.target?.dataset?.action;
  if (action === "approve-run") {
    approveAndRunConsoleStep();
  }
  if (action === "ack-review") {
    acknowledgeLatestReviewFromQueue();
  }
  if (action === "resume") {
    resumeFromApprovalQueue();
  }
  if (action === "finalize") {
    finalizeConsoleReport();
  }
});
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
addConsoleMessage("assistant", "Ready. Press Start Synthetic Demo to begin without typing.");
renderDerivedViews();
checkHealth();
