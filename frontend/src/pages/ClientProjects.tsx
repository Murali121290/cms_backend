import { pmCandidates } from '@/utils/pmRoles'
import { canEditProjectInfo } from '@/utils/projectEdit'
import { IntakeChip } from '@/components/intake/IntakeChip'
import { useState, useEffect, useMemo, useRef } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  ArrowLeft, Search, FolderOpen, BookOpen, BookMarked,
  Layers, Zap, CheckCircle2, Clock, Plus, Info, Edit2, CalendarDays, ChevronRight, AlertCircle, Trash2, User as UserIcon,
  History, ArrowRight, Calendar, AlertTriangle
} from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { ViewSwitcher } from '@/components/ui/ViewSwitcher'
import { useViewMode } from '@/hooks/useViewMode'
import { clientsApi, type Client } from '@/api/clients'
import { projectsApi, type Project } from '@/api/projects'
import { chaptersApi, type Chapter } from '@/api/chapters'
import { stageDetailsApi, type StageDetail } from '@/api/stageDetails'
import { usersApi, type User } from '@/api/users'
import { toast } from '@/store/useToastStore'
import { useRBAC } from '@/hooks/useRBAC'
import { ROLE_PERMISSIONS } from '@/config/rbacConfig'
import { Badge, statusToBadge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Spinner, FullPageSpinner } from '@/components/ui/Spinner'
import { ProjectInfoModal } from './ProjectInfoModal'
import { ProjectBookMapModal } from './ProjectBookMapModal'
import { useUsersStore } from '@/stores/usersStore'
import { formatDate, formatDateTime } from '@/utils/dateUtils'
import { uiPaths } from '@/utils/appPaths'
import { isSampleChapter } from '@/utils/chapterTrack'
import { NewTrialDialog } from '@/features/projects/tracks/NewTrialDialog'

function TrialChip({ project, className = '' }: { project: Project; className?: string }) {
  if (project.kind !== 'trial') return null
  return (
    <span title="Trial project: sample work before the book is awarded (not in production reports)"
      className={`text-[10px] font-semibold rounded px-1.5 py-0.5 bg-amber-500/10 text-amber-700 border border-amber-500/30 ${className}`}>
      Trial
    </span>
  )
}
import {
  ChapterStatusBlock, PageChips, ExtraTableCells, EXTRA_TABLE_HEADERS, RowLink,
  HISTORY_TOOLTIP, PAGES_TOOLTIP, blockedByPlanning,
} from '@/components/projects/ProjectListExtras'

// ── Helpers ───────────────────────────────────────────────────────────────────

function clientDisplayName(c: Client): string {
  if (c.name_company) return c.name_company
  if (c.company) return c.company
  if (c.first_name || c.surname) return [c.first_name, c.surname].filter(Boolean).join(' ')
  if (c.division) return c.division
  return `Client #${c.id}`
}

const PROJECT_TYPE_LABEL_MAP: Record<string, string> = {
  TX: 'Text-TX',
  FB: 'Full Book-FB',
  ANC: 'Ancillary content - ANC',
  PPT: 'PPT',
  ART: 'ART',
  'Text-TX': 'Text-TX',
  'Full Book-FB': 'Full Book-FB',
  'Ancillary content - ANC': 'Ancillary content - ANC',
}

function projectLabel(p: Project): string {
  return p.project_title || p.project_code || `Project #${p.id}`
}

function getUserDisplayName(user_name: string | null | undefined, users: User[]): string {
  if (!user_name) return '— Unassigned —'
  const u = users.find(x => x.user_name === user_name || x.email === user_name)
  if (u) {
    const fn = (u.first_name || '').trim()
    const ln = (u.last_name || '').trim()
    const full = `${fn} ${ln}`.trim()
    if (full) return full
  }
  return user_name
}

// ── Summary Widget ────────────────────────────────────────────────────────────

function SummaryWidget({ icon: Icon, label, value, iconCls, onClick, active }: {
  icon: React.ElementType
  label: string
  value: number | string
  iconCls: string
  onClick?: () => void
  active?: boolean
}) {
  return (
    <div
      onClick={onClick}
      className={`bg-card rounded-xl border px-5 py-4 flex items-center gap-4 shadow-sm transition-all flex-1 min-w-0 ${onClick ? 'cursor-pointer hover:shadow-md' : ''
        } ${active ? 'border-primary ring-1 ring-primary/30' : 'border-border'}`}
    >
      <div className={`p-2.5 rounded-xl bg-surface ${iconCls}`}>
        <Icon size={18} />
      </div>
      <div>
        <p className="text-2xl font-bold text-text">{value}</p>
        <p className="text-xs text-muted mt-0.5">{label}</p>
      </div>
    </div>
  )
}

// ── Chapter Stage Breakdown ───────────────────────────────────────────────────

function StageBreakdown({ chapters }: { chapters: Chapter[] }) {
  const byStage = useMemo(() => {
    const map = new Map<string, Chapter[]>()
    for (const ch of chapters) {
      const stage = ch.stage_name || 'No Stage'
      if (!map.has(stage)) map.set(stage, [])
      map.get(stage)!.push(ch)
    }
    return map
  }, [chapters])

  if (byStage.size === 0) return (
    <p className="text-xs text-muted italic">No chapters assigned</p>
  )

  return (
    <div className="flex flex-wrap gap-1.5 mt-1">
      {Array.from(byStage.entries()).map(([stage, chs]) => {
        const done = chs.filter(c => c.status === 'complete').length
        return (
          <span
            key={stage}
            className="inline-flex items-center gap-1 text-xs bg-surface border border-border rounded-md px-2 py-0.5 text-muted"
            title={`${done}/${chs.length} complete`}
          >
            <span className="font-medium text-text">{stage}</span>
            <span className="text-muted">({chs.length})</span>
          </span>
        )
      })}
    </div>
  )
}

// ── Premium PM Dropdown ───────────────────────────────────────────────────────

