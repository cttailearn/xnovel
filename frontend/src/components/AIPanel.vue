<template>
  <aside class="ai-panel">
    <header class="ai-panel__head">
      <div class="ai-panel__name">
        <span class="dot"></span>
        <span>Vela</span>
      </div>
      <button class="icon-btn" type="button" @click="clearChat" title="清空对话">
        <span style="font-size: 14px;">⌫</span>
      </button>
    </header>
    <div class="ai-panel__sub">你的 AI 创作助手</div>
    <div class="ai-panel__sub" style="padding-top: 0;">
      <span style="color: var(--ok);">●</span> 命令行 <span style="color: var(--muted-2);">·</span> 使用工作流…
    </div>

    <div class="ai-panel__actions">
      <button class="ai-panel__action" type="button" @click="quickAsk('总结这段小说的核心冲突与人物弧光')">
        <span>✦</span><span>总结核心冲突</span>
      </button>
      <button class="ai-panel__action" type="button" @click="quickAsk('基于当前素材，生成第 2 章的扩写提示词')">
        <span>✧</span><span>生成扩写提示</span>
      </button>
      <button class="ai-panel__action" type="button" @click="quickAsk('提取当前选中章节的对话风格特征')">
        <span>◇</span><span>分析对话风格</span>
      </button>
    </div>

    <div class="ai-panel__model" @click="openModelPicker">
      <span style="color: var(--accent-fg);">✦</span>
      <span class="name">{{ selectedModelName }}</span>
      <span class="chev">▾</span>
    </div>

    <div class="ai-panel__chat" ref="chatEl">
      <div v-if="messages.length === 0" class="empty" style="padding: 40px 12px;">
        <p>从下方输入框向 Vela 提问，或点击上方快捷操作。</p>
        <p class="muted" style="font-size: 11px; margin-top: 8px;">
          AI 生成内容仅供参考。重要信息请进行核实。
        </p>
      </div>
      <div
        v-for="(m, i) in messages"
        :key="i"
        class="ai-msg"
        :class="`ai-msg--${m.role}`"
      >
        <div class="ai-msg__head">
          <span v-if="m.role === 'user'">你</span>
          <span v-else>Vela</span>
          <span v-if="m.elapsed">· {{ m.elapsed }} ms</span>
        </div>
        <div class="ai-msg__body">{{ m.content }}</div>
      </div>
      <div v-if="busy" class="ai-msg ai-msg--assistant">
        <div class="ai-msg__head"><span>Vela</span><span>· 思考中…</span></div>
        <div class="ai-msg__body">{{ pendingText || "正在处理…" }}</div>
      </div>
    </div>

    <div class="ai-panel__input">
      <textarea
        v-model="input"
        rows="2"
        placeholder="输入消息… ⌘/Ctrl+Enter 发送"
        @keydown="onKeyDown"
      ></textarea>
      <div class="ai-panel__input-bar">
        <span class="muted">深度 + {{ selectedModelName }}</span>
        <button
          class="ai-send-btn"
          type="button"
          :disabled="busy || !input.trim()"
          @click="send"
        >
          <span>↑</span><span>发送</span>
        </button>
      </div>
    </div>

    <!-- Model picker modal -->
    <div v-if="showModelPicker" class="modal" @click.self="showModelPicker = false">
      <div class="modal__panel" style="width: min(420px, 100%);">
        <header class="modal__head">
          <h3>选择 LLM 模型</h3>
          <button class="modal__close" type="button" @click="showModelPicker = false">×</button>
        </header>
        <div class="modal__form">
          <div
            v-for="m in models"
            :key="m.id"
            class="task-row"
            style="cursor: pointer;"
            :style="{ borderColor: selectedModelId === m.id ? 'var(--accent)' : 'var(--border)' }"
            @click="pickModel(m)"
          >
            <span style="color: var(--accent-fg);">●</span>
            <span style="flex: 1;">{{ m.name }} <span class="muted">({{ m.model_name }})</span></span>
            <span v-if="m.is_default" class="badge" style="background: var(--accent-soft); color: var(--accent-fg); border-radius: 4px; font-size: 10px; padding: 1px 6px;">默认</span>
          </div>
          <div v-if="!models.length" class="empty">暂无已启用的 LLM 模型，请先在「模型配置」中添加。</div>
        </div>
      </div>
    </div>
  </aside>
