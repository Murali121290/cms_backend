// TypeScript mirrors of the workspace contract in app/schemas_v2.py.
// Keep in sync with: WorkspaceItem, WorkspaceStats, *WorkspaceData, WorkspacePipeline,
// WorkspaceDashboardResponse and the Workspace*Request / Response models.

export type CustodyStatus =
  | "unassigned"
  | "in_progress"
  | "returned_for_review"
  | "qa_approved"
  | "transitioned";

export type Priority = "Normal" | "High" | "Urgent";

export type WorkspaceRole = "user" | "teamlead" | "manager";

export interface WorkspaceItem {
  id: number;
  client: string;
  project: string;
  chapters: string;
  stage_name: string;
  planned_start_date: string | null;
  planned_end_date: string | null;
  /** Planner's stage due day (YYYY-MM-DD). An assignee's due date may not go past it. Optional for older backends. */
  stage_due_date?: string | null;
  actual_start_date: string | null;
  actual_end_date: string | null;
  stage_status: string;
  delayed: boolean;
  delay_days: number | null;
  remarks: string | null;
  manuscript_pages: number | null;
  ce_pages: number | null;
  project_manager_name: string | null;
  /** "Chapter 01" for numbered chapters, "Book" for 00, otherwise the stored name. */
  chapter_label?: string | null;
  /** Client company name (`client` holds the code, e.g. KLUPA02). Optional for older backends. */
  client_name?: string | null;
  /** Book title of the project. */
  project_title?: string | null;
  /** Chapter title, when set. */
  chapter_title?: string | null;
  /** PM first name (falls back to username). */
  project_manager_display?: string | null;
  assignee_name: string | null;
  /** QA person: gets the chapter at hand-back ("Assigned to QA") and reviews it. Optional for older backends. */
  qa_assignee?: string | null;
  workflow: string | null;
  next_stage: string | null;
  custody_status: CustodyStatus;
  priority: string;
  assigned_by: string | null;
  assignment_notes: string | null;
  handback_notes: string | null;
  handback_at: string | null;
  /** The stage's hand-back checklist (generic list when the stage has none). Optional for older backends. */
  handback_checklist?: ChecklistItem[];
  /** Single-person stage: no assign / hand back / QA — the stage owner just moves it to the next stage. */
  direct_move?: boolean;
  /** What was confirmed/answered at the latest hand-back — shown to the reviewer. */
  handback_checklist_answers?: ChecklistResult[];
  qa_approved_by: string | null;
  qa_approved_at: string | null;
  rework_notes: string | null;
  rework_count: number;
  completion_delay_days: number | null;
  /** False = a planned row for a stage the chapter hasn't reached yet (Schedule only). */
  live?: boolean;
  /** When not live: the stage the chapter is in now. */
  upcoming_from?: string | null;
  /** Per-row override of the stage's can_manage (PM-owned stages: only the project's PM). null = use the stage's. */
  can_manage?: boolean | null;
  /** Ids for linking to the chapter folder page (uiPaths.chapterDetail). */
  project_id?: number | null;
  chapter_id?: number | null;
  /** Sub-status for MA intake rows (e.g. 'Analysis · 3/6 updated', 'Prepare files', 'Done'). */
  ma_substatus?: string | null;
  /** Stage owner for this row's client (Stage Management "Owner by client"); null = the stage's owner. */
  client_stage_owner_username?: string | null;
  client_stage_owner_name?: string | null;
  /** The project's Hybrid PM (may act on PM stages too). */
  hybrid_pm_username?: string | null;
  hybrid_pm_name?: string | null;
  /** The project's client code (key of the stage's client_owners). */
  client_code?: string | null;
}

export interface WorkspaceStats {
  today_assigned: number;
  yesterday_assigned: number;
  delayed_count: number;
  completed_count: number;
  kra_meet_rate: number;
}

export interface UserWorkspaceData {
  stats: WorkspaceStats;
  assignments: WorkspaceItem[];
}

export interface TeamMemberWorkspaceData {
  username: string;
  role: string | null;
  email: string | null;
  display_name?: string | null;
  open_count?: number;
  open_pages?: number;
  stats: WorkspaceStats;
  assignments: WorkspaceItem[];
}

export interface TeamLeadWorkspaceData {
  stats: WorkspaceStats;
  members: TeamMemberWorkspaceData[];
}

export interface StageMetric {
  stage_name: string;
  active_count: number;
  delayed_count: number;
  today_assigned: number;
  yesterday_assigned: number;
  kra_meet_rate: number;
}