function PremiumPmDropdown({
  value,
  onChange,
  pmUsers,
  disabled
}: {
  value: string
  onChange: (val: string) => void
  pmUsers: User[]
  disabled?: boolean
}) {
  const [isOpen, setIsOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const popoverRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function onClickOutside(e: MouseEvent) {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setIsOpen(false)
      }
    }
    if (isOpen) document.addEventListener('mousedown', onClickOutside)
    if (!isOpen) setSearchQuery('')
    return () => document.removeEventListener('mousedown', onClickOutside)
  }, [isOpen])

  const filteredOptions = pmUsers.filter(u => {
    if (!searchQuery) return true;
    const name = getUserDisplayName(u.user_name, pmUsers).toLowerCase()
    return name.includes(searchQuery.toLowerCase())
  })

  const currentDisplay = value ? getUserDisplayName(value, pmUsers) : '— Unassigned —'

  return (
    <div className="relative flex items-center" ref={popoverRef}>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation()
          if (!disabled) setIsOpen(prev => !prev)
        }}
        disabled={disabled}
        className={`flex items-center justify-between min-w-[150px] max-w-[180px] text-xs bg-surface border rounded-md pl-2 pr-6 py-0.5 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 transition-colors ${isOpen ? 'border-primary ring-1 ring-primary/40' : 'border-border'} ${disabled ? 'opacity-60 cursor-not-allowed' : 'cursor-pointer hover:shadow-sm'}`}
        title={currentDisplay}
      >
        <span className="flex items-center flex-1 min-w-0 overflow-hidden">
          <span className="truncate leading-tight block w-full text-left">{currentDisplay}</span>
        </span>
        <span className="pointer-events-none absolute right-1.5 text-muted transition-transform duration-200 flex-shrink-0 text-[9px]" style={{ transform: isOpen ? 'rotate(180deg)' : 'none' }}>▾</span>
      </button>

      {isOpen && (
        <div className="absolute top-[calc(100%+8px)] left-0 min-w-[200px] w-max max-w-[260px] bg-card border border-border shadow-[0_12px_40px_-8px_rgba(0,0,0,0.15)] rounded-xl py-1.5 z-[100] max-h-72 flex flex-col backdrop-blur-3xl ring-1 ring-black/5 animate-in fade-in slide-in-from-top-2 duration-200">
          <div className="px-1.5 pb-1 mb-1 border-b border-border/50 shrink-0 space-y-1">
            <div className="relative px-1 pt-1 pb-1">
              <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <input
                type="text"
                placeholder="Search managers..."
                value={searchQuery}
                onChange={e => setSearchQuery(e.target.value)}
                onClick={e => e.stopPropagation()}
                className="w-full bg-muted/50 border-none text-[11px] rounded-md pl-6 pr-2 py-1.5 text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/40"
              />
            </div>
            <button
              type="button"
              className="w-full text-left px-2.5 py-1.5 text-[11px] text-muted-foreground hover:bg-muted/40 hover:text-foreground rounded-md transition-all flex items-center gap-2 group"
              onClick={(e) => {
                e.stopPropagation()
                setIsOpen(false)
                if (value !== '') onChange('')
              }}
            >
              <div className={`w-4 h-4 rounded flex items-center justify-center shrink-0 ${value === '' ? 'text-primary' : 'text-transparent'}`}>
                {value === '' && <CheckCircle2 size={12} strokeWidth={3} />}
              </div>
              <span className="group-hover:translate-x-0.5 transition-transform duration-200">— Unassigned —</span>
            </button>
          </div>

          <div className="px-1.5 flex flex-col gap-0.5 overflow-y-auto">
            {filteredOptions.length === 0 ? (
              <div className="text-[11px] text-muted-foreground px-2.5 py-3 text-center">No results found</div>
            ) : (
              filteredOptions.map(u => {
                const label = getUserDisplayName(u.user_name, pmUsers)
                const isSelected = value === u.user_name

                return (
                  <button
                    key={u.id}
                    type="button"
                    className={`w-full text-left px-2.5 py-1.5 text-[11px] transition-all rounded-md flex items-center gap-2 group ${isSelected
                        ? 'bg-primary/10 text-primary font-medium'
                        : 'text-foreground hover:bg-muted/40'
                      }`}
                    onClick={(e) => {
                      e.stopPropagation()
                      setIsOpen(false)
                      if (value !== u.user_name) onChange(u.user_name)
                    }}
                  >
                    <div className={`w-4 h-4 rounded flex items-center justify-center shrink-0 transition-colors ${isSelected ? 'text-primary' : 'text-transparent'
                      }`}>
                      {isSelected && <CheckCircle2 size={12} strokeWidth={3} />}
                      {!isSelected && <UserIcon size={12} strokeWidth={2} className="opacity-0 group-hover:opacity-40 text-muted-foreground transition-opacity" />}
                    </div>
                    <span className={`truncate transition-transform duration-200 ${!isSelected && 'group-hover:translate-x-0.5'}`}>{label}</span>
                  </button>
                )
              })
            )}
          </div>
        </div>
      )}
    </div>
  )
}

// ── Project Card ──────────────────────────────────────────────────────────────

interface ProjectCardProps {
  project: Project
  pmUsers: User[]
  onProjectUpdate: (updated: Project) => void
  onViewInfo: () => void
  onEditInfo: () => void
  onOpenWorkflow: () => void
  onOpenPlanning: () => void
  onOpenBookMap: () => void
  onOpenHistory: () => void
  onDelete: (id: number) => void
}

