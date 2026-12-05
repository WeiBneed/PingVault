<script setup lang="ts">
/**
 * CSV 账单 / 截图 AI 识别统一上传弹窗：
 * 1. 支持拖拽上传、点击本地选择文件，以及弹窗打开期间的 window 级 Ctrl+V 直接粘贴剪贴板截图；
 * 2. 截图模式下若尚未配置 AI 视觉模型 Key，直接展示友好引导卡一键跳转 /settings；
 * 3. 上传截图前自动执行长边 <= 2048px Canvas 等比缩放压缩，导入成功后同步徽章并跳转 /inbox。
 */
import { onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  ClipboardPaste,
  FileSpreadsheet,
  ImagePlus,
  Loader2,
  Settings,
  UploadCloud,
} from 'lucide-vue-next'
import { ApiClientError, uploadCsvImport, uploadScreenshotImport } from '@/lib/api'
import { compressScreenshotImage, validateCsvFile } from '@/lib/imageCompress'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'

const props = defineProps<{
  open: boolean
  mode: 'csv' | 'screenshot'
}>()

const emit = defineEmits<{
  close: []
  imported: [count: number]
}>()

const router = useRouter()
const appStore = useAppStore()
const toastStore = useToastStore()

const currentMode = ref<'csv' | 'screenshot'>(props.mode)
const isDragging = ref(false)
const uploading = ref(false)
const statusText = ref('')
const errorMsg = ref<string | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)

function switchMode(nextMode: 'csv' | 'screenshot'): void {
  if (uploading.value) return
  currentMode.value = nextMode
  errorMsg.value = null
}

function goConfigureAi(): void {
  emit('close')
  void router.push('/settings')
}

function triggerFilePicker(): void {
  if (uploading.value) return
  fileInputRef.value?.click()
}

async function processCsvFile(file: File): Promise<void> {
  errorMsg.value = null
  try {
    validateCsvFile(file)
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : 'CSV 文件校验未通过'
    return
  }

  uploading.value = true
  statusText.value = '正在自适应解码并挖掘周期性扣费特征...'
  try {
    const res = await uploadCsvImport(file)
    const platName = res.platform === 'wechat' ? '微信支付' : '支付宝'
    const touched = res.created_count + res.updated_count
    toastStore.push(
      `${platName}账单扫描完成（共扫 ${res.scanned_rows} 行）：新增 ${res.created_count} 条、更新 ${res.updated_count} 条待确认记录`,
      touched > 0 ? 'success' : 'info',
    )
    await appStore.refreshBadges()
    emit('imported', touched)
    emit('close')
    if (router.currentRoute.value.path !== '/inbox') {
      await router.push('/inbox')
    }
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : 'CSV 解析失败，请上传原始导出账单'
  } finally {
    uploading.value = false
    statusText.value = ''
  }
}

async function processScreenshotFile(file: File): Promise<void> {
  errorMsg.value = null
  if (!appStore.aiConfigured) {
    return
  }

  uploading.value = true
  statusText.value = '正在等比压缩截图并调用视觉大模型提取结构化草稿...'
  try {
    const compressed = await compressScreenshotImage(file)
    const res = await uploadScreenshotImport(compressed)
    const touched = res.created_count + res.updated_count
    toastStore.push(
      `AI 截图识别完成：新增 ${res.created_count} 条、更新 ${res.updated_count} 条待确认草稿`,
      touched > 0 ? 'success' : 'info',
    )
    await appStore.refreshBadges()
    emit('imported', touched)
    emit('close')
    if (router.currentRoute.value.path !== '/inbox') {
      await router.push('/inbox')
    }
  } catch (err) {
    if (err instanceof ApiClientError && err.code === 'AI_NOT_CONFIGURED') {
      appStore.aiConfigured = false
      errorMsg.value = null
      return
    }
    errorMsg.value = err instanceof Error ? err.message : '截图识别失败，请稍后重试'
  } finally {
    uploading.value = false
    statusText.value = ''
  }
}

