/**
 * 与后端 Pydantic Schema 严格对齐的 TypeScript 接口定义（统一 snake_case）。
 */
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

export type BgMode = 'liquid_glass' | 'video' | 'static' | 'custom_image' | 'custom_video'
export type ThemePreset = 'glacial_sky' | 'mint_breeze' | 'twilight_crystal' | 'abyss_ocean'

export interface AppearanceConfig {
  bg_mode: BgMode
  theme_preset: ThemePreset
  custom_bg_url: string
  brightness: number
  power_save: boolean
}

export interface NavBadges {
  active_subscriptions: number
  warning_probes: number
  pending_inbox: number
}

export type CurrencyCode = 'CNY' | 'USD' | 'EUR' | 'HKD' | 'JPY' | 'GBP'
export type BillingCycle = 'weekly' | 'monthly' | 'quarterly' | 'yearly'
export type SubscriptionStatus = 'active' | 'paused' | 'cancelled'
export type SubscriptionCategory =
  | 'AI 工具'
  | '云服务'
  | '影音娱乐'
  | '效率工具'
  | '开发服务'
  | '其他'

export interface ServiceTemplateRead {
  key: string
  name: string
  icon_code: string
  category: SubscriptionCategory | string
  default_amount: number
  currency: CurrencyCode | string
  billing_cycle: BillingCycle | string
  cancel_guide: string
  cancel_url: string
  aliases: string[]
}

export interface SubscriptionRead {
  id: number
  name: string
  icon_code: string
  category: SubscriptionCategory | string
  amount: number
  currency: CurrencyCode | string
  billing_cycle: BillingCycle | string
  next_billing_date: string
  is_trial: boolean
  status: SubscriptionStatus | string
  cancel_guide: string
  cancel_url: string
  notes: string
  template_key: string | null
  days_left: number
  equivalent_cny: number
  monthly_cny: number
  created_at: string
  updated_at: string
}

export interface DashboardKpis {
  monthly_spend_cny: number
  yearly_spend_cny: number
  pending_inbox_count: number
  probes_healthy_count: number
  probes_total_count: number
}

export interface DashboardFxRates {
  CNY: number
  USD: number
  EUR: number
  HKD: number
  JPY: number
  GBP: number
  updated_at: string | null
}

export interface UpcomingSubscriptionItem {
  id: number
  name: string
  icon_code: string
  category: string
  amount: number
  currency: string
  amount_cny: number
  billing_cycle: BillingCycle | string
  next_billing_date: string
  days_left: number
  is_trial: boolean
}

export interface AbnormalProbeItem {
  id: number
  name: string
  probe_type: string
  mode: string
  last_status: string
  last_value: number | null
  threshold_value: number
  currency: string
  last_error: string | null
}

export interface CategoryBreakdownItem {
  category: string
  monthly_cny: number
  percentage: number
}

export interface DashboardSummaryResponse {
  badges: NavBadges
  kpis: DashboardKpis
  fx_rates: DashboardFxRates
  upcoming_30d: UpcomingSubscriptionItem[]
  abnormal_probes: AbnormalProbeItem[]
  category_breakdown: CategoryBreakdownItem[]
}

export interface DemoSeedResponse {
  seeded: boolean
  subscriptions_added: number
  pending_items_added: number
  probes_added: number
}

export type ImportSourceType = 'csv' | 'screenshot'

export interface PendingItemRead {
  id: number
  source_type: ImportSourceType | string
  confidence: number
  service_name: string
  category: SubscriptionCategory | string
  amount: number
  currency: CurrencyCode | string
  billing_cycle: BillingCycle | string
  next_billing_date: string | null
  is_trial: boolean
  raw_summary: string
  is_duplicate: boolean
  matched_subscription_id: number | null
  original_amount: number | null
  status: string
  created_at: string
  updated_at: string
}

export interface CsvImportResponse {
  platform: 'wechat' | 'alipay'
  scanned_rows: number
  created_count: number
  updated_count: number
  items: PendingItemRead[]
}

export interface ScreenshotImportResponse {
  created_count: number
  updated_count: number
  items: PendingItemRead[]
}

export interface InboxConfirmPayload {
  service_name: string
  category: string
  amount: number
  currency: string
  billing_cycle: string
  next_billing_date: string
  is_trial: boolean
  save_as_new: boolean
}

export interface InboxConfirmResponse {
  confirmed: boolean
  item_id: number
  action: 'updated' | 'created'
  subscription: SubscriptionRead
}

export interface InboxConfirmAllResponse {
  confirmed_count: number
  skipped_missing_date_count: number
}

export interface SettingsRead {
  ai_base_url: string
  ai_model: string
  ai_api_key_mask: string
  ai_configured: boolean
  sub_remind_days: number[]
  default_infra_remind_days: number
  cooldown_hours: number
  default_spike_multiplier: number
  appearance: AppearanceConfig
}

export type ProbeType =
  | 'deepseek'
  | 'openrouter'
  | 'siliconflow'
  | 'oneapi'
  | 'openai'
  | 'anthropic'
  | 'rdap'
  | 'ssl'
  | 'moonshot'
  | 'zhipu'
  | 'litellm'
  | 'aliyun_billing'
  | 'tencent_billing'
  | 'volcengine_billing'
  | 'digitalocean'
  | 'vultr'
  | 'claude_code'
  | 'github_copilot'
  | 'cursor_quota'
  | 'codex_cli'
  | 'custom_json'
  | (string & {})

