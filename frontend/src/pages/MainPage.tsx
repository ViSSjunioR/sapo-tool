import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, DatePicker, Input, Modal, Select, Table, Tag, Tooltip } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { SapoLoginButton, sessionExpired } from '../components/SapoLogin'
import { api, type Day, type DayRow, type Job } from '../api'
import { STATUS, vnDateTime, vnTime, vnToday, vnd } from '../format'
import { usePaymentMethods } from './DetailPage'

const EDITABLE = new Set(['ready', 'needs_review'])

const TABS: { key: string; label: string; match: (s: string) => boolean }[] = [
  { key: 'all', label: 'Tất cả', match: () => true },
  { key: 'needs_review', label: 'Cần xem', match: (s) => s === 'needs_review' || s === 'error' },
  { key: 'ready', label: 'Sẵn sàng', match: (s) => s === 'ready' },
  { key: 'approved', label: 'Đã duyệt', match: (s) => s === 'approved' },
  { key: 'created', label: 'Đã tạo', match: (s) => s === 'created' || s === 'creating' },
  { key: 'manual', label: 'Làm tay', match: (s) => s === 'manual' },
  { key: 'skipped', label: 'Bỏ qua', match: (s) => s === 'skipped' },
]

const TILES = ['ready', 'needs_review', 'approved', 'created', 'manual', 'skipped']
const SELECTABLE = new Set(['ready', 'approved', 'error', 'creating'])
const F_VALUES = ['Chưa tạo', 'Đang tạo', 'Đã tạo']
type FetchMode = 'all' | 'sheet' | 'orders'
const FETCH_HINT: Record<FetchMode, string> = {
  sheet: 'Đang đọc sheet sao kê rồi ghép với đơn gốc đã tải, không gọi Sapo.',
  orders: 'Đang tải đơn bachoavanlieu mới từ Sapo (khoảng 1 request/giây) rồi ghép lại, có thể mất vài phút.',
  all: 'Đang đọc sheet và tải đơn gốc từ Sapo (khoảng 1 request/giây), có thể mất vài phút.',
}

export function useJob() {
  const qc = useQueryClient()
  const job = useQuery({
    queryKey: ['job'],
    queryFn: () => api.get<Job>('/api/job'),
    refetchInterval: (q) => (q.state.data?.state === 'running' ? 1500 : false),
  })
  const prev = useRef<string | undefined>(undefined)
  useEffect(() => {
    const state = job.data?.state
    if (prev.current === 'running' && state && state !== 'running') {
      qc.invalidateQueries({ queryKey: ['day'] })
      qc.invalidateQueries({ queryKey: ['catalog-status'] })
      qc.invalidateQueries({ queryKey: ['mapping-items'] })
    }
    prev.current = state
  }, [job.data?.state, qc])
  return job
}

