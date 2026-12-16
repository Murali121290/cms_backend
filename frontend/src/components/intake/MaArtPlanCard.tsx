import { useEffect, useState } from 'react'
import { Palette, Save, X } from 'lucide-react'
import { inputsApi, type MaArtPlan } from '@/api/inputs'
import { getApiErrorMessage } from '@/api/client'
import { toast } from '@/store/useToastStore'
import { Button } from '@/components/ui/Button'
import { useFirstName } from '@/stores/usersStore'
import { ART_PART_OPTIONS, artLabel, artPartInput, cleanArtNo } from '@/utils/artLabels'

interface Row {
  part: string
  no: string
  art: string
  path: string
}

interface Props {
  projectId: number
  plan?: MaArtPlan | null
  /** Plan approved (plan mode) / batch sent to the PM (batch mode): read-only. */
  locked?: boolean
  onSaved?: (plan: MaArtPlan) => void
  /** 'plan' = first plan for Planning Step A; 'batch' = art that came with this batch. */
  mode?: 'plan' | 'batch'
  batch?: number
  /** e.g. "Batch 3" */
  batchName?: string
  /** Batch mode: this batch's manuscript chapters, for "+ Art for Ch NN". */
  batchChapters?: string[]
  /** Batch mode: art chapters already on the project. */
  existingArt?: string[]
}

const toRows = (plan?: MaArtPlan | null): Row[] =>
  (plan?.rows || []).map(r => ({
    part: r.part || 'CH',
    no: r.no || '',
    art: r.art != null ? String(r.art) : '',
    path: r.path || '',
  }))