function ProjectCard({ project, pmUsers, onProjectUpdate, onViewInfo, onEditInfo, onOpenWorkflow, onOpenPlanning, onOpenBookMap, onOpenHistory, onDelete }: ProjectCardProps) {
  const { canAccess, viewer, roles } = useRBAC()
  // Edit project information: the project's PM / Hybrid PM, an Estimation Manager or an Admin.
  const canEdit = canEditProjectInfo(project, { username: viewer?.username, isAdmin: canAccess(['admin']), roles })
  const isFastTrack = project.priority === 'Fast Track'

  const [chapters, setChapters] = useState<Chapter[]>([])
  const [chLoading, setChLoading] = useState(true)
  const [ftLoading, setFtLoading] = useState(false)
  const [pmLoading, setPmLoading] = useState(false)
  const [stageDetails, setStageDetails] = useState<StageDetail[]>([])

  useEffect(() => {
    if (!project.project_code) { setChLoading(false); return }
    chaptersApi.getByProject(project.project_code)
      .then(chs => setChapters((chs || []).filter(c => {
        const name = (c.chapters || '').trim()
        return /^\d+$/.test(name) && Number(name) > 0
      })))
      .catch(() => { })
      .finally(() => setChLoading(false))

    // Fetch stage details to compute consolidated delayed/overdue breakdown
    stageDetailsApi.listByProject(project.project_code)
      .then(details => setStageDetails(Array.isArray(details) ? details : []))
      .catch(() => setStageDetails([]))
  }, [project.project_code])

  // Consolidated delay summary by track (Manuscript vs Art) across all chapters
  // e.g. Manuscript Delay: 7 overdue in Pre-editing (10d max)
  //      Art Delay: 6 overdue in Manuscript Analysis (14d max)
  const consolidatedDelaysByTrack = useMemo(() => {
    if (!stageDetails || stageDetails.length === 0) return { manuscript: [], art: [] }
    const _now = new Date()
    const todayStr = `${_now.getFullYear()}-${String(_now.getMonth() + 1).padStart(2, '0')}-${String(_now.getDate()).padStart(2, '0')}`

    // Group details by chapter
    const chGroups = new Map<string, StageDetail[]>()
    for (const d of stageDetails) {
      const ch = d.chapters || 'Main'
      if (!chGroups.has(ch)) chGroups.set(ch, [])
      chGroups.get(ch)!.push(d)
    }

    type DelayItem = { chLabel: string; type: 'delayed' | 'overdue'; days: number; sortNum: number }
    // Separate maps for manuscript and art tracks
    const msStageMap = new Map<string, DelayItem[]>()
    const artStageMap = new Map<string, DelayItem[]>()
    const msStageOrder: string[] = []
    const artStageOrder: string[] = []

    chGroups.forEach((items, chName) => {
      const lowerCh = chName.toLowerCase()
      // Skip Design if not relevant or treat as art / separate
      if (lowerCh === 'design') return
      // Samples run their own sample workflow; keep them out of the production delay summary
      if (isSampleChapter(chName)) return
      const isArt = lowerCh.includes('art')

      const sorted = [...items].sort((a, b) => (a.id || 0) - (b.id || 0))
      const active = sorted.find(s => {
        const st = (s.stage_status || '').toLowerCase()
        return st !== 'completed' && st !== 'complete' && !s.actual_end_date
      }) || sorted[sorted.length - 1]
      const activeIdx = active ? sorted.indexOf(active) : sorted.length - 1

      const chLabel = chName === 'FM' ? 'Front matter' : chName === 'BM' ? 'Back matter' : /^\d+$/.test(chName) ? `Chapter ${chName}` : chName
      const numMatch = chName.match(/\d+/)
      const sortNum = chName === 'FM' ? -1 : chName === 'BM' ? 9999 : numMatch ? parseInt(numMatch[0], 10) : 500

      const targetMap = isArt ? artStageMap : msStageMap
      const targetOrder = isArt ? artStageOrder : msStageOrder

      sorted.forEach((s, idx) => {
        // Only previous completed stages and current active stage (ignore future stages)
        if (idx > activeIdx) return

        const sEnd = s.planned_end_date ? s.planned_end_date.split('T')[0] : ''
        const aEnd = s.actual_end_date ? s.actual_end_date.split('T')[0] : ''
        const isCompleted = Boolean(aEnd || (s.stage_status || '').toLowerCase() === 'completed')

        const stageName = s.stage_name || 'Stage'
        if (!targetMap.has(stageName)) {
          targetMap.set(stageName, [])
          targetOrder.push(stageName)
        }

        if (isCompleted && sEnd && aEnd && aEnd > sEnd) {
          const diff = Math.floor((new Date(aEnd).getTime() - new Date(sEnd).getTime()) / (1000 * 60 * 60 * 24))
          targetMap.get(stageName)!.push({
            chLabel,
            type: 'delayed',
            days: Math.max(1, diff),
            sortNum,
          })
        } else if (!isCompleted && idx === activeIdx && sEnd && sEnd < todayStr) {
          const diff = Math.floor((new Date(todayStr).getTime() - new Date(sEnd).getTime()) / (1000 * 60 * 60 * 24))
          targetMap.get(stageName)!.push({
            chLabel,
            type: 'overdue',
            days: Math.max(1, diff),
            sortNum,
          })
        }
      })
    })

    function buildList(stageOrder: string[], stageMap: Map<string, DelayItem[]>) {
      const result: {
        stageName: string
        overdueCount: number
        delayedCount: number
        maxDays: number
        items: { chLabel: string; type: 'delayed' | 'overdue'; days: number }[]
      }[] = []

      for (const st of stageOrder) {
        const items = stageMap.get(st) || []
        if (items.length > 0) {
          items.sort((a, b) => a.sortNum - b.sortNum)
          const overdueCount = items.filter(i => i.type === 'overdue').length
          const delayedCount = items.filter(i => i.type === 'delayed').length
          const maxDays = Math.max(...items.map(i => i.days))
          result.push({ stageName: st, overdueCount, delayedCount, maxDays, items })
        }
      }
      return result
    }

    return {
      manuscript: buildList(msStageOrder, msStageMap),
      art: buildList(artStageOrder, artStageMap),
    }
  }, [stageDetails])

  const completed = chapters.filter(c => c.status === 'complete').length
  const total = chapters.length
  const pct = total > 0 ? Math.round((completed / total) * 100) : 0
  // Workflow (chapter_details) chapter status: one Chapters section instead of two.
  const wmsTotal = project.wms_chapter_total ?? 0
  const hasWms = wmsTotal > 0 && !!project.chapter_status_counts
  const wmsDone = project.chapter_status_counts?.completed ?? 0
  const shownTotal = hasWms ? wmsTotal : total
  const shownCompleted = hasWms ? wmsDone : completed
  const shownPct = shownTotal > 0 ? Math.round((shownCompleted / shownTotal) * 100) : 0

  const statusV = project.status
    ? statusToBadge(project.status.toLowerCase())
    : 'default'

  async function toggleFastTrack() {
    setFtLoading(true)
    const newPriority = isFastTrack ? 'Normal' : 'Fast Track'
    try {
      const updated = await projectsApi.update(project.id, { priority: newPriority })
      onProjectUpdate(updated)
    } catch {
      toast.error('Failed to update Fast Track')
      setFtLoading(false)
      return
    }
    if (project.project_code) {
      try {
        await chaptersApi.bulkUpdatePriority(project.project_code, newPriority)
      } catch {
        toast.error('Project updated but failed to sync chapter priorities')
      }
    }
    setFtLoading(false)
  }

  async function handlePmChange(userName: string) {
    setPmLoading(true)
    try {
      const updated = await projectsApi.update(project.id, {
        project_manager: userName || null,
      })
      onProjectUpdate(updated)
    } catch {
      toast.error('Failed to update project manager')
    } finally {
      setPmLoading(false)
    }
  }

  return (
    <div
      onClick={onOpenWorkflow}
      className="bg-card rounded-xl border border-border shadow-sm hover:shadow-md hover:border-primary/30 transition-all duration-200 flex flex-col cursor-pointer"
    >
      {/* Top */}
      <div className="px-5 py-4 border-b border-border">
        <div className="flex items-start justify-between gap-2 mb-3">
          <div className="min-w-0 flex-1">
            <p className="font-semibold text-text truncate"><RowLink to={uiPaths.clientProject(project.client_id, project.id)} title={project.project_title || project.project_code || undefined}>{project.project_code || project.project_title || `Project #${project.id}`}</RowLink></p>
            <div className="flex items-center gap-1.5 mt-0.5">
              {project.project_title && (
                <span className="text-xs text-muted truncate max-w-[200px]" title={project.project_title}><RowLink to={uiPaths.clientProject(project.client_id, project.id)} title={project.project_title}>{project.project_title}</RowLink></span>
              )}
              <button
                onClick={e => { e.stopPropagation(); onViewInfo() }}
                title="View project info"
                className="text-muted hover:text-primary transition-colors flex-shrink-0"
              >
                <Info size={12} />
              </button>
              {canEdit && (
                <button
                  onClick={e => { e.stopPropagation(); onEditInfo() }}
                  title="Edit project"
                  className="text-muted hover:text-primary transition-colors flex-shrink-0"
                >
                  <Edit2 size={12} />
                </button>
              )}
              <button
                onClick={e => { e.stopPropagation(); onOpenPlanning() }}
                title="Project planning"
                className="text-muted hover:text-primary transition-colors flex-shrink-0"
              >
                <CalendarDays size={12} />
              </button>
              <button
                onClick={e => { e.stopPropagation(); onOpenBookMap() }}
                title="Book Map"
                className="text-muted hover:text-primary transition-colors flex-shrink-0"
              >
                <BookMarked size={12} />
              </button>
              {canAccess(['admin']) && (
                <button
                  onClick={e => { e.stopPropagation(); onDelete(project.id) }}
                  title="Delete project"
                  className="text-red-500 hover:text-red-600 transition-colors flex-shrink-0 ml-1"
                >
                  <Trash2 size={12} />
                </button>
              )}
              {project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 && (
                <button
                  onClick={e => { e.stopPropagation(); onOpenHistory() }}
                  title={HISTORY_TOOLTIP}
                  className="text-muted hover:text-primary transition-colors flex-shrink-0"
                >
                  <History size={12} />
                </button>
              )}
            </div>
          </div>
          {project.status && (
            <Badge variant={statusV} className="flex-shrink-0">{project.status}</Badge>
          )}
          <IntakeChip fileDetails={project.file_details} className="flex-shrink-0" />
          <TrialChip project={project} className="flex-shrink-0" />
        </div>

        {/* Fast Track toggle + workflow */}
        <div className="flex flex-wrap items-center gap-2">
          {project.project_type && (
            <span className="text-xs bg-cyan-500/10 text-cyan-700 dark:text-cyan-400 border border-cyan-500/30 rounded-md px-2 py-0.5 font-semibold">
              {PROJECT_TYPE_LABEL_MAP[project.project_type] || project.project_type}
            </span>
          )}
          {project.workflow_name && (
            <span className="text-xs bg-accent text-primary border border-primary/20 rounded-md px-2 py-0.5 font-medium">
              {project.workflow_name}
            </span>
          )}

          {/* Fast Track Yes / No button */}
          <button
            onClick={e => { e.stopPropagation(); toggleFastTrack() }}
            disabled={ftLoading}
            className={`inline-flex items-center gap-1 text-xs font-medium px-2.5 py-0.5 rounded-full border transition-colors disabled:opacity-60 ${isFastTrack
              ? 'bg-orange-100 text-orange-700 border-orange-200 hover:bg-orange-200'
              : 'bg-gray-100 text-gray-500 border-gray-200 hover:bg-gray-200 dark:bg-surface dark:text-muted dark:border-border'
              }`}
          >
            {ftLoading
              ? <Spinner size="sm" />
              : <Zap size={10} className={isFastTrack ? 'text-orange-500' : 'text-muted'} />
            }
            Fast Track: <strong>{isFastTrack ? 'Yes' : 'No'}</strong>
          </button>
        </div>

        {/* PM + Due date row */}
        <div className="flex items-center justify-between gap-2 mt-2">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-xs text-muted font-medium flex-shrink-0">PM:</span>
            {!canAccess(ROLE_PERMISSIONS.edit_assignee) ? (
              <span className="text-xs text-text font-medium truncate">
                {getUserDisplayName(project.project_manager, pmUsers)}
              </span>
            ) : (
              <div className="relative flex items-center gap-1">
                <PremiumPmDropdown
                  value={project.project_manager ?? ''}
                  onChange={handlePmChange}
                  pmUsers={pmUsers}
                  disabled={pmLoading}
                />
                {pmLoading && <Spinner size="sm" />}
              </div>
            )}
          </div>
          {project.due_date && (
            <div
              onClick={e => {
                if (project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0) {
                  e.stopPropagation()
                  onOpenHistory()
                }
              }}
              className={`flex items-center gap-1 flex-shrink-0 ${project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 ? 'cursor-pointer hover:text-primary transition-colors' : ''}`}
              title={project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 ? HISTORY_TOOLTIP : undefined}
            >
              <CalendarDays size={11} className="text-muted" />
              <span className="text-xs text-muted font-medium">Due:</span>
              <span className="text-xs text-text font-semibold flex items-center gap-1">
                {formatDate(project.due_date)}
                {project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 && (
                  <History size={10} className="text-amber-500" />
                )}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Chapters (workflow chapter status when available, else the CMS stage breakdown) */}
      <div className="px-5 py-3 flex-1">
        <div className="flex items-center justify-between mb-2.5">
          <span className="flex items-center gap-1.5 text-xs font-medium text-muted">
            <BookOpen size={12} className="flex-shrink-0" />
            Chapters
          </span>
          <span className={`inline-flex items-center gap-1 text-xs font-bold px-2.5 py-0.5 rounded-full border ${shownTotal === 0
            ? 'bg-surface text-muted border-border'
            : shownPct === 100
              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
              : shownPct > 0
                ? 'bg-primary/8 text-primary border-primary/20'
                : 'bg-surface text-muted border-border'
            }`}>
            {shownCompleted}
            <span className="font-normal opacity-60">/</span>
            {shownTotal}
          </span>
        </div>

        {!hasWms && total > 0 && (
          <div className="h-1 rounded-full bg-border overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-500 ${pct === 100 ? 'bg-emerald-500' : 'bg-primary'}`}
              style={{ width: `${pct}%` }}
            />
          </div>
        )}

        {hasWms ? (
          <ChapterStatusBlock project={project} bare />
        ) : chLoading ? (
          <div className="mt-2 h-3 bg-surface animate-pulse rounded w-32" />
        ) : (
          <StageBreakdown chapters={chapters} />
        )}

        {/* Executive Delay Metric Pills - Separated by Manuscript & Art */}
        {(consolidatedDelaysByTrack.manuscript.length > 0 || consolidatedDelaysByTrack.art.length > 0) && (
          <div className="mt-3 pt-2.5 border-t border-border/70 space-y-2">
            {/* Main Delay Heading */}
            <div className="flex items-center gap-1.5 text-xs font-bold text-red-600 dark:text-red-400">
              <AlertTriangle size={13} className="shrink-0" />
              <span>Delay Summary</span>
            </div>

            {/* Manuscript delays */}
            {consolidatedDelaysByTrack.manuscript.length > 0 && (
              <div className="flex flex-col sm:flex-row sm:items-start gap-1 sm:gap-2">
                <span className="text-[10px] font-bold text-red-700 dark:text-red-300 w-[72px] shrink-0 pt-0.5">
                  Manuscript:
                </span>
                <div className="flex flex-wrap gap-1.5 flex-1 min-w-0">
                  {consolidatedDelaysByTrack.manuscript.map((st, idx) => {
                    const tooltipText = st.items
                      .map(i => `${i.chLabel} (${i.type} ${i.days}d)`)
                      .join(', ')

                    const hasOverdue = st.overdueCount > 0
                    const badgeLabel = hasOverdue
                      ? `${st.overdueCount} overdue in ${st.stageName}`
                      : `${st.delayedCount} delayed in ${st.stageName}`

                    return (
                      <span
                        key={idx}
                        title={`Manuscript - ${st.stageName}:\n${tooltipText}`}
                        className={`inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full border cursor-help transition-colors ${hasOverdue
                            ? 'bg-red-500/10 text-red-700 dark:text-red-300 border-red-500/25 hover:bg-red-500/15'
                            : 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/25 hover:bg-amber-500/15'
                          }`}
                      >
                        <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${hasOverdue ? 'bg-red-500' : 'bg-amber-500'}`} />
                        <span>{badgeLabel}</span>
                      </span>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Art track delays */}
            {consolidatedDelaysByTrack.art.length > 0 && (
              <div className="flex flex-col sm:flex-row sm:items-start gap-1 sm:gap-2">
                <span className="text-[10px] font-bold text-orange-700 dark:text-orange-300 w-[72px] shrink-0 pt-0.5">
                  Art Track:
                </span>
                <div className="flex flex-wrap gap-1.5 flex-1 min-w-0">
                  {consolidatedDelaysByTrack.art.map((st, idx) => {
                    const tooltipText = st.items
                      .map(i => `${i.chLabel} (${i.type} ${i.days}d)`)
                      .join(', ')

                    const hasOverdue = st.overdueCount > 0
                    const badgeLabel = hasOverdue
                      ? `${st.overdueCount} overdue in ${st.stageName}`
                      : `${st.delayedCount} delayed in ${st.stageName}`

                    return (
                      <span
                        key={idx}
                        title={`Art Track - ${st.stageName}:\n${tooltipText}`}
                        className={`inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full border cursor-help transition-colors ${hasOverdue
                            ? 'bg-orange-500/10 text-orange-700 dark:text-orange-300 border-orange-500/25 hover:bg-orange-500/15'
                            : 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/25 hover:bg-amber-500/15'
                          }`}
                      >
                        <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${hasOverdue ? 'bg-orange-500' : 'bg-amber-500'}`} />
                        <span>{badgeLabel}</span>
                      </span>
                    )
                  })}
                </div>
              </div>
            )}
          </div>
        )}

      </div>

      {/* Footer: pages */}
      {(project.estimated_pages != null || (project.actual_pages ?? 0) > 0 || !!project.ms_pages || !!project.proof_pages) && (
        <div className="px-5 py-2.5 border-t border-border flex gap-3" title={PAGES_TOOLTIP}>
          {project.estimated_pages != null && (
            <span className="text-xs text-muted">Est. {project.estimated_pages}pp</span>
          )}
          {(project.actual_pages ?? 0) > 0 && (
            <span className="text-xs text-muted">Actual {project.actual_pages}pp</span>
          )}
          <PageChips project={project} />
        </div>
      )}

    </div>
  )
}

