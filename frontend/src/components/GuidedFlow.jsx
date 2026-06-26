import { Activity, CheckCircle2, FileText, Sparkles } from "lucide-react";
import { completedCommandSet, guidedSteps, hasFinalReport, isGuidedFlowComplete, nextGuidedStep } from "../lib/eventModel.js";
import { IconBadge } from "./Primitives.jsx";

export function GuidedFlowPanel({ goal, events, proposal }) {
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
          <strong>{guidedSteps.length + 1}. Public report</strong>
          <span>released card와 LLM public event만 모아 생성</span>
        </div>
        <code>{reportReady ? "done" : readyForReport ? "ready" : "locked"}</code>
      </div>
    </div>
  );
}
