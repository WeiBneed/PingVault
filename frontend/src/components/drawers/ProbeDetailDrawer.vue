<script setup lang="ts">
/**
 * 资产探针详情右侧滑出抽屉（工程规范 §2.2 ProbeDetailDrawer / §5.4 / prototype.html L1094-L1190）：
 * - 打开时调用 `GET /api/v1/probes/{id}/detail` 获取完整元数据、近 7 天采样点与最近 30 条巡检日志；
 * - 展示 Split-Flap 核心指标、日均消耗与预计可用天数（Mode A）或月度预算剩余（Mode B）；
 * - 动态展示充赠余额拆分（DeepSeek / SiliconFlow / OpenRouter / OneAPI）或域名/TLS 颁发机构与精确到期时间；
 * - 展示暴涨止损监控开启状态、7 天交互式阈值曲线，以及底部快捷「立即重测 / 编辑配置 / 删除探针」按钮。
 */
import { Pencil, RefreshCw, Trash2, Zap } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import TrendLineChart from '@/components/charts/TrendLineChart.vue'
import SlideDrawer from '@/components/common/SlideDrawer.vue'
import SplitFlapText from '@/components/common/SplitFlapText.vue'
import { ApiClientError, checkProbe, deleteProbe, fetchProbeDetail } from '@/lib/api'
import { getCurrencySymbol } from '@/lib/format'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { ProbeDetailRead, ProbeHistoryLogItem, ProbeRead } from '@/types/api'

const PROBE_BADGE_MAP: Record<string, string> = {
  deepseek: 'Mode A · 官方余额',
  openrouter: 'Mode A · 官方余额',
  siliconflow: 'Mode A · 官方余额',
  moonshot: 'Mode A · 官方余额',
  zhipu: 'Mode A · 官方余额',
  oneapi: 'Mode A · 中转网关',
  litellm: 'Mode A · 聚合网关',
  aliyun_billing: '公有云 · 财务余额',
  tencent_billing: '公有云 · 财务余额',
  volcengine_billing: '公有云 · 财务余额',
  vultr: '海外云 · 财务余额',
  digitalocean: '海外云 · 当月账单',
  openai: 'Mode B · 当月消耗',
  anthropic: 'Mode B · 当月消耗',
  claude_code: '燃料表 · 剩余配额',
  github_copilot: '燃料表 · 剩余配额',
  cursor_quota: '燃料表 · 剩余配额',
  codex_cli: '燃料表 · 剩余配额',
  custom_json: '自定义 · JSON 提取',
  rdap: 'RDAP · 域名到期',
  ssl: 'TLS · 证书到期',
}

const props = defineProps<{
  open: boolean
  probeId: number | null
}>()

const emit = defineEmits<{
  close: []
  updated: [probe: ProbeRead]
  edit: [probe: ProbeRead]
  deleted: [probeId: number]
}>()

const appStore = useAppStore()
const toastStore = useToastStore()

const loading = ref(false)
const rechecking = ref(false)
const deleting = ref(false)
const loadError = ref<string | null>(null)
const detail = ref<ProbeDetailRead | null>(null)

const sym = computed(() => (detail.value ? getCurrencySymbol(detail.value.currency) : '¥'))

const chartStrokeColor = computed(() => {
  if (!detail.value) return '#22d3ee'
  if (detail.value.last_status === 'error') return '#fb7185'
  if (detail.value.last_status === 'warning') return '#fbbf24'
  if (detail.value.mode === 'usage') return '#818cf8'
  if (detail.value.mode === 'quota') return '#10b981'
  return '#22d3ee'
})

const flapVariant = computed<'normal' | 'warn' | 'danger'>(() => {
  if (!detail.value) return 'normal'
  if (detail.value.last_status === 'error') return 'danger'
  if (detail.value.last_status === 'warning') return 'warn'
  return 'normal'
})

const formattedPrimaryValue = computed(() => {
  const d = detail.value
  if (!d || d.last_value === null || d.last_value === undefined) return '--'
  if (d.mode === 'infra') return `${Math.round(d.last_value)}`
  if (d.mode === 'quota' || d.currency === 'PCT') return `${d.last_value.toFixed(1)}%`
  return `${sym.value}${d.last_value.toFixed(2)}`
})