function fmtWhen(s?: string | null): string {
  if (!s) return ''
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString(undefined, { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}

/** MA team's art plan for the PM: part · no/letter · automatic name · art count · path. */
export function MaArtPlanCard({ projectId, plan, locked = false, onSaved, mode = 'plan', batch, batchName, batchChapters = [], existingArt = [] }: Props) {
  const isBatch = mode === 'batch'
  const existingSet = new Set(existingArt)
  const firstName = useFirstName()
  const [rows, setRows] = useState<Row[]>(() => toRows(plan))
  const [saved, setSaved] = useState<MaArtPlan | null>(plan ?? null)
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    setRows(toRows(plan))
    setSaved(plan ?? null)
    setDirty(false)
  }, [plan])

  const update = (i: number, patch: Partial<Row>) => {
    setRows(prev => prev.map((r, j) => (j === i ? { ...r, ...patch } : r)))
    setDirty(true)
  }
  const add = (part: string) => {
    setRows(prev => [...prev, { part, no: '', art: '', path: '' }])
    setDirty(true)
  }
  const remove = (i: number) => {
    setRows(prev => prev.filter((_, j) => j !== i))
    setDirty(true)
  }

  const hasBook = rows.some(r => artLabel(r.part, r.no) === 'Book 00 - Art')
  const total = rows.reduce((s, r) => s + (Number(r.art) || 0), 0)

  async function handleSave() {
    const labels = rows.map(r => artLabel(r.part, r.no))
    const missing = rows.findIndex((_r, i) => !labels[i])
    if (missing >= 0) {
      const kind = artPartInput(rows[missing].part)
      toast.error(`Row ${missing + 1}: enter the ${kind === 'letter' ? 'appendix letter' : 'number'}.`)
      return
    }
    const already = labels.find(l => existingSet.has(l))
    if (already) {
      toast.error(`${already} already exists — upload its files on that chapter.`)
      return
    }
    const dup = labels.find((l, i) => labels.indexOf(l) !== i)
    if (dup) {
      toast.error(`${dup} is listed twice in the art plan.`)
      return
    }
    const badCount = rows.findIndex(r => r.art.trim() !== '' && !(Number.isInteger(Number(r.art)) && Number(r.art) >= 0))
    if (badCount >= 0) {
      toast.error(`${labels[badCount]}: art count must be a whole number (0 or more).`)
      return
    }
    setSaving(true)
    try {
      const body = rows.map(r => ({ part: r.part, no: r.no.trim(), art: r.art.trim() === '' ? null : Number(r.art), path: r.path.trim() }))
      const res = isBatch
        ? await inputsApi.saveArtPlan(projectId, body, batch)
        : await inputsApi.saveArtPlan(projectId, body)
      setSaved(res)
      setRows(toRows(res))
      setDirty(false)
      toast.success(isBatch ? `Art for ${batchName || 'this batch'} saved — ${res.rows.length} row(s)` : `Art plan saved — ${res.rows.length} row(s)`)
      onSaved?.(res)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not save the art plan'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="bg-card border border-border rounded-2xl shadow-sm overflow-hidden" data-testid="ma-art-plan">
      <div className="px-5 py-3.5 border-b border-border flex flex-wrap items-center justify-between gap-2 bg-surface/40">
        <div>
          <div className="flex items-center gap-2 text-xs font-semibold text-text">
            <Palette size={14} className="text-primary" />
            {isBatch ? `Art in ${batchName || 'this batch'}` : 'Art plan for PM'}
            {dirty && <span className="text-[11px] text-amber-600 font-normal">· Unsaved changes</span>}
          </div>
          <p className="text-[11px] text-muted mt-0.5">
            {isBatch && 'Add a row only if art comes with this batch — for this batch\'s chapters or for other chapters. No art → leave it empty. The art chapters are created when you click Complete & Notify PM. '}
            Pick the part, the number or letter, the art count and where the files are. The name is set automatically
            (Book 00 - Art, FM - Art, Ch 01 - Art, App A - Art, BM - Art).{!isBatch && ' The PM gets these rows filled in Planning when the Art workflow is selected.'}
          </p>
        </div>
        {saved?.saved_by && (
          <span className="text-[11px] text-muted">
            Last saved by {firstName(saved.saved_by)}{saved.saved_at ? ` · ${fmtWhen(saved.saved_at)}` : ''}
          </span>
        )}
      </div>

      <div className="px-5 py-3 space-y-2">
        {locked && (
          <div className="text-[11px] font-medium text-amber-800">
            {isBatch ? `${batchName || 'This batch'} is sent to the PM — the PM plans its art in Planning.` : 'Plan approved — PM changes art in Planning.'}
          </div>
        )}
        {isBatch && !locked && batchChapters.length > 0 && (
          <div className="text-[11px] text-muted flex flex-wrap items-center gap-1.5" data-testid="art-batch-chips">
            Quick add art for this batch's chapters:
            {batchChapters.map(n => {
              const lbl = artLabel('CH', n)
              const used = rows.some(r => artLabel(r.part, r.no) === lbl) || existingSet.has(lbl)
              return (
                <button
                  key={n}
                  type="button"
                  disabled={used}
                  onClick={() => { setRows(prev => [...prev, { part: 'CH', no: n, art: '', path: '' }]); setDirty(true) }}
                  className="px-2 py-0.5 rounded-full border border-dashed border-blue-300 bg-blue-50 text-blue-700 disabled:opacity-50 disabled:border-solid"
                >
                  + Art for Ch {n}{used ? ' ✓' : ''}
                </button>
              )
            })}
          </div>
        )}
        {rows.length === 0 ? (
          <div className="text-xs text-muted">{isBatch ? 'No art in this batch.' : 'No art rows yet.'}</div>
        ) : (
          <table className="text-xs">
            <thead>
              <tr className="text-muted">
                <th className="text-left font-medium pr-2">Part</th>
                <th className="text-left font-medium pr-2">No / Letter</th>
                <th className="text-left font-medium pr-2">Name</th>
                <th className="text-left font-medium pr-2">Art count</th>
                <th className="text-left font-medium pr-2">Path to art files</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const kind = artPartInput(r.part)
                const label = artLabel(r.part, r.no)
                return (
                  <tr key={i}>
                    <td className="pr-2 py-0.5">
                      <select
                        aria-label="Art part"
                        value={r.part}
                        disabled={locked}
                        onChange={e => update(i, { part: e.target.value, no: '' })}
                        className="h-7 px-1 rounded border border-border bg-surface"
                      >
                        {ART_PART_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                      </select>
                    </td>
                    <td className="pr-2 py-0.5">
                      {kind ? (
                        <input
                          aria-label="Art no or letter"
                          value={r.no}
                          placeholder={kind === 'letter' ? 'A' : '01'}
                          disabled={locked}
                          onChange={e => update(i, { no: cleanArtNo(r.part, e.target.value) })}
                          className="w-12 h-7 px-1.5 rounded border border-border bg-surface"
                        />
                      ) : (
                        <span className="text-muted">—</span>
                      )}
                    </td>
                    <td className="pr-2 py-0.5 font-semibold text-text whitespace-nowrap" data-testid="art-plan-name">
                      {label || '—'}
                      {label && existingSet.has(label) && (
                        <span className="ml-1 font-normal text-[11px] text-red-600">already exists — upload on that chapter</span>
                      )}
                    </td>
                    <td className="pr-2 py-0.5">
                      <input
                        aria-label="Art count"
                        type="number"
                        min={0}
                        value={r.art}
                        disabled={locked}
                        onChange={e => update(i, { art: e.target.value })}
                        className="w-16 h-7 px-1.5 rounded border border-border bg-surface"
                      />
                    </td>
                    <td className="pr-2 py-0.5">
                      <input
                        aria-label="Path to art files"
                        value={r.path}
                        placeholder="\\server\share\…\Art"
                        title={r.path || undefined}
                        disabled={locked}
                        onChange={e => update(i, { path: e.target.value })}
                        className="w-56 h-7 px-1.5 rounded border border-border bg-surface font-mono"
                      />
                    </td>
                    <td className="py-0.5">
                      {!locked && (
                        <button
                          type="button"
                          aria-label="Remove art row"
                          onClick={() => remove(i)}
                          className="p-1 text-muted hover:text-red-600"
                        >
                          <X size={12} />
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          {!locked ? (
            <div className="flex flex-wrap items-center gap-4">
              <button type="button" onClick={() => add('CH')} className="text-xs font-medium text-primary hover:underline">
                {isBatch ? '+ Add art chapter (other chapter)' : '+ Add art chapter'}
              </button>
              {!hasBook && (
                <button
                  type="button"
                  onClick={() => add('Book')}
                  className="text-xs font-medium text-primary hover:underline"
                  title="One art chapter for the complete book: Book 00 - Art"
                >
                  + Complete book art (Book 00)
                </button>
              )}
              <button type="button" onClick={() => add('FM')} className="text-xs font-medium text-primary hover:underline">+ FM art</button>
              <button type="button" onClick={() => add('BM')} className="text-xs font-medium text-primary hover:underline">+ BM art</button>
              <button type="button" onClick={() => add('App')} className="text-xs font-medium text-primary hover:underline">+ Appendix art</button>
            </div>
          ) : <span />}
          <div className="flex items-center gap-3">
            <span className="text-[11px] text-muted">{rows.length} art item(s) · {total} art total</span>
            {!locked && (
              <Button size="sm" onClick={handleSave} disabled={saving || !dirty}>
                <Save size={13} className="mr-1.5" />
                {isBatch ? 'Save art' : 'Save art plan'}
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
