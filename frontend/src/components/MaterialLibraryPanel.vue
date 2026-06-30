<template>
  <div class="mlib">
    <!-- ============================== Toolbar ============================== -->
    <div class="mlib__toolbar">
      <label>
        <span>小说</span>
        <select v-model="selectedNovelId" :disabled="loadingNovels">
          <option :value="null" disabled>— 选择 —</option>
          <option v-for="n in novels" :key="n.id" :value="n.id">
            {{ n.title }}
          </option>
        </select>
      </label>
      <label>
        <span>提取任务</span>
        <select v-model="selectedJobId" :disabled="!jobs.length">
          <option :value="null">— 任意 —</option>
          <option v-for="j in jobs" :key="j.id" :value="j.id">
            #{{ j.id }} {{ j.job_name || "未命名" }} · {{ statusLabel(j.status) }}
          </option>
        </select>
      </label>
      <label>
        <span>检索</span>
        <input
          v-model="searchText"
          type="text"
          placeholder="按标题或路径过滤"
          style="min-width: 180px;"
        />
      </label>
      <div style="flex: 1;"></div>
      <button class="btn btn--ghost btn--sm" :disabled="loadingMats" @click="loadMaterials">
        {{ loadingMats ? "加载中…" : "↻ 刷新" }}
      </button>
      <button
        class="btn btn--ghost btn--sm"
        :disabled="!currentMaterial"
        @click="copyContent"
      >
        📋 复制
      </button>
      <button
        class="btn btn--primary btn--sm"
        :disabled="!currentMaterial || !dirty || saving"
        @click="saveCurrent"
      >
        {{ saving ? "保存中…" : dirty ? "💾 保存（Ctrl+S）" : "✓ 已保存" }}
      </button>
    </div>

    <!-- ============================== Body: 3 columns ============================== -->
    <div class="mlib__body">
      <!-- 左：素材树 -->
      <aside class="mlib__tree">
        <header class="mlib__tree-head">
          <strong>素材</strong>
          <span class="muted">{{ filteredMaterials.length }} / {{ materials.length }}</span>
          <div style="display: flex; gap: 4px;">
            <button
              class="btn btn--ghost btn--xs"
              type="button"
              @click="expandAll()"
              title="全展开"
            >▾</button>
            <button
              class="btn btn--ghost btn--xs"
              type="button"
              @click="collapseAll()"
              title="全收起"
            >▸</button>
          </div>
        </header>
        <div v-if="!filteredMaterials.length" class="empty">
          <p v-if="!selectedNovelId">请先选择小说</p>
          <p v-else>暂无素材，请先在「提取模块」跑一个任务</p>
        </div>
        <ul v-else class="mlib__tree-root">
          <li
            v-for="cat in groupedMaterials"
            :key="cat.name"
            class="mlib__cat"
            :class="{ 'mlib__cat--open': openCats[cat.name] }"
          >
            <button class="mlib__cat-head" @click="toggleCat(cat.name)">
              <span class="mlib__caret">{{ openCats[cat.name] ? "▾" : "▸" }}</span>
              <span class="mlib__cat-name">{{ cat.name }}</span>
              <span class="muted">{{ cat.files.length }}</span>
            </button>
            <ul v-if="openCats[cat.name]" class="mlib__cat-files">
              <li
                v-for="m in cat.files"
                :key="`${m.job_id}-${m.rel_path}`"
                class="mlib__file"
                :class="{ 'mlib__file--active': currentMaterial && currentMaterial.job_id === m.job_id && currentMaterial.rel_path === m.rel_path }"
                @click="selectMaterial(m)"
              >
                <span class="dot"></span>
                <span class="label" v-html="highlightMatch(m.title)"></span>
                <span class="badge">#{{ m.job_id }}</span>
                <span class="badge">{{ m.char_count }} 字</span>
              </li>
            </ul>
          </li>
        </ul>
      </aside>

      <!-- 中：编辑器 + 预览 -->
      <section class="mlib__editor" v-if="currentMaterial">
        <header class="mlib__editor-head">
          <div style="display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1;">
            <div style="font-weight: 600; color: var(--text); font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
              {{ currentMaterial.title }}
            </div>
            <div class="muted" style="font-size: 11px;">{{ currentMaterial.rel_path }}</div>
          </div>
          <div class="mlib__tabs">
            <button
              v-for="m in ['edit', 'preview', 'split']"
              :key="m"
              class="mlib__tab"
              :class="{ 'mlib__tab--active': viewMode === m }"
              @click="viewMode = m"
            >
              {{ m === 'edit' ? '✎ 编辑' : m === 'preview' ? '👁 预览' : '⇆ 分屏' }}
            </button>
          </div>
        </header>

        <!-- 工具条 -->
        <div class="mlib__fmt">
          <button class="mlib__fmt-btn" type="button" @click="wrap('**', '**')" title="加粗">B</button>
          <button class="mlib__fmt-btn" type="button" @click="wrap('*', '*')" title="斜体"><i>I</i></button>
          <span class="mlib__sep"></span>
          <button class="mlib__fmt-btn" type="button" @click="prefixLine('# ')" title="H1">H1</button>
          <button class="mlib__fmt-btn" type="button" @click="prefixLine('## ')" title="H2">H2</button>
          <button class="mlib__fmt-btn" type="button" @click="prefixLine('### ')" title="H3">H3</button>
          <span class="mlib__sep"></span>
          <button class="mlib__fmt-btn" type="button" @click="prefixLine('- ')" title="无序列表">• 列表</button>
          <button class="mlib__fmt-btn" type="button" @click="prefixLine('1. ')" title="有序列表">1. 列表</button>
          <button class="mlib__fmt-btn" type="button" @click="prefixLine('> ')" title="引用">❝ 引用</button>
          <span class="mlib__sep"></span>
          <button class="mlib__fmt-btn" type="button" @click="insertTable" title="表格">▦ 表格</button>
          <button class="mlib__fmt-btn" type="button" @click="insertCodeBlock" title="代码块">⌗ 代码</button>
          <span class="mlib__sep"></span>
          <button class="mlib__fmt-btn" type="button" @click="insertLink" title="链接">🔗 链接</button>
          <span style="flex: 1;"></span>
          <span class="muted" style="font-size: 11px;">
            {{ editor.length }} 字
            <span v-if="dirty" style="color: var(--warn); margin-left: 8px;">●未保存</span>
          </span>
        </div>

        <!-- 编辑 / 预览 / 分屏 -->
        <div class="mlib__panes" :class="`mlib__panes--${viewMode}`">
          <textarea
            v-if="viewMode === 'edit' || viewMode === 'split'"
            ref="editorEl"
            v-model="editor"
            class="mlib__textarea"
            spellcheck="false"
            @keydown.ctrl.s.prevent="saveCurrent"
            @keydown.meta.s.prevent="saveCurrent"
            @scroll="onEditorScroll"
          ></textarea>
          <div
            v-if="viewMode === 'preview' || viewMode === 'split'"
            ref="previewEl"
            class="mlib__preview"
            v-html="renderedHtml"
            @scroll="onPreviewScroll"
          ></div>
        </div>
      </section>

      <section v-else class="mlib__editor mlib__editor--empty">
        <div class="empty" style="padding: 60px 20px;">
          <p v-if="!selectedNovelId">从左侧选择一本小说开始浏览素材。</p>
          <p v-else-if="!filteredMaterials.length">该小说暂无可浏览的素材。</p>
          <p v-else>从左侧选择一份素材开始编辑。</p>
        </div>
      </section>

      <!-- 右：元信息 -->
      <aside class="mlib__meta" v-if="currentMaterial">
        <header class="mlib__meta-head"><strong>元信息</strong></header>
        <dl class="kv">
          <dt>分类</dt><dd>{{ currentMaterial.category }}</dd>
          <dt>相对路径</dt><dd style="word-break: break-all;">{{ currentMaterial.rel_path }}</dd>
          <dt>字数</dt><dd>{{ currentMaterial.char_count }}</dd>
          <dt>创建</dt><dd>{{ formatDate(currentMaterial.created_at) }}</dd>
          <dt>更新</dt><dd>{{ formatDate(currentMaterial.updated_at) }}</dd>
          <dt>任务</dt><dd>#{{ currentMaterial.job_id }}</dd>
          <dt>阶段</dt><dd>{{ currentMaterial.phase }}</dd>
        </dl>

        <div v-if="frontMatter" class="mlib__meta-block">
          <h4>YAML 头部</h4>
          <pre class="code">{{ frontMatter }}</pre>
        </div>

        <div class="mlib__meta-block">
          <h4>所在技能</h4>
          <ul class="mlib__linked">
            <li v-for="s in linkedSkills" :key="s.id">{{ s }}</li>
            <li v-if="!linkedSkills.length" class="muted">未在任何 Skill 默认加载列表</li>
          </ul>
        </div>

        <div class="mlib__meta-block">
          <h4>统计</h4>
          <div class="mlib__stat">
            <span class="muted">行数</span><strong>{{ lineCount }}</strong>
          </div>
          <div class="mlib__stat">
            <span class="muted">标题</span><strong>{{ headingCount }}</strong>
          </div>
          <div class="mlib__stat">
            <span class="muted">段落</span><strong>{{ paragraphCount }}</strong>
          </div>
        </div>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { ExtractionApi, NovelsApi } from "../api/client.js";

