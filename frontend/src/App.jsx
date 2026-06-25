import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Database,
  Download,
  FileText,
  HelpCircle,
  KeyRound,
  ListChecks,
  LockKeyhole,
  MoreVertical,
  Play,
  RefreshCw,
  Send,
  Server,
  ShieldCheck,
  Sparkles,
  Sun,
  Target,
  UserCheck,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, getStoredToken, setStoredToken } from "./api.js";

const guidedDemoPrompt = "안저영상 synthetic manifest를 점검하고 공개 가능한 리포트까지 만들어줘.";
const guidedSteps = [
  {
    command: "analyze_data",
    label: "Dataset preflight",
    summary: "synthetic manifest 공개 가능성 점검",
    message: "Run dataset preflight before any hypothesis.",
    command_args: { manifest_id: "synthetic-demo" },
    evidence_refs: ["operator-question"],
  },
  {
    command: "analyze_metrics",
    label: "Metric analysis",
    summary: "baseline aggregate metric 요약",
    message: "Summarize released aggregate metrics.",
    command_args: { metrics_id: "baseline-metrics" },
    evidence_refs: ["dataset-preflight"],
  },
  {
    command: "analyze_errors",
    label: "Error analysis",
    summary: "aggregate error count 요약",
    message: "Summarize aggregate error counts.",
    command_args: { false_positive_count: 8, false_negative_count: 6 },
    evidence_refs: ["metric-analysis"],
  },
  {
    command: "propose_hypothesis",
    label: "Local GPU LLM proposal",
    summary: "released public card 기반 hypothesis 생성",
    message: "Generate one local GPU LLM proposal from released public cards.",
    command_args: {
      goal: "improve aggregate fundus model",
      evidence_bundle: {
        refs: [
          {
            id: "caller-authored",
            type: "DataAnalysisCard",
            summary: "Caller-authored evidence is ignored; PC1 rebuilds this from released public cards.",
          },
        ],
      },
    },
    evidence_refs: ["dataset-preflight", "metric-analysis", "error-analysis"],
  },
];

function eventPayload(event) {
  return event?.public_payload || event?.payload || {};
}

function eventTone(event) {
  const payload = eventPayload(event);
  const card = payload.public_card || {};
  const report = payload.public_report || {};
  const status = String(card.status || report.status || payload.worker_status || "");
  const type = String(event?.event_type || "");
  if (type.includes("failed") || type.includes("blocked") || status === "blocked" || status === "failed") {
    return "danger";
  }
  if (type.includes("approval") || status === "needs_review" || status === "waiting_for_llm") {
    return "warning";
  }
  if (type === "final_report_ready" || status === "ok" || type === "proposal_approved") {
    return "success";
  }
  return "neutral";
}

function actorForEvent(event) {
  const type = String(event?.event_type || "");
  if (type === "goal_created" || type === "step_proposed" || type === "goal_resumed") return "PI";
  if (type === "proposal_approved") return "Human";
  if (type.includes("approval") || type.includes("acknowledged")) return "Human Gate";
  if (type === "step_started" || type === "step_result_card") return "Secure Worker";
  if (type === "llm_public_event" || type === "llm_unavailable") return "Local LLM";
  if (type === "final_report_ready" || type === "final_report_failed") return "Reporter";
  return "Sentinel";
}

function iconForActor(actor) {
  if (actor === "PI") return Bot;
  if (actor === "Human Gate") return UserCheck;
  if (actor === "Secure Worker") return Server;
  if (actor === "Local LLM") return Sparkles;
  if (actor === "Reporter") return FileText;
  return ShieldCheck;
}

