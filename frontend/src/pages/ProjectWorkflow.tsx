import { useState, useEffect, useMemo, useRef, useCallback } from 'react'
import { useElementHeight } from '@/hooks/useElementHeight'
import { batchLabel } from '@/utils/batchLabel'
import { canEditProjectInfo } from '@/utils/projectEdit'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useNavigate, useLocation } from 'react-router-dom'
import {
  ArrowLeft, ChevronRight,
  Calendar, Clock, Zap, BookOpen, AlertCircle, CheckCircle2, AlertTriangle,
  RotateCcw, Layers, User, BookMarked, Info, Edit2, Plus, Bookmark, Search, Trash2,
  Download, Upload, Mail, FolderOpen, Lock, PauseCircle, PlayCircle, Calculator
} from 'lucide-react'
import {
  HoldChip, ProjectHoldBanner, HoldChaptersDialog, HoldProjectDialog,
} from '@/components/hold/HoldDialogs'
import { ViewSwitcher } from '@/components/ui/ViewSwitcher'
import { IntakePanel } from '@/components/intake/IntakePanel'
import { PathLine } from '@/components/intake/PathLine'
import { NewChaptersByPath, type PathTrack } from '@/components/intake/NewChaptersByPath'
import { IntakeChip } from '@/components/intake/IntakeChip'
import { projectIntake } from '@/utils/intake'
import { useViewMode } from '@/hooks/useViewMode'
import { inputsApi, type MaBatchSummary } from '@/api/inputs'
import { projectsApi } from '@/api/projects'
import type { Project } from '@/api/projects'
import { chaptersApi } from '@/api/chapters'
import type { Chapter, HoldInfo, ProjectHolds } from '@/api/chapters'
import { workflowsApi } from '@/api/workflows'
import type { WorkflowStage } from '@/api/workflows'
import { usersApi } from '@/api/users'
import type { User as AppUser } from '@/api/users'
import { stageDetailsApi } from '@/api/stageDetails'
import { stagesApi } from '@/api/stages'
import type { Stage } from '@/api/stages'
import { toast } from '@/store/useToastStore'
import { FullPageSpinner, Spinner } from '@/components/ui/Spinner'
import { uiPaths } from '@/utils/appPaths'
import { RowLink } from '@/components/projects/ProjectListExtras'
import { ArtPlanEmailOption, artPlanToastMessage } from '@/components/projects/ArtPlanEmailOption'
import { showPlanEmailDrafts } from '@/features/projects/usePlanEmailApproval'
import { useStylesheetsQuery } from '@/features/stylesheets/useStylesheetsQuery'
import { ProjectInfoModal } from './ProjectInfoModal'
import { ProjectBookMapModal } from './ProjectBookMapModal'
import { EstimateDialog } from '@/components/estimation/EstimateDialog'
import { Modal } from '@/components/ui/Modal'
import { UploadZone } from '@/components/ui/UploadZone'
import { getApiErrorMessage } from '@/api/client'
import { uploadChapterFiles } from '@/api/files'
import { useRBAC } from '@/hooks/useRBAC'
import { ROLE_PERMISSIONS } from '@/config/rbacConfig'
import { BulkDownloadModal } from '@/features/projects/bulk/BulkDownloadModal'
import { ProjectBulkUploadModal } from '@/features/projects/bulk/ProjectBulkUploadModal'
import { workspaceApi } from '@/features/workspace/api'
import type { PickerPerson } from '@/features/workspace/components/AssigneePicker'
import { GroupMoves } from '@/features/workspace/components/GroupMoves'
import { CustodyBadge } from '@/features/workspace/components/Primitives'
import { CUSTODY } from '@/features/workspace/constants'
import type { CustodyStatus, ProjectTaskRow, WorkspaceItem } from '@/features/workspace/types'
import { toDayKey } from '@/features/workspace/utils/dates'
import { bulkActionsFor } from '@/features/workspace/utils/moves'
import { isSampleChapter, linkedChapter, chapterTrack, isProjectCopyWorkflow, workflowDisplayName } from '@/utils/chapterTrack'
import { mainWorkflow, mergeStageOrders } from '@/utils/stageOrder'
import { ConvertTrialDialog } from '@/features/projects/tracks/ConvertTrialDialog'

interface FinalDeliveryFile {
  id: number
  chapter_id: number
  chapter_number: string
  chapter_title: string | null
  filename: string
  extension: string
}

// ── Helpers ────────────────────────────────────────────────────────────────────

const WEEK_MONTHS: Record<string, number> = {
  jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5,
  jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11,
}

function parseWeeklyDateMs(label: string): number | null {
  const m = /^(\d{1,2})-([A-Za-z]{3})-(\d{2,4})$/.exec((label || '').trim())
  if (!m) return null
  const mon = WEEK_MONTHS[m[2].toLowerCase()]
  if (mon === undefined) return null
  const day = parseInt(m[1], 10)
  const yr = m[3].length === 2 ? 2000 + parseInt(m[3], 10) : parseInt(m[3], 10)
  return new Date(yr, mon, day).getTime()
}

function formatWeeklyLabelFromIso(iso: string): string {
  if (!iso) return ''
  const [y, m, d] = iso.split('-')
  const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  const idx = parseInt(m, 10) - 1
  if (!y || !d || isNaN(idx) || idx < 0 || idx > 11) return iso
  return `${d.padStart(2, '0')}-${monthNames[idx]}-${y.slice(-2)}`
}

function toIsoDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function getRecentMondayIso(ref: Date = new Date()): string {
  const copy = new Date(ref.getFullYear(), ref.getMonth(), ref.getDate())
  const day = copy.getDay()
  const diff = day === 0 ? -6 : 1 - day
  copy.setDate(copy.getDate() + diff)
  return toIsoDate(copy)
}

function addDaysIso(iso: string, days: number): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  if (!m) return ''
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  d.setDate(d.getDate() + days)
  return toIsoDate(d)
}

function sortChapters(a: { chapters: string }, b: { chapters: string }) {
  function getOrderValue(ch: string) {
    if (ch === 'FM') return { type: 1, val: 0, str: '' }
    if (/^\d+$/.test(ch)) return { type: 2, val: parseInt(ch, 10), str: '' }
    const wkMs = parseWeeklyDateMs(ch)
    if (wkMs !== null) return { type: 2, val: wkMs, str: '' }
    if (ch === 'BM') return { type: 3, val: 0, str: '' }
    if (/^[A-Za-z]$/.test(ch)) return { type: 4, val: 0, str: ch }
    return { type: 5, val: 0, str: ch }
  }
  const orderA = getOrderValue(a.chapters)
  const orderB = getOrderValue(b.chapters)
  if (orderA.type !== orderB.type) return orderA.type - orderB.type
  if (orderA.type === 2) return orderA.val - orderB.val
  return orderA.str.localeCompare(orderB.str)
}

function orderStages(stages: WorkflowStage[]): WorkflowStage[] {
  const byName = new Map((stages || []).map(s => [s.stage_name, s]))
  const first = stages.find(s => !s.previous_stage)
  if (!first) return stages
  const result: WorkflowStage[] = []
  const visited = new Set<string>()
  let cur: WorkflowStage | undefined = first
  while (cur && !visited.has(cur.stage_name)) {
    visited.add(cur.stage_name)
    result.push(cur)
    cur = cur.next_stage ? byName.get(cur.next_stage) : undefined
  }
  stages.forEach(s => { if (!visited.has(s.stage_name)) result.push(s) })
  return result
}

type StageInfo = { due: string; sla: number | null }

