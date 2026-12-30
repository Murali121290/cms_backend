import api from './client'
import type { PlanEmailDraft } from './stageDetails'

export interface Chapter {
  id: number
  client: string
  project: string
  chapters: string
  chapter_title: string | null
  /** Where the PM said this chapter's files are (added by path), with the note. */
  input_path?: string | null
  input_note?: string | null
  project_manager_name: string | null
  due_date: string | null
  stage_name: string | null
  current_assignee_name: string | null
  status: string
  complexity_level: string
  stage_level: number
  workflow: string
  published_status: string
  remarks: string | null
  manuscript_pages: number | null
  word_count: number | null
  art_count?: number | null
  /** Counts the stage TATs need: proof pages, art counts, corrections entered per stage on the move. */
  tat_counts?: { proof_pages?: number | null; counts?: Record<string, number | null>; corrections?: Record<string, number> } | null
  priority: string
  revision?: number
  delayed_stages: Record<string, number> | null
  created_at: string
  updated_at: string
  // File pipeline status badges
  xml_status?: 'valid' | 'invalid' | 'pending' | null
  indesign_status?: 'generated' | null
  final_delivery_status?: 'generated' | null
  style_status?: 'valid' | 'invalid' | 'pending' | null
  design_match_status?: 'valid' | 'invalid' | 'pending' | null
  structuring_status?: 'completed' | 'failed' | 'pending' | null
  art_status?: 'valid' | 'warning' | 'no_art' | 'pending' | null
}

export interface ChapterUpdate {
  stage_name?:             string | null
  current_assignee_name?:  string | null
  status?:                 string | null
  priority?:               string | null
  remarks?:                string | null
  manuscript_pages?:       number | null
  due_date?:               string | null
  published_status?:       string | null
  complexity_level?:       string | null
  delayed_stages?:         Record<string, number> | null
  revision?:               number | null
}

export interface ChapterZipSkippedItem {
  filename: string
  reason: string
}

export interface ChapterZipUploadResponse {
  created: Chapter[]
  skipped: ChapterZipSkippedItem[]
  /** Art uploads: number of Art plan rows created (absent on older servers). */
  plan_rows_created?: number
  /** Art uploads: whether the "New Art batch" email was queued. */
  email_queued?: boolean
  /** Plan email drafts awaiting approval (never sent automatically). */
  email_drafts?: PlanEmailDraft[]
}

/** Extra fields the Art upload endpoints return. */
export interface ArtPlanResult {
  plan_rows_created?: number
  email_queued?: boolean
  email_drafts?: PlanEmailDraft[]
}

/** A hold on one chapter (scope "chapter") or the whole project (scope "project"). */
export interface HoldInfo {
  id: number
  scope: 'chapter' | 'project'
  project: string
  chapters: string | null
  stage_name: string | null
  reason: string
  held_by: string | null
  held_at: string | null
  resolved_by: string | null
  resolved_at: string | null
  resume_date: string | null
  resolution_note: string | null
}

export interface ProjectHolds {
  project_hold: HoldInfo | null
  chapter_holds: HoldInfo[]
  history: HoldInfo[]
}

export interface ChapterResumePlan {
  hold: HoldInfo
  resume_date: string
  held_days: number
  stages: { stage_name: string; days: number; old_start: string | null; old_due: string | null; start: string; due: string }[]
  finish: string | null
  project_due: string | null
  exceeds_project_due: boolean
}

export interface ProjectResumePlan {
  hold: HoldInfo
  resume_date: string
  held_days: number
  tracks: { track: string; chapters: number; stages: number; last_due_before: string | null; last_due_after: string | null }[]
  project_due: string | null
  project_due_after: string | null
  exceeds_project_due: boolean
  chapters_on_own_hold: string[]
}

