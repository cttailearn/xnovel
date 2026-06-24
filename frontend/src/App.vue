<template>
  <div class="app-shell">
    <!-- ============================== Top bar ============================== -->
    <header class="topbar">
      <div class="topbar__left">
        <div class="topbar__title">
          <span style="color: var(--accent-fg); font-weight: 700;">xnovel</span>
          <span class="chev">›</span>
          <span>{{ projectLabel }}</span>
        </div>
      </div>

      <nav class="topbar__tabs">
        <button
          v-for="t in tabs"
          :key="t.id"
          type="button"
          class="tab"
          :class="{ 'tab--active': activeTab === t.id }"
          @click="activeTab = t.id"
        >
          <span>{{ t.icon }}</span>
          <span>{{ t.label }}</span>
        </button>
      </nav>

      <div class="topbar__right">
        <select
          v-model="apiBase"
          class="api-base-select"
          :title="'后端地址'"
        >
          <option value="">本地代理 :8000</option>
          <option v-for="o in apiPresets" :key="o.value" :value="o.value">{{ o.label }}</option>
        </select>
        <button class="icon-btn" type="button" @click="refreshAll" title="刷新全部">↻</button>
      </div>
    </header>

    <!-- ============================== Workspace ============================== -->
    <main class="workspace" :class="{ 'workspace--no-right': !showAi, 'workspace--no-left': !showOutline }">
      <OutlineSidebar
        v-if="showOutline"
        :project-title="projectTitle"
        :project-sub="projectSub"
        :active-node-id="activeNodeId"
        :active-child-id="activeChildId"
        :novel-title="currentNovel?.title || ''"
        :chapter-count="currentNovel?.chapter_count || 0"
        :extraction-jobs="extractionJobs"
        @select-node="onSelectNode"
        @select-child="onSelectChild"
        @refresh="refreshAll"
      />

      <section class="main-area">
        <div class="main-area__inner">
          <HealthPanel v-if="activeTab === 'health'" ref="healthRef" />
          <ModelConfigPanel v-else-if="activeTab === 'models'" />
          <ExtractionPanel v-else-if="activeTab === 'extraction'" @open-library="onOpenLibrary" />
          <MaterialLibraryPanel v-else-if="activeTab === 'library'" ref="libraryRef" />
          <SkillsPanel v-else-if="activeTab === 'skills'" />
        </div>
      </section>

      <AIPanel
        v-if="showAi"
        :active-node="activeNode"
        :active-child="activeChild"
        @change-model="onAiModelChange"
      />
    </main>

    <!-- ============================== Bottom taskbar ============================== -->
    <footer class="taskbar">
      <TaskPanel :tasks="runningTasks" @refresh="refreshAll" />
      <span class="taskbar__sep">|</span>
      <span class="muted">xnovel v0.1.0</span>
      <span class="taskbar__sep">|</span>
      <span class="muted">© 我整个念</span>
      <span style="flex: 1;"></span>
      <button class="icon-btn" type="button" @click="showOutline = !showOutline" title="切换大纲">⇤</button>
      <button class="icon-btn" type="button" @click="showAi = !showAi" title="切换 AI">⇥</button>
    </footer>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { getApiBase, setApiBase, ExtractionApi, ModelsApi, NovelsApi, SkillsApi } from "./api/client.js";
import OutlineSidebar from "./components/OutlineSidebar.vue";
import AIPanel from "./components/AIPanel.vue";
import TaskPanel from "./components/TaskPanel.vue";
import HealthPanel from "./components/HealthPanel.vue";
import ModelConfigPanel from "./components/ModelConfigPanel.vue";
import ExtractionPanel from "./components/ExtractionPanel.vue";
import MaterialLibraryPanel from "./components/MaterialLibraryPanel.vue";
import SkillsPanel from "./components/SkillsPanel.vue";

const tabs = [
  { id: "config", label: "小说配置", icon: "⚙", panel: ModelConfigPanel },
  { id: "extraction", label: "提取模块", icon: "✦", panel: ExtractionPanel },
  { id: "library", label: "素材库", icon: "▤", panel: MaterialLibraryPanel },
  { id: "skills", label: "使用模块", icon: "✧", panel: SkillsPanel },
  { id: "health", label: "服务状态", icon: "❒", panel: HealthPanel },
];

