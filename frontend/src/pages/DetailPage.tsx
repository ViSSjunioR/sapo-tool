import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Checkbox, Input, InputNumber, Modal, Select, Spin, Table, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, type Candidate, type Detail, type DetailLine, type Job, type ManualItem, type PaymentMethods, type Product } from '../api'
import { STATUS, qty, vnDateTime, vnTime, vnd } from '../format'

const USABLE = new Set(['rule', 'auto', 'confirmed'])

export function usePaymentMethods() {
  return useQuery({
    queryKey: ['payment-methods'],
    queryFn: () => api.get<PaymentMethods>('/api/payment-methods'),
    staleTime: Infinity,
  })
}

/** Search any vanlieu165 product by name (typed-in items, decisions #28). */
function AddProductModal(props: { open: boolean; onClose: () => void; onPick: (p: Product) => void }) {
  const [query, setQuery] = useState('')
  useEffect(() => setQuery(''), [props.open])
  return (
    <Modal open={props.open} title="Thêm sản phẩm vanlieu165" onCancel={props.onClose} footer={null} width={720} destroyOnHidden>
      <Input.Search autoFocus allowClear placeholder="Gõ tên sản phẩm để tìm" value={query}
        onChange={(e) => setQuery(e.target.value)} style={{ marginBottom: 8 }} />
      <div style={{ border: '1px solid #E3E6EB', borderRadius: 8 }}>
        {query.trim() ? (
          <ProductList name="" unit={null} price={0} query={query} selected={null} onPick={props.onPick} />
        ) : (
          <div className="muted" style={{ padding: 16 }}>Gõ tên sản phẩm để tìm.</div>
        )}
      </div>
    </Modal>
  )
}

function QtyCell(props: { value: string; disabled: boolean; onSave: (q: string) => void }) {
  const [v, setV] = useState<number | null>(Number(props.value))
  useEffect(() => setV(Number(props.value)), [props.value])
  const commit = () => {
    if (v && v > 0 && v !== Number(props.value)) props.onSave(String(v))
    else setV(Number(props.value))
  }
  return (
    <InputNumber<number> value={v} min={0.001} step={1} disabled={props.disabled} style={{ width: 80 }}
      onChange={(x) => setV(x)} onBlur={commit} onPressEnter={commit} aria-label="Số lượng" />
  )
}

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

export function hintOf(p: Product, wantPrice?: number) {
  if (p.stock !== null && p.stock <= 0) return { text: 'hết hàng', cls: 'warn' }
  if (p.hint) {
    if (p.hint.unit_ok === false) return { text: 'khác đơn vị', cls: 'bad' }
    if (p.hint.size_ok === false) return { text: 'khác quy cách', cls: 'bad' }
    if (p.hint.price_ratio && p.hint.price_ratio < 0.9) return { text: 'giá lệch', cls: 'bad' }
    return { text: 'khớp đơn vị, giá', cls: 'ok' }
  }
  if (wantPrice && Math.min(wantPrice, p.price) / Math.max(wantPrice, p.price) < 0.9)
    return { text: 'giá lệch', cls: 'bad' }
  return null
}

/** Pick a vanlieu165 product: ranked suggestions for the item, or a typed search. */
export function ProductList(props: {
  name: string
  unit: string | null
  price: number
  query: string
  selected: number | null
  onPick: (p: Product) => void
  /** Several picks (mapping screen, decisions #32): ids shown with a ticked checkbox. */
  checked?: number[]
}) {
  const q = useDebounced(props.query.trim())
  const list = useQuery({
    queryKey: ['suggest', props.name, props.unit, props.price, q],
    queryFn: () =>
      api.get<Product[]>(
        `/api/mapping/suggest?${new URLSearchParams({
          name: props.name, unit: props.unit ?? '', price: String(props.price), q,
        })}`,
      ),
    enabled: !!props.name || !!q,
  })
  if (list.isLoading) return <div style={{ padding: 24, textAlign: 'center' }}><Spin /></div>
  if (list.isError) return <Alert type="error" title={(list.error as Error).message} style={{ margin: 12 }} />
  if (!list.data?.length) return <div className="muted" style={{ padding: 16 }}>Không tìm thấy sản phẩm phù hợp. Gõ tên khác để tìm.</div>
  return (
    <div className="pick-list">
      {list.data.map((p) => {
        const h = hintOf(p, props.price)
        return (
          <button key={p.id} className={`pick ${props.selected === p.id || props.checked?.includes(p.id) ? 'on' : ''}`}
            onClick={() => props.onPick(p)} style={props.checked ? { justifyContent: 'flex-start', gap: 10 } : undefined}>
            {props.checked && <Checkbox checked={props.checked.includes(p.id)} style={{ pointerEvents: 'none' }} />}
            <span style={{ display: 'flex', flexDirection: 'column', gap: 3, minWidth: 0, flex: 1 }}>
              <span className="name">{p.name}</span>
              <span className="muted small">
                {p.unit ?? '—'} · {vnd(p.price)} · tồn {p.stock === null ? '—' : p.stock.toLocaleString('vi-VN')}
              </span>
            </span>
            {h && <span className={`small ${h.cls}`} style={{ whiteSpace: 'nowrap' }}>{h.text}</span>}
          </button>
        )
      })}
    </div>
  )
}

