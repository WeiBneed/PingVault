<script setup lang="ts">
/**
 * 页面 3：资产探针与 API 监控台（工程规范 §5.4 / §10.2 / prototype.html L821-L942）：
 * - 顶部 4 分类 Tab（全部 / 余额直查 Mode A / 消耗量账单 Mode B / 域名与 SSL）+ 右上角常驻厂商能力说明悬浮气泡；
 * - 提供「全部立即检测」并发扫描、「新增探针」弹窗，以及原型同款快速域名/SSL 添加与 SSRF 拦截验证栏；
 * - 每张探针卡展示 Split-Flap 翻页数值、Mode B 月度预算进度条与剩余估算、20 格心跳色块条及 104×32 微缩折线；
 * - 克制使用电流边框：扫描中激活 `cyan`，预警激活 `warn`，故障/已过期激活 `danger`，健康卡片保持清爽毛玻璃。
 */
import {
  AlertTriangle,
  Pencil,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Zap,
} from 'lucide-vue-next'
import { computed, onMounted, reactive, ref } from 'vue'
import SparklineChart from '@/components/charts/SparklineChart.vue'
import ElectricBorderCard from '@/components/common/ElectricBorderCard.vue'
import EmptyStateCard from '@/components/common/EmptyStateCard.vue'
import SplitFlapText from '@/components/common/SplitFlapText.vue'
import ProbeDetailDrawer from '@/components/drawers/ProbeDetailDrawer.vue'
import ProbeModal from '@/components/modals/ProbeModal.vue'
import {
  ApiClientError,
  checkAllProbes,
  checkProbe,
  createProbe,
  deleteProbe,
  fetchProbes,
  seedDemoData,
} from '@/lib/api'
import { formatRelativeCheckedAt, getCurrencySymbol } from '@/lib/format'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { ProbeHeartbeatItem, ProbeMode, ProbeRead, ProbeType } from '@/types/api'

type ProbeTabId = 'all' | ProbeMode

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

const appStore = useAppStore()
const toastStore = useToastStore()

const loading = ref(false)
const checkingAll = ref(false)
const seedingDemo = ref(false)
const probes = ref<ProbeRead[]>([])
const activeTab = ref<ProbeTabId>('all')
const probingIds = reactive(new Set<number>())

// 新增/编辑弹窗状态
const modalOpen = ref(false)
const editingProbe = ref<ProbeRead | null>(null)
const presetTarget = ref('')
const presetType = ref<ProbeType>('deepseek')

// 探针详情抽屉状态
const detailDrawerOpen = ref(false)
const selectedProbeId = ref<number | null>(null)

// 原型同款快速添加域名 / SSL 探针栏（含行内 SSRF 标红反馈）
const quickTarget = ref('')
const quickType = ref<'ssl' | 'rdap'>('ssl')
const quickAdding = ref(false)
const quickSsrfError = ref<string | null>(null)

const tabs = computed(() => {
  const allCount = probes.value.length
  const balanceCount = probes.value.filter((p) => p.mode === 'balance').length
  const quotaCount = probes.value.filter((p) => p.mode === 'quota').length
  const usageCount = probes.value.filter((p) => p.mode === 'usage').length
  const infraCount = probes.value.filter((p) => p.mode === 'infra').length
  return [
    { id: 'all' as ProbeTabId, label: `全部 (${allCount})` },
    { id: 'balance' as ProbeTabId, label: `余额直查 (${balanceCount})` },
    { id: 'quota' as ProbeTabId, label: `编程配额 % (${quotaCount})` },
    { id: 'usage' as ProbeTabId, label: `消耗账单 (${usageCount})` },
    { id: 'infra' as ProbeTabId, label: `域名与 SSL (${infraCount})` },
  ]
})

const filteredProbes = computed(() => {
  if (activeTab.value === 'all') return probes.value
  return probes.value.filter((p) => p.mode === activeTab.value)
})

async function loadProbes(): Promise<void> {
  loading.value = true
  try {
    probes.value = await fetchProbes()
  } catch (err) {
    const msg = err instanceof Error ? err.message : '加载资产探针列表失败'
    toastStore.push(msg, 'error')
  } finally {
    loading.value = false
  }
}

function replaceProbeInList(updated: ProbeRead): void {
  const idx = probes.value.findIndex((item) => item.id === updated.id)
  if (idx >= 0) {
    probes.value[idx] = updated
  } else {
    probes.value.push(updated)
  }
}