/** 解析不同厂商专属元数据键值用于卡片底部拆解展示（充赠拆分 / 注册商 / 证书颁发者与精确到期日）。 */
const metaKvItems = computed<Array<{ label: string; value: string }>>(() => {
  const d = detail.value
  if (!d || !d.meta) return []
  const m = d.meta
  const items: Array<{ label: string; value: string }> = []

  if (d.probe_type === 'deepseek') {
    if (m.topped_up_balance !== undefined) items.push({ label: '充值余额', value: `¥${m.topped_up_balance}` })
    if (m.granted_balance !== undefined) items.push({ label: '赠送余额', value: `¥${m.granted_balance}` })
  } else if (d.probe_type === 'siliconflow') {
    if (m.chargeBalance !== undefined) items.push({ label: '充值余额', value: `${sym.value}${m.chargeBalance}` })
    if (m.giftBalance !== undefined) items.push({ label: '赠送余额', value: `${sym.value}${m.giftBalance}` })
  } else if (d.probe_type === 'openrouter') {
    if (m.total_credits !== undefined) items.push({ label: '累计总额度', value: `$${m.total_credits}` })
    if (m.total_usage !== undefined) items.push({ label: '历史总消耗', value: `$${m.total_usage}` })
  } else if (d.probe_type === 'oneapi') {
    if (m.oneapi_mode === 'user_self') {
      items.push({ label: '探测模式', value: `总钱包 (UID: ${m.oneapi_user_id || '-'})` })
      if (m.used_balance !== undefined) items.push({ label: '历史已消耗', value: `${sym.value}${m.used_balance}` })
    } else {
      if (m.hard_limit_usd !== undefined) items.push({ label: '令牌总额度', value: `${sym.value}${m.hard_limit_usd}` })
      if (m.used_usd !== undefined) items.push({ label: '已用额度', value: `${sym.value}${m.used_usd}` })
    }
  } else if (d.mode === 'quota') {
    if (m.five_hour_remaining_pct !== undefined) {
      items.push({ label: '5h 窗口剩余', value: `${m.five_hour_remaining_pct}%` })
    }
    if (m.weekly_remaining_pct !== undefined) {
      items.push({ label: '周窗口剩余', value: `${m.weekly_remaining_pct}%` })
    }
    if (m.quota_summary) {
      items.push({ label: '额度明细', value: String(m.quota_summary) })
    }
    if (m.plan) {
      items.push({ label: '订阅套餐', value: String(m.plan) })
    }
    if (m.reset_at) {
      items.push({ label: '窗口重置时间', value: String(m.reset_at) })
    }
  } else if (d.mode === 'infra') {
    if (m.issuer) items.push({ label: '证书颁发机构', value: String(m.issuer) })
    if (m.registrar) items.push({ label: '域名注册商', value: String(m.registrar) })
    if (m.expires_at) items.push({ label: '精确到期时间', value: formatFullIso(String(m.expires_at)) })
    if (m.is_self_signed === true) items.push({ label: '签名类型', value: '自签名证书' })
  } else {
    if (m.cash_balance !== undefined) items.push({ label: '现金余额', value: `${sym.value}${m.cash_balance}` })
    if (m.voucher_balance !== undefined) items.push({ label: '代金券余额', value: `${sym.value}${m.voucher_balance}` })
    if (m.give_balance !== undefined) items.push({ label: '赠送余额', value: `${sym.value}${m.give_balance}` })
    if (m.raw_total !== undefined) items.push({ label: '总额度', value: `${sym.value}${m.raw_total}` })
    if (m.raw_used !== undefined) items.push({ label: '已消耗', value: `${sym.value}${m.raw_used}` })
  }
  return items
})

async function loadDetail(): Promise<void> {
  if (!props.probeId) return
  loading.value = true
  loadError.value = null
  try {
    detail.value = await fetchProbeDetail(props.probeId)
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '获取探针详情失败'
  } finally {
    loading.value = false
  }
}

watch(
  () => [props.open, props.probeId] as const,
  ([isOpen, pid]) => {
    if (isOpen && pid) {
      void loadDetail()
    } else if (!isOpen) {
      detail.value = null
      loadError.value = null
    }
  },
  { immediate: true },
)

