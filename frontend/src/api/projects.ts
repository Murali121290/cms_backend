import api from './client'
import type { PlanEmailDraft } from './stageDetails'
import {
  ProjectsListResponse,
  ProjectDetailResponse,
  ProjectChaptersResponse,
  ProjectBootstrapResponse,
  ChapterCreateResponse,
  ChapterRenameResponse,
  ChapterDeleteResponse,
  ChapterDetailResponse,
  ChapterFilesResponse,
  ProjectSummary,
  ChapterSummary,
  FileRecord
} from '@/types/api'

export interface FileMappingEntry {
  original_filename: string
  category: string
  chapter_number: string | null
  file_type: string
}

export interface PreviewZipResponse {
  session_id: string
  files: FileMappingEntry[]
}

export interface FinalizeMappingRequest {
  session_id: string
  mappings: FileMappingEntry[]
}

export interface FinalizeMappingResponse {
  message: string
  created_chapters: number
}


export interface Project extends ProjectSummary {
  // WMS compatibility fields
  client_id: number | null
  project_code?: string | null
  client_name: string | null
  division_code?: string | null
  customer_contact?: string | null
  category?: string | null
  composition?: string | null
  copyediting_level?: string | null
  workflow_name: string | null
  project_manager?: string | null
  hybrid_project_manager?: string | null
  client_project_manager?: string | null
  sales_person?: string | null
  priority?: string | null
  project_title?: string | null
  edition?: string | null
  color?: string | null
  trim_size?: string | null
  copyright_year?: number | null
  manuscript_pages?: number | null
  estimated_pages?: number | null
  actual_pages?: number
  isbn_no?: string | null
  eisbn_no?: string | null
  /** production (a real book) | trial (a sample job before the book is awarded) */
  kind?: 'production' | 'trial' | string | null
  billing_location?: string | null
  billing_type?: string | null
  project_type?: string | null
  alt_text?: string | null
  accessibility?: string | null
  due_date?: string | null
  due_date_history?: Array<{
    from_date?: string | null
    to_date?: string | null
    old_date?: string | null
    new_date?: string | null
    changed_by?: string | null
    reason?: string | null
    timestamp?: string | null
  }> | null
  file_details?: Record<string, unknown> | null
  author_name?: string | null
  /** Server: the viewer may edit project information (PM / Hybrid PM of the project, Estimation Manager, Admin). */
  can_edit_info?: boolean | null
  created_at?: string
  updated_at?: string
}

export interface ProjectCreate {
  client_id?: number | null
  project_code?: string | null
  client_name?: string | null
  division_code?: string | null
  customer_contact?: string | null
  category?: string | null
  composition?: string | null
  copyediting_level?: string | null
  workflow_name?: string | null
  status?: string | null
  project_manager?: string | null
  hybrid_project_manager?: string | null
  client_project_manager?: string | null
  sales_person?: string | null
  priority?: string | null
  project_title?: string | null
  edition?: string | null
  color?: string | null
  trim_size?: string | null
  copyright_year?: number | null
  manuscript_pages?: number | null
  estimated_pages?: number | null
  actual_pages?: number
  chapter_count?: number | null
  isbn_no?: string | null
  eisbn_no?: string | null
  billing_location?: string | null
  billing_type?: string | null
  project_type?: string | null
  alt_text?: string | null
  accessibility?: string | null
  due_date?: string | null
  xml_standard?: string | null
  sample_chapter?: string | null
  ma_first?: boolean | null
  ma_due?: string | null
}

export interface POExtractionResponse {
  fields: Partial<ProjectCreate>
  extras: Record<string, unknown>
  template_detected: string
  warnings: string[]
}

export interface ProjectUpdate {
  project_manager?: string | null
  hybrid_project_manager?: string | null
  client_project_manager?: string | null
  priority?: string | null
  status?: string | null
  composition?: string | null
  copyediting_level?: string | null
  workflow_name?: string | null
  edition?: string | null
  color?: string | null
  trim_size?: string | null
  copyright_year?: number | null
  estimated_pages?: number | null
  actual_pages?: number
  manuscript_pages?: number | null
  isbn_no?: string | null
  eisbn_no?: string | null
  billing_location?: string | null
  billing_type?: string | null
  project_type?: string | null
  alt_text?: string | null
  accessibility?: string | null
  due_date?: string | null
  reason?: string | null
  skipped_stages?: Record<string, string[]> | null
  // Project information (PM / Hybrid PM of the project, Estimation Manager, Admin)
  project_title?: string | null
  author_name?: string | null
  sample_chapter?: string | null
  xml_standard?: string | null
  category?: string | null
  division_code?: string | null
  customer_contact?: string | null
  sales_person?: string | null
  chapter_count?: number | null
}