function getLocalTodayStr(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function extractDueDateStr(due: string | null | undefined): string {
  if (!due) return ''
  const isoMatch = /^(\d{4}-\d{2}-\d{2})/.exec(due.trim())
  if (isoMatch) return isoMatch[1]
  const parsed = new Date(due)
  if (Number.isNaN(parsed.getTime())) return ''
  return `${parsed.getFullYear()}-${String(parsed.getMonth() + 1).padStart(2, '0')}-${String(parsed.getDate()).padStart(2, '0')}`
}

function isDelayed(ch: Chapter, plannedDueDates?: Map<string, StageInfo>): boolean {
  if (ch.status === 'complete') return false
  const due = (ch.stage_name && plannedDueDates)
    ? (plannedDueDates.get(`${ch.chapters}||${ch.stage_name}`)?.due ?? ch.due_date)
    : ch.due_date
  const dueStr = extractDueDateStr(due)
  return !!dueStr && dueStr < getLocalTodayStr()
}

// Effective due = planned_end_date for the chapter's current stage (dynamic), falling back to chapter.due_date
function getEffectiveDue(ch: Chapter, plannedDueDates: Map<string, StageInfo>): { due: string | null; delayed: boolean } {
  const info = ch.stage_name ? plannedDueDates.get(`${ch.chapters}||${ch.stage_name}`) : undefined
  const due = info?.due ?? ch.due_date
  const dueStr = extractDueDateStr(due)
  const delayed = !!dueStr && ch.status !== 'complete' && dueStr < getLocalTodayStr()
  return { due, delayed }
}

/** chapter||stage → planned due date of the first-created stages_details row (the planner's date). */
function buildDueDateMap(details: { chapters: string; stage_name: string; planned_end_date?: string | null; sla?: number | null; created_at: string }[]): Map<string, StageInfo> {
  const sorted = [...details].sort(
    (a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime()
  )
  const dueDateMap = new Map<string, StageInfo>()
  for (const d of sorted) {
    if (!d.planned_end_date) continue
    const key = `${d.chapters}||${d.stage_name}`
    if (dueDateMap.has(key)) continue
    const due = d.planned_end_date.split('T')[0]
    dueDateMap.set(key, { due, sla: d.sla } as StageInfo)
  }
  return dueDateMap
}

function formatDate(d: string | null | undefined): string {
  if (!d) return '—'
  return new Date(d).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
}

function statusMeta(status: string, workflow?: string | null): { cls: string; label: string } {
  if ((status === 'Received' || !status) && !workflow?.trim()) {
    return { cls: 'bg-indigo-50 text-indigo-700 border border-indigo-200', label: 'Awaiting planning' }
  }
  switch (status) {
    case 'complete': return { cls: 'bg-emerald-50 text-emerald-700 border border-emerald-200', label: 'Complete' }
    case 'In-progress': return { cls: 'bg-amber-50  text-amber-700  border border-amber-200', label: 'In Progress' }
    case 'Hold': return { cls: 'bg-slate-50  text-slate-600  border border-slate-200', label: 'Hold' }
    case 'In-query': return { cls: 'bg-blue-50   text-blue-700   border border-blue-200', label: 'In-query' }
    default: return { cls: 'bg-gray-50   text-gray-600   border border-gray-200', label: status }
  }
}

function isInputsChapterName(name: string | null | undefined): boolean {
  const low = (name || '').trim().toLowerCase()
  return low === 'inputs' || /^inputs\s+b\d+$/i.test(low)
}

function inputsBatchNumber(name: string | null | undefined): number | undefined {
  const m = /^inputs\s+b(\d+)$/i.exec((name || '').trim())
  return m ? Number(m[1]) : undefined
}

function inputsChapterDisplayLabel(name: string): string {
  const b = inputsBatchNumber(name)
  return b && b > 1 ? `Inputs · ${batchLabel(b)}` : 'Inputs (whole project)'
}

function cardBorderCls(ch: Chapter, plannedDueDates?: Map<string, StageInfo>): string {
  if (ch.status === 'complete') return 'border-l-4 border-l-emerald-500'
  if (isDelayed(ch, plannedDueDates)) return 'border-l-4 border-l-red-500'
  if (ch.priority === 'Fast Track') return 'border-l-4 border-l-purple-500'
  if (ch.status === 'In-progress') return 'border-l-4 border-l-amber-400'
  if (ch.status === 'Hold') return 'border-l-4 border-l-slate-400'
  if (ch.status === 'In-query') return 'border-l-4 border-l-blue-400'
  return 'border-l-4 border-l-border'
}

// ── Summary Widget ─────────────────────────────────────────────────────────────

function SummaryWidget({ label, value, icon: Icon, iconCls, onClick, active }: {
  label: string; value: number; icon: React.ElementType; iconCls: string
  onClick?: () => void; active?: boolean
}) {
  return (
    <div
      onClick={onClick}
      className={`bg-card rounded-xl border px-4 py-3 flex items-center gap-3 shadow-sm transition-all flex-1 min-w-0 ${onClick ? 'cursor-pointer hover:shadow-md' : ''
        } ${active ? 'border-primary ring-1 ring-primary/30' : 'border-border'}`}
    >
      <div className={`p-2 rounded-xl ${iconCls}`}><Icon size={15} /></div>
      <div>
        <p className="text-xl font-bold text-text">{value}</p>
        <p className="text-xs text-muted">{label}</p>
      </div>
    </div>
  )
}

// ── Role config ────────────────────────────────────────────────────────────────

// Roles that work across every stage rather than owning a specific one — edit this
// list to change which roles are exempt from workflow-rail highlighting and always
// selectable in assignee dropdowns regardless of stage role mapping.
const PRIVILEGED_ROLES = ['project manager', 'admin', 'team lead']

function isPrivilegedRole(role: string): boolean {
  const norm = role.toLowerCase()
  return PRIVILEGED_ROLES.some(p => norm.includes(p))
}

function normalizeRole(role: string): string {
  return role.toLowerCase().replace(/\s+/g, '')
}

// True if a user with `userRole` may be assigned to `stageName`: their Role (User Management)
// must be one of the stage's Roles (Stage Management) — no exceptions, the server enforces the
// same rule. Stages with no roles mapped impose no restriction (fail open).
function isRoleAllowedForStage(userRole: string, stageName: string | null | undefined, stageRolesMap: Map<string, string[]>): boolean {
  if (!userRole) return false
  // No Admin exception: only roles listed for the stage in Stage Management (list "Admin" there to allow it).
  if (!stageName) return true
  const stageRoles = stageRolesMap.get(stageName)
  if (!stageRoles || stageRoles.length === 0) return true
  const norm = normalizeRole(userRole)
  return stageRoles.some(r => normalizeRole(r) === norm)
}

// ── Workflow Rail ──────────────────────────────────────────────────────────────

function WorkflowRail({ stages, chapters, filterStage, onStageClick, stageRolesMap }: {
  stages: WorkflowStage[]
  chapters: Chapter[]
  filterStage: string
  onStageClick: (s: string) => void
  stageRolesMap: Map<string, string[]>
}) {
  const { roles, canAccess } = useRBAC()

  const countByStage = useMemo(() => {
    const m = new Map<string, number>()
    chapters.forEach(c => { if (c.stage_name) m.set(c.stage_name, (m.get(c.stage_name) ?? 0) + 1) })
    return m
  }, [chapters])

  // PM/Admin/Team Lead roles work across all stages, so they get no per-stage highlight.
  const isHighlightExempt = roles.some(isPrivilegedRole)

  if (stages.length === 0) return null

  return (
    <div className="sticky top-0 z-20 bg-background/95 backdrop-blur border-b border-border px-6 py-3">
      <div className="flex items-center gap-1 overflow-x-auto pb-0.5 scrollbar-none">
        <Layers size={13} className="text-muted flex-shrink-0 mr-1" />
        {(stages || []).map((stage, i) => {
          const cnt = countByStage.get(stage.stage_name) ?? 0
          const active = filterStage === stage.stage_name
          const isMyStage = !isHighlightExempt
            && canAccess(stageRolesMap.get(stage.stage_name) ?? [])
          return (
            <span key={stage.stage_name} className="flex items-center gap-1 flex-shrink-0">
              <button
                onClick={() => onStageClick(stage.stage_name)}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium transition-colors whitespace-nowrap ${active
                  ? 'bg-primary text-white'
                  : isMyStage
                    ? 'bg-amber-50 border border-amber-300 text-amber-800 hover:bg-amber-100'
                    : 'bg-card border border-border text-text hover:bg-accent'
                  }`}
              >
                {/* <span className={`w-4 h-4 rounded-full text-[9px] font-bold flex items-center justify-center flex-shrink-0 ${
                  active ? 'bg-white/20 text-white' : 'bg-primary/10 text-primary'
                }`}>{i + 1}</span> */}
                {stage.stage_name}
                {cnt > 0 && (
                  <span className={`px-1 py-0.5 rounded text-[9px] font-bold ${active ? 'bg-white/20 text-white' : isMyStage ? 'bg-amber-500/20 text-amber-800' : 'bg-primary/10 text-primary'
                    }`}>{cnt}</span>
                )}
              </button>
              {i < stages.length - 1 && <ChevronRight size={10} className="text-muted" />}
            </span>
          )
        })}
      </div>
    </div>
  )
}

// ── Assignee Select ────────────────────────────────────────────────────────────

function getUserDisplayName(user_name: string | null | undefined, users: AppUser[]): string {
  if (!user_name) return 'Unassigned'
  const u = users.find(x => x.user_name === user_name)
  if (u) {
    const fn = (u.first_name || '').trim()
    const ln = (u.last_name || '').trim()
    const full = `${fn} ${ln}`.trim()
    if (full) return full
  }
  return user_name
}

function AssigneeSelect({ value, users, onChange, disabled, widthCls = 'w-28', className, onClick, updating, stageName, stageRolesMap, emptyLabel }: {
  value: string | null
  /** What to show when no one is set (default "Unassigned"), e.g. the stage owner in a direct-move stage. */
  emptyLabel?: string
  users: AppUser[]
  onChange: (val: string) => void
  disabled?: boolean
  widthCls?: string
  className?: string
  onClick?: (e: React.MouseEvent) => void
  updating?: boolean
  // When provided, the dropdown is restricted to users whose role is mapped to
  // this stage (plus PRIVILEGED_ROLES) — the currently-assigned user is always
  // kept as an option even if their role no longer matches the stage mapping.
  stageName?: string | null
  stageRolesMap?: Map<string, string[]>
}) {
  const { canAccess } = useRBAC()
  const canEdit = canAccess(ROLE_PERMISSIONS.edit_assignee)

  const currentDisplay = value ? getUserDisplayName(value, users) : (emptyLabel ?? 'Unassigned')

  if (!canEdit) {
    return (
      <span className={`text-[11px] text-text font-medium px-2 py-0.5 border border-transparent truncate block ${widthCls} ${className ?? ''}`} title={currentDisplay}>
        {currentDisplay}
      </span>
    )
  }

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

  const active = users.filter(u => u.active_status)
  const assignable = stageRolesMap
    ? active.filter(u => isRoleAllowedForStage(u.role || '', stageName, stageRolesMap) || u.user_name === value)
    : active

  const filteredAssignable = assignable.filter(u => {
    if (!searchQuery) return true;
    const fn = (u.first_name || '').trim()
    const ln = (u.last_name || '').trim()
    const fullName = `${fn} ${ln}`.trim().toLowerCase()
    const sq = searchQuery.toLowerCase()
    return fullName.includes(sq) || u.user_name.toLowerCase().includes(sq)
  })

  return (
    <div className={`relative flex items-center ${widthCls} ${className ?? ''}`} onClick={onClick} ref={popoverRef}>
      <button
        type="button"
        disabled={disabled || updating}
        onClick={(e) => {
          e.stopPropagation();
          if (!disabled && !updating) setIsOpen(prev => !prev)
        }}
        className={`flex items-center justify-between w-full text-[11px] bg-background border rounded-md pl-2 pr-6 py-0.5 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 transition-colors ${isOpen ? 'border-primary ring-1 ring-primary/40' : 'border-border'} disabled:opacity-60 cursor-pointer`}
        title={currentDisplay}
      >
        <span className="truncate">{currentDisplay}</span>
        {updating ? (
          <span className="absolute right-1.5 flex items-center justify-center pointer-events-none">
            <Spinner size="sm" className="w-3 h-3 border-primary/30 border-t-primary" />
          </span>
        ) : (
          <span className="pointer-events-none absolute right-1.5 text-muted text-[9px] transition-transform duration-200" style={{ transform: isOpen ? 'rotate(180deg)' : 'none' }}>▾</span>
        )}
      </button>

      {isOpen && (
        <div className="absolute top-[calc(100%+6px)] left-0 w-52 bg-card border border-border shadow-[0_12px_40px_-8px_rgba(0,0,0,0.15)] rounded-xl py-1.5 z-[100] max-h-72 flex flex-col backdrop-blur-3xl ring-1 ring-black/5 animate-in fade-in slide-in-from-top-2 duration-200">
          <div className="px-1.5 pb-1 mb-1 border-b border-border/50 shrink-0 space-y-1">
            <div className="relative px-1 pt-1 pb-1">
              <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <input
                type="text"
                placeholder="Search assignees..."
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
            {filteredAssignable.length === 0 ? (
              <div className="text-[11px] text-muted-foreground px-2.5 py-3 text-center">No results found</div>
            ) : (
              filteredAssignable.map(u => {
                const fn = (u.first_name || '').trim()
                const ln = (u.last_name || '').trim()
                const fullName = `${fn} ${ln}`.trim()
                const label = fullName || u.user_name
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
                      {!isSelected && <User size={12} strokeWidth={2} className="opacity-0 group-hover:opacity-40 text-muted-foreground transition-opacity" />}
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

function FilterAssigneeDropdown({
  value,
  onChange,
  assigneeOptions,
  users
}: {
  value: string
  onChange: (val: string) => void
  assigneeOptions: string[]
  users: AppUser[]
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

  const filteredOptions = assigneeOptions.filter(u => {
    if (!searchQuery) return true;
    const name = getUserDisplayName(u, users).toLowerCase()
    const sq = searchQuery.toLowerCase()
    return name.includes(sq) || u.toLowerCase().includes(sq)
  })

  const currentDisplay = value ? getUserDisplayName(value, users) : 'All Assignees'

  return (
    <div className="relative flex items-center" ref={popoverRef}>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation()
          setIsOpen(prev => !prev)
        }}
        className={`flex items-center justify-between w-[160px] text-xs bg-card border rounded-lg pl-3 pr-8 py-1.5 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 transition-colors ${isOpen ? 'border-primary ring-1 ring-primary/40' : 'border-border'} cursor-pointer shadow-sm hover:shadow-md`}
        title={currentDisplay}
      >
        <span className="flex items-center flex-1 min-w-0 overflow-hidden">
          <span className="truncate leading-tight block w-full text-left">{currentDisplay}</span>
        </span>
        <span className="pointer-events-none absolute right-2.5 text-muted transition-transform duration-200 flex-shrink-0" style={{ transform: isOpen ? 'rotate(180deg)' : 'none' }}>▾</span>
      </button>

      {isOpen && (
        <div className="absolute top-[calc(100%+8px)] left-0 w-56 bg-card border border-border shadow-[0_12px_40px_-8px_rgba(0,0,0,0.15)] rounded-xl py-1.5 z-[100] max-h-72 flex flex-col backdrop-blur-3xl ring-1 ring-black/5 animate-in fade-in slide-in-from-top-2 duration-200">
          <div className="px-1.5 pb-1 mb-1 border-b border-border/50 shrink-0 space-y-1">
            <div className="relative px-1 pt-1 pb-1">
              <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <input
                type="text"
                placeholder="Search assignees..."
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
              <span className="group-hover:translate-x-0.5 transition-transform duration-200">All Assignees</span>
            </button>
          </div>

          <div className="px-1.5 flex flex-col gap-0.5 overflow-y-auto">
            {filteredOptions.length === 0 ? (
              <div className="text-[11px] text-muted-foreground px-2.5 py-3 text-center">No results found</div>
            ) : (
              filteredOptions.map(u => {
                const label = getUserDisplayName(u, users)
                const isSelected = value === u

                return (
                  <button
                    key={u}
                    type="button"
                    className={`w-full text-left px-2.5 py-1.5 text-[11px] transition-all rounded-md flex items-center gap-2 group ${isSelected
                      ? 'bg-primary/10 text-primary font-medium'
                      : 'text-foreground hover:bg-muted/40'
                      }`}
                    onClick={(e) => {
                      e.stopPropagation()
                      setIsOpen(false)
                      if (value !== u) onChange(u)
                    }}
                  >
                    <div className={`w-4 h-4 rounded flex items-center justify-center shrink-0 transition-colors ${isSelected ? 'text-primary' : 'text-transparent'
                      }`}>
                      {isSelected && <CheckCircle2 size={12} strokeWidth={3} />}
                      {!isSelected && <User size={12} strokeWidth={2} className="opacity-0 group-hover:opacity-40 text-muted-foreground transition-opacity" />}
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

// ── Chapter Card ───────────────────────────────────────────────────────────────

interface ChapterCardProps {
  chapter: Chapter
  users: AppUser[]
  plannedDueDates: Map<string, StageInfo>
  stageRolesMap: Map<string, string[]>
  stageDetails?: any[]
  onAssigneeChange: (chapter: Chapter, val: string) => Promise<boolean>
  onViewDetails: (chapter: Chapter) => void
  onOpenDelaySummary?: (chapter: Chapter) => void
  onDelete?: (chapter: Chapter) => void
  canDelete?: boolean
  /** The chapter's task in its current stage (custody + notes). */
  task?: ProjectTaskRow
  /** Group selection: undefined = no checkbox (the viewer has no group move on this chapter). */
  selected?: boolean
  onToggleSelect?: (on: boolean) => void
  /** Direct-move stage: open the Move-to-next-stage dialog for this chapter. */
  onMove?: () => void
  /** Stage owner's name: who is working on a direct-move chapter when no one else is set. */
  stageOwnerName?: string | null
  isWeeklyProject?: boolean
  weeklyCounts?: { input: number; edited: number }
  onUploadEdited?: (chapter: Chapter) => void
  onDispatch?: (chapter: Chapter) => void
  /** Open chapter hold (files missing), if any. */
  hold?: HoldInfo
  onHold?: (chapter: Chapter) => void
  onResume?: (chapter: Chapter) => void
  /** On hold and the viewer isn't the PM / Admin: the card can't be opened or changed. */
  frozen?: boolean
  /** Manuscript chapter: its linked Art / Sample items ("Ch 01 - Art", "Ch 01 - Sample"). */
  linkedItems?: { label: string; track: string; stage: string | null; done: boolean }[]
  /** Art / Sample item: the chapter it belongs to ("01" / "Book") and its workflow; click opens that chapter. */
  linkedTo?: { chapter: string; workflow: string | null; onOpen?: () => void }
}

function LinkedLines({ linkedItems, linkedTo }: Pick<ChapterCardProps, 'linkedItems' | 'linkedTo'>) {
  if (!linkedTo && !(linkedItems && linkedItems.length)) return null
  return (
    <div className="mt-1 space-y-0.5" data-testid="chapter-links">
      {linkedTo && (
        <button
          type="button"
          onClick={e => { e.stopPropagation(); linkedTo.onOpen?.() }}
          className="text-[11px] text-violet-700 hover:underline text-left"
        >
          ↳ linked to {linkedTo.chapter === 'Book' ? 'the whole book' : `Chapter ${linkedTo.chapter}`}
          {linkedTo.workflow ? <span className="text-muted"> · {workflowDisplayName(linkedTo.workflow)}</span> : null}
        </button>
      )}
      {(linkedItems || []).map(it => (
        <div key={it.label} className="text-[11px] text-muted flex items-center gap-1">
          <span className={`px-1 rounded border text-[10px] font-semibold ${it.track === 'sample' ? 'bg-violet-50 text-violet-700 border-violet-200' : 'bg-orange-50 text-orange-700 border-orange-200'}`}>
            {it.track === 'sample' ? 'Sample' : 'Art'}
          </span>
          <span className="truncate">{it.label}</span>
          <span>· {it.done ? 'Completed' : (it.stage || 'Not started')}</span>
        </div>
      ))}
    </div>
  )
}

function ChapterCard({ chapter, users, plannedDueDates, stageRolesMap, stageDetails, onAssigneeChange, onViewDetails, onOpenDelaySummary, onDelete, canDelete, task, selected, onToggleSelect, onMove, stageOwnerName, isWeeklyProject, weeklyCounts, onUploadEdited, onDispatch, hold, onHold, onResume, frozen, linkedItems, linkedTo }: ChapterCardProps) {
  const [updating, setUpdating] = useState(false)

  const status = statusMeta(chapter.status, chapter.workflow)
  const { due: effectiveDue, delayed } = getEffectiveDue(chapter, plannedDueDates)

  // Compute delayed stages for this chapter (only previous completed stages and current active stage)
  const delayedStagesList = useMemo(() => {
    if (!stageDetails || stageDetails.length === 0) return []
    const todayStr = getLocalTodayStr()
    const chDetails = stageDetails.filter((d: any) => d.chapters === chapter.chapters)
    const sorted = [...chDetails].sort((a: any, b: any) => (a.id || 0) - (b.id || 0))

    // Determine current active stage index:
    // First stage matching chapter.stage_name, or first uncompleted stage
    let activeIdx = -1
    if (chapter.stage_name) {
      activeIdx = sorted.findIndex(s => s.stage_name?.trim().toLowerCase() === chapter.stage_name?.trim().toLowerCase())
    }
    if (activeIdx === -1) {
      activeIdx = sorted.findIndex(s => {
        const st = (s.stage_status || '').toLowerCase()
        return st !== 'completed' && st !== 'complete' && !s.actual_end_date
      })
    }
    if (activeIdx === -1) {
      activeIdx = sorted.length - 1
    }

    const list: { stageName: string; delayDays: number; wasCompletedWithDelay: boolean }[] = []
    sorted.forEach((s, idx) => {
      // Ignore future stages (stages occurring after the current active stage)
      if (idx > activeIdx) return

      const sEnd = s.planned_end_date ? s.planned_end_date.split('T')[0] : ''
      const aEnd = s.actual_end_date ? s.actual_end_date.split('T')[0] : ''
      const isCompleted = Boolean(aEnd || (s.stage_status || '').toLowerCase() === 'completed')

      if (isCompleted && sEnd && aEnd && aEnd > sEnd) {
        // Previous stage completed with delay
        const diff = Math.floor((new Date(aEnd).getTime() - new Date(sEnd).getTime()) / (1000 * 60 * 60 * 24))
        list.push({
          stageName: s.stage_name,
          delayDays: Math.max(1, diff),
          wasCompletedWithDelay: true,
        })
      } else if (!isCompleted && idx === activeIdx && sEnd && sEnd < todayStr) {
        // Current active stage is overdue
        const diff = Math.floor((new Date(todayStr).getTime() - new Date(sEnd).getTime()) / (1000 * 60 * 60 * 24))
        list.push({
          stageName: s.stage_name,
          delayDays: Math.max(1, diff),
          wasCompletedWithDelay: false,
        })
      }
    })
    return list
  }, [stageDetails, chapter.chapters, chapter.stage_name])

  async function handleAssignee(val: string) {
    setUpdating(true)
    await onAssigneeChange(chapter, val)
    setUpdating(false)
  }

  return (
    <div
      className={`bg-card rounded-xl border border-border shadow-sm flex flex-col transition-shadow hover:shadow-md ${cardBorderCls(chapter, plannedDueDates)} ${selected ? 'ring-2 ring-primary' : ''} ${frozen ? 'pointer-events-none select-none grayscale opacity-60' : ''}`}
      aria-disabled={frozen || undefined}
      title={frozen ? 'On hold — frozen until the PM resumes it' : undefined}
    >

      {/* Header */}
      <div className="px-4 pt-3.5 pb-2.5">
        <div className="flex items-start justify-between gap-2 mb-1">
          {selected !== undefined && (
            <input
              type="checkbox"
              checked={selected}
              onChange={e => onToggleSelect?.(e.target.checked)}
              aria-label={`Select ${chapter.chapter_title || chapter.chapters}`}
              className="mt-0.5 size-4 flex-shrink-0 cursor-pointer accent-primary"
            />
          )}
          <div className="min-w-0 flex-1 cursor-pointer" onClick={() => onViewDetails(chapter)}>
            <div className="flex items-center gap-1.5">
              <p className="text-xs font-bold text-primary uppercase tracking-wide hover:underline">{chapter.chapters}</p>
              {(chapter.revision ?? 1) > 1 && (
                <span className="text-[10px] font-bold px-1.5 py-0.2 rounded bg-purple-100 text-purple-700 border border-purple-200">
                  Rev {chapter.revision}
                </span>
              )}
            </div>
            <p className="text-sm font-medium text-text mt-0.5 line-clamp-2 leading-snug hover:text-primary transition-colors">
              {chapter.chapter_title || chapter.chapters}
            </p>
            <LinkedLines linkedItems={linkedItems} linkedTo={linkedTo} />
          </div>
          <div className="flex flex-col items-end gap-1 flex-shrink-0">
            <div className="flex items-center gap-1.5">
              {chapter.stage_name && (
                <span className="px-2 py-0.5 rounded-md text-[10px] font-semibold bg-primary/10 text-primary">
                  {chapter.stage_name}
                </span>
              )}
              {task ? (
                <CustodyBadge status={task.item.custody_status} direct={task.item.direct_move} />
              ) : (
                <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${status.cls}`}>{status.label}</span>
              )}
              {!hold && onHold && (
                <button
                  type="button"
                  onClick={e => { e.stopPropagation(); onHold(chapter) }}
                  title="Put on hold (files missing)"
                  aria-label={`Put ${chapter.chapters} on hold`}
                  className="p-1 rounded text-slate-500 hover:text-slate-700 hover:bg-slate-100 transition-colors"
                >
                  <PauseCircle size={13} />
                </button>
              )}
              {canDelete && onDelete && (
                <button
                  type="button"
                  onClick={e => { e.stopPropagation(); onDelete(chapter) }}
                  title="Delete chapter"
                  className="p-1 rounded text-red-500 hover:text-red-700 hover:bg-red-50 transition-colors ml-0.5"
                >
                  <Trash2 size={13} />
                </button>
              )}
            </div>
            {delayed && (
              <div className="flex flex-col items-end">
                <span
                  className="inline-flex items-center gap-0.5 text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200"
                >
                  <AlertCircle size={8} /> Delayed
                </span>
                {(() => {
                  const currentOverdue = delayedStagesList.find(ds => !ds.wasCompletedWithDelay)
                  return currentOverdue ? (
                    <span className="text-[10px] font-medium text-red-600 dark:text-red-400 mt-0.5 whitespace-nowrap">
                      {currentOverdue.delayDays} day{currentOverdue.delayDays > 1 ? 's' : ''} overdue
                    </span>
                  ) : null
                })()}
              </div>
            )}
            {!delayed && delayedStagesList.length > 0 && (
              <span
                className="inline-flex items-center gap-0.5 text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-orange-50 text-orange-700 border border-orange-200"
              >
                <AlertCircle size={8} /> {delayedStagesList.length} stage{delayedStagesList.length > 1 ? 's' : ''} delayed
              </span>
            )}
          </div>
        </div>
      </div>

      {hold && (
        <div className="px-4 pb-2 flex items-center justify-between gap-2">
          <HoldChip hold={hold} />
          {onResume && (
            <button
              type="button"
              onClick={e => { e.stopPropagation(); onResume(chapter) }}
              className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-md border border-slate-300 text-slate-700 hover:bg-slate-100 shrink-0"
            >
              <PlayCircle size={12} /> Resume
            </button>
          )}
        </div>
      )}

      {chapter.input_path && (
        <div className="px-4 pb-2">
          <PathLine path={chapter.input_path} note={chapter.input_note} />
        </div>
      )}

      {/* File Pipeline Status Badges */}
      {!chapter.chapters?.toLowerCase().includes('art') && chapter.workflow !== 'WF-11 Art Process' && (
        <div className="px-4 py-2 border-t border-border flex flex-wrap gap-1.5">
          {!chapter.style_status && !chapter.design_match_status && !chapter.art_status && !chapter.xml_status && !chapter.indesign_status && !chapter.final_delivery_status && !chapter.structuring_status ? (
            <span className="text-[10px] italic text-muted">No pipeline assets generated yet.</span>
          ) : (
            <>
              {/* Style Validation Status */}
              {chapter.style_status === 'valid' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">
                  <CheckCircle2 size={10} className="text-emerald-500" /> Style: Valid
                </span>
              )}
              {chapter.style_status === 'invalid' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-red-50 text-red-700 border border-red-200">
                  <AlertCircle size={10} className="text-red-500" /> Style: Invalid
                </span>
              )}
              {chapter.style_status === 'pending' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
                  <Clock size={10} className="text-amber-500 animate-spin" /> Style: Pending
                </span>
              )}

              {/* Design Match Validation Status */}
              {chapter.design_match_status === 'valid' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">
                  <CheckCircle2 size={10} className="text-emerald-500" /> Design Match: Valid
                </span>
              )}
              {chapter.design_match_status === 'invalid' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-red-50 text-red-700 border border-red-200">
                  <AlertCircle size={10} className="text-red-500" /> Design Match: Invalid
                </span>
              )}
              {chapter.design_match_status === 'pending' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
                  <Clock size={10} className="text-amber-500 animate-spin" /> Design Match: Pending
                </span>
              )}

              {/* Art Validation Status */}
              {chapter.art_status === 'valid' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">
                  <CheckCircle2 size={10} className="text-emerald-500" /> Art: Valid
                </span>
              )}
              {chapter.art_status === 'warning' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
                  <AlertTriangle size={10} className="text-amber-500" /> Art: Warnings
                </span>
              )}
              {chapter.art_status === 'no_art' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-slate-100 text-slate-600 border border-slate-200">
                  <Info size={10} className="text-slate-400" /> Art: No Art
                </span>
              )}

              {/* Structuring Status */}
              {chapter.structuring_status === 'completed' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-sky-50 text-sky-700 border border-sky-200">
                  <CheckCircle2 size={10} className="text-sky-500" /> Structuring: Complete
                </span>
              )}
              {chapter.structuring_status === 'pending' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
                  <Clock size={10} className="text-amber-500 animate-spin" /> Structuring: Pending
                </span>
              )}
              {chapter.structuring_status === 'failed' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-red-50 text-red-700 border border-red-200">
                  <AlertCircle size={10} className="text-red-500" /> Structuring: Failed
                </span>
              )}

              {/* XML Validation Status */}
              {chapter.xml_status === 'valid' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">
                  <CheckCircle2 size={10} className="text-emerald-500" /> XML: Valid
                </span>
              )}
              {chapter.xml_status === 'invalid' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-red-50 text-red-700 border border-red-200">
                  <AlertCircle size={10} className="text-red-500" /> XML: Invalid
                </span>
              )}
              {chapter.xml_status === 'pending' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
                  <Clock size={10} className="text-amber-500 animate-spin" /> XML: Pending
                </span>
              )}
              {/* InDesign File Status */}
              {chapter.indesign_status === 'generated' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-200">
                  <Layers size={10} className="text-purple-500" /> InDesign
                </span>
              )}
              {/* Final Delivery Status */}
              {chapter.final_delivery_status === 'generated' && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-teal-50 text-teal-700 border border-teal-200">
                  <Bookmark size={10} className="text-teal-500" /> Final Delivery
                </span>
              )}
            </>
          )}
        </div>
      )}

      {/* Delayed Stages Breakdown directly on the card (only shows previous stages completed late) */}
      {(() => {
        const completedWithDelayList = delayedStagesList.filter(ds => ds.wasCompletedWithDelay)
        if (completedWithDelayList.length === 0) return null

        return (
          <div className="mx-4 my-2 p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/20 text-xs">
            <div className="flex items-center gap-1.5 font-bold text-amber-700 dark:text-amber-300 mb-1.5">
              <AlertCircle size={13} className="flex-shrink-0" />
              <span>Delay Summary</span>
            </div>
            <ul className="space-y-1 pl-1">
              {completedWithDelayList.map((ds, idx) => (
                <li key={idx} className="flex items-start gap-1.5 text-[11px] leading-tight text-amber-800 dark:text-amber-200">
                  <span className="inline-block w-1.5 h-1.5 rounded-full bg-amber-500 mt-1 flex-shrink-0" />
                  <span>
                    <strong className="font-semibold text-text">{ds.stageName}</strong>:{' '}
                    <span className="text-amber-700 dark:text-amber-400 font-medium">
                      Completed with {ds.delayDays} day{ds.delayDays > 1 ? 's' : ''} delay
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )
      })()}

      {/* Custody notes: what the assignee handed back / what the reviewer asked to fix */}
      {task?.item.custody_status === 'returned_for_review' && task.item.handback_notes && (
        <p className="mx-4 mb-2 rounded-lg border-l-[3px] border-l-violet-500 bg-background px-2 py-1.5 text-[11px] text-muted line-clamp-3">
          <b className="text-text">Handed back:</b> {task.item.handback_notes}
        </p>
      )}
      {task?.item.custody_status === 'in_progress' && task.item.rework_count > 0 && task.item.rework_notes && (
        <p className="mx-4 mb-2 rounded-lg border-l-[3px] border-l-amber-500 bg-background px-2 py-1.5 text-[11px] text-muted line-clamp-3">
          <b className="text-text">Rework ×{task.item.rework_count}:</b> {task.item.rework_notes}
        </p>
      )}

      {/* Fields */}
      <div className="px-4 pb-3 space-y-1.5 text-xs flex-1">

        {/* Assignee + Due date row */}
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <User size={11} className="text-muted flex-shrink-0" />
            {task ? (
              // Direct-move stage: no worker/QA — one person works on it (shown + changeable here), then it moves on.
              task.item.direct_move ? (
                <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <AssigneeSelect
                    value={task.item.assignee_name ?? chapter.current_assignee_name}
                    emptyLabel={stageOwnerName ? `${stageOwnerName} (owner)` : undefined}
                    widthCls="w-36"
                    users={users}
                    onChange={handleAssignee}
                    disabled={updating || !task.can_manage}
                    updating={updating}
                    stageName={chapter.stage_name}
                    stageRolesMap={stageRolesMap}
                  />
                  {selected !== undefined && onMove && (
                    <button type="button" onClick={onMove} className="text-[11px] font-semibold text-primary hover:underline whitespace-nowrap">
                      Move to {task.item.next_stage ?? 'next stage'} →
                    </button>
                  )}
                </span>
              ) :
              // Workspace-run chapter: worker + QA are set together (tick → Assign), so the QA person is never skipped.
              task.item.custody_status === 'unassigned' ? (
                selected !== undefined ? (
                  <button
                    type="button"
                    onClick={() => onToggleSelect?.(true)}
                    title="Selects this chapter — then use “Assign to…” in the bar below to pick the worker and QA person"
                    className="text-[11px] font-semibold text-primary hover:underline"
                  >
                    Assign worker + QA
                  </button>
                ) : (
                  <span className="text-[11px] text-muted italic">Unassigned</span>
                )
              ) : (
                <span className="flex flex-col text-[11px] leading-tight">
                  <span><span className="text-muted">Worker:</span> <span className="text-text">{getUserDisplayName(task.item.assignee_name, users)}</span></span>
                  {task.item.qa_assignee && (
                    <span><span className="text-muted">QA:</span> <span className="text-text">{getUserDisplayName(task.item.qa_assignee, users)}</span></span>
                  )}
                </span>
              )
            ) : (
              <AssigneeSelect value={chapter.current_assignee_name} users={users} onChange={handleAssignee} disabled={updating} updating={updating} stageName={chapter.stage_name} stageRolesMap={stageRolesMap} />
            )}
          </div>
          <div className="flex items-center gap-1 flex-shrink-0">
            <Calendar size={11} className={delayed ? 'text-red-500' : 'text-muted'} />
            <span className={`text-[11px] ${delayed ? 'text-red-600 font-semibold' : 'text-text'}`}>
              {formatDate(effectiveDue)}
            </span>
          </div>
        </div>
        {stageOwnerName && (
          <div className="flex items-center justify-between text-[11px] text-muted pt-0.5">
            <span>Owner: <span className="text-text font-medium">{stageOwnerName}</span></span>
          </div>
        )}
        {isWeeklyProject && (
          <div className="flex items-center justify-between gap-2 pt-1.5 mt-1 border-t border-border/60">
            <div className="flex items-center gap-1.5 text-[10px]">
              <span className="px-1.5 py-0.5 rounded bg-surface border border-border text-text font-medium">
                Input: {weeklyCounts?.input ?? 0}
              </span>
              <span className={`px-1.5 py-0.5 rounded border font-medium ${(weeklyCounts?.edited ?? 0) > 0 ? 'bg-teal-50 text-teal-700 border-teal-200' : 'bg-surface border-border text-muted'}`}>
                Edited: {weeklyCounts?.edited ?? 0}
              </span>
            </div>
            <div className="flex items-center gap-1.5" onClick={e => e.stopPropagation()}>
              {onUploadEdited && (
                <button
                  type="button"
                  onClick={() => onUploadEdited(chapter)}
                  className="inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-medium rounded border border-border bg-surface hover:bg-background text-text transition-colors"
                  title="Upload final edited .docx/.zip files for this week"
                >
                  <Upload size={10} /> Edited
                </button>
              )}
              {onDispatch && (
                <button
                  type="button"
                  onClick={() => onDispatch(chapter)}
                  className="inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-semibold rounded bg-primary/10 text-primary hover:bg-primary/20 transition-colors"
                  title="Trigger final delivery dispatch email"
                >
                  <Mail size={10} /> Dispatch
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

// ── Unified Single Project Input Card (nested batch1/, batch2/, ...; excluded from counts) ───

function buildProjectInputBatches(
  maMeta: Record<string, any> | null,
  inputsChapters: Chapter[],
): MaBatchSummary[] {
  const rawBatches = (maMeta?.batches && typeof maMeta.batches === 'object') ? maMeta.batches as Record<string, any> : {}
  const keys = new Set<number>()
  for (const k of Object.keys(rawBatches)) {
    const n = Number(k)
    if (Number.isFinite(n) && n >= 1) keys.add(n)
  }
  for (const ic of inputsChapters) {
    keys.add(inputsBatchNumber(ic.chapters) ?? 1)
  }
  if (keys.size === 0 && maMeta?.enabled) keys.add(1)
  const nums = Array.from(keys).sort((a, b) => a - b)
  const out: MaBatchSummary[] = []
  let prevDone = true
  let prevNo: number | null = null
  for (const n of nums) {
    const raw = rawBatches[String(n)] || (n === 1 ? maMeta : null) || {}
    const icMatch = inputsChapters.find(c => (inputsBatchNumber(c.chapters) ?? 1) === n)
    const step = (raw.step || (icMatch?.status === 'complete' ? 'done' : 'analysis')) as MaBatchSummary['step']
    out.push({
      batch_no: n,
      folder: raw.folder || `batch${n}`,
      chapter: raw.chapter || (n === 1 ? 'Inputs' : `Inputs B${n}`),
      step,
      due: raw.due ?? (icMatch?.due_date ? String(icMatch.due_date).split('T')[0] : null),
      owner: raw.owner ?? null,
      assignee: (raw.assignee !== undefined ? raw.assignee : raw.owner) ?? icMatch?.current_assignee_name ?? null,
      qa_assignee: raw.qa_assignee ?? null,
      created_chapters: Array.isArray(raw.created_chapters) ? raw.created_chapters : [],
      blocked_by_batch: (n > 1 && !prevDone) ? prevNo : null,
    })
    prevDone = step === 'done'
    prevNo = n
  }
  return out
}

function ProjectInputCard({
  batches,
  users,
  stageRolesMap,
  baseInputsHref,
  folderHref,
  onAssignBatch,
  hasRenames,
  parallel,
  onAssignParallel,
}: {
  batches: MaBatchSummary[]
  /** file_details.parallel_stages: stages run at the same time as MA on the same files (CE assessment, Art Analysis) */
  parallel?: Record<string, Record<string, { owner?: string | null; assignee?: string | null; due?: string | null; status?: string; kind?: string }>>
  /** Assign a parallel stage (CE assessment, Art Analysis) to a person of its team, like the MA batch */
  onAssignParallel?: (batchNo: number, stage: string, assignee: string) => Promise<void>
  users: AppUser[]
  stageRolesMap: Map<string, string[]>
  baseInputsHref: string
  folderHref: string | null
  onAssignBatch: (batchNo: number, assignee: string) => Promise<void>
  hasRenames: boolean
}) {
  const [assigningBatch, setAssigningBatch] = useState<number | null>(null)
  const [assigningParallel, setAssigningParallel] = useState<string | null>(null)
  const navigate = useNavigate()
  const activeCount = batches.filter(b => b.step !== 'done').length
  const allDone = batches.length > 0 && activeCount === 0
  const hasCopies = batches.some(b => (b.created_chapters?.length ?? 0) > 0 || b.step === 'done')
  const firstOpen = batches.find(b => b.step !== 'done') ?? batches[0]
  const defaultHref = firstOpen && firstOpen.batch_no > 1 ? `${baseInputsHref}?batch=${firstOpen.batch_no}` : baseInputsHref

  return (
    <div
      className={`bg-card rounded-xl border border-border shadow-sm flex flex-col transition-shadow hover:shadow-md border-l-4 ${
        allDone ? 'border-l-emerald-500' : 'border-l-primary'
      }`}
    >
      <div className="px-4 pt-3.5 pb-2.5">
        <div className="flex items-start justify-between gap-2 mb-1">
          <div className="min-w-0 flex-1 cursor-pointer" onClick={() => navigate(defaultHref)}>
            <p className="text-xs font-bold text-primary uppercase tracking-wide hover:underline">
              PROJECT INPUT (1 FOLDER)
            </p>
            <p className="text-sm font-medium text-text mt-0.5 leading-snug">
              {batches.map(b => batchLabel(b.batch_no)).join(', ')}
            </p>
          </div>
          <div className="flex flex-col items-end gap-1 flex-shrink-0">
            <span className="px-2 py-0.5 rounded-md text-[10px] font-semibold bg-primary/10 text-primary">
              Manuscript Analysis
            </span>
            <span
              className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${
                allDone
                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                  : 'bg-amber-50 text-amber-700 border border-amber-200'
              }`}
            >
              {allDone ? '✓ All done' : `${activeCount} active`}
            </span>
          </div>
        </div>
      </div>

      <div className="px-4 pb-3 space-y-1.5 flex-1">
        {batches.map(b => {
          const isDone = b.step === 'done'
          const href = b.batch_no > 1 ? `${baseInputsHref}?batch=${b.batch_no}` : baseInputsHref
          return (
            <div key={b.batch_no}>
            <div
              className="grid grid-cols-[minmax(0,1fr)_7rem_7rem] items-center gap-2 rounded-lg border border-border bg-surface/60 px-2.5 py-1.5 text-xs"
            >
              <Link to={href} className="inline-flex items-center gap-1.5 font-semibold text-text hover:text-primary min-w-0">
                <FolderOpen size={13} className="text-amber-500 flex-shrink-0" />
                <span className="truncate" title={`Project Input/${b.folder}/`}>{batchLabel(b.batch_no)}</span>
              </Link>
              <span
                className={`justify-self-center text-[10px] font-semibold px-2 py-0.5 rounded-full border whitespace-nowrap ${
                  isDone
                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                    : b.blocked_by_batch
                      ? 'bg-slate-100 text-slate-700 border-slate-300'
                      : b.step === 'prepare'
                        ? 'bg-blue-50 text-blue-700 border-blue-200'
                        : 'bg-amber-50 text-amber-700 border-amber-200'
                }`}
              >
                {isDone ? (
                  '✓ Done'
                ) : b.blocked_by_batch ? (
                  <span className="inline-flex items-center gap-1">
                    <Lock size={9} /> Waiting for batch{b.blocked_by_batch}
                  </span>
                ) : b.step === 'prepare' ? (
                  '② Prepare'
                ) : (
                  '① Analysis'
                )}
              </span>
              <div className="w-28 flex-shrink-0" onClick={e => e.stopPropagation()}>
                <AssigneeSelect
                  widthCls="w-full"
                  value={b.assignee ?? null}
                  users={users}
                  disabled={isDone || assigningBatch === b.batch_no}
                  updating={assigningBatch === b.batch_no}
                  stageName="Manuscript Analysis"
                  stageRolesMap={stageRolesMap}
                  onChange={async val => {
                    setAssigningBatch(b.batch_no)
                    try {
                      await onAssignBatch(b.batch_no, val)
                    } finally {
                      setAssigningBatch(null)
                    }
                  }}
                />
              </div>
            </div>
            <PathLine path={b.source_path} note={b.note} className="mt-1 ml-1" />
            {Object.entries(parallel?.[String(b.batch_no)] ?? {}).map(([stage, st]) => {
              const pDone = st.status === 'done'
              const key = `${b.batch_no}:${stage}`
              return (
                <div
                  key={stage}
                  className="mt-1.5 grid grid-cols-[minmax(0,1fr)_7rem_7rem] items-center gap-2 rounded-lg border border-border bg-surface/60 px-2.5 py-1.5 text-xs"
                  data-testid="input-parallel-row"
                >
                  <Link to={href} className="inline-flex items-center gap-1.5 font-semibold text-text hover:text-primary min-w-0">
                    <span className="flex-shrink-0 w-[13px] text-center text-[12px] leading-none">{st.kind === 'art' ? '🖼' : '✍'}</span>
                    <span className="truncate">{stage}</span>
                  </Link>
                  <span
                    className={`justify-self-center text-[10px] font-semibold px-2 py-0.5 rounded-full border whitespace-nowrap ${
                      pDone ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-700 border-amber-200'
                    }`}
                  >
                    {pDone ? '✓ Done' : st.due ? `Due ${st.due}` : 'Open'}
                  </span>
                  <div className="w-28 flex-shrink-0" onClick={e => e.stopPropagation()} title={st.owner ? `Owner: ${getUserDisplayName(st.owner, users)}` : undefined}>
                    <AssigneeSelect
                      widthCls="w-full"
                      value={(st.assignee !== undefined ? st.assignee : st.owner) ?? null}
                      users={users}
                      disabled={pDone || !onAssignParallel || assigningParallel === key}
                      updating={assigningParallel === key}
                      stageName={stage}
                      stageRolesMap={stageRolesMap}
                      onChange={async val => {
                        if (!onAssignParallel) return
                        setAssigningParallel(key)
                        try {
                          await onAssignParallel(b.batch_no, stage, val)
                        } finally {
                          setAssigningParallel(null)
                        }
                      }}
                    />
                  </div>
                </div>
              )
            })}
            </div>
          )
        })}

        {(hasCopies || hasRenames) && (
          <div className="pt-1 flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
              Copy kept in Project Input ✓
            </span>
          </div>
        )}
      </div>

      <div className="px-4 py-2.5 border-t border-border flex items-center justify-between gap-2 flex-wrap bg-surface/30 rounded-b-xl">
        <Link
          to={defaultHref}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-primary text-white hover:bg-primary/90 text-[11px] font-medium"
        >
          <FolderOpen size={12} />
          Open Project Input ({batches.length})
        </Link>
        {folderHref && (
          <Link
            to={folderHref}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-border bg-card hover:bg-accent text-text text-[11px] font-medium"
          >
            Inputs/Manuscript Tools
          </Link>
        )}
      </div>
    </div>
  )
}

// ── Main Page ──────────────────────────────────────────────────────────────────


export function ProjectWorkflow() {
  const { projectId, clientId } = useParams<{ projectId: string; clientId?: string }>()
  const navigate = useNavigate()
  const location = useLocation()
  const id = Number(projectId)

  const { roles, viewer, canAccess, isEstimation } = useRBAC()
  const showBatchButtons = roles.some(role => {
    const r = role.toLowerCase()
    return r === 'admin' || r === 'xml operator' || r === 'xml manager' || isPrivilegedRole(role)
  })

  const [bulkDownloadOpen, setBulkDownloadOpen] = useState(false)
  const [bulkUploadOpen, setBulkUploadOpen] = useState(false)

  const [project, setProject] = useState<Project | null>(null)
  const [chapters, setChapters] = useState<Chapter[]>([])
  // Header stays on screen; the track tabs + stage rail stick right under it
  const [headerRef, headerH] = useElementHeight<HTMLDivElement>()
  // HOLD: open project / chapter holds, and which hold dialog is open.
  const [holds, setHolds] = useState<ProjectHolds | null>(null)
  const [holdDialog, setHoldDialog] = useState<
    | { kind: 'chapters'; chapters: { id: number; label: string; stage?: string | null }[] }
    | { kind: 'project' }
    | null
  >(null)
  const [wfStagesMap, setWfStagesMap] = useState<Record<string, WorkflowStage[]>>({})
  const [stageRolesMap, setStageRolesMap] = useState<Map<string, string[]>>(new Map())
  const [combineConfirmOpen, setCombineConfirmOpen] = useState(false)
  const [combining, setCombining] = useState(false)
  const [finalDeliveryFiles, setFinalDeliveryFiles] = useState<FinalDeliveryFile[]>([])
  const [loadingFinalDeliveryFiles, setLoadingFinalDeliveryFiles] = useState(false)
  const [combineSelectedChapterIds, setCombineSelectedChapterIds] = useState<Set<number>>(new Set())
  const [users, setUsers] = useState<AppUser[]>([])
  const [plannedDueDates, setPlannedDueDates] = useState<Map<string, StageInfo>>(new Map())
  const [allStageDetails, setAllStageDetails] = useState<any[]>([])
  const [delayModalChapter, setDelayModalChapter] = useState<Chapter | null>(null)
  // Maps WMS chapter number (e.g. "01") → CMS chapter DB id for correct navigation
  const [cmsChapterIdMap, setCmsChapterIdMap] = useState<Map<string, number>>(new Map())
  const [loading, setLoading] = useState(true)
  const [activeTab, setActiveTab] = useState<'manuscript' | 'art' | 'design' | 'cover' | 'sample'>('manuscript')
  // Samples · trial projects · stage edits after approval
  const [convertOpen, setConvertOpen] = useState(false)

  const [isInfoOpen, setIsInfoOpen] = useState(false)
  const [isEditOpen, setIsEditOpen] = useState(false)
  const [isBookMapOpen, setIsBookMapOpen] = useState(false)
  const [isEstimateOpen, setIsEstimateOpen] = useState(() => new URLSearchParams(window.location.search).get('estimate') === '1')


  const stylesheetsQuery = useStylesheetsQuery(id || null)
  const activeStylesheet = stylesheetsQuery.data?.active_stylesheet
  const stylesheetCount = stylesheetsQuery.data?.stylesheets?.length ?? 0

  const [viewMode, setViewMode] = useViewMode('view:chapters', 'large')

  // Fetch InDesign templates for this project
  const templatesQuery = useQuery<{
    id: number
    filename: string
    category: string
    file_size: string
    uploaded_by: string
    uploaded_on: string
  }[]>({
    queryKey: ["indesign-templates", project?.id],
    queryFn: async () => {
      if (!project?.id) return []
      const response = await fetch(`/api/v2/projects/${project.id}/indesign-templates`)
      if (!response.ok) {
        throw new Error("Failed to fetch templates")
      }
      return response.json()
    },
    enabled: !!project?.id,
  })

  const [filterAssignee, setFilterAssignee] = useState('')
  const [filterStage, setFilterStage] = useState('')
  const [filterStatus, setFilterStatus] = useState('')
  // Group moves: custody of each chapter's current-stage task (Unassigned → In progress → Review → Ready).
  const [filterCustody, setFilterCustody] = useState<CustodyStatus | 'direct' | ''>('')
  const [groupSelected, setGroupSelected] = useState<Set<number>>(new Set()) // task (stages_details) ids
  const tasksQuery = useQuery({
    queryKey: ['project-tasks', id],
    queryFn: () => workspaceApi.projectTasks(id),
    enabled: Boolean(id),
  })

  const [batchProcessing, setBatchProcessing] = useState(false)

  const [batchModalType, setBatchModalType] = useState<'word_to_xml' | 'word_to_indesign' | 'style_validation' | 'structuring' | 'xml_to_indesign' | 'indesign_to_xml' | null>(null)
  const [batchSelectedChapterIds, setBatchSelectedChapterIds] = useState<Set<number>>(new Set())
  const [batchTemplateId, setBatchTemplateId] = useState<number | ''>('')

  // Chapter Deletion state
  const [chapterToDelete, setChapterToDelete] = useState<Chapter | null>(null)
  const [deletingChapter, setDeletingChapter] = useState(false)

  useEffect(() => {
    if ((batchModalType === 'xml_to_indesign' || batchModalType === 'word_to_indesign') && !batchTemplateId) {
      const templates = templatesQuery.data ?? []
      if (templates.length > 0) {
        setBatchTemplateId(templates[0].id)
      }
    }
  }, [batchModalType, templatesQuery.data, batchTemplateId])

  const [isAddChapterOpen, setIsAddChapterOpen] = useState(false)
  // New chapters: upload the files, or give the path where they are (Manuscript → next MA batch; Art / Design rows)
  const [chapterSource, setChapterSource] = useState<'upload' | 'path'>('upload')
  const [newChapterNumber, setNewChapterNumber] = useState('')
  const [newChapterFile, setNewChapterFile] = useState<File | null>(null)
  const [addingChapter, setAddingChapter] = useState(false)
  const [addChapterError, setAddChapterError] = useState<string | null>(null)
  const [selectedTrackWf, setSelectedTrackWf] = useState('')
  const [allWorkflowNames, setAllWorkflowNames] = useState<string[]>([])
  // Workflows mapped to this project's client (Workflow Management › division), with their track
  const [clientWorkflows, setClientWorkflows] = useState<{ name: string; track: string | null }[]>([])
  const [newChapterCategory, setNewChapterCategory] = useState('indesign')
  const [allowRevision, setAllowRevision] = useState(true)
  const [chapterAddMode, setChapterAddMode] = useState<'weekly' | 'zip'>('zip')
  const [weeklyDateInput, setWeeklyDateInput] = useState('')
  const [weeklyLabel, setWeeklyLabel] = useState('')
  const [weeklyDueDate, setWeeklyDueDate] = useState('')
  const [weeklyCategory, setWeeklyCategory] = useState<'Manuscript' | 'Misc'>('Manuscript')
  const [weeklyAssignee, setWeeklyAssignee] = useState('')
  const [weeklyFiles, setWeeklyFiles] = useState<File[]>([])
  const [weeklySendApprovalMail, setWeeklySendApprovalMail] = useState(true)
  const [artSendEmail, setArtSendEmail] = useState(true)
  const [maStage, setMaStage] = useState<Stage | null>(null)
  const [batchMaFirst, setBatchMaFirst] = useState(false)
  const [batchMaDue, setBatchMaDue] = useState(() => addDaysIso(getRecentMondayIso(), 2))
  const [sendingPlanApprovalMail, setSendingPlanApprovalMail] = useState(false)
  const [weeklyFileCounts, setWeeklyFileCounts] = useState<Record<string, { input: number; edited: number }>>({})

  // Weekly Dispatch Email Modal state
  const [dispatchChapter, setDispatchChapter] = useState<Chapter | null>(null)
  const [dispatchTo, setDispatchTo] = useState('')
  const [dispatchCc, setDispatchCc] = useState('')
  const [dispatchSubject, setDispatchSubject] = useState('')
  const [dispatchNotes, setDispatchNotes] = useState('')
  const [dispatchMarkCompleted, setDispatchMarkCompleted] = useState(true)
  const [dispatchEditedFiles, setDispatchEditedFiles] = useState<string[]>([])
  const [dispatchInputFiles, setDispatchInputFiles] = useState<string[]>([])
  const [loadingDispatchPreview, setLoadingDispatchPreview] = useState(false)
  const [sendingDispatch, setSendingDispatch] = useState(false)

  const DESIGN_UPLOAD_CATEGORIES = [
    { key: 'indesign', label: 'InDesign' },
    { key: 'common_art', label: 'Common Art' },
    { key: 'pdf', label: 'Pdf' },
    { key: 'font', label: 'Font' },
    { key: 'library', label: 'Library' },
    { key: 'template', label: 'template' },
    { key: 'print_preset', label: 'Print Preset' },
    { key: 'misc', label: 'Final delivery' },
  ]
  // Cover chapter folders (fileManagerConfig COVER_FOLDER_CONFIG; app/services/cover_track.py)
  const COVER_UPLOAD_CATEGORIES = [
    { key: 'Input', label: 'Input' },
    { key: 'InDesign', label: 'InDesign' },
    { key: 'Images', label: 'Images' },
    { key: 'Font', label: 'Font' },
    { key: 'Pdf', label: 'Pdf' },
    { key: 'misc', label: 'Final delivery' },
  ]

  useEffect(() => {
    if (!id) return
    setLoading(true)

    // Load users in background — don't block the main page render
    usersApi.list().then(setUsers).catch(() => { })

    projectsApi.getById(id)
      .then(async response => {
        const p = response.project as unknown as Project
        setProject(p)
        const projectCode = p.code || p.project_code || ''

        const [chs, details, cmsChapters, allStages] = await Promise.all([
          chaptersApi.getByProject(projectCode).catch(() => [] as Chapter[]),
          projectCode
            ? stageDetailsApi.listByProject(projectCode).catch(() => [])
            : Promise.resolve([]),
          projectsApi.getProjectChapters(id).catch(() => ({ project: null, chapters: [] })),
          stagesApi.list().catch(() => [] as Stage[]),
        ])

        setChapters(chs)
        setAllStageDetails(details || [])
        setStageRolesMap(new Map((allStages || []).map(s => [s.stage_name, s.roles])))
        const foundMa = (allStages || []).find(s => s.stage_name.toLowerCase() === 'manuscript analysis' && s.active_status !== false) ?? null
        setMaStage(foundMa)

        // Fetch all system workflows to allow track workflow selection
        const allSystemWfs = await workflowsApi.getAllStages().catch(() => [] as WorkflowStage[])
        const allWfNames = Array.from(new Set((allSystemWfs || []).map(s => s?.workflow_name).filter(Boolean)))
        setAllWorkflowNames(allWfNames)
        // Edit stages › Add: only stages used in workflows mapped to this client (not project copies)
        const div = (p.division_code || '').trim().toLowerCase()
        const mappedWfs = new Map<string, string | null>()
        for (const r of allSystemWfs || []) {
          if (!r?.workflow_name || r.project_code || !div) continue
          if ((r.division_codes ?? []).some(d => d.trim().toLowerCase() === div)) {
            mappedWfs.set(r.workflow_name, r.track ?? mappedWfs.get(r.workflow_name) ?? null)
          }
        }
        setClientWorkflows(Array.from(mappedWfs, ([name, track]) => ({ name, track }))
          .sort((a, b) => a.name.localeCompare(b.name)))

        // Find unique workflows across all chapters, default project workflow, and all system workflows
        const uniqueWfs = Array.from(new Set([
          ...(chs || []).map(c => c.workflow).filter(Boolean),
          p.workflow_name,
          ...allWfNames
        ].filter(Boolean))) as string[]

        // Fetch all workflows stages
        const wfPromises = (uniqueWfs || []).map(wf =>
          workflowsApi.getWorkflow(wf)
            .then(stages => ({ workflowName: wf, stages }))
            .catch(() => ({ workflowName: wf, stages: [] as WorkflowStage[] }))
        )
        const wfsList = await Promise.all(wfPromises)

        const wfMapObj: Record<string, WorkflowStage[]> = {}
        wfsList.forEach(({ workflowName, stages }) => {
          wfMapObj[workflowName] = orderStages(stages)
        })
        setWfStagesMap(wfMapObj)

        // Build number → CMS chapter id map with multiple normalizations for robust matching
        const idMap = new Map<string, number>()
        for (const c of cmsChapters.chapters ?? []) {
          if (!c.number) continue
          idMap.set(c.number, c.id)
          idMap.set(parseInt(c.number, 10).toString(), c.id)
          idMap.set(c.number.padStart(2, '0'), c.id)
        }
        setCmsChapterIdMap(idMap)

        setPlannedDueDates(buildDueDateMap(details))
      })
      .catch(() => toast.error('Failed to load project'))
      .finally(() => setLoading(false))
  }, [id])

  // A sample's own workflow or a project copy (stages edited after approval) that isn't loaded yet
  useEffect(() => {
    const trackWfs = ((project?.file_details as Record<string, unknown> | null)?.track_workflows as Record<string, string> | undefined) || {}
    const missing = [...new Set([...chapters.map(c => c.workflow), ...Object.values(trackWfs)]
      .filter((w): w is string => typeof w === 'string' && w !== '' && !Object.prototype.hasOwnProperty.call(wfStagesMap, w)))]
    if (missing.length === 0) return
    let cancelled = false
    Promise.all(missing.map(wf => workflowsApi.getWorkflow(wf)
      .then(stages => [wf, orderStages(stages)] as const)
      .catch(() => [wf, [] as WorkflowStage[]] as const)))
      .then(list => { if (!cancelled) setWfStagesMap(prev => ({ ...prev, ...Object.fromEntries(list) })) })
    return () => { cancelled = true }
  }, [chapters, project, wfStagesMap])

  // Partition chapters into Design, Manuscripts, Art tracks, and Inputs intake folders
  const inputsChapters = useMemo(() => chapters
    .filter(c => isInputsChapterName(c.chapters))
    .sort((a, b) => (inputsBatchNumber(a.chapters) ?? 1) - (inputsBatchNumber(b.chapters) ?? 1)), [chapters])
  const designChapters = useMemo(() => chapters
    .filter(c => c.chapters === 'Design')
    .sort(sortChapters), [chapters])
  // Cover: the book's cover on its own track and workflow, like Design
  const coverChapters = useMemo(() => chapters.filter(c => c.chapters === 'Cover'), [chapters])
  const manuscriptChapters = useMemo(() => chapters
    .filter(c => c.chapters !== 'Design' && c.chapters !== 'Cover' && c.chapters.trim().toLowerCase() !== 'ce support' && !c.chapters.toLowerCase().includes('art') && !isInputsChapterName(c.chapters) && !isSampleChapter(c.chapters))
    .sort(sortChapters), [chapters])
  const artChapters = useMemo(() => chapters
    .filter(c => c.chapters.toLowerCase().includes('art') && !isInputsChapterName(c.chapters) && !isSampleChapter(c.chapters))
    .sort(sortChapters), [chapters])
  // Samples: "Ch 01 - Sample" / "Book - Sample", each on its own client sample workflow
  const sampleChapters = useMemo(() => chapters.filter(c => isSampleChapter(c.chapters)).sort(sortChapters), [chapters])
  const isTrialProject = project?.kind === 'trial'
  // Art / Sample items per manuscript chapter ("01" → [Ch 01 - Art, Ch 01 - Sample])
  const linkedByChapter = useMemo(() => {
    const m = new Map<string, { label: string; track: string; stage: string | null; done: boolean }[]>()
    for (const c of [...artChapters, ...sampleChapters]) {
      const n = linkedChapter(c.chapters)
      if (!n) continue
      const list = m.get(n) ?? []
      list.push({ label: c.chapters, track: chapterTrack(c.chapters), stage: c.stage_name ?? null, done: c.status === 'complete' })
      m.set(n, list)
    }
    return m
  }, [artChapters, sampleChapters])

  const maMeta = useMemo(() => {
    const fd = project?.file_details as Record<string, any> | null | undefined
    return (fd?.ma_first && typeof fd.ma_first === 'object') ? fd.ma_first as Record<string, any> : null
  }, [project])
  const maFirstEnabled = Boolean(maMeta?.enabled || inputsChapters.length > 0)
  const maRenamesList = useMemo(() => {
    const fd = project?.file_details as Record<string, any> | null | undefined
    const mr = fd?.ma_renames as Record<string, { original?: string; previous?: string; final?: string }> | undefined
    return mr ? Object.values(mr) : []
  }, [project])
  const plannedStageChapters = useMemo(
    () => new Set((allStageDetails || []).filter((d: any) => !isInputsChapterName(d.chapters)).map((d: any) => d.chapters)),
    [allStageDetails],
  )
  const hasAwaitingWorkflow = useMemo(
    () => [...manuscriptChapters, ...artChapters].some(c => !c.workflow?.trim()),
    [manuscriptChapters, artChapters],
  )
  const hasPendingSchedule = useMemo(
    () => project?.status === 'Planning' && [...manuscriptChapters, ...artChapters].some(
      c => Boolean(c.workflow?.trim()) && !plannedStageChapters.has(c.chapters),
    ),
    [project?.status, manuscriptChapters, artChapters, plannedStageChapters],
  )

  // Check if project has a complete book manuscript (00)
  const isBookProject = useMemo(() => manuscriptChapters.some(c => c.chapters === '00'), [manuscriptChapters])

  const isCgrnProject = useMemo(() => {
    const div = (project?.division_code || '').trim().toUpperCase()
    const name = (project?.client_name || '').trim().toLowerCase()
    const code = (project?.project_code || project?.code || '').trim().toUpperCase()
    return div.includes('CGRN') || name.includes('common ground') || name.includes('cgrn') || code.includes('CGRN')
  }, [project])

  const isWeeklyProject = useMemo(() => {
    const fd = project?.file_details as Record<string, unknown> | null | undefined
    if (fd?.project_mode === 'weekly_batch') return true
    if (!isCgrnProject) return false
    if (fd?.skip_planning) return true
    if ((project?.workflow_name || '').toLowerCase().includes('language editing only')) return true
    return chapters.some(c => parseWeeklyDateMs(c.chapters) !== null)
  }, [project, chapters, isCgrnProject])

  const loadWeeklyFileCounts = useCallback(async () => {
    if (!id || !isWeeklyProject) return
    try {
      const resp = await fetch(`/api/v2/projects/${id}/bulk-files-summary`, { credentials: 'include' })
      if (!resp.ok) return
      const data = await resp.json()
      const map: Record<string, { input: number; edited: number }> = {}
      for (const ch of data?.chapters ?? []) {
        const key = String(ch.number || '').trim()
        if (!key) continue
        map[key] = {
          input: Number(ch.counts?.Manuscript ?? 0),
          edited: Number(ch.counts?.['Final Delivery'] ?? ch.counts?.Misc ?? 0),
        }
      }
      setWeeklyFileCounts(map)
    } catch {
      // non-fatal
    }
  }, [id, isWeeklyProject])

  useEffect(() => {
    void loadWeeklyFileCounts()
  }, [loadWeeklyFileCounts, chapters.length])

  const batchTargets = useMemo(() => {
    if (filterStage) {
      return manuscriptChapters.filter(c => c.stage_name === filterStage)
    }
    return manuscriptChapters
  }, [manuscriptChapters, filterStage])

  const combineChapterGroups = useMemo(() => {
    const groups = new Map<number, { chapter_id: number; chapter_number: string; chapter_title: string | null; files: FinalDeliveryFile[] }>()
    for (const f of finalDeliveryFiles) {
      const existing = groups.get(f.chapter_id)
      if (existing) {
        existing.files.push(f)
      } else {
        groups.set(f.chapter_id, { chapter_id: f.chapter_id, chapter_number: f.chapter_number, chapter_title: f.chapter_title, files: [f] })
      }
    }
    return Array.from(groups.values()).sort((a, b) => sortChapters({ chapters: a.chapter_number }, { chapters: b.chapter_number }))
  }, [finalDeliveryFiles])

  // Select active track chapters
  const activeChapters = useMemo(() => {
    if (activeTab === 'design') return designChapters
    if (activeTab === 'cover') return coverChapters
    if (activeTab === 'art') return artChapters
    if (activeTab === 'sample') return sampleChapters
    return manuscriptChapters
  }, [activeTab, designChapters, coverChapters, artChapters, manuscriptChapters, sampleChapters])

  // Get active workflow and stages based on the selected tab
  const activeWorkflowName = useMemo(() => {
    const trackWorkflows = ((project?.file_details as Record<string, unknown> | null)?.track_workflows as Record<string, string> | undefined) || {}
    if (activeTab === 'sample') {
      return sampleChapters[0]?.workflow || ''
    }
    // Stages added / removed after approval: the track now runs the project's own copy of its workflow.
    if (isProjectCopyWorkflow(trackWorkflows[activeTab])) {
      return trackWorkflows[activeTab]
    }
    if (activeTab === 'design') {
      return mainWorkflow(designChapters.map(c => c.workflow)) || trackWorkflows.design || ''
    }
    if (activeTab === 'cover') {
      return mainWorkflow(coverChapters.map(c => c.workflow)) || trackWorkflows.cover || ''
    }
    if (activeTab === 'art') {
      return mainWorkflow(artChapters.map(c => c.workflow)) || trackWorkflows.art || ''
    }
    return mainWorkflow(manuscriptChapters.map(c => c.workflow)) || trackWorkflows.manuscript || project?.workflow_name || ''
  }, [activeTab, designChapters, coverChapters, artChapters, manuscriptChapters, sampleChapters, project])

  const orderedStages = useMemo(() => {
    // Chapters of one track can run different workflows (Edit stages for chosen chapters makes a project copy):
    // the rail shows every stage of them, in workflow order.
    const main = wfStagesMap[activeWorkflowName] ?? []
    const otherWfs = activeTab === 'sample' ? [] : Array.from(new Set(activeChapters
      .map(c => (c.workflow || '').trim()).filter(w => w && w !== activeWorkflowName)))
    const byName = new Map<string, WorkflowStage>()
    for (const list of [main, ...otherWfs.map(w => wfStagesMap[w] ?? [])]) {
      for (const st of list) if (!byName.has(st.stage_name)) byName.set(st.stage_name, st)
    }
    const rawStages = otherWfs.length === 0 ? main
      : mergeStageOrders([main, ...otherWfs.map(w => wfStagesMap[w] ?? [])].map(l => l.map(st => st.stage_name)))
        .map(n => byName.get(n)!)
    const skippedMap = ((project?.file_details as Record<string, unknown> | null)?.skipped_stages as Record<string, string[]> | undefined) || {}
    // Samples run their own workflow as is (the manuscript skip list doesn't apply to them)
    const skippedList = activeTab === 'sample' ? [] : (skippedMap[activeTab] || skippedMap['manuscript'] || [])
    if (!skippedList || skippedList.length === 0) return rawStages
    const skippedSet = new Set(skippedList)
    return rawStages.filter(s => !skippedSet.has(s.stage_name))
  }, [activeWorkflowName, activeChapters, wfStagesMap, project, activeTab])

  // Samples tab: one stage rail per sample workflow in use
  const sampleRails = useMemo(() => {
    const byWf = new Map<string, Chapter[]>()
    for (const c of sampleChapters) {
      const wf = c.workflow || ''
      byWf.set(wf, [...(byWf.get(wf) ?? []), c])
    }
    return [...byWf.entries()].map(([wf, chs]) => ({ workflow: wf, stages: wfStagesMap[wf] ?? [], chapters: chs }))
  }, [sampleChapters, wfStagesMap])

  const summary = useMemo(() => {
    const actual = activeChapters.filter(c => c.chapters !== 'CE support')
    const total = actual.length
    const complete = actual.filter(c => c.status === 'complete').length
    const inProg = actual.filter(c => c.status === 'In-progress').length
    const hold = actual.filter(c => c.status === 'Hold').length
    const inQuery = actual.filter(c => c.status === 'In-query').length
    const yts = actual.filter(c => c.status === 'Received').length
    const delayed = actual.filter(c => isDelayed(c, plannedDueDates)).length
    return { total, complete, inProg, hold, inQuery, yts, delayed }
  }, [activeChapters, plannedDueDates])

  const assigneeOptions = useMemo(() => {
    const actual = activeChapters.filter(c => c.chapters !== 'CE support')
    const set = new Set(actual.map(c => c.current_assignee_name).filter(Boolean) as string[])
    return Array.from(set).sort()
  }, [activeChapters])

  // ── Group moves (custody) ──
  const taskByChapter = useMemo(
    () => new Map((tasksQuery.data?.tasks ?? []).map(t => [t.chapter_id, t])),
    [tasksQuery.data],
  )
  const taskById = useMemo(
    () => new Map((tasksQuery.data?.tasks ?? []).map(t => [t.item.id, t])),
    [tasksQuery.data],
  )
  const viewerName = viewer?.username ?? ''
  const groupActionsOf = useCallback(
    (item: WorkspaceItem) => bulkActionsFor(item, { viewer: viewerName, canManage: taskById.get(item.id)?.can_manage ?? false }),
    [taskById, viewerName],
  )
  // Chapters in a direct-move (single-person) stage are just "In stage" — they skip the worker/QA columns.
  const custodyOf = useCallback((ch: Chapter): CustodyStatus | 'direct' | undefined => {
    const item = taskByChapter.get(ch.id)?.item
    if (!item) return undefined
    return item.direct_move && item.custody_status !== 'transitioned' ? 'direct' : item.custody_status
  }, [taskByChapter])
  const custodyCounts = useMemo(() => {
    const scope = activeChapters.filter(c => !filterStage || c.stage_name === filterStage)
    const n = (s: CustodyStatus | 'direct') => scope.filter(c => custodyOf(c) === s).length
    return { direct: n('direct'), unassigned: n('unassigned'), in_progress: n('in_progress'), returned_for_review: n('returned_for_review'), qa_approved: n('qa_approved') }
  }, [activeChapters, filterStage, custodyOf])
  const [moveRequest, setMoveRequest] = useState<{ action: 'move_next'; nonce: number } | null>(null)

  const reloadProjectSnapshot = useCallback(async () => {
    if (!id) return
    const response = await projectsApi.getById(id)
    const p = response.project as unknown as Project
    setProject(p)
    const projectCode = p.code || p.project_code || ''
    if (projectCode) {
      const chs = await chaptersApi.getByProject(projectCode).catch(() => [] as Chapter[])
      setChapters(chs)
    }
    void tasksQuery.refetch()
  }, [id, tasksQuery])

  // ── HOLD ──
  const reloadHolds = useCallback(() => {
    if (!id) return
    chaptersApi.holds(id).then(setHolds).catch(() => setHolds(null))
  }, [id])
  useEffect(() => { reloadHolds() }, [reloadHolds])
  const projectHold = holds?.project_hold ?? null
  const chapterHoldByLabel = useMemo(() => {
    const m = new Map<string, HoldInfo>()
    for (const h of holds?.chapter_holds ?? []) if (h.chapters) m.set(h.chapters, h)
    return m
  }, [holds])
  const isProjectPm = !!project && !!viewer?.username &&
    (project.project_manager === viewer.username || project.hybrid_project_manager === viewer.username)
  // Only the project's PM and Admin put chapters / the project on hold, resume, and keep file access while held.
  const canManageHolds = isProjectPm || canAccess(['admin'])
  // Add sample / edit stages / convert: the project's PM (or Hybrid PM), an Admin or a PM-level manager — never Estimation
  const canPlanTracks = !isEstimation && (isProjectPm
    || canAccess(['admin', 'Project Manager', 'Senior Project Manager', 'Asst General Manager', 'Editorial Manager']))
  const planApproved = !!project && (project.status || '').toLowerCase() !== 'planning'
  // New Chapters › workflow: only this client's mapped workflows — sample workflows on the Samples tab,
  // the others elsewhere. A client with nothing mapped falls back to every (non-sample) workflow.
  const newChapterWorkflowOptions = useMemo(() => {
    if (activeTab === 'sample') return clientWorkflows.filter(w => w.track === 'sample').map(w => w.name)
    const mapped = clientWorkflows.filter(w => w.track !== 'sample').map(w => w.name)
    return mapped.length > 0 ? mapped : allWorkflowNames.filter(n => !clientWorkflows.some(w => w.name === n && w.track === 'sample'))
  }, [activeTab, clientWorkflows, allWorkflowNames])
  // Edit project information: the project's PM / Hybrid PM, an Estimation Manager or an Admin.
  const canEditInfo = canEditProjectInfo(project, { username: viewer?.username, isAdmin: canAccess(['admin']), roles })
  const projectFrozenForMe = !!projectHold && !canManageHolds
  const chapterFrozenForMe = (ch: Chapter) => !canManageHolds && chapterHoldByLabel.has(ch.chapters)
  const canHoldChapter = (ch: Chapter) => canManageHolds && !projectHold && ch.status !== 'complete'
  const resumeOnPlanning = (q: string) => navigate(`/projects/${id}/planning?${q}`)
  const afterHoldChange = useCallback(() => {
    setHoldDialog(null)
    setGroupSelected(new Set())
    reloadHolds()
    void reloadProjectSnapshot()
  }, [reloadHolds, reloadProjectSnapshot])

  const projectInputBatches = useMemo(
    () => buildProjectInputBatches(maMeta, inputsChapters),
    [maMeta, inputsChapters],
  )
  const baseInputsHref = clientId ? `/clients/${clientId}/projects/${id}/inputs` : `/projects/${id}/inputs`
  const primaryInputsChapter = inputsChapters[0] ?? null
  const primaryInputsFolderHref = primaryInputsChapter
    ? uiPaths.clientChapter(clientId, id, cmsChapterIdMap.get(primaryInputsChapter.chapters) ?? primaryInputsChapter.id)
    : null
  const showProjectInputCard = activeTab === 'manuscript' && !filterStatus && !filterCustody && (
    !filterStage || filterStage.toLowerCase() === 'manuscript analysis'
  ) && (projectInputBatches.length > 0 || inputsChapters.length > 0)

  const handleAssignInputBatch = useCallback(async (batchNo: number, assignee: string) => {
    if (!id) return
    try {
      await inputsApi.assign(id, { assignee: assignee || null }, batchNo)
      toast.success(assignee ? `${batchLabel(batchNo)} assigned to ${assignee}` : `Unassigned ${batchLabel(batchNo)}`)
      await reloadProjectSnapshot()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to assign Manuscript Analysis batch'))
    }
  }, [id, reloadProjectSnapshot])

  const handleAssignParallel = useCallback(async (batchNo: number, stage: string, assignee: string) => {
    if (!id) return
    try {
      await inputsApi.assignParallelStage(id, stage, assignee || null, batchNo)
      toast.success(assignee ? `${stage} assigned to ${getUserDisplayName(assignee, users)}` : `Unassigned ${stage}`)
      await reloadProjectSnapshot()
    } catch (err) {
      toast.error(getApiErrorMessage(err, `Failed to assign ${stage}`))
    }
  }, [id, reloadProjectSnapshot, users])

  const filtered = useMemo(() => activeChapters
    .filter(ch => {
      if (filterAssignee && ch.current_assignee_name !== filterAssignee) return false
      if (filterStage && ch.stage_name !== filterStage) return false
      if (filterStatus === '__delayed__' && !isDelayed(ch, plannedDueDates)) return false
      if (filterStatus && filterStatus !== '__delayed__' && ch.status !== filterStatus) return false
      if (filterCustody && custodyOf(ch) !== filterCustody) return false
      return true
    })
    .sort(sortChapters)
    , [activeChapters, filterAssignee, filterStage, filterStatus, filterCustody, custodyOf, plannedDueDates])

  // Tasks on screen that the viewer may move as a group
  const selectableTaskIds = useMemo(
    () => filtered
      .map(ch => taskByChapter.get(ch.id)?.item)
      .filter((t): t is WorkspaceItem => Boolean(t) && groupActionsOf(t as WorkspaceItem).length > 0)
      .map(t => t.id),
    [filtered, taskByChapter, groupActionsOf],
  )
  const allVisibleSelected = selectableTaskIds.length > 0 && selectableTaskIds.every(tid => groupSelected.has(tid))
  // Chapters whose files the viewer may change — Bulk Upload lists only these (server enforces the same rule).
  // Older backends don't send the list: fall back to all chapters (the upload endpoint still checks each one).
  const writableChapters = useMemo(() => {
    const ids = tasksQuery.data?.writable_chapter_ids
    return ids ? chapters.filter(c => ids.includes(c.id)) : chapters
  }, [tasksQuery.data, chapters])
  // The same, grouped by stage — "Select stage ▾" picks e.g. only the 5 Language Editing chapters.
  const selectableByStage = useMemo(() => {
    const m = new Map<string, number[]>()
    filtered.forEach(ch => {
      const t = taskByChapter.get(ch.id)?.item
      if (t && groupActionsOf(t).length > 0) m.set(t.stage_name, [...(m.get(t.stage_name) ?? []), t.id])
    })
    const order = orderedStages.map(s => s.stage_name)
    return [...m.entries()].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]))
  }, [filtered, taskByChapter, groupActionsOf, orderedStages])

  // Drop selections that are no longer movable (after a refresh) and start fresh when the view changes.
  useEffect(() => {
    setGroupSelected(prev => {
      if (!prev.size) return prev
      const next = new Set([...prev].filter(tid => {
        const row = taskById.get(tid)
        return row && groupActionsOf(row.item).length > 0
      }))
      return next.size === prev.size ? prev : next
    })
  }, [taskById, groupActionsOf])
  useEffect(() => { setGroupSelected(new Set()) }, [activeTab, filterStage])
  useEffect(() => { setFilterCustody('') }, [activeTab])

  const toggleGroupTask = (taskId: number, on: boolean) => setGroupSelected(prev => {
    const next = new Set(prev)
    if (on) next.add(taskId)
    else next.delete(taskId)
    return next
  })

  const groupPeopleFor = useCallback((stageNames: string[]): PickerPerson[] => {
    const byUser = new Map<string, PickerPerson>()
    stageNames.forEach(s => (tasksQuery.data?.people[s] ?? []).forEach(p => byUser.set(p.username, { username: p.username, open: p.open, pages: p.pages })))
    return [...byUser.values()].sort((a, b) => a.open - b.open || a.pages - b.pages || a.username.localeCompare(b.username))
  }, [tasksQuery.data])

  async function refreshAfterGroupMove() {
    void tasksQuery.refetch()
    const projectCode = project?.code || project?.project_code || ''
    if (!projectCode) return
    const [chs, details] = await Promise.all([
      chaptersApi.getByProject(projectCode).catch(() => null),
      stageDetailsApi.listByProject(projectCode).catch(() => null),
    ])
    if (chs) setChapters(chs)
    if (details) {
      setAllStageDetails(details)
      setPlannedDueDates(buildDueDateMap(details))
    }
  }

  // Next sequential chapter number, zero-padded (e.g. "06") — chapters must be added in order, no gaps
  const nextChapterNumber = useMemo(() => {
    const nums = chapters.map(c => parseInt(c.chapters, 10)).filter(n => !isNaN(n))
    const next = nums.length > 0 ? Math.max(...nums) + 1 : 1
    return String(next).padStart(2, '0')
  }, [chapters])

  const nextArtChapterNumber = useMemo(() => {
    const regex = /^Ch\s+(\d+)\s+-\s+Art$/
    const nums = chapters
      .map(c => {
        const match = c.chapters.match(regex)
        return match ? parseInt(match[1], 10) : NaN
      })
      .filter(n => !isNaN(n))
    const next = nums.length > 0 ? Math.max(...nums) + 1 : 1
    return String(next).padStart(2, '0')
  }, [chapters])

  function handleChapterUpdate(id: number, patch: Partial<Chapter>) {
    setChapters(prev => {
      const updated = prev.map(c => c.id === id ? { ...c, ...patch } : c)
      const allDone = updated.length > 0 && updated.every(c => c.status === 'complete')
      if (!isWeeklyProject && allDone && project && project.status !== 'Completed') {
        projectsApi.update(project.id, { status: 'Completed' })
          .then(p => setProject(p))
          .catch(() => toast.error('Failed to mark project as Completed'))
      }
      return updated
    })
  }

  async function handleAssigneeChange(chapter: Chapter, val: string, opts?: { silent?: boolean }): Promise<boolean> {
    const assignee = val || null
    const projectCode = project?.code || project?.project_code || ''
    try {
      if (projectCode && chapter.stage_name) {
        await stageDetailsApi.assignToStage(projectCode, chapter.chapters, chapter.stage_name, assignee)
      }
      const info = chapter.stage_name ? plannedDueDates.get(`${chapter.chapters}||${chapter.stage_name}`) : undefined
      let newDue: string | null = chapter.due_date
      if (assignee && info?.sla && !(isWeeklyProject && chapter.due_date)) {
        const d = new Date()
        d.setDate(d.getDate() + info.sla)
        newDue = d.toISOString().split('T')[0]
      }
      const updated = await chaptersApi.update(chapter.id, {
        current_assignee_name: assignee,
        due_date: newDue,
      })
      handleChapterUpdate(chapter.id, updated)
      if (!opts?.silent) {
        if (assignee) {
          toast.success(`Assigned to ${getUserDisplayName(assignee, users)}`)
        } else {
          toast.success('Chapter unassigned successfully')
        }
      }
      return true
    } catch (err) {
      if (!opts?.silent) toast.error(getApiErrorMessage(err, 'Failed to update assignee'))
      return false
    }
  }

  async function handleDedicatedBatchProcess() {
    if (!batchModalType || batchSelectedChapterIds.size === 0 || !project) return
    setBatchProcessing(true)
    const selectedIds = Array.from(batchSelectedChapterIds)

    let templateFileId: number | undefined = undefined
    if ((batchModalType === 'xml_to_indesign' || batchModalType === 'word_to_indesign') && batchTemplateId) {
      const stylesheets = stylesheetsQuery.data?.stylesheets ?? []
      const selectedSs = stylesheets.find(s => s.id === batchTemplateId)
      if (selectedSs && selectedSs.analyzed_file_ids && selectedSs.analyzed_file_ids.length > 0) {
        templateFileId = selectedSs.analyzed_file_ids[0]
      }
    }

    try {
      let batchOptions: Record<string, any> | undefined = undefined
      if (templateFileId) {
        batchOptions = { template_file_id: templateFileId }
      } else if (batchModalType === 'structuring') {
        const isSpringer = Boolean(project?.client_name && (project.client_name.toLowerCase().includes('springer') || project.client_name.toLowerCase() === 'spr'))
        batchOptions = { structuring_method: 'manual', tag_set: isSpringer ? 'springer' : 'lww' }
      }

      const response = await fetch(`/api/v2/projects/${project.id}/batch-jobs`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          process_type: batchModalType,
          chapter_ids: selectedIds,
          mode: 'style',
          options: batchOptions
        })
      })
      const result = await response.json()
      if (response.ok && result.success) {
        let processLabel = 'Word to XML'
        if (batchModalType === 'word_to_indesign') processLabel = 'Word to InDesign'
        if (batchModalType === 'xml_to_indesign') processLabel = 'XML to InDesign'
        if (batchModalType === 'indesign_to_xml') processLabel = 'InDesign to Final'
        if (batchModalType === 'style_validation') processLabel = 'Style Validation'
        if (batchModalType === 'structuring') processLabel = 'Word Structuring'

        toast.success(`Triggered ${processLabel} for ${result.triggered_count} chapters.`)
        setBatchModalType(null)
        setBatchSelectedChapterIds(new Set())

        // Refresh chapters list
        const chsRes = await chaptersApi.getByProject(project?.code || project?.project_code || '')
        setChapters(chsRes)
      } else {
        toast.error(result.message || 'Failed to trigger batch processing')
      }
    } catch (err: any) {
      toast.error(err.message || 'An error occurred during batch processing')
    } finally {
      setBatchProcessing(false)
    }
  }

  function openAddChapter(prefill?: { label: string; category?: 'Manuscript' | 'Misc' }) {
    setNewChapterNumber(activeTab === 'art' ? nextArtChapterNumber : nextChapterNumber)
    setNewChapterFile(null)
    setAddChapterError(null)
    setNewChapterCategory('indesign')
    setSelectedTrackWf(activeWorkflowName || '')
    setChapterAddMode(activeTab === 'manuscript' && isWeeklyProject ? 'weekly' : 'zip')
    const defaultMondayIso = getRecentMondayIso()
    const targetLabel = prefill?.label || formatWeeklyLabelFromIso(defaultMondayIso)
    const parsedMs = prefill?.label ? parseWeeklyDateMs(prefill.label) : null
    const dateIso = parsedMs !== null ? toIsoDate(new Date(parsedMs)) : (prefill?.label ? '' : defaultMondayIso)
    const dueIso = dateIso ? addDaysIso(dateIso, 4) : addDaysIso(defaultMondayIso, 4)
    setWeeklyDateInput(dateIso)
    setWeeklyLabel(targetLabel)
    setWeeklyDueDate(dueIso)
    setWeeklyCategory(prefill?.category ?? 'Manuscript')
    setWeeklyAssignee('')
    setWeeklyFiles([])
    setWeeklySendApprovalMail(true)
    setArtSendEmail(true)
    setBatchMaFirst(Boolean(maFirstEnabled && maStage))
    const todayStr = new Date().toISOString().slice(0, 10)
    setBatchMaDue(addDaysIso(todayStr, maStage?.sla_level1 ?? 2))
    setIsAddChapterOpen(true)
  }

  async function handleSendPlanApprovalMail() {
    if (!id) return
    setSendingPlanApprovalMail(true)
    try {
      const res = await projectsApi.sendPlanApprovalEmail(id)
      toast.success(res.message || 'Plan approval email queued for stage owners.')
      showPlanEmailDrafts(res.email_drafts)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to trigger plan approval email'))
    } finally {
      setSendingPlanApprovalMail(false)
    }
  }

  async function openDispatchModal(ch: Chapter) {
    setDispatchChapter(ch)
    setDispatchTo('')
    setDispatchCc('')
    setDispatchSubject(`[${project?.project_code || project?.code || ''}] Weekly Batch ${ch.chapters} — Delivery Dispatch`)
    setDispatchNotes('')
    setDispatchMarkCompleted(true)
    setDispatchEditedFiles([])
    setDispatchInputFiles([])
    setLoadingDispatchPreview(true)
    try {
      const preview = await chaptersApi.getDispatchPreview(id, ch.id)
      setDispatchTo((preview.to_emails || []).join(', '))
      setDispatchCc((preview.cc_emails || []).join(', '))
      if (preview.subject) setDispatchSubject(preview.subject)
      setDispatchEditedFiles(preview.edited_files || [])
      setDispatchInputFiles(preview.input_files || [])
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to load dispatch preview'))
    } finally {
      setLoadingDispatchPreview(false)
    }
  }

  async function handleSendDispatch() {
    if (!dispatchChapter) return
    const toList = dispatchTo.split(/[,;\n]+/).map(s => s.trim()).filter(Boolean)
    const ccList = dispatchCc.split(/[,;\n]+/).map(s => s.trim()).filter(Boolean)
    if (toList.length === 0) {
      toast.error('Please enter at least one recipient email in To.')
      return
    }
    setSendingDispatch(true)
    try {
      const res = await chaptersApi.sendDispatchEmail(id, dispatchChapter.id, {
        to_emails: toList,
        cc_emails: ccList,
        subject: dispatchSubject.trim() || undefined,
        notes: dispatchNotes.trim() || undefined,
        mark_completed: dispatchMarkCompleted,
      })
      const projectCode = project?.code || project?.project_code || ''
      const [refreshed, details] = await Promise.all([
        chaptersApi.getByProject(projectCode),
        projectCode ? stageDetailsApi.listByProject(projectCode).catch(() => []) : Promise.resolve([]),
      ])
      setChapters(refreshed)
      setAllStageDetails(details || [])
      void tasksQuery.refetch()
      void loadWeeklyFileCounts()
      setDispatchChapter(null)
      toast.success(`Dispatch email triggered for ${res.chapter.chapters} (${res.sent_to.join(', ')})`)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to send dispatch email'))
    } finally {
      setSendingDispatch(false)
    }
  }

  async function handleCreateChapter() {
    if (activeTab === 'manuscript' && chapterAddMode === 'weekly') {
      if (!weeklyLabel.trim()) {
        setAddChapterError('Week chapter name is required (e.g. 02-Nov-26).')
        return
      }
      setAddingChapter(true)
      setAddChapterError(null)
      try {
        const res = await chaptersApi.createWeeklyBatch(id, {
          week_label: weeklyLabel.trim(),
          due_date: weeklyDueDate || null,
          received_date: weeklyDateInput || null,
          category: weeklyCategory,
          assignee: weeklyAssignee || null,
          workflow_name: selectedTrackWf || activeWorkflowName || null,
          send_approval_mail: weeklyCategory === 'Manuscript' ? weeklySendApprovalMail : false,
          ma_first: weeklyCategory === 'Manuscript' && batchMaFirst && Boolean(maStage),
          ma_due: weeklyCategory === 'Manuscript' && batchMaFirst ? batchMaDue : null,
          files: weeklyFiles,
        })
        const projectCode = project?.code || project?.project_code || ''
        const [refreshed, details, cmsChapters] = await Promise.all([
          chaptersApi.getByProject(projectCode),
          projectCode ? stageDetailsApi.listByProject(projectCode).catch(() => []) : Promise.resolve([]),
          projectsApi.getProjectChapters(id).catch(() => ({ project: null, chapters: [] })),
        ])
        setChapters(refreshed)
        setAllStageDetails(details || [])
        setPlannedDueDates(buildDueDateMap(details || []))
        const idMap = new Map<string, number>()
        for (const c of cmsChapters.chapters ?? []) {
          if (!c.number) continue
          idMap.set(c.number, c.id)
          if (/^\d+$/.test(c.number)) {
            idMap.set(parseInt(c.number, 10).toString(), c.id)
            idMap.set(c.number.padStart(2, '0'), c.id)
          }
        }
        setCmsChapterIdMap(idMap)
        void tasksQuery.refetch()
        void loadWeeklyFileCounts()
        setIsAddChapterOpen(false)
        const catLabel = weeklyCategory === 'Misc' ? 'Final Edited' : 'Input'
        const folderNote = res.folder_name ? ` into "${res.folder_name}" folder` : ''
        const mailNote = res.approval_mail_queued ? ' — Plan Approval mail queued for stage owners.' : '.'
        toast.success(
          (res as any).ma_batch
            ? `Weekly batch sent to Manuscript Analysis (${res.chapter?.chapters || 'Inputs'})`
            : `Week ${res.chapter.chapters} saved (${res.uploaded.length} ${catLabel} file${res.uploaded.length === 1 ? '' : 's'} loaded${folderNote})${mailNote}`,
        )
        showPlanEmailDrafts(res.email_drafts)
      } catch (err) {
        setAddChapterError(getApiErrorMessage(err, 'Failed to create weekly batch'))
      } finally {
        setAddingChapter(false)
      }
      return
    }
    if (!newChapterFile) return
    setAddingChapter(true)
    setAddChapterError(null)
    try {
      if (activeTab === 'design' || activeTab === 'cover') {
        // Design and Cover are one chapter each ("Design" / "Cover"), on their own track workflow
        const one = activeTab === 'cover' ? 'Cover' : 'Design'
        let designChapter = (activeTab === 'cover' ? coverChapters : designChapters)[0]
        const targetWf = selectedTrackWf || activeWorkflowName
        if (!designChapter) {
          // If the chapter was deleted (or Cover has none yet), create it with the selected/locked workflow
          const created = await projectsApi.createChapter(id, {
            number: one,
            title: one
          })
          if (targetWf) {
            await chaptersApi.updateTrackWorkflow(id, activeTab, targetWf).catch(() => {})
          }
          designChapter = {
            id: created.chapter.id,
            chapters: one,
            chapter_title: one,
            project: project?.code || project?.project_code || '',
            workflow: targetWf || '',
          } as Chapter
        } else if (selectedTrackWf && selectedTrackWf !== activeWorkflowName) {
          await chaptersApi.updateTrackWorkflow(id, activeTab, selectedTrackWf).catch(() => {})
        }

        await uploadChapterFiles({
          projectId: id,
          chapterId: designChapter.id,
          category: newChapterCategory,
          files: [newChapterFile],
        })
        const refreshed = await chaptersApi.getByProject(project?.code || project?.project_code || '')
        setChapters(refreshed)
        setIsAddChapterOpen(false)
        toast.success(`File uploaded to ${one} / ${newChapterCategory}`)
        if (project?.status === 'Active' || project?.status === 'Completed') {
          navigate(`/projects/${id}/planning?track=${activeTab}`)
        }
        return
      }

      if (activeTab === 'art') {
        const result = await chaptersApi.createArtChaptersFromZip(
          id,
          newChapterFile,
          selectedTrackWf || activeWorkflowName,
          allowRevision,
          artSendEmail,
          batchMaFirst && Boolean(maStage),
          batchMaFirst ? batchMaDue : undefined,
        )
        const refreshed = await chaptersApi.getByProject(project?.code || project?.project_code || '')
        setChapters(refreshed)
        setIsAddChapterOpen(false)

        if ((result as any).ma_batch) {
          toast.success(`Art batch sent to Manuscript Analysis (${(result as any).chapter?.chapters || 'Inputs'})`)
          return
        }

        if (result.created.length > 0 && result.skipped.length > 0) {
          toast.success(`${result.created.length} Art chapter(s) processed, ${result.skipped.length} chapter(s) skipped`)
        } else if (result.created.length > 0) {
          toast.success(`${result.created.length} Art chapter(s) uploaded successfully`)
        } else if (result.skipped.length > 0) {
          const firstReason = result.skipped[0]?.reason || ''
          if (firstReason.includes('already exist')) {
            toast.info(`${result.skipped.length} chapter(s) already exist in project`)
          } else {
            toast.error(`0 Art chapters created — ${result.skipped.length} file(s) skipped`)
          }
        }
        const artPlanNote = artPlanToastMessage(result.created.length, result)
        if (artPlanNote) {
          if (artPlanNote.variant === 'success') toast.success(artPlanNote.message)
          else toast.info(artPlanNote.message)
        }
        showPlanEmailDrafts(result.email_drafts)
        if (result.created.length > 0 && (project?.status === 'Active' || project?.status === 'Completed')) {
          navigate(`/projects/${id}/planning?track=art`)
        }
        return
      }

      const result = await chaptersApi.createManuscriptChaptersFromZip(
        id,
        newChapterFile,
        selectedTrackWf || activeWorkflowName,
        allowRevision,
        batchMaFirst && Boolean(maStage),
        batchMaFirst ? batchMaDue : undefined,
      )
      const refreshed = await chaptersApi.getByProject(project?.code || project?.project_code || '')
      setChapters(refreshed)
      setIsAddChapterOpen(false)

      if ((result as any).ma_batch) {
        toast.success(`Manuscript batch sent to Manuscript Analysis (${(result as any).chapter?.chapters || 'Inputs'})`)
        return
      }

      if (result.created.length > 0 && result.skipped.length > 0) {
        toast.success(`${result.created.length} chapter(s) processed, ${result.skipped.length} chapter(s) skipped`)
      } else if (result.created.length > 0) {
        toast.success(`${result.created.length} chapter(s) uploaded successfully`)
      } else if (result.skipped.length > 0) {
        const firstReason = result.skipped[0]?.reason || ''
        if (firstReason.includes('already exist')) {
          toast.info(`${result.skipped.length} chapter(s) already exist in project`)
        } else {
          toast.error(`0 chapters created — ${result.skipped.length} file(s) skipped`)
        }
      }
      showPlanEmailDrafts(result.email_drafts)
      if (result.created.length > 0 && (project?.status === 'Active' || project?.status === 'Completed')) {
        navigate(`/projects/${id}/planning`)
      }
      return
    } catch (err) {
      setAddChapterError(getApiErrorMessage(err, 'Failed to create chapter'))
    } finally {
      setAddingChapter(false)
    }
  }

  const hasFilters = filterAssignee || filterStage || filterStatus || filterCustody

  const usingChapterPath = chapterSource === 'path' && !(activeTab === 'manuscript' && isWeeklyProject && chapterAddMode === 'weekly')

  if (loading) return <FullPageSpinner />
  if (!project) return (
    <div className="flex flex-col items-center justify-center h-64 text-muted">
      <AlertCircle size={32} className="mb-2 opacity-40" />
      <p>Project not found</p>
    </div>
  )

  function openChapter(ch: Chapter) {
    if (isInputsChapterName(ch.chapters)) {
      const b = inputsBatchNumber(ch.chapters)
      const base = clientId ? `/clients/${clientId}/projects/${projectId}/inputs` : `/projects/${projectId}/inputs`
      navigate(b && b > 1 ? `${base}?batch=${b}` : base)
      return
    }
    if (ch.status === 'Received') {
      toast.error(`Chapter ${ch.chapters} needs planning approval before it can be opened — approve it in Planning first.`)
      return
    }
    const num = ch.chapters
    const cmsId = cmsChapterIdMap.get(num)
      ?? (/^\d+$/.test(num) ? (cmsChapterIdMap.get(parseInt(num, 10).toString()) ?? cmsChapterIdMap.get(num.padStart(2, '0'))) : null)
      ?? null
    if (!cmsId) { toast.error(`Chapter "${num}" has no files yet.`); return }
    navigate(`${clientId ? `/clients/${clientId}/projects/${projectId}` : `/projects/${projectId}`}/chapters/${cmsId}`)
  }

  /** Link target for a chapter name (same target as openChapter); null when the chapter can't be opened. */
  function chapterHref(ch: Chapter): string | null {
    if (ch.status === 'Received' || !projectId) return null
    const num = ch.chapters
    const cmsId = cmsChapterIdMap.get(num)
      ?? (/^\d+$/.test(num) ? (cmsChapterIdMap.get(parseInt(num, 10).toString()) ?? cmsChapterIdMap.get(num.padStart(2, '0'))) : null)
      ?? null
    return cmsId ? uiPaths.clientChapter(clientId, projectId, cmsId) : null
  }

  const chapterName = (ch: Chapter) => {
    const href = chapterHref(ch)
    return href ? <RowLink to={href} title={ch.chapter_title || ch.chapters}>{ch.chapters}</RowLink> : ch.chapters
  }

  async function handleDeleteChapter() {
    if (!chapterToDelete || !id) return
    const targetCmsId = cmsChapterIdMap.get(chapterToDelete.chapters) ??
      cmsChapterIdMap.get(parseInt(chapterToDelete.chapters, 10).toString()) ??
      cmsChapterIdMap.get(chapterToDelete.chapters.padStart(2, '0')) ??
      chapterToDelete.id

    setDeletingChapter(true)
    try {
      await chaptersApi.delete(id, targetCmsId)
      toast.success(`Chapter ${chapterToDelete.chapters} deleted successfully`)
      // Refresh chapters from backend
      const refreshed = await chaptersApi.getByProject(project?.code || project?.project_code || '')
      setChapters(refreshed)
      // Refresh CMS chapter mappings
      const refreshedCms = await projectsApi.getProjectChapters(id).catch(() => ({ project: null, chapters: [] }))
      const m = new Map<string, number>()
      for (const ch of refreshedCms.chapters || []) {
        if (ch.number != null && ch.id != null) {
          m.set(ch.number, ch.id)
          m.set(ch.number.padStart(2, '0'), ch.id)
          m.set(parseInt(ch.number, 10).toString(), ch.id)
        }
      }
      setCmsChapterIdMap(m)
      setChapterToDelete(null)
    } catch (err: any) {
      toast.error(err.response?.data?.detail || err.message || 'Failed to delete chapter')
    } finally {
      setDeletingChapter(false)
    }
  }

  async function handleOpenCombineModal() {
    setCombineConfirmOpen(true)
    setLoadingFinalDeliveryFiles(true)
    try {
      const response = await fetch(`/api/v2/projects/${id}/final-delivery-files`)
      if (!response.ok) throw new Error('Failed to load Final delivery files.')
      const data = await response.json()
      const files: FinalDeliveryFile[] = data.files ?? []
      setFinalDeliveryFiles(files)
      setCombineSelectedChapterIds(new Set(files.map(f => f.chapter_id)))
    } catch (err: any) {
      toast.error(err.message || 'Failed to load Final delivery files.')
      setFinalDeliveryFiles([])
      setCombineSelectedChapterIds(new Set())
    } finally {
      setLoadingFinalDeliveryFiles(false)
    }
  }

  async function handleCombineBook() {
    setCombining(true)
    try {
      const response = await fetch(`/api/v2/projects/${id}/combine-book`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ chapter_ids: Array.from(combineSelectedChapterIds) }),
      })
      if (!response.ok) {
        const errorText = await response.text()
        let errorMsg = 'Failed to combine book files.'
        try {
          const errJson = JSON.parse(errorText)
          if (errJson.detail) errorMsg = errJson.detail
        } catch { }
        throw new Error(errorMsg)
      }

      toast.success('Book files combined and saved to Final files successfully!')
      setCombineConfirmOpen(false)
      window.location.reload()

    } catch (err: any) {
      toast.error(err.message || 'Failed to combine book files.')
    } finally {
      setCombining(false)
    }
  }

  return (
    <div className="flex flex-col min-h-full relative">

      {/* ── Page Header ── (stays on screen; the tabs + stage rail stick right under it) */}
      <div ref={headerRef} className="sticky top-0 z-40 px-4 sm:px-6 py-3 border-b border-border bg-background flex items-center justify-between gap-4">
        {/* Left section: back arrow + title & metadata */}
        <div className="flex items-center gap-3 min-w-0 flex-1">
          <button
            onClick={() => {
              if (location.state?.from) {
                navigate(location.state.from)
              } else if (window.history.length > 1) {
                navigate(-1)
              } else if (clientId) {
                navigate(`/clients/${clientId}/projects`)
              } else {
                navigate('/clients')
              }
            }}
            className="p-1.5 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors flex-shrink-0"
          >
            <ArrowLeft size={18} />
          </button>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 min-w-0">
              <h1
                className="text-base sm:text-lg font-bold text-text truncate shrink min-w-0"
                title={project.project_title || project.title || project.code || project.project_code || `Project #${project.id}`}
              >
                {project.project_title || project.title || project.code || project.project_code || `Project #${project.id}`}
              </h1>
              {project.status && (
                <span className={`text-xs font-semibold px-2 py-0.5 rounded-full border shrink-0 ${statusMeta(project.status).cls}`}>
                  {project.status}
                </span>
              )}
              <IntakeChip fileDetails={project.file_details} className="shrink-0" />
              {project.priority === 'Fast Track' && (
                <span className="inline-flex items-center gap-1 text-xs font-semibold px-2 py-0.5 rounded-full bg-purple-50 text-purple-700 border border-purple-200 shrink-0">
                  <Zap size={10} /> Fast Track
                </span>
              )}
              {isTrialProject && (
                <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 shrink-0"
                  title="Trial project: a sample job before the book is awarded">
                  Trial
                </span>
              )}
              <div className="flex items-center gap-1 shrink-0">
                <button
                  onClick={() => setIsInfoOpen(true)}
                  title="View project info"
                  className="p-1 rounded text-muted hover:text-primary hover:bg-surface transition-colors"
                >
                  <Info size={14} />
                </button>
                {canEditInfo && (
                  <button
                    onClick={() => setIsEditOpen(true)}
                    title="Edit project"
                    className="p-1 rounded text-muted hover:text-primary hover:bg-surface transition-colors"
                  >
                    <Edit2 size={14} />
                  </button>
                )}
                <button
                  onClick={() => {
                    const isPm = project.project_manager === viewer?.username || project.hybrid_project_manager === viewer?.username
                    if (!isPm && !canAccess(['admin'])) {
                      toast.error('Only the assigned Project Manager can open planning.')
                      return
                    }
                    const contentChapters = chapters.filter(c => c.chapters !== 'Design' && c.chapters !== 'CE support' && !isInputsChapterName(c.chapters))
                    if (contentChapters.length === 0 && !maFirstEnabled) {
                      navigate(`/projects/${id}/mapping`)
                    } else {
                      navigate(`/projects/${id}/planning`)
                    }
                  }}
                  title="Project planning"
                  className="p-1 rounded text-muted hover:text-primary hover:bg-surface transition-colors"
                >
                  <Calendar size={14} />
                </button>
                <button
                  onClick={() => setIsBookMapOpen(true)}
                  title="Book Map"
                  className="p-1 rounded text-muted hover:text-primary hover:bg-surface transition-colors"
                >
                  <BookMarked size={14} />
                </button>
                {(isProjectPm || canAccess(['admin'])) && (
                  <button
                    onClick={() => setIsEstimateOpen(true)}
                    title="Book estimate"
                    aria-label="Book estimate"
                    className="p-1 rounded text-muted hover:text-primary hover:bg-surface transition-colors"
                  >
                    <Calculator size={14} />
                  </button>
                )}
                {canManageHolds && !projectHold && (
                  <button
                    onClick={() => setHoldDialog({ kind: 'project' })}
                    title="Put project on hold"
                    aria-label="Put project on hold"
                    className="p-1 rounded text-muted hover:text-slate-700 hover:bg-surface transition-colors"
                  >
                    <PauseCircle size={14} />
                  </button>
                )}
              </div>
            </div>
            <div className="flex items-center gap-2 sm:gap-3 mt-0.5 truncate text-xs text-muted">
              {(clientId ?? project.client_id) && project.client_name && (
                <span className="inline-flex items-center gap-1 shrink-0">
                  <Link to={uiPaths.clientProjects((clientId ?? project.client_id)!)} className="hover:underline" title={project.client_name}>{project.client_name}</Link>
                  <ChevronRight size={10} className="opacity-50" />
                </span>
              )}
              {(project.code || project.project_code) && <span className="font-medium shrink-0"><Link to={uiPaths.clientProject(clientId, project.id)} className="hover:underline" title={project.project_title || project.title || undefined}>{project.code || project.project_code}</Link></span>}
              {project.workflow_name && (
                <span className="inline-flex items-center gap-1 truncate shrink-0">
                  <Layers size={11} /> {project.workflow_name}
                </span>
              )}
              {project.project_manager && (
                <span className="inline-flex items-center gap-1 truncate shrink-0">
                  <User size={11} /> PM: {getUserDisplayName(project.project_manager, users)}
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Right section: chapter counts + action buttons */}
        <div className="flex items-center gap-2 sm:gap-3 shrink-0 text-xs text-muted whitespace-nowrap">
          <div className="hidden sm:flex items-center gap-2 shrink-0">
            {!isBookProject && (
              <span className="flex items-center gap-1">
                <BookOpen size={12} /> {summary.total} chapters
              </span>
            )}
            {summary.complete > 0 && (
              <span className="flex items-center gap-1 text-emerald-600">
                <CheckCircle2 size={12} /> {summary.complete} done
              </span>
            )}
          </div>
          {isTrialProject && canPlanTracks && (
            <button
              type="button"
              onClick={() => setConvertOpen(true)}
              title="The client awarded the book: make this a production project"
              className="inline-flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-medium hover:bg-emerald-700 transition-colors shrink-0"
            >
              <CheckCircle2 size={12} /> Convert to production
            </button>
          )}
          <button
            onClick={() => openAddChapter()}
            className="inline-flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg bg-primary text-white font-medium hover:bg-primary/90 transition-colors shrink-0"
          >
            <Plus size={12} />
            {isWeeklyProject && activeTab === 'manuscript' ? 'New Weekly Batch' : 'New Chapter'}
          </button>
          {isWeeklyProject && (
            <button
              type="button"
              onClick={handleSendPlanApprovalMail}
              disabled={sendingPlanApprovalMail || chapters.length === 0}
              title="Send Book-style Plan Approval email to all workflow Stage Owners"
              className="inline-flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg border border-border bg-card hover:bg-surface text-text font-medium transition-colors shrink-0 disabled:opacity-50"
            >
              {sendingPlanApprovalMail ? <Spinner size="sm" /> : <Mail size={12} className="text-primary" />}
              <span>{sendingPlanApprovalMail ? 'Sending…' : 'Send Plan Mail'}</span>
            </button>
          )}
          {canAccess(ROLE_PERMISSIONS.access_editorial_standards) && (
            <button
              onClick={() => navigate(uiPaths.projectEditorial(id))}
              title={activeStylesheet ? `Active Stylesheet: ${activeStylesheet.name}` : 'Configure project stylesheets, language rules, and term lists'}
              className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-border bg-card hover:bg-surface text-text font-medium transition-colors shrink-0 shadow-2xs"
            >
              <BookMarked size={13} className="text-primary" />
              <span>Editorial Hub</span>
              {activeStylesheet ? (
                <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-1.5 py-0.2 rounded-full">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                  <span className="max-w-[120px] truncate">{activeStylesheet.name}</span>
                </span>
              ) : (
                <span className="text-[10px] text-muted-foreground bg-muted px-1.5 py-0.2 rounded-full font-semibold">
                  Setup
                </span>
              )}
            </button>
          )}
        </div>
      </div>

      {projectHold && (
        <div className="mx-6 mt-4">
          <ProjectHoldBanner hold={projectHold} onResume={canManageHolds ? () => resumeOnPlanning('resume=project') : undefined} />
        </div>
      )}

      {/* Inputs · Manuscript → MA (projects created without inputs only) */}
      {projectIntake(project.file_details) && projectIntake(project.file_details)?.manuscript?.state !== 'planned' && (
        <div className="mx-6 mt-4">
          <IntakePanel
            projectId={project.id}
            fileDetails={project.file_details}
            canSend={!isEstimation && (
              project.project_manager === viewer?.username
              || project.hybrid_project_manager === viewer?.username
              || canAccess(['admin', 'Project Manager', 'Senior Project Manager', 'Asst General Manager', 'Editorial Manager'])
            )}
            onSent={() => {
              projectsApi.getById(project.id).then(r => setProject(r.project as unknown as Project)).catch(() => undefined)
            }}
          />
        </div>
      )}

      {/* Project on hold: everything below is frozen for everyone except the PM and Admin (they keep file access). */}
      <div
        className={projectFrozenForMe ? 'relative flex flex-col flex-1 min-h-0' : 'contents'}
        aria-disabled={projectFrozenForMe || undefined}
        data-testid={projectFrozenForMe ? 'project-frozen' : undefined}
      >
      {projectFrozenForMe && (
        <div className="absolute inset-0 z-30 flex items-start justify-center pt-24 bg-background/40 cursor-not-allowed">
          <div className="rounded-xl border border-slate-300 bg-card px-5 py-3 shadow-lg text-center">
            <div className="text-sm font-semibold text-slate-800 inline-flex items-center gap-1.5"><Lock size={14} /> Project on hold — page frozen</div>
            <div className="text-xs text-muted mt-0.5">Chapters open again once the PM resumes the project.</div>
          </div>
        </div>
      )}
      <div className={projectFrozenForMe ? 'pointer-events-none select-none grayscale opacity-60 flex flex-col flex-1' : 'contents'}>
      <div className="sticky z-30 bg-background" style={{ top: headerH }} data-testid="project-sticky">
      {/* Track Selection Tabs */}
      <div className="flex border-b border-border bg-card px-6 py-2 gap-4 flex-shrink-0">
        <button
          onClick={() => {
            setActiveTab('manuscript')
            setFilterStage('')
            setFilterStatus('')
          }}
          className={`px-3 py-1.5 text-xs font-semibold rounded-lg border transition-all ${activeTab === 'manuscript'
            ? 'text-primary bg-accent border-primary/20 shadow-sm font-bold'
            : 'text-muted border-transparent hover:bg-accent/40'
            }`}
        >
          📚 Manuscripts ({manuscriptChapters.length})
        </button>
        <button
          onClick={() => {
            setActiveTab('art')
            setFilterStage('')
            setFilterStatus('')
          }}
          className={`px-3 py-1.5 text-xs font-semibold rounded-lg border transition-all ${activeTab === 'art'
            ? 'text-primary bg-accent border-primary/20 shadow-sm font-bold'
            : 'text-muted border-transparent hover:bg-accent/40'
            }`}
        >
          📐 Art Tracks ({artChapters.length})
        </button>
        <button
          onClick={() => {
            setActiveTab('design')
            setFilterStage('')
            setFilterStatus('')
          }}
          className={`px-3 py-1.5 text-xs font-semibold rounded-lg border transition-all ${activeTab === 'design'
            ? 'text-primary bg-accent border-primary/20 shadow-sm font-bold'
            : 'text-muted border-transparent hover:bg-accent/40'
            }`}
        >
          🎨 Design ({designChapters.length})
        </button>
        {(
          <button
            onClick={() => {
              setActiveTab('cover')
              setFilterStage('')
              setFilterStatus('')
            }}
            title="The book's cover: its own track and workflow, like Design"
            data-testid="cover-tab"
            className={`px-3 py-1.5 text-xs font-semibold rounded-lg border transition-all ${activeTab === 'cover'
              ? 'text-primary bg-accent border-primary/20 shadow-sm font-bold'
              : 'text-muted border-transparent hover:bg-accent/40'
              }`}
          >
            📕 Cover ({coverChapters.length})
          </button>
        )}
        <button
          onClick={() => {
            setActiveTab('sample')
            setFilterStage('')
            setFilterStatus('')
          }}
          title="Client samples: each linked to a chapter, on its own sample workflow"
          className={`px-3 py-1.5 text-xs font-semibold rounded-lg border transition-all ${activeTab === 'sample'
            ? 'text-primary bg-accent border-primary/20 shadow-sm font-bold'
            : 'text-muted border-transparent hover:bg-accent/40'
            }`}
        >
          🧪 Samples ({sampleChapters.length})
        </button>
        <span className="mx-1 h-4 w-px bg-border" aria-hidden />
        <button
          onClick={() => navigate(`${clientId ? `/clients/${clientId}` : ''}/projects/${id}/forms?tab=instructions`)}
          title="Project instruction sheet: client / PM instructions for every stage"
          className="px-3 py-1.5 text-xs font-semibold rounded-lg border border-transparent text-muted hover:bg-accent/40 transition-all"
        >
          📋 Instructions
        </button>
        <button
          onClick={() => navigate(`${clientId ? `/clients/${clientId}` : ''}/projects/${id}/forms?tab=queries`)}
          title="Query form: stage-to-stage queries, PM → customer"
          className="px-3 py-1.5 text-xs font-semibold rounded-lg border border-transparent text-muted hover:bg-accent/40 transition-all"
        >
          ❓ Queries
        </button>

      </div>

      {/* ── Sticky Workflow Rail ── (Samples: one rail per sample workflow in use) */}
      {activeTab === 'sample' ? (
        sampleRails.length === 0 ? (
          <div className="border-b border-border bg-card px-6 py-3 text-xs text-muted">
            No samples yet. A sample belongs to a chapter (like an Art track) and runs this client's sample workflow.
          </div>
        ) : sampleRails.map(r => (
          <div key={r.workflow} data-testid="sample-rail">
            <div className="px-6 pt-2 text-[11px] font-semibold text-violet-700 bg-card">
              {workflowDisplayName(r.workflow) || 'No workflow'} · {r.chapters.length} sample{r.chapters.length === 1 ? '' : 's'}
            </div>
            <WorkflowRail
              stages={r.stages}
              chapters={r.chapters}
              filterStage={filterStage}
              onStageClick={s => setFilterStage(prev => prev === s ? '' : s)}
              stageRolesMap={stageRolesMap}
            />
          </div>
        ))
      ) : (
        <WorkflowRail
          stages={orderedStages}
          chapters={activeChapters}
          filterStage={filterStage}
          onStageClick={s => setFilterStage(prev => prev === s ? '' : s)}
          stageRolesMap={stageRolesMap}
        />
      )}
      {canPlanTracks && activeTab === 'sample' && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-card px-6 py-1.5 text-xs">
          <span className="text-muted">
            Samples come in like chapters: Inputs → MA team → chapter mapping (Type = Sample) → Planning.
          </span>
        </div>
      )}
      </div>

      <div className="flex-1 px-6 py-5 space-y-5">

        {/* ── MA First Banner (Single Project Input card lives inside Chapter Grid below) ── */}
        {(maFirstEnabled || inputsChapters.length > 0) && (() => {
          const openBatch = projectInputBatches.find(b => b.step === 'analysis' || b.step === 'prepare')
          if (openBatch) {
            const inputsHref = openBatch.batch_no > 1 ? `${baseInputsHref}?batch=${openBatch.batch_no}` : baseInputsHref
            return (
              <div className="rounded-xl border border-primary/30 bg-primary/5 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs space-y-0.5">
                  <div className="font-semibold text-text">
                    Manuscript Analysis in progress — {batchLabel(openBatch.batch_no)} · {openBatch.step === 'prepare' ? '② Prepare & create chapters' : '① Analyse & update files'}
                    {openBatch.due ? ` · due ${openBatch.due}` : ''}
                  </div>
                  <p className="text-muted">
                    Work inside Project Input ①②③ or open Inputs/Manuscript/ tools to prepare chapters before Planning unlocks.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Link
                    to={inputsHref}
                    className="px-3 py-1.5 rounded-lg bg-primary text-white text-xs font-medium hover:bg-primary/90 transition-colors"
                  >
                    Open Project Input ①②③
                  </Link>
                </div>
              </div>
            )
          }
          if (maMeta?.step === 'done' && (hasAwaitingWorkflow || hasPendingSchedule)) {
            return (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs">
                  <span className="font-semibold text-emerald-800">
                    {hasAwaitingWorkflow ? '✓ Manuscript Analysis complete' : '✓ Workflows chosen'}
                  </span>
                  <span className="text-emerald-700 ml-2">
                    {hasAwaitingWorkflow
                      ? 'Chapters are ready as “Awaiting planning”. Choose workflows and approve the schedule in Planning.'
                      : 'Approve the schedule in Planning to activate chapters.'}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => navigate(`/projects/${id}/planning`)}
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-medium hover:bg-emerald-700 transition-colors"
                >
                  Open Planning
                </button>
              </div>
            )
          }
          return null
        })()}

        {/* ── Summary Widgets ── */}
        <div className="flex flex-wrap gap-3">
          <SummaryWidget label="Total" value={summary.total} icon={BookOpen} iconCls="bg-blue-50    text-blue-600" onClick={() => { setFilterStatus(''); setFilterCustody('') }} active={filterStatus === '' && filterCustody === ''} />
          {summary.yts > 0 && <SummaryWidget label="YTS" value={summary.yts} icon={Clock} iconCls="bg-indigo-50 text-indigo-600" onClick={() => setFilterStatus(prev => prev === 'Received' ? '' : 'Received')} active={filterStatus === 'Received'} />}
          {summary.delayed > 0 && <SummaryWidget label="Delayed" value={summary.delayed} icon={AlertCircle} iconCls="bg-red-50   text-red-600" onClick={() => setFilterStatus(prev => prev === '__delayed__' ? '' : '__delayed__')} active={filterStatus === '__delayed__'} />}
          {tasksQuery.data && custodyCounts.direct > 0 && (
            <SummaryWidget
              label="In stage (direct move)"
              value={custodyCounts.direct}
              icon={Layers}
              iconCls="bg-slate-100 text-slate-600"
              onClick={() => setFilterCustody(prev => prev === 'direct' ? '' : 'direct')}
              active={filterCustody === 'direct'}
            />
          )}
          {tasksQuery.data ? (
            // Custody of each chapter in its current stage — click to work one column at a time.
            // A direct-move stage on its own shows only "In stage" (no worker / QA steps).
            (filterStage && custodyCounts.direct > 0) ? null : ([
              ['unassigned', Clock, 'bg-amber-50 text-amber-600'],
              ['in_progress', RotateCcw, 'bg-blue-50 text-blue-600'],
              ['returned_for_review', RotateCcw, 'bg-violet-50 text-violet-600'],
              ['qa_approved', CheckCircle2, 'bg-emerald-50 text-emerald-600'],
            ] as const).map(([key, icon, cls]) => (
              <SummaryWidget
                key={key}
                label={CUSTODY[key].label}
                value={custodyCounts[key]}
                icon={icon}
                iconCls={cls}
                onClick={() => setFilterCustody(prev => prev === key ? '' : key)}
                active={filterCustody === key}
              />
            ))
          ) : (
            <SummaryWidget label="In Progress" value={summary.inProg} icon={RotateCcw} iconCls="bg-amber-50   text-amber-600" onClick={() => setFilterStatus(prev => prev === 'In-progress' ? '' : 'In-progress')} active={filterStatus === 'In-progress'} />
          )}
          {summary.hold > 0 && <SummaryWidget label="Hold" value={summary.hold} icon={AlertCircle} iconCls="bg-slate-50 text-slate-600" onClick={() => setFilterStatus(prev => prev === 'Hold' ? '' : 'Hold')} active={filterStatus === 'Hold'} />}
          {summary.inQuery > 0 && <SummaryWidget label="In-query" value={summary.inQuery} icon={BookOpen} iconCls="bg-blue-50  text-blue-700" onClick={() => setFilterStatus(prev => prev === 'In-query' ? '' : 'In-query')} active={filterStatus === 'In-query'} />}
          <SummaryWidget label="Completed" value={summary.complete} icon={CheckCircle2} iconCls="bg-emerald-50 text-emerald-600" onClick={() => setFilterStatus(prev => prev === 'complete' ? '' : 'complete')} active={filterStatus === 'complete'} />
        </div>

        {/* ── Filters + Group Assign ── */}
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted flex items-center gap-1 mr-1">
            <Clock size={11} /> Filters
          </span>

          {/* Assignee filter */}
          <FilterAssigneeDropdown
            value={filterAssignee}
            onChange={setFilterAssignee}
            assigneeOptions={assigneeOptions}
            users={users}
          />

          {hasFilters && (
            <button
              onClick={() => { setFilterAssignee(''); setFilterStage(''); setFilterStatus(''); setFilterCustody('') }}
              className="flex items-center gap-1 text-xs text-danger hover:underline"
            >
              <RotateCcw size={11} /> Clear
            </button>
          )}

          {/* Group moves: tick chapters (or select all) → the actions appear right here in the toolbar */}
          {selectableTaskIds.length > 0 && (
            <>
              <span className="w-px h-5 bg-border mx-1" />
              <button
                type="button"
                onClick={() => setGroupSelected(allVisibleSelected ? new Set() : new Set(selectableTaskIds))}
                className="text-xs font-medium px-3 py-1.5 rounded-lg border border-border hover:bg-surface text-text inline-flex items-center gap-1.5 transition-colors"
              >
                <Layers size={12} />
                {allVisibleSelected ? 'Clear selection' : `Select all (${selectableTaskIds.length})`}
              </button>
              {selectableByStage.length > 1 && (
                <select
                  aria-label="Select chapters of one stage"
                  value=""
                  onChange={e => {
                    const ids = selectableByStage.find(([s]) => s === e.target.value)?.[1] ?? []
                    setGroupSelected(new Set(ids))
                  }}
                  className="text-xs font-medium px-2 py-1.5 rounded-lg border border-border bg-card text-text hover:bg-surface"
                >
                  <option value="" disabled>Select stage…</option>
                  {selectableByStage.map(([s, ids]) => <option key={s} value={s}>{s} ({ids.length})</option>)}
                </select>
              )}
            </>
          )}
          {/* Unassigned → In progress → Assigned to QA → Ready to move → next stage (direct-move stages: just Move) */}
          {tasksQuery.data && (
            <GroupMoves
              inline
              tasks={tasksQuery.data.tasks.map(t => t.item)}
              selected={groupSelected}
              onSelected={setGroupSelected}
              actionsOf={groupActionsOf}
              peopleFor={groupPeopleFor}
              ownerOf={stage => tasksQuery.data?.owners[stage]}
              nameOf={u => (u ? getUserDisplayName(u, users) : 'Unassigned')}
              todayKey={toDayKey(new Date())}
              onDone={() => void refreshAfterGroupMove()}
              openAction={moveRequest}
            />
          )}
          {(() => {
            const picked = groupSelected.size > 0
              ? filtered.filter(ch => {
                  const t = taskByChapter.get(ch.id)?.item
                  return t && groupSelected.has(t.id) && !chapterHoldByLabel.has(ch.chapters) && canHoldChapter(ch)
                })
              : []
            return picked.length > 0 ? (
              <button
                type="button"
                onClick={() => setHoldDialog({ kind: 'chapters', chapters: picked.map(c => ({ id: c.id, label: c.chapters, stage: c.stage_name })) })}
                className="text-xs font-medium px-3 py-1.5 rounded-lg border border-slate-300 hover:bg-slate-100 text-slate-700 inline-flex items-center gap-1.5 transition-colors"
              >
                <PauseCircle size={12} /> Hold ({picked.length})
              </button>
            ) : null
          })()}

          {showBatchButtons && activeTab === 'manuscript' && (
            <>
              <span className="w-px h-5 bg-border mx-1" />
              {filterStage?.toLowerCase() === 'manuscript analysis' && (
                <button
                  onClick={() => {
                    setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                    setBatchModalType('style_validation')
                  }}
                  className="text-xs font-medium px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white transition-colors"
                >
                  Batch Style Validation
                </button>
              )}
              {filterStage?.toLowerCase() === 'pre-editing' && (
                <button
                  onClick={() => {
                    setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                    setBatchModalType('structuring')
                  }}
                  className="text-xs font-medium px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-700 text-white transition-colors"
                >
                  Batch Structuring
                </button>
              )}
              {filterStage?.toLowerCase() === 'xml conversion' && (
                <>
                  <button
                    onClick={() => {
                      setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                      setBatchModalType('word_to_xml')
                    }}
                    className="text-xs font-medium px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white transition-colors"
                  >
                    Batch Word to XML
                  </button>
                  <button
                    onClick={() => {
                      setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                      const templates = templatesQuery.data ?? []
                      if (templates.length > 0) {
                        setBatchTemplateId(templates[0].id)
                      } else {
                        setBatchTemplateId('')
                      }
                      setBatchModalType('xml_to_indesign')
                    }}
                    className="text-xs font-medium px-3 py-1.5 rounded-lg bg-purple-600 hover:bg-purple-700 text-white transition-colors"
                  >
                    Batch XML to InDesign
                  </button>
                  <button
                    onClick={() => {
                      setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                      const templates = templatesQuery.data ?? []
                      if (templates.length > 0) {
                        setBatchTemplateId(templates[0].id)
                      } else {
                        setBatchTemplateId('')
                      }
                      setBatchModalType('word_to_indesign')
                    }}
                    className="text-xs font-medium px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white transition-colors"
                  >
                    Batch Word to InDesign
                  </button>
                  <button
                    onClick={() => {
                      setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                      setBatchModalType('indesign_to_xml')
                    }}
                    className="text-xs font-medium px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white transition-colors"
                  >
                    Batch InDesign to Final
                  </button>
                </>
              )}
              {(filterStage?.toLowerCase() === 'word 2 indesign converstion' || filterStage?.toLowerCase() === 'word 2 indesign conversion') && (
                <>
                  <button
                    onClick={() => {
                      setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                      setBatchModalType('style_validation')
                    }}
                    className="text-xs font-medium px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white transition-colors"
                  >
                    Batch Style Validation
                  </button>
                  <button
                    onClick={() => {
                      setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                      const templates = templatesQuery.data ?? []
                      if (templates.length > 0) {
                        setBatchTemplateId(templates[0].id)
                      } else {
                        setBatchTemplateId('')
                      }
                      setBatchModalType('word_to_indesign')
                    }}
                    className="text-xs font-medium px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white transition-colors"
                  >
                    Batch Word to InDesign
                  </button>
                  <button
                    onClick={() => {
                      setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                      const templates = templatesQuery.data ?? []
                      if (templates.length > 0) {
                        setBatchTemplateId(templates[0].id)
                      } else {
                        setBatchTemplateId('')
                      }
                      setBatchModalType('xml_to_indesign')
                    }}
                    className="text-xs font-medium px-3 py-1.5 rounded-lg bg-purple-600 hover:bg-purple-700 text-white transition-colors"
                  >
                    Batch XML to InDesign
                  </button>
                  <button
                    onClick={() => {
                      setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))
                      setBatchModalType('indesign_to_xml')
                    }}
                    className="text-xs font-medium px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white transition-colors"
                  >
                    Batch InDesign to Final
                  </button>
                </>
              )}
              <button
                onClick={handleOpenCombineModal}
                className="text-xs font-medium px-3 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-white transition-colors"
              >
                Combine Book
              </button>
            </>
          )}

          {/* Bulk files: everyone who can open the page. Download lists the chapters they can view;
              Upload only the chapters whose files they may change (assignee / QA holder, stage owner, Admin). */}
          {(activeTab === 'manuscript' || activeTab === 'art') && (
            <>
              {!showBatchButtons && <span className="w-px h-5 bg-border mx-1" />}
              <button
                type="button"
                onClick={() => setBulkDownloadOpen(true)}
                className="text-xs font-medium px-3 py-1.5 rounded-lg border border-border hover:bg-surface text-text flex items-center gap-1.5 transition-colors"
              >
                <Download size={13} />
                Bulk Download
              </button>
              <button
                type="button"
                onClick={() => setBulkUploadOpen(true)}
                disabled={writableChapters.length === 0}
                title={writableChapters.length === 0 ? "None of these chapters is with you — you can view and download only" : undefined}
                className="text-xs font-medium px-3 py-1.5 rounded-lg border border-border hover:bg-surface text-text flex items-center gap-1.5 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
              >
                <Upload size={13} />
                Bulk Upload{writableChapters.length && writableChapters.length < chapters.length ? ` (${writableChapters.length})` : ''}
              </button>
            </>
          )}

          <span className="ml-auto text-xs text-muted">
            {filtered.length} of {summary.total} chapter{summary.total !== 1 ? 's' : ''}
          </span>
          <ViewSwitcher mode={viewMode} onChange={setViewMode} />
        </div>

        {/* ── Chapter views ── */}
        {filtered.length === 0 && !showProjectInputCard ? (
          <div className="flex flex-col items-center justify-center py-20 text-muted">
            <BookOpen size={36} className="mb-3 opacity-25" />
            <p className="text-sm font-medium">
              {hasFilters ? 'No chapters match your filters' : 'No chapters found for this project'}
            </p>
            {hasFilters && (
              <button onClick={() => { setFilterAssignee(''); setFilterStage(''); setFilterStatus(''); setFilterCustody('') }}
                className="mt-3 text-xs text-primary hover:underline flex items-center gap-1">
                <RotateCcw size={11} /> Clear filters
              </button>
            )}
          </div>
        ) : (
          <>
            {/* Large — full chapter cards (default) */}
            {viewMode === 'large' && (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                {showProjectInputCard && (
                  <ProjectInputCard
                    batches={projectInputBatches}
                    users={users}
                    stageRolesMap={stageRolesMap}
                    baseInputsHref={baseInputsHref}
                    folderHref={primaryInputsFolderHref}
                    onAssignBatch={handleAssignInputBatch}
                    hasRenames={maRenamesList.length > 0}
                    parallel={(project?.file_details as Record<string, any> | null)?.parallel_stages}
                    onAssignParallel={handleAssignParallel}
                  />
                )}
                {filtered.map(ch => (
                  <ChapterCard key={ch.id} chapter={ch} users={users}
                    plannedDueDates={plannedDueDates}
                    stageRolesMap={stageRolesMap}
                    stageDetails={allStageDetails}
                    task={taskByChapter.get(ch.id)}
                    selected={(() => {
                      const t = taskByChapter.get(ch.id)?.item
                      return t && groupActionsOf(t).length > 0 ? groupSelected.has(t.id) : undefined
                    })()}
                    onToggleSelect={on => {
                      const t = taskByChapter.get(ch.id)?.item
                      if (t) toggleGroupTask(t.id, on)
                    }}
                    stageOwnerName={ch.stage_name ? tasksQuery.data?.owners[ch.stage_name] : null}
                    onMove={() => {
                      // Direct-move stage: open the move dialog for just this chapter.
                      const t = taskByChapter.get(ch.id)?.item
                      if (!t) return
                      setGroupSelected(new Set([t.id]))
                      setMoveRequest({ action: 'move_next', nonce: Date.now() })
                    }}
                    onAssigneeChange={async (c, v) => {
                      const ok = await handleAssigneeChange(c, v)
                      void tasksQuery.refetch()
                      return ok
                    }}
                    onViewDetails={openChapter}
                    onOpenDelaySummary={setDelayModalChapter}
                    isWeeklyProject={isWeeklyProject}
                    weeklyCounts={weeklyFileCounts[ch.chapters]}
                    onUploadEdited={chapter => openAddChapter({ label: chapter.chapters, category: 'Misc' })}
                    onDispatch={openDispatchModal}
                    hold={chapterHoldByLabel.get(ch.chapters)}
                    onHold={canHoldChapter(ch) ? c => setHoldDialog({ kind: 'chapters', chapters: [{ id: c.id, label: c.chapters, stage: c.stage_name }] }) : undefined}
                    onResume={canManageHolds && !projectHold ? c => resumeOnPlanning(`resume=chapter&chapter=${c.id}`) : undefined}
                    frozen={chapterFrozenForMe(ch)}
                    linkedItems={activeTab === 'manuscript' && /^\d+$/.test(ch.chapters)
                      ? linkedByChapter.get(ch.chapters.padStart(2, '0')) : undefined}
                    linkedTo={(activeTab === 'sample' || activeTab === 'art') && linkedChapter(ch.chapters)
                      ? {
                          chapter: linkedChapter(ch.chapters)!,
                          workflow: activeTab === 'sample' ? (ch.workflow || null) : null,
                          onOpen: () => {
                            const n = linkedChapter(ch.chapters)
                            const target = manuscriptChapters.find(m => /^\d+$/.test(m.chapters) && m.chapters.padStart(2, '0') === n)
                            if (target) openChapter(target)
                            else setActiveTab('manuscript')
                          },
                        }
                      : undefined}
                    canDelete={canAccess(['admin'])}
                    onDelete={setChapterToDelete} />
                ))}
              </div>
            )}

            {/* Medium — compact 4-col cards */}
            {viewMode === 'medium' && (
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                {showProjectInputCard && (() => {
                  const activeCount = projectInputBatches.filter(b => b.step !== 'done').length
                  return (
                    <div
                      onClick={() => navigate(baseInputsHref)}
                      className={`bg-card rounded-xl border border-border shadow-sm hover:shadow-md transition-all flex flex-col gap-1.5 p-3 cursor-pointer border-l-4 ${
                        activeCount === 0 ? 'border-l-emerald-500' : 'border-l-primary'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-xs font-bold text-primary uppercase">Project Input</span>
                        <span className={`text-[9px] font-semibold px-1.5 py-0.5 rounded-full ${
                          activeCount === 0 ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'
                        }`}>
                          {activeCount === 0 ? '✓ Done' : `${activeCount} active`}
                        </span>
                      </div>
                      <p className="text-xs font-medium text-text line-clamp-2 leading-snug">
                        {projectInputBatches.map(b => batchLabel(b.batch_no)).join(', ')}
                      </p>
                      <span className="text-[9px] bg-primary/10 text-primary rounded px-1.5 py-0.5 w-fit font-semibold">
                        Manuscript Analysis
                      </span>
                    </div>
                  )
                })()}
                {filtered.map(ch => {
                  const sm = statusMeta(ch.status, ch.workflow)
                  const { due, delayed } = getEffectiveDue(ch, plannedDueDates)
                  return (
                    <div key={ch.id} onClick={() => openChapter(ch)} className={`${chapterFrozenForMe(ch) ? 'pointer-events-none select-none grayscale opacity-60 ' : ''}bg-card rounded-xl border border-border shadow-sm hover:shadow-md transition-all flex flex-col gap-1.5 p-3 cursor-pointer ${cardBorderCls(ch, plannedDueDates)}`}>
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-xs font-bold text-primary uppercase">{chapterName(ch)}</span>
                        <div className="flex items-center gap-1">
                          <span className={`text-[9px] font-semibold px-1.5 py-0.5 rounded-full ${sm.cls}`}>{sm.label}</span>
                          {canAccess(['admin']) && (
                            <button
                              type="button"
                              onClick={e => { e.stopPropagation(); setChapterToDelete(ch) }}
                              title="Delete chapter"
                              className="p-1 rounded text-red-500 hover:text-red-700 hover:bg-red-50 transition-colors"
                            >
                              <Trash2 size={12} />
                            </button>
                          )}
                        </div>
                      </div>
                      <p className="text-xs font-medium text-text line-clamp-2 leading-snug">{ch.chapter_title || ch.chapters}</p>
                      {ch.stage_name && <span className="text-[9px] bg-primary/10 text-primary rounded px-1.5 py-0.5 w-fit font-semibold">{ch.stage_name}</span>}
                      {chapterHoldByLabel.get(ch.chapters) && <HoldChip hold={chapterHoldByLabel.get(ch.chapters)!} compact />}
                      <div className="flex items-center justify-between gap-1 text-[10px] text-muted mt-auto pt-1 border-t border-border">
                        <div className="min-w-0 flex-1">
                          <AssigneeSelect
                            widthCls="w-full"
                            value={ch.current_assignee_name}
                            users={users}
                            onChange={val => handleAssigneeChange(ch, val)}
                            onClick={e => e.stopPropagation()}
                            stageName={ch.stage_name}
                            stageRolesMap={stageRolesMap}
                          />
                        </div>
                        {delayed ? (
                          <button
                            type="button"
                            onClick={e => { e.stopPropagation(); setDelayModalChapter(ch) }}
                            title="View delayed stages summary"
                            className="flex-shrink-0 text-red-500 font-semibold hover:underline"
                          >
                            {formatDate(due)}
                          </button>
                        ) : (
                          <span className="flex-shrink-0">{formatDate(due)}</span>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}

            {/* List — single-column rows */}
            {viewMode === 'list' && (
              <div className="bg-card rounded-xl border border-border shadow-sm overflow-hidden">
                {showProjectInputCard && (
                  <div
                    onClick={() => navigate(baseInputsHref)}
                    className="flex items-center gap-4 px-5 py-3 cursor-pointer hover:bg-surface transition-colors border-b border-border border-l-[3px] border-l-primary"
                  >
                    <span className="text-xs font-bold text-primary uppercase min-w-[4.5rem]">Inputs</span>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-semibold text-text truncate">
                        Project Input ({projectInputBatches.map(b => batchLabel(b.batch_no)).join(', ')})
                      </p>
                    </div>
                    <span className="text-[10px] bg-primary/10 text-primary rounded px-2 py-0.5 font-semibold whitespace-nowrap flex-shrink-0">
                      Manuscript Analysis
                    </span>
                    <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200">
                      {projectInputBatches.filter(b => b.step !== 'done').length} active
                    </span>
                    <ChevronRight size={14} className="text-muted flex-shrink-0" />
                  </div>
                )}
                {filtered.map((ch, i) => {
                  const sm = statusMeta(ch.status, ch.workflow)
                  const { due, delayed } = getEffectiveDue(ch, plannedDueDates)
                  return (
                    <div key={ch.id} onClick={() => { if (!chapterFrozenForMe(ch)) openChapter(ch) }}
                      className={`flex items-center gap-4 px-5 py-3 cursor-pointer hover:bg-surface transition-colors ${i > 0 ? 'border-t border-border' : ''} ${cardBorderCls(ch, plannedDueDates).replace('border-l-4', 'border-l-[3px]')}`}>
                      <div className="flex items-center gap-1.5 flex-shrink-0">
                        <span className="text-xs font-bold text-primary uppercase min-w-[4.5rem]">{chapterName(ch)}</span>
                        {(ch.revision ?? 1) > 1 && (
                          <span className="text-[10px] font-bold px-1.5 py-0.2 rounded bg-purple-100 text-purple-700 border border-purple-200">
                            Rev {ch.revision}
                          </span>
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-semibold text-text truncate">{ch.chapter_title || ch.chapters}</p>
                      </div>
                      {ch.stage_name && <span className="text-[10px] bg-primary/10 text-primary rounded px-2 py-0.5 font-semibold whitespace-nowrap flex-shrink-0">{ch.stage_name}</span>}
                      <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full flex-shrink-0 ${sm.cls}`}>{sm.label}</span>
                      <AssigneeSelect
                        className="flex-shrink-0"
                        value={ch.current_assignee_name}
                        users={users}
                        onChange={val => handleAssigneeChange(ch, val)}
                        onClick={e => e.stopPropagation()}
                        stageName={ch.stage_name}
                        stageRolesMap={stageRolesMap}
                      />
                      {delayed ? (
                        <button
                          type="button"
                          onClick={e => { e.stopPropagation(); setDelayModalChapter(ch) }}
                          title="View delayed stages summary"
                          className="text-xs flex-shrink-0 text-red-600 font-semibold hover:underline"
                        >
                          {formatDate(due)}
                        </button>
                      ) : (
                        <span className="text-xs flex-shrink-0 text-muted">{formatDate(due)}</span>
                      )}
                      {canAccess(['admin']) && (
                        <button
                          type="button"
                          onClick={e => { e.stopPropagation(); setChapterToDelete(ch) }}
                          title="Delete chapter"
                          className="p-1 rounded text-red-500 hover:text-red-700 hover:bg-red-50 transition-colors flex-shrink-0"
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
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
                      {['#', 'Title', 'Stage', 'Status', 'Assignee', 'Due Date', 'MS Pages', 'Delayed', ...(canAccess(['admin']) ? ['Action'] : [])].map(h => (
                        <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider whitespace-nowrap">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {showProjectInputCard && (
                      <tr onClick={() => navigate(baseInputsHref)} className="cursor-pointer hover:bg-surface transition-colors border-b border-border bg-primary/5">
                        <td className="px-4 py-3 font-bold text-primary text-xs uppercase">Inputs</td>
                        <td className="px-4 py-3 font-semibold text-text max-w-xs truncate">
                          Project Input ({projectInputBatches.map(b => batchLabel(b.batch_no)).join(', ')})
                        </td>
                        <td className="px-4 py-3 text-xs">
                          <span className="bg-primary/10 text-primary rounded px-2 py-0.5 font-semibold">Manuscript Analysis</span>
                        </td>
                        <td className="px-4 py-3">
                          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200">
                            {projectInputBatches.filter(b => b.step !== 'done').length} active
                          </span>
                        </td>
                        <td className="px-4 py-3 text-xs text-muted">Per batch</td>
                        <td className="px-4 py-3 text-xs text-muted">{projectInputBatches[0]?.due || '—'}</td>
                        <td className="px-4 py-3 text-xs text-center text-muted">—</td>
                        <td className="px-4 py-3 text-center text-[10px] text-muted">—</td>
                        {canAccess(['admin']) && <td className="px-4 py-3" />}
                      </tr>
                    )}
                    {filtered.map((ch, i) => {
                      const sm = statusMeta(ch.status, ch.workflow)
                      const { due, delayed } = getEffectiveDue(ch, plannedDueDates)
                      return (
                        <tr key={ch.id} onClick={() => { if (!chapterFrozenForMe(ch)) openChapter(ch) }} className={`cursor-pointer hover:bg-surface transition-colors ${i > 0 ? 'border-t border-border' : ''}`}>
                          <td className="px-4 py-3 font-bold text-primary text-xs uppercase">
                            <div className="flex items-center gap-1.5">
                              <span>{chapterName(ch)}</span>
                              {(ch.revision ?? 1) > 1 && (
                                <span className="text-[10px] font-bold px-1.5 py-0.2 rounded bg-purple-100 text-purple-700 border border-purple-200">
                                  Rev {ch.revision}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-4 py-3 font-semibold text-text max-w-xs truncate">{ch.chapter_title || ch.chapters}</td>
                          <td className="px-4 py-3 text-xs">
                            {ch.stage_name
                              ? <span className="bg-primary/10 text-primary rounded px-2 py-0.5 font-semibold">{ch.stage_name}</span>
                              : <span className="text-muted">—</span>}
                          </td>
                          <td className="px-4 py-3">
                            <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${sm.cls}`}>{sm.label}</span>
                          </td>
                          <td className="px-4 py-3" onClick={e => e.stopPropagation()}>
                            <AssigneeSelect value={ch.current_assignee_name} users={users} onChange={val => handleAssigneeChange(ch, val)} stageName={ch.stage_name} stageRolesMap={stageRolesMap} />
                          </td>
                          <td className={`px-4 py-3 text-xs whitespace-nowrap ${delayed ? 'text-red-600 font-semibold' : 'text-muted'}`}>{formatDate(due)}</td>
                          <td className="px-4 py-3 text-xs text-center text-muted">{ch.manuscript_pages ?? '—'}</td>
                          <td className="px-4 py-3 text-center">
                            {delayed ? (
                              <button
                                type="button"
                                onClick={e => { e.stopPropagation(); setDelayModalChapter(ch) }}
                                className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200 hover:bg-red-100 transition-colors"
                              >
                                Delayed
                              </button>
                            ) : (
                              <span className="text-[10px] text-muted">—</span>
                            )}
                          </td>
                          {canAccess(['admin']) && (
                            <td className="px-4 py-3 text-center" onClick={e => e.stopPropagation()}>
                              <button
                                type="button"
                                onClick={() => setChapterToDelete(ch)}
                                title="Delete chapter"
                                className="p-1 rounded text-red-500 hover:text-red-700 hover:bg-red-50 transition-colors"
                              >
                                <Trash2 size={13} />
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
      </div>
      </div>
      </div>

      {/* Samples · trial convert · stage edits after approval */}
      <ConvertTrialDialog
        open={convertOpen}
        onClose={() => setConvertOpen(false)}
        projectId={project.id}
        projectCode={project.code || project.project_code || ''}
        sampleLabels={sampleChapters.map(c => c.chapters)}
        onConverted={() => { void reloadProjectSnapshot(); setActiveTab('manuscript') }}
      />

      {/* View Info Modal */}
      <ProjectInfoModal
        project={project}
        open={isInfoOpen}
        mode="view"
        onClose={() => setIsInfoOpen(false)}
        onUpdated={() => { }}
      />

      {/* Edit Info Modal */}
      <ProjectInfoModal
        project={project}
        open={isEditOpen}
        mode="edit"
        onClose={() => setIsEditOpen(false)}
        onUpdated={updated => {
          setProject(updated)
          setIsEditOpen(false)
        }}
      />

      {/* Book estimate (from the estimations table) */}
      {!!id && <EstimateDialog projectId={id} isOpen={isEstimateOpen} onClose={() => setIsEstimateOpen(false)} />}

      {/* Book Map Modal */}
      {project && (
        <ProjectBookMapModal
          isOpen={isBookMapOpen}
          onClose={() => setIsBookMapOpen(false)}
          project={project}
          onSuccess={() => {
            if (id) {
              projectsApi.getById(id).then(res => {
                const updated = (res as any)?.project || res
                if (updated?.id) setProject(updated)
              }).catch(() => { })
            }
          }}
        />
      )}

      {/* Chapter Delay Summary Modal */}
      {delayModalChapter && (
        <Modal
          isOpen={delayModalChapter !== null}
          onClose={() => setDelayModalChapter(null)}
          title={`Stage Progression: ${delayModalChapter.chapters === 'FM' ? 'Front matter' : delayModalChapter.chapters === 'BM' ? 'Back matter' : /^\d+$/.test(delayModalChapter.chapters) ? `Chapter ${delayModalChapter.chapters}` : delayModalChapter.chapters}`}
          size="lg"
        >
          {(() => {
            const todayStr = getLocalTodayStr()
            const chName = delayModalChapter.chapters
            // Filter all stage details for this specific chapter
            const chDetails = allStageDetails.filter((d: any) => d.chapters === chName)
            const sorted = [...chDetails].sort((a: any, b: any) => (a.id || 0) - (b.id || 0))

            const delayedStages: {
              stageName: string
              delayDays: number
              wasCompletedWithDelay: boolean
            }[] = []

            let activeIdx = -1
            if (delayModalChapter.stage_name) {
              activeIdx = sorted.findIndex(s => s.stage_name?.trim().toLowerCase() === delayModalChapter.stage_name?.trim().toLowerCase())
            }
            if (activeIdx === -1) {
              activeIdx = sorted.findIndex(s => {
                const st = (s.stage_status || '').toLowerCase()
                return st !== 'completed' && st !== 'complete' && !s.actual_end_date
              })
            }
            if (activeIdx === -1) {
              activeIdx = sorted.length - 1
            }

            sorted.forEach((s, idx) => {
              if (idx > activeIdx) return

              const sEnd = s.planned_end_date ? s.planned_end_date.split('T')[0] : ''
              const aEnd = s.actual_end_date ? s.actual_end_date.split('T')[0] : ''
              const isCompleted = Boolean(aEnd || (s.stage_status || '').toLowerCase() === 'completed')

              if (isCompleted && sEnd && aEnd && aEnd > sEnd) {
                const diff = Math.floor((new Date(aEnd).getTime() - new Date(sEnd).getTime()) / (1000 * 60 * 60 * 24))
                delayedStages.push({
                  stageName: s.stage_name,
                  delayDays: Math.max(1, diff),
                  wasCompletedWithDelay: true,
                })
              } else if (!isCompleted && idx === activeIdx && sEnd && sEnd < todayStr) {
                const diff = Math.floor((new Date(todayStr).getTime() - new Date(sEnd).getTime()) / (1000 * 60 * 60 * 24))
                delayedStages.push({
                  stageName: s.stage_name,
                  delayDays: Math.max(1, diff),
                  wasCompletedWithDelay: false,
                })
              }
            })

            const { due: effectiveDue } = getEffectiveDue(delayModalChapter, plannedDueDates)

            return (
              <div className="space-y-4">
                {/* Header Info */}
                <div className="p-3.5 rounded-xl bg-surface border border-border/70 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-sm text-text">
                        {delayModalChapter.chapters === 'FM' ? 'Front matter' : delayModalChapter.chapters === 'BM' ? 'Back matter' : /^\d+$/.test(delayModalChapter.chapters) ? `Chapter ${delayModalChapter.chapters}` : delayModalChapter.chapters}
                      </span>
                      {project && (
                        <span className="font-mono text-muted">• {project.code || project.project_code}</span>
                      )}
                    </div>
                    <p className="text-muted mt-1">
                      Active Stage: <strong className="text-text">{delayModalChapter.stage_name || '—'}</strong> | Due Date:{' '}
                      <strong className="text-text font-mono">{formatDate(effectiveDue)}</strong>
                    </p>
                  </div>

                  {delayedStages.length > 0 && (
                    <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-red-500/15 text-red-600 dark:text-red-400 border border-red-500/30">
                      <AlertTriangle size={13} />{' '}
                      {delayedStages.length === 1
                        ? '1 stage delayed'
                        : `${delayedStages.length} stages delayed`}
                    </span>
                  )}
                </div>

                {/* Delay Warning Callout */}
                {delayedStages.length > 0 ? (
                  <div className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/25 flex items-start gap-2.5 text-xs text-red-700 dark:text-red-300">
                    <AlertTriangle size={16} className="text-red-600 shrink-0 mt-0.5" />
                    <div>
                      <strong className="font-bold">
                        {delayedStages.length === 1
                          ? '1 stage delayed:'
                          : `${delayedStages.length} stages delayed:`}
                      </strong>
                      <ul className="list-disc list-inside mt-1.5 space-y-1 font-medium">
                        {delayedStages.map((ds, idx) => (
                          <li key={idx}>
                            <span className="font-bold">{ds.stageName}</span>:{" "}
                            {ds.wasCompletedWithDelay
                              ? `Completed with ${ds.delayDays} day${ds.delayDays === 1 ? '' : 's'} delay`
                              : `${ds.delayDays} day${ds.delayDays === 1 ? '' : 's'} overdue`}
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>
                ) : (
                  <div className="py-6 text-center text-muted text-xs">
                    <CheckCircle2 size={28} className="mx-auto mb-2 text-emerald-500 opacity-60" />
                    No stages are currently delayed for this chapter.
                  </div>
                )}
              </div>
            )
          })()}
        </Modal>
      )}

      {/* Dedicated Batch Modal */}
      <Modal
        isOpen={batchModalType !== null}
        onClose={() => { if (!batchProcessing) setBatchModalType(null) }}
        title={
          batchModalType === 'word_to_xml'
            ? 'Batch Word to XML'
            : batchModalType === 'word_to_indesign'
              ? 'Batch Word to InDesign'
              : batchModalType === 'style_validation'
                ? 'Batch Style Validation'
                : batchModalType === 'structuring'
                  ? 'Batch Word Structuring'
                  : batchModalType === 'xml_to_indesign'
                    ? 'Batch XML to InDesign'
                    : 'Batch InDesign to Final'
        }
        description={
          batchModalType === 'word_to_xml'
            ? 'Select the chapters you want to run Word-to-XML conversion for in bulk. This will convert the docx manuscripts into JATS XML files.'
            : batchModalType === 'word_to_indesign'
              ? 'Select the chapters you want to run Word-to-InDesign layout generation for in bulk using the d2id Python tool.'
              : batchModalType === 'style_validation'
                ? 'Select the chapters you want to run Style Validation for in bulk. This will validate the docx manuscripts against project style guidelines.'
                : batchModalType === 'structuring'
                  ? 'Select the chapters you want to run Word Structuring for in bulk. This will apply standard styles to the docx manuscripts using the rules-based structuring library.'
                  : batchModalType === 'xml_to_indesign'
                    ? 'Select the chapters you want to generate InDesign layouts for in bulk. This will dispatch layout generation tasks to the Windows InDesign Server.'
                    : 'Select the chapters you want to convert from InDesign to final XML outputs. This will extract final packages (XML + Logs) from the InDesign layouts.'
        }
        footer={
          <div className="flex gap-3 justify-end items-center">
            <button
              onClick={() => setBatchModalType(null)}
              disabled={batchProcessing}
              className="px-4 py-2 text-sm font-medium text-text bg-background border border-border rounded-lg hover:bg-surface transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              onClick={handleDedicatedBatchProcess}
              disabled={batchProcessing || batchSelectedChapterIds.size === 0}
              className="px-4 py-2 text-sm font-medium text-white bg-amber-600 hover:bg-amber-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center gap-2"
            >
              {batchProcessing && <Spinner size="sm" />}
              {batchProcessing ? 'Running…' : `Start Batch Job`}
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          {(batchModalType === 'xml_to_indesign' || batchModalType === 'word_to_indesign') && (
            <div className="bg-surface/50 border border-border/80 rounded-xl p-3.5 space-y-2">
              <label className="block text-xs font-semibold text-text uppercase tracking-wider">
                Select InDesign Template
              </label>
              <select
                value={batchTemplateId}
                onChange={e => setBatchTemplateId(e.target.value ? Number(e.target.value) : '')}
                className="text-xs bg-card border border-border rounded-lg px-2.5 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 appearance-none cursor-pointer w-full"
              >
                <option value="">-- Choose template --</option>
                {(templatesQuery.data ?? []).map(t => (
                  <option key={t.id} value={t.id}>
                    {t.filename} ({t.uploaded_on})
                  </option>
                ))}
              </select>
              {(!templatesQuery.data || templatesQuery.data.length === 0) && (
                <p className="text-[10px] text-amber-500 font-medium mt-1">
                  ⚠️ No templates found in this project. Please upload one in the Design folder.
                </p>
              )}
            </div>
          )}
          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-muted">
                Chapters ({batchSelectedChapterIds.size}/{batchTargets.length} selected)
              </label>
              <div className="flex items-center gap-2.5">
                <button
                  type="button"
                  onClick={() => setBatchSelectedChapterIds(new Set())}
                  className="text-[11px] text-primary hover:underline font-medium transition-colors"
                >
                  Deselect all
                </button>
                <span className="text-border">|</span>
                <button
                  type="button"
                  onClick={() => setBatchSelectedChapterIds(new Set(batchTargets.map(c => c.id)))}
                  className="text-[11px] text-primary hover:underline font-medium transition-colors"
                >
                  Select all
                </button>
              </div>
            </div>

            <div className="max-h-64 overflow-y-auto border border-border rounded-lg divide-y divide-border">
              {batchTargets.map(ch => {
                const isSelected = batchSelectedChapterIds.has(ch.id)
                return (
                  <label
                    key={ch.id}
                    className={`flex items-center gap-3 px-3 py-2 text-sm hover:bg-surface transition-colors cursor-pointer select-none ${isSelected ? 'bg-amber-50/20' : ''
                      }`}
                  >
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => {
                        setBatchSelectedChapterIds(prev => {
                          const next = new Set(prev)
                          if (next.has(ch.id)) {
                            next.delete(ch.id)
                          } else {
                            next.add(ch.id)
                          }
                          return next
                        })
                      }}
                      className="rounded border-border text-primary focus:ring-primary/40 cursor-pointer"
                    />
                    <span className="font-semibold text-primary text-xs uppercase w-8 flex-shrink-0">
                      {ch.chapters.padStart(2, '0')}
                    </span>
                    <span className="truncate text-text flex-1 min-w-0">
                      {ch.chapter_title || `Chapter ${ch.chapters}`}
                    </span>
                    {(() => {
                      const sm = statusMeta(ch.status, ch.workflow)
                      return (
                        <span className={`ml-auto text-[10px] uppercase font-semibold px-2 py-0.5 rounded-full ${sm.cls}`}>
                          {sm.label}
                        </span>
                      )
                    })()}
                  </label>
                )
              })}
            </div>
          </div>
        </div>
      </Modal>

      {/* Add Chapter Modal */}
      <Modal
        isOpen={isAddChapterOpen}
        onClose={() => { if (!addingChapter) setIsAddChapterOpen(false) }}
        title={
          activeTab === 'art'
            ? 'New Art Chapters'
            : activeTab === 'design' || activeTab === 'cover'
              ? `New ${activeTab === 'cover' ? 'Cover' : 'Design'} File`
              : isWeeklyProject && chapterAddMode === 'weekly'
                ? 'Add Weekly Chapter & Files'
                : 'New Chapters'
        }
        description={
          activeTab === 'art'
            ? 'Add multiple Art chapters from a zip file.'
            : activeTab === 'design' || activeTab === 'cover'
              ? `Upload a file into the ${activeTab === 'cover' ? 'Cover' : 'Design'} track.`
              : isWeeklyProject && chapterAddMode === 'weekly'
                ? 'Create or append to a weekly chapter (e.g. 02-Nov-26) with a weekly due date and multiple DOCX files — no planning schedule required.'
                : 'Add multiple chapters at once from a zip file.'
        }
        footer={usingChapterPath ? undefined : (
          <div className="flex gap-3 justify-end">
            <button
              onClick={() => setIsAddChapterOpen(false)}
              disabled={addingChapter}
              className="px-4 py-2 text-sm font-medium text-text bg-background border border-border rounded-lg hover:bg-surface transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              onClick={handleCreateChapter}
              disabled={
                addingChapter ||
                (activeTab === 'manuscript' && isWeeklyProject && chapterAddMode === 'weekly'
                  ? !weeklyLabel.trim() || (!activeWorkflowName && !selectedTrackWf && !(weeklyCategory === 'Manuscript' && batchMaFirst && maStage))
                  : !newChapterFile ||
                    (activeTab === 'design' && !designChapters[0] && !activeWorkflowName && !selectedTrackWf) ||
                    (activeTab === 'cover' && !coverChapters[0] && !activeWorkflowName && !selectedTrackWf) ||
                    ((activeTab === 'manuscript' || activeTab === 'art') && !activeWorkflowName && !selectedTrackWf && !(batchMaFirst && maStage)))
              }
              className="px-4 py-2 text-sm font-medium text-white bg-primary rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center gap-2"
            >
              {addingChapter && <Spinner size="sm" />}
              {addingChapter
                ? 'Saving…'
                : activeTab === 'design' || activeTab === 'cover'
                  ? 'Upload File'
                  : isWeeklyProject && chapterAddMode === 'weekly'
                    ? `Save Week (${weeklyFiles.length} file${weeklyFiles.length === 1 ? '' : 's'})`
                    : 'Create Chapters'}
            </button>
          </div>
        )}
      >
        <div className="space-y-4">
          {activeTab === 'manuscript' && isWeeklyProject && (
            <div className="inline-flex rounded-lg border border-border bg-surface p-0.5">
              <button
                type="button"
                onClick={() => { setChapterAddMode('weekly'); setAddChapterError(null) }}
                className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${chapterAddMode === 'weekly' ? 'bg-primary text-white' : 'text-muted hover:text-text'}`}
              >
                Weekly Batch (Multi-DOCX)
              </button>
              <button
                type="button"
                onClick={() => { setChapterAddMode('zip'); setAddChapterError(null) }}
                className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${chapterAddMode === 'zip' ? 'bg-primary text-white' : 'text-muted hover:text-text'}`}
              >
                Chapters (.zip)
              </button>
            </div>
          )}

          {(activeTab === 'design' || activeTab === 'cover') && (
            <div>
              <label className="block text-xs font-medium text-muted mb-1">Category</label>
              <select
                value={newChapterCategory}
                onChange={e => setNewChapterCategory(e.target.value)}
                disabled={addingChapter}
                className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 disabled:opacity-60"
              >
                {(activeTab === 'cover' ? COVER_UPLOAD_CATEGORIES : DESIGN_UPLOAD_CATEGORIES).map(cat => (
                  <option key={cat.key} value={cat.key}>{cat.label}</option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-text mb-1">
              {activeTab === 'manuscript' ? 'Manuscript Track Workflow' : activeTab === 'art' ? 'Art Track Workflow' : activeTab === 'sample' ? 'Sample Track Workflow' : activeTab === 'cover' ? 'Cover Track Workflow' : 'Design Track Workflow'}
            </label>
            {activeWorkflowName ? (
              <div className="w-full text-sm bg-surface border border-border rounded-lg px-3 py-2 text-text font-semibold flex items-center justify-between">
                <span>{activeWorkflowName}</span>
                <span className="text-[10px] bg-emerald-50 text-emerald-700 border border-emerald-200 px-2 py-0.5 rounded font-semibold uppercase tracking-wider">
                  🔒 Locked
                </span>
              </div>
            ) : (
              <select
                value={selectedTrackWf}
                onChange={e => setSelectedTrackWf(e.target.value)}
                disabled={addingChapter}
                className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 disabled:opacity-60 font-medium"
              >
                <option value="">-- Select Workflow --</option>
                {newChapterWorkflowOptions.map(name => (
                  <option key={name} value={name}>{name}</option>
                ))}
              </select>
            )}
            {!activeWorkflowName && activeTab === 'sample' && newChapterWorkflowOptions.length === 0 && (
              <p className="text-[11px] text-amber-700 mt-1">
                This client has no sample workflow yet. Create one in Settings › Workflow Management with Track = Sample.
              </p>
            )}
            <p className="text-[11px] text-muted mt-1">
              This workflow is locked and assigned to all newly uploaded {activeTab === 'manuscript' ? 'manuscript' : activeTab === 'art' ? 'art' : activeTab === 'sample' ? 'sample' : 'design'} chapters.
            </p>
          </div>

          {!(activeTab === 'manuscript' && isWeeklyProject && chapterAddMode === 'weekly') && (
            <div>
              <label className="block text-xs font-semibold text-text mb-1">Files</label>
              <div className="inline-flex rounded-lg border border-border overflow-hidden" role="group" aria-label="Files source">
                {(['upload', 'path'] as const).map(m => (
                  <button
                    key={m}
                    type="button"
                    disabled={addingChapter}
                    onClick={() => { setChapterSource(m); setAddChapterError(null) }}
                    className={`px-3 py-1.5 text-xs font-medium ${chapterSource === m ? 'bg-primary text-white' : 'bg-card text-text hover:bg-surface'}`}
                  >
                    {m === 'upload' ? '⬆ Upload' : '🔗 Give path'}
                  </button>
                ))}
              </div>
            </div>
          )}

          {usingChapterPath ? (
            <NewChaptersByPath
              key={activeTab}
              projectId={id}
              track={activeTab as PathTrack}
              workflowName={selectedTrackWf || activeWorkflowName || undefined}
              nextBatchNo={projectInputBatches.reduce((m, b) => Math.max(m, b.batch_no), 0) + 1}
              defaultDue={batchMaDue}
              onCancel={() => setIsAddChapterOpen(false)}
              onDone={({ track }) => {
                setIsAddChapterOpen(false)
                if (track === 'manuscript') {
                  void reloadProjectSnapshot()
                  return
                }
                navigate(`${clientId ? `/clients/${clientId}` : ''}/projects/${id}/planning?track=${track}`)
              }}
            />
          ) : activeTab === 'manuscript' && isWeeklyProject && chapterAddMode === 'weekly' ? (
            <>
              <div>
                <label className="block text-xs font-medium text-muted mb-1">Upload Type</label>
                <div className="inline-flex rounded-lg border border-border bg-surface p-0.5">
                  <button
                    type="button"
                    disabled={addingChapter}
                    onClick={() => setWeeklyCategory('Manuscript')}
                    className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${weeklyCategory === 'Manuscript' ? 'bg-primary text-white' : 'text-muted hover:text-text'}`}
                  >
                    Input Files (Manuscript)
                  </button>
                  <button
                    type="button"
                    disabled={addingChapter}
                    onClick={() => setWeeklyCategory('Misc')}
                    className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${weeklyCategory === 'Misc' ? 'bg-teal-600 text-white' : 'text-muted hover:text-text'}`}
                  >
                    Final Edited Files (Delivery)
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-muted mb-1">Received / Week Date (Monday)</label>
                  <input
                    type="date"
                    value={weeklyDateInput}
                    onChange={e => {
                      const val = e.target.value
                      setWeeklyDateInput(val)
                      const fmt = formatWeeklyLabelFromIso(val)
                      if (fmt) setWeeklyLabel(fmt)
                      if (val) setWeeklyDueDate(addDaysIso(val, 4))
                    }}
                    disabled={addingChapter}
                    className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-muted mb-1">Week Chapter Name <span className="text-danger">*</span></label>
                  <input
                    type="text"
                    value={weeklyLabel}
                    onChange={e => setWeeklyLabel(e.target.value)}
                    placeholder="e.g. 02-Nov-26"
                    disabled={addingChapter}
                    className="w-full text-sm font-mono bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-muted mb-1">Copyediting / LE Schedule Due Date</label>
                  <input
                    type="date"
                    value={weeklyDueDate}
                    onChange={e => setWeeklyDueDate(e.target.value)}
                    disabled={addingChapter}
                    className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-muted mb-1">Initial Assignee (Optional)</label>
                  <select
                    value={weeklyAssignee}
                    onChange={e => setWeeklyAssignee(e.target.value)}
                    disabled={addingChapter}
                    className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40"
                  >
                    <option value="">Yet to Assign (Leave Unassigned)</option>
                    {users.filter(u => isRoleAllowedForStage(u.role || '', orderedStages[0]?.stage_name, stageRolesMap)).map(u => (
                      <option key={u.user_name} value={u.user_name}>
                        {getUserDisplayName(u.user_name, users)}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="block text-xs font-medium text-muted">
                    {weeklyCategory === 'Misc'
                      ? 'Final Edited DOCX Files → Edited Files folder (or ZIP)'
                      : 'Input DOCX Files → Inputs folder (10–15 articles expected)'}
                  </label>
                  {weeklyFiles.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setWeeklyFiles([])}
                      className="text-[11px] text-primary hover:underline"
                    >
                      Clear ({weeklyFiles.length})
                    </button>
                  )}
                </div>
                <UploadZone
                  accept=".docx,.zip"
                  multiple
                  onFiles={files => setWeeklyFiles(prev => [...prev, ...files])}
                  isUploading={addingChapter}
                  label={
                    weeklyFiles.length > 0
                      ? `${weeklyFiles.length} article file(s) staged → ${weeklyCategory === 'Misc' ? 'Edited Files' : 'Inputs'} folder`
                      : weeklyCategory === 'Misc'
                        ? 'Drag & drop final edited .docx files (or .zip) → uploads to Edited Files folder'
                        : 'Drag & drop 10–15 .docx input files (or .zip) → uploads to Inputs folder'
                  }
                />
                {weeklyFiles.length > 0 && (
                  <div className="mt-2 max-h-28 overflow-y-auto border border-border rounded-lg divide-y divide-border text-xs">
                    {weeklyFiles.map((f, idx) => (
                      <div key={`${f.name}-${idx}`} className="flex items-center justify-between px-2.5 py-1">
                        <span className="truncate font-mono">{f.name}</span>
                        <span className="text-muted ml-2 flex-shrink-0">{Math.max(1, Math.round(f.size / 1024))} KB</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {weeklyCategory === 'Manuscript' && (
                <div className="space-y-2 pt-1">
                  {maStage && (
                    <div className="rounded-lg border border-border bg-surface p-2.5 space-y-2">
                      <label className="flex items-center gap-2 text-xs font-medium text-text cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={batchMaFirst}
                          onChange={e => setBatchMaFirst(e.target.checked)}
                          disabled={addingChapter}
                          className="h-4 w-4 rounded border-border text-primary"
                        />
                        Send this batch to Manuscript Analysis first
                      </label>
                      {batchMaFirst && (
                        <p className="text-[11px] text-muted" data-testid="ma-due-fixed">
                          Manuscript Analysis due: <span className="font-semibold text-text">2 working days</span> <span className="text-muted">(fixed)</span>
                        </p>
                      )}
                    </div>
                  )}
                  <label className="flex items-center gap-2 text-xs text-text cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={weeklySendApprovalMail}
                      onChange={e => setWeeklySendApprovalMail(e.target.checked)}
                      disabled={addingChapter}
                      className="h-4 w-4 rounded border-border text-primary"
                    />
                    Email the team (New chapter batch)
                  </label>
                </div>
              )}
            </>
          ) : (
            <>
              <div>
                <label className="block text-xs font-medium text-muted mb-1">
                  {activeTab === 'art' ? 'Art files (.zip)' : activeTab === 'design' ? 'Design file (single or .zip)' : 'Chapters (.zip)'}
                </label>
                <UploadZone
                  accept={
                    (activeTab === 'art' || activeTab === 'manuscript')
                      ? '.zip'
                      : activeTab === 'design'
                        ? '.zip,.png,.jpg,.jpeg,.gif,.tiff,.webp,.bmp,.pdf,.docx,.doc,.xlsx,.xls,.txt,.indb,.indd'
                        : '.docx'
                  }
                  onFiles={files => setNewChapterFile(files[0] ?? null)}
                  isUploading={addingChapter}
                  label={newChapterFile ? newChapterFile.name : undefined}
                />
              </div>

              {(activeTab === 'manuscript' || activeTab === 'art') && maStage && (
                <div className="rounded-lg border border-border bg-surface p-3 space-y-2">
                  <label className="flex items-start gap-2.5 cursor-pointer select-none">
                    <input
                      id="batch-ma-first-checkbox"
                      type="checkbox"
                      checked={batchMaFirst}
                      onChange={e => setBatchMaFirst(e.target.checked)}
                      disabled={addingChapter}
                      className="mt-0.5 h-4 w-4 rounded border-border text-primary focus:ring-primary/40 cursor-pointer"
                    />
                    <span className="text-xs">
                      <span className="font-semibold text-text block">
                        Send this batch to Manuscript Analysis first
                      </span>
                      <span className="text-[11px] text-muted block mt-0.5">
                        Creates an Inputs batch for MA before planning the new chapters (reuses chosen workflows).
                      </span>
                    </span>
                  </label>
                  {batchMaFirst && (
                    <p className="pl-6 text-[11px] text-muted" data-testid="ma-due-fixed">
                      Manuscript Analysis due: <span className="font-semibold text-text">2 working days</span> <span className="text-muted">(fixed)</span>
                    </p>
                  )}
                </div>
              )}

              {(activeTab === 'manuscript' || activeTab === 'art') && (
                <div className="flex items-start gap-2.5 p-3 rounded-lg bg-surface border border-border">
                  <input
                    id="allow-revision-checkbox"
                    type="checkbox"
                    checked={allowRevision}
                    onChange={e => setAllowRevision(e.target.checked)}
                    disabled={addingChapter}
                    className="mt-0.5 h-4 w-4 rounded border-border text-primary focus:ring-primary/40 cursor-pointer"
                  />
                  <label htmlFor="allow-revision-checkbox" className="text-xs cursor-pointer select-none">
                    <span className="font-semibold text-text block">
                      Upload as new revision if chapter already exists
                    </span>
                    <span className="text-[11px] text-muted block mt-0.5">
                      Backs up existing chapter files (e.g. <code>_old_v1</code>), resets chapter to starting stage for planning approval, and increments revision count.
                    </span>
                  </label>
                </div>
              )}

              {activeTab === 'art' && (
                <ArtPlanEmailOption
                  projectCode={project?.code || project?.project_code || ''}
                  workflow={selectedTrackWf || activeWorkflowName || undefined}
                  checked={artSendEmail}
                  onChange={setArtSendEmail}
                  disabled={addingChapter}
                />
              )}
            </>
          )}

          {addChapterError && (
            <p className="text-xs text-danger flex items-center gap-1.5">
              <AlertCircle size={12} /> {addChapterError}
            </p>
          )}
        </div>
      </Modal>

      {/* Combine Book Modal */}
      <Modal
        isOpen={combineConfirmOpen}
        onClose={() => { if (!combining) setCombineConfirmOpen(false) }}
        title="Combine Project Book"
        description="Select which chapters' Final delivery files to merge. Their XML and ePUB files will be combined into a single book XML and ePUB, uploaded to a new 'Final files' chapter folder."
        footer={
          <div className="flex gap-3 justify-end items-center">
            <button
              onClick={() => setCombineConfirmOpen(false)}
              disabled={combining}
              className="text-xs font-semibold px-4 py-2.5 rounded-lg border border-border hover:bg-hover text-text transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              onClick={handleCombineBook}
              disabled={combining || loadingFinalDeliveryFiles || combineSelectedChapterIds.size === 0}
              className="text-xs font-semibold px-4 py-2.5 rounded-lg bg-teal-600 hover:bg-teal-700 text-white transition-colors flex items-center gap-1.5 disabled:opacity-50"
            >
              {combining && <Spinner size="sm" />}
              {combining ? 'Combining Book...' : 'Start Combine Process'}
            </button>
          </div>
        }
      >
        <div className="py-4 text-xs text-muted flex flex-col gap-3">
          {loadingFinalDeliveryFiles ? (
            <div className="flex items-center justify-center py-8">
              <Spinner size="sm" />
            </div>
          ) : combineChapterGroups.length === 0 ? (
            <p className="text-center text-muted py-6">
              No Final delivery XML/ePUB files found in any chapter.
            </p>
          ) : (
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="text-xs font-medium text-muted">
                  Chapters ({combineSelectedChapterIds.size}/{combineChapterGroups.length} selected)
                </label>
                <div className="flex items-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => setCombineSelectedChapterIds(new Set())}
                    className="text-[11px] text-primary hover:underline font-medium transition-colors"
                  >
                    Deselect all
                  </button>
                  <span className="text-border">|</span>
                  <button
                    type="button"
                    onClick={() => setCombineSelectedChapterIds(new Set(combineChapterGroups.map(c => c.chapter_id)))}
                    className="text-[11px] text-primary hover:underline font-medium transition-colors"
                  >
                    Select all
                  </button>
                </div>
              </div>

              <div className="max-h-64 overflow-y-auto border border-border rounded-lg divide-y divide-border">
                {combineChapterGroups.map(ch => {
                  const isSelected = combineSelectedChapterIds.has(ch.chapter_id)
                  return (
                    <label
                      key={ch.chapter_id}
                      className={`flex items-start gap-3 px-3 py-2 hover:bg-surface transition-colors cursor-pointer select-none ${isSelected ? 'bg-amber-50/20' : ''
                        }`}
                    >
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={() => {
                          setCombineSelectedChapterIds(prev => {
                            const next = new Set(prev)
                            if (next.has(ch.chapter_id)) {
                              next.delete(ch.chapter_id)
                            } else {
                              next.add(ch.chapter_id)
                            }
                            return next
                          })
                        }}
                        className="mt-0.5 rounded border-border text-primary focus:ring-primary/40 cursor-pointer"
                      />
                      <div className="flex flex-col gap-1 min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-primary text-xs uppercase flex-shrink-0">
                            Ch {ch.chapter_number.padStart(2, '0')}
                          </span>
                          <span className="truncate text-text font-medium">
                            {ch.chapter_title || `Chapter ${ch.chapter_number}`}
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5 flex-wrap">
                          {ch.files.map(f => (
                            <code
                              key={f.id}
                              className={`text-[10px] px-1.5 py-0.5 rounded border font-mono ${f.extension === '.xml'
                                ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-800'
                                : 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-900/20 dark:text-blue-400 dark:border-blue-800'
                                }`}
                            >
                              {f.filename}
                            </code>
                          ))}
                        </div>
                      </div>
                    </label>
                  )
                })}
              </div>
            </div>
          )}

        </div>
      </Modal>

      {/* Delete Chapter Confirmation Modal */}
      <Modal
        isOpen={chapterToDelete !== null}
        onClose={() => { if (!deletingChapter) setChapterToDelete(null) }}
        onConfirm={handleDeleteChapter}
        title="Delete Chapter"
        description={`Are you sure you want to delete chapter "${chapterToDelete?.chapters}"? All associated files, pipeline artifacts, and workflow records will be permanently removed.`}
        confirmLabel={deletingChapter ? "Deleting..." : "Delete"}
        loading={deletingChapter}
      />

      {/* Weekly Batch Dispatch Email Modal */}
      <Modal
        isOpen={dispatchChapter !== null}
        onClose={() => { if (!sendingDispatch) setDispatchChapter(null) }}
        title={`Dispatch Weekly Batch — ${dispatchChapter?.chapters ?? ''}`}
        description="Review recipients and final edited deliverables, then trigger the delivery dispatch email."
        size="lg"
        footer={
          <div className="flex gap-3 justify-end">
            <button
              type="button"
              onClick={() => setDispatchChapter(null)}
              disabled={sendingDispatch}
              className="px-4 py-2 text-sm font-medium text-text bg-background border border-border rounded-lg hover:bg-surface transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleSendDispatch}
              disabled={sendingDispatch || loadingDispatchPreview || !dispatchTo.trim()}
              className="px-4 py-2 text-sm font-medium text-white bg-primary rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50 inline-flex items-center gap-2"
            >
              {sendingDispatch && <Spinner size="sm" />}
              <Mail size={14} />
              {sendingDispatch ? 'Sending…' : dispatchMarkCompleted ? 'Send Dispatch & Complete' : 'Send Dispatch Email'}
            </button>
          </div>
        }
      >
        {loadingDispatchPreview ? (
          <div className="py-10 flex items-center justify-center"><Spinner size="md" /></div>
        ) : (
          <div className="space-y-3 text-sm">
            <div>
              <label className="block text-xs font-medium text-muted mb-1">To (comma-separated) <span className="text-danger">*</span></label>
              <input
                type="text"
                value={dispatchTo}
                onChange={e => setDispatchTo(e.target.value)}
                placeholder="client@example.com, pm@example.com"
                className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-muted mb-1">CC (comma-separated)</label>
              <input
                type="text"
                value={dispatchCc}
                onChange={e => setDispatchCc(e.target.value)}
                placeholder="lead@example.com"
                className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-muted mb-1">Subject</label>
              <input
                type="text"
                value={dispatchSubject}
                onChange={e => setDispatchSubject(e.target.value)}
                className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-muted mb-1">
                Final Edited Deliverables ({dispatchEditedFiles.length})
              </label>
              {dispatchEditedFiles.length > 0 ? (
                <div className="max-h-28 overflow-y-auto border border-border rounded-lg p-2 bg-surface text-xs font-mono space-y-0.5">
                  {dispatchEditedFiles.map(f => <div key={f}>{f}</div>)}
                </div>
              ) : (
                <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                  No Final Edited files uploaded yet (found {dispatchInputFiles.length} input manuscript file{dispatchInputFiles.length === 1 ? '' : 's'}). You can upload edited files first or still dispatch now.
                </p>
              )}
            </div>
            <div>
              <label className="block text-xs font-medium text-muted mb-1">Dispatch Notes</label>
              <textarea
                rows={2}
                value={dispatchNotes}
                onChange={e => setDispatchNotes(e.target.value)}
                placeholder="Optional delivery notes or summary..."
                className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40"
              />
            </div>
            <label className="flex items-center gap-2 text-xs text-text cursor-pointer select-none pt-1">
              <input
                type="checkbox"
                checked={dispatchMarkCompleted}
                onChange={e => setDispatchMarkCompleted(e.target.checked)}
                className="h-4 w-4 rounded border-border text-primary"
              />
              Mark weekly batch as Completed upon dispatch
            </label>
          </div>
        )}
      </Modal>


      {/* Bulk Download & Bulk Upload Modals */}
      {project && (
        <>
          <BulkDownloadModal
            isOpen={bulkDownloadOpen}
            onClose={() => setBulkDownloadOpen(false)}
            projectId={project.id}
            chapters={chapters}
            initialTrack={activeTab === 'art' ? 'art' : 'manuscript'}
          />
          <ProjectBulkUploadModal
            isOpen={bulkUploadOpen}
            onClose={() => setBulkUploadOpen(false)}
            projectId={project.id}
            chapters={writableChapters}
            initialTrack={activeTab === 'art' ? 'art' : 'manuscript'}
          />
        </>
      )}

      {/* HOLD dialogs */}
      {project && holdDialog?.kind === 'chapters' && (
        <HoldChaptersDialog projectId={project.id} chapters={holdDialog.chapters} onClose={() => setHoldDialog(null)} onDone={afterHoldChange} />
      )}
      {project && holdDialog?.kind === 'project' && (
        <HoldProjectDialog projectId={project.id} code={project.code || project.project_code || `#${project.id}`} onClose={() => setHoldDialog(null)} onDone={afterHoldChange} />
      )}

    </div>
  )
}
