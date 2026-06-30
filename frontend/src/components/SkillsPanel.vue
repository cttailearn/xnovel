<template>
  <div class="skills">
    <div class="card">
      <header class="card__head">
        <div>
          <h2>使用模块 · Skills 引擎</h2>
          <p class="muted">基于 MD 素材库的 6 种创作场景：续写 / 同人 / 融合 / 参考 / 加料 / 修改。</p>
        </div>
      </header>

      <div class="skill-grid">
        <button
          v-for="s in skills"
          :key="s.id"
          type="button"
          class="skill-card"
          :class="{ 'skill-card--active': selectedSkill?.id === s.id }"
          @click="selectSkill(s)"
        >
          <div class="skill-card__icon">{{ skillIcon(s.id) }}</div>
          <div class="skill-card__body">
            <strong>{{ s.name }}</strong>
            <p class="muted">{{ s.description }}</p>
            <div class="skill-card__triggers muted">
              触发：{{ s.triggers.join(" · ") }}
            </div>
          </div>
        </button>
      </div>
    </div>

    <div v-if="selectedSkill" class="card">
      <header class="card__head">
        <div>
          <h2>{{ selectedSkill.name }}</h2>
          <p class="muted">id: <code>{{ selectedSkill.id }}</code> · 必加载素材 {{ selectedSkill.required_files.length }} 个</p>
        </div>
        <div class="card__actions">
          <button class="btn btn--ghost btn--sm" :disabled="running || !canRun" @click="runSkill">
            {{ running ? "执行中…" : "▶ 运行" }}
          </button>
          <button class="btn btn--primary btn--sm" :disabled="running || !canSchedule" @click="scheduleSkill">
            ⏱ 异步执行
          </button>
        </div>
      </header>

      <p v-if="selectedSkill.notes" class="callout">
        {{ selectedSkill.notes }}
      </p>

      <div class="form-row form-row--2">
        <label>
          <span>素材库（novel_id，可多选）</span>
          <select v-model="form.novelIds" multiple size="5" :disabled="running">
            <option v-for="n in novels" :key="n.id" :value="n.id">
              #{{ n.id }} {{ n.title }}
            </option>
          </select>
          <small class="muted">多选时按 [A, B, C] 顺序对应融合场景的「结构/人物/世界」</small>
        </label>
        <label>
          <span>LLM（留空走默认）</span>
          <select v-model="form.modelId" :disabled="running">
            <option :value="null">默认</option>
            <option v-for="m in llmModels" :key="m.id" :value="m.id">
              {{ m.name }}
            </option>
          </select>
          <small class="muted" v-if="selectedSkill.required_files.length">
            默认会加载：{{ selectedSkill.required_files.slice(0, 3).join("、") }}
            <span v-if="selectedSkill.required_files.length > 3">等 {{ selectedSkill.required_files.length }} 个</span>
          </small>
        </label>
      </div>

      <div class="form-row form-row--2">
        <label
          v-for="i in selectedSkill.inputs"
          :key="i.key"
          :class="['form-input', `kind--${i.kind || 'text'}`]"
        >
          <span>
            {{ i.label }}
            <em v-if="i.required" class="required">*</em>
          </span>
          <textarea
            v-if="i.kind === 'textarea'"
            v-model="form.inputs[i.key]"
            :placeholder="i.default || ''"
            rows="3"
            :disabled="running"
          ></textarea>
          <input
            v-else
            :type="i.kind === 'number' ? 'number' : 'text'"
            v-model="form.inputs[i.key]"
            :placeholder="i.default || ''"
            :disabled="running"
          />
        </label>
      </div>

      <div v-if="!canRun" class="hint muted">
        <span>⚠</span>
        <span>请选择至少一个素材库并填写必填项（标 <em class="required">*</em>）。</span>
      </div>
    </div>

    <div class="card">
      <header class="card__head">
        <div>
          <h2>调用历史</h2>
          <p class="muted">最近 {{ runs.length }} 条记录</p>
        </div>
        <div class="card__actions">
          <button class="btn btn--ghost btn--sm" :disabled="loadingRuns" @click="refreshRuns">
            {{ loadingRuns ? "加载中…" : "↻ 刷新" }}
          </button>
        </div>
      </header>

      <div v-if="runs.length === 0" class="empty"><p>还没有 Skill 调用记录。</p></div>
      <ul v-else class="run-list">
        <li
          v-for="r in runs"
          :key="r.id"
          class="run"
          :class="['run--' + r.status, { 'run--selected': selectedRunId === r.id }]"
          @click="openRun(r)"
        >
          <div class="run__head">
            <span class="run__title">
              <span class="status-pill" :data-state="statusKind(r.status)">{{ statusLabel(r.status) }}</span>
              <strong>#{{ r.id }} {{ r.skill_name || r.skill_id }}</strong>
            </span>
            <span class="muted">{{ r.elapsed_ms }} ms · {{ formatTime(r.created_at) }}</span>
          </div>
        </li>
      </ul>
    </div>

    <div v-if="selectedRun" class="card">
      <header class="card__head">
        <div>
          <h2>运行详情 · #{{ selectedRun.id }}</h2>
          <p class="muted">
            {{ selectedRun.skill_name }}
            <span v-if="selectedRun.error_message" class="error"> · {{ selectedRun.error_message }}</span>
          </p>
        </div>
        <button class="btn btn--ghost btn--sm" @click="selectedRun = null">关闭</button>
      </header>
      <h3>加载的素材 ({{ parseLoadedFiles(selectedRun.loaded_files_json).length }} 个)</h3>
      <ul class="loaded-files">
        <li v-for="f in parseLoadedFiles(selectedRun.loaded_files_json)" :key="f">{{ f }}</li>
        <li v-if="!parseLoadedFiles(selectedRun.loaded_files_json).length" class="muted">（无）</li>
      </ul>
      <h3>完整 prompt</h3>
      <details>
        <summary>展开 / 收起</summary>
        <pre class="prompt">{{ selectedRun.prompt || "（空）" }}</pre>
      </details>
      <h3>LLM 输出</h3>
      <pre class="output">{{ selectedRun.output || "（空）" }}</pre>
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
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { ModelsApi, NovelsApi, SkillsApi } from "../api/client.js";

