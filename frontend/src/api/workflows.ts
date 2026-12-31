import api from './client'

export interface WorkflowStage {
  id: number
  workflow_name: string
  stage_name: string
  previous_stage: string | null
  next_stage: string | null
  description: string | null
  division_codes?: string[] | null
  active_status: boolean
  /** manuscript | art | design | sample; null = any (older workflows) */
  track?: WorkflowTrack | null
  /** set on a project's private copy (stages added / removed after approval) */
  project_code?: string | null
  base_workflow?: string | null
  /** this workflow's group for the stage; null = the Stage Master group */
  stage_group?: string | null
  /** project types this workflow is chosen for after MA (same on every row) */
  project_types?: ProjectServiceType[]
  created_at: string
  updated_at: string
}

export type WorkflowTrack = 'manuscript' | 'art' | 'design' | 'cover' | 'sample'

/** Project types (app/domains/workflow/project_types.py SERVICE_TYPES). */
export type ProjectServiceType =
  | 'FULL_SERVICE' | 'TYPESETTING' | 'COPYEDITING' | 'ART_PROCESS' | 'REPRINT' | 'RE_EDITION' | 'DESIGN_ONLY'


export interface StageEntry {
  stage_name: string
  previous_stage: string | null
  next_stage: string | null
  /** group override for this workflow; omitted keeps the saved one, null/'' = use the Stage Master group */
  stage_group?: string | null
}

export interface WorkflowCreate {
  workflow_name: string
  description?: string | null
  division_codes?: string[]
  active_status?: boolean
  track?: WorkflowTrack | null
  project_types?: ProjectServiceType[]
  stages: StageEntry[]
}

export interface WorkflowUpdate {
  workflow_name?: string
  description?: string | null
  division_codes?: string[]
  active_status?: boolean
  /** omitted keeps the current track; '' clears it */
  track?: WorkflowTrack | '' | null
  /** omitted keeps the current types */
  project_types?: ProjectServiceType[]
  stages: StageEntry[]
}

export const workflowsApi = {
  listNames: () =>
    api.get<string[]>('/api/v1/workflows').then(r => r.data),

  getAllStages: () =>
    api.get<WorkflowStage[]>('/api/v1/workflows/all').then(r => r.data),

  getWorkflow: (workflowName: string) =>
    api.get<WorkflowStage[]>(`/api/v1/workflows/${encodeURIComponent(workflowName)}`).then(r => r.data),

  create: (data: WorkflowCreate) =>
    api.post<WorkflowStage[]>('/api/v1/workflows', data).then(r => r.data),

  update: (workflowName: string, data: WorkflowUpdate) =>
    api.put<WorkflowStage[]>(`/api/v1/workflows/${encodeURIComponent(workflowName)}`, data).then(r => r.data),

  delete: (workflowName: string) =>
    api.delete(`/api/v1/workflows/${encodeURIComponent(workflowName)}`),

  getNextStage: (workflowName: string, stageName: string) =>
    api.get<{ next_stage: string | null }>(
      `/api/v1/workflows/${encodeURIComponent(workflowName)}/next/${encodeURIComponent(stageName)}`
    ).then(r => r.data),

  getPreviousStage: (workflowName: string, stageName: string) =>
    api.get<{ previous_stage: string | null }>(
      `/api/v1/workflows/${encodeURIComponent(workflowName)}/previous/${encodeURIComponent(stageName)}`
    ).then(r => r.data),
}

