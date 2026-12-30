import api from './client'
import type { PlanEmailDraft } from './stageDetails'

/** Samples (chapter-linked, own workflow each), trial projects, and stage edits after the plan is approved. */

export interface SampleWorkflow {
  name: string
  stages: string[]
}

export interface StageEditRequest {
  action: 'add' | 'remove'
  stage: string
  /** add: the stage the new stage comes after */
  after?: string | null
  /** the whole track … */
  track?: 'manuscript' | 'art' | 'design' | 'cover' | 'sample' | null
  /** … or these chapters */
  chapters?: string[] | null
  keep_dates?: boolean
  /** add after the last stage: reopen completed chapters at the new stage */
  reopen_completed?: boolean
  reason?: string | null
}

export interface StageEditAffected {
  chapter: string
  current_stage: string | null
  from_workflow: string
  from_workflow_label: string
  to_workflow: string | null
  stages: string[]
  finish_old: string | null
  finish_new: string | null
  shift_days: number | null
  /** a completed chapter reopened at the new stage */
  reopened?: boolean
}

export interface StageEditResult {
  affected: StageEditAffected[]
  not_affected: { chapter: string; reason: string }[]
  message?: string
  /** apply: the "Schedule revised" mail to every stage owner, for the PM to approve */
  email_drafts?: PlanEmailDraft[]
}

export interface StageEditHistoryEntry {
  action: 'add' | 'remove'
  stage: string
  after: string | null
  track: string | null
  chapters: string[]
  not_affected: { chapter: string; reason: string }[]
  workflows: string[]
  keep_dates: boolean
  changed_by: string
  reason: string
  timestamp: string
}

export interface TrialCreate {
  code: string
  client_id: number
  title?: string | null
  author_name?: string | null
  project_manager?: string | null
  due_date?: string | null
}

export const projectTracksApi = {
  sampleWorkflows: (projectId: number | string) =>
    api.get<{ kind: string; workflows: SampleWorkflow[] }>(`/projects/${projectId}/sample-workflows`).then(r => r.data),

  clientSampleWorkflows: (clientId: number | string) =>
    api.get<{ workflows: SampleWorkflow[] }>(`/clients/${clientId}/sample-workflows`).then(r => r.data),

  /** The PM's Sample workflow: every unplanned sample (chapters null) or only these samples. */
  setSampleWorkflow: (projectId: number | string, data: { workflow: string; chapters?: string[] | null }) =>
    api.put<{ workflow: string; chapters: string[] }>(`/projects/${projectId}/sample-workflow`, data).then(r => r.data),

  addSample: (projectId: number | string, data: { chapter: string; workflow: string; due_date?: string | null; title?: string | null }) =>
    api.post<{ id: number; chapter: string; workflow: string; stage_name: string | null; message: string }>(
      `/projects/${projectId}/samples`, data).then(r => r.data),

  createTrial: (data: TrialCreate) =>
    api.post<{ id: number; code: string; kind: string }>('/projects/trial', data).then(r => r.data),

  convertToProduction: (projectId: number | string) =>
    api.post<{ id: number; kind: string; status: string; created_chapters: string[]; message: string }>(
      `/projects/${projectId}/convert-to-production`).then(r => r.data),

  previewStageEdit: (projectId: number | string, data: StageEditRequest) =>
    api.post<StageEditResult>(`/projects/${projectId}/stage-edits/preview`, data).then(r => r.data),

  applyStageEdit: (projectId: number | string, data: StageEditRequest) =>
    api.post<StageEditResult>(`/projects/${projectId}/stage-edits`, data).then(r => r.data),

  stageEditHistory: (projectId: number | string) =>
    api.get<{ history: StageEditHistoryEntry[] }>(`/projects/${projectId}/stage-edits`).then(r => r.data),

  /** Each track's own planning start date (or one date for every track when same_for_all). */
  trackStart: (projectId: number | string) =>
    api.get<TrackStarts>(`/projects/${projectId}/track-start`).then(r => r.data),

  setTrackStart: (projectId: number | string, data: { track?: PlanTrack | null; start_date: string | null; same_for_all: boolean }) =>
    api.put<TrackStarts>(`/projects/${projectId}/track-start`, data).then(r => r.data),

  /** Who a track's "Plan updated" / "Schedule revised" mail goes to (that track's stage owners, PM in CC). */
  planRecipients: (projectId: number | string, track: PlanTrack) =>
    api.get<PlanRecipients>(`/projects/${projectId}/plan-recipients`, { params: { track } }).then(r => r.data),
}

export type PlanTrack = 'manuscript' | 'art' | 'design' | 'cover' | 'sample'

export interface TrackStarts {
  track_start_dates: Partial<Record<PlanTrack, string | null>>
  same_for_all: boolean
}

export interface PlanPerson { email: string; name: string }

export interface PlanRecipients {
  track: PlanTrack
  to: PlanPerson[]
  cc: PlanPerson[]
  not_mailed: PlanPerson[]
}