// ── Main Page ─────────────────────────────────────────────────────────────────

export function ClientProjects() {
  const { clientId } = useParams<{ clientId: string }>()
  const navigate = useNavigate()
  const { canAccess, viewer } = useRBAC()
  const id = Number(clientId)

  const [client, setClient] = useState<Client | null>(null)
  const [projects, setProjects] = useState<Project[]>([])
  const [pmUsers, setPmUsers] = useState<User[]>([])
  const [loading, setLoading] = useState(true)
  const [infoProject, setInfoProject] = useState<Project | null>(null)
  const [editProject, setEditProject] = useState<Project | null>(null)
  const [historyProject, setHistoryProject] = useState<Project | null>(null)
  const [bookmapProject, setBookmapProject] = useState<Project | null>(null)


  const [viewMode, setViewMode] = useViewMode('view:client-projects', 'large')

  const [search, setSearch] = useState('')
  const [filterWorkflow, setFilterWorkflow] = useState('')
  const [filterStatus, setFilterStatus] = useState('')
  const [filterPriority, setFilterPriority] = useState('')
  const [filterKind, setFilterKind] = useState<'' | 'production' | 'trial'>('')
  const [newTrialOpen, setNewTrialOpen] = useState(false)
  const [projectToDelete, setProjectToDelete] = useState<number | null>(null)

  const handleDeleteProject = async () => {
    if (!projectToDelete) return
    try {
      await projectsApi.deleteProject(projectToDelete)
      toast.success("Project deleted successfully")
      setProjects(projects.filter(p => p.id !== projectToDelete))
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to delete project')
    } finally {
      setProjectToDelete(null)
    }
  }

  useEffect(() => {
    if (!id) return
    setLoading(true)

    Promise.all([
      clientsApi.getById(id),
      projectsApi.getByClient(id),
      usersApi.list().catch(() => []),
    ])
      .then(([c, ps, users]) => {
        setClient(c)
        setProjects(ps)
        setPmUsers(pmCandidates(users || []))
      })
      .catch(() => toast.error('Failed to load projects'))
      .finally(() => setLoading(false))
  }, [id])

  // Derive filter options
  const workflowOptions = useMemo(() => {
    const set = new Set(projects.map(p => p.workflow_name).filter(Boolean) as string[])
    return Array.from(set).sort().map(w => ({ value: w, label: w }))
  }, [projects])

  // Summary stats (chapter stats loaded lazily per card)
  const stats = useMemo(() => {
    const total = projects.length
    const active = projects.filter(p => p.status === 'Active').length
    const planning = projects.filter(p => p.status === 'Planning').length
    const completed = projects.filter(p => p.status === 'Completed').length
    const fastTrack = projects.filter(p => p.priority === 'Fast Track').length
    const delayed = projects.filter(p => p.is_delayed && p.status !== 'Planning').length
    return { total, active, planning, completed, fastTrack, delayed }
  }, [projects])

  const STATUS_ORDER: Record<string, number> = { Planning: 0, Active: 1, Completed: 2 }

  // Filter + search + sort
  const filtered = useMemo(() => {
    const q = search.toLowerCase()
    return projects
      .filter(p => {
        if (q && !projectLabel(p).toLowerCase().includes(q) &&
          !(p.project_code ?? '').toLowerCase().includes(q)) return false
        if (filterWorkflow && p.workflow_name !== filterWorkflow) return false
        if (filterStatus === '__delayed__') {
          // Projects in Planning should not be included in Delayed filter
          if (!p.is_delayed || p.status === 'Planning') return false
        } else if (filterStatus && p.status !== filterStatus) {
          return false
        }
        if (filterPriority && p.priority !== filterPriority) return false
        if (filterKind && (p.kind === 'trial' ? 'trial' : 'production') !== filterKind) return false
        return true
      })
      .sort((a, b) =>
        (a.project_code ?? '').localeCompare(b.project_code ?? '')
      )
  }, [projects, search, filterWorkflow, filterStatus, filterPriority, filterKind])
  const hasTrials = projects.some(p => p.kind === 'trial')

  if (loading) return <FullPageSpinner />

  const clientName = client ? clientDisplayName(client) : `Client #${id}`

  return (
    <div className="flex flex-col gap-6 p-6 min-h-full">
      {/* Header */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate('/clients')}
            className="p-2 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors"
          >
            <ArrowLeft size={18} />
          </button>
          <div className="flex items-center gap-3">
            <div className="p-2 bg-accent rounded-lg">
              <FolderOpen size={20} className="text-primary" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-text">{clientName}</h1>
              <p className="text-sm text-muted">
                {client?.division && `${client.division} · `}
                {stats.total} project{stats.total !== 1 ? 's' : ''}
              </p>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="secondary" onClick={() => setNewTrialOpen(true)} leftIcon={<Plus size={15} />}
            title="Sample work for this client before the book is awarded">
            New trial project
          </Button>
          <Button onClick={() => navigate(`/clients/${clientId}/projects/new`)} leftIcon={<Plus size={15} />}>
            Create Project
          </Button>
        </div>
      </div>
      <NewTrialDialog
        open={newTrialOpen}
        onClose={() => setNewTrialOpen(false)}
        clientId={id}
        clientLabel={client ? clientDisplayName(client) : `Client #${id}`}
        pmOptions={pmUsers.map(u => ({ value: u.user_name, label: getUserDisplayName(u.user_name, pmUsers) }))}
        onCreated={pid => navigate(`/clients/${clientId}/projects/${pid}`)}
      />

      {/* Summary widgets */}
      <div className="flex gap-3">
        <SummaryWidget icon={Layers} label="Total" value={stats.total} iconCls="text-blue-600" onClick={() => setFilterStatus('')} active={filterStatus === '' && filterPriority === ''} />
        <SummaryWidget icon={Zap} label="Fast Track" value={stats.fastTrack} iconCls="text-orange-600" onClick={() => { setFilterPriority(p => p === 'Fast Track' ? '' : 'Fast Track'); setFilterStatus('') }} active={filterPriority === 'Fast Track'} />
        <SummaryWidget icon={AlertCircle} label="Delayed" value={stats.delayed} iconCls="text-red-600" onClick={() => { setFilterStatus(s => s === '__delayed__' ? '' : '__delayed__'); setFilterPriority('') }} active={filterStatus === '__delayed__'} />
        <SummaryWidget icon={Layers} label="Planning" value={stats.planning} iconCls="text-purple-600" onClick={() => { setFilterStatus(s => s === 'Planning' ? '' : 'Planning'); setFilterPriority('') }} active={filterStatus === 'Planning'} />
        <SummaryWidget icon={Clock} label="Active" value={stats.active} iconCls="text-green-600" onClick={() => { setFilterStatus(s => s === 'Active' ? '' : 'Active'); setFilterPriority('') }} active={filterStatus === 'Active'} />
        <SummaryWidget icon={CheckCircle2} label="Completed" value={stats.completed} iconCls="text-emerald-600" onClick={() => { setFilterStatus(s => s === 'Completed' ? '' : 'Completed'); setFilterPriority('') }} active={filterStatus === 'Completed'} />
      </div>

      {/* Filter bar */}
      <div className="flex flex-wrap gap-3 items-center">
        <div className="relative flex-1 min-w-48">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
          <input
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Search projects…"
            className="w-full pl-9 pr-3 py-2 text-sm bg-surface border border-border rounded-lg text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/30"
          />
        </div>

        {workflowOptions.length > 0 && (
          <select
            value={filterWorkflow}
            onChange={e => setFilterWorkflow(e.target.value)}
            className="px-3 py-2 text-sm bg-surface border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30"
          >
            <option value="">All Workflows</option>
            {workflowOptions.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        )}

        {hasTrials && (
          <select
            aria-label="Kind"
            value={filterKind}
            onChange={e => setFilterKind(e.target.value as '' | 'production' | 'trial')}
            className="px-3 py-2 text-sm bg-surface border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30"
          >
            <option value="">All kinds</option>
            <option value="production">Production</option>
            <option value="trial">Trial</option>
          </select>
        )}

        {(search || filterWorkflow || filterStatus || filterPriority || filterKind) && (
          <button
            onClick={() => { setSearch(''); setFilterWorkflow(''); setFilterStatus(''); setFilterPriority(''); setFilterKind('') }}
            className="text-xs text-muted hover:text-text transition-colors"
          >
            Clear filters
          </button>
        )}

        <div className="ml-auto flex-shrink-0">
          <ViewSwitcher mode={viewMode} onChange={setViewMode} />
        </div>
      </div>

      {/* View Info Modal */}
      <ProjectInfoModal
        project={infoProject}
        open={infoProject !== null}
        mode="view"
        onClose={() => setInfoProject(null)}
        onUpdated={() => { }}
      />

      {/* Edit Info Modal */}
      <ProjectInfoModal
        project={editProject}
        open={editProject !== null}
        mode="edit"
        onClose={() => setEditProject(null)}
        onUpdated={updated => {
          setProjects(ps => ps.map(p => p.id === updated.id ? updated : p))
          setEditProject(null)
        }}
      />

      {/* Book Map Modal */}
      {bookmapProject && (
        <ProjectBookMapModal
          isOpen={bookmapProject !== null}
          onClose={() => setBookmapProject(null)}
          project={bookmapProject}
          onSuccess={() => {
            // refresh project if needed
            projectsApi.getById(bookmapProject.id).then(res => {
              const updated = (res as any)?.project || res
              if (updated?.id) {
                setProjects(ps => ps.map(p => p.id === updated.id ? { ...p, ...updated } : p))
              }
            }).catch(() => { })
          }}
        />
      )}

      {/* Due Date History Modal */}
      <Modal
        isOpen={historyProject !== null}
        onClose={() => setHistoryProject(null)}
        title="Due Date Change History"
        description={historyProject ? `${projectLabel(historyProject)} (${historyProject.project_code || ''})` : undefined}
      >
        <div className="space-y-2.5 max-h-[60vh] overflow-y-auto pr-1">
          {historyProject?.due_date_history && Array.isArray(historyProject.due_date_history) && historyProject.due_date_history.length > 0 ? (
            [...historyProject.due_date_history].reverse().map((entry: any, idx: number) => {
              const fromStr = entry.from_date || entry.old_date
              const toStr = entry.to_date || entry.new_date
              return (
                <div key={idx} className="flex items-start justify-between bg-surface border border-border rounded-lg p-3 gap-3">
                  <div className="flex items-start gap-3 flex-1 min-w-0">
                    <div className="p-2 bg-primary/10 text-primary rounded-lg shrink-0 mt-0.5">
                      <Calendar size={14} />
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        {fromStr ? (
                          <>
                            <span className="text-muted line-through">{formatDate(fromStr)}</span>
                            <ArrowRight size={12} className="text-muted" />
                            <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                              {formatDate(toStr)}
                            </span>
                          </>
                        ) : (
                          <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                            Set to {formatDate(toStr)}
                          </span>
                        )}
                      </div>
                      {entry.reason && (
                        <p className="text-xs text-text/80 mt-1.5 mb-0 break-words">
                          <span className="text-muted font-medium">Reason:</span> {entry.reason}
                        </p>
                      )}
                      <p className="text-[11px] text-muted m-0 mt-1">
                        Changed By: <span className="font-medium text-text/90">{entry.changed_by || 'Unknown'}</span>
                      </p>
                    </div>
                  </div>
                  <div className="text-[11px] text-muted font-medium shrink-0 pt-0.5 text-right whitespace-nowrap">
                    {entry.timestamp ? formatDateTime(entry.timestamp) : '—'}
                  </div>
                </div>
              )
            })
          ) : (
            <p className="text-sm text-muted text-center py-6">No due date change history recorded for this project.</p>
          )}
        </div>
      </Modal>

      {/* Projects — 4 view modes */}
      {filtered.length === 0 ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-2 text-muted py-20">
          <FolderOpen size={40} className="opacity-30" />
          <p className="text-sm">{search || filterWorkflow || filterStatus || filterPriority
            ? 'No projects match your filters.'
            : 'No projects found for this client.'}</p>
        </div>
      ) : (
        <>
          {/* Large — full cards (default) */}
          {viewMode === 'large' && (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {filtered.map(project => (
                <ProjectCard key={project.id} project={project} pmUsers={pmUsers}
                  onProjectUpdate={u => setProjects(ps => ps.map(p => p.id === u.id ? u : p))}
                  onViewInfo={() => setInfoProject(project)}
                  onEditInfo={() => setEditProject(project)}
                  onOpenHistory={() => setHistoryProject(project)}
                  onOpenWorkflow={() => {
                    if (blockedByPlanning(project)) { toast.error('Planning not approved yet.'); return }
                    navigate(`/clients/${clientId}/projects/${project.id}`)
                  }}
                  onOpenPlanning={() => {
                    const isPm = project.project_manager === viewer?.username || project.hybrid_project_manager === viewer?.username
                    if (!isPm && !canAccess(['admin'])) {
                      toast.error('Only the assigned Project Manager can open planning.')
                      return
                    }
                    navigate(`/projects/${project.id}/planning`)
                  }}
                  onOpenBookMap={() => {
                    setBookmapProject(project)
                  }}
                  onDelete={(id) => setProjectToDelete(id)}
                />
              ))}
            </div>
          )}

          {/* Medium — compact cards 4-col */}
          {viewMode === 'medium' && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
              {filtered.map(project => {
                const statusV = project.status ? statusToBadge(project.status.toLowerCase()) : 'default'
                return (
                  <div key={project.id}
                    onClick={() => { if (blockedByPlanning(project)) { toast.error('Planning not approved yet.'); return } navigate(`/clients/${clientId}/projects/${project.id}`) }}
                    className="bg-card rounded-xl border border-border shadow-sm hover:shadow-md hover:border-primary/30 transition-all cursor-pointer flex flex-col gap-2 p-4">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <p className="text-xs font-mono text-muted truncate"><RowLink to={uiPaths.clientProject(clientId, project.id)}>{project.project_code}</RowLink></p>
                        <p className="text-sm font-semibold text-text truncate leading-snug"><RowLink to={uiPaths.clientProject(clientId, project.id)} title={projectLabel(project)}>{projectLabel(project)}</RowLink></p>
                      </div>
                      {project.status && <Badge variant={statusV} className="flex-shrink-0 text-[10px]">{project.status}</Badge>}
                      <IntakeChip fileDetails={project.file_details} className="flex-shrink-0" />
                      <TrialChip project={project} className="flex-shrink-0" />
                    </div>
                    <div className="flex items-center gap-1.5 flex-wrap">
                      {project.project_type && (
                        <span className="text-[10px] bg-cyan-500/10 text-cyan-700 dark:text-cyan-400 border border-cyan-500/30 rounded px-1.5 py-0.2 font-semibold">
                          {PROJECT_TYPE_LABEL_MAP[project.project_type] || project.project_type}
                        </span>
                      )}
                      {project.workflow_name && (
                        <span className="text-[10px] bg-accent text-primary border border-primary/20 rounded-md px-2 py-0.5 font-medium w-fit">{project.workflow_name}</span>
                      )}
                    </div>
                    <div className="flex items-center justify-between text-xs text-muted mt-auto pt-1 border-t border-border">
                      {project.project_manager
                        ? <span className="truncate">PM: {useUsersStore.getState().getUserDisplayNameByUsername(project.project_manager)}</span>
                        : <span className="italic">No PM</span>}
                      {project.due_date && (
                        <span
                          onClick={e => {
                            if (project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0) {
                              e.stopPropagation()
                              setHistoryProject(project)
                            }
                          }}
                          className={`flex-shrink-0 flex items-center gap-1 ${project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 ? 'hover:text-primary' : ''}`}
                          title={project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 ? HISTORY_TOOLTIP : undefined}
                        >
                          <CalendarDays size={10} /> {formatDate(project.due_date, 'en-GB', { day: '2-digit', month: 'short' })}
                          {project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 && (
                            <History size={10} className="text-amber-500" />
                          )}
                        </span>
                      )}
                    </div>
                    <ChapterStatusBlock project={project} />
                    <PageChips project={project} />
                  </div>
                )
              })}
            </div>
          )}

          {/* List — single-column rows */}
          {viewMode === 'list' && (
            <div className="bg-card rounded-xl border border-border shadow-sm overflow-hidden">
              {filtered.map((project, i) => {
                const statusV = project.status ? statusToBadge(project.status.toLowerCase()) : 'default'
                return (
                  <div key={project.id}
                    onClick={() => { if (blockedByPlanning(project)) { toast.error('Planning not approved yet.'); return } navigate(`/clients/${clientId}/projects/${project.id}`) }}
                    className={`flex items-center gap-4 px-5 py-3 cursor-pointer hover:bg-surface transition-colors ${i > 0 ? 'border-t border-border' : ''}`}>
                    <div className="min-w-0 flex-1 flex items-center gap-3">
                      <span className="text-[10px] font-mono text-muted w-24 flex-shrink-0 truncate"><RowLink to={uiPaths.clientProject(clientId, project.id)}>{project.project_code}</RowLink></span>
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-semibold text-text truncate"><RowLink to={uiPaths.clientProject(clientId, project.id)} title={projectLabel(project)}>{projectLabel(project)}</RowLink></p>
                        {project.workflow_name && <p className="text-xs text-muted">{project.workflow_name}</p>}
                        <ChapterStatusBlock project={project} />
                      </div>
                    </div>
                    {project.status && <Badge variant={statusV} className="flex-shrink-0">{project.status}</Badge>}
                    <IntakeChip fileDetails={project.file_details} className="flex-shrink-0" />
                    <TrialChip project={project} className="flex-shrink-0" />
                    <div className="flex items-center gap-4 text-xs text-muted flex-shrink-0">
                      {project.project_manager && <span>PM: {useUsersStore.getState().getUserDisplayNameByUsername(project.project_manager)}</span>}
                      {project.due_date && (
                        <span
                          onClick={e => {
                            if (project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0) {
                              e.stopPropagation()
                              setHistoryProject(project)
                            }
                          }}
                          className={`flex items-center gap-1 ${project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 ? 'hover:text-primary' : ''}`}
                          title={project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 ? HISTORY_TOOLTIP : undefined}
                        >
                          <CalendarDays size={11} /> {formatDate(project.due_date)}
                          {project.due_date_history && Array.isArray(project.due_date_history) && project.due_date_history.length > 0 && (
                            <History size={11} className="text-amber-500" />
                          )}
                        </span>
                      )}
                      <PageChips project={project} />
                    </div>
                    <ChevronRight size={14} className="text-muted flex-shrink-0" />
                  </div>
                )
              })}
            </div>
          )}

          {/* Details — full table */}
          {viewMode === 'details' && (
            <div className="bg-card rounded-xl border border-border shadow-sm overflow-x-auto">
              <table className="w-full text-sm border-collapse min-w-max">
                <thead>
                  <tr className="border-b border-border bg-surface">
                    {['Code', 'Title', 'Status', 'Workflow', 'PM', 'Due Date', 'Chapters', 'Pages'].map(h => (
                      <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider whitespace-nowrap" title={h === 'History' ? HISTORY_TOOLTIP : h === 'Pages' ? PAGES_TOOLTIP : undefined}>{h}</th>
                    ))}
                    {EXTRA_TABLE_HEADERS.map(h => (
                      <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider whitespace-nowrap">{h}</th>
                    ))}
                    {canAccess(['admin']) && <th className="px-4 py-3"></th>}
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((project, i) => {
                    const statusV = project.status ? statusToBadge(project.status.toLowerCase()) : 'default'
                    return (
                      <tr key={project.id}
                        onClick={() => { if (blockedByPlanning(project)) { toast.error('Planning not approved yet.'); return } navigate(`/clients/${clientId}/projects/${project.id}`) }}
                        className={`cursor-pointer hover:bg-surface transition-colors ${i > 0 ? 'border-t border-border' : ''}`}>
                        <td className="px-4 py-3 font-mono text-xs text-muted whitespace-nowrap">{project.project_code ? <RowLink to={uiPaths.clientProject(clientId, project.id)}>{project.project_code}</RowLink> : '—'}</td>
                        <td className="px-4 py-3 font-semibold text-text max-w-xs truncate"><RowLink to={uiPaths.clientProject(clientId, project.id)} title={projectLabel(project)}>{projectLabel(project)}</RowLink></td>
                        <td className="px-4 py-3"><Badge variant={statusV}>{project.status ?? '—'}</Badge></td>
                        <td className="px-4 py-3 text-xs text-muted whitespace-nowrap">{project.workflow_name ?? '—'}</td>
                        <td className="px-4 py-3 text-xs text-muted whitespace-nowrap">{project.project_manager ? useUsersStore.getState().getUserDisplayNameByUsername(project.project_manager) : '—'}</td>
                        <td className="px-4 py-3 text-xs text-muted whitespace-nowrap">
                          {formatDate(project.due_date)}
                        </td>
                        <td className="px-4 py-3 text-xs text-center text-text font-medium" title="Completed / total chapters">
                          {(project.wms_chapter_total ?? 0) > 0
                            ? `${project.chapter_status_counts?.completed ?? 0} / ${project.wms_chapter_total}`
                            : ((project as any).chapter_count ?? '—')}
                        </td>
                        <td className="px-4 py-3 text-xs text-muted whitespace-nowrap" title={PAGES_TOOLTIP}>
                          {[
                            project.estimated_pages != null ? `Est. ${project.estimated_pages}` : null,
                            (project.actual_pages ?? 0) > 0 ? `${project.actual_pages} act.` : null,
                            project.ms_pages ? `MS ${project.ms_pages}` : null,
                            project.proof_pages ? `Proof ${project.proof_pages}` : null,
                          ].filter(Boolean).join(' · ') || '—'}
                        </td>
                        <ExtraTableCells project={project} />
                        {canAccess(['admin']) && (
                          <td className="px-4 py-3 text-right">
                            <button
                              onClick={e => { e.stopPropagation(); setProjectToDelete(project.id) }}
                              title="Delete project"
                              className="text-red-500 hover:text-red-600 transition-colors"
                            >
                              <Trash2 size={14} />
                            </button>
                          </td>
                        )}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      <Modal
        isOpen={projectToDelete !== null}
        onClose={() => setProjectToDelete(null)}
        onConfirm={handleDeleteProject}
        title="Delete Project"
        description="Are you sure you want to delete this project?"
        confirmLabel="Delete"
      />
    </div>
  )
}
