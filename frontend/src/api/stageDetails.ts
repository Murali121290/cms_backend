import api from './client'

export interface StageDetail {
  id: number
  client: string
  project: string
  chapters: string
  project_manager_name: string | null
  assignee_name: string | null
  planned_start_date: string | null
  planned_end_date: string | null
  actual_start_date: string | null
  actual_end_date: string | null
  stage_name: string
  total_time_taken: number | null
  workflow: string
  complexity_level: string | null
  stage_level: number | null
  sla: number | null
  stage_status: string
  delayed: boolean
  delay_days: number | null
  remarks: string | null
  history?: StageHistoryEntry[] | null
  created_at: string
  updated_at: string
}

export interface StageHistoryEntry {
  reason: string
  changed_at: string
  changed_by?: string | null
  before: {
    planned_start_date: string | null
    planned_end_date: string | null
    sla: number | null
  }
  after: {
    planned_start_date: string | null
    planned_end_date: string | null
    sla: number | null
  }
}

export interface PlanningItem {
  chapters: string
  stage_name: string
  planned_start_date: string  // ISO string
  planned_end_date: string    // ISO string
  sla: number | null
}

export interface PlanningEmailPreview {
  to: string[]
  cc: string[]
  subject: string
  body_text: string
  html_body: string
}

export type HoldEmailKind = 'chapter_hold' | 'chapter_resumed' | 'project_hold' | 'project_resumed'
export type PlanEmailKind = 'launch' | 'chapter_batch' | 'art_batch' | 'plan_updated' | 'track_planned' | HoldEmailKind

export const HOLD_EMAIL_KINDS: readonly HoldEmailKind[] = ['chapter_hold', 'chapter_resumed', 'project_hold', 'project_resumed']
export const isHoldEmailKind = (k: string): k is HoldEmailKind => (HOLD_EMAIL_KINDS as readonly string[]).includes(k)

/** A plan / hold email built by the server but not sent: shown for approval, sent via `sendPlanEmail`
 *  (hold emails: `chaptersApi.sendHoldEmail` with `project_id` + `hold_ids`). */
export interface PlanEmailDraft {
  kind: PlanEmailKind
  project_id?: number
  hold_ids?: number[]
  project_code: string
  chapters: string[]
  reason: string | null
  subject: string
  to: string[]
  cc: string[]
  html: string
  /** "Schedule revised" mail of a stage added / removed after approval (Edit stages) */
  stage_edit?: boolean
  /** Only this track's dates / stages changed: the mail goes to that track's owners (PM in CC). */
  track?: string | null
  /** The plan has stage groups: the popup offers "Groups → stages" (html) or "Groups only" (html_groups_only). */
  has_groups?: boolean
  html_groups_only?: string
}

/** Schedule table of a plan email: group rows with their stages under them, or group rows only. */
export type PlanEmailLayout = 'grouped' | 'groups_only'

export interface SendPlanEmailPayload {
  project_code: string
  kind: PlanEmailKind
  chapters?: string[]
  reason?: string | null
  subject?: string
  to?: string[]
  cc?: string[]
  stage_edit?: boolean
  track?: string | null
  layout?: PlanEmailLayout
}

export interface SendPlanEmailResponse {
  sent: boolean
  subject: string
  to: string[]
  cc: string[]
}

/** Read `email_drafts` from any action response (absent, null, or a non-object response ⇒ []). */
export function extractEmailDrafts(data: unknown): PlanEmailDraft[] {
  if (!data || typeof data !== 'object' || Array.isArray(data)) return []
  const drafts = (data as { email_drafts?: unknown }).email_drafts
  return Array.isArray(drafts) ? (drafts as PlanEmailDraft[]) : []
}

