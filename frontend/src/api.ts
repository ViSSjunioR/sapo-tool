// Thin client for the FastAPI backend (backend/routes_*.py). All money is integer VND,
// all times are ISO strings in UTC.

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    credentials: 'same-origin',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const text = await res.text()
  const data = text ? JSON.parse(text) : null
  if (!res.ok) {
    let msg = `Lỗi ${res.status}`
    if (data && typeof data.detail === 'string') msg = data.detail
    else if (data && Array.isArray(data.detail)) msg = 'Dữ liệu gửi lên không hợp lệ.'
    if (res.status === 401) window.dispatchEvent(new Event('sapo:unauthorized'))
    throw new ApiError(res.status, msg)
  }
  return data as T
}

export const api = {
  get: <T,>(url: string) => request<T>('GET', url),
  post: <T,>(url: string, body?: unknown) => request<T>('POST', url, body ?? {}),
  patch: <T,>(url: string, body: unknown) => request<T>('PATCH', url, body),
  put: <T,>(url: string, body: unknown) => request<T>('PUT', url, body),
  del: <T,>(url: string) => request<T>('DELETE', url),
}

export type Reason = { code: string; label: string }

export type QueueStatus =
  | 'new' | 'ready' | 'needs_review' | 'approved' | 'creating' | 'created'
  | 'error' | 'skipped' | 'manual'

export type DayRow = {
  key: string
  queue_id: number | null
  time_utc: string
  amount: number
  description: string
  sheet_status: string
  source_order_id: number | null
  source_order_code: string | null
  total: number | null
  status: QueueStatus
  reasons: Reason[]
  note: string | null
  edited: boolean
  approved_by: string | null
  vanlieu_order_code: string | null
  error: string | null
  missing_from_sheet: boolean
  kind: 'transfer' | 'cash'
  payment_method_id: number | null
  payment_method_name: string | null
  manual: boolean
}

export type Day = {
  date: string
  sheet_link: string | null
  fetched_until: string | null
  last_read_at: string | null
  catalog_fetched_at: string | null
  rows: DayRow[]
  counts: Record<string, { count: number; amount: number }>
}

export type Job = {
  id: number
  kind: string
  label: string
  by: string
  state: 'running' | 'done' | 'error'
  started_at: string
  finished_at: string | null
  message: string | null
  details: Record<string, unknown> | null
} | null

export type DetailLine = {
  position: number
  source_variant_id: number
  source_name: string
  unit: string | null
  quantity: string
  source_price: number
  target_variant_id: number | null
  target_name: string | null
  target_unit: string | null
  stock: number | null
  retail_price: number | null
  price: number
  line_amount: number
  issues: Reason[]
  target_edited: boolean
  price_edited: boolean
  mapping_status: string | null
  /** source: item of the source order; extra: added after them; manual: typed-in order */
  kind: 'source' | 'extra' | 'manual'
  item_index: number | null
  /** name of the auto-fill rule that added this item */
  rule: string | null
}

export type Candidate = {
  id: number
  code: string
  created_on_utc: string
  transfer_amount: number
  total: number
  lines: number
  preview: string[]
  return_status: string
  linker_candidate: boolean
  used_by: { queue_id: number; status: QueueStatus; locked: boolean } | null
}

export type Detail = {
  id: number
  key: string
  statement: {
    time_utc: string; amount: number; description: string; sheet_status: string; day: string
    kind: 'transfer' | 'cash'
  }
  payment_method_id: number | null
  payment_method_name: string | null
  payment_edited: boolean
  manual: boolean
  manual_items: ManualItem[] | null
  extra_items: ManualItem[]
  /** source-order items left out of the order (not mapped / excluded) */
  dropped: { position: number; name: string; unit: string | null; quantity: string; source_price: number }[]
  autofill_message?: string
  status: QueueStatus
  reasons: Reason[]
  note: string | null
  total: number
  diff: number
  source_order_id: number | null
  source_order_code: string | null
  lines: DetailLine[]
  candidates: Candidate[]
  edited: boolean
  edited_by: string | null
  edited_at: string | null
  approved_by: string | null
  approved_at: string | null
  vanlieu_order_code: string | null
  error: string | null
  created_by: string | null
  sheet_written: boolean | null
  can_edit: boolean
  can_approve: boolean
}

export type Product = {
  id: number
  name: string
  unit: string | null
  price: number
  stock: number | null
  hint?: { unit_ok: boolean | null; size_ok: boolean | null; price_ratio: number } | null
}

export type Mapping = {
  status: string
  label: string
  target_variant_id: number | null
  target_name: string | null
  target_ids: number[]
  target_names: string[]
  by: string | null
  at: string | null
  done: boolean
}

export type MappingItem = {
  id: number
  name: string
  unit: string | null
  price: number
  orders: number
  mapping: Mapping | null
}

export type MappingItems = {
  sync: { at: string; pulled: number; removed: number; pushed: number; problems: string[] } | null
  counts: { todo: number; done: number; all: number }
  total: number
  mapped_total: number
  no_match_total: number
  items: MappingItem[]
}

export type RecentMapping = {
  id: number
  source_variant_id: number
  source_name: string
  old: { status: string | null; target_name: string | null }
  new: { status: string | null; target_name: string | null }
  current: Mapping | null
  by: string | null
  at: string
}

export type CatalogStatus = {
  target_fetched_at: string | null
  source_fetched_at: string | null
  source_count: number
}

export type Me = { username: string; role: string }

export type ManualItem = { target_id: number; quantity: string; price: number | null; rule?: string | null }

export type ExclusionItem = {
  id: number
  row: number
  name: string
  unit: string | null
  sku: string | null
  reason: string | null
  added_by: string | null
  added_on: string | null
  matches: { id: number; price: number; stock: number }[]
}

export type Exclusions = {
  items: ExclusionItem[]
  read_at: string | null
  problems: string[]
  sheet_link: string
  tab: string
}

export type PaymentMethods = {
  methods: { id: number; name: string }[]
  defaults: { transfer: number | null; cash: number | null }
}