function openCreateModal(type: ProbeType = 'deepseek', target = ''): void {
  editingProbe.value = null
  presetType.value = type
  presetTarget.value = target
  modalOpen.value = true
}

function openEditModal(probe: ProbeRead): void {
  detailDrawerOpen.value = false
  editingProbe.value = probe
  modalOpen.value = true
}

function openDetailDrawer(probeId: number): void {
  selectedProbeId.value = probeId
  detailDrawerOpen.value = true
}

function handleDrawerDeleted(deletedId: number): void {
  probes.value = probes.value.filter((p) => p.id !== deletedId)
}

async function handleModalSaved(saved: ProbeRead): Promise<void> {
  modalOpen.value = false
  replaceProbeInList(saved)
  await appStore.refreshBadges()
}

async function handleQuickAddInfra(): Promise<void> {
  quickSsrfError.value = null
  const target = quickTarget.value.trim()
  if (!target) {
    quickSsrfError.value = '请输入公网域名（如 github.com）'
    return
  }

  quickAdding.value = true
  try {
    const created = await createProbe({
      name: target,
      probe_type: quickType.value,
      target,
      currency: 'DAYS',
      threshold_value: appStore.defaultInfraRemindDays || 14,
      spike_enabled: false,
      is_enabled: true,
      check_interval_min: 720,
    })
    quickTarget.value = ''
    replaceProbeInList(created)
    await appStore.refreshBadges()
    if (created.last_status === 'error' && created.last_error) {
      toastStore.push(`已添加「${created.name}」，检测提示：${created.last_error}`, 'warning', 4800)
    } else {
      toastStore.push(`已添加并完成检测：${created.name}`, 'success')
    }
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'SSRF_BLOCKED') {
      quickSsrfError.value = err.message
      toastStore.push(err.message, 'error', 5000)
    } else {
      const msg = err instanceof Error ? err.message : '快速添加探针失败'
      quickSsrfError.value = msg
      toastStore.push(msg, 'error')
    }
  } finally {
    quickAdding.value = false
  }
}

async function handleRunSingleProbe(probe: ProbeRead): Promise<void> {
  if (probingIds.has(probe.id)) return
  probingIds.add(probe.id)
  try {
    const updated = await checkProbe(probe.id)
    replaceProbeInList(updated)
    await appStore.refreshBadges()
    if (updated.last_status === 'error' && updated.last_error) {
      toastStore.push(`「${updated.name}」检测异常：${updated.last_error}`, 'warning', 4500)
    } else {
      toastStore.push(`「${updated.name}」检测已刷新`, 'info', 2400)
    }
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'DUPLICATE_RUNNING') {
      toastStore.push('任务正在执行中，请稍候', 'info')
    } else {
      const msg = err instanceof Error ? err.message : '单条探针检测失败'
      toastStore.push(msg, 'error')
    }
  } finally {
    probingIds.delete(probe.id)
  }
}

async function handleCheckAll(): Promise<void> {
  if (checkingAll.value || !probes.value.length) return
  checkingAll.value = true
  const enabledIds = probes.value.filter((p) => p.is_enabled).map((p) => p.id)
  enabledIds.forEach((id) => probingIds.add(id))

  try {
    const summary = await checkAllProbes()
    await loadProbes()
    await appStore.refreshBadges()
    toastStore.push(
      `全部巡检完成：共检测 ${summary.checked_count} 项（健康 ${summary.ok_count} · 预警 ${summary.warning_count} · 异常 ${summary.error_count}）`,
      summary.error_count > 0 || summary.warning_count > 0 ? 'warning' : 'success',
    )
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'DUPLICATE_RUNNING') {
      toastStore.push('批量巡检正在执行中，请稍候', 'info')
    } else {
      const msg = err instanceof Error ? err.message : '批量检测失败'
      toastStore.push(msg, 'error')
    }
  } finally {
    enabledIds.forEach((id) => probingIds.delete(id))
    checkingAll.value = false
  }
}

