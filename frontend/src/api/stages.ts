import type { ChecklistItem } from '@/features/workspace/types'
import api from './client'
import type { TatRule } from '@/utils/tat'

/** `owner_username` sentinel: the stage owner is the PM mapped on each project. */
export const PROJECT_PM_OWNER = '__project_pm__'
export const PROJECT_PM_OWNER_LABEL = "Project's PM (per project)"

export interface Stage {
  id: number
  stage_name: string
  description: string | null
  /** Owner Role (a User Management role); column name kept for compatibility. */
  owner_designation?: string | null
  /** Named stage owner (person) — username, or `PROJECT_PM_OWNER`. */
  owner_username?: string | null
  /** Owner by client: client code (`clients.division`) → username. Overrides the default owner for that client. */
  client_owners?: Record<string, string> | null
  /** Clients this stage is for (client codes); [] = every client. Drives the Edit stages › Add list. */
  clients?: string[] | null
  /** A repeated stage ("Design correction · Round 2"): the original's name and the round number. */
  round_of?: string | null
  round_no?: number | null
  /** Stage group shown as one row on the planning page (e.g. "Copyediting"); a workflow may override it. */
  stage_group?: string | null
  group_email?: string | null
  sla_level1: number | null
  sla_level2: number | null
  sla_level3: number | null
  sla_level4?: number | null
  sla_level5?: number | null
  pages_level1: number | null
  pages_level2: number | null
  pages_level3: number | null
  pages_level4?: number | null
  pages_level5?: number | null
  /** TAT rule (src/utils/tat.ts); null = derived from sla_level / pages_level. */
  tat_rule?: TatRule | null
  /** TAT per client: client code → rule; overrides tat_rule for that client's projects. */
  client_tat?: Record<string, TatRule> | null
  roles: string[]
  processing_actions: string[]
  handback_checklist?: ChecklistItem[]
  direct_move?: boolean
  /** Runs before the workflow, in parallel with MA on the same input files (CE assessment, Art Analysis) */
  parallel_with_ma?: boolean
  active_status: boolean
  created_at: string
}

export interface StagePayload {
  stage_name: string
  description?: string | null
  owner_designation?: string | null
  owner_username?: string | null
  client_owners?: Record<string, string>
  clients?: string[]
  /** Blank/null clears the group; omitted keeps it. */
  stage_group?: string | null
  group_email?: string | null
  sla_level1?: number | null
  sla_level2?: number | null
  sla_level3?: number | null
  sla_level4?: number | null
  sla_level5?: number | null
  pages_level1?: number | null
  pages_level2?: number | null
  pages_level3?: number | null
  pages_level4?: number | null
  pages_level5?: number | null
  tat_rule?: TatRule | null
  client_tat?: Record<string, TatRule>
  roles?: string[]
  processing_actions?: string[]
  handback_checklist?: ChecklistItem[]
  direct_move?: boolean
  /** Runs before the workflow, in parallel with MA on the same input files (CE assessment, Art Analysis) */
  parallel_with_ma?: boolean
  active_status?: boolean
}

export interface ProcessingActionDefinition {
  key: string
  label: string
  description: string
  icon: string
  category?: string
}

export interface ProcessingActionsMappingResponse {
  definitions: ProcessingActionDefinition[]
  mapping: Record<string, string[]>
  stages: { id: number; stage_name: string; active_status: boolean; processing_actions: string[] }[]
  success?: boolean
  message?: string
}

export const stagesApi = {
  list: () =>
    api.get<Stage[]>('/api/v1/stages').then(r => r.data),

  create: (data: StagePayload) =>
    api.post<Stage>('/api/v1/stages', data).then(r => r.data),

  update: (stageName: string, data: Partial<StagePayload>) =>
    api.put<Stage>(`/api/v1/stages/${encodeURIComponent(stageName)}`, data).then(r => r.data),

  setStatus: (stageName: string, active_status: boolean) =>
    api.patch<Stage>(`/api/v1/stages/${encodeURIComponent(stageName)}/status`, { active_status }).then(r => r.data),

  getDefinitions: () =>
    api.get<ProcessingActionDefinition[]>('/api/v1/stages/processing-actions/definitions').then(r => r.data),

  getMapping: () =>
    api.get<ProcessingActionsMappingResponse>('/api/v1/stages/processing-actions/mapping').then(r => r.data),

  updateMapping: (mapping: Record<string, string[]>) =>
    api.put<ProcessingActionsMappingResponse>('/api/v1/stages/processing-actions/mapping', { mapping }).then(r => r.data),
}

// ── Import stages from Excel (Stage Management) ─────────────────────────────────────────────

export interface StageImportCandidate { username: string; label: string; role: string | null }

export interface StageImportRow {
  row: number
  sheet_name: string
  stage_name: string
  action: 'create' | 'update' | 'reuse' | 'shared' | 'duplicate' | 'skip'
  duplicate_of: number | null
  name_fixed?: boolean
  owner_text: string
  owner_username: string | null
  owner_label: string | null
  owner_role: string | null
  owner_note?: string | null
  owner_flags: string[]
  owner_candidates: StageImportCandidate[]
  tat_text: string
  rule: TatRule | null
  tat_summary: string
  kind_label: string | null
  example_days: number | null
  example_how: string
  roles: string[]
  roles_from: string | null
  same_name_stage: boolean
  in_workflow: boolean
  /** "Stage Group" column of the sheet (null when the sheet has none) */
  stage_group?: string | null
  /** group the existing stage already has in Stage Master (reuse / shared rows) */
  current_group?: string | null
}

export interface StageImportPreview {
  sheet: string
  /** Every sheet with the Stages · Stage owners · TAT columns. */
  sheets?: { title: string; rows: number }[]
  prefix: string
  workflow_name: string
  client_code: string
  workflow_exists: boolean
  rows: StageImportRow[]
  counts: Record<'create' | 'update' | 'reuse' | 'shared' | 'duplicate', number>
}

export interface StageImportResult {
  created: string[]
  updated: string[]
  reused?: string[]
  workflow_name: string | null
  workflow_stages: number
  inactive: string[]
  existing_changed: number
}

export const stageImportApi = {
  preview: (file: File, opts: { prefix: string; workflow_name: string; client_code: string; sheet?: string }) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('prefix', opts.prefix)
    fd.append('workflow_name', opts.workflow_name)
    fd.append('client_code', opts.client_code)
    if (opts.sheet) fd.append('sheet', opts.sheet)
    return api.post<StageImportPreview>('/stages/import/preview', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data)
  },
  apply: (payload: {
    prefix: string
    workflow_name: string
    client_code: string
    replace_workflow: boolean
    rows: Pick<StageImportRow, 'sheet_name' | 'stage_name' | 'action' | 'owner_username' | 'rule' | 'roles' | 'in_workflow' | 'stage_group'>[]
  }) => api.post<StageImportResult>('/stages/import/apply', payload).then(r => r.data),
  templateUrl: '/api/v2/stages/import/template',
}
