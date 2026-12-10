const TZ = 'Asia/Ho_Chi_Minh'

export const vnd = (n: number | null | undefined) =>
  n === null || n === undefined ? '—' : `${n.toLocaleString('vi-VN')} đ`

function parts(iso: string) {
  const f = new Intl.DateTimeFormat('en-GB', {
    timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  })
  const p = Object.fromEntries(f.formatToParts(new Date(iso)).map((x) => [x.type, x.value]))
  return p as Record<string, string>
}

/** "15:37:55" in VN time */
export const vnTime = (iso: string | null | undefined) => {
  if (!iso) return '—'
  const p = parts(iso)
  return `${p.hour}:${p.minute}:${p.second}`
}

/** "10-12-2026 15:37" in VN time */
export const vnDateTime = (iso: string | null | undefined) => {
  if (!iso) return '—'
  const p = parts(iso)
  return `${p.day}-${p.month}-${p.year} ${p.hour}:${p.minute}`
}

/** Today's date in VN as YYYY-MM-DD */
export const vnToday = () => {
  const p = parts(new Date().toISOString())
  return `${p.year}-${p.month}-${p.day}`
}

export const qty = (q: string) => {
  const n = Number(q)
  return Number.isInteger(n) ? String(n) : n.toLocaleString('vi-VN')
}

export const STATUS: Record<string, { label: string; color: string }> = {
  new: { label: 'Mới', color: 'default' },
  ready: { label: 'Sẵn sàng', color: 'green' },
  needs_review: { label: 'Cần xem', color: 'orange' },
  approved: { label: 'Đã duyệt', color: 'blue' },
  creating: { label: 'Đang tạo', color: 'processing' },
  created: { label: 'Đã tạo', color: 'cyan' },
  error: { label: 'Lỗi tạo đơn', color: 'red' },
  skipped: { label: 'Bỏ qua', color: 'default' },
  manual: { label: 'Làm tay (cột F)', color: 'purple' },
}
