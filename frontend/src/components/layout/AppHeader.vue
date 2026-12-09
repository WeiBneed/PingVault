<script setup lang="ts">
/**
 * 顶部吸顶液态玻璃栏：
 * - 左侧展示当前路由页面标题与每分钟自动校准的本机「今日日期 + 星期」；
 * - 右侧集成清爽「液态玻璃主题快切胶囊」（冰川晴空 / 薄荷冰晶 / 暮云紫晶 / 经典暗夜）以及 CSV 导入、截图识别与新增订阅入口，
 *   让用户在总览大盘或任意页面均可零跳转实时对比多款液态玻璃模板效果。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { FileSpreadsheet, ImagePlus, Palette, Plus } from 'lucide-vue-next'
import { updateSettings } from '@/lib/api'
import { formatLocalHeaderDate } from '@/lib/format'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { BgMode, ThemePreset } from '@/types/api'

const emit = defineEmits<{
  openAddSub: []
  openImport: [mode: 'csv' | 'screenshot']
}>()

interface QuickPresetOption {
  id: ThemePreset
  label: string
  swatch: string
  bgMode: BgMode
  brightness: number
}

const QUICK_PRESETS: QuickPresetOption[] = [
  {
    id: 'glacial_sky',
    label: '冰川晴空',
    swatch: 'linear-gradient(135deg, #e0f2fe 0%, #38bdf8 100%)',
    bgMode: 'liquid_glass',
    brightness: 100,
  },
  {
    id: 'mint_breeze',
    label: '薄荷冰晶',
    swatch: 'linear-gradient(135deg, #d1fae5 0%, #2dd4bf 100%)',
    bgMode: 'liquid_glass',
    brightness: 100,
  },
  {
    id: 'twilight_crystal',
    label: '暮云紫晶',
    swatch: 'linear-gradient(135deg, #e0e7ff 0%, #818cf8 100%)',
    bgMode: 'liquid_glass',
    brightness: 100,
  },
  {
    id: 'abyss_ocean',
    label: '深海暗夜',
    swatch: 'linear-gradient(135deg, #0f172a 0%, #0891b2 100%)',
    bgMode: 'video',
    brightness: 85,
  },
]

const route = useRoute()
const appStore = useAppStore()
const toastStore = useToastStore()
const todayText = ref<string>(formatLocalHeaderDate())
const pickerOpen = ref(false)
let timerId: number | undefined

const pageTitle = computed(() => {
  return (route.meta.title as string | undefined) ?? '总览大盘'
})

const currentPresetLabel = computed(() => {
  if (appStore.appearance.bg_mode === 'custom_image' || appStore.appearance.bg_mode === 'custom_video') {
    return '自定义壁纸'
  }
  const hit = QUICK_PRESETS.find((p) => p.id === appStore.appearance.theme_preset)
  return hit?.label ?? '冰川晴空'
})

async function handleQuickSelectPreset(opt: QuickPresetOption): Promise<void> {
  pickerOpen.value = false
  appStore.applyAppearance({
    bg_mode: opt.bgMode,
    theme_preset: opt.id,
    brightness: opt.brightness,
  })
  try {
    const saved = await updateSettings({
      appearance: {
        bg_mode: opt.bgMode,
        theme_preset: opt.id,
        brightness: opt.brightness,
      },
    })
    appStore.applySettingsSnapshot(saved)
    toastStore.push(`已切换主题模板：${opt.label}`, 'info', 2000)
  } catch {
    // 忽略静默保存失败
  }
}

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
  <header class="sticky top-0 z-20 h-16 glass-header px-8 flex items-center justify-between gap-3">
    <div class="flex items-center gap-3 min-w-0">
      <h1 class="text-lg font-bold tracking-tight text-white truncate">{{ pageTitle }}</h1>
      <span class="hidden sm:inline-block text-xs px-2.5 py-0.5 rounded-full bg-white/5 border border-white/10 text-slate-400 shrink-0">
        {{ todayText }}
      </span>
    </div>

    <div class="flex items-center gap-2 shrink-0">
      <!-- 顶栏一键液态玻璃模板快切器 -->
      <div class="relative">
        <button
          type="button"
          class="btn-secondary text-xs px-3 py-1.5 flex items-center gap-1.5 font-medium"
          title="快速切换液态玻璃主题模板"
          @click="pickerOpen = !pickerOpen"
        >
          <Palette class="w-3.5 h-3.5 text-cyan-300" />
          <span>{{ currentPresetLabel }}</span>
        </button>

        <div
          v-if="pickerOpen"
          class="fixed inset-0 z-30"
          @click="pickerOpen = false"
        />

        <div
          v-if="pickerOpen"
          class="absolute right-0 mt-2 w-52 glass-panel rounded-2xl p-2 z-40 space-y-1 text-xs fade-up"
        >
          <div class="px-2.5 py-1 text-[11px] font-semibold text-slate-400">
            液态玻璃清爽主题模板
          </div>
          <button
            v-for="opt in QUICK_PRESETS"
            :key="opt.id"
            type="button"
            class="w-full flex items-center justify-between px-2.5 py-2 rounded-xl transition"
            :class="
              appStore.appearance.theme_preset === opt.id &&
              appStore.appearance.bg_mode !== 'custom_image' &&
              appStore.appearance.bg_mode !== 'custom_video'
                ? 'nav-active'
                : 'text-slate-300 hover:bg-white/10'
            "
            @click="handleQuickSelectPreset(opt)"
          >
            <span class="flex items-center gap-2">
              <span
                class="w-3.5 h-3.5 rounded-full border border-white/60 shadow-xs shrink-0"
                :style="{ background: opt.swatch }"
              />
              <span>{{ opt.label }}</span>
            </span>
            <span
              v-if="
                appStore.appearance.theme_preset === opt.id &&
                appStore.appearance.bg_mode !== 'custom_image' &&
                appStore.appearance.bg_mode !== 'custom_video'
              "
              class="text-[10px] font-mono text-cyan-300"
            >
              当前
            </span>
          </button>
        </div>
      </div>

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
