import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronLeft } from 'lucide-react'

import { getApiErrorMessage } from '@/api/client'
import { projectFormsApi } from '@/api/projectForms'
import { Button } from '@/components/ui/Button'
import { Spinner } from '@/components/ui/Spinner'
import { toast } from '@/store/useToastStore'
import { shortStage } from '@/utils/formStages'

type Tab = 'routes' | 'stages' | 'po'
type Matrix = Record<string, Record<string, boolean>>
type Rule = { template: string; field: string; form_stage: string }

const cell = 'border border-border px-2 py-1.5'
const head = 'sticky top-0 z-10 border border-border bg-accent px-2 py-1.5 text-xs font-semibold'
const inputCls = 'rounded-md border border-border bg-card px-2 py-1 text-sm'

const TABS: { key: Tab; label: string; hint: string }[] = [
  { key: 'routes', label: 'Query routes', hint: 'Which stage may raise a query to which stage (From → To). Off = not offered in "Raise query". Pick a workflow to see its own stage groups (projects with workflow stages use these).' },
  { key: 'stages', label: 'Form stage ↔ Stage Management', hint: 'Which form stage each workflow stage counts as. Default: PM-owned stages → PM, Index stages → Index, else the stage group. Pick a workflow to see its rows as Track › Group.' },
  { key: 'po', label: 'PO → instruction rules', hint: 'Which stage each PO field is drafted to when a project is created from a PO. Template * = every template; unmapped fields go to All stages.' },
]

