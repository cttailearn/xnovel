<template>
  <div class="model-config">
    <div class="card">
      <header class="card__head">
        <div>
          <h2>模型配置</h2>
          <p class="muted">
            每个模型独立保存展示名、连接名称、连接 URL/API Key、接口协议与模型类型。
            接口类型为自定义 HTTP 时，需要额外配置请求头。
          </p>
        </div>
        <div class="card__actions">
          <button class="btn btn--ghost btn--sm" type="button" :disabled="loading" @click="refreshAll">
            {{ loading ? "加载中…" : "↻ 刷新" }}
          </button>
          <button class="btn btn--primary btn--sm" type="button" @click="openCreateModel">
            + 新增模型
          </button>
        </div>
      </header>

      <div class="filter-row">
        <label>
          <span>接口类型</span>
          <select v-model="providerFilter">
            <option value="">全部</option>
            <option value="openai">OpenAI</option>
            <option value="anthropic">Anthropic</option>
            <option value="custom_http">自定义 HTTP</option>
          </select>
        </label>
        <label>
          <span>模型类型</span>
          <select v-model="modelFilter">
            <option value="">全部</option>
            <option value="llm">大语言模型</option>
            <option value="image">图像</option>
            <option value="video">视频</option>
            <option value="audio">音频</option>
            <option value="embedding">向量嵌入</option>
            <option value="multimodal">多模态</option>
          </select>
        </label>
        <label class="checkbox">
          <input type="checkbox" v-model="enabledOnly" />
          <span>仅显示已启用</span>
        </label>
        <span class="muted" style="margin-left: auto;">共 {{ modelsArray.length }} 条</span>
        <span
          v-if="Object.keys(defaultCounts).length"
          class="muted"
          style="margin-left: 12px;"
          :title="'每种模型类型当前默认模型数'"
        >
          默认：
          <span
            v-for="(c, t) in defaultCounts"
            :key="t"
            class="type-pill"
            style="margin-left: 4px;"
            :data-type="t"
          >{{ t }} ×{{ c }}</span>
        </span>
      </div>

      <div v-if="modelsArray.length === 0" class="empty">
        <p>暂无模型，点击「新增模型」开始配置。</p>
      </div>

      <div v-else class="model-table-wrap">
        <table class="model-table">
          <thead>
            <tr>
              <th style="width: 56px;">id</th>
              <th>名称（展示）</th>
              <th>连接名称</th>
              <th>接口</th>
              <th>类型</th>
              <th style="width: 80px;">状态</th>
              <th style="width: 60px;">默认</th>
              <th class="actions-col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in modelsArray" :key="m.id">
              <td><span class="muted">#{{ m.id }}</span></td>
              <td>
                <div class="model-name">
                  <strong>{{ m.name }}</strong>
                  <span v-if="m.remark" class="muted">{{ m.remark }}</span>
                </div>
              </td>
              <td><code>{{ m.model_name }}</code></td>
              <td>
                <span class="type-pill" :data-type="m.provider_type">
                  {{ providerTypeLabel(m.provider_type) }}
                </span>
              </td>
              <td>
                <span class="type-pill" :data-type="m.model_type">
                  {{ modelTypeLabel(m.model_type) }}
                </span>
              </td>
              <td>
                <span class="status-pill" :data-state="m.enabled ? 'on' : 'off'">
                  {{ m.enabled ? "已启用" : "已停用" }}
                </span>
              </td>
              <td>
                <label class="switch" @click.stop>
                  <input
                    type="checkbox"
                    :checked="m.is_default"
                    :disabled="!m.enabled"
                    @change="toggleDefault(m)"
                  />
                  <span class="switch__track"></span>
                </label>
              </td>
              <td class="actions-col">
                <button class="btn btn--ghost btn--xs" @click="testModel(m)">测试</button>
                <button class="btn btn--ghost btn--xs" @click="openEditModel(m)">编辑</button>
                <button class="btn btn--danger btn--xs" @click="confirmDeleteModel(m)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- =========================== Modal =========================== -->
    <div v-if="modelModal.open" class="modal" @click.self="closeModelModal">
      <div class="modal__panel">
        <header class="modal__head">
          <h3>{{ modelModal.id ? "编辑模型" : "新增模型" }}</h3>
          <button class="modal__close" type="button" @click="closeModelModal">×</button>
        </header>
        <form class="modal__form" @submit.prevent="submitModel">
          <div class="form-grid">
            <label class="field">
              <span>model_id</span>
              <input
                v-if="modelModal.id"
                :value="modelModal.id"
                disabled
              />
              <input v-else value="(新建后自动分配)" disabled />
            </label>
            <label class="field">
              <span>模型名称（展示）*</span>
              <input
                v-model.trim="modelModal.form.name"
                maxlength="64"
                required
                placeholder="例如 我的 GPT-4o"
              />
            </label>
            <label class="field field--wide">
              <span>模型连接名称（连接模型）*</span>
              <input
                v-model.trim="modelModal.form.model_name"
                maxlength="128"
                required
                placeholder="远端模型 ID，例如 gpt-4o、claude-3-5-sonnet-20241022"
              />
            </label>
            <label class="field">
              <span>接口类型 *</span>
              <select v-model="modelModal.form.provider_type" required>
                <option value="openai">OpenAI（兼容）</option>
                <option value="anthropic">Anthropic</option>
                <option value="custom_http">自定义 HTTP</option>
              </select>
              <small class="muted">决定调用所使用的 API 协议规范</small>
            </label>
            <label class="field">
              <span>模型类型 *</span>
              <select v-model="modelModal.form.model_type" required>
                <option value="llm">大语言模型</option>
                <option value="image">图像生成</option>
                <option value="video">视频生成</option>
                <option value="audio">音频 / TTS</option>
                <option value="embedding">向量嵌入</option>
                <option value="multimodal">多模态</option>
              </select>
            </label>
            <label class="field field--wide">
              <span>模型连接 URL（base_url）</span>
              <input
                v-model.trim="modelModal.form.base_url"
                :placeholder="baseUrlPlaceholder"
                maxlength="512"
              />
              <small class="muted">{{ baseUrlHint }}</small>
            </label>
            <label class="field field--wide">
              <span>模型连接 Key（api_key）</span>
              <div class="api-key-row">
                <input
                  :type="modelModal.showKey ? 'text' : 'password'"
                  v-model="modelModal.form.api_key"
                  maxlength="512"
                  autocomplete="off"
                  spellcheck="false"
                />
                <button
                  type="button"
                  class="btn btn--ghost btn--sm"
                  @click="modelModal.showKey = !modelModal.showKey"
                >
                  {{ modelModal.showKey ? "隐藏" : "显示" }}
                </button>
              </div>
            </label>
            <label class="field field--wide">
              <span>自定义请求路径</span>
              <input
                v-model.trim="modelModal.form.request_path"
                maxlength="256"
                placeholder="仅自定义 HTTP 接口使用，例如 /sdapi/v1/txt2img"
              />
              <small class="muted">仅 custom_http 接口类型生效</small>
            </label>
            <label class="field field--wide">
              <span>自定义请求头（JSON 对象）</span>
              <textarea
                v-model="modelModal.form.extra_headers_text"
                rows="3"
                spellcheck="false"
                placeholder='{"X-Org": "demo"}'
              ></textarea>
              <small class="muted">custom_http 接口类型必填，openai/anthropic 可选</small>
              <small v-if="modelModal.errors.extra_headers" class="error">
                {{ modelModal.errors.extra_headers }}
              </small>
            </label>
            <label class="field field--wide">
              <span>推理参数（JSON 对象）</span>
              <textarea
                v-model="modelModal.form.parameters_text"
                rows="3"
                spellcheck="false"
                placeholder='{"temperature": 0.7, "max_tokens": 2048}'
              ></textarea>
              <small class="muted">仅 openai/anthropic 生效</small>
              <small v-if="modelModal.errors.parameters" class="error">
                {{ modelModal.errors.parameters }}
              </small>
            </label>
            <label class="field field--wide">
              <span>扩展配置（JSON 对象，可选）</span>
              <textarea
                v-model="modelModal.form.extra_config_text"
                rows="3"
                spellcheck="false"
                placeholder='{"region": "us-east-1"}'
              ></textarea>
              <small v-if="modelModal.errors.extra_config" class="error">
                {{ modelModal.errors.extra_config }}
              </small>
            </label>
            <label class="field field--wide">
              <span>备注</span>
              <input v-model.trim="modelModal.form.remark" maxlength="512" />
            </label>
            <label class="checkbox">
              <input type="checkbox" v-model="modelModal.form.enabled" />
              <span>启用该模型</span>
            </label>
            <label class="checkbox">
              <input type="checkbox" v-model="modelModal.form.is_default" />
              <span>设为该模型类型的默认模型</span>
            </label>
          </div>
          <div class="modal__actions">
            <button type="button" class="btn btn--ghost btn--sm" @click="testModelModal">
              测试连接
            </button>
            <span class="grow"></span>
            <button type="button" class="btn btn--ghost" @click="closeModelModal">取消</button>
            <button type="submit" class="btn btn--primary btn--sm" :disabled="modelModal.saving">
              {{ modelModal.saving ? "保存中…" : "保存" }}
            </button>
          </div>
          <div
            v-if="modelModal.testResult"
            class="test-result"
            :data-ok="modelModal.testResult.ok"
          >
            <strong>{{ modelModal.testResult.ok ? "连接成功" : "连接失败" }}</strong>
            <span class="muted">
              HTTP {{ modelModal.testResult.status_code ?? "—" }} ·
              {{ modelModal.testResult.elapsed_ms }} ms
            </span>
            <p v-if="modelModal.testResult.message">{{ modelModal.testResult.message }}</p>
          </div>
        </form>
      </div>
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
import { computed, onMounted, reactive, ref } from "vue";
import { ApiError, ModelsApi } from "../api/client.js";