</template>

<script setup>
import { nextTick, onMounted, ref, watch } from "vue";
import { ModelsApi, callApi } from "../api/client.js";

const props = defineProps({
  activeNode: { type: Object, default: () => ({}) },
  activeChild: { type: Object, default: () => null },
});
const emit = defineEmits(["change-model", "request"]);

const models = ref([]);
const selectedModelId = ref(null);
const showModelPicker = ref(false);
const messages = ref([]);
const input = ref("");
const busy = ref(false);
const pendingText = ref("");
const chatEl = ref(null);

const selectedModelName = ref("默认模型");

async function loadModels() {
  try {
    const list = await ModelsApi.list({
      modelType: "llm",
      enabledOnly: true,
      asArray: true,
    });
    models.value = list || [];
    if (!selectedModelId.value) {
      const def = models.value.find((m) => m.is_default) || models.value[0];
      if (def) pickModel(def);
    } else {
      syncName();
    }
  } catch (e) {
    console.warn("加载模型失败", e);
  }
}

function pickModel(m) {
  selectedModelId.value = m.id;
  selectedModelName.value = m.name;
  showModelPicker.value = false;
  emit("change-model", m);
}
function openModelPicker() {
  showModelPicker.value = true;
}
function syncName() {
  const m = models.value.find((x) => x.id === selectedModelId.value);
  selectedModelName.value = m ? m.name : "默认模型";
}

function quickAsk(text) {
  input.value = text;
  send();
}

async function send() {
  const content = input.value.trim();
  if (!content || busy.value) return;
  messages.value.push({ role: "user", content });
  input.value = "";
  await scrollDown();
  await callLLM(content);
}

function onKeyDown(e) {
  if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
    e.preventDefault();
    send();
  }
}

async function scrollDown() {
  await nextTick();
  if (chatEl.value) chatEl.value.scrollTop = chatEl.value.scrollHeight;
}

async function callLLM(userText) {
  busy.value = true;
  pendingText.value = "正在分析上下文…";
  const started = performance.now();
  try {
    // 简化为直接命中 /skills/run 之前挂的 skill 之一（这里为占位：实际可让 Vela 调用一个 ad-hoc LLM 端点）
    // 复用 LLM 客户端：我们暂时调用模型连通性 / 模拟回答；真正集成可改为新建一个 ad-hoc chat 端点。
    // 这里把用户消息 + 系统上下文（左侧选中节点）拼好后通过 /skills/run 的 "ad_hoc_chat" 伪 skill 发送。
    // 为避免引入新后端 endpoint，改为：直接用 chat_completion 类似的占位实现
    // 走 fetch 调出一个新接口（这里复用现有：POST /skills/run 的 ad_hoc skill）
    const payload = {
      skill_id: "ad_hoc_chat",
      novel_ids: [],
      inputs: { user_message: userText, context: describeContext() },
      model_id: selectedModelId.value,
    };
    const res = await callApi(`/skills/run`, {
      method: "POST",
      body: payload,
    });
    const text = res.data?.output || "(空响应)";
    const elapsed = Math.round(performance.now() - started);
    messages.value.push({ role: "assistant", content: text, elapsed });
  } catch (e) {
    messages.value.push({
      role: "assistant",
      content: `调用失败：${e.message}\n（如果尚未配置 ad_hoc_chat skill，可改用「使用模块」中的具体 Skill。）`,
    });
  } finally {
    busy.value = false;
    pendingText.value = "";
    await scrollDown();
  }
}

function describeContext() {
  const ctx = [];
  if (props.activeNode?.label) ctx.push(`当前节点：${props.activeNode.label}`);
  if (props.activeChild?.label) ctx.push(`子节点：${props.activeChild.label}`);
  return ctx.join("；") || "未选中任何节点";
}

function clearChat() {
  messages.value = [];
}

onMounted(loadModels);

watch(
  () => props.activeChild,
  () => {
    if (messages.value.length) {
      messages.value.push({
        role: "assistant",
        content: `已切换上下文 → ${describeContext()}`,
      });
    }
  }
);
</script>
