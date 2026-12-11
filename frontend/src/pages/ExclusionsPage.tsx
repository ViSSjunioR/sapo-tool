import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Input, Modal, Popconfirm, Spin, Table, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useEffect, useState } from 'react'
import { api, type ExclusionItem, type Exclusions } from '../api'
import { vnDateTime } from '../format'
import { ProductList } from './DetailPage'

/** Products never used in a created order (decisions #30). The master Google Sheet is
 * the source of truth: every change here is written there first. */
export default function ExclusionsPage() {
  const qc = useQueryClient()
  const { message } = App.useApp()
  const list = useQuery({ queryKey: ['exclusions'], queryFn: () => api.get<Exclusions>('/api/exclusions') })
  const [adding, setAdding] = useState(false)
  const [query, setQuery] = useState('')
  const [reason, setReason] = useState('')
  const [filter, setFilter] = useState('')
  useEffect(() => {
    if (adding) {
      setQuery('')
      setReason('')
    }
  }, [adding])

  const act = useMutation({
    mutationFn: (fn: () => Promise<Exclusions>) => fn(),
    onSuccess: (data) => {
      qc.setQueryData(['exclusions'], data)
      qc.invalidateQueries({ queryKey: ['day'] })
      qc.invalidateQueries({ queryKey: ['queue'] })
    },
    onError: (e) => message.error((e as Error).message),
  })

  if (list.isLoading) return <main className="page"><Spin /></main>
  if (list.isError || !list.data)
    return <main className="page"><Alert type="error" showIcon title={(list.error as Error)?.message ?? 'Không tải được.'} /></main>
  const x = list.data
  const f = filter.trim().toLowerCase()
  const rows = f ? x.items.filter((i) => `${i.name} ${i.unit ?? ''} ${i.sku ?? ''} ${i.reason ?? ''}`.toLowerCase().includes(f)) : x.items

  const columns: ColumnsType<ExclusionItem> = [
    { title: 'Dòng', dataIndex: 'row', width: 64, align: 'right', render: (v) => <span className="num muted">{v}</span> },
    {
      title: 'Tên sản phẩm', key: 'name',
      render: (_, i) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <span>{i.name}</span>
          {i.matches.length === 0 ? (
            <span className="small warn">Không thấy sản phẩm cùng tên + đơn vị trong danh mục vanlieu165</span>
          ) : (
            <span className="small muted">
              khớp {i.matches.length} sản phẩm · tồn {i.matches.map((m) => m.stock.toLocaleString('vi-VN')).join(', ')}
            </span>
          )}
        </div>
      ),
    },
    { title: 'Đơn vị', dataIndex: 'unit', width: 90, render: (v) => v ?? <span className="muted">—</span> },
    { title: 'SKU', dataIndex: 'sku', width: 120, render: (v) => v ?? <span className="muted">—</span> },
    { title: 'Lý do', dataIndex: 'reason', render: (v) => v ?? <span className="muted">—</span> },
    { title: 'Người thêm', dataIndex: 'added_by', width: 110, render: (v) => v ?? <span className="muted">—</span> },
    { title: 'Ngày thêm', dataIndex: 'added_on', width: 110, render: (v) => v ?? <span className="muted">—</span> },
    {
      title: '', key: 'del', width: 70,
      render: (_, i) => (
        <Popconfirm title={`Bỏ "${i.name}" khỏi danh sách loại trừ?`} description="Dòng này sẽ bị xóa khỏi Google Sheet."
          okText="Xóa" cancelText="Thôi" onConfirm={() => act.mutate(() => api.del(`/api/exclusions/${i.id}`))}>
          <a className="bad">Xóa</a>
        </Popconfirm>
      ),
    },
  ]

  return (
    <main className="page">
      <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <h1 style={{ margin: 0, fontSize: 20 }}>Danh sách loại trừ</h1>
          <span className="small muted">
            Sản phẩm vanlieu165 không bao giờ được đưa vào đơn tạo ra. Phân biệt theo <strong>tên + đơn vị</strong> (cùng tên khác
            đơn vị là sản phẩm khác). Nguồn chính: <a href={x.sheet_link} target="_blank" rel="noreferrer">Google Sheet</a>,
            tab "{x.tab}". Đọc lần cuối: {x.read_at ? vnDateTime(x.read_at) : 'chưa đọc'}.
          </span>
        </div>
        <span className="row" style={{ gap: 8 }}>
          <Button loading={act.isPending} onClick={() => act.mutate(() => api.post('/api/exclusions/sync'))}>Đọc lại từ sheet</Button>
          <Button type="primary" onClick={() => setAdding(true)}>+ Thêm sản phẩm</Button>
        </span>
      </div>

      {x.problems.length > 0 && (
        <Alert type="warning" showIcon title="Một số dòng trên sheet cần sửa"
          description={<ul style={{ margin: 0, paddingLeft: 18 }}>{x.problems.map((p) => <li key={p}>{p}</li>)}</ul>} />
      )}

      <section className="panel">
        <div className="panel-head" style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <h2>{x.items.length} sản phẩm <Tag>{x.items.reduce((a, i) => a + i.matches.length, 0)} khớp danh mục</Tag></h2>
          <Input.Search allowClear placeholder="Lọc theo tên, đơn vị, SKU, lý do" style={{ width: 320 }}
            value={filter} onChange={(e) => setFilter(e.target.value)} />
        </div>
        <Table<ExclusionItem> rowKey="id" size="middle" columns={columns} dataSource={rows} loading={act.isPending}
          pagination={{ pageSize: 50, hideOnSinglePage: true }}
          locale={{ emptyText: 'Chưa có sản phẩm nào. Bấm "+ Thêm sản phẩm", hoặc ghi vào sheet rồi bấm "Đọc lại từ sheet".' }} />
      </section>

      <Modal open={adding} title="Thêm sản phẩm vào danh sách loại trừ" onCancel={() => setAdding(false)} footer={null}
        width={720} destroyOnHidden>
        <Input placeholder="Lý do (không bắt buộc)" value={reason} onChange={(e) => setReason(e.target.value)}
          style={{ marginBottom: 8 }} />
        <Input.Search autoFocus allowClear placeholder="Gõ tên sản phẩm vanlieu165 để tìm" value={query}
          onChange={(e) => setQuery(e.target.value)} style={{ marginBottom: 8 }} />
        <div style={{ border: '1px solid #E3E6EB', borderRadius: 8 }}>
          {query.trim() ? (
            <ProductList name="" unit={null} price={0} query={query} selected={null}
              onPick={(p) => {
                setAdding(false)
                act.mutate(() => api.post('/api/exclusions', { target_id: p.id, reason }), {
                  onSuccess: () => message.success(`Đã thêm "${p.name}" (${p.unit ?? 'không đơn vị'}) vào sheet loại trừ.`),
                })
              }} />
          ) : (
            <div className="muted" style={{ padding: 16 }}>Gõ tên sản phẩm để tìm. Bấm vào sản phẩm để thêm (ghi thẳng vào Google Sheet).</div>
          )}
        </div>
      </Modal>
    </main>
  )
}
