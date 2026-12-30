export interface ErrorResponse {
  status: "error";
  code: string;
  message: string;
  field_errors: Record<string, string> | null;
  details: Record<string, string | number | boolean | null> | null;
}

export interface Viewer {
  id: number;
  username: string;
  email: string;
  first_name?: string;
  last_name?: string;
  roles: string[];
  role?: string | null;
  additional_roles?: string[];
  additional_teams?: string[];
  customer_access?: string[];
  is_active: boolean;
  team?: string;
}

export interface SessionAuth {
  mode: "cookie" | "bearer" | null;
  expires_at: string | null;
}

export interface SessionState {
  authenticated: boolean;
  auth_mode: "cookie";
  expires_at: string | null;
}

export interface SessionLoginRequest {
  username: string;
  password: string;
  redirect_to?: string | null;
}

export interface SessionLoginResponse {
  status: "ok";
  session: SessionState;
  viewer: Viewer;
  redirect_to: string;
}

export interface SessionRegisterRequest {
  username: string;
  email: string;
  password: string;
  confirm_password: string;
  redirect_to?: string | null;
}

export interface SessionRegisterResponse {
  status: "ok";
  user: Viewer;
  redirect_to: string;
}

export interface SessionGetResponse {
  authenticated: boolean;
  viewer: Viewer | null;
  auth: SessionAuth;
}

export interface SessionDeleteResponse {
  status: "ok";
  redirect_to: string;
}

export interface DashboardStats {
  total_projects: number;
  on_time_rate: number;
  on_time_trend: string;
  avg_days: number;
  avg_days_trend: string;
  delayed_count: number;
  delayed_trend: string;
}

export interface ProjectSummary {
  id: number;
  code: string;
  title: string;
  client_id: number | null;
  client_name: string | null;
  xml_standard: string;
  status: string;
  team_id: number | null;
  chapter_count: number;
  file_count: number;
  workflow_name: string | null;
  project_code?: string | null;
  project_title?: string | null;
  // WMS project fields
  division_code?: string | null;
  customer_contact?: string | null;
  category?: string | null;
  composition?: string | null;
  project_manager?: string | null;
  sales_person?: string | null;
  priority?: string | null;
  edition?: string | null;
  color?: string | null;
  trim_size?: string | null;
  copyright_year?: number | null;
  manuscript_pages?: number | null;
  estimated_pages?: number | null;
  actual_pages?: number | null;
  isbn_no?: string | null;
  eisbn_no?: string | null;
  kind?: string | null;
  copyediting_level?: string | null;
  billing_location?: string | null;
  billing_type?: string | null;
  alt_text?: string | null;
  accessibility?: string | null;
  due_date?: string | null;
  file_details?: Record<string, unknown> | null;
  created_at?: string | null;
  updated_at?: string | null;
  is_delayed?: boolean;
  // Additive projects-list fields (B5/B6) — only filled by the list endpoints.
  chapter_status_counts?: ChapterStatusCounts | null;
  current_stages?: { stage: string; count: number }[] | null;
  ms_pages?: number | null;
  proof_pages?: number | null;
  wms_chapter_total?: number | null;
}

export interface ChapterStatusCounts {
  not_started: number;
  in_progress: number;
  with_qa: number;
  ready_to_move: number;
  completed: number;
}

export interface ChapterSummary {
  id: number;
  project_id: number;
  number: string;
  title: string;
  has_art: boolean;
  has_manuscript: boolean;
  has_indesign: boolean;
  has_proof: boolean;
  has_xml: boolean;
  xml_status?: string | null;
  indesign_status?: string | null;
  final_delivery_status?: string | null;
  style_status?: string | null;
  design_match_status?: string | null;
  structuring_status?: string | null;
  art_status?: string | null;
}

export interface DashboardResponse {
  viewer: Viewer;
  stats: DashboardStats;
  projects: ProjectSummary[];
}

export interface ProjectsPagination {
  offset: number;
  limit: number;
  total: number;
}

