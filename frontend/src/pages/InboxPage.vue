<script setup lang="ts">
/**
 * 待确认导入审核台（InboxPage）：
 * 1. 支持按来源筛选（全部 / CSV 周期发现 / 截图 AI 识别）与「一键确认完整项」；
 * 2. 支持行内编辑服务名、分类、金额、币种、周期、真实 Date Picker 与免费试用开关；
 * 3. 缺失扣费日期或低置信度（< 80%）字段强制琥珀色高亮边框提醒人工复核；
 * 4. 命中已有同名订阅（is_duplicate）时展示原价 vs 新价对比条，支持切换「更新原订阅（默认）」与「另存为独立新订阅」。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { CheckCheck, FileSpreadsheet, ImagePlus } from 'lucide-vue-next'
import {
  confirmAllInboxItems,
  confirmInboxItem,
  fetchInboxItems,
  ignoreInboxItem,
} from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { PendingItemRead } from '@/types/api'

interface DraftEditState {
  service_name: string
  category: string
  amount: number
  currency: string
  billing_cycle: string
  next_billing_date: string
  is_trial: boolean
  save_as_new: boolean
}

const appStore = useAppStore()
const toastStore = useToastStore()

const items = ref<PendingItemRead[]>([])
const loading = ref(true)
const sourceFilter = ref<'all' | 'csv' | 'screenshot'>('all')
const busyIds = reactive<Record<number, boolean>>({})
const batchConfirming = ref(false)
const edits = reactive<Record<number, DraftEditState>>({})

const CATEGORIES = ['AI 工具', '云服务', '影音娱乐', '效率工具', '开发服务', '其他']
const CURRENCIES = ['CNY', 'USD', 'EUR', 'HKD', 'JPY', 'GBP']

const readyCount = computed(() => {
  return items.value.filter((item) => Boolean(edits[item.id]?.next_billing_date)).length
})

function syncEditBuffer(list: PendingItemRead[]): void {
  for (const item of list) {
    const prev = edits[item.id]
    edits[item.id] = {
      service_name: prev?.service_name ?? item.service_name,
      category: prev?.category ?? item.category,
      amount: prev?.amount ?? item.amount,
      currency: prev?.currency ?? item.currency,
      billing_cycle: prev?.billing_cycle ?? item.billing_cycle,
      next_billing_date: prev?.next_billing_date ?? (item.next_billing_date || ''),
      is_trial: prev?.is_trial ?? item.is_trial,
      save_as_new: prev?.save_as_new ?? false,
    }
  }
}

async function loadInbox(): Promise<void> {
  loading.value = true
  try {
    const querySource = sourceFilter.value === 'all' ? undefined : sourceFilter.value
    const data = await fetchInboxItems(querySource)
    items.value = data
    syncEditBuffer(data)
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '加载待确认列表失败', 'error')
  } finally {
    loading.value = false
  }
}

async function handleConfirmOne(item: PendingItemRead): Promise<void> {
  const edit = edits[item.id]
  if (!edit) return

  if (!edit.service_name.trim()) {
    toastStore.push('服务名称不能为空', 'warning')
    return
  }
  if (!edit.amount || edit.amount <= 0) {
    toastStore.push('请填写大于 0 的有效金额', 'warning')
    return
  }
  if (!edit.next_billing_date) {
    toastStore.push('请先补充「下次扣费日期」再确认入库', 'warning')
    return
  }

  busyIds[item.id] = true
  try {
    const res = await confirmInboxItem(item.id, {
      service_name: edit.service_name.trim(),
      category: edit.category,
      amount: Number(edit.amount),
      currency: edit.currency,
      billing_cycle: edit.billing_cycle,
      next_billing_date: edit.next_billing_date,
      is_trial: edit.is_trial,
      save_as_new: edit.save_as_new,
    })

    toastStore.push(
      res.action === 'updated'
        ? `已合并更新原订阅「${res.subscription.name}」，总览大盘金额已同步刷新`
        : `已将「${res.subscription.name}」正式入库！`,
      'success',
    )
    delete edits[item.id]
    await Promise.all([loadInbox(), appStore.refreshBadges()])
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '确认入库失败', 'error')
  } finally {
    busyIds[item.id] = false
  }
}

async function handleIgnoreOne(item: PendingItemRead): Promise<void> {
  busyIds[item.id] = true
  try {
    await ignoreInboxItem(item.id)
    toastStore.push(`已忽略草稿「${item.service_name}」`, 'info')
    delete edits[item.id]
    await Promise.all([loadInbox(), appStore.refreshBadges()])
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '忽略操作失败', 'error')
  } finally {
    busyIds[item.id] = false
  }
}

async function handleConfirmAll(): Promise<void> {
  batchConfirming.value = true
  try {
    const res = await confirmAllInboxItems()
    const skipHint =
      res.skipped_missing_date_count > 0
        ? `（已自动跳过 ${res.skipped_missing_date_count} 条缺失扣费日期的草稿）`
        : ''
    toastStore.push(`已批量确认入库 ${res.confirmed_count} 条订阅${skipHint}`, 'success')
    await Promise.all([loadInbox(), appStore.refreshBadges()])
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '批量确认失败', 'error')
  } finally {
    batchConfirming.value = false
  }
}

function sourceBadgeLabel(sourceType: string): string {
  return sourceType === 'csv' ? 'CSV 周期发现' : '截图 AI 识别'
}

function priceDeltaLabel(orig: number | null, nextVal: number, currency: string): string {
  if (orig === null) return ''
  const diff = nextVal - orig
  if (Math.abs(diff) < 0.005) return '价格保持一致'
  return diff > 0
    ? `上涨 ${formatCurrency(diff, currency)}`
    : `下调 ${formatCurrency(Math.abs(diff), currency)}`
}

watch(sourceFilter, () => {
  void loadInbox()
})

onMounted(() => {
  void loadInbox()
})
</script>

<template>
  <div class="space-y-5 fade-up">
    <!-- 顶部来源筛选栏与批量操作 -->
    <div class="glass-panel rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="px-3.5 py-1.5 rounded-lg border transition"
          :class="
            sourceFilter === 'all'
              ? 'bg-white text-slate-950 border-white font-semibold'
              : 'btn-secondary'
          "
          @click="sourceFilter = 'all'"
        >
          全部来源
        </button>
        <button
          type="button"
          class="px-3.5 py-1.5 rounded-lg border transition"
          :class="
            sourceFilter === 'csv'
              ? 'bg-white text-slate-950 border-white font-semibold'
              : 'btn-secondary'
          "
          @click="sourceFilter = 'csv'"
        >
          CSV 周期发现
        </button>
        <button
          type="button"
          class="px-3.5 py-1.5 rounded-lg border transition"
          :class="
            sourceFilter === 'screenshot'
              ? 'bg-white text-slate-950 border-white font-semibold'
              : 'btn-secondary'
          "
          @click="sourceFilter = 'screenshot'"
        >
          截图 AI 识别
        </button>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <span class="font-mono font-semibold text-cyan-300 mr-1">待审批：{{ items.length }} 条</span>
        <button
          type="button"
          class="btn-primary px-3.5 py-1.5 flex items-center gap-1.5"
          :disabled="batchConfirming || readyCount === 0"
          @click="handleConfirmAll"
        >
          <CheckCheck class="w-3.5 h-3.5" />
          <span>{{ batchConfirming ? '批量入库中...' : '一键确认完整项' }}</span>
        </button>
      </div>
    </div>

    <!-- 加载态 -->
    <div v-if="loading" class="glass-panel rounded-2xl p-12 text-center text-xs text-slate-400">
      正在同步待确认收件箱...
    </div>

    <!-- 清零空状态 -->
    <div
      v-else-if="items.length === 0"
      class="glass-panel rounded-2xl p-14 text-center space-y-4"
    >
      <div class="space-y-1.5">
        <div class="text-base font-bold text-white">待确认导入已全部清零</div>
        <div class="text-xs text-slate-400">
          上传微信/支付宝 CSV 账单或按 Ctrl+V 粘贴续费列表截图，体验自动提取 → 人工确认 → 大盘翻页刷新
        </div>
      </div>
      <div class="flex flex-wrap items-center justify-center gap-2.5 pt-1">
        <button
          type="button"
          class="btn-secondary text-xs px-4 py-2 flex items-center gap-1.5 font-medium"
          @click="appStore.openImportModal('csv')"
        >
          <FileSpreadsheet class="w-3.5 h-3.5 text-slate-300" />
          <span>导入 CSV 账单</span>
        </button>
        <button
          type="button"
          class="btn-primary text-xs px-4 py-2 flex items-center gap-1.5"
          @click="appStore.openImportModal('screenshot')"
        >
          <ImagePlus class="w-3.5 h-3.5" />
          <span>截图 AI 识别（Ctrl+V）</span>
        </button>
      </div>
    </div>

    <!-- 待确认草稿卡片列表 -->
    <div v-else class="space-y-4">
      <div
        v-for="item in items"
        :key="item.id"
        class="glass-panel rounded-2xl p-6 space-y-4"
      >
        <!-- 顶部标签行 -->
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2">
            <span
              class="text-xs px-2.5 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-400/25 font-medium"
            >
              {{ sourceBadgeLabel(item.source_type) }}
            </span>
            <span
              class="text-xs font-mono px-2.5 py-0.5 rounded-full border"
              :class="
                item.confidence < 80
                  ? 'bg-amber-500/20 text-amber-200 border-amber-400/45 font-semibold'
                  : 'bg-white/5 text-slate-400 border-white/10'
              "
            >
              置信度 {{ item.confidence }}%{{ item.confidence < 80 ? ' · 建议复核' : '' }}
            </span>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <span
              v-if="edits[item.id] && !edits[item.id].next_billing_date"
              class="text-xs px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-400/35 font-medium"
            >
              缺少扣费日期 · 请手动补充
            </span>
          </div>
        </div>

        <!-- 查重命中：原价 vs 新价对比条 + 更新原订阅 / 另存为独立新订阅 切换 -->
        <div
          v-if="item.is_duplicate && edits[item.id]"
          class="rounded-xl border border-amber-400/35 bg-amber-500/10 p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs"
        >
          <div class="space-y-0.5">
            <div class="font-semibold text-amber-200">
              检测到已存在同名订阅 ·
              {{ priceDeltaLabel(item.original_amount, edits[item.id].amount, edits[item.id].currency) }}
            </div>
            <div class="text-slate-300 font-mono">
              原记录 {{ formatCurrency(item.original_amount ?? 0, edits[item.id].currency) }} →
              本次识别 {{ formatCurrency(edits[item.id].amount, edits[item.id].currency) }}
            </div>
          </div>

          <div class="inline-flex rounded-lg p-0.5 bg-slate-950/70 border border-white/12">
            <button
              type="button"
              class="px-3 py-1 rounded-md text-xs transition"
              :class="
                !edits[item.id].save_as_new
                  ? 'bg-white text-slate-950 font-semibold'
                  : 'text-slate-300 hover:text-white'
              "
              @click="edits[item.id].save_as_new = false"
            >
              更新原订阅（默认）
            </button>
            <button
              type="button"
              class="px-3 py-1 rounded-md text-xs transition"
              :class="
                edits[item.id].save_as_new
                  ? 'bg-white text-slate-950 font-semibold'
                  : 'text-slate-300 hover:text-white'
              "
              @click="edits[item.id].save_as_new = true"
            >
              另存为独立新订阅
            </button>
          </div>
        </div>

        <!-- 行内编辑字段网格（缺失日期或置信度 < 80% 琥珀色高亮边框） -->
        <div v-if="edits[item.id]" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 text-xs">
          <div class="lg:col-span-2">
            <label class="block text-slate-400 mb-1.5">服务名称</label>
            <input
              v-model="edits[item.id].service_name"
              type="text"
              class="w-full px-3 py-2 rounded-xl border bg-slate-900/75 text-white focus:outline-none focus:border-cyan-400"
              :class="
                item.confidence < 80
                  ? 'border-amber-400/70 ring-1 ring-amber-400/20'
                  : 'border-white/12'
              "
            />
          </div>

          <div>
            <label class="block text-slate-400 mb-1.5">分类</label>
            <select
              v-model="edits[item.id].category"
              class="w-full px-3 py-2 rounded-xl border border-white/12 bg-slate-900/75 text-white focus:outline-none focus:border-cyan-400"
            >
              <option v-for="cat in CATEGORIES" :key="cat" :value="cat">{{ cat }}</option>
            </select>
          </div>

          <div>
            <label class="block text-slate-400 mb-1.5">金额与币种</label>
            <div class="flex gap-1.5">
              <input
                v-model.number="edits[item.id].amount"
                type="number"
                step="0.01"
                min="0.01"
                class="w-full px-2.5 py-2 rounded-xl border bg-slate-900/75 text-white focus:outline-none focus:border-cyan-400"
                :class="
                  item.confidence < 80
                    ? 'border-amber-400/70 ring-1 ring-amber-400/20'
                    : 'border-white/12'
                "
              />
              <select
                v-model="edits[item.id].currency"
                class="px-2 py-2 rounded-xl border border-white/12 bg-slate-900/75 text-white focus:outline-none"
              >
                <option v-for="cur in CURRENCIES" :key="cur" :value="cur">{{ cur }}</option>
              </select>
            </div>
          </div>

          <div>
            <label class="block text-slate-400 mb-1.5">计费周期</label>
            <select
              v-model="edits[item.id].billing_cycle"
              class="w-full px-3 py-2 rounded-xl border bg-slate-900/75 text-white focus:outline-none focus:border-cyan-400"
              :class="
                item.confidence < 80
                  ? 'border-amber-400/70 ring-1 ring-amber-400/20'
                  : 'border-white/12'
              "
            >
              <option value="weekly">每周续费</option>
              <option value="monthly">每月续费</option>
              <option value="quarterly">每季续费</option>
              <option value="yearly">每年续费</option>
            </select>
          </div>

          <div>
            <label class="block text-slate-400 mb-1.5">下次扣费日期 *</label>
            <input
              v-model="edits[item.id].next_billing_date"
              type="date"
              class="w-full px-3 py-2 rounded-xl border bg-slate-900/75 text-white focus:outline-none focus:border-cyan-400"
              :class="
                !edits[item.id].next_billing_date
                  ? 'border-amber-400/85 ring-2 ring-amber-400/25'
                  : 'border-white/12'
              "
            />
          </div>
        </div>

        <!-- 底部来源摘要、试用勾选与操作按钮 -->
        <div
          v-if="edits[item.id]"
          class="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-white/10 text-xs"
        >
          <div class="flex flex-wrap items-center gap-4 text-slate-400">
            <span>{{ item.raw_summary }}</span>
            <label class="inline-flex items-center gap-1.5 text-slate-300 cursor-pointer select-none">
              <input
                v-model="edits[item.id].is_trial"
                type="checkbox"
                class="w-3.5 h-3.5 accent-cyan-400"
              />
              <span>免费试用期</span>
            </label>
          </div>

          <div class="flex items-center gap-2">
            <button
              type="button"
              class="btn-secondary px-3.5 py-2 font-medium"
              :disabled="busyIds[item.id]"
              @click="handleIgnoreOne(item)"
            >
              忽略
            </button>
            <button
              type="button"
              class="btn-primary px-4 py-2"
              :disabled="busyIds[item.id]"
              @click="handleConfirmOne(item)"
            >
              {{
                busyIds[item.id]
                  ? '入库中...'
                  : item.is_duplicate && !edits[item.id].save_as_new
                    ? '确认更新原订阅'
                    : '确认入库'
              }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
