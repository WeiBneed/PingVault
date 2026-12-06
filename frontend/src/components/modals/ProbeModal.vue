<script setup lang="ts">
/**
 * 新增 / 编辑资产探针动态表单弹窗（工程规范 §2.2 ProbeModal / §5.4 / §7.2 SSRF_BLOCKED / 附录 D-04）：
 * - 按 `probe_type` 实时切换 Mode A（官方余额）、Mode B（组织当月消耗账单）与 Infra（RDAP/TLS 免 Key 到期天数）专属字段；
 * - OneAPI 额外提供中转站 Base URL 与可选 User ID（附录 D-01 双模式），SiliconFlow 支持可选国际站 URL 覆盖；
 * - 域名/SSL 新建时自动预填全局 `defaultInfraRemindDays`（默认 14 天）；
 * - 编辑态 API Key 留空保持原加密凭证不变；
 * - 若后端返回 `400 SSRF_BLOCKED`，在目标 URL/域名输入框正下方常驻标红展示安全阻断原因，同时弹出红色 Toast。
 */
import { AlertCircle, ShieldAlert, X } from 'lucide-vue-next'
import { computed, reactive, ref, watch } from 'vue'
import { ApiClientError, createProbe, updateProbe } from '@/lib/api'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { ProbeCurrency, ProbeMode, ProbeRead, ProbeType } from '@/types/api'

interface ProbeTypeMeta {
  type: ProbeType
  label: string
  mode: ProbeMode
  defaultCurrency: ProbeCurrency
  defaultThreshold: number
  defaultBudget: number | null
  defaultSpikeLimit: number | null
  defaultInterval: number
  secretPlaceholder: string
  hint: string
}

const PROBE_TYPES: ProbeTypeMeta[] = [
  {
    type: 'deepseek',
    label: 'DeepSeek 官方余额',
    mode: 'balance',
    defaultCurrency: 'CNY',
    defaultThreshold: 10,
    defaultBudget: null,
    defaultSpikeLimit: 20,
    defaultInterval: 60,
    secretPlaceholder: 'sk-xxxxxxxxxxxxxxxx',
    hint: 'Mode A 余额直查：查询 /user/balance 实时余额并自动拆分充值额与赠金。',
  },
  {
    type: 'openrouter',
    label: 'OpenRouter 余额',
    mode: 'balance',
    defaultCurrency: 'USD',
    defaultThreshold: 5,
    defaultBudget: null,
    defaultSpikeLimit: 10,
    defaultInterval: 60,
    secretPlaceholder: 'sk-or-v1-xxxxxxxxxxxxxxxx',
    hint: 'Mode A 余额直查：通过 /api/v1/credits 精确计算剩余可用美元额度。',
  },
  {
    type: 'siliconflow',
    label: '硅基流动 (SiliconFlow)',
    mode: 'balance',
    defaultCurrency: 'CNY',
    defaultThreshold: 15,
    defaultBudget: null,
    defaultSpikeLimit: 25,
    defaultInterval: 60,
    secretPlaceholder: 'sk-xxxxxxxxxxxxxxxx',
    hint: 'Mode A 余额直查：默认连接国内站 api.siliconflow.cn，可选覆盖为国际站。',
  },
  {
    type: 'oneapi',
    label: 'OneAPI / NewAPI 中转站',
    mode: 'balance',
    defaultCurrency: 'USD',
    defaultThreshold: 5,
    defaultBudget: null,
    defaultSpikeLimit: 15,
    defaultInterval: 60,
    secretPlaceholder: 'sk-xxxx 或系统访问令牌',
    hint: 'Mode A 双模式：留空 User ID 查令牌额度；填写 User ID 则查账户总钱包真实余额。',
  },
  {
    type: 'openai',
    label: 'OpenAI 组织账单',
    mode: 'usage',
    defaultCurrency: 'USD',
    defaultThreshold: 80,
    defaultBudget: 100,
    defaultSpikeLimit: 15,
    defaultInterval: 60,
    secretPlaceholder: 'sk-admin-xxxxxxxxxxxxxxxx',
    hint: 'Mode B 消耗账单：普通推理 Key 无权查账单，必须填写组织级只读 Admin Key (sk-admin-)。',
  },
  {
    type: 'anthropic',
    label: 'Anthropic 组织账单',
    mode: 'usage',
    defaultCurrency: 'USD',
    defaultThreshold: 80,
    defaultBudget: 100,
    defaultSpikeLimit: 15,
    defaultInterval: 60,
    secretPlaceholder: 'sk-ant-admin01-xxxxxxxxxxxxxxxx',
    hint: 'Mode B 消耗账单：调用 /v1/organizations/cost_report，需使用组织级 Admin Key (sk-ant-admin)。',
  },
  {
    type: 'rdap',
    label: '域名到期 (RDAP)',
    mode: 'infra',
    defaultCurrency: 'DAYS',
    defaultThreshold: 14,
    defaultBudget: null,
    defaultSpikeLimit: null,
    defaultInterval: 720,
    secretPlaceholder: '',
    hint: '免凭证探测：自动提取注册根域名并通过 IANA RDAP 注册局查询精确到期剩余天数。',
  },
  {
    type: 'ssl',
    label: 'TLS / SSL 证书到期',
    mode: 'infra',
    defaultCurrency: 'DAYS',
    defaultThreshold: 14,
    defaultBudget: null,
    defaultSpikeLimit: null,
    defaultInterval: 720,
    secretPlaceholder: '',
    hint: '免凭证探测：异步 TLS SNI 握手提取 X.509 证书，即使已过期或自签名也能算出精确负天数。',
  },
]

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

