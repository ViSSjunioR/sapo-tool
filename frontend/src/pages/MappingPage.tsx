import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Input, Spin, Table } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useEffect, useState } from 'react'
import { SapoLoginButton, sessionExpired } from '../components/SapoLogin'
import { api, type CatalogStatus, type Job, type MappingItem, type MappingItems, type Product, type RecentMapping } from '../api'
import { vnDateTime, vnd } from '../format'
import { ProductList } from './DetailPage'
import { useJob } from './MainPage'

const FILTERS = [
  { key: 'todo', label: 'Chưa ghép' },
  { key: 'done', label: 'Đã ghép / không có' },
  { key: 'all', label: 'Tất cả' },
] as const

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

function chip(it: MappingItem) {
  const m = it.mapping
  if (!m || !m.done) return <span className="chip todo">Chưa ghép</span>
  if (m.status === 'no_match') return <span className="chip none">Không có bên 165</span>
  return <span className="chip done">Đã ghép</span>
}

const STATUS_VI: Record<string, string> = {
  rule: 'quy tắc', auto: 'Claude', confirmed: 'sale', no_match: 'không có bên 165', hold: 'chưa chắc',
}

export default function MappingPage() {
  const qc = useQueryClient()
  const { message } = App.useApp()
  const [filter, setFilter] = useState<'todo' | 'done' | 'all'>('todo')
  const [leftQ, setLeftQ] = useState('')
  const [limit, setLimit] = useState(50)
  const [sel, setSel] = useState<MappingItem | null>(null)
  const [rightQ, setRightQ] = useState('')
  const [pick, setPick] = useState<Product | null>(null)
  const lq = useDebounced(leftQ.trim())

  const items = useQuery({
    queryKey: ['mapping-items', filter, lq, limit],
    queryFn: () =>
      api.get<MappingItems>(`/api/mapping/items?${new URLSearchParams({ filter, q: lq, limit: String(limit) })}`),
    placeholderData: (prev) => prev,
  })
  const recent = useQuery({ queryKey: ['mapping-recent'], queryFn: () => api.get<RecentMapping[]>('/api/mappings/recent?limit=30') })
  const cat = useQuery({ queryKey: ['catalog-status'], queryFn: () => api.get<CatalogStatus>('/api/catalog/status') })
  const job = useJob()

  // Select the first item when nothing (or something no longer listed) is selected.
  useEffect(() => {
    const list = items.data?.items ?? []
    if (!sel && list.length) setSel(list[0])
  }, [items.data, sel])
  useEffect(() => {
    setPick(null)
    setRightQ('')
  }, [sel?.id])

  const save = useMutation({
    mutationFn: (target: number) =>
      api.post<{ revalidated: number }>('/api/mappings', {
        source_variant_id: sel!.id, target_variant_id: target, source_name: sel!.name,
      }),
    onSuccess: (r) => {
      const list = items.data?.items ?? []
      const next = list.find((it) => it.id !== sel!.id && !it.mapping?.done) ?? null
      message.success(`Đã lưu.${r.revalidated ? ` Tính lại ${r.revalidated} dòng sao kê có món này.` : ''}`)
      setSel(next)
      qc.invalidateQueries({ queryKey: ['mapping-items'] })
      qc.invalidateQueries({ queryKey: ['mapping-recent'] })
      qc.invalidateQueries({ queryKey: ['day'] })
    },
    onError: (e) => message.error((e as Error).message),
  })
  const unmap = useMutation({
    mutationFn: (sid: number) => api.del<{ revalidated: number }>(`/api/mappings/${sid}`),
    onSuccess: () => {
      message.success('Đã bỏ ghép.')
      qc.invalidateQueries({ queryKey: ['mapping-items'] })
      qc.invalidateQueries({ queryKey: ['mapping-recent'] })
      qc.invalidateQueries({ queryKey: ['day'] })
    },
    onError: (e) => message.error((e as Error).message),
  })
  const refresh = useMutation({
    mutationFn: () => api.post<Job>('/api/catalog/refresh', { store: 'source' }),
    onSuccess: (j) => qc.setQueryData(['job'], j),
    onError: (e) => message.error((e as Error).message),
  })

  const d = items.data
  const recentCols: ColumnsType<RecentMapping> = [
    { title: 'bachoavanlieu', dataIndex: 'source_name' },
    {
      title: 'vanlieu165', key: 'new',
      render: (_, h) =>
        h.new.status === null ? <span className="muted">(bỏ ghép)</span>
          : h.new.status === 'no_match' ? <span className="muted">Không có bên 165</span>
          : h.new.target_name,
    },
    {
      title: 'Người ghép', key: 'by', width: 220,
      render: (_, h) => <span className="muted">{h.by} · {vnDateTime(h.at)}{h.new.status ? ` · ${STATUS_VI[h.new.status] ?? h.new.status}` : ''}</span>,
    },
    {
      title: '', key: 'undo', width: 110,
      render: (_, h) =>
        h.current && h.new.status === h.current.status && h.new.target_name === (h.current.target_name ?? null) ? (
          <Button size="small" loading={unmap.isPending} onClick={() => unmap.mutate(h.source_variant_id)}>Bỏ ghép</Button>
        ) : null,
    },
  ]

  const catJob = job.data?.kind === 'catalog' ? job.data : null

  return (
    <>
      <main className="page">
        <div className="tiles">
          <div className="tile" style={{ cursor: 'default' }}>
            <span className="label">Đã ghép</span>
            <span className="count ok">{d?.mapped_total ?? '…'}</span>
            <span className="amount">quy tắc tự nhận · Claude · sale xác nhận</span>
          </div>
          <div className="tile" style={{ cursor: 'default' }}>
            <span className="label">Chưa ghép (có trong đơn chuyển khoản gần đây)</span>
            <span className="count warn">{d?.counts.todo ?? '…'}</span>
            <span className="amount">xếp theo số đơn, món bán nhiều lên trước</span>
          </div>
          <div className="tile" style={{ cursor: 'default' }}>
            <span className="label">Không có bên vanlieu165</span>
            <span className="count">{d?.no_match_total ?? '…'}</span>
            <span className="amount">đơn chứa món này luôn cần xem</span>
          </div>
        </div>

        <div className="muted">
          Danh mục bachoavanlieu:{' '}
          {cat.data?.source_fetched_at
            ? `${cat.data.source_count.toLocaleString('vi-VN')} sản phẩm, cập nhật ${vnDateTime(cat.data.source_fetched_at)}`
            : 'chưa tải (ô tìm bên trái chỉ tìm trong món của các đơn gần đây)'}
          {' · '}
          <Button size="small" loading={catJob?.state === 'running' || refresh.isPending} onClick={() => refresh.mutate()}>
            Tải danh mục bachoavanlieu
          </Button>
        </div>
        {catJob?.state === 'running' && <Alert type="info" showIcon title={`${catJob.label}… (khoảng 2 phút)`} />}
        {catJob?.state === 'error' && (
          <Alert type="error" showIcon closable title={catJob.message}
            description={sessionExpired(catJob) ? <SapoLoginButton retryLabel="Tải danh mục" /> : undefined} />
        )}
        {catJob?.state === 'done' && <Alert type="success" showIcon closable title={catJob.message} />}

        <div className="map-cols">
          <section className="panel">
            <div className="panel-head">
              <h2>bachoavanlieu <span className="muted" style={{ fontWeight: 400 }}>(cửa hàng gốc)</span></h2>
              <Input.Search allowClear placeholder="Tìm tên, quy cách…" value={leftQ} onChange={(e) => setLeftQ(e.target.value)} />
              <div className="row" style={{ gap: 6 }}>
                {FILTERS.map((f) => (
                  <Button key={f.key} type={filter === f.key ? 'primary' : 'default'} onClick={() => { setFilter(f.key); setLimit(50) }}>
                    {f.label} {d ? `(${d.counts[f.key]})` : ''}
                  </Button>
                ))}
              </div>
            </div>
            <div className="pick-list">
              {items.isLoading && <div style={{ padding: 24, textAlign: 'center' }}><Spin /></div>}
              {items.isError && <Alert type="error" title={(items.error as Error).message} style={{ margin: 12 }} />}
              {d && d.items.length === 0 && <div className="muted" style={{ padding: 16 }}>Không có món nào.</div>}
              {d?.items.map((it) => (
                <button key={it.id} className={`pick ${sel?.id === it.id ? 'on' : ''}`} onClick={() => setSel(it)}>
                  <span style={{ display: 'flex', flexDirection: 'column', gap: 3, minWidth: 0 }}>
                    <span className="name">{it.name}</span>
                    <span className="muted small">
                      {it.unit ?? '—'} · {vnd(it.price)} · {it.orders ? `${it.orders} đơn` : 'chưa có trong đơn gần đây'}
                    </span>
                    {it.mapping?.done && it.mapping.target_name && (
                      <span className="small ok">→ {it.mapping.target_name} <span className="muted">({it.mapping.label})</span></span>
                    )}
                  </span>
                  {chip(it)}
                </button>
              ))}
              {d && d.total > d.items.length && (
                <div style={{ padding: 12, textAlign: 'center' }}>
                  <Button onClick={() => setLimit(limit + 50)}>Xem thêm ({d.total - d.items.length} món)</Button>
                </div>
              )}
            </div>
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2>vanlieu165 <span className="muted" style={{ fontWeight: 400 }}>(nơi tạo đơn)</span></h2>
              <Input.Search allowClear placeholder="Gõ để tìm sản phẩm khác" value={rightQ} onChange={(e) => setRightQ(e.target.value)} />
              <span className="small muted">
                Để trống: gợi ý theo tên, quy cách, đơn vị và giá của món đang chọn.
              </span>
            </div>
            {sel ? (
              <ProductList name={sel.name} unit={sel.unit} price={sel.price} query={rightQ}
                selected={pick?.id ?? sel.mapping?.target_variant_id ?? null} onPick={setPick} />
            ) : (
              <div className="muted" style={{ padding: 16 }}>Chọn một món ở cột trái.</div>
            )}
          </section>
        </div>

        <section className="panel">
          <div className="panel-head"><h2>Vừa ghép</h2></div>
          <Table<RecentMapping> rowKey="id" size="middle" columns={recentCols} dataSource={recent.data ?? []}
            loading={recent.isLoading} pagination={false} scroll={{ x: 760 }}
            locale={{ emptyText: 'Chưa có thay đổi nào.' }} />
        </section>
      </main>

      <div className="bottom-bar">
        <div className="inner">
          <div className="row" style={{ fontSize: 14, minWidth: 0 }}>
            <strong>{sel?.name ?? 'Chọn món bachoavanlieu ở cột trái'}</strong>
            <span className="muted" aria-hidden>↔</span>
            <strong className={pick ? '' : 'muted'}>{pick?.name ?? 'Chọn sản phẩm vanlieu165 ở cột phải'}</strong>
          </div>
          <div className="row">
            <Button disabled={!sel || save.isPending} onClick={() => save.mutate(0)}>Không có bên 165</Button>
            <Button type="primary" size="large" disabled={!sel || !pick} loading={save.isPending} onClick={() => save.mutate(pick!.id)}>
              Ghép
            </Button>
          </div>
        </div>
      </div>
    </>
  )
}
