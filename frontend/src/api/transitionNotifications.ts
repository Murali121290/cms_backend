import api from './client'

export interface TemplateVariable {
  key: string
  label: string
  description: string
  sample: string
  category: 'Chapter' | 'Workflow' | 'Project' | 'Contacts' | 'Teams' | string
}

/** Template entries that are not workflow stages (event emails). */
export const EVENT_TEMPLATE_KEYS = [
  'Planning Approved',
  'Project Created',
  'Manuscript Analysis Triggered',
  'Manuscript Analysis Completed',
  'Project Launch',
  'Chapter Batch Planned',
  'Art Batch Planned',
  'Plan Updated',
  'Track Planned',
  'Chapter On Hold',
  'Chapter Resumed',
  'Project On Hold',
  'Project Resumed',
] as const

/** Plan-email placeholders (filled by the server for the planning event templates). */
export const PLAN_EMAIL_PLACEHOLDERS: { key: string; description: string; sample: string }[] = [
  { key: '{batch_label}', description: 'Batch name, e.g. "Batch 2 (Weekly MSS 02 Dec 2026)"', sample: 'Batch 2 (Weekly MSS 02 Dec 2026)' },
  { key: '{batch_chapters_table}', description: 'Table of the chapters in this batch (Chapter · MS pages · Received)', sample: '[Chapters in this batch table]' },
  { key: '{batch_schedule_table}', description: 'Schedule for this batch only (Stage · Start · Due · Owner)', sample: '[Batch schedule table]' },
  { key: '{plan_changes_table}', description: 'Old → new due dates changed by the re-approval', sample: '[Plan changes table]' },
  { key: '{art_summary_table}', description: 'Art batch table (Art chapter · Figures · Linked manuscript chapter)', sample: '[Art batch table]' },
  { key: '{track_summary}', description: 'Track summary chips (Manuscript n chapters · Design · Art n)', sample: 'Manuscript 12 chapters · Design · Art 4' },
  // Hold / resume emails
  { key: '{chapter_list}', description: 'Chapters on hold / resumed, e.g. "03, 07"', sample: '03, 07' },
  { key: '{hold_reason}', description: 'Why it was put on hold', sample: 'Fig 3.2 and Table 3.1 missing' },
  { key: '{held_since}', description: 'Date the hold started', sample: '10 Dec 2026' },
  { key: '{held_by}', description: 'Who put it on hold', sample: 'Hema S' },
  { key: '{resume_date}', description: 'Received date for the current stage on resume', sample: '17 Dec 2026' },
  { key: '{resumed_by}', description: 'Who resumed it', sample: 'Hema S' },
  { key: '{resume_note_line}', description: 'The PM\'s note on resume (empty when none)', sample: 'Note from PM: Figures received' },
  { key: '{hold_chapter_table}', description: 'Chapters on hold (Chapter · Title · Current stage · Owner · Due)', sample: '[Chapters on hold table]' },
  { key: '{hold_track_summary}', description: 'Work paused per track (Track · Chapters · Stages now)', sample: '[Work paused table]' },
  { key: '{resume_schedule_table}', description: 'New dates of the stages not completed (old → new)', sample: '[New schedule table]' },
  { key: '{resume_track_summary}', description: 'Per track: chapters, last due before and now', sample: '[At a glance table]' },
  { key: '{still_on_hold}', description: 'Chapters still on their own hold after a project resume', sample: 'Still on hold: 07' },
]

/** One "Owner by client" entry of a stage (read-only, from Stage Management). */
export interface StageClientOwner {
  client_code: string
  client_name?: string | null
  username: string
  full_name?: string | null
  email?: string | null
}

export interface StageEmailConfig {
  enabled?: boolean
  /**
   * Read-only: computed by the server from Stage Management on GET and ignored on save.
   * For the PM sentinel the username is `__project_pm__` and first name "Project's PM".
   */
  readonly stage_owner_username?: string | null
  readonly stage_owner_first_name?: string | null
  readonly stage_owner_last_name?: string | null
  /** "First Last" — preferred for display. */
  readonly stage_owner_full_name?: string | null
  readonly stage_owner_email?: string | null
  readonly stage_group_email?: string | null
  /** Read-only: per-client owners from Stage Management ("Owner by client"); ignored on save. */
  readonly stage_client_owners?: StageClientOwner[] | null
  /** @deprecated ignored by the server; no longer sent. */
  stage_owner_mode?: 'both' | 'group_only' | 'user_only'
  custom_message: string
  to: string[]
  cc: string[]
  subject: string
  body: string
}

