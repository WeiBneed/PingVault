<script setup lang="ts">
/**
 * 探针详情抽屉 7 天响应式 SVG 趋势大曲线（工程规范 §10.2 TrendLineChart / prototype.html L1060-L1092）：
 * - 固定 `340×140` 视口原生轻量 SVG，零外部图表库依赖；
 * - 绘制橙色 `stroke-dasharray="4 3"` 水平预警阈值虚线；
 * - 鼠标移入任意采样圆点时展示精确采样时间、数值与标准化 `delta_cost` 悬浮提示层。
 */
import { computed, ref } from 'vue'
import type { ProbeTrendPoint } from '@/types/api'

const WIDTH = 340
const HEIGHT = 140
const PAD_L = 38
const PAD_R = 12
const PAD_T = 14
const PAD_B = 24
const PLOT_W = WIDTH - PAD_L - PAD_R
const PLOT_H = HEIGHT - PAD_T - PAD_B

const props = withDefaults(
  defineProps<{
    points: ProbeTrendPoint[]
    threshold?: number | null
    strokeColor?: string
    currency?: string
    mode?: string
  }>(),
  {
    threshold: null,
    strokeColor: '#22d3ee',
    currency: 'CNY',
    mode: 'balance',
  },
)

const hoveredIndex = ref<number | null>(null)

const unitSymbol = computed(() => {
  if (props.currency === 'CNY') return '¥'
  if (props.currency === 'USD') return '$'
  return ''
})

const unitSuffix = computed(() => {
  if (props.currency === 'DAYS') return '天'
  if (props.currency === 'PCT') return '%'
  return ''
})

const chartData = computed(() => {
  const pts = props.points ?? []
  if (pts.length === 0) {
    return null
  }

  const values = pts.map((p) => p.value)
  const thVal = props.threshold !== null && props.threshold !== undefined ? props.threshold : null

  const rawMax = Math.max(...values, thVal ?? 0)
  const rawMin = Math.min(0, ...values)
  const max = rawMax === 0 ? 10 : rawMax * 1.12
  const min = rawMin < 0 ? rawMin * 1.15 : 0
  const range = max - min || 1

  const coords = pts.map((pt, idx) => {
    const x =
      pts.length === 1
        ? PAD_L + PLOT_W / 2
        : PAD_L + (idx / (pts.length - 1)) * PLOT_W
    const y = PAD_T + PLOT_H - ((pt.value - min) / range) * PLOT_H
    return {
      x,
      y,
      point: pt,
    }
  })

  const line = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ')
  const firstX = coords[0]!.x
  const lastX = coords[coords.length - 1]!.x
  const baselineY = PAD_T + PLOT_H
  const area = `${firstX.toFixed(1)},${baselineY} ${line} ${lastX.toFixed(1)},${baselineY}`

  const thresholdY =
    thVal !== null ? PAD_T + PLOT_H - ((thVal - min) / range) * PLOT_H : null

  return {
    coords,
    line,
    area,
    max,
    min,
    thresholdY,
    thVal,
  }
})

const hoveredNode = computed(() => {
  if (hoveredIndex.value === null || !chartData.value) return null
  return chartData.value.coords[hoveredIndex.value] ?? null
})

const xAxisLabels = computed(() => {
  const pts = props.points ?? []
  if (pts.length === 0) return []
  if (pts.length === 1) {
    return [{ x: PAD_L + PLOT_W / 2 - 14, text: formatShortDate(pts[0]!.checked_at) }]
  }
  const indices = Array.from(new Set([0, Math.floor((pts.length - 1) / 2), pts.length - 1]))
  return indices.map((idx) => {
    const xRatio = idx / (pts.length - 1)
    return {
      x: PAD_L + xRatio * (PLOT_W - 28),
      text: idx === pts.length - 1 ? '最新' : formatShortDate(pts[idx]!.checked_at),
    }
  })
})

function formatShortDate(iso: string): string {
  const ts = Date.parse(iso)
  if (Number.isNaN(ts)) return ''
  const dt = new Date(ts)
  return `${dt.getMonth() + 1}/${dt.getDate()}`
}

function formatExactDateTime(iso: string): string {
  const ts = Date.parse(iso)
  if (Number.isNaN(ts)) return iso
  const dt = new Date(ts)
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  const hh = String(dt.getHours()).padStart(2, '0')
  const mm = String(dt.getMinutes()).padStart(2, '0')
  return `${m}-${d} ${hh}:${mm}`
}

function formatAxisTick(val: number): string {
  if (props.currency === 'DAYS') {
    return `${Math.round(val)}天`
  }
  if (props.currency === 'PCT') {
    return `${Math.round(val)}%`
  }
  return `${unitSymbol.value}${Math.abs(val) >= 100 ? val.toFixed(0) : val.toFixed(1)}`
}

function formatValueText(val: number): string {
  if (props.currency === 'DAYS') {
    return `${Math.round(val)} 天`
  }
  if (props.currency === 'PCT') {
    return `${val.toFixed(1)}%`
  }
  return `${unitSymbol.value}${val.toFixed(2)}`
}

function formatDeltaText(delta: number | null): string {
  if (delta === null || delta === undefined || props.mode === 'infra') {
    return ''
  }
  if (delta === 0) {
    return '增量 0.00'
  }
  const formatted = delta < 0.01 ? delta.toFixed(4) : delta.toFixed(2)
  return props.mode === 'usage'
    ? `本次 +${unitSymbol.value}${formatted}`
    : `消耗 -${unitSymbol.value}${formatted}`
}
</script>

