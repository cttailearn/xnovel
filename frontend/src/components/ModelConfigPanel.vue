<template>
  <div class="model-config">
    <!-- ============================== Providers ============================== -->
    <section class="card">
      <header class="section-head">
        <div>
          <h2>模型提供商</h2>
          <p class="muted">支持 OpenAI / Anthropic 标准接口，以及自定义 HTTP 提供商（用于图像、视频、音频等模型）。</p>
        </div>
        <div class="section-head__actions">
          <button class="btn btn--ghost" type="button" :disabled="loading" @click="refreshAll">
            {{ loading ? "加载中…" : "刷新" }}
          </button>
          <button class="btn btn--primary" type="button" @click="openCreateProvider">
            + 新增提供商
          </button>
        </div>
      </header>

      <div class="filter-row">
        <label>
          <span>类型</span>
          <select v-model="providerFilter">
            <option value="">全部</option>
            <option value="openai">OpenAI</option>
            <option value="anthropic">Anthropic</option>
            <option value="custom_http">自定义 HTTP</option>
          </select>
        </label>
        <label class="checkbox">
          <input type="checkbox" v-model="enabledOnly" />
          <span>仅显示已启用</span>
        </label>
        <span class="muted">共 {{ filteredProviders.length }} 条</span>
      </div>

      <div v-if="filteredProviders.length === 0" class="empty">
        <p>暂无提供商，点击「新增提供商」开始配置。</p>
      </div>

      <div v-else class="provider-list">
        <article
          v-for="p in filteredProviders"
          :key="p.id"
          class="provider-card"
          :class="{ 'provider-card--active': selectedProviderId === p.id }"
          @click="selectProvider(p.id)"
        >
          <div class="provider-card__head">
            <div class="provider-card__title">
              <h3>{{ p.name }}</h3>
              <span class="type-pill" :data-type="p.provider_type">
                {{ providerTypeLabel(p.provider_type) }}
              </span>
              <span class="status-pill" :data-state="p.enabled ? 'on' : 'off'">
                {{ p.enabled ? "已启用" : "已停用" }}
              </span>
            </div>
            <div class="provider-card__actions" @click.stop>
              <button class="btn btn--ghost btn--sm" @click="testProvider(p)">测试连接</button>
              <button class="btn btn--ghost btn--sm" @click="openEditProvider(p)">编辑</button>
              <button class="btn btn--danger btn--sm" @click="confirmDeleteProvider(p)">删除</button>
            </div>
          </div>
          <dl class="kv">
            <dt>Base URL</dt><dd>{{ p.base_url || "—" }}</dd>
            <dt>API Key</dt><dd>{{ p.api_key_masked || "未设置" }}</dd>
            <dt>关联模型</dt><dd>{{ countByProvider[p.id] || 0 }} 个</dd>
            <dt>备注</dt><dd>{{ p.remark || "—" }}</dd>
          </dl>
        </article>
      </div>
    </section>

    <!-- ================================ Models ================================ -->
    <section class="card">
      <header class="section-head">
        <div>
          <h2>模型配置</h2>
          <p class="muted">同一提供商可挂接多个模型（LLM / 图像 / 视频 / 音频 / 嵌入 / 多模态）。</p>
        </div>
        <div class="section-head__actions">
          <button
            class="btn btn--primary"
            type="button"
            :disabled="providers.length === 0"
            @click="openCreateModel"
          >
            + 新增模型
          </button>
        </div>
      </header>

      <div class="filter-row">
        <label>
          <span>类型</span>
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
          <input type="checkbox" v-model="modelEnabledOnly" />
          <span>仅显示已启用</span>
        </label>
        <span class="muted">共 {{ filteredModels.length }} 条</span>
      </div>

      <div v-if="filteredModels.length === 0" class="empty">
        <p>{{ providers.length === 0 ? "请先创建一个提供商。" : "当前过滤条件下没有模型。" }}</p>
      </div>

      <div v-else class="model-table-wrap">
        <table class="model-table">
          <thead>
            <tr>
              <th>名称</th>
              <th>类型</th>
              <th>模型 ID</th>
              <th>提供商</th>
              <th>状态</th>
              <th>默认</th>
              <th>请求路径</th>
              <th class="actions-col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in filteredModels" :key="m.id">
              <td>
                <div class="model-name">
                  <strong>{{ m.name }}</strong>
                  <span v-if="m.remark" class="muted">{{ m.remark }}</span>
                </div>
              </td>
              <td>
                <span class="type-pill" :data-type="m.model_type">
                  {{ modelTypeLabel(m.model_type) }}
                </span>
              </td>
              <td><code>{{ m.model_name }}</code></td>
              <td>
                <span v-if="m.provider_name">{{ m.provider_name }}</span>
                <span v-else class="muted">已删除</span>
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
              <td>
                <code v-if="m.request_path">{{ m.request_path }}</code>
                <span v-else class="muted">—</span>
              </td>
              <td class="actions-col">
                <button class="btn btn--ghost btn--sm" @click="testModel(m)">测试</button>
                <button class="btn btn--ghost btn--sm" @click="openEditModel(m)">编辑</button>
                <button class="btn btn--danger btn--sm" @click="confirmDeleteModel(m)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ================================ Modals ================================ -->
    <div v-if="providerModal.open" class="modal" @click.self="closeProviderModal">
      <div class="modal__panel">
        <header class="modal__head">
          <h3>{{ providerModal.id ? "编辑提供商" : "新增提供商" }}</h3>
          <button class="modal__close" type="button" @click="closeProviderModal">×</button>
        </header>
        <form class="form" @submit.prevent="submitProvider">
          <div class="form-grid">
            <label class="field">
              <span>名称 *</span>
              <input v-model.trim="providerModal.form.name" maxlength="64" required />
            </label>
            <label class="field">
              <span>类型 *</span>
              <select v-model="providerModal.form.provider_type" required>
                <option value="openai">OpenAI（兼容）</option>
                <option value="anthropic">Anthropic</option>
                <option value="custom_http">自定义 HTTP（图像/视频/音频）</option>
              </select>
            </label>
            <label class="field field--wide">
              <span>Base URL</span>
              <input
                v-model.trim="providerModal.form.base_url"
                :placeholder="baseUrlPlaceholder"
                maxlength="512"
              />
              <small class="muted">{{ baseUrlHint }}</small>
            </label>
            <label class="field field--wide">
              <span>API Key</span>
              <div class="api-key-row">
                <input
                  :type="providerModal.showKey ? 'text' : 'password'"
                  v-model="providerModal.form.api_key"
                  maxlength="512"
                  autocomplete="off"
                  spellcheck="false"
                />
                <button
                  type="button"
                  class="btn btn--ghost btn--sm"
                  @click="providerModal.showKey = !providerModal.showKey"
                >
                  {{ providerModal.showKey ? "隐藏" : "显示" }}
                </button>
              </div>
            </label>
            <label class="field field--wide">
              <span>备注</span>
              <input v-model.trim="providerModal.form.remark" maxlength="512" />
            </label>
            <label class="checkbox field--wide">
              <input type="checkbox" v-model="providerModal.form.enabled" />
              <span>启用该提供商</span>
            </label>
            <label class="field field--wide">
              <span>自定义请求头（JSON 对象，可选）</span>
              <textarea
                v-model="providerModal.form.extra_headers_text"
                rows="3"
                spellcheck="false"
                placeholder='{"X-Org": "demo"}'
              ></textarea>
              <small v-if="providerModal.errors.extra_headers" class="error">{{ providerModal.errors.extra_headers }}</small>
            </label>
            <label class="field field--wide">
              <span>扩展配置（JSON 对象，可选）</span>
              <textarea
                v-model="providerModal.form.extra_config_text"
                rows="3"
                spellcheck="false"
                placeholder='{"region": "us-east-1"}'
              ></textarea>
              <small v-if="providerModal.errors.extra_config" class="error">{{ providerModal.errors.extra_config }}</small>
            </label>
          </div>
          <div class="modal__actions">
            <button type="button" class="btn btn--ghost" @click="testProviderModal">
              测试连接
            </button>
            <span class="grow"></span>
            <button type="button" class="btn btn--ghost" @click="closeProviderModal">取消</button>
            <button type="submit" class="btn btn--primary" :disabled="providerModal.saving">
              {{ providerModal.saving ? "保存中…" : "保存" }}
            </button>
          </div>
          <div v-if="providerModal.testResult" class="test-result" :data-ok="providerModal.testResult.ok">
            <strong>{{ providerModal.testResult.ok ? "连接成功" : "连接失败" }}</strong>
            <span class="muted">HTTP {{ providerModal.testResult.status_code ?? "—" }} · {{ providerModal.testResult.elapsed_ms }} ms</span>
            <p v-if="providerModal.testResult.message">{{ providerModal.testResult.message }}</p>
          </div>
        </form>
      </div>
    </div>

    <div v-if="modelModal.open" class="modal" @click.self="closeModelModal">
      <div class="modal__panel">
        <header class="modal__head">
          <h3>{{ modelModal.id ? "编辑模型" : "新增模型" }}</h3>
          <button class="modal__close" type="button" @click="closeModelModal">×</button>
        </header>
        <form class="form" @submit.prevent="submitModel">
          <div class="form-grid">
            <label class="field">
              <span>名称 *</span>
              <input v-model.trim="modelModal.form.name" maxlength="64" required />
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
            <label class="field">
              <span>提供商 *</span>
              <select v-model.number="modelModal.form.provider_id" required>
                <option v-for="p in providers" :key="p.id" :value="p.id">
                  {{ p.name }}（{{ providerTypeLabel(p.provider_type) }}）
                </option>
              </select>
            </label>
            <label class="field">
              <span>远端模型 ID *</span>
              <input
                v-model.trim="modelModal.form.model_name"
                maxlength="128"
                required
                placeholder="例如 gpt-4o、claude-3-5-sonnet-20241022、sdxl-1.0"
              />
            </label>
            <label class="field field--wide">
              <span>自定义请求路径</span>
              <input
                v-model.trim="modelModal.form.request_path"
                maxlength="256"
                placeholder="仅自定义 HTTP 提供商使用，例如 /sdapi/v1/txt2img"
              />
            </label>
            <label class="field field--wide">
              <span>参数（JSON 对象，可选）</span>
              <textarea
                v-model="modelModal.form.parameters_text"
                rows="3"
                spellcheck="false"
                placeholder='{"temperature": 0.7, "max_tokens": 2048}'
              ></textarea>
              <small v-if="modelModal.errors.parameters" class="error">{{ modelModal.errors.parameters }}</small>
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
              <span>设为该类型默认模型</span>
            </label>
          </div>
          <div class="modal__actions">
            <button type="button" class="btn btn--ghost" @click="closeModelModal">取消</button>
            <button type="submit" class="btn btn--primary" :disabled="modelModal.saving">
              {{ modelModal.saving ? "保存中…" : "保存" }}
            </button>
          </div>
        </form>
      </div>
    </div>

    <!-- ============================== Toasts ============================== -->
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
import { ApiError, ModelsApi, ProvidersApi } from "../api/client.js";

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

