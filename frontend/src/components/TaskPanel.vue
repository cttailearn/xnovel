<template>
  <div>
    <button class="taskbar__tasks" type="button" @click="open = !open">
      <span style="color: var(--accent-fg);">⚡</span>
      <span>任务</span>
      <span class="muted" v-if="tasks.length">({{ tasks.length }})</span>
    </button>

    <div v-if="open" class="task-drawer">
      <header class="task-drawer__head">
        <strong>运行中的任务</strong>
        <div class="form-row--inline">
          <button class="icon-btn" type="button" @click="$emit('refresh')" title="刷新">
            <span>↻</span>
          </button>
          <button class="icon-btn" type="button" @click="open = false" title="收起">
            <span>×</span>
          </button>
        </div>
      </header>
      <div class="task-drawer__body">
        <div v-if="!tasks.length" class="empty">暂无运行中任务。</div>
        <div v-for="t in tasks" :key="t.id" class="task-row">
          <span class="status-pill" :data-state="statusState(t.status)" style="min-width: 60px; text-align: center;">
            {{ statusLabel(t.status) }}
          </span>
          <span style="flex: 1;">{{ t.label }}</span>
          <div class="task-row__bar">
            <div class="task-row__fill" :style="{ width: Math.round((t.progress || 0) * 100) + '%' }"></div>
          </div>
          <span class="muted" style="font-size: 11px;">{{ Math.round((t.progress || 0) * 100) }}%</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from "vue";

defineProps({
  tasks: { type: Array, default: () => [] },
});
defineEmits(["refresh"]);

const open = ref(false);

function statusLabel(s) {
  const map = {
    pending: "排队",
    chunking: "切分",
    extracting: "抽取",
    aggregating: "聚合",
    writing: "渲染",
    running: "运行",
    done: "完成",
    failed: "失败",
    cancelled: "取消",
  };
  return map[s] || s;
}
function statusState(s) {
  if (["done"].includes(s)) return "on";
  if (["failed", "cancelled"].includes(s)) return "off";
  return "pending";
}
</script>