export interface ProjectsListResponse {
  projects: ProjectSummary[];
  pagination: ProjectsPagination;
}

export interface FileListItem extends FileRecord {
  project_code: string | null;
  project_title: string | null;
  chapter_number: string | null;
  chapter_title: string | null;
}

export interface FilesListResponse {
  files: FileListItem[];
  pagination: ProjectsPagination;
}

export interface ProjectWorkflowUpdateResponse {
  status: "ok";
  project: ProjectSummary;
}

export interface ProjectDetail extends ProjectSummary {
  chapters: ChapterSummary[];
}

export interface ProjectDetailResponse {
  project: ProjectDetail;
}

export interface ProjectChaptersResponse {
  project: ProjectSummary;
  chapters: ChapterSummary[];
}

export interface LockState {
  is_checked_out: boolean;
  checked_out_by_id: number | null;
  checked_out_by_username: string | null;
  checked_out_at: string | null;
  webdav_locked: boolean;
  webdav_locked_by: string | null;
  webdav_locked_at: string | null;
  /** download | editor_onlyoffice | editor_word | editor_collabora | editor_wysiwyg | editor_tinymce | editor_source | processing */
  lock_kind?: FileLockKind | null;
  lock_session_id?: number | null;
  lock_stage_name?: string | null;
  lock_started_at?: string | null;
  lock_elapsed_seconds?: number | null;
  locked_by_me?: boolean;
  can_force_release?: boolean;
}

export type FileLockKind =
  | "download"
  | "editor_onlyoffice"
  | "editor_word"
  | "editor_collabora"
  | "editor_wysiwyg"
  | "editor_tinymce"
  | "editor_source"
  | "processing";

export type FileLockEndReason =
  | "checked_in"
  | "cancelled"
  | "admin_released"
  | "editor_closed"
  | "editor_timeout"
  | "custody_change";

export interface FileLockSession {
  id: number;
  file_id: number | null;
  filename: string | null;
  category: string | null;
  file_deleted?: boolean;
  project_id: number | null;
  chapter_id: number | null;
  user_id: number | null;
  user: string | null;
  username: string | null;
  lock_kind: FileLockKind;
  lock_kind_label: string;
  stage_detail_id: number | null;
  stage_name: string | null;
  started_at: string | null;
  last_heartbeat_at: string | null;
  ended_at: string | null;
  active: boolean;
  duration_seconds: number | null;
  from_version: number | null;
  to_version: number | null;
  end_reason: FileLockEndReason | null;
  released_by: string | null;
  release_note: string | null;
  is_mine: boolean;
  /** only on GET /file-locks */
  project_code?: string | null;
  chapter?: string | null;
  can_force_release?: boolean;
}

export interface FileLockActionResponse {
  status: "ok";
  file_id: number;
  version?: number;
  session: FileLockSession | null;
  lock: LockState;
}

export interface ChapterTimeReport {
  chapter_id: number;
  project_id: number;
  total_seconds: number;
  stages: {
    stage_name: string;
    stage_detail_ids: number[];
    seconds: number;
    sessions: number;
    running: number;
    users: { user_id: number | null; user: string; seconds: number; sessions: number }[];
    files: { file_id: number | null; filename: string | null; seconds: number; sessions: number }[];
  }[];
  active: FileLockSession[];
}

export interface ChapterCategoryCounts {
  Art: number;
  Manuscript: number;
  InDesign: number;
  Proof: number;
  XML: number;
  Miscellaneous: number;
}

export interface ChapterDetail extends ChapterSummary {
  category_counts: ChapterCategoryCounts;
}

export interface FileRecord {
  id: number;
  project_id: number;
  chapter_id: number | null;
  filename: string;
  file_type: string;
  category: string;
  uploaded_at: string;
  version: number;
  lock: LockState;
  available_actions: string[];
  size_bytes?: number | null;
  file_size?: string | null;
  uploaded_by?: string | null;
  page_count?: number | null;
  width?: number | null;
  height?: number | null;
  dpi?: number | null;
  color_profile?: string | null;
  source_file_id?: number | null;
  is_original?: boolean;
  /** Sub-folder inside the category (chapter_folders.id); null = category top level. */
  folder_id?: number | null;
}

