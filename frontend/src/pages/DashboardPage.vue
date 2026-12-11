<script setup lang="ts">
/**
 * 总览大盘视图（Dashboard）：
 * 1. 首次无数据时展示空态引导卡片（支持一键加载 Demo 数据含 409 二次确认与 CSV 导入入口）；
 * 2. 有数据时渲染 4 张机械翻页 KPI 卡、未来 30 天紧凑扣费时间线、探针实时预警与分类环形图。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { FileSpreadsheet, RefreshCw, Sparkles } from 'lucide-vue-next'
import DonutChart, { type DonutItem } from '@/components/charts/DonutChart.vue'
import ElectricBorderCard from '@/components/common/ElectricBorderCard.vue'
import EmptyStateCard from '@/components/common/EmptyStateCard.vue'
import SplitFlapText from '@/components/common/SplitFlapText.vue'
import CancelGuideDrawer from '@/components/drawers/CancelGuideDrawer.vue'
import ProbeDetailDrawer from '@/components/drawers/ProbeDetailDrawer.vue'
import ProbeModal from '@/components/modals/ProbeModal.vue'
import { ApiClientError, fetchDashboardSummary, fetchSubscriptions, seedDemoData } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { DashboardSummaryResponse, ProbeRead, SubscriptionRead } from '@/types/api'

const router = useRouter()
const appStore = useAppStore()
const toastStore = useToastStore()

const summary = ref<DashboardSummaryResponse | null>(null)
const loading = ref<boolean>(true)
const seeding = ref<boolean>(false)
const loadError = ref<string | null>(null)
const drawerOpen = ref<boolean>(false)
const drawerSub = ref<SubscriptionRead | null>(null)
const probeDrawerOpen = ref<boolean>(false)
const selectedProbeId = ref<number | null>(null)
const probeEditModalOpen = ref<boolean>(false)
const editingProbe = ref<ProbeRead | null>(null)

function openAbnormalProbeDrawer(probeId: number): void {
  selectedProbeId.value = probeId
  probeDrawerOpen.value = true
}

function handleEditProbeFromDashboard(probe: ProbeRead): void {
  probeDrawerOpen.value = false
  editingProbe.value = probe
  probeEditModalOpen.value = true
}

async function handleProbeModalSavedFromDashboard(): Promise<void> {
  probeEditModalOpen.value = false
  await loadDashboard()
}

const isEmptyState = computed(() => {
  if (!summary.value) return false
  const { badges, kpis } = summary.value
  return (
    badges.active_subscriptions === 0 &&
    kpis.probes_total_count === 0 &&
    kpis.pending_inbox_count === 0
  )
})

const donutItems = computed<DonutItem[]>(() => {
  if (!summary.value) return []
  return summary.value.category_breakdown.map((item) => ({
    category: item.category,
    value: item.monthly_cny,
    percentage: item.percentage,
  }))
})

async function loadDashboard(): Promise<void> {
  loading.value = true
  loadError.value = null
  try {
    const data = await fetchDashboardSummary()
    summary.value = data
    appStore.setBadges(data.badges)
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '加载总览大盘失败'
  } finally {
    loading.value = false
  }
}

/** 一键加载演示数据，若库内已有数据（409 DATA_NOT_EMPTY）则弹窗二次确认追加。 */
async function handleSeedDemo(force = false): Promise<void> {
  seeding.value = true
  try {
    const res = await seedDemoData(force)
    toastStore.push(
      `已注入演示数据：${res.subscriptions_added} 项订阅、${res.pending_items_added} 条草稿、${res.probes_added} 个探针`,
      'success',
    )
    await loadDashboard()
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'DATA_NOT_EMPTY') {
      const confirmed = window.confirm('当前库内已有订阅或探针数据，是否确认追加演示数据？')
      if (confirmed) {
        await handleSeedDemo(true)
      }
      return
    }
    toastStore.push(err instanceof Error ? err.message : '注入演示数据失败', 'error')
  } finally {
    seeding.value = false
  }
}

function cycleLabel(cycle: string): string {
  switch (cycle) {
    case 'weekly':
      return '每周续费'
    case 'quarterly':
      return '每季续费'
    case 'yearly':
      return '每年续费'
    default:
      return '每月续费'
  }
}

