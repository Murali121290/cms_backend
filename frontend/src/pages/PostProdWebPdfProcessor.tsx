import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import 'pdfjs-viewer-element';
import {
  ArrowLeft,
  CheckCircle2, Lock, Unlock, ShieldAlert, AlertCircle,
  Edit,
  Filter,
  FolderOpen,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Upload,
  User as UserIcon,
  XCircle,
  ChevronUp,
  ChevronDown,
  Settings,
  Play,
  Bookmark,
  FileText,
  SlidersHorizontal,
  ShieldCheck,
  Layers,
  Type,
  AlignLeft,
  FileCheck2,
  GripVertical,
  ChevronRight,
  Folder,
  CornerDownRight,
  Download,
  Check,
  X,
  Edit2,
  ExternalLink,
  Link2,
  AlertTriangle,
  Globe,
  Mail,
  Tag,
  Crop,
  Undo2,
  Redo2,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { toast } from '@/store/useToastStore';
import { useToast as useToastState } from '@/components/ui/useToast';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';
import { useSessionStore } from '@/stores/sessionStore';
import { Select } from '@/components/ui/Select';
import { Input } from '@/components/ui/Input';
import { useRBAC } from '@/hooks/useRBAC';
import { getUserDisplayName } from '@/utils/userUtils';
import { formatDateTime } from '@/utils/dateUtils';
import {
  listProjects,
  createProject,
  updateProject,
  deleteProject,
  listProjectFiles,
  mergeProjectFiles,
  trimProjectPDF,
  generateBookmarks,
  getExistingBookmarksInfo,
  acceptExistingBookmarks,
  type ExistingBookmarksInfo,
  getBookmarks,
  updateBookmarks,
  generateLinks,
  getExistingTocLinksInfo,
  validateTocLinks,
  type TocValidationResult,
  getAllPdfLinks,
  createCustomRangeLink,
  convertRangeLinkMode,
  validateStageLinks,
  scopedSectionLink,
  getDetectedSections,
  type DetectedSectionsResult,
  type ScopedSectionLinkResult,
  type StageValidationResult,
  type PdfLinkItem,
  acceptExistingTocLinks,
  type ExistingTocLinksInfo,
  generateLinkManual,
  generateUrlLinks,
  generateEmailLinks,
  generateEndnoteLinks,
  generateReferenceCitationLinks,
  generateCrossrefLinks,
  getSectionHeadings,
  addSectionHeading,
  deleteSectionHeading,
  type SectionHeadingsResult,
  getStructureWords,
  addStructureWord,
  deleteStructureWord,
  type StructureWordsResult,
  type StructureRank,
  getCustomCrossrefLabels,
  addCustomCrossrefLabel,
  deleteCustomCrossrefLabel,
  generateIndexLinks,
  generateGlossaryLinks,
  runValidationDiff,
  getPageDimensions,
  getPdfInfo,
  dedupeLinks,
  updatePageDimensions,
  updatePageLabels,
  getPageLinks,
  updatePageLink,
  getDocumentProperties,
  updateDocumentProperties,
  getPdfHistoryStatus,
  undoPdfEdit,
  quickTocLink,
  quickTocUnlink,
  quickTocBatch,
  quickTocCheck,
  suggestLink,
  type QuickTocCheckResult,
  type QuickTocCheckEntry,
  type QuickTocLinkPayload,
  redoPdfEdit,
  type PageDimensionItem,
  type PageLinkItem,
  type DocumentPropertiesResponse,
  type ValidationDiffReport,
  type UrlLinkDetail,
  type EmailLinkDetail,
  type EndnoteDetail,
  type ReferenceCitationDetail,
  type CrossrefDetail,
  type IndexLinkDetail,
  type GlossaryLinkDetail,
  type BookmarkItem,
  type WebPdfProject,
  type ProjectFile,
} from '@/api/webPdfProcessor';
import { usersApi, type User } from '@/api/users';

interface ClientCompany {
  id: number;
  company?: string;
  name_company?: string;
  first_name?: string;
  surname?: string;
  division?: string;
}

// ── Validation Badge ──────────────────────────────────────────────────────────

function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function ValidationBadge({ status }: { status: string | null }) {
  if (!status || status === 'Yet to start') {
    return (
      <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-muted/20 text-muted">
        Yet to start
      </span>
    );
  }
  if (status === 'Completed') {
    return (
      <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 border border-emerald-500/20">
        Completed
      </span>
    );
  }
  if (status === 'In-Progress') {
    return (
      <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-blue-500/10 text-blue-600 border border-blue-500/20">
        In-Progress
      </span>
    );
  }
  return (
    <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-muted/20 text-muted">
      {status}
    </span>
  );
}

// ── Assignee Dropdown ────────────────────────────────────────────────────────

function AssigneeDropdown({
  value,
  onChange,
  users,
}: {
  value: string;
  onChange: (val: string) => void;
  users: User[];
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const popoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function onClickOutside(e: MouseEvent) {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    }
    if (isOpen) document.addEventListener('mousedown', onClickOutside);
    if (!isOpen) setSearchQuery('');
    return () => document.removeEventListener('mousedown', onClickOutside);
  }, [isOpen]);

  const activeUsers = users.filter((u) => u.active_status);

  const filteredUsers = activeUsers.filter((u) => {
    if (!searchQuery) return true;
    const display = getUserDisplayName(u);
    return display.toLowerCase().includes(searchQuery.toLowerCase());
  });

  const currentLabel = (() => {
    if (!value) return '— Unassigned —';
    const u = activeUsers.find((u) => u.user_name === value);
    if (!u) return value;
    return getUserDisplayName(u);
  })();

  return (
    <div className="relative flex items-center" ref={popoverRef}>
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); setIsOpen((prev) => !prev); }}
        className={`flex items-center justify-between min-w-[130px] max-w-[200px] text-[11px] bg-transparent border rounded-md pl-2 pr-6 py-0.5 text-primary font-medium focus:outline-none focus:ring-1 focus:ring-primary/40 transition-colors relative ${isOpen ? 'border-primary ring-1 ring-primary/40' : 'border-transparent hover:border-border'
          } cursor-pointer`}
        title={currentLabel}
      >
        <span className="truncate leading-tight block w-full text-left">{currentLabel}</span>
        <span
          className="pointer-events-none absolute right-1.5 text-muted transition-transform duration-200 flex-shrink-0 text-[9px]"
          style={{ transform: isOpen ? 'rotate(180deg)' : 'none' }}
        >▾</span>
      </button>

      {isOpen && (
        <div className="absolute top-[calc(100%+6px)] left-0 min-w-[200px] w-max max-w-[260px] bg-card border border-border shadow-[0_12px_40px_-8px_rgba(0,0,0,0.18)] rounded-xl py-1.5 z-[200] max-h-72 flex flex-col backdrop-blur-3xl ring-1 ring-black/5">
          {/* Search */}
          <div className="px-1.5 pb-1 mb-1 border-b border-border/50 shrink-0 space-y-1">
            <div className="relative px-1 pt-1 pb-1">
              <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
              <input
                type="text"
                placeholder="Search assignee..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onClick={(e) => e.stopPropagation()}
                className="w-full bg-muted/50 border-none text-[11px] rounded-md pl-6 pr-2 py-1.5 text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/40"
              />
            </div>
            {/* Unassigned option */}
            <button
              type="button"
              className="w-full text-left px-2.5 py-1.5 text-[11px] text-muted-foreground hover:bg-muted/40 hover:text-foreground rounded-md transition-all flex items-center gap-2 group"
              onClick={(e) => { e.stopPropagation(); setIsOpen(false); if (value !== '') onChange(''); }}
            >
              <div className={`w-4 h-4 rounded flex items-center justify-center shrink-0 ${value === '' ? 'text-primary' : 'text-transparent'}`}>
                {value === '' && <CheckCircle2 size={12} strokeWidth={3} />}
              </div>
              <span className="group-hover:translate-x-0.5 transition-transform duration-200">— Unassigned —</span>
            </button>
          </div>

          {/* User list */}
          <div className="px-1.5 flex flex-col gap-0.5 overflow-y-auto">
            {filteredUsers.length === 0 ? (
              <div className="text-[11px] text-muted-foreground px-2.5 py-3 text-center">No results found</div>
            ) : (
              filteredUsers.map((u) => {
                const label = u.first_name || u.last_name
                  ? `${u.first_name || ''} ${u.last_name || ''}`.trim()
                  : u.user_name;
                const isSelected = value === u.user_name;
                return (
                  <button
                    key={u.id}
                    type="button"
                    className={`w-full text-left px-2.5 py-1.5 text-[11px] transition-all rounded-md flex items-center gap-2 group ${isSelected
                      ? 'bg-primary/10 text-primary font-medium'
                      : 'text-foreground hover:bg-muted/40'
                      }`}
                    onClick={(e) => { e.stopPropagation(); setIsOpen(false); if (value !== u.user_name) onChange(u.user_name); }}
                  >
                    <div className={`w-4 h-4 rounded flex items-center justify-center shrink-0 transition-colors ${isSelected ? 'text-primary' : 'text-transparent'}`}>
                      {isSelected && <CheckCircle2 size={12} strokeWidth={3} />}
                      {!isSelected && <UserIcon size={12} strokeWidth={2} className="opacity-0 group-hover:opacity-40 text-muted-foreground transition-opacity" />}
                    </div>
                    <span className={`truncate transition-transform duration-200 ${!isSelected && 'group-hover:translate-x-0.5'}`}>{label}</span>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Project Card ──────────────────────────────────────────────────────────────

interface ProjectCardProps {
  project: WebPdfProject;
  users: User[];
  onDelete: (id: number) => void;
  onEdit: (project: WebPdfProject) => void;
  onRefresh: () => void;
  onSelect: (project: WebPdfProject) => void;
}

function ProjectCard({ project, users, onDelete, onEdit, onRefresh, onSelect }: ProjectCardProps) {
  const viewer = useSessionStore((s) => s.viewer);
  const { isTeamLead } = useRBAC();
  const myUsername = (viewer?.username || '').trim().toLowerCase();

  const handleCardClick = () => {
    const assigned = (project.assignee || '').trim().toLowerCase();

    if (!assigned) {
      toast.error('This project is not assigned to anyone. Assign it to open it.');
      return;
    }

    if (assigned && myUsername && assigned !== myUsername) {
      const assignedUser = users.find((u) =>
        (u.user_name || '').toLowerCase() === assigned ||
        String(u.id) === assigned
      );
      const assigneeName = assignedUser
        ? ((assignedUser.first_name || assignedUser.last_name)
          ? `${assignedUser.first_name || ''} ${assignedUser.last_name || ''}`.trim()
          : assignedUser.user_name)
        : project.assignee;
      toast.error(`This project is assigned to ${assigneeName}. You cannot open it.`);
      return;
    }

    onSelect(project);
  };

  const handleAssigneeChange = async (newAssignee: string) => {
    try {
      await updateProject(project.id, { assignee: newAssignee });
      let displayName = 'Unassigned';
      if (newAssignee) {
        const user = users.find((u) => u.user_name === newAssignee || String(u.id) === newAssignee);
        if (user) {
          displayName = user.first_name || user.last_name
            ? `${user.first_name || ''} ${user.last_name || ''}`.trim()
            : user.user_name;
        } else {
          displayName = newAssignee;
        }
      }
      toast.success(`Assigned to ${displayName} successfully`);
      onRefresh();
    } catch (err) {
      console.error('Failed to update assignee', err);
      toast.error('Failed to update assignee');
    }
  };

  return (
    <div
      onClick={handleCardClick}
      className="p-4 rounded-xl border bg-card border-border cursor-pointer shadow-sm hover:shadow-md hover:border-primary/40 transition-all duration-300 flex flex-col justify-between group"
    >
      <div>
        {/* Header row */}
        <div className="flex justify-between items-start gap-2">
          <div className="min-w-0">
            <h3
              className="font-semibold text-sm text-text truncate m-0 group-hover:text-primary transition-colors"
              title={project.project_name}
            >
              {project.project_name}
            </h3>
            <p className="text-[11px] text-muted mt-0.5">
              {project.client} {project.client_code && `(${project.client_code})`}
            </p>
          </div>

          <div className="flex items-center gap-1 shrink-0">
            <button
              onClick={(e) => { e.stopPropagation(); onEdit(project); }}
              className="text-muted hover:text-primary transition-colors p-1 rounded hover:bg-primary/10"
              title="Edit Assignee"
            >
              <Edit size={14} />
            </button>
            {isTeamLead && (
              <button
                onClick={(e) => { e.stopPropagation(); onDelete(project.id); }}
                className="text-muted hover:text-red-500 transition-colors p-1 rounded hover:bg-red-50 dark:hover:bg-red-950/30"
                title="Delete Project"
              >
                <Trash2 size={14} />
              </button>
            )}
          </div>
        </div>

        {/* Assignee + Status badge / Download row */}
        <div className="mt-3 flex items-center justify-between text-[11px] gap-2">
          <div className="flex items-center gap-1 text-muted min-w-0 flex-1" onClick={(e) => e.stopPropagation()}>
            <UserIcon size={12} className="text-muted/70 shrink-0" />
            <AssigneeDropdown
              value={project.assignee || ''}
              onChange={handleAssigneeChange}
              users={users}
            />
          </div>
          {(() => {
            const isCompleted =
              project.status === 'Glossary Linked' ||
              project.validation_status === 'Completed' ||
              project.validation_status === 'Passed' ||
              project.validation_status === 'pass' ||
              project.validation_status === 'validated' ||
              !!project.completed_at;

            if (isCompleted) {
              return (
                <a
                  href={`/api/v2/post-prod/web-pdf-processor/projects/${project.id}/final-pdf`}
                  download
                  onClick={(e) => e.stopPropagation()}
                  className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-600 border border-emerald-500/30 transition-colors shrink-0"
                  title="Download Final Web PDF"
                >
                  <Download size={11} />
                  <span>Download</span>
                </a>
              );
            }

            return <ValidationBadge status={project.validation_status} />;
          })()}
        </div>

        {/* Progress bar visual indicator */}
        <div className="mt-3">
          {(() => {
            const statusSteps: { [key: string]: number } = {
              'Merged': 1,
              'Trimmed': 2,
              'Fonts Checked': 3,
              'Security Checked': 4,
              'Bookmarked': 5,
              'TOC Linked': 6,
              'URL Linked': 7,
              'Email Linked': 8,
              'Endnote Linked': 9,
              'Crossref Linked': 10,
              'Index Linked': 11,
              'Glossary Linked': 12,
              'Validated': 13,
            };
            const isProjectCompleted =
              project.status === 'Glossary Linked' ||
              project.status === 'Validated' ||
              project.validation_status === 'Completed' ||
              project.validation_status === 'Passed' ||
              project.validation_status === 'pass' ||
              project.validation_status === 'validated' ||
              !!project.completed_at;
            let currentStep = statusSteps[project.status] || 0;
            // If project is marked completed or validated, ensure 13/13 is represented
            if (isProjectCompleted && currentStep < 13) {
              currentStep = 13;
            }
            const progressPercent = Math.min((currentStep / 13) * 100, 100);

            return (
              <>
                <div className="flex items-center justify-between text-[10px] text-muted font-bold mb-1">
                  <span>Progress</span>
                  <span>{currentStep}/13 Steps · {Math.round(progressPercent)}%</span>
                </div>
                <div className="h-2 w-full bg-border rounded-full overflow-hidden">
                  <div
                    className="h-full bg-primary transition-all duration-500 rounded-full"
                    style={{ width: `${progressPercent}%` }}
                  />
                </div>
              </>
            );
          })()}
        </div>
      </div>

      {/* Timeline Dates: Assigned, Started, Completed */}
      {(project.assigned_at || project.started_at || project.completed_at) && (
        <div className="mt-2.5 pt-2 border-t border-border/40 grid grid-cols-2 gap-y-1 gap-x-2 text-[10px]">
          {project.assigned_at && (
            <div className="flex flex-col">
              <span className="text-muted/70 text-[9px]">Assigned</span>
              <span className="text-text font-medium truncate" title={formatDateTime(project.assigned_at)}>
                {formatDateTime(project.assigned_at)}
              </span>
            </div>
          )}
          {project.started_at && (
            <div className="flex flex-col">
              <span className="text-muted/70 text-[9px]">Started</span>
              <span className="text-blue-600 font-medium truncate" title={formatDateTime(project.started_at)}>
                {formatDateTime(project.started_at)}
              </span>
            </div>
          )}
          {project.completed_at && (
            <div className="flex flex-col">
              <span className="text-muted/70 text-[9px]">Completed</span>
              <span className="text-emerald-600 font-medium truncate" title={formatDateTime(project.completed_at)}>
                {formatDateTime(project.completed_at)}
              </span>
            </div>
          )}
          {(() => {
            const startIso = project.started_at || project.assigned_at;
            const endIso = project.completed_at;
            if (!startIso || !endIso) return null;
            const diffMs = new Date(endIso).getTime() - new Date(startIso).getTime();
            if (!Number.isFinite(diffMs) || diffMs < 0) return null;
            const totalMinutes = Math.round(diffMs / 60000);
            const hours = Math.floor(totalMinutes / 60);
            const mins = totalMinutes % 60;
            return (
              <div className="flex flex-col">
                <span className="text-muted/70 text-[9px]">Total Hours</span>
                <span className="text-primary font-semibold truncate" title={`${hours}hrs ${mins}m`}>
                  {hours}hrs {mins}m
                </span>
              </div>
            );
          })()}
        </div>
      )}

      {/* Footer */}
      <div className="mt-3 pt-2 border-t border-border/60 flex items-center justify-between text-[10px] text-muted font-medium">
        <span>
          Created: {formatDateTime(project.uploaded_at)}
        </span>
        {project.total_pages ? (
          <span className="px-1.5 py-0.5 rounded bg-muted/60 text-muted-foreground font-semibold" title="Output PDF">
            {project.total_pages.toLocaleString()} pages · {formatBytes(project.size_bytes ?? 0)}
          </span>
        ) : (
          <span className={project.status === 'Merged' ? 'text-emerald-600' : ''}>
            {project.status === 'Merged' ? '✓ Merged' : 'Ready'}
          </span>
        )}
      </div>
    </div>
  );
}

// ── Category Label ────────────────────────────────────────────────────────────

const CATEGORY_LABELS: Record<string, { label: string; color: string }> = {
  FC: { label: 'Cover', color: 'bg-violet-500/10 text-violet-600 border-violet-500/20' },
  FM: { label: 'Front Matter', color: 'bg-blue-500/10 text-blue-600 border-blue-500/20' },
  TEXT: { label: 'Chapter', color: 'bg-primary/10 text-primary border-primary/20' },
  BM: { label: 'Back Matter', color: 'bg-amber-500/10 text-amber-600 border-amber-500/20' },
  BC: { label: 'Back Cover', color: 'bg-pink-500/10 text-pink-600 border-pink-500/20' },
};

// ── Main page ─────────────────────────────────────────────────────────────────

export function PostProdWebPdfProcessor() {
  useDocumentTitle('Web PDF Processor — S4Carlisle CMS');
  const navigate = useNavigate();
  const { isTeamLead } = useRBAC();
  const { projectId } = useParams<{ projectId: string }>();

  const [projects, setProjects] = useState<WebPdfProject[]>([]);
  const [clients, setClients] = useState<ClientCompany[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Workspace state
  const [selectedProject, setSelectedProject] = useState<WebPdfProject | null>(null);
  const [projectFiles, setProjectFiles] = useState<(ProjectFile & { selected: boolean })[]>([]);
  const [loadingFiles, setLoadingFiles] = useState(false);
  const [merging, setMerging] = useState(false);

  // Trim
  const [trimMode, setTrimMode] = useState('trimbox');
  const [trimMargins, setTrimMargins] = useState({ top: 0, right: 0, bottom: 0, left: 0 });
  const [standardizeSize, setStandardizeSize] = useState(false);
  const [removeMarks, setRemoveMarks] = useState(false);
  const [trimming, setTrimming] = useState(false);
  const [showCustomTrim, setShowCustomTrim] = useState(false);

  // Fonts Check
  const [activeStep, setActiveStep] = useState(1);
  const [checkingFonts, setCheckingFonts] = useState(false);
  const [fixingFonts, setFixingFonts] = useState(false);
  const [fontsStatus, setFontsStatus] = useState<any>(null);
  const [checkingSecurity, setCheckingSecurity] = useState(false);
  const [securityStatus, setSecurityStatus] = useState<any>(null);

  const [showEditBookmarksModal, setShowEditBookmarksModal] = useState(false);
  const [pageLabelMenu, setPageLabelMenu] = useState<{ x: number; y: number; page: number } | null>(null);
  const [showLabelPagesModal, setShowLabelPagesModal] = useState(false);
  const [labelTargetPage, setLabelTargetPage] = useState(1);
  const [labelTotalPages, setLabelTotalPages] = useState(1);
  const [labelSubset, setLabelSubset] = useState<'all' | 'selected' | 'range'>('selected');
  const [labelPagesInput, setLabelPagesInput] = useState('1');
  const [labelStyle, setLabelStyle] = useState<'D' | 'r' | 'R' | 'a' | 'A' | ''>('D');
  const [labelPrefix, setLabelPrefix] = useState('');
  const [labelStart, setLabelStart] = useState(1);
  const [savingPageLabels, setSavingPageLabels] = useState(false);
  const [editLinksMode, setEditLinksMode] = useState(false);
  const [editLinkModal, setEditLinkModal] = useState<{
    mode: 'create' | 'edit';
    page: number;
    rect: [number, number, number, number];
    xref?: number | null;
    link_index?: number | null;
    kind: 'goto' | 'uri';
    target_page: number;
    uri: string;
    // auto-fill from the text under the box
    srcText?: string;
    suggestNote?: string;
    suggesting?: boolean;
    userTyped?: boolean;
  } | null>(null);
  const [savingLinkEdit, setSavingLinkEdit] = useState(false);
  const pageLinksCacheRef = useRef<Map<string, { width_pt: number; height_pt: number; links: PageLinkItem[] }>>(new Map());
  const linksDirtyRef = useRef(false);
  const lastLinkToastRef = useRef(0);
  const [linkOverlayNonce, setLinkOverlayNonce] = useState(0);
  // Read the text under a link box and fill the target (URL / DOI / e-mail / page).
  // auto = true when a box was just drawn: never overwrite what the user already typed.
  const fillLinkFromText = async (page: number, rect: [number, number, number, number], auto: boolean) => {
    if (!selectedProject) return;
    setEditLinkModal((m) => (m && m.rect === rect ? { ...m, suggesting: true } : m));
    try {
      const sg = await suggestLink(selectedProject.id, page, rect);
      setEditLinkModal((m) => {
        if (!m || m.rect !== rect) return m;
        const base = { ...m, suggesting: false, srcText: sg.text, suggestNote: sg.note };
        if (auto && m.userTyped) return base;
        if (sg.kind === 'uri' && sg.uri) return { ...base, kind: 'uri' as const, uri: sg.uri };
        if (sg.kind === 'goto' && sg.target_page) return { ...base, kind: 'goto' as const, target_page: sg.target_page, target_label: sg.target_label || undefined } as any;
        return base;
      });
    } catch {
      setEditLinkModal((m) => (m && m.rect === rect ? { ...m, suggesting: false, suggestNote: 'Could not read the text under the box' } : m));
    }
  };
  const fillLinkFromTextRef = useRef(fillLinkFromText);
  fillLinkFromTextRef.current = fillLinkFromText;
  const [overlapLinksMenu, setOverlapLinksMenu] = useState<{
    x: number;
    y: number;
    page: number;
    links: PageLinkItem[];
  } | null>(null);
  const [showDocPropsModal, setShowDocPropsModal] = useState(false);
  const [loadingDocProps, setLoadingDocProps] = useState(false);
  const [savingDocProps, setSavingDocProps] = useState(false);
  const [docPropsMeta, setDocPropsMeta] = useState<DocumentPropertiesResponse | null>(null);
  const [docPropsForm, setDocPropsForm] = useState({
    title: '',
    author: '',
    subject: '',
    keywords: '',
    creator: '',
    producer: '',
  });
  const openDocPropsRef = useRef<() => void>(() => { });
  const [dimMode, setDimMode] = useState<'scale' | 'crop'>('scale');
  const [pendingCropRect, setPendingCropRect] = useState<{ page: number; rect: [number, number, number, number] } | null>(null);
  const [canUndoPdf, setCanUndoPdf] = useState(false);
  const [canRedoPdf, setCanRedoPdf] = useState(false);
  const [undoRedoBusy, setUndoRedoBusy] = useState(false);
  const [lockAspectRatio, setLockAspectRatio] = useState(false);
  const [showToolsMenu, setShowToolsMenu] = useState(false);
  const [editingBookmarksList, setEditingBookmarksList] = useState<BookmarkItem[]>([]);
  const [loadingBookmarks, setLoadingBookmarks] = useState(false);
  const [savingBookmarks, setSavingBookmarks] = useState(false);
  const [draggedBookmarkIndex, setDraggedBookmarkIndex] = useState<number | null>(null);
  const [dragOverIndex, setDragOverIndex] = useState<number | null>(null);
  // Quick-bookmark editor: selection, undo history, unsaved flag
  const [selectedBms, setSelectedBms] = useState<number[]>([]);
  const [bmDirty, setBmDirty] = useState(false);
  const [showBmCloseConfirm, setShowBmCloseConfirm] = useState(false);
  // Quick TOC Link (Alt+L): 2-step pending source, check panel
  const [tocPending, setTocPending] = useState<(QuickTocLinkPayload & { title: string }) | null>(null);
  const [showTocCheck, setShowTocCheck] = useState(false);
  const [tocCheck, setTocCheck] = useState<QuickTocCheckResult | null>(null);
  const [tocCheckLoading, setTocCheckLoading] = useState(false);
  const [tocBusy, setTocBusy] = useState(false);
  const [tocFilter, setTocFilter] = useState<'all' | 'problems'>('problems');
  const [tocTwoWay, setTocTwoWay] = useState(false); // only for the panel's Link / Fix all buttons
  const bmUndoRef = useRef<BookmarkItem[][]>([]);
  const bmLastClickRef = useRef<number | null>(null);
  // Printed page labels from the PDF (index 0 = PDF page 1), e.g. ['i','ii',…,'1','2']
  const [bmPageLabels, setBmPageLabels] = useState<string[] | null>(null);

  // Bookmarks
  const [generatingBookmarks, setGeneratingBookmarks] = useState(false);
  const [acceptingExistingBookmarks, setAcceptingExistingBookmarks] = useState(false);
  const [existingBookmarksInfo, setExistingBookmarksInfo] = useState<ExistingBookmarksInfo | null>(null);
  const [checkingExistingBookmarks, setCheckingExistingBookmarks] = useState(false);
  const [includeSubheadings, setIncludeSubheadings] = useState(true);
  // Bookmark depth: 0 = TOC only, 2 = + headings inside chapters (Level 2), 3 = Level 2 & 3. Remembered per project.
  const [headingDepth, setHeadingDepthState] = useState<number>(0);
  const headingDepthKey = (pid?: number) => `webpdf.bookmarkHeadingDepth.${pid ?? 'none'}`;
  const setHeadingDepth = (v: number) => {
    setHeadingDepthState(v);
    if (selectedProject?.id) localStorage.setItem(headingDepthKey(selectedProject.id), String(v));
  };
  useEffect(() => {
    const saved = selectedProject?.id ? localStorage.getItem(headingDepthKey(selectedProject.id)) : null;
    setHeadingDepthState(saved ? Number(saved) || 0 : 0);
  }, [selectedProject?.id]);
  const [bookmarksStatus, setBookmarksStatus] = useState<any>(null);

  // TOC Links (Step 6)
  const [generatingLinks, setGeneratingLinks] = useState(false);
  const [analyzingLinks, setAnalyzingLinks] = useState(false);
  const [linkType, setLinkType] = useState<'one_way' | 'two_way' | 'none'>('two_way');
  const [tocValidation, setTocValidation] = useState<TocValidationResult | null>(null);
  const [validatingToc, setValidatingToc] = useState(false);
  const [tocValidationOnlyIssues, setTocValidationOnlyIssues] = useState(false);
  const [linkExplorerOpen, setLinkExplorerOpen] = useState(false);
  const [dupResult, setDupResult] = useState<{ count: number; fixed: boolean } | null>(null);
  const [dupBusy, setDupBusy] = useState<'analyze' | 'fix' | null>(null);
  const [allPdfLinks, setAllPdfLinks] = useState<PdfLinkItem[]>([]);
  const [loadingAllLinks, setLoadingAllLinks] = useState(false);
  const [linkSearch, setLinkSearch] = useState('');
  const [linkCategoryFilter, setLinkCategoryFilter] = useState<string>('ALL');
  const [linkModeFilter, setLinkModeFilter] = useState<'ALL' | 'one_way' | 'two_way'>('ALL');
  const [customFromPage, setCustomFromPage] = useState('');
  const [customToPage, setCustomToPage] = useState('');
  const [customLinkMode, setCustomLinkMode] = useState<'one_way' | 'two_way'>('two_way');
  const [creatingCustomLink, setCreatingCustomLink] = useState(false);
  const [scopedSection, setScopedSection] = useState<'toc' | 'endnotes' | 'crossref' | 'index' | 'glossary'>('toc');
  const [scopedResult, setScopedResult] = useState<ScopedSectionLinkResult | null>(null);
  const [detectedSections, setDetectedSections] = useState<DetectedSectionsResult | null>(null);
  const [detectingSections, setDetectingSections] = useState(false);
  const [detectedPick, setDetectedPick] = useState(0);
  // ── Step ticks ─────────────────────────────────────────────────────────
  // `statuses` = the step's own status first, then the statuses of later steps.
  // Projects with per-step tracking (completed_steps) tick only steps that were really applied;
  // older projects fall back to the old rule (any later status ticks it).
  const STEP_ORDER = ['Merged', 'Trimmed', 'Fonts Checked', 'Security Checked', 'Bookmarked', 'TOC Linked',
    'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked', 'Validated'];
  const stepDone = (statuses: string[]): boolean => {
    if (!selectedProject) return false;
    const done = selectedProject.completed_steps;
    if (!done) return statuses.includes(selectedProject.status);
    // statuses[0] === current status: applied just now in this session (completed_steps refreshes on reload)
    return done.includes(statuses[0]) || selectedProject.status === statuses[0];
  };
  const stepTracking = (): boolean => !!selectedProject?.completed_steps;
  // Total pages + file size of the current output PDF (shown next to "PDF Preview")
  const [pdfInfo, setPdfInfo] = useState<{ total_pages: number; size_bytes: number; tagged?: boolean } | null>(null);
  const formatFileSize = (bytes: number): string => {
    if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
    if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  };
  // After a step finishes the screen only updates `status`; fetch the saved completed steps again
  // so the ticks / Skipped labels are right without reloading the page.
  useEffect(() => {
    const pid = selectedProject?.id;
    if (!pid) return;
    let cancelled = false;
    listProjects()
      .then((all) => {
        const fresh = all.find((p) => p.id === pid);
        if (!cancelled && fresh) {
          setSelectedProject((prev) =>
            prev && prev.id === pid ? { ...prev, completed_steps: fresh.completed_steps ?? null } : prev
          );
        }
      })
      .catch(() => {});
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProject?.id, selectedProject?.status]);
  // Not applied, but a later step was: the user skipped it.
  const stepSkipped = (status: string): boolean => {
    const done = selectedProject?.completed_steps;
    if (!done || done.includes(status)) return false;
    const idx = STEP_ORDER.indexOf(status);
    return done.some((s) => STEP_ORDER.indexOf(s) > idx);
  };
  // User-added section heading names (e.g. "Citations" for References)
  const [sectionHeadings, setSectionHeadings] = useState<SectionHeadingsResult | null>(null);
  const [headingInput, setHeadingInput] = useState('');
  const [scopedSettingsOpen, setScopedSettingsOpen] = useState(false);
  const [savingHeading, setSavingHeading] = useState(false);
  useEffect(() => {
    getSectionHeadings().then(setSectionHeadings).catch(() => {});
    getStructureWords().then(setStructureWords).catch(() => {});
  }, []);
  // TOC structure words: which label words mean which bookmark level
  const [structureWords, setStructureWords] = useState<StructureWordsResult | null>(null);
  const [structureInput, setStructureInput] = useState('');
  const [structureRank, setStructureRank] = useState<StructureRank>('group');
  const [savingStructure, setSavingStructure] = useState(false);
  const handleAddStructureWord = async () => {
    const word = structureInput.trim();
    if (!word) return;
    setSavingStructure(true);
    try {
      const custom = await addStructureWord(structureRank, word);
      setStructureWords((prev) => (prev ? { ...prev, custom } : prev));
      setStructureInput('');
      toast.success(`Saved — regenerate bookmarks to apply "${word}"`);
    } catch (err: any) {
      toast.error(err.message || 'Failed to save structure word');
    } finally {
      setSavingStructure(false);
    }
  };
  const handleDeleteStructureWord = async (rank: StructureRank, word: string) => {
    try {
      const custom = await deleteStructureWord(rank, word);
      setStructureWords((prev) => (prev ? { ...prev, custom } : prev));
    } catch (err: any) {
      toast.error(err.message || 'Failed to remove structure word');
    }
  };
  const handleAddHeading = async () => {
    const name = headingInput.trim();
    if (!name || scopedSection === 'crossref') return;
    setSavingHeading(true);
    try {
      const custom = await addSectionHeading(scopedSection, name);
      setSectionHeadings((prev) => (prev ? { ...prev, custom } : prev));
      setHeadingInput('');
      toast.success(`Saved — click Detect to find "${name}" sections`);
    } catch (err: any) {
      toast.error(err.message || 'Failed to save heading name');
    } finally {
      setSavingHeading(false);
    }
  };
  const handleDeleteHeading = async (section: 'toc' | 'endnotes' | 'references' | 'index' | 'glossary', name: string) => {
    try {
      const custom = await deleteSectionHeading(section, name);
      setSectionHeadings((prev) => (prev ? { ...prev, custom } : prev));
    } catch (err: any) {
      toast.error(err.message || 'Failed to remove heading name');
    }
  };
  useEffect(() => {
    setDetectedSections(null);
    setDetectedPick(0);
  }, [selectedProject?.id]);
  const applyDetected = (
    det: DetectedSectionsResult | null,
    section: 'toc' | 'endnotes' | 'crossref' | 'index' | 'glossary',
    idx: number,
  ) => {
    const item = det?.sections?.[section]?.[idx];
    if (!item) return;
    setCustomFromPage(item.field_range);
    setCustomToPage(item.target_range);
    setDetectedPick(idx);
    setScopedResult(null);
  };
  const [stageValidations, setStageValidations] = useState<Record<string, StageValidationResult | null>>({});
  const [validatingStage, setValidatingStage] = useState<string | null>(null);
  const [stageValidationOnlyMissing, setStageValidationOnlyMissing] = useState<Record<string, boolean>>({});

  const handleValidateStage = async (stage: 'url' | 'email' | 'endnotes' | 'crossref' | 'index' | 'glossary') => {
    if (!selectedProject) return;
    setValidatingStage(stage);
    try {
      const labelsToUse = stage === 'crossref' ? await _resolveActiveCustomLabels() : undefined;
      const res = await validateStageLinks(selectedProject.id, stage, labelsToUse);
      setStageValidations((prev) => ({ ...prev, [stage]: res }));
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || `Failed to validate ${stage} links`);
    } finally {
      setValidatingStage(null);
    }
  };

  const renderStageValidation = (stage: string) => {
    const res = stageValidations[stage];
    if (!res) return null;
    const onlyMissing = !!stageValidationOnlyMissing[stage];
    const filtered = onlyMissing ? res.entries.filter((e) => e.status !== 'valid') : res.entries;
    return (
      <div className="mt-3 p-3 rounded-lg border border-border bg-surface-2 space-y-2 text-xs">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="font-semibold text-foreground">
            Validation ({res.valid}/{res.total} Valid)
          </div>
          <div className="flex items-center gap-2">
            <label className="flex items-center gap-1.5 cursor-pointer text-muted-foreground">
              <input
                type="checkbox"
                checked={onlyMissing}
                onChange={(e) => setStageValidationOnlyMissing((prev) => ({ ...prev, [stage]: e.target.checked }))}
                className="accent-primary"
              />
              Show missing only
            </label>
            <Button
              size="sm"
              variant="outline"
              disabled={validatingStage === stage}
              onClick={() => handleValidateStage(stage as any)}
            >
              {validatingStage === stage ? 'Refreshing...' : 'Refresh'}
            </Button>
          </div>
        </div>
        <div className="flex gap-3 text-[11px]">
          <span className="text-emerald-600 font-medium">✓ Valid: {res.valid}</span>
          <span className="text-red-600 font-medium">✗ Missing: {res.missing}</span>
        </div>
        {filtered.length > 0 && (
          <div className="max-h-40 overflow-y-auto border border-border rounded bg-background">
            <table className="w-full text-left border-collapse text-[11px]">
              <thead className="sticky top-0 bg-surface-2 border-b border-border text-muted-foreground">
                <tr>
                  <th className="py-1 px-2">Item</th>
                  <th className="py-1 px-2">Page</th>
                  <th className="py-1 px-2">Target</th>
                  <th className="py-1 px-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {filtered.slice(0, 200).map((e, idx) => (
                  <tr key={idx} className="border-b border-border/50 last:border-0">
                    <td className="py-1 px-2 truncate max-w-[150px]" title={e.label}>{e.label}</td>
                    <td className="py-1 px-2">
                      {e.page_label || e.page}
                    </td>
                    <td className="py-1 px-2">
                      {e.target_page != null ? (e.target_label || e.target_page) : '—'}
                    </td>
                    <td className="py-1 px-2 font-medium">
                      {e.status === 'valid' ? (
                        <span className={e.http_status && e.http_status >= 400 ? 'text-amber-600' : 'text-emerald-600'}>
                          {e.http_status ? `✓ ${e.http_status}` : '✓ Valid'}
                        </span>
                      ) : (
                        <span className="text-red-600">
                          {e.http_status ? `✗ ${e.http_status}` : e.detail_status ? `✗ ${e.detail_status}` : '✗ Missing'}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    );
  };

  useEffect(() => {
    setAllPdfLinks([]);
    setCustomFromPage('');
    setCustomToPage('');
    setLinkExplorerOpen(false);
    setTocValidation(null);
  }, [selectedProject?.id]);
  const [preserveExistingLinks, setPreserveExistingLinks] = useState(false);
  const [existingTocLinksInfo, setExistingTocLinksInfo] = useState<ExistingTocLinksInfo | null>(null);
  const [acceptingExistingTocLinks, setAcceptingExistingTocLinks] = useState(false);
  const [linksStatus, setLinksStatus] = useState<any>(null);
  const [linksAnalysisStatus, setLinksAnalysisStatus] = useState<any>(null);

  // URL Links (Step 7)
  const [urlLinksAnalysis, setUrlLinksAnalysis] = useState<any>(null);
  const [analyzingUrlLinks, setAnalyzingUrlLinks] = useState(false);
  const [applyingUrlLinks, setApplyingUrlLinks] = useState(false);
  const [colorUrls, setColorUrls] = useState(false);
  const [fixMultilineUrls, setFixMultilineUrls] = useState(true);
  const [fixMissingUrls, setFixMissingUrls] = useState(true);
  const [urlFilterTab, setUrlFilterTab] = useState<'all' | 'unlinked' | 'multiline' | 'broken' | 'mismatch' | 'valid' | 'restricted'>('all');
  const [editingUrlIdx, setEditingUrlIdx] = useState<number | null>(null);
  const [editingUrlValue, setEditingUrlValue] = useState<string>('');
  const [urlSearchQuery, setUrlSearchQuery] = useState<string>('');
  const [showUrlSettings, setShowUrlSettings] = useState<boolean>(false);

  // Email Links (Step 8)
  const [emailLinksAnalysis, setEmailLinksAnalysis] = useState<any>(null);
  const [analyzingEmailLinks, setAnalyzingEmailLinks] = useState(false);
  const [applyingEmailLinks, setApplyingEmailLinks] = useState(false);
  const [colorEmails, setColorEmails] = useState(false);

  // Endnote & Reference Links (Step 9)
  const [refMode, setRefMode] = useState<'numeric' | 'author_year'>('numeric');
  const [endnoteLinksAnalysis, setEndnoteLinksAnalysis] = useState<any>(null);
  const [analyzingEndnoteLinks, setAnalyzingEndnoteLinks] = useState(false);
  const [applyingEndnoteLinks, setApplyingEndnoteLinks] = useState(false);
  const [citationLinksAnalysis, setCitationLinksAnalysis] = useState<any>(null);
  const [analyzingCitationLinks, setAnalyzingCitationLinks] = useState(false);
  const [applyingCitationLinks, setApplyingCitationLinks] = useState(false);

  // Cross-Reference Links (Step 10)
  const [crossrefLinksAnalysis, setCrossrefLinksAnalysis] = useState<any>(null);
  const [analyzingCrossrefLinks, setAnalyzingCrossrefLinks] = useState(false);
  const [applyingCrossrefLinks, setApplyingCrossrefLinks] = useState(false);
  const [savedCustomCrossrefLabels, setSavedCustomCrossrefLabels] = useState<string[]>([]);
  const [activeCustomCrossrefLabels, setActiveCustomCrossrefLabels] = useState<string[]>([]);
  const [customCrossrefInput, setCustomCrossrefInput] = useState('');
  const [savingCustomCrossrefLabel, setSavingCustomCrossrefLabel] = useState(false);

  // Index Links (Step 11)
  const [indexLinksAnalysis, setIndexLinksAnalysis] = useState<any>(null);
  const [analyzingIndexLinks, setAnalyzingIndexLinks] = useState(false);
  const [applyingIndexLinks, setApplyingIndexLinks] = useState(false);

  // Glossary Links (Step 12)
  const [glossaryLinksAnalysis, setGlossaryLinksAnalysis] = useState<any>(null);
  const [analyzingGlossaryLinks, setAnalyzingGlossaryLinks] = useState(false);
  const [applyingGlossaryLinks, setApplyingGlossaryLinks] = useState(false);

  // Final Validation Diff (Step 13)
  const [validationDiffReport, setValidationDiffReport] = useState<ValidationDiffReport | null>(null);
  const [runningValidationDiff, setRunningValidationDiff] = useState(false);

  const [pdfRefreshKey, setPdfRefreshKey] = useState(Date.now());
  useEffect(() => {
    const pid = selectedProject?.id;
    if (!pid || !PDF_AVAILABLE_STATUSES.includes(selectedProject.status)) {
      setPdfInfo(null);
      return;
    }
    let cancelled = false;
    getPdfInfo(pid)
      .then((info) => { if (!cancelled) setPdfInfo(info); })
      .catch(() => { if (!cancelled) setPdfInfo(null); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProject?.id, selectedProject?.status, pdfRefreshKey]);
  const [previewPage, setPreviewPage] = useState<number | null>(null);
  const [highlightSearch, setHighlightSearch] = useState<string | null>(null);
  const [navNonce, setNavNonce] = useState(0);
  const highlightTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const PDF_AVAILABLE_STATUSES = [
    'Merged',
    'Trimmed',
    'Fonts Checked',
    'Security Checked',
    'Bookmarked',
    'TOC Linked',
    'URL Linked',
    'Email Linked',
    'Endnote Linked',
    'Crossref Linked',
    'Index Linked',
    'Glossary Linked',
  ];

  const triggerTemporaryHighlight = (page: number, searchText?: string | null) => {
    setPreviewPage(page);
    setNavNonce((n) => n + 1);
    if (highlightTimeoutRef.current) {
      clearTimeout(highlightTimeoutRef.current);
      highlightTimeoutRef.current = null;
    }
    if (searchText && searchText.trim()) {
      let clean = searchText.trim();
      if (clean.includes('://')) {
        clean = clean.split('://')[1];
      }
      // For multi-line text/URLs containing spaces or line breaks, pick the longest contiguous token
      // so PDF.js matches it reliably on the target page without breaking across lines.
      const tokens = clean.split(/\s+/).filter(Boolean);
      if (tokens.length > 1) {
        clean = tokens.reduce((best, cur) => (cur.length > best.length ? cur : best), tokens[0]);
      }
      if (clean.length <= 2 && /^\d+$/.test(clean)) {
        setHighlightSearch(null);
      } else {
        setHighlightSearch(clean);
      }
    } else {
      setHighlightSearch(null);
    }
  };

  // Load PDF into pdfjs-viewer-element when project, status, or refresh key changes
  const pdfViewerUrl = selectedProject && PDF_AVAILABLE_STATUSES.includes(selectedProject.status)
    ? `/api/v2/post-prod/web-pdf-processor/projects/${selectedProject.id}/final-pdf?t=${pdfRefreshKey}`
    : null;

  openDocPropsRef.current = async () => {
    if (!selectedProject) return;
    setShowDocPropsModal(true);
    setLoadingDocProps(true);
    try {
      const props = await getDocumentProperties(selectedProject.id);
      setDocPropsMeta(props);
      setDocPropsForm({
        title: props.title || '',
        author: props.author || '',
        subject: props.subject || '',
        keywords: props.keywords || '',
        creator: props.creator || '',
        producer: props.producer || '',
      });
    } catch (err: any) {
      toast.error(err?.message || 'Failed to load document properties');
      setShowDocPropsModal(false);
    } finally {
      setLoadingDocProps(false);
    }
  };

  useEffect(() => {
    const el = iframeRef.current as (HTMLElement & {
      initPromise?: Promise<any>;
      injectViewerStyles?: (css: string) => void;
      setViewerOptions?: (opts: Record<string, any>) => Promise<any>;
      iframe?: HTMLIFrameElement;
    }) | null;
    if (!el || !pdfViewerUrl) return;
    let cancelled = false;
    Promise.resolve(el.initPromise).then((res: any) => {
      if (cancelled) return;
      const app = res?.viewerApp || res;
      if (app?.pdfLinkService) {
        app.pdfLinkService.externalLinkTarget = 2; // LinkTarget.BLANK
      }
      el.setViewerOptions?.({ externalLinkTarget: 2 }).catch(() => { });

      if (app?.eventBus && !(app as any).__cmsScaleHooked) {
        (app as any).__cmsScaleHooked = true;
        app.eventBus.on('pagesinit', () => {
          if (app.pdfViewer) {
            app.pdfViewer.currentScaleValue = 'page-fit';
          }
        });
      }

      const iframeDoc = el.iframe?.contentDocument;
      if (iframeDoc && !(iframeDoc as any).__cmsBlankLinksHooked) {
        (iframeDoc as any).__cmsBlankLinksHooked = true;
        iframeDoc.addEventListener('click', (ev: MouseEvent) => {
          const docPropsBtn = (ev.target as HTMLElement | null)?.closest('#documentProperties');
          if (docPropsBtn) {
            ev.preventDefault();
            ev.stopPropagation();
            app?.secondaryToolbar?.close?.();
            openDocPropsRef.current();
            return;
          }
          const anchor = (ev.target as HTMLElement | null)?.closest('a[href]') as HTMLAnchorElement | null;
          const href = anchor?.getAttribute('href') || '';
          if (/^(https?:|mailto:|ftp:)/i.test(href)) {
            ev.preventDefault();
            ev.stopPropagation();
            window.open(href, '_blank', 'noopener,noreferrer');
          } else if (anchor && (href.startsWith('#') || anchor.classList.contains('internalLink'))) {
            setTimeout(() => {
              if (app?.pdfViewer) {
                app.pdfViewer.currentScaleValue = 'page-fit';
              }
            }, 60);
          }
        }, true);
        iframeDoc.addEventListener('contextmenu', (ev: MouseEvent) => {
          const thumb = (ev.target as HTMLElement | null)?.closest('.thumbnail[page-number], .thumbnail[data-page-number]') as HTMLElement | null;
          if (!thumb) {
            setPageLabelMenu(null);
            return;
          }
          ev.preventDefault();
          ev.stopPropagation();
          const pageNum = Math.max(1, Number(thumb.getAttribute('page-number') || thumb.getAttribute('data-page-number') || 1));
          const total = Number(app?.pagesCount || 1);
          const iframeRect = el.iframe?.getBoundingClientRect();
          const rawX = (iframeRect?.left ?? 0) + ev.clientX;
          const rawY = (iframeRect?.top ?? 0) + ev.clientY;
          const clampedX = Math.min(rawX, window.innerWidth - 190);
          const clampedY = Math.min(rawY, window.innerHeight - 60);
          setLabelTotalPages(total);
          setPageLabelMenu({ x: clampedX, y: clampedY, page: pageNum });
        }, true);
        iframeDoc.addEventListener('mousedown', () => setPageLabelMenu(null), true);
        iframeDoc.addEventListener('scroll', () => setPageLabelMenu(null), true);
      }

      el.injectViewerStyles?.(`
        :root {
          --sidebar-width: 264px;
        }
        #sidebarContainer {
          border-right: 1px solid rgba(255, 255, 255, 0.08) !important;
          background: #141820 !important;
        }
        #sidebarContent {
          box-shadow: none !important;
          border: none !important;
          border-radius: 0 !important;
        }
        #toolbarSidebar {
          background: #181d27 !important;
          border-bottom: 1px solid rgba(255, 255, 255, 0.08) !important;
          padding: 4px 8px !important;
        }
        #toolbarSidebar .toolbarButton,
        #viewsManagerHeader {
          white-space: nowrap !important;
          font-size: 12px !important;
        }
        #outlineView {
          padding: 6px 8px !important;
        }
        .treeItem > a {
          border-radius: 6px !important;
          padding: 5px 8px !important;
          line-height: 1.35 !important;
          font-size: 12px !important;
          transition: background-color 0.15s ease !important;
        }
        .treeItem > a:hover {
          background: rgba(255, 255, 255, 0.08) !important;
        }
        .treeItem.selected > a {
          background: rgba(59, 130, 246, 0.22) !important;
          color: #93c5fd !important;
        }
        * {
          scrollbar-width: thin;
          scrollbar-color: rgba(148, 163, 184, 0.3) transparent;
        }
        *::-webkit-scrollbar {
          width: 6px;
          height: 6px;
        }
        *::-webkit-scrollbar-track {
          background: transparent;
        }
        *::-webkit-scrollbar-thumb {
          background: rgba(148, 163, 184, 0.3);
          border-radius: 9999px;
        }
        *::-webkit-scrollbar-thumb:hover {
          background: rgba(148, 163, 184, 0.5);
        }
        .cms-temp-link-highlight {
          background-color: rgba(250, 204, 21, 0.35) !important;
          outline: 2px solid #f59e0b !important;
          outline-offset: 2px !important;
          border-radius: 3px !important;
          box-shadow: 0 0 8px rgba(245, 158, 11, 0.45) !important;
          z-index: 20 !important;
        }
        .cms-link-edit-layer {
          position: absolute;
          inset: 0;
          z-index: 1000 !important;
          cursor: crosshair;
          user-select: none;
          pointer-events: auto !important;
        }
        .cms-editing-links-active .annotationLayer,
        .cms-editing-links-active .annotationLayer a {
          pointer-events: none !important;
        }
        .cms-link-box {
          position: absolute;
          border: 2px solid #2563eb;
          background: rgba(59, 130, 246, 0.16);
          box-sizing: border-box;
          cursor: move;
          border-radius: 2px;
        }
        .cms-link-box.foreign {
          border: 2px dashed #dc2626 !important;
          background: rgba(220, 38, 38, 0.12) !important;
        }
        .cms-link-box.stacked::after {
          content: attr(data-stack);
          position: absolute; left: -2px; top: -16px;
          font: 700 10px/14px sans-serif; color: #fff; background: #dc2626;
          padding: 0 4px; border-radius: 3px; pointer-events: none;
        }
        .cms-link-box:hover {
          background: rgba(59, 130, 246, 0.26);
          border-color: #1d4ed8;
        }
        .cms-link-box.selected {
          border-color: #f59e0b;
          background: rgba(245, 158, 11, 0.22);
          z-index: 60 !important;
        }
        .cms-link-box.selected .cms-link-actions {
          display: flex;
        }
        .cms-link-handle {
          position: absolute;
          width: 9px;
          height: 9px;
          background: #ffffff;
          border: 1.5px solid #1d4ed8;
          border-radius: 2px;
          box-sizing: border-box;
        }
        .cms-link-handle[data-dir="nw"] { top: -5px; left: -5px; cursor: nwse-resize; }
        .cms-link-handle[data-dir="n"]  { top: -5px; left: calc(50% - 4.5px); cursor: ns-resize; }
        .cms-link-handle[data-dir="ne"] { top: -5px; right: -5px; cursor: nesw-resize; }
        .cms-link-handle[data-dir="e"]  { top: calc(50% - 4.5px); right: -5px; cursor: ew-resize; }
        .cms-link-handle[data-dir="se"] { bottom: -5px; right: -5px; cursor: nwse-resize; }
        .cms-link-handle[data-dir="s"]  { bottom: -5px; left: calc(50% - 4.5px); cursor: ns-resize; }
        .cms-link-handle[data-dir="sw"] { bottom: -5px; left: -5px; cursor: nesw-resize; }
        .cms-link-handle[data-dir="w"]  { top: calc(50% - 4.5px); left: -5px; cursor: ew-resize; }
        .cms-link-actions {
          position: absolute;
          top: -22px;
          right: 0;
          display: none;
          gap: 3px;
          background: #0f172a;
          border: 1px solid rgba(148, 163, 184, 0.35);
          border-radius: 4px;
          padding: 1px 4px;
          box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
          white-space: nowrap;
        }
        .cms-link-box:hover .cms-link-actions {
          display: flex;
        }
        .cms-link-act-btn {
          border: 0;
          background: transparent;
          color: #e2e8f0;
          font-size: 10px;
          font-weight: 600;
          padding: 1px 4px;
          cursor: pointer;
          border-radius: 3px;
        }
        .cms-link-act-btn:hover {
          background: rgba(59, 130, 246, 0.35);
          color: #ffffff;
        }
        .cms-link-act-btn.del:hover {
          background: rgba(239, 68, 68, 0.4);
          color: #fecaca;
        }
        .cms-link-draw-preview {
          position: absolute;
          border: 2px dashed #10b981;
          background: rgba(16, 185, 129, 0.18);
          pointer-events: none;
        }
        .cms-crop-overlay {
          position: absolute;
          inset: 0;
          z-index: 1010 !important;
          background: rgba(0, 0, 0, 0.25);
          user-select: none;
        }
        .cms-crop-box {
          position: absolute;
          border: 2px dashed #10b981;
          background: rgba(16, 185, 129, 0.12);
          box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.35);
          box-sizing: border-box;
          cursor: move;
        }
      `);
      el.setAttribute('src', pdfViewerUrl);
    });
    return () => {
      cancelled = true;
    };
  }, [pdfViewerUrl]);

  // Navigate directly to target page, scroll to the link, and highlight it for 10 seconds
  useEffect(() => {
    const el = iframeRef.current as (HTMLElement & {
      initPromise?: Promise<any>;
      iframe?: HTMLIFrameElement;
    }) | null;
    if (!el || !selectedProject || !previewPage) return;

    let cancelled = false;
    let pollTimer: ReturnType<typeof setTimeout> | null = null;

    const clearAllHighlights = (doc: Document | null | undefined) => {
      if (!doc) return;
      doc.querySelectorAll('.cms-temp-link-highlight').forEach((node) => {
        node.classList.remove('cms-temp-link-highlight');
      });
    };

    Promise.resolve(el.initPromise).then((res: any) => {
      if (cancelled) return;
      const app = res?.viewerApp || res;
      if (app?.pdfDocument) {
        app.page = previewPage;
      }
      if (app?.pdfViewer) {
        app.pdfViewer.currentScaleValue = 'page-fit';
      }

      const iframeDoc = el.iframe?.contentDocument;
      clearAllHighlights(iframeDoc);

      if (!highlightSearch || !iframeDoc) return;

      const needle = highlightSearch.toLowerCase();
      let attempts = 0;

      const tryHighlightOnPage = () => {
        if (cancelled) return;
        const pageEl = iframeDoc.querySelector(`.page[data-page-number="${previewPage}"]`);
        if (!pageEl) {
          if (attempts++ < 25) pollTimer = setTimeout(tryHighlightOnPage, 120);
          return;
        }

        const matchedEls: HTMLElement[] = [];

        // 1. Match rendered PDF link annotations by href (covers linked single & multi-line URLs/emails)
        pageEl.querySelectorAll<HTMLAnchorElement>('.annotationLayer a[href]').forEach((a) => {
          const href = (a.getAttribute('href') || '').toLowerCase();
          if (href && (href.includes(needle) || needle.includes(href.replace(/^https?:\/\//, '')))) {
            matchedEls.push(a);
          }
        });

        // 2. Fallback / additional match in the page's textLayer spans (covers unlinked URLs, TOC, index, etc.)
        if (matchedEls.length === 0) {
          pageEl.querySelectorAll<HTMLElement>('.textLayer span').forEach((span) => {
            const txt = (span.textContent || '').toLowerCase().trim();
            if (txt && (txt.includes(needle) || (txt.length >= 6 && needle.includes(txt)))) {
              matchedEls.push(span);
            }
          });
        }

        if (matchedEls.length > 0) {
          matchedEls.forEach((m) => m.classList.add('cms-temp-link-highlight'));
          matchedEls[0].scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
        } else if (attempts++ < 25) {
          // Wait for PDF.js to finish rendering annotationLayer/textLayer on the newly selected page
          pollTimer = setTimeout(tryHighlightOnPage, 120);
        }
      };

      pollTimer = setTimeout(tryHighlightOnPage, 120);
    });

    return () => {
      cancelled = true;
      if (pollTimer) clearTimeout(pollTimer);
    };
  }, [previewPage, highlightSearch, navNonce, selectedProject?.id]);

  // Interactive "Edit Links" overlay: resize/move/create/delete link annotations directly on PDF pages
  useEffect(() => {
    const el = iframeRef.current as (HTMLElement & {
      initPromise?: Promise<any>;
      iframe?: HTMLIFrameElement;
    }) | null;
    if (!el || !selectedProject || !pdfViewerUrl) return;

    let cancelled = false;
    let cleanupFns: Array<() => void> = [];

    Promise.resolve(el.initPromise).then((res: any) => {
      if (cancelled) return;
      const app = res?.viewerApp || res;
      const iframeDoc = el.iframe?.contentDocument;
      if (!iframeDoc || !app?.pdfViewer) return;

      const clearAllOverlays = () => {
        iframeDoc.body?.classList.remove('cms-editing-links-active');
        iframeDoc.querySelectorAll('.cms-link-edit-layer').forEach((n) => n.remove());
      };

      if (!editLinksMode) {
        clearAllOverlays();
        return;
      }

      iframeDoc.body?.classList.add('cms-editing-links-active');

      const projectId = selectedProject.id;

      const renderPageOverlay = async (pageNum: number) => {
        if (cancelled || !editLinksMode) return;
        const pageEl = iframeDoc.querySelector(`.page[data-page-number="${pageNum}"]`) as HTMLElement | null;
        const pageView = app.pdfViewer.getPageView(pageNum - 1);
        if (!pageEl || !pageView?.viewport) return;

        const cacheKey = `${projectId}-${pdfRefreshKey}-${pageNum}`;
        let info = pageLinksCacheRef.current.get(cacheKey);
        if (!info) {
          try {
            const fetched = await getPageLinks(projectId, pageNum);
            // An edit may have filled the cache while we waited: never overwrite newer data with this older fetch.
            info = pageLinksCacheRef.current.get(cacheKey)
              || { width_pt: fetched.width_pt, height_pt: fetched.height_pt, links: fetched.links };
            pageLinksCacheRef.current.set(cacheKey, info);
          } catch {
            return;
          }
        }
        if (cancelled || !editLinksMode) return;

        pageEl.querySelectorAll('.cms-link-edit-layer').forEach((n) => n.remove());
        const layer = iframeDoc.createElement('div');
        layer.className = 'cms-link-edit-layer';
        const viewport = pageView.viewport;
        // PyMuPDF rects are relative to the CropBox top-left; pdf.js works in PDF
        // user space (viewBox = CropBox). Shift by the CropBox origin, else pages
        // whose CropBox doesn't start at (0,0) show boxes offset.
        const vb: number[] = viewport.viewBox || [0, 0, info.width_pt, info.height_pt];
        const offX = vb[0];
        const topY = vb[3];

        const fitzToCss = (r: [number, number, number, number]) => {
          const pdfRect = [offX + r[0], topY - r[3], offX + r[2], topY - r[1]];
          const vr = viewport.convertToViewportRectangle(pdfRect);
          const left = Math.min(vr[0], vr[2]);
          const top = Math.min(vr[1], vr[3]);
          const width = Math.max(8, Math.abs(vr[2] - vr[0]));
          const height = Math.max(8, Math.abs(vr[3] - vr[1]));
          return { left, top, width, height };
        };

        const cssToFitz = (left: number, top: number, width: number, height: number): [number, number, number, number] => {
          const p1 = viewport.convertToPdfPoint(left, top);
          const p2 = viewport.convertToPdfPoint(left + width, top + height);
          const x0 = Math.min(p1[0], p2[0]) - offX;
          const x1 = Math.max(p1[0], p2[0]) - offX;
          const y0 = topY - Math.max(p1[1], p2[1]);
          const y1 = topY - Math.min(p1[1], p2[1]);
          return [
            Number(x0.toFixed(2)),
            Number(y0.toFixed(2)),
            Number(x1.toFixed(2)),
            Number(y1.toFixed(2)),
          ];
        };

        // Sort by area descending so smaller inner boxes sit on top of larger outer boxes
        const sortedLinks = [...info.links].sort((a, b) => {
          const areaA = Math.abs((a.rect[2] - a.rect[0]) * (a.rect[3] - a.rect[1]));
          const areaB = Math.abs((b.rect[2] - b.rect[0]) * (b.rect[3] - b.rect[1]));
          return areaB - areaA;
        });

        for (const link of sortedLinks) {
          const box = iframeDoc.createElement('div');
          box.className = 'cms-link-box';
          if (link.kind !== 'goto' && link.kind !== 'uri') box.classList.add('foreign');
          const same = info.links.filter((o) => {
            const ix = Math.max(0, Math.min(o.rect[2], link.rect[2]) - Math.max(o.rect[0], link.rect[0]));
            const iy = Math.max(0, Math.min(o.rect[3], link.rect[3]) - Math.max(o.rect[1], link.rect[1]));
            const a1 = (o.rect[2] - o.rect[0]) * (o.rect[3] - o.rect[1]);
            const a2 = (link.rect[2] - link.rect[0]) * (link.rect[3] - link.rect[1]);
            return ix * iy / Math.max(1e-6, a1 + a2 - ix * iy) >= 0.6;
          }).length;
          if (same > 1) {
            box.classList.add('stacked');
            box.setAttribute('data-stack', `×${same}`);
          }
          const pos = fitzToCss(link.rect);
          box.style.left = `${pos.left}px`;
          box.style.top = `${pos.top}px`;
          box.style.width = `${pos.width}px`;
          box.style.height = `${pos.height}px`;
          box.title = link.kind !== 'goto' && link.kind !== 'uri'
            ? 'Link into another PDF file (left over from the source) – remove it'
            : link.kind === 'uri'
            ? (link.uri || 'External URL')
            : `Go to page ${(link as any).target_label || link.target_page || '?'}`;

          const actions = iframeDoc.createElement('div');
          actions.className = 'cms-link-actions';

          const editBtn = iframeDoc.createElement('button');
          editBtn.type = 'button';
          editBtn.className = 'cms-link-act-btn';
          editBtn.textContent = 'Edit';
          editBtn.addEventListener('mousedown', (ev) => {
            ev.stopPropagation();
            ev.preventDefault();
          });
          editBtn.addEventListener('click', (ev) => {
            ev.stopPropagation();
            ev.preventDefault();
            setEditLinkModal({
              mode: 'edit',
              page: pageNum,
              rect: link.rect,
              xref: link.xref,
              link_index: link.link_index,
              kind: link.kind === 'uri' ? 'uri' : 'goto',
              target_page: (link as any).target_label || link.target_page || 1,
              uri: link.uri || '',
            });
          });

          const delBtn = iframeDoc.createElement('button');
          delBtn.type = 'button';
          delBtn.className = 'cms-link-act-btn del';
          delBtn.textContent = '×';
          delBtn.title = 'Delete link';
          delBtn.addEventListener('mousedown', (ev) => {
            ev.stopPropagation();
            ev.preventDefault();
          });
          delBtn.addEventListener('click', async (ev) => {
            ev.stopPropagation();
            ev.preventDefault();
            try {
              const updated = await updatePageLink(projectId, {
                action: 'delete',
                page: pageNum,
                xref: link.xref,
                link_index: link.link_index,
              });
              pageLinksCacheRef.current.set(cacheKey, { ...info!, links: updated.links });
              linksDirtyRef.current = true;
              toast.success('Link deleted');
              renderPageOverlay(pageNum);
            } catch (err: any) {
              toast.error(err?.message || 'Failed to delete link');
            }
          });

          actions.appendChild(editBtn);
          actions.appendChild(delBtn);
          box.appendChild(actions);

          for (const dir of ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']) {
            const handle = iframeDoc.createElement('div');
            handle.className = 'cms-link-handle';
            handle.setAttribute('data-dir', dir);
            box.appendChild(handle);
          }

          box.addEventListener('mousedown', (ev: MouseEvent) => {
            if ((ev.target as HTMLElement)?.closest('.cms-link-actions')) return;
            if (ev.button !== 0) return;
            ev.preventDefault();
            ev.stopPropagation();
            setOverlapLinksMenu(null);
            layer.querySelectorAll('.cms-link-box.selected').forEach((n) => n.classList.remove('selected'));
            box.classList.add('selected');
            const handleEl = (ev.target as HTMLElement)?.closest('.cms-link-handle') as HTMLElement | null;
            const dir = handleEl?.getAttribute('data-dir') || 'move';
            const startX = ev.clientX;
            const startY = ev.clientY;
            const origLeft = parseFloat(box.style.left);
            const origTop = parseFloat(box.style.top);
            const origW = parseFloat(box.style.width);
            const origH = parseFloat(box.style.height);
            let curLeft = origLeft;
            let curTop = origTop;
            let curW = origW;
            let curH = origH;

            const onMove = (mEv: MouseEvent) => {
              const dx = mEv.clientX - startX;
              const dy = mEv.clientY - startY;
              if (dir === 'move') {
                curLeft = origLeft + dx;
                curTop = origTop + dy;
              } else {
                if (dir.includes('e')) curW = Math.max(8, origW + dx);
                if (dir.includes('s')) curH = Math.max(8, origH + dy);
                if (dir.includes('w')) {
                  const nw = Math.max(8, origW - dx);
                  curLeft = origLeft + (origW - nw);
                  curW = nw;
                }
                if (dir.includes('n')) {
                  const nh = Math.max(8, origH - dy);
                  curTop = origTop + (origH - nh);
                  curH = nh;
                }
              }
              box.style.left = `${curLeft}px`;
              box.style.top = `${curTop}px`;
              box.style.width = `${curW}px`;
              box.style.height = `${curH}px`;
            };

            const onUp = async () => {
              iframeDoc.removeEventListener('mousemove', onMove, true);
              iframeDoc.removeEventListener('mouseup', onUp, true);
              if (curLeft === origLeft && curTop === origTop && curW === origW && curH === origH) return;
              const newRect = cssToFitz(curLeft, curTop, curW, curH);
              // Show the new size at once: any redraw while saving uses the new rect, not the old one.
              const cur = pageLinksCacheRef.current.get(cacheKey) || info!;
              pageLinksCacheRef.current.set(cacheKey, {
                ...cur,
                links: cur.links.map((l) =>
                  (link.xref != null ? l.xref === link.xref : l.link_index === link.link_index) ? { ...l, rect: newRect } : l),
              });
              try {
                const updated = await updatePageLink(projectId, {
                  action: 'update',
                  page: pageNum,
                  xref: link.xref,
                  link_index: link.link_index,
                  rect: newRect,
                });
                pageLinksCacheRef.current.set(cacheKey, { ...info!, links: updated.links });
                linksDirtyRef.current = true;
                if (Date.now() - lastLinkToastRef.current > 3000) {
                  lastLinkToastRef.current = Date.now();
                  toast.success('Link area updated');
                }
                renderPageOverlay(pageNum);
              } catch (err: any) {
                pageLinksCacheRef.current.set(cacheKey, cur);
                box.style.left = `${origLeft}px`;
                box.style.top = `${origTop}px`;
                box.style.width = `${origW}px`;
                box.style.height = `${origH}px`;
                toast.error(err?.message || 'Failed to update link area');
              }
            };

            iframeDoc.addEventListener('mousemove', onMove, true);
            iframeDoc.addEventListener('mouseup', onUp, true);
          });

          layer.appendChild(box);
        }

        // Drag on empty space to draw a new link box
        layer.addEventListener('mousedown', (ev: MouseEvent) => {
          if (ev.target !== layer || ev.button !== 0) return;
          ev.preventDefault();
          ev.stopPropagation();
          const layerRect = layer.getBoundingClientRect();
          const startX = ev.clientX - layerRect.left;
          const startY = ev.clientY - layerRect.top;
          const preview = iframeDoc.createElement('div');
          preview.className = 'cms-link-draw-preview';
          preview.style.left = `${startX}px`;
          preview.style.top = `${startY}px`;
          preview.style.width = '0px';
          preview.style.height = '0px';
          layer.appendChild(preview);

          let curL = startX;
          let curT = startY;
          let curW = 0;
          let curH = 0;

          const onDrawMove = (mEv: MouseEvent) => {
            const x = mEv.clientX - layerRect.left;
            const y = mEv.clientY - layerRect.top;
            curL = Math.min(startX, x);
            curT = Math.min(startY, y);
            curW = Math.abs(x - startX);
            curH = Math.abs(y - startY);
            preview.style.left = `${curL}px`;
            preview.style.top = `${curT}px`;
            preview.style.width = `${curW}px`;
            preview.style.height = `${curH}px`;
          };

          const onDrawUp = () => {
            iframeDoc.removeEventListener('mousemove', onDrawMove, true);
            iframeDoc.removeEventListener('mouseup', onDrawUp, true);
            preview.remove();
            if (curW < 10 || curH < 10) return;
            const newRect = cssToFitz(curL, curT, curW, curH);
            setEditLinkModal({
              mode: 'create',
              page: pageNum,
              rect: newRect,
              kind: 'goto',
              target_page: pageNum,
              uri: 'https://',
              suggesting: true,
            });
            void fillLinkFromTextRef.current(pageNum, newRect, true);
          };

          iframeDoc.addEventListener('mousemove', onDrawMove, true);
          iframeDoc.addEventListener('mouseup', onDrawUp, true);
        });

        // Right-click on overlapping boxes to inspect & delete any stacked layer
        layer.addEventListener('contextmenu', (ev: MouseEvent) => {
          const layerRect = layer.getBoundingClientRect();
          const px = ev.clientX - layerRect.left;
          const py = ev.clientY - layerRect.top;
          const hits = sortedLinks.filter((l) => {
            const p = fitzToCss(l.rect);
            return px >= p.left && px <= p.left + p.width && py >= p.top && py <= p.top + p.height;
          });
          if (hits.length === 0) {
            setOverlapLinksMenu(null);
            return;
          }
          ev.preventDefault();
          ev.stopPropagation();
          const iframeRect = el.iframe?.getBoundingClientRect();
          const rawX = (iframeRect?.left ?? 0) + ev.clientX;
          const rawY = (iframeRect?.top ?? 0) + ev.clientY;
          setOverlapLinksMenu({
            x: Math.min(rawX, window.innerWidth - 260),
            y: Math.min(rawY, window.innerHeight - 200),
            page: pageNum,
            links: hits,
          });
        }, true);

        pageEl.appendChild(layer);
      };

      const renderVisible = () => {
        if (cancelled || !editLinksMode) return;
        const pages = Array.from(iframeDoc.querySelectorAll<HTMLElement>('.page[data-page-number][data-loaded="true"]'));
        if (pages.length === 0 && app.page) {
          renderPageOverlay(Number(app.page));
        } else {
          pages.forEach((p) => renderPageOverlay(Number(p.getAttribute('data-page-number'))));
        }
      };

      const onPageRendered = (e: any) => {
        if (e?.pageNumber) renderPageOverlay(Number(e.pageNumber));
      };
      const onScaleOrPage = () => {
        setTimeout(renderVisible, 60);
      };

      app.eventBus?.on?.('pagerendered', onPageRendered);
      app.eventBus?.on?.('scalechanging', onScaleOrPage);
      app.eventBus?.on?.('pagechanging', onScaleOrPage);
      cleanupFns.push(() => {
        app.eventBus?.off?.('pagerendered', onPageRendered);
        app.eventBus?.off?.('scalechanging', onScaleOrPage);
        app.eventBus?.off?.('pagechanging', onScaleOrPage);
        clearAllOverlays();
      });

      renderVisible();
    });

    return () => {
      cancelled = true;
      cleanupFns.forEach((fn) => fn());
    };
  }, [editLinksMode, pdfViewerUrl, pdfRefreshKey, linkOverlayNonce, selectedProject?.id]);

  // Interactive visual Crop overlay on the current PDF page
  useEffect(() => {
    const el = iframeRef.current as (HTMLElement & {
      initPromise?: Promise<any>;
      iframe?: HTMLIFrameElement;
    }) | null;
    if (!el || !selectedProject || !pdfViewerUrl) return;

    let cancelled = false;
    let cleanupFn: (() => void) | null = null;

    Promise.resolve(el.initPromise).then((res: any) => {
      if (cancelled) return;
      const app = res?.viewerApp || res;
      const iframeDoc = el.iframe?.contentDocument;
      if (!iframeDoc || !app?.pdfViewer) return;

      const clearCrop = () => {
        iframeDoc.querySelectorAll('.cms-crop-overlay').forEach((n) => n.remove());
      };

      if (dimMode !== 'crop') {
        clearCrop();
        return;
      }

      const targetPage = previewPage || Number(app.page) || 1;
      const attachCropOverlay = () => {
        if (cancelled || dimMode !== 'crop') return;
        const pageEl = iframeDoc.querySelector(`.page[data-page-number="${targetPage}"]`) as HTMLElement | null;
        const pageView = app.pdfViewer.getPageView(targetPage - 1);
        if (!pageEl || !pageView?.viewport || pageEl.clientWidth === 0) return;

        clearCrop();
        const overlay = iframeDoc.createElement('div');
        overlay.className = 'cms-crop-overlay';

        const viewport = pageView.viewport;
        const pageW = pageView.pdfPage?.view ? (pageView.pdfPage.view[2] - pageView.pdfPage.view[0]) : 612;
        const pageH = pageView.pdfPage?.view ? (pageView.pdfPage.view[3] - pageView.pdfPage.view[1]) : 792;

        const box = iframeDoc.createElement('div');
        box.className = 'cms-crop-box';

        const layerW = pageEl.clientWidth;
        const layerH = pageEl.clientHeight;
        let curL = Math.round(layerW * 0.05);
        let curT = Math.round(layerH * 0.05);
        let curW = Math.max(40, Math.round(layerW * 0.90));
        let curH = Math.max(40, Math.round(layerH * 0.90));

        const syncBox = () => {
          box.style.left = `${curL}px`;
          box.style.top = `${curT}px`;
          box.style.width = `${curW}px`;
          box.style.height = `${curH}px`;
          const p1 = viewport.convertToPdfPoint(curL, curT);
          const p2 = viewport.convertToPdfPoint(curL + curW, curT + curH);
          const x0 = Math.max(0, Math.min(p1[0], p2[0]));
          const x1 = Math.min(pageW, Math.max(p1[0], p2[0]));
          const y0 = Math.max(0, pageH - Math.max(p1[1], p2[1]));
          const y1 = Math.min(pageH, pageH - Math.min(p1[1], p2[1]));
          const rectPts: [number, number, number, number] = [
            Number(x0.toFixed(2)),
            Number(y0.toFixed(2)),
            Number(x1.toFixed(2)),
            Number(y1.toFixed(2)),
          ];
          setPendingCropRect({ page: targetPage, rect: rectPts });
          const wPt = x1 - x0;
          const hPt = y1 - y0;
          if (dimensionUnit === 'in') {
            setEditWidthInput((wPt / 72).toFixed(2));
            setEditHeightInput((hPt / 72).toFixed(2));
          } else if (dimensionUnit === 'mm') {
            setEditWidthInput(((wPt / 72) * 25.4).toFixed(1));
            setEditHeightInput(((hPt / 72) * 25.4).toFixed(1));
          } else {
            setEditWidthInput(String(Math.round(wPt)));
            setEditHeightInput(String(Math.round(hPt)));
          }
        };

        for (const dir of ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']) {
          const handle = iframeDoc.createElement('div');
          handle.className = 'cms-link-handle';
          handle.setAttribute('data-dir', dir);
          box.appendChild(handle);
        }

        box.addEventListener('mousedown', (ev: MouseEvent) => {
          if (ev.button !== 0) return;
          ev.preventDefault();
          ev.stopPropagation();
          const handleEl = (ev.target as HTMLElement)?.closest('.cms-link-handle') as HTMLElement | null;
          const dir = handleEl?.getAttribute('data-dir') || 'move';
          const startX = ev.clientX;
          const startY = ev.clientY;
          const origL = curL;
          const origT = curT;
          const origW = curW;
          const origH = curH;

          const onMove = (mEv: MouseEvent) => {
            const dx = mEv.clientX - startX;
            const dy = mEv.clientY - startY;
            if (dir === 'move') {
              curL = Math.max(0, Math.min(layerW - origW, origL + dx));
              curT = Math.max(0, Math.min(layerH - origH, origT + dy));
            } else {
              if (dir.includes('e')) curW = Math.max(20, Math.min(layerW - origL, origW + dx));
              if (dir.includes('s')) curH = Math.max(20, Math.min(layerH - origT, origH + dy));
              if (dir.includes('w')) {
                const nw = Math.max(20, Math.min(origL + origW, origW - dx));
                curL = origL + (origW - nw);
                curW = nw;
              }
              if (dir.includes('n')) {
                const nh = Math.max(20, Math.min(origT + origH, origH - dy));
                curT = origT + (origH - nh);
                curH = nh;
              }
            }
            syncBox();
          };

          const onUp = () => {
            iframeDoc.removeEventListener('mousemove', onMove, true);
            iframeDoc.removeEventListener('mouseup', onUp, true);
          };

          iframeDoc.addEventListener('mousemove', onMove, true);
          iframeDoc.addEventListener('mouseup', onUp, true);
        });

        syncBox();
        overlay.appendChild(box);
        pageEl.appendChild(overlay);
      };

      const onScale = () => setTimeout(attachCropOverlay, 60);
      app.eventBus?.on?.('scalechanging', onScale);
      app.eventBus?.on?.('pagerendered', onScale);
      attachCropOverlay();
      cleanupFn = () => {
        app.eventBus?.off?.('scalechanging', onScale);
        app.eventBus?.off?.('pagerendered', onScale);
        clearCrop();
      };
    });

    return () => {
      cancelled = true;
      cleanupFn?.();
    };
  }, [dimMode, previewPage, pdfViewerUrl, pdfRefreshKey, selectedProject?.id]);

  // PDF Page Dimensions state
  const [pageDimensions, setPageDimensions] = useState<PageDimensionItem[]>([]);
  const [dimensionUnit, setDimensionUnit] = useState<'in' | 'mm' | 'pt'>('in');
  const [editWidthInput, setEditWidthInput] = useState<string>('');
  const [editHeightInput, setEditHeightInput] = useState<string>('');
  const [savingDimensions, setSavingDimensions] = useState(false);
  const iframeRef = useRef<any>(null);

  // Modals
  const [showAddModal, setShowAddModal] = useState(false);
  const [projectToDelete, setProjectToDelete] = useState<number | null>(null);
  const [editingProject, setEditingProject] = useState<WebPdfProject | null>(null);
  const [editAssignee, setEditAssignee] = useState('');
  const [savingEdit, setSavingEdit] = useState(false);

  // Form
  const [customerName, setCustomerName] = useState('');
  const [clientCode, setClientCode] = useState('');
  const [projectName, setProjectName] = useState('');
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Filters
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [assigneeFilter, setAssigneeFilter] = useState('all');

  // ── Data fetching ───────────────────────────────────────────────────────

  useEffect(() => {
    let mounted = true;

    const withTimeout = <T,>(promise: Promise<T>, timeoutMs: number = 10000): Promise<T> => {
      return Promise.race([
        promise,
        new Promise<T>((_, reject) =>
          setTimeout(() => reject(new Error(`Request timeout after ${timeoutMs}ms`)), timeoutMs)
        )
      ]);
    };

    const load = async () => {
      try {
        const [projectsData, clientsRes, usersList] = await Promise.all([
          withTimeout(listProjects()),
          withTimeout(fetch('/api/v2/clients/active').then(r => r.ok ? r.json() : null)),
          withTimeout(usersApi.list()).catch(() => []),
        ]);

        if (mounted) {
          setProjects(projectsData || []);
          if (clientsRes) {
            setClients(clientsRes.sort((a: any, b: any) => (a.company || '').localeCompare(b.company || '')));
          }
          setUsers(usersList || []);
        }
      } catch (err) {
        const errMsg = err instanceof Error ? err.message : 'Unknown error';
        console.error('Failed to load data', err);
        // Set empty defaults so page still shows (just no projects)
        if (mounted) {
          setProjects([]);
          setUsers([]);
          setLoadError(`Failed to load projects: ${errMsg}`);
        }
      } finally {
        if (mounted) setLoading(false);
      }
    };

    load();
    getCustomCrossrefLabels().then((labels) => {
      if (mounted && labels.length > 0) {
        setSavedCustomCrossrefLabels(labels);
        setActiveCustomCrossrefLabels(labels);
      }
    });
    return () => { mounted = false; };
  }, []);

  // Sync selectedProject based on URL param
  useEffect(() => {
    if (!projects.length) return;

    if (projectId) {
      const p = projects.find(proj => proj.id === Number(projectId));
      if (p && (!selectedProject || selectedProject.id !== p.id)) {
        // Load project files when URL changes
        setSelectedProject(p);

        // Auto-select next pending step based on current status
        if (p.status === 'Bookmarked') setActiveStep(6);
        else if (p.status === 'Security Checked') setActiveStep(5);
        else if (p.status === 'Fonts Checked') setActiveStep(4);
        else if (p.status === 'Trimmed') setActiveStep(3);
        else if (p.status === 'Merged') setActiveStep(2);
        else setActiveStep(1);

        setProjectFiles([]);
        setLoadingFiles(true);

        // Load project files
        listProjectFiles(p.id)
          .then(files => {
            setProjectFiles(files.map(f => ({ ...f, selected: true })));
          })
          .catch(err => {
            toast.error(err.message || 'Failed to load project files');
          })
          .finally(() => setLoadingFiles(false));

      }
    } else {
      setSelectedProject(null);
      setProjectFiles([]);
    }
  }, [projectId, projects]);

  const fetchProjects = useCallback(async () => {
    try {
      const data = await listProjects();
      setProjects(data);
    } catch {
      /* silent */
    } finally {
      setLoading(false);
    }
  }, []);

  // Pre-load existing bookmarks and TOC links info on project select
  useEffect(() => {
    if (!selectedProject?.id) return;
    getExistingBookmarksInfo(selectedProject.id)
      .then((info) => setExistingBookmarksInfo(info))
      .catch(() => setExistingBookmarksInfo(null));
    getExistingTocLinksInfo(selectedProject.id)
      .then((info) => setExistingTocLinksInfo(info))
      .catch(() => setExistingTocLinksInfo(null));

    // Load PDF Page Dimensions
    if (PDF_AVAILABLE_STATUSES.includes(selectedProject.status)) {
      getPageDimensions(selectedProject.id)
        .then((res) => {
          setPageDimensions(res.pages || []);
        })
        .catch(() => setPageDimensions([]));
    } else {
      setPageDimensions([]);
    }
  }, [selectedProject?.id, selectedProject?.status, pdfRefreshKey]);

  // Sync editWidthInput and editHeightInput whenever previewPage, pageDimensions or dimensionUnit changes
  useEffect(() => {
    if (pageDimensions.length === 0) return;
    const activePg = previewPage ?? 1;
    const match = pageDimensions.find((p) => p.page === activePg) || pageDimensions[0];
    if (match) {
      if (dimensionUnit === 'in') {
        setEditWidthInput(String(match.width_in));
        setEditHeightInput(String(match.height_in));
      } else if (dimensionUnit === 'mm') {
        setEditWidthInput(String(match.width_mm));
        setEditHeightInput(String(match.height_mm));
      } else {
        setEditWidthInput(String(match.width_pt));
        setEditHeightInput(String(match.height_pt));
      }
    }
  }, [previewPage, pageDimensions, dimensionUnit]);

  const handleSavePageDimensions = async (scope: 'page' | 'all') => {
    if (!selectedProject) return;
    const w = parseFloat(editWidthInput);
    const h = parseFloat(editHeightInput);
    if (isNaN(w) || isNaN(h) || w <= 0 || h <= 0) {
      toast.error('Please enter valid positive width and height numbers');
      return;
    }
    const targetPage = previewPage ?? 1;
    setSavingDimensions(true);
    try {
      await updatePageDimensions(selectedProject.id, {
        page: scope === 'page' ? targetPage : undefined,
        width: w,
        height: h,
        unit: dimensionUnit,
        mode: dimMode,
        crop_rect: dimMode === 'crop' && pendingCropRect?.page === targetPage ? pendingCropRect.rect : undefined,
      });
      toast.success(
        scope === 'page'
          ? `${dimMode === 'crop' ? 'Cropped' : 'Scaled'} page ${targetPage} to ${w} × ${h} ${dimensionUnit}`
          : `${dimMode === 'crop' ? 'Cropped' : 'Scaled'} all pages to ${w} × ${h} ${dimensionUnit}`
      );
      if (dimMode === 'crop') {
        setDimMode('scale');
        setPendingCropRect(null);
      }
      setPdfRefreshKey((prev) => prev + 1);
    } catch (err: any) {
      toast.error(err.message || 'Failed to update page dimensions');
    } finally {
      setSavingDimensions(false);
    }
  };

  useEffect(() => {
    if (!selectedProject || !PDF_AVAILABLE_STATUSES.includes(selectedProject.status)) {
      setCanUndoPdf(false);
      setCanRedoPdf(false);
      return;
    }
    getPdfHistoryStatus(selectedProject.id)
      .then((st) => {
        setCanUndoPdf(st.can_undo);
        setCanRedoPdf(st.can_redo);
      })
      .catch(() => { });
  }, [selectedProject?.id, selectedProject?.status, pdfRefreshKey, linkOverlayNonce]);

  const handleUndoPdf = useCallback(async () => {
    if (!selectedProject || !canUndoPdf || undoRedoBusy) return;
    setUndoRedoBusy(true);
    try {
      const res = await undoPdfEdit(selectedProject.id);
      setCanUndoPdf(res.can_undo);
      setCanRedoPdf(res.can_redo);
      pageLinksCacheRef.current.clear();
      setPdfRefreshKey((k) => k + 1);
      toast.success(res.message || 'Undid last PDF edit');
    } catch (err: any) {
      toast.error(err?.message || 'Nothing to undo');
    } finally {
      setUndoRedoBusy(false);
    }
  }, [selectedProject, canUndoPdf, undoRedoBusy]);

  const handleRedoPdf = useCallback(async () => {
    if (!selectedProject || !canRedoPdf || undoRedoBusy) return;
    setUndoRedoBusy(true);
    try {
      const res = await redoPdfEdit(selectedProject.id);
      setCanUndoPdf(res.can_undo);
      setCanRedoPdf(res.can_redo);
      pageLinksCacheRef.current.clear();
      setPdfRefreshKey((k) => k + 1);
      toast.success(res.message || 'Redid PDF edit');
    } catch (err: any) {
      toast.error(err?.message || 'Nothing to redo');
    } finally {
      setUndoRedoBusy(false);
    }
  }, [selectedProject, canRedoPdf, undoRedoBusy]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      // Inside the bookmark editor Ctrl+Z undoes the bookmark list, not the PDF
      if (bookmarkContainerRef.current && bookmarkContainerRef.current.contains(e.target as Node)) return;
      const k = e.key.toLowerCase();
      if (k === 'z' && !e.shiftKey) {
        if (canUndoPdf) {
          e.preventDefault();
          handleUndoPdf();
        }
      } else if (k === 'y' || (k === 'z' && e.shiftKey)) {
        if (canRedoPdf) {
          e.preventDefault();
          handleRedoPdf();
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [canUndoPdf, canRedoPdf, handleUndoPdf, handleRedoPdf]);

  // Reset step inputs and state when selected project changes
  useEffect(() => {
    setPreviewPage(null);
    setLinkType('two_way');
    setPreserveExistingLinks(false);
    setLinksStatus(null);
    setLinksAnalysisStatus(null);
  }, [selectedProject?.id]);

  // ── Lazy load analysis when step is opened ──────────────────────────────
  useEffect(() => {
    if (!selectedProject) return;

    const loadStepAnalysis = async () => {
      const stepMap: { [key: number]: { step: string; setter: any } } = {
        3: { step: 'fonts_check', setter: setFontsStatus },
        4: { step: 'security_check', setter: setSecurityStatus },
        5: { step: 'bookmarks', setter: setBookmarksStatus },
        6: { step: 'toc_links', setter: setLinksAnalysisStatus },
        7: { step: 'url_links', setter: setUrlLinksAnalysis },
        8: { step: 'email_links', setter: setEmailLinksAnalysis },
        9: { step: 'endnote_links', setter: setEndnoteLinksAnalysis },
        10: { step: 'crossref_links', setter: setCrossrefLinksAnalysis },
        11: { step: 'index_links', setter: setIndexLinksAnalysis },
        12: { step: 'glossary_links', setter: setGlossaryLinksAnalysis },
        13: { step: 'final_validation', setter: setValidationDiffReport },
      };

      // Also check existing bookmarks info when step 5 is active
      if (activeStep === 5) {
        setCheckingExistingBookmarks(true);
        getExistingBookmarksInfo(selectedProject.id)
          .then((info) => setExistingBookmarksInfo(info))
          .catch(() => setExistingBookmarksInfo(null))
          .finally(() => setCheckingExistingBookmarks(false));
      }

      // Check existing TOC links info when step 6 is active
      if (activeStep === 6) {
        getExistingTocLinksInfo(selectedProject.id)
          .then((info) => setExistingTocLinksInfo(info))
          .catch(() => setExistingTocLinksInfo(null));
      }

      const config = stepMap[activeStep];
      if (!config) return;

      console.log(`Loading ${config.step} analysis for project ${selectedProject.id}`);

      try {
        const response = await fetch(
          `/api/v2/post-prod/web-pdf-processor/projects/${selectedProject.id}/step-analysis/${config.step}`
        );
        if (response.ok) {
          const data = await response.json();
          console.log(`Loaded ${config.step}:`, data);
          if (data) {
            // Add success flag for UI to display analysis
            const analysisData = { ...data, success: true };
            config.setter(analysisData);

            // Sync linkType radio button with the loaded analysis if present
            if (config.step === 'toc_links') {
              if (data.link_type) {
                setLinkType(data.link_type);
              } else if (data.two_way_links && data.two_way_links > 0) {
                setLinkType('two_way');
              } else {
                setLinkType('two_way');
              }
            }
          }
        } else {
          console.warn(`Failed to load ${config.step}: ${response.status}`);
        }
      } catch (err) {
        console.error(`Error loading ${config.step}:`, err);
      }
    };

    loadStepAnalysis();
  }, [activeStep, selectedProject?.id]);

  // ── Derived metrics ─────────────────────────────────────────────────────

  const totalCount = projects.length;
  const passedCount = projects.filter(
    (p) => p.validation_status === 'pass' || p.validation_status === 'validated',
  ).length;
  const failedCount = projects.filter(
    (p) => p.validation_status === 'fail' || p.validation_status === 'failed',
  ).length;

  // ── Handlers ────────────────────────────────────────────────────────────



  const handleSelectProject = async (p: WebPdfProject) => {
    navigate(`/post-production/web-pdf-processor/${p.id}`);
  };

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectName.trim()) { setErrorMsg('Project Name is required'); return; }
    if (!customerName) { setErrorMsg('Please select a client'); return; }
    if (!zipFile) { setErrorMsg('Please choose a ZIP file'); return; }

    setUploading(true);
    setErrorMsg(null);

    const formData = new FormData();
    formData.append('client', customerName);
    formData.append('client_code', clientCode);
    formData.append('project_name', projectName.trim());
    formData.append('file', zipFile);

    try {
      await createProject(formData);
      toast.success('Project created and ZIP uploaded successfully!');
      setShowAddModal(false);
      setProjectName(''); setCustomerName(''); setClientCode(''); setZipFile(null);
      fetchProjects();
    } catch (err: any) {
      setErrorMsg(err.message || 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  const handleDeleteConfirm = async () => {
    if (projectToDelete === null) return;
    try {
      await deleteProject(projectToDelete);
      toast.success('Project deleted successfully');
      if (selectedProject?.id === projectToDelete) setSelectedProject(null);
      setProjectToDelete(null);
      fetchProjects();
    } catch {
      toast.error('Failed to delete project');
    }
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingProject) return;
    setSavingEdit(true);
    try {
      await updateProject(editingProject.id, { assignee: editAssignee });
      toast.success('Project updated');
      setEditingProject(null);
      fetchProjects();
    } catch {
      toast.error('Failed to update project');
    } finally {
      setSavingEdit(false);
    }
  };

  const moveFile = (index: number, dir: 'up' | 'down') => {
    const next = dir === 'up' ? index - 1 : index + 1;
    if (next < 0 || next >= projectFiles.length) return;
    const list = [...projectFiles];
    [list[index], list[next]] = [list[next], list[index]];
    setProjectFiles(list);
  };

  const toggleFile = (index: number) => {
    const list = [...projectFiles];
    list[index].selected = !list[index].selected;
    setProjectFiles(list);
  };

  const changeCategory = (index: number, cat: ProjectFile['category']) => {
    const list = [...projectFiles];
    list[index].category = cat;

    if (cat === 'FC') {
      const item = list.splice(index, 1)[0];
      list.unshift(item);
    } else if (cat === 'BC') {
      const item = list.splice(index, 1)[0];
      list.push(item);
    }

    setProjectFiles(list);
  };

  const handleMerge = async () => {
    if (!selectedProject) return;
    const selectedFiles = projectFiles
      .filter((f) => f.selected)
      .map((f) => ({
        filename: f.filename,
        absolute_path: f.absolute_path,
        category: f.category,
      }));
    if (selectedFiles.length === 0) {
      toast.error('Select at least one PDF file to merge.');
      return;
    }
    setMerging(true);
    try {
      await mergeProjectFiles(selectedProject.id, selectedFiles);
      toast.success('PDF files merged and auto-trimmed to TrimBox!');
      setPdfRefreshKey(Date.now());
      setSelectedProject(prev => prev ? { ...prev, status: "Trimmed" } : prev);
      fetchProjects();
      setActiveStep(3);
    } catch (err: any) {
      toast.error(err.message || 'Failed to merge PDF files.');
    } finally {
      setMerging(false);
    }
  };

  const handleTrim = async () => {
    if (!selectedProject) return;
    setTrimming(true);
    try {
      await trimProjectPDF(selectedProject.id, {
        mode: trimMode,
        margins: trimMode === 'fixed' ? [trimMargins.top, trimMargins.right, trimMargins.bottom, trimMargins.left] : undefined,
        standardize_size: standardizeSize,
        remove_marks: removeMarks,
      });
      toast.success('PDF trimmed successfully!');
      setPdfRefreshKey(Date.now()); setSelectedProject(prev => prev ? { ...prev, status: "Trimmed" } : prev);
      setPdfRefreshKey(Date.now()); setSelectedProject(prev => prev ? { ...prev, status: "Trimmed" } : prev);
      fetchProjects();
      setActiveStep(3);

      // Force iframe refresh by updating the project slightly or we can just rely on the key/src reload
    } catch (err: any) {
      toast.error(err.message || 'Failed to trim PDF.');
    } finally {
      setTrimming(false);
    }
  };


  const handleCheckSecurity = async () => {
    if (!selectedProject) return;
    setCheckingSecurity(true);
    setSecurityStatus(null);
    try {
      const res = await fetch(`/api/v2/post-prod/web-pdf-processor/projects/${selectedProject.id}/security-status`);
      if (!res.ok) {
        const error = await res.json();
        throw new Error(error.detail || 'Failed to check security');
      }
      const data = await res.json();
      setSecurityStatus(data);
      toast.success('Security check completed');
      setSelectedProject(prev => prev ? { ...prev, status: 'Security Checked' } : prev);
      fetchProjects();
      setActiveStep(5);
    } catch (err: any) {
      toast.error(err.message || 'Failed to check security');
    } finally {
      setCheckingSecurity(false);
    }
  };

  const handleGenerateBookmarks = async () => {
    if (!selectedProject) return;
    setGeneratingBookmarks(true);
    setBookmarksStatus(null);
    try {
      const data = await generateBookmarks(selectedProject.id, includeSubheadings, headingDepth);
      setBookmarksStatus(data);
      toast.success('Bookmarks generated successfully!');

      // Update selected project state
      setSelectedProject(prev => prev ? { ...prev, status: 'Bookmarked' } : prev);
      setPdfRefreshKey(Date.now());
      fetchProjects();
      setActiveStep(6);
    } catch (err: any) {
      toast.error(err.message || 'Failed to generate bookmarks.');
    } finally {
      setGeneratingBookmarks(false);
    }
  };

  const handleAcceptExistingBookmarks = async () => {
    if (!selectedProject) return;
    setAcceptingExistingBookmarks(true);
    try {
      const data = await acceptExistingBookmarks(selectedProject.id);
      setBookmarksStatus(data);
      toast.success('Existing bookmarks set as default!');

      // Update selected project state
      setSelectedProject(prev => prev ? { ...prev, status: 'Bookmarked' } : prev);
      setPdfRefreshKey(Date.now());
      fetchProjects();
      setActiveStep(6);
    } catch (err: any) {
      toast.error(err.message || 'Failed to set existing bookmarks');
    } finally {
      setAcceptingExistingBookmarks(false);
    }
  };

  const handleOpenEditBookmarks = async () => {
    if (!selectedProject) return;
    setShowEditBookmarksModal(true);
    setLoadingBookmarks(true);
    try {
      const bm = await getBookmarks(selectedProject.id);
      setEditingBookmarksList(bm);
      bmUndoRef.current = [];
      setSelectedBms([]);
      setBmDirty(false);
    } catch (err: any) {
      toast.error(err.message || 'Failed to fetch bookmarks');
      setShowEditBookmarksModal(false);
    } finally {
      setLoadingBookmarks(false);
    }
  };

  const handleSaveBookmarks = async () => {
    if (!selectedProject) return;
    setSavingBookmarks(true);
    try {
      await updateBookmarks(selectedProject.id, sanitizeBookmarkLevels(editingBookmarksList).map(({ _e, ...b }) => b));
      toast.success('Bookmarks updated!');
      setBmDirty(false);
      bmUndoRef.current = [];
      setPdfRefreshKey((prev) => prev + 1);
      setShowEditBookmarksModal(false);
    } catch (err: any) {
      toast.error(err.message || 'Failed to update bookmarks');
    } finally {
      setSavingBookmarks(false);
    }
  };

  const handleBookmarkDragStart = (e: React.DragEvent, index: number) => {
    setDraggedBookmarkIndex(index);
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', index.toString());
  };

  const handleBookmarkDragOver = (e: React.DragEvent, index: number) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    if (dragOverIndex !== index) {
      setDragOverIndex(index);
    }
  };

  const handleBookmarkDrop = (e: React.DragEvent, dropIndex: number) => {
    e.preventDefault();
    if (draggedBookmarkIndex === null || draggedBookmarkIndex === dropIndex) {
      setDraggedBookmarkIndex(null);
      setDragOverIndex(null);
      return;
    }

    const list = [...editingBookmarksList];
    const [draggedItem] = list.splice(draggedBookmarkIndex, 1);
    list.splice(dropIndex, 0, { ...draggedItem, _e: true });
    commitBookmarks(list);
    setSelectedBms([dropIndex]);
    setDraggedBookmarkIndex(null);
    setDragOverIndex(null);
  };

  const handleBookmarkDragEnd = () => {
    setDraggedBookmarkIndex(null);
    setDragOverIndex(null);
  };

  // Printed page number for a PDF page (falls back to the PDF page number)
  const pageLabelOf = (pdfPage: number): string => {
    const l = bmPageLabels?.[pdfPage - 1];
    return l && l.trim() ? l.trim() : String(pdfPage);
  };
  // Printed page text typed by the user -> PDF page number (null if not found)
  const pdfPageFromLabel = (v: string): number | null => {
    const t = v.trim();
    if (!t) return null;
    const m = t.match(/^#\s*(\d+)$/);            // "#76" = force PDF page 76
    if (m) return parseInt(m[1], 10);
    if (bmPageLabels && bmPageLabels.length) {
      const i = bmPageLabels.findIndex((l) => (l || '').trim().toLowerCase() === t.toLowerCase());
      if (i >= 0) return i + 1;
      return null;
    }
    return /^\d+$/.test(t) ? parseInt(t, 10) : null;
  };

  // Load page labels from the preview's pdf.js document while the editor is open
  useEffect(() => {
    if (!showEditBookmarksModal) return;
    let tries = 0, stop = false;
    const load = async () => {
      if (stop) return;
      try {
        const el = iframeRef.current as (HTMLElement & { initPromise?: Promise<any> }) | null;
        const res: any = el ? await Promise.resolve(el.initPromise) : null;
        const app = res?.viewerApp || res;
        const pdfDoc = app?.pdfDocument;
        if (pdfDoc) {
          const labels: string[] | null = await pdfDoc.getPageLabels();
          if (!stop) setBmPageLabels(labels && labels.length ? labels : null);
          return;
        }
      } catch { /* retry */ }
      if (++tries < 20) setTimeout(load, 500);
    };
    load();
    return () => { stop = true; };
  }, [showEditBookmarksModal, pdfRefreshKey, selectedProject?.id]);

  // Fix levels so the outline is always valid: first = 1, never skip a level, max 6
  const sanitizeBookmarkLevels = (list: BookmarkItem[]): BookmarkItem[] => {
    let prev = 0;
    return list.map((b) => {
      let lv = Math.max(1, Math.min(6, Math.round(b.level || 1)));
      if (lv > prev + 1) lv = prev + 1;
      prev = lv;
      return lv === b.level ? b : ({ ...b, level: lv, _e: true } as BookmarkItem);
    });
  };

  // Every structural change goes through here: undo snapshot + sanitize + dirty flag
  const commitBookmarks = (next: BookmarkItem[], prevList: BookmarkItem[] = editingBookmarksList) => {
    bmUndoRef.current.push(prevList.map((b) => ({ ...b })));
    if (bmUndoRef.current.length > 100) bmUndoRef.current.shift();
    setEditingBookmarksList(sanitizeBookmarkLevels(next));
    setBmDirty(true);
  };

  const undoBookmarks = () => {
    const last = bmUndoRef.current.pop();
    if (!last) { toast.info('Nothing to undo'); return; }
    setEditingBookmarksList(last);
    setSelectedBms((sel) => sel.filter((i) => i < last.length));
    setBmDirty(true);
  };

  const moveBookmark = (index: number, direction: 'up' | 'down') => {
    const list = [...editingBookmarksList];
    if (direction === 'up' && index > 0) {
      [list[index - 1], list[index]] = [list[index], list[index - 1]];
    } else if (direction === 'down' && index < list.length - 1) {
      [list[index + 1], list[index]] = [list[index], list[index + 1]];
    }
    commitBookmarks(list);
  };

  // Set an exact level (1,2,3...) on one or many bookmarks
  const setBookmarksLevel = (indices: number[], level: number) => {
    if (!indices.length) return;
    const list = editingBookmarksList.map((b, i) => (indices.includes(i) ? ({ ...b, level, _e: b._e || b.level !== level } as BookmarkItem) : b));
    commitBookmarks(list);
    const fixed = sanitizeBookmarkLevels(list);
    if (indices.some((i) => fixed[i] && fixed[i].level !== level)) {
      toast.info(`Some set to L${Math.min(...indices.map((i) => fixed[i]?.level ?? level))} — a bookmark can't skip a level`);
    }
  };

  const changeBookmarkLevel = (index: number, change: number) => {
    const targets = selectedBms.includes(index) && selectedBms.length > 1 ? selectedBms : [index];
    const list = editingBookmarksList.map((b, i) => (targets.includes(i) ? ({ ...b, level: b.level + change, _e: true } as BookmarkItem) : b));
    commitBookmarks(list);
  };

  const removeBookmark = (index: number) => {
    const targets = selectedBms.includes(index) && selectedBms.length > 1 ? selectedBms : [index];
    commitBookmarks(editingBookmarksList.filter((_, i) => !targets.includes(i)));
    setSelectedBms([]);
  };

  const bookmarkContainerRef = useRef<HTMLDivElement>(null);

  const focusBookmarkRow = (idx: number, editTitle = false) => {
    setTimeout(() => {
      const root = bookmarkContainerRef.current;
      if (!root) return;
      const rows = root.querySelectorAll<HTMLElement>('[data-bm-row]');
      const row = rows[idx];
      if (!row) return;
      row.scrollIntoView({ behavior: 'smooth', block: 'center' });
      if (editTitle) {
        const input = row.querySelector<HTMLInputElement>('input[data-bookmark-title]');
        input?.focus();
        input?.select();
      } else {
        root.focus({ preventScroll: true });
      }
    }, 80);
  };

  const addBookmark = (index?: number) => {
    const list = [...editingBookmarksList];
    const targetIndex = (index !== undefined && index >= 0) ? index : list.length - 1;
    const sourceBm = targetIndex >= 0 ? list[targetIndex] : null;
    const insertAt = targetIndex >= 0 ? targetIndex + 1 : 0;

    const newBm: BookmarkItem = {
      title: 'New Bookmark',
      level: sourceBm ? sourceBm.level : 1,
      page: sourceBm ? sourceBm.page : (previewPage ?? 1),
      _e: true,
    };

    list.splice(insertAt, 0, newBm);
    commitBookmarks(list);
    setSelectedBms([insertAt]);
    focusBookmarkRow(insertAt, true);
  };

  // Guess a level from the heading text and (if known) its font size vs. body text
  const guessBookmarkLevel = (title: string, fontRatio: number | null, prevLevel: number): number => {
    const t = title.trim();
    if (/^(part|chapter|section|unit|module|appendix|book)\b/i.test(t)) return 1;
    if (/^(preface|foreword|introduction|acknowledg|contents|index|glossary|bibliography|references|notes|about the|epilogue|prologue|conclusion)/i.test(t)) return 1;
    const num = t.match(/^(\d+(?:\.\d+){0,4})\.?\s/);
    if (num) return Math.min(6, num[1].split('.').length);
    if (fontRatio !== null) {
      if (fontRatio >= 1.45) return 1;
      if (fontRatio >= 1.12) return 2;
      return 3;
    }
    return Math.max(1, prevLevel || 1);
  };

  // Create a bookmark from text, in page order, at a given or guessed level
  const quickAddBookmark = async (rawText: string, page: number | null, level: number | null, fontRatio: number | null) => {
    if (!selectedProject) return;
    const text = rawText.replace(/\s+/g, ' ').trim().slice(0, 200);
    setActiveStep(5);
    let list = editingBookmarksList;
    if (!showEditBookmarksModal || list.length === 0) {
      try {
        setLoadingBookmarks(true);
        list = await getBookmarks(selectedProject.id);
        bmUndoRef.current = [];
      } catch { list = []; } finally {
        setLoadingBookmarks(false);
      }
    }
    setShowEditBookmarksModal(true);

    const targetPage = page ?? previewPage ?? (list.length ? list[list.length - 1].page : 1);
    // No duplicates: same title (ignoring case/spaces/punctuation) already on this page
    const norm = (x: string) => x.toLowerCase().replace(/[^a-z0-9\u00c0-\uffff]+/g, '');
    const key = norm(text);
    if (key) {
      const dup = list.findIndex((b) => b.page === targetPage && norm(b.title) === key);
      if (dup >= 0) {
        if (level !== null && list[dup].level !== level) {
          commitBookmarks(list.map((b, i) => (i === dup ? { ...b, level, _e: true } : b)), list);
          toast.info(`Already bookmarked (p.${pageLabelOf(targetPage)}) — changed to Level ${level}`);
        } else {
          if (list !== editingBookmarksList) setEditingBookmarksList(list);
          toast.warning(`"${text.slice(0, 40)}" is already a bookmark on p.${pageLabelOf(targetPage)} — not added again`);
        }
        setSelectedBms([dup]);
        focusBookmarkRow(dup);
        return;
      }
    }
    // insert after the last bookmark whose page <= target page
    let insertAt = 0;
    for (let i = 0; i < list.length; i++) if (list[i].page <= targetPage) insertAt = i + 1;
    const prevLevel = insertAt > 0 ? list[insertAt - 1].level : 1;
    const lv = level ?? guessBookmarkLevel(text, fontRatio, prevLevel);
    const next = [...list];
    next.splice(insertAt, 0, { title: text || 'New Bookmark', level: lv, page: targetPage, _e: true });
    commitBookmarks(next, list);
    setSelectedBms([insertAt]);
    const finalLv = sanitizeBookmarkLevels(next)[insertAt].level;
    toast.success(`Added "${text || 'New Bookmark'}" → p.${pageLabelOf(targetPage)}, Level ${finalLv}. Press 1/2/3 to change, then Save.`);
    focusBookmarkRow(insertAt, !text);
  };
  const quickAddRef = useRef(quickAddBookmark);
  quickAddRef.current = quickAddBookmark;

  // Read the selection inside the PDF preview: text, page number, font size ratio
  const readPdfSelection = (): { text: string; page: number | null; fontRatio: number | null; rects: number[][] } => {
    const el = iframeRef.current as (HTMLElement & { iframe?: HTMLIFrameElement }) | null;
    const doc = el?.iframe?.contentDocument;
    const sel = doc?.getSelection?.() || null;
    let text = sel?.toString().trim() || '';
    let page: number | null = null;
    let fontRatio: number | null = null;
    let rects: number[][] = [];
    if (sel && sel.rangeCount && text) {
      const node = sel.anchorNode;
      const elem = (node && (node.nodeType === 1 ? node : node.parentElement)) as HTMLElement | null;
      const pageEl = elem?.closest?.('.page[data-page-number]') as HTMLElement | null;
      if (pageEl) page = parseInt(pageEl.getAttribute('data-page-number') || '', 10) || null;
      try {
        const span = elem?.closest?.('span') as HTMLElement | null;
        const win = doc?.defaultView;
        if (span && pageEl && win) {
          const fs = (x: Element) => parseFloat(win.getComputedStyle(x).fontSize) || 0;
          const mine = fs(span);
          const sizes = Array.from(pageEl.querySelectorAll('.textLayer span'))
            .filter((x) => (x.textContent || '').trim().length > 3)
            .map(fs).filter((v) => v > 0).sort((a, b) => a - b);
          const body = sizes.length ? sizes[Math.floor(sizes.length / 2)] : 0;
          if (mine > 0 && body > 0) fontRatio = mine / body;
        }
      } catch { /* best effort */ }
      // selection boxes as fractions of the page (zoom independent)
      try {
        if (pageEl) {
          const pb = pageEl.getBoundingClientRect();
          for (let i = 0; i < sel.rangeCount; i++) {
            for (const cr of Array.from(sel.getRangeAt(i).getClientRects())) {
              if (cr.width < 1 || cr.height < 1) continue;
              const x0 = (cr.left - pb.left) / pb.width, y0 = (cr.top - pb.top) / pb.height;
              const x1 = (cr.right - pb.left) / pb.width, y1 = (cr.bottom - pb.top) / pb.height;
              if (x1 < 0 || y1 < 0 || x0 > 1 || y0 > 1) continue;   // part of another page
              rects.push([Math.max(0, x0), Math.max(0, y0), Math.min(1, x1), Math.min(1, y1)].map((v) => +v.toFixed(5)));
            }
          }
        }
      } catch { /* ignore */ }
    }
    if (!text) text = window.getSelection()?.toString().trim() || '';
    return { text, page, fontRatio, rects };
  };

  // ── QUICK BOOKMARK SHORTCUTS ─────────────────────────────────────────────
  //  Select text in the PDF preview, then:
  //    Ctrl+B          → add bookmark, level guessed from text / font size
  //    Alt+1 / 2 / 3   → add bookmark at Level 1 / 2 / 3
  //  (Alt is used because Chrome reserves Ctrl+1..9 for switching tabs.)
  const viewerCurrentPage = (): number => {
    const el = iframeRef.current as (HTMLElement & { iframe?: HTMLIFrameElement }) | null;
    const app = (el?.iframe?.contentWindow as any)?.PDFViewerApplication;
    return Number(app?.page) || previewPage || 1;
  };

  // Progress toast: shows "Searching…" at once, then turns into the result
  const busyToast = (title: string): string =>
    useToastState.getState().addToast({ title, variant: 'processing', duration: 0 });
  const doneToast = (id: string, variant: 'success' | 'error' | 'info' | 'warning', title: string) =>
    useToastState.getState().updateToast(id, { title, variant, duration: variant === 'error' ? 6000 : 4000 });

  // After a TOC link edit: do NOT reload the whole PDF each time (slow on big books).
  // Link boxes (Edit Links view) refresh at once; the preview itself reloads once,
  // a few seconds after the last edit, so many Alt+L presses in a row stay fast.
  const tocReloadTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const afterTocEdit = (_stayOnPage: number) => {
    pageLinksCacheRef.current.clear();
    setLinkOverlayNonce((n) => n + 1);
    setCanUndoPdf(true);
    setCanRedoPdf(false);
    if (showTocCheck) void loadTocCheck(true);
    if (tocReloadTimerRef.current) clearTimeout(tocReloadTimerRef.current);
    tocReloadTimerRef.current = setTimeout(() => {
      tocReloadTimerRef.current = null;
      const pg = viewerCurrentPage();
      setPdfRefreshKey((k) => k + 1);
      setTimeout(() => { setPreviewPage(pg); setNavNonce((n) => n + 1); }, 400);
    }, 8000);
  };
  useEffect(() => () => { if (tocReloadTimerRef.current) clearTimeout(tocReloadTimerRef.current); }, []);

  const tocResultToast = (r: { status: string; message?: string; title?: string; target_label?: string; back_link?: string | null }, id?: string) => {
    const t = (r.title || '').slice(0, 40);
    const back = r.back_link === 'added' ? ' + back-link' : r.back_link === 'not_found' ? ' (heading not found — no back-link)' : '';
    let v: 'success' | 'error' | 'info' = 'error';
    let msg = r.message || 'Could not link';
    if (r.status === 'linked') { v = 'success'; msg = `✓ Page ${r.target_label} found — linked "${t}"${back}`; }
    else if (r.status === 'fixed') { v = 'success'; msg = `✓ Fixed "${t}" → now p.${r.target_label}${back}`; }
    else if (r.status === 'already') { v = 'info'; msg = `"${t}" is already linked to p.${r.target_label}${r.back_link === 'added' ? ' — back-link added' : ''}`; }
    if (id) doneToast(id, v, msg);
    else toast[v](msg);
  };

  const runQuickTocLink = async (twoWay: boolean) => {
    if (!selectedProject) return;
    if (tocBusy) { toast.info('Still working on the last link…'); return; }
    const { text, page, rects } = readPdfSelection();
    // Step 2 of the 2-step mode: the user is now on the target page
    if (tocPending) {
      const targetPage = (text && page) ? page : viewerCurrentPage();
      const src = tocPending;
      setTocBusy(true);
      const tid = busyToast(`🔗 Linking to page ${pageLabelOf(targetPage)}…`);
      try {
        const r = await quickTocLink(selectedProject.id, {
          page: src.page, rects: src.rects, two_way: src.two_way,
          target_page: targetPage, target_rects: text && page === targetPage ? rects : null,
        });
        setTocPending(null);
        tocResultToast(r, tid);
        if (r.status === 'linked' || r.status === 'fixed' || r.back_link === 'added') afterTocEdit(src.page);
      } catch (err: any) {
        doneToast(tid, 'error', err.message);
      } finally { setTocBusy(false); }
      return;
    }
    if (!text || !page || !rects.length) {
      toast.info('Select a TOC line in the PDF first, then press Alt+L');
      return;
    }
    setTocBusy(true);
    const tid = busyToast(`🔍 Searching the page for "${text.replace(/\s+/g, ' ').slice(0, 35)}…"`);
    try {
      const r = await quickTocLink(selectedProject.id, { page, rects, two_way: twoWay });
      if (r.status === 'need_target') {
        setTocPending({ page, rects, two_way: twoWay, title: r.title || text });
        doneToast(tid, 'warning', `${r.message}. Go to the target heading and press Alt+L again (Esc to cancel)`);
        return;
      }
      tocResultToast(r, tid);
      if (r.status === 'linked' || r.status === 'fixed' || r.back_link === 'added') afterTocEdit(page);
    } catch (err: any) {
      doneToast(tid, 'error', err.message);
    } finally { setTocBusy(false); }
  };

  const runQuickTocUnlink = async () => {
    if (!selectedProject || tocBusy) return;
    const { text, page, rects } = readPdfSelection();
    if (!text || !page || !rects.length) return;
    setTocBusy(true);
    const tid = busyToast('🗑️ Removing link…');
    try {
      const r = await quickTocUnlink(selectedProject.id, { page, rects });
      if (r.removed || r.back_removed) {
        doneToast(tid, 'success', `Removed link from "${(r.title || text).slice(0, 40)}"${r.back_removed ? ' + back-link' : ''}`);
        afterTocEdit(page);
      } else doneToast(tid, 'info', 'No link on the selected line');
    } catch (err: any) {
      doneToast(tid, 'error', err.message);
    } finally { setTocBusy(false); }
  };

  const loadTocCheck = async (silent = false) => {
    if (!selectedProject) return;
    if (!silent) setTocCheckLoading(true);
    try {
      setTocCheck(await quickTocCheck(selectedProject.id));
    } catch (err: any) {
      toast.error(err.message);
    } finally { setTocCheckLoading(false); }
  };

  const fixAllMissingToc = async () => {
    if (!selectedProject || !tocCheck || tocBusy) return;
    const items = tocCheck.entries.filter((e) => e.status === 'missing')
      .map((e) => ({ page: e.toc_page, rects: e.rects, two_way: tocTwoWay }));
    if (!items.length) { toast.info('Nothing missing 🎉'); return; }
    setTocBusy(true);
    const tid = busyToast(`🔍 Searching pages for ${items.length} TOC line(s)…`);
    try {
      const r = await quickTocBatch(selectedProject.id, items);
      const ok = (r.counts.linked || 0) + (r.counts.fixed || 0);
      const failed = items.length - ok - (r.counts.already || 0);
      doneToast(tid, ok ? 'success' : 'warning', `Linked ${ok} of ${items.length} missing TOC lines${failed ? ` • ${failed} need manual (Alt+L)` : ''}`);
      afterTocEdit(viewerCurrentPage());
      await loadTocCheck(true);
    } catch (err: any) {
      doneToast(tid, 'error', err.message);
    } finally { setTocBusy(false); }
  };

  const fixOneToc = async (e: QuickTocCheckEntry) => {
    if (!selectedProject || tocBusy) return;
    setTocBusy(true);
    const tid = busyToast(`🔍 Searching page ${e.number} for "${e.title.slice(0, 35)}…"`);
    try {
      const r = await quickTocLink(selectedProject.id, { page: e.toc_page, rects: e.rects, two_way: tocTwoWay });
      if (r.status === 'need_target') {
        setTocPending({ page: e.toc_page, rects: e.rects, two_way: tocTwoWay, title: e.title });
        doneToast(tid, 'warning', 'Go to the target heading and press Alt+L');
        return;
      }
      tocResultToast(r, tid);
      if (r.status === 'linked' || r.status === 'fixed' || r.back_link === 'added') afterTocEdit(e.toc_page);
    } catch (err: any) {
      doneToast(tid, 'error', err.message);
    } finally { setTocBusy(false); }
  };

  const handleQuickBookmarkKey = async (e: KeyboardEvent, fromPdf = false) => {
    if (!selectedProject) return;
    // ── TOC link keys ──
    if (e.altKey && !e.ctrlKey && !e.metaKey && e.code === 'KeyL') {
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      await runQuickTocLink(e.shiftKey); // Alt+L = one-way, Alt+Shift+L = two-way
      return;
    }
    if (e.key === 'Escape' && tocPending) {
      setTocPending(null);
      toast.info('TOC link cancelled');
      return;
    }
    if (fromPdf && (e.key === 'Delete') && !e.ctrlKey && !e.altKey) {
      const { text } = readPdfSelection();
      if (text) { e.preventDefault(); e.stopPropagation(); await runQuickTocUnlink(); }
      return;
    }
    const isB = (e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'b';
    const altDigit = e.altKey && !e.ctrlKey && !e.metaKey && /^Digit[1-6]$/.test(e.code) ? parseInt(e.code.slice(5), 10) : null;
    if (!isB && altDigit === null) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.repeat) return;
    let { text, page, fontRatio } = readPdfSelection();
    if (!text && isB && navigator.clipboard?.readText) {
      try { text = (await navigator.clipboard.readText()).trim(); } catch { }
    }
    if (!text && altDigit !== null) {
      // No text selected: Alt+digit sets the level of selected bookmarks instead
      if (showEditBookmarksModal && selectedBms.length) setBookmarksLevel(selectedBms, altDigit);
      else toast.info('Select heading text in the PDF first, then press Alt+1/2/3');
      return;
    }
    await quickAddRef.current(text, page, altDigit, fontRatio);
  };
  const quickKeyRef = useRef(handleQuickBookmarkKey);
  quickKeyRef.current = handleQuickBookmarkKey;

  // Listen in the main window …
  useEffect(() => {
    const h = (e: KeyboardEvent) => { void quickKeyRef.current(e); };
    window.addEventListener('keydown', h, true);
    return () => window.removeEventListener('keydown', h, true);
  }, []);

  // … and inside the PDF preview iframe (keys pressed there never reach the window)
  useEffect(() => {
    const el = iframeRef.current as (HTMLElement & { initPromise?: Promise<any>; iframe?: HTMLIFrameElement }) | null;
    if (!el || !pdfViewerUrl) return;
    let doc: Document | null = null;
    const h = (e: KeyboardEvent) => { void quickKeyRef.current(e, true); };
    let cancelled = false;
    Promise.resolve(el.initPromise).then(() => {
      if (cancelled) return;
      doc = el.iframe?.contentDocument || null;
      doc?.addEventListener('keydown', h, true);
    }).catch(() => { });
    return () => { cancelled = true; doc?.removeEventListener('keydown', h, true); };
  }, [pdfViewerUrl, pdfRefreshKey, selectedProject?.id]);

  // Keys inside the bookmark panel (when not typing in a box)
  const handleBookmarkPanelKey = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const tag = (e.target as HTMLElement).tagName;
    const typing = tag === 'INPUT' || tag === 'TEXTAREA';
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !typing) {
      e.preventDefault(); undoBookmarks(); return;
    }
    if (typing) {
      if (e.key === 'Escape' || e.key === 'Enter') { (e.target as HTMLElement).blur(); bookmarkContainerRef.current?.focus(); }
      return;
    }
    if (!selectedBms.length) return;
    const first = Math.min(...selectedBms);
    if (/^[1-6]$/.test(e.key) && !e.ctrlKey && !e.altKey && !e.metaKey) {
      e.preventDefault(); setBookmarksLevel(selectedBms, parseInt(e.key, 10));
    } else if (e.key === 'Tab') {
      e.preventDefault(); changeBookmarkLevel(first, e.shiftKey ? -1 : 1);
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault(); removeBookmark(first);
    } else if (e.key === 'F2') {
      e.preventDefault(); focusBookmarkRow(first, true);
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const n = Math.max(0, Math.min(editingBookmarksList.length - 1, (e.key === 'ArrowDown' ? Math.max(...selectedBms) + 1 : first - 1)));
      if (e.altKey) { moveBookmark(first, e.key === 'ArrowDown' ? 'down' : 'up'); setSelectedBms([n]); }
      else { setSelectedBms([n]); bmLastClickRef.current = n; }
      setPreviewPage(editingBookmarksList[n]?.page ?? null);
      focusBookmarkRow(n);
    } else if (e.key === 'Escape') {
      setSelectedBms([]);
    }
  };

  const handleBookmarkRowClick = (e: React.MouseEvent, index: number, page: number) => {
    if (e.shiftKey && bmLastClickRef.current !== null) {
      const a = Math.min(bmLastClickRef.current, index), b = Math.max(bmLastClickRef.current, index);
      setSelectedBms(Array.from({ length: b - a + 1 }, (_, k) => a + k));
    } else if (e.ctrlKey || e.metaKey) {
      setSelectedBms((sel) => (sel.includes(index) ? sel.filter((i) => i !== index) : [...sel, index]));
      bmLastClickRef.current = index;
    } else {
      setSelectedBms([index]);
      bmLastClickRef.current = index;
      setPreviewPage(page);
    }
    bookmarkContainerRef.current?.focus({ preventScroll: true });
  };

  const handleAnalyzeLinks = async (explicitLinkType?: any) => {
    if (!selectedProject) return;
    const targetType = (typeof explicitLinkType === 'string' && ['one_way', 'two_way', 'none'].includes(explicitLinkType))
      ? explicitLinkType
      : linkType;
    setAnalyzingLinks(true);
    setLinksAnalysisStatus(null);
    setLinksStatus(null);
    try {
      const targetLinkType: 'one_way' | 'two_way' = targetType === 'two_way' ? 'two_way' : 'one_way';
      const result = await generateLinks(selectedProject.id, targetLinkType, true, preserveExistingLinks);
      setLinksAnalysisStatus(result);
      toast.success('Link analysis complete');
      if (result.not_linked === 0 || result.total_links === 0) {
        setActiveStep(7);
      }
    } catch (err: any) {
      setLinksAnalysisStatus({ success: false, error: err.message });
      toast.error(err.message || 'Failed to analyze links');
    } finally {
      setAnalyzingLinks(false);
    }
  };

  const handleApplyLinks = async () => {
    if (!selectedProject) return;
    setGeneratingLinks(true);
    setLinksStatus(null);
    try {
      const result = await generateLinks(selectedProject.id, linkType === 'none' ? 'one_way' : linkType, false, preserveExistingLinks);
      setLinksStatus(result);
      setPdfRefreshKey((prev) => prev + 1);
      setSelectedProject(prev => prev ? { ...prev, status: 'TOC Linked' } : prev);
      toast.success(`Successfully generated ${result.total_links} internal links`);
      fetchProjects();
      setActiveStep(7);
      // Re-run analysis automatically
      handleAnalyzeLinks();
    } catch (err: any) {
      setLinksStatus({ success: false, error: err.message });
      toast.error(err.message || 'Failed to generate links');
    } finally {
      setGeneratingLinks(false);
    }
  };

  const handleAcceptExistingTocLinks = async () => {
    if (!selectedProject) return;
    setAcceptingExistingTocLinks(true);
    try {
      const result = await acceptExistingTocLinks(selectedProject.id);
      setLinksStatus({ success: true, total_links: result.total_links });
      setSelectedProject(prev => prev ? { ...prev, status: 'TOC Linked' } : prev);
      setPdfRefreshKey(Date.now());
      fetchProjects();
      toast.success('Existing TOC links set as default!');
      setActiveStep(7);
    } catch (err: any) {
      toast.error(err.message || 'Failed to accept existing TOC links');
    } finally {
      setAcceptingExistingTocLinks(false);
    }
  };

  const handleManualLink = async (link: any, index: number) => {
    if (!selectedProject) return;
    try {
      await generateLinkManual(selectedProject.id, link.type, link.title, link.source_page, link.target_page);
      toast.success('Link created manually');

      // Update UI optimistically
      const updatedStatus = { ...linksAnalysisStatus };
      if (updatedStatus.details) {
        updatedStatus.details[index].is_linked = true;
      }
      setLinksAnalysisStatus(updatedStatus);
      setPdfRefreshKey((prev) => prev + 1);
    } catch (err: any) {
      toast.error(err.message || 'Failed to manually link');
    }
  };

  const handleAnalyzeUrlLinks = async () => {
    if (!selectedProject) return;
    setAnalyzingUrlLinks(true);
    setUrlLinksAnalysis(null);
    try {
      const result = await generateUrlLinks(selectedProject.id, true);
      setUrlLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      if (result.not_linked === 0) {
        setSelectedProject(prev => prev ? { ...prev, status: 'URL Linked' } : prev);
      }
    } catch (err: any) {
      toast.error(err.message || 'Failed to analyze URL links');
    } finally {
      setAnalyzingUrlLinks(false);
    }
  };

  const handleSaveEditedUrl = (detailIndex: number) => {
    if (!urlLinksAnalysis?.details) return;
    const trimmed = editingUrlValue.trim();
    if (!trimmed) {
      toast.error('URL cannot be empty');
      return;
    }
    const updatedDetails = [...urlLinksAnalysis.details];
    const targetItem = updatedDetails[detailIndex];
    if (targetItem) {
      targetItem.reconstructed_url = trimmed;
      targetItem.url = trimmed;
      targetItem.annotation_dest = trimmed;
      targetItem.issue_type = 'user_edited';
      targetItem.is_edited = true;
      targetItem.is_linked = false;
    }
    setUrlLinksAnalysis({
      ...urlLinksAnalysis,
      details: updatedDetails,
    });
    setEditingUrlIdx(null);
    toast.success(`URL target updated for Page ${targetItem.page}. Click "Apply / Fix" to apply.`);
  };

  const handleApplyUrlLinks = async () => {
    if (!selectedProject) return;
    setApplyingUrlLinks(true);
    try {
      const result = await generateUrlLinks(selectedProject.id, false, colorUrls, {
        analyzeOnly: false,
        colorUrls: colorUrls,
        fixMultiline: fixMultilineUrls,
        fixMissing: fixMissingUrls,
        customDetails: urlLinksAnalysis?.details,
      });
      setUrlLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      setSelectedProject(prev => prev ? { ...prev, status: 'URL Linked' } : prev);
      const msg = result.verification?.message || `Hyperlinked ${result.not_linked ?? 0} URL(s) successfully${colorUrls ? ' with link blue color' : ''}`;
      toast.success(msg);
    } catch (err: any) {
      toast.error(err.message || 'Failed to apply URL links');
    } finally {
      setApplyingUrlLinks(false);
    }
  };

  const handleAnalyzeEmailLinks = async () => {
    if (!selectedProject) return;
    setAnalyzingEmailLinks(true);
    setEmailLinksAnalysis(null);
    try {
      const result = await generateEmailLinks(selectedProject.id, true);
      setEmailLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      if (result.not_linked === 0) {
        setSelectedProject(prev => prev ? { ...prev, status: 'Email Linked' } : prev);
        setActiveStep(9);
      }
      toast.success('Email scan complete');
    } catch (err: any) {
      toast.error(err.message || 'Failed to analyze emails');
    } finally {
      setAnalyzingEmailLinks(false);
    }
  };

  const handleApplyEmailLinks = async () => {
    if (!selectedProject) return;
    setApplyingEmailLinks(true);
    try {
      const result = await generateEmailLinks(selectedProject.id, false, colorEmails);
      setEmailLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      setSelectedProject(prev => prev ? { ...prev, status: 'Email Linked' } : prev);
      toast.success(`Hyperlinked ${result.not_linked} email(s) successfully${colorEmails ? ' with link blue color' : ''}`);
      setActiveStep(9);
    } catch (err: any) {
      toast.error(err.message || 'Failed to apply email links');
    } finally {
      setApplyingEmailLinks(false);
    }
  };

  const handleAnalyzeEndnoteLinks = async () => {
    if (!selectedProject) return;
    setAnalyzingEndnoteLinks(true);
    setEndnoteLinksAnalysis(null);
    try {
      const result = await generateEndnoteLinks(selectedProject.id, true);
      setEndnoteLinksAnalysis(result);
      if (result.not_linked === 0) {
        setSelectedProject(prev => prev ? { ...prev, status: 'Endnote Linked' } : prev);
        setActiveStep(10);
      }
      toast.success('Endnote scan complete');
    } catch (err: any) {
      toast.error(err.message || 'Failed to analyze endnotes');
    } finally {
      setAnalyzingEndnoteLinks(false);
    }
  };

  const handleDeleteEndnote = (detailIndex: number) => {
    if (!endnoteLinksAnalysis?.details) return;
    const updatedDetails = [...endnoteLinksAnalysis.details];
    const removedItem = updatedDetails.splice(detailIndex, 1)[0];
    const total = updatedDetails.length;
    const linked = updatedDetails.filter((d: EndnoteDetail) => d.is_linked).length;
    const notLinked = total - linked;
    setEndnoteLinksAnalysis({
      ...endnoteLinksAnalysis,
      total_notes: total,
      linked,
      not_linked: notLinked,
      details: updatedDetails,
    });
    toast.success(`Removed Note ${removedItem.note_number} (Page ${removedItem.reference_page || '-'}) from list`);
  };

  const handleApplyEndnoteLinks = async () => {
    if (!selectedProject) return;
    setApplyingEndnoteLinks(true);
    try {
      const result = await generateEndnoteLinks(selectedProject.id, false, endnoteLinksAnalysis?.details);
      setEndnoteLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      setSelectedProject(prev => prev ? { ...prev, status: 'Endnote Linked' } : prev);
      toast.success(`Created endnote link(s) successfully`);
    } catch (err: any) {
      toast.error(err.message || 'Failed to apply endnote links');
    } finally {
      setApplyingEndnoteLinks(false);
    }
  };

  const handleAnalyzeCitationLinks = async () => {
    if (!selectedProject) return;
    setAnalyzingCitationLinks(true);
    setCitationLinksAnalysis(null);
    try {
      const result = await generateReferenceCitationLinks(selectedProject.id, true);
      setCitationLinksAnalysis(result);
      if (result.not_linked === 0) {
        setSelectedProject(prev => prev ? { ...prev, status: 'Endnote Linked' } : prev);
        setActiveStep(10);
      }
      toast.success('Author-Year reference scan complete');
    } catch (err: any) {
      toast.error(err.message || 'Failed to analyze citations');
    } finally {
      setAnalyzingCitationLinks(false);
    }
  };

  const handleApplyCitationLinks = async () => {
    if (!selectedProject) return;
    setApplyingCitationLinks(true);
    try {
      const result = await generateReferenceCitationLinks(selectedProject.id, false);
      setCitationLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      setSelectedProject(prev => prev ? { ...prev, status: 'Endnote Linked' } : prev);
      toast.success(`Created reference citation link(s) successfully`);
    } catch (err: any) {
      toast.error(err.message || 'Failed to apply citation links');
    } finally {
      setApplyingCitationLinks(false);
    }
  };

  const _resolveActiveCustomLabels = async (): Promise<string[]> => {
    const pending = customCrossrefInput.trim();
    if (!pending) return activeCustomCrossrefLabels;
    try {
      const updated = await addCustomCrossrefLabel(pending);
      setSavedCustomCrossrefLabels(updated);
      const pendingParts = pending.split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
      const nextActive = updated.filter(
        (lbl) => activeCustomCrossrefLabels.includes(lbl) || pendingParts.includes(lbl.toLowerCase())
      );
      setActiveCustomCrossrefLabels(nextActive);
      setCustomCrossrefInput('');
      return nextActive;
    } catch {
      return activeCustomCrossrefLabels;
    }
  };

  const handleAddCustomCrossrefLabel = async () => {
    const raw = customCrossrefInput.trim();
    if (!raw) return;
    setSavingCustomCrossrefLabel(true);
    try {
      const updated = await addCustomCrossrefLabel(raw);
      const newParts = raw.split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
      setSavedCustomCrossrefLabels(updated);
      setActiveCustomCrossrefLabels((prev) =>
        updated.filter((lbl) => prev.includes(lbl) || newParts.includes(lbl.toLowerCase()))
      );
      setCustomCrossrefInput('');
      toast.success('Custom label saved');
    } catch (err: any) {
      toast.error(err.message || 'Failed to save custom label');
    } finally {
      setSavingCustomCrossrefLabel(false);
    }
  };

  const handleToggleCustomCrossrefLabel = (label: string) => {
    setActiveCustomCrossrefLabels((prev) =>
      prev.includes(label) ? prev.filter((x) => x !== label) : [...prev, label]
    );
  };

  const handleDeleteCustomCrossrefLabel = async (label: string) => {
    try {
      const updated = await deleteCustomCrossrefLabel(label);
      setSavedCustomCrossrefLabels(updated);
      setActiveCustomCrossrefLabels((prev) => prev.filter((x) => x.toLowerCase() !== label.toLowerCase()));
    } catch (err: any) {
      toast.error(err.message || 'Failed to remove label');
    }
  };

  const handleAnalyzeCrossrefLinks = async () => {
    if (!selectedProject) return;
    setAnalyzingCrossrefLinks(true);
    setCrossrefLinksAnalysis(null);
    try {
      const labelsToUse = await _resolveActiveCustomLabels();
      const result = await generateCrossrefLinks(selectedProject.id, true, labelsToUse);
      setCrossrefLinksAnalysis(result);
      if (result.not_linked === 0) {
        setSelectedProject(prev => prev ? { ...prev, status: 'Crossref Linked' } : prev);
        setActiveStep(11);
      }
      toast.success('Cross-reference scan complete');
    } catch (err: any) {
      toast.error(err.message || 'Failed to analyze cross-references');
    } finally {
      setAnalyzingCrossrefLinks(false);
    }
  };

  const handleApplyCrossrefLinks = async () => {
    if (!selectedProject) return;
    setApplyingCrossrefLinks(true);
    try {
      const labelsToUse = await _resolveActiveCustomLabels();
      const result = await generateCrossrefLinks(selectedProject.id, false, labelsToUse);
      setCrossrefLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      setSelectedProject(prev => prev ? { ...prev, status: 'Crossref Linked' } : prev);
      toast.success(`Applied cross-reference links - ${result.linked} linked, ${result.not_linked} remaining`);
      setActiveStep(11);
    } catch (err: any) {
      toast.error(err.message || 'Failed to apply cross-reference links');
    } finally {
      setApplyingCrossrefLinks(false);
    }
  };

  const handleAnalyzeIndexLinks = async () => {
    if (!selectedProject) return;
    setAnalyzingIndexLinks(true);
    setIndexLinksAnalysis(null);
    try {
      const result = await generateIndexLinks(selectedProject.id, true);
      setIndexLinksAnalysis(result);
      if (result.not_linked === 0 && result.total_references > 0) {
        setSelectedProject(prev => prev ? { ...prev, status: 'Index Linked' } : prev);
        setActiveStep(12);
      }
      toast.success('Index references scan complete');
    } catch (err: any) {
      toast.error(err.message || 'Failed to analyze index references');
    } finally {
      setAnalyzingIndexLinks(false);
    }
  };

  const handleApplyIndexLinks = async () => {
    if (!selectedProject) return;
    setApplyingIndexLinks(true);
    try {
      const result = await generateIndexLinks(selectedProject.id, false);
      setIndexLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      setSelectedProject(prev => prev ? { ...prev, status: 'Index Linked' } : prev);
      toast.success(`Applied index hyperlinks - ${result.linked} linked`);
      setActiveStep(12);
    } catch (err: any) {
      toast.error(err.message || 'Failed to apply index hyperlinks');
    } finally {
      setApplyingIndexLinks(false);
    }
  };

  const handleAnalyzeGlossaryLinks = async () => {
    if (!selectedProject) return;
    setAnalyzingGlossaryLinks(true);
    setGlossaryLinksAnalysis(null);
    try {
      const result = await generateGlossaryLinks(selectedProject.id, true);
      setGlossaryLinksAnalysis(result);
      if (result.not_linked === 0 && result.total_terms > 0) {
        setSelectedProject(prev => prev ? { ...prev, status: 'Glossary Linked' } : prev);
        setActiveStep(13);
      }
      toast.success('Glossary terms scan complete');
    } catch (err: any) {
      toast.error(err.message || 'Failed to analyze glossary terms');
    } finally {
      setAnalyzingGlossaryLinks(false);
    }
  };

  const handleApplyGlossaryLinks = async () => {
    if (!selectedProject) return;
    setApplyingGlossaryLinks(true);
    try {
      const result = await generateGlossaryLinks(selectedProject.id, false);
      setGlossaryLinksAnalysis(result);
      setPdfRefreshKey((prev) => prev + 1);
      setSelectedProject(prev => prev ? { ...prev, status: 'Glossary Linked' } : prev);
      toast.success(`Applied glossary hyperlinks - ${result.linked} linked`);
      setActiveStep(13);
    } catch (err: any) {
      toast.error(err.message || 'Failed to apply glossary hyperlinks');
    } finally {
      setApplyingGlossaryLinks(false);
    }
  };

  const handleRunValidationDiff = async () => {
    if (!selectedProject) return;
    setRunningValidationDiff(true);
    setValidationDiffReport(null);
    try {
      const report = await runValidationDiff(selectedProject.id);
      setValidationDiffReport(report);
      if (report.status === 'passed') {
        toast.success(`Validation Passed! Integrity score: ${report.integrity_score}%`);
      } else if (report.status === 'warnings') {
        toast.warning(`Validation Completed with warnings. Score: ${report.integrity_score}%`);
      } else {
        toast.error(`Validation Discrepancies detected. Score: ${report.integrity_score}%`);
      }
      fetchProjects();
    } catch (err: any) {
      toast.error(err.message || 'Failed to run validation diff');
    } finally {
      setRunningValidationDiff(false);
    }
  };

  const handleCheckFonts = async () => {
    if (!selectedProject) return;
    setCheckingFonts(true);
    setFontsStatus(null);
    try {
      const res = await fetch(`/api/v2/post-prod/web-pdf-processor/projects/${selectedProject.id}/fonts-status`);
      if (!res.ok) {
        const error = await res.json();
        throw new Error(error.detail || 'Failed to check fonts');
      }
      const data = await res.json();
      setFontsStatus(data);
      toast.success('Font check completed');
      setSelectedProject(prev => prev ? { ...prev, status: 'Fonts Checked' } : prev);
      fetchProjects();
      if (data.all_embedded) {
        setActiveStep(4);
      }
    } catch (err: any) {
      toast.error(err.message || 'Failed to check fonts');
    } finally {
      setCheckingFonts(false);
    }
  };

  const handleFixFonts = async () => {
    if (!selectedProject) return;
    setFixingFonts(true);
    try {
      const res = await fetch(`/api/v2/post-prod/web-pdf-processor/projects/${selectedProject.id}/fix-fonts`, {
        method: 'POST'
      });
      if (!res.ok) {
        const error = await res.json();
        throw new Error(error.detail || 'Failed to fix fonts');
      }
      const data = await res.json();
      setFontsStatus(data);
      if (data.all_embedded) {
        toast.success('All fonts successfully embedded!');
        setActiveStep(4);
      } else {
        toast.warning('Some fonts could not be fully embedded');
      }
      setPdfRefreshKey(Date.now());
      setSelectedProject(prev => prev ? { ...prev, status: 'Fonts Checked' } : prev);
      fetchProjects();
    } catch (err: any) {
      toast.error(err.message || 'Failed to fix fonts');
    } finally {
      setFixingFonts(false);
    }
  };

  // ── Filtered list ───────────────────────────────────────────────────────

  const filteredProjects = projects.filter((p) => {
    const searchMatch =
      p.project_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      p.client.toLowerCase().includes(searchQuery.toLowerCase()) ||
      (p.client_code || '').toLowerCase().includes(searchQuery.toLowerCase());

    let statusMatch = true;
    if (statusFilter === 'passed') statusMatch = p.validation_status === 'pass' || p.validation_status === 'validated';
    else if (statusFilter === 'failed') statusMatch = p.validation_status === 'fail' || p.validation_status === 'failed';
    else if (statusFilter === 'unvalidated') statusMatch = !p.validation_status;

    let assigneeMatch = true;
    if (assigneeFilter !== 'all') {
      if (assigneeFilter === 'unassigned') assigneeMatch = !p.assignee;
      else assigneeMatch = (p.assignee || '').toLowerCase() === assigneeFilter.toLowerCase();
    }

    return searchMatch && statusMatch && assigneeMatch;
  });

  // ── Render ──────────────────────────────────────────────────────────────

  return (
    <div className="flex-1 flex flex-col h-full bg-background overflow-hidden">
      {/* Header (shown only on project list view; project workspace renders its header inside the left panel) */}
      {!selectedProject && (
        <header className="px-6 py-4 border-b border-border/80 flex items-center justify-between bg-card shrink-0 shadow-sm">
          <div className="flex items-center gap-3">
            <Button
              variant="ghost"
              onClick={() => navigate('/post-production')}
              className="p-1.5 h-auto rounded-lg text-muted hover:text-text hover:bg-border/60 shrink-0"
            >
              <ArrowLeft size={16} />
            </Button>
            <div>
              <h1 className="text-base font-semibold m-0 text-text">
                Web PDF Processor
              </h1>
              <p className="text-xs text-muted m-0 mt-0.5">
                Upload, extract and audit Web PDF projects and configurations
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {isTeamLead && (
              <Button
                onClick={() => setShowAddModal(true)}
                leftIcon={<Plus size={15} />}
              >
                Create Project
              </Button>
            )}
          </div>
        </header>
      )}

      {/* ── WORKSPACE (split-screen) ───────────────────────────────────────── */}
      {selectedProject ? (
        <div className="flex-1 grid grid-cols-1 lg:grid-cols-[420px_1fr] divide-y lg:divide-y-0 lg:divide-x divide-border overflow-hidden">

          {/* RIGHT — PDF Preview */}
          <div className="flex flex-col px-3 pt-2 pb-3 overflow-hidden bg-background order-1 lg:order-2">
            <div className="mb-2 flex items-center justify-between gap-2 flex-wrap shrink-0">
              <div className="flex items-center gap-1.5 min-w-0">
                <FileText size={15} className="text-primary shrink-0" />
                <span className="text-xs font-bold text-text whitespace-nowrap">
                  PDF Preview
                </span>
                {PDF_AVAILABLE_STATUSES.includes(selectedProject.status) && (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 border border-emerald-500/20 whitespace-nowrap">
                    ✓ {selectedProject.status}
                  </span>
                )}
                {pdfInfo && (
                  <span
                    className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-muted/60 text-muted-foreground border border-border whitespace-nowrap"
                    title="Current output PDF"
                  >
                    {pdfInfo.total_pages.toLocaleString()} pages · {formatFileSize(pdfInfo.size_bytes)}
                  </span>
                )}
                {pdfInfo?.tagged !== undefined && (
                  <span
                    className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border whitespace-nowrap ${pdfInfo.tagged ? 'bg-emerald-500/10 text-emerald-600 border-emerald-500/20' : 'bg-muted/60 text-muted-foreground border-border'}`}
                    title={pdfInfo.tagged ? 'Accessibility tags are present' : 'This PDF has no accessibility tags'}
                  >
                    {pdfInfo.tagged ? 'Tagged' : 'Untagged'}
                  </span>
                )}
              </div>

              {PDF_AVAILABLE_STATUSES.includes(selectedProject.status) && (
                <div className="flex items-center gap-1.5 flex-wrap">
                  {pageDimensions.length > 0 && (
                    <div className="flex items-center gap-1 bg-card px-2 py-0.5 rounded-lg border border-border text-[11px] font-mono text-muted-foreground shadow-sm">
                      <span className="font-semibold text-text flex items-center gap-0.5 whitespace-nowrap">
                        p.
                        <button
                          type="button"
                          onClick={() => {
                            const cur = previewPage ?? 1;
                            if (cur > 1) setPreviewPage(cur - 1);
                          }}
                          disabled={(previewPage ?? 1) <= 1}
                          className="px-1 rounded hover:bg-muted text-muted hover:text-text font-bold disabled:opacity-30"
                          title="Previous Page"
                        >
                          ‹
                        </button>
                        <input
                          type="number"
                          min="1"
                          max={pageDimensions.length}
                          value={previewPage ?? 1}
                          onChange={(e) => {
                            const val = parseInt(e.target.value, 10);
                            if (!isNaN(val) && val >= 1 && val <= pageDimensions.length) {
                              setPreviewPage(val);
                            }
                          }}
                          className="w-10 bg-background text-text font-bold text-center rounded border border-border px-1 py-0.2 outline-none focus:border-primary text-[11px]"
                          title="Enter page number"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            const cur = previewPage ?? 1;
                            if (cur < pageDimensions.length) setPreviewPage(cur + 1);
                          }}
                          disabled={(previewPage ?? 1) >= pageDimensions.length}
                          className="px-1 rounded hover:bg-muted text-muted hover:text-text font-bold disabled:opacity-30"
                          title="Next Page"
                        >
                          ›
                        </button>
                        <span className="text-muted text-[10px] mr-0.5">/{pageDimensions.length}</span>
                      </span>

                      {/* Editable Width × Height Inputs + Aspect Lock */}
                      <div className="flex items-center gap-1 bg-background px-1.5 py-0.2 rounded border border-border">
                        <input
                          type="number"
                          step="0.01"
                          value={editWidthInput}
                          onChange={(e) => {
                            const val = e.target.value;
                            setEditWidthInput(val);
                            if (lockAspectRatio) {
                              const curW = parseFloat(editWidthInput);
                              const curH = parseFloat(editHeightInput);
                              const nw = parseFloat(val);
                              if (!isNaN(curW) && curW > 0 && !isNaN(curH) && !isNaN(nw) && nw > 0) {
                                setEditHeightInput((nw * (curH / curW)).toFixed(dimensionUnit === 'pt' ? 0 : 2));
                              }
                            }
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') handleSavePageDimensions('page');
                          }}
                          className="w-11 bg-transparent text-text font-bold text-center outline-none focus:text-primary text-[11px]"
                          title="Width — press Enter to apply"
                        />
                        <span className="text-muted text-[10px]">×</span>
                        <input
                          type="number"
                          step="0.01"
                          value={editHeightInput}
                          onChange={(e) => {
                            const val = e.target.value;
                            setEditHeightInput(val);
                            if (lockAspectRatio) {
                              const curW = parseFloat(editWidthInput);
                              const curH = parseFloat(editHeightInput);
                              const nh = parseFloat(val);
                              if (!isNaN(curH) && curH > 0 && !isNaN(curW) && !isNaN(nh) && nh > 0) {
                                setEditWidthInput((nh * (curW / curH)).toFixed(dimensionUnit === 'pt' ? 0 : 2));
                              }
                            }
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') handleSavePageDimensions('page');
                          }}
                          className="w-11 bg-transparent text-text font-bold text-center outline-none focus:text-primary text-[11px]"
                          title="Height — press Enter to apply"
                        />
                        <button
                          type="button"
                          onClick={() => setLockAspectRatio((v) => !v)}
                          className={`p-0.5 rounded transition-colors ${lockAspectRatio ? 'text-primary bg-primary/10' : 'text-muted hover:text-text'}`}
                          title={lockAspectRatio ? 'Aspect ratio locked' : 'Lock aspect ratio'}
                        >
                          {lockAspectRatio ? <Lock size={10} /> : <Unlock size={10} />}
                        </button>
                      </div>

                      {/* Mode Switcher: Scale vs Crop */}
                      <div className="flex items-center border-l border-border pl-1 gap-0.5 text-[10px]">
                        <button
                          type="button"
                          onClick={() => {
                            setDimMode('scale');
                            setPendingCropRect(null);
                          }}
                          className={`px-1.5 py-0.5 rounded font-semibold whitespace-nowrap ${dimMode === 'scale' ? 'bg-primary text-primary-foreground' : 'hover:text-text'
                            }`}
                          title="Scale / compress page content proportionally to Width × Height"
                        >
                          Scale
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setEditLinksMode(false);
                            setDimMode('crop');
                          }}
                          className={`px-1.5 py-0.5 rounded font-semibold flex items-center gap-0.5 whitespace-nowrap ${dimMode === 'crop' ? 'bg-emerald-600 text-white' : 'hover:text-text'
                            }`}
                          title="Adjust all 4 sides / corners on the page to crop"
                        >
                          <Crop size={10} />
                          Crop
                        </button>
                      </div>

                      {/* Apply buttons */}
                      <button
                        type="button"
                        onClick={() => handleSavePageDimensions('page')}
                        disabled={savingDimensions}
                        className="px-1.5 py-0.5 rounded bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-600 font-bold text-[10px] border border-emerald-500/20 disabled:opacity-50 whitespace-nowrap"
                        title={dimMode === 'scale' ? 'Scale this page' : 'Crop this page'}
                      >
                        Apply
                      </button>
                      <button
                        type="button"
                        onClick={() => handleSavePageDimensions('all')}
                        disabled={savingDimensions}
                        className="px-1.5 py-0.5 rounded bg-primary/15 hover:bg-primary/25 text-primary font-bold text-[10px] border border-primary/20 disabled:opacity-50 whitespace-nowrap"
                        title={dimMode === 'scale' ? 'Scale ALL pages' : 'Crop ALL pages'}
                      >
                        All
                      </button>

                      {/* Unit Switcher */}
                      <div className="flex items-center border-l border-border pl-1 gap-0.5 text-[10px]">
                        {(['in', 'mm', 'pt'] as const).map((u) => (
                          <button
                            key={u}
                            type="button"
                            onClick={() => setDimensionUnit(u)}
                            className={`px-1 rounded ${dimensionUnit === u ? 'bg-primary text-primary-foreground font-bold' : 'hover:text-text'
                              }`}
                          >
                            {u}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Undo / Redo */}
                  <div className="flex items-center gap-0.5 bg-card p-0.5 rounded-lg border border-border shadow-sm">
                    <button
                      type="button"
                      onClick={handleUndoPdf}
                      disabled={!canUndoPdf || undoRedoBusy}
                      className="p-1 rounded hover:bg-muted/60 text-text disabled:opacity-35 disabled:cursor-not-allowed transition-colors"
                      title="Undo last PDF edit (Ctrl+Z)"
                    >
                      <Undo2 size={13} />
                    </button>
                    <button
                      type="button"
                      onClick={handleRedoPdf}
                      disabled={!canRedoPdf || undoRedoBusy}
                      className="p-1 rounded hover:bg-muted/60 text-text disabled:opacity-35 disabled:cursor-not-allowed transition-colors"
                      title="Redo PDF edit (Ctrl+Y)"
                    >
                      <Redo2 size={13} />
                    </button>
                  </div>

                  {/* Edit Links / Edit Bookmarks / Tools Dropdown / Open */}
                  <button
                    type="button"
                    onClick={() => {
                      setEditLinksMode((prev) => {
                        if (prev && linksDirtyRef.current) {
                          linksDirtyRef.current = false;
                          setPdfRefreshKey((k) => k + 1);
                        }
                        return !prev;
                      });
                    }}
                    className={`text-[11px] font-semibold flex items-center gap-1 px-2 py-1 rounded-lg border transition-colors whitespace-nowrap ${editLinksMode
                        ? 'bg-blue-600 text-white border-blue-600 hover:bg-blue-700'
                        : 'text-primary hover:text-primary/80 bg-primary/10 hover:bg-primary/20 border-primary/20'
                      }`}
                    title="Resize, move, add, or delete clickable link areas directly on the PDF"
                  >
                    <Link2 size={12} />
                    {editLinksMode ? 'Done Links' : 'Edit Links'}
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setActiveStep(5);
                      handleOpenEditBookmarks();
                    }}
                    className="text-[11px] text-primary hover:text-primary/80 font-semibold flex items-center gap-1 bg-primary/10 hover:bg-primary/20 px-2 py-1 rounded-lg border border-primary/20 transition-colors whitespace-nowrap"
                    title="Open Drag & Drop Bookmark Level Manager"
                  >
                    <Bookmark size={12} />
                    Bookmarks
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      const open = !showTocCheck;
                      setShowTocCheck(open);
                      if (open) { setShowEditBookmarksModal(false); void loadTocCheck(); }
                    }}
                    className={`text-[11px] font-semibold flex items-center gap-1 px-2 py-1 rounded-lg border transition-colors whitespace-nowrap ${showTocCheck ? 'bg-primary text-white border-primary' : 'text-primary hover:text-primary/80 bg-primary/10 hover:bg-primary/20 border-primary/20'}`}
                    title="TOC links: check & fix. In the PDF select a TOC line → Alt+L"
                  >
                    <Link2 size={12} />
                    TOC Links
                  </button>

                  {/* Advanced Tools Dropdown */}
                  <div className="relative">
                    <button
                      type="button"
                      onClick={() => setShowToolsMenu((v) => !v)}
                      className="text-[11px] font-semibold flex items-center gap-1 px-2 py-1 rounded-lg border border-border bg-card hover:bg-muted/40 text-text transition-colors whitespace-nowrap"
                      title="Page size presets, Page Labels, and Document Properties"
                    >
                      <SlidersHorizontal size={12} />
                      Tools
                      <ChevronDown size={11} />
                    </button>
                    {showToolsMenu && (
                      <>
                        <div className="fixed inset-0 z-40" onClick={() => setShowToolsMenu(false)} />
                        <div className="absolute right-0 mt-1.5 w-56 rounded-xl border border-border bg-card shadow-xl py-1.5 z-50 text-xs text-text">
                          <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wide text-muted">
                            Page Size Presets
                          </div>
                          {[
                            { label: 'Trade (6 × 9 in)', wIn: 6, hIn: 9 },
                            { label: 'Letter (8.5 × 11 in)', wIn: 8.5, hIn: 11 },
                            { label: 'Digest (5.5 × 8.5 in)', wIn: 5.5, hIn: 8.5 },
                            { label: 'A4 (8.27 × 11.69 in)', wIn: 8.27, hIn: 11.69 },
                            { label: 'A5 (5.83 × 8.27 in)', wIn: 5.83, hIn: 8.27 },
                          ].map((preset) => (
                            <button
                              key={preset.label}
                              type="button"
                              onClick={() => {
                                const factor = dimensionUnit === 'in' ? 1 : dimensionUnit === 'mm' ? 25.4 : 72;
                                const dec = dimensionUnit === 'pt' ? 0 : 2;
                                setEditWidthInput((preset.wIn * factor).toFixed(dec));
                                setEditHeightInput((preset.hIn * factor).toFixed(dec));
                                setShowToolsMenu(false);
                                toast.success(`Preset ${preset.label} loaded — click Apply or All`);
                              }}
                              className="w-full px-3 py-1.5 text-left hover:bg-primary/10 hover:text-primary transition-colors flex items-center justify-between"
                            >
                              <span>{preset.label}</span>
                            </button>
                          ))}
                          <div className="my-1 border-t border-border/70" />
                          <button
                            type="button"
                            onClick={() => {
                              setShowToolsMenu(false);
                              const pg = previewPage ?? 1;
                              setLabelTargetPage(pg);
                              setLabelTotalPages(pageDimensions.length || 1);
                              setLabelSubset('selected');
                              setLabelPagesInput(String(pg));
                              setLabelStyle('D');
                              setLabelPrefix('');
                              setLabelStart(1);
                              setShowLabelPagesModal(true);
                            }}
                            className="w-full px-3 py-1.5 text-left hover:bg-primary/10 hover:text-primary transition-colors flex items-center gap-2"
                          >
                            <Tag size={12} />
                            <span>Page Labels...</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setShowToolsMenu(false);
                              openDocPropsRef.current();
                            }}
                            className="w-full px-3 py-1.5 text-left hover:bg-primary/10 hover:text-primary transition-colors flex items-center gap-2"
                          >
                            <FileText size={12} />
                            <span>Document Properties...</span>
                          </button>
                        </div>
                      </>
                    )}
                  </div>

                  <a
                    href={`/api/v2/post-prod/web-pdf-processor/projects/${selectedProject.id}/final-pdf${selectedProject.status === 'Bookmarked' ? '#pagemode=bookmarks' : ''}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-[11px] text-primary hover:text-primary/80 font-semibold whitespace-nowrap px-1.5 py-1"
                    title="Open PDF in new browser tab"
                  >
                    ↗ Open
                  </a>
                </div>
              )}
            </div>

            <div className="flex-1 rounded-xl overflow-hidden bg-card border border-border relative flex">
              {/* SLIDE-OUT INTERACTIVE BOOKMARK SIDEBAR OVER THE PREVIEW */}
              {tocPending && (
                <div className="absolute top-2 left-1/2 -translate-x-1/2 z-[60] flex items-center gap-3 rounded-lg border border-amber-500/50 bg-[#1e1f20]/95 px-3 py-2 text-xs text-gray-200 shadow-2xl">
                  <span className="text-amber-400 font-bold">🎯 Step 2</span>
                  <span className="max-w-[320px] truncate">Linking “{tocPending.title}” — go to its heading (select it), then press <b className="text-white">Alt+L</b></span>
                  <button type="button" onClick={() => setTocPending(null)} className="px-2 py-0.5 rounded text-gray-300 hover:text-white hover:bg-[#3a3b3c]">Cancel (Esc)</button>
                </div>
              )}

              {showTocCheck && (
                <div className="w-[300px] sm:w-[360px] shrink-0 border-r border-[#3a3b3c] bg-[#1e1f20] text-gray-200 flex flex-col z-20 shadow-2xl animate-in slide-in-from-left duration-200">
                  <div className="p-3 border-b border-[#3a3b3c] flex items-center justify-between bg-[#2a2b2d]">
                    <div className="flex items-center gap-2">
                      <Link2 size={15} className="text-primary" />
                      <span className="text-xs font-bold text-white uppercase tracking-wider">TOC Links</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button type="button" onClick={() => loadTocCheck()} className="p-1 rounded text-gray-400 hover:text-white hover:bg-[#3a3b3c]" title="Re-check">
                        <RefreshCw size={13} className={tocCheckLoading ? 'animate-spin' : ''} />
                      </button>
                      <button type="button" onClick={() => setShowTocCheck(false)} className="p-1 rounded text-gray-400 hover:text-white hover:bg-[#3a3b3c]" title="Close">
                        <XCircle size={15} />
                      </button>
                    </div>
                  </div>
                  <div className="px-3 py-2 bg-[#252627] border-b border-[#3a3b3c] text-[10px] text-gray-400 space-y-1.5">
                    <div title={'Select a TOC line in the PDF → Alt+L (auto page + heading)\nAlt+Shift+L = always two-way\nNo page number? Go to the heading, press Alt+L again\nSelect a linked line → Delete = remove link\nToolbar ↶ = undo'}>
                      Select TOC line → <b className="text-gray-200">Alt+L</b> one-way • <b className="text-gray-200">Alt+Shift+L</b> two-way • <b className="text-gray-200">Del</b> remove <span className="text-gray-500">(hover ⓘ)</span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <label className="flex items-center gap-1.5 cursor-pointer">
                        <input type="checkbox" checked={tocTwoWay} onChange={(e) => setTocTwoWay(e.target.checked)} className="accent-primary" />
                        Two-way for Link / Fix all
                      </label>
                      <button
                        type="button"
                        disabled={tocBusy || !tocCheck || !tocCheck.counts.missing}
                        onClick={fixAllMissingToc}
                        className="px-2 py-1 rounded font-semibold text-white bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40"
                        title="Link every red (missing) line. Existing links are never changed."
                      >
                        {tocBusy ? 'Working…' : `Fix all missing${tocCheck?.counts.missing ? ` (${tocCheck.counts.missing})` : ''}`}
                      </button>
                    </div>
                    {tocCheck && (
                      <div className="flex items-center gap-1 flex-wrap">
                        <span className="px-1.5 rounded bg-emerald-500/15 text-emerald-400">● {tocCheck.counts.ok} linked</span>
                        <span className="px-1.5 rounded bg-red-500/15 text-red-400">● {tocCheck.counts.missing} missing</span>
                        <span className="px-1.5 rounded bg-amber-500/15 text-amber-400">● {tocCheck.counts.wrong} wrong page</span>
                        {tocCheck.counts.unknown > 0 && <span className="px-1.5 rounded bg-gray-500/20 text-gray-400">● {tocCheck.counts.unknown} no page</span>}
                        <button type="button" onClick={() => setTocFilter(tocFilter === 'all' ? 'problems' : 'all')} className="ml-auto text-primary hover:underline">
                          {tocFilter === 'all' ? 'Show problems' : 'Show all'}
                        </button>
                      </div>
                    )}
                  </div>
                  <div className="flex-1 overflow-y-auto p-2 space-y-1">
                    {tocCheckLoading && !tocCheck ? (
                      <div className="py-16 flex flex-col items-center gap-2 text-gray-400"><RefreshCw size={20} className="animate-spin text-primary" /><span className="text-xs">Checking TOC…</span></div>
                    ) : !tocCheck || tocCheck.total === 0 ? (
                      <div className="p-6 text-center text-gray-400 text-xs">No TOC lines with page numbers found. You can still select a line and press Alt+L.</div>
                    ) : (() => {
                      const rows = tocCheck.entries.filter((e) => tocFilter === 'all' || e.status !== 'ok');
                      if (!rows.length) return <div className="p-6 text-center text-emerald-400 text-xs font-semibold">✓ All {tocCheck.total} TOC lines are linked correctly</div>;
                      return rows.map((e, i) => {
                        const st = {
                          ok: { dot: 'bg-emerald-400', text: 'linked', cls: 'text-emerald-400' },
                          missing: { dot: 'bg-red-400', text: 'not linked', cls: 'text-red-400' },
                          wrong: { dot: 'bg-amber-400', text: `goes to p.${e.linked_to_labels.join(', ')}`, cls: 'text-amber-400' },
                          unknown: { dot: 'bg-gray-500', text: `page "${e.number}" not found`, cls: 'text-gray-400' },
                        }[e.status];
                        return (
                          <div
                            key={`${e.toc_page}-${i}`}
                            onClick={() => triggerTemporaryHighlight(e.toc_page, e.title.split(' ').slice(0, 5).join(' '))}
                            className="group flex items-start gap-2 p-1.5 rounded border border-transparent hover:border-[#3a3b3c] hover:bg-[#2a2b2d] bg-[#242526] cursor-pointer"
                            title={`TOC p.${e.toc_label} → printed p.${e.number}${e.target_page ? ` (PDF ${e.target_page})` : ''}${e.has_back_link === false ? '\nNo back-link' : ''}`}
                          >
                            <span className={`mt-1 w-2 h-2 rounded-full shrink-0 ${st.dot}`} />
                            <div className="flex-1 min-w-0">
                              <div className="text-xs text-gray-100 truncate">{e.title}</div>
                              <div className={`text-[10px] ${st.cls}`}>p.{e.number} • {st.text}{e.status === 'ok' && e.has_back_link === false ? ' • no back-link' : ''}</div>
                            </div>
                            {e.status !== 'ok' && (
                              <button
                                type="button"
                                disabled={tocBusy}
                                onClick={(ev) => { ev.stopPropagation(); void fixOneToc(e); }}
                                className="shrink-0 text-[10px] px-1.5 py-0.5 rounded border border-primary/40 text-primary hover:bg-primary/15 disabled:opacity-40"
                                title={e.status === 'wrong' ? 'Re-link to the printed page' : 'Link this line'}
                              >
                                {e.status === 'wrong' ? 'Fix' : 'Link'}
                              </button>
                            )}
                          </div>
                        );
                      });
                    })()}
                  </div>
                </div>
              )}

              {showBmCloseConfirm && (
                <div
                  className="fixed inset-0 z-[100] flex items-center justify-center bg-black/50 backdrop-blur-[2px] animate-in fade-in duration-150"
                  onClick={() => setShowBmCloseConfirm(false)}
                  onKeyDown={(e) => { if (e.key === 'Escape') setShowBmCloseConfirm(false); }}
                >
                  <div
                    className="w-[360px] rounded-xl border border-[#3a3b3c] bg-[#1e1f20] text-gray-200 shadow-2xl animate-in zoom-in-95 duration-150"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <div className="flex items-start gap-3 p-4 pb-3">
                      <div className="shrink-0 rounded-full bg-amber-500/15 p-2 text-amber-400">
                        <Bookmark size={18} />
                      </div>
                      <div className="min-w-0">
                        <div className="text-sm font-bold text-white">Unsaved bookmark changes</div>
                        <div className="mt-1 text-xs text-gray-400 leading-relaxed">
                          You changed <span className="font-semibold text-amber-400">{editingBookmarksList.filter((b) => b._e).length} bookmark(s)</span>.
                          Save them into the PDF before closing?
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center justify-end gap-2 border-t border-[#3a3b3c] bg-[#252627] px-4 py-3 rounded-b-xl">
                      <button
                        type="button"
                        autoFocus
                        onClick={() => setShowBmCloseConfirm(false)}
                        className="h-8 px-3 rounded-md text-xs font-semibold text-gray-300 hover:text-white hover:bg-[#3a3b3c]"
                      >
                        Keep editing
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setShowBmCloseConfirm(false);
                          setShowEditBookmarksModal(false);
                          setBmDirty(false);
                          setSelectedBms([]);
                          bmUndoRef.current = [];
                          toast.info('Changes discarded');
                        }}
                        className="h-8 px-3 rounded-md text-xs font-semibold text-red-400 border border-red-500/40 hover:bg-red-500/15"
                      >
                        Discard
                      </button>
                      <button
                        type="button"
                        disabled={savingBookmarks}
                        onClick={async () => { setShowBmCloseConfirm(false); await handleSaveBookmarks(); }}
                        className="h-8 px-3 rounded-md text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white disabled:opacity-50"
                      >
                        Save &amp; Close
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {showEditBookmarksModal && (
                <div className="w-[300px] sm:w-[340px] shrink-0 border-r border-[#3a3b3c] bg-[#1e1f20] text-gray-200 flex flex-col z-20 shadow-2xl animate-in slide-in-from-left duration-200">
                  <div className="p-3 border-b border-[#3a3b3c] flex items-center justify-between bg-[#2a2b2d]">
                    <div className="flex items-center gap-2">
                      <Bookmark size={15} className="text-primary" />
                      <span className="text-xs font-bold text-white uppercase tracking-wider">Bookmarks</span>
                      <span className="text-[10px] font-mono bg-[#1e1f20] px-1.5 py-0.5 rounded text-gray-400 border border-[#3a3b3c]">
                        {editingBookmarksList.length}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {bmDirty && (
                        <span className="text-[9px] font-semibold text-amber-400 whitespace-nowrap" title="Click Save to write changes into the PDF">● Unsaved</span>
                      )}
                      <button
                        type="button"
                        onClick={undoBookmarks}
                        className="text-[10px] px-1.5 h-6 rounded text-gray-300 hover:text-white hover:bg-[#3a3b3c]"
                        title="Undo (Ctrl+Z)"
                      >
                        Undo
                      </button>
                      <Button
                        size="sm"
                        onClick={handleSaveBookmarks}
                        disabled={savingBookmarks}
                        className="text-[11px] h-6 px-2.5 font-semibold bg-emerald-600 hover:bg-emerald-500 text-white"
                      >
                        {savingBookmarks ? <RefreshCw size={11} className="animate-spin mr-1" /> : null}
                        Save
                      </Button>
                      <button
                        type="button"
                        onClick={() => {
                          if (bmDirty) { setShowBmCloseConfirm(true); return; }
                          setShowEditBookmarksModal(false);
                          setSelectedBms([]);
                        }}
                        className="p-1 hover:bg-[#3a3b3c] rounded text-gray-400 hover:text-white transition-colors"
                        title="Close bookmark editor"
                      >
                        <XCircle size={15} />
                      </button>
                    </div>
                  </div>

                  {/* Subtitle helper */}
                  <div className="px-3 py-1.5 bg-[#252627] border-b border-[#3a3b3c] flex items-center justify-between text-[10px] text-gray-400">
                    <span title={'In PDF: select heading text → Ctrl+B (auto level) or Alt+1/2/3\nIn list: click row → 1/2/3 = level, Tab/Shift+Tab = in/out, Del = delete, F2 = rename, Ctrl+Z = undo\nCtrl/Shift+click = select many, Alt+↑/↓ = move'}>
                      Select text in PDF → <b className="text-gray-200">Ctrl+B</b> / <b className="text-gray-200">Alt+1·2·3</b> • Row → <b className="text-gray-200">1·2·3</b> <span className="text-gray-500">(hover ⓘ)</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => addBookmark()}
                      className="text-primary hover:text-primary/80 font-bold hover:underline cursor-pointer flex items-center gap-0.5"
                    >
                      + Add
                    </button>
                  </div>

                  {/* Scrollable draggable bookmarks tree */}
                  <div ref={bookmarkContainerRef} tabIndex={0} onKeyDown={handleBookmarkPanelKey} className="flex-1 overflow-y-auto p-2 space-y-1 select-none outline-none">
                    {loadingBookmarks ? (
                      <div className="py-16 flex flex-col items-center justify-center gap-2 text-gray-400">
                        <RefreshCw size={20} className="animate-spin text-primary" />
                        <span className="text-xs">Loading bookmarks...</span>
                      </div>
                    ) : editingBookmarksList.length === 0 ? (
                      <div className="p-6 text-center text-gray-400 text-xs flex flex-col items-center gap-2">
                        <span>No bookmarks found.</span>
                        <button
                          type="button"
                          onClick={() => addBookmark()}
                          className="px-2.5 py-1 text-xs bg-primary/20 hover:bg-primary/30 text-primary border border-primary/40 rounded font-semibold cursor-pointer"
                        >
                          + Add First Bookmark
                        </button>
                      </div>
                    ) : (
                      editingBookmarksList.map((bm, index) => {
                        const isDragging = draggedBookmarkIndex === index;
                        const isDragOver = dragOverIndex === index && draggedBookmarkIndex !== index;
                        const levelColors = [
                          'text-blue-400 border-blue-500/40 bg-blue-500/10',
                          'text-purple-400 border-purple-500/40 bg-purple-500/10',
                          'text-amber-400 border-amber-500/40 bg-amber-500/10',
                          'text-emerald-400 border-emerald-500/40 bg-emerald-500/10',
                          'text-rose-400 border-rose-500/40 bg-rose-500/10',
                        ];
                        const badgeClass = levelColors[(bm.level - 1) % levelColors.length];
                        const isSelected = selectedBms.includes(index);
                        const titleStyle = bm.level === 1 ? 'font-bold text-white' : bm.level === 2 ? 'font-medium text-sky-300' : 'font-normal text-gray-400';

                        return (
                          <div
                            key={index}
                            draggable
                            onDragStart={(e) => handleBookmarkDragStart(e, index)}
                            onDragOver={(e) => handleBookmarkDragOver(e, index)}
                            onDrop={(e) => handleBookmarkDrop(e, index)}
                            onDragEnd={handleBookmarkDragEnd}
                            data-bm-row
                            onClick={(e) => handleBookmarkRowClick(e, index, bm.page)}
                            title={bm._e ? 'Changed — not saved yet' : undefined}
                            className={`group relative flex items-center gap-1.5 p-1 rounded border border-l-[3px] transition-all cursor-pointer focus-within:!border-primary focus-within:ring-2 focus-within:ring-primary/50 focus-within:!bg-primary/20 ${bm._e ? '!border-l-amber-400' : ''} ${isDragging ? 'opacity-30 border-dashed border-primary bg-primary/10' :
                                isDragOver ? 'border-primary ring-2 ring-primary/40 bg-[#2f3133]' :
                                isSelected ? 'border-primary/70 bg-primary/15' :
                                bm._e ? 'border-transparent border-l-amber-400 bg-amber-500/10 hover:bg-amber-500/15' :
                                  'border-transparent hover:border-[#3a3b3c] hover:bg-[#2a2b2d] bg-[#242526]'
                              }`}
                            style={{ paddingLeft: `${Math.max(4, (bm.level - 1) * 14 + 4)}px` }}
                          >
                            {/* Drag Handle */}
                            <div
                              className="cursor-grab active:cursor-grabbing p-0.5 text-gray-500 group-hover:text-gray-300 shrink-0"
                              title="Drag up or down to reorder"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <GripVertical size={13} />
                            </div>

                            {/* Level buttons: click 1 / 2 / 3 to set the level directly */}
                            <div className="flex items-center shrink-0 rounded border border-[#3a3b3c] overflow-hidden" onClick={(e) => e.stopPropagation()}>
                              {[1, 2, 3].map((lv) => (
                                <button
                                  key={lv}
                                  type="button"
                                  onClick={() => setBookmarksLevel(isSelected && selectedBms.length > 1 ? selectedBms : [index], lv)}
                                  className={`text-[9px] font-mono font-bold w-[18px] h-[16px] leading-none transition-colors ${bm.level === lv ? badgeClass + ' border-0' : 'text-gray-500 hover:text-white hover:bg-[#3a3b3c]'}`}
                                  title={`Set Level ${lv}${isSelected && selectedBms.length > 1 ? ` (all ${selectedBms.length} selected)` : ''}`}
                                >
                                  L{lv}
                                </button>
                              ))}
                              {bm.level > 3 && (
                                <span className={`text-[9px] font-mono font-bold px-1 h-[16px] leading-[16px] ${badgeClass} border-0`}>L{bm.level}</span>
                              )}
                            </div>

                            {/* Bookmark Title */}
                            <input
                              type="text"
                              data-bookmark-title
                              value={bm.title}
                              onClick={(e) => e.stopPropagation()}
                              onChange={(e) => {
                                const list = [...editingBookmarksList];
                                list[index] = { ...list[index], title: e.target.value, _e: true };
                                setEditingBookmarksList(list);
                                setBmDirty(true);
                              }}
                              title={bm.title}
                              className={`flex-1 min-w-0 text-xs px-1.5 py-0.5 bg-transparent hover:bg-[#1a1b1c] focus:bg-[#1a1b1c] border border-transparent hover:border-[#3a3b3c] focus:border-primary rounded outline-none truncate ${titleStyle}`}
                            />

                            {/* Page Number Editable Input */}
                            <div
                              className="flex items-center bg-[#1a1b1c] hover:bg-[#252627] px-1 py-0.5 rounded border border-[#3a3b3c] hover:border-gray-500 focus-within:border-primary shrink-0 transition-colors"
                              onClick={(e) => e.stopPropagation()}
                              title="Click to edit target page number"
                            >
                              <span className="text-[10px] font-mono text-gray-500 mr-0.5">p.</span>
                              <input
                                type="text"
                                data-bookmark-page
                                key={`pg-${index}-${bm.page}-${bmPageLabels ? 'l' : 'n'}`}
                                defaultValue={pageLabelOf(bm.page)}
                                title={`Printed page ${pageLabelOf(bm.page)} • PDF page ${bm.page}${bmPageLabels ? '\nType the printed page (e.g. 63, xii). Use #76 for PDF page 76.' : ''}`}
                                onBlur={(e) => {
                                  const v = e.target.value;
                                  if (v.trim() === pageLabelOf(bm.page)) return;
                                  const n = pdfPageFromLabel(v);
                                  if (!n || n < 1 || (bmPageLabels && n > bmPageLabels.length)) {
                                    toast.error(`No printed page "${v.trim()}" in this PDF`);
                                    e.target.value = pageLabelOf(bm.page);
                                    return;
                                  }
                                  const list = [...editingBookmarksList];
                                  list[index] = { ...list[index], page: n, _e: true };
                                  setEditingBookmarksList(list);
                                  setBmDirty(true);
                                }}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') {
                                    const n = pdfPageFromLabel((e.target as HTMLInputElement).value);
                                    (e.target as HTMLInputElement).blur();
                                    if (n) setPreviewPage(n);
                                  }
                                }}
                                className="w-10 text-[10px] font-mono font-bold text-gray-200 bg-transparent outline-none text-center"
                              />
                            </div>

                            {/* Add below button on hover */}
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                addBookmark(index);
                              }}
                              className="p-1 text-gray-400 hover:text-emerald-400 hover:bg-emerald-500/10 rounded shrink-0 opacity-0 group-hover:opacity-100 transition-opacity"
                              title="Add new bookmark below"
                            >
                              <Plus size={11} />
                            </button>

                            {/* Delete button on hover */}
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                removeBookmark(index);
                              }}
                              className="p-1 text-gray-500 hover:text-red-400 hover:bg-red-500/10 rounded shrink-0 opacity-0 group-hover:opacity-100 transition-opacity"
                              title="Delete bookmark"
                            >
                              <Trash2 size={11} />
                            </button>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              )}

              {PDF_AVAILABLE_STATUSES.includes(selectedProject.status) && pdfViewerUrl ? (
                <pdfjs-viewer-element
                  ref={iframeRef}
                  key={`${selectedProject.id}-${pdfRefreshKey}`}
                  zoom="page-fit"
                  pagemode={(!previewPage && selectedProject.status === 'Bookmarked' && !showEditBookmarksModal) ? 'bookmarks' : 'none'}
                  viewer-css-theme="DARK"
                  iframe-title={`${selectedProject.status} PDF Preview`}
                  style={{ width: '100%', height: '100%', display: 'block', border: 0, flex: 1 }}
                />
              ) : (
                <div className="absolute inset-0 flex flex-col items-center justify-center p-6 text-center">
                  <FolderOpen size={48} className="text-muted/30 mb-4" />
                  <h3 className="text-sm font-semibold text-text m-0">No Merged PDF Yet</h3>
                  <p className="text-xs text-muted max-w-xs mt-2">
                    Categorize and order the files on the right panel, then click <strong>Merge &amp; Convert</strong> to generate the combined book PDF.
                  </p>
                </div>
              )}
            </div>
          </div>

          {/* LEFT — Stepper Panel */}
          <div className="flex flex-col overflow-hidden bg-card order-2 lg:order-1">
            <div className="px-5 py-3 border-b border-border/80 flex items-center gap-3 bg-card shrink-0">
              <Button
                variant="ghost"
                onClick={() => {
                  navigate('/post-production/web-pdf-processor');
                  setFontsStatus(null);
                  setActiveStep(1);
                }}
                className="p-1.5 h-auto rounded-lg text-muted hover:text-text hover:bg-border/60 shrink-0"
              >
                <ArrowLeft size={16} />
              </Button>
              <div className="min-w-0">
                <h1 className="text-base font-semibold m-0 text-text truncate">
                  {selectedProject.project_name}
                </h1>
                <p className="text-xs text-muted m-0 mt-0.5 truncate">
                  {selectedProject.client}{selectedProject.client_code ? ` (${selectedProject.client_code})` : ''} • Step 1: Merge PDFs
                </p>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto p-5 space-y-4">

              {/* Step 1: Merge PDFs */}
              <div className={`border border-border rounded-xl overflow-hidden bg-background transition-colors ${activeStep === 1 ? 'ring-1 ring-primary border-primary/50' : ''}`}>
                <button
                  onClick={() => setActiveStep(activeStep === 1 ? 0 : 1)}
                  className="w-full flex items-center justify-between p-4 bg-muted/5 hover:bg-muted/10 transition-colors"
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold ${PDF_AVAILABLE_STATUSES.includes(selectedProject.status)
                      ? 'bg-emerald-500/20 text-emerald-600'
                      : activeStep === 1 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                      }`}>
                      {PDF_AVAILABLE_STATUSES.includes(selectedProject.status) ? <CheckCircle2 size={14} /> : '1'}
                    </div>
                    <h2 className="text-sm font-bold text-text m-0">Merge PDF</h2>
                  </div>
                  {activeStep === 1 ? <ChevronUp size={18} className="text-muted" /> : <ChevronDown size={18} className="text-muted" />}
                </button>

                {activeStep === 1 && (
                  <div className="p-4 border-t border-border flex flex-col gap-4 max-h-[600px]">
                    <div className="flex items-start justify-between shrink-0 gap-3">
                      <p className="text-[11px] text-muted m-0">
                        Auto-detected below. Check/uncheck, reorder, or re-categorize files, then merge.
                      </p>
                      <Button
                        onClick={handleMerge}
                        disabled={merging || loadingFiles}
                        leftIcon={merging ? <RefreshCw size={14} className="animate-spin" /> : <Play size={14} />}
                        className="text-xs font-semibold h-8 px-4 shrink-0"
                      >
                        {merging ? 'Merging...' : 'Merge & Convert'}
                      </Button>
                    </div>

                    {/* Category legend */}
                    <div className="flex flex-wrap gap-1.5 shrink-0">
                      {Object.entries(CATEGORY_LABELS).map(([cat, { label, color }]) => (
                        <span key={cat} className={`text-[10px] font-semibold px-2 py-0.5 rounded border ${color}`}>
                          {cat} — {label}
                        </span>
                      ))}
                    </div>

                    {/* File list */}
                    {loadingFiles ? (
                      <div className="flex-1 flex items-center justify-center text-xs text-muted">
                        <RefreshCw size={18} className="animate-spin mr-2" />
                        Scanning package files...
                      </div>
                    ) : (
                      <div className="flex-1 overflow-y-auto rounded-xl border border-border divide-y divide-border/50">
                        {projectFiles.length === 0 ? (
                          <div className="p-8 text-center text-xs text-muted">
                            No PDF files found in this package's extract folder.
                          </div>
                        ) : (
                          projectFiles.map((file, idx) => {
                            const catStyle = CATEGORY_LABELS[file.category] || CATEGORY_LABELS.TEXT;
                            return (
                              <div
                                key={file.relative_path}
                                className={`p-3 flex items-center gap-3 text-xs transition-colors ${file.selected ? 'bg-card' : 'bg-muted/10'
                                  }`}
                              >
                                {/* Checkbox */}
                                <input
                                  type="checkbox"
                                  checked={file.selected}
                                  onChange={() => toggleFile(idx)}
                                  className="rounded border-border text-primary focus:ring-primary w-4 h-4 cursor-pointer shrink-0"
                                />

                                {/* File info */}
                                <div className={`min-w-0 flex-1 ${!file.selected ? 'opacity-50' : ''}`}>
                                  <p className="font-semibold text-text truncate m-0" title={file.filename}>
                                    {file.filename}
                                  </p>
                                  <p className="text-[10px] text-muted m-0 mt-0.5">
                                    {(file.size / 1024 / 1024).toFixed(2)} MB
                                  </p>
                                </div>

                                {/* Category selector */}
                                <select
                                  value={file.category}
                                  onChange={(e) => changeCategory(idx, e.target.value as ProjectFile['category'])}
                                  className={`text-[11px] font-semibold rounded-lg border py-1 px-2 focus:outline-none bg-background ${catStyle.color}`}
                                  disabled={!file.selected}
                                >
                                  <option value="FC">Cover (FC)</option>
                                  <option value="FM">Front Matter (FM)</option>
                                  <option value="TEXT">Chapter (TEXT)</option>
                                  <option value="BM">Back Matter (BM)</option>
                                  <option value="BC">Back Cover (BC)</option>
                                </select>

                                {/* Order controls */}
                                <div className="flex flex-col shrink-0">
                                  <button
                                    onClick={() => moveFile(idx, 'up')}
                                    disabled={idx === 0}
                                    className="p-0.5 hover:bg-border/60 rounded text-muted hover:text-text disabled:opacity-25 transition-colors"
                                  >
                                    <ChevronUp size={14} />
                                  </button>
                                  <button
                                    onClick={() => moveFile(idx, 'down')}
                                    disabled={idx === projectFiles.length - 1}
                                    className="p-0.5 hover:bg-border/60 rounded text-muted hover:text-text disabled:opacity-25 transition-colors"
                                  >
                                    <ChevronDown size={14} />
                                  </button>
                                </div>
                              </div>
                            );
                          })
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Step 2: Trim PDF */}
              <div className={`border border-border rounded-xl overflow-hidden bg-background transition-colors ${activeStep === 2 ? 'ring-1 ring-primary border-primary/50' : ''}`}>
                <button
                  onClick={() => {
                    if (PDF_AVAILABLE_STATUSES.includes(selectedProject.status)) {
                      setActiveStep(activeStep === 2 ? 0 : 2);
                    }
                  }}
                  disabled={!PDF_AVAILABLE_STATUSES.includes(selectedProject.status)}
                  className="w-full flex items-center justify-between p-4 bg-muted/5 hover:bg-muted/10 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold ${stepDone(['Trimmed', 'Fonts Checked', 'Security Checked', 'Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'])
                      ? 'bg-emerald-500/20 text-emerald-600'
                      : activeStep === 2 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                      }`}>
                      {stepDone(['Trimmed', 'Fonts Checked', 'Security Checked', 'Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? <CheckCircle2 size={14} /> : '2'}
                    </div>
                    <h2 className="text-sm font-bold text-text m-0">Trim PDF</h2>
                    {stepSkipped('Trimmed') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                  </div>
                  {activeStep === 2 ? <ChevronUp size={18} className="text-muted" /> : <ChevronDown size={18} className="text-muted" />}
                </button>

                {activeStep === 2 && (
                  <div className="p-4 border-t border-border flex flex-col gap-4">
                    {/* Default Auto-Trim Summary with Toggle */}
                    <div className="p-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2">
                        <CheckCircle2 size={16} className="text-emerald-600 shrink-0" />
                        <div>
                          <p className="text-xs font-semibold text-emerald-800 dark:text-emerald-300 m-0">
                            Auto-trimmed to PDF TrimBox
                          </p>
                          <p className="text-[10px] text-muted m-0">
                            TrimBox bounds applied during merge. Toggle below only if you need custom trim adjustments.
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setShowCustomTrim(!showCustomTrim)}
                        className="text-xs font-semibold px-2.5 py-1 rounded-lg border border-border bg-background hover:bg-muted/10 text-text transition-colors shrink-0 flex items-center gap-1.5"
                      >
                        <SlidersHorizontal size={13} className="text-primary" />
                        {showCustomTrim ? 'Hide Settings' : 'Customize Trim'}
                      </button>
                    </div>

                    {showCustomTrim && (
                      <div className="p-3 rounded-lg border border-border/80 bg-muted/5 space-y-4">
                        <div className="flex items-start justify-between shrink-0 gap-3">
                          <p className="text-[11px] text-muted m-0">
                            Select a custom trim mode or adjust margins to re-crop the PDF pages.
                          </p>
                          <Button
                            onClick={handleTrim}
                            disabled={trimming}
                            leftIcon={trimming ? <RefreshCw size={14} className="animate-spin" /> : <Edit size={14} />}
                            className="text-xs font-semibold h-8 px-4 shrink-0"
                          >
                            {trimming ? 'Trimming...' : 'Re-Trim PDF'}
                          </Button>
                        </div>

                        <div className="space-y-4">
                          <div>
                            <label className="text-[11px] font-semibold text-text block mb-1">Crop Mode</label>
                            <select
                              value={trimMode}
                              onChange={(e) => setTrimMode(e.target.value)}
                              className="w-full text-xs p-2 rounded-lg border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
                            >
                              <option value="trimbox">PDF TrimBox (Default)</option>
                              <option value="auto">Auto Fix Bounds</option>
                              <option value="fixed">Fixed Margins</option>
                              <option value="bleedbox">PDF BleedBox</option>
                            </select>
                          </div>

                          {trimMode === 'fixed' && (
                            <div className="grid grid-cols-2 gap-3 p-3 rounded border border-border bg-muted/10">
                              <div>
                                <label className="text-[10px] font-semibold text-muted block mb-1">Top Margin</label>
                                <input
                                  type="number"
                                  value={trimMargins.top}
                                  onChange={(e) => setTrimMargins({ ...trimMargins, top: Number(e.target.value) })}
                                  className="w-full text-xs p-1.5 rounded border border-border bg-background"
                                />
                              </div>
                              <div>
                                <label className="text-[10px] font-semibold text-muted block mb-1">Right Margin</label>
                                <input
                                  type="number"
                                  value={trimMargins.right}
                                  onChange={(e) => setTrimMargins({ ...trimMargins, right: Number(e.target.value) })}
                                  className="w-full text-xs p-1.5 rounded border border-border bg-background"
                                />
                              </div>
                              <div>
                                <label className="text-[10px] font-semibold text-muted block mb-1">Bottom Margin</label>
                                <input
                                  type="number"
                                  value={trimMargins.bottom}
                                  onChange={(e) => setTrimMargins({ ...trimMargins, bottom: Number(e.target.value) })}
                                  className="w-full text-xs p-1.5 rounded border border-border bg-background"
                                />
                              </div>
                              <div>
                                <label className="text-[10px] font-semibold text-muted block mb-1">Left Margin</label>
                                <input
                                  type="number"
                                  value={trimMargins.left}
                                  onChange={(e) => setTrimMargins({ ...trimMargins, left: Number(e.target.value) })}
                                  className="w-full text-xs p-1.5 rounded border border-border bg-background"
                                />
                              </div>
                            </div>
                          )}

                          <label className="flex items-center gap-2 mt-4 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={standardizeSize}
                              onChange={(e) => setStandardizeSize(e.target.checked)}
                              className="rounded border-border text-primary focus:ring-primary w-4 h-4"
                            />
                            <div>
                              <p className="text-xs font-semibold text-text m-0">Standardize Size</p>
                              <p className="text-[10px] text-muted m-0">Ensures all pages end up the same dimension.</p>
                            </div>
                          </label>

                          <label className="flex items-center gap-2 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={removeMarks}
                              onChange={(e) => setRemoveMarks(e.target.checked)}
                              className="rounded border-border text-primary focus:ring-primary w-4 h-4"
                            />
                            <div>
                              <p className="text-xs font-semibold text-text m-0">Remove Marks outside bounds</p>
                              <p className="text-[10px] text-muted m-0">Sanitizes crop box edge artifacts.</p>
                            </div>
                          </label>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Step 3: Check Fonts */}
              <div className={`border border-border rounded-xl overflow-hidden bg-background transition-colors ${activeStep === 3 ? 'ring-1 ring-primary border-primary/50' : ''}`}>
                <button
                  onClick={() => {
                    if (PDF_AVAILABLE_STATUSES.includes(selectedProject.status)) {
                      setActiveStep(activeStep === 3 ? 0 : 3);
                    }
                  }}
                  disabled={!PDF_AVAILABLE_STATUSES.includes(selectedProject.status)}
                  className="w-full flex items-center justify-between p-4 bg-muted/5 hover:bg-muted/10 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold ${(fontsStatus && fontsStatus.all_embedded) || stepDone(['Fonts Checked', 'Security Checked', 'Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'])
                      ? 'bg-emerald-500/20 text-emerald-600'
                      : fontsStatus && !fontsStatus.all_embedded
                        ? 'bg-amber-500/20 text-amber-600'
                        : activeStep === 3 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                      }`}>
                      {fontsStatus ? (
                        fontsStatus.all_embedded ? <CheckCircle2 size={14} /> : <XCircle size={14} />
                      ) : stepDone(['Fonts Checked', 'Security Checked', 'Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? (
                        <CheckCircle2 size={14} />
                      ) : '3'}
                    </div>
                    <h2 className="text-sm font-bold text-text m-0">Check Fonts</h2>
                    {stepSkipped('Fonts Checked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                  </div>
                  {activeStep === 3 ? <ChevronUp size={18} className="text-muted" /> : <ChevronDown size={18} className="text-muted" />}
                </button>

                {activeStep === 3 && (
                  <div className="p-4 border-t border-border flex flex-col gap-4">
                    <div className="flex items-start justify-between shrink-0 gap-3">
                      <p className="text-[11px] text-muted m-0">
                        Check if all fonts in the current PDF are fully embedded.
                      </p>
                      <Button
                        onClick={handleCheckFonts}
                        disabled={checkingFonts}
                        leftIcon={checkingFonts ? <RefreshCw size={14} className="animate-spin" /> : <FileText size={14} />}
                        className="text-xs font-semibold h-8 px-4 shrink-0"
                      >
                        {checkingFonts ? 'Checking...' : 'Check Fonts'}
                      </Button>
                    </div>

                    {fontsStatus && (
                      <div className={`p-4 rounded-lg border ${fontsStatus.all_embedded ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600' : 'bg-amber-500/10 border-amber-500/20 text-amber-700'}`}>
                        <div className="flex items-center gap-2 mb-2">
                          {fontsStatus.all_embedded ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
                          <h4 className="font-bold text-sm m-0">
                            {fontsStatus.all_embedded ? 'All Fonts Embedded' : 'Missing Embedded Fonts'}
                          </h4>
                        </div>
                        <p className="text-xs m-0 mb-3 opacity-90">
                          Total Fonts Detected: {fontsStatus.total_fonts}
                        </p>

                        {!fontsStatus.all_embedded && fontsStatus.missing_fonts.length > 0 && (
                          <div className="bg-background/50 p-3 rounded border border-amber-500/20">
                            <div className="flex items-center justify-between mb-2">
                              <h5 className="text-[10px] uppercase tracking-wider font-bold m-0">Unembedded Fonts</h5>
                              <Button
                                onClick={handleFixFonts}
                                disabled={fixingFonts || checkingFonts}
                                leftIcon={fixingFonts ? <RefreshCw size={12} className="animate-spin" /> : <Play size={12} />}
                                className="text-[11px] font-semibold h-7 px-3 bg-amber-600 hover:bg-amber-700 text-white border-none"
                              >
                                {fixingFonts ? 'Embedding Fonts...' : 'Fix & Embed Fonts'}
                              </Button>
                            </div>
                            <ul className="list-disc pl-4 text-xs space-y-1">
                              {fontsStatus.missing_fonts.map((f: string, i: number) => (
                                <li key={i}>{f}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Step 4: Check Security */}
              <div className={`border border-border rounded-xl overflow-hidden bg-background transition-colors ${activeStep === 4 ? 'ring-1 ring-primary border-primary/50' : ''}`}>
                <button
                  onClick={() => {
                    if (PDF_AVAILABLE_STATUSES.includes(selectedProject.status)) {
                      setActiveStep(activeStep === 4 ? 0 : 4);
                    }
                  }}
                  disabled={!PDF_AVAILABLE_STATUSES.includes(selectedProject.status)}
                  className="w-full flex items-center justify-between p-4 bg-muted/5 hover:bg-muted/10 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold ${(securityStatus && securityStatus.is_free_of_protection) || stepDone(['Security Checked', 'Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'])
                      ? 'bg-emerald-500/20 text-emerald-600'
                      : securityStatus && !securityStatus.is_free_of_protection
                        ? 'bg-amber-500/20 text-amber-600'
                        : activeStep === 4 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                      }`}>
                      {securityStatus ? (
                        securityStatus.is_free_of_protection ? <CheckCircle2 size={14} /> : <XCircle size={14} />
                      ) : stepDone(['Security Checked', 'Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? (
                        <CheckCircle2 size={14} />
                      ) : '4'}
                    </div>
                    <h2 className="text-sm font-bold text-text m-0">Check Security</h2>
                    {stepSkipped('Security Checked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                  </div>
                  {activeStep === 4 ? <ChevronUp size={18} className="text-muted" /> : <ChevronDown size={18} className="text-muted" />}
                </button>

                {activeStep === 4 && (
                  <div className="p-4 border-t border-border flex flex-col gap-4">
                    <div className="flex items-start justify-between shrink-0 gap-3">
                      <p className="text-[11px] text-muted m-0">
                        Check if the current PDF is free of password protection and encryption.
                      </p>
                      <Button
                        onClick={handleCheckSecurity}
                        disabled={checkingSecurity}
                        leftIcon={checkingSecurity ? <RefreshCw size={14} className="animate-spin" /> : <ShieldAlert size={14} />}
                        className="text-xs font-semibold h-8 px-4 shrink-0"
                      >
                        {checkingSecurity ? 'Checking...' : 'Check Security'}
                      </Button>
                    </div>

                    {securityStatus && (
                      <div className={`p-4 rounded-lg border ${securityStatus.is_free_of_protection ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600' : 'bg-amber-500/10 border-amber-500/20 text-amber-700'}`}>
                        <div className="flex items-center gap-2 mb-2">
                          {securityStatus.is_free_of_protection ? <Unlock size={16} /> : <Lock size={16} />}
                          <h4 className="font-bold text-sm m-0">
                            {securityStatus.is_free_of_protection ? 'Free of Password Protection' : 'Security Protection Detected!'}
                          </h4>
                        </div>

                        {!securityStatus.is_free_of_protection && (
                          <div className="bg-background/50 p-3 rounded border border-amber-500/20 mt-3">
                            <ul className="list-disc pl-4 text-xs space-y-1">
                              {securityStatus.needs_pass && <li>Needs Password to open.</li>}
                              {securityStatus.is_encrypted && <li>File is Encrypted.</li>}
                              {securityStatus.error && <li className="text-red-500">{securityStatus.error}</li>}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Step 5: Generate Bookmarks */}
              <div className={`border border-border rounded-xl overflow-hidden bg-background transition-colors ${activeStep === 5 ? 'ring-1 ring-primary border-primary/50' : ''}`}>
                <button
                  onClick={() => {
                    if (PDF_AVAILABLE_STATUSES.includes(selectedProject.status)) {
                      setActiveStep(activeStep === 5 ? 0 : 5);
                    }
                  }}
                  disabled={!PDF_AVAILABLE_STATUSES.includes(selectedProject.status)}
                  className="w-full flex items-center justify-between p-4 bg-muted/5 hover:bg-muted/10 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold ${(!stepTracking() && bookmarksStatus && bookmarksStatus.success) || stepDone(['Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'])
                      ? 'bg-emerald-500/20 text-emerald-600'
                      : activeStep === 5 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                      }`}>
                      {bookmarksStatus && !stepTracking() ? (
                        bookmarksStatus.success ? <CheckCircle2 size={14} /> : <XCircle size={14} />
                      ) : stepDone(['Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? (
                        <CheckCircle2 size={14} />
                      ) : '5'}
                    </div>
                    <h2 className="text-sm font-bold text-text m-0">Generate Bookmarks</h2>
                    {stepSkipped('Bookmarked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                  </div>
                  {activeStep === 5 ? <ChevronUp size={18} className="text-muted" /> : <ChevronDown size={18} className="text-muted" />}
                </button>

                {activeStep === 5 && (
                  <div className="p-4 border-t border-border flex flex-col gap-4">
                    {/* If existing bookmarks detected in PDF, present the choice */}
                    {existingBookmarksInfo && existingBookmarksInfo.has_existing_bookmarks && (
                      <div className="p-3 rounded-xl border border-primary/20 bg-primary/5 flex flex-col gap-2.5">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <Bookmark size={15} className="text-primary" />
                            <span className="text-xs font-semibold text-text">
                              Existing Bookmarks Detected
                            </span>
                          </div>
                          <span className="text-[10px] font-bold bg-primary/15 text-primary px-2 py-0.5 rounded-full">
                            {existingBookmarksInfo.count} items
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            onClick={handleAcceptExistingBookmarks}
                            disabled={acceptingExistingBookmarks || generatingBookmarks}
                            leftIcon={acceptingExistingBookmarks ? <RefreshCw size={12} className="animate-spin" /> : <CheckCircle2 size={12} />}
                            className="text-xs font-medium h-7 px-3 bg-emerald-600 hover:bg-emerald-700 text-white shadow-sm"
                          >
                            {acceptingExistingBookmarks ? 'Saving...' : 'Set as Default'}
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={handleGenerateBookmarks}
                            disabled={generatingBookmarks || acceptingExistingBookmarks}
                            leftIcon={generatingBookmarks ? <RefreshCw size={12} className="animate-spin" /> : <RefreshCw size={12} />}
                            className="text-xs font-medium h-7 px-3"
                          >
                            {generatingBookmarks ? 'Generating...' : 'Scan & Re-generate'}
                          </Button>
                        </div>
                      </div>
                    )}

                    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 shrink-0">
                      <label className="flex items-center gap-2 cursor-pointer text-xs font-medium text-text whitespace-nowrap">
                        <input
                          type="checkbox"
                          checked={includeSubheadings}
                          onChange={(e) => setIncludeSubheadings(e.target.checked)}
                          className="rounded border-border bg-background focus:ring-primary accent-primary w-3.5 h-3.5"
                        />
                        Include TOC Sub-entries
                      </label>
                      <label className="flex items-center gap-2 text-xs font-medium text-text w-full" title="Also bookmark headings printed inside each chapter (not listed in the Contents)">
                        Levels
                        <select
                          value={headingDepth}
                          onChange={(e) => setHeadingDepth(Number(e.target.value))}
                          className="h-7 flex-1 min-w-0 rounded border border-border bg-background px-1 text-xs focus:ring-primary"
                        >
                          <option value={0}>TOC only</option>
                          <option value={2}>TOC + chapter headings (Level 2)</option>
                          <option value={3}>TOC + chapter headings (Level 2 &amp; 3)</option>
                        </select>
                      </label>
                      {(
                        <Button
                          onClick={handleGenerateBookmarks}
                          disabled={generatingBookmarks}
                          leftIcon={generatingBookmarks ? <RefreshCw size={14} className="animate-spin" /> : <FileText size={14} />}
                          className="text-xs font-semibold h-8 px-4 w-full"
                        >
                          {generatingBookmarks ? 'Generating...' : (bookmarksStatus?.success || ['Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'].includes(selectedProject.status) ? 'Re-generate' : 'Generate')}
                        </Button>
                      )}
                    </div>

                    {bookmarksStatus && (
                      <div className={`p-4 rounded-lg border ${bookmarksStatus.success ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600' : 'bg-amber-500/10 border-amber-500/20 text-amber-700'}`}>
                        <div className="flex items-center gap-2 mb-2">
                          {bookmarksStatus.success ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
                          <h4 className="font-bold text-sm m-0">
                            {bookmarksStatus.success ? 'Bookmarks Generated' : 'Error Generating Bookmarks'}
                          </h4>
                        </div>

                        {bookmarksStatus.success ? (
                          <div className="bg-background/50 p-3 rounded border border-emerald-500/20 mt-3 flex items-center gap-4 text-xs font-medium">
                            <div className="flex flex-col gap-1">
                              <span className="text-muted-foreground">TOC Detected</span>
                              <span className="text-text">{bookmarksStatus.toc_entries_detected} entries</span>
                            </div>
                            <div className="flex flex-col gap-1">
                              <span className="text-muted-foreground">Bookmarks Created</span>
                              <span className="text-text">{bookmarksStatus.bookmarks_generated} items</span>
                            </div>
                            {typeof bookmarksStatus.chapter_headings_added === 'number' && (bookmarksStatus.heading_depth ?? 0) >= 2 && (
                              <div className="flex flex-col gap-1">
                                <span className="text-muted-foreground">Chapter Headings</span>
                                <span className="text-text">{bookmarksStatus.chapter_headings_added} added</span>
                              </div>
                            )}
                          </div>
                        ) : (
                          <div className="bg-background/50 p-3 rounded border border-amber-500/20 mt-3 text-xs text-red-500">
                            {bookmarksStatus.error || "Unknown error"}
                          </div>
                        )}
                      </div>
                    )}

                    {(['Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'].includes(selectedProject.status) || bookmarksStatus?.success || existingBookmarksInfo?.has_existing_bookmarks) && (
                      <div className="mt-3 flex items-center justify-between border-t border-border/60 pt-3">
                        <div className="flex items-center gap-1.5 text-[11px] text-muted">
                          <span className="flex items-center gap-1 font-mono text-[10px] bg-muted/30 px-1.5 py-0.5 rounded border border-border/60">
                            <kbd className="font-semibold text-text">Ctrl</kbd>+<kbd className="font-semibold text-text">B</kbd>
                          </span>
                          <span className="text-[10px] text-muted/60">/</span>
                          <span className="flex items-center gap-0.5 font-mono text-[10px] bg-muted/30 px-1.5 py-0.5 rounded border border-border/60">
                            <kbd className="font-semibold text-text">⌘B</kbd>
                          </span>
                          <span className="text-[11px] text-muted ml-0.5">Quick add</span>
                        </div>
                        <Button
                          variant={showEditBookmarksModal ? "primary" : "secondary"}
                          size="sm"
                          onClick={() => {
                            if (showEditBookmarksModal) {
                              setShowEditBookmarksModal(false);
                            } else {
                              handleOpenEditBookmarks();
                            }
                          }}
                          leftIcon={<Edit size={13} />}
                          className="text-xs h-7 px-2.5 font-medium"
                        >
                          {showEditBookmarksModal ? 'Editing Bookmarks' : 'Edit Bookmarks'}
                        </Button>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Step 6: Generate TOC Links */}
              <div className={`border border-border rounded-xl overflow-hidden bg-background transition-colors ${activeStep === 6 ? 'ring-1 ring-primary border-primary/50' : ''}`}>
                <button
                  onClick={() => {
                    if (['Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'].includes(selectedProject.status) || bookmarksStatus?.success) setActiveStep(activeStep === 6 ? 0 : 6);
                  }}
                  disabled={!['Bookmarked', 'TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'].includes(selectedProject.status) && !bookmarksStatus?.success}
                  className="w-full flex items-center justify-between p-4 bg-muted/5 hover:bg-muted/10 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold ${linksStatus && linksStatus.success || stepDone(['TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked'])
                      ? 'bg-emerald-500/20 text-emerald-600'
                      : activeStep === 6 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                      }`}>
                      {linksStatus ? (
                        <CheckCircle2 size={14} className="text-emerald-500" />
                      ) : stepDone(['TOC Linked', 'URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? (
                        <CheckCircle2 size={14} className="text-emerald-500" />
                      ) : (
                        "6"
                      )}
                    </div>
                    <h3 className={`font-bold m-0 text-left ${activeStep === 6 ? 'text-primary' : 'text-text'}`}>
                      Generate TOC Links
                    </h3>
                    {stepSkipped('TOC Linked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                  </div>
                  {activeStep === 6 ? <ChevronUp size={20} className="text-muted" /> : <ChevronDown size={20} className="text-muted" />}
                </button>

                {activeStep === 6 && (
                  <div className="p-4 border-t border-border space-y-4">
                    <p className="text-sm text-muted">
                      Automatically create clickable links in the PDF from the Table of Contents to the corresponding chapters.
                    </p>

                    {/* Preservation toggle: Keep existing vs Rebuild all */}
                    <div className="space-y-2 p-3 bg-muted/10 rounded-lg border border-border/50">
                      <label className="text-xs font-bold text-muted uppercase tracking-wider block">Linking Mode</label>
                      <div className="flex flex-col gap-2">
                        <label className="flex items-center gap-2 text-xs cursor-pointer">
                          <input
                            type="radio"
                            name="preserve_mode"
                            checked={preserveExistingLinks}
                            onChange={() => setPreserveExistingLinks(true)}
                            className="text-primary accent-primary"
                          />
                          <div>
                            <span className={preserveExistingLinks ? 'font-semibold text-text block' : 'text-text block'}>
                              Keep Existing Links &amp; Link Remaining Entries (Recommended)
                            </span>
                            <span className="text-[11px] text-muted block">
                              Preserves all existing valid links already in the PDF and only creates links for unlinked entries.
                            </span>
                          </div>
                        </label>
                        <label className="flex items-center gap-2 text-xs cursor-pointer">
                          <input
                            type="radio"
                            name="preserve_mode"
                            checked={!preserveExistingLinks}
                            onChange={() => setPreserveExistingLinks(false)}
                            className="text-primary accent-primary"
                          />
                          <div>
                            <span className={!preserveExistingLinks ? 'font-semibold text-text block' : 'text-text block'}>
                              Recreate All Links from Scratch
                            </span>
                            <span className="text-[11px] text-muted block">
                              Replaces all internal TOC links with a freshly generated set.
                            </span>
                          </div>
                        </label>
                      </div>
                    </div>

                    <div className="space-y-2">
                      <label className="text-xs font-bold text-muted uppercase tracking-wider block">Link Type for Remaining Entries</label>

                      <div className="flex flex-col gap-2">
                        <label className="flex items-center gap-2 text-sm cursor-pointer hover:bg-muted/10 p-2 rounded transition-colors">
                          <input type="radio" name="link_type" value="none" checked={linkType === 'none'} onChange={() => { setLinkType('none'); handleAnalyzeLinks('none'); }} className="text-primary accent-primary" />
                          <span className={linkType === 'none' ? 'font-medium' : ''}>No Links</span>
                        </label>
                        <label className="flex items-center gap-2 text-sm cursor-pointer hover:bg-muted/10 p-2 rounded transition-colors">
                          <input type="radio" name="link_type" value="one_way" checked={linkType === 'one_way'} onChange={() => { setLinkType('two_way'); handleAnalyzeLinks('one_way'); }} className="text-primary accent-primary" />
                          <div>
                            <span className={linkType === 'one_way' ? 'font-medium block' : 'block'}>One-Way Links</span>
                            <span className="text-xs text-muted block">Table of Contents entries link to the respective chapters.</span>
                          </div>
                        </label>
                        <label className="flex items-center gap-2 text-sm cursor-pointer hover:bg-muted/10 p-2 rounded transition-colors">
                          <input type="radio" name="link_type" value="two_way" checked={linkType === 'two_way'} onChange={() => { setLinkType('two_way'); handleAnalyzeLinks('two_way'); }} className="text-primary accent-primary" />
                          <div>
                            <span className={linkType === 'two_way' ? 'font-medium block' : 'block'}>Two-Way Links</span>
                            <span className="text-xs text-muted block">TOC links to chapters AND chapter titles link back to the TOC.</span>
                          </div>
                        </label>
                      </div>
                    </div>

                    {linksAnalysisStatus && linksAnalysisStatus.success && (
                      <div className="p-3 bg-blue-500/10 border border-blue-500/20 text-blue-700 rounded text-sm mt-3 mb-2 space-y-1">
                        <p className="font-bold">Analysis Report:</p>
                        <ul className="list-disc pl-5">
                          <li>One-Way Links to create: {linksAnalysisStatus.one_way_links}</li>
                          {linkType === 'two_way' && <li>Two-Way (Back) Links to create: {linksAnalysisStatus.two_way_links}</li>}
                          <li className="font-medium">Total Links: {linksAnalysisStatus.total_links}</li>
                        </ul>

                        {linksAnalysisStatus.details && linksAnalysisStatus.details.length > 0 && (
                          <div className="mt-3 pt-3 border-t border-blue-500/20 max-h-48 overflow-y-auto">
                            <table className="w-full text-xs text-left">
                              <thead className="sticky top-0 bg-blue-50/90 text-blue-800">
                                <tr>
                                  <th className="pb-1">Title</th>
                                  <th className="pb-1 w-16">Type</th>
                                  <th className="pb-1 w-12 text-center">From</th>
                                  <th className="pb-1 w-12 text-center">To</th>
                                  <th className="pb-1 w-16 text-center">Status</th>
                                </tr>
                              </thead>
                              <tbody>
                                {linksAnalysisStatus.details.map((link: any, i: number) => (
                                  <tr key={i} className="border-b border-blue-500/10 last:border-0">
                                    <td className="py-1 truncate max-w-[150px] pr-2" title={link.title}>{link.title}</td>
                                    <td className="py-1">{link.type === 'one_way' ? 'TOC→Ch' : 'Ch→TOC'}</td>
                                    <td className="py-1 text-center">
                                      <button
                                        type="button"
                                        onClick={() => link.source_page && setPreviewPage(link.source_page)}
                                        className="hover:underline hover:text-primary cursor-pointer font-medium"
                                        title="Go to TOC page in preview"
                                      >
                                        {link.source_label || link.source_page || '-'}
                                      </button>
                                    </td>
                                    <td className="py-1 text-center">
                                      <button
                                        type="button"
                                        onClick={() => link.target_page && setPreviewPage(link.target_page)}
                                        className="hover:underline hover:text-emerald-700 cursor-pointer font-semibold"
                                        title="Go to target chapter page in preview"
                                      >
                                        {link.target_label || link.target_page || '-'}
                                      </button>
                                    </td>
                                    <td className="py-1 text-center">
                                      {link.is_linked ? (
                                        <span className="text-emerald-600 font-bold" title="Already linked">✓</span>
                                      ) : (
                                        <button
                                          onClick={() => handleManualLink(link, i)}
                                          className="text-xs px-2 py-0.5 bg-blue-500 text-white rounded hover:bg-blue-600 transition-colors"
                                          title="Fix / Link manually"
                                        >
                                          Link
                                        </button>
                                      )}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>
                    )}

                    <div className="flex gap-3 mt-4">
                      <Button
                        onClick={async () => {
                          await handleApplyLinks();
                          setActiveStep(6);
                          if (selectedProject) {
                            setValidatingToc(true);
                            try {
                              const res = await validateTocLinks(selectedProject.id);
                              setTocValidation(res);
                            } catch {
                              // ignore
                            } finally {
                              setValidatingToc(false);
                            }
                          }
                        }}
                        disabled={generatingLinks || analyzingLinks || validatingToc || linkType === 'none'}
                        leftIcon={generatingLinks || analyzingLinks || validatingToc ? <RefreshCw size={16} className="animate-spin" /> : <Play size={16} />}
                        className="flex-1"
                      >
                        {generatingLinks || analyzingLinks ? 'Analyzing & Fixing...' : validatingToc ? 'Validating...' : 'Analyze, Fix & Validate'}
                      </Button>
                    </div>

                    {tocValidation && (
                      <div className="mt-4 p-3 rounded-lg border border-border bg-surface-2 space-y-2.5 text-xs">
                        <div className="flex items-center justify-between flex-wrap gap-2">
                          <div className="font-semibold text-foreground">
                            TOC Link Validation ({tocValidation.valid_two_way}/{tocValidation.total_entries} Two-Way Valid)
                          </div>
                          <div className="flex items-center gap-2">
                            <label className="flex items-center gap-1.5 cursor-pointer text-muted-foreground">
                              <input
                                type="checkbox"
                                checked={tocValidationOnlyIssues}
                                onChange={(e) => setTocValidationOnlyIssues(e.target.checked)}
                                className="accent-primary"
                              />
                              Show issues only
                            </label>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={validatingToc}
                              onClick={async () => {
                                if (!selectedProject) return;
                                setValidatingToc(true);
                                try {
                                  const res = await validateTocLinks(selectedProject.id);
                                  setTocValidation(res);
                                } catch (err: any) {
                                  toast.error(err?.response?.data?.detail || 'Failed to refresh TOC validation');
                                } finally {
                                  setValidatingToc(false);
                                }
                              }}
                            >
                              {validatingToc ? 'Refreshing...' : 'Refresh'}
                            </Button>
                          </div>
                        </div>
                        <div className="flex flex-wrap gap-3 text-[11px]">
                          <span className="text-emerald-600 font-medium">✓ Valid: {tocValidation.valid_two_way}</span>
                          <span className="text-amber-600 font-medium">⚠ Missing Back-Link: {tocValidation.missing_back_link}</span>
                          <span className="text-red-600 font-medium">✗ Missing Forward: {tocValidation.missing_forward}</span>
                          {tocValidation.wrong_target > 0 && (
                            <span className="text-red-600 font-medium">✗ Wrong Target: {tocValidation.wrong_target}</span>
                          )}
                        </div>
                        <div className="max-h-48 overflow-y-auto border border-border rounded bg-background">
                          <table className="w-full text-left border-collapse text-[11px]">
                            <thead className="sticky top-0 bg-surface-2 border-b border-border text-muted-foreground">
                              <tr>
                                <th className="py-1.5 px-2">Title</th>
                                <th className="py-1.5 px-2">TOC</th>
                                <th className="py-1.5 px-2">Target</th>
                                <th className="py-1.5 px-2">Status</th>
                              </tr>
                            </thead>
                            <tbody>
                              {tocValidation.entries
                                .filter((e) => !tocValidationOnlyIssues || e.status !== 'valid')
                                .map((e, idx) => (
                                  <tr key={idx} className="border-b border-border/50 last:border-0">
                                    <td className="py-1 px-2 truncate max-w-[160px]" title={e.title}>{e.title}</td>
                                    <td className="py-1 px-2">
                                      {e.toc_label || e.toc_page}
                                    </td>
                                    <td className="py-1 px-2">
                                      {e.target_label || e.target_page}
                                    </td>
                                    <td className="py-1 px-2 font-medium">
                                      {e.status === 'valid' && <span className="text-emerald-600">✓ Valid</span>}
                                      {e.status === 'missing_back_link' && <span className="text-amber-600">✗ Missing Back-Link</span>}
                                      {e.status === 'missing_forward' && <span className="text-red-600">✗ Missing Forward</span>}
                                      {e.status === 'wrong_target' && <span className="text-red-600">✗ Wrong Target</span>}
                                    </td>
                                  </tr>
                                ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}

                    {linksStatus && linksStatus.error && (
                      <div className="p-3 bg-red-500/10 border border-red-500/20 text-red-600 rounded text-sm mt-3">
                        {linksStatus.error}
                      </div>
                    )}
                    {linksAnalysisStatus && linksAnalysisStatus.error && (
                      <div className="p-3 bg-red-500/10 border border-red-500/20 text-red-600 rounded text-sm mt-3">
                        {linksAnalysisStatus.error}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Step 7: URL Hyperlinking */}
              <div className="border border-border/40 rounded-xl overflow-hidden">
                <button
                  className="w-full flex items-center justify-between p-4 hover:bg-muted/20 transition-colors"
                  onClick={() => setActiveStep(activeStep === 7 ? 0 : 7)}
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold ${stepDone(['URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? 'bg-emerald-500/20 text-emerald-600' : 'bg-primary/10 text-primary'}`}>
                      {stepDone(['URL Linked', 'Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? <CheckCircle2 size={14} /> : '7'}
                    </div>
                    <span className="font-medium text-sm">URL Hyperlinking</span>
                    {stepSkipped('URL Linked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                    {urlLinksAnalysis && (
                      <span className="text-xs bg-amber-500/10 text-amber-600 px-2 py-0.5 rounded-full">
                        {urlLinksAnalysis.total_urls} URLs · {urlLinksAnalysis.not_linked} unlinked
                      </span>
                    )}
                  </div>
                  <ChevronDown size={16} className={`transition-transform ${activeStep === 7 ? 'rotate-180' : ''}`} />
                </button>

                {activeStep === 7 && (
                  <div className="p-3 border-t border-border/30 space-y-3">
                    {!urlLinksAnalysis && (
                      <p className="text-xs text-muted">
                        Click &quot;Analyze URLs&quot; to scan and detect hyperlinks in the document.
                      </p>
                    )}

                    {/* Link Health Summary + Filter Tabs & Search Bar & URL Card List */}
                    {urlLinksAnalysis?.details?.length > 0 && (() => {
                      const isUrlWorking = (d: UrlLinkDetail) => Boolean(d.http_ok) || ['Valid', 'Redirected'].includes(d.validation_status || '');
                      const isUrlBroken = (d: UrlLinkDetail) => ['Broken', 'Invalid', 'Timeout', 'SSL Error', 'Unreachable'].includes(d.validation_status || '');
                      const isUrlRestricted = (d: UrlLinkDetail) => !isUrlWorking(d) && !isUrlBroken(d) && (d.validation_status === 'Restricted' || d.http_status === 403);
                      const workingCount = urlLinksAnalysis.details.filter(isUrlWorking).length;
                      const brokenCount = urlLinksAnalysis.details.filter(isUrlBroken).length;
                      const restrictedCount = urlLinksAnalysis.details.filter(isUrlRestricted).length;
                      const unlinkedCount = urlLinksAnalysis.details.filter((d: UrlLinkDetail) => !d.is_linked).length;
                      const multilineCount = urlLinksAnalysis.details.filter((d: UrlLinkDetail) => d.is_multiline).length;
                      const mismatchCount = urlLinksAnalysis.details.filter((d: UrlLinkDetail) => d.issue_type === 'destination_mismatch').length;

                      return (
                        <div className="space-y-2.5">
                          {/* Link Health Summary Cards */}
                          <div className="grid grid-cols-3 gap-1.5">
                            <button
                              type="button"
                              onClick={() => setUrlFilterTab(urlFilterTab === 'valid' ? 'all' : 'valid')}
                              className={`p-2 rounded-lg border text-left transition-all cursor-pointer ${urlFilterTab === 'valid'
                                  ? 'bg-emerald-600 text-white border-emerald-600 shadow-sm'
                                  : 'bg-emerald-500/10 border-emerald-500/25 hover:bg-emerald-500/15'
                                }`}
                            >
                              <div className={`text-[10px] font-semibold flex items-center gap-1 ${urlFilterTab === 'valid' ? 'text-emerald-50' : 'text-emerald-700 dark:text-emerald-400'}`}>
                                <CheckCircle2 size={11} /> Working
                              </div>
                              <div className={`text-sm font-bold mt-0.5 ${urlFilterTab === 'valid' ? 'text-white' : 'text-emerald-800 dark:text-emerald-300'}`}>
                                {workingCount}
                              </div>
                            </button>

                            <button
                              type="button"
                              onClick={() => setUrlFilterTab(urlFilterTab === 'broken' ? 'all' : 'broken')}
                              className={`p-2 rounded-lg border text-left transition-all cursor-pointer ${urlFilterTab === 'broken'
                                  ? 'bg-red-600 text-white border-red-600 shadow-sm'
                                  : 'bg-red-500/10 border-red-500/25 hover:bg-red-500/15'
                                }`}
                            >
                              <div className={`text-[10px] font-semibold flex items-center gap-1 ${urlFilterTab === 'broken' ? 'text-red-50' : 'text-red-700 dark:text-red-400'}`}>
                                <XCircle size={11} /> Not Working
                              </div>
                              <div className={`text-sm font-bold mt-0.5 ${urlFilterTab === 'broken' ? 'text-white' : 'text-red-800 dark:text-red-300'}`}>
                                {brokenCount}
                              </div>
                            </button>

                            <button
                              type="button"
                              onClick={() => setUrlFilterTab(urlFilterTab === 'restricted' ? 'all' : 'restricted')}
                              className={`p-2 rounded-lg border text-left transition-all cursor-pointer ${urlFilterTab === 'restricted'
                                  ? 'bg-amber-600 text-white border-amber-600 shadow-sm'
                                  : 'bg-amber-500/10 border-amber-500/25 hover:bg-amber-500/15'
                                }`}
                            >
                              <div className={`text-[10px] font-semibold flex items-center gap-1 ${urlFilterTab === 'restricted' ? 'text-amber-50' : 'text-amber-700 dark:text-amber-400'}`}>
                                <AlertTriangle size={11} /> Restricted
                              </div>
                              <div className={`text-sm font-bold mt-0.5 ${urlFilterTab === 'restricted' ? 'text-white' : 'text-amber-800 dark:text-amber-300'}`}>
                                {restrictedCount}
                              </div>
                            </button>
                          </div>

                          {/* Filter Tabs (wrapped cleanly so all pills are visible) */}
                          <div className="flex items-center flex-wrap gap-1 text-[11px]">
                            <button
                              type="button"
                              onClick={() => setUrlFilterTab('all')}
                              className={`px-2 py-0.5 rounded-md font-medium whitespace-nowrap transition-colors ${urlFilterTab === 'all' ? 'bg-primary text-white' : 'bg-muted/15 text-muted hover:bg-muted/25'}`}
                            >
                              All ({urlLinksAnalysis.details.length})
                            </button>
                            <button
                              type="button"
                              onClick={() => setUrlFilterTab('unlinked')}
                              className={`px-2 py-0.5 rounded-md font-medium whitespace-nowrap transition-colors ${urlFilterTab === 'unlinked' ? 'bg-amber-600 text-white' : 'bg-amber-500/10 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20'}`}
                            >
                              Needs Fix ({unlinkedCount})
                            </button>
                            <button
                              type="button"
                              onClick={() => setUrlFilterTab('multiline')}
                              className={`px-2 py-0.5 rounded-md font-medium whitespace-nowrap transition-colors ${urlFilterTab === 'multiline' ? 'bg-purple-600 text-white' : 'bg-purple-500/10 text-purple-700 dark:text-purple-400 hover:bg-purple-500/20'}`}
                            >
                              Multi-line ({multilineCount})
                            </button>
                            {mismatchCount > 0 && (
                              <button
                                type="button"
                                onClick={() => setUrlFilterTab('mismatch')}
                                className={`px-2 py-0.5 rounded-md font-medium whitespace-nowrap transition-colors ${urlFilterTab === 'mismatch' ? 'bg-orange-600 text-white' : 'bg-orange-500/10 text-orange-700 dark:text-orange-400 hover:bg-orange-500/20'}`}
                              >
                                Mismatches ({mismatchCount})
                              </button>
                            )}
                          </div>

                          {/* Search Input */}
                          <div className="relative">
                            <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
                            <input
                              type="text"
                              value={urlSearchQuery}
                              onChange={(e) => setUrlSearchQuery(e.target.value)}
                              placeholder="Filter by URL, text, or page..."
                              className="w-full pl-8 pr-7 py-1 text-xs rounded-md border border-border/60 bg-surface text-text placeholder:text-muted focus:outline-none focus:ring-1 focus:ring-primary"
                            />
                            {urlSearchQuery && (
                              <button
                                type="button"
                                onClick={() => setUrlSearchQuery('')}
                                className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                              >
                                <X size={12} />
                              </button>
                            )}
                          </div>

                          {/* Interactive URL Cards List */}
                          <div className="max-h-96 overflow-y-auto space-y-2 pr-1">
                            {(() => {
                              const filteredList = urlLinksAnalysis.details.filter((item: UrlLinkDetail) => {
                                if (urlFilterTab === 'unlinked' && item.is_linked) return false;
                                if (urlFilterTab === 'multiline' && !item.is_multiline) return false;
                                if (urlFilterTab === 'broken' && !isUrlBroken(item)) return false;
                                if (urlFilterTab === 'restricted' && !isUrlRestricted(item)) return false;
                                if (urlFilterTab === 'mismatch' && item.issue_type !== 'destination_mismatch') return false;
                                if (urlFilterTab === 'valid' && !isUrlWorking(item)) return false;

                                if (urlSearchQuery.trim()) {
                                  const q = urlSearchQuery.toLowerCase();
                                  const matchesUrl = (item.reconstructed_url || item.url || '').toLowerCase().includes(q);
                                  const matchesText = (item.original_text || item.display_text || '').toLowerCase().includes(q);
                                  const matchesPage = String(item.page).includes(q);
                                  const matchesDest = (item.annotation_dest || '').toLowerCase().includes(q);
                                  if (!matchesUrl && !matchesText && !matchesPage && !matchesDest) return false;
                                }
                                return true;
                              });

                              if (filteredList.length === 0) {
                                return (
                                  <div className="text-center py-6 px-4 border border-dashed border-border/60 rounded-lg text-muted text-xs">
                                    No URLs match current filter or search query.
                                  </div>
                                );
                              }

                              return filteredList.map((item: UrlLinkDetail, i: number) => {
                                const originalIndex = urlLinksAnalysis.details.indexOf(item);
                                const isEditingThis = editingUrlIdx === originalIndex;
                                const isSelected = previewPage === item.page && highlightSearch === (item.display_text || item.original_text);
                                const healthAccent = isUrlBroken(item)
                                  ? 'border-l-4 border-l-red-500'
                                  : isUrlWorking(item)
                                    ? 'border-l-4 border-l-emerald-500'
                                    : isUrlRestricted(item)
                                      ? 'border-l-4 border-l-amber-500'
                                      : '';

                                return (
                                  <div
                                    key={i}
                                    className={`rounded-lg border transition-all text-xs overflow-hidden ${healthAccent} ${isSelected
                                        ? 'border-primary bg-primary/5 shadow-sm ring-1 ring-primary/20'
                                        : 'border-border/60 bg-surface hover:border-border hover:shadow-xs'
                                      }`}
                                  >
                                    {/* Card Header Bar */}
                                    <div className="px-2.5 py-1.5 bg-muted/20 border-b border-border/40 flex items-center justify-between gap-1.5">
                                      <div className="flex items-center gap-1.5 min-w-0">
                                        <button
                                          type="button"
                                          onClick={() => {
                                            triggerTemporaryHighlight(item.page, item.annotation_dest || item.reconstructed_url || item.display_text || item.original_text || item.url);
                                          }}
                                          className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-bold bg-primary/10 text-primary hover:bg-primary/20 transition-colors shrink-0"
                                          title="Click to jump to page in preview"
                                        >
                                          Page {(item as any).page_label || item.page}
                                        </button>
                                        {item.is_multiline && (
                                          <span className="inline-flex items-center px-1.5 py-0.2 rounded text-[9px] font-semibold bg-purple-500/10 text-purple-700 dark:text-purple-300 border border-purple-500/20 shrink-0" title={`Stitched from ${item.line_count || 2} lines`}>
                                            {item.line_count || 2}L
                                          </span>
                                        )}
                                        {item.is_edited && (
                                          <span className="inline-flex items-center px-1.5 py-0.2 rounded text-[9px] font-semibold bg-blue-500/10 text-blue-700 dark:text-blue-300 border border-blue-500/20 shrink-0">
                                            Edited
                                          </span>
                                        )}
                                      </div>

                                      <div className="flex items-center gap-1.5 shrink-0">
                                        {item.is_linked ? (
                                          <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-emerald-600 bg-emerald-500/10 px-1.5 py-0.5 rounded" title="Active hyperlink in PDF">
                                            <CheckCircle2 size={10} /> Linked
                                          </span>
                                        ) : (
                                          <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-amber-600 bg-amber-500/10 px-1.5 py-0.5 rounded" title="Plain-text URL, needs link annotation">
                                            <AlertCircle size={10} /> Needs link
                                          </span>
                                        )}
                                        {!isEditingThis && (
                                          <button
                                            type="button"
                                            onClick={(e) => {
                                              e.stopPropagation();
                                              setEditingUrlIdx(originalIndex);
                                              setEditingUrlValue(item.reconstructed_url || item.url || '');
                                            }}
                                            className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium text-muted hover:text-primary hover:bg-primary/10 border border-border/70 transition-colors"
                                            title="Edit target URL manually"
                                          >
                                            <Edit2 size={10} /> Edit
                                          </button>
                                        )}
                                      </div>
                                    </div>

                                    {/* Card Body */}
                                    <div className="p-2.5 space-y-1.5">
                                      {isEditingThis ? (
                                        <div className="space-y-1.5" onClick={(e) => e.stopPropagation()}>
                                          <label className="text-[10px] font-semibold text-text uppercase tracking-wider block">Target Web URL</label>
                                          <input
                                            type="text"
                                            value={editingUrlValue}
                                            onChange={(e) => setEditingUrlValue(e.target.value)}
                                            className="w-full text-xs font-mono px-2 py-1 border border-primary rounded bg-surface text-text focus:outline-none focus:ring-1 focus:ring-primary"
                                            placeholder="https://..."
                                            autoFocus
                                            onKeyDown={(e) => {
                                              if (e.key === 'Enter') handleSaveEditedUrl(originalIndex);
                                              if (e.key === 'Escape') setEditingUrlIdx(null);
                                            }}
                                          />
                                          <div className="flex items-center justify-between gap-2 pt-0.5">
                                            <span className="text-[10px] text-muted">Press Enter to save</span>
                                            <div className="flex items-center gap-1.5">
                                              <button
                                                type="button"
                                                onClick={() => setEditingUrlIdx(null)}
                                                className="px-2 py-0.5 text-[10px] rounded border border-border text-muted hover:bg-muted/20"
                                              >
                                                Cancel
                                              </button>
                                              <button
                                                type="button"
                                                onClick={() => handleSaveEditedUrl(originalIndex)}
                                                className="px-2.5 py-0.5 text-[10px] font-medium rounded bg-primary text-white hover:bg-primary/90 flex items-center gap-1"
                                              >
                                                <Check size={10} /> Save
                                              </button>
                                            </div>
                                          </div>
                                        </div>
                                      ) : (
                                        <div
                                          className="cursor-pointer space-y-1.5"
                                          onClick={() => {
                                            triggerTemporaryHighlight(item.page, item.annotation_dest || item.reconstructed_url || item.display_text || item.original_text || item.url);
                                          }}
                                        >
                                          {/* URL Target Link */}
                                          <div className="flex items-start justify-between gap-2 bg-primary/5 hover:bg-primary/10 rounded p-1.5 border border-primary/15 transition-colors">
                                            <div className="flex items-start gap-1.5 min-w-0 flex-1">
                                              <Globe size={13} className="text-primary shrink-0 mt-0.5" />
                                              <span
                                                className="font-mono text-xs text-primary font-medium break-all select-all"
                                                title={item.reconstructed_url || item.url}
                                              >
                                                {item.reconstructed_url || item.url}
                                              </span>
                                            </div>
                                            <a
                                              href={item.reconstructed_url || item.url}
                                              target="_blank"
                                              rel="noopener noreferrer"
                                              onClick={(e) => e.stopPropagation()}
                                              className="text-primary/70 hover:text-primary p-0.5 rounded transition-colors shrink-0"
                                              title="Open link in browser"
                                            >
                                              <ExternalLink size={12} />
                                            </a>
                                          </div>

                                          {/* Mismatch Warning */}
                                          {item.issue_type === 'destination_mismatch' && item.annotation_dest && (
                                            <div className="p-1.5 bg-amber-500/10 border border-amber-500/20 rounded text-[11px] text-amber-800 dark:text-amber-300 flex items-start gap-1.5">
                                              <AlertTriangle size={12} className="shrink-0 text-amber-600 mt-0.5" />
                                              <div className="min-w-0 flex-1">
                                                <span className="font-medium">Current PDF target:</span>
                                                <span className="font-mono text-[10px] block break-all text-amber-700 dark:text-amber-400 mt-0.5">
                                                  {item.annotation_dest}
                                                </span>
                                              </div>
                                            </div>
                                          )}

                                          {/* Details row: In-Text representation + HTTP status badge */}
                                          <div className="flex items-center justify-between gap-2 text-[10px] pt-0.5">
                                            <div className="flex items-center gap-1 min-w-0 text-muted">
                                              <span className="font-semibold shrink-0">Text:</span>
                                              <span className="truncate font-mono text-text/80" title={item.original_text || item.display_text}>
                                                {item.original_text || item.display_text}
                                              </span>
                                            </div>
                                            {item.validation_status && (
                                              <span className={`shrink-0 px-1.5 py-0.2 rounded font-semibold text-[9px] ${item.validation_status === 'Valid' ? 'bg-emerald-500/10 text-emerald-600 border border-emerald-500/20' :
                                                  item.validation_status === 'Broken' ? 'bg-red-500/10 text-red-600 border border-red-500/20' :
                                                    item.validation_status === 'Redirected' ? 'bg-blue-500/10 text-blue-600 border border-blue-500/20' :
                                                      'bg-muted/20 text-muted border border-border/50'
                                                }`}>
                                                {item.http_status ? `${item.http_status} ` : ''}{item.validation_status}
                                              </span>
                                            )}
                                          </div>
                                        </div>
                                      )}
                                    </div>
                                  </div>
                                );
                              });
                            })()}
                          </div>
                        </div>
                      );
                    })()}

                    {urlLinksAnalysis?.total_urls === 0 && (
                      <p className="text-sm text-muted text-center py-2">No plain-text URLs found in the PDF.</p>
                    )}

                    {/* Advanced Options Accordion */}
                    <div className="border border-border/40 rounded-lg overflow-hidden text-xs">
                      <button
                        type="button"
                        onClick={() => setShowUrlSettings(!showUrlSettings)}
                        className="w-full flex items-center justify-between p-2.5 bg-muted/10 text-muted hover:text-text transition-colors"
                      >
                        <span className="flex items-center gap-1.5 font-medium">
                          <SlidersHorizontal size={13} /> Link Options & Styling
                        </span>
                        <ChevronDown size={14} className={`transition-transform duration-200 ${showUrlSettings ? 'rotate-180' : ''}`} />
                      </button>
                      {showUrlSettings && (
                        <div className="p-3 bg-muted/5 space-y-2.5 border-t border-border/30">
                          {/* Multi-line URL Reconstruction Toggle */}
                          <div className="flex items-center justify-between">
                            <div>
                              <p className="font-medium text-text m-0">Reconstruct Multi-line Wrapped URLs</p>
                              <p className="text-[10px] text-muted m-0">
                                Stitch URLs broken across lines into clickable links.
                              </p>
                            </div>
                            <button
                              type="button"
                              onClick={() => setFixMultilineUrls(!fixMultilineUrls)}
                              className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${fixMultilineUrls ? 'bg-primary' : 'bg-muted/40'}`}
                              role="switch"
                              aria-checked={fixMultilineUrls}
                            >
                              <span
                                aria-hidden="true"
                                className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out ${fixMultilineUrls ? 'translate-x-4' : 'translate-x-0'}`}
                              />
                            </button>
                          </div>

                          {/* Add Missing Hyperlinks Toggle */}
                          <div className="flex items-center justify-between pt-2 border-t border-border/30">
                            <div>
                              <p className="font-medium text-text m-0">Add Missing Hyperlink Annotations</p>
                              <p className="text-[10px] text-muted m-0">
                                Convert plain web addresses into clickable PDF links.
                              </p>
                            </div>
                            <button
                              type="button"
                              onClick={() => setFixMissingUrls(!fixMissingUrls)}
                              className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${fixMissingUrls ? 'bg-primary' : 'bg-muted/40'}`}
                              role="switch"
                              aria-checked={fixMissingUrls}
                            >
                              <span
                                aria-hidden="true"
                                className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out ${fixMissingUrls ? 'translate-x-4' : 'translate-x-0'}`}
                              />
                            </button>
                          </div>

                          {/* Color URLs Toggle */}
                          <div className="flex items-center justify-between pt-2 border-t border-border/30">
                            <div>
                              <p className="font-medium text-text m-0">Publishing Blue Styling (#0563C1)</p>
                              <p className="text-[10px] text-muted m-0">
                                {colorUrls
                                  ? 'Color URL text publishing blue (#0563C1).'
                                  : 'Preserve original PDF font colors (no visual alteration).'}
                              </p>
                            </div>
                            <button
                              type="button"
                              onClick={() => setColorUrls(!colorUrls)}
                              className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${colorUrls ? 'bg-primary' : 'bg-muted/40'}`}
                              role="switch"
                              aria-checked={colorUrls}
                            >
                              <span
                                aria-hidden="true"
                                className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out ${colorUrls ? 'translate-x-4' : 'translate-x-0'}`}
                              />
                            </button>
                          </div>
                        </div>
                      )}
                    </div>

                    {/* Action Button */}
                    <div className="flex gap-2.5 pt-1">
                      <Button
                        onClick={async () => {
                          await handleApplyUrlLinks();
                          setActiveStep(7);
                          await handleValidateStage('url');
                        }}
                        disabled={applyingUrlLinks || analyzingUrlLinks || validatingStage === 'url'}
                        leftIcon={applyingUrlLinks || analyzingUrlLinks || validatingStage === 'url' ? <RefreshCw size={15} className="animate-spin" /> : <Play size={15} />}
                        className="flex-1 text-xs"
                      >
                        {applyingUrlLinks || analyzingUrlLinks ? 'Analyzing & Fixing...' : validatingStage === 'url' ? 'Validating...' : 'Analyze, Fix & Validate'}
                      </Button>
                    </div>
                    {renderStageValidation('url')}
                  </div>
                )}
              </div>

              {/* Step 8: Email Hyperlinking */}
              <div className="border border-border/40 rounded-xl overflow-hidden">
                <button
                  className="w-full flex items-center justify-between p-4 hover:bg-muted/20 transition-colors"
                  onClick={() => setActiveStep(activeStep === 8 ? 0 : 8)}
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold ${stepDone(['Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? 'bg-emerald-500/20 text-emerald-600' : 'bg-primary/10 text-primary'}`}>
                      {stepDone(['Email Linked', 'Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? <CheckCircle2 size={14} /> : '8'}
                    </div>
                    <span className="font-medium text-sm">Email Hyperlinking</span>
                    {stepSkipped('Email Linked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                    {emailLinksAnalysis && (
                      <span className="text-xs bg-purple-500/10 text-purple-600 px-2 py-0.5 rounded-full">
                        {emailLinksAnalysis.total_emails} Emails · {emailLinksAnalysis.not_linked} unlinked
                      </span>
                    )}
                  </div>
                  <ChevronDown size={16} className={`transition-transform ${activeStep === 8 ? 'rotate-180' : ''}`} />
                </button>

                {activeStep === 8 && (
                  <div className="p-4 border-t border-border/30 space-y-4">
                    <p className="text-xs text-muted">
                      Scan the PDF for plain-text email addresses and convert them into active mailto: hyperlinks.
                    </p>

                    {/* Status Legend */}
                    <div className="p-3 bg-purple-500/5 border border-purple-500/20 rounded-lg text-xs space-y-1">
                      <p className="font-semibold text-purple-800">Status Guide:</p>
                      <div className="space-y-1 ml-2">
                        <div className="flex items-center gap-2">
                          <span className="text-emerald-600 font-bold">✓ Linked</span>
                          <span className="text-muted">= Already a clickable mailto: hyperlink in PDF</span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-red-500 font-bold">✗ Not linked</span>
                          <span className="text-muted">= Plain text email, needs "Apply/Fix" to make it clickable</span>
                        </div>
                      </div>
                    </div>

                    {/* Summary */}
                    {emailLinksAnalysis && (
                      <div className="p-3 bg-purple-500/5 border border-purple-500/20 rounded-lg space-y-1 text-sm text-purple-800">
                        <p className="font-semibold">Email Report:</p>
                        <ul className="list-disc list-inside space-y-0.5">
                          <li>Total emails found: <strong>{emailLinksAnalysis.total_emails}</strong></li>
                          <li className="text-emerald-700">Already linked: <strong>{emailLinksAnalysis.already_linked}</strong></li>
                          <li className="text-red-600">Not linked (needs fix): <strong>{emailLinksAnalysis.not_linked}</strong></li>
                        </ul>
                      </div>
                    )}

                    {/* Email Table */}
                    {emailLinksAnalysis?.details?.length > 0 && (
                      <div className="max-h-72 overflow-y-auto rounded border border-purple-200 text-xs">
                        <table className="w-full border-collapse">
                          <thead className="sticky top-0 bg-purple-50/90 text-purple-800">
                            <tr>
                              <th className="text-left p-2 border-b border-purple-200">Email Address</th>
                              <th className="p-2 border-b border-purple-200 w-12 text-center">Page</th>
                              <th className="p-2 border-b border-purple-200 text-center">
                                <div className="flex flex-col items-center gap-1">
                                  <span>Link Status</span>
                                  <span className="font-normal text-purple-600 text-[9px]">(Clickable?)</span>
                                </div>
                              </th>
                            </tr>
                          </thead>
                          <tbody>
                            {emailLinksAnalysis.details.map((item: EmailLinkDetail, i: number) => (
                              <tr
                                key={i}
                                onClick={() => item.page && triggerTemporaryHighlight(item.page, item.email)}
                                className="border-b border-purple-100 last:border-0 hover:bg-purple-50/50 cursor-pointer transition-colors"
                                title={`Click to jump to page ${item.page} and highlight email`}
                              >
                                <td className="p-2 max-w-[200px]">
                                  <div className="flex items-center gap-1.5">
                                    <Mail size={12} className="text-purple-600 shrink-0" />
                                    <span className="truncate block font-mono text-purple-700 font-medium select-all" title={item.email}>{item.email}</span>
                                  </div>
                                </td>
                                <td className="p-2 text-center">
                                  <span
                                    className="inline-block px-1.5 py-0.5 rounded text-[11px] font-semibold bg-purple-100/70 text-purple-700 hover:bg-purple-200"
                                  >
                                    p. {item.page}
                                  </span>
                                </td>
                                <td className="p-2 text-center">
                                  {item.is_linked ? (
                                    <div className="flex flex-col items-center gap-0.5">
                                      <span className="text-emerald-600 font-bold">✓ Linked</span>
                                      <span className="text-[9px] text-emerald-600/70">Clickable</span>
                                    </div>
                                  ) : (
                                    <div className="flex flex-col items-center gap-0.5">
                                      <span className="text-red-500 font-bold">✗ Not linked</span>
                                      <span className="text-[9px] text-red-500/70">Needs fix</span>
                                    </div>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {emailLinksAnalysis?.total_emails === 0 && (
                      <p className="text-sm text-muted text-center py-2">No email addresses found in the PDF.</p>
                    )}

                    {/* Color Emails Toggle */}
                    <div className="flex items-center justify-between p-3 rounded-lg border border-border bg-muted/10">
                      <div>
                        <p className="text-xs font-semibold text-text m-0">Change Email Text Color</p>
                        <p className="text-[10px] text-muted m-0">
                          {colorEmails
                            ? 'Email text will be colored link blue (#0f73bf) upon applying links.'
                            : 'Keep existing text color in the PDF (no font color change).'}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => setColorEmails(!colorEmails)}
                        className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${colorEmails ? 'bg-primary' : 'bg-muted/40'}`}
                        role="switch"
                        aria-checked={colorEmails}
                      >
                        <span
                          aria-hidden="true"
                          className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out ${colorEmails ? 'translate-x-4' : 'translate-x-0'}`}
                        />
                      </button>
                    </div>

                    {/* Action Button */}
                    <div className="flex gap-3 mt-2">
                      <Button
                        onClick={async () => {
                          await handleApplyEmailLinks();
                          setActiveStep(8);
                          await handleValidateStage('email');
                        }}
                        disabled={applyingEmailLinks || analyzingEmailLinks || validatingStage === 'email'}
                        leftIcon={applyingEmailLinks || analyzingEmailLinks || validatingStage === 'email' ? <RefreshCw size={16} className="animate-spin" /> : <Play size={16} />}
                        className="flex-1"
                      >
                        {applyingEmailLinks || analyzingEmailLinks ? 'Analyzing & Fixing...' : validatingStage === 'email' ? 'Validating...' : 'Analyze, Fix & Validate'}
                      </Button>
                    </div>
                    {renderStageValidation('email')}
                  </div>
                )}
              </div>

              {/* Step 9: References & Endnotes */}
              <div className="border border-border/40 rounded-xl overflow-hidden">
                <button
                  className="w-full flex items-center justify-between p-4 hover:bg-muted/20 transition-colors"
                  onClick={() => setActiveStep(activeStep === 9 ? 0 : 9)}
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold ${stepDone(['Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? 'bg-emerald-500/20 text-emerald-600' : 'bg-primary/10 text-primary'}`}>
                      {stepDone(['Endnote Linked', 'Crossref Linked', 'Index Linked', 'Glossary Linked']) ? <CheckCircle2 size={14} /> : '9'}
                    </div>
                    <span className="font-medium text-sm">References & Endnotes</span>
                    {stepSkipped('Endnote Linked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                    {endnoteLinksAnalysis && (
                      <span className="text-xs bg-blue-500/10 text-blue-600 px-2 py-0.5 rounded-full">
                        {endnoteLinksAnalysis.total_notes} {endnoteLinksAnalysis.ref_type === 'author_year' ? 'Citations' : 'Notes'} · {endnoteLinksAnalysis.not_linked} unlinked
                      </span>
                    )}
                  </div>
                  <ChevronDown size={16} className={`transition-transform ${activeStep === 9 ? 'rotate-180' : ''}`} />
                </button>

                {activeStep === 9 && (
                  <div className="p-4 border-t border-border/30 space-y-4">
                    <p className="text-xs text-muted">
                      Automatically detects and creates bidirectional links for both <strong>Numbered Endnotes</strong> and <strong>Author-Year (APA) Citations</strong> to the References section.
                    </p>

                    {/* Status Legend */}
                    <div className="p-3 bg-blue-500/5 border border-blue-500/20 rounded-lg text-xs space-y-1">
                      <p className="font-semibold text-blue-800">
                        {endnoteLinksAnalysis?.ref_type === 'author_year' ? 'Author-Year (APA) Guide:' : 'Reference Link Status Guide:'}
                      </p>
                      <div className="space-y-1 ml-2">
                        <div className="flex items-center gap-2">
                          <span className="text-emerald-600 font-bold">✓ Linked</span>
                          <span className="text-muted">= Clickable link created between text reference and definition</span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-red-500 font-bold">✗ Not linked</span>
                          <span className="text-muted">= Unlinked or missing from references, needs "Apply/Fix"</span>
                        </div>
                      </div>
                    </div>

                    {/* Summary */}
                    {endnoteLinksAnalysis && (
                      <div className="p-3 bg-blue-500/5 border border-blue-500/20 rounded-lg space-y-1 text-sm text-blue-800">
                        <div className="flex items-center justify-between">
                          <p className="font-semibold m-0">Reference Report:</p>
                          <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded bg-blue-100 text-blue-800">
                            {endnoteLinksAnalysis.ref_type === 'author_year' ? 'Author-Year (APA)' : 'Numbered / Superscript'}
                          </span>
                        </div>
                        <ul className="list-disc list-inside space-y-0.5 pt-1">
                          <li>Total references found: <strong>{endnoteLinksAnalysis.total_notes}</strong></li>
                          <li className="text-emerald-700">Matched to References: <strong>{endnoteLinksAnalysis.linked}</strong></li>
                          <li className="text-red-600">Unlinked / Needs fix: <strong>{endnoteLinksAnalysis.not_linked}</strong></li>
                        </ul>
                      </div>
                    )}

                    {/* Unified Reference / Endnote Table */}
                    {endnoteLinksAnalysis?.details?.length > 0 && (
                      <div className="max-h-72 overflow-y-auto rounded border border-blue-200 text-xs">
                        <table className="w-full border-collapse">
                          <thead className="sticky top-0 bg-blue-50/90 text-blue-800">
                            <tr>
                              <th className="p-2 border-b border-blue-200 text-left">
                                {endnoteLinksAnalysis.ref_type === 'author_year' ? 'In-Text Citation' : 'Note#'}
                              </th>
                              <th className="p-2 border-b border-blue-200 w-16 text-center">Cite P.</th>
                              <th className="p-2 border-b border-blue-200 w-16 text-center">Def P.</th>
                              <th className="p-2 border-b border-blue-200 text-center">
                                <div className="flex flex-col items-center gap-0.5">
                                  <span>Link Status</span>
                                  <span className="font-normal text-blue-600 text-[9px]">(Bidirectional)</span>
                                </div>
                              </th>
                              <th className="p-2 border-b border-blue-200 w-12 text-center">Action</th>
                            </tr>
                          </thead>
                          <tbody>
                            {endnoteLinksAnalysis.details.map((item: any, i: number) => (
                              <tr
                                key={i}
                                onClick={() => item.reference_page && triggerTemporaryHighlight(item.reference_page, String(item.note_number))}
                                className="border-b border-blue-100 last:border-0 hover:bg-blue-50/50 cursor-pointer transition-colors"
                                title="Click to jump to citation in preview"
                              >
                                <td className="p-2 font-mono text-blue-900 font-medium max-w-[200px] truncate" title={String(item.note_number)}>
                                  {item.note_number}
                                </td>
                                <td className="p-2 text-center">
                                  {item.reference_page ? (
                                    <span className="inline-block px-1.5 py-0.5 rounded text-[11px] font-semibold bg-blue-100/70 text-blue-800">
                                      p. {(item as any).reference_label || item.reference_page}
                                    </span>
                                  ) : '-'}
                                </td>
                                <td className="p-2 text-center text-muted">
                                  {item.definition_page ? (
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        triggerTemporaryHighlight(item.definition_page, item.target_text || String(item.note_number));
                                      }}
                                      className="inline-block px-1.5 py-0.5 rounded text-[11px] font-bold bg-emerald-100/80 text-emerald-800 hover:bg-emerald-200 cursor-pointer"
                                      title="Jump to reference definition page"
                                    >
                                      p. {(item as any).definition_label || item.definition_page}
                                    </button>
                                  ) : (
                                    <span className="text-muted text-[11px]">-</span>
                                  )}
                                </td>
                                <td className="p-2 text-center">
                                  {item.is_linked || (item.definition_page && endnoteLinksAnalysis.ref_type === 'author_year') ? (
                                    <div className="flex flex-col items-center gap-0.5">
                                      <span className="text-emerald-600 font-bold">✓ Linked</span>
                                      <span className="text-[9px] text-emerald-600/70">Active</span>
                                    </div>
                                  ) : (
                                    <div className="flex flex-col items-center gap-0.5">
                                      <span className="text-red-500 font-bold">✗ Not linked</span>
                                      <span className="text-[9px] text-red-500/70">{item.status || 'Needs fix'}</span>
                                    </div>
                                  )}
                                </td>
                                <td className="p-2 text-center">
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleDeleteEndnote(i);
                                    }}
                                    className="p-1 rounded text-muted hover:text-red-600 hover:bg-red-50 transition-colors mx-auto inline-flex items-center justify-center"
                                    title="Delete / Exclude this reference"
                                  >
                                    <Trash2 size={13} />
                                  </button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {endnoteLinksAnalysis?.total_notes === 0 && (
                      <p className="text-sm text-muted text-center py-2">No references or endnotes found in the PDF.</p>
                    )}

                    {/* Action Button */}
                    <div className="flex gap-3 mt-2">
                      <Button
                        onClick={async () => {
                          await handleApplyEndnoteLinks();
                          setActiveStep(9);
                          await handleValidateStage('endnotes');
                        }}
                        disabled={applyingEndnoteLinks || analyzingEndnoteLinks || validatingStage === 'endnotes'}
                        leftIcon={applyingEndnoteLinks || analyzingEndnoteLinks || validatingStage === 'endnotes' ? <RefreshCw size={16} className="animate-spin" /> : <Play size={16} />}
                        className="flex-1"
                      >
                        {applyingEndnoteLinks || analyzingEndnoteLinks ? 'Analyzing & Fixing...' : validatingStage === 'endnotes' ? 'Validating...' : 'Analyze, Fix & Validate'}
                      </Button>
                    </div>
                    {renderStageValidation('endnotes')}
                  </div>
                )}
              </div>

              {/* Step 10: Cross-Reference Links */}
              <div className="border border-border/40 rounded-xl overflow-hidden">
                <button
                  className="w-full flex items-center justify-between p-4 hover:bg-muted/20 transition-colors"
                  onClick={() => setActiveStep(activeStep === 10 ? 0 : 10)}
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold ${stepDone(['Crossref Linked', 'Index Linked', 'Glossary Linked']) ? 'bg-emerald-500/20 text-emerald-600' : 'bg-primary/10 text-primary'}`}>
                      {stepDone(['Crossref Linked', 'Index Linked', 'Glossary Linked']) ? <CheckCircle2 size={14} /> : '10'}
                    </div>
                    <span className="font-medium text-sm">Cross-Reference Links</span>
                    {stepSkipped('Crossref Linked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                    {crossrefLinksAnalysis && (
                      <span className="text-xs bg-indigo-500/10 text-indigo-600 px-2 py-0.5 rounded-full">
                        {crossrefLinksAnalysis.total_references} Refs · {crossrefLinksAnalysis.not_linked} unlinked
                      </span>
                    )}
                  </div>
                  <ChevronDown size={16} className={`transition-transform ${activeStep === 10 ? 'rotate-180' : ''}`} />
                </button>

                {activeStep === 10 && (
                  <div className="p-4 border-t border-border/30 space-y-4">
                    <p className="text-xs text-muted">
                      Create links for cross-references to Figures, Tables, Chapters, and Pages throughout the document.
                    </p>

                    {/* Status Legend */}
                    <div className="p-3 bg-indigo-500/5 border border-indigo-500/20 rounded-lg text-xs space-y-1">
                      <p className="font-semibold text-indigo-800">Link Status:</p>
                      <div className="space-y-1 ml-2">
                        <div className="flex items-center gap-2">
                          <span className="text-emerald-600 font-bold">✓ Linked</span>
                          <span className="text-muted">= Cross-reference link created (to target)</span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-red-500 font-bold">✗ Not linked</span>
                          <span className="text-muted">= Missing links, needs "Apply/Fix"</span>
                        </div>
                      </div>
                    </div>

                    {/* Custom Cross-Reference Labels (Persisted) */}
                    <div className="p-2.5 rounded-lg border border-border/60 bg-muted/20 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-semibold text-text">Custom Labels (Saved)</span>
                        <span className="text-[10px] text-muted">e.g. Exhibit, Example, Algorithm</span>
                      </div>
                      <div className="flex gap-1.5">
                        <input
                          type="text"
                          value={customCrossrefInput}
                          onChange={(e) => setCustomCrossrefInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault();
                              handleAddCustomCrossrefLabel();
                            }
                          }}
                          placeholder="Add label (e.g. Exhibit, Example)"
                          className="flex-1 px-2.5 py-1 text-xs rounded border border-border bg-background text-text focus:outline-none focus:border-primary"
                        />
                        <button
                          type="button"
                          onClick={handleAddCustomCrossrefLabel}
                          disabled={savingCustomCrossrefLabel || !customCrossrefInput.trim()}
                          className="px-2.5 py-1 text-xs font-medium rounded bg-primary text-white hover:bg-primary/90 disabled:opacity-40 cursor-pointer"
                        >
                          {savingCustomCrossrefLabel ? '...' : '+ Add'}
                        </button>
                      </div>
                      {savedCustomCrossrefLabels.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {savedCustomCrossrefLabels.map((lbl) => {
                            const isActive = activeCustomCrossrefLabels.includes(lbl);
                            return (
                              <span
                                key={lbl}
                                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] border transition-colors ${isActive
                                    ? 'bg-indigo-600 text-white border-indigo-600'
                                    : 'bg-background text-muted border-border hover:border-indigo-400'
                                  }`}
                              >
                                <button
                                  type="button"
                                  onClick={() => handleToggleCustomCrossrefLabel(lbl)}
                                  className="cursor-pointer font-medium"
                                  title={isActive ? 'Click to disable for this scan' : 'Click to enable for this scan'}
                                >
                                  {lbl}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => handleDeleteCustomCrossrefLabel(lbl)}
                                  className={`ml-0.5 hover:text-red-300 cursor-pointer ${isActive ? 'text-indigo-200' : 'text-muted/70'}`}
                                  title={`Remove ${lbl} from saved labels`}
                                >
                                  ×
                                </button>
                              </span>
                            );
                          })}
                        </div>
                      )}
                    </div>

                    {/* Summary */}
                    {crossrefLinksAnalysis && (
                      <div className="p-3 bg-indigo-500/5 border border-indigo-500/20 rounded-lg space-y-1 text-sm text-indigo-800">
                        <p className="font-semibold">Cross-Reference Report:</p>
                        <ul className="list-disc list-inside space-y-0.5">
                          <li>Total references found: <strong>{crossrefLinksAnalysis.total_references}</strong></li>
                          <li className="text-emerald-700">Already linked: <strong>{crossrefLinksAnalysis.linked}</strong></li>
                          <li className="text-red-600">Not linked (needs fix): <strong>{crossrefLinksAnalysis.not_linked}</strong></li>
                        </ul>
                      </div>
                    )}

                    {/* Cross-Reference Table */}
                    {crossrefLinksAnalysis?.details?.length > 0 && (
                      <div className="max-h-72 overflow-y-auto rounded border border-indigo-200 text-xs">
                        <table className="w-full border-collapse">
                          <thead className="sticky top-0 bg-indigo-50/90 text-indigo-800">
                            <tr>
                              <th className="text-left p-2 border-b border-indigo-200 text-center">Type</th>
                              <th className="p-2 border-b border-indigo-200">Reference Text</th>
                              <th className="p-2 border-b border-indigo-200 w-16 text-center">Ref Page</th>
                              <th className="p-2 border-b border-indigo-200">Target</th>
                              <th className="p-2 border-b border-indigo-200 w-16 text-center">Target Page</th>
                              <th className="p-2 border-b border-indigo-200">Link Status</th>
                            </tr>
                          </thead>
                          <tbody>
                            {crossrefLinksAnalysis.details.map((item: CrossrefDetail, i: number) => (
                              <tr key={i} className="border-b border-indigo-100 last:border-0 hover:bg-indigo-50/30">
                                <td className="p-2 text-center">
                                  <span className="bg-indigo-100 text-indigo-700 px-2 py-0.5 rounded text-[10px] font-medium capitalize">
                                    {item.type}
                                  </span>
                                </td>
                                <td className="p-2 text-muted truncate">{item.reference_text}</td>
                                <td className="p-2 text-center text-muted">
                                  <button
                                    type="button"
                                    onClick={() => item.reference_page && triggerTemporaryHighlight(item.reference_page, item.reference_text)}
                                    className="hover:underline hover:text-primary cursor-pointer font-medium"
                                    title="Go to reference page in preview"
                                  >
                                    {(item as any).reference_label || item.reference_page || '-'}
                                  </button>
                                </td>
                                <td className="p-2 text-muted truncate">{item.target_identifier}</td>
                                <td className="p-2 text-center text-muted">
                                  <button
                                    type="button"
                                    onClick={() => item.target_page && triggerTemporaryHighlight(item.target_page, item.target_identifier)}
                                    className="hover:underline hover:text-emerald-700 cursor-pointer font-semibold"
                                    title="Go to target page in preview"
                                  >
                                    {(item as any).target_label || item.target_page || '-'}
                                  </button>
                                </td>
                                <td className="p-2 text-center">
                                  {item.is_linked ? (
                                    <div className="flex flex-col items-center gap-0.5">
                                      <span className="text-emerald-600 font-bold">✓ Linked</span>
                                      <span className="text-[9px] text-emerald-600/70">Active</span>
                                    </div>
                                  ) : (
                                    <div className="flex flex-col items-center gap-0.5">
                                      <span className="text-red-500 font-bold">✗ Not linked</span>
                                      <span className="text-[9px] text-red-500/70">Needs fix</span>
                                    </div>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {crossrefLinksAnalysis?.total_references === 0 && (
                      <p className="text-sm text-muted text-center py-2">No cross-references found in the PDF.</p>
                    )}

                    {/* Action Button */}
                    <div className="flex gap-3 mt-2">
                      <Button
                        onClick={async () => {
                          await handleApplyCrossrefLinks();
                          setActiveStep(10);
                          await handleValidateStage('crossref');
                        }}
                        disabled={applyingCrossrefLinks || analyzingCrossrefLinks || validatingStage === 'crossref'}
                        leftIcon={applyingCrossrefLinks || analyzingCrossrefLinks || validatingStage === 'crossref' ? <RefreshCw size={16} className="animate-spin" /> : <Play size={16} />}
                        className="flex-1"
                      >
                        {applyingCrossrefLinks || analyzingCrossrefLinks ? 'Analyzing & Fixing...' : validatingStage === 'crossref' ? 'Validating...' : 'Analyze, Fix & Validate'}
                      </Button>
                    </div>
                    {renderStageValidation('crossref')}
                  </div>
                )}
              </div>

              {/* ── STEP 11: INDEX HYPERLINKING ── */}
              <div className="border border-border/40 rounded-xl overflow-hidden">
                <button
                  className="w-full flex items-center justify-between p-4 hover:bg-muted/20 transition-colors"
                  onClick={() => setActiveStep(activeStep === 11 ? 0 : 11)}
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold ${stepDone(['Index Linked', 'Glossary Linked']) ? 'bg-emerald-500/20 text-emerald-600' : 'bg-primary/10 text-primary'}`}>
                      {stepDone(['Index Linked', 'Glossary Linked']) ? <CheckCircle2 size={14} /> : '11'}
                    </div>
                    <span className="font-medium text-sm">Index Hyperlinking</span>
                    {stepSkipped('Index Linked') && <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-muted text-muted-foreground" title="This step was not applied">Skipped</span>}
                    {indexLinksAnalysis && (
                      <span className="text-xs bg-amber-500/10 text-amber-600 px-2 py-0.5 rounded-full">
                        {indexLinksAnalysis.total_references} Refs · {indexLinksAnalysis.not_linked} unlinked
                      </span>
                    )}
                  </div>
                  <ChevronDown size={16} className={`transition-transform ${activeStep === 11 ? 'rotate-180' : ''}`} />
                </button>

                {activeStep === 11 && (
                  <div className="p-4 border-t border-border/30 space-y-4">
                    <p className="text-xs text-muted">
                      Scan the Index pages for printed page numbers and ranges (e.g., 155, 157–8) and create clickable links directly to their destination pages.
                    </p>

                    {/* Status Legend */}
                    <div className="p-3 bg-indigo-500/5 border border-indigo-500/20 rounded-lg text-xs space-y-1">
                      <p className="font-semibold text-indigo-800">Link Status:</p>
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <span className="text-emerald-600 font-bold">✓ Linked</span>
                          <span className="text-muted">= Clickable link created directly to target page</span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-red-500 font-bold">✗ Not linked</span>
                          <span className="text-muted">= Unlinked page number, needs "Apply / Fix"</span>
                        </div>
                      </div>
                    </div>

                    {/* Analysis Summary */}
                    {indexLinksAnalysis && (
                      <div className="p-3 bg-indigo-500/5 border border-indigo-500/20 rounded-lg space-y-1 text-sm text-indigo-800">
                        <p className="font-semibold">Index Report:</p>
                        <ul className="list-disc list-inside space-y-0.5">
                          <li>Total index page references: <strong>{indexLinksAnalysis.total_references}</strong></li>
                          {indexLinksAnalysis.index_pages?.length > 0 && (
                            <li>Index pages: <strong>Pages {indexLinksAnalysis.index_pages[0]}–{indexLinksAnalysis.index_pages[indexLinksAnalysis.index_pages.length - 1]}</strong></li>
                          )}
                          <li className="text-emerald-700">Already linked: <strong>{indexLinksAnalysis.linked}</strong></li>
                          <li className="text-red-600">Not linked (needs fix): <strong>{indexLinksAnalysis.not_linked}</strong></li>
                        </ul>
                      </div>
                    )}

                    {/* Details Table */}
                    {indexLinksAnalysis?.details?.length > 0 && (
                      <div className="max-h-72 overflow-y-auto rounded border border-indigo-200 text-xs">
                        <table className="w-full border-collapse">
                          <thead className="sticky top-0 bg-indigo-50/90 text-indigo-800">
                            <tr>
                              <th className="text-left p-2 border-b border-indigo-200">Index Entry / Term</th>
                              <th className="p-2 border-b border-indigo-200 w-24 text-center">Reference</th>
                              <th className="p-2 border-b border-indigo-200 w-20 text-center">Index Pg</th>
                              <th className="p-2 border-b border-indigo-200 w-20 text-center">Target Pg</th>
                              <th className="p-2 border-b border-indigo-200 w-24 text-center">Status</th>
                            </tr>
                          </thead>
                          <tbody>
                            {indexLinksAnalysis.details.slice(0, 500).map((item: IndexLinkDetail, i: number) => (
                              <tr key={i} className="border-b border-indigo-100 last:border-0 hover:bg-indigo-50/30">
                                <td className="p-2 text-text font-medium truncate max-w-[180px]">{item.term}</td>
                                <td className="p-2 text-center text-indigo-700 font-semibold">{item.page_reference}</td>
                                <td className="p-2 text-center text-muted">
                                  <button
                                    type="button"
                                    onClick={() => item.source_page && triggerTemporaryHighlight(item.source_page, item.term)}
                                    className="hover:underline hover:text-primary cursor-pointer font-medium"
                                    title="Go to Index page in preview"
                                  >
                                    {(item as any).source_label || item.source_page || '-'}
                                  </button>
                                </td>
                                <td className="p-2 text-center text-emerald-700 font-semibold">
                                  <button
                                    type="button"
                                    onClick={() => item.target_page && triggerTemporaryHighlight(item.target_page, item.term)}
                                    className="hover:underline hover:text-emerald-800 cursor-pointer font-semibold"
                                    title="Go to target reference page in preview"
                                  >
                                    {(item as any).target_label || item.target_page || '-'}
                                  </button>
                                </td>
                                <td className="p-2 text-center">
                                  {item.is_linked ? (
                                    <span className="text-emerald-600 font-bold">✓ Linked</span>
                                  ) : (
                                    <span className="text-red-500 font-bold">✗ Not linked</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {indexLinksAnalysis?.total_references === 0 && (
                      <p className="text-sm text-muted text-center py-2">No Index section found in this PDF.</p>
                    )}

                    {/* Action Button */}
                    <div className="flex gap-3 mt-2">
                      <Button
                        onClick={async () => {
                          await handleApplyIndexLinks();
                          setActiveStep(11);
                          await handleValidateStage('index');
                        }}
                        disabled={applyingIndexLinks || analyzingIndexLinks || validatingStage === 'index'}
                        leftIcon={applyingIndexLinks || analyzingIndexLinks || validatingStage === 'index' ? <RefreshCw size={16} className="animate-spin" /> : <Play size={16} />}
                        className="flex-1"
                      >
                        {applyingIndexLinks || analyzingIndexLinks ? 'Analyzing & Fixing...' : validatingStage === 'index' ? 'Validating...' : 'Analyze, Fix & Validate'}
                      </Button>
                    </div>
                    {renderStageValidation('index')}
                  </div>
                )}
              </div>

              {/* ── STEP 12: GLOSSARY HYPERLINKING ── */}
              <div className="border border-border/40 rounded-xl overflow-hidden">
                <button
                  className="w-full flex items-center justify-between p-4 hover:bg-muted/20 transition-colors"
                  onClick={() => setActiveStep(activeStep === 12 ? 0 : 12)}
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold ${selectedProject.status === 'Glossary Linked' ? 'bg-emerald-500/20 text-emerald-600' : 'bg-primary/10 text-primary'}`}>
                      {selectedProject.status === 'Glossary Linked' ? <CheckCircle2 size={14} /> : '12'}
                    </div>
                    <span className="font-medium text-sm">Glossary Hyperlinking</span>
                    {glossaryLinksAnalysis && (
                      <span className="text-xs bg-amber-500/10 text-amber-600 px-2 py-0.5 rounded-full">
                        {glossaryLinksAnalysis.total_terms} Terms · {glossaryLinksAnalysis.not_linked} unlinked
                      </span>
                    )}
                  </div>
                  <ChevronDown size={16} className={`transition-transform ${activeStep === 12 ? 'rotate-180' : ''}`} />
                </button>

                {activeStep === 12 && (
                  <div className="p-4 border-t border-border/30 space-y-4">
                    <p className="text-xs text-muted">
                      Scan the chapter body pages for key terms defined in the Glossary and create clickable links directly to their definition in the Glossary.
                    </p>

                    {/* Status Legend */}
                    <div className="p-3 bg-teal-500/5 border border-teal-500/20 rounded-lg text-xs space-y-1">
                      <p className="font-semibold text-teal-800">Link Status:</p>
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <span className="text-emerald-600 font-bold">✓ Linked</span>
                          <span className="text-muted">= Clickable link created directly to Glossary definition</span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-red-500 font-bold">✗ Not linked</span>
                          <span className="text-muted">= Unlinked term, needs "Apply / Fix"</span>
                        </div>
                      </div>
                    </div>

                    {/* Analysis Summary */}
                    {glossaryLinksAnalysis && (
                      <div className="p-3 bg-teal-500/5 border border-teal-500/20 rounded-lg space-y-1 text-sm text-teal-800">
                        <p className="font-semibold">Glossary Report:</p>
                        <ul className="list-disc list-inside space-y-0.5">
                          <li>Total body term occurrences: <strong>{glossaryLinksAnalysis.total_terms}</strong></li>
                          {glossaryLinksAnalysis.glossary_pages?.length > 0 && (
                            <li>Glossary pages: <strong>Pages {glossaryLinksAnalysis.glossary_pages[0]}–{glossaryLinksAnalysis.glossary_pages[glossaryLinksAnalysis.glossary_pages.length - 1]}</strong></li>
                          )}
                          <li className="text-emerald-700">Already linked: <strong>{glossaryLinksAnalysis.linked}</strong></li>
                          <li className="text-red-600">Not linked (needs fix): <strong>{glossaryLinksAnalysis.not_linked}</strong></li>
                        </ul>
                      </div>
                    )}

                    {/* Details Table */}
                    {glossaryLinksAnalysis?.details?.length > 0 && (
                      <div className="max-h-72 overflow-y-auto rounded border border-teal-200 text-xs">
                        <table className="w-full border-collapse">
                          <thead className="sticky top-0 bg-teal-50/90 text-teal-800">
                            <tr>
                              <th className="text-left p-2 border-b border-teal-200">Key Term</th>
                              <th className="p-2 border-b border-teal-200 w-24 text-center">Body Pg</th>
                              <th className="p-2 border-b border-teal-200 w-24 text-center">Glossary Pg</th>
                              <th className="p-2 border-b border-teal-200 w-24 text-center">Status</th>
                            </tr>
                          </thead>
                          <tbody>
                            {glossaryLinksAnalysis.details.slice(0, 500).map((item: GlossaryLinkDetail, i: number) => (
                              <tr key={i} className="border-b border-teal-100 last:border-0 hover:bg-teal-50/30">
                                <td className="p-2 text-text font-medium truncate max-w-[200px]" title={item.term}>
                                  {item.body_term || item.term}
                                </td>
                                <td className="p-2 text-center text-teal-700 font-semibold">
                                  <button
                                    type="button"
                                    onClick={() => item.body_page && triggerTemporaryHighlight(item.body_page, item.body_term || item.term)}
                                    className="hover:underline hover:text-teal-800 cursor-pointer font-semibold"
                                    title="Go to body page in preview"
                                  >
                                    {item.body_page || '-'}
                                  </button>
                                </td>
                                <td className="p-2 text-center text-emerald-700 font-semibold">
                                  <button
                                    type="button"
                                    onClick={() => item.glossary_page && triggerTemporaryHighlight(item.glossary_page, item.term)}
                                    className="hover:underline hover:text-emerald-800 cursor-pointer font-semibold"
                                    title="Go to glossary page in preview"
                                  >
                                    {(item as any).glossary_label || item.glossary_page || '-'}
                                  </button>
                                </td>
                                <td className="p-2 text-center">
                                  {item.is_linked ? (
                                    <span className="text-emerald-600 font-bold">✓ Linked</span>
                                  ) : (
                                    <span className="text-red-500 font-bold">✗ Not linked</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {glossaryLinksAnalysis?.total_terms === 0 && (
                      <p className="text-sm text-muted text-center py-2">No Glossary section or key terms found in this PDF.</p>
                    )}

                    {/* Action Button */}
                    <div className="flex gap-3 mt-2">
                      <Button
                        onClick={async () => {
                          await handleApplyGlossaryLinks();
                          setActiveStep(12);
                          await handleValidateStage('glossary');
                        }}
                        disabled={applyingGlossaryLinks || analyzingGlossaryLinks || validatingStage === 'glossary'}
                        leftIcon={applyingGlossaryLinks || analyzingGlossaryLinks || validatingStage === 'glossary' ? <RefreshCw size={16} className="animate-spin" /> : <Play size={16} />}
                        className="flex-1"
                      >
                        {applyingGlossaryLinks || analyzingGlossaryLinks ? 'Analyzing & Fixing...' : validatingStage === 'glossary' ? 'Validating...' : 'Analyze, Fix & Validate'}
                      </Button>
                    </div>
                    {renderStageValidation('glossary')}
                  </div>
                )}
              </div>

              {/* All Links Explorer & Custom Range Linker (below Generate Bookmarks) */}
              <div className="border border-border rounded-xl bg-surface-1 overflow-hidden">
                <button
                  type="button"
                  onClick={async () => {
                    const next = !linkExplorerOpen;
                    setLinkExplorerOpen(next);
                    if (next && selectedProject && allPdfLinks.length === 0) {
                      setLoadingAllLinks(true);
                      try {
                        const res = await getAllPdfLinks(selectedProject.id);
                        setAllPdfLinks(res.links || []);
                      } catch {
                        toast.error('Failed to load PDF links');
                      } finally {
                        setLoadingAllLinks(false);
                      }
                    }
                  }}
                  className="w-full flex items-center justify-between px-4 py-3 text-left hover:bg-surface-2/60 transition-colors"
                >
                  <div className="flex items-center gap-2.5">
                    <Link2 size={16} className="text-primary" />
                    <span className="font-semibold text-sm text-foreground">All Links & Custom Linker</span>
                    {allPdfLinks.length > 0 && (
                      <span className="text-xs px-2 py-0.5 rounded-full bg-primary/10 text-primary font-medium">
                        {allPdfLinks.length}
                      </span>
                    )}
                  </div>
                  {linkExplorerOpen ? <ChevronUp size={16} className="text-muted-foreground" /> : <ChevronDown size={16} className="text-muted-foreground" />}
                </button>

                {linkExplorerOpen && (
                  <div className="p-4 pt-2 border-t border-border space-y-3 text-xs">
                    {/* Duplicate (stacked) links cleanup */}
                    <div className="p-3 rounded-lg border border-border bg-surface-2 flex items-center gap-2 flex-wrap">
                      <div className="font-semibold text-foreground mr-auto" title="Two links on the same text">Duplicate links</div>
                      {dupResult && (
                        <span className={`px-2 py-0.5 rounded-full font-medium ${dupResult.count ? 'bg-amber-500/10 text-amber-600' : 'bg-emerald-500/10 text-emerald-600'}`}>
                          {dupResult.count ? `${dupResult.count} ${dupResult.fixed ? 'removed' : 'found'}` : 'None'}
                        </span>
                      )}
                      {(['analyze', 'fix'] as const).map((mode) => (
                        <button
                          key={mode}
                          type="button"
                          disabled={!!dupBusy || !selectedProject}
                          onClick={async () => {
                            if (!selectedProject) return;
                            setDupBusy(mode);
                            try {
                              const r = await dedupeLinks(selectedProject.id, mode === 'analyze');
                              setDupResult({ count: r.count, fixed: mode === 'fix' });
                              if (mode === 'fix' && r.count) {
                                setPdfRefreshKey((k) => k + 1);
                                const all = await getAllPdfLinks(selectedProject.id);
                                setAllPdfLinks(all.links || []);
                                toast.success(`Removed ${r.count} duplicate links`);
                              }
                            } catch {
                              toast.error('Duplicate link check failed');
                            } finally {
                              setDupBusy(null);
                            }
                          }}
                          className={`px-2.5 py-1 rounded-md font-medium disabled:opacity-50 cursor-pointer ${mode === 'fix' ? 'bg-primary text-primary-foreground' : 'border border-border hover:bg-muted/40'}`}
                        >
                          {dupBusy === mode ? '…' : mode === 'analyze' ? 'Analyze' : 'Fix'}
                        </button>
                      ))}
                    </div>
                    {/* Scoped Section Linker */}
                    <div className="p-3 rounded-lg border border-border bg-surface-2 space-y-2.5">
                      <div className="flex items-center justify-between">
                        <div className="font-semibold text-foreground">Scoped Section Linker</div>
                        {scopedSection !== 'crossref' && (
                          <button
                            type="button"
                            onClick={() => setScopedSettingsOpen((o) => !o)}
                            title={scopedSection === 'toc' ? 'Heading names & bookmark levels' : 'Heading names'}
                            className={`p-1 rounded transition-colors cursor-pointer ${scopedSettingsOpen ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-muted/40'}`}
                          >
                            <Settings size={14} />
                          </button>
                        )}
                      </div>
                      <div>
                        <div className="flex gap-2">
                        <select
                          value={scopedSection}
                          onChange={(e) => {
                            const sec = e.target.value as typeof scopedSection;
                            setScopedSection(sec);
                            setScopedResult(null);
                            setDetectedPick(0);
                            applyDetected(detectedSections, sec, 0);
                          }}
                          className="flex-1 min-w-0 px-2.5 py-1.5 rounded border border-border bg-background text-foreground text-xs"
                        >
                          <option value="toc">TOC</option>
                          <option value="endnotes">Endnotes / References</option>
                          <option value="crossref">Cross-Reference</option>
                          <option value="index">Index</option>
                          <option value="glossary">Glossary</option>
                        </select>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={detectingSections || !selectedProject}
                          title="Find Contents / Notes / References / Index / Glossary headings and fill the page ranges"
                          onClick={async () => {
                            if (!selectedProject) return;
                            setDetectingSections(true);
                            try {
                              const det = await getDetectedSections(selectedProject.id);
                              setDetectedSections(det);
                              const items = det.sections?.[scopedSection] || [];
                              if (items.length) {
                                applyDetected(det, scopedSection, 0);
                                toast.success(`Detected ${items.length} ${scopedSection.toUpperCase()} range(s)`);
                              } else {
                                toast.error(`No ${scopedSection.toUpperCase()} heading found — enter ranges manually`);
                              }
                            } catch (err: any) {
                              toast.error(err?.response?.data?.detail || 'Section detection failed');
                            } finally {
                              setDetectingSections(false);
                            }
                          }}
                        >
                          {detectingSections ? 'Detecting...' : 'Detect'}
                        </Button>
                        </div>
                      </div>
                      {detectedSections && (() => {
                        const items = detectedSections.sections?.[scopedSection] || [];
                        if (!items.length) {
                          return (
                            <div className="text-[11px] px-2.5 py-1.5 rounded border border-amber-300/60 bg-amber-50 text-amber-800">
                              No heading found — enter pages below, or add the name in ⚙
                            </div>
                          );
                        }
                        return (
                          <div>
                            <select
                              title={`${items.length} detected — pick one to fill the pages`}
                              value={detectedPick}
                              onChange={(e) => applyDetected(detectedSections, scopedSection, Number(e.target.value))}
                              className="w-full px-2.5 py-1.5 rounded border border-border bg-background text-foreground text-xs"
                            >
                              {items.map((it, i) => (
                                <option key={i} value={i}>
                                  {it.label} ({it.field_range} → {it.target_range})
                                </option>
                              ))}
                            </select>
                          </div>
                        );
                      })()}
                      <div className="flex items-center gap-1.5" title="Printed page numbers (e.g. vii, 1-169)">
                        <div className="flex-1 min-w-0 flex items-center rounded border border-border bg-background focus-within:border-primary">
                          <span className="pl-2 pr-1 text-[10px] font-semibold uppercase text-muted-foreground" title="Pages that hold the links">From</span>
                          <input
                            type="text"
                            value={customFromPage}
                            onChange={(e) => setCustomFromPage(e.target.value)}
                            placeholder="5-6"
                            className="w-full min-w-0 px-1.5 py-1.5 bg-transparent text-foreground text-xs focus:outline-none"
                          />
                        </div>
                        <span className="text-muted-foreground">→</span>
                        <div className="flex-1 min-w-0 flex items-center rounded border border-border bg-background focus-within:border-primary">
                          <span className="pl-2 pr-1 text-[10px] font-semibold uppercase text-muted-foreground" title="Pages the links go to">To</span>
                          <input
                            type="text"
                            value={customToPage}
                            onChange={(e) => setCustomToPage(e.target.value)}
                            placeholder="10-50"
                            className="w-full min-w-0 px-1.5 py-1.5 bg-transparent text-foreground text-xs focus:outline-none"
                          />
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="flex shrink-0 p-0.5 rounded-md bg-muted/40 border border-border">
                          {([['one_way', '1-way', 'Links only from the field area'], ['two_way', '2-way', 'Also adds a back link from the target']] as const).map(([val, lbl, tip]) => (
                            <button
                              key={val}
                              type="button"
                              title={tip}
                              onClick={() => setCustomLinkMode(val)}
                              className={`px-2 py-1 rounded text-[11px] font-medium transition-colors cursor-pointer ${customLinkMode === val ? 'bg-background text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground'}`}
                            >
                              {lbl}
                            </button>
                          ))}
                        </div>
                        <div className="flex-1 grid grid-cols-2 gap-2">
                          <Button
                            size="sm"
                            variant="outline"
                            className="w-full"
                            title="Check what would be linked, without changing the PDF"
                            disabled={creatingCustomLink || !customFromPage.trim()}
                            onClick={async () => {
                              if (!selectedProject) return;
                              setCreatingCustomLink(true);
                              try {
                                const res = await scopedSectionLink(selectedProject.id, {
                                  section: scopedSection,
                                  field_range: customFromPage.trim(),
                                  target_range: customToPage.trim(),
                                  link_mode: customLinkMode,
                                  analyze_only: true,
                                });
                                setScopedResult(res);
                              } catch (err: any) {
                                toast.error(err?.response?.data?.detail || 'Analyze failed');
                              } finally {
                                setCreatingCustomLink(false);
                              }
                            }}
                          >
                            {creatingCustomLink ? 'Analyzing...' : 'Analyze'}
                          </Button>
                          <Button
                            size="sm"
                            className="w-full"
                            title="Create the links in the PDF"
                            disabled={creatingCustomLink || !customFromPage.trim()}
                            onClick={async () => {
                              if (!selectedProject) return;
                              setCreatingCustomLink(true);
                              try {
                                const res = await scopedSectionLink(selectedProject.id, {
                                  section: scopedSection,
                                  field_range: customFromPage.trim(),
                                  target_range: customToPage.trim(),
                                  link_mode: customLinkMode,
                                  analyze_only: false,
                                });
                                setScopedResult(res);
                                toast.success(`Fixed ${res.total} ${scopedSection.toUpperCase()} links (${res.field_range} → ${res.target_range})`);
                                setPdfRefreshKey((k) => k + 1);
                                const all = await getAllPdfLinks(selectedProject.id);
                                setAllPdfLinks(all.links || []);
                              } catch (err: any) {
                                toast.error(err?.response?.data?.detail || 'Fix failed');
                              } finally {
                                setCreatingCustomLink(false);
                              }
                            }}
                          >
                            {creatingCustomLink ? 'Fixing...' : 'Fix'}
                          </Button>
                        </div>
                      </div>
                      {scopedResult && (
                        <div className="pt-2 border-t border-border/60 space-y-1.5 text-[11px]">
                          <div className={`flex items-center justify-between gap-2 px-2.5 py-1.5 rounded border font-medium ${scopedResult.total > 0 && scopedResult.linked === scopedResult.total ? 'border-emerald-300/60 bg-emerald-50 text-emerald-800' : 'border-amber-300/60 bg-amber-50 text-amber-800'}`}>
                            <span>{scopedResult.section.toUpperCase()} · {scopedResult.field_range} → {scopedResult.target_range}</span>
                            <span>{scopedResult.linked}/{scopedResult.total} linked</span>
                          </div>
                          {scopedResult.details.length > 0 && (
                            <div className="max-h-32 overflow-y-auto border border-border rounded bg-background">
                              <table className="w-full text-left border-collapse text-[11px]">
                                <thead className="sticky top-0 bg-surface-2 border-b border-border text-muted-foreground">
                                  <tr>
                                    <th className="py-1 px-2">Title</th>
                                    <th className="py-1 px-2">From</th>
                                    <th className="py-1 px-2">To</th>
                                    <th className="py-1 px-2">Status</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {scopedResult.details.slice(0, 100).map((d, i) => (
                                    <tr key={i} className="border-b border-border/50 last:border-0">
                                      <td className="py-1 px-2 truncate max-w-[140px]" title={d.title}>{d.title}</td>
                                      <td className="py-1 px-2">{d.from_page}</td>
                                      <td className="py-1 px-2">{d.to_page ?? '—'}</td>
                                      <td className="py-1 px-2 font-medium">
                                        {d.is_linked ? <span className="text-emerald-600">✓ Linked</span> : <span className="text-amber-600">✗ Unlinked</span>}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                        </div>
                      )}
                      {scopedSection !== 'crossref' && scopedSettingsOpen && (
                        <div className="rounded-md border border-border bg-background/60">
                          <div className="px-2.5 pb-2.5 pt-1 space-y-2.5">
                      {sectionHeadings && (() => {
                        const keys: Array<'toc' | 'endnotes' | 'references' | 'index' | 'glossary'> =
                          scopedSection === 'endnotes' ? ['endnotes', 'references'] : [scopedSection];
                        const builtin = keys.flatMap((k) => sectionHeadings.builtin?.[k] || []);
                        const custom = keys.flatMap((k) => (sectionHeadings.custom?.[k] || []).map((n) => ({ k, n })));
                        return (
                          <div className="space-y-1.5">
                            <label className="block text-[11px] text-muted-foreground">
                              Heading names Detect looks for
                            </label>
                            <div className="flex flex-wrap gap-1">
                              {builtin.map((n) => (
                                <span key={`b-${n}`} className="px-1.5 py-0.5 rounded-full text-[10px] border border-border text-muted-foreground bg-background">
                                  {n}
                                </span>
                              ))}
                              {custom.map(({ k, n }) => (
                                <span key={`c-${k}-${n}`} className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[10px] bg-indigo-600 text-white">
                                  {n}
                                  <button
                                    type="button"
                                    onClick={() => handleDeleteHeading(k, n)}
                                    className="text-indigo-200 hover:text-red-300 cursor-pointer"
                                    title={`Remove "${n}"`}
                                  >
                                    ×
                                  </button>
                                </span>
                              ))}
                            </div>
                            <div className="flex gap-1.5">
                              <input
                                type="text"
                                value={headingInput}
                                onChange={(e) => setHeadingInput(e.target.value)}
                                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); handleAddHeading(); } }}
                                placeholder={scopedSection === 'endnotes' ? 'Add heading (e.g. Citations)' : 'Add heading name'}
                                className="flex-1 px-2.5 py-1 text-xs rounded border border-border bg-background text-foreground"
                              />
                              <button
                                type="button"
                                onClick={handleAddHeading}
                                disabled={savingHeading || !headingInput.trim()}
                                className="px-2.5 py-1 text-xs font-medium rounded bg-primary text-white hover:bg-primary/90 disabled:opacity-40 cursor-pointer"
                              >
                                {savingHeading ? '...' : '+ Add'}
                              </button>
                            </div>
                          </div>
                        );
                      })()}
                      {scopedSection === 'toc' && structureWords && (() => {
                        const ranks: Array<{ key: StructureRank; label: string; hint: string }> = [
                          { key: 'group', label: 'Top group', hint: 'holds chapters (like Unit, Part)' },
                          { key: 'chapter', label: 'Chapter', hint: 'like Chapter' },
                          { key: 'sub', label: 'Inside chapter', hint: 'one level under chapter (like Lesson)' },
                        ];
                        return (
                          <div className="space-y-1.5 pt-1 border-t border-border">
                            <label className="block text-[11px] text-muted-foreground pt-1.5">
                              Structure words — set bookmark levels
                            </label>
                            {ranks.map(({ key, label, hint }) => {
                              const builtin = structureWords.builtin?.[key] || [];
                              const custom = structureWords.custom?.[key] || [];
                              return (
                                <div key={key} className="flex flex-wrap items-center gap-1">
                                  <span className="text-[10px] font-semibold text-foreground w-full" title={hint}>
                                    {label} <span className="font-normal text-muted-foreground">— {hint}</span>
                                  </span>
                                  {builtin.map((w) => (
                                    <span key={`b-${w}`} className="px-1.5 py-0.5 rounded-full text-[10px] border border-border text-muted-foreground bg-background">
                                      {w}
                                    </span>
                                  ))}
                                  {custom.map((w) => (
                                    <span key={`c-${w}`} className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[10px] bg-indigo-600 text-white">
                                      {w}
                                      <button
                                        type="button"
                                        onClick={() => handleDeleteStructureWord(key, w)}
                                        className="text-indigo-200 hover:text-red-300 cursor-pointer"
                                        title={`Remove "${w}"`}
                                      >
                                        ×
                                      </button>
                                    </span>
                                  ))}
                                  {!builtin.length && !custom.length && (
                                    <span className="text-[10px] text-muted-foreground italic">none — uses indentation</span>
                                  )}
                                </div>
                              );
                            })}
                            <div className="flex gap-1.5">
                              <select
                                value={structureRank}
                                onChange={(e) => setStructureRank(e.target.value as StructureRank)}
                                className="px-1.5 py-1 text-xs rounded border border-border bg-background text-foreground"
                              >
                                {ranks.map((r) => (
                                  <option key={r.key} value={r.key}>{r.label}</option>
                                ))}
                              </select>
                              <input
                                type="text"
                                value={structureInput}
                                onChange={(e) => setStructureInput(e.target.value)}
                                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); handleAddStructureWord(); } }}
                                placeholder="e.g. Block, Topic"
                                className="flex-1 min-w-0 px-2.5 py-1 text-xs rounded border border-border bg-background text-foreground"
                              />
                              <button
                                type="button"
                                onClick={handleAddStructureWord}
                                disabled={savingStructure || !structureInput.trim()}
                                className="px-2.5 py-1 text-xs font-medium rounded bg-primary text-white hover:bg-primary/90 disabled:opacity-40 cursor-pointer"
                              >
                                {savingStructure ? '...' : '+ Add'}
                              </button>
                            </div>
                          </div>
                        );
                      })()}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>


            </div>
          </div>
        </div>
      ) : (
        /* ── PROJECTS LISTING ───────────────────────────────────────────── */
        <main className="flex-1 p-6 max-w-7xl w-full mx-auto space-y-6 overflow-y-auto">
          {/* Metrics */}
          <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="p-4 rounded-xl border border-border bg-card shadow-sm flex items-center gap-4">
              <div className="h-10 w-10 rounded-lg bg-primary/10 text-primary flex items-center justify-center shrink-0">
                <CheckCircle2 size={20} />
              </div>
              <div>
                <p className="text-xs font-medium text-muted uppercase tracking-wider m-0">Total Projects</p>
                <h3 className="text-2xl font-bold text-text m-0 mt-1">{totalCount}</h3>
              </div>
            </div>
            <div className="p-4 rounded-xl border border-border bg-card shadow-sm flex items-center gap-4">
              <div className="h-10 w-10 rounded-lg bg-emerald-500/10 text-emerald-600 flex items-center justify-center shrink-0">
                <CheckCircle2 size={20} />
              </div>
              <div>
                <p className="text-xs font-medium text-muted uppercase tracking-wider m-0">Passed Validations</p>
                <h3 className="text-2xl font-bold text-text m-0 mt-1">{passedCount}</h3>
              </div>
            </div>
            <div className="p-4 rounded-xl border border-border bg-card shadow-sm flex items-center gap-4">
              <div className="h-10 w-10 rounded-lg bg-red-500/10 text-red-600 flex items-center justify-center shrink-0">
                <XCircle size={20} />
              </div>
              <div>
                <p className="text-xs font-medium text-muted uppercase tracking-wider m-0">Failed Validations</p>
                <h3 className="text-2xl font-bold text-text m-0 mt-1">{failedCount}</h3>
              </div>
            </div>
          </section>

          {/* Filter bar */}
          <section className="p-4 rounded-xl border border-border bg-card shadow-sm flex flex-col md:flex-row gap-4 items-center justify-between">
            <div className="relative w-full md:w-80 shrink-0">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
              <input
                type="text"
                placeholder="Search project, client code..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="pl-9 pr-3 py-1.5 w-full text-xs rounded-lg border border-border bg-background text-text focus:ring-1 focus:ring-primary focus:outline-none"
              />
            </div>
            <div className="flex items-center gap-3 w-full md:w-auto justify-end flex-wrap">
              <div className="flex items-center gap-2">
                <Filter size={12} className="text-muted" />
                <span className="text-xs text-muted">Status:</span>
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="text-xs rounded-lg border border-border bg-background text-text py-1 px-2.5 focus:outline-none"
                >
                  <option value="all">All</option>
                  <option value="passed">Passed</option>
                  <option value="failed">Failed</option>
                  <option value="unvalidated">Not Validated</option>
                </select>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted">Assignee:</span>
                <select
                  value={assigneeFilter}
                  onChange={(e) => setAssigneeFilter(e.target.value)}
                  className="text-xs rounded-lg border border-border bg-background text-text py-1 px-2.5 focus:outline-none"
                >
                  <option value="all">All</option>
                  <option value="unassigned">Unassigned</option>
                  {Array.from(new Set(projects.map((p) => p.assignee).filter(Boolean))).map((u) => (
                    <option key={u} value={u || ''}>{u}</option>
                  ))}
                </select>
              </div>
            </div>
          </section>

          {/* Cards */}
          {loading ? (
            <div className="h-64 flex items-center justify-center text-xs text-muted">
              <RefreshCw size={20} className="animate-spin mr-2" /> Loading projects...
            </div>
          ) : loadError ? (
            <div className="h-64 flex flex-col items-center justify-center border border-dashed border-red-500/50 rounded-xl bg-red-50 dark:bg-red-950/20 p-6 text-center">
              <AlertCircle size={36} className="text-red-600 dark:text-red-400 mb-2" />
              <h4 className="text-sm font-semibold text-red-700 dark:text-red-300 m-0">{loadError}</h4>
              <Button
                onClick={() => { setLoadError(null); setLoading(true); fetchProjects(); }}
                variant="outline"
                className="text-xs mt-4"
              >
                Retry
              </Button>
            </div>
          ) : filteredProjects.length === 0 ? (
            <div className="h-64 flex flex-col items-center justify-center border border-dashed border-border rounded-xl bg-card p-6 text-center">
              <FolderOpen size={36} className="text-muted/60 mb-2" />
              <h4 className="text-sm font-semibold text-text m-0">No Projects Found</h4>
              <p className="text-xs text-muted m-0 mt-1 max-w-sm">
                Create a project and upload a ZIP package containing the PDF source files.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {filteredProjects.map((proj) => (
                <ProjectCard
                  key={proj.id}
                  project={proj}
                  users={users}
                  onDelete={(id) => setProjectToDelete(id)}
                  onEdit={(p) => { setEditingProject(p); setEditAssignee(p.assignee || ''); }}
                  onRefresh={fetchProjects}
                  onSelect={handleSelectProject}
                />
              ))}
            </div>
          )}
        </main>
      )}

      {/* ── CREATE PROJECT MODAL ──────────────────────────────────────────── */}
      <Modal isOpen={showAddModal} onClose={() => setShowAddModal(false)} title="Create Web PDF Project">
        <form onSubmit={handleCreateProject} className="space-y-4 pt-1">
          {errorMsg && (
            <div className="p-3 text-xs bg-red-500/10 border border-red-500/20 text-red-600 rounded-lg">
              {errorMsg}
            </div>
          )}

          <Select
            id="clientCompany"
            label="Client Name"
            value={customerName}
            onChange={e => {
              const selectedVal = e.target.value;
              setCustomerName(selectedVal);
              const matched = clients.find(c => c.company === selectedVal);
              if (matched && matched.division) {
                setClientCode(matched.division);
              } else {
                setClientCode('');
              }
            }}
            options={clients.map((c) => ({ label: c.company || '', value: c.company || '' }))}
            placeholder="— Select Client —"
            required
          />

          <Input
            id="clientCode"
            label="Client Code / Division"
            value={clientCode}
            readOnly
            placeholder="Auto-populated from client selection"
            className="bg-muted/40 text-text/80 cursor-not-allowed"
          />

          <Input
            id="projectName"
            label="Project Name"
            value={projectName}
            onChange={(e) => setProjectName(e.target.value)}
            placeholder="e.g. pelagic-guide-book-v2"
            required
          />

          <div className="space-y-1">
            <label className="text-xs font-semibold text-text block">ZIP File Upload *</label>
            <label className="flex flex-col items-center justify-center w-full h-28 border-2 border-border border-dashed rounded-lg cursor-pointer bg-background hover:bg-card transition-colors">
              <Upload className="w-7 h-7 mb-2 text-muted" />
              <p className="text-xs text-text font-semibold">
                {zipFile ? zipFile.name : 'Click to upload ZIP package'}
              </p>
              <p className="text-[10px] text-muted mt-0.5">Must be a .zip file containing PDF files</p>
              <input
                type="file"
                accept=".zip"
                onChange={(e) => setZipFile(e.target.files?.[0] || null)}
                className="hidden"
              />
            </label>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" type="button" onClick={() => setShowAddModal(false)} className="text-xs font-semibold">
              Cancel
            </Button>
            <Button type="submit" disabled={uploading} leftIcon={uploading ? <RefreshCw className="w-3 h-3 animate-spin" /> : undefined} className="text-xs font-semibold">
              {uploading ? 'Uploading...' : 'Create & Upload'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ── EDIT MODAL ────────────────────────────────────────────────────── */}
      <Modal isOpen={!!editingProject} onClose={() => setEditingProject(null)} title="Edit Project Assignee">
        <form onSubmit={handleSaveEdit} className="space-y-4 pt-1">
          <div className="space-y-1">
            <label className="text-xs font-semibold text-text block">Assignee</label>
            <select
              value={editAssignee}
              onChange={(e) => setEditAssignee(e.target.value)}
              className="w-full text-xs p-2 rounded-lg border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="">Unassigned</option>
              {users.filter((u) => u.active_status).map((u) => (
                <option key={u.id} value={u.user_name}>{(u.first_name || '').trim() || u.user_name}</option>
              ))}
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" type="button" onClick={() => setEditingProject(null)} className="text-xs font-semibold">
              Cancel
            </Button>
            <Button type="submit" disabled={savingEdit} className="text-xs font-semibold">
              {savingEdit ? 'Saving...' : 'Save Changes'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ── DELETE CONFIRM ────────────────────────────────────────────────── */}
      <Modal isOpen={projectToDelete !== null} onClose={() => setProjectToDelete(null)} title="Delete Project">
        <div className="space-y-4 pt-1">
          <p className="text-xs text-text">
            Are you sure? The database record will be soft-deleted. Project files on disk will remain intact.
          </p>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" onClick={() => setProjectToDelete(null)} className="text-xs font-semibold">
              Cancel
            </Button>
            <Button
              onClick={handleDeleteConfirm}
              variant="ghost"
              className="text-xs font-semibold bg-red-500/10 text-red-600 hover:bg-red-500/20"
            >
              Confirm Delete
            </Button>
          </div>
        </div>
      </Modal>



      {/* ── DOCUMENT PROPERTIES MODAL ───────────────────────────────────── */}
      <Modal
        isOpen={showDocPropsModal}
        onClose={() => !savingDocProps && setShowDocPropsModal(false)}
        title="Document Properties"
        size="md"
      >
        {loadingDocProps ? (
          <div className="py-8 text-center text-xs text-muted">Loading document properties...</div>
        ) : (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!selectedProject) return;
              setSavingDocProps(true);
              try {
                await updateDocumentProperties(selectedProject.id, docPropsForm);
                toast.success('Document properties updated');
                setShowDocPropsModal(false);
                setPdfRefreshKey((k) => k + 1);
              } catch (err: any) {
                toast.error(err?.message || 'Failed to update document properties');
              } finally {
                setSavingDocProps(false);
              }
            }}
            className="space-y-3 pt-1"
          >
            <div className="grid grid-cols-[110px_1fr] items-center gap-2.5 text-xs">
              <label className="font-medium text-text">Title:</label>
              <input
                type="text"
                value={docPropsForm.title}
                onChange={(e) => setDocPropsForm((f) => ({ ...f, title: e.target.value }))}
                placeholder="Document title"
                className="w-full px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <label className="font-medium text-text">Author:</label>
              <input
                type="text"
                value={docPropsForm.author}
                onChange={(e) => setDocPropsForm((f) => ({ ...f, author: e.target.value }))}
                placeholder="Author name"
                className="w-full px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <label className="font-medium text-text">Subject:</label>
              <input
                type="text"
                value={docPropsForm.subject}
                onChange={(e) => setDocPropsForm((f) => ({ ...f, subject: e.target.value }))}
                placeholder="Subject"
                className="w-full px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <label className="font-medium text-text">Keywords:</label>
              <input
                type="text"
                value={docPropsForm.keywords}
                onChange={(e) => setDocPropsForm((f) => ({ ...f, keywords: e.target.value }))}
                placeholder="Comma-separated keywords"
                className="w-full px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <label className="font-medium text-text">Creator:</label>
              <input
                type="text"
                value={docPropsForm.creator}
                onChange={(e) => setDocPropsForm((f) => ({ ...f, creator: e.target.value }))}
                placeholder="Creator application"
                className="w-full px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <label className="font-medium text-text">PDF Producer:</label>
              <input
                type="text"
                value={docPropsForm.producer}
                onChange={(e) => setDocPropsForm((f) => ({ ...f, producer: e.target.value }))}
                placeholder="PDF producer"
                className="w-full px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>

            {docPropsMeta && (
              <div className="border-t border-border/70 pt-2.5 grid grid-cols-[110px_1fr] gap-y-1.5 gap-x-2.5 text-xs text-muted">
                <span>File Size:</span>
                <span className="text-text">{(docPropsMeta.file_size_bytes / (1024 * 1024)).toFixed(1)} MB ({docPropsMeta.file_size_bytes.toLocaleString()} bytes)</span>
                <span>PDF Version:</span>
                <span className="text-text">{docPropsMeta.pdf_version}</span>
                <span>Page Count:</span>
                <span className="text-text">{docPropsMeta.page_count}</span>
                <span>Page Size:</span>
                <span className="text-text">{docPropsMeta.page_size}</span>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <Button variant="ghost" type="button" disabled={savingDocProps} onClick={() => setShowDocPropsModal(false)} className="text-xs font-semibold">
                Cancel
              </Button>
              <Button type="submit" disabled={savingDocProps} className="text-xs font-semibold">
                {savingDocProps ? 'Saving...' : 'Save Properties'}
              </Button>
            </div>
          </form>
        )}
      </Modal>

      {/* ── OVERLAPPING LINKS LAYER MENU ────────────────────────────────── */}
      {overlapLinksMenu && selectedProject && (
        <div
          className="fixed inset-0 z-[75]"
          onClick={() => setOverlapLinksMenu(null)}
          onContextMenu={(e) => {
            e.preventDefault();
            setOverlapLinksMenu(null);
          }}
        >
          <div
            style={{ top: overlapLinksMenu.y, left: overlapLinksMenu.x }}
            onClick={(e) => e.stopPropagation()}
            className="fixed w-64 rounded-lg border border-border bg-card shadow-xl py-1.5 text-xs text-text"
          >
            <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wide text-muted border-b border-border/60">
              Link Layers Here ({overlapLinksMenu.links.length})
            </div>
            <div className="max-h-56 overflow-y-auto divide-y divide-border/40">
              {overlapLinksMenu.links.map((lnk, idx) => {
                const w = Math.round(Math.abs(lnk.rect[2] - lnk.rect[0]));
                const h = Math.round(Math.abs(lnk.rect[3] - lnk.rect[1]));
                const dest = lnk.kind === 'uri' ? (lnk.uri || 'URL') : `Page ${(lnk as any).target_label || lnk.target_page || '?'}`;
                return (
                  <div key={`${lnk.xref ?? lnk.link_index}-${idx}`} className="px-2.5 py-1.5 flex items-center justify-between gap-2 hover:bg-muted/30">
                    <div className="min-w-0 flex-1">
                      <div className="font-medium truncate">
                        #{idx + 1} · {dest}
                      </div>
                      <div className="text-[10px] text-muted">
                        {w}×{h} pt
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setOverlapLinksMenu(null);
                        setEditLinkModal({
                          mode: 'edit',
                          page: overlapLinksMenu.page,
                          rect: lnk.rect,
                          xref: lnk.xref,
                          link_index: lnk.link_index,
                          kind: lnk.kind === 'uri' ? 'uri' : 'goto',
                          target_page: (lnk as any).target_label || lnk.target_page || 1,
                          uri: lnk.uri || '',
                        });
                      }}
                      className="px-1.5 py-0.5 rounded bg-primary/10 text-primary hover:bg-primary/20 text-[10px] font-semibold cursor-pointer"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          const updated = await updatePageLink(selectedProject.id, {
                            action: 'delete',
                            page: overlapLinksMenu.page,
                            xref: lnk.xref,
                            link_index: lnk.link_index,
                          });
                          const cacheKey = `${selectedProject.id}-${pdfRefreshKey}-${overlapLinksMenu.page}`;
                          const existingCache = pageLinksCacheRef.current.get(cacheKey);
                          if (existingCache) {
                            pageLinksCacheRef.current.set(cacheKey, { ...existingCache, links: updated.links });
                          }
                          linksDirtyRef.current = true;
                          toast.success('Link layer deleted');
                          setOverlapLinksMenu((prev) => {
                            if (!prev) return null;
                            const remaining = prev.links.filter((x) => (x.xref ?? x.link_index) !== (lnk.xref ?? lnk.link_index));
                            return remaining.length > 0 ? { ...prev, links: remaining } : null;
                          });
                          setLinkOverlayNonce((n) => n + 1);
                        } catch (err: any) {
                          toast.error(err?.message || 'Failed to delete link');
                        }
                      }}
                      className="p-1 rounded text-red-500 hover:bg-red-500/15 cursor-pointer"
                      title="Delete this link layer"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* ── THUMBNAIL CONTEXT MENU ──────────────────────────────────────── */}
      {pageLabelMenu && (
        <div
          className="fixed inset-0 z-[70]"
          onClick={() => setPageLabelMenu(null)}
          onContextMenu={(e) => {
            e.preventDefault();
            setPageLabelMenu(null);
          }}
        >
          <div
            style={{ top: pageLabelMenu.y, left: pageLabelMenu.x }}
            onClick={(e) => e.stopPropagation()}
            className="fixed w-44 rounded-lg border border-border bg-card shadow-xl py-1 text-xs text-text"
          >
            <button
              type="button"
              onClick={() => {
                const pg = pageLabelMenu.page;
                setPageLabelMenu(null);
                setLabelTargetPage(pg);
                setLabelSubset('selected');
                setLabelPagesInput(String(pg));
                setLabelStyle('D');
                setLabelPrefix('');
                setLabelStart(1);
                setShowLabelPagesModal(true);
              }}
              className="w-full px-3 py-2 text-left flex items-center gap-2 hover:bg-primary/10 hover:text-primary transition-colors cursor-pointer"
            >
              <Tag size={13} />
              <span>Page Labels...</span>
            </button>
          </div>
        </div>
      )}

      {/* ── EDIT / CREATE LINK MODAL ────────────────────────────────────── */}
      <Modal
        isOpen={!!editLinkModal}
        onClose={() => !savingLinkEdit && setEditLinkModal(null)}
        title={editLinkModal?.mode === 'create' ? 'Add Clickable Link' : 'Edit Link Target'}
        size="sm"
      >
        {editLinkModal && (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!selectedProject) return;
              setSavingLinkEdit(true);
              try {
                const updated = await updatePageLink(selectedProject.id, {
                  action: editLinkModal.mode === 'create' ? 'create' : 'update',
                  page: editLinkModal.page,
                  xref: editLinkModal.xref,
                  link_index: editLinkModal.link_index,
                  rect: editLinkModal.rect,
                  kind: editLinkModal.kind,
                  target_page: editLinkModal.kind === 'goto' ? Math.max(1, Number(editLinkModal.target_page) || 1) : undefined,
                  target_label: editLinkModal.kind === 'goto' ? (editLinkModal as any).target_label : undefined,
                  uri: editLinkModal.kind === 'uri' ? editLinkModal.uri.trim() : undefined,
                });
                const cacheKey = `${selectedProject.id}-${pdfRefreshKey}-${editLinkModal.page}`;
                const existingCache = pageLinksCacheRef.current.get(cacheKey);
                if (existingCache) {
                  pageLinksCacheRef.current.set(cacheKey, { ...existingCache, links: updated.links });
                }
                linksDirtyRef.current = true;
                toast.success(editLinkModal.mode === 'create' ? 'Link created' : 'Link updated');
                setEditLinkModal(null);
                setLinkOverlayNonce((n) => n + 1);
              } catch (err: any) {
                toast.error(err?.message || 'Failed to save link');
              } finally {
                setSavingLinkEdit(false);
              }
            }}
            className="space-y-3 pt-1"
          >
            <div className="space-y-1">
              <label className="text-xs font-medium text-text block">Link Type</label>
              <select
                value={editLinkModal.kind}
                onChange={(e) => setEditLinkModal({ ...editLinkModal, kind: e.target.value as 'goto' | 'uri' })}
                className="w-full text-xs px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              >
                <option value="goto">Go to Page</option>
                <option value="uri">External URL</option>
              </select>
            </div>
            {editLinkModal.kind === 'goto' ? (
              <div className="space-y-1">
                <label className="text-xs font-medium text-text block">Target Page (PDF page or label e.g. xv)</label>
                <input
                  type="text"
                  value={(editLinkModal as any).target_label ?? String(editLinkModal.target_page)}
                  onChange={(e) => {
                    const v = e.target.value;
                    const num = parseInt(v, 10);
                    setEditLinkModal({
                      ...editLinkModal,
                      userTyped: true,
                      target_page: !isNaN(num) && /^\d+$/.test(v.trim()) ? Math.max(1, num) : editLinkModal.target_page,
                      target_label: v.trim() || undefined,
                    } as any);
                  }}
                  placeholder="e.g. 18 or xv"
                  className="w-full text-xs px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </div>
            ) : (
              <div className="space-y-1">
                <label className="text-xs font-medium text-text block">URL</label>
                <input
                  type="text"
                  value={editLinkModal.uri}
                  onChange={(e) => setEditLinkModal({ ...editLinkModal, uri: e.target.value, userTyped: true })}
                  placeholder="https://example.com"
                  className="w-full text-xs px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </div>
            )}
            <div className="rounded-md border border-border bg-surface-hover/40 px-2.5 py-1.5 text-[11px] text-text-muted space-y-1">
              {editLinkModal.suggesting ? (
                <div className="flex items-center gap-1.5"><RefreshCw size={11} className="animate-spin text-primary" /> Reading the text under the box…</div>
              ) : editLinkModal.srcText !== undefined ? (
                <>
                  <div className="truncate" title={editLinkModal.srcText}>
                    From text: <span className="font-mono text-text">“{editLinkModal.srcText || '—'}”</span>
                  </div>
                  {editLinkModal.suggestNote && <div className="text-primary">{editLinkModal.suggestNote}</div>}
                </>
              ) : (
                <div>Fill the target from the text under the box:</div>
              )}
              <button
                type="button"
                disabled={!!editLinkModal.suggesting}
                onClick={() => fillLinkFromText(editLinkModal.page, editLinkModal.rect, false)}
                className="text-primary font-semibold hover:underline disabled:opacity-40"
              >
                ↻ Read from text
              </button>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="ghost" type="button" disabled={savingLinkEdit} onClick={() => setEditLinkModal(null)} className="text-xs font-semibold">
                Cancel
              </Button>
              <Button type="submit" disabled={savingLinkEdit} className="text-xs font-semibold">
                {savingLinkEdit ? 'Saving...' : 'Save'}
              </Button>
            </div>
          </form>
        )}
      </Modal>

      {/* ── LABEL PAGES MODAL ───────────────────────────────────────────── */}
      <Modal
        isOpen={showLabelPagesModal}
        onClose={() => !savingPageLabels && setShowLabelPagesModal(false)}
        title="Label Pages"
        size="sm"
      >
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (!selectedProject) return;
            const pagesPayload =
              labelSubset === 'selected'
                ? String(labelTargetPage)
                : labelSubset === 'range'
                  ? labelPagesInput.trim()
                  : undefined;
            if (labelSubset === 'range' && !pagesPayload) {
              toast.error('Please enter a page range (e.g. 1-12).');
              return;
            }
            setSavingPageLabels(true);
            try {
              const res = await updatePageLabels(selectedProject.id, {
                subset: labelSubset,
                pages: pagesPayload,
                style: labelStyle,
                prefix: labelPrefix,
                start: Math.max(1, Number(labelStart) || 1),
              });
              toast.success(res.message || 'Page labels updated');
              setShowLabelPagesModal(false);
              setPreviewPage(labelTargetPage);
              setNavNonce((n) => n + 1);
              setPdfRefreshKey((k) => k + 1);
            } catch (err: any) {
              toast.error(err?.message || 'Failed to update page labels');
            } finally {
              setSavingPageLabels(false);
            }
          }}
          className="space-y-4 pt-1"
        >
          {/* Page Range */}
          <fieldset className="rounded-lg border border-border p-3 space-y-2.5">
            <legend className="px-1.5 text-[11px] font-semibold text-muted">Page Range</legend>
            <div className="grid grid-cols-[72px_1fr] items-center gap-2">
              <label className="text-xs font-medium text-text">Subset:</label>
              <select
                value={labelSubset}
                onChange={(e) => {
                  const val = e.target.value as 'all' | 'selected' | 'range';
                  setLabelSubset(val);
                  if (val === 'selected') {
                    setLabelPagesInput(String(labelTargetPage));
                  } else if (val === 'range' && (!labelPagesInput || labelPagesInput === String(labelTargetPage))) {
                    setLabelPagesInput(`${labelTargetPage}-${labelTotalPages}`);
                  }
                }}
                className="w-full text-xs px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              >
                <option value="all">All pages (1-{labelTotalPages})</option>
                <option value="selected">Selected page ({labelTargetPage})</option>
                <option value="range">Pages</option>
              </select>
            </div>
            <div className="grid grid-cols-[72px_1fr] items-center gap-2">
              <label className="text-xs font-medium text-text">Pages:</label>
              <input
                type="text"
                disabled={labelSubset !== 'range'}
                value={
                  labelSubset === 'all'
                    ? `1-${labelTotalPages}`
                    : labelSubset === 'selected'
                      ? String(labelTargetPage)
                      : labelPagesInput
                }
                onChange={(e) => setLabelPagesInput(e.target.value)}
                placeholder="e.g. 1-12 or 5, 7-10"
                className="w-full text-xs px-2.5 py-1.5 rounded-md border border-border bg-background text-text disabled:opacity-50 focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
          </fieldset>

          {/* Label */}
          <fieldset className="rounded-lg border border-border p-3 space-y-2.5">
            <legend className="px-1.5 text-[11px] font-semibold text-muted">Label</legend>
            <div className="grid grid-cols-[72px_1fr] items-center gap-2">
              <label className="text-xs font-medium text-text">Style:</label>
              <select
                value={labelStyle}
                onChange={(e) => setLabelStyle(e.target.value as 'D' | 'r' | 'R' | 'a' | 'A' | '')}
                className="w-full text-xs px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              >
                <option value="D">1, 2, 3, ...</option>
                <option value="r">i, ii, iii, ...</option>
                <option value="R">I, II, III, ...</option>
                <option value="a">a, b, c, ...</option>
                <option value="A">A, B, C, ...</option>
                <option value="">None</option>
              </select>
            </div>
            <div className="grid grid-cols-[72px_1fr] items-center gap-2">
              <label className="text-xs font-medium text-text">Prefix:</label>
              <input
                type="text"
                value={labelPrefix}
                onChange={(e) => setLabelPrefix(e.target.value)}
                placeholder="Optional prefix (e.g. Cover, A-)"
                className="w-full text-xs px-2.5 py-1.5 rounded-md border border-border bg-background text-text focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="grid grid-cols-[72px_1fr] items-center gap-2">
              <label className="text-xs font-medium text-text">Start:</label>
              <input
                type="number"
                min={1}
                disabled={labelStyle === ''}
                value={labelStart}
                onChange={(e) => setLabelStart(Math.max(1, parseInt(e.target.value, 10) || 1))}
                className="w-28 text-xs px-2.5 py-1.5 rounded-md border border-border bg-background text-text disabled:opacity-50 focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="grid grid-cols-[72px_1fr] items-center gap-2">
              <span />
              <span className="text-[11px] text-muted">
                {(() => {
                  const p = labelPrefix || '';
                  const s = Math.max(1, labelStart || 1);
                  const toRoman = (n: number, upper: boolean) => {
                    const vals = [1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1];
                    const syms = ['m', 'cm', 'd', 'cd', 'c', 'xc', 'l', 'xl', 'x', 'ix', 'v', 'iv', 'i'];
                    let out = '';
                    let rem = Math.min(n, 3999);
                    for (let idx = 0; idx < vals.length; idx++) {
                      while (rem >= vals[idx]) { out += syms[idx]; rem -= vals[idx]; }
                    }
                    return upper ? out.toUpperCase() : out;
                  };
                  const toAlpha = (n: number, upper: boolean) => {
                    const code = ((n - 1) % 26) + (upper ? 65 : 97);
                    return String.fromCharCode(code);
                  };
                  const fmt = (n: number) => {
                    if (labelStyle === 'D') return `${p}${n}`;
                    if (labelStyle === 'r') return `${p}${toRoman(n, false)}`;
                    if (labelStyle === 'R') return `${p}${toRoman(n, true)}`;
                    if (labelStyle === 'a') return `${p}${toAlpha(n, false)}`;
                    if (labelStyle === 'A') return `${p}${toAlpha(n, true)}`;
                    return p || '(none)';
                  };
                  return labelStyle === ''
                    ? `(${fmt(1)})`
                    : `(${fmt(s)}, ${fmt(s + 1)}, ${fmt(s + 2)}, ...)`;
                })()}
              </span>
            </div>
          </fieldset>

          <div className="flex justify-end gap-2 pt-1">
            <Button
              variant="ghost"
              type="button"
              disabled={savingPageLabels}
              onClick={() => setShowLabelPagesModal(false)}
              className="text-xs font-semibold"
            >
              Cancel
            </Button>
            <Button type="submit" disabled={savingPageLabels} className="text-xs font-semibold">
              {savingPageLabels ? 'Applying...' : 'OK'}
            </Button>
          </div>
        </form>
      </Modal>

    </div>
  );
}
