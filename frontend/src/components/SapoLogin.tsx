import { useMutation, useQuery } from '@tanstack/react-query'
import { Button } from 'antd'
import { api, type Job } from '../api'

type LoginState = { state: 'none' | 'open' | 'closed' | 'failed' }

/** The job stopped because the Sapo session ended. */
export function sessionExpired(job: Job | null | undefined): boolean {
  if (!job) return false
  if (job.details?.session_expired) return true
  return /hết phiên/i.test(job.message ?? '')
}

/** "Đăng nhập Sapo": opens the tool's Chrome window on the machine running the app. */
export function SapoLoginButton(props: { retryLabel?: string }) {
  const status = useQuery({
    queryKey: ['sapo-login'],
    queryFn: () => api.get<LoginState>('/api/sapo/login'),
    refetchInterval: (q) => (q.state.data?.state === 'open' ? 2000 : false),
  })
  const open = useMutation({
    mutationFn: () => api.post<LoginState>('/api/sapo/login'),
    onSuccess: () => status.refetch(),
  })
  const state = open.isPending ? 'opening' : status.data?.state ?? 'none'
  const failed = open.data?.state === 'failed' && state !== 'open'
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6, alignItems: 'flex-start' }}>
      <Button type="primary" loading={state === 'opening'} disabled={state === 'open'} onClick={() => open.mutate()}>
        {state === 'open' ? 'Đang mở cửa sổ đăng nhập…' : 'Đăng nhập Sapo'}
      </Button>
      {state === 'open' && (
        <span>
          Cửa sổ Chrome đã mở <strong>trên máy chạy app</strong>. Đăng nhập <strong>cả 2 cửa hàng</strong> (bachoavanlieu và
          vanlieu165), rồi <strong>đóng hẳn cửa sổ Chrome đó</strong> để lưu phiên.
        </span>
      )}
      {state === 'closed' && !failed && (
        <span className="ok">Đã đóng cửa sổ đăng nhập. Bấm lại {props.retryLabel ?? 'nút vừa chạy'} để thử lại.</span>
      )}
      {failed && (
        <span className="bad">Chrome đóng ngay: có một cửa sổ Chrome của tool đang mở sẵn. Đóng cửa sổ đó rồi bấm lại.</span>
      )}
      {open.isError && <span className="bad">{(open.error as Error).message}</span>}
    </div>
  )
}
