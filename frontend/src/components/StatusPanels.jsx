import { Activity, AlertTriangle, Bot, CheckCircle2, FileText, ListChecks, Server } from "lucide-react";
import {
  actorForEvent,
  eventPayload,
  eventTone,
  formatGoalUpdatedAt,
  hasFinalReport,
  latestEvent,
  latestUnacknowledgedReview,
  summarizeEvent,
  titleForEvent,
} from "../lib/eventModel.js";
import { IconBadge } from "./Primitives.jsx";

function iconForActor(actor) {
  if (actor === "PI") return Bot;
  if (actor === "Secure Worker") return Server;
  if (actor === "Reporter") return FileText;
  return CheckCircle2;
}

export function RuntimeAlerts({ alerts }) {
  if (!alerts.length) return null;
  return (
    <div className="runtime-alert-list" aria-label="runtime status alerts">
      {alerts.map((alert) => (
        <div className={`runtime-alert ${alert.tone}`} key={`${alert.title}-${alert.body}`}>
          <AlertTriangle size={17} />
          <span>
            <strong>{alert.title}</strong>
            <small>{alert.body}</small>
          </span>
        </div>
      ))}
    </div>
  );
}

export function CapabilityStatus({ health, events }) {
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
  if (!hasFinalReport(events)) return "Send to PI로 다음 step을 제안받거나 Auto Continue로 guided flow를 진행합니다.";
  return "Public report가 준비되었습니다. 필요한 경우 새 session으로 다음 연구 질문을 시작합니다.";
}

export function OperatorReadiness({ health, goal, events, proposal, canFinalizeReport }) {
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
        <p>{canFinalizeReport ? "Final Report를 생성해 public-safe report를 확인합니다." : nextOperatorAction(health, goal, events, proposal)}</p>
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

export function TimelineStrip({ events }) {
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

export function RecentGoalsPanel({ goals, currentGoalId, busy, onLoadGoal }) {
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
