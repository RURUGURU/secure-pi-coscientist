export const guidedDemoPrompt = "공개 예시 manifest를 점검하고 public model-card report까지 만들어줘.";

export const guidedSteps = [
  {
    command: "analyze_data",
    label: "Dataset preflight",
    summary: "공개 예시 manifest 공개 가능성 점검",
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
    command: "check_split_leakage",
    label: "Split leakage detail",
    summary: "patient/hash split leakage 공개 점검",
    message: "Check released split-leakage details before metric interpretation.",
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
    command: "analyze_subgroup_metrics",
    label: "Subgroup metrics",
    summary: "aggregate subgroup metric gap 요약",
    message: "Summarize released aggregate subgroup metric gaps.",
    command_args: { metrics_id: "baseline-metrics" },
    evidence_refs: ["metric-analysis"],
  },
  {
    command: "draft_model_card",
    label: "Model-card summary",
    summary: "public model-card style 요약",
    message: "Draft a public model-card summary from released aggregate dataset and metrics.",
    command_args: { manifest_id: "retinamnist-public", metrics_id: "baseline-metrics" },
    evidence_refs: ["dataset-preflight", "class-balance", "split-leakage", "metric-analysis", "error-analysis", "subgroup-metrics"],
  },
  {
    command: "propose_hypothesis",
    label: "Local LLM proposal",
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
    evidence_refs: [
      "dataset-preflight",
      "class-balance",
      "split-leakage",
      "metric-analysis",
      "error-analysis",
      "subgroup-metrics",
      "model-card-summary",
    ],
  },
];

export function eventPayload(event) {
  return event?.public_payload || event?.payload || {};
}

export function llmStepResultFromEvent(event) {
  const payload = eventPayload(event);
  const publicEvent = payload.public_event || {};
  const result = publicEvent.llm_step_result || {};
  return result && typeof result === "object" ? result : {};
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
  if (type === "llm_public_event") {
    const llmResult = llmStepResultFromEvent(event);
    return llmResult.hypothesis || publicEvent.text || publicEvent.summary || "Local LLM public event가 반환되었습니다.";
  }
  if (type === "final_report_ready") return report.summary || "최종 public report가 준비되었습니다.";
  return payload.reason || "Public event가 기록되었습니다.";
}

export function chatLineForEvent(event) {
  const payload = eventPayload(event);
  const type = String(event?.event_type || "event");
  const card = payload.public_card || {};
  const report = payload.public_report || {};
  const publicEvent = payload.public_event || {};
  if (type === "goal_created") {
    return "좋습니다. 이 연구 질문을 goal로 열고, 첫 data preflight부터 안전하게 진행하겠습니다.";
  }
  if (type === "step_proposed") {
    return `${payload.command || "다음"} step을 제안했습니다. 실행 전 승인 항목에서 확인해 주세요.`;
  }
  if (type === "human_approval_required") {
    return "이 단계는 secure worker capability를 호출하므로 human approval을 기다리겠습니다.";
  }
  if (type === "proposal_approved") {
    return "승인을 확인했습니다. 같은 proposal hash로만 실행해 replay나 다른 step 실행을 막겠습니다.";
  }
  if (type === "step_started") {
    return "승인된 step을 secure worker에 보냈습니다. private data는 worker 안에서만 처리됩니다.";
  }
  if (type === "step_result_card") {
    return `${payload.command || "worker"} 결과가 public card로 돌아왔습니다. 상태는 ${card.status || payload.worker_status || "unknown"}입니다.`;
  }
  if (type === "data_preflight_review_acknowledged") {
    return "공개 caveat 확인을 기록했습니다. 이제 다음 분석이나 LLM step으로 넘어갈 수 있습니다.";
  }
  if (type === "llm_unavailable") {
    return "PC2 local llama.cpp가 아직 준비되지 않았습니다. LLM이 준비되면 같은 approved step을 재시도할 수 있습니다.";
  }
  if (type === "llm_public_event") {
    const llmResult = llmStepResultFromEvent(event);
    return llmResult.hypothesis || publicEvent.text || publicEvent.summary || "Local LLM이 공개 가능한 proposal event를 반환했습니다.";
  }
  if (type === "final_report_ready") {
    return report.summary || "Reporter가 public-safe final report를 준비했습니다.";
  }
  return summarizeEvent(event);
}

