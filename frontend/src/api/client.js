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
// Unified model configuration endpoints. Each model owns its own connection
// settings (base_url, api_key, provider_type, extra_headers, ...), so there
// is no separate ProvidersApi anymore.
// ---------------------------------------------------------------------------
function buildModelListQuery(params = {}) {
  const qs = new URLSearchParams();
  if (params.providerType) qs.set("provider_type", params.providerType);
  if (params.modelType) qs.set("model_type", params.modelType);
  if (params.enabledOnly) qs.set("enabled_only", "true");
  const suffix = qs.toString() ? `?${qs}` : "";
  return suffix;
}

export const ModelsApi = {
  /**
   * List models. Returns a dictionary keyed by model_id (string), e.g.
   *   { "1": { id: 1, name: "...", ... }, "2": { ... } }
   * Pass { asArray: true } to receive a plain array instead.
   */
  list: (params = {}) =>
    callApi(`/models${buildModelListQuery(params)}`).then((r) => {
      const data = r.data || {};
      if (params.asArray) {
        return Object.values(data);
      }
      return data;
    }),

  get: (id) => callApi(`/models/${id}`).then((r) => r.data),

  create: (payload) =>
    callApi(`/models`, { method: "POST", body: payload }).then((r) => r.data),

  update: (id, payload) =>
    callApi(`/models/${id}`, { method: "PUT", body: payload }).then(
      (r) => r.data,
    ),

  remove: (id) => callApi(`/models/${id}`, { method: "DELETE" }),

  /**
   * Test model connectivity.
   * Pass either `{ model_id }` to re-test a saved model or a full config payload
   * (matching ModelConfigCreate) to probe a candidate without saving.
   */
  test: (payload) =>
    callApi(`/models/test`, { method: "POST", body: payload }).then(
      (r) => r.data,
    ),
};

// ---------------------------------------------------------------------------
// 小说模块（Novels）—— 提取模块要选择源小说
// ---------------------------------------------------------------------------
export const NovelsApi = {
  list: (q) => {
    const qs = q ? `?q=${encodeURIComponent(q)}` : "";
    return callApi(`/novels${qs}`).then((r) => r.data || []);
  },
  get: (id) => callApi(`/novels/${id}`).then((r) => r.data),
  chapters: (id) => callApi(`/novels/${id}/chapters`).then((r) => r.data || []),
};

// ---------------------------------------------------------------------------
// 提取模块（Extraction）：小说 → MD 素材库
// ---------------------------------------------------------------------------
export const ExtractionApi = {
  listJobs: (params = {}) => {
    const qs = new URLSearchParams();
    if (params.novelId) qs.set("novel_id", params.novelId);
    if (params.limit) qs.set("limit", params.limit);
    const suffix = qs.toString() ? `?${qs}` : "";
    return callApi(`/extraction/jobs${suffix}`).then((r) => r.data || []);
  },
  getJob: (id) => callApi(`/extraction/jobs/${id}`).then((r) => r.data),
  createJob: (payload) =>
    callApi(`/extraction/jobs`, { method: "POST", body: payload }).then(
      (r) => r.data,
    ),
  cancelJob: (id) =>
    callApi(`/extraction/jobs/${id}/cancel`, { method: "POST" }).then(
      (r) => r.data,
    ),
  rerunJob: (id) =>
    callApi(`/extraction/jobs/${id}/run`, { method: "POST" }).then(
      (r) => r.data,
    ),
  deleteJob: (id) => callApi(`/extraction/jobs/${id}`, { method: "DELETE" }),

  listMaterials: ({ novelId, jobId } = {}) => {
    const qs = new URLSearchParams();
    qs.set("novel_id", novelId);
    if (jobId) qs.set("job_id", jobId);
    return callApi(`/extraction/materials?${qs}`).then((r) => r.data || []);
  },
  readMaterial: ({ novelId, relPath, jobId }) => {
    const qs = new URLSearchParams();
    qs.set("novel_id", novelId);
    qs.set("rel_path", relPath);
    if (jobId) qs.set("job_id", jobId);
    return callApi(`/extraction/materials/content?${qs}`).then((r) => r.data);
  },
  updateMaterial: ({ novelId, relPath, content, jobId }) => {
    const qs = new URLSearchParams();
    qs.set("novel_id", novelId);
    qs.set("rel_path", relPath);
    if (jobId) qs.set("job_id", jobId);
    return callApi(`/extraction/materials/content?${qs}`, {
      method: "PUT",
      body: { content },
    }).then((r) => r.data);
  },
};

// ---------------------------------------------------------------------------
// 使用模块（Skills）：素材库 → 创作输出
// ---------------------------------------------------------------------------
export const SkillsApi = {
  list: () => callApi(`/skills`).then((r) => r.data || []),
  get: (id) => callApi(`/skills/${id}`).then((r) => r.data),
  run: (payload) =>
    callApi(`/skills/run`, { method: "POST", body: payload }).then(
      (r) => r.data,
    ),
  schedule: (payload) =>
    callApi(`/skills/schedule`, { method: "POST", body: payload }).then(
      (r) => r.data,
    ),
  listRuns: (params = {}) => {
    const qs = new URLSearchParams();
    if (params.skillId) qs.set("skill_id", params.skillId);
    if (params.limit) qs.set("limit", params.limit);
    const suffix = qs.toString() ? `?${qs}` : "";
    return callApi(`/skills/runs${suffix}`).then((r) => r.data || []);
  },
  getRun: (id) => callApi(`/skills/runs/${id}`).then((r) => r.data),
};