const novels = ref([]);
const jobs = ref([]);
const materials = ref([]);
const selectedNovelId = ref(null);
const selectedJobId = ref(null);
const searchText = ref("");
const openCats = ref({});
const currentMaterial = ref(null);
const editor = ref("");
const viewMode = ref("split");
const saving = ref(false);
const loadingNovels = ref(false);
const loadingMats = ref(false);
const toasts = ref([]);
const lastSaved = ref("");

const editorEl = ref(null);
const previewEl = ref(null);
const isSyncingScroll = ref(false);

// 简单 markdown 渲染（与后端 md_renderer 输出对齐）
const renderedHtml = computed(() => renderMarkdown(editor.value));

const dirty = computed(() => {
  if (!currentMaterial.value) return false;
  return editor.value !== (currentMaterial.value._original || "");
});

const frontMatter = computed(() => {
  if (!editor.value.startsWith("---")) return "";
  const end = editor.value.indexOf("\n---", 3);
  if (end < 0) return "";
  return editor.value.slice(0, end + 4).trim();
});

const filteredMaterials = computed(() => {
  const kw = searchText.value.trim().toLowerCase();
  return materials.value.filter((m) => {
    if (selectedJobId.value && m.job_id !== selectedJobId.value) return false;
    if (!kw) return true;
    return (
      m.title.toLowerCase().includes(kw) ||
      m.rel_path.toLowerCase().includes(kw) ||
      (m.category || "").toLowerCase().includes(kw)
    );
  });
});

