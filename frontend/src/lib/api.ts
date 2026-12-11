/**
 * 统一 REST API 请求客户端：
 * 自动处理 JSON Content-Type（FormData 上传除外），并将后端标准错误包
 * { error: { code, message, detail } } 解析为强类型 ApiClientError。
 */
import type {
  AiConnectivityTestPayload,
  AiConnectivityTestResponse,
  ApiErrorEnvelope,
  AppearanceConfig,
  BackupImportResponse,
  CsvImportResponse,
  DashboardSummaryResponse,
  DemoSeedResponse,
  DesktopPopupDrainResponse,
  HealthResponse,
  InboxConfirmAllResponse,
  InboxConfirmPayload,
  InboxConfirmResponse,
  NotificationChannelCreatePayload,
  NotificationChannelRead,
  NotificationChannelUpdatePayload,
  NotificationTestResponse,
  PendingItemRead,
  ProbeCatalogItem,
  ProbeCheckAllResponse,
  ProbeCreatePayload,
  ProbeDetailRead,
  ProbeMode,
  ProbeRead,
  ProbeUpdatePayload,
  ScreenshotImportResponse,
  ServiceTemplateRead,
  SettingsRead,
  SettingsUpdatePayload,
  SubscriptionRead,
} from '@/types/api'

declare global {
  interface Window {
    /** Tauri v2 桌面端启动时动态注入的本地 Python Sidecar 回环根地址（如 "http://127.0.0.1:54321"）。 */
    __PINGVAULT_API_BASE__?: string
    /** Tauri v2 原生运行时内部标识。 */
    __TAURI_INTERNALS__?: unknown
  }
}

/** 判断当前前端是否运行于 Tauri v2 原生桌面客户端外壳内。 */
export function isTauriDesktopRuntime(): boolean {
  return (
    typeof window !== 'undefined' &&
    (Boolean(window.__TAURI_INTERNALS__) || typeof window.__PINGVAULT_API_BASE__ === 'string')
  )
}

/**
 * 解析当前运行环境的后端服务根地址：
 * - Tauri 原生桌面模式：读取由主进程注入的 `window.__PINGVAULT_API_BASE__`；
 * - Web / Docker 单容器或 Vite 开发代理模式：返回空字符串 `""`（使用同源相对路径，100% 零回归）。
 */
export function getBackendBaseUrl(): string {
  if (typeof window !== 'undefined' && typeof window.__PINGVAULT_API_BASE__ === 'string') {
    return window.__PINGVAULT_API_BASE__.trim().replace(/\/+$/, '')
  }
  const envBase = import.meta.env.VITE_API_BASE_URL
  if (typeof envBase === 'string' && envBase.trim()) {
    return envBase.trim().replace(/\/+$/, '')
  }
  return ''
}

/** 将后端相对路径（如 `/api/v1/...` 或 `/uploads/bg_xxx.mp4`）解析为完整可请求 URL。 */
export function resolveBackendUrl(path: string): string {
  if (!path) return ''
  if (path.startsWith('http://') || path.startsWith('https://') || path.startsWith('blob:') || path.startsWith('data:')) {
    return path
  }
  const base = getBackendBaseUrl()
  if (!base) return path
  return path.startsWith('/') ? `${base}${path}` : `${base}/${path}`
}

export class ApiClientError extends Error {
  readonly status: number
  readonly code: string
  readonly detail: Record<string, unknown>

  constructor(status: number, code: string, message: string, detail: Record<string, unknown> = {}) {
    super(message)
    this.name = 'ApiClientError'
    this.status = status
    this.code = code
    this.detail = detail
  }
}

/** 发起统一的后端 API 请求并在非 2xx 状态时抛出包含标准业务错误码的异常。 */
export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const response = await fetch(resolveBackendUrl(path), {
    ...init,
    headers,
  })

  if (!response.ok) {
    let code = 'INTERNAL_ERROR'
    let message = `请求失败 (HTTP ${response.status})`
    let detail: Record<string, unknown> = {}

    try {
      const payload = (await response.json()) as Partial<ApiErrorEnvelope>
      if (payload?.error) {
        code = payload.error.code || code
        message = payload.error.message || message
        detail = payload.error.detail ?? {}
      }
    } catch {
      // 非 JSON 错误体（如网关超时）退回通用 HTTP 状态提示
    }

    throw new ApiClientError(response.status, code, message, detail)
  }

  return (await response.json()) as T
}

