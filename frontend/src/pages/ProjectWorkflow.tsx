import { useState, useEffect, useMemo, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useParams, useNavigate, useLocation } from 'react-router-dom'
import {
  ArrowLeft, ChevronRight,
  Calendar, Clock, Zap, BookOpen, AlertCircle, CheckCircle2, AlertTriangle,
  RotateCcw, Layers, User, BookMarked, Info, Edit2, Plus, Bookmark, Mail, Send, Truck, Search, Trash2,
  Download, Upload
} from 'lucide-react'
import { ViewSwitcher } from '@/components/ui/ViewSwitcher'
import { useViewMode } from '@/hooks/useViewMode'
import { projectsApi } from '@/api/projects'
import type { Project } from '@/api/projects'
import { chaptersApi } from '@/api/chapters'
import type { Chapter, BulkTransitionConfigResponse } from '@/api/chapters'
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
import { useStylesheetsQuery } from '@/features/stylesheets/useStylesheetsQuery'
import { ProjectInfoModal } from './ProjectInfoModal'
import { ProjectBookMapModal } from './ProjectBookMapModal'
import { Modal } from '@/components/ui/Modal'
import { UploadZone } from '@/components/ui/UploadZone'
import { getApiErrorMessage } from '@/api/client'
import { uploadChapterFiles } from '@/api/files'
import { useRBAC } from '@/hooks/useRBAC'
import { ROLE_PERMISSIONS } from '@/config/rbacConfig'
import { BulkDownloadModal } from '@/features/projects/bulk/BulkDownloadModal'
import { ProjectBulkUploadModal } from '@/features/projects/bulk/ProjectBulkUploadModal'

interface FinalDeliveryFile {
  id: number
  chapter_id: number
  chapter_number: string
  chapter_title: string | null
  filename: string
  extension: string
}

// ── Helpers ────────────────────────────────────────────────────────────────────

