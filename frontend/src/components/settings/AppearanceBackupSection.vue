<script setup lang="ts">
/**
 * 设置中心分区 ④：液态玻璃主题模板库、自定义背景与数据安全备份（工程规范 §2.2 SettingsPage / §5.5 / §9.5）：
 * - 外观层：内置 4 套高颜值主题缩略图卡片（冰川晴空·液态玻璃 / 薄荷冰晶·液态玻璃 / 暮云紫晶·液态玻璃 / 经典深海暗夜）一键切换、
 *   实时动态流光折射开关、上传本地图片（<=10MB）或视频（<=30MB）实时应用且切路由零中断、
 *   亮度滑块（40% ~ 115%）实时预览 + 落盘保存、省电模式开关、恢复默认液态玻璃主题；
 * - 数据层：一键加载 Demo 数据（409 DATA_NOT_EMPTY 二次确认追加）、导出脱敏 JSON 备份、
 *   导入 JSON 恢复（异机恢复捕获 degraded_credentials_count 时展示需补填凭证清单）、输入 `RESET` 二次校验清空数据。
 */
import {
  AlertTriangle,
  Check,
  Database,
  Download,
  ImagePlus,
  RotateCcw,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-vue-next'
import { ref } from 'vue'
import {
  ApiClientError,
  downloadBackupExport,
  resetCustomBackground,
  resetDemoBusinessData,
  seedDemoData,
  updateSettings,
  uploadBackupImport,
  uploadCustomBackground,
} from '@/lib/api'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'
import type { BackupImportResponse, BgMode, ThemePreset } from '@/types/api'

const emit = defineEmits<{
  dataChanged: []
}>()

interface ThemeTemplateCard {
  preset: ThemePreset
  bgMode: BgMode
  title: string
  subtitle: string
  previewImg: string
  defaultBrightness: number
  tag: string
}

const THEME_TEMPLATES: ThemeTemplateCard[] = [
  {
    preset: 'glacial_sky',
    bgMode: 'liquid_glass',
    title: '冰川晴空 · 液态玻璃',
    subtitle: '干净清爽的冰蓝水晶丝带与透亮白玻璃折射（默认推荐）',
    previewImg: '/assets/bg_liquid_glacial.jpg',
    defaultBrightness: 100,
    tag: '清爽推荐',
  },
  {
    preset: 'mint_breeze',
    bgMode: 'liquid_glass',
    title: '薄荷冰晶 · 液态玻璃',
    subtitle: '清透海盐薄荷绿与珠光白曲面玻璃，护眼舒缓',
    previewImg: '/assets/bg_liquid_mint.jpg',
    defaultBrightness: 100,
    tag: '自然护眼',
  },
  {
    preset: 'twilight_crystal',
    bgMode: 'liquid_glass',
    title: '暮云紫晶 · 液态玻璃',
    subtitle: '柔和天青蓝紫棱镜色散光边，优雅灵动不沉闷',
    previewImg: '/assets/bg_liquid_twilight.jpg',
    defaultBrightness: 100,
    tag: '棱镜色散',
  },
  {
    preset: 'abyss_ocean',
    bgMode: 'video',
    title: '深海暗夜 · 经典动态海浪',
    subtitle: '沉浸暗夜深海动态视频与荧光青玻璃面板',
    previewImg: '/assets/bg_midnight_ocean.jpg',
    defaultBrightness: 85,
    tag: '暗夜模式',
  },
]

const appStore = useAppStore()
const toastStore = useToastStore()

const bgFileInput = ref<HTMLInputElement | null>(null)
const backupFileInput = ref<HTMLInputElement | null>(null)

const uploadingBg = ref(false)
const savingAppearance = ref(false)
const seedingDemo = ref(false)
const exportingBackup = ref(false)
const importingBackup = ref(false)
const resettingData = ref(false)
const resetConfirmInput = ref('')

// 异机备份恢复后若有因主密钥不同而安全降级的凭证，在此常驻提示用户补填
const lastRestoreNotice = ref<BackupImportResponse | null>(null)

function isTemplateSelected(tpl: ThemeTemplateCard): boolean {
  if (appStore.appearance.bg_mode === 'custom_image' || appStore.appearance.bg_mode === 'custom_video') {
    return false
  }
  return appStore.appearance.theme_preset === tpl.preset
}

async function handleSelectThemeTemplate(tpl: ThemeTemplateCard): Promise<void> {
  appStore.applyAppearance({
    bg_mode: tpl.bgMode,
    theme_preset: tpl.preset,
    brightness: tpl.defaultBrightness,
  })
  savingAppearance.value = true
  try {
    const saved = await updateSettings({
      appearance: {
        bg_mode: tpl.bgMode,
        theme_preset: tpl.preset,
        brightness: tpl.defaultBrightness,
      },
    })
    appStore.applySettingsSnapshot(saved)
    toastStore.push(`已应用主题模板「${tpl.title}」`, 'success', 2400)
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '切换主题模板失败', 'error')
  } finally {
    savingAppearance.value = false
  }
}