function providerTypeLabel(t) {
  return PROVIDER_TYPES.find((x) => x.value === t)?.label ?? t;
}
function modelTypeLabel(t) {
  return MODEL_TYPES.find((x) => x.value === t)?.label ?? t;
}

// ---------------------------------------------------------------------------
// Reactive state
// ---------------------------------------------------------------------------
const providers = ref([]);
const models = ref([]);
const loading = ref(false);
const providerFilter = ref("");
const enabledOnly = ref(false);
const modelFilter = ref("");
const modelEnabledOnly = ref(false);
const selectedProviderId = ref(null);

const providerModal = reactive({
  open: false,
  id: null,
  saving: false,
  showKey: false,
  testResult: null,
  errors: {},
  form: blankProviderForm(),
});

const modelModal = reactive({
  open: false,
  id: null,
  saving: false,
  errors: {},
  form: blankModelForm(),
});

const toasts = ref([]);

function blankProviderForm() {
  return {
    name: "",
    provider_type: "openai",
    base_url: "",
    api_key: "",
    enabled: true,
    remark: "",
    extra_headers_text: "{}",
    extra_config_text: "{}",
  };
}
function blankModelForm(providerId = null) {
  return {
    provider_id: providerId ?? null,
    name: "",
    model_type: "llm",
    model_name: "",
    request_path: "",
    enabled: true,
    is_default: false,
    remark: "",
    parameters_text: "{}",
  };
}

