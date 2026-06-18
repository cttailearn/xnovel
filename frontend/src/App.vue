<template>
  <main class="page">
    <header class="page__header">
      <h1>xnovel 控制台</h1>
      <p class="subtitle">后端服务状态 · 模型配置管理</p>
    </header>

    <section class="card">
      <div class="card__head">
        <h2>后端地址</h2>
        <span class="muted">{{ apiBaseDisplay }}</span>
      </div>
      <div class="form-row">
        <label for="apiBaseInput">API Base URL</label>
        <input
          id="apiBaseInput"
          v-model.trim="apiBaseInput"
          type="text"
          autocomplete="off"
          spellcheck="false"
          placeholder="留空走 Vite 代理（开发默认 http://localhost:8000）"
          @keydown.enter="saveBase"
        />
        <button class="btn btn--ghost" type="button" @click="saveBase">保存</button>
      </div>
      <div class="tabs">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          class="tab"
          :class="{ 'tab--active': activeTab === tab.id }"
          @click="activeTab = tab.id"
        >
          {{ tab.label }}
        </button>
      </div>
    </section>

    <HealthPanel v-if="activeTab === 'health'" ref="healthRef" />
    <ModelConfigPanel v-else-if="activeTab === 'models'" />

    <footer class="page__footer muted">
      <span>{{ lastRunText }}</span>
    </footer>
  </main>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import HealthPanel from "./components/HealthPanel.vue";
import ModelConfigPanel from "./components/ModelConfigPanel.vue";
import { getApiBase, setApiBase } from "./api/client.js";

const tabs = [
  { id: "health", label: "服务状态" },
  { id: "models", label: "模型配置" },
];

const apiBase = ref(getApiBase());
const apiBaseInput = ref(apiBase.value);
const activeTab = ref("health");
const healthRef = ref(null);
const lastRun = ref(null);

const apiBaseDisplay = computed(() => apiBase.value || "(Vite 代理 → 后端)");
const lastRunText = computed(() =>
  lastRun.value ? `最近刷新：${lastRun.value.toLocaleString()}` : "尚未运行",
);

function saveBase() {
  const next = setApiBase(apiBaseInput.value.trim());
  apiBase.value = next;
  apiBaseInput.value = next;
  if (activeTab.value === "health" && healthRef.value?.runChecks) {
    healthRef.value.runChecks();
  }
  lastRun.value = new Date();
}

onMounted(() => {
  lastRun.value = new Date();
});
</script>