// 全站统一时间格式化（唯一时间展示口径，禁止视图内散落 slice/replace 自定义格式）
import dayjs from 'dayjs'

/** 日期时间：YYYY-MM-DD HH:mm，空值回退 '-' */
export function fmtDateTime(v?: string | null): string {
  if (!v) return '-'
  const d = dayjs(v)
  return d.isValid() ? d.format('YYYY-MM-DD HH:mm') : String(v)
}

/** 日期：YYYY-MM-DD，空值回退 '-' */
export function fmtDate(v?: string | null): string {
  if (!v) return '-'
  const d = dayjs(v)
  return d.isValid() ? d.format('YYYY-MM-DD') : String(v)
}

/** 月日：MM-DD，空值回退 '-' */
export function fmtMonthDay(v?: string | null): string {
  if (!v) return '-'
  const d = dayjs(v)
  return d.isValid() ? d.format('MM-DD') : String(v)
}

/** 日期闭区间：start 至 end 的前一天（end 为开区间上界） */
export function fmtDateRange(start?: string | null, endExclusive?: string | null): string {
  if (!start) return '-'
  if (!endExclusive) return fmtDate(start)
  const end = dayjs(endExclusive)
  if (!end.isValid()) return `${fmtDate(start)} 至 ${String(endExclusive)}`
  return `${fmtDate(start)} 至 ${fmtDate(end.subtract(1, 'day').format('YYYY-MM-DD'))}`
}

/** 时间：HH:mm:ss，用于「最后保存于 …」等同日时间戳场景 */
export function fmtTime(v?: Date | string | null): string {
  if (!v) return ''
  const d = dayjs(v)
  return d.isValid() ? d.format('HH:mm:ss') : String(v)
}

/** SLA 剩余时长展示（唯一口径，禁止视图内自行换算）：小时 → 「3 天 4 小时」/「-2 天」 */
export function fmtSlaRemaining(hours?: number | null): string {
  if (hours === null || hours === undefined) return '-'
  const overdue = hours < 0
  const abs = Math.abs(hours)
  const days = Math.floor(abs / 24)
  const rest = Math.round(abs % 24)
  const text = days > 0 ? `${days} 天${rest ? ` ${rest} 小时` : ''}` : `${rest} 小时`
  return overdue ? `已逾期 ${text}` : text
}
