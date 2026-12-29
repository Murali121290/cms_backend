import api from './client'

/** Project Instruction Sheet + Query Form (app/domains/project_forms/router.py). `ref` = project id or code. */

export interface Instruction {
  id: number
  project_code: string
  form_stage: string
  /** "Manuscript › Language Editing" (the project's stage group), PM, All stages. */
  form_stage_label?: string
  text: string
  source: 'Client' | 'PM' | 'PO'
  reference: string | null
  po_field: string | null
  chapters: string[] | null
  priority: 'Normal' | 'High'
  attachment_name: string | null
  has_attachment: boolean
  version: number
  status: 'Draft' | 'Published'
  /** CHECK = an old row that matched none of the project's groups (moved to All stages). */
  flag: 'NEW' | 'CHANGED' | 'CHECK' | null
  created_by: string | null
  created_at: string | null
  updated_by: string | null
  updated_at: string | null
  acks: { username: string; chapter: string; version: number; acked_at: string | null }[]
  /** work-panel only: the viewer acknowledged this version for this chapter. */
  acked?: boolean
}

export interface InstructionInput {
  form_stage: string
  text: string
  source?: 'Client' | 'PM' | 'PO'
  reference?: string | null
  chapters?: string[] | string | null
  priority?: 'Normal' | 'High'
  publish?: boolean
}

export type QueryStatus = 'Open' | 'Answered' | 'WithPM' | 'Sent' | 'Resolved'

export interface ProjectQuery {
  id: number
  project_code: string
  chapter: string
  label: string
  query_no: number
  q_label: string
  from_stage: string
  to_stage: string
  from_label?: string
  to_label?: string
  location: string | null
  category: string | null
  text: string
  attachment_name: string | null
  has_attachment: boolean
  status: QueryStatus
  raised_by: string | null
  raised_at: string | null
  stage_response: string | null
  responded_by: string | null
  responded_at: string | null
  escalated_from: string | null
  sent_by: string | null
  sent_at: string | null
  customer_response: string | null
  resolved_by: string | null
  resolved_at: string | null
  instruction_id: number | null
}

export interface Gate {
  form_stage: string | null
  form_stage_label?: string | null
  pending_acks: number
  open_queries: number
  blocked: boolean
}

export interface WorkPanel {
  project_code: string
  project_id: number
  chapter: string
  label: string
  stage_name: string
  form_stage: string | null
  form_stage_label?: string | null
  /** The project's stage groups (labels for To / From). */
  groups?: FormGroup[]
  legacy?: boolean
  instructions: Instruction[]
  incoming: ProjectQuery[]
  raised: ProjectQuery[]
  allowed_to: string[]
  gate: Gate
  is_pm: boolean
  /** Form stage of the stage the chapter moves to next (when asked with next_stage). */
  next_form_stage?: string | null
  next_form_stage_label?: string | null
}

/** One row of the forms: a stage group of the project's workflows (Track › Group), Index, or PM. */
export interface FormGroup {
  key: string
  label: string
  track: 'manuscript' | 'art' | 'design' | 'pm' | string
  stages: string[]
  workflows: string[]
}

export interface FormGroups {
  project_code: string
  /** true: the project has no workflow stages yet → the old fixed list. */
  legacy: boolean
  all: string
  groups: FormGroup[]
  /** Old fixed names (email Suggest, checklist, PO rules) → this project's rows. */
  legacy_map: Record<string, string[]>
  workflows: string[]
}

export interface FormsMeta {
  form_stages: string[]
  all: string
  chains: Record<string, string[]>
  categories: string[]
}

export interface MyGateItem extends Gate {
  project_code: string
  chapter: string
  stage_name: string
  label: string
}

/** A project chapter for the Query Form picker (from the uploaded / mapped chapters). */
export interface FormChapter {
  chapter: string
  title: string | null
  label: string
  track: string
  stage_name: string | null
  workflow?: string | null
  form_stage: string | null
  form_stage_label?: string | null
  /** From stage → the To stages allowed for this chapter. */
  allowed_to: Record<string, string[]>
}

// The shared client defaults to JSON: file uploads must say multipart (else FastAPI answers 422)
const MULTIPART = { headers: { 'Content-Type': 'multipart/form-data' } }

const enc = encodeURIComponent