async function handleRecheck(): Promise<void> {
  if (!detail.value || rechecking.value) return
  rechecking.value = true
  try {
    const refreshedCard = await checkProbe(detail.value.id)
    emit('updated', refreshedCard)
    await appStore.refreshBadges()
    await loadDetail()
    if (refreshedCard.last_status === 'error' && refreshedCard.last_error) {
      toastStore.push(`重测异常：${refreshedCard.last_error}`, 'warning', 4500)
    } else {
      toastStore.push(`「${refreshedCard.name}」实时数据已刷新`, 'success')
    }
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'DUPLICATE_RUNNING') {
      toastStore.push('该探针正在检测中，请稍候', 'info')
    } else {
      toastStore.push(err instanceof Error ? err.message : '重测失败', 'error')
    }
  } finally {
    rechecking.value = false
  }
}

async function handleDelete(): Promise<void> {
  if (!detail.value || deleting.value) return
  if (!window.confirm(`确认删除探针「${detail.value.name}」及其全部巡检日志吗？`)) {
    return
  }
  deleting.value = true
  try {
    const targetId = detail.value.id
    const targetName = detail.value.name
    await deleteProbe(targetId)
    await appStore.refreshBadges()
    toastStore.push(`已删除探针「${targetName}」`, 'info')
    emit('deleted', targetId)
    emit('close')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '删除探针失败', 'error')
  } finally {
    deleting.value = false
  }
}