const activeTab = ref("config");
const libraryRef = ref(null);

// API base
const apiBase = ref(getApiBase());
const apiPresets = ref([]);
watch(apiBase, (v) => setApiBase(v || ""));

// Outline
const showOutline = ref(true);
const showAi = ref(true);
const activeNode = ref({});
const activeNodeId = computed(() => activeNode.value.id || "");
const activeChild = ref(null);
const activeChildId = computed(() => activeChild.value?.id || "");

// Data
const novels = ref([]);
const currentNovel = ref(null);
const extractionJobs = ref([]);
const skillRuns = ref([]);

const projectTitle = ref("我整个念");
const projectLabel = computed(() => {
  if (activeTab.value === "config") return "小说配置";
  if (activeTab.value === "extraction") return "提取模块";
  if (activeTab.value === "library") return "素材库";
  if (activeTab.value === "skills") return "使用模块";
  if (activeTab.value === "health") return "服务状态";
  return "";
});
const projectSub = computed(() => {
  const title = currentNovel.value?.title;
  return title ? `《${title}》项目结构` : "《未命名小说》项目结构";
});

const runningTasks = computed(() => {
  const items = [];
  for (const j of extractionJobs.value) {
    if (!["done", "failed", "cancelled"].includes(j.status)) {
      items.push({
        id: `job-${j.id}`,
        label: `提取 #${j.id} ${j.job_name || ""}`,
        status: j.status,
        progress: j.progress,
      });
    }
  }
  for (const r of skillRuns.value) {
    if (["running"].includes(r.status)) {
      items.push({
        id: `run-${r.id}`,
        label: `Skill ${r.skill_name || r.skill_id}`,
        status: r.status,
        progress: 0.5,
      });
    }
  }
  return items;
});

// Selection handlers
function onSelectNode(node) {
  activeNode.value = node;
  activeChild.value = null;
  // 点击大纲切换主区 tab
  if (node.id === "extraction") activeTab.value = "extraction";
  else if (node.id === "skills") activeTab.value = "skills";
  else if (node.id === "config") activeTab.value = "config";
  else if (node.id === "chapters" || node.id === "plot" || node.id === "arch" || node.id === "world") activeTab.value = "config";
}
function onSelectChild({ node, child }) {
  activeNode.value = node;
  activeChild.value = child;
}

// AI model change
function onAiModelChange(m) {
  // 简单广播：AIPanel 自管
}

// 从「提取模块」跳转到「素材库」并定位到指定任务
function onOpenLibrary({ novelId, jobId }) {
  activeTab.value = "library";
  // 等下一帧让组件挂载，再调用它的 jumpToNovel/novelId
  nextTick(() => {
    if (libraryRef.value && typeof libraryRef.value.openFor === "function") {
      libraryRef.value.openFor({ novelId, jobId });
    }
  });
}

function refreshAll() {
  loadNovels();
  loadExtractionJobs();
  loadSkillRuns();
}

async function loadNovels() {
  try {
    novels.value = (await NovelsApi.list()) || [];
    currentNovel.value = novels.value[0] || null;
  } catch (e) { /* ignore */ }
}

async function loadExtractionJobs() {
  try {
    extractionJobs.value = (await ExtractionApi.listJobs({ limit: 20 })) || [];
  } catch (e) { /* ignore */ }
}

async function loadSkillRuns() {
  try {
    skillRuns.value = (await SkillsApi.listRuns({ limit: 20 })) || [];
  } catch (e) { /* ignore */ }
}

onMounted(() => {
  refreshAll();
  setInterval(() => {
    if (extractionJobs.value.some((j) => !["done", "failed", "cancelled"].includes(j.status))
      || skillRuns.value.some((r) => r.status === "running")) {
      refreshAll();
    }
  }, 4000);
});
</script>

<style scoped>
.api-base-select {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--muted);
  font-size: 12px;
  border-radius: 6px;
  padding: 4px 8px;
  outline: none;
}
.api-base-select:hover { color: var(--text); }
</style>