export interface FileDeleteInfo {
  file_id: number;
  filename: string;
  category: string;
  project_id: number;
  chapter_id: number | null;
}

export interface FileDeleteResponse {
  status: "ok";
  deleted: FileDeleteInfo;
  redirect_to: string | null;
}

export interface FileCheckoutResponse {
  status: "ok";
  file_id: number;
  lock: LockState;
  redirect_to: string | null;
}

export interface UploadSkippedItem {
  filename: string;
  code: string;
  message: string;
}

export interface UploadResultItem {
  file: FileRecord;
  operation: "created" | "replaced";
  archive_path: string | null;
  archived_version_num: number | null;
}

export interface FileUploadResponse {
  status: "ok";
  uploaded: UploadResultItem[];
  skipped: UploadSkippedItem[];
  redirect_to: string | null;
  /** Plan email drafts awaiting approval (e.g. CGRN manuscript upload). */
  email_drafts?: import("@/api/stageDetails").PlanEmailDraft[];
}

export interface VersionRecord {
  id: number;
  file_id: number;
  version_num: number;
  archived_filename: string;
  archived_path: string;
  uploaded_at: string;
  uploaded_by_id: number | null;
  uploaded_by_name?: string | null;
  uploaded_by_username?: string | null;
}

export interface FileVersionsFile {
  id: number;
  filename: string;
  current_version: number;
}

export interface FileVersionsResponse {
  file: FileVersionsFile;
  versions: VersionRecord[];
}

export interface ProcessingStartResponse {
  status: "processing";
  message: string;
  source_file_id: number;
  process_type: string;
  mode: string;
  source_version: number;
  lock: LockState;
  status_endpoint: string | null;
  job_id: number | null;
  job_status_endpoint: string | null;
}

export interface ProcessingStatusResponse {
  status: "processing" | "completed" | "failed";
  source_file_id: number;
  process_type: string;
  derived_file_id: number | null;
  derived_filename: string | null;
  error: string | null;
  compatibility_status: string;
  legacy_status_endpoint: string;
  current_step?: string | null;
  progress_pct?: number;
}