async function handleSwitchAbyssSubMode(mode: 'video' | 'static'): Promise<void> {
  appStore.applyAppearance({ bg_mode: mode, theme_preset: 'abyss_ocean' })
  savingAppearance.value = true
  try {
    const saved = await updateSettings({
      appearance: { bg_mode: mode, theme_preset: 'abyss_ocean' },
    })
    appStore.applySettingsSnapshot(saved)
    toastStore.push(
      mode === 'video' ? '已切换为动态暗夜海浪视频' : '已切换为静态深海插画',
      'info',
      2200,
    )
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '保存背景模式失败', 'error')
  } finally {
    savingAppearance.value = false
  }
}

/** 拖动滑块时 60fps 实时更新常驻背景滤镜，松手（@change）时自动落盘持久化。 */
function handleBrightnessLiveInput(e: Event): void {
  const val = Number((e.target as HTMLInputElement).value)
  if (!Number.isNaN(val)) {
    appStore.applyAppearance({ brightness: val })
  }
}

async function handleBrightnessCommit(): Promise<void> {
  try {
    const saved = await updateSettings({
      appearance: { brightness: appStore.appearance.brightness },
    })
    appStore.applySettingsSnapshot(saved)
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '保存背景亮度失败', 'error')
  }
}

async function handleTogglePowerSave(e: Event): Promise<void> {
  const checked = (e.target as HTMLInputElement).checked
  appStore.applyAppearance({ power_save: checked })
  try {
    const saved = await updateSettings({ appearance: { power_save: checked } })
    appStore.applySettingsSnapshot(saved)
    toastStore.push(
      checked ? '已开启省电模式（自动暂停动态流光与视频渲染）' : '已关闭省电模式（恢复动态液态流光）',
      'info',
      2400,
    )
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '保存省电设置失败', 'error')
  }
}

async function handlePickCustomBackground(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return

  const isVideo = file.type.startsWith('video/')
  const maxBytes = isVideo ? 30 * 1024 * 1024 : 10 * 1024 * 1024
  if (file.size > maxBytes) {
    toastStore.push(
      isVideo ? '自定义背景视频不能超过 30MB' : '自定义背景图片不能超过 10MB',
      'error',
    )
    return
  }

  uploadingBg.value = true
  try {
    const updatedApp = await uploadCustomBackground(file)
    appStore.applyAppearance(updatedApp)
    toastStore.push(
      updatedApp.bg_mode === 'custom_video'
        ? `已应用自定义动态背景：${file.name}`
        : `已应用自定义图片背景：${file.name}`,
      'success',
    )
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '上传背景文件失败', 'error')
  } finally {
    uploadingBg.value = false
  }
}

async function handleResetDefaultBackground(): Promise<void> {
  uploadingBg.value = true
  try {
    const updatedApp = await resetCustomBackground()
    appStore.applyAppearance(updatedApp)
    toastStore.push('已恢复为默认「冰川晴空·液态玻璃」清爽主题', 'info')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '恢复默认背景失败', 'error')
  } finally {
    uploadingBg.value = false
  }
}

async function handleSeedDemo(force = false): Promise<void> {
  seedingDemo.value = true
  try {
    const res = await seedDemoData(force)
    await appStore.refreshBadges()
    emit('dataChanged')
    toastStore.push(
      `演示数据加载完成：+${res.subscriptions_added} 订阅 / +${res.pending_items_added} 草稿 / +${res.probes_added} 探针`,
      'success',
    )
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'DATA_NOT_EMPTY') {
      if (window.confirm('当前库内已有真实订阅或探针数据，是否确认追加演示数据？')) {
        await handleSeedDemo(true)
      }
      return
    }
    toastStore.push(err instanceof Error ? err.message : '加载演示数据失败', 'error')
  } finally {
    seedingDemo.value = false
  }
}