/** Settings → Instructions & Queries: query route matrix, form-stage mapping, PO drafting rules. */
export function ProjectFormsSettings() {
  const navigate = useNavigate()
  const [sp, setSp] = useSearchParams()
  const tab = (TABS.some(t => t.key === sp.get('tab')) ? sp.get('tab') : 'routes') as Tab
  const current = TABS.find(t => t.key === tab)!

  return (
    <div className="max-w-[1400px] space-y-4">
      <div className="flex items-center gap-2">
        <button onClick={() => navigate('/settings')} className="rounded-md p-1 text-muted hover:bg-accent" aria-label="Back to settings">
          <ChevronLeft size={18} />
        </button>
        <div>
          <h2 className="text-xl font-bold text-text">Instructions &amp; Queries setup</h2>
          <p className="text-sm text-muted">Applies to every project's Instruction Sheet and Query Form.</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-1 border-b border-border">
        {TABS.map(t => (
          <button
            key={t.key}
            onClick={() => setSp({ tab: t.key, ...(sp.get('wf') ? { wf: sp.get('wf')! } : {}) }, { replace: true })}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-semibold ${tab === t.key ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'}`}
          >
            {t.label}
          </button>
        ))}
      </div>
      <p className="text-xs text-muted">{current.hint}</p>
      {tab === 'routes' && <RoutesTab wf={sp.get('wf') ?? ''} setWf={wf => setSp({ tab, ...(wf ? { wf } : {}) }, { replace: true })} />}
      {tab === 'stages' && <StageMapTab wf={sp.get('wf') ?? ''} setWf={wf => setSp({ tab, ...(wf ? { wf } : {}) }, { replace: true })} />}
      {tab === 'po' && <PoRulesTab />}
    </div>
  )
}

function ReadOnlyNote({ show }: { show: boolean }) {
  return show ? <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800">View only: an Admin or a Manager can change this.</p> : null
}

/** Workflow picker: '' = the old fixed list (projects without workflow stages); a workflow = its stage groups. */
function WorkflowPicker({ wf, setWf }: { wf: string; setWf: (wf: string) => void }) {
  const q = useQuery({ queryKey: ['pf-workflows'], queryFn: () => projectFormsApi.workflows() })
  const list = q.data?.workflows ?? []
  return (
    <label className="flex items-center gap-2 text-xs font-semibold text-muted">Workflow
      <select aria-label="Workflow" className={inputCls} value={wf} onChange={e => setWf(e.target.value)}>
        <option value="">Old fixed list (projects without workflow stages)</option>
        {['manuscript', 'art', 'design', ''].map(t => {
          const ws = list.filter(w => (w.track ?? '') === t || (t === '' && !['manuscript', 'art', 'design'].includes(w.track ?? '')))
          return ws.length ? <optgroup key={t || 'other'} label={t ? t[0].toUpperCase() + t.slice(1) : 'Other'}>{ws.map(w => <option key={w.workflow} value={w.workflow}>{w.workflow}</option>)}</optgroup> : null
        })}
      </select>
    </label>
  )
}

function RoutesTab({ wf, setWf }: { wf: string; setWf: (wf: string) => void }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['pf-routes', wf], queryFn: () => projectFormsApi.routes(wf || null) })
  const [draft, setDraft] = useState<Matrix>({})
  const [saving, setSaving] = useState(false)
  useEffect(() => { if (q.data) setDraft(structuredClone(q.data.matrix)) }, [q.data])
  if (q.isLoading || !q.data) return <Spinner />
  const { from, to, matrix, can_edit } = q.data
  const groups = q.data.groups ?? []
  const label = (k: string) => groups.find(g => g.key === k)?.label ?? k
  const tip = (k: string) => { const g = groups.find(x => x.key === k); return g ? `${g.label}: ${g.stages.join(', ')}` : k }
  const col = (t: string) => (t === '*' ? 'Stages (any)' : groups.length ? t : shortStage(t))
  const dirty = JSON.stringify(draft) !== JSON.stringify(matrix)
  const toggle = (f: string, t: string) => setDraft(d => ({ ...d, [f]: { ...d[f], [t]: !d[f]?.[t] } }))
  const save = async () => {
    setSaving(true)
    try {
      await projectFormsApi.saveRoutes(draft, wf || null)
      await qc.invalidateQueries({ queryKey: ['pf-routes'] })
      toast.success('Query routes saved')
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not save the routes')) } finally { setSaving(false) }
  }
  return (
    <div className="space-y-3">
      <ReadOnlyNote show={!can_edit} />
      <div className="flex flex-wrap items-center gap-3">
        <WorkflowPicker wf={wf} setWf={setWf} />
        {wf && <span className="text-xs text-muted">Rows = this workflow&apos;s stage groups. A route is saved by group name, so a group with the same name in another workflow shares it.</span>}
      </div>
      <div className="overflow-auto rounded-lg border border-border bg-card">
        <table className="border-collapse text-sm">
          <thead>
            <tr>
              <th className={`${head} left-0 z-20 text-left`}>From ↓ / To →</th>
              {to.map(t => <th key={t} className={`${head} text-center`} title={tip(t)}>{col(t)}</th>)}
            </tr>
          </thead>
          <tbody>
            {from.map(f => (
              <tr key={f}>
                <th className={`${cell} sticky left-0 bg-card text-left font-semibold`} title={tip(f)}>{label(f)}</th>
                {to.map(t => {
                  if (t === f) return <td key={t} className={`${cell} bg-surface`} />
                  const on = Boolean(draft[f]?.[t])
                  const changed = on !== Boolean(matrix[f]?.[t])
                  return (
                    <td key={t} className={`${cell} text-center ${changed ? 'bg-amber-50' : ''}`}>
                      <input type="checkbox" checked={on} disabled={!can_edit} onChange={() => toggle(f, t)} aria-label={`${f} to ${col(t)}`} />
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {can_edit && (
        <div className="flex gap-2">
          <Button size="sm" onClick={save} disabled={!dirty || saving}>{saving ? 'Saving…' : 'Save routes'}</Button>
          <Button size="sm" variant="ghost" onClick={() => setDraft(structuredClone(matrix))} disabled={!dirty}>Discard</Button>
        </div>
      )}
    </div>
  )
}

function StageMapTab({ wf, setWf }: { wf: string; setWf: (wf: string) => void }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['pf-stage-map', wf], queryFn: () => projectFormsApi.stageMap(wf || null) })
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [filter, setFilter] = useState('')
  const [saving, setSaving] = useState(false)
  useEffect(() => { setDraft({}) }, [q.data])
  const rows = useMemo(() => {
    const f = filter.trim().toLowerCase()
    return (q.data?.stages ?? []).filter(s => !f || `${s.stage_name} ${s.stage_group ?? ''} ${s.form_stage ?? ''}`.toLowerCase().includes(f))
  }, [q.data, filter])
  if (q.isLoading || !q.data) return <Spinner />
  const { form_stages, can_edit } = q.data
  const save = async () => {
    setSaving(true)
    try {
      await projectFormsApi.saveStageMap(Object.fromEntries(Object.entries(draft).map(([k, v]) => [k, v || null])), wf || null)
      await qc.invalidateQueries({ queryKey: ['pf-stage-map'] })
      toast.success('Stage mapping saved')
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not save the mapping')) } finally { setSaving(false) }
  }
  const dirty = Object.keys(draft).length > 0
  return (
    <div className="space-y-3">
      <ReadOnlyNote show={!can_edit} />
      <div className="flex flex-wrap items-center gap-3">
        <WorkflowPicker wf={wf} setWf={setWf} />
        <input className={`${inputCls} w-72`} placeholder="Filter stage / group…" value={filter} onChange={e => setFilter(e.target.value)} />
      </div>
      <div className="max-h-[65vh] overflow-auto rounded-lg border border-border bg-card">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr>
              <th className={`${head} text-left`}>Stage (Stage Management)</th>
              <th className={`${head} text-left`}>Stage group</th>
              <th className={`${head} text-left`}>Counts as form stage</th>
              <th className={`${head} text-left`}>Override</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(s => {
              const value = s.stage_name in draft ? draft[s.stage_name] : s.override ?? ''
              return (
                <tr key={s.stage_name} className={s.stage_name in draft ? 'bg-amber-50' : ''}>
                  <td className={cell}>{s.stage_name}{s.pm_owned && <span className="ml-1 rounded-full bg-violet-100 px-1.5 text-[11px] font-semibold text-violet-800" title="Owner: the project's PM">PM-owned</span>}</td>
                  <td className={`${cell} text-muted`}>{s.stage_group || '—'}</td>
                  <td className={cell}>
                    {s.form_stage && form_stages.includes(s.form_stage)
                      ? <span className="font-medium">{s.form_stage_label ?? s.form_stage}</span>
                      : <span className="text-amber-700" title="Not a form stage: queries / instructions won't reach this stage">{s.form_stage || '—'} (unmapped)</span>}
                  </td>
                  <td className={cell}>
                    <select
                      className={inputCls}
                      disabled={!can_edit}
                      value={value}
                      onChange={e => setDraft(d => {
                        const next = { ...d }
                        if (e.target.value === (s.override ?? '')) delete next[s.stage_name]
                        else next[s.stage_name] = e.target.value
                        return next
                      })}
                    >
                      <option value="">Default (by group)</option>
                      {form_stages.map(f => <option key={f} value={f}>{f}</option>)}
                    </select>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {can_edit && (
        <div className="flex gap-2">
          <Button size="sm" onClick={save} disabled={!dirty || saving}>{saving ? 'Saving…' : `Save mapping${dirty ? ` (${Object.keys(draft).length})` : ''}`}</Button>
          <Button size="sm" variant="ghost" onClick={() => setDraft({})} disabled={!dirty}>Discard</Button>
        </div>
      )}
    </div>
  )
}

const ruleKey = (r: { template: string; field: string }) => `${r.template}|${r.field}`

function PoRulesTab() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['pf-po-rules'], queryFn: projectFormsApi.poRules })
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [added, setAdded] = useState<Rule[]>([])
  const [tpl, setTpl] = useState('')
  const [filter, setFilter] = useState('')
  const [nr, setNr] = useState<Rule>({ template: '*', field: '', form_stage: 'All stages' })
  const [saving, setSaving] = useState(false)
  useEffect(() => { setDraft({}); setAdded([]) }, [q.data])
  const all = useMemo(() => [...(q.data?.rules ?? []), ...added], [q.data, added])
  const templates = useMemo(() => [...new Set(all.map(r => r.template))].sort((a, b) => (a === '*' ? -1 : b === '*' ? 1 : a.localeCompare(b))), [all])
  const rows = useMemo(() => {
    const f = filter.trim().toLowerCase()
    return all
      .filter(r => (!tpl || r.template === tpl) && (!f || `${r.field} ${r.form_stage}`.toLowerCase().includes(f)))
      .sort((a, b) => a.template.localeCompare(b.template) || a.field.localeCompare(b.field))
  }, [all, tpl, filter])
  if (q.isLoading || !q.data) return <Spinner />
  const { stages, can_edit } = q.data
  const addedKeys = new Set(added.map(ruleKey))
  const dirty = Object.keys(draft).length > 0 || added.length > 0
  const addRule = () => {
    const r = { template: nr.template.trim() || '*', field: nr.field.trim(), form_stage: nr.form_stage }
    if (!r.field) return toast.error('Enter the PO field path, e.g. production_info.copyediting')
    if (all.some(x => ruleKey(x) === ruleKey(r))) return toast.error('That template + field already has a rule: change it in the table')
    setAdded(a => [...a, r])
    setNr({ ...nr, field: '' })
  }
  const save = async () => {
    setSaving(true)
    try {
      const changed = all
        .filter(r => ruleKey(r) in draft || addedKeys.has(ruleKey(r)))
        .map(r => ({ ...r, form_stage: draft[ruleKey(r)] ?? r.form_stage }))
      await projectFormsApi.savePoRules(changed)
      await qc.invalidateQueries({ queryKey: ['pf-po-rules'] })
      toast.success(`PO rules saved (${changed.length}) — used for projects created from now on`)
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not save the rules')) } finally { setSaving(false) }
  }
  return (
    <div className="space-y-3">
      <ReadOnlyNote show={!can_edit} />
      <div className="flex flex-wrap items-center gap-2">
        <select className={inputCls} value={tpl} onChange={e => setTpl(e.target.value)}>
          <option value="">All templates</option>
          {templates.map(t => <option key={t} value={t}>{t === '*' ? '* (every template)' : t}</option>)}
        </select>
        <input className={`${inputCls} w-72`} placeholder="Filter field / stage…" value={filter} onChange={e => setFilter(e.target.value)} />
        <span className="text-xs text-muted">{rows.length} rule{rows.length === 1 ? '' : 's'}</span>
      </div>
      <div className="max-h-[60vh] overflow-auto rounded-lg border border-border bg-card">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr>
              <th className={`${head} text-left`}>PO template</th>
              <th className={`${head} text-left`}>PO field</th>
              <th className={`${head} text-left`}>Drafted to stage</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(r => {
              const k = ruleKey(r)
              const value = draft[k] ?? r.form_stage
              return (
                <tr key={k} className={k in draft || addedKeys.has(k) ? 'bg-amber-50' : ''}>
                  <td className={`${cell} font-mono text-xs`}>{r.template}</td>
                  <td className={`${cell} font-mono text-xs`}>{r.field}</td>
                  <td className={cell}>
                    <select
                      className={inputCls}
                      disabled={!can_edit}
                      value={value}
                      onChange={e => {
                        const v = e.target.value
                        if (addedKeys.has(k)) setAdded(a => a.map(x => (ruleKey(x) === k ? { ...x, form_stage: v } : x)))
                        else setDraft(d => {
                          const next = { ...d }
                          if (v === r.form_stage) delete next[k]
                          else next[k] = v
                          return next
                        })
                      }}
                    >
                      {stages.map(s => <option key={s} value={s}>{s === 'Ignore' ? 'Ignore (not drafted)' : s}</option>)}
                    </select>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {can_edit && (
        <>
          <div className="flex flex-wrap items-end gap-2 rounded-lg border border-dashed border-border p-3">
            <label className="text-xs text-muted">Template
              <input className={`${inputCls} mt-1 block w-40`} list="pf-templates" value={nr.template} onChange={e => setNr({ ...nr, template: e.target.value })} />
              <datalist id="pf-templates">{templates.map(t => <option key={t} value={t} />)}</datalist>
            </label>
            <label className="text-xs text-muted">PO field path
              <input className={`${inputCls} mt-1 block w-80`} placeholder="e.g. production_info.copyediting" value={nr.field} onChange={e => setNr({ ...nr, field: e.target.value })} />
            </label>
            <label className="text-xs text-muted">Stage
              <select className={`${inputCls} mt-1 block`} value={nr.form_stage} onChange={e => setNr({ ...nr, form_stage: e.target.value })}>
                {stages.map(s => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
            <Button size="sm" variant="outline" onClick={addRule}>+ Add rule</Button>
          </div>
          <div className="flex gap-2">
            <Button size="sm" onClick={save} disabled={!dirty || saving}>{saving ? 'Saving…' : 'Save rules'}</Button>
            <Button size="sm" variant="ghost" onClick={() => { setDraft({}); setAdded([]) }} disabled={!dirty}>Discard</Button>
          </div>
        </>
      )}
    </div>
  )
}