const groupedMaterials = computed(() => {
  const map = new Map();
  for (const m of filteredMaterials.value) {
    if (!map.has(m.category)) map.set(m.category, []);
    map.get(m.category).push(m);
  }
  return Array.from(map.entries()).map(([name, files]) => ({
    name,
    files: files.slice().sort((a, b) => a.rel_path.localeCompare(b.rel_path)),
  }));
});

const lineCount = computed(() => (editor.value ? editor.value.split("\n").length : 0));
const headingCount = computed(() => (editor.value.match(/^#{1,6}\s+/gm) || []).length);
const paragraphCount = computed(() => editor.value.split(/\n{2,}/).filter((s) => s.trim()).length);

const linkedSkills = computed(() => {
  if (!currentMaterial.value) return [];
  const path = currentMaterial.value.rel_path;
  const map = {
    "0_全局概览/核心梗概与主题.md": ["canon_continue", "au_fanfic", "story_remix", "fusion_creation"],
    "0_全局概览/三幕节拍表.md": ["canon_continue", "story_remix"],
    "0_全局概览/主角弧光轨迹.md": ["canon_continue", "story_remix"],
    "1_角色/主角.md": ["canon_continue", "au_fanfic", "story_remix", "fusion_creation"],
    "1_角色/重要配角.md": ["canon_continue", "au_fanfic", "story_remix"],
    "1_角色/关系模式库.md": ["canon_continue", "au_fanfic", "fusion_creation", "story_remix"],
    "2_世界观/核心设定与规则.md": ["au_fanfic", "fusion_creation"],
    "3_情节库/伏笔与回收记录.md": ["canon_continue", "story_remix"],
    "4_技法库/语言质地样本.md": ["canon_continue", "content_enrich", "technique_reference"],
    "4_技法库/高光场景索引.md": ["au_fanfic", "content_enrich", "technique_reference"],
    "5_分卷内容/分卷摘要与功能.md": ["canon_continue", "content_enrich"],
  };
  return map[path] || [];
});

// ---------------------------------------------------------------------------
// 加载
// ---------------------------------------------------------------------------
async function loadNovels() {
  loadingNovels.value = true;
  try {
    novels.value = (await NovelsApi.list()) || [];
    if (!selectedNovelId.value && novels.value.length) {
      selectedNovelId.value = novels.value[0].id;
    }
  } catch (e) {
    pushToast("error", "加载小说失败：" + e.message);
  } finally {
    loadingNovels.value = false;
  }
}

async function loadJobs() {
  if (!selectedNovelId.value) {
    jobs.value = [];
    return;
  }
  try {
    jobs.value = (await ExtractionApi.listJobs({ novelId: selectedNovelId.value, limit: 20 })) || [];
    if (selectedJobId.value && !jobs.value.some((j) => j.id === selectedJobId.value)) {
      selectedJobId.value = null;
    }
  } catch (e) {
    pushToast("error", "加载任务失败：" + e.message);
  }
}

async function loadMaterials() {
  if (!selectedNovelId.value) {
    materials.value = [];
    currentMaterial.value = null;
    return;
  }
  loadingMats.value = true;
  try {
    materials.value = (await ExtractionApi.listMaterials({
      novelId: selectedNovelId.value,
      jobId: selectedJobId.value,
    })) || [];
    // 默认展开所有分类
    openCats.value = {};
    for (const m of materials.value) {
      openCats.value[m.category] = true;
    }
    if (currentMaterial.value && !materials.value.some((m) => m.rel_path === currentMaterial.value.rel_path && m.job_id === currentMaterial.value.job_id)) {
      currentMaterial.value = null;
    }
    if (!currentMaterial.value && materials.value.length) {
      selectMaterial(materials.value[0]);
    }
  } catch (e) {
    pushToast("error", "加载素材失败：" + e.message);
  } finally {
    loadingMats.value = false;
  }
}

async function selectMaterial(m) {
  if (currentMaterial.value && dirty.value) {
    if (!confirm("当前文件有未保存的修改，是否丢弃？")) return;
  }
  currentMaterial.value = m;
  try {
    const data = await ExtractionApi.readMaterial({
      novelId: m.novel_id,
      relPath: m.rel_path,
      jobId: m.job_id,
    });
    editor.value = data.content || "";
    currentMaterial.value._original = editor.value;
    lastSaved.value = editor.value;
    await nextTick();
    if (editorEl.value) editorEl.value.scrollTop = 0;
  } catch (e) {
    pushToast("error", "读取素材失败：" + e.message);
  }
}

async function saveCurrent() {
  if (!currentMaterial.value || saving.value) return;
  saving.value = true;
  try {
    const updated = await ExtractionApi.updateMaterial({
      novelId: currentMaterial.value.novel_id,
      relPath: currentMaterial.value.rel_path,
      jobId: currentMaterial.value.job_id,
      content: editor.value,
    });
    currentMaterial.value._original = editor.value;
    lastSaved.value = editor.value;
    // 同步元信息
    currentMaterial.value.char_count = updated.char_count;
    currentMaterial.value.updated_at = updated.updated_at;
    // 同步列表中的 char_count
    const idx = materials.value.findIndex(
      (m) => m.rel_path === updated.rel_path && m.job_id === updated.job_id
    );
    if (idx >= 0) materials.value[idx] = { ...materials.value[idx], ...updated };
    pushToast("success", `已保存「${updated.title}」`);
  } catch (e) {
    pushToast("error", "保存失败：" + e.message);
  } finally {
    saving.value = false;
  }
}

async function copyContent() {
  if (!editor.value) return;
  try {
    await navigator.clipboard.writeText(editor.value);
    pushToast("success", "已复制到剪贴板");
  } catch (e) {
    pushToast("error", "复制失败：" + e.message);
  }
}

// ---------------------------------------------------------------------------
// 工具栏操作
// ---------------------------------------------------------------------------
function wrap(before, after) {
  if (!editorEl.value) return;
  const ta = editorEl.value;
  const start = ta.selectionStart;
  const end = ta.selectionEnd;
  const selected = editor.value.slice(start, end);
  const replacement = `${before}${selected || "文字"}${after}`;
  editor.value = editor.value.slice(0, start) + replacement + editor.value.slice(end);
  nextTick(() => {
    ta.focus();
    ta.setSelectionRange(start + before.length, start + before.length + (selected || "文字").length);
  });
}

function prefixLine(prefix) {
  if (!editorEl.value) return;
  const ta = editorEl.value;
  const start = ta.selectionStart;
  // 找到当前行起始
  const before = editor.value.slice(0, start);
  const lineStart = before.lastIndexOf("\n") + 1;
  const lineEndIdx = editor.value.indexOf("\n", start);
  const lineEnd = lineEndIdx === -1 ? editor.value.length : lineEndIdx;
  const line = editor.value.slice(lineStart, lineEnd);
  let newLine;
  if (line.startsWith(prefix)) {
    newLine = line.slice(prefix.length);
  } else {
    newLine = prefix + line;
  }
  editor.value = editor.value.slice(0, lineStart) + newLine + editor.value.slice(lineEnd);
  nextTick(() => {
    ta.focus();
    ta.setSelectionRange(lineStart, lineStart + newLine.length);
  });
}

function insertTable() {
  const sample = [
    "| 列 1 | 列 2 | 列 3 |",
    "| --- | --- | --- |",
    "|   |   |   |",
  ].join("\n");
  insertAtCursor(sample);
}

function insertCodeBlock() {
  insertAtCursor("\n```python\n# code\n```\n");
}

function insertLink() {
  const url = prompt("输入链接 URL：", "https://");
  if (!url) return;
  insertAtCursor(`[文字](${url})`);
}

function insertAtCursor(text) {
  if (!editorEl.value) {
    editor.value += text;
    return;
  }
  const ta = editorEl.value;
  const start = ta.selectionStart;
  editor.value = editor.value.slice(0, start) + text + editor.value.slice(start);
  nextTick(() => {
    ta.focus();
    ta.setSelectionRange(start + text.length, start + text.length);
  });
}

function toggleCat(name) {
  openCats.value[name] = !openCats.value[name];
}

function expandAll() {
  for (const c of groupedMaterials.value) {
    openCats.value[c.name] = true;
  }
}

function collapseAll() {
  for (const c of groupedMaterials.value) {
    openCats.value[c.name] = false;
  }
}

// 滚动同步
function onEditorScroll() {
  if (isSyncingScroll.value || viewMode.value !== "split" || !previewEl.value) return;
  isSyncingScroll.value = true;
  const ta = editorEl.value;
  const ratio = ta.scrollTop / Math.max(1, ta.scrollHeight - ta.clientHeight);
  previewEl.value.scrollTop = ratio * (previewEl.value.scrollHeight - previewEl.value.clientHeight);
  requestAnimationFrame(() => (isSyncingScroll.value = false));
}
function onPreviewScroll() {
  if (isSyncingScroll.value || viewMode.value !== "split" || !editorEl.value) return;
  isSyncingScroll.value = true;
  const ratio = previewEl.value.scrollTop / Math.max(1, previewEl.value.scrollHeight - previewEl.value.clientHeight);
  editorEl.value.scrollTop = ratio * (editorEl.value.scrollHeight - editorEl.value.clientHeight);
  requestAnimationFrame(() => (isSyncingScroll.value = false));
}

// 离开前确认
function beforeUnload(e) {
  if (dirty.value) {
    e.preventDefault();
    e.returnValue = "";
  }
}
window.addEventListener("beforeunload", beforeUnload);

// ---------------------------------------------------------------------------
// 工具
// ---------------------------------------------------------------------------
function statusLabel(s) {
  const map = {
    pending: "排队",
    chunking: "切分中",
    extracting: "抽取中",
    aggregating: "聚合中",
    writing: "渲染中",
    done: "完成",
    failed: "失败",
    cancelled: "已取消",
  };
  return map[s] || s;
}
function formatDate(s) {
  if (!s) return "—";
  return s.replace("T", " ").replace("Z", "").slice(0, 19);
}
function pushToast(kind, message) {
  const id = Date.now() + Math.random();
  toasts.value.push({ id, kind, message });
  setTimeout(() => {
    toasts.value = toasts.value.filter((t) => t.id !== id);
  }, 3000);
}

// Markdown 渲染
function escapeHtml(s) {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function highlightMatch(text) {
  const kw = (searchText.value || "").trim();
  if (!kw) return escapeHtml(text);
  try {
    const re = new RegExp(
      kw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"),
      "gi"
    );
    return escapeHtml(text).replace(re, (m) => `<mark>${m}</mark>`);
  } catch {
    return escapeHtml(text);
  }
}

function renderMarkdown(src) {
  if (!src) return "";
  let text = src;

  // 提取并去除 YAML 头
  let fm = "";
  if (text.startsWith("---")) {
    const end = text.indexOf("\n---", 3);
    if (end >= 0) {
      fm = text.slice(0, end + 4);
      text = text.slice(end + 4);
    }
  }

  // 标题
  text = text.replace(/^######\s+(.*)$/gm, "<h6>$1</h6>");
  text = text.replace(/^#####\s+(.*)$/gm, "<h5>$1</h5>");
  text = text.replace(/^####\s+(.*)$/gm, "<h4>$1</h4>");
  text = text.replace(/^###\s+(.*)$/gm, "<h3>$1</h3>");
  text = text.replace(/^##\s+(.*)$/gm, "<h2>$1</h2>");
  text = text.replace(/^#\s+(.*)$/gm, "<h1>$1</h1>");

  // 引用
  text = text.replace(/^>\s+(.*)$/gm, "<blockquote>$1</blockquote>");

  // 水平线
  text = text.replace(/^---+$/gm, "<hr>");

  // 表格（简单版）
  text = text.replace(
    /^(\|.+\|)\n(\|[\s\-:|]+\|)\n((?:\|.+\|\n?)+)/gm,
    (_, head, sep, body) => {
      const splitRow = (r) =>
        r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const heads = splitRow(head).map((c) => `<th>${c}</th>`).join("");
      const rows = body
        .trim()
        .split("\n")
        .map((r) => splitRow(r).map((c) => `<td>${c}</td>`).join(""))
        .map((r) => `<tr>${r}</tr>`)
        .join("");
      return `<table><thead><tr>${heads}</tr></thead><tbody>${rows}</tbody></table>`;
    }
  );

  // 代码块
  text = text.replace(/```([a-zA-Z]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    return `<pre><code class="lang-${lang || "text"}">${escapeHtml(code)}</code></pre>`;
  });

  // 链接 / 图片
  text = text.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, '<img alt="$1" src="$2">');
  text = text.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>');

  // 行内代码
  text = text.replace(/`([^`]+)`/g, "<code>$1</code>");

  // 粗体 / 斜体
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>");

  // 列表
  text = text.replace(/^(?:- |\* )(.*)$/gm, "<ul><li>$1</li></ul>");
  text = text.replace(/^(\d+)\.\s+(.*)$/gm, "<ol><li>$2</li></ol>");
  // 合并相邻 ul/ol
  text = text.replace(/<\/ul>\n<ul>/g, "");
  text = text.replace(/<\/ol>\n<ol>/g, "");

  // 段落：将空行分隔的块包成 <p>
  const blocks = text.split(/\n{2,}/);
  text = blocks
    .map((b) => {
      const trimmed = b.trim();
      if (!trimmed) return "";
      if (/^<(h\d|ul|ol|table|blockquote|pre|hr)/.test(trimmed)) return trimmed;
      return `<p>${trimmed.replace(/\n/g, "<br>")}</p>`;
    })
    .join("\n");

  const fmHtml = fm
    ? `<div class="md-fm"><pre>${escapeHtml(fm)}</pre></div>`
    : "";
  return `${fmHtml}${text}`;
}

// 监听
watch(selectedNovelId, async () => {
  await loadJobs();
  await loadMaterials();
});
watch(selectedJobId, () => loadMaterials());

// 由父组件（App.vue）触发：定位到指定小说 / 任务
async function openFor({ novelId, jobId } = {}) {
  if (novelId != null) selectedNovelId.value = novelId;
  // 等待 novels/jobs 加载好
  await nextTick();
  await loadJobs();
  if (jobId != null) selectedJobId.value = jobId;
  await nextTick();
  await loadMaterials();
}

defineExpose({ openFor });

onMounted(async () => {
  await loadNovels();
  await loadJobs();
  await loadMaterials();
});
</script>

<style scoped>
.mlib {
  display: flex;
  flex-direction: column;
  gap: 12px;
  height: 100%;
  min-height: 0;
}
.mlib__toolbar {
  display: flex;
  align-items: end;
  gap: 10px;
  flex-wrap: wrap;
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 14px;
}
.mlib__toolbar label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11px;
  color: var(--muted);
}
.mlib__toolbar select,
.mlib__toolbar input {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 6px;
  padding: 5px 8px;
  font-size: 12.5px;
  outline: none;
  font-family: inherit;
}
.mlib__toolbar select:focus,
.mlib__toolbar input:focus { border-color: var(--accent); }

.mlib__body {
  display: grid;
  grid-template-columns: 280px 1fr 260px;
  gap: 10px;
  min-height: 0;
  flex: 1;
}

/* tree */
.mlib__tree {
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow-y: auto;
  min-height: 0;
}
.mlib__tree-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  border-bottom: 1px solid var(--border-faint);
  font-size: 12px;
  color: var(--muted);
}
.mlib__tree-head strong { color: var(--text); font-size: 13px; }
.mlib__tree-root { list-style: none; margin: 0; padding: 4px 0 12px; }
.mlib__cat-head {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  background: transparent;
  border: none;
  color: var(--text);
  cursor: pointer;
  font: inherit;
  font-size: 12.5px;
  text-align: left;
}
.mlib__cat-head:hover { background: var(--bg-soft); }
.mlib__caret { color: var(--muted-2); font-size: 10px; width: 12px; }
.mlib__cat-name { flex: 1; font-weight: 600; }
.mlib__cat-files { list-style: none; margin: 0; padding: 0 0 4px; }
.mlib__file {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 12px 4px 28px;
  font-size: 12px;
  color: var(--muted);
  cursor: pointer;
}
.mlib__file:hover { background: var(--bg-soft); color: var(--text); }
.mlib__file--active {
  background: var(--accent-soft);
  color: var(--accent-fg);
}
.mlib__file .dot {
  width: 4px; height: 4px; border-radius: 999px; background: var(--muted-2);
}
.mlib__file--active .dot { background: var(--accent); }
.mlib__file .label {
  flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.mlib__file .label :deep(mark) {
  background: var(--accent-soft);
  color: var(--accent-fg);
  border-radius: 2px;
  padding: 0 1px;
}
.mlib__file .badge {
  font-size: 10px; padding: 1px 5px; border-radius: 3px;
  background: var(--bg-soft); color: var(--muted-2);
}
.mlib__file--active .badge { background: var(--accent-soft); color: var(--accent-fg); }

/* editor */
.mlib__editor {
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 10px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}
.mlib__editor--empty { align-items: center; justify-content: center; }
.mlib__editor-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border-faint);
  min-height: 50px;
}
.mlib__tabs {
  display: flex;
  gap: 2px;
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 2px;
}
.mlib__tab {
  background: transparent;
  border: none;
  color: var(--muted);
  padding: 4px 10px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 12px;
  font-family: inherit;
}
.mlib__tab--active {
  background: var(--accent-soft);
  color: var(--accent-fg);
}

.mlib__fmt {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 12px;
  border-bottom: 1px solid var(--border-faint);
  background: var(--bg-elev);
}
.mlib__fmt-btn {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  padding: 2px 8px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 11.5px;
  font-family: inherit;
  min-width: 26px;
}
.mlib__fmt-btn:hover { background: var(--bg-hover); border-color: var(--border-strong); }
.mlib__sep {
  width: 1px;
  background: var(--border);
  height: 16px;
  margin: 0 4px;
}

.mlib__panes {
  display: grid;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.mlib__panes--edit { grid-template-columns: 1fr; }
.mlib__panes--preview { grid-template-columns: 1fr; }
.mlib__panes--split { grid-template-columns: 1fr 1fr; }
.mlib__textarea {
  background: var(--bg);
  color: var(--text);
  border: none;
  outline: none;
  padding: 14px 18px;
  font-family: "JetBrains Mono", "Cascadia Code", ui-monospace, SFMono-Regular, monospace;
  font-size: 13px;
  line-height: 1.65;
  resize: none;
  min-height: 0;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
.mlib__panes--split .mlib__textarea { border-right: 1px solid var(--border-faint); }
.mlib__preview {
  background: var(--bg);
  color: var(--text);
  padding: 14px 18px;
  font-size: 13.5px;
  line-height: 1.7;
  overflow: auto;
  min-height: 0;
}
.mlib__preview :deep(h1),
.mlib__preview :deep(h2),
.mlib__preview :deep(h3),
.mlib__preview :deep(h4) {
  color: var(--text);
  font-weight: 600;
  margin: 1em 0 0.4em;
  border-bottom: 1px solid var(--border-faint);
  padding-bottom: 4px;
}
.mlib__preview :deep(h1) { font-size: 22px; }
.mlib__preview :deep(h2) { font-size: 18px; }
.mlib__preview :deep(h3) { font-size: 15px; }
.mlib__preview :deep(h4) { font-size: 14px; border-bottom: none; }
.mlib__preview :deep(p) { margin: 0.4em 0; }
.mlib__preview :deep(ul),
.mlib__preview :deep(ol) { margin: 0.4em 0; padding-left: 22px; }
.mlib__preview :deep(li) { margin: 2px 0; }
.mlib__preview :deep(blockquote) {
  border-left: 3px solid var(--accent);
  background: var(--bg-soft);
  padding: 6px 12px;
  margin: 0.4em 0;
  color: var(--muted);
  border-radius: 0 6px 6px 0;
}
.mlib__preview :deep(code) {
  background: var(--code-bg);
  color: var(--code);
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12.5px;
  font-family: "JetBrains Mono", ui-monospace, monospace;
}
.mlib__preview :deep(pre) {
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 10px 12px;
  overflow: auto;
}
.mlib__preview :deep(pre code) {
  background: transparent;
  color: var(--text);
  padding: 0;
}
.mlib__preview :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin: 0.6em 0;
  font-size: 12.5px;
}
.mlib__preview :deep(th),
.mlib__preview :deep(td) {
  border: 1px solid var(--border);
  padding: 6px 10px;
  text-align: left;
}
.mlib__preview :deep(th) {
  background: var(--bg-soft);
  color: var(--text);
  font-weight: 600;
}
.mlib__preview :deep(a) { color: var(--accent-fg); text-decoration: underline; }
.mlib__preview :deep(hr) { border: 0; border-top: 1px solid var(--border); margin: 1em 0; }
.mlib__preview :deep(img) { max-width: 100%; border-radius: 6px; }
.mlib__preview :deep(.md-fm) {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px 12px;
  margin-bottom: 12px;
  font-size: 11.5px;
}
.mlib__preview :deep(.md-fm pre) {
  border: none;
  padding: 0;
  margin: 0;
  background: transparent;
  white-space: pre-wrap;
  color: var(--muted);
}

/* meta */
.mlib__meta {
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow-y: auto;
  min-height: 0;
}
.mlib__meta-head {
  padding: 10px 12px;
  border-bottom: 1px solid var(--border-faint);
  font-size: 12px;
  color: var(--muted);
}
.mlib__meta-head strong { color: var(--text); font-size: 13px; }
.mlib__meta .kv {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-faint);
  font-size: 12px;
  row-gap: 6px;
}
.mlib__meta-block {
  padding: 10px 14px;
  border-bottom: 1px solid var(--border-faint);
}
.mlib__meta-block h4 {
  margin: 0 0 6px;
  font-size: 11.5px;
  color: var(--muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  font-weight: 500;
}
.mlib__meta-block .code {
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 8px;
  font-size: 11px;
  color: var(--muted);
  font-family: "JetBrains Mono", ui-monospace, monospace;
  white-space: pre-wrap;
  max-height: 100px;
  overflow: auto;
}
.mlib__linked {
  list-style: none;
  margin: 0;
  padding: 0;
  font-size: 12px;
  color: var(--accent-fg);
}
.mlib__linked li { padding: 2px 0; }
.mlib__linked li.muted { color: var(--muted-2); }
.mlib__stat {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  padding: 2px 0;
}

.empty {
  padding: 30px 16px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}
.muted { color: var(--muted); }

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
.toast[data-kind="success"] { border-color: rgba(16, 185, 129, 0.4); }
.toast[data-kind="error"] { border-color: rgba(244, 63, 94, 0.4); color: var(--err); }
</style>