const saving = ref(false)
const generalError = ref<string | null>(null)
const targetSsrfError = ref<string | null>(null)

const isEditMode = computed(() => Boolean(props.initialData))

const form = reactive({
  name: '',
  probe_type: 'deepseek' as ProbeType,
  target: '',
  secret: '',
  currency: 'CNY' as ProbeCurrency,
  threshold_value: 10,
  monthly_budget: 100 as number | null,
  hourly_spike_limit: 20 as number | null,
  spike_enabled: true,
  is_enabled: true,
  check_interval_min: 60,
  oneapi_user_id: '',
})

const currentMeta = computed<ProbeTypeMeta>(() => {
  return PROBE_TYPES.find((m) => m.type === form.probe_type) ?? PROBE_TYPES[0]!
})

const isModeA = computed(() => currentMeta.value.mode === 'balance')
const isModeB = computed(() => currentMeta.value.mode === 'usage')
const isInfra = computed(() => currentMeta.value.mode === 'infra')
const showTargetField = computed(
  () =>
    form.probe_type === 'oneapi' ||
    form.probe_type === 'siliconflow' ||
    form.probe_type === 'rdap' ||
    form.probe_type === 'ssl',
)
const isTargetRequired = computed(
  () => form.probe_type === 'oneapi' || form.probe_type === 'rdap' || form.probe_type === 'ssl',
)
const allowCurrencySwitch = computed(
  () => form.probe_type === 'oneapi' || form.probe_type === 'siliconflow',
)

function applyTypeDefaults(type: ProbeType): void {
  const meta = PROBE_TYPES.find((m) => m.type === type) ?? PROBE_TYPES[0]!
  form.probe_type = type
  form.currency = meta.defaultCurrency
  form.threshold_value =
    meta.mode === 'infra' ? appStore.defaultInfraRemindDays || 14 : meta.defaultThreshold
  form.monthly_budget = meta.defaultBudget
  form.hourly_spike_limit = meta.defaultSpikeLimit
  form.spike_enabled = meta.mode !== 'infra'
  form.check_interval_min = meta.defaultInterval
  targetSsrfError.value = null
  generalError.value = null
}

