import { useMemo, useState } from 'react'
import { AlertTriangle, CheckCircle2, Download, FileText, X } from 'lucide-react'
import { stageImportApi, PROJECT_PM_OWNER, type StageImportPreview, type StageImportResult, type StageImportRow } from '@/api/stages'
import type { User } from '@/api/users'
import { toast } from '@/store/useToastStore'
import { fmtN } from '@/utils/tat'
import { TatKindChip, TatRuleEditor, emptyTatRule, tatRuleIsSet } from './TatEditor'

interface ClientOption { code: string; name: string }

interface Props {
  isOpen: boolean
  onClose: () => void
  onDone: () => void
  clients: ClientOption[]
  users: User[]
  roleOptions: string[]
}

const INPUT = 'w-full px-3 py-1.5 text-sm bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary'

const userLabel = (u: User) => [u.first_name, u.last_name].filter(Boolean).join(' ').trim() || u.user_name

function errorText(err: unknown, fallback: string): string {
  const d = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof d === 'string' ? d : fallback
}

/** Stage Management › Import stages from Excel: every row becomes a new prefixed stage; row order = the workflow. */
export function StageImportDialog({ isOpen, onClose, onDone, clients, users, roleOptions }: Props) {
  const [file, setFile] = useState<File | null>(null)
  const [clientCode, setClientCode] = useState('')
  const [prefix, setPrefix] = useState('SPC-')
  const [workflowName, setWorkflowName] = useState('')
  const [preview, setPreview] = useState<StageImportPreview | null>(null)
  const [rows, setRows] = useState<StageImportRow[]>([])
  const [replaceWorkflow, setReplaceWorkflow] = useState(false)
  const [editingTat, setEditingTat] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<StageImportResult | null>(null)

  const activeUsers = useMemo(() => users.filter(u => u.active_status !== false).sort((a, b) => userLabel(a).localeCompare(userLabel(b))), [users])

  if (!isOpen) return null

  const reset = () => { setPreview(null); setRows([]); setResult(null); setError(''); setEditingTat(null); setReplaceWorkflow(false) }
  const close = () => { reset(); setFile(null); onClose() }

  const check = async (sheet?: string) => {
    if (!file) return
    setBusy(true); setError('')
    try {
      const p = await stageImportApi.preview(file, { prefix: prefix.trim(), workflow_name: workflowName.trim(), client_code: clientCode, sheet })
      setPreview(p)
      setRows(p.rows)
      setReplaceWorkflow(false)
    } catch (e) {
      setError(errorText(e, 'Could not read the file.'))
    } finally { setBusy(false) }
  }

  const patch = (i: number, p: Partial<StageImportRow>) => setRows(rs => rs.map((r, j) => (j === i ? { ...r, ...p } : r)))
  const live = rows.filter(r => r.action !== 'skip' && r.action !== 'duplicate')
  const saving = live.filter(r => r.action !== 'shared' && r.action !== 'reuse')
  const problems = saving.filter(r => !r.owner_username || !tatRuleIsSet(r.rule))
  const chain = live.filter(r => r.in_workflow)
  const needReplace = Boolean(preview?.workflow_exists && workflowName.trim())
  // existing workflows are never changed: a taken name must be changed before Apply
  const canApply = !!preview && problems.length === 0 && (saving.length > 0 || (!!workflowName.trim() && chain.length > 0)) && !needReplace && !busy

  const apply = async () => {
    if (!preview) return
    setBusy(true); setError('')
    try {
      const res = await stageImportApi.apply({
        prefix: preview.prefix, workflow_name: workflowName.trim(), client_code: preview.client_code,
        replace_workflow: replaceWorkflow,
        rows: rows.map(r => ({ sheet_name: r.sheet_name, stage_name: r.stage_name, action: r.action, owner_username: r.owner_username,
          rule: r.rule, roles: r.roles, in_workflow: r.in_workflow, stage_group: r.stage_group ?? null })),
      })
      setResult(res)
      toast.success(`${res.created.length} stages created${res.workflow_name ? ` · workflow ${res.workflow_name}` : ''}`)
      onDone()
    } catch (e) {
      setError(errorText(e, 'Import failed — nothing was saved.'))
    } finally { setBusy(false) }
  }

  const ownerOptions = (r: StageImportRow) => {
    const seen = new Set<string>()
    const opts: { value: string; label: string }[] = [{ value: PROJECT_PM_OWNER, label: "Project's PM (per project)" }]
    seen.add(PROJECT_PM_OWNER)
    for (const c of r.owner_candidates) if (!seen.has(c.username)) { seen.add(c.username); opts.push({ value: c.username, label: `${c.label}${c.role ? ` — ${c.role}` : ''}` }) }
    for (const u of activeUsers) if (!seen.has(u.user_name)) { seen.add(u.user_name); opts.push({ value: u.user_name, label: `${userLabel(u)}${u.role ? ` — ${u.role}` : ''}` }) }
    return opts
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-label="Import stages from Excel">
      <div className="bg-card rounded-2xl shadow-xl w-full max-w-[1400px] max-h-[94vh] flex flex-col">
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <div>
            <h2 className="text-lg font-semibold text-text">Import stages from Excel</h2>
            <p className="text-xs text-muted">Every row creates a new stage named with the prefix (e.g. <b>{prefix || 'SPC-'}Copyediting</b>); the row order becomes a new workflow. <b>Existing stages and workflows are not changed.</b></p>
          </div>
          <button type="button" onClick={close} aria-label="Close" className="p-1.5 rounded-lg hover:bg-accent text-muted"><X size={18} /></button>
        </div>

        <div className="flex-1 overflow-auto px-6 py-4 space-y-4">
          {result ? (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900 space-y-1" data-testid="import-result">
              <p className="flex items-center gap-2 font-semibold"><CheckCircle2 size={16} /> Import done</p>
              <p>{result.created.length} stages created{result.updated.length ? ` · ${result.updated.length} updated` : ''}{result.reused?.length ? ` · ${result.reused.length} reused` : ''}
                {result.workflow_name ? ` · workflow “${result.workflow_name}” (${result.workflow_stages} stages)` : ''} · <b>{result.existing_changed} existing stages changed</b>.</p>
              {result.inactive.length > 0 && <p className="text-amber-800">Created inactive (no roles): {result.inactive.join(', ')}</p>}
              <p className="text-xs">Each new stage can be edited as usual in Stage Management.</p>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 md:grid-cols-[2fr_1.4fr_0.8fr_1.2fr_auto] gap-3 items-end">
                <label className="text-xs font-semibold text-text">File (.xlsx / .csv)
                  <input type="file" accept=".xlsx,.xlsm,.csv" aria-label="Stage sheet file" className="block mt-1 text-sm"
                    onChange={e => { setFile(e.target.files?.[0] ?? null); reset() }} />
                  <span className="block text-[11px] font-normal text-muted mt-1">Columns: Stages · Stage owners · TAT for each stage. <a href={stageImportApi.templateUrl} className="text-primary inline-flex items-center gap-0.5"><Download size={11} />Template</a></span>
                </label>
                <label className="text-xs font-semibold text-text">Client
                  <select className={`${INPUT} mt-1`} value={clientCode} onChange={e => { setClientCode(e.target.value); reset() }} aria-label="Client">
                    <option value="">Choose client…</option>
                    {clients.map(c => <option key={c.code} value={c.code}>{c.name} ({c.code})</option>)}
                  </select>
                </label>
                <label className="text-xs font-semibold text-text">Stage name prefix
                  <input className={`${INPUT} mt-1`} value={prefix} onChange={e => { setPrefix(e.target.value); reset() }} aria-label="Stage name prefix" />
                </label>
                <label className="text-xs font-semibold text-text">Workflow name
                  <input className={`${INPUT} mt-1`} value={workflowName} placeholder="e.g. Springer" onChange={e => { setWorkflowName(e.target.value); reset() }} aria-label="Workflow name" />
                </label>
                <button type="button" disabled={!file || !prefix.trim() || !clientCode || busy} onClick={() => check(preview?.sheet)}
                  className="px-4 py-2 text-sm font-medium rounded-lg bg-primary text-white disabled:opacity-50">
                  {busy && !preview ? 'Reading…' : 'Upload & check'}
                </button>
              </div>

              {preview && (
                <>
                  {(preview.sheets?.length ?? 0) > 1 && (
                    <label className="flex items-center gap-2 text-xs font-semibold text-text">Sheet
                      <select className="px-2 py-1 text-xs border border-border rounded-lg bg-background font-normal" aria-label="Sheet"
                        value={preview.sheet} disabled={busy} onChange={e => { void check(e.target.value) }}>
                        {preview.sheets!.map(s => <option key={s.title} value={s.title}>{s.title} · {s.rows} rows</option>)}
                      </select>
                    </label>
                  )}
                  <div className="flex flex-wrap gap-2 text-xs" data-testid="import-summary">
                    <span className="px-2 py-0.5 rounded-full border border-border">Sheet “{preview.sheet}” · <b>{rows.length}</b> rows</span>
                    {rows.some(r => r.action === 'reuse') && <span className="px-2 py-0.5 rounded-full border border-border">{rows.filter(r => r.action === 'reuse').length} existing {preview.prefix} stage{rows.filter(r => r.action === 'reuse').length === 1 ? '' : 's'} reused — no change</span>}
                    <span className="px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200">{rows.filter(r => r.action === 'create').length} new {preview.prefix} stages</span>
                    {rows.some(r => r.action === 'update') && <span className="px-2 py-0.5 rounded-full bg-blue-50 text-blue-800 border border-blue-200">{rows.filter(r => r.action === 'update').length} update existing {preview.prefix} stages</span>}
                    <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200">0 existing stages changed</span>
                    {rows.some(r => r.action === 'shared') && <span className="px-2 py-0.5 rounded-full border border-border">{rows.filter(r => r.action === 'shared').length} shared stage (Manuscript Analysis)</span>}
                    {problems.length > 0 && <span className="px-2 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200">{problems.length} row{problems.length === 1 ? '' : 's'} need an owner or TAT</span>}
                  </div>

                  <div className="overflow-auto border border-border rounded-xl">
                    <table className="w-full text-xs">
                      <thead className="bg-surface text-[10px] uppercase tracking-wider text-muted">
                        <tr>
                          <th className="px-2 py-2" title="In workflow">WF</th>
                          <th className="px-2 py-2 text-left">#</th>
                          <th className="px-2 py-2 text-left">New stage · sheet name</th>
                          <th className="px-2 py-2 text-left">Owner → user</th>
                          <th className="px-2 py-2 text-left">TAT → read as</th>
                          <th className="px-2 py-2 text-left">78-pp chapter, L1</th>
                          <th className="px-2 py-2 text-left">Roles (who can be assigned)</th>
                          <th className="px-2 py-2 text-left">Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((r, i) => {
                          const off = r.action === 'skip' || r.action === 'duplicate'
                          const editable = r.action === 'create' || r.action === 'update'
                          const bad = editable && (!r.owner_username || !tatRuleIsSet(r.rule))
                          return (
                            <tr key={r.row} className={`border-t border-border align-top ${off ? 'opacity-50' : ''} ${bad ? 'bg-red-50/60' : ''}`} data-testid={`import-row-${r.row}`}>
                              <td className="px-2 py-2 text-center">
                                <input type="checkbox" aria-label={`${r.stage_name} in workflow`} checked={r.in_workflow && !off} disabled={off}
                                  onChange={e => patch(i, { in_workflow: e.target.checked })} />
                              </td>
                              <td className="px-2 py-2 text-muted">{r.row}</td>
                              <td className="px-2 py-2">
                                <b>{r.action === 'shared' || r.action === 'duplicate' ? r.sheet_name : r.stage_name}</b>
                                {r.action !== 'shared' && r.action !== 'duplicate' && <div className="text-[10.5px] text-muted">sheet: {r.sheet_name}</div>}
                                {r.stage_group && (
                                  <div className="mt-0.5 text-[10.5px]" data-testid={`import-group-${r.row}`}>
                                    <span className="rounded-full border border-primary/25 bg-primary/5 px-1.5 text-primary font-medium">{r.stage_group}</span>
                                    {r.current_group && r.current_group !== r.stage_group && (
                                      <span className="ml-1 text-muted">(Stage Master: {r.current_group} — this workflow only)</span>
                                    )}
                                  </div>
                                )}
                              </td>
                              <td className="px-2 py-2 min-w-[200px]">
                                <div className="text-muted">{r.owner_text || '—'} →</div>
                                {editable ? (
                                  <select className="mt-0.5 w-full px-2 py-1 text-xs border border-border rounded-lg bg-background" aria-label={`Owner of ${r.stage_name}`}
                                    value={r.owner_username ?? ''} onChange={e => patch(i, { owner_username: e.target.value || null, owner_flags: [] })}>
                                    <option value="">Pick owner…</option>
                                    {ownerOptions(r).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                                  </select>
                                ) : <b>{r.owner_label || '—'}</b>}
                                {r.owner_role && <div className="text-[10.5px] text-muted">Role: {r.owner_role}</div>}
                                {r.owner_flags.map(f => (
                                  <div key={f} className="mt-1 inline-flex items-start gap-1 rounded-md bg-amber-50 border border-amber-200 px-1.5 py-0.5 text-[10.5px] text-amber-800"><AlertTriangle size={10} className="mt-0.5 shrink-0" />{f}</div>
                                ))}
                              </td>
                              <td className="px-2 py-2 min-w-[220px]">
                                <div>{r.tat_text || '—'}</div>
                                {r.rule && tatRuleIsSet(r.rule)
                                  ? <div className="mt-0.5 flex flex-wrap items-center gap-1"><TatKindChip kind={r.rule.kind} /><span className="text-muted">{r.tat_summary}</span></div>
                                  : <div className="mt-0.5 text-red-700 font-medium">Can’t read — set the TAT</div>}
                                {editable && (
                                  <button type="button" className="text-[11px] text-primary" onClick={() => setEditingTat(editingTat === i ? null : i)}>
                                    {editingTat === i ? 'Done' : 'Edit TAT'}
                                  </button>
                                )}
                                {editingTat === i && (
                                  <div className="mt-2 w-[460px] rounded-lg border border-border p-2 bg-card">
                                    <TatRuleEditor value={r.rule ?? emptyTatRule()} onChange={rule => patch(i, { rule, tat_summary: '' })} />
                                  </div>
                                )}
                              </td>
                              <td className="px-2 py-2 whitespace-nowrap">
                                {r.example_days != null ? <><b>{r.example_days === 0 ? 'Same day' : `${fmtN(r.example_days)} d`}</b><div className="text-[10.5px] text-muted">{r.example_how}</div></> : '—'}
                              </td>
                              <td className="px-2 py-2 min-w-[220px]">
                                {editable ? (
                                  <>
                                    <div className="flex flex-wrap gap-1">
                                      {r.roles.map(role => (
                                        <span key={role} className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200 text-[10px]">
                                          {role}
                                          <button type="button" aria-label={`Remove ${role}`} onClick={() => patch(i, { roles: r.roles.filter(x => x !== role) })}><X size={9} /></button>
                                        </span>
                                      ))}
                                    </div>
                                    <select className="mt-1 px-1.5 py-0.5 text-[11px] border border-border rounded bg-background" value="" aria-label={`Add role to ${r.stage_name}`}
                                      onChange={e => e.target.value && patch(i, { roles: [...r.roles, e.target.value] })}>
                                      <option value="">＋ role</option>
                                      {roleOptions.filter(o => !r.roles.includes(o)).map(o => <option key={o} value={o}>{o}</option>)}
                                    </select>
                                    <div className="text-[10.5px] text-muted mt-0.5">
                                      {r.roles.length === 0 ? <span className="text-amber-700">No roles — created inactive</span>
                                        : r.roles_from ? <>{r.same_name_stage ? 'copied from existing' : 'team roles from'} <b>{r.roles_from}</b></> : "from the owner's role"}
                                    </div>
                                  </>
                                ) : r.action === 'shared' || r.action === 'reuse' ? <span className="text-muted">keeps its current roles</span> : null}
                              </td>
                              <td className="px-2 py-2 min-w-[150px]">
                                {r.action === 'reuse' ? (
                                  <span className="text-[11px] text-emerald-800">Uses existing {r.stage_name} — no change<br /><span className="text-muted">same owner and TAT</span></span>
                                ) : r.action === 'shared' ? (
                                  <span className="text-[11px] text-emerald-800">Uses existing {r.stage_name}<br /><span className="text-muted">not prefixed — the MA-first flow needs this exact stage</span></span>
                                ) : r.action === 'duplicate' ? (
                                  <span className="text-muted">Same as row {r.duplicate_of} — ignored</span>
                                ) : (
                                  <select className="px-2 py-1 text-xs border border-border rounded-lg bg-background" aria-label={`Action for ${r.stage_name}`}
                                    value={r.action === 'skip' ? 'skip' : 'go'}
                                    onChange={e => patch(i, { action: e.target.value === 'skip' ? 'skip' : (preview.rows[i].action === 'update' ? 'update' : 'create') })}>
                                    <option value="go">{preview.rows[i].action === 'update' ? 'Update stage' : '＋ Create stage'}</option>
                                    <option value="skip">Skip</option>
                                  </select>
                                )}
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>

                  <div className="rounded-xl border border-border p-3" data-testid="import-workflow">
                    <p className="text-xs font-semibold text-text mb-1">
                      {workflowName.trim()
                        ? <>Workflow “{workflowName.trim()}” for {preview.client_code} · {chain.length} stages in sheet order</>
                        : <span className="text-muted">No workflow name — only the stages are created.</span>}
                    </p>
                    {workflowName.trim() && (
                      <div className="flex flex-wrap items-center gap-1 text-[11px]">
                        {chain.map((r, k) => (
                          <span key={r.row} className="inline-flex items-center gap-1">
                            <span className="px-2 py-0.5 rounded-md bg-accent text-primary border border-primary/20">{r.stage_name}</span>
                            {k < chain.length - 1 && <span className="text-muted">›</span>}
                          </span>
                        ))}
                      </div>
                    )}
                    {needReplace && (
                      <p className="mt-2 text-xs text-red-700" role="alert">
                        A workflow named “{workflowName.trim()}” already exists — it is not changed. Type another workflow name and press Upload &amp; check.
                      </p>
                    )}
                    <p className="text-[11px] text-muted mt-1">Existing projects keep their current workflow; only projects created or switched to this workflow use these stages.</p>
                  </div>
                </>
              )}
            </>
          )}
          {error && <p className="text-sm text-red-600" role="alert">{error}</p>}
        </div>

        <div className="flex items-center justify-end gap-2 px-6 py-3 border-t border-border">
          {!preview && !result && <span className="mr-auto text-[11px] text-muted flex items-center gap-1"><FileText size={12} /> Nothing is saved until you press Apply.</span>}
          <button type="button" onClick={close} className="px-4 py-2 text-sm rounded-lg border border-border">{result ? 'Close' : 'Cancel'}</button>
          {preview && !result && (
            <button type="button" disabled={!canApply} onClick={apply} className="px-4 py-2 text-sm font-medium rounded-lg bg-primary text-white disabled:opacity-50">
              {busy ? 'Applying…' : `Apply · ${saving.length} stages${workflowName.trim() ? ` + workflow` : ''}`}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
