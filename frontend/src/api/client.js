// xnovel API client —— 浏览器 ESM 模块，集中管理后端调用
//
// 设计：
// - 默认走 ``/api``，由 Vite dev proxy 转发到后端 ``http://localhost:8000``。
//   浏览器只请求当前 Vite 域名（如 127.0.0.1:5174），避免 CORS。
// - 兼容旧 localStorage：若残留 ``http://localhost:8000``，自动忽略并回到 ``/api``。
// - 也支持通过 localStorage 键 ``xnovel-api-base`` 指定其它绝对后端地址。
// - 抛出 ``ApiError`` 携带 status + body，便于上层做精细处理。
// - 兼容旧 ``window.xnovel_client`` 调用方式（作为兼容层挂在 window 上）。

const DEFAULT_BASE = "/api";
const STORAGE_KEY = "xnovel-api-base";
const LEGACY_LOCAL_BACKEND = /^https?:\/\/(?:localhost|127\.0\.0\.1):8000$/i;

function normalizeBase(v) {
  const s = (v || "").replace(/\/+$/, "");
  if (!s || LEGACY_LOCAL_BACKEND.test(s)) return DEFAULT_BASE;
  return s;
}

function currentBase() {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored && LEGACY_LOCAL_BACKEND.test(stored.replace(/\/+$/, ""))) {
    localStorage.removeItem(STORAGE_KEY);
    return DEFAULT_BASE;
  }
  return normalizeBase(stored);
}

export function getApiBase() {
  const stored = localStorage.getItem(STORAGE_KEY) || "";
  return LEGACY_LOCAL_BACKEND.test(stored.replace(/\/+$/, "")) ? "" : stored;
}

export function setApiBase(v) {
  if (!v || LEGACY_LOCAL_BACKEND.test(v.replace(/\/+$/, ""))) {
    localStorage.removeItem(STORAGE_KEY);
  } else {
    localStorage.setItem(STORAGE_KEY, v.replace(/\/+$/, ""));
  }
}