async function handleDeleteProbe(probe: ProbeRead): Promise<void> {
  if (!window.confirm(`确认删除探针「${probe.name}」及其全部历史采样曲线吗？`)) {
    return
  }
  try {
    await deleteProbe(probe.id)
    probes.value = probes.value.filter((p) => p.id !== probe.id)
    await appStore.refreshBadges()
    toastStore.push(`已删除探针「${probe.name}」`, 'info')
  } catch (err) {
    const msg = err instanceof Error ? err.message : '删除探针失败'
    toastStore.push(msg, 'error')
  }
}

async function handleSeedDemo(): Promise<void> {
  seedingDemo.value = true
  try {
    await seedDemoData(true)
    await loadProbes()
    await appStore.refreshBadges()
    toastStore.push('已加载演示探针与历史趋势数据', 'success')
  } catch (err) {
    const msg = err instanceof Error ? err.message : '加载演示数据失败'
    toastStore.push(msg, 'error')
  } finally {
    seedingDemo.value = false
  }
}

function getCardBorderVariant(probe: ProbeRead): 'none' | 'warn' | 'danger' | 'cyan' {
  if (probingIds.has(probe.id)) return 'cyan'
  if (probe.last_status === 'error') return 'danger'
  if (probe.last_status === 'warning') return 'warn'
  return 'none'
}

function getFlapVariant(probe: ProbeRead): 'normal' | 'warn' | 'danger' {
  if (probe.last_status === 'error') return 'danger'
  if (probe.last_status === 'warning') return 'warn'
  return 'normal'
}

function formatProbeFlipValue(probe: ProbeRead): string {
  if (probe.last_value === null || probe.last_value === undefined) {
    return '--'
  }
  if (probe.mode === 'infra') {
    return `${Math.round(probe.last_value)}`
  }
  if (probe.mode === 'quota' || probe.currency === 'PCT') {
    return `${probe.last_value.toFixed(1)}%`
  }
  const sym = getCurrencySymbol(probe.currency)
  return `${sym}${probe.last_value.toFixed(2)}`
}

function getSparklineColor(probe: ProbeRead): string {
  if (probe.last_status === 'error') return '#fb7185'
  if (probe.last_status === 'warning') return '#fbbf24'
  if (probe.mode === 'usage') return '#818cf8'
  if (probe.mode === 'quota') return '#10b981'
  return '#22d3ee'
}

function getProbeBadgeText(probe: ProbeRead): string {
  return PROBE_BADGE_MAP[probe.probe_type] ?? probe.probe_type.toUpperCase()
}

function getProbeSubtitle(probe: ProbeRead): string {
  if (probe.mode === 'infra') {
    const extra = probe.meta?.issuer || probe.meta?.registrar
    return extra ? `${probe.target} · ${String(extra)}` : probe.target
  }
  if (probe.mode === 'quota') {
    const src = probe.meta?.auth_source === 'local_cli' ? '本机 CLI 授权只读' : probe.secret_mask || '本地加密令牌'
    const summary = probe.meta?.quota_summary ? ` · ${String(probe.meta.quota_summary)}` : ''
    return `${src}${summary}`
  }
  if (probe.target) {
    return `${probe.target} · ${probe.secret_mask || '已加密'}`
  }
  return probe.secret_mask || 'AES-256-GCM 本地加密凭证'
}

function calcBudgetPercent(probe: ProbeRead): number {
  if (probe.mode !== 'usage' || !probe.monthly_budget || probe.monthly_budget <= 0) return 0
  const spent = probe.last_value ?? 0
  return Math.min(100, Math.max(0, Math.round((spent / probe.monthly_budget) * 100)))
}

function formatSpikeRuleSummary(probe: ProbeRead): string {
  const mult = `${appStore.defaultSpikeMultiplier}x`
  if (probe.hourly_spike_limit && probe.hourly_spike_limit > 0) {
    const sym = getCurrencySymbol(probe.currency)
    return `单小时 > ${sym}${probe.hourly_spike_limit} 或 超 7日均值 ${mult}`
  }
  return `满 72h 且超最小底噪并超 7日均值 ${mult}`
}

/** 固定对齐 20 格心跳色块槽位（左侧补空灰槽，右侧对齐最新采样点）。 */
function buildHeartbeatSlots(probe: ProbeRead): Array<ProbeHeartbeatItem | null> {
  const recent = probe.recent_heartbeats.slice(-20)
  const padCount = Math.max(0, 20 - recent.length)
  return [...Array.from({ length: padCount }, () => null), ...recent]
}

