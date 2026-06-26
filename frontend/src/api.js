const TOKEN_KEY = "pi_agent_web_token";

export function getStoredToken() {
  return window.sessionStorage.getItem(TOKEN_KEY) || "";
}

export function setStoredToken(token) {
  const clean = String(token || "").trim();
  if (!clean) {
    window.sessionStorage.removeItem(TOKEN_KEY);
    return;
  }
  window.sessionStorage.setItem(TOKEN_KEY, clean);
}

function authHeaders(token) {
  const clean = String(token || "").trim();
  return clean ? { Authorization: `Bearer ${clean}` } : {};
}

export async function requestJson(path, { method = "GET", token = "", body = null } = {}) {
  const response = await fetch(path, {
    method,
    headers: {
      Accept: "application/json",
      ...(body ? { "Content-Type": "application/json" } : {}),
      ...authHeaders(token),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(payload.error || `request_failed:${response.status}`);
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  return payload;
}

export const api = {
  health: (token) => requestJson("/api/health", { token }),
  checkWorker: (token) => requestJson("/api/worker/check", { token }),
  frontendContract: (token) => requestJson("/api/frontend-contract", { token }),
  listGoals: (token, limit = 10) => requestJson(`/api/goals?limit=${limit}`, { token }),
  createGoal: (token, body) => requestJson("/api/goals", { method: "POST", token, body }),
  readEvents: (token, goalId, cursor) => requestJson(`/api/goals/${goalId}/events?cursor=${cursor}`, { token }),
  proposeStep: (token, goalId, body) =>
    requestJson(`/api/goals/${goalId}/messages`, { method: "POST", token, body }),
  approveProposal: (token, goalId, body) =>
    requestJson(`/api/goals/${goalId}/approve-proposal`, { method: "POST", token, body }),
  runApprovedStep: (token, goalId, body) =>
    requestJson(`/api/goals/${goalId}/run-approved-step`, { method: "POST", token, body }),
  acknowledgeDataReview: (token, goalId, body) =>
    requestJson(`/api/goals/${goalId}/acknowledge-data-review`, { method: "POST", token, body }),
  finalizeReport: (token, goalId, body) =>
    requestJson(`/api/goals/${goalId}/finalize-report`, { method: "POST", token, body }),
  resumeGoal: (token, goalId, body) => requestJson(`/api/goals/${goalId}/resume`, { method: "POST", token, body }),
};
