<template>
  <div class="generation">
    <!-- 立项表单：从零创作 -->
    <div class="card">
      <header class="card__head">
        <div>
          <h2>创作模块 · AI 章节生成</h2>
          <p class="muted">
            从一句话梗概出发 → LLM 生成大纲 → 逐章生成正文 → 自动更新结构化素材。
          </p>
        </div>
      </header>

      <div class="form-row form-row--2">
        <label>
          <span>书名 <em class="required">*</em></span>
          <input v-model="form.title" placeholder="例如：长安密码" :disabled="submitting" />
        </label>
        <label>
          <span>作者</span>
          <input v-model="form.author" placeholder="留空" :disabled="submitting" />
        </label>
      </div>

      <div class="form-row form-row--2">
        <label>
          <span>题材</span>
          <input v-model="form.genre" placeholder="玄幻 / 言情 / 科幻 / 悬疑 ..." :disabled="submitting" />
        </label>
        <label>
          <span>风格提示</span>
          <input v-model="form.style_hint" placeholder="例如：仿鲁迅 / 冷硬派 / 轻松日常" :disabled="submitting" />
        </label>
      </div>

      <label class="block">
        <span>一句话梗概 <em class="required">*</em></span>
        <textarea v-model="form.logline" rows="2" placeholder="把核心冲突用一句话说清"
          :disabled="submitting" />
      </label>

      <div class="form-row form-row--2">
        <label>
          <span>主角简介</span>
          <textarea v-model="form.protagonist" rows="2" placeholder="身份、欲望、恐惧"
            :disabled="submitting" />
        </label>
        <label>
          <span>世界观设定</span>
          <textarea v-model="form.worldview" rows="2" placeholder="时代、力量体系、社会结构"
            :disabled="submitting" />
        </label>
      </div>

      <div class="form-row form-row--3">
        <label>
          <span>总章节数</span>
          <input v-model.number="form.total_chapters" type="number" min="1" max="200"
            :disabled="submitting" />
        </label>
        <label>
          <span>单章目标字数</span>
          <input v-model.number="form.target_word_count" type="number" min="200" max="20000"
            :disabled="submitting" />
        </label>
        <label>
          <span>LLM（留空走默认）</span>
          <select v-model="form.model_id" :disabled="submitting">
            <option :value="null">默认</option>
            <option v-for="m in llmModels" :key="m.id" :value="m.id">
              {{ m.name }}
            </option>
          </select>
        </label>
      </div>

      <div class="card__actions">
        <button class="btn btn--primary" :disabled="!canSubmit || submitting" @click="createAndStart">
          {{ submitting ? "提交中…" : "✨ 从零创作并生成" }}
        </button>
        <button class="btn btn--ghost" :disabled="submitting" @click="resetForm">
          重置表单
        </button>
      </div>
    </div>

    <!-- 续写：在已有小说上启动 -->
    <div class="card">
      <header class="card__head">
        <div>
          <h2>对已有小说续写 N 章</h2>
          <p class="muted">
            不会重置已有章节，只在末尾追加；自动 reparse 章节并同步素材库。
          </p>
        </div>
      </header>

      <div class="form-row form-row--3">
        <label>
          <span>选择小说</span>
          <select v-model="continueForm.novel_id" :disabled="submitting">
            <option :value="null">— 请选择 —</option>
            <option v-for="n in novels" :key="n.id" :value="n.id">
              {{ n.title }}
            </option>
          </select>
        </label>
        <label>
          <span>续写章节数</span>
          <input v-model.number="continueForm.total_chapters" type="number" min="1" max="50"
            :disabled="submitting" />
        </label>
        <label>
          <span>单章目标字数</span>
          <input v-model.number="continueForm.target_word_count" type="number" min="200" max="20000"
            :disabled="submitting" />
        </label>
      </div>

      <label class="block">
        <span>风格 / 方向补充</span>
        <input v-model="continueForm.style_hint" placeholder="可选" :disabled="submitting" />
      </label>

      <div class="card__actions">
        <button class="btn btn--primary" :disabled="!canContinue || submitting" @click="startOnNovel">
          {{ submitting ? "提交中…" : "▶ 续写" }}
        </button>
      </div>
    </div>

    <!-- 当前任务 -->
    <div v-if="current" class="card">
      <header class="card__head">
        <div>
          <h2>
            当前任务 #{{ current.id }}
            <span class="status-pill" :data-state="statusKind(current.status)">
              {{ statusLabel(current.status) }}
            </span>
          </h2>
          <p class="muted">
            {{ current.title || "（无标题）" }} · 进度
            {{ current.current_chapter + 1 }} / {{ current.total_chapters }} ·
            {{ Math.round((current.progress || 0) * 100) }}%
            <span v-if="current.error_message" class="error"> · {{ current.error_message }}</span>
          </p>
        </div>
        <div class="card__actions">
          <button class="btn btn--ghost btn--sm" :disabled="!isRunning" @click="cancelCurrent">
            取消
          </button>
          <button class="btn btn--ghost btn--sm" @click="closeCurrent">
            删除记录
          </button>
        </div>
      </header>

      <div class="progress-bar">
        <div class="progress-bar__fill" :style="{ width: ((current.progress || 0) * 100) + '%' }"></div>
      </div>
      <p class="muted small">{{ current.stage_label || "等待中…" }}</p>

      <div v-if="current.chapters && current.chapters.length" class="chapter-list">
        <div
          v-for="(c, i) in current.chapters"
          :key="c.id"
          class="chapter-row"
          :class="['chapter-row--' + c.status]"
        >
          <span class="chapter-row__index">{{ i + 1 }}</span>
          <span class="chapter-row__title">{{ c.title || "（未命名）" }}</span>
          <span class="status-pill small" :data-state="chapKind(c.status)">
            {{ chapLabel(c.status) }}
          </span>
          <span class="muted small">{{ c.elapsed_ms || 0 }} ms</span>
          <button
            v-if="canRegenerate(c)"
            class="btn btn--ghost btn--xs"
            :disabled="busy"
            @click="regenerate(i)"
          >
            重写
          </button>
        </div>
      </div>
    </div>

    <!-- 历史 -->
    <div class="card">
      <header class="card__head">
        <div>
          <h2>创作历史</h2>
          <p class="muted">最近 {{ jobs.length }} 条</p>
        </div>
        <div class="card__actions">
          <button class="btn btn--ghost btn--sm" :disabled="loadingJobs" @click="refreshJobs">
            {{ loadingJobs ? "加载中…" : "↻ 刷新" }}
          </button>
        </div>
      </header>

      <div v-if="jobs.length === 0" class="empty">
        <p>还没有创作任务。在上方填表 → 提交即可开始。</p>
      </div>
      <ul v-else class="job-list">
        <li
          v-for="j in jobs"
          :key="j.id"
          class="job"
          :class="['job--' + j.status, { 'job--selected': current && current.id === j.id }]"
          @click="openJob(j)"
        >
          <div class="job__head">
            <span class="job__title">
              <span class="status-pill" :data-state="statusKind(j.status)">
                {{ statusLabel(j.status) }}
              </span>
              <strong>#{{ j.id }} {{ j.title || "（无标题）" }}</strong>
            </span>
            <span class="muted small">
              {{ j.current_chapter }}/{{ j.total_chapters }} ·
              {{ Math.round((j.progress || 0) * 100) }}% ·
              {{ formatTime(j.created_at) }}
            </span>
          </div>
          <p v-if="j.error_message" class="error small">{{ j.error_message }}</p>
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
import { ExtractionApi, GenerationApi, ModelsApi, NovelsApi } from "../api/client.js";

