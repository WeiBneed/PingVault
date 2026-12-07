<script setup lang="ts">
/**
 * 设置中心分区 ④：深海外观自定义与数据安全备份（工程规范 §2.2 SettingsPage / §5.5 / §9.5 / prototype.html L1347-L1395）：
 * - 外观层：动态暗夜海浪 / 静态深海插画一键切换、上传本地图片（<=10MB）或视频（<=30MB）实时应用且切路由零中断、
 *   亮度滑块（40% ~ 115%）实时预览 + 落盘保存、省电模式开关、恢复默认背景；
 * - 数据层：一键加载 Demo 数据（409 DATA_NOT_EMPTY 二次确认追加）、导出脱敏 JSON 备份、
 *   导入 JSON 恢复（异机恢复捕获 degraded_credentials_count 时展示需补填凭证清单）、输入 `RESET` 二次校验清空数据。
 */
import {
  AlertTriangle,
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
import type { BackupImportResponse, BgMode } from '@/types/api'

const emit = defineEmits<{
  dataChanged: []
}>()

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

async function handleSwitchBuiltinBgMode(mode: 'video' | 'static'): Promise<void> {
  appStore.applyAppearance({ bg_mode: mode })
  savingAppearance.value = true
  try {
    const saved = await updateSettings({ appearance: { bg_mode: mode } })
    appStore.applySettingsSnapshot(saved)
    toastStore.push(
      mode === 'video' ? '已切换为动态暗夜海浪视频背景' : '已切换为静态深海荧光插画背景',
      'info',
      2400,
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
      checked ? '已开启省电模式（自动暂停动态海浪视频）' : '已关闭省电模式',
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
    toastStore.push('已恢复为默认暗夜动态海浪背景', 'info')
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
    case 'video':
      return '默认动态海浪视频'
    case 'static':
      return '默认静态深海插画'
    case 'custom_image':
      return '自定义本地图片'
    case 'custom_video':
      return '自定义本地视频'
  }
}
</script>

<template>
  <section class="glass-panel rounded-2xl p-6 space-y-6">
    <!-- Part A: Ocean Appearance Customization -->
    <div class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="font-bold text-sm text-white flex items-center gap-2">
            <ImagePlus class="w-4 h-4 text-cyan-300" />
            <span>深海外观自定义与省电控制</span>
          </h2>
          <p class="text-xs text-slate-400 mt-0.5">
            背景层挂载于路由外部，切换全站 5 大页面全程不断流；自定义上传文件自动校验 Magic Bytes
          </p>
        </div>
        <span class="text-[11px] px-2.5 py-0.5 rounded-full bg-cyan-500/15 text-cyan-200 border border-cyan-400/25">
          {{ bgModeBadgeLabel(appStore.appearance.bg_mode) }}
        </span>
      </div>

      <!-- Mode Switcher & Upload Buttons -->
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <button
          type="button"
          class="px-3.5 py-2 rounded-lg border transition"
          :class="
            appStore.appearance.bg_mode === 'video'
              ? 'bg-white text-slate-950 border-white font-semibold'
              : 'btn-secondary'
          "
          :disabled="savingAppearance"
          @click="handleSwitchBuiltinBgMode('video')"
        >
          动态暗夜海浪
        </button>

        <button
          type="button"
          class="px-3.5 py-2 rounded-lg border transition"
          :class="
            appStore.appearance.bg_mode === 'static'
              ? 'bg-white text-slate-950 border-white font-semibold'
              : 'btn-secondary'
          "
          :disabled="savingAppearance"
          @click="handleSwitchBuiltinBgMode('static')"
        >
          静态深海插画
        </button>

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
          <span>{{ uploadingBg ? '上传校验中...' : '上传本地图片 / 视频' }}</span>
        </button>

        <button
          v-if="appStore.appearance.custom_bg_url"
          type="button"
          class="btn-secondary px-3 py-2 inline-flex items-center gap-1 text-slate-300"
          :disabled="uploadingBg"
          @click="handleResetDefaultBackground"
        >
          <RotateCcw class="w-3.5 h-3.5" />
          <span>恢复默认背景</span>
        </button>
      </div>

      <!-- Brightness Slider (40% ~ 115%) + Power Save -->
      <div class="p-4 rounded-xl border border-white/10 bg-white/[0.03] space-y-3 text-xs">
        <div class="space-y-1.5">
          <div class="flex items-center justify-between">
            <label class="text-slate-300 font-medium">背景亮度滤镜（实时预览，松手自动保存）</label>
            <span class="font-mono text-cyan-300 font-semibold">{{ appStore.appearance.brightness }}%</span>
          </div>
          <input
            type="range"
            min="40"
            max="115"
            step="1"
            :value="appStore.appearance.brightness"
            class="w-full accent-cyan-400 cursor-pointer"
            @input="handleBrightnessLiveInput"
            @change="handleBrightnessCommit"
          />
          <div class="flex justify-between text-[10px] text-slate-500 font-mono">
            <span>40% 深邃暗夜</span>
            <span>85% 默认推荐</span>
            <span>115% 高亮增强</span>
          </div>
        </div>

        <label class="flex items-center justify-between pt-2 border-t border-white/10 cursor-pointer">
          <div>
            <div class="font-medium text-slate-200">低功耗省电模式</div>
            <div class="text-[11px] text-slate-400">开启后强制暂停动态视频渲染，降低笔记本离电 GPU 占用</div>
          </div>
          <input
            type="checkbox"
            :checked="appStore.appearance.power_save"
            class="w-4 h-4 rounded border-white/20 bg-slate-900 text-cyan-400"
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