// ---------------------------------------------------------------------------
// Toasts
// ---------------------------------------------------------------------------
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

// ---------------------------------------------------------------------------
// Data loading
// ---------------------------------------------------------------------------
const filteredProviders = computed(() => {
  return providers.value.filter((p) => {
    if (providerFilter.value && p.provider_type !== providerFilter.value) return false;
    if (enabledOnly.value && !p.enabled) return false;
    return true;
  });
});

const filteredModels = computed(() => {
  return models.value.filter((m) => {
    if (modelFilter.value && m.model_type !== modelFilter.value) return false;
    if (modelEnabledOnly.value && !m.enabled) return false;
    return true;
  });
});

const countByProvider = computed(() => {
  const map = {};
  for (const m of models.value) {
    map[m.provider_id] = (map[m.provider_id] || 0) + 1;
  }
  return map;
});

const baseUrlPlaceholder = computed(() => {
  switch (providerModal.form.provider_type) {
    case "anthropic":
      return "https://api.anthropic.com";
    case "openai":
      return "https://api.openai.com/v1";
    default:
      return "http://127.0.0.1:7860";
  }
});
const baseUrlHint = computed(() => {
  switch (providerModal.form.provider_type) {
    case "openai":
      return "OpenAI 兼容接口；测试时请求 {base_url}/models";
    case "anthropic":
      return "Anthropic 官方接口；测试时请求 {base_url}/v1/models";
    default:
      return "自定义 HTTP：测试时直接请求 {base_url}，模型调用使用 request_path";
  }
});