/** 探活检查：获取后端服务状态、APScheduler 运行状态与时区版本。 */
export function fetchHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>('/api/v1/health')
}

/** 获取总览大盘聚合数据（自动触发后端过期订阅续期校准）。 */
export function fetchDashboardSummary(): Promise<DashboardSummaryResponse> {
  return apiRequest<DashboardSummaryResponse>('/api/v1/dashboard/summary')
}

/** 一键注入演示数据集（force=true 时允许向非空库追加）。 */
export function seedDemoData(force = false): Promise<DemoSeedResponse> {
  const query = force ? '?force=true' : ''
  return apiRequest<DemoSeedResponse>(`/api/v1/demo/seed${query}`, { method: 'POST' })
}

/** 获取内置 18 个高频服务退订模板。 */
export function fetchTemplates(): Promise<ServiceTemplateRead[]> {
  return apiRequest<ServiceTemplateRead[]>('/api/v1/templates')
}

export interface SubscriptionQueryParams {
  category?: string
  billing_cycle?: string
  status?: string
  q?: string
}

/** 查询订阅列表（支持分类、周期、三态 status 与关键字模糊搜索）。 */
export function fetchSubscriptions(params: SubscriptionQueryParams = {}): Promise<SubscriptionRead[]> {
  const sp = new URLSearchParams()
  if (params.category) sp.set('category', params.category)
  if (params.billing_cycle) sp.set('billing_cycle', params.billing_cycle)
  if (params.status) sp.set('status', params.status)
  if (params.q) sp.set('q', params.q)
  const qs = sp.toString()
  return apiRequest<SubscriptionRead[]>(`/api/v1/subscriptions${qs ? `?${qs}` : ''}`)
}

export interface SubscriptionPayload {
  name: string
  icon_code?: string
  category: string
  amount: number
  currency: string
  billing_cycle: string
  next_billing_date: string
  is_trial: boolean
  status?: string
  cancel_guide?: string
  cancel_url?: string
  notes?: string
  template_key?: string | null
}

