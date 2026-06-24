<template>
  <div class="extraction">
    <div class="card">
      <header class="card__head">
        <div>
          <h2>提取模块 · ETL 流水线</h2>
          <p class="muted">将长篇小说按章节/分块抽取为结构化 MD 素材库（ETL 流程）。</p>
        </div>
      </header>

      <div class="form-row form-row--3">
        <label>
          <span>源小说 *</span>
          <select v-model="form.novelId" :disabled="creating">
            <option :value="null" disabled>请选择</option>
            <option v-for="n in novels" :key="n.id" :value="n.id">
              {{ n.title }}（{{ n.chapter_count }} 章 / {{ formatChars(n.total_chars) }}）
            </option>
          </select>
        </label>
        <label>
          <span>任务名（可选）</span>
          <input v-model="form.jobName" maxlength="128" placeholder="例如：第一卷-提取" />
        </label>
        <label>
          <span>LLM（留空走默认）</span>
          <select v-model="form.modelId">
            <option :value="null">默认</option>
            <option v-for="m in llmModels" :key="m.id" :value="m.id">
              {{ m.name }}
            </option>
          </select>
        </label>
      </div>

      <div class="form-row form-row--3">
        <label>
          <span>分块字符数</span>
          <input type="number" v-model.number="form.chunkChars" min="2000" max="200000" />
        </label>
        <label>
          <span>重叠字符数</span>
          <input type="number" v-model.number="form.overlapChars" min="0" max="5000" />
        </label>
        <label>
          <span>最多块数（0=不限制）</span>
          <input type="number" v-model.number="form.maxBlocks" min="0" max="200" />
        </label>
      </div>

      <div class="form-row--inline">
        <button class="btn btn--primary btn--sm" :disabled="!form.novelId || creating" @click="createJob">
          {{ creating ? "创建中…" : "✦ 开始提取" }}
        </button>
        <span class="muted" style="font-size: 12px;">
          建议：先确保「模型配置」Tab 中有可用的 LLM。
        </span>
      </div>
    </div>

    <div class="card">
      <header class="card__head">
        <div>
          <h2>任务列表</h2>
          <p class="muted">{{ jobs.length }} 个任务 · {{ activeCount }} 个进行中</p>
        </div>
        <div class="card__actions">
          <button class="btn btn--ghost btn--sm" :disabled="loading" @click="refreshJobs">
            {{ loading ? "加载中…" : "↻ 刷新" }}
          </button>
        </div>
      </header>

      <div v-if="jobs.length === 0" class="empty"><p>还没有任何提取任务。</p></div>
      <ul v-else class="job-list">
        <li
          v-for="job in jobs"
          :key="job.id"
          class="job"
          :class="['job--' + job.status, { 'job--selected': selectedJobId === job.id }]"
          @click="selectJob(job)"
        >
          <div class="job__head">
            <div class="job__title">
              <strong>#{{ job.id }} {{ job.job_name || '未命名' }}</strong>
              <span class="status-pill" :data-state="statusKind(job.status)">
                {{ statusLabel(job.status) }}
              </span>
            </div>
            <span class="muted job__progress">{{ Math.round((job.progress || 0) * 100) }}%</span>
          </div>
          <div class="job__bar">
            <div class="job__bar-fill" :style="{ width: Math.round((job.progress || 0) * 100) + '%' }"></div>
          </div>
          <div class="job__meta muted">
            <span><span class="meta-key">小说</span> #{{ job.novel_id }}</span>
            <span><span class="meta-key">块</span> {{ job.done_blocks }} / {{ job.total_blocks || '?' }}</span>
            <span><span class="meta-key">阶段</span> {{ job.stage_label || '—' }}</span>
          </div>
          <div v-if="job.error_message" class="job__error">
            ⚠ {{ job.error_message }}
          </div>
          <div class="job__actions" @click.stop>
            <button class="btn btn--ghost btn--xs" :disabled="!canCancel(job)" @click="cancelJob(job)">取消</button>
            <button class="btn btn--ghost btn--xs" @click="rerunJob(job)">重跑</button>
            <button class="btn btn--danger btn--xs" :disabled="isRunning(job)" @click="deleteJob(job)">删除</button>
            <button
              v-if="job.status === 'done'"
              class="btn btn--primary btn--xs"
              @click="$emit('open-library', { novelId: job.novel_id, jobId: job.id })"
            >打开素材库 →</button>
          </div>
        </li>
      </ul>
    </div>

    <div v-if="selectedJob && selectedJob.status === 'done'" class="card card--highlight">
      <header class="card__head">
        <div>
          <h2>素材库</h2>
          <p class="muted">
            任务 #{{ selectedJob.id }} 已生成 {{ materials.length }} 份 MD 文件（覆盖 11 个固定类别），
            点击下方按钮在「素材库」Tab 中浏览与编辑。
          </p>
        </div>
        <button
          class="btn btn--primary btn--sm"
          @click="$emit('open-library', { novelId: selectedJob.novel_id, jobId: selectedJob.id })"
        >
          📚 打开素材库 →
        </button>
      </header>
      <ul class="mat-cats">
        <li v-for="c in matCategories" :key="c.name">
          <span class="dot"></span>
          <span class="cat-name">{{ c.name }}</span>
          <span class="muted">{{ c.count }} 个</span>
        </li>
      </ul>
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
          <strong>{{ toastTitle(t) }}</strong>
          <span>{{ t.message }}</span>
        </div>
      </transition-group>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { ExtractionApi, ModelsApi, NovelsApi } from "../api/client.js";

