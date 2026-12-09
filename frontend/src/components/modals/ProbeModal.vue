<script setup lang="ts">
/**
 * 新增 / 编辑资产探针动态目录驱动弹窗（M6 探针引擎 V2）：
 * - 从 `GET /api/v1/probes/catalog` 动态获取全量 21+ 内置探针模板（带本地离线兜底），
 *   按 7 大分组 Tab + 实时关键字搜索过滤，彻底告别前端硬编码；
 * - 自动根据选中模板声明渲染：单密钥框、公有云双 `AccessKey ID / Secret` 框、自定义端点覆盖、
 *   以及 `ext_fields`（如 OneAPI User ID、本机 CLI 授权开关、自定义 JSON 提取路径）；
 * - 若后端返回 `400 SSRF_BLOCKED`，在目标 URL/域名输入框正下方常驻标红展示安全阻断原因并弹出红色 Toast。
 */
import { AlertCircle, ExternalLink, Search, ShieldAlert, X } from 'lucide-vue-next'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ApiClientError, createProbe, fetchProbeCatalog, updateProbe } from '@/lib/api'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { ProbeCatalogItem, ProbeCurrency, ProbeRead, ProbeType } from '@/types/api'

const FALLBACK_CATALOG: ProbeCatalogItem[] = [
  {
    probe_type: 'deepseek',
    label: 'DeepSeek 官方余额',
    short_badge: 'Mode A · 官方余额',
    category: 'ai_balance',
    category_label: 'AI 模型余额',
    driver: 'native',
    mode: 'balance',
    balance_type: 'official',
    default_currency: 'CNY',
    requires_secret: true,
    requires_target: false,
    allow_target_override: false,
    default_interval_min: 60,
    default_threshold: 10,
    default_budget: null,
    default_spike_limit: 20,
    target_label: '',
    target_placeholder: '',
    secret_label: 'API Key / 访问凭证',
    secret_placeholder: 'sk-xxxxxxxxxxxxxxxx',
    dual_ak_sk: false,
    ak_label: 'AccessKey ID',
    ak_placeholder: '',
    sk_label: 'AccessKey Secret',
    sk_placeholder: '',
    hint: '查询 DeepSeek /user/balance 官方实时余额并自动拆分充值额与赠金。',
    doc_url: 'https://platform.deepseek.com/usage',
    ext_fields: [],
  },
]

const CATEGORY_ORDER = [
  { id: 'all', label: '全部模板' },
  { id: 'ai_balance', label: 'AI 模型余额' },
  { id: 'coding_quota', label: '编程助手配额' },
  { id: 'cloud_billing', label: '公有云财务' },
  { id: 'gateway', label: '中转与网关' },
  { id: 'org_usage', label: '组织月账单' },
  { id: 'infra', label: '域名与 SSL' },
  { id: 'custom', label: '自定义 JSON' },
] as const

const props = defineProps<{
  open: boolean
  initialData?: ProbeRead | null
  presetTarget?: string
  presetType?: ProbeType
}>()

const emit = defineEmits<{
  close: []
  saved: [probe: ProbeRead]
}>()

const appStore = useAppStore()
const toastStore = useToastStore()

const catalog = ref<ProbeCatalogItem[]>(FALLBACK_CATALOG)
const selectedCategory = ref<string>('all')
const searchQuery = ref('')

const saving = ref(false)
const generalError = ref<string | null>(null)
const targetSsrfError = ref<string | null>(null)

const isEditMode = computed(() => Boolean(props.initialData))

const form = reactive({
  name: '',
  probe_type: 'deepseek' as ProbeType,
  target: '',
  secret: '',
  ak_id: '',
  ak_secret: '',
  currency: 'CNY' as ProbeCurrency,
  threshold_value: 10,
  monthly_budget: 100 as number | null,
  hourly_spike_limit: 20 as number | null,
  spike_enabled: true,
  is_enabled: true,
  check_interval_min: 60,
  ext_values: {} as Record<string, string>,
})

async function ensureCatalogLoaded(): Promise<void> {
  try {
    const items = await fetchProbeCatalog()
    if (items.length > 0) {
      catalog.value = items
    }
  } catch {
    // 保留离线兜底目录不阻断弹窗打开
  }
}

onMounted(() => {
  void ensureCatalogLoaded()
})

const currentMeta = computed<ProbeCatalogItem>(() => {
  return catalog.value.find((m) => m.probe_type === form.probe_type) ?? catalog.value[0]!
})

