import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { CircleCheckIcon, CircleXIcon, TriangleAlertIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from './button'
import { Toaster } from './sonner'

type NoticeKind = 'success' | 'error' | 'warning'
type Notice = { id: number; kind: NoticeKind; message: string }
type PublishNotice = (kind: NoticeKind, message: string) => void

const NoticeContext = createContext<{
  publish: PublishNotice
  registerModal: (node: HTMLElement) => () => void
} | null>(null)

const noticeIcons = {
  success: CircleCheckIcon,
  error: CircleXIcon,
  warning: TriangleAlertIcon,
}

export function ActionNoticeProvider({ children }: { children: ReactNode }) {
  const [notices, setNotices] = useState<Notice[]>([])
  const lastNoticeId = useRef(0)
  const [modals, setModals] = useState<HTMLElement[]>([])
  const [host] = useState(() => {
    const node = document.createElement('div')
    node.className = 'action-notice-host'
    return node
  })
  const destination = modals.at(-1) ?? document.body

  useLayoutEffect(() => {
    destination.append(host)
    return () => host.remove()
  }, [destination, host])

  const value = useMemo(() => ({
    publish: (kind: NoticeKind, message: string) => {
      const notice = { id: ++lastNoticeId.current, kind, message }
      setNotices(queue => [...queue, notice])
    },
    registerModal: (node: HTMLElement) => {
      setModals(current => [...current, node])
      return () => setModals(current => current.filter(modal => modal !== node))
    },
  }), [])

  const notice = notices[0]
  const close = useCallback(() => {
    setNotices(queue => queue[0] === notice ? queue.slice(1) : queue)
  }, [notice])

  useEffect(() => {
    if (!notice) return
    const id = toast.custom(() => <NoticeCard notice={notice} close={close} />, {
      duration: Infinity,
      dismissible: false,
    })
    return () => { toast.dismiss(id) }
  }, [notice, close])

  return <NoticeContext.Provider value={value}>
    {children}
    {createPortal(<Toaster key={notice?.id} />, host)}
  </NoticeContext.Provider>
}

function NoticeCard({ notice, close }: { notice: Notice; close: () => void }) {
  const Icon = noticeIcons[notice.kind]

  useEffect(() => {
    const timeout = window.setTimeout(close, 5000)
    return () => window.clearTimeout(timeout)
  }, [close])

  return <div className="action-notice">
    <div className="flex items-start gap-2">
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{notice.message}</span>
    </div>
    <Button className="self-end" type="button" size="sm" variant="outline" onClick={close}>Прочитано</Button>
  </div>
}

export function isActionNoticeTarget(target: EventTarget | null) {
  return target instanceof Element && target.closest('.action-notice-host') !== null
}

export function useActionNotice() {
  const context = useContext(NoticeContext)
  if (!context) throw new Error('useActionNotice должен использоваться внутри ActionNoticeProvider')
  return context.publish
}

// A notice must be inside the active modal for Radix's pointer and focus handling.
export function ActionNoticeModalSlot() {
  const register = useContext(NoticeContext)?.registerModal
  const setNode = useCallback((node: HTMLDivElement | null) => {
    if (node && register) return register(node)
  }, [register])

  return register ? <div ref={setNode} className="contents" /> : null
}
