export const guidedDemoPrompt = "공개 RetinaMNIST manifest를 점검하고 public model-card report까지 만들어줘.";

export const guidedSteps = [
  {
    command: "analyze_data",
    label: "Dataset preflight",
    summary: "RetinaMNIST manifest 공개 가능성 점검",
    message: "Run dataset preflight before any hypothesis.",
    command_args: { manifest_id: "retinamnist-public" },
    evidence_refs: ["operator-question"],
  },
  {
    command: "analyze_class_balance",
    label: "Class balance",
    summary: "aggregate label distribution 점검",
    message: "Summarize released aggregate label balance.",
    command_args: { manifest_id: "retinamnist-public" },
    evidence_refs: ["dataset-preflight"],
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
    command: "draft_model_card",
    label: "Model-card summary",
    summary: "public model-card style 요약",
    message: "Draft a public model-card summary from released aggregate dataset and metrics.",
    command_args: { manifest_id: "retinamnist-public", metrics_id: "baseline-metrics" },
    evidence_refs: ["dataset-preflight", "class-balance", "metric-analysis", "error-analysis"],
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
    evidence_refs: ["dataset-preflight", "class-balance", "metric-analysis", "error-analysis", "model-card-summary"],
  },
];

export function eventPayload(event) {
  return event?.public_payload || event?.payload || {};
}