const filteredCatalog = computed<ProbeCatalogItem[]>(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return catalog.value.filter((item) => {
    if (selectedCategory.value !== 'all' && item.category !== selectedCategory.value) {
      return false
    }
    if (!q) return true
    return (
      item.label.toLowerCase().includes(q) ||
      item.probe_type.toLowerCase().includes(q) ||
      item.category_label.toLowerCase().includes(q) ||
      item.hint.toLowerCase().includes(q)
    )
  })
})

const isModeA = computed(() => currentMeta.value.mode === 'balance')
const isModeB = computed(() => currentMeta.value.mode === 'usage')
const isQuota = computed(() => currentMeta.value.mode === 'quota')
const isInfra = computed(() => currentMeta.value.mode === 'infra')
const supportsSpikeGuard = computed(() => isModeA.value || isModeB.value)

const showTargetField = computed(
  () => currentMeta.value.requires_target || currentMeta.value.allow_target_override,
)
const isTargetRequired = computed(() => currentMeta.value.requires_target)

const allowCurrencySwitch = computed(() => {
  const t = form.probe_type
  return (
    t === 'oneapi' ||
    t === 'siliconflow' ||
    t === 'moonshot' ||
    t === 'litellm' ||
    t === 'custom_json'
  )
})

function initExtDefaults(meta: ProbeCatalogItem, existingMeta?: Record<string, unknown>): void {
  const nextExt: Record<string, string> = {}
  for (const field of meta.ext_fields) {
    const fromExisting = existingMeta?.[field.key]
    if (fromExisting !== undefined && fromExisting !== null && String(fromExisting) !== '') {
      nextExt[field.key] = String(fromExisting)
    } else {
      nextExt[field.key] = field.default_value ?? ''
    }
  }
  form.ext_values = nextExt
}

function applyTypeDefaults(type: ProbeType): void {
  const meta = catalog.value.find((m) => m.probe_type === type) ?? catalog.value[0]!
  form.probe_type = meta.probe_type
  form.currency = meta.default_currency
  form.threshold_value =
    meta.mode === 'infra' ? appStore.defaultInfraRemindDays || 14 : meta.default_threshold
  form.monthly_budget = meta.default_budget
  form.hourly_spike_limit = meta.default_spike_limit
  form.spike_enabled = meta.mode === 'balance' || meta.mode === 'usage'
  form.check_interval_min = meta.default_interval_min
  form.ak_id = ''
  form.ak_secret = ''
  initExtDefaults(meta)
  targetSsrfError.value = null
  generalError.value = null
}

function resetForm(): void {
  targetSsrfError.value = null
  generalError.value = null
  searchQuery.value = ''

  if (props.initialData) {
    const p = props.initialData
    const matched = catalog.value.find((m) => m.probe_type === p.probe_type) ?? catalog.value[0]!
    selectedCategory.value = 'all'
    form.name = p.name
    form.probe_type = (p.probe_type as ProbeType) || 'deepseek'
    form.target = p.target || ''
    form.secret = ''
    form.ak_id = ''
    form.ak_secret = ''
    form.currency = (p.currency as ProbeCurrency) || matched.default_currency
    form.threshold_value = p.threshold_value
    form.monthly_budget = p.monthly_budget
    form.hourly_spike_limit = p.hourly_spike_limit
    form.spike_enabled = p.spike_enabled
    form.is_enabled = p.is_enabled
    form.check_interval_min = p.check_interval_min
    initExtDefaults(matched, p.meta)
  } else {
    selectedCategory.value = 'all'
    const startType = props.presetType ?? 'deepseek'
    form.name = props.presetTarget ? props.presetTarget.trim() : ''
    form.target = props.presetTarget ? props.presetTarget.trim() : ''
    form.secret = ''
    form.ak_id = ''
    form.ak_secret = ''
    form.is_enabled = true
    applyTypeDefaults(startType)
  }
}

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      if (catalog.value.length <= 1) {
        await ensureCatalogLoaded()
      }
      resetForm()
    }
  },
  { immediate: true },
)

function handleSelectType(type: ProbeType): void {
  if (isEditMode.value) return
  const prevTarget = form.target
  applyTypeDefaults(type)
  if (!showTargetField.value) {
    form.target = ''
  } else {
    form.target = prevTarget
  }
}

function toggleExtCheckbox(key: string, checked: boolean): void {
  form.ext_values[key] = checked ? 'true' : 'false'
}