function getHeartbeatBarClass(slot: ProbeHeartbeatItem | null): string {
  if (!slot) return 'bg-white/[0.07]'
  if (slot.status === 'error') return 'bg-rose-500'
  if (slot.status === 'warning') return 'bg-amber-400'
  return 'bg-emerald-400/80'
}

function getHeartbeatTooltip(slot: ProbeHeartbeatItem | null): string {
  if (!slot) return '暂无采样记录'
  const statusLabel = slot.status === 'ok' ? '健康' : slot.status === 'warning' ? '预警' : '异常'
  const valPart = slot.value !== null ? ` · 数值 ${slot.value}` : ''
  return `${formatRelativeCheckedAt(slot.checked_at)} · ${statusLabel}${valPart}`
}

onMounted(async () => {
  await Promise.all([loadProbes(), appStore.loadSettings()])
})
</script>

<template>
  <div class="space-y-5">
    <!-- Top Bar: 4 Category Tabs + Right Action Group & Capability Caveat Tooltip -->
    <div class="flex flex-wrap items-center justify-between gap-3 fade-up">
      <div class="flex flex-wrap gap-2">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          class="text-xs px-3.5 py-1.5 rounded-lg border transition"
          :class="
            activeTab === tab.id
              ? 'bg-white text-slate-950 border-white font-semibold'
              : 'btn-secondary'
          "
          @click="activeTab = tab.id"
        >
          {{ tab.label }}
        </button>
      </div>

      <div class="flex flex-wrap items-center gap-2.5">
        <!-- Top-Right Subtle Capability Warning Badge with Hover Tooltip (prototype.html L840-L851) -->
        <div class="relative group">
          <div
            class="cursor-help text-xs px-3 py-1.5 rounded-lg border border-amber-400/35 bg-amber-500/12 text-amber-200 flex items-center gap-1.5 select-none"
          >
            <AlertTriangle class="w-3.5 h-3.5 text-amber-400 shrink-0" />
            <span>部分厂商仅支持查消耗量</span>
          </div>
          <div
            class="hidden group-hover:block absolute right-0 top-9 z-30 w-80 p-3.5 rounded-xl bg-slate-950/95 border border-amber-400/30 shadow-2xl text-xs text-slate-300 leading-relaxed space-y-1.5"
          >
            <div class="font-semibold text-amber-200">厂商接口能力说明</div>
            <div>
              • <strong class="text-white">Mode A（余额直查）</strong>：DeepSeek、OpenRouter、硅基流动、OneAPI/NewAPI 中转站，直接查官方实时余额与消耗曲线。
            </div>
            <div>
              • <strong class="text-white">Mode B（消耗量账单）</strong>：OpenAI、Anthropic 等受官方限制无法直接查余额，需填 Admin Key 查询当月已消耗金额并配合预算预警。
            </div>
            <div>
              • <strong class="text-cyan-300">统一异常暴涨通知</strong>：两类模式均自动计算增量消耗，触发暴涨阈值统一推送飞书/钉钉/邮件。
            </div>
          </div>
        </div>

        <button
          type="button"
          class="btn-secondary text-xs px-3.5 py-1.5 font-medium inline-flex items-center gap-1.5"
          :disabled="checkingAll || !probes.length"
          @click="handleCheckAll"
        >
          <RefreshCw class="w-3.5 h-3.5" :class="checkingAll ? 'animate-spin text-cyan-300' : ''" />
          <span>{{ checkingAll ? '并发检测中...' : '全部立即检测' }}</span>
        </button>

        <button
          type="button"
          class="btn-primary text-xs px-3.5 py-1.5 inline-flex items-center gap-1.5"
          @click="openCreateModal('deepseek')"
        >
          <Plus class="w-3.5 h-3.5" />
          <span>新增探针</span>
        </button>
      </div>
    </div>

    <!-- Quick Infra Domain / SSL Probe Bar with SSRF Protection Verification (prototype.html L854-L866) -->
    <div class="glass-panel rounded-2xl p-5 space-y-2.5 fade-up">
      <div class="flex flex-wrap items-center justify-between gap-4">
        <div class="space-y-1">
          <div class="text-sm font-bold text-white flex items-center gap-2">
            <span>快速添加域名 / SSL 探针</span>
            <span
              class="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-400/25 font-mono inline-flex items-center gap-1"
            >
              <ShieldCheck class="w-3 h-3" />
              SSRF 防护已开启
            </span>
          </div>
          <div class="text-xs text-slate-400">
            输入 <code class="px-1.5 py-0.5 rounded bg-white/10 text-cyan-200">127.0.0.1</code> 测试内网安全拦截；输入
            <code class="px-1.5 py-0.5 rounded bg-white/10 text-cyan-200">github.com</code> 一键新增实时探针
          </div>
        </div>

        <form class="flex flex-wrap items-center gap-2" @submit.prevent="handleQuickAddInfra">
          <select
            v-model="quickType"
            class="text-xs px-2.5 py-2 rounded-lg border border-white/15 bg-slate-900/80 text-slate-200 focus:outline-none focus:border-white/40"
          >
            <option value="ssl">TLS 证书到期</option>
            <option value="rdap">RDAP 域名到期</option>
          </select>
          <input
            v-model="quickTarget"
            type="text"
            placeholder="github.com 或 127.0.0.1"
            class="text-xs px-3.5 py-2 rounded-lg border bg-slate-900/75 text-white w-56 sm:w-64 font-mono focus:outline-none transition"
            :class="
              quickSsrfError
                ? 'border-rose-500 ring-2 ring-rose-500/25 focus:border-rose-400'
                : 'border-white/15 focus:border-white/40'
            "
            @input="quickSsrfError = null"
          />
          <button
            type="submit"
            class="btn-primary text-xs px-4 py-2"
            :disabled="quickAdding"
          >
            {{ quickAdding ? '检测中...' : '添加并检测' }}
          </button>
        </form>
      </div>

      <div
        v-if="quickSsrfError"
        class="flex items-center justify-end gap-1.5 text-xs font-medium text-rose-400"
        role="alert"
      >
        <ShieldAlert class="w-4 h-4 shrink-0" />
        <span>{{ quickSsrfError }}</span>
      </div>
    </div>

    <!-- Empty State -->
    <EmptyStateCard
      v-if="!loading && filteredProbes.length === 0"
      title="当前分类暂无资产探针"
      description="添加 DeepSeek / OpenRouter / 硅基流动 / OneAPI 实时余额探针、OpenAI / Anthropic 账单探针，或免密钥监控公网域名与 SSL 证书到期时间。"
    >
      <template #actions>
        <button
          type="button"
          class="btn-primary text-xs px-4 py-2"
          @click="openCreateModal(activeTab === 'usage' ? 'openai' : activeTab === 'infra' ? 'ssl' : 'deepseek')"
        >
          新增第一条探针
        </button>
        <button
          v-if="probes.length === 0"
          type="button"
          class="btn-secondary text-xs px-4 py-2"
          :disabled="seedingDemo"
          @click="handleSeedDemo"
        >
          {{ seedingDemo ? '注入中...' : '一键加载演示探针' }}
        </button>
      </template>
    </EmptyStateCard>

    <!-- Probe Cards Grid -->
    <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-5 fade-up">
      <ElectricBorderCard
        v-for="probe in filteredProbes"
        :key="probe.id"
        :variant="getCardBorderVariant(probe)"
        :class="getCardBorderVariant(probe) === 'none' ? 'glass-card-hover' : ''"
      >
        <div
          class="cursor-pointer p-6 space-y-5 h-full flex flex-col justify-between"
          @click="openDetailDrawer(probe.id)"
        >
          <!-- Card Top Row: Name + Mode Badge + Status Pill -->
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <span class="font-bold text-base text-white truncate">{{ probe.name }}</span>
                <span
                  class="text-[11px] px-2 py-0.5 rounded-full shrink-0"
                  :class="
                    probe.mode === 'usage'
                      ? 'bg-indigo-500/20 text-indigo-200 border border-indigo-400/25'
                      : 'bg-white/10 text-slate-300'
                  "
                >
                  {{ getProbeBadgeText(probe) }}
                </span>
                <span
                  v-if="!probe.is_enabled"
                  class="text-[10px] px-2 py-0.5 rounded-full bg-slate-700/60 text-slate-300"
                >
                  已暂停自动巡检
                </span>
              </div>
              <div class="text-xs font-mono text-slate-400 mt-1 truncate">
                {{ getProbeSubtitle(probe) }}
              </div>
            </div>

            <span
              class="text-xs px-2.5 py-1 rounded-full font-semibold shrink-0"
              :class="
                probingIds.has(probe.id)
                  ? 'bg-cyan-500/20 text-cyan-300'
                  : probe.last_status === 'error'
                    ? 'bg-rose-500/20 text-rose-300'
                    : probe.last_status === 'warning'
                      ? 'bg-amber-500/20 text-amber-300'
                      : 'bg-emerald-500/20 text-emerald-300'
              "
            >
              {{
                probingIds.has(probe.id)
                  ? '扫描中...'
                  : probe.last_status === 'error'
                    ? '● 异常 / 过期'
                    : probe.last_status === 'warning'
                      ? '● 预警中'
                      : '● 健康'
              }}
            </span>
          </div>

          <!-- Card Middle Row: SplitFlap Value + Budget Progress + Sparkline -->
          <div class="flex items-end justify-between gap-4">
            <div class="space-y-1.5 flex-1 min-w-0">
              <div class="text-xs text-slate-400">
                {{
                  probe.mode === 'usage'
                    ? '本月官方已消耗'
                    : probe.mode === 'quota'
                      ? '当前窗口剩余配额'
                      : probe.mode === 'balance'
                        ? '官方实时剩余余额'
                        : '距离到期'
                }}
              </div>
              <div class="flex flex-wrap items-baseline gap-1.5">
                <SplitFlapText
                  :value="formatProbeFlipValue(probe)"
                  :variant="getFlapVariant(probe)"
                  size="lg"
                />
                <span v-if="probe.mode === 'infra'" class="text-xs text-slate-400 font-medium">天</span>
                <span
                  v-if="probe.mode === 'usage' && probe.monthly_budget"
                  class="text-xs text-slate-400 ml-1 font-mono"
                >
                  / 预算 {{ getCurrencySymbol(probe.currency) }}{{ probe.monthly_budget.toFixed(2) }}
                </span>
              </div>

              <!-- Coding Assistant Quota Fuel Bar -->
              <div v-if="probe.mode === 'quota' && probe.last_value !== null" class="pt-1 space-y-1">
                <div class="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    :class="
                      probe.last_value <= 10
                        ? 'bg-rose-400'
                        : probe.last_value <= probe.threshold_value
                          ? 'bg-amber-400'
                          : 'bg-emerald-400'
                    "
                    :style="{ width: `${Math.min(100, Math.max(0, probe.last_value))}%` }"
                  />
                </div>
                <div class="text-[11px] text-slate-400 truncate">
                  低配额预警线 {{ probe.threshold_value }}%
                  <template v-if="probe.meta?.five_hour_remaining_pct !== undefined">
                    · 5h 剩 {{ probe.meta.five_hour_remaining_pct }}%
                  </template>
                  <template v-if="probe.meta?.weekly_remaining_pct !== undefined">
                    · 周剩 {{ probe.meta.weekly_remaining_pct }}%
                  </template>
                </div>
              </div>

              <!-- Mode B Monthly Budget Bar -->
              <div v-else-if="probe.mode === 'usage' && probe.monthly_budget" class="pt-1 space-y-1">
                <div class="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
                  <div
                    class="h-full rounded-full transition-all duration-300"
                    :class="
                      calcBudgetPercent(probe) >= 90
                        ? 'bg-rose-400'
                        : calcBudgetPercent(probe) >= 75
                          ? 'bg-amber-400'
                          : 'bg-indigo-400'
                    "
                    :style="{ width: `${calcBudgetPercent(probe)}%` }"
                  />
                </div>
                <div class="text-[11px] text-slate-400">
                  已用月度预算 {{ calcBudgetPercent(probe) }}% · 剩余估算
                  {{ getCurrencySymbol(probe.currency)
                  }}{{ Math.max(0, probe.monthly_budget - (probe.last_value ?? 0)).toFixed(2) }}
                </div>
              </div>
              <div v-else class="text-xs text-slate-400 pt-0.5">
                预警阈值：{{
                  probe.mode === 'infra'
                    ? `${probe.threshold_value} 天`
                    : probe.mode === 'quota'
                      ? `${probe.threshold_value}%`
                      : `${getCurrencySymbol(probe.currency)}${probe.threshold_value.toFixed(2)}`
                }}
                <template v-if="probe.probe_type === 'deepseek' && probe.meta?.topped_up_balance !== undefined">
                  · 充 ¥{{ probe.meta.topped_up_balance }} / 赠 ¥{{ probe.meta.granted_balance ?? '0.00' }}
                </template>
              </div>
            </div>

            <SparklineChart :points="probe.sparkline" :stroke-color="getSparklineColor(probe)" />
          </div>

          <!-- Error / Spike Reason Banner (Preserving last_value while showing upstream reason) -->
          <div
            v-if="probe.last_error"
            class="text-xs px-3 py-2 rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-200 leading-relaxed"
          >
            {{ probe.last_error }}
            <span v-if="probe.last_value !== null && probe.mode !== 'infra'" class="text-slate-300">
              （上方已自动保留最近一次有效探测值）
            </span>
          </div>
          <div
            v-else-if="probe.meta?.last_spike_reason"
            class="text-xs px-3 py-2 rounded-xl border border-amber-400/35 bg-amber-500/12 text-amber-200 leading-relaxed"
          >
            ⚡ {{ probe.meta.last_spike_reason }}
          </div>

          <!-- Bottom Section: Spike Guard Pill + 20-Bar Heartbeats + Action Buttons -->
          <div class="space-y-2.5">
            <div
              v-if="probe.mode === 'balance' || probe.mode === 'usage'"
              class="flex items-center justify-between text-[11px] px-2.5 py-1.5 rounded-lg bg-white/[0.04] border border-white/10 text-slate-300"
            >
              <span class="inline-flex items-center gap-1 truncate">
                <Zap class="w-3 h-3 text-amber-300 shrink-0" />
                <span class="truncate">异常暴涨监控：{{ formatSpikeRuleSummary(probe) }}</span>
              </span>
              <span :class="probe.spike_enabled ? 'text-emerald-300 shrink-0 ml-2' : 'text-slate-500 shrink-0 ml-2'">
                {{ probe.spike_enabled ? '已开启' : '已关闭' }}
              </span>
            </div>

            <!-- 20-Slot Heartbeat Color Strip -->
            <div class="flex items-center gap-1 h-4" aria-label="最近 20 次探测心跳状态">
              <div
                v-for="(slot, idx) in buildHeartbeatSlots(probe)"
                :key="idx"
                class="hb-bar flex-1 h-full rounded-sm"
                :class="getHeartbeatBarClass(slot)"
                :title="getHeartbeatTooltip(slot)"
              />
            </div>

            <!-- Footer Actions -->
            <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400 pt-1">
              <span>
                上次巡检：{{ formatRelativeCheckedAt(probe.last_checked_at) }} ·
                <span class="text-slate-300 underline decoration-white/25">点击看曲线详情</span>
              </span>
              <div class="flex items-center gap-1.5">
                <button
                  type="button"
                  class="p-1.5 rounded-lg border border-white/10 bg-white/[0.04] text-slate-300 hover:text-white hover:bg-white/10 transition"
                  title="编辑探针配置"
                  @click.stop="openEditModal(probe)"
                >
                  <Pencil class="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  class="p-1.5 rounded-lg border border-white/10 bg-white/[0.04] text-slate-300 hover:text-rose-300 hover:border-rose-400/30 hover:bg-rose-500/10 transition"
                  title="删除探针"
                  @click.stop="handleDeleteProbe(probe)"
                >
                  <Trash2 class="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  class="btn-secondary px-3 py-1.5 text-xs font-medium"
                  :disabled="probingIds.has(probe.id)"
                  @click.stop="handleRunSingleProbe(probe)"
                >
                  {{ probingIds.has(probe.id) ? '检测中...' : '立即检测' }}
                </button>
              </div>
            </div>
          </div>
        </div>
      </ElectricBorderCard>
    </div>

    <!-- Create / Edit Dynamic Probe Modal -->
    <ProbeModal
      :open="modalOpen"
      :initial-data="editingProbe"
      :preset-target="presetTarget"
      :preset-type="presetType"
      @close="modalOpen = false"
      @saved="handleModalSaved"
    />

    <!-- Slide-out 7-Day Trend & History Logs Drawer -->
    <ProbeDetailDrawer
      :open="detailDrawerOpen"
      :probe-id="selectedProbeId"
      @close="detailDrawerOpen = false"
      @updated="replaceProbeInList"
      @edit="openEditModal"
      @deleted="handleDrawerDeleted"
    />
  </div>
</template>
