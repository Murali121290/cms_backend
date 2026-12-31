import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  ChevronLeft, Plus, Pencil, RefreshCw,
  ChevronDown, ChevronRight, Search,
  Layers, Clock, FileText, X, AlertCircle, Sliders, Check, Sparkles, Filter
} from 'lucide-react'
import { stagesApi, PROJECT_PM_OWNER, PROJECT_PM_OWNER_LABEL } from '@/api/stages'
import type { Stage, StagePayload, ProcessingActionDefinition } from '@/api/stages'
import { rolesApi } from '@/api/workflow'
import type { RolesMaster } from '@/api/workflow'
import { usersApi } from '@/api/users'
import type { User } from '@/api/users'
import { clientsApi } from '@/api/clients'
import type { Client } from '@/api/clients'
import { Toggle } from '@/components/ui/Toggle'
import { Spinner } from '@/components/ui/Spinner'
import { toast } from '@/store/useToastStore'
import { useStageActionsStore } from '@/store/useStageActionsStore'
import { ProcessingActionsManager } from './ProcessingActionsManager'
import { HandbackChecklistEditor } from './HandbackChecklistEditor'
import type { ChecklistItem } from '@/features/workspace/types'
import { ClientTatEditor, TatKindChip, TatRuleEditor, emptyTatRule, tatRuleIsSet } from '@/components/stages/TatEditor'
import { StageImportDialog } from '@/components/stages/StageImportDialog'
import { legacyRule, tatSummary, type TatRule } from '@/utils/tat'

const normRole = (s: string | null | undefined) => (s ?? '').trim().toLowerCase()

const userDisplayName = (u: Pick<User, 'first_name' | 'last_name' | 'user_name'>) =>
  [u.first_name, u.last_name].filter(Boolean).join(' ').trim() || u.user_name

/** Human label for a stage's owner_username (sentinel, known user, or raw username). */
function stageOwnerLabel(ownerUsername: string | null | undefined, users: User[]): string | null {
  const uname = (ownerUsername ?? '').trim()
  if (!uname) return null
  if (uname === PROJECT_PM_OWNER) return PROJECT_PM_OWNER_LABEL
  const u = users.find(x => x.user_name === uname)
  return u ? userDisplayName(u) : uname
}

// ── Owner by client helpers ───────────────────────────────────────────────────

/** Client codes match case- and space-insensitively ("CGRN 001" == "cgrn001"). */
const normClient = (s: string | null | undefined) => (s ?? '').replace(/\s+/g, '').toLowerCase()

/** `customer_access` may arrive as a list, a JSON string (old data) or a comma-separated string. */
function parseCustomerAccess(raw: unknown): string[] {
  if (Array.isArray(raw)) return raw.map(x => String(x ?? '').trim()).filter(Boolean)
  if (typeof raw === 'string') {
    const t = raw.trim()
    if (!t) return []
    try {
      const parsed = JSON.parse(t)
      if (Array.isArray(parsed)) return parsed.map(x => String(x ?? '').trim()).filter(Boolean)
      if (typeof parsed === 'string') return parsed.trim() ? [parsed.trim()] : []
    } catch { /* not JSON — fall through */ }
    return t.split(',').map(x => x.trim()).filter(Boolean)
  }
  return []
}

interface ClientOption { code: string; name: string }

/** Drop empty entries and the PM sentinel (not allowed per client). */
function cleanClientOwners(raw: Record<string, string> | null | undefined): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [code, uname] of Object.entries(raw ?? {})) {
    const c = (code ?? '').trim()
    const u = (uname ?? '').trim()
    if (c && u && u !== PROJECT_PM_OWNER) out[c] = u
  }
  return out
}

/** "client → person" lines for the "+N client owners" tooltip. */
function clientOwnerLines(clientOwners: Record<string, string> | null | undefined, users: User[]): string[] {
  return Object.entries(cleanClientOwners(clientOwners))
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([code, uname]) => `${code} → ${stageOwnerLabel(uname, users) ?? uname}`)
}

function ClientOwnersBadge({ clientOwners, users, testId }: { clientOwners: Record<string, string> | null | undefined; users: User[]; testId?: string }) {
  const lines = clientOwnerLines(clientOwners, users)
  if (!lines.length) return null
  return (
    <span
      data-testid={testId}
      title={lines.join('\n')}
      className="inline-block text-[10px] px-1.5 py-0.5 rounded bg-teal-50 text-teal-800 border border-teal-200 font-semibold cursor-help"
    >
      +{lines.length} client owner{lines.length === 1 ? '' : 's'}
    </span>
  )
}

// ── Tiny helpers ───────────────────────────────────────────────────────────────