export interface ProcessingJobResponse {
  id: number;
  file_id: number;
  process_type: string;
  status: string;
  current_step: string | null;
  progress_pct: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface TechnicalIssue {
  key: string;
  label: string;
  category: string | null;
  count: number;
  found: string[];
  options: string[];
}

export interface TechnicalScanResponse {
  status: "ok";
  file: FileRecord;
  issues: TechnicalIssue[];
  raw_scan: Record<string, unknown>;
  onlyoffice_available: boolean;
  collabora_url?: string | null;
  findings?: any[];
  inconsistencies?: any;
  spelling_summary?: any;
  ia_report?: any;
  stats?: any;
  active_stylesheet?: StylesheetSummary | null;
}

export interface TechnicalApplyResponse {
  status: "completed";
  source_file_id: number;
  new_file_id: number;
  new_file: FileRecord;
}

export interface StructuringProcessedFile {
  filename: string;
  exists: true;
}

export interface StructuredBlock {
  index: number;
  type: "paragraph" | "table" | "footnote" | "endnote";
  style: string;
  html: string;
  ref_index: number | null;
}

export interface StructuredContentResponse {
  status: "ok";
  filename: string;
  blocks: StructuredBlock[];
  available_styles: string[];
}

export interface StructuringReviewEditor {
  mode: "structuring";
  onlyoffice_available: boolean;
  collabora_url?: string | null;
  wopi_mode: "structuring";
  save_mode: "wopi_autosave";
}

export interface StructuringReviewActions {
  save_endpoint: string;
  export_href: string;
  return_href: string | null;
  return_mode: "route" | "history";
}

export interface StructuringReviewResponse {
  status: "ok";
  viewer: Viewer;
  file: FileRecord;
  processed_file: StructuringProcessedFile;
  editor: StructuringReviewEditor;
  actions: StructuringReviewActions;
  styles: string[];
  char_styles?: string[];
  client_name?: string | null;
  tag_set?: string | null;
}

export interface StructuringSaveResponse {
  status: "ok";
  file_id: number;
  saved_change_count: number;
  target_filename: string;
}

export interface AdminDashboardStats {
  total_users: number;
  total_files: number;
  total_validations: number;
  total_macro: number;
}

export interface AdminDashboardResponse {
  viewer: Viewer;
  stats: AdminDashboardStats;
}

export interface AdminRole {
  id: number;
  name: string;
  description: string | null;
}

export interface AdminUserRole {
  id: number;
  name: string;
}

export interface AdminUser {
  id: number;
  username: string;
  email: string;
  is_active: boolean;
  roles: AdminUserRole[];
}

export interface AdminUsersPagination {
  offset: number;
  limit: number;
  total: number;
}

export interface AdminUsersResponse {
  users: AdminUser[];
  roles: AdminRole[];
  pagination: AdminUsersPagination;
}

export interface AdminRolesResponse {
  roles: AdminRole[];
}

export interface AdminCreateUserRequest {
  username: string;
  email: string;
  password: string;
  role_id: number;
}

export interface AdminCreateUserResponse {
  status: "ok";
  user: AdminUser;
  redirect_to: string | null;
}

export interface AdminUpdateRoleRequest {
  role_id: number;
}

export interface AdminUpdateRoleResponse {
  status: "ok";
  user: AdminUser;
  previous_role_ids: number[];
  redirect_to: string | null;
}

export interface AdminUpdateStatusRequest {
  is_active: boolean;
}

export interface AdminStatusUser {
  id: number;
  is_active: boolean;
}

export interface AdminUpdateStatusResponse {
  status: "ok";
  user: AdminStatusUser;
  redirect_to: string | null;
}

export interface AdminEditUserRequest {
  email: string | null;
}

export interface AdminEditUserResponse {
  status: "ok";
  user: AdminUser;
  redirect_to: string | null;
}

export interface AdminPasswordUpdateRequest {
  new_password: string;
}

export interface AdminPasswordUser {
  id: number;
}

export interface AdminPasswordUpdateResponse {
  status: "ok";
  user: AdminPasswordUser;
  password_updated: boolean;
  redirect_to: string | null;
}

export interface AdminDeleteUser {
  user_id: number;
}

export interface AdminDeleteUserResponse {
  status: "ok";
  deleted: AdminDeleteUser;
  redirect_to: string | null;
}

export interface ChapterCreateRequest {
  number: string;
  title: string;
}

export interface ChapterCreateResponse {
  status: "ok";
  chapter: ChapterSummary;
  redirect_to: string | null;
}

export interface ChapterRenameRequest {
  number: string;
  title: string;
}

export interface ChapterRenameResponse {
  status: "ok";
  chapter: ChapterSummary;
  previous_number: string;
  redirect_to: string | null;
}

export interface ChapterDeleteInfo {
  project_id: number;
  chapter_id: number;
  chapter_number: string;
}

export interface ChapterDeleteResponse {
  status: "ok";
  deleted: ChapterDeleteInfo;
  redirect_to: string | null;
}

export interface ChapterDetailResponse {
  project: ProjectSummary;
  chapter: ChapterDetail;
  active_tab: string;
  viewer: Viewer;
}

export interface ChapterFilesResponse {
  project: ProjectSummary;
  chapter: ChapterDetail;
  files: FileRecord[];
  viewer: Viewer;
  /** Art track Input folder: true for the project's PM, a Manager or an Admin. */
  can_write_art_input?: boolean;
}

export interface NotificationItem {
  id: string;
  type: "file_upload";
  title: string;
  description: string;
  relative_time: string;
  icon: string;
  color: string;
  file_id: number | null;
  project_id: number | null;
  chapter_id: number | null;
}

export interface NotificationsResponse {
  notifications: NotificationItem[];
  refreshed_at: string;
}

export interface ProjectBootstrapResponse {
  project: ProjectSummary;
  chapters: ChapterSummary[];
  ingested_files: FileRecord[];
  redirect_to: string;
  next?: string | null;
}

export interface ActivityEntityRef {
  title: string;
}

export interface ActivityItem {
  id: string;
  type: string;
  title: string;
  description: string;
  project: ActivityEntityRef;
  chapter: ActivityEntityRef;
  category: string;
  timestamp: string;
}

export interface ActivitiesSummary {
  total: number;
  today: number;
}

export interface ActivitiesResponse {
  summary: ActivitiesSummary;
  activities: ActivityItem[];
}

// ─── Editorial Stylesheets ───────────────────────────────────────────────────

export interface IARow {
  element: string;
  subtype: string;
  pattern: string;
}

export interface IATemplateRow {
  element: string;
  subtype: string;
  pattern: string;
  example: string | null;
  /** CE checklist rule this row sets, and the option it implies. */
  ce_rule_no?: number | null;
  ce_option?: number | null;
}

export type CESeverity = "Critical" | "Major" | "Minor" | "Informational";

/** One rule of the CE checklist catalog (CE_rules_tool_input.xlsx). */
export interface CERule {
  sno: number;
  name: string;
  group: string;
  description: string;
  options: string[];
  handling: string;
  behaviour: string;
  severity: CESeverity;
  needs: string;
  notes: string;
  source_point: number | null;
  detectable: "auto" | "flag" | "manual";
  /** One entry per option, in the engine's option order (Option N = forms[N-1]). */
  forms?: CERuleForm[];
  /** House-style rules 92+ are off until a stylesheet enables them. */
  default_enabled?: boolean;
  /** Projected IA patterns detected by this rule */
  ia_patterns?: { element: string; subtype: string; pattern: string; option: number | null }[];
}

export interface CERuleForm {
  label: string;
  preview: string;
}

export interface CERulesResponse {
  rules: CERule[];
}

/** A stylesheet's setting for one checklist rule; omitted fields inherit. */
export interface CERuleSetting {
  enabled?: boolean;
  option?: number | string;
  severity?: CESeverity;
  custom_template?: string;
}

export type CERuleSettings = Record<string, CERuleSetting>;

export interface StylesheetSourceFile {
  id: number;
  filename: string;
}

export interface StylesheetSummary {
  id: number;
  project_id: number;
  name: string;
  description: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string | null;
  created_by_id: number | null;
  selected_ia_rows: IARow[];
  analyzed_file_ids: number[];
  source_files: StylesheetSourceFile[];
  ce_rules?: CERuleSettings;
  style_profile?: Record<string, unknown>;
}

export interface StylesheetsListResponse {
  project_id: number;
  stylesheets: StylesheetSummary[];
  active_stylesheet: StylesheetSummary | null;
}

export interface StylesheetCreateRequest {
  name: string;
  description?: string | null;
  selected_ia_rows?: IARow[];
  analyzed_file_ids?: number[];
  ce_rules?: CERuleSettings;
  style_profile?: Record<string, unknown>;
}

export interface StylesheetCreateResponse {
  status: "ok";
  stylesheet: StylesheetSummary;
}

export interface StylesheetUpdateRequest {
  name?: string | null;
  description?: string | null;
  selected_ia_rows?: IARow[] | null;
  ce_rules?: CERuleSettings | null;
  style_profile?: Record<string, unknown> | null;
}

export interface StylesheetUpdateResponse {
  status: "ok";
  stylesheet: StylesheetSummary;
}

// --- Import edits from the S4C Editorial Style Sheet (.docx) ---
export type DocxImportSection = "rules" | "words" | "orgs" | "abbr" | "settings";
export type DocxImportKind =
  | "changed" | "enabled" | "disabled" | "unresolved" | "conflict" | "added" | "removed" | "edited";

export interface DocxImportCandidate {
  option: number;
  label: string;
  preview: string;
  score?: number | null;
}

export interface DocxImportChange {
  id: string;
  section: DocxImportSection;
  kind: DocxImportKind;
  target: string;
  title: string;
  before?: string | null;
  after?: string | null;
  detail: string;
  default_selected: boolean;
  sno?: number | null;
  option?: number | string | null;
  current?: string | null;
  docx_text?: string | null;
  candidates: DocxImportCandidate[];
  best_option?: number | null;
}

export interface DocxImportPreviewResponse {
  source: "upload" | "ce_support";
  upload_token?: string | null;
  filename: string;
  format: "s4c" | "customer";
  stylesheet_id: number;
  exported_from_id?: number | null;
  base_hash?: string | null;
  current_hash?: string | null;
  stale: boolean;
  snapshot: boolean;
  changes: DocxImportChange[];
  warnings: string[];
}

export interface DocxImportApplyRequest {
  source: "upload" | "ce_support";
  upload_token?: string | null;
  filename?: string | null;
  accepted: string[];
  resolutions: Record<string, number | string>;
}

export interface DocxImportApplyResponse {
  status: "ok";
  stylesheet: StylesheetSummary;
  applied: string[];
}

export interface DocxImportPendingItem {
  stylesheet_id: number;
  stylesheet_name: string;
  filename: string;
  modified: string;
  change_count: number;
  sha256: string;
}

export interface StylesheetDeleteResponse {
  status: "ok";
  deleted_id: number;
}

export interface StylesheetActivateResponse {
  status: "ok";
  activated_id: number;
  deactivated_ids: number[];
}

export interface IATemplateResponse {
  rows: IATemplateRow[];
}

export interface TriggeredIARule {
  element: string;
  subtype: string;
  pattern: string;
  count: number;
  example_surfaces: string[];
  ce_rule_no?: number | null;
  ce_option?: number | null;
}

export interface TriggeredCERuleOption {
  option: number;
  label: string;
  count: number;
  examples: string[];
}

export interface TriggeredCERule {
  sno: number;
  name: string;
  /** Catalog domain the rule belongs to (e.g. "Units and measurements"). */
  group?: string;
  dominant_option: number;
  conflict: boolean;
  options: TriggeredCERuleOption[];
}

export interface AnalyzeFilesForStylesheetResponse {
  analyzed_files: { id: number; filename: string }[];
  triggered_rules: TriggeredIARule[];
  triggered_ce_rules?: TriggeredCERule[];
  total_findings: number;
}

export interface DocxMatchedRule {
  sno: number;
  rule_name: string;
  option: number | string;
  severity: CESeverity;
  enabled: boolean;
  confidence: number;
  source_label: string;
  source_value: string;
  explanation: string;
}

export interface DocxMatchedIARow {
  element: string;
  subtype: string;
  pattern: string;
  confidence: number;
  source_label: string;
  source_value: string;
}

export interface DocxStylesheetParseResponse {
  metadata: Record<string, string>;
  suggested_name: string;
  suggested_description: string;
  detected_preset_id: string;
  matched_ce_rules: Record<string, DocxMatchedRule>;
  matched_ia_rows: DocxMatchedIARow[];
  word_list: string[];
  total_specs_scanned: number;
  matched_rules_count: number;
  layout?: "springer_sectioned" | "lww_3table" | string;
  style_profile?: StyleProfile;
  unresolved_specs?: UnresolvedSpec[];
}

export interface WordReplacement {
  find: string;
  replace: string;
  note?: string;
}

/** Stylesheet lists used by the list-driven rules (word list, acronyms, registered terms, ...). */
export interface StyleProfile {
  publisher?: string;
  book_type?: string;
  list_style?: string;
  word_list?: string[];
  word_replacements?: WordReplacement[];
  org_names?: WordReplacement[];
  registered_terms?: string[];
  acronyms_no_spellout?: string[];
  avoid_words?: Record<string, string>;
  ic_preferred?: Record<string, string>;
  unit_style?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface UnresolvedSpec {
  row: number;
  section: string;
  label: string;
  value: string;
}

export interface XhtmlSaveResponse {
  status: "ok";
  file_id: number;
}
