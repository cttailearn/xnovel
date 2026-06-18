<template>
  <section class="grid">
    <article class="card status-card">
      <header>
        <h2>健康接口 <code>/health</code></h2>
        <span class="badge" :data-state="health.badge.state">{{ health.badge.label }}</span>
      </header>
      <dl class="kv">
        <dt>状态</dt><dd>{{ health.fields.status || "—" }}</dd>
        <dt>服务</dt><dd>{{ health.fields.service || "—" }}</dd>
        <dt>端口</dt><dd>{{ health.fields.port || "—" }}</dd>
        <dt>时间</dt><dd>{{ health.fields.time || "—" }}</dd>
      </dl>
      <pre class="raw">{{ health.raw }}</pre>
    </article>

    <article class="card status-card">
      <header>
        <h2>数据库检测 <code>/db-check</code></h2>
        <span class="badge" :data-state="db.badge.state">{{ db.badge.label }}</span>
      </header>
      <dl class="kv">
        <dt>状态</dt><dd>{{ db.fields.status || "—" }}</dd>
        <dt>数据库</dt><dd>{{ db.fields.path || "—" }}</dd>
        <dt>表</dt><dd>{{ db.fields.tables || "—" }}</dd>
        <dt>最近检测</dt><dd>{{ db.fields.time || "—" }}</dd>
      </dl>
      <pre class="raw">{{ db.raw }}</pre>
    </article>
  </section>
</template>

<script setup>
import { reactive, onMounted } from "vue";
import { callApi } from "../api/client.js";

function fmt(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  return String(value);
}

function emptyState() {
  return {
    badge: { state: "idle", label: "未检测" },
    fields: {},
    raw: "尚未请求",
  };
}

const health = reactive(emptyState());
const db = reactive(emptyState());

function applyHealth(result) {
  if (result.ok && result.data && result.data.status === "ok") {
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
    health.raw = result.data
      ? JSON.stringify(result.data, null, 2)
      : result.text || "请求失败";
  }
}

function applyDb(result) {
  const reachable = result.ok && result.data && result.data.reachable === true;
  if (reachable) {
    db.badge = { state: "ok", label: `已连接 · ${result.elapsed} ms` };
    db.fields = {
      status: "已连接",
      path: fmt(result.data.database),
      tables: fmt(result.data.tables),
      time: fmt(result.data.last_check),
    };
    db.raw = JSON.stringify(result.data, null, 2);
  } else {
    db.badge = { state: "err", label: `失败 · HTTP ${result.status || "—"}` };
    db.fields = {};
    db.raw = result.data
      ? JSON.stringify(result.data, null, 2)
      : result.text || "请求失败";
  }
}

async function runChecks() {
  const [h, d] = await Promise.all([
    callApi("/health").catch((err) => ({
      ok: false,
      status: err.status,
      text: err.message,
      data: err.data,
      elapsed: err.elapsed,
    })),
    callApi("/db-check").catch((err) => ({
      ok: false,
      status: err.status,
      text: err.message,
      data: err.data,
      elapsed: err.elapsed,
    })),
  ]);
  applyHealth(h);
  applyDb(d);
}

defineExpose({ runChecks });
onMounted(runChecks);
</script>