<script setup lang="ts">
/**
 * 订阅详情与关闭自动续费分步指引抽屉：
 * 展示原币种与折合人民币成本、倒计时翻页牌、分步退订指引与安全外链，
 * 底部提供「我已完成退订（标为已取消）」快捷止损归档按钮。
 */
import { computed, ref } from 'vue'
import { ExternalLink, Pencil } from 'lucide-vue-next'
import SlideDrawer from '@/components/common/SlideDrawer.vue'
import SplitFlapText from '@/components/common/SplitFlapText.vue'
import { updateSubscription } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useToastStore } from '@/stores/toastStore'
import type { SubscriptionRead } from '@/types/api'

const props = defineProps<{
  open: boolean
  subscription: SubscriptionRead | null
}>()

const emit = defineEmits<{
  close: []
  edit: [sub: SubscriptionRead]
  cancelled: [sub: SubscriptionRead]
}>()

const toastStore = useToastStore()
const cancelling = ref(false)

/** 仅放行 http:// 或 https:// 协议外链，防止 javascript: XSS。 */
const safeCancelUrl = computed(() => {
  const url = props.subscription?.cancel_url?.trim() ?? ''
  return url.startsWith('http://') || url.startsWith('https://') ? url : ''
})

function cycleUnit(cycle: string): string {
  switch (cycle) {
    case 'weekly':
      return '周'
    case 'quarterly':
      return '季'
    case 'yearly':
      return '年'
    default:
      return '月'
  }
}

async function handleMarkCancelled(): Promise<void> {
  if (!props.subscription) return
  cancelling.value = true
  try {
    const updated = await updateSubscription(props.subscription.id, { status: 'cancelled' })
    toastStore.push(`已将「${updated.name}」标为已退订，不再计入支出统计`, 'success')
    emit('cancelled', updated)
    emit('close')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '操作失败', 'error')
  } finally {
    cancelling.value = false
  }
}
</script>

<template>
  <SlideDrawer :open="open" @close="emit('close')">
    <template v-if="subscription">
      <div class="flex items-start justify-between gap-3">
        <div class="flex items-center gap-3.5">
          <div
            class="w-12 h-12 rounded-2xl border border-white/12 bg-white/5 flex items-center justify-center font-mono font-bold text-sm text-cyan-200 shrink-0"
          >
            {{ subscription.icon_code }}
          </div>
          <div>
            <div class="text-xs text-slate-400">{{ subscription.category }}</div>
            <h2 class="text-lg font-bold text-white">{{ subscription.name }}</h2>
          </div>
        </div>
        <button
          type="button"
          class="btn-secondary text-xs px-2.5 py-1.5 flex items-center gap-1"
          @click="emit('edit', subscription)"
        >
          <Pencil class="w-3 h-3" />
          <span>编辑</span>
        </button>
      </div>

      <div class="grid grid-cols-2 gap-3 text-xs">
        <div class="p-3.5 rounded-xl border border-white/10 bg-white/[0.03]">
          <div class="text-slate-400">扣费金额</div>
          <div class="text-base font-bold mt-1 tabular-nums text-white">
            {{ formatCurrency(subscription.amount, subscription.currency) }} / {{ cycleUnit(subscription.billing_cycle) }}
          </div>
          <div v-if="subscription.currency !== 'CNY'" class="text-[11px] text-slate-400 mt-0.5">
            约 ¥{{ subscription.equivalent_cny.toFixed(2) }}
          </div>
        </div>

        <div class="p-3.5 rounded-xl border border-white/10 bg-white/[0.03]">
          <div class="text-slate-400">下次扣费（{{ subscription.next_billing_date }}）</div>
          <div class="mt-1 flex items-center gap-1.5">
            <SplitFlapText
              :value="String(Math.max(0, subscription.days_left)).padStart(2, '0')"
              :variant="subscription.days_left <= 3 ? 'danger' : subscription.days_left <= 10 ? 'warn' : 'normal'"
              size="sm"
            />
            <span class="text-slate-400">天后</span>
          </div>
        </div>
      </div>

      <div
        v-if="subscription.notes"
        class="px-3.5 py-2.5 rounded-xl border border-white/10 bg-white/[0.02] text-xs text-slate-300"
      >
        <span class="text-slate-400">账号备注：</span>{{ subscription.notes }}
      </div>

      <div class="p-4 rounded-2xl border border-white/10 bg-white/[0.03] space-y-2.5">
        <div class="text-xs font-bold text-white">关闭自动续费 / 退订操作指引</div>
        <div class="text-xs text-slate-300 whitespace-pre-line leading-relaxed">
          {{ subscription.cancel_guide || '前往对应支付平台（微信/支付宝/Apple ID）或官网账户设置关闭自动续费。' }}
        </div>
        <a
          v-if="safeCancelUrl"
          :href="safeCancelUrl"
          target="_blank"
          rel="noopener noreferrer"
          class="inline-flex items-center gap-1 mt-1 text-xs text-cyan-300 hover:underline font-medium"
        >
          <span>前往官方退订入口</span>
          <ExternalLink class="w-3 h-3" />
        </a>
      </div>
    </template>

    <template #footer>
      <button
        v-if="subscription && subscription.status !== 'cancelled'"
        type="button"
        class="btn-primary text-xs px-4 py-2"
        :disabled="cancelling"
        @click="handleMarkCancelled"
      >
        {{ cancelling ? '处理中...' : '我已完成退订（标为已取消）' }}
      </button>
    </template>
  </SlideDrawer>
</template>