const PROVIDER_TYPES = [
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic" },
  { value: "custom_http", label: "自定义 HTTP" },
];
const MODEL_TYPES = [
  { value: "llm", label: "大语言模型" },
  { value: "image", label: "图像" },
  { value: "video", label: "视频" },
  { value: "audio", label: "音频" },
  { value: "embedding", label: "向量嵌入" },
  { value: "multimodal", label: "多模态" },
];

function providerTypeLabel(t) { return PROVIDER_TYPES.find((x) => x.value === t)?.label ?? t; }
function modelTypeLabel(t) { return MODEL_TYPES.find((x) => x.value === t)?.label ?? t; }

const models = ref({});
const defaultCounts = ref({}); // { llm: 1, image: 0, ... } 由后端返回
const loading = ref(false);
const providerFilter = ref("");
const modelFilter = ref("");
const enabledOnly = ref(false);

const modelModal = reactive({
  open: false,
  id: null,
  saving: false,
  showKey: false,
  testResult: null,
  errors: {},
  form: blankModelForm(),
});

const toasts = ref([]);

function blankModelForm() {
  return {
    name: "",
    model_name: "",
    base_url: "",
    api_key: "",
    provider_type: "openai",
    model_type: "llm",
    enabled: true,
    is_default: false,
    request_path: "",
    remark: "",
    extra_headers_text: "{}",
    parameters_text: "{}",
    extra_config_text: "{}",
  };
}

