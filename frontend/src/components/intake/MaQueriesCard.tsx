import { useCallback, useEffect, useMemo, useState } from 'react'
import { HelpCircle, Plus, Send, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { inputsApi, type MaQueriesPayload } from '@/api/inputs'
import { projectFormsApi } from '@/api/projectForms'
import { getApiErrorMessage } from '@/api/client'
import { toast } from '@/store/useToastStore'
import { Button } from '@/components/ui/Button'

/** Common MA findings: one click fills the new-query row. `to` picks the first To row matching it (else PM). */
export const MA_QUICK_ADD: { title: string; category: string; to: RegExp | 'PM'; location: string; text: string }[] = [
  { title: 'Figure cited but not supplied', category: 'Missing figure', to: 'PM', location: 'Fig ',
    text: 'Figure is cited in the text but no file was supplied. Please send it or confirm it is to be dropped.' },
  { title: 'Chapter / file missing', category: 'Missing file', to: 'PM', location: '',
    text: 'The PO lists this file but it was not in the inputs. Please send it or confirm it follows later.' },
  { title: 'Permission needed', category: 'Figure permission', to: 'PM', location: 'Fig ',
    text: 'Third-party figure with no permission line. Please confirm permission is cleared.' },
  { title: 'References incomplete', category: 'Style', to: /language|copy\s*edit|editing/i, location: 'References',
    text: 'Reference list mixes styles and several entries have no year. Please follow the house style when editing.' },
  { title: 'Numbering gap', category: 'Numbering', to: 'PM', location: '',
    text: 'Numbering jumps (e.g. Table 2.3 → 2.5). Please confirm whether an item is missing.' },
  { title: 'Index terms file empty', category: 'Missing file', to: 'PM', location: 'Keywords',
    text: 'The Keywords file has no terms. Will the author supply index terms, or should the indexer pick them?' },
  { title: 'Low-res art', category: 'Missing figure', to: /\bart\b/i, location: 'Fig ',
    text: 'Art is below 300 dpi. Please assess for redraw.' },
]

interface Draft { chapter: string; category: string; location: string; text: string; to: string }

interface Props {
  projectId: number
  batch?: number
  /** MA already completed: new queries go to the PM with "Send new queries to PM". */
  isDone: boolean
  locked?: boolean
  noQueries: boolean
  onNoQueriesChange: (v: boolean) => void
  /** Queries not mailed yet (they go with Complete & notify PM). */
  onUnmailedChange?: (n: number) => void
  /** Bumped by the page after Complete, to reload the mailed flags. */
  reloadKey?: number
}

export function MaQueriesCard({ projectId, batch, isDone, locked, noQueries, onNoQueriesChange, onUnmailedChange, reloadKey }: Props) {
  const [data, setData] = useState<MaQueriesPayload | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setData(await inputsApi.maQueries(projectId, batch))
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not load the MA queries'))
    }
  }, [projectId, batch])
  useEffect(() => { void load() }, [load, reloadKey])

  const unmailed = useMemo(() => (data?.queries ?? []).filter(q => !q.mailed), [data])
  useEffect(() => { onUnmailedChange?.(unmailed.length) }, [unmailed.length, onUnmailedChange])

  const chapters = data?.chapters ?? []
  const toOptions = (chapter: string) => chapters.find(c => c.chapter === chapter)?.to ?? []

  function startDraft(q?: (typeof MA_QUICK_ADD)[number]) {
    const ch = chapters.find(c => c.track === 'manuscript') ?? chapters[0]
    if (!ch) {
      toast.error('Create the chapters first: a query belongs to a chapter.')
      return
    }
    const opts = ch.to
    let to = opts.find(o => o.key === 'PM')?.key ?? opts[0]?.key ?? 'PM'
    if (q && q.to !== 'PM') {
      const rx = q.to
      to = opts.find(o => rx.test(o.label) || rx.test(o.key))?.key ?? to
    }
    setDraft({ chapter: ch.chapter, category: q?.category ?? 'Other', location: q?.location ?? '', text: q?.text ?? '', to })
    onNoQueriesChange(false)
  }

  async function save() {
    if (!draft || !data) return
    if (!draft.text.trim()) {
      toast.error('Type the query.')
      return
    }
    setBusy(true)
    try {
      await projectFormsApi.raiseQuery(data.project_code, {
        chapter: draft.chapter, from_stage: data.from_stage, to_stage: draft.to, text: draft.text.trim(),
        location: draft.location.trim() || undefined, category: draft.category || null,
      })
      setDraft(null)
      await load()
      toast.success(draft.to === 'PM' ? 'Query added: in the PM inbox' : 'Query added for the later team')
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not add the query'))
    } finally {
      setBusy(false)
    }
  }

  async function remove(id: number) {
    setBusy(true)
    try {
      await projectFormsApi.deleteQuery(id)
      await load()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not remove the query'))
    } finally {
      setBusy(false)
    }
  }

  async function sendNew() {
    setBusy(true)
    try {
      const res = await inputsApi.sendMaQueries(projectId, batch)
      toast.success(`Sent ${res.sent} new quer${res.sent === 1 ? 'y' : 'ies'} to the PM`)
      await load()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not send the queries'))
    } finally {
      setBusy(false)
    }
  }

  const all = data?.queries ?? []
  const nPm = all.filter(q => q.to_stage === 'PM').length
  const cell = 'px-2 py-1.5 align-top border-b border-border'
  const input = 'w-full text-xs border border-border rounded-md px-2 py-1 bg-card'

  return (
    <div className="bg-card border border-border rounded-2xl shadow-sm overflow-hidden" data-testid="ma-queries">
      <div className="px-5 py-3.5 border-b border-border flex flex-wrap items-start justify-between gap-2 bg-surface/40">
        <div className="max-w-3xl">
          <div className="flex items-center gap-2 text-xs font-semibold text-text">
            <HelpCircle size={14} className="text-primary" />
            ③ Queries from Manuscript Analysis
            {data && <span className="text-[11px] font-normal text-muted">· From {data.from_label}</span>}
          </div>
          <p className="text-[11px] text-muted mt-0.5">
            What you found while analysing: missing files, figures cited but not supplied, permissions, reference style,
            numbering gaps. <b>To PM</b> = the customer must answer (sent with the MA mail). <b>To a later team</b> = a note
            for that team, shown in their popup when they start the chapter.
          </p>
        </div>
        {data && (
          <Link to={`/projects/${projectId}/forms`} className="text-[11px] text-primary hover:underline">Open full Query Form ↗</Link>
        )}
      </div>

      <div className="px-5 py-3 space-y-2">
        {data && chapters.length === 0 && (
          <div className="text-[11px] rounded-lg border border-amber-200 bg-amber-50 text-amber-800 px-3 py-2" data-testid="ma-queries-no-chapters">
            Create the chapters first (Step ②): a query belongs to a chapter. You can still tick “No queries for this batch”.
          </div>
        )}
        {!locked && chapters.length > 0 && (
          <div>
            <div className="text-[11px] font-semibold text-text mb-1">Quick add <span className="font-normal text-muted">(common MA findings, click to fill a row)</span></div>
            <div className="flex flex-wrap gap-1.5">
              {MA_QUICK_ADD.map(q => (
                <button key={q.title} type="button" onClick={() => startDraft(q)} disabled={busy}
                  className="text-[11px] px-2.5 py-0.5 rounded-full border border-border hover:border-primary hover:text-primary">
                  + {q.title}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-muted uppercase text-[10px] tracking-wider">
              <tr>
                <th className="text-left px-2 py-1.5 w-12">Q#</th>
                <th className="text-left px-2 py-1.5 w-40">Chapter</th>
                <th className="text-left px-2 py-1.5 w-36">Category</th>
                <th className="text-left px-2 py-1.5 w-28">Location</th>
                <th className="text-left px-2 py-1.5">Query</th>
                <th className="text-left px-2 py-1.5 w-48">To</th>
                <th className="w-8" />
              </tr>
            </thead>
            <tbody>
              {all.map(q => (
                <tr key={q.id}>
                  <td className={cell}><b>{q.q_label}</b>{!q.mailed && isDone && <div className="text-[10px] text-violet-700">not sent yet</div>}</td>
                  <td className={cell}>{q.label}</td>
                  <td className={cell}>{q.category || '—'}</td>
                  <td className={cell}>{q.location || '—'}</td>
                  <td className={cell}>{q.text}</td>
                  <td className={cell}>
                    <span className="font-medium">{q.to_label || q.to_stage}</span>
                    <div className="text-[10px] text-muted">{q.to_stage === 'PM' ? 'PM inbox → customer' : 'shown when that team starts'}</div>
                  </td>
                  <td className={cell}>
                    {!q.mailed && !locked && (
                      <button type="button" title="Remove" onClick={() => void remove(q.id)} disabled={busy}
                        className="text-muted hover:text-red-600"><Trash2 size={13} /></button>
                    )}
                  </td>
                </tr>
              ))}
              {draft && (
                <tr className="bg-amber-50/50" data-testid="ma-query-draft">
                  <td className={cell}><span className="text-muted">new</span></td>
                  <td className={cell}>
                    <select className={input} value={draft.chapter} aria-label="Chapter"
                      onChange={e => {
                        const ch = e.target.value
                        const opts = toOptions(ch)
                        setDraft(d => d && ({ ...d, chapter: ch, to: opts.some(o => o.key === d.to) ? d.to : (opts[0]?.key ?? 'PM') }))
                      }}>
                      {chapters.map(c => <option key={c.chapter} value={c.chapter}>{c.label}</option>)}
                    </select>
                  </td>
                  <td className={cell}>
                    <select className={input} value={draft.category} aria-label="Category"
                      onChange={e => setDraft(d => d && ({ ...d, category: e.target.value }))}>
                      {(data?.categories ?? []).map(c => <option key={c}>{c}</option>)}
                    </select>
                  </td>
                  <td className={cell}>
                    <input className={input} value={draft.location} placeholder="p. / Fig / file" aria-label="Location"
                      onChange={e => setDraft(d => d && ({ ...d, location: e.target.value }))} />
                  </td>
                  <td className={cell}>
                    <textarea className={input} rows={2} value={draft.text} placeholder="Type the query" aria-label="Query"
                      onChange={e => setDraft(d => d && ({ ...d, text: e.target.value }))} />
                  </td>
                  <td className={cell}>
                    <select className={input} value={draft.to} aria-label="To"
                      onChange={e => setDraft(d => d && ({ ...d, to: e.target.value }))}>
                      {toOptions(draft.chapter).map(o => <option key={o.key} value={o.key}>{o.key === 'PM' ? 'PM — customer must answer' : o.label}</option>)}
                    </select>
                  </td>
                  <td className={cell}>
                    <button type="button" title="Discard" onClick={() => setDraft(null)} className="text-muted hover:text-red-600">✕</button>
                  </td>
                </tr>
              )}
              {!all.length && !draft && (
                <tr><td colSpan={7} className="text-center text-muted py-4 text-[11px]">No queries yet. Use Quick add or “+ Add query”.</td></tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {!locked && chapters.length > 0 && (draft ? (
            <Button size="sm" onClick={() => void save()} disabled={busy}>Save query</Button>
          ) : (
            <Button variant="outline" size="sm" onClick={() => startDraft()} disabled={busy}>
              <Plus size={13} className="mr-1" /> Add query
            </Button>
          ))}
          {all.length > 0 && (
            <span className="text-[11px] text-muted">
              {all.length} quer{all.length === 1 ? 'y' : 'ies'} · {nPm} to PM · {all.length - nPm} to later teams
            </span>
          )}
          <span className="flex-1" />
          {isDone ? (
            unmailed.length > 0 && (
              <Button size="sm" onClick={() => void sendNew()} disabled={busy}>
                <Send size={13} className="mr-1.5" /> Send new queries to PM ({unmailed.length})
              </Button>
            )
          ) : (
            <label className="text-[11px] text-muted flex items-center gap-1.5">
              <input type="checkbox" checked={noQueries} disabled={unmailed.length > 0 || locked}
                onChange={e => onNoQueriesChange(e.target.checked)} />
              No queries for this batch
            </label>
          )}
        </div>
        {isDone && (
          <p className="text-[11px] text-muted">MA is already sent. Queries added now go straight to the PM inbox; “Send new queries to PM” sends the PM a short mail.</p>
        )}
      </div>
    </div>
  )
}