const STATUS_LABEL = {
  pending: "排队", running: "运行", done: "完成", failed: "失败",
};
const STATUS_KIND = {
  pending: "pending", running: "pending",
  done: "on", failed: "off",
};

const SKILL_ICONS = {
  canon_continue: "▶",
  au_fanfic: "✦",
  fusion_creation: "✧",
  technique_reference: "◇",
  content_enrich: "✚",
  story_remix: "↺",
};

const skills = ref([]);
const novels = ref([]);
const llmModels = ref([]);
const selectedSkill = ref(null);
const runs = ref([]);
const selectedRunId = ref(null);
const selectedRun = ref(null);
const loadingRuns = ref(false);
const running = ref(false);
const toasts = ref([]);

const form = reactive({
  novelIds: [],
  modelId: null,
  inputs: {},
});

let pollTimer = null;

const canRun = computed(() => {
  if (!selectedSkill.value) return false;
  if (form.novelIds.length === 0) return false;
  for (const i of selectedSkill.value.inputs) {
    if (i.required && !form.inputs[i.key]) return false;
  }
  return true;
});
const canSchedule = computed(() => canRun.value);

function buildPayload() {
  return {
    skill_id: selectedSkill.value.id,
    novel_ids: form.novelIds.slice(),
    inputs: { ...form.inputs },
    model_id: form.modelId,
  };
}