export interface ManagerWorkspaceData {
  stats: WorkspaceStats;
  stages: StageMetric[];
  members: TeamMemberWorkspaceData[];
}

export interface WorkspaceStageInfo {
  stage_name: string;
  owner_username: string | null;
  owner_name: string | null;
  /** Owner is each chapter's project PM (Stage Management owner is a PM role). */
  owner_per_project?: boolean;
  group_email: string | null;
  sla_days: number | null;
  /** Single-person stage (Stage Management → Direct move). */
  direct_move?: boolean;
  can_manage: boolean;
  /** Most common next/previous stage across workflows; individual items carry their own `next_stage`. */
  next_stage?: string | null;
  previous_stage?: string | null;
  /** Stage Management "Owner by client": client code -> owner's display name. */
  client_owners?: Record<string, string>;
}

/** A project in the viewer's scope (portfolio cards). */
export interface WorkspaceProjectSummary {
  code: string;
  title?: string | null;
  client?: string | null;
  division_code?: string | null;
  pm_username?: string | null;
  pm_name?: string | null;
  hpm_username?: string | null;
  hpm_name?: string | null;
  workflow_name?: string | null;
  open_count: number;
  done_count: number;
  delayed_count: number;
}

export interface WorkspaceTeamManager {
  username: string;
  display_name: string;
  role?: string | null;
  /** Team stages this manager owns. */
  stage_names: string[];
}

export interface WorkspaceTeam {
  team: string;
  stage_names: string[];
}

export interface WorkspacePerson {
  username: string;
  display_name: string;
  role: string | null;
  stage_names: string[];
  open_count: number;
  open_pages: number;
  completed_count: number;
}

export interface WorkspacePipeline {
  stages: WorkspaceStageInfo[];
  items: WorkspaceItem[];
  people: WorkspacePerson[];
  completed_window_days: number;
  /** Processes (workflows) with their stages in flow order. Optional for older backends. */
  workflows?: WorkspaceWorkflow[];
  /** Portfolio: one per project in the items (busiest first). */
  projects?: WorkspaceProjectSummary[];
  /** Team manager: the team they oversee, every stage of it (with work or not) and all its managers. */
  team_name?: string | null;
  team_stage_names?: string[];
  team_managers?: WorkspaceTeamManager[];
  /** View only: open chapters one step before the team's stages. */
  incoming?: WorkspaceItem[];
  /** Admin: every team and its stages (Team filter). */
  teams?: WorkspaceTeam[];
}

export interface WorkspaceWorkflow {
  workflow_name: string;
  stages: string[];
}

export interface WorkspaceViewer {
  id: number;
  username: string;
  email: string;
  first_name?: string | null;
  last_name?: string | null;
  roles: string[];
  role?: string | null;
  team?: string | null;
  designation?: string | null;
}

export interface WorkspaceDashboardResponse {
  role: WorkspaceRole;
  viewer: WorkspaceViewer;
  user_workspace: UserWorkspaceData | null;
  teamlead_workspace: TeamLeadWorkspaceData | null;
  manager_workspace: ManagerWorkspaceData | null;
  pipeline: WorkspacePipeline | null;
  generated_at?: string | null;
  /** No stage or project is mapped to the viewer in Stage Management: only their own tasks are shown. */
  no_mapped_stages?: boolean;
}

// ── Requests ────────────────────────────────────────────────────────────────

export interface AssignRequest {
  assignee: string | null;
  /** Required when assigning from Unassigned; kept on reassign when omitted. */
  qa_assignee?: string | null;
  priority?: Priority;
  planned_end_date?: string | null;
  notes?: string | null;
  notify: boolean;
  expected_custody_status?: CustodyStatus;
}

export type ChecklistKind = "confirm" | "question";

/** One line of a stage's hand-back checklist: confirm = tick box; question = Yes/No (Yes needs a detail). */
export interface ChecklistItem {
  key: string;
  label: string;
  kind: ChecklistKind;
}

export interface ChecklistAnswer {
  key: string;
  answer: boolean | "yes" | "no";
  detail?: string | null;
}

export interface ChecklistResult extends ChecklistItem {
  answer: boolean | "yes" | "no" | null;
  detail: string | null;
}

export interface HandbackRequest {
  notes: string;
  checklist_confirmed: boolean;
  checklist?: ChecklistAnswer[];
  expected_custody_status?: CustodyStatus;
}

export interface ReviewRequest {
  decision: "approve" | "rework";
  notes?: string | null;
  expected_custody_status?: CustodyStatus;
}