function summarizeEvent(event) {
  const payload = eventPayload(event);
  const type = String(event?.event_type || "event");
  const card = payload.public_card || {};
  const report = payload.public_report || {};
  const publicEvent = payload.public_event || {};
  if (type === "goal_created") return payload.objective || payload.title || "Goal session started.";
  if (type === "step_proposed") return payload.summary || `Proposed ${payload.command || "step"}.`;
  if (type === "human_approval_required") return "실행 전 human approval이 필요합니다.";
  if (type === "proposal_approved") return "승인이 기록되었습니다. 같은 proposal_hash만 실행됩니다.";
  if (type === "step_started") return "승인된 step이 secure worker에서 시작되었습니다.";
  if (type === "step_result_card") return card.summary || "Public DataAnalysisCard가 반환되었습니다.";
  if (type === "data_preflight_review_acknowledged") return payload.reason || "Data review가 승인되었습니다.";
  if (type === "llm_unavailable") return "llama.cpp local LLM이 아직 준비되지 않았습니다.";
  if (type === "llm_public_event") return publicEvent.text || publicEvent.summary || "Local LLM public event가 반환되었습니다.";
  if (type === "final_report_ready") return report.summary || "최종 public report가 준비되었습니다.";
  return payload.reason || "Public event가 기록되었습니다.";
}

function titleForEvent(event) {
  const payload = eventPayload(event);
  const type = String(event?.event_type || "event");
  const card = payload.public_card || {};
  if (type === "step_result_card") return `${payload.command || "worker"} · ${card.status || payload.worker_status || "result"}`;
  if (type === "step_proposed") return `proposal · ${payload.command || "step"}`;
  return type.replaceAll("_", " ");
}

function latestEvent(events, eventType) {
  return [...events].reverse().find((event) => event.event_type === eventType) || null;
}

function latestProposal(events) {
  const proposed = latestEvent(events, "step_proposed");
  const payload = eventPayload(proposed);
  if (!proposed || !payload.step_id || !payload.proposal_hash) return null;
  return {
    step_id: payload.step_id,
    proposal_hash: payload.proposal_hash,
    command: payload.command,
    summary: payload.summary,
    command_args: payload.command_args || {},
  };
}

function latestUnacknowledgedReview(events) {
  const acknowledged = new Set(
    events
      .filter((event) => event.event_type === "data_preflight_review_acknowledged")
      .map((event) => String(eventPayload(event).preflight_event_id || "")),
  );
  return (
    [...events].reverse().find((event) => {
      const payload = eventPayload(event);
      const card = payload.public_card || {};
      return (
        event.event_type === "step_result_card" &&
        card.status === "needs_review" &&
        card.analysis_type === "dataset_preflight" &&
        !acknowledged.has(String(event.event_id || ""))
      );
    }) || null
  );
}

function newestReport(events) {
  const event = latestEvent(events, "final_report_ready");
  return event ? eventPayload(event).public_report || null : null;
}

function hasFinalReport(events) {
  return Boolean(newestReport(events));
}

function completedCommandSet(events) {
  const completed = new Set();
  for (const event of events) {
    const payload = eventPayload(event);
    const command = String(payload.command || "");
    if (!command) continue;
    if (event.event_type === "llm_public_event") {
      completed.add(command);
      continue;
    }
    if (event.event_type !== "step_result_card") continue;
    const card = payload.public_card || {};
    const status = String(card.status || payload.worker_status || "");
    if (status !== "failed" && status !== "blocked") {
      completed.add(command);
    }
  }
  return completed;
}

function nextGuidedStep(events) {
  const completed = completedCommandSet(events);
  return guidedSteps.find((step) => !completed.has(step.command)) || null;
}

function isGuidedFlowComplete(events) {
  const completed = completedCommandSet(events);
  return guidedSteps.every((step) => completed.has(step.command));
}

function canFinalizeGuidedReport(events) {
  return isGuidedFlowComplete(events) && !hasFinalReport(events);
}

function appendUniqueEvents(previous, next) {
  const seen = new Set(previous.map((event) => event.event_id));
  return [...previous, ...next.filter((event) => !seen.has(event.event_id))];
}

function formatJson(value) {
  return JSON.stringify(value || {}, null, 2);
}

function cleanOperatorMessage(value) {
  return String(value || "").trim();
}

function goalTitleFromMessage(value) {
  const clean = cleanOperatorMessage(value).replace(/\s+/g, " ");
  if (!clean) return "Secure co-scientist session";
  return clean.length > 34 ? `${clean.slice(0, 34)}...` : clean;
}

function StatusPill({ tone = "neutral", children }) {
  return <span className={`status-pill ${tone}`}>{children}</span>;
}

function IconBadge({ icon: Icon, tone = "neutral" }) {
  return (
    <span className={`icon-badge ${tone}`}>
      <Icon size={16} strokeWidth={2.2} />
    </span>
  );
}

