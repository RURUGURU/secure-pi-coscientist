import {
  Activity,
  AlertTriangle,
  Bot,
  Download,
  FileText,
  LockKeyhole,
  Printer,
  Server,
  Sparkles,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { AgentEvent } from "./components/AgentEvent.jsx";
import { ApprovalQueue } from "./components/ApprovalQueue.jsx";
import { ChatConsole } from "./components/ChatConsole.jsx";
import { GuidedFlowPanel } from "./components/GuidedFlow.jsx";
import { NavigationRail, TopConnectionBar } from "./components/OperatorShell.jsx";
import { IconBadge, StatusPill } from "./components/Primitives.jsx";
import { ReportPanel } from "./components/ReportPanel.jsx";
import {
  CapabilityStatus,
  OperatorReadiness,
  RecentGoalsPanel,
  RuntimeAlerts,
  TimelineStrip,
} from "./components/StatusPanels.jsx";
import { api, getStoredToken, setStoredToken } from "./api.js";
import {
  appendUniqueEvents,
  blockedResumePlan,
  canFinalizeGuidedReport,
  buildEvidenceSummary,
  buildReportHtml,
  buildReportMarkdown,
  cleanOperatorMessage,
  friendlyErrorMessage,
  formatJson,
  goalTitleFromMessage,
  guidedDemoPrompt,
  guidedSteps,
  hasFinalReport,
  isGuidedFlowComplete,
  latestEvent,
  latestProposal,
  latestUnacknowledgedReview,
  newestReport,
  nextGuidedStep,
  operationStatusLine,
  reportFileBase,
  runtimeAlerts,
} from "./lib/eventModel.js";

const DEMO_AUTO_STEP_LIMIT = guidedSteps.length * 3 + 4;

function ReleaseLane({ health, goal, events, proposal, report }) {
  const hasEvents = events.length > 0;
  const workerReady = Boolean(health?.worker_configured);
  const gateWaiting = goal?.phase === "waiting_approval" || Boolean(proposal);
  const steps = [
    {
      icon: Server,
      label: "Private worker",
      value: workerReady ? "configured" : "setup required",
      meta: health?.worker_endpoint_kind || "endpoint hidden",
      tone: workerReady ? "success" : "warning",
    },
    {
      icon: LockKeyhole,
      label: "Ontology gate",
      value: gateWaiting ? "review pending" : hasEvents ? "policy applied" : "standing by",
      meta: "SDC + PHI contract",
      tone: gateWaiting ? "warning" : hasEvents ? "success" : "neutral",
    },
    {
      icon: Activity,
      label: "Released ledger",
      value: `${events.length} public events`,
      meta: "closed citation set",
      tone: hasEvents ? "success" : "neutral",
    },
    {
      icon: FileText,
      label: "Public report",
      value: report ? "ready" : "not generated",
      meta: report ? "export enabled" : "released cards only",
      tone: report ? "success" : "neutral",
    },
  ];

  return (
    <section className="release-lane" aria-label="release workflow status">
      <div className="release-lane-copy">
        <span>Release boundary</span>
        <strong>Public prose is allowed only after the ledger admits the evidence.</strong>
      </div>
      <div className="release-lane-steps">
        {steps.map(({ icon: Icon, label, value, meta, tone }, index) => (
          <div className={`release-step ${tone}`} key={label}>
            <Icon size={17} />
            <span>{label}</span>
            <strong>{value}</strong>
            <small>{meta}</small>
            {index < steps.length - 1 ? <i aria-hidden="true" /> : null}
          </div>
        ))}
      </div>
    </section>
  );
}

export function App() {
  const [token, setToken] = useState(getStoredToken());
  const [health, setHealth] = useState(null);
  const [contract, setContract] = useState(null);
  const [goal, setGoal] = useState(null);
  const [events, setEvents] = useState([]);
  const [cursor, setCursor] = useState(0);
  const [recentGoals, setRecentGoals] = useState([]);
  const [message, setMessage] = useState(guidedDemoPrompt);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [workerCheck, setWorkerCheck] = useState(null);
  const [workerCheckBusy, setWorkerCheckBusy] = useState(false);
  const [activeOperation, setActiveOperation] = useState("");
  const [developerMode, setDeveloperMode] = useState(false);

  const proposal = useMemo(() => latestProposal(events), [events]);
  const report = useMemo(() => newestReport(events), [events]);
  const alerts = useMemo(() => runtimeAlerts(health, goal, events), [health, goal, events]);
  const resumePlan = useMemo(() => blockedResumePlan(goal), [goal]);

  useEffect(() => {
    setStoredToken(token);
  }, [token]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      const [healthResult, contractResult, goalsResult] = await Promise.allSettled([
        api.health(token),
        api.frontendContract(token),
        api.listGoals(token, 10),
      ]);
      if (cancelled) return;
      const nextErrors = [];
      if (healthResult.status === "fulfilled") {
        setHealth(healthResult.value);
      } else {
        nextErrors.push(friendlyErrorMessage(healthResult.reason?.payload?.error || healthResult.reason?.message));
      }
      if (contractResult.status === "fulfilled") {
        setContract(contractResult.value);
      } else {
        nextErrors.push(friendlyErrorMessage(contractResult.reason?.payload?.error || contractResult.reason?.message));
      }
      if (goalsResult.status === "fulfilled") {
        setRecentGoals(goalsResult.value.goals || []);
      } else {
        setRecentGoals([]);
        const isTokenRequired = goalsResult.reason?.status === 401;
        if (token || !isTokenRequired) {
          nextErrors.push(friendlyErrorMessage(goalsResult.reason?.payload?.error || goalsResult.reason?.message));
        }
      }
      setError(nextErrors.filter(Boolean).join(" · "));
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [token]);

  async function loadRecentGoals() {
    const payload = await api.listGoals(token, 10);
    setRecentGoals(payload.goals || []);
  }

  async function refreshEvents(goalId = goal?.goal_id, nextCursor = cursor) {
    if (!goalId) return { nextEvents: [], mergedEvents: events, goal };
    const payload = await api.readEvents(token, goalId, nextCursor);
    const nextEvents = payload.events || [];
    let mergedEvents = events;
    if (nextEvents.length > 0) {
      mergedEvents = appendUniqueEvents(events, nextEvents);
      setEvents(mergedEvents);
      setCursor(Math.max(...nextEvents.map((event) => Number(event.seq || 0)), nextCursor));
    }
    if (payload.goal) setGoal(payload.goal);
    return { nextEvents, mergedEvents, goal: payload.goal || goal };
  }

  async function reloadGoalEvents(goalId) {
    const payload = await api.readEvents(token, goalId, 0);
    const loadedEvents = payload.events || [];
    const loadedGoal = payload.goal || null;
    setGoal(loadedGoal);
    setEvents(loadedEvents);
    setCursor(Math.max(0, ...loadedEvents.map((event) => Number(event.seq || 0))));
    return { goal: loadedGoal, events: loadedEvents };
  }

  async function runTask(label, task) {
    setBusy(true);
    setActiveOperation(label);
    setError("");
    try {
      await task();
    } catch (err) {
      setError(friendlyErrorMessage(err.payload?.error || err.message || `${label} failed`));
      if (goal?.goal_id) {
        await refreshEvents(goal.goal_id, cursor).catch(() => []);
      }
    } finally {
      await loadRecentGoals().catch(() => []);
      setBusy(false);
      setActiveOperation("");
    }
  }

  function loadGoalSession(goalId) {
    runTask("load-goal", async () => {
      const payload = await api.readEvents(token, goalId, 0);
      const loadedGoal = payload.goal;
      const loadedEvents = payload.events || [];
      setGoal(loadedGoal);
      setEvents(loadedEvents);
      setCursor(Math.max(0, ...loadedEvents.map((event) => Number(event.seq || 0))));
      if (loadedGoal?.objective) setMessage(loadedGoal.objective);
    });
  }

  async function ensureGoal(objectiveText = message) {
    if (goal?.goal_id) return goal;
    return createDemoGoal(objectiveText);
  }

  async function createDemoGoal(objectiveText = message) {
    const objective = cleanOperatorMessage(objectiveText) || guidedDemoPrompt;
    const payload = await api.createGoal(token, {
      title: goalTitleFromMessage(objective),
      objective,
    });
    setGoal(payload.goal);
    setEvents([]);
    setCursor(0);
    await reloadGoalEvents(payload.goal.goal_id);
    await loadRecentGoals().catch(() => []);
    return payload.goal;
  }

  async function proposeGuidedStep(currentGoal, step, summaryText = "") {
    const operatorSummary = cleanOperatorMessage(summaryText);
    const summary = operatorSummary ? `${operatorSummary}\n\nPI next step: ${step.message}` : step.message;
    const payload = await api.proposeStep(token, currentGoal.goal_id, {
      message: summary,
      command: step.command,
      command_args: step.command_args,
      evidence_refs: step.evidence_refs,
    });
    if (payload.goal) setGoal(payload.goal);
    await refreshEvents(currentGoal.goal_id, cursor);
  }

  function startSyntheticDemo() {
    runTask("start", async () => {
      const currentGoal = await ensureGoal(message);
      const snapshot = await refreshEvents(currentGoal.goal_id, cursor);
      const currentEvents = snapshot.mergedEvents;
      const step = nextGuidedStep(currentEvents);
      if (step && !latestEvent(currentEvents, "human_approval_required")) {
        await proposeGuidedStep(currentGoal, step, message);
      }
    });
  }

  function startNewDemoSession() {
    runTask("new-demo", async () => {
      await createDemoGoal(guidedDemoPrompt);
      setMessage(guidedDemoPrompt);
    });
  }

  function resetDemoSession() {
    setGoal(null);
    setEvents([]);
    setCursor(0);
    setMessage(guidedDemoPrompt);
    setError("");
  }

  function sendConsoleMessage() {
    runTask("send", async () => {
      const currentGoal = await ensureGoal(message);
      const snapshot = await refreshEvents(currentGoal.goal_id, cursor);
      const step = nextGuidedStep(snapshot.mergedEvents);
      if (!step && canFinalizeGuidedReport(snapshot.mergedEvents)) {
        const payload = await api.finalizeReport(token, currentGoal.goal_id, {
          title: "Synthetic co-scientist public report",
        });
        if (payload.goal) setGoal(payload.goal);
        await refreshEvents(currentGoal.goal_id, cursor);
        return;
      }
      await proposeGuidedStep(currentGoal, step || guidedSteps[0], message);
    });
  }

  function approveConsoleStep() {
    runTask("approve", async () => {
      if (!goal?.goal_id || !proposal) throw new Error("approval_required");
      const payload = await api.approveProposal(token, goal.goal_id, {
        step_id: proposal.step_id,
        proposal_hash: proposal.proposal_hash,
      });
      if (payload.goal) setGoal(payload.goal);
      await refreshEvents(goal.goal_id, cursor);
    });
  }

  function runApprovedConsoleStep() {
    runTask("run-approved", async () => {
      if (!goal?.goal_id || !proposal) throw new Error("approval_required");
      const runPayload = await api.runApprovedStep(token, goal.goal_id, {
        step_id: proposal.step_id,
        proposal_hash: proposal.proposal_hash,
      });
      if (runPayload.goal) setGoal(runPayload.goal);
      await refreshEvents(goal.goal_id, cursor);
    });
  }

  function acknowledgeLatestReviewFromQueue() {
    runTask("ack-review", async () => {
      if (!goal?.goal_id) throw new Error("goal_required");
      await api.acknowledgeDataReview(token, goal.goal_id, {
        reason: "operator reviewed aggregate preflight caveat",
      });
      await refreshEvents(goal.goal_id, cursor);
    });
  }

  function finalizeConsoleReport() {
    runTask("finalize", async () => {
      if (!goal?.goal_id) throw new Error("goal_required");
      const payload = await api.finalizeReport(token, goal.goal_id, {
        title: "Synthetic co-scientist public report",
      });
      if (payload.goal) setGoal(payload.goal);
      await refreshEvents(goal.goal_id, cursor);
    });
  }

  function downloadPublicReport() {
    if (!report) return;
    downloadJson(`${reportFileBase(report, goal)}.json`, report);
  }

  function downloadPublicReportMarkdown() {
    if (!report) return;
    downloadText(`${reportFileBase(report, goal)}.md`, buildReportMarkdown(report, goal), "text/markdown");
  }

  function downloadPublicReportHtml() {
    if (!report) return;
    downloadText(`${reportFileBase(report, goal)}.html`, buildReportHtml(report, goal), "text/html");
  }

  function printPublicReportPdf() {
    if (!report) return;
    const printable = window.open("", "_blank", "noopener,noreferrer");
    if (!printable) {
      setError("브라우저 popup 차단 때문에 PDF/print 창을 열 수 없습니다.");
      return;
    }
    printable.document.open();
    printable.document.write(buildReportHtml(report, goal));
    printable.document.close();
    printable.focus();
    printable.print();
  }

  function downloadJson(filename, value) {
    downloadText(filename, `${formatJson(value)}\n`, "application/json");
  }

  function downloadText(filename, text, type) {
    const blob = new Blob([text], { type });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  }

  function downloadEvidenceSummary() {
    const summary = buildEvidenceSummary({ health, goal, events });
    downloadJson(`${goal?.goal_id || "secure-pi-demo"}-evidence-summary.json`, summary);
  }

  function resumeGoal() {
    runTask("resume", async () => {
      if (!goal?.goal_id) throw new Error("goal_required");
      if (!resumePlan) throw new Error("goal_resume_not_available");
      const payload = await api.resumeGoal(token, goal.goal_id, {
        target_phase: resumePlan.target_phase,
        reason: resumePlan.reason,
      });
      if (payload.goal) setGoal(payload.goal);
      await refreshEvents(goal.goal_id, cursor);
    });
  }

  function checkWorkerStatus() {
    setWorkerCheckBusy(true);
    setActiveOperation("worker-check");
    setError("");
    api
      .checkWorker(token)
      .then((payload) => setWorkerCheck(payload))
      .catch((err) => setError(friendlyErrorMessage(err.payload?.error || err.message || "worker_check_failed")))
      .finally(() => {
        setWorkerCheckBusy(false);
        setActiveOperation("");
      });
  }

  function continueGuidedFlow() {
    runTask("continue", async () => {
      const currentGoal = await ensureGoal();
      const snapshot = await refreshEvents(currentGoal.goal_id, cursor);
      const currentEvents = snapshot.mergedEvents;
      const currentState = snapshot.goal || currentGoal;
      const currentProposal = latestProposal(currentEvents);
      if (latestUnacknowledgedReview(currentEvents)) {
        await api.acknowledgeDataReview(token, currentGoal.goal_id, {
          reason: "operator reviewed aggregate preflight caveat",
        });
        await refreshEvents(currentGoal.goal_id, cursor);
        return;
      }
      if (currentState.phase === "waiting_approval" && currentProposal && latestEvent(currentEvents, "human_approval_required")) {
        await api.approveProposal(token, currentGoal.goal_id, {
          step_id: currentProposal.step_id,
          proposal_hash: currentProposal.proposal_hash,
        });
        const runPayload = await api.runApprovedStep(token, currentGoal.goal_id, {
          step_id: currentProposal.step_id,
          proposal_hash: currentProposal.proposal_hash,
        });
        if (runPayload.goal) setGoal(runPayload.goal);
        await refreshEvents(currentGoal.goal_id, cursor);
        return;
      }
      if (currentState.phase === "waiting_for_llm" && currentProposal) {
        const runPayload = await api.runApprovedStep(token, currentGoal.goal_id, {
          step_id: currentProposal.step_id,
          proposal_hash: currentProposal.proposal_hash,
        });
        if (runPayload.goal) setGoal(runPayload.goal);
        await refreshEvents(currentGoal.goal_id, cursor);
        return;
      }
      if (canFinalizeGuidedReport(currentEvents)) {
        const payload = await api.finalizeReport(token, currentGoal.goal_id, {
          title: "Synthetic co-scientist public report",
        });
        if (payload.goal) setGoal(payload.goal);
        await refreshEvents(currentGoal.goal_id, cursor);
        return;
      }
      const step = nextGuidedStep(currentEvents);
      if (step) {
        await proposeGuidedStep(currentGoal, step);
      }
    });
  }

  async function advanceGuidedFlowOnce(currentGoal, currentEvents, currentState) {
    const currentProposal = latestProposal(currentEvents);
    if (currentState?.status === "blocked" || currentState?.phase === "blocked") {
      throw new Error(currentState.blocked_reason || "goal_blocked");
    }
    if (latestUnacknowledgedReview(currentEvents)) {
      await api.acknowledgeDataReview(token, currentGoal.goal_id, {
        reason: "operator reviewed aggregate preflight caveat",
      });
      return;
    }
    if (currentState?.phase === "waiting_approval" && currentProposal && latestEvent(currentEvents, "human_approval_required")) {
      await api.approveProposal(token, currentGoal.goal_id, {
        step_id: currentProposal.step_id,
        proposal_hash: currentProposal.proposal_hash,
      });
      await api.runApprovedStep(token, currentGoal.goal_id, {
        step_id: currentProposal.step_id,
        proposal_hash: currentProposal.proposal_hash,
      });
      return;
    }
    if (currentState?.phase === "waiting_for_llm" && currentProposal) {
      await api.runApprovedStep(token, currentGoal.goal_id, {
        step_id: currentProposal.step_id,
        proposal_hash: currentProposal.proposal_hash,
      });
      return;
    }
    if (canFinalizeGuidedReport(currentEvents)) {
      await api.finalizeReport(token, currentGoal.goal_id, {
        title: "Synthetic co-scientist public report",
      });
      return;
    }
    const step = nextGuidedStep(currentEvents);
    if (step) {
      await proposeGuidedStep(currentGoal, step);
    }
  }

  function runGuidedDemo() {
    runTask("run-guided-demo", async () => {
      const initialGoal = !goal?.goal_id || hasFinalReport(events) ? await createDemoGoal(guidedDemoPrompt) : goal;
      let snapshot = await reloadGoalEvents(initialGoal.goal_id);
      for (let index = 0; index < DEMO_AUTO_STEP_LIMIT; index += 1) {
        if (snapshot.goal?.phase === "waiting_for_llm") {
          await loadRecentGoals().catch(() => []);
          return;
        }
        if (hasFinalReport(snapshot.events)) {
          await loadRecentGoals().catch(() => []);
          return;
        }
        await advanceGuidedFlowOnce(initialGoal, snapshot.events, snapshot.goal || initialGoal);
        snapshot = await reloadGoalEvents(initialGoal.goal_id);
      }
      throw new Error("guided_demo_step_limit_reached");
    });
  }

  const eventCount = events.length;
  const contractVersion = contract?.event_contract?.version || "loading";

  return (
    <main className="app-frame" data-testid="app-frame">
      <NavigationRail health={health} goal={goal} report={report} />

      <section className="workspace-shell">
        <header className="topbar">
          <div className="brand">
            <div>
              <span className="brand-kicker">Ontology-gated research console</span>
              <h1>Secure PI Co-Scientist</h1>
              <p>Private worker 산출물은 ontology gate를 통과한 뒤에만 released ledger와 public report로 이동합니다.</p>
            </div>
          </div>
          <TopConnectionBar
            health={health}
            contractVersion={contractVersion}
            token={token}
            setToken={setToken}
            goal={goal}
            events={events}
            workerCheck={workerCheck}
            developerMode={developerMode}
            setDeveloperMode={setDeveloperMode}
          />
        </header>

        <ReleaseLane health={health} goal={goal} events={events} proposal={proposal} report={report} />

        {error && (
          <div className="error-banner">
            <AlertTriangle size={18} />
            <span>{error}</span>
          </div>
        )}

        <RuntimeAlerts alerts={alerts} />

        <section className="operator-grid" data-testid="operator-grid">
          <ChatConsole
            goal={goal}
            events={events}
            message={message}
            setMessage={setMessage}
            busy={busy}
            activeOperation={activeOperation}
            operationLine={operationStatusLine(activeOperation, goal)}
            report={report}
            onStartNewDemoSession={startNewDemoSession}
            onRunGuidedDemo={runGuidedDemo}
            onResetDemoSession={resetDemoSession}
            onDownloadEvidenceSummary={downloadEvidenceSummary}
            onStartGoalSession={startSyntheticDemo}
            onSendToPi={sendConsoleMessage}
            onAutoContinue={continueGuidedFlow}
            developerMode={developerMode}
          />

          <aside className="side-rail" data-testid="side-rail">
            <section className="panel compact-panel priority-panel">
              <div className="panel-title-row">
                <div>
                  <h2>Review & Approve</h2>
                  <p>특별한 실행은 승인 후 진행됩니다.</p>
                </div>
                <IconBadge icon={LockKeyhole} tone="warning" />
              </div>
              <ApprovalQueue
                goal={goal}
                events={events}
                proposal={proposal}
                busy={busy}
                canFinalizeReport={canFinalizeGuidedReport(events)}
                onApprove={approveConsoleStep}
                onRunApproved={runApprovedConsoleStep}
                onAcknowledgeReview={acknowledgeLatestReviewFromQueue}
                onFinalize={finalizeConsoleReport}
                onResume={resumeGoal}
                resumePlan={resumePlan}
              />
            </section>

            <section className="panel compact-panel" data-testid="final-report-panel">
              <div className="panel-title-row">
                <div>
                  <h2>Final Report</h2>
                  <p>public-safe report preview</p>
                </div>
                <div className="report-actions">
                  <IconBadge icon={FileText} tone={report ? "success" : "neutral"} />
                  <button type="button" className="icon-button" aria-label="download report json" onClick={downloadPublicReport} disabled={!report}>
                    <Download size={16} />
                  </button>
                  <button type="button" className="icon-button" aria-label="print report pdf" onClick={printPublicReportPdf} disabled={!report}>
                    <Printer size={16} />
                  </button>
                </div>
              </div>
              <ReportPanel
                events={events}
                onDownloadJson={downloadPublicReport}
                onDownloadMarkdown={downloadPublicReportMarkdown}
                onDownloadHtml={downloadPublicReportHtml}
                onPrintPdf={printPublicReportPdf}
              />
            </section>
          </aside>
        </section>

        {developerMode ? (
          <section className="developer-zone" data-testid="developer-mode-panel">
            <div className="developer-zone-head">
              <div>
                <h2>Developer Mode</h2>
                <p>테스트 실행, event stream, worker diagnostics, timeline은 운영 화면에서 분리했습니다.</p>
              </div>
              <StatusPill tone="neutral">{eventCount} events</StatusPill>
            </div>

            <div className="developer-grid">
              <section className="panel stream-panel" data-testid="agent-event-stream-panel">
                <div className="panel-title-row">
                  <div>
                    <h2>Agent Event Stream</h2>
                    <p>PI, Secure Worker, Sentinel, Local LLM, Reporter의 public event만 표시합니다.</p>
                  </div>
                  <div className="stream-controls">
                    <StatusPill tone="neutral">PI 3</StatusPill>
                    <StatusPill tone="success">Worker</StatusPill>
                    <StatusPill tone="neutral">{eventCount} events</StatusPill>
                  </div>
                </div>
                <div className="agent-stream">
                  {events.length === 0 ? (
                    <div className="empty-state">
                      <Bot size={24} />
                      <p>Start Goal을 누르면 goal/event 흐름이 시작됩니다.</p>
                    </div>
                  ) : (
                    events.map((event) => <AgentEvent event={event} key={event.event_id} />)
                  )}
                </div>
              </section>

              <section className="panel compact-panel" data-testid="operator-readiness-panel">
                <div className="panel-title-row">
                  <div>
                    <h2>Next Step</h2>
                    <p>Worker 연결과 현재 goal 상태 기준 다음 작업</p>
                  </div>
                  <IconBadge icon={Server} tone={health?.worker_configured ? "success" : "warning"} />
                </div>
                <OperatorReadiness
                  health={health}
                  goal={goal}
                  events={events}
                  proposal={proposal}
                  canFinalizeReport={canFinalizeGuidedReport(events)}
                  workerCheck={workerCheck}
                  workerCheckBusy={workerCheckBusy}
                  activeOperation={activeOperation}
                  onCheckWorker={checkWorkerStatus}
                />
              </section>

              <section className="panel compact-panel" data-testid="guided-flow-panel">
                <div className="panel-title-row">
                  <div>
                    <h2>Research Flow</h2>
                    <p>data analysis 후 local LLM proposal까지 순차 진행</p>
                  </div>
                  <IconBadge icon={Sparkles} tone={isGuidedFlowComplete(events) ? "success" : "neutral"} />
                </div>
                <GuidedFlowPanel goal={goal} events={events} proposal={proposal} />
              </section>

              <section className="panel compact-panel">
                <div className="panel-title-row">
                  <div>
                    <h2>Recent Goals</h2>
                    <p>완료/진행 중인 public goal session을 다시 엽니다.</p>
                  </div>
                  <IconBadge icon={Activity} tone={recentGoals.length ? "success" : "neutral"} />
                </div>
                <RecentGoalsPanel
                  goals={recentGoals}
                  currentGoalId={goal?.goal_id}
                  busy={busy}
                  onLoadGoal={loadGoalSession}
                />
              </section>

              <section className="panel compact-panel">
                <div className="panel-title-row">
                  <div>
                    <h2>Capability Status</h2>
                    <p>worker와 local LLM boundary 상태</p>
                  </div>
                  <IconBadge icon={Activity} tone="neutral" />
                </div>
                <CapabilityStatus health={health} events={events} workerCheck={workerCheck} />
              </section>
            </div>

            <section className="panel evidence-dock">
              <div className="evidence-dock-head">
                <div>
                  <h2>Timeline / Evidence</h2>
                  <p>최근 public event만 보관합니다. private row, raw path, raw model text는 표시하지 않습니다.</p>
                </div>
                <StatusPill tone={report ? "success" : "neutral"}>{report ? "report ready" : "collecting"}</StatusPill>
              </div>
              <TimelineStrip events={events} />
            </section>
          </section>
        ) : null}

        <footer className="operator-footer">
          <span>
            <LockKeyhole size={14} />
            Local-first · private data not released
          </span>
          <span>Event Contract {contractVersion}</span>
          <span>Research console</span>
        </footer>
      </section>
    </main>
  );
}
