export type ErrorCode =
  | 'SSRF_BLOCKED'
  | 'AI_NOT_CONFIGURED'
  | 'CSV_FORMAT_INVALID'
  | 'NOTIFICATION_SEND_FAILED'
  | 'BACKUP_INVALID'
  | 'RESOURCE_NOT_FOUND'
  | 'DUPLICATE_RUNNING'
  | 'DATA_NOT_EMPTY'
  | 'FILE_TOO_LARGE'
  | 'VALIDATION_ERROR'
  | 'AI_UPSTREAM_ERROR'
  | 'PROBE_UPSTREAM_ERROR'
  | 'INTERNAL_ERROR'

export interface ApiErrorBody {
  code: ErrorCode | string
  message: string
  detail?: Record<string, unknown>
}

export interface ApiErrorEnvelope {
  error: ApiErrorBody
}

export interface HealthResponse {
  status: string
  scheduler_running: boolean
  timezone: string
  version: string
}

export type BgMode = 'video' | 'static' | 'custom_image' | 'custom_video'

export interface AppearanceConfig {
  bg_mode: BgMode
  custom_bg_url: string
  brightness: number
  power_save: boolean
}

export interface NavBadges {
  active_subscriptions: number
  warning_probes: number
  pending_inbox: number
}