const STATUS_LABEL = {
  pending: "排队中",
  chunking: "切分中",
  extracting: "抽取中",
  aggregating: "聚合中",
  writing: "渲染中",
  done: "完成",
  failed: "失败",
  cancelled: "已取消",
};
const STATUS_KIND = {
  pending: "pending", chunking: "pending", extracting: "pending",
  aggregating: "pending", writing: "pending",
  done: "on", failed: "off", cancelled: "off",
};

const MAT_LAYOUT = [
  "0_全局概览", "1_角色", "2_世界观", "3_情节库",
  "4_技法库", "5_分卷内容",
];

const novels = ref([]);
const llmModels = ref([]);
const jobs = ref([]);
const selectedJobId = ref(null);
const selectedJob = ref(null);
const materials = ref([]);
const loading = ref(false);
const creating = ref(false);
const toasts = ref([]);

const form = reactive({
  novelId: null,
  jobName: "",
  modelId: null,
  chunkChars: 50000,
  overlapChars: 800,
  maxBlocks: 0,
});

let pollTimer = null;

const activeCount = computed(() =>
  jobs.value.filter((j) => ["pending", "chunking", "extracting", "aggregating", "writing"].includes(j.status)).length
);

const matCategories = computed(() => {
  const map = new Map(MAT_LAYOUT.map((c) => [c, 0]));
  for (const m of materials.value) {
    if (map.has(m.category)) map.set(m.category, map.get(m.category) + 1);
  }
  return Array.from(map.entries()).map(([name, count]) => ({ name, count }));
});

// ---------------------------------------------------------------------------
async function loadNovels() {
  try {
    novels.value = await NovelsApi.list();
  } catch (err) {
    pushToast("error", "加载小说失败：" + err.message);
  }
}
async function loadModels() {
  try {
    const data = await ModelsApi.list({ modelType: "llm", enabledOnly: true, asArray: true });
    llmModels.value = data || [];
  } catch (err) {
    pushToast("error", "加载模型失败：" + err.message);
  }
}
async function refreshJobs() {
  loading.value = true;
  try {
    jobs.value = await ExtractionApi.listJobs({ limit: 50 });
  } catch (err) {
    pushToast("error", "加载任务失败：" + err.message);
  } finally {
    loading.value = false;
  }
  schedulePolling();
}
function schedulePolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
  if (jobs.value.some((j) => ["pending", "chunking", "extracting", "aggregating", "writing"].includes(j.status))) {
    pollTimer = setInterval(refreshJobs, 2000);
  }
}
async function selectJob(job) {
  selectedJobId.value = job.id;
  try {
    const detail = await ExtractionApi.getJob(job.id);
    selectedJob.value = detail;
  } catch (err) {
    pushToast("error", "加载任务详情失败：" + err.message);
    return;
  }
  if (job.status === "done") {
    try {
      materials.value = await ExtractionApi.listMaterials({ novelId: job.novel_id, jobId: job.id });
    } catch (err) {
      pushToast("error", "加载素材库失败：" + err.message);
    }
  } else {
    materials.value = [];
  }
}

// ---------------------------------------------------------------------------
async function createJob() {
  if (!form.novelId) return;
  creating.value = true;
  try {
    const job = await ExtractionApi.createJob({
      novel_id: form.novelId,
      job_name: form.jobName,
      model_id: form.modelId,
      chunk_chars: form.chunkChars,
      overlap_chars: form.overlapChars,
      max_blocks: form.maxBlocks,
    });
    pushToast("success", `任务 #${job.id} 已创建，正在执行…`);
    await refreshJobs();
    selectJob(job);
  } catch (err) {
    pushToast("error", "创建任务失败：" + err.message);
  } finally {
    creating.value = false;
  }
}
async function cancelJob(job) {
  if (!confirm(`确认取消任务 #${job.id}？`)) return;
  try {
    await ExtractionApi.cancelJob(job.id);
    pushToast("success", "已取消");
    await refreshJobs();
  } catch (err) {
    pushToast("error", err.message);
  }
}
async function rerunJob(job) {
  try {
    const newJob = await ExtractionApi.rerunJob(job.id);
    pushToast("success", `新任务 #${newJob.id} 已创建`);
    await refreshJobs();
    selectJob(newJob);
  } catch (err) {
    pushToast("error", err.message);
  }
}
async function deleteJob(job) {
  if (!confirm(`确认删除任务 #${job.id}？素材目录也会被清理。`)) return;
  try {
    await ExtractionApi.deleteJob(job.id);
    pushToast("success", "已删除");
    if (selectedJobId.value === job.id) {
      selectedJobId.value = null;
      selectedJob.value = null;
      materials.value = [];
    }
    await refreshJobs();
  } catch (err) {
    pushToast("error", err.message);
  }
}

