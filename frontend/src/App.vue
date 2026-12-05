<script setup lang="ts">
import { onMounted, ref } from 'vue'
import OceanBackground from '@/components/layout/OceanBackground.vue'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppHeader from '@/components/layout/AppHeader.vue'
import AppToast from '@/components/common/AppToast.vue'
import SubscriptionModal from '@/components/modals/SubscriptionModal.vue'
import ImportUploadModal from '@/components/modals/ImportUploadModal.vue'
import { useAppStore } from '@/stores/appStore'

const appStore = useAppStore()

const addSubModalOpen = ref(false)
const refreshKey = ref(0)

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

onMounted(() => {
  void appStore.checkHealth()
  void appStore.loadSettings()
  void appStore.refreshBadges()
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
