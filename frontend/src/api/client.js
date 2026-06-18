// Shared API client. Reads the backend base URL from localStorage if set,
// otherwise relies on the Vite /api proxy.

const STORAGE_KEY = "xnovel.apiBase";

export function getApiBase() {
  return (localStorage.getItem(STORAGE_KEY) || "").replace(/\/+$/, "");
}

export function setApiBase(value) {
  const trimmed = (value || "").trim().replace(/\/+$/, "");
  if (trimmed) localStorage.setItem(STORAGE_KEY, trimmed);
  else localStorage.removeItem(STORAGE_KEY);
  return trimmed;
}

export async function callApi(path, { method = "GET", body, headers } = {}) {
  const base = getApiBase();
  const url = `${base}/api${path}`;
  const started = performance.now();
  const fetchOptions = {
    method,
    headers: {
      Accept: "application/json",
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(headers || {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  };
  try {
    const res = await fetch(url, fetchOptions);
    const elapsed = Math.round(performance.now() - started);
    const text = await res.text();
    let json = null;
    try {
      json = text ? JSON.parse(text) : null;
    } catch {
      /* ignore parse error */
    }
    if (!res.ok) {
      const detail =
        (json && (json.detail || json.message)) ||
        text ||
        `HTTP ${res.status}`;
      throw new ApiError(detail, res.status, json);
    }
    return { ok: res.ok, status: res.status, elapsed, data: json, text };
  } catch (err) {
    if (err instanceof ApiError) throw err;
    const elapsed = Math.round(performance.now() - started);
    throw new ApiError(err?.message || String(err), 0, null, elapsed);
  }
}

export class ApiError extends Error {
  constructor(message, status = 0, data = null, elapsed = 0) {
    super(message);
    this.status = status;
    this.data = data;
    this.elapsed = elapsed;
  }
}

// ---------------------------------------------------------------------------
// Convenience wrappers for the model configuration endpoints
// ---------------------------------------------------------------------------
export const ProvidersApi = {
  list: (params = {}) => {
    const qs = new URLSearchParams();
    if (params.providerType) qs.set("provider_type", params.providerType);
    if (params.enabledOnly) qs.set("enabled_only", "true");
    const suffix = qs.toString() ? `?${qs}` : "";
    return callApi(`/providers${suffix}`).then((r) => r.data || []);
  },
  get: (id) => callApi(`/providers/${id}`).then((r) => r.data),
  create: (payload) =>
    callApi(`/providers`, { method: "POST", body: payload }).then((r) => r.data),
  update: (id, payload) =>
    callApi(`/providers/${id}`, { method: "PUT", body: payload }).then((r) => r.data),
  remove: (id) => callApi(`/providers/${id}`, { method: "DELETE" }),
  test: (id) =>
    callApi(`/providers/${id}/test`, { method: "POST" }).then((r) => r.data),
  testPayload: (payload) =>
    callApi(`/providers/test`, { method: "POST", body: payload }).then((r) => r.data),
};

export const ModelsApi = {
  list: (params = {}) => {
    const qs = new URLSearchParams();
    if (params.providerId) qs.set("provider_id", String(params.providerId));
    if (params.modelType) qs.set("model_type", params.modelType);
    if (params.enabledOnly) qs.set("enabled_only", "true");
    const suffix = qs.toString() ? `?${qs}` : "";
    return callApi(`/models${suffix}`).then((r) => r.data || []);
  },
  get: (id) => callApi(`/models/${id}`).then((r) => r.data),
  create: (payload) =>
    callApi(`/models`, { method: "POST", body: payload }).then((r) => r.data),
  update: (id, payload) =>
    callApi(`/models/${id}`, { method: "PUT", body: payload }).then((r) => r.data),
  remove: (id) => callApi(`/models/${id}`, { method: "DELETE" }),
  test: (id) =>
    callApi(`/models/${id}/test`, { method: "POST" }).then((r) => r.data),
};