// ---------------------------------------------------------------------------
function canCancel(job) {
  return ["pending", "chunking", "extracting", "aggregating", "writing"].includes(job.status);
}
function isRunning(job) {
  return ["extracting", "aggregating", "writing"].includes(job.status);
}
function statusLabel(s) { return STATUS_LABEL[s] || s; }
function statusKind(s) { return STATUS_KIND[s] || "pending"; }
function formatChars(n) {
  if (!n) return "0 字";
  if (n >= 10000) return `${(n / 10000).toFixed(1)} 万字`;
  return `${n} 字`;
}
function pushToast(kind, message) {
  const id = Date.now() + Math.random();
  toasts.value.push({ id, kind, message });
  setTimeout(() => dismissToast(id), 3500);
}
function dismissToast(id) {
  toasts.value = toasts.value.filter((t) => t.id !== id);
}
function toastTitle(t) {
  return { success: "成功", error: "失败", info: "提示" }[t.kind] || "提示";
}

onMounted(async () => {
  await loadNovels();
  await loadModels();
  await refreshJobs();
  // 自动选中第一个已完成的任务
  const firstDone = jobs.value.find((j) => j.status === "done");
  if (firstDone) selectJob(firstDone);
});

onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer);
});

defineExpose({ refreshJobs });
</script>

<style scoped>
.extraction { display: grid; gap: 14px; }

.card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.card__head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}
.card__head p {
  margin: 2px 0 0;
  font-size: 12.5px;
  color: var(--muted);
}
.card__actions { display: flex; gap: 6px; flex-shrink: 0; }
.card--highlight {
  border-color: var(--accent-soft-2);
  background: linear-gradient(180deg, var(--bg-elev) 0%, rgba(99,102,241,0.06) 100%);
}

.form-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 10px;
  margin-bottom: 10px;
}
.form-row--3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.form-row label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.form-row input,
.form-row select {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
  outline: none;
  font-family: inherit;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.form-row input:focus, .form-row select:focus { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }

.form-row--inline {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.empty {
  padding: 32px 16px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}

.job-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}
.job {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  cursor: pointer;
  background: var(--bg-soft);
  transition: border-color 0.15s, background 0.15s;
}
.job:hover { border-color: var(--border-strong); }
.job--selected { border-color: var(--accent); background: var(--accent-soft); }
.job__head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.job__title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  font-size: 13px;
  color: var(--text);
}
.job__progress {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--muted);
}
.job__bar {
  height: 5px;
  background: var(--border);
  border-radius: 4px;
  margin: 8px 0 6px;
  overflow: hidden;
}
.job__bar-fill {
  height: 100%;
  background: linear-gradient(90deg, var(--accent), var(--cyan));
  transition: width 0.3s ease;
}
.job__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 11.5px;
}
.meta-key { color: var(--muted-2); margin-right: 4px; }
.job__error {
  margin-top: 6px;
  font-size: 11.5px;
  color: var(--err);
  background: var(--err-soft);
  border: 1px solid rgba(244, 63, 94, 0.3);
  border-radius: 6px;
  padding: 4px 8px;
}
.job__actions {
  display: flex;
  gap: 4px;
  margin-top: 8px;
  flex-wrap: wrap;
}

.status-pill {
  display: inline-block;
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--bg-elev);
  color: var(--muted);
  border: 1px solid var(--border);
}
.status-pill[data-state="pending"] { background: var(--pending-soft); color: var(--pending); border-color: rgba(251, 191, 36, 0.4); }
.status-pill[data-state="on"] { background: var(--ok-soft); color: var(--ok); border-color: rgba(16, 185, 129, 0.4); }
.status-pill[data-state="off"] { background: var(--err-soft); color: var(--err); border-color: rgba(244, 63, 94, 0.4); }

.mat-cats {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 6px;
}
.mat-cats li {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 12.5px;
  color: var(--text);
}
.mat-cats .dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--accent);
}
.mat-cats .cat-name { flex: 1; }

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
  min-width: 220px;
}
.toast[data-kind="success"] { border-color: rgba(16, 185, 129, 0.4); }
.toast[data-kind="error"] { border-color: rgba(244, 63, 94, 0.4); color: var(--err); }
.toast strong { display: block; font-size: 11px; margin-bottom: 2px; }
.toast-enter-active, .toast-leave-active { transition: opacity 0.2s, transform 0.2s; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateY(-6px); }
</style>