async function handleSelectedFile(file: File | undefined): Promise<void> {
  if (!file || uploading.value) return
  if (currentMode.value === 'csv') {
    await processCsvFile(file)
  } else {
    await processScreenshotFile(file)
  }
}

function handleFileInputChange(e: Event): void {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  void handleSelectedFile(file)
}

function handleDrop(e: DragEvent): void {
  isDragging.value = false
  if (uploading.value) return
  const file = e.dataTransfer?.files?.[0]
  if (!file) return

  if (file.type.startsWith('image/')) {
    currentMode.value = 'screenshot'
  } else if (file.name.toLowerCase().endsWith('.csv')) {
    currentMode.value = 'csv'
  }
  void handleSelectedFile(file)
}

/** 弹窗打开期间监听全局 Ctrl+V 粘贴剪贴板截图。 */
function handleWindowPaste(e: ClipboardEvent): void {
  if (!props.open || uploading.value) return
  const items = e.clipboardData?.items
  if (!items) return

  for (const item of items) {
    if (item.type.startsWith('image/')) {
      const pastedFile = item.getAsFile()
      if (pastedFile) {
        e.preventDefault()
        currentMode.value = 'screenshot'
        void processScreenshotFile(pastedFile)
        return
      }
    }
  }
}

function handleWindowKeydown(e: KeyboardEvent): void {
  if (props.open && !uploading.value && e.key === 'Escape') {
    emit('close')
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      currentMode.value = props.mode
      errorMsg.value = null
      isDragging.value = false
      void appStore.loadSettings()
      window.addEventListener('paste', handleWindowPaste)
      window.addEventListener('keydown', handleWindowKeydown)
    } else {
      window.removeEventListener('paste', handleWindowPaste)
      window.removeEventListener('keydown', handleWindowKeydown)
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  window.removeEventListener('paste', handleWindowPaste)
  window.removeEventListener('keydown', handleWindowKeydown)
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 bg-black/65 backdrop-blur-xs z-50 flex items-center justify-center p-4"
      @click.self="!uploading && emit('close')"
    >
      <div
        class="bg-slate-950/92 backdrop-blur-2xl border border-cyan-400/20 rounded-2xl w-full max-w-lg p-6 space-y-5 shadow-2xl"
      >
        <!-- 标题栏 -->
        <div class="flex items-center justify-between">
          <div>
            <h3 class="font-bold text-base text-white">智能导入订阅草稿</h3>
            <p class="text-xs text-slate-400 mt-0.5">
              识别结果将先进入「待确认导入」人工审核，绝不直接篡改正式账单
            </p>
          </div>
          <button
            type="button"
            class="w-7 h-7 rounded-lg hover:bg-white/10 flex items-center justify-center text-xs text-slate-400"
            :disabled="uploading"
            @click="emit('close')"
          >
            ✕
          </button>
        </div>

        <!-- 导入模式切换 Tabs -->
        <div class="grid grid-cols-2 gap-2 p-1 rounded-xl bg-white/[0.04] border border-white/10 text-xs">
          <button
            type="button"
            class="py-2 rounded-lg flex items-center justify-center gap-1.5 transition"
            :class="
              currentMode === 'csv'
                ? 'bg-white text-slate-950 font-semibold'
                : 'text-slate-300 hover:text-white'
            "
            @click="switchMode('csv')"
          >
            <FileSpreadsheet class="w-3.5 h-3.5" />
            <span>微信 / 支付宝 CSV</span>
          </button>
          <button
            type="button"
            class="py-2 rounded-lg flex items-center justify-center gap-1.5 transition"
            :class="
              currentMode === 'screenshot'
                ? 'bg-white text-slate-950 font-semibold'
                : 'text-slate-300 hover:text-white'
            "
            @click="switchMode('screenshot')"
          >
            <ImagePlus class="w-3.5 h-3.5" />
            <span>截图 AI 识别（支持 Ctrl+V）</span>
          </button>
        </div>

        <!-- 截图模式但尚未配置 AI Key：展示友好引导卡片 -->
        <div
          v-if="currentMode === 'screenshot' && !appStore.aiConfigured"
          class="rounded-2xl border border-amber-400/35 bg-amber-500/10 p-6 text-center space-y-3.5"
        >
          <div
            class="w-11 h-11 mx-auto rounded-2xl bg-amber-400/20 border border-amber-300/35 flex items-center justify-center text-amber-200"
          >
            <Settings class="w-5 h-5" />
          </div>
          <div class="space-y-1">
            <div class="text-sm font-bold text-white">尚未配置 AI 视觉大模型密钥</div>
            <p class="text-xs text-slate-300 leading-relaxed">
              截图识别依赖 OpenAI 兼容多模态接口（支持通义千问 Qwen-VL、GPT-4o 或本地 Ollama）。请先完成密钥配置后再粘贴或上传截图。
            </p>
          </div>
          <button
            type="button"
            class="btn-primary text-xs px-4 py-2 inline-flex items-center gap-1.5"
            @click="goConfigureAi"
          >
            <Settings class="w-3.5 h-3.5" />
            <span>前往设置页配置视觉模型 →</span>
          </button>
        </div>

        <!-- 正常拖拽 / 粘贴 / 选择文件区域 -->
        <div
          v-else
          class="rounded-2xl border-2 border-dashed p-8 text-center transition cursor-pointer space-y-3"
          :class="
            isDragging
              ? 'border-cyan-400 bg-cyan-500/10'
              : 'border-white/15 bg-white/[0.02] hover:border-cyan-400/50 hover:bg-white/[0.04]'
          "
          @dragover.prevent="isDragging = true"
          @dragleave.prevent="isDragging = false"
          @drop.prevent="handleDrop"
          @click="triggerFilePicker"
        >
          <input
            ref="fileInputRef"
            type="file"
            class="hidden"
            :accept="currentMode === 'csv' ? '.csv,text/csv' : 'image/png,image/jpeg,image/webp'"
            @change="handleFileInputChange"
          />

          <template v-if="uploading">
            <Loader2 class="w-8 h-8 mx-auto text-cyan-300 animate-spin" />
            <div class="text-sm font-semibold text-white">{{ statusText }}</div>
            <div class="text-xs text-slate-400">请稍候，切勿关闭窗口...</div>
          </template>

          <template v-else-if="currentMode === 'csv'">
            <UploadCloud class="w-8 h-8 mx-auto text-cyan-300" />
            <div class="text-sm font-semibold text-white">
              拖拽微信支付 / 支付宝导出的 CSV 账单到此处，或点击选择文件
            </div>
            <div class="text-xs text-slate-400 leading-relaxed">
              自动兼容 <code class="text-cyan-200">UTF-8</code> 与 <code class="text-cyan-200">GB18030</code> 编码 · 自动过滤退款与单次日常消费 · 单文件上限 20MB
            </div>
          </template>

          <template v-else>
            <ClipboardPaste class="w-8 h-8 mx-auto text-cyan-300" />
            <div class="text-sm font-semibold text-white">
              直接按 <kbd class="px-1.5 py-0.5 rounded bg-white/15 font-mono text-xs">Ctrl + V</kbd> 粘贴剪贴板截图，或拖拽/点击上传图片
            </div>
            <div class="text-xs text-slate-400 leading-relaxed">
              支持微信自动续费列表、支付宝免密扣款页或收据长图（PNG / JPG / WebP，前端自动压缩长边 ≤ 2048px）
            </div>
          </template>
        </div>

        <!-- 错误原因内联反馈 -->
        <div
          v-if="errorMsg"
          class="px-3.5 py-2.5 rounded-xl bg-rose-500/15 border border-rose-400/35 text-xs text-rose-200 leading-relaxed"
        >
          {{ errorMsg }}
        </div>

        <div class="flex justify-end">
          <button
            type="button"
            class="btn-secondary text-xs px-4 py-2 font-medium"
            :disabled="uploading"
            @click="emit('close')"
          >
            关闭
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
