import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, DatePicker, Input, Modal, Table, Tag, Tooltip } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type Day, type DayRow, type Job } from '../api'
import { STATUS, vnDateTime, vnTime, vnToday, vnd } from '../format'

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
const SELECTABLE = new Set(['ready', 'approved'])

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
    mutationFn: () => api.post<Job>('/api/fetch', { date: day, sheet_link: link.trim() || null }),
    onSuccess: (j) => qc.setQueryData(['job'], j),
  })

  const rows = dayQ.data?.rows ?? []
  const counts = dayQ.data?.counts ?? {}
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

  const createM = useMutation({ mutationFn: () => api.post('/api/create', { statement_keys: selected }) })
  const confirmCreate = () =>
    Modal.confirm({
      title: `Tạo ${selRows.length} đơn trên vanlieu165?`,
      content: `Tổng ${vnd(selAmount)}. Đơn sẽ được tạo thật trên Sapo và cập nhật cột F trên sheet.`,
      okText: 'Tạo đơn',
      cancelText: 'Thôi',
      onOk: () => createM.mutateAsync().catch(() => undefined),
    })

  const columns: ColumnsType<DayRow> = [
    { title: 'Giờ', dataIndex: 'time_utc', width: 90, render: (v) => <span className="num">{vnTime(v)}</span> },
    { title: 'Số tiền', dataIndex: 'amount', width: 120, align: 'right', render: (v) => <span className="num">{vnd(v)}</span> },
    { title: 'Nội dung chuyển khoản', dataIndex: 'description', ellipsis: { showTitle: true } },
    { title: 'Cột F', dataIndex: 'sheet_status', width: 100, render: (v) => <span className="muted">{v || '—'}</span> },
    { title: 'Đơn gốc', dataIndex: 'source_order_code', width: 120, render: (v) => v ?? <span className="muted">—</span> },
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
            <Button type="primary" size="large" loading={running || fetchM.isPending} onClick={() => fetchM.mutate()}>
              Tải dữ liệu
            </Button>
          </div>
          <div className="muted">
            {dayQ.data?.last_read_at ? (
              <>
                Đọc sheet lần cuối {vnDateTime(dayQ.data.last_read_at)} · đơn gốc đã tải đến{' '}
                {vnDateTime(dayQ.data.fetched_until)} · {rows.length} dòng tiền vào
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
            description="Đang đọc sheet và tải đơn gốc từ Sapo (khoảng 1 request/giây), có thể mất vài phút." />
        )}
        {jobForThisDay && job.data!.state === 'error' && (
          <Alert type="error" showIcon closable title="Không tải được dữ liệu." description={job.data!.message} />
        )}
        {jobForThisDay && job.data!.state === 'done' && (
          <Alert type="success" showIcon closable title={`${job.data!.label}: xong`}
            description={<pre className="summary">{job.data!.message}</pre>} />
        )}
        {createM.isError && <Alert type="warning" showIcon closable title={(createM.error as Error).message} />}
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
            <Input.Search
              allowClear
              placeholder="Tìm số tiền, nội dung, mã đơn…"
              style={{ width: 300 }}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <Table<DayRow>
            rowKey="key"
            size="middle"
            loading={dayQ.isLoading}
            columns={columns}
            dataSource={shown}
            pagination={false}
            scroll={{ x: 1180 }}
            locale={{ emptyText: dayQ.data?.last_read_at ? 'Không có dòng nào.' : 'Bấm "Tải dữ liệu" để lấy sao kê và đơn gốc của ngày.' }}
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
            Sẵn sàng / Đã duyệt
          </span>
          <div className="row">
            <Button onClick={() => setSelected([])} disabled={!selected.length}>Bỏ chọn</Button>
            <Tooltip title="Tool 2 (tạo đơn trên vanlieu165) đang được làm.">
              <Button type="primary" size="large" disabled={!selected.length} onClick={confirmCreate}>
                Tạo đơn ({selRows.length})
              </Button>
            </Tooltip>
          </div>
        </div>
      </div>
    </>
  )
}