export const chaptersApi = {
  list: () =>
    api.get<Chapter[]>('/chapters/').then(r => r.data),

  getById: (id: number) =>
    api.get<Chapter>(`/chapters/${id}`).then(r => r.data),

  getByProject: (project: string) =>
    api.get<Chapter[]>(`/chapters/project/${encodeURIComponent(project)}`).then(r => r.data),

  getByClient: (client: string) =>
    api.get<Chapter[]>(`/chapters/client/${encodeURIComponent(client)}`).then(r => r.data),

  update: (id: number, data: ChapterUpdate) =>
    api.put<Chapter>(`/chapters/${id}`, data).then(r => r.data),

  bulkUpdatePriority: (project: string, priority: string) =>
    api.put<{ updated: number }>(`/chapters/project/${encodeURIComponent(project)}/priority`, { priority }).then(r => r.data),

  bulkUpdateStatus: (project: string, status: string) =>
    api.put<{ updated: number }>(`/chapters/project/${encodeURIComponent(project)}/status`, { status }).then(r => r.data),

  createWithManuscript: (projectId: number, number: string, file: File, allowRevision?: boolean) => {
    const formData = new FormData()
    formData.append('number', number)
    formData.append('file', file)
    if (allowRevision) formData.append('allow_revision', 'true')
    return api.post<Chapter & { email_drafts?: PlanEmailDraft[] }>(`/projects/${projectId}/chapters/create-with-manuscript`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data)
  },

  createManuscriptChaptersFromZip: (
    projectId: number,
    file: File,
    workflowName?: string,
    allowRevision?: boolean,
    maFirst?: boolean,
    maDue?: string,
  ) => {
    const formData = new FormData()
    formData.append('file', file)
    if (workflowName) formData.append('workflow_name', workflowName)
    if (allowRevision) formData.append('allow_revision', 'true')
    if (maFirst) formData.append('ma_first', 'true')
    if (maFirst && maDue) formData.append('ma_due', maDue)
    return api.post<ChapterZipUploadResponse & { ma_batch?: number; chapter?: Chapter }>(`/projects/${projectId}/chapters/create-with-manuscript-zip`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data)
  },

  createArtChapter: (projectId: number, number: string, file: File, sendEmail?: boolean) => {
    const formData = new FormData()
    formData.append('number', number)
    formData.append('file', file)
    if (sendEmail !== undefined) formData.append('send_email', sendEmail ? 'true' : 'false')
    return api.post<Chapter & ArtPlanResult>(`/projects/${projectId}/chapters/create-with-art`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data)
  },

  createArtChaptersFromZip: (
    projectId: number,
    file: File,
    workflowName?: string,
    allowRevision?: boolean,
    sendEmail?: boolean,
    maFirst?: boolean,
    maDue?: string,
  ) => {
    const formData = new FormData()
    formData.append('file', file)
    if (workflowName) formData.append('workflow_name', workflowName)
    if (allowRevision) formData.append('allow_revision', 'true')
    if (sendEmail !== undefined) formData.append('send_email', sendEmail ? 'true' : 'false')
    if (maFirst) formData.append('ma_first', 'true')
    if (maFirst && maDue) formData.append('ma_due', maDue)
    return api.post<ChapterZipUploadResponse & { ma_batch?: number; chapter?: Chapter }>(`/projects/${projectId}/chapters/create-with-art-zip`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data)
  },

  /** New Art chapters (chapter · art count · path) or a Design item whose files are at a path — pending planning. */
  // ── HOLD (chapter / whole project) ──
  holds: (projectId: number) =>
    api.get<ProjectHolds>(`/projects/${projectId}/holds`).then(r => r.data),

  holdChapters: (projectId: number, chapterIds: number[], reason: string) =>
    api.post<{ held: HoldInfo[] }>(`/projects/${projectId}/chapters/hold`, { chapter_ids: chapterIds, reason }).then(r => r.data),

  resumeChapterPreview: (projectId: number, chapterId: number, resumeDate: string) =>
    api.post<ChapterResumePlan>(`/projects/${projectId}/chapters/${chapterId}/resume/preview`, { resume_date: resumeDate }).then(r => r.data),

  resumeChapter: (projectId: number, chapterId: number, resumeDate: string, note?: string) =>
    api.post<ChapterResumePlan>(`/projects/${projectId}/chapters/${chapterId}/resume`, { resume_date: resumeDate, note }).then(r => r.data),

  holdProject: (projectId: number, reason: string) =>
    api.post<{ hold: HoldInfo; status: string }>(`/projects/${projectId}/hold`, { reason }).then(r => r.data),

  resumeProjectPreview: (projectId: number, resumeDate: string, extendDue: boolean) =>
    api.post<ProjectResumePlan>(`/projects/${projectId}/resume/preview`, { resume_date: resumeDate, extend_due: extendDue }).then(r => r.data),

  resumeProject: (projectId: number, resumeDate: string, extendDue: boolean, note?: string) =>
    api.post<ProjectResumePlan & { status: string }>(`/projects/${projectId}/resume`, { resume_date: resumeDate, extend_due: extendDue, note }).then(r => r.data),

  /** Resume via the Planning page: after the re-plan is approved there, close the chapter hold (no date changes). */
  closeChapterHold: (projectId: number, chapterId: number, resumeDate: string, note?: string) =>
    api.post<{ hold: HoldInfo; status: string }>(`/projects/${projectId}/chapters/${chapterId}/hold/close`, { resume_date: resumeDate, note }).then(r => r.data),

  /** Resume via the Planning page: after the re-plan is approved there, close the project hold. */
  closeProjectHold: (projectId: number, resumeDate: string, note?: string) =>
    api.post<{ hold: HoldInfo; status: string }>(`/projects/${projectId}/hold/close`, { resume_date: resumeDate, note }).then(r => r.data),

  /** Send a hold / resume email the PM approved (rebuilt by the server from the hold rows). */
  sendHoldEmail: (projectId: number, payload: { kind: string; hold_ids: number[]; subject?: string; to?: string[]; cc?: string[] }) =>
    api.post<{ sent: boolean; subject: string; to: string[]; cc: string[] }>(`/projects/${projectId}/hold-email/send`, payload).then(r => r.data),

  createFromPath: (
    projectId: number,
    payload: {
      track: 'art' | 'design' | 'cover'
      workflow_name?: string
      rows?: { part?: string; no: string; art: number; path: string }[]
      title?: string
      path?: string
      note?: string
    },
  ) => api.post<{ track: 'art' | 'design' | 'cover'; created: string[]; redirect: string }>(
    `/projects/${projectId}/chapters/from-path`, payload,
  ).then(r => r.data),

  createWeeklyBatch: (
    projectId: number,
    payload: {
      week_label: string
      due_date?: string | null
      received_date?: string | null
      category?: 'Manuscript' | 'Misc'
      assignee?: string | null
      qa_assignee?: string | null
      workflow_name?: string | null
      send_approval_mail?: boolean
      ma_first?: boolean
      ma_due?: string | null
      files: File[]
    },
  ) => {
    const formData = new FormData()
    formData.append('week_label', payload.week_label)
    if (payload.due_date) formData.append('due_date', payload.due_date)
    if (payload.received_date) formData.append('received_date', payload.received_date)
    if (payload.category) formData.append('category', payload.category)
    if (payload.assignee) formData.append('assignee', payload.assignee)
    if (payload.qa_assignee) formData.append('qa_assignee', payload.qa_assignee)
    if (payload.workflow_name) formData.append('workflow_name', payload.workflow_name)
    if (payload.send_approval_mail !== undefined) {
      formData.append('send_approval_mail', payload.send_approval_mail ? 'true' : 'false')
    }
    if (payload.ma_first) formData.append('ma_first', 'true')
    if (payload.ma_first && payload.ma_due) formData.append('ma_due', payload.ma_due)
    for (const f of payload.files) {
      formData.append('files', f)
    }
    return api.post<{
      status: string
      chapter: Chapter
      task_id: number
      custody_status: string
      stage_owner: string | null
      stages_initialized: string[]
      approval_mail_queued: boolean
      email_drafts?: PlanEmailDraft[]
      category: string
      folder_id: number | null
      folder_name: string | null
      input_count: number
      final_edited_count: number
      schedule: { stage_name: string; start_date: string | null; due_date: string | null }
      uploaded: unknown[]
      skipped: Array<{ filename: string; code?: string; message?: string }>
    }>(`/projects/${projectId}/chapters/weekly-batch`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data)
  },

  getDispatchPreview: (projectId: number, chapterId: number) => {
    return api.get<{
      status: string
      project_code: string
      client_name: string | null
      week_label: string
      stage_name: string
      to_emails: string[]
      cc_emails: string[]
      subject: string
      edited_files: string[]
      input_files: string[]
    }>(`/projects/${projectId}/chapters/${chapterId}/dispatch-email-preview`).then(r => r.data)
  },

  sendDispatchEmail: (
    projectId: number,
    chapterId: number,
    payload: {
      to_emails: string[]
      cc_emails?: string[]
      subject?: string
      notes?: string
      mark_completed?: boolean
    },
  ) => {
    return api.post<{
      status: string
      sent_to: string[]
      cc: string[]
      subject: string
      final_edited_count: number
      custody_status: string | null
      stage_status: string | null
      chapter: Chapter
    }>(`/projects/${projectId}/chapters/${chapterId}/dispatch-email`, payload).then(r => r.data)
  },

  updateTrackWorkflow: (projectId: number, track: string, workflowName: string) => {
    return api.patch<{ success: boolean; track: string; workflow_name: string }>(`/projects/${projectId}/track-workflows`, {
      track,
      workflow_name: workflowName,
    }).then(r => r.data)
  },

  getBulkTransitionConfig: (payload: { stage_name: string; chapter_ids: number[] }) => {
    return api.post<BulkTransitionConfigResponse>('/chapters/bulk-transition-config', payload).then(r => r.data)
  },

  bulkTransitionExecute: (payload: BulkTransitionExecutePayload) => {
    return api.post<{ status: string; transitioned_count: number }>('/chapters/bulk-transition', payload).then(r => r.data)
  },

  delete: (projectId: number, chapterId: number) => {
    return api.delete<{ deleted: { project_id: number; chapter_id: number; chapter_number: string } }>(
      `/projects/${projectId}/chapters/${chapterId}`
    ).then(r => r.data)
  },
}

export interface BulkTransitionItemPreview {
  chapter_id: number
  chapter_number?: string
  chapter_num?: string
  workflow_name: string
  current_stage: string
  next_stage: string | null
  is_last_stage?: boolean
  is_final_stage?: boolean
  next_stage_due_date?: string | null
}

export interface BulkTransitionEmailDefaults {
  to_email: string
  cc_email: string
  subject: string
  body: string
}

export interface BulkTransitionConfigResponse {
  stage_name?: string
  total_chapters?: number
  has_config?: boolean
  has_email_config?: boolean
  chapters?: BulkTransitionItemPreview[]
  preview_items?: BulkTransitionItemPreview[]
  custom_message?: string | null
  to?: string[]
  cc?: string[]
  subject?: string | null
  body?: string | null
  from_email?: string | null
  next_stage_due_date?: string | null
  email_defaults?: BulkTransitionEmailDefaults | null
}

export interface BulkTransitionExecutePayload {
  stage_name: string
  chapter_ids: number[]
  send_email: boolean
  shipment_notes?: string
  to_emails?: string[]
  cc_emails?: string[]
  subject?: string
  body?: string
  email_to?: string
  email_cc?: string
  email_subject?: string
  email_body?: string
}