async function openTimelineDrawer(subId: number): Promise<void> {
  try {
    const list = await fetchSubscriptions({ status: 'active' })
    const found = list.find((item) => item.id === subId)
    if (found) {
      drawerSub.value = found
      drawerOpen.value = true
      return
    }
  } catch {
    // 忽略异常回退跳转
  }
  void router.push('/subscriptions')
}

onMounted(() => {
  void loadDashboard()
})
</script>

<template>
  <div class="space-y-7">
    <!-- 加载中骨架 -->
    <div v-if="loading && !summary" class="glass-panel rounded-2xl p-10 text-center text-xs text-slate-400">
      正在同步深海雷达数据...
    </div>

    <!-- 异常兜底 -->
    <div
      v-else-if="loadError && !summary"
      class="glass-panel rounded-2xl p-8 flex flex-wrap items-center justify-between gap-4"
    >
      <div class="text-xs text-rose-300">{{ loadError }}</div>
      <button
        type="button"
        class="btn-secondary text-xs px-3.5 py-2 flex items-center gap-1.5"
        @click="loadDashboard()"
      >
        <RefreshCw class="w-3.5 h-3.5" />
        <span>重试</span>
      </button>
    </div>

    <!-- 首次无数据空态引导卡 -->
    <EmptyStateCard
      v-else-if="isEmptyState"
      title="欢迎来到 PingVault 深海数字资产雷达"
      description="当前还没有订阅账单或资产探针。你可以一键加载内置演示数据快速体验翻页数字、时间线与探针预警，或直接导入微信/支付宝账单。"
    >
      <template #actions>
        <button
          type="button"
          class="btn-primary text-xs px-4 py-2 flex items-center gap-1.5"
          :disabled="seeding"
          @click="handleSeedDemo(false)"
        >
          <Sparkles class="w-3.5 h-3.5" />
          <span>{{ seeding ? '注入中...' : '一键加载 Demo 数据' }}</span>
        </button>
        <button
          type="button"
          class="btn-secondary text-xs px-4 py-2 flex items-center gap-1.5 font-medium"
          @click="appStore.openImportModal('csv')"
        >
          <FileSpreadsheet class="w-3.5 h-3.5 text-slate-300" />
          <span>导入 CSV / 截图</span>
        </button>
      </template>
    </EmptyStateCard>

    <!-- 正常大盘视图 -->
    <template v-else-if="summary">
      <!-- 顶部 4 张 KPI 翻页卡 -->
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5 fade-up">
        <div
          class="glass-panel glass-card-hover cursor-pointer rounded-2xl p-5 flex flex-col justify-between"
          @click="router.push('/subscriptions')"
        >
          <div class="flex items-center justify-between text-xs text-slate-400">
            <span>折合月均支出 (CNY)</span>
            <span class="px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 font-mono font-semibold">
              {{ summary.badges.active_subscriptions }} 项
            </span>
          </div>
          <div class="mt-3 flex items-center gap-1.5">
            <span class="text-sm font-semibold text-cyan-400/80">¥</span>
            <SplitFlapText :value="summary.kpis.monthly_spend_cny.toFixed(1)" size="lg" />
          </div>
          <div class="text-xs text-slate-400 mt-2.5">多币种自动汇率换算</div>
        </div>

        <div
          class="glass-panel glass-card-hover cursor-pointer rounded-2xl p-5 flex flex-col justify-between"
          @click="router.push('/subscriptions')"
        >
          <div class="text-xs text-slate-400">年化总预算 (CNY)</div>
          <div class="mt-3 flex items-center gap-1.5">
            <span class="text-sm font-semibold text-cyan-400/80">¥</span>
            <SplitFlapText :value="summary.kpis.yearly_spend_cny.toFixed(0)" size="lg" />
          </div>
          <div class="text-xs text-slate-400 mt-2.5">含包月 / 包年折算</div>
        </div>

        <div
          class="glass-panel glass-card-hover cursor-pointer rounded-2xl p-5 flex flex-col justify-between"
          @click="router.push('/inbox')"
        >
          <div class="text-xs text-slate-400">待确认导入</div>
          <div class="mt-3 flex items-center gap-2">
            <SplitFlapText
              :value="String(summary.kpis.pending_inbox_count).padStart(2, '0')"
              :variant="summary.kpis.pending_inbox_count > 0 ? 'warn' : 'normal'"
              size="lg"
            />
            <span class="text-xs text-slate-400">条待审批</span>
          </div>
          <div class="text-xs text-cyan-300 mt-2.5 font-medium">
            {{ summary.kpis.pending_inbox_count > 0 ? '点击前往审批入库 →' : '全部记录已清零' }}
          </div>
        </div>

        <div
          class="glass-panel glass-card-hover cursor-pointer rounded-2xl p-5 flex flex-col justify-between"
          @click="router.push('/probes')"
        >
          <div class="text-xs text-slate-400">资产探针健康度</div>
          <div class="mt-3 flex items-center gap-2">
            <SplitFlapText
              :value="`${summary.kpis.probes_healthy_count}/${summary.kpis.probes_total_count}`"
              :variant="
                summary.kpis.probes_healthy_count < summary.kpis.probes_total_count
                  ? 'warn'
                  : 'normal'
              "
              size="lg"
            />
            <span
              class="text-xs font-medium"
              :class="
                summary.kpis.probes_healthy_count < summary.kpis.probes_total_count
                  ? 'text-amber-300'
                  : 'text-emerald-300'
              "
            >
              {{
                summary.kpis.probes_healthy_count < summary.kpis.probes_total_count
                  ? '有预警'
                  : '全部健康'
              }}
            </span>
          </div>
          <div class="text-xs text-slate-400 mt-2.5">API 余额 / RDAP / TLS</div>
        </div>
      </div>

      <!-- 下半区：左 30 天紧凑时间线 + 右 探针预警 & 分类环形图 -->
      <div class="grid grid-cols-1 lg:grid-cols-12 gap-6 fade-up">
        <div class="lg:col-span-7 glass-panel rounded-2xl p-6 space-y-4">
          <div class="flex items-center justify-between">
            <div>
              <h2 class="font-bold text-sm text-white">未来 30 天扣费时间线</h2>
              <p class="text-xs text-slate-400 mt-0.5">
                临期项带分割翻页倒计时；3 天内到期自动点亮预警边框
              </p>
            </div>
            <button
              type="button"
              class="text-xs text-cyan-300 hover:underline font-medium"
              @click="router.push('/subscriptions')"
            >
              管理全部
            </button>
          </div>

          <div
            v-if="summary.upcoming_30d.length === 0"
            class="rounded-xl border border-white/8 bg-white/[0.02] p-6 text-center text-xs text-slate-400"
          >
            未来 30 天内暂无待扣费订阅
          </div>

          <div v-else class="space-y-2.5">
            <ElectricBorderCard
              v-for="item in summary.upcoming_30d"
              :key="item.id"
              :variant="item.days_left <= 3 ? 'warn' : 'none'"
            >
              <div
                class="cursor-pointer flex items-center justify-between p-3.5 rounded-xl transition"
                :class="
                  item.days_left <= 3
                    ? ''
                    : 'border border-white/8 bg-white/[0.03] hover:bg-white/[0.07]'
                "
                @click="openTimelineDrawer(item.id)"
              >
                <div class="flex items-center gap-3.5 min-w-0">
                  <div
                    class="w-10 h-10 rounded-xl bg-white/5 border border-white/10 flex items-center justify-center font-mono font-bold text-xs text-cyan-200 shrink-0"
                  >
                    {{ item.icon_code }}
                  </div>
                  <div class="min-w-0">
                    <div class="text-sm font-semibold text-white flex items-center gap-2">
                      <span class="truncate">{{ item.name }}</span>
                      <span
                        v-if="item.is_trial"
                        class="text-[11px] px-2 py-0.5 rounded-full bg-rose-500/20 text-rose-300 border border-rose-400/30 font-medium shrink-0"
                      >
                        试用转正式
                      </span>
                    </div>
                    <div class="text-xs text-slate-400 mt-0.5 truncate">
                      {{ item.category }} · {{ cycleLabel(item.billing_cycle) }} · {{ item.next_billing_date }}
                    </div>
                  </div>
                </div>

                <div class="flex items-center gap-4 shrink-0">
                  <div class="text-right">
                    <div class="text-sm font-bold tabular-nums text-white">
                      {{ formatCurrency(item.amount, item.currency) }}
                    </div>
                    <div class="text-xs text-slate-400">
                      {{ item.currency === 'CNY' ? '待扣款' : `≈ ¥${item.amount_cny.toFixed(0)}` }}
                    </div>
                  </div>
                  <div class="flex items-center gap-1">
                    <SplitFlapText
                      :value="String(item.days_left).padStart(2, '0')"
                      :variant="item.days_left <= 3 ? 'danger' : item.days_left <= 10 ? 'warn' : 'normal'"
                      size="sm"
                    />
                    <span class="text-xs text-slate-400">天</span>
                  </div>
                </div>
              </div>
            </ElectricBorderCard>
          </div>
        </div>

        <div class="lg:col-span-5 space-y-6">
          <!-- 探针实时预警 -->
          <div class="glass-panel rounded-2xl p-6 space-y-4">
            <div class="flex items-center justify-between">
              <h2 class="font-bold text-sm text-white">探针实时预警</h2>
              <button
                type="button"
                class="text-xs text-cyan-300 hover:underline font-medium"
                @click="router.push('/probes')"
              >
                探针台 →
              </button>
            </div>

            <div
              v-if="summary.abnormal_probes.length === 0"
              class="rounded-xl border border-white/8 bg-white/[0.02] p-4 text-xs text-emerald-300 flex items-center gap-2"
            >
              <span class="w-2 h-2 rounded-full bg-emerald-400" />
              <span>所有资产探针状态健康，无余额/到期预警</span>
            </div>

            <div v-else class="space-y-3">
              <ElectricBorderCard
                v-for="probe in summary.abnormal_probes"
                :key="probe.id"
                :variant="probe.last_status === 'error' ? 'danger' : 'warn'"
              >
                <div
                  class="cursor-pointer p-4 flex items-center justify-between gap-3"
                  @click="openAbnormalProbeDrawer(probe.id)"
                >
                  <div class="min-w-0">
                    <div class="text-xs font-bold text-white flex items-center gap-2">
                      <span
                        class="w-2 h-2 rounded-full shrink-0"
                        :class="probe.last_status === 'error' ? 'bg-rose-400' : 'bg-amber-400'"
                      />
                      <span class="truncate">{{ probe.name }}</span>
                    </div>
                    <div class="text-xs text-slate-300 mt-1 truncate">
                      <template v-if="probe.last_error">
                        {{ probe.last_error }}
                      </template>
                      <template v-else-if="probe.currency === 'DAYS'">
                        剩余 {{ probe.last_value ?? '--' }} 天，低于安全阈值 {{ probe.threshold_value }} 天
                      </template>
                      <template v-else>
                        当前 {{ formatCurrency(probe.last_value ?? 0, probe.currency) }}，预警阈值
                        {{ formatCurrency(probe.threshold_value, probe.currency) }}
                      </template>
                    </div>
                  </div>
                  <button
                    type="button"
                    class="btn-secondary shrink-0 text-xs px-3 py-1.5 font-medium"
                    @click.stop="openAbnormalProbeDrawer(probe.id)"
                  >
                    查看详情
                  </button>
                </div>
              </ElectricBorderCard>
            </div>
          </div>

          <!-- 月度分类支出结构 -->
          <div class="glass-panel rounded-2xl p-6 space-y-4">
            <h2 class="font-bold text-sm text-white">月度分类支出结构</h2>
            <div v-if="donutItems.length === 0" class="text-xs text-slate-400 py-4 text-center">
              暂无生效中订阅分类数据
            </div>
            <DonutChart v-else :items="donutItems" />
          </div>
        </div>
      </div>

      <CancelGuideDrawer
        :open="drawerOpen"
        :subscription="drawerSub"
        @close="drawerOpen = false"
        @edit="router.push('/subscriptions')"
        @cancelled="loadDashboard()"
      />

      <ProbeDetailDrawer
        :open="probeDrawerOpen"
        :probe-id="selectedProbeId"
        @close="probeDrawerOpen = false"
        @updated="loadDashboard()"
        @edit="handleEditProbeFromDashboard"
        @deleted="loadDashboard()"
      />

      <ProbeModal
        :open="probeEditModalOpen"
        :initial-data="editingProbe"
        @close="probeEditModalOpen = false"
        @saved="handleProbeModalSavedFromDashboard"
      />
    </template>
  </div>
</template>
