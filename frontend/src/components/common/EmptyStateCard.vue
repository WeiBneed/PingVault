<script setup lang="ts">
/**
 * 通用空状态引导大卡片（用于首次无数据时引导加载 Demo 或导入 CSV）。
 */
import { Radar } from 'lucide-vue-next'

withDefaults(
  defineProps<{
    title: string
    description: string
  }>(),
  {},
)
</script>

<template>
  <div class="glass-panel rounded-2xl p-10 sm:p-12 text-center space-y-5 fade-up">
    <div
      class="w-14 h-14 mx-auto rounded-2xl flex items-center justify-center bg-gradient-to-br from-cyan-500/20 to-indigo-500/20 border border-cyan-400/30 text-cyan-300 shadow-lg shadow-cyan-500/10"
    >
      <Radar class="w-7 h-7" />
    </div>
    <div class="space-y-1.5 max-w-md mx-auto">
      <h2 class="text-base font-bold text-white">{{ title }}</h2>
      <p class="text-xs text-slate-400 leading-relaxed">{{ description }}</p>
    </div>
    <div class="flex flex-wrap items-center justify-center gap-3 pt-1">
      <slot name="actions" />
    </div>
  </div>
</template>
