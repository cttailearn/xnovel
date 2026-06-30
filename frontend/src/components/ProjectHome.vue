<template>
  <main class="project-home">
    <section class="hero-card">
      <div class="hero-card__copy">
        <div class="eyebrow">XNOVEL WORKSPACE</div>
        <h1>项目管理</h1>
        <p>先选择或创建一个小说项目，再进入创作工作台：配置模型、生成章节、提取素材和调用 Skills。</p>
      </div>
      <div class="hero-card__actions">
        <button class="btn btn--primary" type="button" @click="showCreate = !showCreate">
          {{ showCreate ? "收起创建" : "新建 AI 项目" }}
        </button>
        <button class="btn btn--ghost" type="button" :disabled="loading" @click="$emit('refresh')">
          {{ loading ? "刷新中…" : "刷新项目" }}
        </button>
      </div>
    </section>

    <section v-if="showCreate" class="card create-card">
      <header class="card__head">
        <div>
          <h2>新建项目</h2>
          <p class="muted">创建后会生成一本空书，并启动 AI 大纲/章节生成任务。</p>
        </div>
      </header>
      <div class="create-grid">
        <label>
          <span>项目 / 书名 <em>*</em></span>
          <input v-model="form.title" placeholder="例如：长安夜行" :disabled="creating" />
        </label>
        <label>
          <span>题材</span>
          <input v-model="form.genre" placeholder="悬疑 / 玄幻 / 都市 / 科幻" :disabled="creating" />
        </label>
        <label class="wide">
          <span>一句话梗概 <em>*</em></span>
          <textarea v-model="form.logline" rows="2" placeholder="用一句话说明核心冲突" :disabled="creating"></textarea>
        </label>
        <label>
          <span>计划章节数</span>
          <input v-model.number="form.total_chapters" type="number" min="1" max="200" :disabled="creating" />
        </label>
        <label>
          <span>单章目标字数</span>
          <input v-model.number="form.target_word_count" type="number" min="200" max="20000" :disabled="creating" />
        </label>
      </div>
      <div class="form-actions">
        <button class="btn btn--primary" type="button" :disabled="!canCreate || creating" @click="createProject">
          {{ creating ? "创建中…" : "创建并启动" }}
        </button>
      </div>
    </section>

    <section class="project-section">
      <header class="section-head">
        <div>
          <h2>我的项目</h2>
          <p class="muted">共 {{ projects.length }} 个小说项目</p>
        </div>
      </header>

      <div v-if="loading" class="empty-card">正在加载项目…</div>
      <div v-else-if="!projects.length" class="empty-card">
        <h3>还没有项目</h3>
        <p>点击“新建 AI 项目”，或先在旧的导入入口上传小说文本。</p>
      </div>
      <div v-else class="project-grid">
        <article v-for="p in projects" :key="p.id" class="project-card">
          <div class="project-card__top">
            <span class="status" :data-state="p.parse_status">{{ statusLabel(p.parse_status) }}</span>
            <span class="project-id">{{ p.id }}</span>
          </div>
          <h3>{{ p.title }}</h3>
          <p class="project-meta">
            {{ p.author || "未署名" }} · {{ p.chapter_count || 0 }} 章 · {{ p.total_chars || 0 }} 字
          </p>
          <p class="project-desc">{{ p.remark || "暂无项目简介。" }}</p>
          <div class="project-card__footer">
            <span class="muted">更新：{{ formatDate(p.updated_at) }}</span>
            <button class="btn btn--primary btn--sm" type="button" @click="$emit('open-project', p)">进入项目</button>
          </div>
        </article>
      </div>
    </section>
  </main>
</template>

<script setup>
import { computed, reactive, ref } from "vue";
import { GenerationApi } from "../api/client.js";

const props = defineProps({
  projects: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
});
const emit = defineEmits(["open-project", "created", "refresh"]);

const showCreate = ref(false);
const creating = ref(false);
const form = reactive({
  title: "",
  genre: "",
  logline: "",
  total_chapters: 10,
  target_word_count: 2000,
});

const canCreate = computed(() => form.title.trim() && form.logline.trim());

async function createProject() {
  if (!canCreate.value) return;
  creating.value = true;
  try {
    const gen = await GenerationApi.createNovel({
      title: form.title.trim(),
      genre: form.genre.trim(),
      logline: form.logline.trim(),
      total_chapters: Number(form.total_chapters) || 10,
      target_word_count: Number(form.target_word_count) || 2000,
    });
    emit("created", gen);
    form.title = "";
    form.genre = "";
    form.logline = "";
    showCreate.value = false;
  } finally {
    creating.value = false;
  }
}

