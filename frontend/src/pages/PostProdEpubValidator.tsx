import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Edit,
  Filter,
  FolderOpen,
  Layers,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Upload,
  User as UserIcon,
  XCircle,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { Select } from '@/components/ui/Select';
import { Input } from '@/components/ui/Input';
import { toast } from '@/store/useToastStore';
import { useDocumentTitle } from '@/hooks/useDocumentTitle';
import { useSessionStore } from '@/stores/sessionStore';
import { useRBAC } from '@/hooks/useRBAC';
import { getUserDisplayName } from '@/utils/userUtils';
import { formatDateTime } from '@/utils/dateUtils';
import {
  listProjects,
  createProject,
  updateProject,
  deleteProject,
  type EvProject,
} from '@/api/epubValidator';
import { usersApi, type User } from '@/api/users';

interface ClientCompany {
  id: number;
  company: string;
  division: string;
  logo_url?: string | null;
}

function isAdminUser(u: User): boolean {
  const role = (u.role || '').toLowerCase();
  const addRoles = (u.additional_roles || []).map((r) => r.toLowerCase());
  return (
    role === 'admin' ||
    role === 'super_admin' ||
    addRoles.includes('admin') ||
    addRoles.includes('super_admin')
  );
}

function isAccessibilityMember(u: User): boolean {
  const teamMatch = (u.team || '').toLowerCase().includes('accessibility');
  const addTeamMatch = (u.additional_teams || []).some((t) =>
    t.toLowerCase().includes('accessibility'),
  );
  return teamMatch || addTeamMatch;
}

function userHasClientAccess(
  u: User,
  clientName?: string | null,
  clientCode?: string | null,
): boolean {
  const access = u.customer_access || [];
  if (access.some((a) => a === '*' || a.toLowerCase() === 'all')) return true;
  const cName = (clientName || '').trim().toLowerCase();
  const cCode = (clientCode || '').trim().toLowerCase();
  return access.some((a) => {
    const val = a.trim().toLowerCase();
    return (cName && val === cName) || (cCode && val === cCode);
  });
}

// ── Validation Badge ──────────────────────────────────────────────────────────

