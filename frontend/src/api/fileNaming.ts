import api from './client'

export interface FileNamingRule {
  job_folder: string
  chapter: string
  part: string
  parts: Record<string, string>
  art: string
  manual: boolean
  case: 'keep' | 'upper' | 'lower'
}

export interface FileNamingClientRef {
  code: string
  company: string
}

export interface FileNamingFormat {
  id: number
  name: string
  client_codes: string[]
  clients: FileNamingClientRef[]
  linked: boolean
  is_general: boolean
  kind: 'book' | 'journal'
  rule: FileNamingRule
  notes: string
  source: string
  active: boolean
  updated_by?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface FileNamingListResponse {
  formats: FileNamingFormat[]
  unlinked_clients: Array<{ id: number; code: string; company: string }>
  all_clients: Array<{ id: number; code: string; company: string }>
}

export interface FileNamingWritePayload {
  name: string
  client_codes: string[]
  kind: 'book' | 'journal'
  rule: FileNamingRule
  notes?: string
  source?: string
  active?: boolean
}

export interface FileNamingPreviewResponse {
  valid: boolean
  errors: string[]
  examples: Record<string, string>
}

export interface FileNamingImportDiff {
  applied: boolean
  new: Array<{ name: string; rule: FileNamingRule; notes?: string }>
  changed: Array<{
    id: number
    name: string
    before: { job_folder?: string; chapter?: string; manual?: boolean }
    after: { job_folder?: string; chapter?: string; manual?: boolean }
    rule: FileNamingRule
  }>
  unchanged: Array<{ id: number; name: string }>
}

export const fileNamingApi = {
  async list(): Promise<FileNamingListResponse> {
    const { data } = await api.get<FileNamingListResponse>('/file-naming-formats')
    return data
  },

  async get(id: number): Promise<FileNamingFormat> {
    const { data } = await api.get<FileNamingFormat>(`/file-naming-formats/${id}`)
    return data
  },

  async forProject(projectId: number): Promise<{ format: FileNamingFormat | null }> {
    const { data } = await api.get<{ format: FileNamingFormat | null }>(`/file-naming-formats/for-project/${projectId}`)
    return data
  },

  async create(payload: FileNamingWritePayload): Promise<FileNamingFormat> {
    const { data } = await api.post<FileNamingFormat>('/file-naming-formats', payload)
    return data
  },

  async update(id: number, payload: FileNamingWritePayload): Promise<FileNamingFormat> {
    const { data } = await api.put<FileNamingFormat>(`/file-naming-formats/${id}`, payload)
    return data
  },

  async remove(id: number): Promise<void> {
    await api.delete(`/file-naming-formats/${id}`)
  },

  async duplicate(id: number): Promise<FileNamingFormat> {
    const { data } = await api.post<FileNamingFormat>(`/file-naming-formats/${id}/duplicate`)
    return data
  },

  async preview(rule: FileNamingRule, sample: Record<string, string>): Promise<FileNamingPreviewResponse> {
    const { data } = await api.post<FileNamingPreviewResponse>('/file-naming-formats/preview', { rule, sample })
    return data
  },

  async importExcel(file: File, apply = false): Promise<FileNamingImportDiff> {
    const fd = new FormData()
    fd.append('file', file)
    const { data } = await api.post<FileNamingImportDiff>(`/file-naming-formats/import?apply=${apply ? 'true' : 'false'}`, fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  },

  async exportExcel(): Promise<Blob> {
    const { data } = await api.get<Blob>('/file-naming-formats/export', { responseType: 'blob' })
    return data
  },
}
