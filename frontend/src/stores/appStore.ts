/**
 * 全局应用状态仓：维护侧边栏实时计数徽章、深海背景外观配置、AI 配置状态与全局上传弹窗控制。
 */
import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'
import { fetchDashboardSummary, fetchHealth, fetchSettings } from '@/lib/api'
import type { AppearanceConfig, HealthResponse, NavBadges, SettingsRead } from '@/types/api'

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
  const defaultInfraRemindDays = ref<number>(14)
  const defaultSpikeMultiplier = ref<number>(3.0)
  const health = ref<HealthResponse | null>(null)
  const healthChecking = ref<boolean>(false)
  const healthError = ref<string | null>(null)

  // 全局导入弹窗（顶栏、大盘空态与收件箱页面共用）
  const importModalOpen = ref<boolean>(false)
  const importModalMode = ref<'csv' | 'screenshot'>('csv')

  /** 同步更新侧边栏全局计数徽章。 */
  function setBadges(next: NavBadges): void {
    badges.active_subscriptions = next.active_subscriptions
    badges.warning_probes = next.warning_probes
    badges.pending_inbox = next.pending_inbox
  }

  /** 拉取大盘摘要以刷新侧边栏计数徽章。 */
  async function refreshBadges(): Promise<void> {
    try {
      const summary = await fetchDashboardSummary()
      setBadges(summary.badges)
    } catch {
      // 忽略静默刷新异常
    }
  }

  /** 用新外观配置同步实时更新常驻 OceanBackground 层（不触发路由卸载，视频零中断）。 */
  function applyAppearance(next: Partial<AppearanceConfig>): void {
    if (next.bg_mode !== undefined) appearance.bg_mode = next.bg_mode
    if (next.custom_bg_url !== undefined) appearance.custom_bg_url = next.custom_bg_url
    if (next.brightness !== undefined) appearance.brightness = next.brightness
    if (next.power_save !== undefined) appearance.power_save = next.power_save
  }

  /** 用完整 SettingsRead 水合全局状态仓。 */
  function applySettingsSnapshot(s: SettingsRead): void {
    aiConfigured.value = s.ai_configured
    defaultInfraRemindDays.value = s.default_infra_remind_days || 14
    defaultSpikeMultiplier.value = s.default_spike_multiplier || 3.0
    applyAppearance(s.appearance)
  }

  /** 拉取系统设置以同步 AI 是否已配置、全局默认预警初值及持久化深海外观参数。 */
  async function loadSettings(): Promise<SettingsRead | null> {
    try {
      const s = await fetchSettings()
      applySettingsSnapshot(s)
      return s
    } catch {
      return null
    }
  }

  function openImportModal(mode: 'csv' | 'screenshot'): void {
    importModalMode.value = mode
    importModalOpen.value = true
  }

  function closeImportModal(): void {
    importModalOpen.value = false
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
    defaultInfraRemindDays,
    defaultSpikeMultiplier,
    health,
    healthChecking,
    healthError,
    importModalOpen,
    importModalMode,
    setBadges,
    refreshBadges,
    applyAppearance,
    applySettingsSnapshot,
    loadSettings,
    openImportModal,
    closeImportModal,
    checkHealth,
  }
})