const STATUS_LABEL = {
  pending: "排队",
  outlining: "生成大纲",
  writing: "撰写正文",
  extracting: "更新素材",
  done: "完成",
  failed: "失败",
  cancelled: "已取消",
};
const STATUS_KIND = {
  pending: "pending",
  outlining: "pending",
  writing: "pending",
  extracting: "pending",
  done: "on",
  failed: "off",
  cancelled: "off",
};
const CHAP_LABEL = {
  pending: "待写",
  writing: "撰写",
  extracting: "更新",
  done: "完成",
  failed: "失败",
  skipped: "跳过",
};
const CHAP_KIND = {
  pending: "pending",
  writing: "pending",
  extracting: "pending",
  done: "on",
  failed: "off",
  skipped: "off",
};

const novels = ref([]);
const llmModels = ref([]);
const jobs = ref([]);
const current = ref(null);
const loadingJobs = ref(false);
const submitting = ref(false);
const busy = ref(false);
const toasts = ref([]);

const form = reactive({
  title: "",
  author: "",
  genre: "",
  logline: "",
  worldview: "",
  protagonist: "",
  total_chapters: 10,
  target_word_count: 2000,
  style_hint: "",
  model_id: null,
});

const continueForm = reactive({
  novel_id: null,
  total_chapters: 3,
  target_word_count: 2000,
  style_hint: "",
});

