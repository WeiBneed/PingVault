<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import OceanBackground from '@/components/layout/OceanBackground.vue'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppHeader from '@/components/layout/AppHeader.vue'
import AppToast from '@/components/common/AppToast.vue'
import SubscriptionModal from '@/components/modals/SubscriptionModal.vue'
import { fetchDashboardSummary } from '@/lib/api'
import { useAppStore } from '@/stores/appStore'
import { useToastStore } from '@/stores/toastStore'

const router = useRouter()
const appStore = useAppStore()
const toastStore = useToastStore()

const addSubModalOpen = ref(false)
const refreshKey = ref(0)

function handleOpenAddSub(): void {
  addSubModalOpen.value = true
}

async function handleGlobalSubSaved(): Promise<void> {
  refreshKey.value += 1
  try {
    const summary = await fetchDashboardSummary()
    appStore.setBadges(summary.badges)
  } catch {
    // 忽略后台徽章同步异常
  }
}

function handleOpenImport(mode: 'csv' | 'screenshot'): void {
  const label = mode === 'csv' ? 'CSV 账单解析' : '截图 AI 识别'
  toastStore.push(`${label}上传弹窗将在 M2 阶段启用`, 'info')
  void router.push('/inbox')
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
        <RouterView :key="refreshKey" />
      </div>
    </main>
  </div>

  <SubscriptionModal
    :open="addSubModalOpen"
    @close="addSubModalOpen = false"
    @saved="handleGlobalSubSaved"
  />

  <AppToast />
</template>
