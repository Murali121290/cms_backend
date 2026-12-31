import { useState } from 'react'
import { Plus, X } from 'lucide-react'
import { inputsApi } from '@/api/inputs'
import { chaptersApi } from '@/api/chapters'
import { batchLabel } from '@/utils/batchLabel'
import { ART_PART_OPTIONS, artLabel, artPartInput, cleanArtNo } from '@/utils/artLabels'
import { toast } from '@/store/useToastStore'

export type PathTrack = 'manuscript' | 'art' | 'design' | 'cover'

interface ArtRow { part: string; no: string; art: string; path: string }

interface Props {
  projectId: number
  track: PathTrack
  /** Locked (or chosen) workflow of the track; saved as the track workflow when the track has none yet. */
  workflowName?: string
  /** Next manuscript batch number (stored), for the label "Batch N". */
  nextBatchNo?: number
  defaultDue?: string
  onCancel: () => void
  /** Manuscript: batch sent. Art / Design: chapters created — the caller opens Planning on that track. */
  onDone: (result: { track: PathTrack; redirect?: string }) => void
}

const INPUT = 'w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40'

function apiError(err: unknown, fallback: string): string {
  const d = (err as { response?: { data?: { detail?: unknown; message?: unknown } } })?.response?.data
  const msg = d?.detail ?? d?.message
  return typeof msg === 'string' ? msg : fallback
}

const nextNo = (rows: ArtRow[]) => {
  const prev = rows[rows.length - 1]
  if (prev && prev.part !== 'CH') return ''
  const last = Number(prev?.no || 0)
  return Number.isFinite(last) ? String(last + 1).padStart(2, '0') : ''
}

/** New chapters whose files are at a path: Manuscript → next batch to the MA team; Art → chapter · art count ·
 *  path rows; Design → item + path. The system never reads the path — it is shown to the team with Copy. */
