import api from './client'
import type { FileNamingRule } from './fileNaming'
import type { ProjectIntake } from '@/utils/intake'

export type MaStep = 'analysis' | 'prepare' | 'done'

export interface MaFileVersion {
  id: number
  version_num: number
  filename: string
  uploaded_at?: string | null
}

export interface MaInputFileRow {
  file_id: number
  chapter_id: number
  filename: string
  original_filename: string
  version: number
  versions: MaFileVersion[]
  status: 'original' | 'updated' | 'new' | string
  updated_by?: string | null
  updated_at?: string | null
  not_needed: boolean
  type: 'Manuscript' | 'Art' | 'Design' | 'Cover' | 'Sample' | 'Other'
  part: string
  nn: string
  letter?: string
  fig?: string
  article_author?: string
  article_type?: string
  doi?: string
  suggested: string
  new_name: string
  edited?: boolean
  warnings?: string[]
}

export interface MaUnmatchedStaging {
  staging_id: string
  name: string
}

export interface MaBatchSummary {
  batch_no: number
  folder: string
  chapter: string
  step: MaStep
  due?: string | null
  owner?: string | null
  assignee?: string | null
  qa_assignee?: string | null
  file_count?: number
  created_chapters?: string[]
  blocked_by_batch?: number | null
  /** Where the PM said the files are (batch sent by path), with the PM's note. */
  source_path?: string | null
  note?: string | null
  sent_by?: string | null
}

export interface MaAssignablePerson {
  username: string
  display_name: string
  open: number
  pages: number
}

export interface MaInputsPayload {
  project_id: number
  project_code: string
  batch: number
  batch_folder?: string
  chapter_label: string
  sd_chapter_label?: string
  step: MaStep
  due?: string | null
  owner?: string | null
  assignee?: string | null
  qa_assignee?: string | null
  blocked_by_batch?: number | null
  /** Where the PM said the files are ("Give path"); instructions only, the folder starts empty. */
  source_path?: string | null
  note?: string | null
  sent_by?: string | null
  batches?: MaBatchSummary[]
  ma_first?: Record<string, any>
  format?: {
    id: number
    name: string
    kind: string
  } | null
  rule: FileNamingRule | null
  files: MaInputFileRow[]
  errors: string[]
  warnings: string[]
  created_chapters?: string[]
  /** MA team's art plan for the PM (project-wide); filled into Planning Step A → Art track. */
  art_plan?: MaArtPlan
  /** Read-only: plan mode once the plan is approved; batch mode once the batch is sent to the PM. */
  art_plan_locked?: boolean
  /** 'plan' = first plan (Planning Step A); 'batch' = art that came with this batch (created on Complete). */
  art_plan_mode?: 'plan' | 'batch'
  /** Batch mode: this batch's manuscript chapter numbers ("61", "62") for "+ Art for Ch NN". */
  batch_chapters?: string[]
  /** Batch mode: art chapters already on the project — can't be added again. */
  existing_art_chapters?: string[]
}

export interface MaArtPlanRow {
  /** CH | Book | FM | BM | App | PT */
  part: string
  /** chapter / part number, or the appendix letter */
  no: string
  label?: string
  art: number | null
  path: string
}

export interface MaArtPlan {
  rows: MaArtPlanRow[]
  saved_by?: string | null
  saved_at?: string | null
}

export interface MaUploadUpdatedResponse {
  matched: Array<{
    uploaded_name: string
    file_id: number
    matched_filename: string
    version: number
  }>
  unmatched: MaUnmatchedStaging[]
  /** Set when the batch folder was empty: every upload was added as a new input. */
  added?: number
}

export interface SendToMaResponse {
  batch_no: number
  folder: string
  file_count: number
  path: string | null
  note: string | null
  due: string | null
  intake: ProjectIntake | null
}

export interface MaCreateChaptersResponse {
  created_chapters: string[]
  ms_chapters: string[]
  art_chapters: string[]
  design_files: string[]
}

export interface MaDraftRowPayload {
  file_id: number
  type: string
  part: string
  nn: string
  letter?: string
  fig?: string
  new_name: string
  not_needed: boolean
  article_author?: string
  article_type?: string
  doi?: string
}

const q = (batch?: number) => (batch && batch > 1 ? `?batch=${batch}` : '')

