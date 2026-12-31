import { useState, useEffect, useMemo, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ArrowLeft, Plus, Trash2, Edit2, ChevronRight, Workflow,
  AlertCircle, Search, GripVertical, Copy, X,
} from 'lucide-react'
import { workflowsApi } from '@/api/workflows'
import { PROJECT_SERVICE_TYPES } from '@/utils/projectTypes'
import type { WorkflowStage, StageEntry, WorkflowTrack, ProjectServiceType } from '@/api/workflows'
import { groupStages, stageGroupOf, blockTitle } from '@/utils/stageGroups'
import { stagesApi } from '@/api/stages'
import { nextRound, roundBase } from '@/utils/stageRounds'
import type { Stage } from '@/api/stages'
import { clientsApi } from '@/api/clients'
import type { Client } from '@/api/clients'
import { projectsApi } from '@/api/projects'
import { toast } from '@/store/useToastStore'
import { Modal, ConfirmDialog } from '@/components/ui/Modal'
import { Input } from '@/components/ui/Input'
import { Button } from '@/components/ui/Button'
import { MultiSelect } from '@/components/ui/MultiSelect'
import { Spinner, FullPageSpinner } from '@/components/ui/Spinner'

// ── Helpers ───────────────────────────────────────────────────────────────────

function orderStages(stages: WorkflowStage[]): WorkflowStage[] {
  if (stages.length === 0) return []
  const first = stages.find(s => !s.previous_stage) ?? stages[0]
  const visited = new Set<number>()
  const result: WorkflowStage[] = []
  let cur: WorkflowStage | undefined = first
  while (cur && !visited.has(cur.id)) {
    visited.add(cur.id)
    result.push(cur)
    cur = stages.find(s => s.stage_name === cur!.next_stage)
  }
  stages.forEach(s => { if (!visited.has(s.id)) result.push(s) })
  return result
}

const TRACK_OPTIONS: { value: WorkflowTrack; label: string }[] = [
  { value: 'manuscript', label: 'Manuscript' },
  { value: 'art', label: 'Art' },
  { value: 'design', label: 'Design' },
  { value: 'cover', label: 'Cover' },
  { value: 'sample', label: 'Sample' },
]

const TRACK_BADGE_CLASS: Record<WorkflowTrack, string> = {
  manuscript: 'bg-sky-50 text-sky-700 border-sky-200',
  art: 'bg-amber-50 text-amber-700 border-amber-200',
  design: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  cover: 'bg-rose-50 text-rose-700 border-rose-200',
  sample: 'bg-violet-50 text-violet-700 border-violet-200',
}

function trackLabel(track: WorkflowTrack): string {
  return TRACK_OPTIONS.find(o => o.value === track)?.label ?? track
}

function serviceTypeLabel(code: string): string {
  return PROJECT_SERVICE_TYPES.find(t => t.code === code)?.label ?? code
}

/** Linked list of the stages; `groups` = this workflow's own group per stage ('' / missing = Stage Master group). */
function buildLinkedList(names: string[], groups: Record<string, string> = {}): StageEntry[] {
  return names.map((name, i) => ({
    stage_name: name,
    previous_stage: i > 0 ? names[i - 1] : null,
    next_stage: i < names.length - 1 ? names[i + 1] : null,
    stage_group: (groups[name] ?? '').trim() || null,
  }))
}

// ── WorkflowModal ─────────────────────────────────────────────────────────────

interface WorkflowModalProps {
  isOpen: boolean
  onClose: () => void
  onSaved: (name: string, stages: WorkflowStage[]) => void
  editName: string | null   // null = create mode
  editStages: WorkflowStage[]
  initName?: string          // pre-fill for clone
  masterStages: Stage[]
  usageCount: number
  clients: Client[]
}

