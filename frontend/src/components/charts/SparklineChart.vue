<script setup lang="ts">
/**
 * 探针卡片微缩面积折线图（工程规范 §10.2 / prototype.html L547-L557）：
 * - 固定 104×32 视口原生轻量 SVG，零外部图表库依赖；
 * - 当有效采样点不足 2 个时，渲染平缓水平虚线占位，防止除零或单点坐标崩塌。
 */
import { computed } from 'vue'

const WIDTH = 104
const HEIGHT = 32
const PAD_Y = 3

const props = withDefaults(
  defineProps<{
    points: number[]
    strokeColor?: string
  }>(),
  {
    strokeColor: '#22d3ee',
  },
)

const validPoints = computed(() =>
  (props.points ?? []).filter((v): v is number => typeof v === 'number' && Number.isFinite(v)),
)

const hasEnoughPoints = computed(() => validPoints.value.length >= 2)

const geometry = computed(() => {
  const pts = validPoints.value
  if (pts.length < 2) {
    return { line: '', area: '' }
  }
  const max = Math.max(...pts)
  const min = Math.min(...pts)
  const range = max - min
  const innerH = HEIGHT - PAD_Y * 2

  const coords = pts.map((v, i) => {
    const x = (i / (pts.length - 1)) * WIDTH
    // 若所有点数值完全相等（如新域名连续几天均为 260 天），居中平绘直线而非贴底
    const y = range === 0 ? HEIGHT / 2 : HEIGHT - ((v - min) / range) * innerH - PAD_Y
    return `${x.toFixed(1)},${y.toFixed(1)}`
  })

  const line = coords.join(' ')
  const area = `0,${HEIGHT} ${line} ${WIDTH},${HEIGHT}`
  return { line, area }
})
</script>

<template>
  <svg
    :viewBox="`0 0 ${WIDTH} ${HEIGHT}`"
    class="w-[104px] h-8 shrink-0 overflow-visible select-none"
    aria-hidden="true"
  >
    <template v-if="hasEnoughPoints">
      <polygon :points="geometry.area" :fill="strokeColor" fill-opacity="0.16" />
      <polyline
        :points="geometry.line"
        fill="none"
        :stroke="strokeColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>
    <template v-else>
      <line
        x1="2"
        :y1="HEIGHT / 2"
        :x2="WIDTH - 2"
        :y2="HEIGHT / 2"
        stroke="rgba(148, 163, 184, 0.38)"
        stroke-width="1.5"
        stroke-dasharray="4 3"
        stroke-linecap="round"
      />
    </template>
  </svg>
</template>
