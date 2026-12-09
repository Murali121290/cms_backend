import type { ChecklistItem } from '@/features/workspace/types'
import api from './client'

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
  group_email?: string | null
  sla_level1: number | null
  sla_level2: number | null
  sla_level3: number | null
  pages_level1: number | null
  pages_level2: number | null
  pages_level3: number | null
  roles: string[]
  processing_actions: string[]
  handback_checklist?: ChecklistItem[]
  direct_move?: boolean
  active_status: boolean
  created_at: string
}

export interface StagePayload {
  stage_name: string
  description?: string | null
  owner_designation?: string | null
  owner_username?: string | null
  client_owners?: Record<string, string>
  group_email?: string | null
  sla_level1?: number | null
  sla_level2?: number | null
  sla_level3?: number | null
  pages_level1?: number | null
  pages_level2?: number | null
  pages_level3?: number | null
  roles?: string[]
  processing_actions?: string[]
  handback_checklist?: ChecklistItem[]
  direct_move?: boolean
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