function WorkflowModal({
  isOpen, onClose, onSaved,
  editName, editStages, initName,
  masterStages, usageCount, clients,
}: WorkflowModalProps) {
  const [workflowName, setWorkflowName] = useState('')
  const [description, setDescription] = useState('')
  const [activeStatus, setActiveStatus] = useState(true)
  const [divisionCodes, setDivisionCodes] = useState<string[]>([])
  const [track, setTrack] = useState<WorkflowTrack | ''>('')
  const [projectTypes, setProjectTypes] = useState<ProjectServiceType[]>([])
  /** This workflow's own group per stage (overrides the Stage Master group); '' = use Stage Master. */
  const [groupOverrides, setGroupOverrides] = useState<Record<string, string>>({})
  const [selectedStages, setSelectedStages] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)

  // DnD state
  const dragRef = useRef<{ source: 'available' | 'workflow'; stageName: string; fromIndex: number } | null>(null)
  const [dragOverIdx, setDragOverIdx] = useState(-1)

  // ── Initialise on open ──────────────────────────────────────────────────────

  useEffect(() => {
    if (!isOpen) return
    const src = editName ? editStages : (initName ? editStages : [])
    const ordered = orderStages(src)
    setWorkflowName(editName ?? initName ?? '')
    setDescription(src[0]?.description ?? '')
    setActiveStatus(src[0]?.active_status ?? true)
    setDivisionCodes(src[0]?.division_codes ?? [])
    setTrack(src[0]?.track ?? '')
    setProjectTypes([...(src[0]?.project_types ?? [])])
    setGroupOverrides(Object.fromEntries(src.filter(s => s.stage_group).map(s => [s.stage_name, s.stage_group as string])))
    setSelectedStages(ordered.map(s => s.stage_name))
    setSearch('')
    setErrors({})
  }, [isOpen, editName, editStages, initName])

  // ── Computed ────────────────────────────────────────────────────────────────

  const selectedSet = useMemo(() => new Set(selectedStages), [selectedStages])

  const filteredAvailable = useMemo(() =>
    masterStages
      // a stage already in the workflow stays listed: adding it again adds its next round
      .filter(s => s.active_status && !s.round_of)
      .filter(s => !search || s.stage_name.toLowerCase().includes(search.toLowerCase()))
    , [masterStages, selectedSet, search])

  const masterGroupMap = useMemo(() => {
    const m = new Map(masterStages.map(s => [s.stage_name, s.stage_group ?? null]))
    // a round not saved yet sits in its original's group
    for (const st of selectedStages) if (!m.has(st)) m.set(st, m.get(roundBase(st)) ?? null)
    return m
  }, [masterStages, selectedStages])
  const groupNames = useMemo(() => {
    const all = new Set<string>()
    for (const s of masterStages) if (s.stage_group?.trim()) all.add(s.stage_group.trim())
    for (const g of Object.values(groupOverrides)) if (g.trim()) all.add(g.trim())
    return Array.from(all).sort((a, b) => a.localeCompare(b))
  }, [masterStages, groupOverrides])
  const planningBlocks = useMemo(
    () => groupStages(selectedStages, st => stageGroupOf(st, groupOverrides[st], masterGroupMap)),
    [selectedStages, groupOverrides, masterGroupMap],
  )

  function setGroupOverride(stageName: string, group: string) {
    setGroupOverrides(prev => {
      const next = { ...prev }
      if (group) next[stageName] = group
      else delete next[stageName]
      return next
    })
  }

  function toggleProjectType(code: ProjectServiceType) {
    setProjectTypes(prev => prev.includes(code) ? prev.filter(c => c !== code) : [...prev, code])
  }

  const activeCount = useMemo(
    () => masterStages.filter(s => s.active_status).length,
    [masterStages]
  )

  // ── Stage manipulation ──────────────────────────────────────────────────────

  function addStage(name: string, at?: number) {
    // already in the workflow → the next round ("Design correction · Round 2"), same owner & TAT
    if (selectedStages.some(n => roundBase(n) === roundBase(name))) {
      const round = nextRound(name, selectedStages)
      toast.success(`${roundBase(name)} is already in this workflow — added as ${round.slice(roundBase(name).length + 3)} (same owner & TAT)`)
      name = round
    }
    setSelectedStages(prev => {
      if (prev.includes(name)) return prev
      const next = [...prev]
      if (at !== undefined) next.splice(at, 0, name)
      else next.push(name)
      return next
    })
    setErrors(e => { const n = { ...e }; delete n.stages; return n })
  }

  function removeStage(idx: number) {
    setSelectedStages(prev => prev.filter((_, i) => i !== idx))
  }

  // ── DnD handlers ───────────────────────────────────────────────────────────

  function onDragStartAvailable(e: React.DragEvent, stageName: string) {
    dragRef.current = { source: 'available', stageName, fromIndex: -1 }
    e.dataTransfer.effectAllowed = 'copy'
  }

  function onDragStartWorkflow(e: React.DragEvent, stageName: string, idx: number) {
    dragRef.current = { source: 'workflow', stageName, fromIndex: idx }
    e.dataTransfer.effectAllowed = 'move'
  }

  function onDragOverItem(e: React.DragEvent, idx: number) {
    e.preventDefault()
    e.stopPropagation()
    setDragOverIdx(idx)
  }

  function onDropItem(e: React.DragEvent, targetIdx: number) {
    e.preventDefault()
    e.stopPropagation()
    const drag = dragRef.current
    if (!drag) return
    if (drag.source === 'available') {
      addStage(drag.stageName, targetIdx)
    } else {
      const from = drag.fromIndex
      if (from === targetIdx) { dragRef.current = null; setDragOverIdx(-1); return }
      setSelectedStages(prev => {
        const next = [...prev]
        const [moved] = next.splice(from, 1)
        next.splice(from < targetIdx ? targetIdx - 1 : targetIdx, 0, moved)
        return next
      })
    }
    dragRef.current = null
    setDragOverIdx(-1)
  }

  function onDropZone(e: React.DragEvent) {
    e.preventDefault()
    const drag = dragRef.current
    if (drag?.source === 'available') addStage(drag.stageName)
    dragRef.current = null
    setDragOverIdx(-1)
  }

  // ── Validate & save ─────────────────────────────────────────────────────────

  function validate(): boolean {
    const e: Record<string, string> = {}
    if (!workflowName.trim()) e.workflowName = 'Workflow name is required'
    if (selectedStages.length === 0) e.stages = 'Add at least one stage'
    setErrors(e)
    return Object.keys(e).length === 0
  }

  async function handleSave() {
    if (!validate()) return
    setSaving(true)
    const stages = buildLinkedList(selectedStages, groupOverrides)
    try {
      let saved: WorkflowStage[]
      if (editName) {
        saved = await workflowsApi.update(editName, {
          workflow_name: workflowName.trim(),
          description: description || null,
          active_status: activeStatus,
          division_codes: divisionCodes,
          track,   // '' = Any → server clears it
          project_types: projectTypes,
          stages,
        })
      } else {
        saved = await workflowsApi.create({
          workflow_name: workflowName.trim(),
          description: description || null,
          active_status: activeStatus,
          division_codes: divisionCodes,
          track: track || null,
          project_types: projectTypes,
          stages,
        })
      }
      toast.success(`Workflow "${workflowName.trim()}" ${editName ? 'updated' : 'created'}`)
      onSaved(workflowName.trim(), saved)
      onClose()
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      toast.error(msg ?? 'Failed to save workflow')
    } finally {
      setSaving(false)
    }
  }

  // ── Render ──────────────────────────────────────────────────────────────────

  const modalTitle = editName
    ? `Edit Workflow — ${editName}`
    : initName
      ? `Clone Workflow — ${initName}`
      : 'Create Workflow'

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={modalTitle}
      size="xl"
      footer={
        <div className="flex justify-end gap-3">
          <Button variant="secondary" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button onClick={handleSave} disabled={saving}>
            {saving
              ? <><Spinner size="sm" /> Saving…</>
              : editName ? 'Update Workflow' : 'Create Workflow'}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">

        {/* ── Usage warning ─────────────────────────────────────────────────── */}
        {editName && usageCount > 0 && (
          <div className="flex items-start gap-2 px-4 py-3 bg-amber-50 border border-amber-200 rounded-xl text-amber-700">
            <AlertCircle size={14} className="mt-0.5 flex-shrink-0" />
            <p className="text-xs leading-relaxed">
              This workflow is used by <strong>{usageCount} project{usageCount !== 1 ? 's' : ''}</strong>.
              Editing stages will affect those projects.
            </p>
          </div>
        )}

        {/* ── Workflow info ──────────────────────────────────────────────────── */}
        <div className="grid grid-cols-2 gap-3">
          <Input
            label="Workflow Name"
            required
            value={workflowName}
            onChange={e => { setWorkflowName(e.target.value); setErrors(v => { const n = { ...v }; delete n.workflowName; return n }) }}
            placeholder="e.g. Standard Book Workflow"
            error={errors.workflowName}
          />
          <Input
            label="Description"
            value={description}
            onChange={e => setDescription(e.target.value)}
            placeholder="Optional description"
          />
        </div>

        {/* Active status toggle */}
        <div className="flex items-center justify-between gap-4">
          <label className="inline-flex items-center gap-2.5 cursor-pointer w-fit select-none">
            <button
              type="button"
              role="switch"
              aria-checked={activeStatus}
              onClick={() => setActiveStatus(v => !v)}
              className={`relative w-9 h-5 rounded-full transition-colors ${activeStatus ? 'bg-primary' : 'bg-border'}`}
            >
              <span className={`absolute top-0.5 left-0.5 w-4 h-4 bg-white rounded-full shadow transition-transform ${activeStatus ? 'translate-x-4' : ''}`} />
            </button>
            <span className="text-xs font-medium text-text">{activeStatus ? 'Active' : 'Inactive'}</span>
          </label>
        </div>

        {/* Track */}
        <div className="flex flex-col gap-1">
          <label htmlFor="workflow-track" className="text-xs font-medium text-text">Track</label>
          <select
            id="workflow-track"
            value={track}
            onChange={e => setTrack(e.target.value as WorkflowTrack | '')}
            className="w-full px-3 py-2 text-sm bg-card border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30"
          >
            <option value="">Any</option>
            {TRACK_OPTIONS.map(o => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
          <p className="text-[11px] text-muted">
            {track === 'sample'
              ? "Listed in the project page's \"Add sample\" dialog for the selected clients."
              : track
                ? `Used for the ${trackLabel(track)} track.`
                : 'Not tied to a specific track.'}
          </p>
        </div>

        {/* Project types */}
        <div className="flex flex-col gap-1" data-testid="workflow-project-types">
          <span className="text-xs font-medium text-text">Use for project types</span>
          <div className="flex flex-wrap gap-1.5">
            {PROJECT_SERVICE_TYPES.map(t => {
              const on = projectTypes.includes(t.code)
              return (
                <button
                  key={t.code}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggleProjectType(t.code)}
                  className={`px-2.5 py-1 text-xs rounded-full border transition-colors ${on
                    ? 'bg-primary text-white border-primary'
                    : 'bg-card text-text border-border hover:border-primary/40'}`}
                >
                  {t.label}
                </button>
              )
            })}
          </div>
          <p className="text-[11px] text-muted">
            {projectTypes.length === 0
              ? 'Not chosen automatically. After MA, projects of the clients above pick it only by hand.'
              : `After MA, ${track ? `the ${trackLabel(track)} track of ` : ''}projects of these types (for the clients below) use this workflow automatically.`}
          </p>
        </div>

        {/* Client Access by Division */}
        <div className="flex flex-col gap-1">
          <MultiSelect
            label="Client Access (Select clients for this workflow)"
            placeholder="Select clients..."
            options={(() => {
              const seen = new Set<string>()
              const opts: { value: string; label: string }[] = []
              for (const c of clients) {
                if (c.division && !seen.has(c.division)) {
                  seen.add(c.division)
                  const name = c.name_company || c.company || c.division
                  opts.push({ value: c.division, label: `${name} (${c.division})` })
                }
              }
              return opts.sort((a, b) => a.label.localeCompare(b.label))
            })()}
            value={divisionCodes}
            onChange={vals => setDivisionCodes(vals)}
          />
          <p className="text-[11px] text-muted">
            {divisionCodes.length === 0
              ? 'This workflow is currently available to all clients & divisions.'
              : `Enabled for ${divisionCodes.length} selected division${divisionCodes.length !== 1 ? 's' : ''}: ${divisionCodes.join(', ')}.`}
          </p>
        </div>

        {/* ── Flow preview ───────────────────────────────────────────────────── */}
        {selectedStages.length > 0 && (
          <div className="flex items-center flex-wrap gap-1 px-4 py-2.5 bg-accent/40 rounded-xl border border-primary/20">
            <span className="text-xs font-semibold text-primary mr-1 flex-shrink-0">Flow:</span>
            {selectedStages.map((name, i) => (
              <span key={name + i} className="flex items-center gap-1">
                <span className="text-xs font-medium text-text bg-card border border-border px-2 py-0.5 rounded-lg whitespace-nowrap">
                  {name}
                </span>
                {i < selectedStages.length - 1 && (
                  <ChevronRight size={12} className="text-muted flex-shrink-0" />
                )}
              </span>
            ))}
          </div>
        )}

        {/* ── Planning preview: one row per stage group ─────────────────────── */}
        {selectedStages.length > 0 && (
          <div className="flex items-start flex-wrap gap-1 px-4 py-2.5 bg-background rounded-xl border border-border" data-testid="planning-shows">
            <span className="text-xs font-semibold text-muted mr-1 flex-shrink-0 py-0.5">Planning shows:</span>
            {planningBlocks.map((b, i) => (
              <span
                key={`${b.label}-${i}`}
                title={b.stages.join(' → ')}
                className={`text-xs px-2 py-0.5 rounded-lg border whitespace-nowrap ${b.group
                  ? 'bg-primary/5 border-primary/25 text-primary font-medium'
                  : 'bg-card border-dashed border-border text-muted'}`}
              >
                {blockTitle(b)}{b.group && <span className="opacity-70"> · {b.stages.length}</span>}
              </span>
            ))}
          </div>
        )}

        {/* ── Split panels ───────────────────────────────────────────────────── */}
        <div className="flex gap-3 h-[390px]">

          {/* Left: Available stages */}
          <div className="w-56 flex flex-col border border-border rounded-xl overflow-hidden bg-surface flex-shrink-0">
            <div className="px-3 py-2.5 border-b border-border bg-background flex-shrink-0">
              <p className="text-[10px] font-semibold text-muted uppercase tracking-wider mb-2">
                Available Stages
              </p>
              <div className="relative">
                <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
                <input
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="Search stages…"
                  className="w-full pl-7 pr-2 py-1.5 text-xs bg-card border border-border rounded-lg text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/30"
                />
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-2 flex flex-col gap-0.5">
              {filteredAvailable.length === 0 ? (
                <p className="text-xs text-muted text-center py-8 italic">
                  {search ? 'No stages match' : 'All stages added'}
                </p>
              ) : filteredAvailable.map(stage => (
                <div
                  key={stage.id}
                  draggable
                  onDragStart={e => onDragStartAvailable(e, stage.stage_name)}
                  onClick={() => addStage(stage.stage_name)}
                  className="flex items-center gap-2 px-2.5 py-2 rounded-lg cursor-grab active:cursor-grabbing hover:bg-card border border-transparent hover:border-primary/20 text-xs font-medium text-text transition-colors group"
                >
                  <GripVertical size={11} className="text-muted group-hover:text-primary flex-shrink-0" />
                  <span className="flex-1 truncate">{stage.stage_name}</span>
                  {selectedSet.has(stage.stage_name) && (
                    <span className="text-[9.5px] px-1.5 rounded-full bg-violet-50 text-violet-700 border border-violet-200 flex-shrink-0"
                      title="Already in this workflow — adding it again adds the next round">
                      ↻ {nextRound(stage.stage_name, selectedStages).slice(stage.stage_name.length + 3)}
                    </span>
                  )}
                  <Plus size={11} className="text-primary flex-shrink-0 opacity-0 group-hover:opacity-100 transition-opacity" />
                </div>
              ))}
            </div>

            <div className="px-3 py-2 border-t border-border bg-background flex-shrink-0">
              <p className="text-[10px] text-muted">
                {selectedStages.length} of {activeCount} added
              </p>
            </div>
          </div>

          {/* Right: Workflow builder */}
          <div
            className="flex-1 flex flex-col border border-border rounded-xl overflow-hidden bg-surface"
            onDragOver={e => { e.preventDefault(); if (dragRef.current?.source === 'available') setDragOverIdx(selectedStages.length) }}
            onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragOverIdx(-1) }}
            onDrop={onDropZone}
          >
            <div className="px-3 py-2.5 border-b border-border bg-background flex-shrink-0 flex items-center justify-between">
              <p className="text-[10px] font-semibold text-muted uppercase tracking-wider">
                Workflow Builder
              </p>
              <span className="text-[10px] text-muted">
                {selectedStages.length} stage{selectedStages.length !== 1 ? 's' : ''}
              </span>
            </div>

            {errors.stages && (
              <div className="px-3 py-2 bg-red-50 border-b border-red-100 flex-shrink-0">
                <p className="text-xs text-red-500 flex items-center gap-1">
                  <AlertCircle size={11} />{errors.stages}
                </p>
              </div>
            )}

            <div className="flex-1 overflow-y-auto p-2">
              {selectedStages.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center gap-2 text-muted">
                  <Workflow size={28} className="opacity-20" />
                  <p className="text-xs text-center">
                    Drag stages from the left<br />or click a stage to add it
                  </p>
                </div>
              ) : (
                <div className="flex flex-col gap-0.5">
                  {selectedStages.map((stageName, i) => (
                    <div key={stageName + i}>
                      {/* Drop indicator before this item */}
                      {dragOverIdx === i && dragRef.current?.source === 'available' && (
                        <div className="h-0.5 bg-primary rounded-full mx-1 mb-1" />
                      )}
                      <div
                        draggable
                        onDragStart={e => onDragStartWorkflow(e, stageName, i)}
                        onDragOver={e => onDragOverItem(e, i)}
                        onDrop={e => onDropItem(e, i)}
                        onDragEnd={() => { dragRef.current = null; setDragOverIdx(-1) }}
                        className={`flex items-center gap-2 px-2.5 py-2 rounded-lg border text-xs font-medium transition-colors cursor-grab active:cursor-grabbing ${dragOverIdx === i && dragRef.current?.source === 'workflow'
                          ? 'border-primary bg-accent/50'
                          : 'border-border bg-card hover:border-primary/30'
                          }`}
                      >
                        <GripVertical size={11} className="text-muted flex-shrink-0" />
                        <span className="w-5 h-5 rounded-full bg-primary/10 text-primary text-[10px] font-bold flex items-center justify-center flex-shrink-0">
                          {i + 1}
                        </span>
                        <span className="flex-1 text-text truncate">{stageName}</span>
                        <select
                          aria-label={`Group for ${stageName}`}
                          value={groupOverrides[stageName] ?? ''}
                          onChange={e => setGroupOverride(stageName, e.target.value)}
                          onClick={e => e.stopPropagation()}
                          onMouseDown={e => e.stopPropagation()}
                          draggable={false}
                          title="Planning-page group for this stage in this workflow"
                          className={`max-w-[11rem] px-1.5 py-0.5 text-[11px] rounded-md border bg-card ${groupOverrides[stageName]
                            ? 'border-primary/50 text-primary font-semibold'
                            : 'border-border text-muted'}`}
                        >
                          <option value="">{masterGroupMap.get(stageName) ? `${masterGroupMap.get(stageName)} (Stage Master)` : 'No group'}</option>
                          {groupNames.map(g => <option key={g} value={g}>{g}</option>)}
                        </select>
                        <button
                          type="button"
                          onClick={e => { e.stopPropagation(); removeStage(i) }}
                          className="p-1 rounded hover:bg-red-50 hover:text-red-500 text-muted transition-colors flex-shrink-0"
                        >
                          <X size={11} />
                        </button>
                      </div>
                    </div>
                  ))}

                  {/* Drop indicator at end */}
                  {dragOverIdx === selectedStages.length && dragRef.current?.source === 'available' && (
                    <div className="h-0.5 bg-primary rounded-full mx-1 mt-1" />
                  )}
                </div>
              )}
            </div>
          </div>

        </div>
      </div>
    </Modal>
  )
}

