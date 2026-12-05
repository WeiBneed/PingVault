<script setup lang="ts">
/**
 * 订阅账单管理页：
 * 支持关键字搜索、分类筛选、计费周期筛选与三态筛选（默认 active 生效中，可切 paused / cancelled / 全部），
 * 并集成模板快选新增/编辑弹窗与退订指南抽屉。
 */
import { onMounted, ref, watch } from 'vue'
import { Plus, Search } from 'lucide-vue-next'
import CancelGuideDrawer from '@/components/drawers/CancelGuideDrawer.vue'
import SubscriptionModal from '@/components/modals/SubscriptionModal.vue'
import {
  deleteSubscription,
  fetchDashboardSummary,
  fetchSubscriptions,
} from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { SubscriptionRead } from '@/types/api'

const appStore = useAppStore()
const toastStore = useToastStore()

const subscriptions = ref<SubscriptionRead[]>([])
const loading = ref(true)

const searchQuery = ref('')
const selectedCategory = ref('')
const selectedCycle = ref('')
const selectedStatus = ref<'active' | 'paused' | 'cancelled' | 'all'>('active')

const modalOpen = ref(false)
const editingSub = ref<SubscriptionRead | null>(null)
const drawerOpen = ref(false)
const activeSub = ref<SubscriptionRead | null>(null)

const CATEGORIES = [
  { label: '全部分类', value: '' },
  { label: 'AI 工具', value: 'AI 工具' },
  { label: '云服务', value: '云服务' },
  { label: '影音娱乐', value: '影音娱乐' },
  { label: '效率工具', value: '效率工具' },
  { label: '开发服务', value: '开发服务' },
  { label: '其他', value: '其他' },
]

const STATUS_TABS: { label: string; value: 'active' | 'paused' | 'cancelled' | 'all' }[] = [
  { label: '生效中', value: 'active' },
  { label: '已暂停', value: 'paused' },
  { label: '已退订', value: 'cancelled' },
  { label: '全部', value: 'all' },
]

async function loadList(): Promise<void> {
  loading.value = true
  try {
    subscriptions.value = await fetchSubscriptions({
      category: selectedCategory.value || undefined,
      billing_cycle: selectedCycle.value || undefined,
      status: selectedStatus.value,
      q: searchQuery.value.trim() || undefined,
    })
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '加载订阅列表失败', 'error')
  } finally {
    loading.value = false
  }
}

async function syncBadges(): Promise<void> {
  try {
    const summary = await fetchDashboardSummary()
    appStore.setBadges(summary.badges)
  } catch {
    // 忽略后台徽章同步异常
  }
}

function openCreateModal(): void {
  editingSub.value = null
  modalOpen.value = true
}

function openEditModal(sub: SubscriptionRead): void {
  drawerOpen.value = false
  editingSub.value = sub
  modalOpen.value = true
}

function openDrawer(sub: SubscriptionRead): void {
  activeSub.value = sub
  drawerOpen.value = true
}

async function handleDelete(sub: SubscriptionRead): Promise<void> {
  if (!window.confirm(`确定要移除订阅「${sub.name}」吗？`)) return
  try {
    await deleteSubscription(sub.id)
    toastStore.push(`已移除订阅「${sub.name}」`, 'info')
    await Promise.all([loadList(), syncBadges()])
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '移除失败', 'error')
  }
}

async function handleMutated(): Promise<void> {
  await Promise.all([loadList(), syncBadges()])
}

function cycleBadge(cycle: string): string {
  switch (cycle) {
    case 'weekly':
      return '周付'
    case 'quarterly':
      return '季付'
    case 'yearly':
      return '年付'
    default:
      return '月付'
  }
}

watch([selectedCategory, selectedCycle, selectedStatus], () => {
  void loadList()
})

onMounted(() => {
  void loadList()
})
</script>

