import { useCallback, useRef, useState, type ReactNode } from 'react'
import { AlertTriangle, Send, Trash2, FileText, CheckCircle2 } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'

type Tone = 'send' | 'approve' | 'danger' | 'invoice' | 'warning'

export interface ConfirmOptions {
  title: string
  message?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  tone?: Tone
}

const TONE: Record<Tone, { icon: typeof Send; ring: string; btn: string }> = {
  send: { icon: Send, ring: 'bg-teal-50 text-teal-700', btn: 'bg-primary hover:opacity-90' },
  approve: { icon: CheckCircle2, ring: 'bg-emerald-50 text-emerald-700', btn: 'bg-emerald-600 hover:bg-emerald-700' },
  invoice: { icon: FileText, ring: 'bg-blue-50 text-blue-700', btn: 'bg-blue-600 hover:bg-blue-700' },
  danger: { icon: Trash2, ring: 'bg-red-50 text-red-600', btn: 'bg-red-600 hover:bg-red-700' },
  warning: { icon: AlertTriangle, ring: 'bg-amber-50 text-amber-700', btn: 'bg-amber-600 hover:bg-amber-700' },
}

/** A neat in-page confirm popup instead of the browser's window.confirm.
 *  const [confirmUi, confirm] = useConfirm();  if (!(await confirm({ title: '…' }))) return;  …  render {confirmUi} */
export function useConfirm(): [ReactNode, (o: ConfirmOptions) => Promise<boolean>] {
  const [opts, setOpts] = useState<ConfirmOptions | null>(null)
  const resolver = useRef<((v: boolean) => void) | null>(null)

  const confirm = useCallback((o: ConfirmOptions) => new Promise<boolean>(res => {
    resolver.current = res
    setOpts(o)
  }), [])

  const close = (v: boolean) => {
    resolver.current?.(v)
    resolver.current = null
    setOpts(null)
  }

  const t = TONE[opts?.tone ?? 'send']
  const Icon = t.icon
  const ui = (
    <Modal isOpen={!!opts} onClose={() => close(false)} size="sm"
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" onClick={() => close(false)} className="px-4 py-2 rounded-md border border-slate-300 bg-white text-sm text-slate-700 hover:bg-slate-50">
            {opts?.cancelLabel ?? 'Cancel'}
          </button>
          <button type="button" autoFocus onClick={() => close(true)} className={`px-4 py-2 rounded-md text-sm font-semibold text-white ${t.btn}`}>
            {opts?.confirmLabel ?? 'Yes'}
          </button>
        </div>
      }>
      {opts && (
        <div className="flex items-start gap-4">
          <div className={`shrink-0 size-11 rounded-full flex items-center justify-center ${t.ring}`}><Icon size={20} /></div>
          <div className="min-w-0 pt-0.5">
            <h3 className="text-base font-semibold text-slate-900 leading-snug">{opts.title}</h3>
            {opts.message && <div className="mt-1.5 text-sm text-slate-600 leading-relaxed">{opts.message}</div>}
          </div>
        </div>
      )}
    </Modal>
  )
  return [ui, confirm]
}