function PickProductModal(props: { line: DetailLine | null; onClose: () => void; onPick: (p: Product) => void }) {
  const [query, setQuery] = useState('')
  useEffect(() => setQuery(''), [props.line])
  const l = props.line
  return (
    <Modal
      open={!!l}
      title={l ? `Chọn sản phẩm vanlieu165 cho "${l.source_name}"` : ''}
      onCancel={props.onClose}
      footer={null}
      width={720}
      destroyOnHidden
    >
      {l && (
        <>
          <p className="muted" style={{ marginTop: 0 }}>
            Chỉ đổi cho đơn này. Muốn sửa luôn cho các đơn sau, ghép ở màn <Link to="/anh-xa">Bảng ánh xạ</Link>.
          </p>
          <Input.Search
            autoFocus
            allowClear
            placeholder="Gõ tên để tìm sản phẩm khác (để trống: gợi ý theo tên món)"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            style={{ marginBottom: 8 }}
          />
          <div style={{ border: '1px solid #E3E6EB', borderRadius: 8 }}>
            <ProductList name={l.source_name} unit={l.unit} price={l.source_price} query={query}
              selected={l.target_variant_id} onPick={props.onPick} />
          </div>
        </>
      )}
    </Modal>
  )
}

function PriceCell(props: { line: DetailLine; disabled: boolean; onSave: (price: number | null) => void }) {
  const { line } = props
  const [v, setV] = useState<number | null>(line.price)
  useEffect(() => setV(line.price), [line.price])
  const commit = () => {
    if (v && v !== line.price) props.onSave(v)
    else setV(line.price)
  }
  if (!line.target_variant_id) return <span className="muted">—</span>
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 2, alignItems: 'flex-end' }}>
      <InputNumber<number>
        value={v}
        min={1}
        step={1000}
        disabled={props.disabled}
        style={{ width: 130 }}
        formatter={(x) => (x === undefined || x === null ? '' : Number(x).toLocaleString('vi-VN'))}
        parser={(x) => Number((x ?? '').replace(/\D/g, ''))}
        onChange={(x) => setV(x)}
        onBlur={commit}
        onPressEnter={commit}
        aria-label={`Giá trên đơn cho ${line.source_name}`}
      />
      {line.price_edited ? (
        <span className="small">
          <span className="warn">đã sửa</span> · bán lẻ {vnd(line.retail_price)}{' '}
          {!props.disabled && <a onClick={() => props.onSave(null)}>bỏ sửa</a>}
        </span>
      ) : line.price !== line.source_price ? (
        <span className="small muted">giá gốc {vnd(line.source_price)}</span>
      ) : null}
    </div>
  )
}