export function eventTone(event) {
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

export function actorForEvent(event) {
  const type = String(event?.event_type || "");
  if (type === "goal_created" || type === "step_proposed" || type === "goal_resumed") return "PI";
  if (type === "proposal_approved") return "Human";
  if (type.includes("approval") || type.includes("acknowledged")) return "Human Gate";
  if (type === "step_started" || type === "step_result_card") return "Secure Worker";
  if (type === "llm_public_event" || type === "llm_unavailable") return "Local LLM";
  if (type === "final_report_ready" || type === "final_report_failed") return "Reporter";
  return "Sentinel";
}

export function summarizeEvent(event) {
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

export function titleForEvent(event) {
  const payload = eventPayload(event);
  const type = String(event?.event_type || "event");
  const card = payload.public_card || {};
  if (type === "step_result_card") return `${payload.command || "worker"} · ${card.status || payload.worker_status || "result"}`;
  if (type === "step_proposed") return `proposal · ${payload.command || "step"}`;
  return type.replaceAll("_", " ");
}

export function latestEvent(events, eventType) {
  return [...events].reverse().find((event) => event.event_type === eventType) || null;
}

export function latestProposal(events) {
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

export function latestUnacknowledgedReview(events) {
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

export function newestReport(events) {
  const event = latestEvent(events, "final_report_ready");
  return event ? eventPayload(event).public_report || null : null;
}

const SENSITIVE_REPORT_KEY_PATTERN = /patient|token|secret|path|endpoint|url|authorization/i;

export function reportSections(events) {
  const report = newestReport(events);
  return Array.isArray(report?.sections) ? report.sections : [];
}

export function reportOverview(events) {
  const report = newestReport(events);
  const sections = reportSections(events);
  const sourceCardCount = Array.isArray(report?.source_card_ids) ? report.source_card_ids.length : 0;
  const metricCount = sections.reduce((count, section) => {
    const metrics = section?.metrics || {};
    return count + Object.keys(metrics).filter((key) => !SENSITIVE_REPORT_KEY_PATTERN.test(key)).length;
  }, 0);
  return {
    sections: sections.length,
    sourceCards: sourceCardCount,
    metrics: metricCount,
    caveats: Array.isArray(report?.caveats) ? report.caveats.length : 0,
  };
}

export function reportMetricRows(events, limit = 8) {
  const rows = [];
  for (const section of reportSections(events)) {
    const metrics = section?.metrics || {};
    for (const [metric, value] of Object.entries(metrics)) {
      // [SECURITY][Risk:Major][Scope:public_report_ui]
      // The report renderer is PC1-facing. It only summarizes validator-approved
      // public report sections and drops obviously sensitive key names so future
      // report extensions do not accidentally surface raw identifiers or endpoints.
      if (SENSITIVE_REPORT_KEY_PATTERN.test(metric)) continue;
      if (value && typeof value === "object") continue;
      rows.push({
        source: section.title || section.card_id || "Public section",
        metric,
        value,
      });
      if (rows.length >= limit) return rows;
    }
  }
  return rows;
}

export function formatMetricValue(value) {
  if (typeof value === "number") {
    return new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(value);
  }
  if (typeof value === "boolean") return value ? "true" : "false";
  if (value === null || value === undefined || value === "") return "-";
  return String(value);
}

export function hasFinalReport(events) {
  return Boolean(newestReport(events));
}

export function completedCommandSet(events) {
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

export function nextGuidedStep(events) {
  const completed = completedCommandSet(events);
  return guidedSteps.find((step) => !completed.has(step.command)) || null;
}

export function isGuidedFlowComplete(events) {
  const completed = completedCommandSet(events);
  return guidedSteps.every((step) => completed.has(step.command));
}

export function canFinalizeGuidedReport(events) {
  return isGuidedFlowComplete(events) && !hasFinalReport(events);
}

export function buildEvidenceSummary({ health, goal, events }) {
  const report = newestReport(events);
  const completed = [...completedCommandSet(events)].sort();
  return {
    schema_version: 1,
    goal: goal
      ? {
          goal_id: goal.goal_id,
          title: goal.title,
          status: goal.status,
          phase: goal.phase,
        }
      : null,
    worker: {
      configured: Boolean(health?.worker_configured),
      endpoint_kind: health?.worker_endpoint_kind || "unknown",
      run_mode: health?.run_mode || "unknown",
    },
    counts: {
      public_events: events.length,
      completed_commands: completed.length,
    },
    completed_commands: completed,
    final_report: report
      ? {
          report_id: report.report_id,
          title: report.title,
          status: report.status,
          section_count: Array.isArray(report.sections) ? report.sections.length : 0,
          source_card_count: Array.isArray(report.source_card_ids) ? report.source_card_ids.length : 0,
          public_event_count: Array.isArray(report.public_event_ids) ? report.public_event_ids.length : 0,
        }
      : null,
    public_events: events.map((event) => ({
      seq: event.seq,
      event_id: event.event_id,
      event_type: event.event_type,
      actor: actorForEvent(event),
      title: titleForEvent(event),
      summary: summarizeEvent(event),
    })),
  };
}

export function appendUniqueEvents(previous, next) {
  const seen = new Set(previous.map((event) => event.event_id));
  return [...previous, ...next.filter((event) => !seen.has(event.event_id))];
}

export function formatJson(value) {
  return JSON.stringify(value || {}, null, 2);
}

export function cleanOperatorMessage(value) {
  return String(value || "").trim();
}

export function goalTitleFromMessage(value) {
  const clean = cleanOperatorMessage(value).replace(/\s+/g, " ");
  if (!clean) return "Secure co-scientist session";
  return clean.length > 34 ? `${clean.slice(0, 34)}...` : clean;
}

export function runtimeAlerts(health, goal, events) {
  const alerts = [];
  const latestLlmUnavailable = latestEvent(events, "llm_unavailable");
  const latestFailedReport = latestEvent(events, "final_report_failed");
  if (health && !health.worker_configured) {
    alerts.push({
      tone: "warning",
      title: "PC2 worker not configured",
      body: "PI_WORKER_URL과 PI_AGENT_WORKER_TOKEN을 설정한 뒤 Web UI를 다시 시작합니다.",
    });
  }
  if (health?.worker_endpoint_kind === "public_ip") {
    alerts.push({
      tone: "danger",
      title: "Unsafe worker endpoint",
      body: "public IP worker는 차단해야 합니다. private numeric IP 또는 SSH tunnel을 사용합니다.",
    });
  }
  if (goal?.status === "blocked" || goal?.phase === "blocked") {
    alerts.push({
      tone: "danger",
      title: "Goal blocked",
      body: goal.blocked_reason || "Approval Queue에서 resume 가능 여부를 확인합니다.",
    });
  }
  if (goal?.phase === "waiting_for_llm" || latestLlmUnavailable) {
    alerts.push({
      tone: "warning",
      title: "Local LLM waiting",
      body: "PC2의 llama.cpp health를 확인한 뒤 같은 approved step을 재시도합니다.",
    });
  }
  if (latestFailedReport) {
    alerts.push({
      tone: "danger",
      title: "Report finalization failed",
      body: summarizeEvent(latestFailedReport),
    });
  }
  return alerts;
}

export function formatGoalUpdatedAt(value) {
  const timestamp = Number(value || 0);
  if (!Number.isFinite(timestamp) || timestamp <= 0) return "unknown";
  return new Date(timestamp * 1000).toLocaleString([], {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}