async function refreshAll() {
  loading.value = true;
  try {
    const [p, m] = await Promise.all([
      ProvidersApi.list(),
      ModelsApi.list(),
    ]);
    providers.value = p;
    models.value = m;
  } catch (err) {
    pushToast("error", err.message || "加载失败");
  } finally {
    loading.value = false;
  }
}

// ---------------------------------------------------------------------------
// Provider actions
// ---------------------------------------------------------------------------
function openCreateProvider() {
  providerModal.id = null;
  providerModal.form = blankProviderForm();
  providerModal.errors = {};
  providerModal.testResult = null;
  providerModal.showKey = false;
  providerModal.open = true;
}
function openEditProvider(p) {
  providerModal.id = p.id;
  providerModal.form = {
    name: p.name,
    provider_type: p.provider_type,
    base_url: p.base_url,
    api_key: p.api_key || "",
    enabled: p.enabled,
    remark: p.remark || "",
    extra_headers_text: safeJsonString(p.extra_headers),
    extra_config_text: safeJsonString(p.extra_config),
  };
  providerModal.errors = {};
  providerModal.testResult = null;
  providerModal.showKey = false;
  providerModal.open = true;
}
function closeProviderModal() {
  providerModal.open = false;
}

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

async function submitProvider() {
  providerModal.errors = {};
  const headersParsed = parseJsonField(providerModal.form.extra_headers_text, "自定义请求头");
  const configParsed = parseJsonField(providerModal.form.extra_config_text, "扩展配置");
  if (!headersParsed.ok) providerModal.errors.extra_headers = headersParsed.error;
  if (!configParsed.ok) providerModal.errors.extra_config = configParsed.error;
  if (Object.keys(providerModal.errors).length) return;

  const payload = {
    name: providerModal.form.name,
    provider_type: providerModal.form.provider_type,
    base_url: providerModal.form.base_url,
    api_key: providerModal.form.api_key,
    enabled: providerModal.form.enabled,
    remark: providerModal.form.remark,
    extra_headers: headersParsed.value,
    extra_config: configParsed.value,
  };

  providerModal.saving = true;
  try {
    if (providerModal.id) {
      await ProvidersApi.update(providerModal.id, payload);
      pushToast("success", `提供商「${payload.name}」已更新`);
    } else {
      await ProvidersApi.create(payload);
      pushToast("success", `提供商「${payload.name}」已创建`);
    }
    providerModal.open = false;
    await refreshAll();
  } catch (err) {
    pushToast("error", err.message || "保存失败");
  } finally {
    providerModal.saving = false;
  }
}