function resetForm(): void {
  targetSsrfError.value = null
  generalError.value = null

  if (props.initialData) {
    const p = props.initialData
    form.name = p.name
    form.probe_type = (p.probe_type as ProbeType) || 'deepseek'
    form.target = p.target || ''
    form.secret = ''
    form.currency = (p.currency as ProbeCurrency) || 'CNY'
    form.threshold_value = p.threshold_value
    form.monthly_budget = p.monthly_budget
    form.hourly_spike_limit = p.hourly_spike_limit
    form.spike_enabled = p.spike_enabled
    form.is_enabled = p.is_enabled
    form.check_interval_min = p.check_interval_min
    form.oneapi_user_id = String(p.meta?.oneapi_user_id ?? '')
  } else {
    const startType = props.presetType ?? 'deepseek'
    form.name = props.presetTarget ? props.presetTarget.trim() : ''
    form.target = props.presetTarget ? props.presetTarget.trim() : ''
    form.secret = ''
    form.is_enabled = true
    form.oneapi_user_id = ''
    applyTypeDefaults(startType)
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      resetForm()
    }
  },
  { immediate: true },
)

function handleSelectType(type: ProbeType): void {
  if (isEditMode.value) return
  const prevTarget = form.target
  applyTypeDefaults(type)
  if (!isTargetRequired.value && type !== 'siliconflow') {
    form.target = ''
  } else {
    form.target = prevTarget
  }
}