function pushToast(kind, message, title) {
  const id = Date.now() + Math.random();
  toasts.value.push({ id, kind, message, title });
  setTimeout(() => dismissToast(id), 4000);
}
function dismissToast(id) {
  toasts.value = toasts.value.filter((t) => t.id !== id);
}
function toastTitle(t) {
  if (t.title) return t.title;
  return { success: "成功", error: "失败", info: "提示" }[t.kind] || "提示";
}

const modelsArray = computed(() =>
  Object.values(models.value)
    .filter((m) => {
      if (providerFilter.value && m.provider_type !== providerFilter.value) return false;
      if (modelFilter.value && m.model_type !== modelFilter.value) return false;
      if (enabledOnly.value && !m.enabled) return false;
      return true;
    })
    .sort((a, b) => a.id - b.id)
);

const baseUrlPlaceholder = computed(() => {
  switch (modelModal.form.provider_type) {
    case "anthropic": return "https://api.anthropic.com";
    case "openai": return "https://api.openai.com/v1";
    default: return "http://127.0.0.1:7860";
  }
});
const baseUrlHint = computed(() => {
  switch (modelModal.form.provider_type) {
    case "openai": return "OpenAI 兼容接口；测试时请求 {base_url}/chat/completions";
    case "anthropic": return "Anthropic 官方接口；测试时请求 {base_url}/v1/messages";
    default: return "自定义 HTTP：测试时按 request_path 请求，连接头使用 extra_headers";
  }
});

async function refreshAll() {
  loading.value = true;
  try {
    const data = await ModelsApi.list();
    // 新格式：{ items: [...], default_counts: {...} }；老格式：{ "<id>": ... }
    if (Array.isArray(data?.items)) {
      models.value = Object.fromEntries(data.items.map((m) => [String(m.id), m]));
      defaultCounts.value = data.default_counts || {};
    } else if (data && typeof data === "object") {
      models.value = data;
      defaultCounts.value = {};
    } else {
      models.value = {};
      defaultCounts.value = {};
    }
  } catch (err) {
    pushToast("error", err.message || "加载失败");
  } finally {
    loading.value = false;
  }
}

