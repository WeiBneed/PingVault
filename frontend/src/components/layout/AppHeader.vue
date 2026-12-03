<script setup lang="ts">
/**
 * 顶部吸顶毛玻璃栏：
 * 左侧展示当前路由页面标题与每分钟自动校准的本机「今日日期 + 星期」；
 * 右侧提供极简 Vercel/Linear 风格的 CSV 导入、截图识别与新增订阅入口。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { FileSpreadsheet, ImagePlus, Plus } from 'lucide-vue-next'
import { formatLocalHeaderDate } from '@/lib/format'

const emit = defineEmits<{
  openAddSub: []
  openImport: [mode: 'csv' | 'screenshot']
}>()

const route = useRoute()
const todayText = ref<string>(formatLocalHeaderDate())
let timerId: number | undefined

const pageTitle = computed(() => {
  return (route.meta.title as string | undefined) ?? '总览大盘'
})

onMounted(() => {
  todayText.value = formatLocalHeaderDate()
  timerId = window.setInterval(() => {
    todayText.value = formatLocalHeaderDate()
  }, 60_000)
})

onBeforeUnmount(() => {
  if (timerId !== undefined) {
    window.clearInterval(timerId)
  }
})
</script>

<template>
  <header class="sticky top-0 z-20 h-16 glass-header px-8 flex items-center justify-between">
    <div class="flex items-center gap-3">
      <h1 class="text-lg font-bold tracking-tight text-white">{{ pageTitle }}</h1>
      <span class="text-xs px-2.5 py-0.5 rounded-full bg-white/5 border border-white/10 text-slate-400">
        {{ todayText }}
      </span>
    </div>

    <div class="flex items-center gap-2">
      <button
        type="button"
        class="btn-secondary text-xs px-3 py-1.5 flex items-center gap-1.5 font-medium"
        @click="emit('openImport', 'csv')"
      >
        <FileSpreadsheet class="w-3.5 h-3.5 text-slate-300" />
        <span>导入 CSV</span>
      </button>
      <button
        type="button"
        class="btn-secondary text-xs px-3 py-1.5 flex items-center gap-1.5 font-medium"
        @click="emit('openImport', 'screenshot')"
      >
        <ImagePlus class="w-3.5 h-3.5 text-slate-300" />
        <span>截图识别</span>
      </button>
      <button
        type="button"
        class="btn-primary text-xs px-3.5 py-1.5 flex items-center gap-1.5"
        @click="emit('openAddSub')"
      >
        <Plus class="w-3.5 h-3.5" />
        <span>新增订阅</span>
      </button>
    </div>
  </header>
</template>