function AgentEvent({ event }) {
  const actor = actorForEvent(event);
  const Icon = iconForActor(actor);
  const tone = eventTone(event);
  const payload = eventPayload(event);
  return (
    <article className={`agent-event ${tone}`}>
      <div className="agent-event-head">
        <IconBadge icon={Icon} tone={tone} />
        <div>
          <strong>{actor}</strong>
          <span>{titleForEvent(event)}</span>
        </div>
        <code>{event.event_id || event.seq}</code>
      </div>
      <p>{summarizeEvent(event)}</p>
      <details>
        <summary>public payload</summary>
        <pre>{formatJson(payload)}</pre>
      </details>
    </article>
  );
}

function ApprovalQueue({
  goal,
  events,
  proposal,
  busy,
  canFinalizeReport,
  onApprove,
  onRunApproved,
  onAcknowledgeReview,
  onFinalize,
  onResume,
}) {
  const reviewEvent = latestUnacknowledgedReview(events);
  const reportReady = hasFinalReport(events);
  const approvalRequired = goal?.phase === "waiting_approval" ? latestEvent(events, "human_approval_required") : null;
  const approvedReady =
    proposal &&
    goal?.approved_step_id === proposal.step_id &&
    (goal?.phase === "running" || goal?.phase === "waiting_for_llm");
  const isBlocked = goal?.status === "blocked" || goal?.phase === "blocked";
  if (!isBlocked && !reviewEvent && !approvalRequired && !approvedReady && (!canFinalizeReport || reportReady)) {
    return <div className="empty-state">승인 대기 항목이 없습니다.</div>;
  }
  return (
    <div className="approval-list">
      {isBlocked && (
        <div className="approval-card danger">
          <div className="approval-card-title">
            <AlertTriangle size={17} />
            <strong>goal blocked</strong>
          </div>
          <p>{goal.blocked_reason || "operator resume이 필요합니다."}</p>
          <button type="button" onClick={onResume} disabled={busy}>
            <RefreshCw size={16} />
            Resume Goal
          </button>
        </div>
      )}
      {approvalRequired && proposal && (
        <div className="approval-card warning">
          <div className="approval-card-title">
            <ClipboardCheck size={17} />
            <strong>human approval required</strong>
          </div>
          <p>{proposal.summary || `${proposal.command} 실행 요청`}</p>
          <div className="proposal-meta">
            <span>command</span>
            <code>{proposal.command}</code>
            <span>args</span>
            <code>{formatJson(proposal.command_args)}</code>
          </div>
          <code>{proposal.proposal_hash}</code>
          <button type="button" onClick={onApprove} disabled={busy}>
            <CheckCircle2 size={16} />
            Approve proposal
          </button>
        </div>
      )}
      {approvedReady && (
        <div className="approval-card success">
          <div className="approval-card-title">
            <Play size={17} />
            <strong>approved step ready</strong>
          </div>
          <p>승인된 proposal_hash와 같은 step만 PC2 secure worker에서 실행합니다.</p>
          <button type="button" onClick={onRunApproved} disabled={busy}>
            <Play size={16} />
            Run approved step
          </button>
        </div>
      )}
      {reviewEvent && (
        <div className="approval-card warning">
          <div className="approval-card-title">
            <AlertTriangle size={17} />
            <strong>data preflight review</strong>
          </div>
          <p>{summarizeEvent(reviewEvent)}</p>
          <button type="button" onClick={onAcknowledgeReview} disabled={busy}>
            <CheckCircle2 size={16} />
            Acknowledge Review
          </button>
        </div>
      )}
      {canFinalizeReport && !reportReady && (
        <div className="approval-card success">
          <div className="approval-card-title">
            <FileText size={17} />
            <strong>report can be finalized</strong>
          </div>
          <p>검증된 public card만 모아 final report를 생성합니다.</p>
          <button type="button" onClick={onFinalize} disabled={busy}>
            <FileText size={16} />
            Finalize Report
          </button>
        </div>
      )}
    </div>
  );
}

