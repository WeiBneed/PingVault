/**
 * 统一 REST API 请求客户端：
 * 自动处理 JSON Content-Type（FormData 上传除外），并将后端标准错误包
 * { error: { code, message, detail } } 解析为强类型 ApiClientError。
 */
import type {
  ApiErrorEnvelope,
  DashboardSummaryResponse,
  DemoSeedResponse,
  HealthResponse,
} from '@/types/api'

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

  const response = await fetch(path, {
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