export default function MainPage() {
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const day = params.get('ngay') || vnToday()
  const tab = params.get('loc') || 'all'
  const fFilter = params.get('cotf') || 'all'
  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params)
    next.set(k, v)
    setParams(next, { replace: true })
  }

  const dayQ = useQuery({ queryKey: ['day', day], queryFn: () => api.get<Day>(`/api/day?date=${day}`) })
  const job = useJob()
  const running = job.data?.state === 'running'

  const [link, setLink] = useState('')
  useEffect(() => setLink(dayQ.data?.sheet_link ?? ''), [dayQ.data?.sheet_link, day])

  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  useEffect(() => setSelected([]), [day])

  const fetchM = useMutation({
    mutationFn: (mode: FetchMode) =>
      api.post<Job>('/api/fetch', { date: day, sheet_link: link.trim() || null, mode }),
    onSuccess: (j) => qc.setQueryData(['job'], j),
  })
  // Which button is busy: the clicked one, or the running job's kind (from its label).
  const runningMode: FetchMode | null = fetchM.isPending
    ? (fetchM.variables ?? 'all')
    : running && job.data?.kind === 'fetch'
      ? (job.data.label.startsWith('Cập nhật sao kê') ? 'sheet'
        : job.data.label.startsWith('Tải đơn Sapo') ? 'orders' : 'all')
      : null
  const fetchBusy = running || fetchM.isPending

  const allRows = dayQ.data?.rows ?? []
  const rows = useMemo(
    () =>
      fFilter === 'all' ? allRows
        : fFilter === 'empty' ? allRows.filter((r) => !r.sheet_status)
        : allRows.filter((r) => r.sheet_status === fFilter),
    [allRows, fFilter],
  )
  const counts = useMemo(() => {
    const c: Record<string, { count: number; amount: number }> = {}
    for (const r of rows) {
      const x = (c[r.status] ??= { count: 0, amount: 0 })
      x.count += 1
      x.amount += r.amount
    }
    return c
  }, [rows])
  const fCount = (v: string) =>
    v === 'all' ? allRows.length
      : v === 'empty' ? allRows.filter((r) => !r.sheet_status).length
      : allRows.filter((r) => r.sheet_status === v).length
  const tabCount = (key: string) => rows.filter((r) => TABS.find((t) => t.key === key)!.match(r.status)).length

  const shown = useMemo(() => {
    const t = TABS.find((x) => x.key === tab) ?? TABS[0]
    const q = search.trim().toLowerCase()
    const digits = q.replace(/[.\s,đ]/g, '')
    return rows.filter((r) => {
      if (!t.match(r.status)) return false
      if (!q) return true
      return (
        r.description.toLowerCase().includes(q) ||
        (r.source_order_code ?? '').toLowerCase().includes(q) ||
        (digits !== '' && /^\d+$/.test(digits) && String(r.amount).includes(digits))
      )
    })
  }, [rows, tab, search])

  const selRows = rows.filter((r) => selected.includes(r.key))
  const selAmount = selRows.reduce((a, r) => a + r.amount, 0)

  const createM = useMutation({
    mutationFn: (dry: boolean) => api.post<Job>('/api/create', { statement_keys: selected, dry_run: dry }),
    onSuccess: (j, dry) => {
      qc.setQueryData(['job'], j)
      if (!dry) setSelected([])
    },
  })
  const confirmCreate = () =>
    Modal.confirm({
      title: `Tạo ${selRows.length} đơn trên vanlieu165?`,
      content: (
        <>
          <p>Tổng {vnd(selAmount)}. Đơn được tạo thật trên Sapo, cột F trên sheet chuyển sang "Đã tạo".</p>
          <p className="muted">Trước khi tạo, tool kiểm tra lại từng dòng với giá và tồn mới nhất; dòng nào không còn
            hợp lệ sẽ chuyển về Cần xem, không tạo.</p>
        </>
      ),
      okText: 'Tạo đơn',
      cancelText: 'Thôi',
      onOk: () => createM.mutateAsync(false).catch(() => undefined),
    })

  const pm = usePaymentMethods()
  const payM = useMutation({
    mutationFn: (v: { id: number; method: number }) =>
      api.patch(`/api/queue/${v.id}/payment`, { payment_method_id: v.method }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['day'] }),
  })

  const columns: ColumnsType<DayRow> = [
    { title: 'Giờ', dataIndex: 'time_utc', width: 90, render: (v) => <span className="num">{vnTime(v)}</span> },
    { title: 'Số tiền', dataIndex: 'amount', width: 120, align: 'right', render: (v) => <span className="num">{vnd(v)}</span> },
    {
      title: 'Nội dung', dataIndex: 'description', ellipsis: { showTitle: true },
      render: (v, r) => (
        <>{r.kind === 'cash' && <Tag color="gold" style={{ marginRight: 6 }}>Tiền mặt</Tag>}{v}</>
      ),
    },
    { title: 'Cột F', dataIndex: 'sheet_status', width: 100, render: (v) => <span className="muted">{v || '—'}</span> },
    {
      title: 'Đơn gốc', dataIndex: 'source_order_code', width: 120,
      render: (v, r) => v ?? (r.manual ? <span className="muted">tự nhập món</span> : <span className="muted">—</span>),
    },
    {
      title: 'Thanh toán', key: 'pay', width: 150,
      render: (_, r) =>
        r.queue_id && EDITABLE.has(r.status) ? (
          <Select size="small" style={{ width: 136 }} value={r.payment_method_id ?? undefined}
            aria-label="Phương thức thanh toán" disabled={payM.isPending}
            options={(pm.data?.methods ?? []).map((m) => ({ value: m.id, label: m.name }))}
            onChange={(method) => payM.mutate({ id: r.queue_id!, method })} />
        ) : (
          <span className="muted">{r.payment_method_name ?? '—'}</span>
        ),
    },
    {
      title: 'Tổng đơn 165', dataIndex: 'total', width: 130, align: 'right',
      render: (v, r) => (
        <span className={`num ${v !== null && v !== r.amount && v > 0 ? 'bad' : ''}`}>{v ? vnd(v) : '—'}</span>
      ),
    },
    {
      title: 'Trạng thái', dataIndex: 'status', width: 130,
      render: (s) => <Tag color={STATUS[s]?.color}>{STATUS[s]?.label ?? s}</Tag>,
    },
    {
      title: 'Ghi chú', key: 'note', width: 280,
      render: (_, r) => {
        const parts: React.ReactNode[] = []
        if (r.missing_from_sheet) parts.push(<div key="m" className="bad small">Không còn trên sheet</div>)
        if (r.status === 'needs_review' || r.status === 'error')
          parts.push(<div key="r" className="small">{r.reasons.map((x) => x.label).join(' · ')}</div>)
        if (r.error && ['error', 'created', 'creating', 'needs_review'].includes(r.status))
          parts.push(<div key="x" className="small bad">{r.error}</div>)
        if (r.note) parts.push(<div key="n" className="small muted">{r.note}</div>)
        if (r.edited) parts.push(<div key="e" className="small muted">Sale đã sửa trên đơn</div>)
        if (r.approved_by && r.status === 'approved')
          parts.push(<div key="a" className="small muted">Duyệt bởi {r.approved_by}</div>)
        if (r.vanlieu_order_code) parts.push(<div key="v" className="small">Đơn 165: {r.vanlieu_order_code}</div>)
        return parts.length ? parts : <span className="muted">—</span>
      },
    },
    {
      title: '', key: 'open', width: 64,
      render: (_, r) => (r.queue_id ? <Link to={`/dong/${r.queue_id}?ngay=${day}`}>Xem</Link> : null),
    },
  ]

  const jobForThisDay = job.data && job.data.kind === 'fetch'
  const createJob = job.data && job.data.kind === 'create' ? job.data : null
  const createOutcomes = (createJob?.details?.outcomes as { result: string }[] | undefined) ?? []
  const createTrouble =
    !!createJob?.details?.stopped || createOutcomes.some((o) => o.result === 'error' || o.result === 'needs_review')

  return (
    <>
      <main className="page">
        <section className="panel panel-pad" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div className="row" style={{ alignItems: 'flex-end' }}>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              <span className="muted">Ngày</span>
              <DatePicker
                value={dayjs(day)}
                format="DD/MM/YYYY"
                allowClear={false}
                onChange={(d) => d && setParam('ngay', d.format('YYYY-MM-DD'))}
              />
            </label>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 4, flex: '1 1 420px' }}>
              <span className="muted">Link sheet sao kê của ngày</span>
              <Input
                value={link}
                onChange={(e) => setLink(e.target.value)}
                placeholder="https://docs.google.com/spreadsheets/d/…"
                allowClear
              />
            </label>
            <Tooltip title="Chỉ đọc lại sheet sao kê (dòng tiền mới, cột F) rồi ghép với đơn gốc đã tải. Nhanh, không gọi Sapo.">
              <Button type="primary" size="large" loading={runningMode === 'sheet'} disabled={fetchBusy && runningMode !== 'sheet'}
                onClick={() => fetchM.mutate('sheet')}>
                Cập nhật sao kê
              </Button>
            </Tooltip>
            <Tooltip title={dayQ.data?.last_read_at
              ? 'Chỉ tải đơn bachoavanlieu mới từ Sapo rồi ghép với sao kê đã đọc. Không đọc lại sheet.'
              : 'Cần "Cập nhật sao kê" ngày này trước.'}>
              <Button size="large" loading={runningMode === 'orders'}
                disabled={!dayQ.data?.last_read_at || (fetchBusy && runningMode !== 'orders')}
                onClick={() => fetchM.mutate('orders')}>
                Tải đơn Sapo
              </Button>
            </Tooltip>
            <Tooltip title="Làm cả hai: đọc sheet và tải đơn Sapo.">
              <Button size="large" loading={runningMode === 'all'} disabled={fetchBusy && runningMode !== 'all'}
                onClick={() => fetchM.mutate('all')}>
                Tải cả hai
              </Button>
            </Tooltip>
          </div>
          <div className="muted">
            {dayQ.data?.last_read_at ? (
              <>
                Sao kê đọc lúc <strong>{vnDateTime(dayQ.data.last_read_at)}</strong> · đơn bachoavanlieu đã tải đến{' '}
                <strong>{dayQ.data.fetched_until ? vnDateTime(dayQ.data.fetched_until) : 'chưa tải'}</strong> · {rows.length} dòng tiền vào
              </>
            ) : (
              'Ngày này chưa tải dữ liệu.'
            )}
            {' · '}danh mục vanlieu165 cập nhật {vnDateTime(dayQ.data?.catalog_fetched_at)}
          </div>
        </section>

        {fetchM.isError && <Alert type="error" showIcon title={(fetchM.error as Error).message} />}
        {jobForThisDay && running && (
          <Alert type="info" showIcon title={`${job.data!.label}…`}
            description={FETCH_HINT[runningMode ?? 'all']} />
        )}
        {jobForThisDay && job.data!.state === 'error' && (
          <Alert type="error" showIcon closable title="Không tải được dữ liệu."
            description={<>{job.data!.message}{sessionExpired(job.data) && <div><SapoLoginButton retryLabel="nút tải dữ liệu" /></div>}</>} />
        )}
        {jobForThisDay && job.data!.state === 'done' && (
          <Alert type="success" showIcon closable title={`${job.data!.label}: xong`}
            description={<pre className="summary">{job.data!.message}</pre>} />
        )}
        {payM.isError && <Alert type="error" showIcon closable title={(payM.error as Error).message} />}
        {createM.isError && <Alert type="error" showIcon closable title={(createM.error as Error).message} />}
        {createJob?.state === 'running' && (
          <Alert type="info" showIcon title={`${createJob.label}…`}
            description="Đang tải lại giá/tồn vanlieu165, kiểm tra từng dòng rồi tạo đơn (khoảng 1 request/giây). Đừng tắt máy chủ." />
        )}
        {createJob?.state === 'error' && (
          <Alert type="error" showIcon closable title={`${createJob.label}: lỗi`}
            description={<>{createJob.message}{sessionExpired(createJob) && <div><SapoLoginButton retryLabel="Tạo đơn" /></div>}</>} />
        )}
        {createJob?.state === 'done' && (
          <Alert type={createTrouble ? 'warning' : 'success'} showIcon closable title={`${createJob.label}: xong`}
            description={<><pre className="summary">{createJob.message}</pre>
              {sessionExpired(createJob) && <SapoLoginButton retryLabel="Tạo đơn" />}</>} />
        )}
        {dayQ.isError && <Alert type="error" showIcon title={(dayQ.error as Error).message} />}

        <div className="tiles">
          {TILES.map((s) => (
            <button key={s} className={`tile ${tab === s ? 'active' : ''}`} onClick={() => setParam('loc', tab === s ? 'all' : s)}>
              <span className="label">{STATUS[s].label}</span>
              <span className="count">{counts[s]?.count ?? 0}</span>
              <span className="amount">{vnd(counts[s]?.amount ?? 0)}</span>
            </button>
          ))}
        </div>

        <section className="panel">
          <div className="row" style={{ padding: '12px 16px', justifyContent: 'space-between', borderBottom: '1px solid #E3E6EB' }}>
            <div className="row" style={{ gap: 6 }}>
              {TABS.map((t) => (
                <Button key={t.key} type={tab === t.key ? 'primary' : 'default'} onClick={() => setParam('loc', t.key)}>
                  {t.label} ({tabCount(t.key)})
                </Button>
              ))}
            </div>
            <div className="row" style={{ gap: 8 }}>
            <Select
              value={fFilter}
              style={{ width: 190 }}
              onChange={(v) => setParam('cotf', v)}
              aria-label="Lọc theo cột F trên sheet"
              options={[
                { value: 'all', label: `Cột F: tất cả (${fCount('all')})` },
                ...F_VALUES.map((v) => ({ value: v, label: `Cột F: ${v} (${fCount(v)})` })),
                ...(fCount('empty') ? [{ value: 'empty', label: `Cột F: để trống (${fCount('empty')})` }] : []),
              ]}
            />
            <Input.Search
              allowClear
              placeholder="Tìm số tiền, nội dung, mã đơn…"
              style={{ width: 300 }}
              onChange={(e) => setSearch(e.target.value)}
            />
            </div>
          </div>
          <Table<DayRow>
            rowKey="key"
            size="middle"
            loading={dayQ.isLoading}
            columns={columns}
            dataSource={shown}
            pagination={false}
            scroll={{ x: 1180 }}
            locale={{ emptyText: dayQ.data?.last_read_at ? 'Không có dòng nào.' : 'Bấm "Tải cả hai" để lấy sao kê và đơn gốc của ngày.' }}
            rowSelection={{
              selectedRowKeys: selected,
              onChange: (keys) => setSelected(keys as string[]),
              getCheckboxProps: (r) => ({ disabled: !SELECTABLE.has(r.status) }),
            }}
          />
        </section>
      </main>
      <div className="bottom-bar">
        <div className="inner">
          <span className="muted">
            Đã chọn <strong>{selRows.length}</strong> dòng · tổng <strong>{vnd(selAmount)}</strong> · chỉ chọn được dòng
            Sẵn sàng / Đã duyệt / Lỗi
          </span>
          <div className="row">
            <Button onClick={() => setSelected([])} disabled={!selected.length}>Bỏ chọn</Button>
            <Button disabled={!selected.length || running} loading={createM.isPending}
              onClick={() => createM.mutate(true)}>
              Chạy thử
            </Button>
            <Button type="primary" size="large" disabled={!selected.length || running} onClick={confirmCreate}>
              Tạo đơn ({selRows.length})
            </Button>
          </div>
        </div>
      </div>
    </>
  )
}
