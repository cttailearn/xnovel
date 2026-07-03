<template>
  <div class="story">
    <!-- 顶部：项目级 Pack 状态 -->
    <div class="card story__header">
      <header class="card__head">
        <div>
          <h2>Story · Prompt Pack / Workflow Pack</h2>
          <p class="muted">
            oh-story 风格的「项目级 long-lived 文件」：设定 / 大纲 / 正文 / 追踪。
            文件由 oh-story Pack 流程生成，或人工撰写。
          </p>
        </div>
        <div class="card__actions">
          <button class="btn btn--ghost btn--sm" :disabled="loading" @click="refreshAll">
            {{ loading ? "刷新中…" : "↻ 刷新" }}
          </button>
          <button class="btn btn--primary btn--sm" :disabled="creating" @click="showCreate = !showCreate">
            {{ showCreate ? "收起新建" : "+ 新建文件" }}
          </button>
        </div>
      </header>

      <div v-if="packs.length" class="pack-info">
        <span class="muted">已加载 Pack：</span>
        <code v-for="p in packs" :key="p.id" class="pack-pill">
          {{ p.id }} {{ p.version }} · {{ p.skills.length }} skills
        </code>
      </div>
    </div>

    <!-- 三栏布局：文件树 / 编辑器 / 技能面板 -->
    <div class="story__body">
      <!-- 左：文件树 -->
      <aside class="story__tree card">
        <div class="tree-head">
          <strong>项目文件</strong>
          <span class="muted">{{ artifacts.length }} 个</span>
        </div>
        <div v-if="!artifacts.length" class="tree-empty muted">
          暂无项目文件。点击右上角「+ 新建文件」开始。
        </div>
        <ul class="tree">
          <li
            v-for="grp in grouped"
            :key="grp.dir"
            class="tree__group"
          >
            <div class="tree__group-head">
              <span class="tree__icon">{{ groupIcon(grp.dir) }}</span>
              <span class="tree__group-name">{{ grp.dir || "(根目录)" }}</span>
              <span class="muted tree__count">{{ grp.items.length }}</span>
            </div>
            <ul class="tree__children">
              <li
                v-for="a in grp.items"
                :key="a.rel_path"
                class="tree__item"
                :class="{ 'tree__item--active': selected && selected.rel_path === a.rel_path }"
                @click="select(a)"
              >
                <span class="tree__name">{{ basename(a.rel_path) }}</span>
                <span class="tree__kind" :class="'kind-' + a.kind">{{ a.kind }}</span>
                <span class="tree__version muted">v{{ a.version }}</span>
              </li>
            </ul>
          </li>
        </ul>
      </aside>

      <!-- 中：编辑器 -->
      <main class="story__editor card">
        <div v-if="!selected" class="editor-empty muted">
          <p>👈 选择左侧文件，或新建一个项目文件。</p>
          <p class="muted">
            每个项目文件 = 一个 Markdown 单元，存于 project_artifacts 表。<br />
            分类（kind）：setting / outline / chapter / tracking / note / analysis / revision
          </p>
        </div>
        <template v-else>
          <div class="editor-head">
            <div class="editor-head__path">
              <span class="muted">{{ selected.rel_path }}</span>
              <code class="muted">kind: {{ selected.kind }} · v{{ selected.version }} · {{ selected.source }}</code>
            </div>
            <div class="card__actions">
              <button class="btn btn--ghost btn--sm" :disabled="saving" @click="reloadSelected">
                ↻ 重新加载
              </button>
              <button class="btn btn--danger btn--sm" :disabled="saving" @click="remove">
                删除
              </button>
              <button class="btn btn--primary btn--sm" :disabled="saving || !dirty" @click="save">
                {{ saving ? "保存中…" : dirty ? "💾 保存" : "已保存" }}
              </button>
            </div>
          </div>
          <div class="editor-meta">
            <label>
              <span>标题</span>
              <input v-model="form.title" :disabled="saving" />
            </label>
            <label>
              <span>kind</span>
              <select v-model="form.kind" :disabled="saving">
                <option v-for="k in KIND_OPTIONS" :key="k" :value="k">{{ k }}</option>
              </select>
            </label>
          </div>
          <textarea
            v-model="form.content"
            class="editor-body"
            :disabled="saving"
            spellcheck="false"
          />
        </template>
      </main>

      <!-- 右：技能面板 -->
      <aside class="story__skills card">
        <div class="skills-head">
          <strong>Workflow · 技能</strong>
          <span class="muted">{{ activePack?.skills?.length || 0 }}</span>
        </div>
        <div v-if="!activePack" class="muted">无可用 Pack</div>
        <template v-else>
          <button
            v-for="s in activePack.skills"
            :key="s.id"
            type="button"
            class="skill-btn"
            :class="{ 'skill-btn--active': selectedSkill === s.id }"
            @click="selectedSkill = s.id"
          >
            <div class="skill-btn__name">{{ s.name }}</div>
            <div class="skill-btn__id muted">{{ s.id }}</div>
            <div class="skill-btn__refs muted">
              {{ s.references.length }} 参考 · {{ s.entry }}
            </div>
          </button>
        </template>

        <div v-if="selectedSkill" class="skill-form">
          <label>
            <span>Action</span>
            <input v-model="formAction.action" placeholder="create-outline / review / import / ..." />
          </label>
          <label>
            <span>用户输入 (JSON, 自由)</span>
            <textarea
              v-model="formAction.inputsText"
              rows="4"
              placeholder='{"target":"正文/第一章.md","focus":"AI味"}'
            />
          </label>
          <label>
            <span>参与上下文的项目文件 (路径列表)</span>
            <select v-model="formAction.artifactPaths" multiple size="4">
              <option v-for="a in artifacts" :key="a.rel_path" :value="a.rel_path">
                {{ a.rel_path }}
              </option>
            </select>
            <small class="muted">留空则使用默认上下文（题材 / 关系 / 主角 / 大纲 / 伏笔 / 时间线）</small>
          </label>
          <button
            class="btn btn--primary btn--sm btn--block"
            :disabled="running || !novelId"
            @click="runWorkflow"
          >
            {{ running ? "执行中…" : "▶ 运行 Workflow" }}
          </button>
        </div>

        <div v-if="workflowOutput" class="workflow-output">
          <div class="workflow-output__head">
            <strong>Workflow 输出</strong>
            <button class="btn btn--ghost btn--sm" type="button" @click="workflowOutput = null">
              ✕
            </button>
          </div>
          <div class="workflow-output__summary">
            {{ workflowOutput.output || "(无 summary)" }}
          </div>
          <div v-if="workflowOutput.artifacts?.length" class="workflow-output__arts">
            <div class="muted">已写入项目文件：</div>
            <ul>
              <li v-for="a in workflowOutput.artifacts" :key="a.id">
                <code>{{ a.rel_path }}</code>
                <span class="muted">({{ a.kind }} · v{{ a.version }})</span>
              </li>
            </ul>
          </div>
        </div>
      </aside>
    </div>

    <!-- 新建文件弹层 -->
    <div v-if="showCreate" class="card create-card">
      <header class="card__head">
        <h2>新建项目文件</h2>
        <button class="btn btn--ghost btn--sm" @click="showCreate = false">✕</button>
      </header>
      <div class="form-row form-row--3">
        <label>
          <span>路径 <em>*</em></span>
          <input v-model="newArtifact.rel_path" placeholder="例如：设定/题材定位.md" />
        </label>
        <label>
          <span>kind</span>
          <select v-model="newArtifact.kind">
            <option v-for="k in KIND_OPTIONS" :key="k" :value="k">{{ k }}</option>
          </select>
        </label>
        <label>
          <span>标题</span>
          <input v-model="newArtifact.title" placeholder="可空" />
        </label>
      </div>
      <label class="block">
        <span>初始内容</span>
        <textarea v-model="newArtifact.content" rows="5" />
      </label>
      <div class="form-actions">
        <button class="btn btn--ghost" @click="showCreate = false">取消</button>
        <button class="btn btn--primary" :disabled="!newArtifact.rel_path" @click="createArtifact">
          创建
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { StoryApi } from "../api/client.js";