export function liveAgentLine(goal, events, busy = false) {
  if (busy) return "현재 step을 처리하고 있습니다. worker/LLM/report 결과가 public event로 돌아올 때까지 기다립니다.";
  if (goal?.phase === "waiting_approval") return "제안된 step이 승인 대기 중입니다. 확인 후 secure worker로 보낼 수 있습니다.";
  if (goal?.phase === "waiting_for_llm") return "Local LLM 준비를 기다리는 중입니다. secure worker의 llama.cpp 상태를 확인한 뒤 같은 step을 재시도하세요.";
  if (goal?.phase === "blocked" || goal?.status === "blocked") return friendlyErrorMessage(goal.blocked_reason || "goal_blocked");
  if (hasFinalReport(events)) return "Final report가 준비됐습니다. Markdown, HTML, Print/PDF로 발표 자료에 옮길 수 있습니다.";
  const nextStep = nextGuidedStep(events);
  if (nextStep) return `${nextStep.label} step이 다음 실행 후보입니다.`;
  return "연구 질문을 goal로 시작하면 PI가 첫 실행 step을 제안합니다.";
}

const OPERATION_STATUS_LINES = {
  start: "PI가 goal 상태를 확인하고 첫 data preflight proposal을 준비하고 있습니다.",
  send: "PI가 현재 public evidence 기준으로 다음 실행 step을 제안하고 있습니다.",
  approve: "Human approval을 기록하고 proposal hash를 고정하고 있습니다.",
  "run-approved": "Secure worker가 승인된 capability를 실행하고 public card를 반환하는 중입니다.",
  finalize: "Reporter가 검증된 public card와 LLM event만 모아 report를 생성하고 있습니다.",
  continue: "PI가 다음 필요한 동작을 판별해 approval, worker 실행, report 생성 중 하나를 진행합니다.",
  "run-guided-demo": "PI가 approval gate를 지키면서 example co-scientist flow를 순차 실행하고 있습니다.",
  "worker-check": "Secure worker health, registry, local llama.cpp, GPU hint를 확인하고 있습니다.",
  "load-goal": "저장된 goal session과 public event stream을 다시 불러오고 있습니다.",
  "new-demo": "새 goal session을 만들고 synthetic research flow를 준비하고 있습니다.",
};

export function operationStatusLine(activeOperation, goal) {
  if (!activeOperation) {
    return "";
  }
  if (goal?.phase === "waiting_for_llm") {
    return "PC2 local llama.cpp 준비를 기다립니다. LLM이 준비되면 같은 approved step을 재시도합니다.";
  }
  return OPERATION_STATUS_LINES[activeOperation] || "PI Agent가 현재 요청을 처리하고 있습니다.";
}