export interface CustomerSummary {
  client_code: string
  client_name: string
  is_custom: boolean
  has_file: boolean
  is_in_db?: boolean
  stages_count: number
  last_modified?: string | null
}

export interface StageInfo {
  stage_name: string
  description?: string | null
}

export interface CustomerConfigResponse {
  client_code: string
  workflow_name?: string | null
  client_name: string
  is_custom: boolean
  is_in_db?: boolean
  stages: Record<string, StageEmailConfig>
  all_system_stages: StageInfo[]
  /** Workflow stages not configured yet, listed with the default transition mail (stored on Save). */
  auto_added?: string[]
}

export interface TestEmailRequest {
  to_email: string
  subject: string
  body: string
  client_code?: string
  workflow_name?: string
  stage_name?: string
}

export interface TestEmailResponse {
  success: boolean
  message: string
  rendered_subject: string
  rendered_body: string
}

/** Owner/group values come from Stage Management; never send them (or the old owner mode) on save. */
export function stripStageOwnerFields(stages: Record<string, StageEmailConfig>): Record<string, StageEmailConfig> {
  const out: Record<string, StageEmailConfig> = {}
  for (const [name, cfg] of Object.entries(stages)) {
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    const { stage_owner_username, stage_owner_first_name, stage_owner_last_name, stage_owner_full_name, stage_owner_email, stage_group_email, stage_client_owners, stage_owner_mode, ...rest } = cfg
    out[name] = rest
  }
  return out
}

export const transitionNotificationsApi = {
  getVariables: (): Promise<TemplateVariable[]> =>
    api.get<TemplateVariable[]>('/api/v1/settings/stage-transitions/variables').then(r => r.data),

  listCustomers: (): Promise<CustomerSummary[]> =>
    api.get<CustomerSummary[]>('/api/v1/settings/stage-transitions').then(r => r.data),

  getCustomerConfig: (clientCode: string, workflowName?: string): Promise<CustomerConfigResponse> =>
    api.get<CustomerConfigResponse>(`/api/v1/settings/stage-transitions/${encodeURIComponent(clientCode)}`, {
      params: workflowName ? { workflow_name: workflowName } : undefined
    }).then(r => r.data),

  saveCustomerConfig: (clientCode: string, stages: Record<string, StageEmailConfig>, workflowName?: string) =>
    api.put<{ success: boolean; message: string; client_code: string; is_custom: boolean }>(
      `/api/v1/settings/stage-transitions/${encodeURIComponent(clientCode)}`,
      { stages: stripStageOwnerFields(stages), workflow_name: workflowName || null }
    ).then(r => r.data),

  initializeCustomerConfig: (clientCode: string) =>
    api.post<{ success: boolean; message: string; client_code: string }>(
      `/api/v1/settings/stage-transitions/${encodeURIComponent(clientCode)}/initialize`
    ).then(r => r.data),

  deleteCustomerConfig: (clientCode: string) =>
    api.delete<{ success: boolean; message: string; client_code: string }>(
      `/api/v1/settings/stage-transitions/${encodeURIComponent(clientCode)}`
    ).then(r => r.data),

  sendTestNotification: (payload: TestEmailRequest): Promise<TestEmailResponse> =>
    api.post<TestEmailResponse>('/api/v1/settings/stage-transitions/send-test', payload).then(r => r.data),

  addStage: (
    clientCode: string,
    payload: { stage_name: string; add_to_system_master?: boolean; enabled?: boolean; custom_message?: string; to?: string[]; cc?: string[]; subject?: string; body?: string }
  ) =>
    api.post<{ success: boolean; message: string; stage_name: string; stage_config: StageEmailConfig }>(
      `/api/v1/settings/stage-transitions/${encodeURIComponent(clientCode)}/stages`,
      payload
    ).then(r => r.data),

  deleteStage: (clientCode: string, stageName: string, disableOnly: boolean = false) =>
    api.delete<{ success: boolean; message: string; stage_name: string; disabled: boolean }>(
      `/api/v1/settings/stage-transitions/${encodeURIComponent(clientCode)}/stages/${encodeURIComponent(stageName)}`,
      { params: { disable_only: disableOnly } }
    ).then(r => r.data),

  syncAllToDb: () =>
    api.post<{ success: boolean; message: string; synced_clients: string[] }>(
      '/api/v1/settings/stage-transitions/sync-all-to-db'
    ).then(r => r.data),
}