const props = defineProps({
  novelId: { type: [String, Number], default: null },
});

const KIND_OPTIONS = ["setting", "outline", "chapter", "tracking", "note", "analysis", "revision"];

const loading = ref(false);
const saving = ref(false);
const creating = ref(false);
const running = ref(false);
const showCreate = ref(false);

const packs = ref([]);
const activePack = ref(null);
const artifacts = ref([]);
const selected = ref(null);
const dirty = ref(false);
const workflowOutput = ref(null);

const form = reactive({ title: "", kind: "note", content: "" });
const newArtifact = reactive({ rel_path: "", kind: "note", title: "", content: "" });
const formAction = reactive({ action: "review", inputsText: "{}", artifactPaths: [] });
const selectedSkill = ref(null);

const grouped = computed(() => {
  const map = new Map();
  for (const a of artifacts.value) {
    const dir = a.rel_path.includes("/") ? a.rel_path.split("/").slice(0, -1).join("/") : "";
    if (!map.has(dir)) map.set(dir, []);
    map.get(dir).push(a);
  }
  return Array.from(map.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([dir, items]) => ({
      dir,
      items: items.sort((a, b) => a.rel_path.localeCompare(b.rel_path)),
    }));
});

function basename(p) {
  return p.split("/").pop();
}

function groupIcon(dir) {
  if (!dir) return "📁";
  if (dir.startsWith("设定")) return "⚙";
  if (dir.startsWith("大纲")) return "📋";
  if (dir.startsWith("正文")) return "📖";
  if (dir.startsWith("追踪")) return "🔍";
  return "📁";
}