async function handleExportBackup(): Promise<void> {
  exportingBackup.value = true
  try {
    const { blob, filename } = await downloadBackupExport()
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
    toastStore.push(`已导出脱敏备份文件：${filename}`, 'success')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '导出备份失败', 'error')
  } finally {
    exportingBackup.value = false
  }
}

async function handleImportBackupFile(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return

  if (!window.confirm(`确认从「${file.name}」恢复数据吗？当前库内业务记录将被备份内容覆盖。`)) {
    return
  }

  importingBackup.value = true
  lastRestoreNotice.value = null
  try {
    const res = await uploadBackupImport(file)
    await Promise.all([appStore.loadSettings(), appStore.refreshBadges()])
    emit('dataChanged')

    if (res.degraded_credentials_count > 0) {
      lastRestoreNotice.value = res
      toastStore.push(
        `备份已恢复，其中 ${res.degraded_credentials_count} 项加密凭证因主密钥不同已安全停用，请按提示补填`,
        'warning',
        6500,
      )
    } else {
      toastStore.push(
        `全量无损恢复成功：${res.subscriptions_restored} 项订阅、${res.probes_restored} 个探针`,
        'success',
      )
    }
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '导入备份失败（已自动回滚原数据）', 'error', 5200)
  } finally {
    importingBackup.value = false
  }
}

async function handleResetAllBusinessData(): Promise<void> {
  if (resetConfirmInput.value !== 'RESET') {
    toastStore.push('请在输入框中准确输入大写 RESET 以确认清空', 'warning')
    return
  }
  resettingData.value = true
  try {
    await resetDemoBusinessData('RESET')
    resetConfirmInput.value = ''
    lastRestoreNotice.value = null
    await appStore.refreshBadges()
    emit('dataChanged')
    toastStore.push('已清空全部订阅、收件箱与探针业务数据（保留系统与渠道配置）', 'info')
  } catch (err) {
    toastStore.push(err instanceof Error ? err.message : '清空数据失败', 'error')
  } finally {
    resettingData.value = false
  }
}

function bgModeBadgeLabel(mode: BgMode): string {
  switch (mode) {
    case 'liquid_glass':
      return '清爽液态玻璃（动态折射）'
    case 'video':
      return '深海动态海浪视频'
    case 'static':
      return '深海静态插画'
    case 'custom_image':
      return '自定义本地壁纸'
    case 'custom_video':
      return '自定义动态视频'
  }
}
</script>