// 自定义错误：携带 status + 解析后的 body
export class ApiError extends Error {
  constructor(message, status, body) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

// 统一 fetch 封装。返回 ``null`` 表示 204/空响应。
export async function callApi(path, op = {}) {
  const base = currentBase();
  let url = base + path;
  if (op.q) {
    const qs =
      typeof op.q === "string"
        ? op.q.replace(/^\?/, "")
        : new URLSearchParams(op.q).toString();
    url += (url.includes("?") ? "&" : "?") + qs + "&_t=" + Date.now();
  }
  const headers = { Accept: "application/json", ...(op.headers || {}) };
  let body = op.body;
  if (body && typeof body !== "string" && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const resp = await fetch(url, {
    method: op.method || "GET",
    headers,
    body: body && body !== undefined ? body : undefined,
  });
  const text = await resp.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }
  if (!resp.ok) {
    throw new ApiError(
      "HTTP " + resp.status + " " + (text || ""),
      resp.status,
      payload,
    );
  }
  return payload;
}

// 兼容旧 ``fc`` 风格的轻量版（Promise 链式），保留给未迁移代码使用
function fc(path, op) {
  return callApi(path, op).catch((e) => {
    throw e; // 已经标准化为 ApiError
  });
}

// ---------------------------------------------------------------------------
// 各业务模块 API
// ---------------------------------------------------------------------------
export const ModelsApi = {
  list(a) {
    let q = "";
    if (a?.providerType) q += "&provider_type=" + encodeURIComponent(a.providerType);
    if (a?.modelType) q += "&model_type=" + encodeURIComponent(a.modelType);
    if (a?.enabledOnly) q += "&enabled_only=true";
    if (a?.asArray) q += "&as_array=true";
    return fc("/models" + (q ? "?" + q : ""));
  },
  create: (a) => fc("/models", { method: "POST", body: a }),
  _p: (a) => fc("/models", { method: "POST", body: a }),
  get: (id) => fc("/models/" + id),
  save: (id, a) => fc("/models/" + id, { method: "PUT", body: a }),
  update: (id, a) => fc("/models/" + id, { method: "PUT", body: a }),
  drop: (id) => fc("/models/" + id, { method: "DELETE" }),
  remove: (id) => fc("/models/" + id, { method: "DELETE" }),
  test: (p) => fc("/models/test", { method: "POST", body: p }),
  view: (p) => fc("/models/test_view", { method: "POST", body: p }),
};

export const NovelsApi = {
  list: (q) => fc("/novels" + (q ? "?q=" + encodeURIComponent(q) : "")),
  get: (id) => fc("/novels/" + id),
  save: (id, p) => fc("/novels/" + id, { method: "PUT", body: p }),
  delete: (id) => fc("/novels/" + id, { method: "DELETE" }),
  chapters: (id) => fc("/novels/" + id + "/chapters"),
  editChapter: (id, cid, c) =>
    fc("/novels/" + id + "/chapters/" + cid, {
      method: "PUT",
      body: { content: c },
    }),
  search: (id, q, l) =>
    fc(
      "/novels/" +
        id +
        "/search?q=" +
        encodeURIComponent(q) +
        "&limit=" +
        (l || 50),
    ),
  uploadFile: (f, t, a) =>
    fc("/novels/upload", {
      method: "POST",
      headers: { "Content-Type": "multipart/form-data" },
      body: { file: f, title: t, author: a },
    }),
};

export const ExtractionApi = {
  list: (n, l) =>
    fc("/extraction/jobs?novel_id=" + n + "&limit=" + (l || 50)),
  listJobs: ({ novelId, limit } = {}) =>
    fc("/extraction/jobs" + (novelId ? "?novel_id=" + novelId + "&limit=" + (limit || 50) : "?limit=" + (limit || 50))),
  get: (id) => fc("/extraction/jobs/" + id),
  getJob: (id) => fc("/extraction/jobs/" + id),
  post: (p) => fc("/extraction/jobs", { method: "POST", body: p }),
  createJob: (p) => fc("/extraction/jobs", { method: "POST", body: p }),
  rerun: (id) => fc("/extraction/jobs/" + id + "/rerun", { method: "POST" }),
  rerunJob: (id) => fc("/extraction/jobs/" + id + "/rerun", { method: "POST" }),
  cancel: (id) => fc("/extraction/jobs/" + id + "/cancel", { method: "DELETE" }),
  cancelJob: (id) => fc("/extraction/jobs/" + id + "/cancel", { method: "DELETE" }),
  run: (id) => fc("/extraction/jobs/" + id, { method: "POST" }),
  close: (id) => fc("/extraction/jobs/" + id, { method: "DELETE" }),
  deleteJob: (id) => fc("/extraction/jobs/" + id, { method: "DELETE" }),
  read: (id, rp) => fc("/extraction/materials/" + id + "/" + rp),
  readMaterial: ({ novelId, relPath, jobId }) =>
    fc("/extraction/materials/" + novelId + "/" + relPath + (jobId ? "?job_id=" + jobId : "")),
  save: (id, rp, c) =>
    fc("/extraction/materials/" + id + "/" + rp, {
      method: "PUT",
      body: { content: c },
    }),
  updateMaterial: ({ novelId, relPath, jobId, content }) =>
    fc("/extraction/materials/" + novelId + "/" + relPath + (jobId ? "?job_id=" + jobId : ""), {
      method: "PUT",
      body: { content },
    }),
  listMaterials: ({ novelId, jobId } = {}) =>
    fc("/extraction/materials?novel_id=" + novelId + (jobId ? "&job_id=" + jobId : "")),
};

export const SkillApi = {
  list: () => fc("/skills"),
  runs: (s, l) => fc("/skills/runs?skill_id=" + (s || "") + "&limit=" + (l || 50)),
  listRuns: ({ skillId, limit } = {}) => fc("/skills/runs?skill_id=" + (skillId || "") + "&limit=" + (limit || 50)),
  getRun: (id) => fc("/skills/runs/" + id),
  run: (payloadOrId, p) => {
    const payload = typeof payloadOrId === "string" ? { ...p, skill_id: payloadOrId } : payloadOrId;
    return fc("/skills/run", { method: "POST", body: payload });
  },
  schedule: (payloadOrId, p) => {
    const payload = typeof payloadOrId === "string" ? { ...p, skill_id: payloadOrId } : payloadOrId;
    return fc("/skills/schedule", { method: "POST", body: payload });
  },
  insert: (id, p) => fc("/skills/skills/" + id, { method: "POST", body: p }),
};

// 兼容旧 import 名称
export const SkillsApi = SkillApi;

export const ChatApi = {
  send: (p) => fc("/chat/completions", { method: "POST", body: p }),
  completions: (p) => fc("/chat/completions", { method: "POST", body: p }),
};

export const GenerationApi = {
  list: (novelId, limit) =>
    fc(
      "/generation/jobs" +
        (novelId
          ? "?novel_id=" + novelId + "&limit=" + (limit || 50)
          : "?limit=" + (limit || 50)),
    ),
  get: (id) => fc("/generation/jobs/" + id),
  close: (id) => fc("/generation/jobs/" + id, { method: "DELETE" }),
  cancel: (id) =>
    fc("/generation/jobs/" + id + "/cancel", { method: "POST" }),
  createNovel: (p) => fc("/generation/novels", { method: "POST", body: p }),
  startOnNovel: (nid, p) =>
    fc("/generation/novels/" + nid + "/start", {
      method: "POST",
      body: p,
    }),
  regenerate: (gid, idx, p) =>
    fc("/generation/jobs/" + gid + "/chapters/" + idx + "/regenerate", {
      method: "POST",
      body: p || {},
    }),
};

// Prompt Pack / Workflow Pack API：项目级 long-lived 文件
// 后端：/story/* （api/story.py + services/story_pack.py + services/story_artifacts.py）
export const StoryApi = {
  // Pack 元数据
  listPacks: () => fc("/story/packs"),
  getPack: (packId) => fc("/story/packs/" + packId),

  // Project artifacts：与具体 novel_id 绑定
  listArtifacts: (novelId, opts) => {
    const q = opts?.kind ? "?kind=" + encodeURIComponent(opts.kind) : "";
    return fc("/story/projects/" + novelId + "/artifacts" + q);
  },
  getArtifact: (novelId, relPath) =>
    fc("/story/projects/" + novelId + "/artifacts/" + relPath),
  upsertArtifact: (novelId, payload) =>
    fc("/story/projects/" + novelId + "/artifacts", {
      method: "POST",
      body: payload,
    }),
  updateArtifact: (novelId, relPath, payload) =>
    fc("/story/projects/" + novelId + "/artifacts/" + relPath, {
      method: "PUT",
      body: payload,
    }),
  deleteArtifact: (novelId, relPath) =>
    fc("/story/projects/" + novelId + "/artifacts/" + relPath, {
      method: "DELETE",
    }),

  // Workflow runner
  runWorkflow: (novelId, payload) =>
    fc("/story/projects/" + novelId + "/workflows/run", {
      method: "POST",
      body: payload,
    }),
};

// ---------------------------------------------------------------------------
// 兼容层：保留 ``window.xnovel_client`` 全局变量，方便旧脚本/调试使用
// ---------------------------------------------------------------------------
if (typeof window !== "undefined") {
  window.xnovel_client = {
    ModelsApi,
    NovelsApi,
    ExtractionApi,
    MaterialApi: {
      list: ExtractionApi.list,
      read: ExtractionApi.read,
      save: ExtractionApi.save,
    },
    SkillApi,
    SkillsApi,
    ChatApi,
    GenerationApi,
    StoryApi,
    getApiBase,
    setApiBase,
    callApi,
    ApiError,
  };
}