function ValidationBadge({ status }: { status: string | null }) {
  if (!status) {
    return (
      <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-muted/20 text-muted">
        Not Validated
      </span>
    );
  }
  if (status === 'pass' || status === 'validated') {
    return (
      <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 border border-emerald-500/20">
        Passed
      </span>
    );
  }
  return (
    <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-red-500/10 text-red-600 border border-red-500/20">
      Failed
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
  project: EvProject;
  users: User[];
  onDelete: (id: number) => void;
  onEdit: (project: EvProject) => void;
  onRefresh: () => void;
}

function ProjectCard({ project, users, onDelete, onEdit, onRefresh }: ProjectCardProps) {
  const navigate = useNavigate();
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

    navigate(`/post-production/epub-validator/${project.id}`);
  };

  const handleAssigneeChange = async (newAssignee: string) => {
    try {
      await updateProject(project.id, { assignee: newAssignee });
      const displayName = newAssignee
        ? (users.find(u => u.user_name === newAssignee)?.first_name || users.find(u => u.user_name === newAssignee)?.last_name
          ? `${users.find(u => u.user_name === newAssignee)?.first_name || ''} ${users.find(u => u.user_name === newAssignee)?.last_name || ''}`.trim()
          : newAssignee)
        : 'Unassigned';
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
      className="p-4 rounded-xl border bg-card border-border cursor-pointer shadow-sm hover:shadow-md transition-all duration-500 flex flex-col justify-between"
    >
      <div>
        {/* Header row */}
        <div className="flex justify-between items-start gap-2">
          <div className="min-w-0">
            <h3
              className="font-semibold text-sm text-text truncate m-0"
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
              onClick={(e) => {
                e.stopPropagation();
                onEdit(project);
              }}
              className="text-muted hover:text-primary transition-colors p-1 rounded hover:bg-primary/10"
              title="Edit Project Details (eISBN, Copyright Year)"
            >
              <Edit size={14} />
            </button>
            {isTeamLead && (
              <button
                  onClick={(e) => {
                    e.stopPropagation();
                    onDelete(project.id);
                  }}
                  className="text-muted hover:text-red-500 transition-colors p-1 rounded hover:bg-red-50 dark:hover:bg-red-950/30"
                  title="Delete Project"
                >
                  <Trash2 size={14} />
                </button>
              )}
            <ChevronRight size={16} className="shrink-0 mt-0.5 transition-colors text-muted" />
          </div>
        </div>

        {/* eISBN, Copyright & Language Badges */}
        {(project.eisbn || project.copyright_year || project.language) && (
          <div className="mt-2 flex items-center gap-1.5 flex-wrap text-[10px]">
            {project.eisbn && (
              <span className="font-mono bg-primary/10 text-primary border border-primary/20 px-1.5 py-0.5 rounded font-bold">
                eISBN: {project.eisbn}
              </span>
            )}
            {project.copyright_year && (
              <span className="font-mono bg-amber-500/10 text-amber-600 border border-amber-500/20 px-1.5 py-0.5 rounded font-bold">
                © {project.copyright_year}
              </span>
            )}
            {project.language && (
              <span className="font-mono uppercase bg-emerald-500/10 text-emerald-600 border border-emerald-500/20 px-1.5 py-0.5 rounded font-bold" title={`Language: ${project.language}`}>
                {project.language}
              </span>
            )}
          </div>
        )}

        {/* Assignee + Status badge row */}
        <div className="mt-3 flex items-center justify-between text-[11px] gap-2">
          <div className="flex items-center gap-1 text-muted min-w-0 flex-1" onClick={(e) => e.stopPropagation()}>
            <UserIcon size={12} className="text-muted/70 shrink-0" />
            <AssigneeDropdown
              value={project.assignee || ''}
              onChange={handleAssigneeChange}
              users={users.filter(
                (u) =>
                  u.active_status &&
                  (isAdminUser(u) ||
                    (isAccessibilityMember(u) &&
                      userHasClientAccess(u, project.client, project.client_code))),
              )}
            />
          </div>
          <div className="shrink-0">
            <ValidationBadge status={project.validation_status} />
          </div>
        </div>

        {/* Progress bar visual indicator */}
        <div className="mt-3">
          <div className="flex items-center justify-between text-[10px] text-muted font-bold mb-1">
            <span>Files</span>
            <span>{project.total_files} Files</span>
          </div>
          <div className="h-1.5 w-full bg-border rounded-full overflow-hidden">
            <div
              className="h-full bg-primary transition-all duration-500 rounded-full"
              style={{
                width: project.validation_status === 'pass' || project.validation_status === 'validated' ? '100%' : '0%',
              }}
            />
          </div>
        </div>
      </div>

      {/* Footer */}
      <div className="mt-4 pt-2.5 border-t border-border/60 flex items-center justify-between text-[10px] text-muted font-medium">
        <span>
          Created: {formatDateTime(project.uploaded_at)}
        </span>
        <span>
          {project.validation_status === 'pass' || project.validation_status === 'validated' ? '100% Done' : '0% Done'}
        </span>
      </div>
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export function PostProdEpubValidator() {
  useDocumentTitle('EPUB Validator — S4Carlisle CMS');
  const navigate = useNavigate();
  const viewer = useSessionStore((s) => s.viewer);
  const { isTeamLead, isAdmin } = useRBAC();

  const [projects, setProjects] = useState<EvProject[]>([]);
  const [clients, setClients] = useState<ClientCompany[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);

  // Modal
  const [showAddModal, setShowAddModal] = useState(false);
  const [projectToDelete, setProjectToDelete] = useState<number | null>(null);

  // Form fields
  const [selectedClientId, setSelectedClientId] = useState('');
  const [clientCode, setClientCode] = useState('');
  const [projectName, setProjectName] = useState('');
  const [eisbn, setEisbn] = useState('');
  const [copyrightYear, setCopyrightYear] = useState('');
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Edit Modal State
  const [editingProject, setEditingProject] = useState<EvProject | null>(null);
  const [editEisbn, setEditEisbn] = useState('');
  const [editCopyrightYear, setEditCopyrightYear] = useState('');
  const [editAssignee, setEditAssignee] = useState('');
  const [savingEdit, setSavingEdit] = useState(false);

  // Filters
  const [searchParams, setSearchParams] = useSearchParams();
  const activeClientParam = searchParams.get('client');
  const setActiveClient = (clientKey: string | null) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (clientKey === null) {
        next.delete('client');
      } else {
        next.set('client', clientKey);
      }
      return next;
    });
  };
  const [brokenLogos, setBrokenLogos] = useState<Record<string, boolean>>({});
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [assigneeFilter, setAssigneeFilter] = useState('all');

  // ── Data fetching ───────────────────────────────────────────────────────

  const fetchProjects = useCallback(async () => {
    try {
      const data = await listProjects();
      // Hide BOD jobs from general EPUB Validator UI; they are only accessed directly through BOD pages
      const nonBodProjects = data.filter(
        (p) =>
          (p.client_code ?? '').toUpperCase() !== 'BOD' &&
          (p.client ?? '').toLowerCase() !== 'books on demand'
      );
      setProjects(nonBodProjects);
    } catch {
      /* silent */
    }
  }, []);

  const fetchClients = useCallback(async () => {
    try {
      const res = await fetch('/api/v2/clients/active');
      if (res.ok) {
        const data = await res.json();
        setClients(data.sort((a: any, b: any) => (a.company || '').localeCompare(b.company || '')));
      }
    } catch {
      /* silent */
    }
  }, []);

  const fetchUsers = useCallback(async () => {
    try {
      const uList = await usersApi.list();
      setUsers(uList);
    } catch (err) {
      console.error('Failed to fetch users', err);
    }
  }, []);

  useEffect(() => {
    setLoading(true);
    Promise.all([fetchProjects(), fetchClients(), fetchUsers()]).finally(() => {
      setLoading(false);
    });
  }, [fetchProjects, fetchClients, fetchUsers]);

  // ── Derived metrics ─────────────────────────────────────────────────────

  const clientGroups = React.useMemo(() => {
    const map = new Map<
      string,
      {
        client: string;
        client_code: string;
        projects: EvProject[];
        completedCount: number;
        failedCount: number;
        pendingCount: number;
      }
    >();
    for (const p of projects) {
      const key = p.client || 'Unknown Client';
      let group = map.get(key);
      if (!group) {
        group = {
          client: key,
          client_code: p.client_code || '',
          projects: [],
          completedCount: 0,
          failedCount: 0,
          pendingCount: 0,
        };
        map.set(key, group);
      }
      if (!group.client_code && p.client_code) {
        group.client_code = p.client_code;
      }
      group.projects.push(p);
      if (p.validation_status === 'pass' || p.validation_status === 'validated') {
        group.completedCount += 1;
      } else if (p.validation_status === 'fail' || p.validation_status === 'failed') {
        group.failedCount += 1;
      } else {
        group.pendingCount += 1;
      }
    }
    const allGroups = Array.from(map.values()).sort((a, b) => a.client.localeCompare(b.client));
    const currentUser = users.find((u) => u.user_name === viewer?.username);
    if (
      !isAdmin &&
      currentUser &&
      currentUser.customer_access.length > 0 &&
      !currentUser.customer_access.some((a) => a === '*' || a.toLowerCase() === 'all')
    ) {
      return allGroups.filter((g) =>
        userHasClientAccess(currentUser, g.client, g.client_code),
      );
    }
    return allGroups;
  }, [projects, users, viewer?.username, isAdmin]);

  const activeClient = React.useMemo(() => {
    if (!activeClientParam) return null;
    const paramLower = activeClientParam.toLowerCase();
    const matched = clientGroups.find(
      (g) =>
        (g.client_code && g.client_code.toLowerCase() === paramLower) ||
        g.client.toLowerCase() === paramLower,
    );
    return matched ? matched.client : activeClientParam;
  }, [activeClientParam, clientGroups]);

  const clientProjects = React.useMemo(
    () =>
      activeClient !== null
        ? projects.filter((p) => (p.client || 'Unknown Client') === activeClient)
        : projects,
    [projects, activeClient],
  );

  const totalProjects = clientProjects.length;
  const completedProjects = clientProjects.filter(
    (p) => p.validation_status === 'pass' || p.validation_status === 'validated',
  ).length;

  // ── Filters ─────────────────────────────────────────────────────────────

  const statusOptions = Array.from(
    new Set(clientProjects.map((p) => p.validation_status ?? 'Active')),
  ).sort();
  const assigneeOptions = Array.from(
    new Set(clientProjects.map((p) => p.assignee).filter((a): a is string => !!a)),
  ).sort();

  const filteredClients = clientGroups.filter((g) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    return (
      g.client.toLowerCase().includes(q) ||
      g.client_code.toLowerCase().includes(q)
    );
  });

  const filteredProjects = projects.filter((p) => {
    if (activeClient !== null && (p.client || 'Unknown Client') !== activeClient) {
      return false;
    }
    const q = searchQuery.trim().toLowerCase();
    const matchSearch =
      !q ||
      p.project_name.toLowerCase().includes(q) ||
      p.client.toLowerCase().includes(q) ||
      (p.client_code ?? '').toLowerCase().includes(q) ||
      (p.eisbn ?? '').toLowerCase().includes(q) ||
      (p.copyright_year ?? '').toLowerCase().includes(q);
    const vs = p.validation_status ?? 'Active';
    const matchStatus = statusFilter === 'all' || vs === statusFilter;
    const matchAssignee =
      assigneeFilter === 'all' ||
      (assigneeFilter === 'unassigned' ? !p.assignee : p.assignee === assigneeFilter);
    return matchSearch && matchStatus && matchAssignee;
  });

  const hasActiveFilters =
    searchQuery.trim() !== '' || statusFilter !== 'all' || assigneeFilter !== 'all';

  const clearFilters = () => {
    setSearchQuery('');
    setStatusFilter('all');
    setAssigneeFilter('all');
  };

  // ── Create project ───────────────────────────────────────────────────────

  const selectedClient = clients.find((c) => String(c.id) === selectedClientId);

  const handleClientChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    setSelectedClientId(e.target.value);
    const client = clients.find((c) => String(c.id) === e.target.value);
    setClientCode(client?.division ?? '');
  };

  const handleAddProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedClient || !projectName.trim() || !zipFile) return;

    setUploading(true);
    setErrorMsg(null);

    const form = new FormData();
    form.append('client', selectedClient.company);
    form.append('client_code', clientCode);
    form.append('project_name', projectName.trim());
    if (eisbn.trim()) form.append('eisbn', eisbn.trim());
    if (copyrightYear.trim()) form.append('copyright_year', copyrightYear.trim());
    form.append('file', zipFile);

    try {
      await createProject(form);
      toast.success('Project created successfully');
      setShowAddModal(false);
      resetForm();
      fetchProjects();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  const resetForm = () => {
    setSelectedClientId('');
    setClientCode('');
    setProjectName('');
    setEisbn('');
    setCopyrightYear('');
    setZipFile(null);
    setErrorMsg(null);
  };

  // ── Edit project ─────────────────────────────────────────────────────────

  const handleStartEdit = (proj: EvProject) => {
    setEditingProject(proj);
    setEditEisbn(proj.eisbn || '');
    setEditCopyrightYear(proj.copyright_year || '');
    setEditAssignee(proj.assignee || '');
  };

  const handleSaveEditProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingProject) return;

    setSavingEdit(true);
    try {
      await updateProject(editingProject.id, {
        eisbn: editEisbn,
        copyright_year: editCopyrightYear,
        assignee: editAssignee,
      });
      toast.success('Project details updated successfully');
      setEditingProject(null);
      fetchProjects();
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : 'Failed to update project');
    } finally {
      setSavingEdit(false);
    }
  };

  // ── Delete project ───────────────────────────────────────────────────────

  const handleDelete = async () => {
    if (!projectToDelete) return;
    const targetId = projectToDelete;
    // Optimistically update list so project disappears immediately
    setProjects((prev) => prev.filter((p) => p.id !== targetId));
    setProjectToDelete(null);

    try {
      await deleteProject(targetId);
      toast.success('Project deleted successfully');
      fetchProjects();
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : 'Failed to delete project');
      fetchProjects();
    }
  };

  // ── Render ───────────────────────────────────────────────────────────────

  return (
    <div className="space-y-6 max-w-7xl mx-auto p-6 text-text">
      {/* Header */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={() => {
              if (activeClient !== null) {
                setActiveClient(null);
                clearFilters();
              } else {
                navigate('/post-production');
              }
            }}
            className="p-2 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors"
            title={activeClient !== null ? 'Back to Clients' : 'Back to Post Production'}
          >
            <ArrowLeft size={18} />
          </button>
          <div className="flex items-center gap-3">
            <div className="p-2 bg-accent rounded-lg">
              <FolderOpen size={20} className="text-primary" />
            </div>
            <div>
              <h1 className="text-xl font-bold font-serif text-text m-0">
                {activeClient !== null ? activeClient : 'EPUB Validator'}
              </h1>
              <p className="text-sm text-muted">
                {activeClient !== null
                  ? `${filteredProjects.length} project${filteredProjects.length !== 1 ? 's' : ''}`
                  : `${clientGroups.length} client${clientGroups.length !== 1 ? 's' : ''} · ${totalProjects} project${totalProjects !== 1 ? 's' : ''}`}
              </p>
            </div>
          </div>
        </div>

        {isTeamLead && activeClient !== null && (
          <Button
              onClick={() => {
                if (activeClient !== null) {
                  const matched = clients.find(
                    (c) => c.company.toLowerCase() === activeClient.toLowerCase(),
                  );
                  if (matched) {
                    setSelectedClientId(String(matched.id));
                    setClientCode(matched.division || '');
                  }
                }
                setShowAddModal(true);
              }}
              leftIcon={<Plus size={15} />}
            >
              Create Project
            </Button>
          )}
      </div>

      {/* Metrics */}
      {activeClient !== null && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="bg-card border border-border/70 rounded-xl p-4 flex items-center gap-3">
            <div className="p-2 bg-primary/10 text-primary rounded-lg">
              <Layers size={18} />
            </div>
            <div>
              <span className="text-[10px] text-muted font-bold uppercase tracking-wider block">
                Total Projects
              </span>
              <span className="text-lg font-bold text-text">{totalProjects}</span>
            </div>
          </div>

          <div className="bg-card border border-border/70 rounded-xl p-4 flex items-center gap-3">
            <div className="p-2 bg-emerald-500/10 text-emerald-600 rounded-lg">
              <CheckCircle2 size={18} />
            </div>
            <div>
              <span className="text-[10px] text-muted font-bold uppercase tracking-wider block">
                Fully Completed
              </span>
              <span className="text-lg font-bold text-text">
                {completedProjects}{' '}
                <span className="text-xs font-normal text-muted">projects</span>
              </span>
            </div>
          </div>

          <div className="bg-card border border-border/70 rounded-xl p-4 flex items-center gap-3">
            <div className="p-2 bg-amber-500/10 text-amber-600 rounded-lg">
              <RefreshCw size={18} />
            </div>
            <div>
              <span className="text-[10px] text-muted font-bold uppercase tracking-wider block">
                Overall Progress
              </span>
              <span className="text-lg font-bold text-text">
                {totalProjects > 0 ? Math.round((completedProjects / totalProjects) * 100) : 0}%{' '}
                <span className="text-xs font-normal text-muted">
                  ({completedProjects}/{totalProjects} proj)
                </span>
              </span>
            </div>
          </div>
        </div>
      )}

      {/* Filter bar */}
      {projects.length > 0 && activeClient === null && (
        <div className="relative w-full">
            <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search clients…"
              className="w-full bg-card border border-border rounded-lg pl-8 pr-3 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors placeholder:text-muted/50"
            />
          </div>
      )}

          {projects.length > 0 && activeClient !== null && (
            <div className="flex flex-col sm:flex-row sm:items-center gap-2.5">
              <div className="relative flex-1 min-w-[180px]">
                <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search by project or customer…"
                  className="w-full bg-card border border-border rounded-lg pl-8 pr-3 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors placeholder:text-muted/50"
                />
              </div>

              <div className="flex items-center gap-2">
                <Filter size={13} className="text-muted shrink-0" />
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="bg-card border border-border rounded-lg px-2.5 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors"
                >
                  <option value="all">All statuses</option>
                  {statusOptions.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>

                <select
                  value={assigneeFilter}
                  onChange={(e) => setAssigneeFilter(e.target.value)}
                  className="bg-card border border-border rounded-lg px-2.5 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors"
                >
                  <option value="all">All assignees</option>
                  <option value="unassigned">Unassigned</option>
                  {assigneeOptions.map((a) => {
                    const matchedUser = users.find((u) => u.user_name === a);
                    const displayName = matchedUser?.first_name || matchedUser?.last_name
                      ? `${matchedUser.first_name || ''} ${matchedUser.last_name || ''}`.trim()
                      : a;
                    return (
                      <option key={a} value={a}>
                        {displayName}
                      </option>
                    );
                  })}
                </select>

                {hasActiveFilters && (
                  <button
                    onClick={clearFilters}
                    className="text-xs text-primary hover:underline font-semibold whitespace-nowrap"
                  >
                    Clear filters
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Grid / empty state */}
          {loading ? (
            <div className="text-center py-16 text-muted text-sm">Loading…</div>
          ) : projects.length === 0 ? (
            <div className="text-center py-16 text-muted border border-dashed border-border rounded-xl bg-card/10">
              <p className="text-xs font-medium">No projects added yet</p>
              <button
                onClick={() => setShowAddModal(true)}
                className="mt-2 text-xs text-primary hover:underline font-bold"
              >
                Create first project
              </button>
            </div>
          ) : activeClient === null ? (
            filteredClients.length === 0 ? (
              <div className="text-center py-16 text-muted border border-dashed border-border rounded-xl bg-card/10">
                <p className="text-xs font-medium">No clients match your search</p>
                <button
                  onClick={() => setSearchQuery('')}
                  className="mt-2 text-xs text-primary hover:underline font-bold"
                >
                  Clear search
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4 sm:gap-5">
                {filteredClients.map((group, idx) => {
                  const matchedClient = clients.find(
                    (c) =>
                      c.company.toLowerCase() === group.client.toLowerCase() ||
                      (group.client_code && c.division?.toLowerCase() === group.client_code.toLowerCase()),
                  );
                  const logoUrl =
                    !brokenLogos[group.client] && matchedClient?.logo_url
                      ? matchedClient.logo_url
                      : null;
                  const initials = group.client
                    .split(/\s+/)
                    .filter(Boolean)
                    .slice(0, 2)
                    .map((w) => w[0]?.toUpperCase() || '')
                    .join('');
                  const progressPct =
                    group.projects.length > 0
                      ? Math.round((group.completedCount / group.projects.length) * 100)
                      : 0;
                  const bannerBg = [
                    'bg-purple-50/80',
                    'bg-emerald-50/80',
                    'bg-rose-50/80',
                    'bg-sky-50/80',
                  ][idx % 4];

                  return (
                    <div
                      key={group.client}
                      onClick={() => {
                        setActiveClient(group.client_code || group.client);
                        clearFilters();
                      }}
                      className="group bg-card border border-border/80 rounded-xl overflow-hidden hover:border-primary/50 hover:shadow-md transition-all cursor-pointer flex flex-col"
                    >
                      <div className={`h-32 ${bannerBg} flex items-center justify-center p-4`}>
                        {logoUrl ? (
                          <img
                            src={logoUrl}
                            alt={group.client}
                            onError={() =>
                              setBrokenLogos((prev) => ({ ...prev, [group.client]: true }))
                            }
                            className="max-h-20 max-w-[80%] object-contain"
                          />
                        ) : (
                          <div className="w-14 h-14 rounded-full bg-white/90 text-primary font-bold text-lg flex items-center justify-center shadow-sm border border-border/40">
                            {initials || <FolderOpen size={22} />}
                          </div>
                        )}
                      </div>

                      <div className="p-4 text-center bg-card border-t border-border/40 flex-1 flex flex-col justify-center">
                        <h3 className="text-sm font-bold text-text truncate group-hover:text-primary transition-colors">
                          {group.client}
                        </h3>
                        {group.client_code && (
                          <p className="text-xs text-muted mt-0.5 font-medium">
                            {group.client_code}
                          </p>
                        )}
                        <div className="flex items-center justify-center mt-2.5 text-[11px] text-muted">
                          <span>
                            <strong className="text-text">{group.projects.length}</strong>{' '}
                            project{group.projects.length !== 1 ? 's' : ''}
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )
          ) : filteredProjects.length === 0 ? (
            <div className="text-center py-16 text-muted border border-dashed border-border rounded-xl bg-card/10">
              <p className="text-xs font-medium">No projects match the current filters</p>
              <button
                onClick={clearFilters}
                className="mt-2 text-xs text-primary hover:underline font-bold"
              >
                Clear filters
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4 sm:gap-5">
              {filteredProjects.map((proj) => (
                <ProjectCard
                  key={proj.id}
                  project={proj}
                  users={users}
                  onDelete={(id) => setProjectToDelete(id)}
                  onEdit={handleStartEdit}
                  onRefresh={fetchProjects}
                />
              ))}
            </div>
          )}

          {/* ── Add Project Modal ─────────────────────────────────────────────────── */}
          {showAddModal && (
            <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 z-50 animate-in fade-in duration-200">
              <div className="bg-card border border-border rounded-xl max-w-lg w-full max-h-[90vh] overflow-y-auto p-4 sm:p-6 shadow-xl space-y-4">
                {/* Modal header */}
                <div className="flex justify-between items-start border-b border-border/60 pb-2">
                  <div>
                    <h3 className="text-base font-bold text-text m-0">Add New Project</h3>
                    <p className="text-[10px] text-muted mt-0.5">
                      Upload a ZIP package with book files
                    </p>
                  </div>
                  <button
                    onClick={() => {
                      setShowAddModal(false);
                      resetForm();
                    }}
                    className="text-muted hover:text-text transition-colors p-1"
                  >
                    <XCircle size={18} />
                  </button>
                </div>

                <form onSubmit={handleAddProject} className="space-y-4">
                  {/* Client */}
                  {activeClient !== null ? (
                    <Input
                      id="clientId"
                      label="Client Name"
                      value={activeClient}
                      disabled
                    />
                  ) : (
                    <Select
                      id="clientId"
                      label="Client Name"
                      value={selectedClientId}
                      onChange={(e) => handleClientChange(e)}
                      options={clients.map((c) => ({ label: c.company, value: String(c.id) }))}
                      placeholder="Select Client"
                      required
                    />
                  )}

                  {/* Client code */}
                  <Input
                    id="clientCode"
                    label="Client Code"
                    value={clientCode}
                    onChange={(e) => setClientCode(e.target.value)}
                    placeholder="e.g. ASPEN0503"
                    disabled={activeClient !== null}
                    required
                  />

                  {/* Project name */}
                  <Input
                    id="projectName"
                    label="Project Name / Code"
                    value={projectName}
                    onChange={(e) => setProjectName(e.target.value)}
                    placeholder="e.g. Biology Vol 2"
                    required
                  />

                  {/* Optional eISBN & Copyright Year */}
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-[10px] font-bold text-muted uppercase tracking-wider mb-1.5">
                        eISBN <span className="text-muted/60 font-normal">(Optional)</span>
                      </label>
                      <input
                        type="text"
                        value={eisbn}
                        onChange={(e) => setEisbn(e.target.value)}
                        placeholder="e.g. 9798894107530"
                        className="w-full bg-background border border-border rounded-lg px-3 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors placeholder:text-muted/40 font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold text-muted uppercase tracking-wider mb-1.5">
                        Copyright Year <span className="text-muted/60 font-normal">(Optional)</span>
                      </label>
                      <input
                        type="text"
                        value={copyrightYear}
                        onChange={(e) => setCopyrightYear(e.target.value)}
                        placeholder="e.g. 2027"
                        className="w-full bg-background border border-border rounded-lg px-3 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors placeholder:text-muted/40 font-mono"
                      />
                    </div>
                  </div>

                  {/* ZIP upload */}
                  <div>
                    <label className="block text-[10px] font-bold text-muted uppercase tracking-wider mb-1.5">
                      Upload Book ZIP Package
                    </label>
                    <div className="border border-dashed border-border hover:border-primary/60 rounded-lg p-5 text-center cursor-pointer transition-colors bg-background/50">
                      <input
                        type="file"
                        accept=".zip"
                        onChange={(e) => setZipFile(e.target.files?.[0] ?? null)}
                        className="hidden"
                        id="zip-upload"
                        required
                      />
                      <label htmlFor="zip-upload" className="cursor-pointer space-y-1.5 block">
                        <Upload className="mx-auto text-muted/80" size={22} />
                        <p className="text-xs font-semibold text-text">Click to choose ZIP Package</p>
                        <p className="text-[9px] text-muted">Supports .zip containing EPUB & PDF files</p>
                      </label>
                    </div>
                    {zipFile && (
                      <div className="mt-2 bg-background border border-border rounded-lg p-2 text-xs text-muted flex items-center justify-between">
                        <span className="truncate max-w-[280px] font-medium text-text">{zipFile.name}</span>
                        <button
                          type="button"
                          onClick={() => setZipFile(null)}
                          className="text-red-600 hover:text-red-500 font-bold text-[10px]"
                        >
                          Remove
                        </button>
                      </div>
                    )}
                  </div>

                  {errorMsg && (
                    <p className="text-xs text-red-500 bg-red-500/10 rounded-lg px-3 py-2">
                      {errorMsg}
                    </p>
                  )}

                  <div className="pt-2 flex justify-end gap-2.5">
                    <button
                      type="button"
                      onClick={() => {
                        setShowAddModal(false);
                        resetForm();
                      }}
                      className="px-3.5 py-1.5 bg-background border border-border hover:bg-accent text-text font-bold rounded-lg transition-colors text-xs"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={uploading || !selectedClientId || !projectName.trim() || !zipFile}
                      className="px-3.5 py-1.5 bg-primary text-primary-foreground font-bold rounded-lg hover:bg-primary/95 transition-colors disabled:opacity-45 disabled:cursor-not-allowed flex items-center gap-1.5 text-xs"
                    >
                      {uploading ? 'Processing ZIP...' : 'Create Project'}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}

          {/* ── Edit Project Modal ─────────────────────────────────────────────────── */}
          {editingProject && (
            <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 z-50 animate-in fade-in duration-200">
              <div className="bg-card border border-border rounded-xl max-w-md w-full p-4 sm:p-6 shadow-xl space-y-4">
                {/* Modal header */}
                <div className="flex justify-between items-start border-b border-border/60 pb-2">
                  <div>
                    <h3 className="text-base font-bold text-text m-0">Edit Project Details</h3>
                    <p className="text-[11px] text-muted mt-0.5 font-medium">
                      {editingProject.project_name} ({editingProject.client})
                    </p>
                  </div>
                  <button
                    onClick={() => setEditingProject(null)}
                    className="text-muted hover:text-text transition-colors p-1"
                  >
                    <XCircle size={18} />
                  </button>
                </div>

                <form onSubmit={handleSaveEditProject} className="space-y-3.5">
                  {/* eISBN */}
                  <div>
                    <label className="block text-[10px] font-bold text-muted uppercase tracking-wider mb-1.5">
                      eISBN (Print / Digital ISBN)
                    </label>
                    <input
                      type="text"
                      value={editEisbn}
                      onChange={(e) => setEditEisbn(e.target.value)}
                      placeholder="e.g. 9798894107530"
                      className="w-full bg-background border border-border rounded-lg px-3 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors font-mono placeholder:text-muted/40"
                    />
                  </div>

                  {/* Copyright Year */}
                  <div>
                    <label className="block text-[10px] font-bold text-muted uppercase tracking-wider mb-1.5">
                      Copyright Year
                    </label>
                    <input
                      type="text"
                      value={editCopyrightYear}
                      onChange={(e) => setEditCopyrightYear(e.target.value)}
                      placeholder="e.g. 2027"
                      className="w-full bg-background border border-border rounded-lg px-3 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors font-mono placeholder:text-muted/40"
                    />
                  </div>

                  {/* Assignee */}
                  <div>
                    <label className="block text-[10px] font-bold text-muted uppercase tracking-wider mb-1.5">
                      Assigned User
                    </label>
                    <select
                      value={editAssignee}
                      onChange={(e) => setEditAssignee(e.target.value)}
                      className="w-full bg-background border border-border rounded-lg px-3 py-2 text-xs text-text focus:outline-none focus:border-primary transition-colors"
                    >
                      <option value="">Unassigned</option>
                      {users
                        .filter(
                          (u) =>
                            u.active_status &&
                            (isAdminUser(u) ||
                              (isAccessibilityMember(u) &&
                                userHasClientAccess(
                                  u,
                                  editingProject.client,
                                  editingProject.client_code,
                                ))),
                        )
                        .map((u) => (
                        <option key={u.id} value={u.user_name}>
                          {u.first_name || u.last_name ? `${u.first_name || ''} ${u.last_name || ''}`.trim() : u.user_name}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="pt-2 flex justify-end gap-2.5">
                    <button
                      type="button"
                      onClick={() => setEditingProject(null)}
                      className="px-3.5 py-1.5 bg-background border border-border hover:bg-accent text-text font-bold rounded-lg transition-colors text-xs"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={savingEdit}
                      className="px-3.5 py-1.5 bg-primary text-primary-foreground font-bold rounded-lg hover:bg-primary/95 transition-colors disabled:opacity-45 disabled:cursor-not-allowed flex items-center gap-1.5 text-xs"
                    >
                      {savingEdit ? 'Saving...' : 'Save Changes'}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}

          {/* ── Delete Confirm Modal ───────────────────────────────────────────── */}
          {projectToDelete && (
            <Modal
              isOpen
              onClose={() => setProjectToDelete(null)}
              title="Delete Project"
              description="Are you sure you want to delete this project? This will remove it from the dashboard."
              confirmLabel="Delete"
              onConfirm={handleDelete}
            />
          )}
        </div>
      );
}