function GuidedFlowPanel({ goal, events, proposal }) {
  const completed = completedCommandSet(events);
  const nextStep = nextGuidedStep(events);
  const reportReady = hasFinalReport(events);
  const readyForReport = isGuidedFlowComplete(events) && !reportReady;
  return (
    <div className="guided-flow">
      {guidedSteps.map((step, index) => {
        const done = completed.has(step.command);
        const waitingApproval = goal?.phase === "waiting_approval" && proposal?.command === step.command;
        const waitingLlm = goal?.phase === "waiting_for_llm" && proposal?.command === step.command;
        const isNext = nextStep?.command === step.command;
        const tone = done ? "success" : waitingApproval || waitingLlm ? "warning" : isNext ? "neutral" : "locked";
        const status = done ? "done" : waitingApproval ? "approval" : waitingLlm ? "waiting llm" : isNext ? "next" : "locked";
        const Icon = step.command === "propose_hypothesis" ? Sparkles : Activity;
        return (
          <div className={`guided-step ${tone}`} key={step.command}>
            <IconBadge icon={done ? CheckCircle2 : Icon} tone={tone === "locked" ? "neutral" : tone} />
            <div>
              <strong>
                {index + 1}. {step.label}
              </strong>
              <span>{step.summary}</span>
            </div>
            <code>{status}</code>
          </div>
        );
      })}
      <div className={`guided-step ${reportReady ? "success" : readyForReport ? "warning" : "locked"}`}>
        <IconBadge icon={reportReady ? CheckCircle2 : FileText} tone={reportReady ? "success" : readyForReport ? "warning" : "neutral"} />
        <div>
          <strong>5. Public report</strong>
          <span>released card와 LLM public event만 모아 생성</span>
        </div>
        <code>{reportReady ? "done" : readyForReport ? "ready" : "locked"}</code>
      </div>
    </div>
  );
}