export type ProbeMode = 'balance' | 'usage' | 'quota' | 'infra'
export type ProbeStatus = 'pending' | 'ok' | 'warning' | 'error'
export type ProbeCurrency = 'CNY' | 'USD' | 'DAYS' | 'PCT'

export interface ProbeCatalogFieldOption {
  value: string
  label: string
}

export interface ProbeCatalogField {
  key: string
  label: string
  placeholder: string
  input_type: 'text' | 'number' | 'select' | 'checkbox' | string
  required: boolean
  default_value: string
  help_text: string
  options: ProbeCatalogFieldOption[]
}

export interface ProbeCatalogItem {
  probe_type: ProbeType
  label: string
  short_badge: string
  category: string
  category_label: string
  driver: string
  mode: ProbeMode
  balance_type: string
  default_currency: ProbeCurrency
  requires_secret: boolean
  requires_target: boolean
  allow_target_override: boolean
  default_interval_min: number
  default_threshold: number
  default_budget: number | null
  default_spike_limit: number | null
  target_label: string
  target_placeholder: string
  secret_label: string
  secret_placeholder: string
  dual_ak_sk: boolean
  ak_label: string
  ak_placeholder: string
  sk_label: string
  sk_placeholder: string
  hint: string
  doc_url: string
  ext_fields: ProbeCatalogField[]
}

export interface ProbeHeartbeatItem {
  status: ProbeStatus | string
  checked_at: string
  value: number | null
}

export interface ProbeTrendPoint {
  checked_at: string
  value: number
  delta_cost: number | null
}

export interface ProbeHistoryLogItem {
  id: number
  status: ProbeStatus | string
  value: number | null
  delta_cost: number | null
  is_recharged: boolean
  latency_ms: number
  error_message: string | null
  checked_at: string
}

export interface ProbeRead {
  id: number
  name: string
  probe_type: ProbeType | string
  mode: ProbeMode | string
  target: string
  secret_mask: string
  has_secret: boolean
  currency: ProbeCurrency | string
  balance_type: 'official' | 'usage_only' | 'expiry_days' | string
  threshold_value: number
  monthly_budget: number | null
  hourly_spike_limit: number | null
  spike_enabled: boolean
  is_enabled: boolean
  check_interval_min: number
  last_status: ProbeStatus | string
  last_value: number | null
  last_error: string | null
  consecutive_failures: number
  meta: Record<string, unknown>
  last_checked_at: string | null
  created_at: string
  updated_at: string
  recent_heartbeats: ProbeHeartbeatItem[]
  sparkline: number[]
}

export interface ProbeDetailRead extends ProbeRead {
  trend_7d: ProbeTrendPoint[]
  daily_avg_cost: number | null
  estimated_days_left: number | null
  history_logs: ProbeHistoryLogItem[]
}

export interface ProbeCreatePayload {
  name: string
  probe_type: ProbeType | string
  target?: string
  secret?: string | null
  currency?: ProbeCurrency
  threshold_value: number
  monthly_budget?: number | null
  hourly_spike_limit?: number | null
  spike_enabled?: boolean
  is_enabled?: boolean
  check_interval_min?: number
  ext_config?: Record<string, unknown>
}

export interface ProbeUpdatePayload {
  name?: string
  target?: string
  secret?: string | null
  currency?: ProbeCurrency
  threshold_value?: number
  monthly_budget?: number | null
  hourly_spike_limit?: number | null
  spike_enabled?: boolean
  is_enabled?: boolean
  check_interval_min?: number
  ext_config?: Record<string, unknown>
}

export interface ProbeCheckAllResponse {
  checked_count: number
  ok_count: number
  warning_count: number
  error_count: number
}

export type NotificationChannelType = 'desktop' | 'feishu' | 'dingtalk' | 'smtp'

export interface NotificationChannelRead {
  id: number
  channel_type: NotificationChannelType | string
  name: string
  config_mask: string
  masked_fields: Record<string, unknown>
  is_enabled: boolean
  created_at: string
  updated_at: string
}

export interface NotificationChannelCreatePayload {
  channel_type: NotificationChannelType
  name: string
  config: Record<string, unknown>
  is_enabled?: boolean
}

export interface NotificationChannelUpdatePayload {
  name?: string
  config?: Record<string, unknown>
  is_enabled?: boolean
}

export interface NotificationTestResponse {
  sent: boolean
  latency_ms: number
}

export interface DesktopPopupItemRead {
  seq_id: number
  event_key: string
  event_type: string
  level: string
  title: string
  body: string
  sound: boolean
  created_at: string
}

export interface DesktopPopupDrainResponse {
  items: DesktopPopupItemRead[]
}

export interface SettingsUpdatePayload {
  ai_base_url?: string
  ai_model?: string
  ai_api_key?: string
  sub_remind_days?: number[]
  default_infra_remind_days?: number
  cooldown_hours?: number
  default_spike_multiplier?: number
  appearance?: Partial<AppearanceConfig>
}

export interface AiConnectivityTestPayload {
  base_url?: string
  model?: string
  api_key?: string
}

export interface AiConnectivityTestResponse {
  ok: boolean
  latency_ms: number
  model: string
}

export interface BackupImportResponse {
  restored: boolean
  schema_version: string
  subscriptions_restored: number
  pending_items_restored: number
  probes_restored: number
  notification_channels_restored: number
  settings_restored: number
  degraded_credentials_count: number
  degraded_items: string[]
}