<template>
  <div class="relative select-none" @mouseleave="hoveredIndex = null">
    <div
      v-if="!chartData"
      class="h-36 rounded-xl border border-dashed border-white/10 flex items-center justify-center text-xs text-slate-400"
    >
      暂无近 7 天采样点数据，点击下方「立即重测」采集首点
    </div>

    <template v-else>
      <svg :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" class="w-full h-36 overflow-visible">
        <!-- Horizontal Reference Grid Lines -->
        <line
          :x1="PAD_L"
          :y1="PAD_T"
          :x2="PAD_L + PLOT_W"
          :y2="PAD_T"
          stroke="rgba(255,255,255,0.06)"
        />
        <line
          :x1="PAD_L"
          :y1="PAD_T + PLOT_H / 2"
          :x2="PAD_L + PLOT_W"
          :y2="PAD_T + PLOT_H / 2"
          stroke="rgba(255,255,255,0.06)"
        />
        <line
          :x1="PAD_L"
          :y1="PAD_T + PLOT_H"
          :x2="PAD_L + PLOT_W"
          :y2="PAD_T + PLOT_H"
          stroke="rgba(255,255,255,0.12)"
        />

        <!-- Y-Axis Min / Max Labels -->
        <text x="2" :y="PAD_T + 4" fill="#94a3b8" font-size="9" font-family="monospace">
          {{ formatAxisTick(chartData.max) }}
        </text>
        <text x="2" :y="PAD_T + PLOT_H + 3" fill="#94a3b8" font-size="9" font-family="monospace">
          {{ formatAxisTick(chartData.min) }}
        </text>

        <!-- Orange Dashed Warning Threshold Line (stroke-dasharray="4 3") -->
        <template
          v-if="
            chartData.thresholdY !== null &&
            chartData.thresholdY >= PAD_T - 4 &&
            chartData.thresholdY <= PAD_T + PLOT_H + 4
          "
        >
          <line
            :x1="PAD_L"
            :y1="chartData.thresholdY.toFixed(1)"
            :x2="PAD_L + PLOT_W"
            :y2="chartData.thresholdY.toFixed(1)"
            stroke="#f59e0b"
            stroke-dasharray="4 3"
            stroke-width="1.2"
            opacity="0.85"
          />
          <text
            :x="PAD_L + PLOT_W - 2"
            :y="Math.max(10, chartData.thresholdY - 4).toFixed(1)"
            text-anchor="end"
            fill="#fbbf24"
            font-size="9"
          >
            阈值 {{ unitSymbol }}{{ chartData.thVal }}{{ unitSuffix }}
          </text>
        </template>

        <!-- Area Fill & Trend Polyline -->
        <polygon v-if="chartData.coords.length >= 2" :points="chartData.area" :fill="strokeColor" fill-opacity="0.16" />
        <polyline
          v-if="chartData.coords.length >= 2"
          :points="chartData.line"
          fill="none"
          :stroke="strokeColor"
          stroke-width="2.2"
          stroke-linecap="round"
          stroke-linejoin="round"
        />

        <!-- Vertical Hover Guide Line -->
        <line
          v-if="hoveredNode"
          :x1="hoveredNode.x.toFixed(1)"
          :y1="PAD_T"
          :x2="hoveredNode.x.toFixed(1)"
          :y2="PAD_T + PLOT_H"
          stroke="rgba(255,255,255,0.22)"
          stroke-dasharray="2 2"
        />

        <!-- Interactive Sample Circles + Invisible Enlarged Hit Targets -->
        <g v-for="(node, idx) in chartData.coords" :key="idx">
          <circle
            :cx="node.x.toFixed(1)"
            :cy="node.y.toFixed(1)"
            :r="hoveredIndex === idx ? 5 : idx === chartData.coords.length - 1 ? 4 : 2.6"
            :fill="strokeColor"
            stroke="#090d16"
            stroke-width="1.5"
            class="transition-all duration-150"
          />
          <circle
            :cx="node.x.toFixed(1)"
            :cy="node.y.toFixed(1)"
            r="11"
            fill="transparent"
            class="cursor-pointer"
            @mouseenter="hoveredIndex = idx"
          />
        </g>

        <!-- X-Axis Labels -->
        <text
          v-for="(lb, idx) in xAxisLabels"
          :key="idx"
          :x="lb.x.toFixed(1)"
          :y="HEIGHT - 4"
          fill="#64748b"
          font-size="9"
        >
          {{ lb.text }}
        </text>
      </svg>

      <!-- Floating Tooltip on Node Hover -->
      <div
        v-if="hoveredNode"
        class="pointer-events-none absolute top-1 z-20 px-2.5 py-1.5 rounded-lg bg-slate-950/95 border border-white/15 shadow-xl text-[11px] text-slate-200 whitespace-nowrap"
        :style="{
          left: hoveredNode.x > WIDTH * 0.62 ? 'auto' : `${(hoveredNode.x / WIDTH) * 100}%`,
          right: hoveredNode.x > WIDTH * 0.62 ? `${((WIDTH - hoveredNode.x) / WIDTH) * 100}%` : 'auto',
        }"
      >
        <div class="font-mono text-[10px] text-slate-400">
          {{ formatExactDateTime(hoveredNode.point.checked_at) }}
        </div>
        <div class="font-mono font-bold text-white mt-0.5">
          {{ formatValueText(hoveredNode.point.value) }}
          <span
            v-if="formatDeltaText(hoveredNode.point.delta_cost)"
            class="ml-1.5 font-normal text-cyan-300"
          >
            {{ formatDeltaText(hoveredNode.point.delta_cost) }}
          </span>
        </div>
      </div>
    </template>
  </div>
</template>