function select(a) {
  selected.value = a;
  form.title = a.title || "";
  form.kind = a.kind || "note";
  form.content = a.content || "";
  dirty.value = false;
  workflowOutput.value = null;
}

watch([() => form.title, () => form.kind, () => form.content], () => {
  if (selected.value) dirty.value = true;
});

async function loadPacks() {
  try {
    packs.value = (await StoryApi.listPacks()) || [];
    activePack.value = packs.value[0] || null;
    if (activePack.value && activePack.value.skills?.length) {
      selectedSkill.value = activePack.value.skills[0].id;
    }
  } catch (e) {
    packs.value = [];
    activePack.value = null;
  }
}

async function loadArtifacts() {
  if (!props.novelId) {
    artifacts.value = [];
    return;
  }
  loading.value = true;
  try {
    const list = (await StoryApi.listArtifacts(props.novelId)) || [];
    artifacts.value = list;
    if (selected.value) {
      const fresh = list.find((a) => a.rel_path === selected.value.rel_path);
      if (fresh) select(fresh);
      else selected.value = null;
    }
  } catch (e) {
    artifacts.value = [];
  } finally {
    loading.value = false;
  }
}

async function refreshAll() {
  await Promise.all([loadPacks(), loadArtifacts()]);
}

async function createArtifact() {
  if (!props.novelId || !newArtifact.rel_path) return;
  creating.value = true;
  try {
    const created = await StoryApi.upsertArtifact(props.novelId, {
      rel_path: newArtifact.rel_path,
      kind: newArtifact.kind,
      title: newArtifact.title,
      content: newArtifact.content,
      source: "manual",
    });
    artifacts.value = [...artifacts.value, created].sort((a, b) => a.rel_path.localeCompare(b.rel_path));
    showCreate.value = false;
    newArtifact.rel_path = "";
    newArtifact.kind = "note";
    newArtifact.title = "";
    newArtifact.content = "";
    select(created);
  } catch (e) {
    alert("创建失败：" + (e?.message || e));
  } finally {
    creating.value = false;
  }
}

