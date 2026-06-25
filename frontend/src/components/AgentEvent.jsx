import { Bot, FileText, Server, ShieldCheck, Sparkles, UserCheck } from "lucide-react";
import { actorForEvent, eventPayload, eventTone, formatJson, summarizeEvent, titleForEvent } from "../lib/eventModel.js";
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
