import { Download, LoaderCircle, RefreshCw, Send, ShieldCheck, Sparkles } from "lucide-react";
import { actorForEvent, chatLineForEvent, eventTone, liveAgentLine, titleForEvent, workflowProgress } from "../lib/eventModel.js";
import { StatusPill } from "./Primitives.jsx";

function ProgressPanel({ events, goal, busy, activeOperation, operationLine }) {
  const progress = workflowProgress(events, goal, busy);
  return (
    <div className={`workflow-progress ${progress.tone}`}>
      <div className="progress-title-row">
        <strong>Run Progress</strong>
        <span>
          {progress.completedSteps}/{progress.totalSteps} steps
        </span>
      </div>
      <div className="progress-track" aria-label="guided run progress">
        <div style={{ width: `${progress.percent}%` }} />
      </div>
      <p>{progress.label}</p>
      {activeOperation ? (
        <div className="progress-current">
          <LoaderCircle size={14} />
          <span>{operationLine}</span>
        </div>
      ) : null}
    </div>
  );
}

function ChatTranscript({ events, goal, message, busy, activeOperation, operationLine }) {
  const recentEvents = events.slice(-8);
  const researcherMessage = goal?.objective || message;
  return (
    <div className="chat-log">
      <div className="system-note">
        <ShieldCheck size={17} />
        <span>PC1은 질문/승인/report만 다루고, private data 접근은 PC2 secure worker에서 처리합니다.</span>
      </div>
      <div className="chat-message user">
        <strong>Researcher</strong>
        <p>{researcherMessage}</p>
      </div>
      <div className="chat-message assistant live">
        <strong>PI Agent</strong>
        <p>{liveAgentLine(goal, events, busy)}</p>
      </div>
      {recentEvents.map((event) => (
        <div className={`chat-message assistant ${eventTone(event)}`} key={`chat-${event.event_id}`}>
          <strong>
            {actorForEvent(event)}
            <span>{titleForEvent(event)}</span>
          </strong>
          <p>{chatLineForEvent(event)}</p>
          <small>public event #{event.seq || "?"}</small>
        </div>
      ))}
      {busy || activeOperation ? (
        <div className="chat-message assistant working">
          <strong>PI Agent</strong>
          <p>
            <LoaderCircle size={14} />
            {operationLine || "현재 step을 처리하고 public event를 기다리는 중입니다."}
          </p>
          {activeOperation ? <small>active operation · {activeOperation}</small> : null}
        </div>
      ) : null}
    </div>
  );
}

export function ChatConsole({
  goal,
  events,
  message,
  setMessage,
  busy,
  activeOperation,
  operationLine,
  report,
  onStartNewDemoSession,
  onRunGuidedDemo,
  onResetDemoSession,
  onDownloadEvidenceSummary,
  onStartGoalSession,
  onSendToPi,
  onAutoContinue,
}) {
  return (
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

      <ChatTranscript
        events={events}
        goal={goal}
        message={message}
        busy={busy}
        activeOperation={activeOperation}
        operationLine={operationLine}
      />
      <ProgressPanel
        events={events}
        goal={goal}
        busy={busy}
        activeOperation={activeOperation}
        operationLine={operationLine}
      />

      <div className="composer">
        <div className="demo-mode-panel">
          <div>
            <strong>Demo Mode</strong>
            <span>{report ? "report ready" : goal?.goal_id ? "session active" : "ready"}</span>
          </div>
          <button type="button" onClick={onStartNewDemoSession} disabled={busy}>
            <Sparkles size={16} />
            New Demo Session
          </button>
          <button type="button" className="primary" onClick={onRunGuidedDemo} disabled={busy}>
            <RefreshCw size={16} />
            Run Guided Demo
          </button>
          <button type="button" onClick={onResetDemoSession} disabled={busy}>
            <RefreshCw size={16} />
            Reset Demo
          </button>
          <button type="button" onClick={onDownloadEvidenceSummary} disabled={!events.length}>
            <Download size={16} />
            Download Evidence Summary
          </button>
        </div>
        <label>
          <span>연구 질문</span>
          <textarea value={message} onChange={(event) => setMessage(event.target.value)} rows={4} />
        </label>
        <div className="composer-actions">
          <button type="button" className="primary" onClick={onStartGoalSession} disabled={busy}>
            <Sparkles size={17} />
            Start Goal Session
          </button>
          <button type="button" onClick={onSendToPi} disabled={busy}>
            <Send size={17} />
            Send to PI
          </button>
          <button type="button" onClick={onAutoContinue} disabled={busy}>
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
  );
}