export function readinessSummary(health, workerCheck) {
  const worker = workerCheck?.worker || {};
  const registryReady = worker.registry_status === "compatible";
  const workerReachable = Boolean(worker.reachable);
  const llmReady = worker.llm?.status === "configured";
  const gpuReady = worker.gpu?.status === "configured";
  const checks = [
    { key: "web", label: "Web API", ok: health?.status === "ok", detail: health?.auth_required ? "token mode" : "local mode" },
    {
      key: "worker",
      label: "Secure worker",
      ok: workerReachable || Boolean(health?.worker_configured),
      detail: workerReachable ? "reachable" : health?.worker_configured ? "configured" : "missing URL/token",
    },
    {
      key: "registry",
      label: "Registry",
      ok: registryReady,
      detail: registryReady ? `${worker.command_count || "?"}/${worker.expected_command_count || "?"} commands` : workerCheck ? "mismatch or unavailable" : "not checked",
    },
    {
      key: "llm",
      label: "llama.cpp",
      ok: llmReady,
      detail: llmReady ? "configured" : workerCheck ? "waiting" : "not checked",
    },
    {
      key: "gpu",
      label: "GPU hint",
      ok: gpuReady,
      detail: gpuReady ? "reported" : workerCheck ? "not reported" : "not checked",
    },
  ];
  const readyCount = checks.filter((item) => item.ok).length;
  const score = Math.round((readyCount / checks.length) * 100);
  let tone = "warning";
  let label = "Needs check";
  if (score >= 80) {
    tone = "success";
    label = "Ready for demo";
  } else if (!health?.worker_configured || workerCheck?.status === "worker_unavailable" || workerCheck?.status === "worker_unauthorized") {
    tone = "danger";
    label = "Setup required";
  }
  return { score, tone, label, checks };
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

export function blockedResumePlan(goal) {
  if (!goal || (goal.status !== "blocked" && goal.phase !== "blocked")) return null;
  if (goal.approved_step_id) {
    return {
      target_phase: "running",
      reason: "operator restored worker connectivity",
      label: "Retry Approved Step",
      body: "승인된 step이 보존되어 있습니다. PC2 문제를 복구한 뒤 같은 approval로 재시도합니다.",
    };
  }
  if (goal.pending_step_id) {
    return {
      target_phase: "waiting_approval",
      reason: "operator reviewed blocked proposal state",
      label: "Review Proposal",
      body: "대기 중이던 proposal을 다시 확인하고 승인 단계부터 이어갑니다.",
    };
  }
  if (goal.blocked_reason === "final_report_failed") {
    return {
      target_phase: "reviewing",
      reason: "operator reviewed final report failure",
      label: "Return to Review",
      body: "public evidence를 다시 확인한 뒤 final report 생성을 재시도합니다.",
    };
  }
  return {
    target_phase: "reviewing",
    reason: "operator reviewed blocked state",
    label: "Return to Review",
    body: "원인을 확인한 뒤 새 proposal 또는 report 단계로 이어갑니다.",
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

export function workflowProgress(events, goal, busy = false) {
  const completed = completedCommandSet(events);
  const reportReady = hasFinalReport(events);
  const completedSteps = guidedSteps.filter((step) => completed.has(step.command)).length + (reportReady ? 1 : 0);
  const totalSteps = guidedSteps.length + 1;
  let label = "Goal을 만들고 첫 data preflight를 제안합니다.";
  let tone = "neutral";
  if (busy) {
    label = "PI/worker가 현재 step을 처리하는 중입니다.";
    tone = "warning";
  } else if (goal?.phase === "waiting_approval") {
    label = "Human approval을 기다리고 있습니다.";
    tone = "warning";
  } else if (goal?.phase === "waiting_for_llm") {
    label = "PC2 local llama.cpp 준비를 기다리고 있습니다.";
    tone = "warning";
  } else if (goal?.phase === "blocked" || goal?.status === "blocked") {
    label = friendlyErrorMessage(goal.blocked_reason || "goal_blocked");
    tone = "danger";
  } else if (reportReady) {
    label = "Public report가 준비되었습니다.";
    tone = "success";
  } else {
    const nextStep = nextGuidedStep(events);
    if (nextStep) label = `${nextStep.label} 단계가 다음 실행 대상입니다.`;
  }
  return {
    completedSteps,
    totalSteps,
    percent: Math.round((completedSteps / totalSteps) * 100),
    label,
    tone,
  };
}

export function formatMetricValue(value) {
  if (typeof value === "number") {
    return new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(value);
  }
  if (typeof value === "boolean") return value ? "true" : "false";
  if (value === null || value === undefined || value === "") return "-";
  return String(value);
}

function escapeMarkdown(value) {
  // Neutralize HTML first (many Markdown renderers pass raw HTML through, so an
  // unescaped <img onerror=...> from a compromised worker would execute), then
  // escape Markdown control characters.
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replace(/[\\`*_{}[\]()#+\-.!|]/g, "\\$&");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

export function reportFileBase(report, goal) {
  const raw = report?.report_id || goal?.goal_id || "secure-pi-public-report";
  return String(raw).replace(/[^A-Za-z0-9_.-]+/g, "-").replace(/^-+|-+$/g, "") || "secure-pi-public-report";
}

export function buildReportMarkdown(report, goal) {
  if (!report) return "";
  const lines = [
    `# ${escapeMarkdown(report.title || "Secure PI Co-Scientist Public Report")}`,
    "",
    `- Status: ${escapeMarkdown(report.status || "ready")}`,
    goal?.goal_id ? `- Goal: ${escapeMarkdown(goal.title || goal.goal_id)}` : "",
    "",
    escapeMarkdown(report.summary || ""),
    "",
  ].filter((line) => line !== "");

  const sections = Array.isArray(report.sections) ? report.sections : [];
  if (sections.length) {
    lines.push("## Public Evidence Sections", "");
    for (const section of sections) {
      lines.push(`### ${escapeMarkdown(section.title || section.card_id || "Public section")}`);
      lines.push("");
      lines.push(escapeMarkdown(section.summary || ""));
      const metrics = section.metrics || {};
      const metricEntries = Object.entries(metrics).filter(([key, value]) => key && value !== undefined);
      if (metricEntries.length) {
        lines.push("");
        lines.push("| Metric | Value |");
        lines.push("| --- | --- |");
        for (const [key, value] of metricEntries) {
          lines.push(`| ${escapeMarkdown(key)} | ${escapeMarkdown(formatMetricValue(value))} |`);
        }
      }
      lines.push("");
    }
  }

  const caveats = Array.isArray(report.caveats) ? report.caveats : [];
  if (caveats.length) {
    lines.push("## Caveats", "");
    caveats.forEach((item) => lines.push(`- ${escapeMarkdown(item)}`));
    lines.push("");
  }

  lines.push("_Generated from public-safe report fields only._", "");
  return lines.join("\n");
}

export function buildReportHtml(report, goal) {
  if (!report) return "";
  const sections = Array.isArray(report.sections) ? report.sections : [];
  const caveats = Array.isArray(report.caveats) ? report.caveats : [];
  const sectionHtml = sections
    .map((section) => {
      const metrics = section.metrics || {};
      const rows = Object.entries(metrics)
        .map(
          ([key, value]) =>
            `<tr><td>${escapeHtml(key)}</td><td>${escapeHtml(formatMetricValue(value))}</td></tr>`,
        )
        .join("");
      return `
        <section>
          <h2>${escapeHtml(section.title || section.card_id || "Public section")}</h2>
          <p>${escapeHtml(section.summary || "")}</p>
          ${rows ? `<table><thead><tr><th>Metric</th><th>Value</th></tr></thead><tbody>${rows}</tbody></table>` : ""}
        </section>`;
    })
    .join("");
  const caveatHtml = caveats.length
    ? `<section><h2>Caveats</h2><ul>${caveats.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></section>`
    : "";
  return `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <title>${escapeHtml(report.title || "Secure PI Co-Scientist Public Report")}</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #15202e; margin: 32px; line-height: 1.5; }
    h1 { font-size: 26px; margin-bottom: 8px; }
    h2 { font-size: 18px; margin-top: 28px; }
    .meta { color: #667588; font-size: 13px; margin-bottom: 22px; }
    section { border-top: 1px solid #d9e2ea; padding-top: 14px; }
    table { width: 100%; border-collapse: collapse; margin-top: 10px; table-layout: fixed; }
    th, td { border: 1px solid #d9e2ea; padding: 8px; text-align: left; overflow-wrap: anywhere; }
    th { background: #f3f6f9; }
    footer { margin-top: 28px; color: #667588; font-size: 12px; }
  </style>
</head>
<body>
  <h1>${escapeHtml(report.title || "Secure PI Co-Scientist Public Report")}</h1>
  <div class="meta">Status: ${escapeHtml(report.status || "ready")}${goal?.goal_id ? ` · Goal: ${escapeHtml(goal.title || goal.goal_id)}` : ""}</div>
  <p>${escapeHtml(report.summary || "")}</p>
  ${sectionHtml}
  ${caveatHtml}
  <footer>Generated from public-safe report fields only.</footer>
</body>
</html>`;
}

const FRIENDLY_ERROR_MESSAGES = {
  worker_unavailable: "Secure worker에 연결할 수 없습니다. Worker 실행 상태와 PC1의 worker URL/token 설정을 확인하세요.",
  worker_unauthorized: "Secure worker token이 맞지 않습니다. PI_AGENT_WORKER_TOKEN을 새 값으로 맞춘 뒤 Web UI를 다시 시작하세요.",
  client_not_allowed: "Worker allowlist가 현재 PC1 주소를 허용하지 않습니다. PI_ALLOWED_CLIENTS를 확인하세요.",
  approval_required: "먼저 Approval Queue에서 제안된 step을 승인해야 합니다.",
  proposal_hash_mismatch: "승인하려는 proposal hash가 현재 proposal과 다릅니다. 최신 proposal을 다시 확인하세요.",
  proposal_already_consumed: "이미 실행된 proposal입니다. 다음 step을 새로 제안받으세요.",
  llm_unavailable: "Secure worker의 local llama.cpp가 아직 준비되지 않았습니다. Worker에서 llama.cpp health를 확인하세요.",
  waiting_for_llm: "Secure worker의 local llama.cpp 준비를 기다리고 있습니다. 준비 후 같은 approved step을 재시도하세요.",
  analysis_scope_mismatch: "현재 data preflight scope와 다른 analysis_scope가 들어왔습니다. 최신 public card 기준으로 새 proposal을 만드세요.",
  worker_url_insecure_http: "non-loopback HTTP worker URL은 기본 차단됩니다. SSH tunnel/HTTPS를 쓰거나 검토 후 명시적으로 allow-insecure-http를 켜세요.",
  worker_url_not_allowed: "worker URL 정책을 통과하지 못했습니다. SSH tunnel loopback 또는 HTTPS/TLS private endpoint를 사용하세요.",
  data_preflight_required: "LLM/experiment step 전에 data preflight public card가 먼저 필요합니다.",
  data_preflight_review_required: "Data preflight가 review 필요 상태입니다. 공개 caveat를 확인하고 Acknowledge Review를 누르세요.",
  report_evidence_not_ready: "Final report를 만들기 전에 모든 public evidence가 ok이거나 review 승인되어야 합니다.",
  no_public_cards: "아직 report에 넣을 public DataAnalysisCard가 없습니다. data-analysis step을 먼저 실행하세요.",
  public_payload_rejected: "Sentinel/public release validator가 공개 payload를 차단했습니다.",
  worker_step_blocked: "PC2 worker가 공개 안전성 또는 데이터 검증 문제로 step을 차단했습니다.",
  worker_step_failed: "PC2 worker step이 실패했습니다. PC2 private log를 확인한 뒤 goal을 resume하세요.",
  final_report_failed: "Final report 생성이 실패했습니다. public evidence 상태를 확인하세요.",
  worker_protocol_error: "PI role과 secure worker의 public contract가 맞지 않습니다. worker 버전과 command registry를 확인하세요.",
  goal_blocked: "Goal이 blocked 상태입니다. 원인을 확인한 뒤 Resume을 누르세요.",
  goal_completed: "이미 완료된 goal입니다. 새 session을 시작하세요.",
};

export function friendlyErrorMessage(codeOrMessage) {
  const clean = String(codeOrMessage || "").trim();
  if (!clean) return "";
  return FRIENDLY_ERROR_MESSAGES[clean] || clean;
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
      title: "Secure worker not configured",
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
