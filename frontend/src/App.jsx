import {
  Activity,
  AlertTriangle,
  Bot,
  Download,
  FileText,
  LockKeyhole,
  MoreVertical,
  RefreshCw,
  Send,
  Server,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { AgentEvent } from "./components/AgentEvent.jsx";
import { ApprovalQueue } from "./components/ApprovalQueue.jsx";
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
  actorForEvent,
  appendUniqueEvents,
  canFinalizeGuidedReport,
  buildEvidenceSummary,
  cleanOperatorMessage,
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
  runtimeAlerts,
  summarizeEvent,
} from "./lib/eventModel.js";

const DEMO_AUTO_STEP_LIMIT = guidedSteps.length * 3 + 4;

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

  const proposal = useMemo(() => latestProposal(events), [events]);
  const report = useMemo(() => newestReport(events), [events]);
  const alerts = useMemo(() => runtimeAlerts(health, goal, events), [health, goal, events]);

  useEffect(() => {
    setStoredToken(token);
  }, [token]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [healthPayload, contractPayload, goalsPayload] = await Promise.all([
          api.health(token),
          api.frontendContract(token),
          api.listGoals(token, 10),
        ]);
        if (!cancelled) {
          setHealth(healthPayload);
          setContract(contractPayload);
          setRecentGoals(goalsPayload.goals || []);
        }
      } catch (err) {
        if (!cancelled) setError(err.message);
      }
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
    setError("");
    try {
      await task();
    } catch (err) {
      setError(err.payload?.error || err.message || `${label} failed`);
      if (goal?.goal_id) {
        await refreshEvents(goal.goal_id, cursor).catch(() => []);
      }
    } finally {
      await loadRecentGoals().catch(() => []);
      setBusy(false);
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
    downloadJson(`${report.report_id || "secure-pi-public-report"}.json`, report);
  }

  function downloadJson(filename, value) {
    const blob = new Blob([`${formatJson(value)}\n`], { type: "application/json" });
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
      const payload = await api.resumeGoal(token, goal.goal_id, {
        target_phase: "running",
        reason: "operator restored worker connectivity",
      });
      if (payload.goal) setGoal(payload.goal);
      await refreshEvents(goal.goal_id, cursor);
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
    <main className="app-frame">
      <NavigationRail health={health} goal={goal} report={report} />

      <section className="workspace-shell">
        <header className="topbar">
          <div className="brand">
            <div>
              <h1>Secure PI Co-Scientist</h1>
              <p>연구 질문을 goal로 만들고, PC2 local LLM/data analysis를 승인 기반으로 실행합니다.</p>
            </div>
          </div>
          <TopConnectionBar
            health={health}
            contractVersion={contractVersion}
            token={token}
            setToken={setToken}
            goal={goal}
            events={events}
          />
        </header>

        {error && (
          <div className="error-banner">
            <AlertTriangle size={18} />
            <span>{error}</span>
          </div>
        )}

        <RuntimeAlerts alerts={alerts} />

        <section className="operator-grid">
          <section className="panel chat-panel">
            <div className="panel-title-row">
              <div>
                <h2>PI Chat Console</h2>
                <p>연구 질문을 보내면 PI가 다음 실행 step을 제안하고 승인 대기 상태로 둡니다.</p>
              </div>
              <StatusPill tone={goal?.status === "completed" ? "success" : goal?.status === "blocked" ? "danger" : "neutral"}>
                {goal?.phase || "no goal"}
              </StatusPill>
            </div>

            <div className="chat-log">
              <div className="system-note">
                <ShieldCheck size={17} />
                <span>PC1은 질문/승인/report만 다루고, private data 접근은 PC2 secure worker에서 처리합니다.</span>
              </div>
              <div className="chat-message user">
                <strong>Researcher</strong>
                <p>{message}</p>
              </div>
              {events.slice(-5).map((event) => (
                <div className="chat-message assistant" key={`chat-${event.event_id}`}>
                  <strong>{actorForEvent(event)}</strong>
                  <p>{summarizeEvent(event)}</p>
                </div>
              ))}
            </div>

            <div className="composer">
              <div className="demo-mode-panel">
                <div>
                  <strong>Demo Mode</strong>
                  <span>{report ? "report ready" : goal?.goal_id ? "session active" : "ready"}</span>
                </div>
                <button type="button" onClick={startNewDemoSession} disabled={busy}>
                  <Sparkles size={16} />
                  New Demo Session
                </button>
                <button type="button" className="primary" onClick={runGuidedDemo} disabled={busy}>
                  <RefreshCw size={16} />
                  Run Guided Demo
                </button>
                <button type="button" onClick={resetDemoSession} disabled={busy}>
                  <RefreshCw size={16} />
                  Reset Demo
                </button>
                <button type="button" onClick={downloadEvidenceSummary} disabled={!events.length}>
                  <Download size={16} />
                  Download Evidence Summary
                </button>
              </div>
              <label>
                <span>연구 질문</span>
                <textarea value={message} onChange={(event) => setMessage(event.target.value)} rows={4} />
              </label>
              <div className="composer-actions">
                <button type="button" className="primary" onClick={startSyntheticDemo} disabled={busy}>
                  <Sparkles size={17} />
                  Start Goal Session
                </button>
                <button type="button" onClick={sendConsoleMessage} disabled={busy}>
                  <Send size={17} />
                  Send to PI
                </button>
                <button type="button" onClick={continueGuidedFlow} disabled={busy}>
                  <RefreshCw size={17} />
                  Auto Continue
                </button>
              </div>
              <div className="operator-action-guide">
                <span>1. 질문을 goal로 시작</span>
                <span>2. Approval Queue에서 승인</span>
                <span>3. Run approved step 실행</span>
                <span>4. Final Report 확인</span>
              </div>
            </div>
          </section>

          <section className="panel stream-panel">
            <div className="panel-title-row">
              <div>
                <h2>Agent Event Stream</h2>
                <p>PI, Secure Worker, Sentinel, Local LLM, Reporter의 public event만 표시합니다.</p>
              </div>
              <div className="stream-controls">
                <StatusPill tone="neutral">PI 3</StatusPill>
                <StatusPill tone="success">Worker</StatusPill>
                <StatusPill tone="neutral">{eventCount} events</StatusPill>
                <button type="button" className="icon-button" aria-label="more">
                  <MoreVertical size={17} />
                </button>
              </div>
            </div>
            <div className="agent-stream">
              {events.length === 0 ? (
                <div className="empty-state">
                  <Bot size={24} />
                  <p>Start Goal Session을 누르면 goal/event 흐름이 시작됩니다.</p>
                </div>
              ) : (
                events.map((event) => <AgentEvent event={event} key={event.event_id} />)
              )}
            </div>
          </section>

          <aside className="side-rail">
            <section className="panel compact-panel priority-panel">
              <div className="panel-title-row">
                <div>
                  <h2>Approval Queue</h2>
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
              />
            </section>

            <section className="panel compact-panel">
              <div className="panel-title-row">
                <div>
                  <h2>Final Report</h2>
                  <p>public-safe report preview</p>
                </div>
                <div className="report-actions">
                  <IconBadge icon={FileText} tone={report ? "success" : "neutral"} />
                  <button type="button" className="icon-button" aria-label="download report" onClick={downloadPublicReport} disabled={!report}>
                    <Download size={16} />
                  </button>
                </div>
              </div>
              <ReportPanel events={events} />
            </section>

            <section className="panel compact-panel">
              <div className="panel-title-row">
                <div>
                  <h2>Guided Flow</h2>
                  <p>data analysis 후 local LLM proposal까지 순차 진행</p>
                </div>
                <IconBadge icon={Sparkles} tone={isGuidedFlowComplete(events) ? "success" : "neutral"} />
              </div>
              <GuidedFlowPanel goal={goal} events={events} proposal={proposal} />
            </section>

            <section className="panel compact-panel">
              <div className="panel-title-row">
                <div>
                  <h2>Operator Next Step</h2>
                  <p>PC2 연결과 현재 goal 상태 기준 다음 작업</p>
                </div>
                <IconBadge icon={Server} tone={health?.worker_configured ? "success" : "warning"} />
              </div>
              <OperatorReadiness
                health={health}
                goal={goal}
                events={events}
                proposal={proposal}
                canFinalizeReport={canFinalizeGuidedReport(events)}
              />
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
              <CapabilityStatus health={health} events={events} />
            </section>
          </aside>
        </section>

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

        <footer className="operator-footer">
          <span>
            <LockKeyhole size={14} />
            Local-first · private data not released
          </span>
          <span>Event Contract {contractVersion}</span>
          <span>Research UI rehearsal</span>
        </footer>
      </section>
    </main>
  );
}
