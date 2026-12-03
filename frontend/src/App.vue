<script setup lang="ts">
import { onMounted } from 'vue'
import OceanBackground from '@/components/layout/OceanBackground.vue'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppHeader from '@/components/layout/AppHeader.vue'
import AppToast from '@/components/common/AppToast.vue'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'

const appStore = useAppStore()
const toastStore = useToastStore()

function handleOpenAddSub(): void {
  toastStore.push('订阅弹窗与模板快选将在 M1 阶段启用', 'info')
}

function handleOpenImport(mode: 'csv' | 'screenshot'): void {
  const label = mode === 'csv' ? 'CSV 账单解析' : '截图 AI 识别'
  toastStore.push(`${label}上传弹窗将在 M2 阶段启用`, 'info')
}

onMounted(() => {
  void appStore.checkHealth()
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
        <RouterView />
      </div>
    </main>
  </div>

  <AppToast />
</template>
