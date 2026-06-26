import { Bot, FileText, Server, ShieldCheck, Sparkles, UserCheck } from "lucide-react";
import { actorForEvent, eventPayload, eventTone, formatJson, llmStepResultFromEvent, summarizeEvent, titleForEvent } from "../lib/eventModel.js";
import { IconBadge } from "./Primitives.jsx";

function iconForActor(actor) {
  if (actor === "PI") return Bot;
  if (actor === "Human Gate") return UserCheck;
  if (actor === "Secure Worker") return Server;
  if (actor === "Local LLM") return Sparkles;
  if (actor === "Reporter") return FileText;
  return ShieldCheck;
}

export function AgentEvent({ event }) {
  const actor = actorForEvent(event);
  const Icon = iconForActor(actor);
  const tone = eventTone(event);
  const payload = eventPayload(event);
  const llmStepResult = llmStepResultFromEvent(event);
  const hasLlmStepResult = Boolean(llmStepResult.schema);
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
      {hasLlmStepResult && (
        <div className="llm-step-result" aria-label="LLM public step result">
          <strong>{llmStepResult.hypothesis}</strong>
          <span>{llmStepResult.rationale}</span>
          <small>{llmStepResult.next_step}</small>
        </div>
      )}
      <details>
        <summary>public payload</summary>
        <pre>{formatJson(payload)}</pre>
      </details>
    </article>
  );
}