export interface Chapter extends ChapterSummary {
  // WMS compatibility fields
  chapter_name: string
  file_count: number
  status: string
}

export interface ChapterDetail extends Chapter {
  files?: unknown[]
}

export interface ChapterFile extends FileRecord {
  // WMS compatibility fields
  file_name: string
  subfolder: string
  status: string
}

export const projectsApi = {
  /** opts.allData: company-wide reports — every non-deleted project, for any signed-in user. */
  list: (offset = 0, limit = 100, opts?: { allData?: boolean }) =>
    api.get<ProjectsListResponse>('/projects', { params: { offset, limit, ...(opts?.allData ? { all_data: true } : {}) } }).then(r => r.data),

  getByClient: (clientId: number) =>
    api.get<Project[]>(`/projects/client/${clientId}`).then(r => r.data),

  getById: (id: number) =>
    api.get<ProjectDetailResponse>(`/projects/${id}`).then(r => r.data),

  create: (formData: FormData) =>
    api.post<ProjectBootstrapResponse>('/projects/bootstrap', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data),

  extractPO: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post<POExtractionResponse>('/projects/extract-po', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data)
  },

  update: (id: number, data: ProjectUpdate) =>
    api.put<Project>(`/projects/${id}`, data).then(r => r.data),

  applyWorkflows: (
    id: number,
    data: {
      tracks: { design?: string | null; cover?: string | null; manuscript?: string | null; art?: string | null; sample?: string | null }
      skipped_stages?: Record<string, string[]>
      /** Art chapters the PM planned: chapter no → "Ch NN - Art" (00 → "Book 00 - Art") + art count + where the
       *  files are. Omit for one per manuscript chapter. */
      art_rows?: { part?: string; no: string; art: number | null; path?: string }[]
      design_title?: string
    },
  ) =>
    api.post<ProjectSummary>(`/projects/${id}/apply-workflows`, data).then(r => r.data),

  // Chapter operations
  getProjectChapters: (projectId: number) =>
    api.get<ProjectChaptersResponse>(`/projects/${projectId}/chapters`).then(r => r.data),

  getChapterDetail: (projectId: number, chapterId: number) =>
    api.get<ChapterDetailResponse>(`/projects/${projectId}/chapters/${chapterId}`).then(r => r.data),

  getChapterFiles: (projectId: number, chapterId: number) =>
    api.get<ChapterFilesResponse>(`/projects/${projectId}/chapters/${chapterId}/files`).then(r => r.data),

  createChapter: (projectId: number, data: { number: string; title: string }) =>
    api.post<ChapterCreateResponse>(`/projects/${projectId}/chapters`, data).then(r => r.data),

  renameChapter: (projectId: number, chapterId: number, data: { number: string; title: string }) =>
    api.patch<ChapterRenameResponse>(`/projects/${projectId}/chapters/${chapterId}`, data).then(r => r.data),

  deleteChapter: (projectId: number, chapterId: number) =>
    api.delete<ChapterDeleteResponse>(`/projects/${projectId}/chapters/${chapterId}`).then(r => r.data),

  // Workflow operations
  updateProjectWorkflow: (projectId: number, data: unknown) =>
    api.put(`/projects/${projectId}/workflow`, data),

  // Cleanup placeholder for delete project
  deleteProject: (id: number) =>
    api.delete(`/projects/${id}`),

  previewZip: async (projectId: number, file: File): Promise<PreviewZipResponse> => {
    const formData = new FormData()
    formData.append('file', file)
    const r = await api.post<PreviewZipResponse>(`/projects/${projectId}/preview-zip`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return r.data
  },

  resumeMapping: async (projectId: number): Promise<PreviewZipResponse> => {
    const r = await api.get<PreviewZipResponse>(`/projects/${projectId}/resume-mapping`)
    return r.data
  },

  finalizeMapping: async (projectId: number, data: FinalizeMappingRequest): Promise<FinalizeMappingResponse> => {
    const r = await api.post<FinalizeMappingResponse>(`/projects/${projectId}/finalize-mapping`, data)
    return r.data
  },

  getDocuments: async (projectId: number): Promise<ProjectDocument[]> => {
    const r = await api.get<{ documents: ProjectDocument[] }>(`/projects/${projectId}/documents`)
    return r.data.documents || []
  },

  getDocumentDownloadUrl: (projectId: number, relPath: string): string => {
    return `/api/v2/projects/${projectId}/documents/download?path=${encodeURIComponent(relPath)}`
  },

  getDocumentViewUrl: (projectId: number, relPath: string): string => {
    return `/api/v2/projects/${projectId}/documents/view?path=${encodeURIComponent(relPath)}`
  },

  getCeSupportFiles: async (projectId: number): Promise<CeSupportFilesResponse> => {
    const r = await api.get<CeSupportFilesResponse>(`/projects/${projectId}/ce-support/files`)
    return r.data
  },

  uploadCeSupportFiles: async (projectId: number, files: File[], folder: string = 'Style sheet template'): Promise<{ uploaded: CeSupportFile[]; count: number }> => {
    const formData = new FormData()
    formData.append('folder', folder)
    for (const file of files) {
      formData.append('files', file)
    }
    const r = await api.post<{ uploaded: CeSupportFile[]; count: number }>(`/projects/${projectId}/ce-support/upload`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return r.data
  },

  getCeSupportDownloadUrl: (projectId: number, relPath: string, inline: boolean = false): string => {
    return `/api/v2/projects/${projectId}/ce-support/download?path=${encodeURIComponent(relPath)}${inline ? '&inline=true' : ''}`
  },

  deleteCeSupportFile: async (projectId: number, relPath: string): Promise<{ deleted: string }> => {
    const r = await api.delete<{ deleted: string }>(`/projects/${projectId}/ce-support/files`, {
      params: { path: relPath },
    })
    return r.data
  },

  getBookmap: async (projectId: number): Promise<BookmapResponse> => {
    const r = await api.get<BookmapResponse>(`/projects/${projectId}/bookmap`)
    return r.data
  },

  updateBookmap: async (projectId: number, bookmap: any): Promise<{ message: string; project_id: number; bookmap: any }> => {
    const r = await api.put<{ message: string; project_id: number; bookmap: any }>(`/projects/${projectId}/bookmap`, { bookmap })
    return r.data
  },

  getBulkFilesSummary: async (projectId: number): Promise<BulkFilesSummaryResponse> => {
    const r = await api.get<BulkFilesSummaryResponse>(`/projects/${projectId}/bulk-files-summary`)
    return r.data
  },

  sendPlanApprovalEmail: async (
    projectId: number,
    payload?: { chapter_label?: string | null; reason?: string | null },
  ): Promise<{ status: string; project_code: string; workflow_name: string; chapter_filter: string | null; message: string; email_drafts?: PlanEmailDraft[] }> => {
    const r = await api.post<{ status: string; project_code: string; workflow_name: string; chapter_filter: string | null; message: string; email_drafts?: PlanEmailDraft[] }>(
      `/projects/${projectId}/send-plan-approval-email`,
      payload ?? {},
    )
    return r.data
  },
}

export interface ChapterFileSummary {
  chapter_id: number
  number: string
  title: string | null
  counts: Record<string, number>
}

export interface BulkFilesSummaryResponse {
  chapters: ChapterFileSummary[]
}

export interface ProjectDocument {
  filename: string
  relative_path: string
  category: 'PO Document' | 'CE Support' | 'Extracted PO Data' | 'Input file' | string
  size_bytes: number
  size_formatted: string
  updated_at: string
}

export interface CeSupportFile {
  filename: string
  relative_path: string
  folder: string
  size_bytes: number
  size_formatted: string
  updated_at: string
}

export interface CeSupportFilesResponse {
  files: CeSupportFile[]
  folders: string[]
}

// Named exports for WMS features
export const getProjectChapters = projectsApi.getProjectChapters
export const getChapterDetail = projectsApi.getChapterDetail
export const getChapterFiles = projectsApi.getChapterFiles
export const createChapter = projectsApi.createChapter
export const renameChapter = projectsApi.renameChapter
export const deleteChapter = projectsApi.deleteChapter
export const updateProjectWorkflow = projectsApi.updateProjectWorkflow
export const deleteProject = projectsApi.deleteProject
export const createProject = projectsApi.create
export const getProjects = projectsApi.list
export const getProjectDetail = projectsApi.getById
export const previewZip = projectsApi.previewZip
export const resumeMapping = projectsApi.resumeMapping
export const finalizeMapping = projectsApi.finalizeMapping
export const getProjectDocuments = projectsApi.getDocuments
export interface BookmapResponse {
  project_id: number
  project_code: string
  bookmap: any
  /** Art files the Art team uploaded per manuscript chapter ("01" → n), from the "Ch NN - Art" chapters. */
  art_uploaded?: Record<string, number>
  /** Art count the PM planned per manuscript chapter. */
  art_planned?: Record<string, number>
}

export const getBookmap = projectsApi.getBookmap
export const updateBookmap = projectsApi.updateBookmap
export const getBulkFilesSummary = projectsApi.getBulkFilesSummary