export interface MoveNextRequest {
  notify: boolean;
  expected_custody_status?: CustodyStatus;
  /** Required when the next stage's TAT type is Corrections; re-plans this chapter's remaining stages. */
  corrections?: number;
}

export interface MoveEmail {
  to: string[];
  cc: string[];
  subject: string;
  body: string;
  shipment_notes?: string | null;
}

export type BulkAction = "assign" | "handback" | "approve" | "rework" | "move_next";

export interface BulkRequest {
  action: BulkAction;
  task_ids: number[];
  assignee?: string | null;
  /** assign: QA person for every chapter (required for Unassigned ones). */
  qa_assignee?: string | null;
  notify: boolean;
  /** assign: one due date for every chapter (server caps it at each chapter's stage due). */
  planned_end_date?: string | null;
  /** handback: shared note (+ checklist); rework: what needs fixing. */
  notes?: string | null;
  checklist_confirmed?: boolean;
  /** handback: extra note for individual chapters, keyed by task id. */
  item_notes?: Record<number, string> | null;
  /** move_next: one edited hand-off email for all moved chapters (else one automatic mail per chapter). */
  email?: MoveEmail | null;
  /** handback: checklist answers per stage (selected chapters may span stages). */
  checklist_by_stage?: Record<string, ChecklistAnswer[]> | null;
  /** move_next into a Corrections stage: count per task id. */
  corrections?: Record<number, number> | null;
}

export type BulkResultStatus = "ok" | "skipped" | "conflict" | "forbidden" | "error";

export interface BulkResultItem {
  task_id: number;
  status: BulkResultStatus;
  message: string | null;
  item: WorkspaceItem | null;
}

export interface BulkResponse {
  results: BulkResultItem[];
}

export interface ActivityEvent {
  at: string | null;
  actor: string | null;
  kind: string;
  action: string | null;
  text: string;
}

export interface ActivityResponse {
  task: WorkspaceItem;
  events: ActivityEvent[];
}

export interface Recipient {
  username: string | null;
  name: string | null;
  email: string;
}

export interface MoveNextPreview {
  task_id: number;
  from_stage: string;
  next_stage: string | null;
  next_owner_username: string | null;
  next_owner_name: string | null;
  to: Recipient[];
  cc: Recipient[];
  subject: string;
  late_days: number;
  /** Next stage is a Corrections stage: ask the count before moving. */
  corrections_required?: boolean;
  corrections_estimate?: number | null;
  corrections_per_days?: number | null;
  corrections_saved?: number | null;
}

export interface ReplanStage {
  stage_name: string;
  days: number;
  how: string;
  estimated: boolean;
  start: string;
  due: string;
  old_due: string | null;
}

export interface ReplanPreview {
  stage_name: string;
  corrections: number;
  days: number | null;
  how: string;
  stages: ReplanStage[];
  finish_old: string | null;
  finish_new: string | null;
  finish_shift_days: number | null;
}

export interface ScheduleResponse {
  stage_name: string;
  date_from: string;
  date_to: string;
  items: WorkspaceItem[];
  truncated: boolean;
}

/** GET /workspace/chapters/{id}/task — the chapter's task in its current stage (chapter folder page). */
export interface ChapterTaskPerson {
  username: string;
  display_name: string;
  open: number;
  pages: number;
}
export interface ChapterTask {
  chapter_id: number;
  stage_name: string | null;
  item: WorkspaceItem | null;
  can_manage: boolean;
  is_assignee: boolean;
  /** Viewer is the chapter's QA person (may review). */
  is_qa?: boolean;
  /** May change the chapter's files (assignee / stage owner or lead / Admin) — same rule the server enforces. */
  can_write: boolean;
  owner_name: string | null;
  people: ChapterTaskPerson[];
  /** In a Corrections stage: the entered count (null = still on the estimate). */
  corrections?: { count: number | null; estimate: number | null; can_change: boolean } | null;
}

/** GET /workspace/projects/{id}/tasks — every chapter's current-stage task (project chapter page). */
export interface ProjectTaskRow {
  chapter_id: number;
  item: WorkspaceItem;
  can_manage: boolean;
  is_assignee: boolean;
  is_qa?: boolean;
}
export interface ProjectTasks {
  project_id: number;
  tasks: ProjectTaskRow[];
  people: Record<string, ChapterTaskPerson[]>;
  owners: Record<string, string | null>;
  /** Chapters whose files the viewer may change (Bulk Upload lists only these). Optional for older backends. */
  writable_chapter_ids?: number[];
}

export interface CustodyConflict {
  message: string;
  current: WorkspaceItem | null;
}
