import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { batchLabel } from '@/utils/batchLabel'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  ArrowLeft,
  CheckCircle2,
  Download,
  ExternalLink,
  FileText,
  FolderOpen,
  Layers,
  Lock,
  RotateCcw,
  Save,
  Send,
  Sparkles,
  Upload,
  AlertTriangle,
} from 'lucide-react'
import { inputsApi, type ParallelStage, type MaAssignablePerson, type MaDraftRowPayload, type MaInputFileRow, type MaInputsPayload, type MaUnmatchedStaging } from '@/api/inputs'
import { projectsApi } from '@/api/projects'
import { chaptersApi } from '@/api/chapters'
import { getApiErrorMessage } from '@/api/client'
import { toast } from '@/store/useToastStore'
import { Button } from '@/components/ui/Button'
import { Spinner } from '@/components/ui/Spinner'
import { useFirstName } from '@/stores/usersStore'
import { MaArtPlanCard } from '@/components/intake/MaArtPlanCard'
import { MaQueriesCard } from '@/components/intake/MaQueriesCard'
import { ParallelStagesPanel } from '@/components/intake/ParallelStagesPanel'
import { Modal } from '@/components/ui/Modal'
import { sampleLabel } from '@/utils/chapterTrack'

const TYPE_OPTIONS: MaInputFileRow['type'][] = ['Manuscript', 'Art', 'Design', 'Cover', 'Sample', 'Other']
const PART_OPTIONS = ['CH', 'FM', 'BM', 'Index', 'Reference', 'Appendix', 'TOC', 'Complete Book', 'PT', 'Spread sheet']
// A client sample is a chapter (CH nn), front / back matter or the whole book: "Ch 03 - Sample", "FM - Sample", …
const SAMPLE_PART_OPTIONS = ['CH', 'FM', 'BM', 'Book']
// Files that go in the complete book's folder under their own name (offered when the client's format has them).
const isBookCompanion = (part: string) => ['bcc', 'keyword'].includes(part.toLowerCase())
const hasPartNo = (type: MaInputFileRow['type']) => type === 'Manuscript' || type === 'Art' || type === 'Sample'

/** Chapter a Sample row becomes ("Ch 03 - Sample"), or '' while the number is missing. */
function sampleRowLabel(row: Pick<MaInputFileRow, 'part' | 'nn'>): string {
  const part = (row.part || 'CH').toUpperCase()
  if (part === 'CH') return /^\d+$/.test((row.nn || '').trim()) && Number(row.nn) > 0 ? sampleLabel(row.nn) : ''
  if (part === 'FM' || part === 'BM') return sampleLabel(part)
  if (part === 'BOOK' || part === 'COMPLETE BOOK') return sampleLabel('Book')
  return ''
}