function StatusPill({ active }: { active: boolean }) {
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold
      ${active ? 'text-emerald-700 bg-emerald-50 border border-emerald-200' : 'text-slate-500 bg-slate-50 border border-slate-200'}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${active ? 'bg-emerald-500' : 'bg-slate-400'}`} />
      {active ? 'Active' : 'Inactive'}
    </span>
  )
}

function SectionHeader({ title, count, icon: Icon }: { title: string; count: number; icon: React.ElementType }) {
  return (
    <div className="flex items-center gap-3 px-5 py-3.5 border-b border-border bg-background rounded-t-xl">
      <div className="w-7 h-7 rounded-lg flex items-center justify-center"
        style={{ backgroundColor: 'color-mix(in srgb, var(--color-primary) 12%, white)', color: 'var(--color-primary)' }}>
        <Icon size={14} />
      </div>
      <span className="text-sm font-semibold text-text">{title}</span>
      <span className="ml-auto text-xs font-bold px-2 py-0.5 rounded-full bg-card border border-border text-muted">{count}</span>
    </div>
  )
}

// ── Stage Modal ────────────────────────────────────────────────────────────────

interface StageModalProps {
  isOpen: boolean
  onClose: () => void
  onSaved: () => void
  initial: Stage | null
  allRoles: RolesMaster[]
  definitions: ProcessingActionDefinition[]
  /** Owner Role options: Roles master + roles in use on users. */
  availableRoles?: string[]
  users?: User[]
  /** Clients for "Owner by client" (code = `clients.division`). */
  clients?: ClientOption[]
  /** Stage groups already used by other stages (for the Stage group dropdown). */
  groupOptions?: string[]
}

/** Value of the Stage group <select> that opens the "new group" text box. */
const NEW_GROUP = '__new_group__'
/** Stage group filter value for stages without a group. */
const NO_GROUP_FILTER = '__none__'
/** Client filter value for stages not limited to any client. */
const ANY_CLIENT_FILTER = '__all_clients__'

interface StageForm {
  stage_name: string
  /** Planning-page row this stage sits under; '' = none (the stage shows as its own row). */
  stage_group: string
  owner_designation: string
  owner_username: string
  client_owners: Record<string, string>
  /** Clients this stage is for; [] = every client. */
  clients: string[]
  group_email: string
  sla_level1: string
  sla_level2: string
  sla_level3: string
  pages_level1: string
  pages_level2: string
  pages_level3: string
  description: string
  active_status: boolean
  role_names: string[]
  processing_actions: string[]
  handback_checklist: ChecklistItem[]
  direct_move: boolean
  parallel_with_ma: boolean
  /** TAT rule (replaces the SLA days / pages grids; the server keeps those columns in step). */
  tat_rule: TatRule
  client_tat: Record<string, TatRule>
}

const EMPTY_FORM: StageForm = {
  stage_name: '', stage_group: '', owner_designation: '', owner_username: '', client_owners: {}, clients: [], group_email: '', sla_level1: '', sla_level2: '', sla_level3: '',
  pages_level1: '', pages_level2: '', pages_level3: '',
  description: '', active_status: true, role_names: [], processing_actions: [], handback_checklist: [], direct_move: false, parallel_with_ma: false,
  tat_rule: emptyTatRule(), client_tat: {},
}

function StageModal({
  isOpen,
  onClose,
  onSaved,
  initial,
  allRoles,
  definitions,
  availableRoles = [],
  users = [],
  clients = [],
  groupOptions = [],
}: StageModalProps) {
  const [form, setForm] = useState<StageForm>(EMPTY_FORM)
  const [newGroupMode, setNewGroupMode] = useState(false)
  // The saved group stays selectable even if no other stage uses it.
  const groupChoices = useMemo(() => {
    const all = new Set(groupOptions)
    if (form.stage_group.trim() && !newGroupMode) all.add(form.stage_group.trim())
    return Array.from(all).sort((a, b) => a.localeCompare(b))
  }, [groupOptions, form.stage_group, newGroupMode])
  const [errors, setErrors] = useState<Partial<Record<keyof StageForm | 'general', string>>>({})
  const [saving, setSaving] = useState(false)
  const [roleSearch, setRoleSearch] = useState('')
  const [roleDropOpen, setRoleDropOpen] = useState(false)
  const [actionSearch, setActionSearch] = useState('')
  const roleDropRef = useRef<HTMLDivElement>(null)
  const [showAllOwners, setShowAllOwners] = useState(false)

  // A saved Owner Role that is not a known role is kept (marked "(not a role)") so nothing is lost.
  const ownerRoleIsKnown = !form.owner_designation.trim()
    || availableRoles.some(r => normRole(r) === normRole(form.owner_designation))

  const activeUsers = useMemo(
    () => users.filter(u => u.active_status !== false)
      .sort((a, b) => userDisplayName(a).localeCompare(userDisplayName(b))),
    [users],
  )
  const ownerCandidates = useMemo(() => {
    if (showAllOwners) return activeUsers
    const role = normRole(form.owner_designation)
    if (!role) return []
    return activeUsers.filter(u => normRole(u.role) === role)
  }, [activeUsers, showAllOwners, form.owner_designation])
  // Keep a saved owner selectable even when it falls outside the current filter.
  const savedOwnerOutsideList = form.owner_username
    && form.owner_username !== PROJECT_PM_OWNER
    && !ownerCandidates.some(u => u.user_name === form.owner_username)
  const savedOwnerUser = users.find(u => u.user_name === form.owner_username)
  const ownerPreviewLabel = stageOwnerLabel(form.owner_username, users)

  // ── Owner by client ──
  const [newClientOwner, setNewClientOwner] = useState('')
  const [newClientCodes, setNewClientCodes] = useState<string[]>([])
  const [showAllClients, setShowAllClients] = useState(false)
  const [clientOwnerError, setClientOwnerError] = useState('')

  const clientByNorm = useMemo(() => {
    const m = new Map<string, ClientOption>()
    for (const c of clients) if (c.code.trim() && !m.has(normClient(c.code))) m.set(normClient(c.code), c)
    return m
  }, [clients])
  const clientNameOf = (code: string) => clientByNorm.get(normClient(code))?.name || ''
  /** Saved key in form.client_owners for a client code (keys may differ in case/spacing). */
  const clientOwnerKeyOf = (code: string, map: Record<string, string> = form.client_owners) =>
    Object.keys(map).find(k => normClient(k) === normClient(code))
  const personLabel = (uname: string) => stageOwnerLabel(uname, users) ?? uname

  /** Person rows: username → the client codes they own (sorted). */
  const clientOwnerGroups = useMemo(() => {
    const groups = new Map<string, string[]>()
    for (const [code, uname] of Object.entries(form.client_owners)) {
      if (!groups.has(uname)) groups.set(uname, [])
      groups.get(uname)!.push(code)
    }
    for (const codes of groups.values()) codes.sort((a, b) => a.localeCompare(b))
    return Array.from(groups.entries())
  }, [form.client_owners])

  const newOwnerUser = users.find(u => u.user_name === newClientOwner)
  const newOwnerAccess = useMemo(() => {
    const list = parseCustomerAccess(newOwnerUser?.customer_access as unknown)
    return {
      all: list.some(x => x === '*' || x.toLowerCase() === 'all'),
      codes: new Set(list.map(normClient)),
    }
  }, [newOwnerUser])
  const newOwnerCanAccess = (code: string) => newOwnerAccess.all || newOwnerAccess.codes.has(normClient(code))
  const clientChecklist = newClientOwner
    ? clients.filter(c => showAllClients || newOwnerCanAccess(c.code))
    : []

  const removeClientOwner = (code: string) => {
    setForm(f => {
      const next = { ...f.client_owners }
      delete next[code]
      return { ...f, client_owners: next }
    })
  }
  const removeAllClientsOf = (uname: string) => {
    setForm(f => ({
      ...f,
      client_owners: Object.fromEntries(Object.entries(f.client_owners).filter(([, u]) => u !== uname)),
    }))
  }
  const addClientOwners = () => {
    setClientOwnerError('')
    if (!newClientOwner || newClientCodes.length === 0) {
      setClientOwnerError('Choose a person and tick at least one client.')
      return
    }
    const moved = newClientCodes.filter(code => {
      const key = clientOwnerKeyOf(code)
      return key && form.client_owners[key] !== newClientOwner
    })
    setForm(f => {
      const next = { ...f.client_owners }
      for (const code of newClientCodes) {
        const key = clientOwnerKeyOf(code, next)
        if (key) delete next[key] // one owner per client — moves it from the previous owner
        next[code] = newClientOwner
      }
      return { ...f, client_owners: next }
    })
    toast.success(`${personLabel(newClientOwner)} now owns ${newClientCodes.join(', ')}${moved.length ? ' (moved from previous owner)' : ''}`)
    setNewClientCodes([])
  }

  useEffect(() => {
    if (!isOpen) return
    if (initial) {
      setForm({
        stage_name:   initial.stage_name,
        stage_group:  initial.stage_group ?? '',
        owner_designation: initial.owner_designation ?? '',
        owner_username: initial.owner_username ?? '',
        client_owners: cleanClientOwners(initial.client_owners),
        clients: Array.isArray(initial.clients) ? initial.clients : [],
        group_email:  initial.group_email ?? '',
        sla_level1:   initial.sla_level1 != null ? String(initial.sla_level1) : '',
        sla_level2:   initial.sla_level2 != null ? String(initial.sla_level2) : '',
        sla_level3:   initial.sla_level3 != null ? String(initial.sla_level3) : '',
        pages_level1: initial.pages_level1 != null ? String(initial.pages_level1) : '',
        pages_level2: initial.pages_level2 != null ? String(initial.pages_level2) : '',
        pages_level3: initial.pages_level3 != null ? String(initial.pages_level3) : '',
        description:  initial.description ?? '',
        active_status: initial.active_status,
        role_names:   initial.roles ?? [],
        processing_actions: initial.processing_actions ?? [],
        handback_checklist: initial.handback_checklist ?? [],
        direct_move: Boolean(initial.direct_move),
        parallel_with_ma: Boolean(initial.parallel_with_ma),
        tat_rule: initial.tat_rule ?? legacyRule(initial) ?? emptyTatRule(),
        client_tat: { ...(initial.client_tat ?? {}) },
      })
    } else {
      setForm({ ...EMPTY_FORM, tat_rule: emptyTatRule(), client_tat: {} })
    }
    setErrors({})
    setNewGroupMode(false)
    setRoleSearch('')
    setActionSearch('')
    setRoleDropOpen(false)
    setShowAllOwners(false)
    setNewClientOwner('')
    setNewClientCodes([])
    setShowAllClients(false)
    setClientOwnerError('')
  }, [isOpen, initial])

  // Close dropdown on outside click
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (roleDropRef.current && !roleDropRef.current.contains(e.target as Node)) setRoleDropOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const validate = () => {
    const e: typeof errors = {}
    if (!form.stage_name.trim()) e.stage_name = 'Stage name is required'
    if (form.group_email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.group_email.trim())) e.group_email = 'Enter a valid email address'
    if (form.sla_level1 && Number(form.sla_level1) < 0) e.sla_level1 = 'Cannot be negative'
    if (form.sla_level2 && Number(form.sla_level2) < 0) e.sla_level2 = 'Cannot be negative'
    if (form.sla_level3 && Number(form.sla_level3) < 0) e.sla_level3 = 'Cannot be negative'
    if (form.pages_level1 && Number(form.pages_level1) < 0) e.pages_level1 = 'Cannot be negative'
    if (form.pages_level2 && Number(form.pages_level2) < 0) e.pages_level2 = 'Cannot be negative'
    if (form.pages_level3 && Number(form.pages_level3) < 0) e.pages_level3 = 'Cannot be negative'
    return e
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    const errs = validate()
    if (Object.keys(errs).length) { setErrors(errs); return }
    setSaving(true)
    try {
      const payload: StagePayload = {
        stage_name:   form.stage_name.trim(),
        stage_group:  form.stage_group.trim() || (initial ? null : undefined),
        owner_designation: form.owner_designation.trim() || (initial ? null : undefined),
        owner_username: form.owner_username.trim() || (initial ? null : undefined),
        client_owners: cleanClientOwners(form.client_owners),
        clients: form.clients,
        group_email: form.group_email.trim() || (initial ? null : undefined),
        sla_level1:   form.sla_level1 ? Number(form.sla_level1) : (initial ? null : undefined),
        sla_level2:   form.sla_level2 ? Number(form.sla_level2) : (initial ? null : undefined),
        sla_level3:   form.sla_level3 ? Number(form.sla_level3) : (initial ? null : undefined),
        pages_level1: form.pages_level1 ? Number(form.pages_level1) : (initial ? null : undefined),
        pages_level2: form.pages_level2 ? Number(form.pages_level2) : (initial ? null : undefined),
        pages_level3: form.pages_level3 ? Number(form.pages_level3) : (initial ? null : undefined),
        description:  form.description.trim() || (initial ? null : undefined),
        active_status: form.active_status,
        roles: form.role_names,
        processing_actions: form.processing_actions,
        // Empty rows are dropped; keys are filled from the label on the server.
        handback_checklist: form.handback_checklist
          .map(it => ({ ...it, label: it.label.trim() }))
          .filter(it => it.label),
        direct_move: form.direct_move,
        parallel_with_ma: form.parallel_with_ma,
        client_tat: form.client_tat,
      }
      if (tatRuleIsSet(form.tat_rule)) {
        // The server derives sla_level / pages_level from the rule.
        payload.tat_rule = form.tat_rule
        delete payload.sla_level1; delete payload.sla_level2; delete payload.sla_level3
        delete payload.pages_level1; delete payload.pages_level2; delete payload.pages_level3
      } else if (initial?.tat_rule) {
        payload.tat_rule = null
      }
      if (initial) {
        await stagesApi.update(initial.stage_name, payload)
        toast.success('Stage updated')
      } else {
        await stagesApi.create(payload)
        toast.success('Stage created')
      }
      onSaved()
      onClose()
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string | { msg?: string }[] } } })?.response?.data?.detail
      // 422 validation errors come back as a list (e.g. too many checklist items)
      const msg = Array.isArray(detail) ? detail.map(d => (d.msg ?? '').replace(/^Value error, /, '')).filter(Boolean).join(' ') : detail
      if (msg?.includes('already exists')) setErrors({ stage_name: 'Stage name already exists' })
      else toast.error(msg ?? 'Failed to save stage')
    } finally {
      setSaving(false)
    }
  }

  const toggleRole = (roleName: string) => {
    setForm(f => ({
      ...f,
      role_names: f.role_names.includes(roleName)
        ? f.role_names.filter(x => x !== roleName)
        : [...f.role_names, roleName],
    }))
  }

  const removeRole = (roleName: string) => {
    setForm(f => ({ ...f, role_names: f.role_names.filter(x => x !== roleName) }))
  }

  const toggleAction = (actionKey: string) => {
    setForm(f => ({
      ...f,
      processing_actions: f.processing_actions.includes(actionKey)
        ? f.processing_actions.filter(x => x !== actionKey)
        : [...f.processing_actions, actionKey]
    }))
  }

  const filteredRoles = allRoles.filter(r =>
    r.active_status && (
      r.role_name.toLowerCase().includes(roleSearch.toLowerCase()) ||
      r.team.toLowerCase().includes(roleSearch.toLowerCase())
    )
  )

  const filteredActions = definitions.filter(d => {
    const matchSearch = !actionSearch.trim() ||
      d.label.toLowerCase().includes(actionSearch.toLowerCase()) ||
      d.description.toLowerCase().includes(actionSearch.toLowerCase()) ||
      d.key.toLowerCase().includes(actionSearch.toLowerCase()) ||
      (d.category && d.category.toLowerCase().includes(actionSearch.toLowerCase()))
    return matchSearch
  })

  if (!isOpen) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" onClick={onClose} />
      <div className="relative bg-card rounded-2xl shadow-2xl border border-border flex w-full max-w-4xl max-h-[92vh] overflow-hidden">

        {/* ── Left: Form ── */}
        <div className="flex flex-col flex-1 min-w-0 overflow-y-auto">
          <div className="flex items-center justify-between px-6 py-4 border-b border-border flex-shrink-0">
            <h2 className="text-base font-semibold text-text">
              {initial ? 'Edit Stage' : 'Create New Stage'}
            </h2>
            <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-background text-muted hover:text-text transition-colors">
              <X size={16} />
            </button>
          </div>

          <form id="stage-form" onSubmit={handleSubmit} className="p-6 space-y-4">
            {errors.general && (
              <div className="flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-lg text-xs text-red-700">
                <AlertCircle size={14} className="flex-shrink-0" />
                <span>{errors.general}</span>
              </div>
            )}

            {/* Stage Name */}
            <div>
              <label className="block text-xs font-semibold text-text mb-1 uppercase tracking-wider">
                Stage Name <span className="text-red-500">*</span>
              </label>
              <input
                type="text"
                value={form.stage_name}
                onChange={e => setForm(f => ({ ...f, stage_name: e.target.value }))}
                placeholder="e.g. Pre-editing, XML Conversion, Typesetting"
                className={`w-full px-3 py-2 text-sm bg-background border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary ${
                  errors.stage_name ? 'border-red-400' : 'border-border'
                }`}
              />
              {errors.stage_name && <p className="text-xs text-red-500 mt-1">{errors.stage_name}</p>}
            </div>

            {/* Stage group */}
            <div>
              <label htmlFor="stage-group" className="block text-xs font-semibold text-text mb-1 uppercase tracking-wider">
                Stage group
              </label>
              {newGroupMode ? (
                <div className="flex gap-2">
                  <input
                    id="stage-group"
                    data-testid="stage-group-new"
                    type="text"
                    autoFocus
                    maxLength={100}
                    value={form.stage_group}
                    onChange={e => setForm(f => ({ ...f, stage_group: e.target.value }))}
                    placeholder="New group name, e.g. Copyediting"
                    className="flex-1 px-3 py-2 text-sm bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
                  />
                  <button type="button" onClick={() => { setNewGroupMode(false); setForm(f => ({ ...f, stage_group: initial?.stage_group ?? '' })) }}
                    className="px-3 py-2 text-xs border border-border rounded-lg hover:bg-surface-hover">
                    Cancel
                  </button>
                </div>
              ) : (
                <select
                  id="stage-group"
                  data-testid="stage-group-select"
                  value={form.stage_group}
                  onChange={e => {
                    if (e.target.value === NEW_GROUP) { setNewGroupMode(true); setForm(f => ({ ...f, stage_group: '' })); return }
                    setForm(f => ({ ...f, stage_group: e.target.value }))
                  }}
                  className="w-full px-3 py-2 text-sm bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
                >
                  <option value="">No group (shows as its own row)</option>
                  {groupChoices.map(g => <option key={g} value={g}>{g}</option>)}
                  <option value={NEW_GROUP}>+ New group…</option>
                </select>
              )}
              <p className="text-[11px] text-muted mt-1">
                The planning page shows one row per group; expand it to see its stages. A workflow can put this stage in a different group.
              </p>
            </div>

            {/* Clients */}
            <div data-testid="stage-clients">
              <label htmlFor="stage-clients-add" className="block text-xs font-semibold text-text uppercase tracking-wider mb-1">
                Clients
              </label>
              <p className="text-[11px] text-muted mb-1.5">
                Which clients use this stage. Their projects can add it with Edit stages. Leave empty for every client.
              </p>
              <div className="flex flex-wrap items-center gap-1.5 mb-1.5">
                {form.clients.length === 0 && (
                  <span className="text-[11px] px-2 py-0.5 rounded-full bg-background border border-border text-muted">All clients</span>
                )}
                {form.clients.map(code => (
                  <span key={code} className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-primary/10 text-primary border border-primary/20">
                    {code}{clientNameOf(code) ? ` · ${clientNameOf(code)}` : ''}
                    <button
                      type="button"
                      aria-label={`Remove ${code}`}
                      onClick={() => setForm(f => ({ ...f, clients: f.clients.filter(x => x !== code) }))}
                      className="hover:text-danger"
                    >
                      <X size={11} />
                    </button>
                  </span>
                ))}
              </div>
              <select
                id="stage-clients-add"
                value=""
                onChange={e => {
                  const code = e.target.value
                  if (code) setForm(f => (f.clients.some(x => normClient(x) === normClient(code)) ? f : { ...f, clients: [...f.clients, code] }))
                }}
                className="w-full px-3 py-2 text-sm bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
              >
                <option value="">+ Add client…</option>
                {clients.filter(c => c.code.trim() && !form.clients.some(x => normClient(x) === normClient(c.code))).map(c => (
                  <option key={c.code} value={c.code}>{c.code}{c.name ? ` · ${c.name}` : ''}</option>
                ))}
              </select>
            </div>

            {/* Owner Role */}
            <div>
              <div className="flex items-center justify-between mb-1">
                <label htmlFor="stage-owner-role" className="block text-xs font-semibold text-text uppercase tracking-wider">
                  Owner Role
                </label>
                {form.owner_designation && (
                  <button
                    type="button"
                    onClick={() => setForm(f => ({ ...f, owner_designation: '' }))}
                    className="text-[11px] text-muted hover:text-danger flex items-center gap-0.5"
                  >
                    <X size={12} /> Clear
                  </button>
                )}
              </div>
              <p className="text-[11px] text-muted mb-1.5">Role (User Management) that owns this stage.</p>
              <select
                id="stage-owner-role"
                value={form.owner_designation}
                onChange={e => setForm(f => ({ ...f, owner_designation: e.target.value }))}
                className="w-full px-3 py-2 text-sm bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
              >
                <option value="">— Select role —</option>
                {!ownerRoleIsKnown && (
                  <option value={form.owner_designation}>{form.owner_designation} (not a role)</option>
                )}
                {availableRoles.map(r => (
                  <option key={r} value={r}>{r}</option>
                ))}
              </select>
              {!ownerRoleIsKnown && (
                <p className="mt-1 text-[11px] text-amber-700">
                  Saved value "{form.owner_designation}" is not a role in User Management — pick a role to replace it.
                </p>
              )}
            </div>

            {/* Stage owner (default) */}
            <div>
              <div className="flex items-center justify-between mb-1">
                <label htmlFor="stage-owner-person" className="block text-xs font-semibold text-text uppercase tracking-wider">
                  Stage owner (default)
                </label>
                <label className="flex items-center gap-1.5 text-[11px] text-muted cursor-pointer">
                  <input
                    type="checkbox"
                    checked={showAllOwners}
                    onChange={e => setShowAllOwners(e.target.checked)}
                    className="rounded border-border"
                  />
                  Show all users
                </label>
              </div>
              <p className="text-[11px] text-muted mb-1.5">
                Gets this stage's emails for every client not listed below.
                {!showAllOwners && ' Listing active users with the selected Owner Role.'}
              </p>
              <select
                id="stage-owner-person"
                value={form.owner_username}
                onChange={e => setForm(f => ({ ...f, owner_username: e.target.value }))}
                className="w-full px-3 py-2 text-sm bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
              >
                <option value="">— Not set —</option>
                <option value={PROJECT_PM_OWNER}>{PROJECT_PM_OWNER_LABEL}</option>
                {savedOwnerOutsideList && (
                  <option value={form.owner_username}>
                    {savedOwnerUser
                      ? `${userDisplayName(savedOwnerUser)} · ${savedOwnerUser.email || 'no email'} (${savedOwnerUser.role || 'no role'})`
                      : `${form.owner_username} (not an active user)`}
                  </option>
                )}
                {ownerCandidates.map(u => (
                  <option key={u.user_name} value={u.user_name}>
                    {userDisplayName(u)} · {u.email || 'no email'}{showAllOwners ? ` (${u.role || 'no role'})` : ''}
                  </option>
                ))}
              </select>
              {!showAllOwners && form.owner_designation.trim() && ownerCandidates.length === 0 && (
                <p className="mt-1 text-[11px] text-muted">
                  No active users have the role "{form.owner_designation}". Tick "Show all users" to pick anyone.
                </p>
              )}
              {!form.owner_username && (
                <p className="mt-1 text-[11px] text-amber-700">⚠ Not set — only the group email will receive this stage's emails.</p>
              )}
            </div>

            {/* Owner by client */}
            <div data-testid="owner-by-client">
              <p className="block text-xs font-semibold text-text uppercase tracking-wider mb-1">Owner by client</p>
              <p className="text-[11px] text-muted mb-1.5">
                Pick a person and tick all the clients they handle. A person can own many clients; each client has one owner.
              </p>
              <div className="border border-border rounded-lg overflow-hidden">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="bg-background border-b border-border">
                      <th className="text-left px-2 py-1.5 text-[10px] font-semibold text-muted uppercase tracking-wider w-[34%]">Stage owner</th>
                      <th className="text-left px-2 py-1.5 text-[10px] font-semibold text-muted uppercase tracking-wider">Clients</th>
                      <th className="w-8"></th>
                    </tr>
                  </thead>
                  <tbody>
                    {clientOwnerGroups.length === 0 ? (
                      <tr>
                        <td colSpan={3} className="px-2 py-2 text-muted">No client-specific owners. Every client uses the default.</td>
                      </tr>
                    ) : clientOwnerGroups.map(([uname, codes]) => {
                      const u = users.find(x => x.user_name === uname)
                      return (
                        <tr key={uname} data-testid={`client-owner-row-${uname}`} className="border-b border-border/50 last:border-0">
                          <td className="px-2 py-1.5 align-top">
                            <p className="font-semibold text-text">{personLabel(uname)}</p>
                            <p className="text-[10.5px] text-muted">{u ? (u.email || 'no email') : 'not an active user'}</p>
                          </td>
                          <td className="px-2 py-1.5">
                            <div className="flex flex-wrap gap-1">
                              {codes.map(code => (
                                <span
                                  key={code}
                                  title={clientNameOf(code) || code}
                                  className="inline-flex items-center gap-1 text-[11px] rounded-full px-2 py-0.5 bg-teal-50 text-teal-800 font-semibold"
                                >
                                  {code}
                                  <button
                                    type="button"
                                    onClick={() => removeClientOwner(code)}
                                    aria-label={`Remove ${code}`}
                                    title={`Remove ${code}`}
                                    className="text-red-600 hover:text-red-800"
                                  >
                                    ✕
                                  </button>
                                </span>
                              ))}
                            </div>
                          </td>
                          <td className="px-1 py-1.5 text-center">
                            <button
                              type="button"
                              onClick={() => removeAllClientsOf(uname)}
                              aria-label={`Remove all of ${personLabel(uname)}'s clients`}
                              title={`Remove all of ${personLabel(uname)}'s clients`}
                              className="text-red-600 hover:text-red-800"
                            >
                              🗑
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              {/* Add row: person first, then their clients */}
              <div className="flex items-start gap-2 mt-2">
                <select
                  aria-label="Choose person"
                  value={newClientOwner}
                  onChange={e => { setNewClientOwner(e.target.value); setNewClientCodes([]); setClientOwnerError('') }}
                  className="flex-1 min-w-0 px-2 py-1.5 text-xs bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary"
                >
                  <option value="">Choose person…</option>
                  {ownerCandidates.map(u => (
                    <option key={u.user_name} value={u.user_name}>
                      {userDisplayName(u)} · {u.email || 'no email'}{showAllOwners ? ` (${u.role || 'no role'})` : ''}
                    </option>
                  ))}
                </select>
                <div className="flex-[1.4] min-w-0">
                  <div
                    data-testid="client-owner-checklist"
                    className="border border-border rounded-lg px-2 py-1.5 max-h-32 overflow-y-auto bg-background"
                  >
                    {!newClientOwner ? (
                      <p className="text-[11px] text-muted">Choose a person first. Their clients from Customer access appear here.</p>
                    ) : (
                      <>
                        {clientChecklist.length === 0 && (
                          <p className="text-[11px] text-amber-700">
                            This person has no clients in Customer access. Tick "Show all clients" or update their access in User Management.
                          </p>
                        )}
                        {clientChecklist.map(c => {
                          const ownerKey = clientOwnerKeyOf(c.code)
                          const currentOwner = ownerKey ? form.client_owners[ownerKey] : ''
                          return (
                            <label key={c.code} className="flex items-center gap-1.5 text-[11.5px] cursor-pointer">
                              <input
                                type="checkbox"
                                aria-label={c.code}
                                checked={newClientCodes.includes(c.code)}
                                onChange={e => setNewClientCodes(prev => e.target.checked
                                  ? [...prev, c.code]
                                  : prev.filter(x => x !== c.code))}
                                className="rounded border-border"
                              />
                              <span className="font-semibold text-text">{c.code}</span>
                              {c.name && <span className="text-muted truncate">{c.name}</span>}
                              {currentOwner && <span className="text-amber-700">(now {personLabel(currentOwner)})</span>}
                              {!newOwnerCanAccess(c.code) && <span className="text-red-600">· no access</span>}
                            </label>
                          )
                        })}
                      </>
                    )}
                  </div>
                  <label className="flex items-center gap-1.5 text-[11px] text-muted cursor-pointer mt-0.5">
                    <input
                      type="checkbox"
                      checked={showAllClients}
                      onChange={e => setShowAllClients(e.target.checked)}
                      className="rounded border-border"
                    />
                    Show all clients (not only this person's Customer access)
                  </label>
                </div>
                <button
                  type="button"
                  onClick={addClientOwners}
                  className="flex-shrink-0 px-3 py-1.5 text-xs font-semibold rounded-lg bg-primary text-white hover:bg-primary/90"
                >
                  ＋ Add
                </button>
              </div>
              {clientOwnerError && <p className="mt-1 text-[11px] text-red-600">{clientOwnerError}</p>}
            </div>

            {/* Team group email (distribution list) */}
            <div>
              <label htmlFor="stage-group-email" className="block text-xs font-semibold text-text mb-1 uppercase tracking-wider">
                Team group email
              </label>
              <p className="text-[11px] text-muted mb-2">Copied on assignment emails and used for hand-offs into this stage (e.g. copyediting-team@s4carlisle.com)</p>
              <input
                id="stage-group-email"
                type="email"
                value={form.group_email}
                onChange={e => setForm(f => ({ ...f, group_email: e.target.value }))}
                placeholder="team-list@s4carlisle.com"
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm"
              />
              {errors.group_email && <p className="mt-1 text-xs text-red-600">{errors.group_email}</p>}
            </div>

            {/* TAT (replaces SLA days + Pages by level) */}
            <div>
              <label className="block text-xs font-semibold text-text mb-1 uppercase tracking-wider">
                TAT (turnaround) by level
              </label>
              <p className="text-[11px] text-muted mb-2">How this stage's days are worked out. Working days only (Sundays, 2nd/4th Saturdays and holidays are skipped).</p>
              <TatRuleEditor value={form.tat_rule} onChange={rule => setForm(f => ({ ...f, tat_rule: rule }))} />
            </div>

            {/* TAT by client */}
            <div>
              <p className="block text-xs font-semibold text-text uppercase tracking-wider mb-1">TAT by client</p>
              <p className="text-[11px] text-muted mb-1.5">A client listed here uses its own TAT for this stage; every other client uses the TAT above.</p>
              <ClientTatEditor value={form.client_tat} onChange={client_tat => setForm(f => ({ ...f, client_tat }))} clients={clients} />
            </div>

            {/* Description */}
            <div>
              <label className="block text-xs font-semibold text-text mb-1 uppercase tracking-wider">
                Description
              </label>
              <textarea
                rows={2}
                value={form.description}
                onChange={e => setForm(f => ({ ...f, description: e.target.value }))}
                placeholder="Optional description of stage responsibilities and deliverables…"
                className="w-full px-3 py-2 text-sm bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary resize-none"
              />
            </div>

            {/* Active Status */}
            <div className="flex items-center justify-between p-3 bg-background rounded-lg border border-border">
              <div>
                <p className="text-xs font-semibold text-text">Active Stage</p>
                <p className="text-[11px] text-muted">Inactive stages cannot be assigned to new projects</p>
              </div>
              <Toggle checked={form.active_status} onChange={checked => setForm(f => ({ ...f, active_status: checked }))} />
            </div>

            {/* Mapped Roles */}
            <div>
              <label className="block text-xs font-semibold text-text mb-1 uppercase tracking-wider">
                Mapped Roles ({form.role_names.length})
              </label>
              <div className="relative" ref={roleDropRef}>
                <button
                  type="button"
                  onClick={() => setRoleDropOpen(o => !o)}
                  className="w-full flex items-center justify-between px-3 py-2 text-sm bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30"
                >
                  <span className={form.role_names.length ? 'text-text' : 'text-muted'}>
                    {form.role_names.length ? `${form.role_names.length} role(s) selected` : 'Select roles…'}
                  </span>
                  <ChevronDown size={14} className="text-muted" />
                </button>

                {roleDropOpen && (
                  <div className="absolute z-10 left-0 right-0 mt-1 bg-card border border-border rounded-xl shadow-lg">
                    <div className="p-2 border-b border-border">
                      <div className="relative">
                        <Search size={13} className="absolute left-2.5 top-2 text-muted" />
                        <input value={roleSearch} onChange={e => setRoleSearch(e.target.value)}
                          className="w-full pl-7 pr-3 py-1.5 text-xs bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30"
                          placeholder="Search roles…" />
                      </div>
                    </div>
                    <div className="max-h-40 overflow-y-auto">
                      {filteredRoles.length === 0
                        ? <p className="px-3 py-3 text-xs text-muted text-center">No roles found</p>
                        : filteredRoles.map(r => (
                          <button key={r.id} type="button"
                            onClick={() => toggleRole(r.role_name)}
                            className="w-full flex items-center gap-2 px-3 py-2 text-xs text-text hover:bg-background transition-colors">
                            <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center flex-shrink-0 ${form.role_names.includes(r.role_name) ? 'bg-primary border-primary' : 'border-border'}`}>
                              {form.role_names.includes(r.role_name) && <span className="text-white text-[8px] font-bold leading-none">✓</span>}
                            </span>
                            <span className="flex-1 text-left">{r.role_name}</span>
                            <span className="text-[10px] text-muted">{r.team}</span>
                          </button>
                        ))
                      }
                    </div>
                  </div>
                )}
              </div>

              {form.role_names.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {form.role_names.map(roleName => (
                    <span key={roleName}
                      className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-border bg-background text-xs text-text">
                      {roleName}
                      <button type="button" onClick={() => removeRole(roleName)}
                        className="text-muted hover:text-red-500 transition-colors">
                        <X size={11} />
                      </button>
                    </span>
                  ))}
                </div>
              )}
            </div>

            {/* ── Allowed Processing Actions ── */}
            <div className="pt-2 border-t border-border/50 space-y-2">
              <div className="flex items-center justify-between">
                <div>
                  <label className="block text-xs font-semibold text-text uppercase tracking-wider">
                    Allowed Processing Actions ({form.processing_actions.length})
                  </label>
                  <p className="text-[11px] text-muted mt-0.5">
                    Select file tools and review actions visible when chapters are in this stage.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setForm(f => ({ ...f, processing_actions: definitions.map(d => d.key) }))}
                    className="text-[11px] font-medium text-primary hover:underline"
                  >
                    Select All
                  </button>
                  <span className="text-muted text-[10px]">•</span>
                  <button
                    type="button"
                    onClick={() => setForm(f => ({ ...f, processing_actions: [] }))}
                    className="text-[11px] font-medium text-muted hover:underline hover:text-danger"
                  >
                    Clear
                  </button>
                </div>
              </div>

              {/* Action Search */}
              <div className="pt-1">
                <div className="relative">
                  <Search size={12} className="absolute left-2.5 top-2 text-muted" />
                  <input
                    type="text"
                    value={actionSearch}
                    onChange={e => setActionSearch(e.target.value)}
                    placeholder="Search actions…"
                    className="w-full pl-7 pr-3 py-1 text-xs bg-background border border-border rounded-md text-text focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                </div>
              </div>

              {/* Action Selection Grid */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-52 overflow-y-auto p-1 bg-background/30 rounded-xl border border-border/50">
                {filteredActions.map(action => {
                  const isSelected = form.processing_actions.includes(action.key)
                  return (
                    <button
                      key={action.key}
                      type="button"
                      onClick={() => toggleAction(action.key)}
                      className={`flex items-start gap-2.5 p-2 rounded-lg border text-left transition-all ${
                        isSelected
                          ? 'bg-primary/10 border-primary text-text shadow-xs'
                          : 'bg-card border-border text-muted hover:text-text hover:bg-background'
                      }`}
                    >
                      <span className={`w-4 h-4 mt-0.5 rounded border flex items-center justify-center flex-shrink-0 ${
                        isSelected ? 'bg-primary border-primary text-white' : 'border-border'
                      }`}>
                        {isSelected && <Check size={10} />}
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <p className={`text-xs font-semibold leading-tight ${isSelected ? 'text-primary' : 'text-text'}`}>
                            {action.label}
                          </p>
                          {action.category && (
                            <span className="text-[9px] px-1 py-0.2 rounded bg-surface border border-border text-muted">
                              {action.category}
                            </span>
                          )}
                          {(action.key === 'indesignToXhtml' || action.key === 'xhtmlToIndesign') && (
                            <span className="text-[9px] px-1 py-0.2 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">
                              Proof folder
                            </span>
                          )}
                        </div>
                        <p className="text-[10px] font-mono text-muted truncate mt-0.5">{action.key}</p>
                      </div>
                    </button>
                  )
                })}
              </div>
            </div>

            {/* ── Direct move (single-person stage) ── */}
            <div className="pt-2 border-t border-border/50 flex items-start justify-between gap-3">
              <div>
                <label className="block text-xs font-semibold text-text uppercase tracking-wider">Direct move — single person, no QA</label>
                <p className="text-[11px] text-muted mt-0.5">
                  On: no assign / hand back / QA in this stage — the stage owner just moves chapters to the next stage (like Group Proceed).
                  Off: worker + QA flow.
                </p>
              </div>
              <Toggle checked={form.direct_move} onChange={checked => setForm(f => ({ ...f, direct_move: checked }))} />
            </div>

            <div className="pt-2 border-t border-border/50 flex items-start justify-between gap-3" data-testid="parallel-with-ma">
              <div>
                <label className="block text-xs font-semibold text-text uppercase tracking-wider">Runs before the workflow, in parallel with MA</label>
                <p className="text-[11px] text-muted mt-0.5">
                  On: when the PM sends inputs to MA, this stage also gets a task on the same files (2 working days), owned by
                  this stage&apos;s owner for the client, who is added to the MA mail. For the clients above (none = every client).
                  Stage names with &quot;Art&quot; read the art files; others read the text files. The workflow&apos;s own copy is skipped.
                </p>
              </div>
              <Toggle checked={form.parallel_with_ma} onChange={checked => setForm(f => ({ ...f, parallel_with_ma: checked }))} />
            </div>

            {/* ── Hand-back checklist (not used in direct-move stages) ── */}
            {form.direct_move ? (
              <p className="pt-2 border-t border-border/50 text-[11px] text-muted">Hand-back checklist isn&apos;t used in a direct-move stage.</p>
            ) : (
              <HandbackChecklistEditor
                value={form.handback_checklist}
                onChange={next => setForm(f => ({ ...f, handback_checklist: next }))}
              />
            )}
          </form>

          <div className="px-6 py-4 border-t border-border flex justify-end gap-2 flex-shrink-0 bg-background/50">
            <button type="button" onClick={onClose}
              className="px-4 py-2 text-sm rounded-lg border border-border text-text hover:bg-background transition-colors">
              Cancel
            </button>
            <button type="submit" form="stage-form" disabled={saving}
              className="px-4 py-2 text-sm rounded-lg bg-primary text-white hover:bg-primary/90 disabled:opacity-50 transition-colors">
              {saving ? 'Saving…' : initial ? 'Update Stage' : 'Create Stage'}
            </button>
          </div>
        </div>

        {/* ── Right: Live Preview ── */}
        <div className="w-72 flex-shrink-0 border-l border-border bg-background flex flex-col">
          <div className="px-4 py-3.5 border-b border-border">
            <p className="text-xs font-semibold uppercase tracking-wider text-muted">Live Preview</p>
          </div>
          <div className="p-4 flex-1 overflow-y-auto space-y-3">
            <div className="bg-card rounded-xl border border-border p-3 space-y-2.5 shadow-xs">
              <div className="flex items-center gap-2">
                <div className="w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0"
                  style={{ backgroundColor: 'color-mix(in srgb, var(--color-primary) 12%, white)', color: 'var(--color-primary)' }}>
                  <Layers size={13} />
                </div>
                <p className="text-xs font-semibold text-text truncate">
                  {form.stage_name || <span className="text-muted italic">Stage Name</span>}
                </p>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {tatRuleIsSet(form.tat_rule) && (
                  <>
                    <TatKindChip kind={form.tat_rule.kind} />
                    {[0, 1, 2].map(i => {
                      const txt = tatSummary(form.tat_rule, i)
                      const cls = ['bg-blue-50 text-blue-700 border-blue-200', 'bg-amber-50 text-amber-700 border-amber-200', 'bg-red-50 text-red-700 border-red-200'][i]
                      return txt ? (
                        <span key={i} className={`text-[10px] px-1.5 py-0.5 rounded border font-medium flex items-center gap-0.5 ${cls}`}>
                          <Clock size={8} /> L{i + 1}: {txt}
                        </span>
                      ) : null
                    })}
                  </>
                )}
                <StatusPill active={form.active_status} />
              </div>

              <div data-testid="preview-owner">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1">Owner</p>
                <p className="text-[11px] text-text">
                  {form.owner_designation || <span className="text-muted italic">No role</span>}
                  {' · '}
                  {ownerPreviewLabel
                    ? <span className="font-semibold">{ownerPreviewLabel}</span>
                    : <span className="text-amber-700 font-semibold">⚠ Not set</span>}
                </p>
                {savedOwnerUser?.email && <p className="text-[10px] text-muted truncate">{savedOwnerUser.email}</p>}
                <ClientOwnersBadge clientOwners={form.client_owners} users={users} testId="preview-client-owners" />
                {form.group_email.trim() && <p className="text-[10px] text-indigo-700 font-mono truncate">{form.group_email.trim()}</p>}
              </div>

              {form.role_names.length > 0 && (
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1.5">Mapped Roles</p>
                  <div className="flex flex-wrap gap-1">
                    {form.role_names.map(roleName => (
                      <span key={roleName} className="text-[10px] px-1.5 py-0.5 rounded bg-primary/10 text-primary border border-primary/20 font-medium">
                        {roleName}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {/* Live Preview Allowed Actions */}
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1.5 flex items-center gap-1">
                  <Sliders size={10} /> Allowed Actions ({form.processing_actions.length})
                </p>
                {form.processing_actions.length === 0 ? (
                  <p className="text-[11px] text-muted italic">No actions configured</p>
                ) : (
                  <div className="flex flex-wrap gap-1 max-h-36 overflow-y-auto">
                    {form.processing_actions.map(actionKey => {
                      const def = definitions.find(d => d.key === actionKey)
                      return (
                        <span key={actionKey} className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-800 border border-emerald-200 font-medium">
                          {def?.label || actionKey}
                        </span>
                      )
                    })}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Expanded Stage Row ─────────────────────────────────────────────────────────

function ExpandedStageRow({ stage, definitions, users }: { stage: Stage; definitions: ProcessingActionDefinition[]; users: User[] }) {
  const ownerLabel = stageOwnerLabel(stage.owner_username, users)
  const ownerEmail = users.find(u => u.user_name === stage.owner_username)?.email
  const hasLevels = stage.sla_level1 != null || stage.sla_level2 != null || stage.sla_level3 != null
  const hasPageLevels = stage.pages_level1 != null || stage.pages_level2 != null || stage.pages_level3 != null
  const stageActions = stage.processing_actions || []

  return (
    <tr>
      <td colSpan={10} className="bg-background/40 border-b border-border/50">
        <div className="px-12 py-3.5 space-y-3">
          {stage.owner_designation && (
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1">Owner Role</p>
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 text-xs font-semibold">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                {stage.owner_designation}
              </span>
            </div>
          )}

          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1">Stage owner (person) · Group email</p>
            <p className="text-xs text-text">
              {ownerLabel
                ? <span className="font-semibold">{ownerLabel}{ownerEmail ? ` (${ownerEmail})` : ''}</span>
                : <span className="text-amber-700 font-semibold">⚠ Not set</span>}
              {' · '}
              {stage.group_email
                ? <span className="font-mono text-indigo-700">{stage.group_email}</span>
                : <span className="text-muted">no group email</span>}
            </p>
            {clientOwnerLines(stage.client_owners, users).length > 0 && (
              <p className="text-xs text-text mt-0.5">
                <span className="text-muted">Client owners: </span>
                {clientOwnerLines(stage.client_owners, users).join(', ')}
              </p>
            )}
          </div>

          {stage.description && (
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1">Description</p>
              <p className="text-xs text-text">{stage.description}</p>
            </div>
          )}

          {(hasLevels || hasPageLevels) && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {hasLevels && (
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1.5 flex items-center gap-1">
                    <Clock size={10} /> SLA by Level (Turnaround)
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {stage.sla_level1 != null && (
                      <span className="text-[10px] px-2 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200 font-medium">Level 1: {stage.sla_level1} days</span>
                    )}
                    {stage.sla_level2 != null && (
                      <span className="text-[10px] px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 font-medium">Level 2: {stage.sla_level2} days</span>
                    )}
                    {stage.sla_level3 != null && (
                      <span className="text-[10px] px-2 py-0.5 rounded bg-red-50 text-red-700 border border-red-200 font-medium">Level 3: {stage.sla_level3} days</span>
                    )}
                  </div>
                </div>
              )}

              {hasPageLevels && (
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1.5 flex items-center gap-1">
                    <FileText size={10} /> Target Pages by Level (Norms)
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {stage.pages_level1 != null && (
                      <span className="text-[10px] px-2 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200 font-medium">Level 1: {stage.pages_level1} pages</span>
                    )}
                    {stage.pages_level2 != null && (
                      <span className="text-[10px] px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 font-medium">Level 2: {stage.pages_level2} pages</span>
                    )}
                    {stage.pages_level3 != null && (
                      <span className="text-[10px] px-2 py-0.5 rounded bg-red-50 text-red-700 border border-red-200 font-medium">Level 3: {stage.pages_level3} pages</span>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {stage.roles.length === 0 ? (
            <p className="text-xs text-muted italic">No roles mapped to this stage</p>
          ) : (
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-2 flex items-center gap-1">
                <Layers size={10} /> Mapped Roles ({stage.roles.length})
              </p>
              <div className="flex flex-wrap gap-2">
                {stage.roles.map(roleName => (
                  <span key={roleName} className="px-2.5 py-1 rounded-lg border border-border bg-card text-xs text-text font-medium">
                    {roleName}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Allowed Processing Actions */}
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-2 flex items-center gap-1">
              <Sliders size={10} /> Allowed Processing Actions ({stageActions.length})
            </p>
            {stageActions.length === 0 ? (
              <p className="text-xs text-muted italic">No processing actions configured</p>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {stageActions.map(actionKey => {
                  const def = definitions.find(d => d.key === actionKey)
                  return (
                    <span key={actionKey} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-border bg-card text-xs text-text font-medium shadow-2xs">
                      <span className="w-1.5 h-1.5 rounded-full bg-primary" />
                      <span>{def?.label || actionKey}</span>
                      {(actionKey === 'indesignToXhtml' || actionKey === 'xhtmlToIndesign') && (
                        <span className="text-[9px] px-1 py-0.2 rounded bg-emerald-50 text-emerald-700 border border-emerald-200 font-normal">
                          Proof
                        </span>
                      )}
                    </span>
                  )
                })}
              </div>
            )}
          </div>
        </div>
      </td>
    </tr>
  )
}

// ── Main Page ──────────────────────────────────────────────────────────────────

export function StageManagement() {
  const navigate = useNavigate()
  const { definitions, fetchMapping } = useStageActionsStore()

  const [activeTab, setActiveTab] = useState<'stages' | 'actions'>('stages')
  const [stages, setStages] = useState<Stage[]>([])
  const [roles, setRoles] = useState<RolesMaster[]>([])
  const [loading, setLoading] = useState(true)

  // Stages table state
  const [stageSearch, setStageSearch] = useState('')
  const [stageStatusFilter, setStageStatusFilter] = useState('')
  const [stageGroupFilter, setStageGroupFilter] = useState('')
  const [stageClientFilter, setStageClientFilter] = useState('')
  const [expandedStage, setExpandedStage] = useState<number | null>(null)

  // Modals
  const [stageModalOpen, setStageModalOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [editingStage, setEditingStage] = useState<Stage | null>(null)
  const [stageStatusLoading, setStageStatusLoading] = useState<number | null>(null)
  const [roleOptions, setRoleOptions] = useState<string[]>([])
  const [users, setUsers] = useState<User[]>([])
  const [clientOptions, setClientOptions] = useState<ClientOption[]>([])
  const [searchParams, setSearchParams] = useSearchParams()

  const loadAll = useCallback(async () => {
    try {
      const [s, r, u, c] = await Promise.all([
        stagesApi.list(),
        rolesApi.listActive(),
        usersApi.list().catch(() => [] as User[]),
        clientsApi.list().catch(() => [] as Client[]),
      ])
      setStages(s)
      setRoles(r)
      setUsers(u || [])

      // Owner-by-client options: active clients, code = division, de-duplicated case-/space-insensitively.
      const seenClients = new Set<string>()
      const opts: ClientOption[] = []
      for (const cl of c || []) {
        const code = (cl.division ?? '').trim()
        if (!code || cl.active_status === false || seenClients.has(normClient(code))) continue
        seenClients.add(normClient(code))
        opts.push({ code, name: (cl.company || cl.name_company || '').trim() })
      }
      setClientOptions(opts.sort((a, b) => a.code.localeCompare(b.code)))

      // Owner Role options: roles only (Roles master + roles in use on users), de-duplicated case-insensitively.
      const byKey = new Map<string, string>()
      for (const name of [
        ...(r || []).map((role: RolesMaster) => role.role_name),
        ...(u || []).map((user: User) => user.role),
      ]) {
        const t = (name ?? '').trim()
        if (t && !byKey.has(normRole(t))) byKey.set(normRole(t), t)
      }
      setRoleOptions(Array.from(byKey.values()).sort((a, b) => a.localeCompare(b)))
      await fetchMapping(true)
    } catch {
      toast.error('Failed to load stage data')
    } finally {
      setLoading(false)
    }
  }, [fetchMapping])

  useEffect(() => { loadAll() }, [loadAll])

  // Deep link from Transition Notifications: /settings/stages?edit=<stage name> opens that stage's editor.
  const editParam = searchParams.get('edit')
  useEffect(() => {
    if (!editParam || loading) return
    const target = stages.find(s => s.stage_name.trim().toLowerCase() === editParam.trim().toLowerCase())
    if (target) {
      setActiveTab('stages')
      setEditingStage(target)
      setStageModalOpen(true)
    } else {
      toast.error(`Stage "${editParam}" not found`)
    }
    const next = new URLSearchParams(searchParams)
    next.delete('edit')
    setSearchParams(next, { replace: true })
  }, [editParam, loading, stages, searchParams, setSearchParams])

  // Stage groups in use (Stage group filter + the editor's dropdown)
  const groupNames = useMemo(() => {
    const byKey = new Map<string, string>()
    for (const s of stages) {
      const g = (s.stage_group ?? '').trim()
      if (g && !byKey.has(g.toLowerCase())) byKey.set(g.toLowerCase(), g)
    }
    return Array.from(byKey.values()).sort((a, b) => a.localeCompare(b))
  }, [stages])

  // Filtered stages
  const filteredStages = stages.filter(s =>
    s.stage_name.toLowerCase().includes(stageSearch.toLowerCase()) &&
    (!stageStatusFilter || (stageStatusFilter === 'active' ? s.active_status : !s.active_status)) &&
    (!stageGroupFilter
      || (stageGroupFilter === NO_GROUP_FILTER
        ? !(s.stage_group ?? '').trim()
        : (s.stage_group ?? '').trim().toLowerCase() === stageGroupFilter.toLowerCase())) &&
    (!stageClientFilter
      || (stageClientFilter === ANY_CLIENT_FILTER
        ? !(s.clients ?? []).length
        : (s.clients ?? []).some(c => normClient(c) === normClient(stageClientFilter))))
  )

  // Rounds ("Design correction · Round 2") right after their original
  const listedStages = useMemo(() => {
    const rounds = new Map<string, Stage[]>()
    for (const s of filteredStages) if (s.round_of) rounds.set(s.round_of, [...(rounds.get(s.round_of) ?? []), s])
    const shown = new Set(filteredStages.map(s => s.stage_name))
    const out: Stage[] = []
    for (const s of filteredStages) {
      if (s.round_of && shown.has(s.round_of)) continue
      out.push(s)
      out.push(...(rounds.get(s.stage_name) ?? []).sort((a, b) => (a.round_no ?? 0) - (b.round_no ?? 0)))
    }
    return out
  }, [filteredStages])

  const handleToggleStageStatus = async (stage: Stage) => {
    setStageStatusLoading(stage.id)
    try {
      await stagesApi.setStatus(stage.stage_name, !stage.active_status)
      toast.success(`Stage ${stage.active_status ? 'deactivated' : 'activated'}`)
      loadAll()
    } catch { toast.error('Failed to update status') }
    finally { setStageStatusLoading(null) }
  }

  return (
    <div className="space-y-5 max-w-full">
      {/* ── Page header ── */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <button onClick={() => navigate('/settings')}
            className="p-1.5 rounded-lg text-muted hover:bg-card hover:text-text transition-colors">
            <ChevronLeft size={18} />
          </button>
          <div>
            <h2 className="text-xl font-bold text-text">Stage Management</h2>
            <p className="text-sm text-muted mt-0.5">Define workflow stages, role mappings, and allowed processing actions</p>
          </div>
        </div>

        {activeTab === 'stages' && (
          <div className="flex items-center gap-2">
            <button
              onClick={() => setImportOpen(true)}
              className="flex items-center gap-2 px-3.5 py-2 text-sm font-medium rounded-lg border border-border bg-card text-text hover:bg-accent transition-colors shadow-xs">
              <FileText size={15} /> Import stages from Excel
            </button>
            <button
              onClick={() => { setEditingStage(null); setStageModalOpen(true) }}
              className="flex items-center gap-2 px-3.5 py-2 text-sm font-medium rounded-lg bg-primary text-white hover:bg-primary/90 transition-colors shadow-xs">
              <Plus size={15} /> Create New Stage
            </button>
          </div>
        )}
      </div>

      {/* ── Tabs Navigation ── */}
      <div className="flex items-center gap-2 border-b border-border">
        <button
          onClick={() => setActiveTab('stages')}
          className={`flex items-center gap-2 px-4 py-2.5 text-sm font-semibold border-b-2 transition-all ${
            activeTab === 'stages'
              ? 'border-primary text-primary'
              : 'border-transparent text-muted hover:text-text'
          }`}
        >
          <Layers size={16} />
          Stages Overview
          <span className="ml-1 px-2 py-0.5 rounded-full text-xs bg-card border border-border text-muted font-medium">
            {stages.length}
          </span>
        </button>

        <button
          onClick={() => setActiveTab('actions')}
          className={`flex items-center gap-2 px-4 py-2.5 text-sm font-semibold border-b-2 transition-all ${
            activeTab === 'actions'
              ? 'border-primary text-primary'
              : 'border-transparent text-muted hover:text-text'
          }`}
        >
          <Sliders size={16} />
          Processing Actions Mapping
          <span className="ml-1 px-2 py-0.5 rounded-full text-xs bg-card border border-border text-muted font-medium">
            {definitions.length}
          </span>
        </button>
      </div>

      {/* ── Tab Contents ── */}
      {loading ? (
        <div className="flex items-center justify-center h-48 text-muted text-sm">Loading…</div>
      ) : activeTab === 'actions' ? (
        <ProcessingActionsManager stages={stages} onMappingSaved={loadAll} />
      ) : (
        <div className="bg-card border border-border rounded-xl overflow-hidden shadow-xs">
          <SectionHeader title="Stages" count={filteredStages.length} icon={Layers} />

          {/* Search + Filter bar */}
          <div className="flex items-center gap-2 px-4 py-3 border-b border-border/50 bg-background/30">
            <div className="relative flex-1 max-w-xs">
              <Search size={13} className="absolute left-3 top-2.5 text-muted" />
              <input value={stageSearch} onChange={e => setStageSearch(e.target.value)}
                className="w-full pl-8 pr-3 py-2 text-sm bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary text-text"
                placeholder="Search stages…" />
            </div>

            <select value={stageStatusFilter} onChange={e => setStageStatusFilter(e.target.value)}
              className="px-3 py-2 text-sm bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30 w-[130px]">
              <option value="">All Status</option>
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </select>

            <select value={stageGroupFilter} onChange={e => setStageGroupFilter(e.target.value)}
              data-testid="stage-group-filter" aria-label="Stage group"
              className="px-3 py-2 text-sm bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30 w-[170px]">
              <option value="">All groups</option>
              <option value={NO_GROUP_FILTER}>No group</option>
              {groupNames.map(g => <option key={g} value={g}>{g}</option>)}
            </select>

            <select value={stageClientFilter} onChange={e => setStageClientFilter(e.target.value)}
              data-testid="stage-client-filter" aria-label="Client"
              className="px-3 py-2 text-sm bg-background border border-border rounded-lg text-text focus:outline-none focus:ring-2 focus:ring-primary/30 w-[170px]">
              <option value="">Any client</option>
              <option value={ANY_CLIENT_FILTER}>For all clients</option>
              {clientOptions.filter(c => c.code.trim()).map(c => <option key={c.code} value={c.code}>{c.code}{c.name ? ` · ${c.name}` : ''}</option>)}
            </select>

            <button
              onClick={() => { setStageSearch(''); setStageStatusFilter(''); setStageGroupFilter(''); setStageClientFilter('') }}
              className={`flex items-center gap-1 text-xs text-danger hover:underline transition-opacity ${
                stageSearch || stageStatusFilter || stageGroupFilter || stageClientFilter ? 'visible opacity-100' : 'invisible opacity-0 pointer-events-none'
              }`}
            >
              <RefreshCw size={12} /> Clear
            </button>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border">
                  <th className="w-8"></th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">Stage Name</th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">Group</th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">Clients</th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">SLA & Page Norms</th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">Owner</th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">Roles</th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">Allowed Actions</th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">Status</th>
                  <th className="text-left px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider">Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredStages.length === 0 ? (
                  <tr>
                    <td colSpan={10} className="px-6 py-12 text-center text-sm text-muted">
                      <Layers size={28} className="mx-auto mb-2 opacity-30" />
                      {stageSearch || stageStatusFilter || stageGroupFilter || stageClientFilter ? 'No stages match your filters' : 'No stages yet — create your first stage'}
                    </td>
                  </tr>
                ) : (
                  listedStages.map(stage => {
                    const actionCount = stage.processing_actions?.length || 0
                    return (
                      <React.Fragment key={stage.id}>
                        <tr
                          className={`border-b border-border/50 hover:bg-background/50 transition-colors ${expandedStage === stage.id ? 'bg-background/50' : ''}`}>
                          <td className="pl-3 pr-0 py-3">
                            <button onClick={() => setExpandedStage(expandedStage === stage.id ? null : stage.id)}
                              className="p-1 rounded text-muted hover:text-text transition-colors">
                              {expandedStage === stage.id
                                ? <ChevronDown size={14} />
                                : <ChevronRight size={14} />}
                            </button>
                          </td>
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-2.5">
                              <div className="w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0 text-[10px] font-bold"
                                style={{ backgroundColor: 'color-mix(in srgb, var(--color-primary) 12%, white)', color: 'var(--color-primary)' }}>
                                {stage.stage_name[0].toUpperCase()}
                              </div>
                              <div>
                                <p className="font-medium text-text">{stage.stage_name}</p>
                                {stage.round_of && (
                                  <p className="text-[10.5px]" data-testid={`stage-round-of-${stage.stage_name}`}>
                                    <span className="rounded-full border border-violet-200 bg-violet-50 px-1.5 text-violet-700">↻ Round {stage.round_no ?? ''} of {stage.round_of}</span>
                                    <span className="text-muted"> · follows its owner &amp; TAT</span>
                                  </p>
                                )}
                                {stage.description && <p className="text-xs text-muted truncate max-w-[160px]">{stage.description}</p>}
                                <p className="text-[10.5px] text-muted">
                                  {stage.direct_move
                                    ? <span className="rounded border border-slate-300 bg-slate-50 px-1 font-semibold text-slate-700">Direct move · no QA</span>
                                    : <>Hand-back checklist: {stage.handback_checklist?.length ? `${stage.handback_checklist.length} items` : 'generic'}</>}
                                </p>
                              </div>
                            </div>
                          </td>
                          <td className="px-4 py-3" data-testid={`stage-group-cell-${stage.stage_name}`}>
                            {stage.stage_group
                              ? <span className="inline-block rounded-full border border-primary/30 bg-primary/5 px-2 py-0.5 text-[11px] font-medium text-primary whitespace-nowrap">{stage.stage_group}</span>
                              : <span className="text-xs text-muted">—</span>}
                          </td>
                          <td className="px-4 py-3" data-testid={`stage-clients-cell-${stage.stage_name}`}>
                            {(stage.clients ?? []).length
                              ? <div className="flex flex-wrap gap-1">{(stage.clients ?? []).map(c => (
                                  <span key={c} className="inline-block rounded-full border border-sky-300 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700 whitespace-nowrap">{c}</span>
                                ))}</div>
                              : <span className="text-xs text-muted">All</span>}
                          </td>
                          <td className="px-4 py-3">
                            {stage.tat_rule ? (
                              <div className="space-y-1" data-testid={`stage-tat-${stage.stage_name}`}>
                                <div className="flex flex-wrap items-center gap-1">
                                  <TatKindChip kind={stage.tat_rule.kind} />
                                  <span className="text-[10.5px] text-muted">{tatSummary(stage.tat_rule)}</span>
                                </div>
                                {Object.keys(stage.client_tat ?? {}).length > 0 && (
                                  <p className="text-[10px] text-muted">
                                    {Object.entries(stage.client_tat ?? {}).map(([code, r]) => `${code}: ${tatSummary(r)}`).join(' · ')}
                                  </p>
                                )}
                              </div>
                            ) : (stage.sla_level1 != null || stage.sla_level2 != null || stage.sla_level3 != null || stage.pages_level1 != null || stage.pages_level2 != null || stage.pages_level3 != null) ? (
                              <div className="space-y-1.5">
                                {(stage.sla_level1 != null || stage.sla_level2 != null || stage.sla_level3 != null) && (
                                  <div className="flex flex-wrap items-center gap-1">
                                    <span className="text-[9px] uppercase font-bold text-muted/70 tracking-wider flex items-center gap-0.5">
                                      <Clock size={8} /> Days:
                                    </span>
                                    {stage.sla_level1 != null && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200 font-medium">L1: {stage.sla_level1}d</span>
                                    )}
                                    {stage.sla_level2 != null && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 font-medium">L2: {stage.sla_level2}d</span>
                                    )}
                                    {stage.sla_level3 != null && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-red-50 text-red-700 border border-red-200 font-medium">L3: {stage.sla_level3}d</span>
                                    )}
                                  </div>
                                )}
                                {(stage.pages_level1 != null || stage.pages_level2 != null || stage.pages_level3 != null) && (
                                  <div className="flex flex-wrap items-center gap-1">
                                    <span className="text-[9px] uppercase font-bold text-muted/70 tracking-wider flex items-center gap-0.5">
                                      <FileText size={8} /> Pages:
                                    </span>
                                    {stage.pages_level1 != null && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200 font-medium">L1: {stage.pages_level1}p</span>
                                    )}
                                    {stage.pages_level2 != null && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 font-medium">L2: {stage.pages_level2}p</span>
                                    )}
                                    {stage.pages_level3 != null && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-red-50 text-red-700 border border-red-200 font-medium">L3: {stage.pages_level3}p</span>
                                    )}
                                  </div>
                                )}
                              </div>
                            ) : (
                              <span className="text-muted">—</span>
                            )}
                            {!stage.tat_rule && Object.keys(stage.client_tat ?? {}).length > 0 && (
                              <p className="mt-1 text-[10px] text-muted">
                                {Object.entries(stage.client_tat ?? {}).map(([code, r]) => `${code}: ${tatSummary(r)}`).join(' · ')}
                              </p>
                            )}
                          </td>
                          {/* Owner role · Stage owner · Group email */}
                          <td className="px-4 py-3" data-testid={`stage-owner-cell-${stage.stage_name}`}>
                            <div className="space-y-1">
                              {stage.owner_designation ? (
                                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 text-xs font-semibold">
                                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                                  {stage.owner_designation}
                                </span>
                              ) : (
                                <span className="text-muted text-xs">—</span>
                              )}
                              {(() => {
                                const label = stageOwnerLabel(stage.owner_username, users)
                                const email = users.find(u => u.user_name === stage.owner_username)?.email
                                return label ? (
                                  <p className="text-xs text-text" title={email || undefined}>
                                    <span className="font-medium">{label}</span>
                                    {email && <span className="text-muted"> · {email}</span>}
                                  </p>
                                ) : (
                                  <span className="inline-block text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 font-semibold">⚠ Not set</span>
                                )
                              })()}
                              <ClientOwnersBadge clientOwners={stage.client_owners} users={users} testId={`stage-client-owners-${stage.stage_name}`} />
                              {stage.group_email && (
                                <p className="text-[11px] font-mono text-indigo-700 truncate max-w-[200px]" title={stage.group_email}>{stage.group_email}</p>
                              )}
                            </div>
                          </td>
                          <td className="px-4 py-3 max-w-[200px]">
                            {stage.roles.length === 0 ? (
                              <span className="text-muted">—</span>
                            ) : (
                              <div className="flex flex-wrap gap-1">
                                {stage.roles.map(roleName => (
                                  <span key={roleName} className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200 text-[10px] font-medium">
                                    {roleName}
                                  </span>
                                ))}
                              </div>
                            )}
                          </td>
                          {/* Allowed Actions Count */}
                          <td className="px-4 py-3">
                            {actionCount > 0 ? (
                              <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-primary/10 text-primary border border-primary/20">
                                <Sliders size={10} />
                                {actionCount} {actionCount === 1 ? 'Action' : 'Actions'}
                              </span>
                            ) : (
                              <span className="text-xs text-muted">0 Actions</span>
                            )}
                          </td>
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-2">
                              {stageStatusLoading === stage.id
                                ? <Spinner />
                                : <Toggle checked={stage.active_status} onChange={() => handleToggleStageStatus(stage)} />}
                              <span className={`text-xs font-medium ${stage.active_status ? 'text-success' : 'text-muted'}`}>
                                {stage.active_status ? 'Active' : 'Inactive'}
                              </span>
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            <button onClick={() => { setEditingStage(stage); setStageModalOpen(true) }}
                              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-primary bg-accent rounded-lg hover:bg-primary hover:text-white transition-colors">
                              <Pencil size={12} /> Edit
                            </button>
                          </td>
                        </tr>
                        {expandedStage === stage.id && (
                          <ExpandedStageRow key={`exp-${stage.id}`} stage={stage} definitions={definitions} users={users} />
                        )}
                      </React.Fragment>
                    )
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ── Modals ── */}
      <StageImportDialog
        isOpen={importOpen}
        onClose={() => setImportOpen(false)}
        onDone={() => { void loadAll() }}
        clients={clientOptions}
        users={users}
        roleOptions={roleOptions}
      />
      <StageModal
        isOpen={stageModalOpen}
        onClose={() => setStageModalOpen(false)}
        onSaved={loadAll}
        initial={editingStage}
        allRoles={roles}
        definitions={definitions}
        availableRoles={roleOptions}
        users={users}
        clients={clientOptions}
        groupOptions={groupNames}
      />
    </div>
  )
}
