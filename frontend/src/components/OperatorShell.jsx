import {
  Activity,
  Copy,
  Database,
  FileText,
  HelpCircle,
  KeyRound,
  ListChecks,
  Send,
  Server,
  ShieldCheck,
  Sparkles,
  Sun,
  Target,
} from "lucide-react";
import { latestEvent } from "../lib/eventModel.js";
import { StatusPill } from "./Primitives.jsx";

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

export function NavigationRail({ health, goal, report }) {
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

export function TopConnectionBar({ health, contractVersion, token, setToken, goal, events, workerCheck }) {
  const workerReady = Boolean(health?.worker_configured);
  const apiReady = health?.status === "ok";
  const checkedWorker = workerCheck?.worker || {};
  const workerCompatible = checkedWorker.registry_status === "compatible";
  const workerMismatch = checkedWorker.registry_status === "mismatch";
  const llmEvent = latestEvent(events, "llm_public_event") || latestEvent(events, "llm_unavailable");
  const llmReady = llmEvent?.event_type === "llm_public_event";
  const llmWaiting = llmEvent?.event_type === "llm_unavailable";
  const workerValue = workerMismatch
    ? "worker version mismatch"
    : workerCompatible
      ? "worker compatible"
      : workerReady
        ? "worker configured"
        : "not configured";
  const workerMeta = workerMismatch
    ? `missing: ${(checkedWorker.missing_commands || []).join(", ")}`
    : workerCompatible
      ? `${checkedWorker.command_count || "?"}/${checkedWorker.expected_command_count || "?"} commands`
      : health?.worker_endpoint_kind || "endpoint hidden";
  const workerTone = workerMismatch ? "warning" : workerCompatible || workerReady ? "success" : "warning";
  const llmValue = llmReady ? "Local LLM ready" : llmWaiting ? "LLM waiting" : workerReady ? "LLM via worker" : "waiting";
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
          value={workerValue}
          meta={workerMeta}
          tone={workerTone}
        />
        <HeaderStatusCard
          icon={Sparkles}
          label="Local LLM"
          value={llmValue}
          meta={llmReady ? "raw text not released" : workerReady ? "PC2 loopback llama.cpp" : "waiting for worker"}
          tone={llmReady ? "success" : llmWaiting ? "warning" : workerReady ? "neutral" : "warning"}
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