export const projectFormsApi = {
  meta: () => api.get<FormsMeta>('/project-forms/meta').then(r => r.data),

  instructions: (ref: string | number) =>
    api.get<{ project_code: string; can_edit: boolean; has_po: boolean; instructions: Instruction[] }>(`/projects/${enc(String(ref))}/instructions`).then(r => r.data),
  addInstruction: (ref: string | number, body: InstructionInput) =>
    api.post<Instruction>(`/projects/${enc(String(ref))}/instructions`, body).then(r => r.data),
  addInstructions: (ref: string | number, rows: InstructionInput[]) =>
    api.post<{ created: number }>(`/projects/${enc(String(ref))}/instructions/bulk`, { rows }).then(r => r.data),
  updateInstruction: (id: number, body: Partial<InstructionInput>) =>
    api.patch<Instruction>(`/instructions/${id}`, body).then(r => r.data),
  deleteInstruction: (id: number) => api.delete(`/instructions/${id}`).then(r => r.data),
  deleteQuery: (id: number) => api.delete(`/queries/${id}`).then(r => r.data),
  removeQueries: (ref: string | number, ids: number[]) =>
    api.post<{ removed: number }>(`/projects/${enc(String(ref))}/queries/remove`, { ids }).then(r => r.data),
  removeInstructions: (ref: string | number, body: { ids?: number[]; source?: 'PO' }) =>
    api.post<{ removed: number }>(`/projects/${enc(String(ref))}/instructions/remove`, body).then(r => r.data),
  publish: (ref: string | number) => api.post<{ published: number }>(`/projects/${enc(String(ref))}/instructions/publish`).then(r => r.data),
  draftFromPo: (ref: string | number) => api.post<{ drafted: number }>(`/projects/${enc(String(ref))}/instructions/draft-from-po`).then(r => r.data),
  copyFrom: (ref: string | number, fromProject: string, ids?: number[]) =>
    api.post<{ copied: number }>(`/projects/${enc(String(ref))}/instructions/copy-from`, { from_project: fromProject, ids }).then(r => r.data),
  attachInstruction: (id: number, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return api.post<Instruction>(`/instructions/${id}/attachment`, fd, MULTIPART).then(r => r.data)
  },
  instructionAttachmentUrl: (id: number) => `/api/v2/instructions/${id}/attachment`,
  instructionsExportUrl: (ref: string | number) => `/api/v2/projects/${enc(String(ref))}/instructions/export.xlsx`,

  workPanel: (ref: string | number, chapter: string, stage: string, nextStage?: string | null) =>
    api.get<WorkPanel>(`/projects/${enc(String(ref))}/work-panel`, { params: { chapter, stage, ...(nextStage ? { next_stage: nextStage } : {}) } }).then(r => r.data),
  acknowledge: (ref: string | number, chapter: string, stageName: string) =>
    api.post<{ acknowledged: number; gate: Gate }>(`/projects/${enc(String(ref))}/instructions/ack`, { chapter, stage_name: stageName }).then(r => r.data),
  formGroups: (ref: string | number) =>
    api.get<FormGroups>(`/projects/${enc(String(ref))}/form-groups`).then(r => r.data),
  formChapters: (ref: string | number) =>
    api.get<{ chapters: FormChapter[] }>(`/projects/${enc(String(ref))}/form-chapters`).then(r => r.data),
  myGates: () => api.get<{ items: MyGateItem[] }>('/work-gate/mine').then(r => r.data),

  queries: (ref: string | number) =>
    api.get<{ project_code: string; is_pm: boolean; customer_contact: string | null; queries: ProjectQuery[] }>(`/projects/${enc(String(ref))}/queries`).then(r => r.data),
  raiseQuery: (ref: string | number, body: { chapter: string; from_stage: string; to_stage: string; text: string; location?: string; category?: string | null }) =>
    api.post<ProjectQuery>(`/projects/${enc(String(ref))}/queries`, body).then(r => r.data),
  respond: (id: number, text: string) => api.post<ProjectQuery>(`/queries/${id}/respond`, { text }).then(r => r.data),
  escalate: (id: number, text?: string) => api.post<ProjectQuery>(`/queries/${id}/escalate`, { text }).then(r => r.data),
  send: (ref: string | number, ids: number[], toEmail?: string, cc?: string[]) =>
    api.post<{ sent: number }>(`/projects/${enc(String(ref))}/queries/send`, { ids, to_email: toEmail, cc }).then(r => r.data),
  resolve: (id: number, text: string) => api.post<ProjectQuery>(`/queries/${id}/resolve`, { text }).then(r => r.data),
  addToInstructions: (id: number, formStage: string) =>
    api.post<{ query: ProjectQuery; instruction: Instruction }>(`/queries/${id}/add-to-instructions`, { form_stage: formStage }).then(r => r.data),
  attachQuery: (id: number, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return api.post<ProjectQuery>(`/queries/${id}/attachment`, fd, MULTIPART).then(r => r.data)
  },
  queryAttachmentUrl: (id: number) => `/api/v2/queries/${id}/attachment`,
  queriesExportUrl: (ref: string | number) => `/api/v2/projects/${enc(String(ref))}/queries/export.xlsx`,

  workflows: () => api.get<{ workflows: { workflow: string; track: string | null }[] }>('/project-forms/workflows').then(r => r.data),
  routes: (workflow?: string | null) => api.get<{ from: string[]; to: string[]; matrix: Record<string, Record<string, boolean>>; can_edit: boolean; workflow?: string | null; groups?: FormGroup[] | null; legacy?: boolean }>('/project-forms/routes', { params: workflow ? { workflow } : {} }).then(r => r.data),
  saveRoutes: (matrix: Record<string, Record<string, boolean>>, workflow?: string | null) => api.put('/project-forms/routes', { matrix, ...(workflow ? { workflow } : {}) }).then(r => r.data),
  stageMap: (workflow?: string | null) => api.get<{ form_stages: string[]; can_edit: boolean; workflow?: string | null; stages: { stage_name: string; stage_group: string | null; override: string | null; form_stage: string | null; form_stage_label?: string | null; pm_owned?: boolean }[] }>('/project-forms/stage-map', { params: workflow ? { workflow } : {} }).then(r => r.data),
  saveStageMap: (overrides: Record<string, string | null>, workflow?: string | null) => api.put('/project-forms/stage-map', { overrides, ...(workflow ? { workflow } : {}) }).then(r => r.data),
  poRules: () => api.get<{ stages: string[]; can_edit: boolean; rules: { template: string; field: string; form_stage: string }[] }>('/project-forms/po-rules').then(r => r.data),
  savePoRules: (rules: { template: string; field: string; form_stage: string }[]) => api.put('/project-forms/po-rules', { rules }).then(r => r.data),
}