export default function DetailPage() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const back = `/?ngay=${params.get('ngay') ?? ''}`
  const qc = useQueryClient()
  const { message, modal } = App.useApp()
  const key = ['queue', id]
  const d = useQuery({ queryKey: key, queryFn: () => api.get<Detail>(`/api/queue/${id}`) })

  const navigate = useNavigate()
  const [fillMsg, setFillMsg] = useState<{ text: string; ok: boolean } | null>(null)
  const act = useMutation({
    mutationFn: (fn: () => Promise<Detail>) => fn(),
    onSuccess: (data) => {
      qc.setQueryData(key, data)
      qc.invalidateQueries({ queryKey: ['day'] })
      setFillMsg(data.autofill_message ? { text: data.autofill_message, ok: data.diff === 0 } : null)
    },
    onError: (e) => message.error((e as Error).message),
  })
  const run = (fn: () => Promise<Detail>) => act.mutate(fn)

  const [picking, setPicking] = useState<DetailLine | null>(null)
  const [adding, setAdding] = useState(false)
  const pm = usePaymentMethods()
  const [skipOpen, setSkipOpen] = useState(false)
  const [skipNote, setSkipNote] = useState('')

  if (d.isLoading) return <main className="page"><Spin /></main>
  if (d.isError || !d.data)
    return (
      <main className="page">
        <Link to={back}>← Danh sách</Link>
        <Alert type="error" showIcon title={(d.error as Error)?.message ?? 'Không tải được.'} />
      </main>
    )
  const x = d.data
  const editable = x.can_edit && !act.isPending

  const columns: ColumnsType<DetailLine> = [
    {
      title: 'Món trên đơn gốc (bachoavanlieu)', key: 'src',
      render: (_, l) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <span>{l.source_name}</span>
          <span className="small muted">{l.unit ?? '—'} · giá gốc {vnd(l.source_price)}</span>
        </div>
      ),
    },
    { title: 'SL', dataIndex: 'quantity', width: 60, align: 'right', render: (v) => <span className="num">{qty(v)}</span> },
    {
      title: 'Sản phẩm vanlieu165', key: 'tgt',
      render: (_, l) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          {l.target_name ? <span>{l.target_name}</span> : <span className="bad">Chưa ghép</span>}
          <span className="small">
            {l.target_edited ? (
              <span className="warn">đổi riêng cho đơn này</span>
            ) : l.target_name && l.mapping_status ? (
              <span className="muted">theo bảng ánh xạ</span>
            ) : !l.target_name && USABLE.has(l.mapping_status ?? '') ? (
              <span className="warn">sản phẩm trong bảng ánh xạ đã ngừng bán</span>
            ) : null}
            {l.issues.filter((i) => i.code !== 'unmapped').map((i) => (
              <span key={i.code} className="bad"> · {i.label}</span>
            ))}
          </span>
          {editable && (
            <span className="small">
              <a onClick={() => setPicking(l)}>{l.target_name ? 'Đổi sản phẩm' : 'Chọn sản phẩm'}</a>
              {' · '}
              <a className="bad" onClick={() => run(() => api.put(`/api/queue/${x.id}/dropped`, {
                positions: [...x.dropped.map((o) => o.position), l.position],
              }))}>Bỏ khỏi đơn</a>
              {l.target_edited && (
                <> · <a onClick={() => run(() => api.patch(`/api/queue/${x.id}/lines/${l.position}`, { target_variant_id: null }))}>
                  về theo bảng ánh xạ</a></>
              )}
            </span>
          )}
        </div>
      ),
    },
    {
      title: 'Tồn', dataIndex: 'stock', width: 70, align: 'right',
      render: (v, l) => <span className={`num ${l.issues.some((i) => i.code === 'out_of_stock') ? 'bad' : ''}`}>
        {v === null ? '—' : Number(v).toLocaleString('vi-VN')}</span>,
    },
    {
      title: 'Giá trên đơn', key: 'price', width: 170, align: 'right',
      render: (_, l) => (
        <PriceCell line={l} disabled={!editable}
          onSave={(price) => run(() => api.patch(`/api/queue/${x.id}/lines/${l.position}`, { price }))} />
      ),
    },
    { title: 'Thành tiền', dataIndex: 'line_amount', width: 120, align: 'right', render: (v) => <span className="num">{vnd(v)}</span> },
  ]

  const items: ManualItem[] = x.manual_items ?? []
  const saveItems = (next: ManualItem[]) => run(() => api.put(`/api/queue/${x.id}/manual`, { items: next }))
  const saveExtra = (next: ManualItem[]) => run(() => api.put(`/api/queue/${x.id}/extra`, { items: next }))
  const isCash = x.statement.kind === 'cash'
  const sourceLines = x.lines.filter((l) => l.kind === 'source')
  const extraLines = x.lines.filter((l) => l.kind === 'extra')

  /** Columns for vanlieu165 items given directly: typed in, or added by auto-fill. */
  const itemColumns = (title: string, list: ManualItem[], save: (next: ManualItem[]) => void): ColumnsType<DetailLine> => {
    const edit = (i: number, patch: Partial<ManualItem>) => save(list.map((it, j) => (j === i ? { ...it, ...patch } : it)))
    return [
    {
      title, key: 'tgt',
      render: (_, l) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          {l.target_name ? <span>{l.target_name}</span> : <span className="bad">{l.source_name}</span>}
          <span className="small">
            <span className="muted">{l.target_unit ?? l.unit ?? '—'}</span>
            {l.rule && <Tag color="purple" style={{ marginLeft: 6 }}>Tự động: {l.rule}</Tag>}
            {l.issues.map((i) => <span key={i.code} className="bad"> · {i.label}</span>)}
          </span>
        </div>
      ),
    },
    {
      title: 'SL', key: 'qty', width: 100, align: 'right',
      render: (_, l) => <QtyCell value={l.quantity} disabled={!editable}
        onSave={(q) => edit(l.item_index ?? 0, { quantity: q })} />,
    },
    {
      title: 'Tồn', dataIndex: 'stock', width: 70, align: 'right',
      render: (v, l) => <span className={`num ${l.issues.some((i) => i.code === 'out_of_stock') ? 'bad' : ''}`}>
        {v === null ? '—' : Number(v).toLocaleString('vi-VN')}</span>,
    },
    {
      title: 'Giá trên đơn', key: 'price', width: 170, align: 'right',
      render: (_, l) => (
        <PriceCell line={{ ...l, price_edited: list[l.item_index ?? 0]?.price != null, source_price: l.retail_price ?? l.price }}
          disabled={!editable} onSave={(price) => edit(l.item_index ?? 0, { price })} />
      ),
    },
    { title: 'Thành tiền', dataIndex: 'line_amount', width: 120, align: 'right', render: (v) => <span className="num">{vnd(v)}</span> },
    {
      title: '', key: 'del', width: 60,
      render: (_, l) => editable && <a className="bad" onClick={() => save(list.filter((_, i) => i !== l.item_index))}>Xóa</a>,
    },
  ]
  }
  const manualColumns = itemColumns('Sản phẩm vanlieu165 (tự nhập)', items, saveItems)
  const extraColumns = itemColumns('Món thêm (vanlieu165)', x.extra_items, saveExtra)

  const totalRow = (span: number, tail: boolean) => (
    <Table.Summary.Row>
      <Table.Summary.Cell index={0} colSpan={span}><strong>Tổng đơn vanlieu165</strong></Table.Summary.Cell>
      <Table.Summary.Cell index={1} align="right"><strong className="num">{vnd(x.total)}</strong></Table.Summary.Cell>
      {tail && <Table.Summary.Cell index={2} />}
    </Table.Summary.Row>
  )

  const startCreate = () =>
    modal.confirm({
      title: `Tạo đơn ${vnd(x.statement.amount)} trên vanlieu165?`,
      content: (
        <>
          <p>Đơn được tạo thật trên Sapo, cột F trên sheet chuyển sang "Đã tạo".</p>
          <p className="muted">Trước khi tạo, tool kiểm tra lại giá và tồn mới nhất; nếu không còn hợp lệ, dòng
            chuyển về Cần xem, không tạo. Tiến trình hiện ở màn danh sách.</p>
        </>
      ),
      okText: 'Tạo đơn',
      cancelText: 'Thôi',
      onOk: async () => {
        try {
          if (x.status === 'ready') await api.post<Detail>(`/api/queue/${x.id}/approve`)
          const j = await api.post<Job>('/api/create', { statement_keys: [x.key], dry_run: false })
          qc.setQueryData(['job'], j)
          qc.invalidateQueries({ queryKey: ['day'] })
          navigate(back)
        } catch (e) {
          message.error((e as Error).message)
          qc.invalidateQueries({ queryKey: key })
        }
      },
    })
  const canCreate = x.can_approve || x.status === 'approved' || x.status === 'error'


  const pickSource = (c: Candidate) => {
    if (!editable || c.id === x.source_order_id || c.used_by?.locked) return
    run(() => api.post(`/api/queue/${x.id}/source`, { source_order_id: c.id }))
  }

  return (
    <main className="page">
      <div className="row" style={{ gap: 16 }}>
        <Link to={back}>← Danh sách</Link>
        <h1 style={{ margin: 0, fontSize: 20 }}>
          {isCash ? 'Bán tiền mặt' : 'Dòng sao kê'} {vnTime(x.statement.time_utc)} · {vnd(x.statement.amount)}
        </h1>
        <Tag color={STATUS[x.status]?.color}>{STATUS[x.status]?.label}</Tag>
      </div>

      <div className="detail-grid">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16, minWidth: 0 }}>
          <section className="panel panel-pad kv">
            <div><span className="k">Nguồn</span><strong>{isCash ? <Tag color="gold">Tab Tiền mặt</Tag> : 'Sao kê chuyển khoản'}</strong></div>
            <div><span className="k">{isCash ? 'Giờ bán (ghi tay)' : 'Giờ tiền về'}</span><strong>{vnDateTime(x.statement.time_utc)}</strong></div>
            <div><span className="k">Số tiền</span><strong className="num">{vnd(x.statement.amount)}</strong></div>
            <div><span className="k">Cột F trên sheet</span><strong>{x.statement.sheet_status || '—'}</strong></div>
            <div>
              <span className="k">Thanh toán trên đơn vanlieu165</span>
              {x.can_edit ? (
                <span className="row" style={{ gap: 6 }}>
                  <Select size="small" style={{ minWidth: 150 }} value={x.payment_method_id ?? undefined}
                    disabled={act.isPending} aria-label="Phương thức thanh toán"
                    options={(pm.data?.methods ?? []).map((m) => ({ value: m.id, label: m.name }))}
                    onChange={(v) => run(() => api.patch(`/api/queue/${x.id}/payment`, { payment_method_id: v }))} />
                  {x.payment_edited && (
                    <a className="small" onClick={() => run(() => api.patch(`/api/queue/${x.id}/payment`, { payment_method_id: null }))}>
                      về mặc định</a>
                  )}
                </span>
              ) : (
                <strong>{x.payment_method_name ?? '—'}</strong>
              )}
            </div>
            <div style={{ gridColumn: '1 / -1' }}><span className="k">Nội dung</span><strong>{x.statement.description}</strong></div>
          </section>

          {x.reasons.length > 0 && x.status === 'needs_review' && (
            <Alert type="warning" showIcon title={<><strong>Lý do cần xem:</strong> {x.reasons.map((r) => r.label).join('. ')}.</>} />
          )}
          {x.status === 'skipped' && <Alert type="info" showIcon title={`Đã bỏ qua${x.note ? `: ${x.note}` : ''}`} />}
          {x.status === 'manual' && <Alert type="info" showIcon title="Cột F trên sheet đã là Đã tạo / Đang tạo: dòng này do người làm tay." />}
          {x.status === 'created' && (
            <Alert type="success" showIcon title={`Đã tạo đơn ${x.vanlieu_order_code ?? ''} trên vanlieu165${x.created_by ? ` (${x.created_by})` : ''}.`} />
          )}
          {x.error && <Alert type={x.status === 'error' ? 'error' : 'warning'} showIcon title={x.error} />}

          {fillMsg && (
            <Alert type={fillMsg.ok ? 'success' : 'warning'} showIcon closable onClose={() => setFillMsg(null)}
              title={<><strong>Tự động điền:</strong> {fillMsg.text}</>} />
          )}

          <section className="panel">
            <div className="panel-head" style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
              <h2>{x.manual ? 'Món tự nhập (không dùng đơn gốc)' : 'Món: đơn gốc → vanlieu165'}</h2>
              {x.manual ? (
                editable && (
                  <span className="row" style={{ gap: 8 }}>
                    <Button type="primary" ghost onClick={() => run(() => api.post(`/api/queue/${x.id}/autofill`))}>
                      Tự động điền</Button>
                    <Button onClick={() => setAdding(true)}>+ Thêm sản phẩm</Button>
                    <Button type="link" onClick={() => run(() => api.put(`/api/queue/${x.id}/manual`, { items: null }))}>
                      Bỏ tự nhập, dùng đơn gốc</Button>
                  </span>
                )
              ) : (
                <span className="row" style={{ gap: 8 }}>
                  <span className="muted">Sửa sản phẩm ghép hoặc giá chỉ cho đơn này; tổng tính lại ngay</span>
                  {editable && (
                    <>
                      <Button type="primary" ghost onClick={() => run(() => api.post(`/api/queue/${x.id}/autofill`))}>
                        Tự động điền</Button>
                      {x.source_order_id && <Button onClick={() => setAdding(true)}>+ Thêm sản phẩm</Button>}
                      <Button type="link" onClick={() => saveItems([])}>Tự nhập món</Button>
                    </>
                  )}
                </span>
              )}
            </div>
            {x.manual ? (
              x.lines.length ? (
                <Table<DetailLine>
                  rowKey="position" size="middle" columns={manualColumns} dataSource={x.lines}
                  pagination={false} loading={act.isPending} scroll={{ x: 760 }}
                  summary={() => totalRow(4, true)}
                />
              ) : (
                <div className="muted" style={{ padding: 16 }}>Chưa có món. Bấm "+ Thêm sản phẩm" để chọn sản phẩm vanlieu165.</div>
              )
            ) : x.source_order_id ? (
              <>
                <Table<DetailLine>
                  rowKey="position"
                  size="middle"
                  columns={columns}
                  dataSource={sourceLines}
                  pagination={false}
                  loading={act.isPending}
                  scroll={{ x: 860 }}
                  summary={extraLines.length ? undefined : () => totalRow(5, false)}
                />
                {x.dropped.length > 0 && (
                  <div style={{ padding: '10px 16px', borderTop: '1px solid #E3E6EB', display: 'flex', flexDirection: 'column', gap: 4 }}>
                    <span className="small"><strong>Không đưa vào đơn</strong> <span className="muted">(món đơn gốc đã bỏ ra: chưa ghép,
                      loại trừ, hết hàng hoặc sale bỏ)</span></span>
                    {x.dropped.map((dp) => (
                      <span key={dp.position} className="small muted">
                        {dp.name} · {dp.unit ?? '—'} · SL {qty(dp.quantity)} · giá gốc {vnd(dp.source_price)}
                        {editable && (
                          <> · <a onClick={() => run(() => api.put(`/api/queue/${x.id}/dropped`, {
                            positions: x.dropped.map((o) => o.position).filter((p) => p !== dp.position),
                          }))}>đưa lại vào đơn</a></>
                        )}
                      </span>
                    ))}
                  </div>
                )}
                {extraLines.length > 0 && (
                  <Table<DetailLine>
                    rowKey="position" size="middle" columns={extraColumns} dataSource={extraLines}
                    pagination={false} loading={act.isPending} scroll={{ x: 760 }}
                    style={{ borderTop: '1px solid #E3E6EB' }}
                    summary={() => totalRow(4, true)}
                  />
                )}
              </>
            ) : (
              <div className="muted" style={{ padding: 16 }}>
                Chưa có đơn gốc. Chọn đơn gốc ở cột bên phải{editable && <>, hoặc <a onClick={() => saveItems([])}>tự nhập món</a></>}.
              </div>
            )}
          </section>
        </div>

        <aside style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <section className="panel panel-pad" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <h2>{isCash ? 'Đơn gốc có tiền mặt khớp số tiền' : 'Đơn gốc khớp số tiền'}</h2>
            {isCash && <span className="small muted">Giờ bán tiền mặt ghi tay nên tool không tự chọn: bấm chọn đơn đúng, hoặc tự nhập món nếu đơn chưa có trên bachoavanlieu.</span>}
            {x.candidates.length === 0 && (
              <span className="muted">{isCash ? 'Không có đơn bachoavanlieu nào trong ngày có phần tiền mặt bằng số tiền này.'
                : 'Không có đơn gốc nào cùng số tiền chuyển khoản trong ngày.'}</span>
            )}
            {x.candidates.map((c) => {
              const on = c.id === x.source_order_id
              const off = !!c.used_by?.locked
              return (
                <div key={c.id} className={`cand ${on ? 'on' : ''} ${off ? 'off' : ''}`} onClick={() => pickSource(c)}
                  role="radio" aria-checked={on} tabIndex={0}
                  onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && pickSource(c)}>
                  <input type="radio" checked={on} readOnly disabled={off || !editable} />
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
                    <strong>{c.code}</strong>
                    <span className="small muted">
                      {vnTime(c.created_on_utc)} · {isCash ? `TM ${vnd(c.total - c.transfer_amount)}` : `CK ${vnd(c.transfer_amount)}`} · {c.lines} món
                      {!c.linker_candidate && !isCash && ' · ngoài khung giờ'}
                    </span>
                    <span className="small muted" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {c.preview.join(', ')}
                    </span>
                    {c.return_status !== 'unreturned' && <span className="small bad">Đơn đã trả hàng</span>}
                    {c.used_by && (
                      <span className={`small ${off ? 'bad' : 'warn'}`}>
                        {off ? 'Đã dùng cho dòng khác (' + (STATUS[c.used_by.status]?.label ?? '') + ')' : 'Đang gán cho dòng khác'}
                      </span>
                    )}
                  </div>
                </div>
              )
            })}
            {!isCash && <span className="small muted">Tool chọn đơn có giờ gần nhất. Đổi đơn khác sẽ tải lại danh sách món và bỏ các sửa đổi cũ.</span>}
          </section>

          <section className="panel panel-pad">
            <div className="sumrow"><span>Số tiền sao kê</span><strong className="num">{vnd(x.statement.amount)}</strong></div>
            <div className="sumrow"><span>Tổng đơn vanlieu165</span><strong className="num">{vnd(x.total)}</strong></div>
            <div className="sumrow"><span>Chênh lệch</span>
              <strong className={`num ${x.diff === 0 ? 'ok' : 'bad'}`}>{x.diff > 0 ? '+' : ''}{vnd(x.diff)}</strong></div>
            <p className="small muted">Nút Duyệt và Tạo đơn chỉ bật khi tổng khớp, không còn món chưa ghép, món loại trừ hay thiếu tồn.</p>
            {x.can_edit && !x.can_approve && x.reasons.length > 0 && (
              <p className="small bad" style={{ marginTop: 0 }}>
                Chưa duyệt/tạo được vì: {x.reasons.map((r) => r.label).join('; ')}.
                {x.reasons.some((r) => r.code === 'source_returned') && ' Bấm "Tự động điền" để bỏ đơn gốc này và điền món mới.'}
              </p>
            )}
            {x.edited_by && <p className="small muted">Sửa lần cuối: {x.edited_by}, {vnDateTime(x.edited_at)}</p>}
            {x.approved_by && <p className="small muted">Duyệt: {x.approved_by}, {vnDateTime(x.approved_at)}</p>}
            <div className="row" style={{ justifyContent: 'flex-end' }}>
              {x.can_edit && x.edited && (
                <Button disabled={act.isPending} onClick={() => run(() => api.post(`/api/queue/${x.id}/reset`))}>Bỏ mọi sửa đổi</Button>
              )}
              {(x.can_edit || x.status === 'approved' || x.status === 'error') && (
                <Button disabled={act.isPending} onClick={() => setSkipOpen(true)}>Bỏ qua dòng này</Button>
              )}
              {x.status === 'skipped' && (
                <Button onClick={() => run(() => api.post(`/api/queue/${x.id}/unskip`))}>Khôi phục</Button>
              )}
              {x.status === 'approved' ? (
                <Button onClick={() => run(() => api.post(`/api/queue/${x.id}/unapprove`))}>Bỏ duyệt</Button>
              ) : (
                x.can_edit && (
                  <Button size="large" disabled={!x.can_approve || act.isPending}
                    onClick={() => run(() => api.post(`/api/queue/${x.id}/approve`))}>
                    Duyệt
                  </Button>
                )
              )}
              {(x.can_edit || canCreate) && (
                <Button type="primary" size="large" disabled={!canCreate || act.isPending} onClick={startCreate}>
                  Tạo đơn
                </Button>
              )}
            </div>
          </section>
        </aside>
      </div>

      <AddProductModal
        open={adding}
        onClose={() => setAdding(false)}
        onPick={(p) => {
          setAdding(false)
          if (x.manual) saveItems([...items, { target_id: p.id, quantity: '1', price: null }])
          else saveExtra([...x.extra_items, { target_id: p.id, quantity: '1', price: null }])
        }}
      />
      <PickProductModal
        line={picking}
        onClose={() => setPicking(null)}
        onPick={(p) => {
          const l = picking!
          setPicking(null)
          run(() => api.patch(`/api/queue/${x.id}/lines/${l.position}`, { target_variant_id: p.id }))
        }}
      />
      <Modal
        open={skipOpen}
        title="Bỏ qua dòng sao kê này?"
        okText="Bỏ qua"
        cancelText="Thôi"
        onCancel={() => setSkipOpen(false)}
        onOk={() => {
          setSkipOpen(false)
          run(() => api.post(`/api/queue/${x.id}/skip`, { note: skipNote }))
        }}
      >
        <p className="muted">Dòng bị bỏ qua sẽ không được tạo đơn. Có thể khôi phục lại sau.</p>
        <Input.TextArea rows={3} placeholder="Ghi chú lý do (không bắt buộc)" value={skipNote}
          onChange={(e) => setSkipNote(e.target.value)} />
      </Modal>
    </main>
  )
}