async function loadSkills() {
  try {
    skills.value = await SkillsApi.list();
    if (skills.value.length) selectSkill(skills.value[0]);
  } catch (e) {
    pushToast("error", "加载技能失败：" + e.message);
  }
}
async function loadNovels() {
  try {
    novels.value = await NovelsApi.list();
  } catch (e) {
    pushToast("error", "加载小说失败：" + e.message);
  }
}
async function loadModels() {
  try {
    llmModels.value = await ModelsApi.list({ modelType: "llm", enabledOnly: true, asArray: true });
  } catch (e) {
    pushToast("error", "加载模型失败：" + e.message);
  }
}

function selectSkill(s) {
  selectedSkill.value = s;
  form.inputs = {};
  for (const i of s.inputs) {
    form.inputs[i.key] = i.default || "";
  }
}

async function refreshRuns() {
  loadingRuns.value = true;
  try {
    runs.value = await SkillsApi.listRuns({ limit: 30 });
  } catch (e) {
    pushToast("error", "加载历史失败：" + e.message);
  } finally {
    loadingRuns.value = false;
  }
  schedulePolling();
}
function schedulePolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
  if (runs.value.some((r) => r.status === "pending" || r.status === "running")) {
    pollTimer = setInterval(refreshRuns, 2000);
  }
}
async function openRun(r) {
  selectedRunId.value = r.id;
  try {
    selectedRun.value = await SkillsApi.getRun(r.id);
  } catch (e) {
    pushToast("error", "加载详情失败：" + e.message);
  }
}

async function runSkill() {
  if (!canRun.value) return;
  running.value = true;
  try {
    const result = await SkillsApi.run(buildPayload());
    pushToast("success", `完成，耗时 ${result.elapsed_ms} ms`);
    await openRun({ id: result.id });
    await refreshRuns();
  } catch (e) {
    pushToast("error", "执行失败：" + e.message);
  } finally {
    running.value = false;
  }
}
async function scheduleSkill() {
  if (!canSchedule.value) return;
  running.value = true;
  try {
    const result = await SkillsApi.schedule(buildPayload());
    pushToast("info", `已提交，后台执行中… run id=${result.id}`);
    await refreshRuns();
  } catch (e) {
    pushToast("error", "提交失败：" + e.message);
  } finally {
    running.value = false;
  }
}

// 工具
function statusLabel(s) { return STATUS_LABEL[s] || s; }
function statusKind(s) { return STATUS_KIND[s] || "pending"; }
function skillIcon(id) { return SKILL_ICONS[id] || "✦"; }
function formatTime(s) {
  if (!s) return "";
  return s.replace("T", " ").replace("Z", "");
}
function parseLoadedFiles(raw) {
  try {
    const v = JSON.parse(raw || "[]");
    return Array.isArray(v) ? v : [];
  } catch { return []; }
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

watch(() => selectedSkill.value, () => {
  if (selectedSkill.value && !form.novelIds.length && novels.value.length) {
    form.novelIds = [novels.value[0].id];
  }
});

onMounted(async () => {
  await loadSkills();
  await loadNovels();
  await loadModels();
  await refreshRuns();
});

onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer);
});

defineExpose({ refreshRuns });
</script>

<style scoped>
.skills { display: grid; gap: 14px; }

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
.card__head p code {
  background: var(--bg-soft);
  color: var(--muted);
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 11.5px;
}
.card__actions { display: flex; gap: 6px; flex-shrink: 0; }

.callout {
  background: var(--accent-soft);
  border: 1px solid var(--accent-soft-2);
  color: var(--accent-fg);
  padding: 8px 12px;
  border-radius: 6px;
  font-size: 12.5px;
  margin: 0 0 10px;
}