<template>
  <div class="space-y-6 fade-up">
    <!-- 顶部筛选与搜索栏 -->
    <div class="glass-panel rounded-2xl p-4 space-y-3.5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <!-- 三态筛选 Tabs -->
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="tab in STATUS_TABS"
            :key="tab.value"
            type="button"
            class="text-xs px-3.5 py-1.5 rounded-lg border transition"
            :class="
              selectedStatus === tab.value
                ? 'bg-white text-slate-950 border-white font-semibold'
                : 'btn-secondary'
            "
            @click="selectedStatus = tab.value"
          >
            {{ tab.label }}
          </button>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <!-- 搜索框 -->
          <div class="relative">
            <Search class="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              v-model="searchQuery"
              type="text"
              placeholder="搜索服务名或备注..."
              class="text-xs pl-8 pr-3 py-1.5 rounded-lg border border-white/15 bg-slate-900/70 text-white w-48 focus:outline-none focus:border-white/40"
              @keyup.enter="loadList()"
            />
          </div>

          <!-- 计费周期筛选 -->
          <select
            v-model="selectedCycle"
            class="text-xs px-3 py-1.5 rounded-lg border border-white/15 bg-slate-900/70 text-slate-200 focus:outline-none"
          >
            <option value="">全部周期</option>
            <option value="weekly">周付</option>
            <option value="monthly">月付</option>
            <option value="quarterly">季付</option>
            <option value="yearly">年付</option>
          </select>

          <button
            type="button"
            class="btn-primary text-xs px-3.5 py-1.5 flex items-center gap-1"
            @click="openCreateModal"
          >
            <Plus class="w-3.5 h-3.5" />
            <span>新增订阅</span>
          </button>
        </div>
      </div>

      <!-- 分类胶囊 -->
      <div class="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-white/8">
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="cat in CATEGORIES"
            :key="cat.value"
            type="button"
            class="text-xs px-3 py-1 rounded-xl border transition"
            :class="
              selectedCategory === cat.value
                ? 'bg-cyan-500/25 text-cyan-200 border-cyan-400/40 font-medium'
                : 'border-white/10 bg-white/[0.03] text-slate-400 hover:text-white'
            "
            @click="selectedCategory = cat.value"
          >
            {{ cat.label }}
          </button>
        </div>
        <span class="text-xs text-slate-400 font-mono">共 {{ subscriptions.length }} 项服务</span>
      </div>
    </div>

    <!-- 列表内容 -->
    <div v-if="loading" class="glass-panel rounded-2xl p-10 text-center text-xs text-slate-400">
      正在加载订阅账单...
    </div>

    <div
      v-else-if="subscriptions.length === 0"
      class="glass-panel rounded-2xl p-12 text-center space-y-3"
    >
      <div class="text-sm font-bold text-white">当前筛选条件下暂无订阅记录</div>
      <div class="text-xs text-slate-400">点击右上角「新增订阅」从 18 个内置模板快速添加</div>
    </div>

    <div v-else class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
      <div
        v-for="sub in subscriptions"
        :key="sub.id"
        class="glass-panel glass-card-hover rounded-2xl p-5 flex flex-col justify-between space-y-5"
      >
        <div class="space-y-4">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-3 min-w-0">
              <div
                class="w-10 h-10 rounded-xl bg-white/5 border border-white/10 flex items-center justify-center font-mono font-bold text-xs text-cyan-200 shrink-0"
              >
                {{ sub.icon_code }}
              </div>
              <div class="min-w-0">
                <div class="font-bold text-sm text-white truncate">{{ sub.name }}</div>
                <div class="text-xs text-slate-400 truncate">
                  {{ sub.category }}{{ sub.notes ? ` · ${sub.notes}` : '' }}
                </div>
              </div>
            </div>
            <span class="text-xs px-2.5 py-0.5 rounded-full bg-white/10 text-slate-300 shrink-0">
              {{ cycleBadge(sub.billing_cycle) }}
            </span>
          </div>

          <div>
            <div class="text-2xl font-bold tabular-nums text-white">
              {{ formatCurrency(sub.amount, sub.currency) }}
              <span
                v-if="sub.currency !== 'CNY'"
                class="text-xs font-normal text-slate-400 ml-1"
              >
                ≈ ¥{{ sub.equivalent_cny.toFixed(0) }}
              </span>
            </div>
            <div
              class="text-xs mt-1 font-medium"
              :class="
                sub.status === 'cancelled'
                  ? 'text-slate-500'
                  : sub.days_left <= 3
                    ? 'text-rose-300'
                    : sub.days_left <= 10
                      ? 'text-amber-300'
                      : 'text-slate-400'
              "
            >
              <template v-if="sub.status === 'cancelled'">已退订归档</template>
              <template v-else-if="sub.status === 'paused'">已暂停</template>
              <template v-else>
                {{ sub.days_left }} 天后扣费（{{ sub.next_billing_date }}）
                {{ sub.is_trial ? '· 免费试用结束' : '' }}
              </template>
            </div>
          </div>
        </div>

        <div class="pt-3.5 border-t border-white/10 flex items-center justify-between text-xs">
          <button
            type="button"
            class="text-cyan-300 hover:underline font-medium"
            @click="openDrawer(sub)"
          >
            查看退订指南 →
          </button>
          <div class="flex items-center gap-3">
            <button
              type="button"
              class="text-slate-400 hover:text-white transition"
              @click="openEditModal(sub)"
            >
              编辑
            </button>
            <button
              type="button"
              class="text-slate-500 hover:text-rose-400 transition"
              @click="handleDelete(sub)"
            >
              移除
            </button>
          </div>
        </div>
      </div>
    </div>

    <SubscriptionModal
      :open="modalOpen"
      :initial-data="editingSub"
      @close="modalOpen = false"
      @saved="handleMutated"
    />

    <CancelGuideDrawer
      :open="drawerOpen"
      :subscription="activeSub"
      @close="drawerOpen = false"
      @edit="openEditModal"
      @cancelled="handleMutated"
    />
  </div>
</template>