async function testProviderModal() {
  providerModal.errors = {};
  const headersParsed = parseJsonField(providerModal.form.extra_headers_text, "自定义请求头");
  const configParsed = parseJsonField(providerModal.form.extra_config_text, "扩展配置");
  if (!headersParsed.ok) providerModal.errors.extra_headers = headersParsed.error;
  if (!configParsed.ok) providerModal.errors.extra_config = configParsed.error;
  if (Object.keys(providerModal.errors).length) return;

  const payload = {
    name: providerModal.form.name || "preview",
    provider_type: providerModal.form.provider_type,
    base_url: providerModal.form.base_url,
    api_key: providerModal.form.api_key,
    enabled: providerModal.form.enabled,
    remark: providerModal.form.remark,
    extra_headers: headersParsed.value,
    extra_config: configParsed.value,
  };
  try {
    const result = await ProvidersApi.testPayload(payload);
    providerModal.testResult = result;
    pushToast(
      result.ok ? "success" : "error",
      `${result.message}（${result.elapsed_ms} ms）`,
    );
  } catch (err) {
    pushToast("error", err.message || "测试失败");
  }
}

async function testProvider(p) {
  try {
    const result = await ProvidersApi.test(p.id);
    pushToast(
      result.ok ? "success" : "error",
      `${p.name}：${result.message}（${result.elapsed_ms} ms）`,
    );
  } catch (err) {
    pushToast("error", `${p.name} 测试失败：${err.message}`);
  }
}

async function confirmDeleteProvider(p) {
  if (!confirm(`确认删除提供商「${p.name}」？该操作会同时删除其下所有模型。`)) return;
  try {
    await ProvidersApi.remove(p.id);
    pushToast("success", `已删除「${p.name}」`);
    if (selectedProviderId.value === p.id) selectedProviderId.value = null;
    await refreshAll();
  } catch (err) {
    pushToast("error", err.message || "删除失败");
  }
}

// ---------------------------------------------------------------------------
// Model actions
// ---------------------------------------------------------------------------
function selectProvider(id) {
  selectedProviderId.value = selectedProviderId.value === id ? null : id;
  // Filter the model list to the selected provider (without affecting server state).
  modelFilter.value = "";
  // The list filter currently only supports type filtering; adding provider filter:
  // we keep behaviour simple and just highlight selection. Users can scroll.
}

function openCreateModel() {
  modelModal.id = null;
  modelModal.form = blankModelForm(selectedProviderId.value ?? providers.value[0]?.id ?? null);
  modelModal.errors = {};
  modelModal.open = true;
}
function openEditModel(m) {
  modelModal.id = m.id;
  modelModal.form = {
    provider_id: m.provider_id,
    name: m.name,
    model_type: m.model_type,
    model_name: m.model_name,
    request_path: m.request_path || "",
    enabled: m.enabled,
    is_default: m.is_default,
    remark: m.remark || "",
    parameters_text: safeJsonString(m.parameters),
  };
  modelModal.errors = {};
  modelModal.open = true;
}
function closeModelModal() {
  modelModal.open = false;
}

async function submitModel() {
  modelModal.errors = {};
  const paramsParsed = parseJsonField(modelModal.form.parameters_text, "参数");
  if (!paramsParsed.ok) {
    modelModal.errors.parameters = paramsParsed.error;
    return;
  }
  const payload = {
    provider_id: modelModal.form.provider_id,
    name: modelModal.form.name,
    model_type: modelModal.form.model_type,
    model_name: modelModal.form.model_name,
    request_path: modelModal.form.request_path,
    enabled: modelModal.form.enabled,
    is_default: modelModal.form.is_default,
    remark: modelModal.form.remark,
    parameters: paramsParsed.value,
  };
  if (!payload.provider_id) {
    pushToast("error", "请先选择一个提供商");
    return;
  }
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

async function testModel(m) {
  try {
    const result = await ModelsApi.test(m.id);
    pushToast(
      result.ok ? "success" : "error",
      `${m.name}：${result.message}（${result.elapsed_ms} ms）`,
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

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function safeJsonString(value) {
  if (!value || typeof value !== "object") return "{}";
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return "{}";
  }
}

onMounted(refreshAll);
</script>