async function handleSubmit(): Promise<void> {
  generalError.value = null
  targetSsrfError.value = null

  const cleanName = form.name.trim()
  const cleanTarget = form.target.trim()
  const cleanSecret = form.secret.trim()

  if (!cleanName) {
    generalError.value = '请填写探针显示名称'
    return
  }
  if (isTargetRequired.value && !cleanTarget) {
    targetSsrfError.value =
      form.probe_type === 'oneapi' ? '请填写 OneAPI / NewAPI 站点 Base URL' : '请填写要探测的目标公网域名'
    return
  }
  if (!isInfra.value && !isEditMode.value && !cleanSecret) {
    generalError.value = isModeB.value ? '请填写组织级只读 Admin API Key' : '请填写有效的 API Key'
    return
  }

  saving.value = true
  try {
    const extConfig: Record<string, unknown> = {}
    if (form.probe_type === 'oneapi') {
      extConfig.oneapi_user_id = form.oneapi_user_id.trim()
    }

    let saved: ProbeRead
    if (isEditMode.value && props.initialData) {
      saved = await updateProbe(props.initialData.id, {
        name: cleanName,
        target: showTargetField.value ? cleanTarget : '',
        secret: cleanSecret || null,
        currency: isInfra.value ? 'DAYS' : form.currency,
        threshold_value: Number(form.threshold_value),
        monthly_budget: isModeB.value && form.monthly_budget !== null ? Number(form.monthly_budget) : null,
        hourly_spike_limit:
          !isInfra.value && form.hourly_spike_limit !== null && form.hourly_spike_limit > 0
            ? Number(form.hourly_spike_limit)
            : null,
        spike_enabled: !isInfra.value ? form.spike_enabled : false,
        is_enabled: form.is_enabled,
        check_interval_min: Number(form.check_interval_min),
        ext_config: form.probe_type === 'oneapi' ? extConfig : undefined,
      })
      toastStore.push(`已更新探针「${saved.name}」`, 'success')
    } else {
      saved = await createProbe({
        name: cleanName,
        probe_type: form.probe_type,
        target: showTargetField.value ? cleanTarget : '',
        secret: isInfra.value ? null : cleanSecret,
        currency: isInfra.value ? 'DAYS' : form.currency,
        threshold_value: Number(form.threshold_value),
        monthly_budget: isModeB.value && form.monthly_budget !== null ? Number(form.monthly_budget) : null,
        hourly_spike_limit:
          !isInfra.value && form.hourly_spike_limit !== null && form.hourly_spike_limit > 0
            ? Number(form.hourly_spike_limit)
            : null,
        spike_enabled: !isInfra.value ? form.spike_enabled : false,
        is_enabled: form.is_enabled,
        check_interval_min: Number(form.check_interval_min),
        ext_config: extConfig,
      })
      if (saved.last_status === 'error' && saved.last_error) {
        toastStore.push(`探针已创建，但首次探测异常：${saved.last_error}`, 'warning', 5200)
      } else {
        toastStore.push(`探针「${saved.name}」创建并首次检测完成`, 'success')
      }
    }

    emit('saved', saved)
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'SSRF_BLOCKED') {
      // 工程规范 §7.2 硬性红线：目标框标红并在输入框正下方常驻展示 SSRF 拦截原因，同时弹红色 Toast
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
        class="glass-panel w-full max-w-xl rounded-2xl border border-white/15 p-6 space-y-5 max-h-[90vh] overflow-y-auto fade-up"
      >
        <!-- Header -->
        <div class="flex items-start justify-between gap-3">
          <div>
            <h2 class="text-base font-bold text-white">
              {{ isEditMode ? '编辑资产探针' : '新增资产探针与 API 监控' }}
            </h2>
            <p class="text-xs text-slate-400 mt-0.5">
              所有 API Key 经本地 AES-256-GCM 加密存储，外部探测全程强制启用 SSRF 内网隔离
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

        <!-- Probe Type Selector (Locked on edit) -->
        <div class="space-y-2">
          <label class="block text-xs font-medium text-slate-300">探针协议类型</label>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <button
              v-for="item in PROBE_TYPES"
              :key="item.type"
              type="button"
              :disabled="isEditMode"
              class="text-left px-2.5 py-2 rounded-xl border text-xs transition"
              :class="
                form.probe_type === item.type
                  ? 'bg-white text-slate-950 border-white font-semibold'
                  : isEditMode
                    ? 'border-white/10 bg-white/[0.02] text-slate-500 cursor-not-allowed'
                    : 'border-white/12 bg-white/[0.04] text-slate-300 hover:bg-white/10 hover:text-white'
              "
              @click="handleSelectType(item.type)"
            >
              <div class="truncate">{{ item.label.split(' ')[0] }}</div>
              <div
                class="text-[10px] mt-0.5 truncate"
                :class="form.probe_type === item.type ? 'text-slate-600' : 'text-slate-500'"
              >
                {{ item.mode === 'balance' ? 'Mode A 余额' : item.mode === 'usage' ? 'Mode B 账单' : '免凭证到期' }}
              </div>
            </button>
          </div>
          <div
            class="text-xs px-3 py-2 rounded-xl border leading-relaxed"
            :class="
              isModeB
                ? 'border-amber-400/30 bg-amber-500/10 text-amber-200'
                : 'border-cyan-400/20 bg-cyan-500/[0.07] text-slate-300'
            "
          >
            {{ currentMeta.hint }}
          </div>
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
                :placeholder="isInfra ? '例如：subradar.dev 生产证书' : '例如：DeepSeek 主力推理 Key'"
                class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white focus:outline-none focus:border-white/40"
              />
            </div>

            <div v-if="allowCurrencySwitch">
              <label class="block text-slate-300 mb-1.5">计价币种</label>
              <select
                v-model="form.currency"
                class="w-full px-3 py-2 rounded-xl border border-white/15 bg-slate-950/80 text-white focus:outline-none focus:border-white/40"
              >
                <option value="USD">USD ($)</option>
                <option value="CNY">CNY (¥)</option>
              </select>
            </div>
          </div>

          <!-- Dynamic Target Domain / Base URL with Inline SSRF Error -->
          <div v-if="showTargetField" class="space-y-1.5">
            <label class="block text-slate-300">
              <template v-if="form.probe_type === 'oneapi'">中转站 Base URL *</template>
              <template v-else-if="form.probe_type === 'siliconflow'">
                自定义站点端点（可选，留空默认国内站 api.siliconflow.cn）
              </template>
              <template v-else-if="form.probe_type === 'rdap'">目标公网域名 *</template>
              <template v-else>目标主机域名（支持 host:port，默认 443）*</template>
            </label>
            <input
              v-model="form.target"
              type="text"
              :placeholder="
                form.probe_type === 'oneapi'
                  ? 'https://api.your-relay.com'
                  : form.probe_type === 'siliconflow'
                    ? '国际站可填 https://api.siliconflow.com'
                    : form.probe_type === 'rdap'
                      ? 'subradar.dev'
                      : 'blog.example.com 或 example.com:443'
              "
              class="w-full px-3.5 py-2 rounded-xl border bg-slate-950/70 text-white font-mono focus:outline-none transition"
              :class="
                targetSsrfError
                  ? 'border-rose-500 ring-2 ring-rose-500/25 focus:border-rose-400'
                  : 'border-white/15 focus:border-white/40'
              "
              @input="targetSsrfError = null"
            />
            <!-- Inline Persistent Red SSRF Block Message -->
            <div
              v-if="targetSsrfError"
              class="flex items-start gap-1.5 pt-1 text-xs font-medium text-rose-400"
              role="alert"
            >
              <ShieldAlert class="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
              <span>{{ targetSsrfError }}</span>
            </div>
          </div>

          <!-- OneAPI Optional User ID (D-01 Dual Mode) -->
          <div v-if="form.probe_type === 'oneapi'">
            <label class="block text-slate-300 mb-1.5">
              NewAPI 用户 ID（可选，填写后附带 <code class="text-cyan-300">New-Api-User</code> 查询账户总钱包余额）
            </label>
            <input
              v-model="form.oneapi_user_id"
              type="text"
              placeholder="留空走标准 sk- 令牌计费接口；查总钱包请填数字 User ID（如 1024）"
              class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
            />
          </div>

          <!-- Secret Key Input (Mode A & Mode B) -->
          <div v-if="!isInfra">
            <div class="flex items-center justify-between mb-1.5">
              <label class="text-slate-300">
                {{ isModeB ? '组织级只读 Admin API Key' : 'API Key / 访问令牌' }}
                {{ isEditMode ? '' : '*' }}
              </label>
              <span v-if="isEditMode && initialData?.secret_mask" class="font-mono text-[11px] text-slate-400">
                当前凭证：{{ initialData.secret_mask }}
              </span>
            </div>
            <input
              v-model="form.secret"
              type="password"
              autocomplete="new-password"
              :placeholder="isEditMode ? '留空保持原密钥不变，输入新值则覆盖加密' : currentMeta.secretPlaceholder"
              class="w-full px-3.5 py-2 rounded-xl border border-white/15 bg-slate-950/70 text-white font-mono focus:outline-none focus:border-white/40"
            />
          </div>

          <!-- Thresholds, Budgets & Spike Guard -->
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label class="block text-slate-300 mb-1.5">
                <template v-if="isModeA">最低余额预警线 ({{ form.currency }}) *</template>
                <template v-else-if="isModeB">当月消耗告警线 (USD) *</template>
                <template v-else>到期剩余安全天数 (天) *</template>
              </label>
              <input
                v-model.number="form.threshold_value"
                type="number"
                min="0"
                :step="isInfra ? '1' : '0.01'"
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

            <div v-if="!isInfra">
              <label class="block text-slate-300 mb-1.5">
                单小时绝对暴涨止损上限 ({{ isModeB ? 'USD' : form.currency }}，0 或留空仅用动态 3 倍均值)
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
              <label class="block text-slate-300 mb-1.5">自动巡检间隔（分钟）</label>
              <select
                v-model.number="form.check_interval_min"
                class="w-full px-3 py-2 rounded-xl border border-white/15 bg-slate-950/80 text-white focus:outline-none focus:border-white/40"
              >
                <option :value="30">每 30 分钟</option>
                <option :value="60">每 1 小时（API 推荐）</option>
                <option :value="360">每 6 小时</option>
                <option :value="720">每 12 小时（域名/SSL 推荐）</option>
                <option :value="1440">每 24 小时</option>
              </select>
            </div>
          </div>

          <!-- Toggles -->
          <div class="flex flex-wrap items-center gap-5 pt-1">
            <label v-if="!isInfra" class="inline-flex items-center gap-2 cursor-pointer text-slate-300">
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