<template>
  <section class="glass-panel rounded-2xl p-6 space-y-6">
    <!-- Part A: Liquid Glass Theme Templates & Custom Wallpaper -->
    <div class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="font-bold text-sm text-white flex items-center gap-2">
            <ImagePlus class="w-4 h-4 text-cyan-300" />
            <span>液态玻璃（Liquid Glass）主题模板与壁纸自定义</span>
          </h2>
          <p class="text-xs text-slate-400 mt-0.5">
            点击下方预设卡片即可全站实时切换清爽液态玻璃或经典暗夜风格（右上角顶栏亦可随时快切对比）
          </p>
        </div>
        <span class="text-[11px] px-2.5 py-0.5 rounded-full bg-cyan-500/15 text-cyan-200 border border-cyan-400/25 font-medium">
          {{ bgModeBadgeLabel(appStore.appearance.bg_mode) }}
        </span>
      </div>

      <!-- Visual Theme Preset Gallery (4 Cards) -->
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 text-xs">
        <button
          v-for="tpl in THEME_TEMPLATES"
          :key="tpl.preset"
          type="button"
          class="group text-left rounded-2xl border p-2.5 transition-all"
          :class="
            isTemplateSelected(tpl)
              ? 'border-sky-400 ring-2 ring-sky-400/30 bg-white/20 shadow-md'
              : 'border-white/15 bg-white/[0.04] hover:bg-white/10'
          "
          :disabled="savingAppearance"
          @click="handleSelectThemeTemplate(tpl)"
        >
          <div class="relative h-24 w-full rounded-xl overflow-hidden border border-white/25 mb-2.5">
            <img
              :src="tpl.previewImg"
              :alt="tpl.title"
              class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
            />
            <span
              class="absolute top-2 left-2 px-2 py-0.5 rounded-md text-[10px] font-semibold backdrop-blur-md"
              :class="
                tpl.preset === 'abyss_ocean'
                  ? 'bg-slate-950/70 text-cyan-200 border border-cyan-400/30'
                  : 'bg-white/80 text-sky-800 border border-white'
              "
            >
              {{ tpl.tag }}
            </span>
            <span
              v-if="isTemplateSelected(tpl)"
              class="absolute top-2 right-2 w-5 h-5 rounded-full bg-sky-500 text-white flex items-center justify-center shadow"
            >
              <Check class="w-3 h-3 stroke-[3]" />
            </span>
          </div>
          <div class="font-bold text-white truncate">{{ tpl.title }}</div>
          <div class="text-[11px] text-slate-400 line-clamp-2 mt-0.5 leading-snug">
            {{ tpl.subtitle }}
          </div>
        </button>
      </div>

      <!-- Optional Custom Upload & Abyss Video/Static Toggle -->
      <div class="flex flex-wrap items-center gap-2 text-xs pt-1">
        <template v-if="appStore.appearance.theme_preset === 'abyss_ocean'">
          <button
            type="button"
            class="px-3 py-1.5 rounded-lg border transition"
            :class="
              appStore.appearance.bg_mode === 'video'
                ? 'bg-white text-slate-950 border-white font-semibold'
                : 'btn-secondary'
            "
            :disabled="savingAppearance"
            @click="handleSwitchAbyssSubMode('video')"
          >
            动态海浪视频
          </button>
          <button
            type="button"
            class="px-3 py-1.5 rounded-lg border transition"
            :class="
              appStore.appearance.bg_mode === 'static'
                ? 'bg-white text-slate-950 border-white font-semibold'
                : 'btn-secondary'
            "
            :disabled="savingAppearance"
            @click="handleSwitchAbyssSubMode('static')"
          >
            静态深海插画
          </button>
        </template>

        <input
          ref="bgFileInput"
          type="file"
          accept="image/png,image/jpeg,image/webp,video/mp4,video/webm"
          class="hidden"
          @change="handlePickCustomBackground"
        />
        <button
          type="button"
          class="btn-secondary px-3.5 py-2 inline-flex items-center gap-1.5 font-medium"
          :disabled="uploadingBg"
          @click="bgFileInput?.click()"
        >
          <Upload class="w-3.5 h-3.5" />
          <span>{{ uploadingBg ? '上传校验中...' : '上传自定义图片 / 视频壁纸' }}</span>
        </button>

        <button
          v-if="appStore.appearance.custom_bg_url"
          type="button"
          class="btn-secondary px-3 py-2 inline-flex items-center gap-1 text-slate-300"
          :disabled="uploadingBg"
          @click="handleResetDefaultBackground"
        >
          <RotateCcw class="w-3.5 h-3.5" />
          <span>恢复默认液态玻璃</span>
        </button>
      </div>

      <!-- Brightness Slider (40% ~ 115%) + Power Save -->
      <div class="p-4 rounded-xl border border-white/10 bg-white/[0.03] space-y-3 text-xs">
        <div class="space-y-1.5">
          <div class="flex items-center justify-between">
            <label class="text-slate-300 font-medium">背景通透亮度调节（实时预览，松手自动保存）</label>
            <span class="font-mono text-cyan-300 font-semibold">{{ appStore.appearance.brightness }}%</span>
          </div>
          <input
            type="range"
            min="40"
            max="115"
            step="1"
            :value="appStore.appearance.brightness"
            class="w-full accent-sky-500 cursor-pointer"
            @input="handleBrightnessLiveInput"
            @change="handleBrightnessCommit"
          />
          <div class="flex justify-between text-[10px] text-slate-500 font-mono">
            <span>40% 柔和降亮</span>
            <span>100% 清爽原色</span>
            <span>115% 通透高亮</span>
          </div>
        </div>

        <label class="flex items-center justify-between pt-2 border-t border-white/10 cursor-pointer">
          <div>
            <div class="font-medium text-slate-200">低功耗省电模式</div>
            <div class="text-[11px] text-slate-400">开启后自动暂停液态玻璃动态流光折射与背景视频，保持纯静态零 GPU 占用</div>
          </div>
          <input
            type="checkbox"
            :checked="appStore.appearance.power_save"
            class="w-4 h-4 rounded border-white/20 bg-slate-900 text-sky-500 accent-sky-500"
            @change="handleTogglePowerSave"
          />
        </label>
      </div>
    </div>

    <!-- Part B: Demo Seed, Sanitized Backup Export/Import & Safe RESET -->
    <div class="pt-5 border-t border-white/10 space-y-4 text-xs">
      <div>
        <h3 class="font-bold text-sm text-white flex items-center gap-2">
          <Database class="w-4 h-4 text-emerald-300" />
          <span>Local-First 数据备份、异机迁移与安全重置</span>
        </h3>
        <p class="text-xs text-slate-400 mt-0.5">
          导出文件仅含脱敏掩码与 <code class="text-cyan-200">v1:</code> 密文（零明文泄露）；异机恢复即使无原 <code class="text-cyan-200">.master_key</code> 也会自动安全降级不报错
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2.5">
        <button
          type="button"
          class="btn-secondary px-3.5 py-2 inline-flex items-center gap-1.5 font-medium"
          :disabled="seedingDemo"
          @click="handleSeedDemo(false)"
        >
          <Sparkles class="w-3.5 h-3.5 text-amber-300" />
          <span>{{ seedingDemo ? '注入中...' : '加载 Demo 演示数据' }}</span>
        </button>

        <button
          type="button"
          class="btn-primary px-3.5 py-2 inline-flex items-center gap-1.5"
          :disabled="exportingBackup"
          @click="handleExportBackup"
        >
          <Download class="w-3.5 h-3.5" />
          <span>{{ exportingBackup ? '打包中...' : '导出 JSON 备份' }}</span>
        </button>

        <input
          ref="backupFileInput"
          type="file"
          accept=".json,application/json"
          class="hidden"
          @change="handleImportBackupFile"
        />
        <button
          type="button"
          class="btn-secondary px-3.5 py-2 inline-flex items-center gap-1.5 font-medium"
          :disabled="importingBackup"
          @click="backupFileInput?.click()"
        >
          <Upload class="w-3.5 h-3.5 text-cyan-300" />
          <span>{{ importingBackup ? '事务恢复中...' : '导入 JSON 恢复' }}</span>
        </button>
      </div>

      <!-- Cross-Machine Master Key Degradation Notice -->
      <div
        v-if="lastRestoreNotice && lastRestoreNotice.degraded_credentials_count > 0"
        class="p-3.5 rounded-xl border border-amber-400/35 bg-amber-500/12 text-amber-100 space-y-1.5"
      >
        <div class="font-semibold flex items-center gap-1.5 text-amber-200">
          <AlertTriangle class="w-4 h-4 shrink-0 text-amber-400" />
          <span>
            异机主密钥安全降级提示：业务数据已 100% 恢复，共有
            {{ lastRestoreNotice.degraded_credentials_count }} 项加密凭证需重新补填
          </span>
        </div>
        <div class="text-[11px] text-amber-200/90 leading-relaxed">
          未同步原机 <code>data/.master_key</code> 的条目已自动停用并清空失效密文：
          {{ lastRestoreNotice.degraded_items.join('、') }}。
        </div>
      </div>

      <!-- Dangerous RESET Guard -->
      <div class="p-3.5 rounded-xl border border-rose-500/25 bg-rose-500/[0.06] flex flex-wrap items-center justify-between gap-3">
        <div class="space-y-0.5">
          <div class="font-semibold text-rose-200">清空全部业务记录</div>
          <div class="text-[11px] text-slate-400">
            输入大写 <code class="text-rose-300 font-mono">RESET</code> 确认清空订阅、收件箱与探针历史（保留通知与外观配置）
          </div>
        </div>
        <div class="flex items-center gap-2">
          <input
            v-model="resetConfirmInput"
            type="text"
            placeholder="输入 RESET"
            class="w-28 px-2.5 py-1.5 rounded-lg border border-rose-400/30 bg-slate-950/80 text-white font-mono text-xs focus:outline-none focus:border-rose-400"
          />
          <button
            type="button"
            class="px-3 py-1.5 rounded-lg border border-rose-500/40 bg-rose-500/20 text-rose-200 hover:bg-rose-500/30 font-semibold inline-flex items-center gap-1 disabled:opacity-45 transition"
            :disabled="resetConfirmInput !== 'RESET' || resettingData"
            @click="handleResetAllBusinessData"
          >
            <Trash2 class="w-3.5 h-3.5" />
            <span>{{ resettingData ? '清空中...' : '确认清空' }}</span>
          </button>
        </div>
      </div>
    </div>
  </section>
</template>