function openCreateModel() {
  modelModal.id = null;
  modelModal.form = blankModelForm();
  modelModal.errors = {};
  modelModal.testResult = null;
  modelModal.showKey = false;
  modelModal.open = true;
}
function openEditModel(m) {
  modelModal.id = m.id;
  modelModal.form = {
    name: m.name,
    model_name: m.model_name,
    base_url: m.base_url || "",
    api_key: m.api_key || "",
    provider_type: m.provider_type,
    model_type: m.model_type,
    enabled: m.enabled,
    is_default: m.is_default,
    request_path: m.request_path || "",
    remark: m.remark || "",
    extra_headers_text: safeJsonString(m.extra_headers),
    parameters_text: safeJsonString(m.parameters),
    extra_config_text: safeJsonString(m.extra_config),
  };
  modelModal.errors = {};
  modelModal.testResult = null;
  modelModal.showKey = false;
  modelModal.open = true;
}
function closeModelModal() { modelModal.open = false; }

function parseJsonField(text, fieldName) {
  const trimmed = (text ?? "").trim();
  if (!trimmed) return { ok: true, value: {} };
  try {
    const parsed = JSON.parse(trimmed);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      return { ok: false, error: `${fieldName} 必须是 JSON 对象` };
    }
    return { ok: true, value: parsed };
  } catch (err) {
    return { ok: false, error: `${fieldName} JSON 解析失败：${err.message}` };
  }
}

function buildPayloadFromForm() {
  modelModal.errors = {};
  const headersParsed = parseJsonField(modelModal.form.extra_headers_text, "自定义请求头");
  const paramsParsed = parseJsonField(modelModal.form.parameters_text, "推理参数");
  const configParsed = parseJsonField(modelModal.form.extra_config_text, "扩展配置");
  if (!headersParsed.ok) modelModal.errors.extra_headers = headersParsed.error;
  if (!paramsParsed.ok) modelModal.errors.parameters = paramsParsed.error;
  if (!configParsed.ok) modelModal.errors.extra_config = configParsed.error;
  if (Object.keys(modelModal.errors).length) return null;
  return {
    name: modelModal.form.name,
    model_name: modelModal.form.model_name,
    base_url: modelModal.form.base_url,
    api_key: modelModal.form.api_key,
    provider_type: modelModal.form.provider_type,
    model_type: modelModal.form.model_type,
    enabled: modelModal.form.enabled,
    is_default: modelModal.form.is_default,
    request_path: modelModal.form.request_path,
    remark: modelModal.form.remark,
    extra_headers: headersParsed.value,
    parameters: paramsParsed.value,
    extra_config: configParsed.value,
  };
}

async function submitModel() {
  const payload = buildPayloadFromForm();
  if (!payload) return;
  modelModal.saving = true;
  try {
    if (modelModal.id) {
      await ModelsApi.update(modelModal.id, payload);
      pushToast("success", `模型「${payload.name}」已更新`);
    } else {
      await ModelsApi.create(payload);
      pushToast("success", `模型「${payload.name}」已创建`);
    }
    modelModal.open = false;
    await refreshAll();
  } catch (err) {
    pushToast("error", err.message || "保存失败");
  } finally {
    modelModal.saving = false;
  }
}

async function testModelModal() {
  const payload = buildPayloadFromForm();
  if (!payload) return;
  const preview = { ...payload, name: payload.name || "preview" };
  try {
    const result = await ModelsApi.test(preview);
    modelModal.testResult = result;
    pushToast(
      result.ok ? "success" : "error",
      `${result.message}（${result.elapsed_ms} ms）`
    );
  } catch (err) {
    pushToast("error", err.message || "测试失败");
  }
}

async function testModel(m) {
  try {
    const result = await ModelsApi.test({ model_id: m.id });
    pushToast(
      result.ok ? "success" : "error",
      `${m.name}：${result.message}（${result.elapsed_ms} ms）`
    );
  } catch (err) {
    pushToast("error", `${m.name} 测试失败：${err.message}`);
  }
}

async function toggleDefault(m) {
  try {
    await ModelsApi.update(m.id, { is_default: !m.is_default });
    pushToast("success", `${m.name} 已${m.is_default ? "取消" : "设为"}默认`);
    await refreshAll();
  } catch (err) {
    pushToast("error", err.message || "切换默认失败");
  }
}

async function confirmDeleteModel(m) {
  if (!confirm(`确认删除模型「${m.name}」？`)) return;
  try {
    await ModelsApi.remove(m.id);
    pushToast("success", `已删除「${m.name}」`);
    await refreshAll();
  } catch (err) {
    pushToast("error", err.message || "删除失败");
  }
}

function safeJsonString(value) {
  if (!value || typeof value !== "object") return "{}";
  try { return JSON.stringify(value, null, 2); } catch { return "{}"; }
}

onMounted(refreshAll);
</script>

<style scoped>
.card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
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
.card__actions { display: flex; gap: 6px; flex-shrink: 0; }