export const inputsApi = {
  get: async (projectId: number, batch?: number): Promise<MaInputsPayload> => {
    const { data } = await api.get<MaInputsPayload>(`/projects/${projectId}/inputs${q(batch)}`)
    return data
  },

  saveArtPlan: async (
    projectId: number,
    rows: Array<{ part: string; no: string; art: number | null; path: string }>,
    batch?: number,
  ): Promise<MaArtPlan> => {
    const { data } = await api.put<MaArtPlan>(`/projects/${projectId}/inputs/art-plan${q(batch)}`, { rows })
    return data
  },

  downloadUrl: (projectId: number, batch?: number): string => {
    return `/api/v2/projects/${projectId}/inputs/download${q(batch)}`
  },

  uploadUpdated: async (projectId: number, files: File[], batch?: number): Promise<MaUploadUpdatedResponse> => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    const { data } = await api.post<MaUploadUpdatedResponse>(
      `/projects/${projectId}/inputs/upload-updated${q(batch)}`,
      fd,
      { headers: { 'Content-Type': 'multipart/form-data' } },
    )
    return data
  },

  resolveUnmatched: async (
    projectId: number,
    resolutions: Array<{ name: string; action: 'new' | 'replace'; file_id?: number; staging_id?: string }>,
    batch?: number,
  ): Promise<{ resolved: number; added: number; replaced: number }> => {
    const { data } = await api.post(
      `/projects/${projectId}/inputs/resolve${q(batch)}`,
      resolutions,
    )
    return data
  },

  patchFile: async (
    projectId: number,
    fileId: number,
    body: { not_needed: boolean },
    batch?: number,
  ): Promise<{ status: string; file_id: number; not_needed: boolean }> => {
    const { data } = await api.patch(
      `/projects/${projectId}/inputs/${fileId}${q(batch)}`,
      body,
    )
    return data
  },

  setStep: async (projectId: number, step: 'analysis' | 'prepare', batch?: number): Promise<{ step: MaStep }> => {
    const { data } = await api.post(`/projects/${projectId}/inputs/step${q(batch)}`, { step })
    return data
  },

  saveDraft: async (projectId: number, rows: MaDraftRowPayload[], batch?: number): Promise<{ saved: number }> => {
    const { data } = await api.put(`/projects/${projectId}/inputs/draft${q(batch)}`, { rows })
    return data
  },

  /** Suggested names + validation for unsaved edits (nothing is saved). */
  preview: async (projectId: number, rows: MaDraftRowPayload[], batch?: number): Promise<MaInputsPayload> => {
    const { data } = await api.post<MaInputsPayload>(`/projects/${projectId}/inputs/preview${q(batch)}`, { rows })
    return data
  },

  createChapters: async (
    projectId: number,
    rows?: MaDraftRowPayload[],
    batch?: number,
  ): Promise<MaCreateChaptersResponse> => {
    const { data } = await api.post<MaCreateChaptersResponse>(
      `/projects/${projectId}/inputs/create-chapters${q(batch)}`,
      rows ? { rows } : {},
    )
    return data
  },

  complete: async (projectId: number, batch?: number, noQueries = false): Promise<{ status: string; step: MaStep; batch_no?: number; chapter: string; email_sent?: boolean; notified_to?: string[] }> => {
    const { data } = await api.post(`/projects/${projectId}/inputs/complete${q(batch)}`, { no_queries: noQueries })
    return data
  },

  /** Step ③ Queries: MA's form row, chapters with the To rows allowed, categories, MA's queries. */
  maQueries: async (projectId: number, batch?: number): Promise<MaQueriesPayload> => {
    const { data } = await api.get<MaQueriesPayload>(`/projects/${projectId}/inputs/ma-queries${q(batch)}`)
    return data
  },

  /** After MA is complete: mail the PM the MA queries not mailed yet. */
  sendMaQueries: async (projectId: number, batch?: number): Promise<{ sent: number; to: string[] }> => {
    const { data } = await api.post(`/projects/${projectId}/inputs/ma-queries/send${q(batch)}`, {})
    return data
  },

  /** PM → MA team: upload files and/or give the path where they are. */
  sendToMa: async (
    projectId: number,
    body: { files?: File[]; path?: string; note?: string; ma_due?: string },
  ): Promise<SendToMaResponse> => {
    const fd = new FormData()
    ;(body.files || []).forEach(f => fd.append('files', f))
    if (body.path) fd.append('path', body.path)
    if (body.note) fd.append('note', body.note)
    if (body.ma_due) fd.append('ma_due', body.ma_due)
    const { data } = await api.post<SendToMaResponse>(`/projects/${projectId}/inputs/send`, fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  },

  listAssignable: async (projectId: number): Promise<{ people: MaAssignablePerson[] }> => {
    const { data } = await api.get<{ people: MaAssignablePerson[] }>(`/projects/${projectId}/inputs/assignable`)
    return data
  },

  assign: async (
    projectId: number,
    body: { assignee?: string | null; qa_assignee?: string | null },
    batch?: number,
  ): Promise<{ batch: number; assignee: string | null; qa_assignee: string | null; batches: MaBatchSummary[] }> => {
    const { data } = await api.post(`/projects/${projectId}/inputs/assign${q(batch)}`, body)
    return data
  },
}


export interface MaQueryRow {
  id: number
  chapter: string
  label: string
  q_label: string
  to_stage: string
  to_label: string | null
  category: string | null
  location: string | null
  text: string
  status: string
  raised_by: string | null
  mailed: boolean
}

export interface MaQueriesPayload {
  project_code: string
  from_stage: string
  from_label: string
  categories: string[]
  chapters: { chapter: string; label: string; track: string; to: { key: string; label: string }[] }[]
  queries: MaQueryRow[]
}