async function save() {
  if (!selected.value || !props.novelId) return;
  saving.value = true;
  try {
    const updated = await StoryApi.updateArtifact(props.novelId, selected.value.rel_path, {
      title: form.title,
      kind: form.kind,
      content: form.content,
    });
    artifacts.value = artifacts.value.map((a) =>
      a.rel_path === updated.rel_path ? updated : a
    );
    selected.value = updated;
    dirty.value = false;
  } catch (e) {
    alert("保存失败：" + (e?.message || e));
  } finally {
    saving.value = false;
  }
}

async function reloadSelected() {
  if (!selected.value || !props.novelId) return;
  try {
    const fresh = await StoryApi.getArtifact(props.novelId, selected.value.rel_path);
    select(fresh);
  } catch (e) {
    /* ignore */
  }
}

async function remove() {
  if (!selected.value || !props.novelId) return;
  if (!confirm(`确定删除 ${selected.value.rel_path}？`)) return;
  saving.value = true;
  try {
    await StoryApi.deleteArtifact(props.novelId, selected.value.rel_path);
    artifacts.value = artifacts.value.filter((a) => a.rel_path !== selected.value.rel_path);
    selected.value = null;
  } catch (e) {
    alert("删除失败：" + (e?.message || e));
  } finally {
    saving.value = false;
  }
}

async function runWorkflow() {
  if (!props.novelId || !selectedSkill.value) return;
  running.value = true;
  workflowOutput.value = null;
  let inputs = {};
  try {
    if (formAction.inputsText.trim()) inputs = JSON.parse(formAction.inputsText);
  } catch {
    alert("inputs 不是合法 JSON");
    running.value = false;
    return;
  }
  try {
    const out = await StoryApi.runWorkflow(props.novelId, {
      pack_id: activePack.value.id,
      skill_id: selectedSkill.value,
      action: formAction.action || "run",
      inputs,
      artifact_paths: formAction.artifactPaths,
    });
    workflowOutput.value = out;
    await loadArtifacts();
  } catch (e) {
    alert("Workflow 执行失败：" + (e?.message || e));
  } finally {
    running.value = false;
  }
}

watch(
  () => props.novelId,
  () => {
    selected.value = null;
    workflowOutput.value = null;
    loadArtifacts();
  }
);

onMounted(() => {
  refreshAll();
});
</script>

<style scoped>
.story {
  display: flex;
  flex-direction: column;
  gap: 12px;
  height: 100%;
  min-height: 0;
}
.story__header { flex: 0 0 auto; }
.pack-info { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 4px; }
.pack-pill {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
}

.story__body {
  display: grid;
  grid-template-columns: 280px 1fr 340px;
  gap: 12px;
  flex: 1 1 auto;
  min-height: 0;
}
.story__tree, .story__skills { padding: 8px; overflow: auto; }
.story__editor { padding: 0; display: flex; flex-direction: column; min-height: 0; }

.tree-head, .skills-head {
  display: flex; justify-content: space-between; align-items: center;
  padding: 4px 8px 8px;
  border-bottom: 1px solid var(--border);
}
.tree-empty, .editor-empty { padding: 24px; text-align: center; }