function ReportPanel({ events }) {
  const report = newestReport(events);
  if (!report) {
    return (
      <div className="report-empty">
        <FileText size={28} />
        <p>승인된 worker step을 실행한 뒤 final report를 생성합니다.</p>
      </div>
    );
  }
  return (
    <div className="report-card">
      <div className="report-title-row">
        <h3>{report.title || "Public report"}</h3>
        <StatusPill tone={report.status === "ok" ? "success" : "warning"}>{report.status || "ready"}</StatusPill>
      </div>
      <p>{report.summary}</p>
      <div className="report-section-list">
        {(report.sections || []).map((section, index) => (
          <div className="report-section" key={`${section.card_id || "section"}-${index}`}>
            <strong>{section.title || section.card_id}</strong>
            <span>{section.summary}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function CapabilityStatus({ health, events }) {
  const finalReport = hasFinalReport(events);
  const workerCard = latestEvent(events, "step_result_card");
  const llmEvent = latestEvent(events, "llm_public_event") || latestEvent(events, "llm_unavailable");
  const llmPayload = eventPayload(llmEvent);
  const llmPublicEvent = llmPayload.public_event || {};
  const rows = [
    ["Web API", health?.status === "ok" ? "ready" : "offline", health?.auth_required ? "token required" : "local"],
    ["Secure Worker", workerCard ? eventPayload(workerCard).worker_status || "ok" : "waiting", "public card boundary"],
    [
      "Local LLM",
      llmEvent ? llmPayload.worker_status || "public event" : "not called",
      llmPublicEvent.raw_model_text_released === false ? "raw model text not released" : "llama.cpp optional",
    ],
    ["Reporter", finalReport ? "completed" : "waiting", "public report only"],
  ];
  return (
    <div className="capability-list">
      {rows.map(([name, status, meta]) => (
        <div className="capability-row" key={name}>
          <span>{name}</span>
          <strong>{status}</strong>
          <small>{meta}</small>
        </div>
      ))}
    </div>
  );
}

function nextOperatorAction(health, goal, events, proposal) {
  if (!health?.worker_configured) {
    if (health?.worker_url_configured && !health?.worker_auth_configured) {
      return "PC1 Web UI에 PI_AGENT_WORKER_TOKEN을 설정한 뒤 서버를 다시 시작합니다.";
    }
    if (!health?.worker_url_configured && health?.worker_auth_configured) {
      return "PC1 Web UI에 PI_WORKER_URL=http://<pc2-ip>:9000 값을 설정합니다.";
    }
    return "PC2에서 GPU llama.cpp와 secure worker를 띄운 뒤 PC1 Web UI를 worker env와 함께 시작합니다.";
  }
  if (events.length === 0) return "Start Goal Session을 눌러 첫 data preflight proposal을 만듭니다.";
  if (goal?.phase === "waiting_approval") return "Approval Queue에서 proposal_hash를 확인하고 Approve proposal을 누릅니다.";
  if (goal?.phase === "running" && proposal) return "승인된 step을 Run approved step으로 PC2 secure worker에 보냅니다.";
  if (goal?.phase === "waiting_for_llm") return "PC2의 llama.cpp health를 확인한 뒤 Run approved step으로 같은 step을 재시도합니다.";
  if (latestUnacknowledgedReview(events)) return "Data preflight review 항목을 확인하고 Acknowledge Review를 누릅니다.";
  if (canFinalizeGuidedReport(events)) return "Final Report를 생성해 public-safe report를 확인합니다.";
  if (!hasFinalReport(events)) return "Send to PI로 다음 step을 제안받거나 Auto Continue로 guided flow를 진행합니다.";
  return "Public report가 준비되었습니다. 필요한 경우 새 session으로 다음 연구 질문을 시작합니다.";
}

function OperatorReadiness({ health, goal, events, proposal }) {
  const workerReady = Boolean(health?.worker_configured);
  const rows = [
    {
      label: "PC1 Web UI",
      value: health?.status === "ok" ? "ready" : "checking",
      help: health?.auth_required ? "API token mode" : "local operator mode",
      tone: health?.status === "ok" ? "success" : "warning",
    },
    {
      label: "PC2 Worker Config",
      value: workerReady ? "configured" : "missing",
      help: workerReady ? "PI_WORKER_URL + token present" : "PC1 needs worker URL and token env",
      tone: workerReady ? "success" : "warning",
    },
    {
      label: "Worker Endpoint",
      value: health?.worker_endpoint_kind || "unknown",
      help: "raw IP/URL is never rendered in the browser",
      tone: health?.worker_endpoint_kind === "public_ip" ? "danger" : "neutral",
    },
    {
      label: "Run Mode",
      value: health?.run_mode || "loading",
      help: workerReady ? "remote secure worker calls enabled" : "UI/API is up, worker calls will block",
      tone: workerReady ? "success" : "warning",
    },
  ];
  return (
    <div className="operator-readiness">
      <div className="operator-next-action">
        <strong>Next action</strong>
        <p>{nextOperatorAction(health, goal, events, proposal)}</p>
      </div>
      <div className="capability-list">
        {rows.map((row) => (
          <div className={`capability-row ${row.tone}`} key={row.label}>
            <span>{row.label}</span>
            <strong>{row.value}</strong>
            <small>{row.help}</small>
          </div>
        ))}
      </div>
    </div>
  );
}

function TimelineStrip({ events }) {
  if (events.length === 0) {
    return (
      <div className="timeline-empty">
        <ListChecks size={18} />
        <span>아직 공개 event가 없습니다. Start Goal Session으로 첫 proposal을 생성합니다.</span>
      </div>
    );
  }
  return (
    <div className="timeline-strip" aria-label="public event timeline">
      {events.slice(-10).map((event, index) => {
        const actor = actorForEvent(event);
        const Icon = iconForActor(actor);
        return (
          <div className={`timeline-card ${eventTone(event)}`} key={event.event_id} title={event.event_type}>
            <IconBadge icon={Icon} tone={eventTone(event)} />
            <span>{actor}</span>
            <strong>{titleForEvent(event)}</strong>
            <code>{event.seq || index + 1}</code>
          </div>
        );
      })}
    </div>
  );
}

function formatGoalUpdatedAt(value) {
  const timestamp = Number(value || 0);
  if (!Number.isFinite(timestamp) || timestamp <= 0) return "unknown";
  return new Date(timestamp * 1000).toLocaleString([], {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function RecentGoalsPanel({ goals, currentGoalId, busy, onLoadGoal }) {
  if (!goals.length) {
    return <div className="empty-state compact">아직 저장된 goal session이 없습니다.</div>;
  }
  return (
    <div className="recent-goal-list" aria-label="recent goal sessions">
      {goals.map((item) => {
        const isCurrent = item.goal_id === currentGoalId;
        return (
          <button
            type="button"
            className={`recent-goal ${isCurrent ? "current" : ""}`}
            key={item.goal_id}
            onClick={() => onLoadGoal(item.goal_id)}
            disabled={busy}
          >
            <Activity size={16} />
            <span>
              <strong>{item.title}</strong>
              <small>
                {item.phase} · {item.last_public_seq || 0} events · {formatGoalUpdatedAt(item.updated_at_unix)}
              </small>
            </span>
          </button>
        );
      })}
    </div>
  );
}

function NavigationRail({ health, goal, report }) {
  const items = [
    ["Console", Send, true],
    ["Goals", Target, Boolean(goal)],
    ["Data", Database, Boolean(health?.worker_configured)],
    ["Report", FileText, Boolean(report)],
    ["Logs", ListChecks, false],
  ];
  return (
    <aside className="navigation-rail" aria-label="operator navigation">
      <div className="rail-logo">
        <ShieldCheck size={20} />
      </div>
      <nav>
        {items.map(([label, Icon, active]) => (
          <button type="button" className={active ? "active" : ""} key={label}>
            <Icon size={18} />
            <span>{label}</span>
          </button>
        ))}
      </nav>
      <div className="rail-status">
        <span className={health?.worker_configured ? "ready" : "waiting"} />
        <small>{health?.worker_configured ? "Worker" : "Setup"}</small>
      </div>
    </aside>
  );
}

function HeaderStatusCard({ icon: Icon, label, value, meta, tone = "neutral" }) {
  return (
    <div className={`header-status-card ${tone}`}>
      <Icon size={16} />
      <span>{label}</span>
      <strong>{value}</strong>
      {meta ? <small>{meta}</small> : null}
    </div>
  );
}

function TopConnectionBar({ health, contractVersion, token, setToken, goal }) {
  const workerReady = Boolean(health?.worker_configured);
  const apiReady = health?.status === "ok";
  return (
    <div className="connection-bar">
      <div className="connection-cluster">
        <HeaderStatusCard
          icon={Activity}
          label="API"
          value={apiReady ? "API ready" : "checking"}
          meta={health?.auth_required ? "token required" : "local mode"}
          tone={apiReady ? "success" : "warning"}
        />
        <HeaderStatusCard
          icon={Server}
          label="PC2 Worker"
          value={workerReady ? "Worker connected" : "not configured"}
          meta={health?.worker_endpoint_kind || "endpoint hidden"}
          tone={workerReady ? "success" : "warning"}
        />
        <HeaderStatusCard
          icon={Sparkles}
          label="Local LLM"
          value="Local LLM"
          meta={workerReady ? "llama.cpp via worker" : "waiting for worker"}
          tone={workerReady ? "neutral" : "warning"}
        />
      </div>
      <div className="session-cluster">
        <label className="token-control">
          <KeyRound size={16} />
          <input
            type="password"
            placeholder="API token"
            value={token}
            onChange={(event) => setToken(event.target.value)}
          />
          <Copy size={14} />
        </label>
        <div className="session-select">
          <span>Session</span>
          <strong>{goal?.goal_id ? goal.goal_id.slice(0, 18) : "new goal"}</strong>
        </div>
        <button type="button" className="icon-button" aria-label="help">
          <HelpCircle size={17} />
        </button>
        <button type="button" className="icon-button" aria-label="theme">
          <Sun size={17} />
        </button>
        <StatusPill tone="neutral">{contractVersion}</StatusPill>
      </div>
    </div>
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

  const proposal = useMemo(() => latestProposal(events), [events]);
  const report = useMemo(() => newestReport(events), [events]);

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
    const objective = cleanOperatorMessage(objectiveText) || guidedDemoPrompt;
    const payload = await api.createGoal(token, {
      title: goalTitleFromMessage(objective),
      objective,
    });
    setGoal(payload.goal);
    setEvents([]);
    setCursor(0);
    await refreshEvents(payload.goal.goal_id, 0);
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
          />
        </header>

        {error && (
          <div className="error-banner">
            <AlertTriangle size={18} />
            <span>{error}</span>
          </div>
        )}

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
                  <button type="button" className="icon-button" aria-label="download report">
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
              <OperatorReadiness health={health} goal={goal} events={events} proposal={proposal} />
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