function sortChapters(a: { chapters: string }, b: { chapters: string }) {
  function getOrderValue(ch: string) {
    if (ch === 'FM') return { type: 1, val: 0, str: '' }
    if (/^\d+$/.test(ch)) return { type: 2, val: parseInt(ch, 10), str: '' }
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

function formatDate(d: string | null | undefined): string {
  if (!d) return '—'
  return new Date(d).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
}

function statusMeta(status: string): { cls: string; label: string } {
  switch (status) {
    case 'complete': return { cls: 'bg-emerald-50 text-emerald-700 border border-emerald-200', label: 'Complete' }
    case 'In-progress': return { cls: 'bg-amber-50  text-amber-700  border border-amber-200', label: 'In Progress' }
    case 'Hold': return { cls: 'bg-slate-50  text-slate-600  border border-slate-200', label: 'Hold' }
    case 'In-query': return { cls: 'bg-blue-50   text-blue-700   border border-blue-200', label: 'In-query' }
    default: return { cls: 'bg-gray-50   text-gray-600   border border-gray-200', label: status }
  }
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
  if (normalizeRole(userRole) === 'admin') return true // Admin role: every stage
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

function AssigneeSelect({ value, users, onChange, disabled, widthCls = 'w-28', className, onClick, updating, stageName, stageRolesMap }: {
  value: string | null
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

  const currentDisplay = getUserDisplayName(value, users)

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

function StageSelectDropdown({
  value,
  onChange,
  stages,
  placeholder = 'Select stage...'
}: {
  value: string
  onChange: (val: string) => void
  stages: string[]
  placeholder?: string
}) {
  const [isOpen, setIsOpen] = useState(false)
  const popoverRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function onClickOutside(e: MouseEvent) {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setIsOpen(false)
      }
    }
    if (isOpen) document.addEventListener('mousedown', onClickOutside)
    return () => document.removeEventListener('mousedown', onClickOutside)
  }, [isOpen])

  const currentDisplay = value || placeholder

  return (
    <div className="relative flex items-center" ref={popoverRef}>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation()
          setIsOpen(prev => !prev)
        }}
        className={`flex items-center justify-between min-w-[140px] text-xs bg-card border rounded-lg pl-3 pr-8 py-1.5 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 transition-colors ${isOpen ? 'border-primary ring-1 ring-primary/40' : 'border-border'} cursor-pointer shadow-sm hover:shadow-md`}
        title={currentDisplay}
      >
        <span className="flex items-center flex-1 min-w-0 overflow-hidden">
          <span className="truncate leading-tight block w-full text-left">{currentDisplay}</span>
        </span>
        <span className="pointer-events-none absolute right-2.5 text-muted transition-transform duration-200 flex-shrink-0" style={{ transform: isOpen ? 'rotate(180deg)' : 'none' }}>▾</span>
      </button>

      {isOpen && (
        <div className="absolute top-[calc(100%+8px)] left-0 min-w-[180px] bg-card border border-border shadow-[0_12px_40px_-8px_rgba(0,0,0,0.15)] rounded-xl py-1.5 z-[100] max-h-64 flex flex-col backdrop-blur-3xl ring-1 ring-black/5 animate-in fade-in slide-in-from-top-2 duration-200">
          <div className="px-1.5 pb-1 mb-1 border-b border-border/50 shrink-0">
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
              <span className="group-hover:translate-x-0.5 transition-transform duration-200">{placeholder}</span>
            </button>
          </div>

          <div className="px-1.5 flex flex-col gap-0.5 overflow-y-auto">
            {stages.map(s => {
              const isSelected = value === s
              return (
                <button
                  key={s}
                  type="button"
                  className={`w-full text-left px-2.5 py-1.5 text-[11px] transition-all rounded-md flex items-center gap-2 group ${isSelected
                    ? 'bg-primary/10 text-primary font-medium'
                    : 'text-foreground hover:bg-muted/40'
                    }`}
                  onClick={(e) => {
                    e.stopPropagation()
                    setIsOpen(false)
                    if (value !== s) onChange(s)
                  }}
                >
                  <div className={`w-4 h-4 rounded flex items-center justify-center shrink-0 transition-colors ${isSelected ? 'text-primary' : 'text-transparent'
                    }`}>
                    {isSelected && <CheckCircle2 size={12} strokeWidth={3} />}
                    {!isSelected && <Layers size={12} strokeWidth={2} className="opacity-0 group-hover:opacity-40 text-muted-foreground transition-opacity" />}
                  </div>
                  <span className={`truncate transition-transform duration-200 ${!isSelected && 'group-hover:translate-x-0.5'}`}>{s}</span>
                </button>
              )
            })}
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
}

function ChapterCard({ chapter, users, plannedDueDates, stageRolesMap, stageDetails, onAssigneeChange, onViewDetails, onOpenDelaySummary, onDelete, canDelete }: ChapterCardProps) {
  const [updating, setUpdating] = useState(false)

  const status = statusMeta(chapter.status)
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
    <div className={`bg-card rounded-xl border border-border shadow-sm flex flex-col transition-shadow hover:shadow-md ${cardBorderCls(chapter, plannedDueDates)}`}>

      {/* Header */}
      <div className="px-4 pt-3.5 pb-2.5">
        <div className="flex items-start justify-between gap-2 mb-1">
          <div className="min-w-0 cursor-pointer" onClick={() => onViewDetails(chapter)}>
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
          </div>
          <div className="flex flex-col items-end gap-1 flex-shrink-0">
            <div className="flex items-center gap-1.5">
              {chapter.stage_name && (
                <span className="px-2 py-0.5 rounded-md text-[10px] font-semibold bg-primary/10 text-primary">
                  {chapter.stage_name}
                </span>
              )}
              <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${status.cls}`}>{status.label}</span>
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

      {/* Fields */}
      <div className="px-4 pb-3 space-y-1.5 text-xs flex-1">

        {/* Assignee + Due date row */}
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <User size={11} className="text-muted flex-shrink-0" />
            <AssigneeSelect value={chapter.current_assignee_name} users={users} onChange={handleAssignee} disabled={updating} updating={updating} stageName={chapter.stage_name} stageRolesMap={stageRolesMap} />
          </div>
          <div className="flex items-center gap-1 flex-shrink-0">
            <Calendar size={11} className={delayed ? 'text-red-500' : 'text-muted'} />
            <span className={`text-[11px] ${delayed ? 'text-red-600 font-semibold' : 'text-text'}`}>
              {formatDate(effectiveDue)}
            </span>
          </div>
        </div>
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

  const { roles, viewer, canAccess } = useRBAC()
  const showBatchButtons = roles.some(role => {
    const r = role.toLowerCase()
    return r === 'admin' || r === 'xml operator' || r === 'xml manager' || isPrivilegedRole(role)
  })

  const [bulkDownloadOpen, setBulkDownloadOpen] = useState(false)
  const [bulkUploadOpen, setBulkUploadOpen] = useState(false)

  const [project, setProject] = useState<Project | null>(null)
  const [chapters, setChapters] = useState<Chapter[]>([])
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
  const [activeTab, setActiveTab] = useState<'manuscript' | 'art' | 'design'>('manuscript')

  const [isInfoOpen, setIsInfoOpen] = useState(false)
  const [isEditOpen, setIsEditOpen] = useState(false)
  const [isBookMapOpen, setIsBookMapOpen] = useState(false)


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

  const [bulkStage, setBulkStage] = useState('')
  const [bulkAssignee, setBulkAssignee] = useState('')
  const [bulkAssigning, setBulkAssigning] = useState(false)
  const [batchProcessing, setBatchProcessing] = useState(false)
  const [bulkAssignModalOpen, setBulkAssignModalOpen] = useState(false)
  const [selectedBulkChapterIds, setSelectedBulkChapterIds] = useState<Set<number>>(new Set())

  // Group Proceed state
  const [groupProceedStage, setGroupProceedStage] = useState('')
  const [groupProceedModalOpen, setGroupProceedModalOpen] = useState(false)
  const [selectedGroupProceedChapterIds, setSelectedGroupProceedChapterIds] = useState<Set<number>>(new Set())
  const [groupProceedConfig, setGroupProceedConfig] = useState<BulkTransitionConfigResponse | null>(null)
  const [loadingGroupProceedConfig, setLoadingGroupProceedConfig] = useState(false)
  const [executingGroupProceed, setExecutingGroupProceed] = useState(false)
  const [sendEmailToggle, setSendEmailToggle] = useState(true)
  const [groupShipmentNotes, setGroupShipmentNotes] = useState('')
  const [showEmailDetails, setShowEmailDetails] = useState(true)
  const [groupEmailTo, setGroupEmailTo] = useState<string[]>([])
  const [groupEmailCc, setGroupEmailCc] = useState<string[]>([])
  const [groupEmailSubject, setGroupEmailSubject] = useState('')
  const [groupEmailBody, setGroupEmailBody] = useState('')
  const [missingOwnerWarningOpen, setMissingOwnerWarningOpen] = useState(false)

  const [batchModalType, setBatchModalType] = useState<'word_to_xml' | 'word_to_indesign' | 'style_validation' | 'structuring' | 'xml_to_indesign' | 'indesign_to_xml' | null>(null)
  const [batchSelectedChapterIds, setBatchSelectedChapterIds] = useState<Set<number>>(new Set())
  const [batchTemplateId, setBatchTemplateId] = useState<number | ''>('')

  // Chapter Deletion state
  const [chapterToDelete, setChapterToDelete] = useState<Chapter | null>(null)
  const [deletingChapter, setDeletingChapter] = useState(false)

  useEffect(() => {
    if (!groupProceedModalOpen || !groupProceedStage || selectedGroupProceedChapterIds.size === 0) {
      setGroupProceedConfig(null)
      return
    }
    setLoadingGroupProceedConfig(true)
    chaptersApi.getBulkTransitionConfig({
      stage_name: groupProceedStage,
      chapter_ids: Array.from(selectedGroupProceedChapterIds),
    })
      .then(config => {
        setGroupProceedConfig(config)
        setGroupEmailTo(config.to || [])
        setGroupEmailCc(config.cc || [])
        setGroupEmailSubject(config.subject || '')
        setGroupEmailBody(config.body || '')
      })
      .catch(() => toast.error('Failed to load stage transition configuration'))
      .finally(() => setLoadingGroupProceedConfig(false))
  }, [groupProceedModalOpen, groupProceedStage, selectedGroupProceedChapterIds])

  useEffect(() => {
    if ((batchModalType === 'xml_to_indesign' || batchModalType === 'word_to_indesign') && !batchTemplateId) {
      const templates = templatesQuery.data ?? []
      if (templates.length > 0) {
        setBatchTemplateId(templates[0].id)
      }
    }
  }, [batchModalType, templatesQuery.data, batchTemplateId])

  const [isAddChapterOpen, setIsAddChapterOpen] = useState(false)
  const [newChapterNumber, setNewChapterNumber] = useState('')
  const [newChapterFile, setNewChapterFile] = useState<File | null>(null)
  const [addingChapter, setAddingChapter] = useState(false)
  const [addChapterError, setAddChapterError] = useState<string | null>(null)
  const [selectedTrackWf, setSelectedTrackWf] = useState('')
  const [allWorkflowNames, setAllWorkflowNames] = useState<string[]>([])
  const [newChapterCategory, setNewChapterCategory] = useState('indesign')
  const [allowRevision, setAllowRevision] = useState(true)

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

        // Fetch all system workflows to allow track workflow selection
        const allSystemWfs = await workflowsApi.getAllStages().catch(() => [] as WorkflowStage[])
        const allWfNames = Array.from(new Set((allSystemWfs || []).map(s => s?.workflow_name).filter(Boolean)))
        setAllWorkflowNames(allWfNames)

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

        const sorted = [...details].sort(
          (a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime()
        )
        const dueDateMap = new Map<string, StageInfo>()
        for (const d of sorted) {
          if (!d.planned_end_date) continue
          const key = `${d.chapters}||${d.stage_name}`
          if (dueDateMap.has(key)) continue
          const due = d.planned_end_date.split('T')[0]
          dueDateMap.set(key, { due, sla: d.sla })
        }
        setPlannedDueDates(dueDateMap)
      })
      .catch(() => toast.error('Failed to load project'))
      .finally(() => setLoading(false))
  }, [id])

  // Partition chapters into Design, Manuscripts, and Art tracks
  const designChapters = useMemo(() => chapters
    .filter(c => c.chapters === 'Design')
    .sort(sortChapters), [chapters])
  const manuscriptChapters = useMemo(() => chapters
    .filter(c => c.chapters !== 'Design' && c.chapters.trim().toLowerCase() !== 'ce support' && !c.chapters.toLowerCase().includes('art'))
    .sort(sortChapters), [chapters])
  const artChapters = useMemo(() => chapters
    .filter(c => c.chapters.toLowerCase().includes('art'))
    .sort(sortChapters), [chapters])

  // Check if project has a complete book manuscript (00)
  const isBookProject = useMemo(() => manuscriptChapters.some(c => c.chapters === '00'), [manuscriptChapters])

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
    if (activeTab === 'art') return artChapters
    return manuscriptChapters
  }, [activeTab, designChapters, artChapters, manuscriptChapters])

  // Get active workflow and stages based on the selected tab
  const activeWorkflowName = useMemo(() => {
    const trackWorkflows = ((project?.file_details as Record<string, unknown> | null)?.track_workflows as Record<string, string> | undefined) || {}
    if (activeTab === 'design') {
      return designChapters[0]?.workflow || trackWorkflows.design || ''
    }
    if (activeTab === 'art') {
      return artChapters[0]?.workflow || trackWorkflows.art || ''
    }
    return manuscriptChapters[0]?.workflow || trackWorkflows.manuscript || project?.workflow_name || ''
  }, [activeTab, designChapters, artChapters, manuscriptChapters, project])

  const orderedStages = useMemo(() => {
    const rawStages = wfStagesMap[activeWorkflowName] ?? []
    const skippedMap = ((project?.file_details as Record<string, unknown> | null)?.skipped_stages as Record<string, string[]> | undefined) || {}
    const skippedList = skippedMap[activeTab] || skippedMap['manuscript'] || []
    if (!skippedList || skippedList.length === 0) return rawStages
    const skippedSet = new Set(skippedList)
    return rawStages.filter(s => !skippedSet.has(s.stage_name))
  }, [activeWorkflowName, wfStagesMap, project, activeTab])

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

  const filtered = useMemo(() => activeChapters
    .filter(ch => {
      if (filterAssignee && ch.current_assignee_name !== filterAssignee) return false
      if (filterStage && ch.stage_name !== filterStage) return false
      if (filterStatus === '__delayed__' && !isDelayed(ch, plannedDueDates)) return false
      if (filterStatus && filterStatus !== '__delayed__' && ch.status !== filterStatus) return false
      return true
    })
    .sort(sortChapters)
    , [activeChapters, filterAssignee, filterStage, filterStatus, plannedDueDates])

  // Chapters currently sitting in the stage picked for bulk assignment, ascending by chapter number
  const bulkTargets = useMemo(
    () => bulkStage
      ? activeChapters
        .filter(c => c.stage_name === bulkStage)
        .sort(sortChapters)
      : [],
    [activeChapters, bulkStage]
  )

  // Ids of chapters in the picked stage that have no assignee yet
  const unassignedBulkIds = useMemo(
    () => new Set(bulkTargets.filter(c => !c.current_assignee_name).map(c => c.id)),
    [bulkTargets]
  )

  const isOnlyUnassignedSelected = unassignedBulkIds.size > 0
    && selectedBulkChapterIds.size === unassignedBulkIds.size
    && [...selectedBulkChapterIds].every(id => unassignedBulkIds.has(id))

  // Subset of bulkTargets the user has checked off in the Group Assign modal
  const selectedBulkChapters = useMemo(
    () => bulkTargets.filter(c => selectedBulkChapterIds.has(c.id)),
    [bulkTargets, selectedBulkChapterIds]
  )

  // Helper to resolve chapters assigned to the current logged-in user in a given stage
  const getMyAssignedChapterIdsForStage = (stg: string): Set<number> => {
    if (!stg) return new Set()
    const uName = viewer?.username?.trim()
    if (!uName) return new Set()
    const myAssigned = activeChapters.filter(
      c => c.stage_name === stg &&
        c.current_assignee_name &&
        c.current_assignee_name.trim().toLowerCase() === uName.toLowerCase()
    )
    return new Set(myAssigned.map(c => c.id))
  }

  // Group Proceed targets (only chapters assigned to the currently logged-in user in the selected stage)
  const groupProceedTargets = useMemo(
    () => {
      if (!groupProceedStage) return []
      const uName = viewer?.username?.trim().toLowerCase()
      if (!uName) return []
      return activeChapters
        .filter(c =>
          c.stage_name === groupProceedStage &&
          c.current_assignee_name &&
          c.current_assignee_name.trim().toLowerCase() === uName
        )
        .sort(sortChapters)
    },
    [activeChapters, groupProceedStage, viewer?.username]
  )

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
      if (allDone && project && project.status !== 'Completed') {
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
      if (assignee && info?.sla) {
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

  async function handleBulkAssign() {
    if (!bulkStage || selectedBulkChapters.length === 0) return
    setBulkAssigning(true)
    const results = await Promise.all(
      selectedBulkChapters.map(c => handleAssigneeChange(c, bulkAssignee, { silent: true }))
    )
    setBulkAssigning(false)
    setBulkAssignModalOpen(false)
    const succeeded = results.filter(Boolean).length
    const failed = results.length - succeeded
    if (failed === 0) {
      toast.success(`Assigned ${succeeded} chapter${succeeded !== 1 ? 's' : ''} in ${bulkStage} to ${bulkAssignee ? getUserDisplayName(bulkAssignee, users) : 'Unassigned'}`)
    } else {
      toast.error(`Assigned ${succeeded}/${results.length} chapters — ${failed} failed`)
    }
    setBulkStage('')
    setBulkAssignee('')
    setSelectedBulkChapterIds(new Set())
  }

  function handleGroupProceedClick() {
    if (!groupProceedStage || selectedGroupProceedChapterIds.size === 0) return

    // If email notification is checked, check if there are valid TO recipient emails
    if (sendEmailToggle) {
      const validTo = groupEmailTo.filter(e => e && e.includes('@') && !e.includes('{') && !e.includes('}'))
      if (validTo.length === 0) {
        setMissingOwnerWarningOpen(true)
        return
      }
    }

    handleGroupProceedSubmit()
  }

  async function handleGroupProceedSubmit() {
    if (!groupProceedStage || selectedGroupProceedChapterIds.size === 0) return
    setExecutingGroupProceed(true)
    setMissingOwnerWarningOpen(false)
    try {
      const res = await chaptersApi.bulkTransitionExecute({
        stage_name: groupProceedStage,
        chapter_ids: Array.from(selectedGroupProceedChapterIds),
        send_email: sendEmailToggle,
        shipment_notes: groupShipmentNotes.trim() || undefined,
        to_emails: groupEmailTo,
        cc_emails: groupEmailCc,
        subject: groupEmailSubject,
        body: groupEmailBody,
      })
      toast.success(`Successfully transitioned ${res.transitioned_count} chapter(s) to their next stage.`)
      setGroupProceedModalOpen(false)
      // Refresh chapters list
      const refreshed = await chaptersApi.getByProject(project?.code || project?.project_code || '')
      setChapters(refreshed)
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to execute group proceed'))
    } finally {
      setExecutingGroupProceed(false)
    }
  }

  async function handleBatchProcess(processType: string) {
    if (selectedBulkChapters.length === 0 || !project) return
    setBatchProcessing(true)
    try {
      const response = await fetch(`/api/v2/projects/${project.id}/batch-jobs`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({
          process_type: processType,
          chapter_ids: selectedBulkChapters.map(c => c.id),
          mode: 'style',
          options: processType === 'structuring'
            ? {
              structuring_method: 'manual',
              tag_set: (project?.client_name && (project.client_name.toLowerCase().includes('springer') || project.client_name.toLowerCase() === 'spr')) ? 'springer' : 'lww'
            }
            : undefined
        })
      })
      const result = await response.json()
      if (response.ok && result.success) {
        let label = 'Word to XML'
        if (processType === 'style_validation') label = 'Style Validation'
        else if (processType === 'structuring') label = 'Word Structuring'
        else if (processType === 'word_to_indesign') label = 'Word to InDesign'
        else if (processType === 'xml_to_indesign') label = 'XML to InDesign'
        else if (processType === 'indesign_to_xml') label = 'InDesign to Final'
        toast.success(`Triggered ${label} for ${result.triggered_count} chapters.`)
        setBulkAssignModalOpen(false)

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
      setBulkStage('')
      setBulkAssignee('')
      setSelectedBulkChapterIds(new Set())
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

  function openAddChapter() {
    setNewChapterNumber(activeTab === 'art' ? nextArtChapterNumber : nextChapterNumber)
    setNewChapterFile(null)
    setAddChapterError(null)
    setNewChapterCategory('indesign')
    setSelectedTrackWf(activeWorkflowName || '')
    setIsAddChapterOpen(true)
  }

  async function handleCreateChapter() {
    if (!newChapterFile) return
    setAddingChapter(true)
    setAddChapterError(null)
    try {
      if (activeTab === 'design') {
        let designChapter = designChapters[0]
        const targetWf = selectedTrackWf || activeWorkflowName
        if (!designChapter) {
          // If the Design chapter was deleted, create it automatically with the selected/locked workflow
          const created = await projectsApi.createChapter(id, {
            number: 'Design',
            title: 'Design'
          })
          if (targetWf) {
            await chaptersApi.updateTrackWorkflow(id, 'design', targetWf).catch(() => {})
          }
          designChapter = {
            id: created.chapter.id,
            chapters: 'Design',
            chapter_title: 'Design',
            project: project?.code || project?.project_code || '',
            workflow: targetWf || '',
          } as Chapter
        } else if (selectedTrackWf && selectedTrackWf !== activeWorkflowName) {
          await chaptersApi.updateTrackWorkflow(id, 'design', selectedTrackWf).catch(() => {})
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
        toast.success(`File uploaded to Design / ${newChapterCategory}`)
        if (project?.status === 'Active' || project?.status === 'Completed') {
          navigate(`/projects/${id}/planning`)
        }
        return
      }

      if (activeTab === 'art') {
        const result = await chaptersApi.createArtChaptersFromZip(id, newChapterFile, selectedTrackWf || activeWorkflowName, allowRevision)
        const refreshed = await chaptersApi.getByProject(project?.code || project?.project_code || '')
        setChapters(refreshed)
        setIsAddChapterOpen(false)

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
        if (result.created.length > 0 && (project?.status === 'Active' || project?.status === 'Completed')) {
          navigate(`/projects/${id}/planning`)
        }
        return
      }

      const result = await chaptersApi.createManuscriptChaptersFromZip(id, newChapterFile, selectedTrackWf || activeWorkflowName, allowRevision)
      const refreshed = await chaptersApi.getByProject(project?.code || project?.project_code || '')
      setChapters(refreshed)
      setIsAddChapterOpen(false)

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

  const hasFilters = filterAssignee || filterStage || filterStatus

  if (loading) return <FullPageSpinner />
  if (!project) return (
    <div className="flex flex-col items-center justify-center h-64 text-muted">
      <AlertCircle size={32} className="mb-2 opacity-40" />
      <p>Project not found</p>
    </div>
  )

  function openChapter(ch: Chapter) {
    if (ch.status === 'Received') {
      toast.error(`Chapter ${ch.chapters} needs planning approval before it can be opened — approve it in Planning first.`)
      return
    }
    const num = ch.chapters
    const cmsId = cmsChapterIdMap.get(num) ?? cmsChapterIdMap.get(parseInt(num, 10).toString()) ?? cmsChapterIdMap.get(num.padStart(2, '0')) ?? null
    if (!cmsId) { toast.error(`Chapter "${num}" has no files yet.`); return }
    navigate(`${clientId ? `/clients/${clientId}/projects/${projectId}` : `/projects/${projectId}`}/chapters/${cmsId}`)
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

      {/* ── Page Header ── */}
      <div className="px-4 sm:px-6 py-3 border-b border-border bg-background flex items-center justify-between gap-4">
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
              {project.priority === 'Fast Track' && (
                <span className="inline-flex items-center gap-1 text-xs font-semibold px-2 py-0.5 rounded-full bg-purple-50 text-purple-700 border border-purple-200 shrink-0">
                  <Zap size={10} /> Fast Track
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
                <button
                  onClick={() => setIsEditOpen(true)}
                  title="Edit project"
                  className="p-1 rounded text-muted hover:text-primary hover:bg-surface transition-colors"
                >
                  <Edit2 size={14} />
                </button>
                <button
                  onClick={() => {
                    const isPm = project.project_manager === viewer?.username || project.hybrid_project_manager === viewer?.username
                    if (!isPm && !canAccess(['admin'])) {
                      toast.error('Only the assigned Project Manager can open planning.')
                      return
                    }
                    const contentChapters = chapters.filter(c => c.chapters !== 'Design' && c.chapters !== 'CE support')
                    if (contentChapters.length === 0) {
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
              </div>
            </div>
            <div className="flex items-center gap-2 sm:gap-3 mt-0.5 truncate text-xs text-muted">
              {(project.code || project.project_code) && <span className="font-medium shrink-0">{project.code || project.project_code}</span>}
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
          <button
            onClick={openAddChapter}
            className="inline-flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg bg-primary text-white font-medium hover:bg-primary/90 transition-colors shrink-0"
          >
            <Plus size={12} />
            New Chapter
          </button>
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


      </div>

      {/* ── Sticky Workflow Rail ── */}
      <WorkflowRail
        stages={orderedStages}
        chapters={activeChapters}
        filterStage={filterStage}
        onStageClick={s => setFilterStage(prev => prev === s ? '' : s)}
        stageRolesMap={stageRolesMap}
      />

      <div className="flex-1 px-6 py-5 space-y-5">

        {/* ── Summary Widgets ── */}
        <div className="flex flex-wrap gap-3">
          <SummaryWidget label="Total" value={summary.total} icon={BookOpen} iconCls="bg-blue-50    text-blue-600" onClick={() => setFilterStatus('')} active={filterStatus === ''} />
          {summary.yts > 0 && <SummaryWidget label="YTS" value={summary.yts} icon={Clock} iconCls="bg-indigo-50 text-indigo-600" onClick={() => setFilterStatus(prev => prev === 'Received' ? '' : 'Received')} active={filterStatus === 'Received'} />}
          {summary.delayed > 0 && <SummaryWidget label="Delayed" value={summary.delayed} icon={AlertCircle} iconCls="bg-red-50   text-red-600" onClick={() => setFilterStatus(prev => prev === '__delayed__' ? '' : '__delayed__')} active={filterStatus === '__delayed__'} />}
          <SummaryWidget label="In Progress" value={summary.inProg} icon={RotateCcw} iconCls="bg-amber-50   text-amber-600" onClick={() => setFilterStatus(prev => prev === 'In-progress' ? '' : 'In-progress')} active={filterStatus === 'In-progress'} />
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
              onClick={() => { setFilterAssignee(''); setFilterStage(''); setFilterStatus('') }}
              className="flex items-center gap-1 text-xs text-danger hover:underline"
            >
              <RotateCcw size={11} /> Clear
            </button>
          )}

          <span className="w-px h-5 bg-border mx-1" />

          {/* Group Assign */}
          <span className="text-xs text-muted flex items-center gap-1 mr-1">
            <Layers size={11} /> Group Assign
          </span>

          <StageSelectDropdown
            value={bulkStage}
            onChange={val => { setBulkStage(val); setBulkAssignee(''); setSelectedBulkChapterIds(new Set()) }}
            stages={orderedStages.map(s => s.stage_name)}
            placeholder="Select stage…"
          />

          <button
            onClick={() => {
              setSelectedBulkChapterIds(new Set(bulkTargets.map(c => c.id)))
              setBulkAssignModalOpen(true)
            }}
            disabled={!bulkStage || bulkTargets.length === 0}
            className="text-xs font-medium px-3 py-1.5 rounded-lg bg-primary text-white disabled:opacity-40 disabled:cursor-not-allowed hover:bg-primary/90 transition-colors"
          >
            {bulkStage ? `Select chapters (${bulkTargets.length})` : 'Assign'}
          </button>

          <span className="w-px h-5 bg-border mx-1" />

          {/* Group Proceed */}
          <span className="text-xs text-muted flex items-center gap-1 mr-1">
            <Send size={11} /> Group Proceed
          </span>

          <StageSelectDropdown
            value={groupProceedStage}
            onChange={val => {
              setGroupProceedStage(val)
              const uName = viewer?.username?.trim().toLowerCase()
              const assigned = activeChapters.filter(
                c => c.stage_name === val &&
                  c.current_assignee_name &&
                  c.current_assignee_name.trim().toLowerCase() === uName
              )
              setSelectedGroupProceedChapterIds(new Set(assigned.map(c => c.id)))
            }}
            stages={orderedStages.map(s => s.stage_name)}
            placeholder="Select stage…"
          />

          <button
            onClick={() => {
              setSelectedGroupProceedChapterIds(new Set(groupProceedTargets.map(c => c.id)))
              setGroupProceedModalOpen(true)
            }}
            disabled={!groupProceedStage || groupProceedTargets.length === 0}
            className="text-xs font-medium px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white disabled:opacity-40 disabled:cursor-not-allowed transition-colors inline-flex items-center gap-1"
          >
            <Send size={11} />
            {groupProceedStage ? `Proceed (${groupProceedTargets.length})` : 'Proceed'}
          </button>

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
                className="text-xs font-medium px-3 py-1.5 rounded-lg border border-border hover:bg-surface text-text flex items-center gap-1.5 transition-colors"
              >
                <Upload size={13} />
                Bulk Upload
              </button>
            </>
          )}

          {showBatchButtons && activeTab === 'art' && (
            <>
              <span className="w-px h-5 bg-border mx-1" />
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
                className="text-xs font-medium px-3 py-1.5 rounded-lg border border-border hover:bg-surface text-text flex items-center gap-1.5 transition-colors"
              >
                <Upload size={13} />
                Bulk Upload
              </button>
            </>
          )}

          <span className="ml-auto text-xs text-muted">
            {filtered.length} of {summary.total} chapter{summary.total !== 1 ? 's' : ''}
          </span>
          <ViewSwitcher mode={viewMode} onChange={setViewMode} />
        </div>

        {/* ── Chapter views ── */}
        {filtered.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-muted">
            <BookOpen size={36} className="mb-3 opacity-25" />
            <p className="text-sm font-medium">
              {hasFilters ? 'No chapters match your filters' : 'No chapters found for this project'}
            </p>
            {hasFilters && (
              <button onClick={() => { setFilterAssignee(''); setFilterStage(''); setFilterStatus('') }}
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
                {filtered.map(ch => (
                  <ChapterCard key={ch.id} chapter={ch} users={users}
                    plannedDueDates={plannedDueDates}
                    stageRolesMap={stageRolesMap}
                    stageDetails={allStageDetails}
                    onAssigneeChange={handleAssigneeChange}
                    onViewDetails={openChapter}
                    onOpenDelaySummary={setDelayModalChapter}
                    canDelete={canAccess(['admin'])}
                    onDelete={setChapterToDelete} />
                ))}
              </div>
            )}

            {/* Medium — compact 4-col cards */}
            {viewMode === 'medium' && (
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                {filtered.map(ch => {
                  const sm = statusMeta(ch.status)
                  const { due, delayed } = getEffectiveDue(ch, plannedDueDates)
                  return (
                    <div key={ch.id} onClick={() => openChapter(ch)} className={`bg-card rounded-xl border border-border shadow-sm hover:shadow-md transition-all flex flex-col gap-1.5 p-3 cursor-pointer ${cardBorderCls(ch, plannedDueDates)}`}>
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-xs font-bold text-primary uppercase">{ch.chapters}</span>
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
                {filtered.map((ch, i) => {
                  const sm = statusMeta(ch.status)
                  const { due, delayed } = getEffectiveDue(ch, plannedDueDates)
                  return (
                    <div key={ch.id} onClick={() => openChapter(ch)}
                      className={`flex items-center gap-4 px-5 py-3 cursor-pointer hover:bg-surface transition-colors ${i > 0 ? 'border-t border-border' : ''} ${cardBorderCls(ch, plannedDueDates).replace('border-l-4', 'border-l-[3px]')}`}>
                      <div className="flex items-center gap-1.5 flex-shrink-0">
                        <span className="text-xs font-bold text-primary uppercase w-8">{ch.chapters}</span>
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
                    {filtered.map((ch, i) => {
                      const sm = statusMeta(ch.status)
                      const { due, delayed } = getEffectiveDue(ch, plannedDueDates)
                      return (
                        <tr key={ch.id} onClick={() => openChapter(ch)} className={`cursor-pointer hover:bg-surface transition-colors ${i > 0 ? 'border-t border-border' : ''}`}>
                          <td className="px-4 py-3 font-bold text-primary text-xs uppercase">
                            <div className="flex items-center gap-1.5">
                              <span>{ch.chapters}</span>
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

      {/* Group Assign — pick chapters + assignee */}
      <Modal
        isOpen={bulkAssignModalOpen}
        onClose={() => { if (!bulkAssigning) setBulkAssignModalOpen(false) }}
        title="Group Assign Chapters"
        description={`Choose which chapters in "${bulkStage}" to assign. Each chapter's due date updates based on the stage SLA.`}
        footer={
          <div className="flex gap-3 justify-end items-center">
            {bulkStage && bulkStage.toLowerCase().includes('manuscript') && (
              <>
                <button
                  onClick={() => handleBatchProcess('style_validation')}
                  disabled={batchProcessing || selectedBulkChapters.length === 0}
                  className="px-4 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors disabled:opacity-50 inline-flex items-center gap-2"
                >
                  {batchProcessing && <Spinner size="sm" />}
                  Batch Style Validation
                </button>
                <button
                  onClick={() => handleBatchProcess('word_to_xml')}
                  disabled={batchProcessing || selectedBulkChapters.length === 0}
                  className="px-4 py-2 text-sm font-medium text-white bg-amber-600 hover:bg-amber-700 rounded-lg transition-colors disabled:opacity-50 inline-flex items-center gap-2"
                >
                  {batchProcessing && <Spinner size="sm" />}
                  Batch Word to XML
                </button>
              </>
            )}
            {bulkStage && bulkStage.toLowerCase() === 'pre-editing' && (
              <button
                onClick={() => handleBatchProcess('structuring')}
                disabled={batchProcessing || selectedBulkChapters.length === 0}
                className="px-4 py-2 text-sm font-medium text-white bg-sky-600 hover:bg-sky-700 rounded-lg transition-colors disabled:opacity-50 inline-flex items-center gap-2"
              >
                {batchProcessing && <Spinner size="sm" />}
                Batch Structuring
              </button>
            )}
            {bulkStage && bulkStage.toLowerCase().includes('xml') && (
              <button
                onClick={() => handleBatchProcess('xml_to_indesign')}
                disabled={batchProcessing || selectedBulkChapters.length === 0}
                className="px-4 py-2 text-sm font-medium text-white bg-purple-600 hover:bg-purple-700 rounded-lg transition-colors disabled:opacity-50 inline-flex items-center gap-2"
              >
                {batchProcessing && <Spinner size="sm" />}
                Batch XML to InDesign
              </button>
            )}
            {bulkStage && bulkStage.toLowerCase().includes('design') && (
              <button
                onClick={() => handleBatchProcess('indesign_to_xml')}
                disabled={batchProcessing || selectedBulkChapters.length === 0}
                className="px-4 py-2 text-sm font-medium text-white bg-rose-600 hover:bg-rose-700 rounded-lg transition-colors disabled:opacity-50 inline-flex items-center gap-2"
              >
                {batchProcessing && <Spinner size="sm" />}
                Batch InDesign to Word
              </button>
            )}
            {bulkStage && (bulkStage.toLowerCase().includes('word 2 indesign') || bulkStage.toLowerCase().includes('word to indesign')) && (
              <>
                <button
                  onClick={() => handleBatchProcess('style_validation')}
                  disabled={batchProcessing || selectedBulkChapters.length === 0}
                  className="px-4 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors disabled:opacity-50 inline-flex items-center gap-2"
                >
                  {batchProcessing && <Spinner size="sm" />}
                  Batch Style Validation
                </button>
                <button
                  onClick={() => handleBatchProcess('word_to_indesign')}
                  disabled={batchProcessing || selectedBulkChapters.length === 0}
                  className="px-4 py-2 text-sm font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg transition-colors disabled:opacity-50 inline-flex items-center gap-2"
                >
                  {batchProcessing && <Spinner size="sm" />}
                  Batch Word to InDesign
                </button>
              </>
            )}
            <button
              onClick={() => setBulkAssignModalOpen(false)}
              disabled={bulkAssigning || batchProcessing}
              className="px-4 py-2 text-sm font-medium text-text bg-background border border-border rounded-lg hover:bg-surface transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              onClick={handleBulkAssign}
              disabled={bulkAssigning || selectedBulkChapters.length === 0}
              className="px-4 py-2 text-sm font-medium text-white bg-primary rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center gap-2"
            >
              {bulkAssigning && <Spinner size="sm" />}
              {bulkAssigning ? 'Assigning…' : `Assign ${selectedBulkChapters.length} chapter${selectedBulkChapters.length !== 1 ? 's' : ''}`}
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-muted mb-1">Assign to</label>
            <AssigneeSelect widthCls="w-full" value={bulkAssignee || null} users={users} onChange={setBulkAssignee} stageName={bulkStage} stageRolesMap={stageRolesMap} />
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-muted">
                Chapters ({selectedBulkChapters.length}/{bulkTargets.length} selected)
              </label>
              <div className="flex items-center gap-2.5">
                <button
                  type="button"
                  onClick={() => setSelectedBulkChapterIds(
                    isOnlyUnassignedSelected ? new Set() : new Set(unassignedBulkIds)
                  )}
                  disabled={unassignedBulkIds.size === 0}
                  className="text-xs text-primary hover:underline disabled:opacity-40 disabled:cursor-not-allowed disabled:no-underline"
                >
                  {isOnlyUnassignedSelected ? 'Deselect unassigned' : 'Select unassigned'}
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedBulkChapterIds(
                    selectedBulkChapterIds.size === bulkTargets.length
                      ? new Set()
                      : new Set(bulkTargets.map(c => c.id))
                  )}
                  className="text-xs text-primary hover:underline"
                >
                  {selectedBulkChapterIds.size === bulkTargets.length ? 'Deselect all' : 'Select all'}
                </button>
              </div>
            </div>
            <div className="max-h-64 overflow-y-auto border border-border rounded-lg divide-y divide-border">
              {bulkTargets.map(c => (
                <label key={c.id} className="flex items-center gap-2.5 px-3 py-2 text-sm cursor-pointer hover:bg-surface">
                  <input
                    type="checkbox"
                    checked={selectedBulkChapterIds.has(c.id)}
                    onChange={() => {
                      setSelectedBulkChapterIds(prev => {
                        const next = new Set(prev)
                        if (next.has(c.id)) next.delete(c.id)
                        else next.add(c.id)
                        return next
                      })
                    }}
                    className="rounded border-border"
                  />
                  <span className="font-semibold text-primary text-xs uppercase w-8 flex-shrink-0">{c.chapters}</span>
                  <span className="truncate text-text flex-1 min-w-0">{c.chapter_title || c.chapters}</span>
                  <span className={`text-xs flex-shrink-0 ${c.current_assignee_name ? 'text-muted' : 'text-muted/60 italic'}`}>
                    {c.current_assignee_name ? getUserDisplayName(c.current_assignee_name, users) : 'Unassigned'}
                  </span>
                </label>
              ))}
            </div>
          </div>
        </div>
      </Modal>

      {/* Group Proceed Modal */}
      <Modal
        isOpen={groupProceedModalOpen}
        onClose={() => { if (!executingGroupProceed) setGroupProceedModalOpen(false) }}
        title="Group Proceed Chapters to Next Stage"
        description={`Advance selected chapters from stage "${groupProceedStage}" to their next workflow stage. Email notifications will be sent automatically based on stage configuration.`}
        size="2xl"
        footer={
          <div className="flex gap-3 justify-end items-center">
            <button
              onClick={() => setGroupProceedModalOpen(false)}
              disabled={executingGroupProceed}
              className="px-4 py-2 text-sm font-medium text-text bg-background border border-border rounded-lg hover:bg-surface transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              onClick={handleGroupProceedClick}
              disabled={executingGroupProceed || selectedGroupProceedChapterIds.size === 0 || loadingGroupProceedConfig}
              className="px-4 py-2 text-sm font-medium text-white bg-emerald-600 rounded-lg hover:bg-emerald-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center gap-2"
            >
              {executingGroupProceed && <Spinner size="sm" />}
              <Send size={14} />
              {executingGroupProceed ? 'Proceeding…' : `Proceed ${selectedGroupProceedChapterIds.size} chapter${selectedGroupProceedChapterIds.size !== 1 ? 's' : ''}`}
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          {/* Chapter Selection */}
          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-semibold text-text">
                Select Chapters in Stage ({selectedGroupProceedChapterIds.size}/{groupProceedTargets.length} selected)
              </label>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setSelectedGroupProceedChapterIds(getMyAssignedChapterIdsForStage(groupProceedStage))}
                  className="text-xs text-emerald-600 hover:underline font-medium"
                >
                  Select assigned to me ({getMyAssignedChapterIdsForStage(groupProceedStage).size})
                </button>
                <span className="text-border">|</span>
                <button
                  type="button"
                  onClick={() => setSelectedGroupProceedChapterIds(
                    selectedGroupProceedChapterIds.size === groupProceedTargets.length
                      ? new Set()
                      : new Set(groupProceedTargets.map(c => c.id))
                  )}
                  className="text-xs text-primary hover:underline font-medium"
                >
                  {selectedGroupProceedChapterIds.size === groupProceedTargets.length ? 'Deselect all' : 'Select all'}
                </button>
              </div>
            </div>

            <div className="max-h-56 overflow-y-auto border border-border rounded-lg divide-y divide-border">
              {groupProceedTargets.length === 0 ? (
                <div className="p-4 text-center text-xs text-muted">
                  No chapters in stage "{groupProceedStage}" are currently assigned to you ({viewer?.username}).
                </div>
              ) : (
                groupProceedTargets.map(c => (
                  <label key={c.id} className="flex items-center gap-2.5 px-3 py-2 text-sm cursor-pointer hover:bg-surface">
                    <input
                      type="checkbox"
                      checked={selectedGroupProceedChapterIds.has(c.id)}
                      onChange={() => {
                        setSelectedGroupProceedChapterIds(prev => {
                          const next = new Set(prev)
                          if (next.has(c.id)) next.delete(c.id)
                          else next.add(c.id)
                          return next
                        })
                      }}
                      className="rounded border-border"
                    />
                    <span className="font-semibold text-primary text-xs uppercase w-8 flex-shrink-0">
                      {c.chapters === "00" ? "Book" : c.chapters}
                    </span>
                    <span className="truncate text-text flex-1 min-w-0 font-medium">
                      {(c.chapters === "00" && !c.chapter_title) ? "Book" : (c.chapter_title || c.chapters)}
                    </span>
                    <span className="text-xs text-muted font-medium bg-surface px-2 py-0.5 rounded border border-border">
                      {c.workflow || 'Default'}
                    </span>
                  </label>
                ))
              )}
            </div>
          </div>

          {/* Dynamic Next Stage Preview Table */}
          {loadingGroupProceedConfig ? (
            <div className="flex items-center justify-center py-6 gap-2 text-xs text-muted">
              <Spinner size="sm" /> Resolving next stage workflows...
            </div>
          ) : groupProceedConfig && (
            <div className="space-y-2">
              <label className="text-xs font-semibold text-text flex items-center gap-1">
                <ChevronRight size={14} className="text-emerald-600" />
                Transition Destinations Preview
              </label>
              <div className="border border-border rounded-lg overflow-hidden bg-surface/30">
                <table className="w-full text-xs text-left">
                  <thead className="bg-surface border-b border-border font-semibold text-muted">
                    <tr>
                      <th className="px-3 py-2">Chapter</th>
                      <th className="px-3 py-2">Workflow</th>
                      <th className="px-3 py-2">Current Stage</th>
                      <th className="px-3 py-2">Next Stage</th>
                      <th className="px-3 py-2">Target Due Date</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {(groupProceedConfig?.chapters || groupProceedConfig?.preview_items || []).map(item => (
                      <tr key={item.chapter_id} className="hover:bg-accent/20">
                        <td className="px-3 py-2 font-semibold text-primary uppercase">
                          {(item.chapter_number === "00" || item.chapter_num === "00") ? "Book" : (item.chapter_number || item.chapter_num)}
                        </td>
                        <td className="px-3 py-2 text-muted">{item.workflow_name}</td>
                        <td className="px-3 py-2 text-text font-medium">{item.current_stage}</td>
                        <td className="px-3 py-2">
                          {item.next_stage ? (
                            <span className="inline-flex items-center gap-1 font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded">
                              {item.next_stage}
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 font-semibold text-blue-700 bg-blue-50 border border-blue-200 px-2 py-0.5 rounded">
                              ✓ Final Stage (Complete)
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-text font-medium">
                          {item.next_stage_due_date || '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Shipment Notes Query Section */}
          {sendEmailToggle && (
            <div className="border border-border rounded-xl p-3 bg-surface/40 space-y-1.5">
              <div className="flex items-center justify-between">
                <label htmlFor="bulkShipmentNotes" className="text-xs font-semibold text-text flex items-center gap-1.5">
                  <Truck size={14} className="text-emerald-600 flex-shrink-0" />
                  <span>Any shipment notes available?</span>
                </label>
                <span className="text-[10px] text-muted font-medium bg-surface px-2 py-0.5 rounded border border-border">
                  Optional
                </span>
              </div>
              <input
                id="bulkShipmentNotes"
                type="text"
                value={groupShipmentNotes}
                onChange={e => setGroupShipmentNotes(e.target.value)}
                placeholder="e.g. Batch 01 priority ingest, Dispatched to client via FTP, etc."
                className="w-full text-xs px-3 py-2 bg-background border border-border rounded-lg text-text placeholder:text-muted/60 focus:outline-none focus:ring-1 focus:ring-emerald-500 transition"
              />
              <p className="text-[11px] text-muted">
                {groupShipmentNotes.trim()
                  ? "✓ Notes will be populated across all transitioned chapters in the notification table."
                  : 'Leave blank to display as "—" in the email notification table.'}
              </p>
            </div>
          )}

          {/* Email Notification Section */}
          <div className="border border-border rounded-xl p-3 bg-surface/40 space-y-3">
            <div className="flex items-center justify-between">
              <label className="flex items-center gap-2 cursor-pointer select-none text-xs font-bold text-text">
                <input
                  type="checkbox"
                  checked={sendEmailToggle}
                  onChange={e => setSendEmailToggle(e.target.checked)}
                  className="rounded border-border text-emerald-600 focus:ring-emerald-500"
                />
                <Mail size={14} className="text-emerald-600" />
                Send Email Notification on Stage Transition
              </label>
              {(groupProceedConfig?.has_config || groupProceedConfig?.has_email_config) && (
                <div className="flex items-center gap-2">
                  <span className="text-[10px] bg-emerald-50 text-emerald-700 border border-emerald-200 px-2 py-0.5 rounded font-semibold">
                    Configured via Database
                  </span>
                  {sendEmailToggle && (
                    <button
                      type="button"
                      onClick={() => setShowEmailDetails(v => !v)}
                      className="text-[11px] text-emerald-600 hover:text-emerald-700 font-medium underline flex items-center gap-1"
                    >
                      {showEmailDetails ? 'Hide Details' : 'Show Details'}
                    </button>
                  )}
                </div>
              )}
            </div>

            {sendEmailToggle && !showEmailDetails && (
              <p className="text-[11px] text-muted pl-6">
                Recipients and email template will be automatically fetched from the client stage transition configuration.
              </p>
            )}

            {/* Email Recipients & Template Details Preview */}
            {sendEmailToggle && showEmailDetails && (
              <div className="space-y-3 pt-2 border-t border-border/60">
                {/* To & CC recipients */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                  <div>
                    <label className="block text-[11px] font-semibold text-muted mb-1">
                      To Recipients (comma-separated):
                    </label>
                    <input
                      type="text"
                      value={groupEmailTo.join(', ')}
                      onChange={e => setGroupEmailTo(e.target.value.split(',').map(s => s.trim()).filter(Boolean))}
                      placeholder="e.g. next_stage_owner@example.com"
                      className="w-full text-xs px-2.5 py-1.5 bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-1 focus:ring-emerald-500"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-muted mb-1">
                      CC Recipients (comma-separated):
                    </label>
                    <input
                      type="text"
                      value={groupEmailCc.join(', ')}
                      onChange={e => setGroupEmailCc(e.target.value.split(',').map(s => s.trim()).filter(Boolean))}
                      placeholder="e.g. pm@example.com, lead@example.com"
                      className="w-full text-xs px-2.5 py-1.5 bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-1 focus:ring-emerald-500"
                    />
                  </div>
                </div>

                {/* Email Subject */}
                <div className="text-xs">
                  <label className="block text-[11px] font-semibold text-muted mb-1">
                    Subject Template:
                  </label>
                  <input
                    type="text"
                    value={groupEmailSubject}
                    onChange={e => setGroupEmailSubject(e.target.value)}
                    placeholder="Subject line..."
                    className="w-full text-xs px-2.5 py-1.5 bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-1 focus:ring-emerald-500 font-medium"
                  />
                </div>

                {/* Email Body Template */}
                <div className="text-xs">
                  <label className="block text-[11px] font-semibold text-muted mb-1">
                    Message Body Template:
                  </label>
                  <textarea
                    rows={6}
                    value={groupEmailBody}
                    onChange={e => setGroupEmailBody(e.target.value)}
                    placeholder="Email body text and template placeholders..."
                    className="w-full text-xs p-2.5 bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-1 focus:ring-emerald-500 font-mono text-[11px] leading-relaxed"
                  />
                  <p className="text-[10px] text-muted mt-1">
                    Tip: The transition table and shipment notes will be automatically resolved and merged into this template upon sending.
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </Modal>

      {/* Confirmation Dialog: No Stage Owner / TO Address */}
      <Modal
        isOpen={missingOwnerWarningOpen}
        onClose={() => setMissingOwnerWarningOpen(false)}
        title="No Next Stage Owner Configured"
        size="md"
        footer={
          <div className="flex gap-3 justify-end items-center">
            <button
              onClick={() => setMissingOwnerWarningOpen(false)}
              className="px-4 py-2 text-xs font-medium text-text bg-background border border-border rounded-lg hover:bg-surface transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={handleGroupProceedSubmit}
              disabled={executingGroupProceed}
              className="px-4 py-2 text-xs font-semibold text-white bg-amber-600 hover:bg-amber-700 rounded-lg transition-colors inline-flex items-center gap-1.5 shadow-sm"
            >
              {executingGroupProceed && <Spinner size="sm" />}
              Yes, Proceed to Next Stage
            </button>
          </div>
        }
      >
        <div className="space-y-3 py-1">
          <div className="flex items-start gap-3 p-3.5 bg-amber-500/10 border border-amber-500/20 rounded-xl">
            <AlertTriangle className="size-5 text-amber-600 shrink-0 mt-0.5" />
            <div className="text-xs text-text space-y-1">
              <p className="font-semibold text-amber-700 dark:text-amber-400">
                There is no recipient (TO address) configured for the next stage owner.
              </p>
              <p className="text-muted leading-relaxed">
                If you continue, the chapter(s) will be transitioned to the next stage, but no notification email will be dispatched.
              </p>
            </div>
          </div>
          <p className="text-xs font-medium text-text text-center pt-1">
            Shall we proceed to the next stage anyway?
          </p>
        </div>
      </Modal>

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
                      const sm = statusMeta(ch.status)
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
        title={activeTab === 'art' ? 'New Art Chapters' : activeTab === 'design' ? 'New Design File' : 'New Chapters'}
        description={
          activeTab === 'art'
            ? 'Add multiple Art chapters from a zip file.'
            : activeTab === 'design'
              ? 'Upload a file into the Design track.'
              : 'Add multiple chapters at once from a zip file.'
        }
        footer={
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
                !newChapterFile ||
                (activeTab === 'design' && !designChapters[0] && !activeWorkflowName && !selectedTrackWf) ||
                ((activeTab === 'manuscript' || activeTab === 'art') && !activeWorkflowName && !selectedTrackWf)
              }
              className="px-4 py-2 text-sm font-medium text-white bg-primary rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center gap-2"
            >
              {addingChapter && <Spinner size="sm" />}
              {addingChapter ? 'Creating…' : activeTab === 'design' ? 'Upload File' : 'Create Chapters'}
            </button>
          </div>
        }
      >
        <div className="space-y-4">

          {activeTab === 'design' && (
            <div>
              <label className="block text-xs font-medium text-muted mb-1">Category</label>
              <select
                value={newChapterCategory}
                onChange={e => setNewChapterCategory(e.target.value)}
                disabled={addingChapter}
                className="w-full text-sm bg-background border border-border rounded-lg px-3 py-2 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 disabled:opacity-60"
              >
                {DESIGN_UPLOAD_CATEGORIES.map(cat => (
                  <option key={cat.key} value={cat.key}>{cat.label}</option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-text mb-1">
              {activeTab === 'manuscript' ? 'Manuscript Track Workflow' : activeTab === 'art' ? 'Art Track Workflow' : 'Design Track Workflow'}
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
                {(allWorkflowNames || []).map(name => (
                  <option key={name} value={name}>{name}</option>
                ))}
              </select>
            )}
            <p className="text-[11px] text-muted mt-1">
              This workflow is locked and assigned to all newly uploaded {activeTab === 'manuscript' ? 'manuscript' : activeTab === 'art' ? 'art' : 'design'} chapters.
            </p>
          </div>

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
            chapters={chapters}
            initialTrack={activeTab === 'art' ? 'art' : 'manuscript'}
          />
        </>
      )}

    </div>
  )
}
