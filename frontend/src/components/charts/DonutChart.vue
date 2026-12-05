<script setup lang="ts">
/**
 * 原生轻量 SVG 分类支出环形图：
 * 使用 <circle stroke-dasharray> 绘制，鼠标悬停扇区时高亮放大 stroke-width 并在圆心展示该分类金额。
 */
import { computed, ref } from 'vue'
import { formatCurrency } from '@/lib/format'

export interface DonutItem {
  category: string
  value: number
  percentage: number
}

const props = defineProps<{
  items: DonutItem[]
}>()

const PALETTE = ['#22d3ee', '#818cf8', '#a78bfa', '#34d399', '#fbbf24', '#fb7185']
const RADIUS = 42
const CIRCUMFERENCE = 2 * Math.PI * RADIUS

const hoveredIndex = ref<number | null>(null)

const totalValue = computed(() => {
  return props.items.reduce((sum, item) => sum + item.value, 0)
})

const segments = computed(() => {
  const total = totalValue.value
  let offset = 0
  return props.items.map((item, idx) => {
    const ratio = total > 0 ? item.value / total : 0
    const dash = ratio * CIRCUMFERENCE
    const seg = {
      ...item,
      color: PALETTE[idx % PALETTE.length],
      dashArray: `${dash.toFixed(2)} ${(CIRCUMFERENCE - dash).toFixed(2)}`,
      dashOffset: (-offset).toFixed(2),
    }
    offset += dash
    return seg
  })
})

const activeItem = computed(() => {
  if (hoveredIndex.value === null) return null
  return segments.value[hoveredIndex.value] ?? null
})
</script>

<template>
  <div class="flex items-center gap-6">
    <div class="relative w-28 h-28 shrink-0">
      <svg viewBox="0 0 112 112" class="w-28 h-28 -rotate-90">
        <circle
          cx="56"
          cy="56"
          :r="RADIUS"
          fill="none"
          stroke="rgba(255,255,255,0.08)"
          stroke-width="11"
        />
        <circle
          v-for="(seg, idx) in segments"
          :key="seg.category"
          cx="56"
          cy="56"
          :r="RADIUS"
          fill="none"
          :stroke="seg.color"
          :stroke-width="hoveredIndex === idx ? 14 : 11"
          :stroke-dasharray="seg.dashArray"
          :stroke-dashoffset="seg.dashOffset"
          class="cursor-pointer transition-all duration-150"
          @mouseenter="hoveredIndex = idx"
          @mouseleave="hoveredIndex = null"
        />
      </svg>

      <!-- 圆心动态摘要 -->
      <div
        class="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center px-2"
      >
        <template v-if="activeItem">
          <span class="text-[10px] text-slate-300 truncate max-w-[72px]">
            {{ activeItem.category }}
          </span>
          <span class="text-xs font-bold font-mono text-white">
            {{ formatCurrency(activeItem.value, 'CNY', 0) }}
          </span>
        </template>
        <template v-else>
          <span class="text-[10px] text-slate-400">月均合计</span>
          <span class="text-xs font-bold font-mono text-white">
            {{ formatCurrency(totalValue, 'CNY', 0) }}
          </span>
        </template>
      </div>
    </div>

    <!-- 右侧图例明细 -->
    <div class="flex-1 space-y-2.5 text-xs min-w-0">
      <div
        v-for="(seg, idx) in segments"
        :key="seg.category"
        class="flex items-center justify-between gap-2 cursor-pointer rounded-md px-1.5 py-0.5 transition"
        :class="hoveredIndex === idx ? 'bg-white/5' : ''"
        @mouseenter="hoveredIndex = idx"
        @mouseleave="hoveredIndex = null"
      >
        <span class="flex items-center gap-2 text-slate-200 font-medium truncate">
          <span
            class="w-2.5 h-2.5 rounded-full shrink-0"
            :style="{ background: seg.color }"
          />
          <span class="truncate">{{ seg.category }}</span>
        </span>
        <span class="font-mono tabular-nums text-slate-400 shrink-0">
          ¥{{ seg.value.toFixed(0) }} · {{ Math.round(seg.percentage) }}%
        </span>
      </div>
    </div>
  </div>
</template>