.skill-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 8px;
}
.skill-card {
  display: flex;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-soft);
  cursor: pointer;
  text-align: left;
  font: inherit;
  color: var(--text);
  transition: border-color 0.15s, background 0.15s, transform 0.05s;
}
.skill-card:hover { border-color: var(--border-strong); }
.skill-card:active { transform: translateY(1px); }
.skill-card--active {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.skill-card__icon {
  width: 32px;
  height: 32px;
  flex-shrink: 0;
  border-radius: 8px;
  background: var(--bg);
  border: 1px solid var(--border);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  color: var(--accent-fg);
}
.skill-card--active .skill-card__icon {
  background: linear-gradient(135deg, var(--accent), var(--cyan));
  color: #fff;
  border-color: transparent;
}
.skill-card__body { flex: 1; min-width: 0; }
.skill-card__body strong {
  display: block;
  font-size: 13.5px;
  color: var(--text);
  margin-bottom: 2px;
}
.skill-card__body p {
  margin: 0;
  font-size: 12px;
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.skill-card__triggers {
  font-size: 11px;
  color: var(--muted-2);
  margin-top: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.form-row {
  display: grid;
  gap: 10px;
  margin-bottom: 10px;
}
.form-row--2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.form-row label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.form-row select,
.form-row input,
.form-row textarea {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
  outline: none;
  font-family: inherit;
}
.form-row select:focus,
.form-row input:focus,
.form-row textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
.form-row textarea { min-height: 60px; resize: vertical; }
.form-row small { font-size: 11.5px; color: var(--muted); margin-top: 4px; }
.required { color: var(--err); font-style: normal; margin-left: 2px; }
.form-input span { display: flex; align-items: center; }

.hint {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
  padding: 8px 12px;
  background: var(--bg-soft);
  border: 1px dashed var(--border);
  border-radius: 6px;
  font-size: 12.5px;
}

.empty { padding: 32px 16px; text-align: center; color: var(--muted); font-size: 13px; }

.run-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}
.run {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 12px;
  cursor: pointer;
  background: var(--bg-soft);
}
.run:hover { border-color: var(--border-strong); }
.run--selected { border-color: var(--accent); background: var(--accent-soft); }
.run__head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 13px;
}
.run__title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
}

.loaded-files {
  list-style: none;
  margin: 0 0 12px;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 4px;
}
.loaded-files li {
  font-size: 12px;
  color: var(--muted);
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 3px 8px;
  font-family: "JetBrains Mono", ui-monospace, monospace;
}

h3 {
  margin: 12px 0 6px;
  font-size: 12.5px;
  text-transform: uppercase;
  letter-spacing: 0.4px;
  color: var(--muted);
  font-weight: 500;
}
details {
  margin-bottom: 12px;
  border: 1px solid var(--border);
  border-radius: 6px;
  overflow: hidden;
  background: var(--bg-soft);
}
details summary {
  list-style: none;
  cursor: pointer;
  padding: 6px 12px;
  font-size: 12px;
  color: var(--muted);
}
details summary::-webkit-details-marker { display: none; }
details summary::before {
  content: "▸";
  color: var(--muted-2);
  margin-right: 6px;
  display: inline-block;
  transition: transform 0.15s;
}
details[open] summary::before { transform: rotate(90deg); }
details[open] summary { border-bottom: 1px solid var(--border); }

.prompt, .output {
  background: var(--bg);
  color: var(--text);
  padding: 12px 14px;
  border-radius: 6px;
  white-space: pre-wrap;
  font-family: "JetBrains Mono", ui-monospace, monospace;
  font-size: 12px;
  line-height: 1.6;
  max-height: 50vh;
  overflow: auto;
  margin: 6px 0 0;
}
.output { background: #0a0a0c; }

.status-pill {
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
.toast[data-kind="info"] { border-color: rgba(91, 140, 255, 0.4); }
.toast[data-kind="error"] { border-color: rgba(244, 63, 94, 0.4); color: var(--err); }
.toast strong { display: block; font-size: 11px; margin-bottom: 2px; }
.toast-enter-active, .toast-leave-active { transition: opacity 0.2s, transform 0.2s; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateY(-6px); }
</style>
