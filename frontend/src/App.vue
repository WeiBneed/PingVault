<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import OceanBackground from '@/components/layout/OceanBackground.vue'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppHeader from '@/components/layout/AppHeader.vue'
import AppToast from '@/components/common/AppToast.vue'
import SubscriptionModal from '@/components/modals/SubscriptionModal.vue'
import ImportUploadModal from '@/components/modals/ImportUploadModal.vue'
import { drainDesktopPopups, isTauriDesktopRuntime } from '@/lib/api'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'

const appStore = useAppStore()
const toastStore = useToastStore()

const addSubModalOpen = ref(false)
const refreshKey = ref(0)
let devPopupTimer: number | null = null

function handleOpenAddSub(): void {
  addSubModalOpen.value = true
}

async function handleGlobalDataMutated(): Promise<void> {
  refreshKey.value += 1
  await appStore.refreshBadges()
}

function handleOpenImport(mode: 'csv' | 'screenshot'): void {
  appStore.openImportModal(mode)
}

/**
 * 纯浏览器 Vite 开发调试兜底：
 * 在 Tauri 原生桌面端，Rust 主进程后台线程直接消费 `/notifications/desktop/drain` 并调用 OS 原生弹窗（避免争抢消费）；
 * 仅在非 Tauri 浏览器本地调试时，由前端桥接 Web Notification API 预览系统通知。
 */
async function pollDevBrowserDesktopPopups(): Promise<void> {
  try {
    const res = await drainDesktopPopups(10)
    for (const item of res.items) {
      if (typeof window !== 'undefined' && 'Notification' in window && Notification.permission === 'granted') {
        new Notification(item.title, {
          body: item.body,
          silent: !item.sound,
        })
      } else {
        toastStore.push(`${item.title}：${item.body}`, item.level === 'critical' ? 'error' : 'info', 5200)
      }
    }
  } catch {
    // 后端尚未就绪时静默忽略
  }
}

onMounted(() => {
  void appStore.checkHealth()
  void appStore.loadSettings()
  void appStore.refreshBadges()

  if (!isTauriDesktopRuntime()) {
    devPopupTimer = window.setInterval(() => {
      void pollDevBrowserDesktopPopups()
    }, 2500)
  }
})

onUnmounted(() => {
  if (devPopupTimer !== null) {
    window.clearInterval(devPopupTimer)
    devPopupTimer = null
  }
})
</script>

<template>
  <!-- Persistent Ocean Background outside RouterView so page navigation never interrupts video -->
  <OceanBackground />

  <div class="relative z-10 flex min-h-screen w-full">
    <AppSidebar />

    <main class="flex-1 flex flex-col min-w-0">
      <AppHeader @open-add-sub="handleOpenAddSub" @open-import="handleOpenImport" />

      <div class="flex-1 p-8 max-w-6xl w-full mx-auto space-y-7">
        <RouterView :key="refreshKey" />
      </div>
    </main>
  </div>

  <SubscriptionModal
    :open="addSubModalOpen"
    @close="addSubModalOpen = false"
    @saved="handleGlobalDataMutated"
  />

  <ImportUploadModal
    :open="appStore.importModalOpen"
    :mode="appStore.importModalMode"
    @close="appStore.closeImportModal()"
    @imported="handleGlobalDataMutated"
  />

  <AppToast />
</template>