export function NewChaptersByPath({ projectId, track, workflowName, nextBatchNo, onCancel, onDone }: Props) {
  const [path, setPath] = useState('')
  const [note, setNote] = useState('')
  const [title, setTitle] = useState('')
  const [rows, setRows] = useState<ArtRow[]>([{ part: 'CH', no: '', art: '', path: '' }])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const patch = (i: number, p: Partial<ArtRow>) => setRows(rs => rs.map((r, j) => (j === i ? { ...r, ...p } : r)))
  const artMissing = rows.filter(r => !r.path.trim()).length
  const artTotal = rows.reduce((a, r) => a + (Number(r.art) || 0), 0)
  const ready = track === 'art'
    ? rows.length > 0 && rows.every(r => artLabel(r.part, r.no) && r.path.trim() && r.art.trim() !== '' && Number(r.art) >= 0)
    : path.trim().length > 0
  const batchName = batchLabel(nextBatchNo ?? 2)

  async function submit() {
    if (!ready) return
    setBusy(true); setError('')
    try {
      if (track === 'manuscript') {
        const res = await inputsApi.sendToMa(projectId, { path: path.trim(), note: note.trim() || undefined })
        toast.success(`${batchLabel(res.batch_no)} sent to the MA team`)
        onDone({ track })
      } else {
        const res = await chaptersApi.createFromPath(projectId, track === 'art'
          ? { track, workflow_name: workflowName, note: note.trim() || undefined,
              rows: rows.map(r => ({ part: r.part, no: r.no.trim(), art: Number(r.art) || 0, path: r.path.trim() })) }
          : { track, workflow_name: workflowName, title: title.trim() || undefined, path: path.trim(), note: note.trim() || undefined })
        toast.success(track === 'art' ? `${res.created.length} Art chapter(s) added — plan them now`
          : `${track === 'cover' ? 'Cover' : 'Design'} item added — plan it now`)
        onDone({ track, redirect: res.redirect })
      }
    } catch (err) {
      setError(apiError(err, 'Could not save — nothing was changed.'))
    } finally { setBusy(false) }
  }

  return (
    <div className="space-y-3" data-testid={`path-form-${track}`}>
      {track === 'manuscript' && (
        <div className="rounded-lg border border-border bg-surface p-2.5 text-xs">
          <b>{batchName}</b> <span className="text-muted">goes to the Manuscript Analysis team. They copy the files from the path into the batch folder, then the chapters appear for planning.</span>
        </div>
      )}

      {(track === 'design' || track === 'cover') && (
        <label className="block text-xs font-medium text-muted">{track === 'cover' ? 'Cover item' : 'Design item'}
          <input className={`${INPUT} mt-1`} value={title} onChange={e => setTitle(e.target.value)} placeholder={track === 'cover' ? 'e.g. Front cover' : 'e.g. Revised cover'} aria-label={track === 'cover' ? 'Cover item' : 'Design item'} />
        </label>
      )}

      {track === 'art' ? (
        <div>
          <label className="block text-xs font-medium text-muted mb-1">Art chapters — part · no / letter · art count · path (Book 00 - Art, FM - Art, Ch 04 - Art, App A - Art, BM - Art)</label>
          <table className="w-full text-xs">
            <thead><tr className="text-muted text-left"><th className="py-1 w-36">Part</th><th className="py-1 w-20">No / Letter</th><th className="py-1 w-24">Art count</th><th className="py-1">Path to this chapter's art</th><th /></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  <td className="pr-1 py-0.5">
                    <select className={INPUT} value={r.part} aria-label={`Art part ${i + 1}`} onChange={e => patch(i, { part: e.target.value, no: '' })}>
                      {ART_PART_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select>
                  </td>
                  <td className="pr-1 py-0.5 whitespace-nowrap">
                    {artPartInput(r.part)
                      ? <input className={INPUT} value={r.no} placeholder={artPartInput(r.part) === 'letter' ? 'A' : '04'} aria-label={`Art chapter ${i + 1}`} onChange={e => patch(i, { no: cleanArtNo(r.part, e.target.value) })} />
                      : <span className="text-muted">—</span>}
                    <span className="block text-[10px] text-muted">{artLabel(r.part, r.no)}</span>
                  </td>
                  <td className="pr-1 py-0.5"><input className={INPUT} type="number" min={0} value={r.art} placeholder="12" aria-label={`Art count ${i + 1}`} onChange={e => patch(i, { art: e.target.value })} /></td>
                  <td className="pr-1 py-0.5"><input className={`${INPUT} font-mono`} value={r.path} placeholder="\\server\share\Art\CH04" aria-label={`Art path ${i + 1}`} onChange={e => patch(i, { path: e.target.value })} /></td>
                  <td>{rows.length > 1 && <button type="button" aria-label={`Remove row ${i + 1}`} className="p-1 text-muted hover:text-danger" onClick={() => setRows(rs => rs.filter((_, j) => j !== i))}><X size={13} /></button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex flex-wrap items-center gap-2 mt-1.5 text-[11px]">
            <button type="button" className="inline-flex items-center gap-1 text-primary hover:underline" onClick={() => setRows(rs => [...rs, { part: 'CH', no: nextNo(rs), art: '', path: rs[rs.length - 1]?.path || '' }])}><Plus size={11} /> Row</button>
            <button type="button" className="text-primary hover:underline" onClick={() => setRows(rs => rs.map(r => ({ ...r, path: r.path || rs[0]?.path || '' })))}>Fill path down</button>
            <span className="text-muted">{rows.length} chapter{rows.length === 1 ? '' : 's'} · {artTotal} art{artMissing ? <b className="text-danger"> · {artMissing} without a path</b> : null}</span>
          </div>
          <p className="text-[11px] text-muted mt-1">The art count drives the Art Processing days. The Book Map uploaded count goes up as the art team uploads.</p>
        </div>
      ) : (
        <label className="block text-xs font-medium text-muted">{track === 'manuscript' ? 'Path to the new chapters' : track === 'cover' ? 'Path to the cover files' : 'Path to the design files'}
          <input className={`${INPUT} mt-1 font-mono`} value={path} onChange={e => setPath(e.target.value)} placeholder="\\server\share\project\incoming" aria-label="Path" />
          <span className="block text-[11px] font-normal mt-0.5">Shown to the team with a Copy button. The system never reads the share.</span>
        </label>
      )}

      <div className={`grid gap-3 ${track === 'manuscript' ? 'grid-cols-1 sm:grid-cols-[1fr_170px]' : 'grid-cols-1'}`}>
        <label className="block text-xs font-medium text-muted">{track === 'manuscript' ? 'Note for the MA team' : 'Note'}
          <input className={`${INPUT} mt-1`} value={note} onChange={e => setNote(e.target.value)} aria-label="Note" />
        </label>
        {track === 'manuscript' && (
          <div className="block text-xs font-medium text-muted" data-testid="ma-due-fixed">MA due
            <div className="mt-1 px-2.5 py-1.5 rounded-lg border border-border bg-surface/60 text-xs font-normal"><span className="font-semibold text-text">2 working days</span> <span className="text-muted">(fixed)</span></div>
          </div>
        )}
      </div>

      {error && <p className="text-xs text-danger" role="alert">{error}</p>}
      <div className="flex justify-end gap-3 pt-1">
        <button type="button" onClick={onCancel} disabled={busy} className="px-4 py-2 text-sm font-medium text-text bg-background border border-border rounded-lg hover:bg-surface disabled:opacity-50">Cancel</button>
        <button type="button" onClick={submit} disabled={!ready || busy} className="px-4 py-2 text-sm font-medium text-white bg-primary rounded-lg hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed">
          {busy ? 'Saving…' : track === 'manuscript' ? `Send ${batchName} to MA team` : track === 'art' ? 'Create Art chapters' : 'Save path'}
        </button>
      </div>
    </div>
  )
}