export interface PlanningPayload {
  client: string               // division_code
  project: string              // project_code
  workflow: string
  complexity_level: string | null
  project_manager_name: string | null
  reason?: string | null
  changed_by?: string | null
  items: PlanningItem[]
  /** false = silent save (no approval email). */
  notify?: boolean
  /** Re-approval of one track (Adjust plan — Art): only that track's owners get the "Plan updated" mail. */
  track?: string | null
  /** Approve new chapters while a stage run in parallel with MA (CE assessment, Art Analysis) is open */
  parallel_override_reason?: string | null
}

export const stageDetailsApi = {
  /** Insert one row per chapter × stage when planning is approved. */
  createPlanningRows: (payload: PlanningPayload) =>
    api.post<{ items: StageDetail[]; email_drafts?: PlanEmailDraft[] }>('/api/v1/stage-details/plan', payload).then(r => r.data),

  /** Send one approved plan email (the server rebuilds it from kind/chapters/reason). 404 = template disabled / no recipients. */
  sendPlanEmail: (payload: SendPlanEmailPayload) =>
    api.post<SendPlanEmailResponse>('/api/v1/stage-details/plan-email/send', payload).then(r => r.data),

  /** Render the planning email without sending it. Reflects the currently saved plan. */
  planningEmailPreview: (params: {
    project: string
    workflow?: string
    reason?: string
    /** Which plan mail to render (default: server decides, i.e. today's planning mail). */
    kind?: PlanEmailKind
    /** Comma-separated chapter numbers (batch mails). */
    chapters?: string
  }) =>
    api.get<PlanningEmailPreview>('/api/v1/stage-details/planning-email-preview', { params }).then(r => r.data),

  /** Preview of the "Plan updated" mail before saving: the unsaved dates show as the changed dates; with track,
   *  only that track's owners and rows (exactly what Confirm & Re-approve will draft). */
  planUpdatedPreview: (body: { project: string; workflow?: string; reason?: string; track?: string | null;
    items: { chapters: string; stage_name: string; planned_start_date: string; planned_end_date: string }[] }) =>
    api.post<PlanningEmailPreview>('/api/v1/stage-details/planning-email-preview', body).then(r => r.data),

  listByProject: (project: string) =>
    api.get<StageDetail[]>(`/api/v1/stage-details/project/${encodeURIComponent(project)}`).then(r => r.data),

  listByChapter: (project: string, chapters: string) =>
    api.get<StageDetail[]>(
      `/api/v1/stage-details/project/${encodeURIComponent(project)}/chapter/${encodeURIComponent(chapters)}`
    ).then(r => r.data),

  /**
   * Assignee changed: closes the current open row (actual_end_date=now, status=Completed)
   * and creates a new row for the new assignee (actual_start_date=now, status=In-progress).
   */
  assignToStage: (project: string, chapters: string, stageName: string, assigneeName: string | null) =>
    api.post<StageDetail | null>(
      `/api/v1/stage-details/project/${encodeURIComponent(project)}/chapter/${encodeURIComponent(chapters)}/stage/${encodeURIComponent(stageName)}/assign`,
      { assignee_name: assigneeName, dt: new Date().toISOString() },
    ).then(r => r.data),

  /**
   * Stage moved: closes the old stage row (Completed) and opens the new stage row
   * (assignee=null, actual_start_date=now, status=In-progress).
   */
  stageTransition: (project: string, chapters: string, fromStage: string, toStage: string) =>
    api.post<StageDetail | null>(
      `/api/v1/stage-details/project/${encodeURIComponent(project)}/chapter/${encodeURIComponent(chapters)}/stage-transition`,
      { from_stage: fromStage, to_stage: toStage, dt: new Date().toISOString() },
    ).then(r => r.data),

  /**
   * Shift planned_start_date and planned_end_date forward by `days` days for all
   * subsequent stages when a stage is completed late (cascade delay).
   */
  shiftPlannedDates: (project: string, chapters: string, stageNames: string[], days: number) =>
    api.post<{ ok: boolean }>(
      `/api/v1/stage-details/project/${encodeURIComponent(project)}/shift-planned-dates`,
      { chapters, stage_names: stageNames, days },
    ).then(r => r.data),
}