.filter-row {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  padding: 8px 0 14px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 14px;
}
.filter-row label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--muted);
}
.filter-row select {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 6px;
  padding: 5px 10px;
  font-size: 12.5px;
  outline: none;
}
.filter-row select:focus { border-color: var(--accent); }
.checkbox { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); font-size: 12px; }
.checkbox input { accent-color: var(--accent); }

.empty {
  padding: 32px 16px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}

.model-table-wrap {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.model-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.model-table th,
.model-table td {
  text-align: left;
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
}
.model-table tbody tr:last-child td { border-bottom: none; }
.model-table th {
  color: var(--muted);
  font-weight: 500;
  background: var(--bg-soft);
  position: sticky;
  top: 0;
  font-size: 12px;
  text-transform: uppercase;
  letter-spacing: 0.4px;
}
.model-table tbody tr:hover td { background: var(--bg-soft); }
.model-table .actions-col { text-align: right; white-space: nowrap; }
.model-table .actions-col .btn { margin-left: 4px; }
.model-name strong { display: block; font-size: 14px; color: var(--text); }
.model-name .muted { font-size: 11.5px; margin-top: 2px; max-width: 220px; }

.type-pill {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--bg-soft);
  color: var(--muted);
  border: 1px solid var(--border);
  white-space: nowrap;
}
.type-pill[data-type="openai"] { background: rgba(16, 163, 127, 0.14); color: #34d399; border-color: rgba(16, 163, 127, 0.4); }
.type-pill[data-type="anthropic"] { background: rgba(204, 121, 90, 0.14); color: #f4a07a; border-color: rgba(204, 121, 90, 0.4); }
.type-pill[data-type="custom_http"] { background: rgba(91, 140, 255, 0.14); color: #5b8cff; border-color: rgba(91, 140, 255, 0.4); }
.type-pill[data-type="llm"] { background: var(--accent-soft); color: var(--accent-fg); border-color: var(--accent-soft-2); }
.type-pill[data-type="image"] { background: rgba(168, 85, 247, 0.14); color: #c084fc; border-color: rgba(168, 85, 247, 0.4); }
.type-pill[data-type="video"] { background: rgba(244, 63, 94, 0.14); color: #f87171; border-color: rgba(244, 63, 94, 0.4); }
.type-pill[data-type="audio"] { background: rgba(34, 197, 94, 0.14); color: #4ade80; border-color: rgba(34, 197, 94, 0.4); }

.status-pill {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--bg-soft);
  color: var(--muted);
  border: 1px solid var(--border);
}
.status-pill[data-state="on"] { background: var(--ok-soft); color: var(--ok); border-color: rgba(16, 185, 129, 0.4); }
.status-pill[data-state="off"] { background: var(--bg-soft); color: var(--muted); }

.switch { position: relative; display: inline-block; width: 32px; height: 18px; }
.switch input { opacity: 0; width: 0; height: 0; }
.switch__track {
  position: absolute; inset: 0;
  background: var(--border-strong);
  border-radius: 999px;
  cursor: pointer; transition: background 0.15s;
}
.switch__track::before {
  content: ""; position: absolute;
  left: 2px; top: 2px;
  width: 14px; height: 14px;
  border-radius: 50%;
  background: #fff;
  transition: transform 0.15s;
}
.switch input:checked + .switch__track { background: var(--accent); }
.switch input:checked + .switch__track::before { transform: translateX(14px); }

.modal__form { padding: 16px 20px 20px; }
.field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); margin-bottom: 10px; }
.field input, .field select, .field textarea {
  background: var(--bg-soft);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
  outline: none;
  font-family: inherit;
}
.field input:focus, .field select:focus, .field textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
.field textarea { min-height: 60px; resize: vertical; font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 12.5px; }
.field small { font-size: 11.5px; }
.field--wide { grid-column: 1 / -1; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }

.api-key-row { display: flex; gap: 6px; align-items: stretch; }
.api-key-row input { flex: 1; }

.modal__actions { display: flex; align-items: center; gap: 8px; margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--border); }
.modal__actions .grow { flex: 1; }

.test-result {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: rgba(91, 140, 255, 0.08);
  border: 1px solid rgba(91, 140, 255, 0.3);
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
}
.test-result[data-ok="false"] {
  background: rgba(244, 63, 94, 0.1);
  border-color: rgba(244, 63, 94, 0.35);
}
.test-result p { margin: 0; }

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
.toast strong { display: block; font-size: 11px; }
.toast-enter-active, .toast-leave-active { transition: opacity 0.2s, transform 0.2s; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateY(-6px); }
</style>
