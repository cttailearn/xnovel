<template>
  <div class="health">
    <div class="card">
      <header class="card__head">
        <div>
          <h2>健康接口 <code>/health</code></h2>
          <p class="muted">后端服务进程的实时状态。</p>
        </div>
        <span class="status-pill" :data-state="health.badge.state">
          {{ health.badge.label }}
        </span>
      </header>
      <dl class="kv">
        <dt>状态</dt><dd>{{ health.fields.status || "—" }}</dd>
        <dt>服务</dt><dd>{{ health.fields.service || "—" }}</dd>
        <dt>端口</dt><dd>{{ health.fields.port || "—" }}</dd>
        <dt>时间</dt><dd>{{ health.fields.time || "—" }}</dd>
      </dl>
      <details class="raw-wrap">
        <summary>原始响应</summary>
        <pre class="raw">{{ health.raw }}</pre>
      </details>
    </div>

    <div class="card">
      <header class="card__head">
        <div>
          <h2>数据库检测 <code>/db-check</code></h2>
          <p class="muted">SQLite 连接 + 表结构快照。</p>
        </div>
        <span class="status-pill" :data-state="db.badge.state">
          {{ db.badge.label }}
        </span>
      </header>
      <dl class="kv">
        <dt>状态</dt><dd>{{ db.fields.status || "—" }}</dd>
        <dt>数据库</dt><dd>{{ db.fields.path || "—" }}</dd>
        <dt>表</dt><dd>{{ db.fields.tables || "—" }}</dd>
        <dt>最近检测</dt><dd>{{ db.fields.time || "—" }}</dd>
      </dl>
      <div v-if="db.tables.length" class="tables">
        <h3>表清单</h3>
        <ul>
          <li v-for="t in db.tables" :key="t">
            <span class="dot"></span>
            <span>{{ t }}</span>
          </li>
        </ul>
      </div>
      <details class="raw-wrap">
        <summary>原始响应</summary>
        <pre class="raw">{{ db.raw }}</pre>
      </details>
    </div>

    <div class="card">
      <header class="card__head">
        <div>
          <h2>操作</h2>
          <p class="muted">刷新后端健康状态、查看 OpenAPI 文档。</p>
        </div>
      </header>
      <div class="form-row--inline">
        <button class="btn btn--primary btn--sm" :disabled="running" @click="runChecks">
          {{ running ? "检测中…" : "↻ 重新检测" }}
        </button>
        <a class="btn btn--ghost btn--sm" href="/docs" target="_blank">打开 API 文档</a>
        <a class="btn btn--ghost btn--sm" href="/openapi.json" target="_blank">查看 OpenAPI Schema</a>
      </div>
    </div>

    <div class="toast-stack">
      <transition-group name="toast">
        <div
          v-for="t in toasts"
          :key="t.id"
          class="toast"
          :data-kind="t.kind"
          @click="dismissToast(t.id)"
        >
          <strong>{{ t.kind === "error" ? "失败" : "提示" }}</strong>
          <span>{{ t.message }}</span>
        </div>
      </transition-group>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import { callApi } from "../api/client.js";

function fmt(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  return String(value);
}

function emptyState() {
  return {
    badge: { state: "off", label: "未检测" },
    fields: {},
    raw: "尚未请求",
    tables: [],
  };
}

const health = reactive(emptyState());
const db = reactive(emptyState());
const running = ref(false);
const toasts = ref([]);

function applyHealth(result) {
  if (result.ok && result.data?.status === "ok") {
    health.badge = { state: "ok", label: `正常 · ${result.elapsed} ms` };
    health.fields = {
      status: fmt(result.data.status),
      service: fmt(result.data.service),
      port: fmt(result.data.port),
      time: fmt(result.data.timestamp),
    };
    health.raw = JSON.stringify(result.data, null, 2);
  } else {
    health.badge = { state: "err", label: `失败 · HTTP ${result.status || "—"}` };
    health.fields = {};
    health.raw = result.data ? JSON.stringify(result.data, null, 2) : result.text || "请求失败";
  }
}