async function handleSubmit(): Promise<void> {
  generalError.value = null
  targetSsrfError.value = null

  const meta = currentMeta.value
  const cleanName = form.name.trim()
  const cleanTarget = form.target.trim()

  let cleanSecret = form.secret.trim()
  if (meta.dual_ak_sk) {
    const ak = form.ak_id.trim()
    const sk = form.ak_secret.trim()
    if (ak || sk) {
      if (!ak || !sk) {
        generalError.value = `请同时填写完整的 ${meta.ak_label} 与 ${meta.sk_label}`
        return
      }
      cleanSecret = `${ak}:${sk}`
    } else {
      cleanSecret = ''
    }
  }

  if (!cleanName) {
    generalError.value = '请填写探针显示名称'
    return
  }
  if (isTargetRequired.value && !cleanTarget) {
    targetSsrfError.value = meta.target_label
      ? `请填写 ${meta.target_label}`
      : '请填写目标地址或公网域名'
    return
  }
  if (meta.requires_secret && !isEditMode.value && !cleanSecret) {
    generalError.value = meta.dual_ak_sk
      ? `请填写 ${meta.ak_label} 与 ${meta.sk_label}`
      : `请填写有效的 ${meta.secret_label}`
    return
  }

  for (const field of meta.ext_fields) {
    if (field.required && !(form.ext_values[field.key] || '').trim()) {
      generalError.value = `请填写必填项：${field.label}`
      return
    }
  }

  saving.value = true
  try {
    const extConfig: Record<string, unknown> = {}
    for (const field of meta.ext_fields) {
      extConfig[field.key] = (form.ext_values[field.key] ?? '').trim()
    }

    const resolvedCurrency: ProbeCurrency = isInfra.value
      ? 'DAYS'
      : isQuota.value
        ? 'PCT'
        : form.currency

    let saved: ProbeRead
    if (isEditMode.value && props.initialData) {
      saved = await updateProbe(props.initialData.id, {
        name: cleanName,
        target: showTargetField.value ? cleanTarget : '',
        secret: cleanSecret || null,
        currency: resolvedCurrency,
        threshold_value: Number(form.threshold_value),
        monthly_budget: isModeB.value && form.monthly_budget !== null ? Number(form.monthly_budget) : null,
        hourly_spike_limit:
          supportsSpikeGuard.value && form.hourly_spike_limit !== null && form.hourly_spike_limit > 0
            ? Number(form.hourly_spike_limit)
            : null,
        spike_enabled: supportsSpikeGuard.value ? form.spike_enabled : false,
        is_enabled: form.is_enabled,
        check_interval_min: Number(form.check_interval_min),
        ext_config: meta.ext_fields.length > 0 ? extConfig : undefined,
      })
      toastStore.push(`已更新探针「${saved.name}」`, 'success')
    } else {
      saved = await createProbe({
        name: cleanName,
        probe_type: form.probe_type,
        target: showTargetField.value ? cleanTarget : '',
        secret: isInfra.value ? null : cleanSecret || null,
        currency: resolvedCurrency,
        threshold_value: Number(form.threshold_value),
        monthly_budget: isModeB.value && form.monthly_budget !== null ? Number(form.monthly_budget) : null,
        hourly_spike_limit:
          supportsSpikeGuard.value && form.hourly_spike_limit !== null && form.hourly_spike_limit > 0
            ? Number(form.hourly_spike_limit)
            : null,
        spike_enabled: supportsSpikeGuard.value ? form.spike_enabled : false,
        is_enabled: form.is_enabled,
        check_interval_min: Number(form.check_interval_min),
        ext_config: extConfig,
      })
      if (saved.last_status === 'error' && saved.last_error) {
        toastStore.push(`探针已创建，首次检测提示：${saved.last_error}`, 'warning', 5200)
      } else {
        toastStore.push(`探针「${saved.name}」创建并首次检测完成`, 'success')
      }
    }

    emit('saved', saved)
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'SSRF_BLOCKED') {
      targetSsrfError.value = err.message
      toastStore.push(err.message, 'error', 5200)
    } else {
      const msg = err instanceof Error ? err.message : '保存探针失败，请稍后重试'
      generalError.value = msg
      toastStore.push(msg, 'error')
    }
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/75 backdrop-blur-sm"
      @click.self="emit('close')"
    >
      <div
        class="glass-panel w-full max-w-2xl rounded-2xl border border-white/15 p-6 space-y-4 max-h-[92vh] overflow-y-auto fade-up"
      >
        <!-- Header -->
        <div class="flex items-start justify-between gap-3">
          <div>
            <h2 class="text-base font-bold text-white">
              {{ isEditMode ? `编辑探针 · ${currentMeta.label}` : '新增资产探针与配额监控' }}
            </h2>
            <p class="text-xs text-slate-400 mt-0.5">
              覆盖 {{ catalog.length }} 类 AI 模型余额、编程助手燃料表、公有云财务与域名证书 · 全程 AES-256-GCM 本地加密
            </p>
          </div>
          <button
            type="button"
            class="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition"
            @click="emit('close')"
          >
            <X class="w-4 h-4" />
          </button>
        </div>

        <!-- Catalog Category Filter + Search + Grid (Hidden in Edit Mode to keep form compact) -->
        <div v-if="!isEditMode" class="space-y-2.5">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="cat in CATEGORY_ORDER"
                :key="cat.id"
                type="button"
                class="px-2.5 py-1 rounded-lg text-[11px] border transition"
                :class="
                  selectedCategory === cat.id
                    ? 'bg-white text-slate-950 border-white font-semibold'
                    : 'btn-secondary'
                "
                @click="selectedCategory = cat.id"
              >
                {{ cat.label }}
              </button>
            </div>

            <div class="relative w-full sm:w-48">
              <Search class="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                v-model="searchQuery"
                type="text"
                placeholder="搜索 Kimi / 阿里云 / Claude..."
                class="w-full pl-8 pr-2.5 py-1.5 rounded-lg border border-white/15 bg-slate-950/70 text-xs text-white focus:outline-none focus:border-white/40"
              />
            </div>
          </div>

          <div class="grid grid-cols-2 sm:grid-cols-3 gap-2 max-h-48 overflow-y-auto pr-1">
            <button
              v-for="item in filteredCatalog"
              :key="item.probe_type"
              type="button"
              class="text-left px-3 py-2 rounded-xl border text-xs transition"
              :class="
                form.probe_type === item.probe_type
                  ? 'bg-white text-slate-950 border-white font-semibold shadow-sm'
                  : 'border-white/12 bg-white/[0.04] text-slate-300 hover:bg-white/10 hover:text-white'
              "
              @click="handleSelectType(item.probe_type)"
            >
              <div class="truncate">{{ item.label }}</div>
              <div
                class="text-[10px] mt-0.5 truncate"
                :class="form.probe_type === item.probe_type ? 'text-slate-600' : 'text-slate-500'"
              >
                {{ item.short_badge }}
              </div>
            </button>
          </div>
        </div>

        <!-- Current Template Capability Hint & Docs Link -->
        <div
          class="text-xs px-3.5 py-2.5 rounded-xl border leading-relaxed flex items-start justify-between gap-3"
          :class="
            isModeB
              ? 'border-amber-400/30 bg-amber-500/10 text-amber-200'
              : 'border-cyan-400/20 bg-cyan-500/[0.07] text-slate-300'
          "
        >
          <span>{{ currentMeta.hint }}</span>
          <a
            v-if="currentMeta.doc_url"
            :href="currentMeta.doc_url"
            target="_blank"
            rel="noopener noreferrer"
            class="shrink-0 inline-flex items-center gap-1 text-cyan-300 hover:underline font-medium"
          >
            <span>获取密钥</span>
            <ExternalLink class="w-3 h-3" />
          </a>
        </div>

        <form class="space-y-4 text-xs" @submit.prevent="handleSubmit">
          <!-- Name & Currency -->
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
            <div :class="allowCurrencySwitch ? 'sm:col-span-2' : 'sm:col-span-3'">
              <label class="block text-slate-300 mb-1.5">探针显示名称 *</label>
              <input
                v-model="form.name"
                type="text"
                maxlength="100"
                :placeholder="`例如：${currentMeta.label}`"
                class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white focus:outline-none focus:border-white/40"
              />
            </div>

            <div v-if="allowCurrencySwitch">
              <label class="block text-slate-300 mb-1.5">计价币种</label>
              <select
                v-model="form.currency"
                class="w-full px-3 py-2 rounded-xl border border-white/15 bg-slate-950/80 text-white focus:outline-none focus:border-white/40"
              >
                <option value="CNY">CNY (¥)</option>
                <option value="USD">USD ($)</option>
              </select>
            </div>
          </div>

          <!-- Dynamic Target Domain / Base URL with Inline SSRF Error -->
          <div v-if="showTargetField" class="space-y-1.5">
            <label class="block text-slate-300">
              {{ currentMeta.target_label || '目标站点地址 / 公网域名' }}
              {{ isTargetRequired ? '*' : '' }}
            </label>
            <input
              v-model="form.target"
              type="text"
              :placeholder="currentMeta.target_placeholder || 'https://api.example.com'"
              class="w-full px-3.5 py-2 rounded-xl border bg-slate-950/70 text-white font-mono focus:outline-none transition"
              :class="
                targetSsrfError
                  ? 'border-rose-500 ring-2 ring-rose-500/25 focus:border-rose-400'
                  : 'border-white/15 focus:border-white/40'
              "
              @input="targetSsrfError = null"
            />
            <div
              v-if="targetSsrfError"
              class="flex items-start gap-1.5 pt-1 text-xs font-medium text-rose-400"
              role="alert"
            >
              <ShieldAlert class="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
              <span>{{ targetSsrfError }}</span>
            </div>
          </div>

          <!-- Dual AK/SK Credential Inputs for Cloud Billing Providers -->
          <div v-if="!isInfra && currentMeta.dual_ak_sk" class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <div class="flex items-center justify-between mb-1.5">
                <label class="text-slate-300">{{ currentMeta.ak_label }} {{ isEditMode ? '' : '*' }}</label>
                <span v-if="isEditMode && initialData?.secret_mask" class="font-mono text-[11px] text-slate-400">
                  已存：{{ initialData.secret_mask }}
                </span>
              </div>
              <input
                v-model="form.ak_id"
                type="text"
                autocomplete="off"
                :placeholder="isEditMode ? '留空保持原凭证不变' : currentMeta.ak_placeholder"
                class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
              />
            </div>

            <div>
              <label class="block text-slate-300 mb-1.5">
                {{ currentMeta.sk_label }} {{ isEditMode ? '' : '*' }}
              </label>
              <input
                v-model="form.ak_secret"
                type="password"
                autocomplete="new-password"
                :placeholder="isEditMode ? '留空保持原密钥不变' : currentMeta.sk_placeholder"
                class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
              />
            </div>
          </div>

          <!-- Standard Single Secret Key Input -->
          <div v-else-if="!isInfra">
            <div class="flex items-center justify-between mb-1.5">
              <label class="text-slate-300">
                {{ currentMeta.secret_label || 'API Key / 访问令牌' }}
                {{ !isEditMode && currentMeta.requires_secret ? '*' : '' }}
              </label>
              <span v-if="isEditMode && initialData?.secret_mask" class="font-mono text-[11px] text-slate-400">
                当前凭证：{{ initialData.secret_mask }}
              </span>
            </div>
            <input
              v-model="form.secret"
              type="password"
              autocomplete="new-password"
              :placeholder="
                isEditMode
                  ? '留空保持原密钥不变，输入新值则重新加密覆盖'
                  : currentMeta.secret_placeholder
              "
              class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
            />
          </div>

          <!-- Dynamic Template Extension Fields (OneAPI UID / Local CLI Auth / Custom JSON Path) -->
          <div
            v-if="currentMeta.ext_fields.length > 0"
            class="p-3.5 rounded-xl border border-white/10 bg-white/[0.03] space-y-3"
          >
            <div
              v-for="field in currentMeta.ext_fields"
              :key="field.key"
              class="space-y-1"
            >
              <template v-if="field.input_type === 'checkbox'">
                <label class="inline-flex items-center gap-2 cursor-pointer text-slate-200 font-medium">
                  <input
                    type="checkbox"
                    :checked="form.ext_values[field.key] === 'true'"
                    class="rounded border-white/20 bg-slate-900 text-cyan-400 focus:ring-0"
                    @change="toggleExtCheckbox(field.key, ($event.target as HTMLInputElement).checked)"
                  />
                  <span>{{ field.label }}</span>
                </label>
                <p v-if="field.help_text" class="text-[11px] text-slate-400 pl-6">
                  {{ field.help_text }}
                </p>
              </template>

              <template v-else-if="field.input_type === 'select'">
                <label class="block text-slate-300">
                  {{ field.label }} {{ field.required ? '*' : '' }}
                </label>
                <select
                  v-model="form.ext_values[field.key]"
                  class="w-full px-3 py-2 rounded-xl border border-white/15 bg-slate-950/80 text-white focus:outline-none focus:border-white/40"
                >
                  <option v-for="opt in field.options" :key="opt.value" :value="opt.value">
                    {{ opt.label }}
                  </option>
                </select>
              </template>

              <template v-else>
                <label class="block text-slate-300">
                  {{ field.label }} {{ field.required ? '*' : '' }}
                </label>
                <input
                  v-model="form.ext_values[field.key]"
                  type="text"
                  :placeholder="field.placeholder"
                  class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
                />
                <p v-if="field.help_text" class="text-[11px] text-slate-400">
                  {{ field.help_text }}
                </p>
              </template>
            </div>
          </div>

          <!-- Thresholds, Budgets & Spike Guard -->
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label class="block text-slate-300 mb-1.5">
                <template v-if="isModeA">最低余额预警线 ({{ form.currency }}) *</template>
                <template v-else-if="isModeB">当月消耗告警线 (USD) *</template>
                <template v-else-if="isQuota">最低剩余配额预警线 (%) *</template>
                <template v-else>到期剩余安全天数 (天) *</template>
              </label>
              <input
                v-model.number="form.threshold_value"
                type="number"
                min="0"
                :max="isQuota ? 100 : undefined"
                :step="isInfra || isQuota ? '1' : '0.01'"
                class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
              />
            </div>

            <div v-if="isModeB">
              <label class="block text-slate-300 mb-1.5">月度总预算金额 (USD)</label>
              <input
                v-model.number="form.monthly_budget"
                type="number"
                min="0"
                step="0.01"
                placeholder="例如 100.00"
                class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
              />
            </div>

            <div v-if="supportsSpikeGuard">
              <label class="block text-slate-300 mb-1.5">
                单小时暴涨止损上限 ({{ isModeB ? 'USD' : form.currency }}，0 仅用动态均值)
              </label>
              <input
                v-model.number="form.hourly_spike_limit"
                type="number"
                min="0"
                step="0.01"
                placeholder="例如 20.00"
                class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
              />
            </div>

            <div>
              <label class="block text-slate-300 mb-1.5">自动巡检间隔</label>
              <select
                v-model.number="form.check_interval_min"
                class="w-full px-3 py-2 rounded-xl border border-white/15 bg-slate-950/80 text-white focus:outline-none focus:border-white/40"
              >
                <option :value="15">每 15 分钟（高频速率窗口）</option>
                <option :value="30">每 30 分钟</option>
                <option :value="60">每 1 小时（API 推荐）</option>
                <option :value="120">每 2 小时</option>
                <option :value="360">每 6 小时</option>
                <option :value="720">每 12 小时（域名/SSL 推荐）</option>
                <option :value="1440">每 24 小时</option>
              </select>
            </div>
          </div>

          <!-- Toggles -->
          <div class="flex flex-wrap items-center gap-5 pt-1">
            <label
              v-if="supportsSpikeGuard"
              class="inline-flex items-center gap-2 cursor-pointer text-slate-300"
            >
              <input
                v-model="form.spike_enabled"
                type="checkbox"
                class="rounded border-white/20 bg-slate-900 text-cyan-400 focus:ring-0"
              />
              <span>启用异常暴涨双重止损监控（单小时上限 + 7日均值 {{ appStore.defaultSpikeMultiplier }}x）</span>
            </label>

            <label class="inline-flex items-center gap-2 cursor-pointer text-slate-300">
              <input
                v-model="form.is_enabled"
                type="checkbox"
                class="rounded border-white/20 bg-slate-900 text-emerald-400 focus:ring-0"
              />
              <span>启用后台自动定时巡检</span>
            </label>
          </div>

          <!-- General Error Banner -->
          <div
            v-if="generalError"
            class="flex items-center gap-2 p-3 rounded-xl border border-rose-500/35 bg-rose-500/12 text-rose-200"
          >
            <AlertCircle class="w-4 h-4 shrink-0 text-rose-400" />
            <span>{{ generalError }}</span>
          </div>

          <!-- Footer Buttons -->
          <div class="flex items-center justify-end gap-2.5 pt-3 border-t border-white/10">
            <button
              type="button"
              class="btn-secondary px-4 py-2 text-xs font-medium"
              :disabled="saving"
              @click="emit('close')"
            >
              取消
            </button>
            <button type="submit" class="btn-primary px-4 py-2 text-xs" :disabled="saving">
              {{ saving ? (isEditMode ? '保存中...' : '安全校验并首次检测中...') : isEditMode ? '保存修改' : '创建并立即检测' }}
            </button>
          </div>
        </form>
      </div>
    </div>
  </Teleport>
</template>
