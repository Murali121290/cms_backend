import { useEffect, useRef, useState } from 'react'
import { useQueries, useQueryClient } from '@tanstack/react-query'

import { projectFormsApi } from '@/api/projectForms'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'

import { WorkPanelModal } from './WorkPanelModal'

export interface MoveCheckItem {
  id: number
  /** Project code or id. */
  project: string | number
  chapter: string
  stageName: string
  /** Display name, e.g. "Chapter 01". */
  title: string
  /** Server requires the mover's acknowledgement (single-person / direct-move stage). */
  requireAck: boolean
  /** Stage the chapter moves to (a new query defaults to that team). */
  nextStage?: string | null
}

interface Props {
  items: MoveCheckItem[]
  onClose: () => void
  /** Called with the chapters that may move (all, or only the ready ones). */
  onContinue: (ids: number[]) => void
}

/**
 * Bulk move, step 1: every chapter's Instructions & queries. Step 2 (the mail draft) opens on Continue.
 * Acknowledging once covers all chapters of a project, so usually one "Open" per project is enough.
 */
export function MoveCheckModal({ items, onClose, onContinue }: Props) {
  const qc = useQueryClient()
  const [openItem, setOpenItem] = useState<MoveCheckItem | null>(null)
  const panels = useQueries({
    queries: items.map(i => ({
      queryKey: ['work-panel', String(i.project), i.chapter, i.stageName, i.nextStage ?? ''],
      queryFn: () => projectFormsApi.workPanel(i.project, i.chapter, i.stageName, i.nextStage),
      staleTime: 0,
    })),
  })
  const loading = panels.some(p => p.isLoading)
  const rows = items.map((it, n) => {
    const d = panels[n]?.data
    const acks = it.requireAck ? d?.gate.pending_acks ?? 0 : 0
    const openQs = d?.gate.open_queries ?? 0
    return { it, d, acks, openQs, error: panels[n]?.isError, ready: Boolean(d) && !acks && !openQs }
  })
  const ready = rows.filter(r => r.ready || r.error).map(r => r.it.id)   // a failed lookup is left to the server's own check
  const blocked = rows.length - ready.length

  // Shown even with nothing to read: the mover may raise a query to the next team. Only when the forms
  // can't be reached at all does it step aside (the server still checks on the move).
  const nothing = !loading && rows.every(r => r.error || !r.d?.form_stage)
  const skipped = useRef(false)
  useEffect(() => {
    if (nothing && !skipped.current) {
      skipped.current = true
      onContinue(items.map(i => i.id))
    }
  }, [nothing, items, onContinue])

  const closePanel = () => {
    setOpenItem(null)
    void qc.invalidateQueries({ queryKey: ['work-panel'] })
  }

  if (loading || nothing) return null
  // One chapter: the full Instructions & queries form, then Continue to the mail draft
  if (items.length === 1) {
    const it = items[0]
    return (
      <WorkPanelModal open onClose={onClose} project={it.project} chapter={it.chapter} stageName={it.stageName}
        requireAck={it.requireAck} nextStage={it.nextStage} continueLabel="Continue to mail draft →" onContinue={() => onContinue([it.id])} />
    )
  }

  return (
    <>
      <Modal isOpen={!openItem} onClose={onClose} size="2xl"
        title={`Instructions & queries · ${items.length} chapter${items.length === 1 ? '' : 's'}`}
        description="Step 1 of 2: check the project instructions and queries for each chapter. The hand-off mail draft comes next."
        footer={
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-muted">
              {loading ? 'Checking…' : blocked ? `${blocked} chapter${blocked === 1 ? '' : 's'} still need attention` : 'All chapters are ready'}
            </span>
            <span className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={onClose}>Cancel</Button>
              {blocked > 0 && ready.length > 0 && (
                <Button variant="outline" onClick={() => onContinue(ready)}>Continue with {ready.length} ready →</Button>
              )}
              <Button onClick={() => onContinue(ready)} disabled={loading || blocked > 0}>Continue to mail draft →</Button>
            </span>
          </div>
        }>
        <div className="max-h-[60vh] overflow-auto rounded-lg border border-border">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="bg-accent text-left text-xs">
                <th className="border border-border px-2 py-1.5">Chapter</th>
                <th className="border border-border px-2 py-1.5">Instructions</th>
                <th className="border border-border px-2 py-1.5">Queries to this stage</th>
                <th className="border border-border px-2 py-1.5">Status</th>
                <th className="border border-border px-2 py-1.5" />
              </tr>
            </thead>
            <tbody>
              {rows.map(({ it, d, acks, openQs, error, ready: ok }) => (
                <tr key={it.id}>
                  <td className="border border-border px-2 py-1.5">
                    <div className="font-semibold">{it.title}</div>
                    <div className="text-xs text-muted">{d?.label ?? it.project} · {it.stageName}</div>
                  </td>
                  <td className="border border-border px-2 py-1.5">
                    {d ? (d.instructions.length ? <>{d.instructions.length}{acks ? <span className="ml-1 font-semibold text-red-600">· {acks} to acknowledge</span> : d.gate.pending_acks ? <span className="ml-1 text-muted">· {d.gate.pending_acks} unread</span> : ' ✓'}</> : '—') : '…'}
                  </td>
                  <td className="border border-border px-2 py-1.5">
                    {d ? (d.incoming.length ? <>{d.incoming.length}{openQs ? <span className="ml-1 font-semibold text-amber-700">· {openQs} open</span> : ' ✓'}</> : '—') : '…'}
                  </td>
                  <td className="border border-border px-2 py-1.5">
                    {error ? <span className="text-xs text-muted">Could not check</span>
                      : !d ? '…'
                      : ok ? <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">Ready</span>
                      : <span className="rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-700">Needs attention</span>}
                  </td>
                  <td className="border border-border px-2 py-1.5 text-right">
                    <Button size="sm" variant={ok ? 'ghost' : 'primary'} onClick={() => setOpenItem(it)} disabled={!d}>{ok ? 'Open / add query' : 'Open'}</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Modal>
      {openItem && (
        <WorkPanelModal open onClose={closePanel} project={openItem.project} chapter={openItem.chapter}
          stageName={openItem.stageName} requireAck={openItem.requireAck} nextStage={openItem.nextStage} closeLabel="← Back to the list" />
      )}
    </>
  )
}