function applyDb(result) {
  const reachable = result.ok && result.data?.reachable === true;
  if (reachable) {
    db.badge = { state: "ok", label: `已连接 · ${result.elapsed} ms` };
    db.fields = {
      status: "已连接",
      path: fmt(result.data.database),
      tables: `${(result.data.tables || []).length} 张`,
      time: fmt(result.data.last_check),
    };
    db.tables = result.data.tables || [];
    db.raw = JSON.stringify(result.data, null, 2);
  } else {
    db.badge = { state: "err", label: `失败 · HTTP ${result.status || "—"}` };
    db.fields = {};
    db.tables = [];
    db.raw = result.data ? JSON.stringify(result.data, null, 2) : result.text || "请求失败";
  }
}

async function runChecks() {
  running.value = true;
  try {
    const [h, d] = await Promise.all([
      callApi("/health").catch((err) => ({
        ok: false, status: err.status, text: err.message, data: err.data, elapsed: err.elapsed,
      })),
      callApi("/db-check").catch((err) => ({
        ok: false, status: err.status, text: err.message, data: err.data, elapsed: err.elapsed,
      })),
    ]);
    applyHealth(h);
    applyDb(d);
    const ok = h.ok && d.ok && d.data?.reachable;
    pushToast(ok ? "info" : "error", ok ? "健康检测通过" : "检测失败，详见卡片");
  } finally {
    running.value = false;
  }
}

function pushToast(kind, message) {
  const id = Date.now() + Math.random();
  toasts.value.push({ id, kind, message });
  setTimeout(() => dismissToast(id), 3000);
}
function dismissToast(id) {
  toasts.value = toasts.value.filter((t) => t.id !== id);
}

defineExpose({ runChecks });
onMounted(runChecks);
</script>

<style scoped>
.health {
  display: grid;
  gap: 14px;
}
.card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.card__head h2 {
  margin: 0;
  font-size: 14.5px;
  font-weight: 600;
  color: var(--text);
}
.card__head h2 code {
  font-size: 11.5px;
  background: var(--bg-soft);
  color: var(--muted);
  padding: 1px 6px;
  border-radius: 4px;
  margin-left: 6px;
}
.card__head p {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--muted);
}
.card__head .status-pill { font-size: 11px; }

.kv {
  display: grid;
  grid-template-columns: 96px 1fr;
  row-gap: 6px;
  column-gap: 14px;
  font-size: 13px;
  margin: 0 0 10px;
  padding: 0;
}
.kv dt { color: var(--muted); }
.kv dd { margin: 0; word-break: break-all; color: var(--text); }

.tables {
  margin: 0 0 10px;
}
.tables h3 {
  margin: 0 0 6px;
  font-size: 11.5px;
  text-transform: uppercase;
  letter-spacing: 0.5px;
  color: var(--muted);
  font-weight: 500;
}
.tables ul {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 4px 12px;
}
.tables li {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--text);
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 4px 8px;
}
.tables .dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--accent);
  display: inline-block;
}

.raw-wrap {
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg-soft);
  padding: 0;
  overflow: hidden;
}
.raw-wrap summary {
  list-style: none;
  cursor: pointer;
  padding: 6px 12px;
  font-size: 12px;
  color: var(--muted);
  border-bottom: 1px solid transparent;
}
.raw-wrap[open] summary { border-bottom-color: var(--border); }
.raw-wrap summary::-webkit-details-marker { display: none; }
.raw-wrap summary::before {
  content: "▸ ";
  color: var(--muted-2);
  display: inline-block;
  margin-right: 4px;
  transition: transform 0.15s;
}
.raw-wrap[open] summary::before { transform: rotate(90deg); }
.raw {
  margin: 0;
  padding: 12px 14px;
  font-family: "JetBrains Mono", ui-monospace, monospace;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--muted);
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 240px;
  overflow: auto;
}

.form-row--inline {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.toast-stack {
  position: fixed;
  top: 56px;
  right: 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  z-index: 200;
  pointer-events: none;
}
.toast {
  pointer-events: auto;
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 12.5px;
  box-shadow: var(--shadow);
  cursor: pointer;
}
.toast[data-kind="error"] { border-color: rgba(244, 63, 94, 0.4); color: var(--err); }
.toast strong { display: block; font-size: 11px; }
.toast-enter-active, .toast-leave-active { transition: opacity 0.2s, transform 0.2s; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateY(-6px); }
</style>