function statusLabel(s) {
  return { pending: "待解析", parsing: "解析中", ready: "就绪", failed: "失败" }[s] || s || "未知";
}
function formatDate(s) {
  return (s || "").replace("T", " ").replace("Z", "").slice(0, 16) || "-";
}
</script>

<style scoped>
.project-home {
  min-height: calc(100vh - 44px);
  padding: 28px;
  background:
    radial-gradient(circle at 12% 12%, rgba(99, 102, 241, 0.18), transparent 30%),
    radial-gradient(circle at 82% 8%, rgba(6, 182, 212, 0.12), transparent 28%),
    var(--bg);
  display: grid;
  gap: 18px;
  align-content: start;
}
.hero-card, .card, .project-card, .empty-card {
  border: 1px solid var(--border);
  background: rgba(22, 22, 24, 0.86);
  box-shadow: var(--shadow-soft);
  backdrop-filter: blur(16px);
  border-radius: 18px;
}
.hero-card {
  display: flex;
  justify-content: space-between;
  gap: 24px;
  padding: 28px;
  overflow: hidden;
  position: relative;
}
.hero-card::after {
  content: "";
  position: absolute;
  inset: auto -80px -120px auto;
  width: 300px;
  height: 300px;
  border-radius: 50%;
  background: linear-gradient(135deg, rgba(99,102,241,.28), rgba(6,182,212,.22));
  filter: blur(4px);
}
.eyebrow { color: var(--accent-fg); font-size: 11px; letter-spacing: .22em; font-weight: 700; }
h1 { margin: 8px 0 8px; font-size: 34px; letter-spacing: -0.04em; }
.hero-card p { margin: 0; max-width: 620px; color: var(--muted); line-height: 1.7; }
.hero-card__actions { display: flex; gap: 10px; align-items: flex-start; z-index: 1; }
.card { padding: 18px; }
.card__head { margin-bottom: 14px; }
.card__head h2, .section-head h2 { margin: 0; font-size: 16px; }
.muted { color: var(--muted); }
.create-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.create-grid .wide { grid-column: 1 / -1; }
label { display: grid; gap: 5px; color: var(--muted); font-size: 12px; }
label em { color: var(--err); font-style: normal; }
input, textarea {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 10px;
  padding: 10px 12px;
  outline: none;
  font-family: inherit;
}
input:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
.form-actions { margin-top: 14px; display: flex; justify-content: flex-end; }
.section-head { display: flex; justify-content: space-between; align-items: end; }
.project-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 14px; }
.project-card { padding: 16px; display: grid; gap: 10px; transition: transform .16s, border-color .16s; }
.project-card:hover { transform: translateY(-2px); border-color: var(--accent); }
.project-card__top, .project-card__footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.project-id { color: var(--muted-2); font-family: ui-monospace, monospace; font-size: 11px; }
.project-card h3 { margin: 0; font-size: 18px; }
.project-meta, .project-desc { margin: 0; color: var(--muted); font-size: 12.5px; line-height: 1.6; }
.project-desc { min-height: 42px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.status { font-size: 11px; padding: 3px 8px; border-radius: 999px; background: var(--pending-soft); color: var(--pending); }
.status[data-state="ready"] { background: var(--ok-soft); color: var(--ok); }
.status[data-state="failed"] { background: var(--err-soft); color: var(--err); }
.empty-card { padding: 42px; text-align: center; color: var(--muted); }
.empty-card h3 { margin: 0 0 6px; color: var(--text); }
.btn {
  border: 1px solid var(--border);
  background: var(--bg-soft);
  color: var(--text);
  border-radius: 10px;
  padding: 9px 13px;
  cursor: pointer;
  font-family: inherit;
}
.btn--primary { background: linear-gradient(135deg, var(--accent), var(--cyan)); border-color: transparent; color: white; }
.btn--ghost { background: rgba(255,255,255,.02); }
.btn--sm { padding: 6px 10px; font-size: 12px; }
.btn:disabled { opacity: .55; cursor: not-allowed; }
@media (max-width: 760px) {
  .hero-card { flex-direction: column; }
  .create-grid { grid-template-columns: 1fr; }
}
</style>