// ── Flow chip (in table) ──────────────────────────────────────────────────────

function FlowChip({ stages }: { stages: WorkflowStage[] }) {
  const ordered = orderStages(stages)
  if (ordered.length === 0) return <span className="text-xs text-muted italic">No stages</span>
  return (
    <div className="flex items-center flex-wrap gap-1">
      {ordered.map((s, i) => (
        <span key={s.id} className="flex items-center gap-1">
          <span className="text-xs bg-accent text-primary border border-primary/20 rounded-md px-2 py-0.5 font-medium whitespace-nowrap">
            {s.stage_name}
          </span>
          {i < ordered.length - 1 && <ChevronRight size={11} className="text-muted flex-shrink-0" />}
        </span>
      ))}
    </div>
  )
}

// ── Main Page ─────────────────────────────────────────────────────────────────

export function WorkflowManagement() {
  const navigate = useNavigate()

  const [workflowMap, setWorkflowMap] = useState<Map<string, WorkflowStage[]>>(new Map())
  const [masterStages, setMasterStages] = useState<Stage[]>([])
  const [clients, setClients] = useState<Client[]>([])
  const [projectUsage, setProjectUsage] = useState<Map<string, number>>(new Map())
  const [loading, setLoading] = useState(true)

  // Modal state
  const [modalOpen, setModalOpen] = useState(false)
  const [editName, setEditName] = useState<string | null>(null)
  const [cloneName, setCloneName] = useState<string | undefined>(undefined)

  // Delete confirm
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [deleteLoading, setDeleteLoading] = useState(false)

  // Track filter: 'all' | a track | 'any' (no track set)
  const [trackFilter, setTrackFilter] = useState<'all' | 'any' | WorkflowTrack>('all')

  useEffect(() => {
    Promise.all([
      workflowsApi.getAllStages().catch(() => [] as WorkflowStage[]),
      stagesApi.list().catch(() => { toast.error('Failed to load stages from stage master'); return [] as Stage[] }),
      clientsApi.list().catch(() => [] as Client[]),
      projectsApi.list().then(res => res.projects).catch(() => []),
    ]).then(([allStages, stages, clientList, projects]) => {
      const map = new Map<string, WorkflowStage[]>()
      for (const s of allStages) {
        const list = map.get(s.workflow_name) ?? []
        list.push(s)
        map.set(s.workflow_name, list)
      }
      setWorkflowMap(map)
      setMasterStages(stages)
      setClients(clientList)

      const usage = new Map<string, number>()
      for (const p of projects) {
        const wfType = p.workflow_name
        if (wfType) {
          usage.set(wfType, (usage.get(wfType) ?? 0) + 1)
        }
      }
      setProjectUsage(usage)
    })
      .catch(() => toast.error('Failed to load workflows'))
      .finally(() => setLoading(false))
  }, [])

  function openCreate() {
    setEditName(null)
    setCloneName(undefined)
    setModalOpen(true)
  }

  function openEdit(name: string) {
    setEditName(name)
    setCloneName(undefined)
    setModalOpen(true)
  }

  function openClone(name: string) {
    setEditName(null)
    setCloneName(`${name} (copy)`)
    setModalOpen(true)
  }

  function handleSaved(name: string, stages: WorkflowStage[]) {
    setWorkflowMap(prev => {
      const next = new Map(prev)
      if (editName && editName !== name) next.delete(editName)
      next.set(name, stages)
      return next
    })
  }

  async function handleDelete(name: string) {
    setDeleteLoading(true)
    try {
      await workflowsApi.delete(name)
      setWorkflowMap(prev => { const n = new Map(prev); n.delete(name); return n })
      toast.success(`Workflow "${name}" deleted`)
    } catch {
      toast.error('Failed to delete workflow')
    } finally {
      setDeleteLoading(false)
      setConfirmDelete(null)
    }
  }

  const clientNameMap = useMemo(() => {
    const map = new Map<string, string>()
    for (const c of clients) {
      if (c.division && !map.has(c.division)) {
        const name = c.name_company || c.company || c.division
        map.set(c.division, name)
      }
    }
    return map
  }, [clients])

  const divisionLabelMap = useMemo(() => {
    const map = new Map<string, string>()
    for (const c of clients) {
      if (c.division && !map.has(c.division)) {
        const name = c.name_company || c.company || c.division
        map.set(c.division, `${name} (${c.division})`)
      }
    }
    return map
  }, [clients])

  const workflows = useMemo(() => Array.from(workflowMap.entries()), [workflowMap])

  const visibleWorkflows = useMemo(() => {
    if (trackFilter === 'all') return workflows
    return workflows.filter(([, stages]) => {
      const t = stages[0]?.track ?? null
      return trackFilter === 'any' ? !t : t === trackFilter
    })
  }, [workflows, trackFilter])

  const cloneStages = useMemo(() => {
    if (!cloneName) return []
    const original = cloneName.replace(/ \(copy\)$/, '')
    return workflowMap.get(original) ?? []
  }, [cloneName, workflowMap])

  if (loading) return <FullPageSpinner />

  return (
    <div className="flex flex-col gap-6 p-6 min-h-full">

      {/* Header */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate('/settings')}
            className="p-2 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors"
          >
            <ArrowLeft size={18} />
          </button>
          <div className="flex items-center gap-3">
            <div className="p-2 bg-accent rounded-lg">
              <Workflow size={20} className="text-primary" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-text">Workflow Builder</h1>
              <p className="text-sm text-muted">
                {workflows.length} workflow{workflows.length !== 1 ? 's' : ''} configured
              </p>
            </div>
          </div>
        </div>
        <Button onClick={openCreate} leftIcon={<Plus size={15} />}> Create Workflow</Button>
      </div>

      {/* Filters */}
      <div className="flex items-center gap-2">
        <label htmlFor="workflow-track-filter" className="text-xs font-medium text-muted">Track</label>
        <select
          id="workflow-track-filter"
          value={trackFilter}
          onChange={e => setTrackFilter(e.target.value as 'all' | 'any' | WorkflowTrack)}
          className="px-3 py-1.5 text-xs bg-card border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30"
        >
          <option value="all">All</option>
          {TRACK_OPTIONS.map(o => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
          <option value="any">Any</option>
        </select>
        {trackFilter !== 'all' && (
          <span className="text-xs text-muted">
            Showing {visibleWorkflows.length} of {workflows.length}
          </span>
        )}
      </div>

      {/* Table */}
      <div className="bg-card rounded-xl border border-border shadow-sm overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-background">
              {['Workflow Name', 'Stages', 'Flow', 'Client Access', 'Actions'].map(h => (
                <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wide whitespace-nowrap">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {workflows.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-16 text-center">
                  <div className="flex flex-col items-center gap-2 text-muted">
                    <Workflow size={32} className="opacity-30" />
                    <p className="text-sm">No workflows yet. Create your first workflow.</p>
                    <button
                      onClick={openCreate}
                      className="mt-1 text-xs font-medium text-primary hover:underline"
                    >
                      + Create Workflow
                    </button>
                  </div>
                </td>
              </tr>
            ) : visibleWorkflows.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-10 text-center text-sm text-muted">
                  No workflows match the selected track.
                </td>
              </tr>
            ) : visibleWorkflows.map(([name, stages]) => {
              const usage = projectUsage.get(name) ?? 0
              const wfTrack = stages[0]?.track ?? null
              const desc = stages[0]?.description
              const active = stages[0]?.active_status ?? true
              const divs = stages[0]?.division_codes ?? []
              return (
                <tr key={name} className="hover:bg-background/60 transition-colors">
                  <td className="px-4 py-3">
                    <div className="flex flex-col gap-0.5">
                      <div className="flex items-center gap-2">
                        <p className="font-medium text-text">{name}</p>
                        {!active && (
                          <span className="text-[10px] px-1.5 py-0.5 bg-border text-muted rounded font-medium">
                            Inactive
                          </span>
                        )}
                        {wfTrack && (
                          <span
                            className={`text-[10px] px-1.5 py-0.5 border rounded font-medium ${TRACK_BADGE_CLASS[wfTrack] ?? 'bg-surface text-muted border-border'}`}
                            title={`Track: ${trackLabel(wfTrack)}`}
                          >
                            {trackLabel(wfTrack)}
                          </span>
                        )}
                      </div>
                      {(stages[0]?.project_types?.length ?? 0) > 0 && (
                        <div className="flex flex-wrap gap-1" data-testid={`workflow-types-${name}`}>
                          {stages[0]!.project_types!.map(t => (
                            <span key={t} className="text-[10px] px-1.5 py-0.5 rounded-full border border-primary/25 bg-primary/5 text-primary font-medium">
                              {serviceTypeLabel(t)}
                            </span>
                          ))}
                        </div>
                      )}
                      {desc && <p className="text-xs text-muted truncate max-w-xs">{desc}</p>}
                      {usage > 0 && (
                        <p className="text-[10px] text-amber-600">
                          Used by {usage} project{usage !== 1 ? 's' : ''}
                        </p>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <span className="text-xs bg-surface border border-border px-2 py-0.5 rounded-full font-medium text-muted">
                      {stages.length} stage{stages.length !== 1 ? 's' : ''}
                    </span>
                  </td>
                  <td className="px-4 py-3 max-w-sm">
                    <FlowChip stages={stages} />
                  </td>
                  <td className="px-4 py-3">
                    {divs.length === 0 ? (
                      <span className="text-xs text-muted italic">
                        No clients configured
                      </span>
                    ) : (
                      <div className="flex flex-wrap gap-1 max-w-[280px]">
                        {divs.map(d => {
                          const clientName = clientNameMap.get(d) ?? d
                          return (
                            <span
                              key={d}
                              className="inline-flex items-center text-xs bg-accent text-primary border border-primary/20 px-2 py-0.5 rounded-md font-semibold"
                              title={divisionLabelMap.get(d) ?? d}
                            >
                              {clientName}
                            </span>
                          )
                        })}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-1.5">
                      <button
                        onClick={() => openEdit(name)}
                        className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-primary bg-accent rounded-lg hover:bg-primary hover:text-white transition-colors"
                      >
                        <Edit2 size={12} /> Edit
                      </button>
                      <button
                        onClick={() => openClone(name)}
                        className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-muted bg-surface border border-border rounded-lg hover:bg-background transition-colors"
                      >
                        <Copy size={12} /> Clone
                      </button>
                      <button
                        onClick={() => setConfirmDelete(name)}
                        className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-red-600 bg-red-50 rounded-lg hover:bg-red-600 hover:text-white transition-colors"
                      >
                        <Trash2 size={12} /> Delete
                      </button>
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Workflow modal */}
      <WorkflowModal
        isOpen={modalOpen}
        onClose={() => setModalOpen(false)}
        onSaved={handleSaved}
        editName={editName}
        editStages={editName ? (workflowMap.get(editName) ?? []) : cloneStages}
        initName={cloneName}
        masterStages={masterStages}
        usageCount={editName ? (projectUsage.get(editName) ?? 0) : 0}
        clients={clients}
      />

      {/* Delete confirm */}
      <ConfirmDialog
        isOpen={confirmDelete !== null}
        title="Delete Workflow"
        message={`Delete "${confirmDelete}" and all its stages? This cannot be undone.${(projectUsage.get(confirmDelete ?? '') ?? 0) > 0
          ? ` This workflow is used by ${projectUsage.get(confirmDelete ?? '')} project(s).`
          : ''
          }`}
        confirmLabel="Delete"
        onConfirm={() => confirmDelete && handleDelete(confirmDelete)}
        onClose={() => setConfirmDelete(null)}
        loading={deleteLoading}
      />
    </div>
  )
}
