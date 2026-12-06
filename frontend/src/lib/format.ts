/**
 * 金额、币种符号与本机日历日期格式化工具。
 */
const CURRENCY_SYMBOLS: Record<string, string> = {
  CNY: '¥',
  USD: '$',
  EUR: '€',
  HKD: 'HK$',
  JPY: '¥',
  GBP: '£',
}

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'] as const

export function getCurrencySymbol(currency: string): string {
  return CURRENCY_SYMBOLS[currency.toUpperCase()] ?? `${currency} `
}

/** 按币种符号格式化金额（默认保留 2 位小数，微小 API 消耗可传 4 位）。 */
export function formatCurrency(amount: number, currency = 'CNY', decimals = 2): string {
  const sym = getCurrencySymbol(currency)
  return `${sym}${amount.toFixed(decimals)}`
}

/** 生成顶部栏常驻本机实时日期文案（如 "2026年12月3日 · 周四"）。 */
export function formatLocalHeaderDate(now: Date = new Date()): string {
  const year = now.getFullYear()
  const month = now.getMonth() + 1
  const day = now.getDate()
  const weekday = WEEKDAYS[now.getDay()]
  return `${year}年${month}月${day}日 · ${weekday}`
}

/** 按本地零点对齐计算距离下次扣费日（YYYY-MM-DD）的精确剩余天数。 */
export function calcDaysLeft(nextBillingDate: string, now: Date = new Date()): number {
  const [y, m, d] = nextBillingDate.split('-').map(Number)
  if (!y || !m || !d) return 0
  const targetMidnight = new Date(y, m - 1, d).getTime()
  const todayMidnight = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  return Math.round((targetMidnight - todayMidnight) / 86_400_000)
}

/** 将后端 ISO-8601 时间戳格式化为简洁的相对或本机时间（如 "刚刚"、"12 分钟前"、"12-06 14:30"）。 */
export function formatRelativeCheckedAt(isoString: string | null | undefined, now: Date = new Date()): string {
  if (!isoString) return '尚未检测'
  const ts = Date.parse(isoString)
  if (Number.isNaN(ts)) return '尚未检测'
  const diffSec = Math.max(0, Math.floor((now.getTime() - ts) / 1000))
  if (diffSec < 45) return '刚刚'
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`
  if (diffSec < 86_400) return `${Math.floor(diffSec / 3600)} 小时前`
  const dt = new Date(ts)
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  const hh = String(dt.getHours()).padStart(2, '0')
  const mm = String(dt.getMinutes()).padStart(2, '0')
  return `${m}-${d} ${hh}:${mm}`
}
