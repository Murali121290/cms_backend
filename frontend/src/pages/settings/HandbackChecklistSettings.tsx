import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ChevronLeft, ClipboardCheck, RefreshCw, Search } from 'lucide-react'

import { stagesApi } from '@/api/stages'
import type { Stage } from '@/api/stages'
import { Spinner } from '@/components/ui/Spinner'
import type { ChecklistItem } from '@/features/workspace/types'
import { toast } from '@/store/useToastStore'

import { HandbackChecklistEditor } from './HandbackChecklistEditor'

/** Strip empty rows and surrounding spaces so "dirty" compares what would actually be saved. */
function clean(items: ChecklistItem[]): ChecklistItem[] {
  return items.map(it => ({ ...it, label: it.label.trim() })).filter(it => it.label)
}

const same = (a: ChecklistItem[], b: ChecklistItem[]) =>
  JSON.stringify(clean(a).map(i => [i.label, i.kind])) === JSON.stringify(clean(b).map(i => [i.label, i.kind]))

/**
 * Settings → Hand-back Checklists: what an assignee must confirm or answer before handing a chapter back,
 * per stage. Stored on Stage Master (handback_checklist); stages without a list use the generic one.
 */
export function HandbackChecklistSettings() {
  const navigate = useNavigate()
  const [stages, setStages] = useState<Stage[]>([])
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState<string>('')
  const [draft, setDraft] = useState<ChecklistItem[]>([])
  const [saving, setSaving] = useState(false)
  const [q, setQ] = useState('')

  const load = async (keep?: string) => {
    setLoading(true)
    try {
      const list = (await stagesApi.list()).sort((a, b) => a.stage_name.localeCompare(b.stage_name))
      setStages(list)
      const pick = list.find(s => s.stage_name === (keep ?? selected)) ?? list.find(s => s.active_status) ?? list[0]
      if (pick) {
        setSelected(pick.stage_name)
        setDraft(pick.handback_checklist ?? [])
      }
    } catch {
      toast.error('Failed to load stages')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const current = stages.find(s => s.stage_name === selected)
  const dirty = current ? !same(draft, current.handback_checklist ?? []) : false
  const shown = useMemo(() => {
    const n = q.trim().toLowerCase()
    return n ? stages.filter(s => s.stage_name.toLowerCase().includes(n)) : stages
  }, [stages, q])

  const pickStage = (name: string) => {
    if (name === selected) return
    if (dirty && !window.confirm(`Discard unsaved checklist changes for ${selected}?`)) return
    const st = stages.find(s => s.stage_name === name)
    setSelected(name)
    setDraft(st?.handback_checklist ?? [])
  }

  const save = async () => {
    if (!current) return
    setSaving(true)
    try {
      const updated = await stagesApi.update(current.stage_name, { handback_checklist: clean(draft) })
      setStages(list => list.map(s => (s.id === updated.id ? updated : s)))
      setDraft(updated.handback_checklist ?? [])
      toast.success(`${current.stage_name} checklist saved`)
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string | { msg?: string }[] } } })?.response?.data?.detail
      const msg = Array.isArray(detail) ? detail.map(d => (d.msg ?? '').replace(/^Value error, /, '')).filter(Boolean).join(' ') : detail
      toast.error(msg || 'Failed to save checklist')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="max-w-6xl space-y-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <button onClick={() => navigate('/settings')} aria-label="Back to settings" className="mt-1 p-1.5 rounded-lg border border-border text-muted hover:text-text">
            <ChevronLeft size={16} />
          </button>
          <div>
            <h2 className="text-xl font-bold text-text">Hand-back Checklists</h2>
            <p className="text-sm text-muted mt-1">
              What the assignee must confirm or answer before handing a chapter back, per stage. The stage owner sees every answer when reviewing.
            </p>
          </div>
        </div>
        <button onClick={() => void load(selected)} className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-lg border border-border text-text hover:bg-background">
          <RefreshCw size={12} /> Refresh
        </button>
      </div>

      {loading && !stages.length ? (
        <div className="flex justify-center py-16"><Spinner /></div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-[260px_1fr] gap-4 items-start">
          {/* Stage list */}
          <div className="bg-card rounded-xl border border-border p-2 space-y-1.5 md:sticky md:top-4">
            <div className="relative p-1">
              <Search size={12} className="absolute left-3.5 top-3 text-muted" />
              <input
                value={q}
                onChange={e => setQ(e.target.value)}
                placeholder="Search stages…"
                aria-label="Search stages"
                className="w-full pl-7 pr-2 py-1.5 text-xs bg-background border border-border rounded-md text-text focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <ul className="max-h-[65vh] overflow-y-auto space-y-1" aria-label="Stages">
              {shown.map(s => {
                const n = s.handback_checklist?.length ?? 0
                const on = s.stage_name === selected
                return (
                  <li key={s.id}>
                    <button
                      type="button"
                      onClick={() => pickStage(s.stage_name)}
                      aria-current={on || undefined}
                      className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-lg border text-left text-sm transition-colors ${
                        on ? 'border-primary bg-primary/10 font-semibold text-text' : 'border-transparent text-text hover:bg-background'
                      } ${s.active_status ? '' : 'opacity-60'}`}
                    >
                      <span className="truncate">{s.stage_name}</span>
                      <span className={`text-[10.5px] px-1.5 py-0.5 rounded-full flex-shrink-0 ${n ? 'bg-primary/10 text-primary' : 'bg-slate-100 text-muted dark:bg-slate-800'}`}>
                        {s.direct_move ? 'direct move' : n ? `${n} items` : 'generic'}
                      </span>
                    </button>
                  </li>
                )
              })}
              {shown.length === 0 && <li className="px-3 py-4 text-xs text-muted">No stages match.</li>}
            </ul>
          </div>

          {/* Editor */}
          <div className="bg-card rounded-xl border border-border p-5 space-y-3">
            {current ? (
              <>
                <div className="flex items-center gap-2">
                  <ClipboardCheck size={16} className="text-primary" />
                  <h3 className="text-base font-semibold text-text">{current.stage_name}</h3>
                  {!current.active_status && <span className="text-[10.5px] px-1.5 py-0.5 rounded bg-slate-100 text-muted">inactive</span>}
                  {dirty && <span className="ml-auto text-[11px] text-amber-700">Unsaved changes</span>}
                </div>
                {current.direct_move && (
                  <p className="rounded-lg bg-slate-100 px-3 py-2 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                    {current.stage_name} is a <b>direct-move</b> stage (no hand back / QA), so this checklist isn&apos;t shown to anyone.
                    Turn off “Direct move” in Stage Management to use it.
                  </p>
                )}
                <HandbackChecklistEditor value={draft} onChange={setDraft} />
                <div className="flex justify-end gap-2 pt-2 border-t border-border/50">
                  <button
                    type="button"
                    disabled={!dirty || saving}
                    onClick={() => setDraft(current.handback_checklist ?? [])}
                    className="px-4 py-2 text-sm rounded-lg border border-border text-text hover:bg-background disabled:opacity-40"
                  >
                    Discard
                  </button>
                  <button
                    type="button"
                    disabled={!dirty || saving}
                    onClick={() => void save()}
                    className="px-4 py-2 text-sm rounded-lg bg-primary text-white hover:bg-primary/90 disabled:opacity-40"
                  >
                    {saving ? 'Saving…' : 'Save checklist'}
                  </button>
                </div>
              </>
            ) : (
              <p className="text-sm text-muted">No stages found. Create stages in Stage Management first.</p>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
