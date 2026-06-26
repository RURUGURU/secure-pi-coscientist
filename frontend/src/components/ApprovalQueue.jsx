import { AlertTriangle, CheckCircle2, ClipboardCheck, FileText, Play, RefreshCw } from "lucide-react";
import {
  eventPayload,
  formatJson,
  hasFinalReport,
  latestEvent,
  latestUnacknowledgedReview,
  summarizeEvent,
} from "../lib/eventModel.js";

export function ApprovalQueue({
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
  resumePlan,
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
          {resumePlan?.body ? <p>{resumePlan.body}</p> : null}
          <button type="button" onClick={onResume} disabled={busy}>
            <RefreshCw size={16} />
            {resumePlan?.label || "Resume Goal"}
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
            Approve Step
          </button>
        </div>
      )}
      {approvedReady && (
        <div className="approval-card success">
          <div className="approval-card-title">
            <Play size={17} />
            <strong>approved step ready</strong>
          </div>
          <p>승인된 proposal_hash와 같은 step만 secure worker에서 실행합니다.</p>
          <button type="button" onClick={onRunApproved} disabled={busy}>
            <Play size={16} />
            Run Step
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
            Confirm Review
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