let pollTimer = null;

const canSubmit = computed(() => form.title.trim() && form.logline.trim());
const canContinue = computed(() => !!continueForm.novel_id);
const isRunning = computed(() =>
  current.value && ["pending", "outlining", "writing", "extracting"].includes(current.value.status)
);

function buildCreatePayload() {
  return {
    title: form.title.trim(),
    author: form.author.trim(),
    genre: form.genre.trim(),
    logline: form.logline.trim(),
    worldview: form.worldview.trim(),
    protagonist: form.protagonist.trim(),
    total_chapters: Number(form.total_chapters) || 10,
    target_word_count: Number(form.target_word_count) || 2000,
    style_hint: form.style_hint.trim(),
    model_id: form.model_id || null,
  };
}

function buildStartPayload() {
  return {
    start_chapter: 0,
    total_chapters: Number(continueForm.total_chapters) || 3,
    target_word_count: Number(continueForm.target_word_count) || 2000,
    style_hint: continueForm.style_hint.trim(),
  };
}

async function createAndStart() {
  if (!canSubmit.value) return;
  submitting.value = true;
  try {
    const gen = await GenerationApi.createNovel(buildCreatePayload());
    pushToast("success", `任务已创建 #${gen.id}，后台开始生成…`);
    current.value = gen;
    resetForm();
    await refreshJobs();
    schedulePolling();
  } catch (e) {
    pushToast("error", "创建失败：" + e.message);
  } finally {
    submitting.value = false;
  }
}

async function startOnNovel() {
  if (!canContinue.value) return;
  submitting.value = true;
  try {
    const gen = await GenerationApi.startOnNovel(continueForm.novel_id, buildStartPayload());
    pushToast("success", `续写任务 #${gen.id} 已启动`);
    current.value = gen;
    await refreshJobs();
    schedulePolling();
  } catch (e) {
    pushToast("error", "续写失败：" + e.message);
  } finally {
    submitting.value = false;
  }
}

async function openJob(j) {
  try {
    current.value = await GenerationApi.get(j.id);
    schedulePolling();
  } catch (e) {
    pushToast("error", "加载任务失败：" + e.message);
  }
}

async function cancelCurrent() {
  if (!current.value) return;
  try {
    current.value = await GenerationApi.cancel(current.value.id);
    pushToast("info", "已请求取消");
  } catch (e) {
    pushToast("error", "取消失败：" + e.message);
  }
}

async function closeCurrent() {
  if (!current.value) return;
  if (!confirm(`删除任务 #${current.value.id}？已写入小说的章节不会被回滚。`)) return;
  try {
    await GenerationApi.close(current.value.id);
    current.value = null;
    await refreshJobs();
  } catch (e) {
    pushToast("error", "删除失败：" + e.message);
  }
}

async function regenerate(orderIndex) {
  if (!current.value) return;
  busy.value = true;
  try {
    current.value = await GenerationApi.regenerate(current.value.id, orderIndex, {
      target_word_count: current.value.target_word_count,
      style_hint: current.value.style_hint,
    });
    pushToast("success", `第 ${orderIndex + 1} 章已重写`);
  } catch (e) {
    pushToast("error", "重写失败：" + e.message);
  } finally {
    busy.value = false;
  }
}

function canRegenerate(chap) {
  if (!current.value) return false;
  if (current.value.status === "cancelled") return false;
  return chap.status === "done" || chap.status === "failed";
}

function resetForm() {
  form.title = "";
  form.author = "";
  form.genre = "";
  form.logline = "";
  form.worldview = "";
  form.protagonist = "";
  form.style_hint = "";
  form.total_chapters = 10;
  form.target_word_count = 2000;
  form.model_id = null;
}

async function refreshJobs() {
  loadingJobs.value = true;
  try {
    jobs.value = (await GenerationApi.list(null, 30)) || [];
    if (current.value) {
      const fresh = jobs.value.find((j) => j.id === current.value.id);
      if (fresh) {
        // 拉详情（包含 chapters）
        current.value = await GenerationApi.get(current.value.id);
      } else {
        current.value = null;
      }
    }
  } catch (e) {
    pushToast("error", "加载历史失败：" + e.message);
  } finally {
    loadingJobs.value = false;
  }
  schedulePolling();
}

function schedulePolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
  if (current.value && isRunning.value) {
    pollTimer = setInterval(async () => {
      try {
        const fresh = await GenerationApi.get(current.value.id);
        current.value = fresh;
        if (!isRunning.value) {
          clearInterval(pollTimer);
          pollTimer = null;
          pushToast(fresh.status === "done" ? "success" : "info",
            fresh.status === "done" ? "全部章节已生成完成" : `任务 ${STATUS_LABEL[fresh.status] || fresh.status}`);
        }
      } catch (e) {
        // 静默
      }
    }, 2500);
  }
}

async function loadNovels() {
  try { novels.value = (await NovelsApi.list()) || []; }
  catch (e) { pushToast("error", "加载小说失败：" + e.message); }
}

async function loadModels() {
  try {
    llmModels.value = (await ModelsApi.list({ modelType: "llm", enabledOnly: true, asArray: true })) || [];
  } catch (e) { pushToast("error", "加载模型失败：" + e.message); }
}

// utils
function statusLabel(s) { return STATUS_LABEL[s] || s; }
function statusKind(s) { return STATUS_KIND[s] || "pending"; }
function chapLabel(s) { return CHAP_LABEL[s] || s; }
function chapKind(s) { return CHAP_KIND[s] || "pending"; }
function formatTime(s) { return (s || "").replace("T", " ").replace("Z", ""); }
function pushToast(kind, message) {
  const id = Date.now() + Math.random();
  toasts.value.push({ id, kind, message });
  setTimeout(() => dismissToast(id), 4000);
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
});
onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer);
});
</script>

<style scoped>
.generation { display: grid; gap: 14px; }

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
  display: flex;
  align-items: center;
  gap: 8px;
}
.card__head p { margin: 2px 0 0; font-size: 12.5px; color: var(--muted); }
.card__actions { display: flex; gap: 6px; flex-shrink: 0; align-items: center; }

.form-row {
  display: grid;
  gap: 10px;
  margin-bottom: 10px;
}
.form-row--2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.form-row--3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.block { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; font-size: 12px; color: var(--muted); }

label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
input, select, textarea {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
  outline: none;
  font-family: inherit;
}
input:focus, select:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
textarea { min-height: 60px; resize: vertical; }
.required { color: var(--err); font-style: normal; margin-left: 2px; }

.btn {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 8px;
  padding: 7px 12px;
  font-size: 13px;
  cursor: pointer;
  font-family: inherit;
}
.btn:hover { border-color: var(--border-strong); }
.btn--primary {
  background: linear-gradient(135deg, var(--accent), var(--cyan));
  color: #fff;
  border-color: transparent;
}
.btn--ghost { background: transparent; }
.btn--sm { padding: 5px 10px; font-size: 12px; }
.btn--xs { padding: 3px 8px; font-size: 11.5px; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }

.progress-bar {
  height: 6px;
  background: var(--bg-soft);
  border-radius: 999px;
  overflow: hidden;
  margin: 8px 0 4px;
}
.progress-bar__fill {
  height: 100%;
  background: linear-gradient(90deg, var(--accent), var(--cyan));
  transition: width 0.3s;
}

.chapter-list { display: grid; gap: 4px; margin-top: 8px; }
.chapter-row {
  display: grid;
  grid-template-columns: 32px 1fr auto auto auto;
  gap: 8px;
  align-items: center;
  padding: 6px 10px;
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 12.5px;
}
.chapter-row--failed { border-color: rgba(244, 63, 94, 0.4); }
.chapter-row__index {
  width: 24px;
  height: 24px;
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 4px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  color: var(--muted);
}
.chapter-row__title { color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.job-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
.job {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 12px;
  cursor: pointer;
  background: var(--bg-soft);
}
.job:hover { border-color: var(--border-strong); }
.job--selected { border-color: var(--accent); background: var(--accent-soft); }
.job__head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 13px;
}
.job__title { display: flex; align-items: center; gap: 8px; flex: 1; }

.status-pill {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--bg-elev);
  color: var(--muted);
  border: 1px solid var(--border);
}
.status-pill.small { font-size: 10.5px; padding: 1px 6px; }
.status-pill[data-state="pending"] { background: var(--pending-soft); color: var(--pending); border-color: rgba(251, 191, 36, 0.4); }
.status-pill[data-state="on"] { background: var(--ok-soft); color: var(--ok); border-color: rgba(16, 185, 129, 0.4); }
.status-pill[data-state="off"] { background: var(--err-soft); color: var(--err); border-color: rgba(244, 63, 94, 0.4); }

.empty { padding: 32px 16px; text-align: center; color: var(--muted); font-size: 13px; }
.muted { color: var(--muted); }
.small { font-size: 11.5px; }
.error { color: var(--err); }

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
