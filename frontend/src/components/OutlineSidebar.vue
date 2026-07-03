<template>
  <aside class="outline">
    <header class="outline__head">
      <div>
        <div class="outline__title">{{ projectTitle }}</div>
        <div class="muted" style="font-size: 11px; margin-top: 2px;">{{ projectSub }}</div>
      </div>
      <button class="icon-btn" type="button" @click="$emit('refresh')" title="刷新">
        <span style="font-size: 14px;">↻</span>
      </button>
    </header>

    <ul class="outline__root">
      <li
        v-for="node in nodes"
        :key="node.id"
        class="outline__node"
      >
        <div
          class="outline__row"
          :class="{ 'outline__row--active': activeNodeId === node.id }"
          @click="selectNode(node)"
        >
          <span
            class="outline__caret"
            :class="{ 'outline__caret--leaf': !node.children || !node.children.length }"
            @click.stop="toggleNode(node)"
          >{{ isOpen(node) ? "▾" : "▸" }}</span>
          <span class="outline__icon">{{ node.icon || "▣" }}</span>
          <span class="outline__label">{{ node.label }}</span>
          <span v-if="node.count" class="outline__count">{{ node.count }}</span>
        </div>

        <ul v-if="node.children && isOpen(node)" class="outline__children">
          <li
            v-for="child in node.children"
            :key="child.id"
            class="outline__child"
            :class="{ 'outline__child--active': activeChildId === child.id }"
            @click="selectChild(node, child)"
          >
            <span class="dot"></span>
            <span class="label">{{ child.label }}</span>
            <span v-if="child.badge" class="badge">{{ child.badge }}</span>
          </li>
        </ul>
      </li>
    </ul>
  </aside>
</template>

<script setup>
import { computed, reactive } from "vue";

const props = defineProps({
  projectTitle: { type: String, default: "我整个念" },
  projectSub: { type: String, default: "《未命名小说》项目结构" },
  activeNodeId: { type: String, default: "" },
  activeChildId: { type: String, default: "" },
  novelTitle: { type: String, default: "" },
  novelId: { type: [String, Number], default: null },
  chapterCount: { type: Number, default: 0 },
  materialCount: { type: Number, default: 0 },
  extractionJobs: { type: Array, default: () => [] },
  recentSkillRuns: { type: Array, default: () => [] },
});

const emit = defineEmits(["select-node", "select-child", "refresh"]);

// 树结构 —— 反映整个「小说输入→知识提取→创作应用」闭环
const openMap = reactive({
  config: true,
  arch: true,
  characters: false,
  world: false,
  plot: false,
  chapters: true,
  generation: true,
  story: true,
  extraction: true,
  skills: false,
});

const nodes = computed(() => {
  const novel = props.novelTitle || "未命名小说";
  return [
    {
      id: "config",
      label: "小说配置",
      icon: "⚙",
      count: "",
      children: [
        { id: "cfg-basic", label: "基本信息", badge: "已就绪" },
        { id: "cfg-llm", label: "LLM 模型", badge: "已就绪" },
      ],
    },
    {
      id: "arch",
      label: "故事架构",
      icon: "◆",
      count: "4/4",
      children: [
        { id: "arch-syn", label: "核心大纲", badge: "已草稿" },
        { id: "arch-beat", label: "叙事节拍", badge: "已草稿" },
        { id: "arch-fores", label: "伏笔/回收", badge: "已草稿" },
        { id: "arch-arc", label: "角色塑造", badge: "已草稿" },
      ],
    },
    {
      id: "world",
      label: "世界观",
      icon: "◇",
      count: "1/1",
      children: [
        { id: "world-rules", label: "核心设定", badge: "已草稿" },
      ],
    },
    {
      id: "plot",
      label: "情节大纲",
      icon: "▤",
      count: "100/100 章",
      children: [
        { id: "plot-vol1", label: "第 1 卷 · 绝望的开端" },
        { id: "plot-vol2", label: "第 2 卷 · 深夜的崩溃" },
        { id: "plot-vol3", label: "第 3 卷 · 时间的裂痕" },
        { id: "plot-vol4", label: "第 4 卷 · 系统的低语" },
        { id: "plot-vol5", label: "第 5 卷 · 职场反击" },
        { id: "plot-vol6", label: "第 6 卷 · 能量和爱" },
      ],
    },
    {
      id: "chapters",
      label: "章节蓝图",
      icon: "❒",
      count: `${props.chapterCount || 0}`,
      children: [],
    },
    {
      id: "generation",
      label: "AI 创作",
      icon: "✦",
      count: "",
      children: [
        { id: "gen-new", label: "章节生成" },
        { id: "gen-history", label: "创作历史" },
      ],
    },
    {
      id: "story",
      label: "故事档案",
      icon: "✎",
      count: "",
      children: [
        { id: "story-files", label: "项目文件 (Prompt Pack)" },
        { id: "story-deslop", label: "去 AI 味" },
        { id: "story-import", label: "逆向导入" },
      ],
    },
    {
      id: "extraction",
      label: "提取任务",
      icon: "✦",
      count: props.extractionJobs.length || "",
      children: props.extractionJobs.slice(0, 8).map((j) => ({
        id: `job-${j.id}`,
        label: `#${j.id} ${j.job_name || "未命名"}`,
        badge: statusBadge(j.status),
      })),
    },
    {
      id: "skills",
      label: "创作 Skills",
      icon: "✧",
      children: [
        { id: "sk-continue", label: "续写" },
        { id: "sk-au", label: "同人 / AU" },
        { id: "sk-fusion", label: "多作品融合" },
        { id: "sk-ref", label: "技法参考" },
        { id: "sk-enrich", label: "加料 / 扩写" },
        { id: "sk-remix", label: "修改 / 平行宇宙" },
      ],
    },
  ];
});

function isOpen(node) {
  return openMap[node.id] !== false;
}
function toggleNode(node) {
  if (!node.children || !node.children.length) return;
  openMap[node.id] = !openMap[node.id];
}
function selectNode(node) {
  emit("select-node", node);
}
function selectChild(parent, child) {
  emit("select-child", { node: parent, child });
}

function statusBadge(s) {
  const map = {
    pending: "排队",
    chunking: "切分",
    extracting: "抽取",
    aggregating: "聚合",
    writing: "渲染",
    done: "完成",
    failed: "失败",
    cancelled: "取消",
  };
  return map[s] || s;
}
</script>