/** 新建正式订阅。 */
export function createSubscription(payload: SubscriptionPayload): Promise<SubscriptionRead> {
  return apiRequest<SubscriptionRead>('/api/v1/subscriptions', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 部分更新订阅（含编辑字段与「我已完成退订」置 status='cancelled'）。 */
export function updateSubscription(
  id: number,
  payload: Partial<SubscriptionPayload>,
): Promise<SubscriptionRead> {
  return apiRequest<SubscriptionRead>(`/api/v1/subscriptions/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

/** 物理删除订阅记录。 */
export function deleteSubscription(id: number): Promise<{ deleted: boolean; id: number }> {
  return apiRequest<{ deleted: boolean; id: number }>(`/api/v1/subscriptions/${id}`, {
    method: 'DELETE',
  })
}

/** 获取系统全局配置（用于判断 AI 视觉模型是否已配置及水合外观设置）。 */
export function fetchSettings(): Promise<SettingsRead> {
  return apiRequest<SettingsRead>('/api/v1/settings')
}

/** 上传微信或支付宝 CSV 账单进行周期订阅挖掘。 */
export function uploadCsvImport(file: File): Promise<CsvImportResponse> {
  const formData = new FormData()
  formData.append('file', file)
  return apiRequest<CsvImportResponse>('/api/v1/imports/csv', {
    method: 'POST',
    body: formData,
  })
}

/** 上传订阅列表或电子收据截图进行 AI 视觉提取。 */
export function uploadScreenshotImport(file: File): Promise<ScreenshotImportResponse> {
  const formData = new FormData()
  formData.append('file', file)
  return apiRequest<ScreenshotImportResponse>('/api/v1/imports/screenshot', {
    method: 'POST',
    body: formData,
  })
}

/** 查询待确认导入收件箱草稿列表。 */
export function fetchInboxItems(sourceType?: 'csv' | 'screenshot'): Promise<PendingItemRead[]> {
  const qs = sourceType ? `?source_type=${encodeURIComponent(sourceType)}` : ''
  return apiRequest<PendingItemRead[]>(`/api/v1/inbox${qs}`)
}

/** 确认单条收件箱草稿入库（合并更新原订阅或另存为新订阅）。 */
export function confirmInboxItem(
  id: number,
  payload: InboxConfirmPayload,
): Promise<InboxConfirmResponse> {
  return apiRequest<InboxConfirmResponse>(`/api/v1/inbox/${id}/confirm`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 忽略单条收件箱草稿。 */
export function ignoreInboxItem(id: number): Promise<{ ignored: boolean; id: number }> {
  return apiRequest<{ ignored: boolean; id: number }>(`/api/v1/inbox/${id}/ignore`, {
    method: 'POST',
  })
}

/** 一键批量确认所有已具备下次扣费日期的待确认草稿。 */
export function confirmAllInboxItems(): Promise<InboxConfirmAllResponse> {
  return apiRequest<InboxConfirmAllResponse>('/api/v1/inbox/confirm-all', {
    method: 'POST',
  })
}

/** 获取系统内置的全部探针模板目录（驱动动态分组选择与扩展表单字段）。 */
export function fetchProbeCatalog(): Promise<ProbeCatalogItem[]> {
  return apiRequest<ProbeCatalogItem[]>('/api/v1/probes/catalog')
}

/** 查询资产探针列表（内联最近 20 次心跳与最近 8 点微缩折线）。 */
export function fetchProbes(mode?: ProbeMode): Promise<ProbeRead[]> {
  const qs = mode ? `?mode=${encodeURIComponent(mode)}` : ''
  return apiRequest<ProbeRead[]>(`/api/v1/probes${qs}`)
}

/** 获取单条探针详情抽屉数据（7 天趋势曲线、日均消耗与最近 30 条日志）。 */
export function fetchProbeDetail(id: number): Promise<ProbeDetailRead> {
  return apiRequest<ProbeDetailRead>(`/api/v1/probes/${id}/detail`)
}

/** 创建资产探针并立即触发首次探测。 */
export function createProbe(payload: ProbeCreatePayload): Promise<ProbeRead> {
  return apiRequest<ProbeRead>('/api/v1/probes', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 更新资产探针配置（secret 留空保留原加密凭证）。 */
export function updateProbe(id: number, payload: ProbeUpdatePayload): Promise<ProbeRead> {
  return apiRequest<ProbeRead>(`/api/v1/probes/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

/** 删除探针并级联清理历史记录。 */
export function deleteProbe(id: number): Promise<{ deleted: boolean; id: number }> {
  return apiRequest<{ deleted: boolean; id: number }>(`/api/v1/probes/${id}`, {
    method: 'DELETE',
  })
}

/** 立即执行单条探针实时巡检。 */
export function checkProbe(id: number): Promise<ProbeRead> {
  return apiRequest<ProbeRead>(`/api/v1/probes/${id}/check`, {
    method: 'POST',
  })
}

/** 并发检测全部已启用探针。 */
export function checkAllProbes(): Promise<ProbeCheckAllResponse> {
  return apiRequest<ProbeCheckAllResponse>('/api/v1/probes/check-all', {
    method: 'POST',
  })
}

/** 更新系统全局配置（AI 参数、全局告警策略、深海外观设置）。 */
export function updateSettings(payload: SettingsUpdatePayload): Promise<SettingsRead> {
  return apiRequest<SettingsRead>('/api/v1/settings', {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

/** 测试 AI 视觉大模型接口连通性与延迟。 */
export function testAiConnectivity(
  payload: AiConnectivityTestPayload = {},
): Promise<AiConnectivityTestResponse> {
  return apiRequest<AiConnectivityTestResponse>('/api/v1/settings/ai/test', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 上传本地自定义深海背景图片（<=10MB）或视频（<=30MB）。 */
export function uploadCustomBackground(file: File): Promise<AppearanceConfig> {
  const formData = new FormData()
  formData.append('file', file)
  return apiRequest<AppearanceConfig>('/api/v1/settings/background', {
    method: 'POST',
    body: formData,
  })
}

/** 恢复内置默认暗夜动态海浪背景并清理自定义文件。 */
export function resetCustomBackground(): Promise<AppearanceConfig> {
  return apiRequest<AppearanceConfig>('/api/v1/settings/background', {
    method: 'DELETE',
  })
}

/** 查询全部通知渠道列表（仅含掩码与非敏感字段）。 */
export function fetchNotificationChannels(): Promise<NotificationChannelRead[]> {
  return apiRequest<NotificationChannelRead[]>('/api/v1/notifications')
}

/** 新建通知推送渠道。 */
export function createNotificationChannel(
  payload: NotificationChannelCreatePayload,
): Promise<NotificationChannelRead> {
  return apiRequest<NotificationChannelRead>('/api/v1/notifications', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 更新通知推送渠道（敏感字段留空保留原加密凭证）。 */
export function updateNotificationChannel(
  id: number,
  payload: NotificationChannelUpdatePayload,
): Promise<NotificationChannelRead> {
  return apiRequest<NotificationChannelRead>(`/api/v1/notifications/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

/** 删除通知推送渠道。 */
export function deleteNotificationChannel(id: number): Promise<{ deleted: boolean; id: number }> {
  return apiRequest<{ deleted: boolean; id: number }>(`/api/v1/notifications/${id}`, {
    method: 'DELETE',
  })
}

/** 立即发送通知渠道连通性测试消息。 */
export function testNotificationChannel(id: number): Promise<NotificationTestResponse> {
  return apiRequest<NotificationTestResponse>(`/api/v1/notifications/${id}/test`, {
    method: 'POST',
  })
}

/** 非 Tauri 纯浏览器开发预览模式下，拉取待展示的本机系统通知（Tauri 桌面模式下由 Rust 主进程后台常驻消费）。 */
export function drainDesktopPopups(limit = 10): Promise<DesktopPopupDrainResponse> {
  return apiRequest<DesktopPopupDrainResponse>(
    `/api/v1/notifications/desktop/drain?limit=${encodeURIComponent(String(limit))}`,
    { method: 'POST' },
  )
}

/** 校验 confirm_text === 'RESET' 后清空全部业务表数据。 */
export function resetDemoBusinessData(confirmText: 'RESET'): Promise<{ reset: boolean }> {
  return apiRequest<{ reset: boolean }>('/api/v1/demo/reset', {
    method: 'DELETE',
    body: JSON.stringify({ confirm_text: confirmText }),
  })
}

/** 下载全量脱敏 JSON 备份文件并返回 Blob 与推荐文件名。 */
export async function downloadBackupExport(): Promise<{ blob: Blob; filename: string }> {
  const response = await fetch(resolveBackendUrl('/api/v1/backup/export'))
  if (!response.ok) {
    throw new ApiClientError(response.status, 'INTERNAL_ERROR', '导出备份文件失败')
  }
  const disposition = response.headers.get('content-disposition') ?? ''
  const match = disposition.match(/filename="([^"]+)"/)
  const filename = match?.[1] ?? `pingvault_backup_${new Date().toISOString().slice(0, 10).replace(/-/g, '')}.json`
  const blob = await response.blob()
  return { blob, filename }
}

/** 上传 JSON 备份文件执行单事务恢复（兼容异机主密钥安全降级）。 */
export function uploadBackupImport(file: File): Promise<BackupImportResponse> {
  const formData = new FormData()
  formData.append('file', file)
  return apiRequest<BackupImportResponse>('/api/v1/backup/import', {
    method: 'POST',
    body: formData,
  })
}