.tree { list-style: none; padding: 0; margin: 8px 0 0; }
.tree__group { margin-bottom: 10px; }
.tree__group-head {
  display: flex; align-items: center; gap: 6px;
  font-size: 12px; padding: 4px 6px; color: var(--muted);
}
.tree__icon { font-size: 14px; }
.tree__group-name { font-weight: 600; color: var(--text); }
.tree__count { margin-left: auto; }
.tree__children { list-style: none; padding: 0; margin: 0; }
.tree__item {
  display: flex; align-items: center; gap: 6px;
  padding: 4px 8px; border-radius: 6px; cursor: pointer;
  font-size: 13px;
}
.tree__item:hover { background: var(--bg-soft); }
.tree__item--active { background: var(--accent-bg); color: var(--accent-fg); }
.tree__name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tree__kind {
  font-size: 10px; padding: 1px 6px; border-radius: 4px;
  background: var(--bg-soft); color: var(--muted);
}
.kind-setting { color: #5b8def; }
.kind-outline { color: #f0a14b; }
.kind-chapter { color: #54b88a; }
.kind-tracking { color: #c678d6; }
.tree__version { font-size: 10px; }

.editor-head {
  display: flex; justify-content: space-between; align-items: flex-start;
  padding: 8px 12px; border-bottom: 1px solid var(--border);
}
.editor-head__path { display: flex; flex-direction: column; gap: 4px; font-size: 13px; }
.editor-meta {
  display: grid; grid-template-columns: 1fr 160px; gap: 8px;
  padding: 8px 12px; border-bottom: 1px solid var(--border);
}
.editor-meta label { display: flex; flex-direction: column; gap: 2px; font-size: 12px; }
.editor-meta input, .editor-meta select {
  background: var(--bg); color: var(--text); border: 1px solid var(--border);
  border-radius: 4px; padding: 4px 6px; font-size: 13px;
}
.editor-body {
  flex: 1; border: 0; outline: none; resize: none;
  background: var(--bg); color: var(--text);
  font-family: ui-monospace, "Cascadia Code", "Consolas", monospace;
  font-size: 13px; line-height: 1.6;
  padding: 12px;
}

.skill-btn {
  display: block; width: 100%; text-align: left;
  background: var(--bg-soft); border: 1px solid var(--border);
  border-radius: 6px; padding: 8px 10px; margin-top: 8px; cursor: pointer;
}
.skill-btn:hover { background: var(--bg); }
.skill-btn--active { border-color: var(--accent-fg); }
.skill-btn__name { font-weight: 600; }
.skill-btn__id { font-size: 11px; }
.skill-btn__refs { font-size: 11px; margin-top: 2px; }

.skill-form {
  margin-top: 12px; display: flex; flex-direction: column; gap: 8px;
  padding-top: 12px; border-top: 1px solid var(--border);
}
.skill-form label { display: flex; flex-direction: column; gap: 2px; font-size: 12px; }
.skill-form input, .skill-form select, .skill-form textarea {
  background: var(--bg); color: var(--text); border: 1px solid var(--border);
  border-radius: 4px; padding: 4px 6px; font-size: 12px;
  font-family: inherit;
}

.workflow-output {
  margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--border);
  font-size: 12px;
}
.workflow-output__head {
  display: flex; justify-content: space-between; align-items: center;
  margin-bottom: 6px;
}
.workflow-output__summary {
  background: var(--bg-soft); padding: 8px; border-radius: 4px;
  white-space: pre-wrap; max-height: 200px; overflow: auto;
}
.workflow-output__arts ul { margin: 4px 0 0; padding-left: 18px; }
.workflow-output__arts code { font-size: 11px; }

.create-card { padding: 12px; }
.form-row { display: grid; gap: 8px; }
.form-row--2 { grid-template-columns: 1fr 1fr; }
.form-row--3 { grid-template-columns: 2fr 1fr 1fr; }
.form-row label, .block { display: flex; flex-direction: column; gap: 4px; font-size: 12px; }
.form-row input, .form-row select, .form-row textarea, .block textarea, .block input {
  background: var(--bg); color: var(--text); border: 1px solid var(--border);
  border-radius: 4px; padding: 6px 8px; font-size: 13px; font-family: inherit;
}
.form-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 8px; }
.btn--block { width: 100%; }

@media (max-width: 1100px) {
  .story__body { grid-template-columns: 220px 1fr 280px; }
}
</style>