export function MaInputsPage() {
  const { projectId, clientId } = useParams<{ projectId: string; clientId?: string }>()
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const id = Number(projectId)
  const batchParam = Number(searchParams.get('batch') || '1')
  const batch = Number.isFinite(batchParam) && batchParam > 1 ? batchParam : undefined

  const [payload, setPayload] = useState<MaInputsPayload | null>(null)
  const [rows, setRows] = useState<MaInputFileRow[]>([])
  const [inputsChapterId, setInputsChapterId] = useState<number | null>(null)
  const [assignablePeople, setAssignablePeople] = useState<MaAssignablePerson[]>([])
  const [assigning, setAssigning] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [unmatched, setUnmatched] = useState<MaUnmatchedStaging[]>([])
  const [resolutions, setResolutions] = useState<Record<string, { action: 'new' | 'replace'; file_id?: number }>>({})
  const [dirty, setDirty] = useState(false)
  // CE assessment / Art Analysis owners can't open MA: they get only their parallel stages on the same files
  const [maDenied, setMaDenied] = useState(false)
  // Parallel stages (CE assessment, Art Analysis) as cards in the step row; one form open at a time
  const [parallelCards, setParallelCards] = useState<ParallelStage[]>([])
  const [openParallel, setOpenParallel] = useState<string | null>(null)
  const loadParallelCards = useCallback(() => {
    if (!id) return
    inputsApi.parallelStages(id, batch).then(r => setParallelCards(r.stages || [])).catch(() => setParallelCards([]))
  }, [id, batch])
  useEffect(() => { loadParallelCards() }, [loadParallelCards])
  const fileInputRef = useRef<HTMLInputElement>(null)
  const firstName = useFirstName()
  const rowsRef = useRef<MaInputFileRow[]>([])
  const previewTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const previewSeq = useRef(0)

  useEffect(() => () => { if (previewTimer.current) clearTimeout(previewTimer.current) }, [])

  const projectBackUrl = clientId ? `/clients/${clientId}/projects/${id}` : `/projects/${id}`

  const loadData = useCallback(async () => {
    if (!id) return
    setLoading(true)
    try {
      const [inp, projRes, assignRes] = await Promise.all([
        inputsApi.get(id, batch),
        projectsApi.getById(id).catch(() => null),
        inputsApi.listAssignable(id).catch(() => ({ people: [] })),
      ])
      setPayload(inp)
      previewSeq.current++ // a fresh load wins over any preview still in flight
      rowsRef.current = inp.files || []
      setRows(rowsRef.current)
      setAssignablePeople(assignRes?.people || [])
      setDirty(false)

      const pCode = inp.project_code || projRes?.project?.code || projRes?.project?.project_code
      if (pCode) {
        const chs = await chaptersApi.getByProject(pCode).catch(() => [])
        const hit = chs.find(c => c.chapters === inp.chapter_label)
          ?? chs.find(c => c.chapters.toLowerCase().startsWith('inputs'))
        setInputsChapterId(hit?.id ?? null)
      }
    } catch (err) {
      if ((err as { response?: { status?: number } })?.response?.status === 403) setMaDenied(true)
      else toast.error(getApiErrorMessage(err, 'Failed to load Inputs workspace'))
    } finally {
      setLoading(false)
    }
  }, [id, batch])

  useEffect(() => {
    void loadData()
  }, [loadData])

  const step = payload?.step ?? 'analysis'
  const isDone = step === 'done'
  // Step ③ Queries: "No queries" ticked, or at least one query not mailed yet, before Complete & notify PM.
  const [noQueries, setNoQueries] = useState(false)
  const [unmailedQ, setUnmailedQ] = useState(0)
  const [qReload, setQReload] = useState(0)
  const [confirmComplete, setConfirmComplete] = useState(false)
  const queriesChecked = noQueries || unmailedQ > 0
  const blockedByBatch = payload?.blocked_by_batch ?? null
  const isLockedByPrev = Boolean(blockedByBatch)
  const batchFolder = payload?.batch_folder ?? `batch${batch ?? 1}`
  const batchName = batchLabel(batch ?? 1)
  const prevBatchName = batchLabel(blockedByBatch)
  const isJournal = payload?.format?.kind === 'journal'
  const createdChapters = payload?.created_chapters ?? []
  // An art-only batch can be completed once its art rows are saved (the art chapters are made on Complete).
  const hasBatchArt = payload?.art_plan_mode === 'batch' && (payload?.art_plan?.rows?.length ?? 0) > 0
  // Standard parts plus any extra ones the client's format defines (e.g. BEP: BCC, Keyword).
  const partOptions = useMemo(() => {
    const extra = Object.keys(payload?.rule?.parts ?? {})
      .filter(k => !PART_OPTIONS.some(p => p.toLowerCase() === k.toLowerCase()))
    const companions = extra.filter(isBookCompanion)
    return [
      ...PART_OPTIONS.flatMap(p => (p === 'Complete Book' ? [p, ...companions] : [p])),
      ...extra.filter(k => !isBookCompanion(k)),
    ]
  }, [payload?.rule])
  // With a complete book in the list, BCC / Keyword files are created inside its folder.
  const hasCompleteBook = rows.some(r => !r.not_needed && r.type === 'Manuscript' && r.part === 'Complete Book')

  async function handleAssignBatch(nextAssignee: string) {
    setAssigning(true)
    try {
      await inputsApi.assign(id, { assignee: nextAssignee || null }, batch)
      toast.success(nextAssignee ? `Assigned ${batchName} to ${nextAssignee}` : `Unassigned ${batchName}`)
      await loadData()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to assign batch'))
    } finally {
      setAssigning(false)
    }
  }

  function toDraftPayloads(sourceRows: MaInputFileRow[]): MaDraftRowPayload[] {
    return sourceRows.map(r => ({
      file_id: r.file_id,
      type: r.type,
      part: r.part || (hasPartNo(r.type) ? 'CH' : ''),
      nn: r.nn || '',
      letter: r.letter || '',
      fig: r.fig || '',
      // Only a name the user typed is kept; otherwise the server suggests one from type/part/number.
      new_name: r.edited ? (r.new_name || '') : '',
      not_needed: Boolean(r.not_needed),
      article_author: r.article_author || '',
      article_type: r.article_type || '',
      doi: r.doi || '',
    }))
  }

  function updateRow(fileId: number, patch: Partial<MaInputFileRow>) {
    const next = rowsRef.current.map(r => (r.file_id === fileId ? { ...r, ...patch } : r))
    rowsRef.current = next
    setRows(next)
    setDirty(true)
    schedulePreview()
  }

  // Re-suggest target names and re-check duplicates as soon as Type/Part/No. change (nothing is saved).
  function schedulePreview() {
    if (previewTimer.current) clearTimeout(previewTimer.current)
    previewTimer.current = setTimeout(() => {
      const seq = ++previewSeq.current
      inputsApi.preview(id, toDraftPayloads(rowsRef.current), batch)
        .then(res => {
          if (seq !== previewSeq.current) return
          const byId = new Map((res.files || []).map(f => [f.file_id, f]))
          const merged = rowsRef.current.map(r => {
            const s = byId.get(r.file_id)
            if (!s) return r
            return {
              ...r,
              suggested: s.suggested,
              new_name: r.edited ? r.new_name : s.suggested,
              warnings: s.warnings,
            }
          })
          rowsRef.current = merged
          setRows(merged)
          setPayload(p => (p ? { ...p, errors: res.errors, warnings: res.warnings } : p))
        })
        .catch(() => { /* keep the edits; Save Draft still validates */ })
    }, 300)
  }

  async function handleUploadUpdated(filesList: FileList | null) {
    if (!filesList || filesList.length === 0) return
    setBusy(true)
    try {
      const res = await inputsApi.uploadUpdated(id, Array.from(filesList), batch)
      if (res.added != null) {
        toast.success(`${res.added} file${res.added === 1 ? '' : 's'} added to the Inputs folder`)
      } else {
        toast.success(
          `${res.matched.length} file${res.matched.length === 1 ? '' : 's'} matched & versioned` +
          (res.unmatched.length ? `; ${res.unmatched.length} unmatched need review` : ''),
        )
      }
      if (res.unmatched.length > 0) {
        setUnmatched(res.unmatched)
        const initRes: Record<string, { action: 'new' | 'replace'; file_id?: number }> = {}
        res.unmatched.forEach(u => {
          initRes[u.staging_id] = { action: 'new' }
        })
        setResolutions(initRes)
      }
      await loadData()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to upload updated files'))
    } finally {
      setBusy(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  async function handleResolveUnmatched() {
    if (!unmatched.length) return
    setBusy(true)
    try {
      const body = unmatched.map(u => {
        const sel = resolutions[u.staging_id] ?? { action: 'new' as const }
        return {
          name: u.name,
          action: sel.action,
          staging_id: u.staging_id,
          ...(sel.action === 'replace' && sel.file_id ? { file_id: sel.file_id } : {}),
        }
      })
      const r = await inputsApi.resolveUnmatched(id, body, batch)
      toast.success(`Resolved ${r.resolved} file(s): ${r.added} added, ${r.replaced} replaced`)
      setUnmatched([])
      setResolutions({})
      await loadData()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to resolve unmatched uploads'))
    } finally {
      setBusy(false)
    }
  }

  async function handleToggleNotNeeded(row: MaInputFileRow, val: boolean) {
    if (step === 'analysis') {
      setBusy(true)
      try {
        await inputsApi.patchFile(id, row.file_id, { not_needed: val }, batch)
        await loadData()
      } catch (err) {
        toast.error(getApiErrorMessage(err, 'Failed to update file flag'))
      } finally {
        setBusy(false)
      }
    } else {
      updateRow(row.file_id, { not_needed: val })
    }
  }

  async function handleSetStep(nextStep: 'analysis' | 'prepare') {
    setBusy(true)
    try {
      await inputsApi.setStep(id, nextStep, batch)
      await loadData()
      toast.success(nextStep === 'prepare' ? 'Moved to Step ② Prepare & Rename' : 'Returned to Step ① Analyse')
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to change step'))
    } finally {
      setBusy(false)
    }
  }

  async function handleSaveDraft() {
    setBusy(true)
    try {
      await inputsApi.saveDraft(id, toDraftPayloads(rows), batch)
      setDirty(false)
      await loadData()
      toast.success('Draft saved and validated')
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to save draft'))
    } finally {
      setBusy(false)
    }
  }

  async function handleCreateChapters() {
    setBusy(true)
    try {
      const res = await inputsApi.createChapters(id, toDraftPayloads(rows), batch)
      setDirty(false)
      await loadData()
      toast.success(`Created ${res.created_chapters.length} chapter(s) from Inputs`)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to create chapters'))
    } finally {
      setBusy(false)
    }
  }

  async function handleComplete() {
    setConfirmComplete(false)
    setBusy(true)
    try {
      const res = await inputsApi.complete(id, batch, noQueries)
      setQReload(k => k + 1)
      await loadData()
      const recips = res?.notified_to?.length ? ` (${res.notified_to.join(', ')})` : ''
      toast.success(`Manuscript Analysis completed — PM notified${recips} to plan workflows & schedule`)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to complete Manuscript Analysis'))
    } finally {
      setBusy(false)
    }
  }

  const activeRows = useMemo(() => rows.filter(r => !r.not_needed), [rows])
  const updatedCount = useMemo(
    () => activeRows.filter(r => r.version > 1 || r.status === 'updated' || r.status === 'new').length,
    [activeRows],
  )

  if (loading && !payload) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <Spinner size="lg" />
      </div>
    )
  }

  if (!payload && maDenied) {
    return (
      <div className="p-6 max-w-7xl mx-auto space-y-4" data-testid="parallel-only">
        <div className="flex items-center gap-3 bg-card border border-border rounded-2xl p-4 shadow-sm">
          <button type="button" onClick={() => navigate(projectBackUrl)} className="p-2 rounded-lg hover:bg-surface text-muted hover:text-text" title="Back to Project">
            <ArrowLeft size={18} />
          </button>
          <div className="text-sm font-bold text-text">Project Input · {batchLabel(batch ?? 1)}</div>
        </div>
        <ParallelStagesPanel projectId={id} batch={batch} />
      </div>
    )
  }

  if (!payload) {
    return (
      <div className="p-6 max-w-4xl mx-auto">
        <p className="text-sm text-muted">Inputs workspace unavailable.</p>
        <Link to={projectBackUrl} className="text-xs text-primary hover:underline mt-2 inline-block">
          Back to project
        </Link>
      </div>
    )
  }

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 bg-card border border-border rounded-2xl p-5 shadow-sm">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => navigate(projectBackUrl)}
            className="p-2 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors"
            title="Back to Project"
          >
            <ArrowLeft size={18} />
          </button>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-xl font-bold text-text">
                Project Input · {batchName} — Manuscript Analysis
              </h1>
              <span className="text-xs font-mono px-2 py-0.5 rounded bg-surface border border-border text-text">
                {payload.project_code}
              </span>
              {payload.format && (
                <span className="text-xs px-2 py-0.5 rounded-full bg-primary/10 text-primary font-semibold">
                  Format: {payload.format.name} ({payload.format.kind})
                </span>
              )}
              {payload.due && (
                <span className="text-xs px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 font-medium">
                  Due {payload.due}
                </span>
              )}
              {isDone && (
                <span className="inline-flex items-center gap-1 text-xs px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 font-semibold">
                  <CheckCircle2 size={12} /> MA Done
                </span>
              )}
              {isLockedByPrev && (
                <span className="inline-flex items-center gap-1 text-xs px-2.5 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200 font-semibold">
                  <Lock size={12} /> Waiting for {prevBatchName}
                </span>
              )}
            </div>
            <p className="text-xs text-muted mt-1">
              Step 1: Download &amp; analyse inputs, upload updated versions · Step 2: Rename to client format &amp; create chapters (copies kept in <code>Project Input/{batchFolder}/</code>) · Step 3: Queries for the PM / later teams · Step 4: Complete &amp; send to PM
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {!isDone && assignablePeople.length > 0 && (
            <label className="inline-flex items-center gap-1.5 text-xs text-muted bg-surface border border-border rounded-lg px-2.5 py-1">
              <span>Assigned:</span>
              <select
                value={payload.assignee || ''}
                disabled={assigning}
                onChange={e => handleAssignBatch(e.target.value)}
                aria-label="Assign MA employee"
                className="bg-transparent text-xs font-semibold text-text focus:outline-none"
              >
                <option value="">Unassigned</option>
                {assignablePeople.map(p => (
                  <option key={p.username} value={p.username}>
                    {p.display_name} ({p.open} open)
                  </option>
                ))}
              </select>
            </label>
          )}
          {inputsChapterId && (
            <Link
              to={`/projects/${id}/chapters/${inputsChapterId}`}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border bg-surface hover:bg-accent text-xs font-medium text-text transition-colors"
            >
              <FolderOpen size={13} className="text-primary" />
              Open Project Input/Manuscript Tools
              <ExternalLink size={11} className="opacity-60" />
            </Link>
          )}
          <a
            href={inputsApi.downloadUrl(id, batch)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border bg-card hover:bg-surface text-xs font-medium text-text transition-colors"
          >
            <Download size={13} />
            Download Inputs (.zip)
          </a>
        </div>
      </div>

      {/* Batch Switcher (inside single Project Input folder) */}
      {(payload.batches?.length ?? 0) > 0 && (
        <div className="flex flex-wrap items-center gap-2 bg-card border border-border rounded-xl px-4 py-2.5">
          <span className="text-xs font-semibold text-muted mr-1">Project Input /</span>
          {payload.batches!.map(b => {
            const isActive = (batch ?? 1) === b.batch_no
            const base = clientId ? `/clients/${clientId}/projects/${id}/inputs` : `/projects/${id}/inputs`
            const target = b.batch_no > 1 ? `${base}?batch=${b.batch_no}` : base
            return (
              <button
                key={b.batch_no}
                type="button"
                onClick={() => navigate(target)}
                className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-medium border transition-colors ${
                  isActive
                    ? 'bg-primary text-white border-primary'
                    : 'bg-surface text-text border-border hover:bg-accent'
                }`}
              >
                <FolderOpen size={12} />
                <span title={`Project Input/${b.folder}/`}>{batchLabel(b.batch_no)}</span>
                {b.step === 'done' ? (
                  <CheckCircle2 size={11} className={isActive ? 'text-white' : 'text-emerald-600'} />
                ) : b.blocked_by_batch ? (
                  <Lock size={11} className={isActive ? 'text-white' : 'text-amber-600'} />
                ) : null}
                {b.assignee && (
                  <span className={`text-[10px] ${isActive ? 'opacity-85' : 'text-muted'}`}>
                    · {firstName(b.assignee)}
                  </span>
                )}
              </button>
            )
          })}
        </div>
      )}

      {/* Sequential Lock Warning Banner */}
      {isLockedByPrev && !isDone && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900 flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2 font-medium">
            <Lock size={15} className="text-amber-700 flex-shrink-0" />
            <span>
              Complete <strong>{prevBatchName}</strong> first before preparing, creating chapters, or moving <strong>{batchName}</strong>. You can already review &amp; assign {batchName}.
            </span>
          </div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => navigate(
              (clientId ? `/clients/${clientId}/projects/${id}/inputs` : `/projects/${id}/inputs`)
              + (blockedByBatch && blockedByBatch > 1 ? `?batch=${blockedByBatch}` : ''),
            )}
          >
            Go to {prevBatchName}
          </Button>
        </div>
      )}

      {/* Step Indicator (+ CE assessment / Art Analysis: same files, at the same time) */}
      <div className={`grid grid-cols-1 gap-3 ${({ 0: 'md:grid-cols-4', 1: 'md:grid-cols-3 xl:grid-cols-5', 2: 'md:grid-cols-3 xl:grid-cols-6' } as Record<number, string>)[parallelCards.length] ?? 'md:grid-cols-4 xl:grid-cols-7'}`}>
        {[
          { key: 'analysis', label: '① Analyse & update files', desc: `${updatedCount}/${activeRows.length} updated` },
          { key: 'prepare', label: '② Prepare & create chapters', desc: createdChapters.length ? `${createdChapters.length} chapters ready` : 'Suggest & validate names' },
          { key: 'queries', label: '③ Queries', desc: unmailedQ > 0 ? `${unmailedQ} quer${unmailedQ === 1 ? 'y' : 'ies'} to send` : isDone ? '✓ Sent with the MA mail' : noQueries ? 'No queries ✓' : 'Add queries or tick “No queries”' },
          { key: 'done', label: '④ Complete & notify PM', desc: isDone ? '✓ Sent to PM for planning' : 'Queries go with the mail' },
        ].map((item, idx) => {
          const active =
            (item.key === 'analysis' && step === 'analysis') ||
            (item.key === 'prepare' && step === 'prepare' && createdChapters.length === 0) ||
            (item.key === 'queries' && step === 'prepare' && createdChapters.length > 0) ||
            (item.key === 'done' && step === 'done')
          const completed =
            (item.key === 'analysis' && (step === 'prepare' || step === 'done')) ||
            (item.key === 'prepare' && (step === 'done' || createdChapters.length > 0)) ||
            (item.key === 'queries' && (step === 'done' || (step === 'prepare' && queriesChecked))) ||
            (item.key === 'done' && step === 'done')
          return (
            <div
              key={item.key}
              className={`rounded-xl border p-3.5 transition-all ${
                active
                  ? 'border-primary bg-primary/5 shadow-xs'
                  : completed
                    ? 'border-emerald-200 bg-emerald-50/40'
                    : 'border-border bg-card opacity-75'
              }`}
            >
              <div className="flex items-center justify-between text-xs font-semibold text-text">
                <span>{item.label}</span>
                {completed && item.key !== 'done' && <CheckCircle2 size={14} className="text-emerald-600" />}
              </div>
              <p className="text-[11px] text-muted mt-1">{item.desc}</p>
              {idx === 0 && step === 'prepare' && !isDone && createdChapters.length === 0 && (
                <button
                  type="button"
                  onClick={() => handleSetStep('analysis')}
                  className="text-[11px] text-primary hover:underline mt-1.5 font-medium"
                >
                  ← Back to Analyse
                </button>
              )}
            </div>
          )
        })}
        {parallelCards.map(pc => {
          const done = pc.status === 'done'
          const open = openParallel === pc.stage
          return (
            <button
              key={pc.stage}
              type="button"
              onClick={() => setOpenParallel(o => (o === pc.stage ? null : pc.stage))}
              aria-expanded={open}
              data-testid={`parallel-card-${pc.kind}`}
              className={`text-left rounded-xl border p-3.5 transition-all ${
                open
                  ? 'border-primary bg-primary/5 shadow-xs'
                  : done
                    ? 'border-emerald-200 bg-emerald-50/40 hover:border-emerald-300'
                    : 'border-border bg-card hover:border-primary/50'
              }`}
            >
              <div className="flex items-center justify-between text-xs font-semibold text-text">
                <span>{pc.kind === 'art' ? '🖼' : '✍'} {pc.stage}</span>
                {done && <CheckCircle2 size={14} className="text-emerald-600" />}
              </div>
              <p className="text-[11px] text-muted mt-1">
                {done
                  ? `✓ Done · ${firstName(pc.completed_by || '')}`
                  : `${pc.assignee ? firstName(pc.assignee) : 'Unassigned'} · due ${pc.due}`}
              </p>
              <p className="text-[10.5px] text-primary mt-1 font-medium">{open ? 'Close ▲' : 'Open ▼'}</p>
            </button>
          )
        })}
      </div>

      {openParallel && (
        <ParallelStagesPanel projectId={id} batch={batch} maStep={step} stage={openParallel} onChanged={loadParallelCards} />
      )}

      {/* Where the PM said the files are ("Give path"): instructions only, the folder starts empty */}
      {payload.source_path && (
        <div className="bg-sky-50/70 border border-sky-200 rounded-2xl px-5 py-3 text-xs space-y-1.5" data-testid="ma-source-path">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-sky-900">Files are at:</span>
            <code className="font-mono text-text bg-card border border-border rounded px-2 py-0.5 break-all">{payload.source_path}</code>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                navigator.clipboard?.writeText(payload.source_path || '')
                  .then(() => toast.success('Path copied'))
                  .catch(() => toast.error('Could not copy the path'))
              }}
            >
              Copy
            </Button>
          </div>
          {payload.note && <div className="text-sky-900">Note from {payload.sent_by ? firstName(payload.sent_by) : 'the PM'}: <span className="text-text">{payload.note}</span></div>}
          {payload.files.length === 0 && !isDone && (
            <div className="font-semibold text-amber-800">
              Folder is empty — copy the files from this path and add them with Upload Files below.
            </div>
          )}
        </div>
      )}

      {/* Step ① Toolbar & Unmatched Resolution */}
      {step === 'analysis' && (
        <div className="bg-card border border-border rounded-2xl p-5 shadow-sm space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-text flex items-center gap-2">
                <Sparkles size={15} className="text-primary" />
                Step ① · Analyse inputs &amp; upload updated files
              </h2>
              <p className="text-xs text-muted mt-0.5">
                Upload updated DOCX/art files (or a ZIP). Suffixes like <code>_updated</code>, <code>_MA</code>, <code>_v2</code> and <code>.doc → .docx</code> match automatically.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <input
                ref={fileInputRef}
                type="file"
                multiple
                className="hidden"
                onChange={e => handleUploadUpdated(e.target.files)}
              />
              <Button
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => fileInputRef.current?.click()}
              >
                <Upload size={13} className="mr-1.5" />
                {payload.files.length === 0 ? 'Upload Files' : 'Upload Updated Files'}
              </Button>
              <Button
                size="sm"
                disabled={busy || isLockedByPrev}
                title={isLockedByPrev ? `Complete ${prevBatchName} first` : undefined}
                onClick={() => handleSetStep('prepare')}
              >
                Next: Prepare &amp; Rename →
              </Button>
            </div>
          </div>

          {unmatched.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-amber-800">
                <AlertTriangle size={14} />
                {unmatched.length} unmatched upload(s) need your decision
              </div>
              <div className="space-y-2">
                {unmatched.map(u => {
                  const sel = resolutions[u.staging_id] ?? { action: 'new' }
                  return (
                    <div key={u.staging_id} className="flex flex-wrap items-center gap-3 bg-card border border-border rounded-lg px-3 py-2 text-xs">
                      <span className="font-medium text-text flex-1 min-w-[180px] truncate">{u.name}</span>
                      <select
                        value={sel.action}
                        onChange={e =>
                          setResolutions(prev => ({
                            ...prev,
                            [u.staging_id]: { action: e.target.value as 'new' | 'replace', file_id: prev[u.staging_id]?.file_id },
                          }))
                        }
                        className="rounded border border-border bg-surface px-2 py-1 text-xs"
                      >
                        <option value="new">Add as new input file</option>
                        <option value="replace">Replace an existing file</option>
                      </select>
                      {sel.action === 'replace' && (
                        <select
                          value={sel.file_id ?? ''}
                          onChange={e =>
                            setResolutions(prev => ({
                              ...prev,
                              [u.staging_id]: { action: 'replace', file_id: Number(e.target.value) || undefined },
                            }))
                          }
                          className="rounded border border-border bg-surface px-2 py-1 text-xs max-w-[240px]"
                        >
                          <option value="">Select file to replace…</option>
                          {rows.map(r => (
                            <option key={r.file_id} value={r.file_id}>{r.filename}</option>
                          ))}
                        </select>
                      )}
                    </div>
                  )
                })}
              </div>
              <div className="flex justify-end">
                <Button size="sm" onClick={handleResolveUnmatched} disabled={busy}>
                  Apply Resolutions
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Validation & Gap Banners */}
      {(payload.errors.length > 0 || payload.warnings.length > 0) && step !== 'analysis' && (
        <div className="space-y-2">
          {payload.errors.length > 0 && (
            <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700 space-y-1">
              <div className="font-semibold flex items-center gap-1.5">
                <AlertTriangle size={14} /> Fix these issues before creating chapters:
              </div>
              <ul className="list-disc pl-5 space-y-0.5">
                {payload.errors.map((err, i) => <li key={i}>{err}</li>)}
              </ul>
            </div>
          )}
          {payload.warnings.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800 space-y-0.5">
              {payload.warnings.map((w, i) => <div key={i}>⚠ {w}</div>)}
            </div>
          )}
        </div>
      )}

      {/* Main Files / Prepare Table */}
      <div className="bg-card border border-border rounded-2xl shadow-sm overflow-hidden">
        <div className="px-5 py-3.5 border-b border-border flex flex-wrap items-center justify-between gap-2 bg-surface/40">
          <div className="flex items-center gap-2 text-xs font-semibold text-text">
            <FileText size={14} className="text-primary" />
            <span>Input files ({rows.length})</span>
            {dirty && <span className="text-[11px] text-amber-600 font-normal">· Unsaved edits (click Save Draft or Create Chapters)</span>}
          </div>

          {step === 'prepare' && !isDone && (
            <div className="flex items-center gap-2 flex-wrap">
              <Button variant="outline" size="sm" onClick={handleSaveDraft} disabled={busy || isLockedByPrev}>
                <Save size={13} className="mr-1.5" />
                Save Draft
              </Button>
              <Button
                variant={createdChapters.length ? 'outline' : 'primary'}
                size="sm"
                onClick={handleCreateChapters}
                disabled={busy || isLockedByPrev}
                title={isLockedByPrev ? `Complete ${prevBatchName} first` : undefined}
              >
                <Layers size={13} className="mr-1.5" />
                {createdChapters.length ? 'Sync / Re-check Chapters' : 'Create Chapters (Keep Copy in Input)'}
              </Button>
              <Button
                size="sm"
                disabled={busy || isLockedByPrev || (createdChapters.length === 0 && !hasBatchArt) || !queriesChecked}
                title={
                  isLockedByPrev
                    ? `Complete ${prevBatchName} first`
                    : createdChapters.length === 0 && !hasBatchArt
                      ? 'Create chapters (or save the art for this batch) before completing MA'
                      : !queriesChecked
                        ? 'Step ③ Queries: add at least one query, or tick “No queries for this batch”'
                        : undefined
                }
                onClick={() => setConfirmComplete(true)}
              >
                <Send size={13} className="mr-1.5" />
                Complete &amp; Notify PM
              </Button>
            </div>
          )}
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-surface text-muted uppercase text-[10px] tracking-wider border-b border-border">
              <tr>
                <th className="text-left px-4 py-2.5">Input File</th>
                <th className="text-left px-3 py-2.5">Ver / Status</th>
                {step !== 'analysis' && (
                  <>
                    <th className="text-left px-3 py-2.5">Type</th>
                    <th className="text-left px-3 py-2.5">Part</th>
                    <th className="text-left px-3 py-2.5">No / Letter / Fig</th>
                    {isJournal && <th className="text-left px-3 py-2.5">Journal Tokens</th>}
                    <th className="text-left px-3 py-2.5 min-w-[230px]">Target Filename</th>
                  </>
                )}
                <th className="text-center px-3 py-2.5">Not Needed</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map(row => {
                const isOther = row.type === 'Other' || row.not_needed
                const hasIssue = Boolean(row.warnings && row.warnings.length > 0)
                return (
                  <tr
                    key={row.file_id}
                    className={`${row.not_needed ? 'opacity-50 bg-surface/50' : ''} ${hasIssue ? 'bg-red-50/40' : ''}`}
                  >
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-text">{row.filename}</div>
                      {row.original_filename !== row.filename && (
                        <div className="text-[10px] text-muted">Original: {row.original_filename}</div>
                      )}
                      {hasIssue && (
                        <div className="text-[11px] text-red-600 mt-0.5">{row.warnings!.join(' · ')}</div>
                      )}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap">
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-surface border border-border">
                        v{row.version} · {row.status}
                      </span>
                    </td>

                    {step !== 'analysis' && (
                      <>
                        <td className="px-3 py-2.5">
                          <select
                            disabled={isDone || row.not_needed}
                            value={row.type}
                            onChange={e => {
                              const type = e.target.value as MaInputFileRow['type']
                              const patch: Partial<MaInputFileRow> = { type }
                              // Keep Part valid for the new type (a sample is CH nn / FM / BM / Book).
                              if (type === 'Sample' && !SAMPLE_PART_OPTIONS.includes(row.part || 'CH')) {
                                patch.part = row.part === 'Complete Book' ? 'Book' : 'CH'
                              } else if (type !== 'Sample' && row.part === 'Book') {
                                patch.part = 'Complete Book'
                              }
                              updateRow(row.file_id, patch)
                            }}
                            className="rounded border border-border bg-card px-2 py-1 text-xs"
                          >
                            {TYPE_OPTIONS.map(t => <option key={t} value={t}>{t}</option>)}
                          </select>
                        </td>
                        <td className="px-3 py-2.5">
                          {hasPartNo(row.type) ? (
                            <select
                              disabled={isDone || row.not_needed}
                              value={row.part || 'CH'}
                              onChange={e => updateRow(row.file_id, { part: e.target.value })}
                              className="rounded border border-border bg-card px-2 py-1 text-xs"
                            >
                              {(row.type === 'Sample' ? SAMPLE_PART_OPTIONS : partOptions).map(p => (
                                <option key={p} value={p}>
                                  {row.type === 'Manuscript' && hasCompleteBook && isBookCompanion(p) ? `Complete Book - ${p}` : p}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span className="text-muted">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-1.5">
                            {(row.part === 'CH' || row.part === 'PT' || !row.part) && hasPartNo(row.type) && (
                              <input
                                type="text"
                                disabled={isDone || row.not_needed}
                                value={row.nn}
                                onChange={e => updateRow(row.file_id, { nn: e.target.value })}
                                placeholder="01"
                                className="w-12 rounded border border-border bg-card px-2 py-1 text-xs font-mono"
                              />
                            )}
                            {row.part === 'Appendix' && (
                              <input
                                type="text"
                                disabled={isDone || row.not_needed}
                                value={row.letter ?? ''}
                                onChange={e => updateRow(row.file_id, { letter: e.target.value })}
                                placeholder="A"
                                className="w-12 rounded border border-border bg-card px-2 py-1 text-xs font-mono"
                              />
                            )}
                            {row.type === 'Art' && (
                              <input
                                type="text"
                                disabled={isDone || row.not_needed}
                                value={row.fig ?? ''}
                                onChange={e => updateRow(row.file_id, { fig: e.target.value })}
                                placeholder="1.1"
                                title="Figure number"
                                className="w-14 rounded border border-border bg-card px-2 py-1 text-xs font-mono"
                              />
                            )}
                          </div>
                        </td>
                        {isJournal && (
                          <td className="px-3 py-2.5">
                            <div className="flex items-center gap-1">
                              <input
                                type="text"
                                disabled={isDone || row.not_needed}
                                value={row.article_author ?? ''}
                                onChange={e => updateRow(row.file_id, { article_author: e.target.value })}
                                placeholder="Author"
                                className="w-20 rounded border border-border bg-card px-1.5 py-1 text-[11px]"
                              />
                              <input
                                type="text"
                                disabled={isDone || row.not_needed}
                                value={row.doi ?? ''}
                                onChange={e => updateRow(row.file_id, { doi: e.target.value })}
                                placeholder="DOI"
                                className="w-24 rounded border border-border bg-card px-1.5 py-1 text-[11px]"
                              />
                            </div>
                          </td>
                        )}
                        <td className="px-3 py-2.5">
                          {isOther ? (
                            <span className="text-muted italic">{row.not_needed ? 'Skipped' : 'Stays misc / untouched'}</span>
                          ) : (
                            <div className="flex items-center gap-1.5">
                              <input
                                type="text"
                                disabled={isDone}
                                value={row.new_name}
                                onChange={e => updateRow(row.file_id, { new_name: e.target.value, edited: e.target.value.trim() !== '' })}
                                className={`flex-1 rounded border px-2 py-1 text-xs font-mono ${hasIssue ? 'border-red-400 bg-red-50' : 'border-border bg-card'}`}
                              />
                              {row.type === 'Sample' && sampleRowLabel(row) && (
                                <span
                                  data-testid={`sample-chip-${row.file_id}`}
                                  title="Sample chapter this file creates"
                                  className="whitespace-nowrap rounded-full border border-violet-200 bg-violet-50 px-2 py-0.5 text-[10px] font-semibold text-violet-700"
                                >
                                  {sampleRowLabel(row)}
                                </span>
                              )}
                              {row.suggested && row.new_name !== row.suggested && !isDone && (
                                <button
                                  type="button"
                                  onClick={() => updateRow(row.file_id, { new_name: row.suggested, edited: false })}
                                  title={`Reset to suggested: ${row.suggested}`}
                                  className="p-1 rounded hover:bg-surface text-muted hover:text-primary"
                                >
                                  <RotateCcw size={12} />
                                </button>
                              )}
                            </div>
                          )}
                        </td>
                      </>
                    )}

                    <td className="px-3 py-2.5 text-center">
                      <input
                        type="checkbox"
                        disabled={isDone}
                        checked={row.not_needed}
                        onChange={e => handleToggleNotNeeded(row, e.target.checked)}
                        className="rounded border-border text-primary"
                      />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Art plan for the PM (project-wide): filled into Planning Step A → Art track */}
      {(step !== 'analysis' || payload.art_plan_mode === 'batch') && (
        <MaArtPlanCard
          projectId={id}
          plan={payload.art_plan}
          locked={Boolean(payload.art_plan_locked)}
          onSaved={plan => setPayload(prev => (prev ? { ...prev, art_plan: plan } : prev))}
          mode={payload.art_plan_mode ?? 'plan'}
          batch={batch}
          batchName={batchName}
          batchChapters={payload.batch_chapters ?? []}
          existingArt={payload.existing_art_chapters ?? []}
        />
      )}

      {/* Step ③ Queries: Query Form rows raised from MA (PM inbox / later team's popup) */}
      {step !== 'analysis' && (
        <MaQueriesCard
          projectId={id}
          batch={batch}
          isDone={isDone}
          locked={isLockedByPrev}
          noQueries={noQueries}
          onNoQueriesChange={setNoQueries}
          onUnmailedChange={setUnmailedQ}
          reloadKey={qReload}
        />
      )}

      <Modal
        isOpen={confirmComplete}
        onClose={() => setConfirmComplete(false)}
        onConfirm={() => void handleComplete()}
        title="Complete & notify PM"
        description={unmailedQ > 0
          ? `The MA mail goes to the PM with ${unmailedQ} quer${unmailedQ === 1 ? 'y' : 'ies'} (customer queries and notes to later teams).`
          : 'The MA mail goes to the PM and says “MA found no queries”.'}
        confirmLabel="Complete & send mail"
        loading={busy}
      />

      {/* Created Chapters Summary */}
      {createdChapters.length > 0 && (
        <div className="bg-card border border-emerald-200 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="text-xs font-semibold text-emerald-800 flex items-center gap-1.5">
              <CheckCircle2 size={14} />
              Chapters created ({createdChapters.length}): {createdChapters.join(', ')}
              <span className="ml-2 px-2 py-0.5 rounded-full text-[10px] bg-emerald-100 text-emerald-800 font-medium">
                Copy kept in Project Input/{batchFolder}/ ✓
              </span>
            </div>
            <p className="text-[11px] text-muted">
              {isDone
                ? 'Manuscript Analysis is complete. The PM can now choose workflows and approve the schedule on the Planning page.'
                : 'Chapters created as "Awaiting planning". Click "Complete & Notify PM" above when ready.'}
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={() => navigate(projectBackUrl)}>
            Back to Project
          </Button>
        </div>
      )}
    </div>
  )
}
