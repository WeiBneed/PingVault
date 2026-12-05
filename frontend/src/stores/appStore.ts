/**
 * 全局应用状态仓：维护侧边栏实时计数徽章、深海背景外观配置与后端健康状态。
 */
import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'
import { fetchHealth } from '@/lib/api'
import type { AppearanceConfig, HealthResponse, NavBadges } from '@/types/api'

export const useAppStore = defineStore('app', () => {
  const badges = reactive<NavBadges>({
    active_subscriptions: 0,
    warning_probes: 0,
    pending_inbox: 0,
  })

  const appearance = reactive<AppearanceConfig>({
    bg_mode: 'video',
    custom_bg_url: '',
    brightness: 85,
    power_save: false,
  })

  const aiConfigured = ref<boolean>(false)
  const health = ref<HealthResponse | null>(null)
  const healthChecking = ref<boolean>(false)
  const healthError = ref<string | null>(null)

  /** 同步更新侧边栏全局计数徽章。 */
  function setBadges(next: NavBadges): void {
    badges.active_subscriptions = next.active_subscriptions
    badges.warning_probes = next.warning_probes
    badges.pending_inbox = next.pending_inbox
  }

  /** 调用 /api/v1/health 校验前后端连通性与调度器存活状态。 */
  async function checkHealth(): Promise<void> {
    healthChecking.value = true
    healthError.value = null
    try {
      health.value = await fetchHealth()
    } catch (err) {
      health.value = null
      healthError.value = err instanceof Error ? err.message : '后端连接不可达'
    } finally {
      healthChecking.value = false
    }
  }

  return {
    badges,
    appearance,
    aiConfigured,
    health,
    healthChecking,
    healthError,
    setBadges,
    checkHealth,
  }
})