function formatFullIso(iso: string): string {
  const ts = Date.parse(iso)
  if (Number.isNaN(ts)) return iso
  const dt = new Date(ts)
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function formatLogTime(iso: string): string {
  const ts = Date.parse(iso)
  if (Number.isNaN(ts)) return iso
  const dt = new Date(ts)
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  const hh = String(dt.getHours()).padStart(2, '0')
  const mm = String(dt.getMinutes()).padStart(2, '0')
  return `${m}-${d} ${hh}:${mm}`
}

function formatLogValue(log: ProbeHistoryLogItem): string {
  if (log.value === null || log.value === undefined) return '探测失败'
  if (detail.value?.mode === 'infra') return `${Math.round(log.value)} 天`
  if (detail.value?.mode === 'quota' || detail.value?.currency === 'PCT') {
    return `${log.value.toFixed(1)}%`
  }
  return `${sym.value}${log.value.toFixed(2)}`
}

function formatLogDelta(log: ProbeHistoryLogItem): string {
  if (!detail.value || detail.value.mode === 'infra' || detail.value.mode === 'quota') {
    return log.status === 'ok' ? '正常' : log.status === 'warning' ? '预警' : '异常'
  }
  if (log.is_recharged) return '充值入账'
  if (log.delta_cost === null || log.delta_cost === undefined) return '-'
  if (log.delta_cost === 0) return `${sym.value}0.00`
  const numStr = log.delta_cost < 0.01 ? log.delta_cost.toFixed(4) : log.delta_cost.toFixed(2)
  return detail.value.mode === 'usage' ? `+${sym.value}${numStr}` : `-${sym.value}${numStr}`
}

function formatSpikeRuleDesc(d: ProbeDetailRead): string {
  const mult = `${appStore.defaultSpikeMultiplier}x`
  if (d.hourly_spike_limit && d.hourly_spike_limit > 0) {
    return `单小时 > ${sym.value}${d.hourly_spike_limit} 或 超近 7 日均值 ${mult}`
  }
  return `采样满 72h 且超底噪并超近 7 日均值 ${mult}`
}
</script>

<template>
  <SlideDrawer :open="open" width-class="w-[460px] max-w-full" @close="emit('close')">
    <!-- Loading Skeleton -->
    <div v-if="loading && !detail" class="py-12 text-center text-xs text-slate-400">
      正在加载 7 天趋势曲线与巡检日志...
    </div>

    <!-- Error State -->
    <div
      v-else-if="loadError && !detail"
      class="p-4 rounded-xl border border-rose-500/30 bg-rose-500/10 text-xs text-rose-200 space-y-3"
    >
      <div>{{ loadError }}</div>
      <button type="button" class="btn-secondary px-3 py-1.5 text-xs" @click="loadDetail">
        重新加载
      </button>
    </div>

    <!-- Drawer Main Content -->
    <template v-else-if="detail">
      <!-- Top Title & Status -->
      <div class="space-y-1.5">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-xs px-2 py-0.5 rounded-full bg-white/10 text-slate-300">
            {{ PROBE_BADGE_MAP[detail.probe_type] ?? detail.probe_type.toUpperCase() }}
          </span>
          <span
            class="text-xs font-semibold"
            :class="
              detail.last_status === 'error'
                ? 'text-rose-300'
                : detail.last_status === 'warning'
                  ? 'text-amber-300'
                  : 'text-emerald-300'
            "
          >
            {{
              detail.last_status === 'error'
                ? '● 异常 / 已过期'
                : detail.last_status === 'warning'
                  ? '● 预警中'
                  : '● 健康'
            }}
          </span>
        </div>
        <h2 class="text-lg font-bold text-white break-all">{{ detail.name }}</h2>
        <div class="text-xs font-mono text-slate-400 break-all">
          {{ detail.mode === 'infra' ? detail.target : detail.secret_mask || detail.target }}
        </div>
      </div>

      <!-- Core Metrics 2-Column Grid -->
      <div class="grid grid-cols-2 gap-3 text-xs">
        <div class="p-3.5 rounded-xl border border-white/10 bg-white/[0.03]">
          <div class="text-slate-400">
            {{
              detail.mode === 'usage'
                ? '本月官方已消耗'
                : detail.mode === 'quota'
                  ? '当前窗口剩余配额'
                  : detail.mode === 'balance'
                    ? '当前官方余额'
                    : '剩余有效期'
            }}
          </div>
          <div class="mt-1.5 flex items-baseline gap-1">
            <SplitFlapText :value="formattedPrimaryValue" :variant="flapVariant" size="md" />
            <span v-if="detail.mode === 'infra'" class="text-slate-400">天</span>
          </div>
        </div>

        <div class="p-3.5 rounded-xl border border-white/10 bg-white/[0.03]">
          <div class="text-slate-400">
            {{
              detail.mode === 'usage'
                ? '月度预算剩余'
                : detail.mode === 'balance'
                  ? '按近 7 日速度预计可用'
                  : '安全告警阈值'
            }}
          </div>
          <div class="text-base font-bold font-mono text-white mt-1.5">
            <template v-if="detail.mode === 'usage'">
              {{
                detail.monthly_budget !== null
                  ? `${sym}${Math.max(0, detail.monthly_budget - (detail.last_value ?? 0)).toFixed(2)}`
                  : `告警线 ${sym}${detail.threshold_value.toFixed(2)}`
              }}
            </template>
            <template v-else-if="detail.mode === 'balance'">
              {{ detail.estimated_days_left !== null ? `约 ${detail.estimated_days_left.toFixed(1)} 天` : '消耗极低 / 待积累' }}
            </template>
            <template v-else-if="detail.mode === 'quota'">≤ {{ detail.threshold_value }}%</template>
            <template v-else>{{ detail.threshold_value }} 天</template>
          </div>
          <div v-if="detail.daily_avg_cost !== null && detail.mode !== 'infra'" class="text-[11px] text-slate-400 mt-0.5">
            日均消耗约 {{ sym }}{{ detail.daily_avg_cost.toFixed(2) }}
          </div>
        </div>
      </div>

      <!-- 7-Day Interactive Trend Curve + Split Balance / Cert Issuer Breakdown -->
      <div class="p-4 rounded-2xl border border-white/10 bg-white/[0.03] space-y-2.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-bold text-white">
            {{
              detail.mode === 'usage'
                ? '近 7 天累计消耗曲线'
                : detail.mode === 'balance'
                  ? '近 7 天余额变化曲线'
                  : '到期倒计时走势'
            }}
          </span>
          <span class="text-[11px] text-slate-400 font-mono">
            每 {{ detail.check_interval_min >= 60 ? `${detail.check_interval_min / 60} 小时` : `${detail.check_interval_min} 分钟` }}自动采样
          </span>
        </div>

        <TrendLineChart
          :points="detail.trend_7d"
          :threshold="detail.threshold_value"
          :stroke-color="chartStrokeColor"
          :currency="detail.currency"
          :mode="detail.mode"
        />

        <!-- Dynamic Breakdown Grid (DeepSeek/SiliconFlow Topped-up vs Gift / SSL Issuer & Expiry) -->
        <div
          v-if="metaKvItems.length > 0"
          class="grid grid-cols-2 gap-2 pt-2.5 border-t border-white/10 text-[11px] text-slate-400"
        >
          <div v-for="(kv, idx) in metaKvItems" :key="idx" class="truncate" :title="kv.value">
            {{ kv.label }}：<span class="text-white font-mono">{{ kv.value }}</span>
          </div>
        </div>
      </div>

      <!-- Spike Protection Status Banner (Mode A & Mode B) -->
      <div
        v-if="detail.mode === 'balance' || detail.mode === 'usage'"
        class="p-3.5 rounded-xl border border-white/10 bg-white/[0.03] flex items-center justify-between gap-3 text-xs"
      >
        <div class="min-w-0">
          <div class="font-semibold text-white inline-flex items-center gap-1">
            <Zap class="w-3.5 h-3.5 text-amber-300 shrink-0" />
            <span>异常暴涨止损监控</span>
          </div>
          <div class="text-[11px] text-slate-400 mt-0.5">
            {{ formatSpikeRuleDesc(detail) }} · 触发立即推送通知渠道
          </div>
        </div>
        <span
          class="text-xs px-2 py-0.5 rounded font-medium shrink-0"
          :class="
            detail.spike_enabled
              ? 'bg-emerald-500/20 text-emerald-300'
              : 'bg-slate-700/60 text-slate-400'
          "
        >
          {{ detail.spike_enabled ? '已开启' : '已关闭' }}
        </span>
      </div>

      <!-- Recent 30 Probe History Logs -->
      <div class="space-y-2.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-bold text-white">最近巡检日志（近 {{ detail.history_logs.length }} 条）</span>
          <span v-if="detail.consecutive_failures > 0" class="text-rose-300 font-mono">
            连续失败 {{ detail.consecutive_failures }} 次
          </span>
        </div>

        <div
          v-if="detail.history_logs.length === 0"
          class="rounded-xl border border-white/10 bg-white/[0.02] p-4 text-center text-xs text-slate-400"
        >
          暂无历史采样记录
        </div>

        <div
          v-else
          class="divide-y divide-white/10 rounded-xl border border-white/10 bg-white/[0.02] px-3 text-xs max-h-64 overflow-y-auto"
        >
          <div
            v-for="log in detail.history_logs"
            :key="log.id"
            class="py-2.5 space-y-1"
          >
            <div class="flex items-center justify-between gap-2">
              <div>
                <span class="font-mono text-slate-300">{{ formatLogTime(log.checked_at) }}</span>
                <span class="ml-2 text-[11px] text-slate-500 font-mono">{{ log.latency_ms }}ms</span>
              </div>
              <div class="flex items-center gap-2.5 font-mono">
                <span :class="log.status === 'error' ? 'text-rose-300' : 'text-white'">
                  {{ formatLogValue(log) }}
                </span>
                <span
                  class="text-[11px]"
                  :class="log.is_recharged ? 'text-emerald-300' : 'text-slate-400'"
                >
                  {{ formatLogDelta(log) }}
                </span>
                <span
                  class="w-2 h-2 rounded-full shrink-0"
                  :class="
                    log.status === 'error'
                      ? 'bg-rose-400'
                      : log.status === 'warning'
                        ? 'bg-amber-400'
                        : 'bg-emerald-400'
                  "
                />
              </div>
            </div>
            <div v-if="log.error_message" class="text-[11px] text-rose-300/90 break-words">
              {{ log.error_message }}
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- Drawer Footer Quick Actions -->
    <template #footer>
      <div v-if="detail" class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="btn-primary text-xs px-3.5 py-2 inline-flex items-center gap-1.5"
          :disabled="rechecking"
          @click="handleRecheck"
        >
          <RefreshCw class="w-3.5 h-3.5" :class="rechecking ? 'animate-spin' : ''" />
          <span>{{ rechecking ? '重测中...' : '立即重测' }}</span>
        </button>

        <button
          type="button"
          class="btn-secondary text-xs px-3 py-2 inline-flex items-center gap-1"
          @click="emit('edit', detail)"
        >
          <Pencil class="w-3.5 h-3.5" />
          <span>编辑配置</span>
        </button>

        <button
          type="button"
          class="px-2.5 py-2 rounded-lg border border-rose-500/30 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20 text-xs inline-flex items-center gap-1 transition"
          :disabled="deleting"
          @click="handleDelete"
        >
          <Trash2 class="w-3.5 h-3.5" />
          <span>删除</span>
        </button>
      </div>
    </template>
  </SlideDrawer>
</template>
