import { useState, useMemo, useEffect, useRef } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ArrowLeft,
  FileCode2,
  Braces,
  Image as ImageIcon,
  Play,
  Loader2,
  BookOpen,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Clock,
  Download,
  ShieldCheck,
  CheckSquare,
  Eye,
  Paperclip,
  EyeOff,
  User,
  LayoutGrid,
  List,
  BookMarked,
  X as XIcon,
  Type,
  RefreshCcw,
  Bookmark,
  FileText,
  Info as InfoIcon,
  ChevronRight,
  ChevronDown,
  Check,
} from 'lucide-react';
import * as DropdownMenu from '@radix-ui/react-dropdown-menu';
import { XHTMLCard, xhtmlCardVariants } from '@/components/epub_validator/XHTMLCard';
import { ValidationDetailModal } from '@/components/epub_validator/ValidationDetailModal';
import { AccessibilityReportModal } from '@/components/epub_validator/AccessibilityReportModal';
import { EpubCheckReportModal } from '@/components/epub_validator/EpubCheckReportModal';
import type { Tab as ModalTab } from '@/components/epub_validator/ValidationDetailModal';
import { FileClassificationSetup } from '@/components/epub_validator/FileClassificationSetup';
import { EmptyState } from '@/components/ui/EmptyState';
import { Button } from '@/components/ui/Button';
import { Card, CardBody } from '@/components/ui/Card';
import { toast } from '@/store/useToastStore';
import { useSessionStore } from '@/stores/sessionStore';
import { useUsersStore } from '@/stores/usersStore';
import api from '@/api/client';
import {
  getFiles,
  validateFolder,
  validateFile,
  startValidation,
  pollTaskStatus,
  type ValidationProgress,
  exportEpub,
  exportQaReport,
  getCachedAceReport,
  runAceReport,
  getCachedEpubCheckReport,
  runEpubCheckReport,
  type EpubCheckReport,
  listProjects,
  getLatestValidation,
  type EvProject,
  getEpubSummary,
  type EpubSummary,
  getCategories,
} from '@/api/epubValidator';
import { useEpubBookStore } from '@/hooks/useEpubBookStore';
import { cn, formatDate, titleCase } from '@/utils/epubValidatorUtils';
import type { AceReport, ValidationApiResponse, XHTMLFile, XHTMLFileStatus } from '@/types/epubValidator';

// ─── Stagger animation ────────────────────────────────────────────────────────

const containerVariants = {
  hidden: {},
  show: { transition: { staggerChildren: 0.04, delayChildren: 0.05 } },
};

// ─── Stat card ────────────────────────────────────────────────────────────────

interface StatCardProps {
  label: string;
  value: number;
  total: number;
  icon: React.ComponentType<{ className?: string }>;
  barColor: string;
  valueColor: string;
  isActive?: boolean;
  onClick?: () => void;
}

function StatCard({ label, value, total, icon: Icon, barColor, valueColor, isActive, onClick }: StatCardProps) {
  const pct = total > 0 ? Math.round((value / total) * 100) : 0;
  return (
    <Card
      onClick={onClick}
      className={cn(
        'overflow-hidden shadow-xs border border-border/80',
        onClick && 'cursor-pointer transition-all duration-150',
        onClick && !isActive && 'hover:shadow-sm hover:-translate-y-0.5 bg-card',
        isActive && 'ring-2 ring-primary bg-card shadow-sm -translate-y-0.5',
      )}
    >
      <CardBody className="p-3">
        <div className="flex items-center justify-between mb-1">
          <p className="text-[9px] font-bold uppercase tracking-wider text-muted-foreground">
            {label}
          </p>
          <Icon className={cn('w-3.5 h-3.5', valueColor)} />
        </div>
        <p className={cn('text-xl font-bold font-serif tabular-nums leading-tight', valueColor)}>{value}</p>
        <div className="mt-2 h-1 w-full rounded-full bg-muted overflow-hidden">
          <motion.div
            className={cn('h-full rounded-full', barColor)}
            initial={{ width: 0 }}
            animate={{ width: `${pct}%` }}
            transition={{ duration: 0.6, ease: 'easeOut', delay: 0.1 }}
          />
        </div>
      </CardBody>
    </Card>
  );
}

// ─── Skeleton grid ────────────────────────────────────────────────────────────

function SkeletonGrid() {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
      {Array.from({ length: 8 }).map((_, i) => (
        <div key={i} className="animate-pulse bg-muted rounded-xl h-44 sm:h-48 md:h-52" />
      ))}
    </div>
  );
}

// ─── Page ────────────────────────────────────────────────────────────────────

export function PostProdEpubValidatorFiles() {
  const params = useParams<{ projectId?: string; folderName?: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const fromSource = searchParams.get('from');
  const bodJobId = searchParams.get('bodJobId');

  const handleBack = () => {
    if (fromSource === 'bod' && bodJobId) {
      navigate(`/bod/internal/${bodJobId}`);
    } else if (fromSource === 'bod') {
      navigate('/bod/internal');
    } else {
      const clientParam = project?.client_code || project?.client;
      navigate(
        clientParam
          ? `/post-production/epub-validator?client=${encodeURIComponent(clientParam)}`
          : '/post-production/epub-validator',
      );
    }
  };

  const { data: projects = [], isLoading: isLoadingProjects } = useQuery<EvProject[]>({
    queryKey: ['epub-projects'],
    queryFn: listProjects,
    staleTime: 30_000,
  });

  const project = useMemo(() => {
    const pId = params.projectId || params.folderName;
    if (!pId) return null;
    return projects.find((p) => String(p.id) === pId || p.folder_name === pId) || null;
  }, [projects, params]);

  const folderName = project ? project.folder_name : (params.folderName || params.projectId || '');

  const viewer = useSessionStore((s) => s.viewer);
  const isSessionLoading = useSessionStore((s) => s.loading);

  useEffect(() => {
    // Skip access check while projects or session are loading
    if (isLoadingProjects || isSessionLoading || !projects || projects.length === 0 || !project) {
      return;
    }

    const assigned = (project.assignee || '').trim().toLowerCase();
    const myUsername = (viewer?.username || '').trim().toLowerCase();

    if (!assigned) {
      toast.error('This project is not assigned to anyone. Assign it to access it.');
      navigate('/post-production/epub-validator');
      return;
    }

    if (assigned && myUsername && assigned !== myUsername) {
      toast.error(`This project is assigned to ${useUsersStore.getState().firstNameOf(project.assignee)}. You cannot access it.`);
      navigate('/post-production/epub-validator');
    }
  }, [project, projects, isLoadingProjects, isSessionLoading, viewer, navigate]);

  // ── Files from API ──────────────────────────────────────────────────────────
  const { data: filesData, isLoading, isError, refetch: refetchFiles } = useQuery({
    queryKey: ['epub-files', folderName],
    queryFn: () => getFiles(folderName),
    enabled: !!folderName,
    staleTime: 60_000,
    gcTime: 5 * 60_000,
    retry: 1,
  });

  const { data: availableCategories = [] } = useQuery({
    queryKey: ['epub-categories', project?.client_code || project?.client],
    queryFn: () => getCategories(project?.client_code || project?.client),
    enabled: !!(project?.client_code || project?.client),
    staleTime: 5 * 60_000,
  });

  const [showFilenames, setShowFilenames] = useState(false);
  const [validationCategory, setValidationCategory] = useState<string>('');

  const { data: summaryData, isLoading: isLoadingSummary, refetch: refetchSummary, isFetching: isFetchingSummary } = useQuery({
    queryKey: ['epub-summary', folderName],
    queryFn: () => getEpubSummary(folderName),
    enabled: !!folderName,
    staleTime: 60_000,
  });

  const queryClient = useQueryClient();

  const refreshSummaryMutation = useMutation({
    mutationFn: () => getEpubSummary(folderName, true),
    onSuccess: (data) => {
      queryClient.setQueryData(['epub-summary', folderName], data);
    },
  });

  const handleRefreshSummary = () => {
    refreshSummaryMutation.mutate();
  };

  const naturalSort = (a: string, b: string) =>
    a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' });

  const sortedChapterLabels = useMemo(() => {
    return summaryData?.chapter_labels ? [...summaryData.chapter_labels].sort(naturalSort) : [];
  }, [summaryData?.chapter_labels]);

  const sortedFigureLabels = useMemo(() => {
    return summaryData?.figure_labels ? [...summaryData.figure_labels].sort(naturalSort) : [];
  }, [summaryData?.figure_labels]);

  const sortedTableLabels = useMemo(() => {
    return summaryData?.table_labels ? [...summaryData.table_labels].sort(naturalSort) : [];
  }, [summaryData?.table_labels]);

  const sortedPartLabels = useMemo(() => {
    return summaryData?.part_labels ? [...summaryData.part_labels].sort(naturalSort) : [];
  }, [summaryData?.part_labels]);

  const sortedSectionLabels = useMemo(() => {
    return summaryData?.section_labels ? [...summaryData.section_labels].sort(naturalSort) : [];
  }, [summaryData?.section_labels]);

  const allBackendFiles = useMemo(
    () => (filesData?.files ?? []).sort((a, b) => naturalSort(a.file_name, b.file_name)),
    [filesData],
  );

  const isNavFile = (fileName: string, path?: string) => {
    const name = fileName.toLowerCase();
    const p = (path || '').toLowerCase();
    return name === 'nav.xhtml' || name === 'nav.html' || name === 'nav.htm' || name === 'nav' || p.endsWith('/nav.xhtml');
  };

  const isImageFile = (fileName: string, path?: string) => {
    const name = fileName.toLowerCase();
    const p = (path || '').toLowerCase();
    const imgExts = ['.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp', '.bmp', '.tiff', '.ico', '.eps', '.tif'];
    return imgExts.some((ext) => name.endsWith(ext)) || p.includes('/images/') || p.includes('/img/');
  };

  // 1) Chapters (.xhtml) - exclude nav
  const xhtmlFiles = useMemo(
    () => (filesData?.files ?? [])
      .filter((f) => {
        const name = f.file_name.toLowerCase();
        const isXhtml = name.endsWith('.xhtml') || name.endsWith('.html') || name.endsWith('.htm');
        return isXhtml && !isNavFile(f.file_name, f.path);
      })
      .sort((a, b) => naturalSort(a.file_name, b.file_name)),
    [filesData],
  );

  // 2) CSS (.css)
  const cssFiles = useMemo(
    () => (filesData?.files ?? [])
      .filter((f) => f.file_name.toLowerCase().endsWith('.css'))
      .sort((a, b) => naturalSort(a.file_name, b.file_name)),
    [filesData],
  );

  // 3) Images
  const imageFiles = useMemo(
    () => (filesData?.files ?? [])
      .filter((f) => isImageFile(f.file_name, f.path))
      .sort((a, b) => naturalSort(a.file_name, b.file_name)),
    [filesData],
  );

  // 4) Fonts
  const fontFiles = useMemo(
    () => (filesData?.files ?? [])
      .filter((f) => {
        const name = f.file_name.toLowerCase();
        return name.endsWith('.ttf') || name.endsWith('.otf') || name.endsWith('.woff') || name.endsWith('.woff2');
      })
      .sort((a, b) => naturalSort(a.file_name, b.file_name)),
    [filesData],
  );

  // 5) Other files (nav, content.opf, toc.ncx, container.xml, mimetype, etc.)
  const otherFiles = useMemo(
    () => (filesData?.files ?? [])
      .filter((f) => {
        const name = f.file_name.toLowerCase();
        const isXhtmlChapter = (name.endsWith('.xhtml') || name.endsWith('.html') || name.endsWith('.htm')) && !isNavFile(f.file_name, f.path);
        const isCss = name.endsWith('.css');
        const isImg = isImageFile(f.file_name, f.path);
        const isFont = name.endsWith('.ttf') || name.endsWith('.otf') || name.endsWith('.woff') || name.endsWith('.woff2');
        return !isXhtmlChapter && !isCss && !isImg && !isFont;
      })
      .sort((a, b) => naturalSort(a.file_name, b.file_name)),
    [filesData],
  );

  const fileMappings = project?.file_mappings || {};
  const isClassificationSetupRequired = !isLoading && xhtmlFiles.length > 0 && (!project?.file_mappings || Object.keys(project.file_mappings).length === 0);
  const frontMatterFiles = useMemo(() => xhtmlFiles.filter(f => fileMappings[f.file_name] === "Front Matter"), [xhtmlFiles, fileMappings]);
  const chapterFiles = useMemo(() => xhtmlFiles.filter(f => fileMappings[f.file_name] === "Chapters"), [xhtmlFiles, fileMappings]);
  const backMatterFiles = useMemo(() => xhtmlFiles.filter(f => fileMappings[f.file_name] === "Back Matter"), [xhtmlFiles, fileMappings]);

  // ── Layout mode (grid vs list view) ──────────────────────────────────────────
  const [layoutMode, setLayoutMode] = useState<'grid' | 'list'>('list');
  const [activeReportTab, setActiveReportTab] = useState<'chapters' | 'parts' | 'sections' | 'figures' | 'tables'>('figures');

  // ── Validation state (in-memory only, per session) ─────────────────────────
  // Not persisted: opening/reloading a book always starts on the Pending state
  // so the dashboard never shows stale numbers before the user clicks
  // Validate All. Accessibility (ACE) results are cached server-side and are
  // still fetched on mount — see the useEffect further down.
  const [validationData, setValidationData] = useState<ValidationApiResponse | null>(null);

  // One-time cleanup for keys written by an earlier version that persisted
  // validation results. Safe to remove after users have visited once.
  useEffect(() => {
    try {
      for (const key of Object.keys(localStorage)) {
        if (key.startsWith('validation:')) localStorage.removeItem(key);
      }
    } catch { /* noop */ }
  }, []);

  const [isValidating, setIsValidating] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [validationProgress, setValidationProgress] = useState<ValidationProgress | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // ── localStorage helpers — persist task_id across refresh/navigation ────────
  const TASK_KEY = `epub_task:${folderName}`;
  const saveTask = (id: string, startTime: number = Date.now()) => {
    try { localStorage.setItem(TASK_KEY, JSON.stringify({ id, startTime })); } catch { /* noop */ }
  };
  const clearTask = () => { try { localStorage.removeItem(TASK_KEY); } catch { /* noop */ } };
  const getSavedTask = (): { id: string, startTime: number } | null => {
    try {
      const data = localStorage.getItem(TASK_KEY);
      if (!data) return null;
      if (!data.startsWith('{')) return { id: data, startTime: Date.now() }; // Legacy string format
      return JSON.parse(data);
    } catch { return null; }
  };

  const [aceReport, setAceReport] = useState<AceReport | null>(null);
  const [isAceRunning, setIsAceRunning] = useState(false);
  const [aceError, setAceError] = useState<string | null>(null);
  const [aceModalOpen, setAceModalOpen] = useState(false);
  const [aceElapsed, setAceElapsed] = useState(0);
  const aceTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const [epubCheckReport, setEpubCheckReport] = useState<EpubCheckReport | null>(null);
  const [isEpubCheckRunning, setIsEpubCheckRunning] = useState(false);
  const [epubCheckError, setEpubCheckError] = useState<string | null>(null);
  const [epubCheckModalOpen, setEpubCheckModalOpen] = useState(false);
  const [epubCheckElapsed, setEpubCheckElapsed] = useState(0);
  const epubCheckTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Elapsed-time counter while validation runs
  const [elapsed, setElapsed] = useState(0);
  const [taskStartTime, setTaskStartTime] = useState<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (isValidating && taskStartTime) {
      setElapsed(Math.floor((Date.now() - taskStartTime) / 1000));
      timerRef.current = setInterval(() => {
        setElapsed(Math.floor((Date.now() - taskStartTime) / 1000));
      }, 1000);
    } else if (!isValidating) {
      if (timerRef.current) clearInterval(timerRef.current);
    }
    return () => { if (timerRef.current) clearInterval(timerRef.current); };
  }, [isValidating, taskStartTime]);

  useEffect(() => {
    if (!folderName) return;
    getCachedAceReport(folderName).then((r) => { if (r) setAceReport(r); }).catch(() => undefined);
    getCachedEpubCheckReport(folderName).then((r) => { if (r) setEpubCheckReport(r); }).catch(() => undefined);
    getLatestValidation(folderName).then((res) => { if (res) setValidationData(res); }).catch(() => undefined);
  }, [folderName]);

  // Auto-resume polling on page refresh / navigate-back
  useEffect(() => {
    if (!folderName) return;
    const saved = getSavedTask();
    if (!saved) return;
    const { id: savedTaskId, startTime } = saved;

    // There's a stored task — check if it's still running
    let cancelled = false;
    (async () => {
      try {
        const status = await pollTaskStatus(folderName, savedTaskId);
        if (cancelled) return;

        if (status.status === 'completed') {
          // Task already finished while we were away — just clear and show latest result
          clearTask();
          getLatestValidation(folderName).then((res) => { if (res) setValidationData(res); }).catch(() => undefined);
          return;
        }
        if (status.status === 'failed') {
          clearTask();
          return;
        }
        // Still pending or running — resume polling
        setTaskStartTime(startTime);
        setIsValidating(true);
        setValidationProgress(status);
        startPolling(savedTaskId)
          .catch((err: unknown) => {
            setValidationError(err instanceof Error ? err.message : 'Validation failed');
          })
          .finally(() => {
            if (!cancelled) {
              setIsValidating(false);
              setValidationProgress(null);
              if (pollRef.current) clearInterval(pollRef.current);
            }
          });
      } catch {
        // task_id is stale / redis expired — clean up silently
        clearTask();
      }
    })();

    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [folderName]);

  useEffect(() => {
    if (isAceRunning) {
      setAceElapsed(0);
      aceTimerRef.current = setInterval(() => setAceElapsed((s) => s + 1), 1000);
    } else if (aceTimerRef.current) {
      clearInterval(aceTimerRef.current);
    }
    return () => { if (aceTimerRef.current) clearInterval(aceTimerRef.current); };
  }, [isAceRunning]);

  useEffect(() => {
    if (isEpubCheckRunning) {
      setEpubCheckElapsed(0);
      epubCheckTimerRef.current = setInterval(() => setEpubCheckElapsed((s) => s + 1), 1000);
    } else if (epubCheckTimerRef.current) {
      clearInterval(epubCheckTimerRef.current);
    }
    return () => { if (epubCheckTimerRef.current) clearInterval(epubCheckTimerRef.current); };
  }, [isEpubCheckRunning]);

  const fmtElapsed = (s: number) =>
    s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;

  const mergeValidation = (
    existing: ValidationApiResponse | null,
    incoming: ValidationApiResponse,
  ): ValidationApiResponse => {
    if (!existing) return incoming;
    const incomingNames = new Set(incoming.files.map((e) => e.file_details.file_name));
    return {
      ...existing,
      files: [...existing.files.filter((e) => !incomingNames.has(e.file_details.file_name)), ...incoming.files],
    };
  };

  // ── Shared polling logic ─────────────────────────────────────────────────────
  const startPolling = (task_id: string) => {
    return new Promise<void>((resolve, reject) => {
      pollRef.current = setInterval(async () => {
        try {
          const progress = await pollTaskStatus(folderName, task_id);
          setValidationProgress(progress);

          if (progress.status === 'completed') {
            clearInterval(pollRef.current!);
            clearTask();
            if (progress.result) setValidationData(progress.result);
            resolve();
          } else if (progress.status === 'failed') {
            clearInterval(pollRef.current!);
            clearTask();
            reject(new Error(progress.error ?? 'Validation failed'));
          }
        } catch (err) {
          clearInterval(pollRef.current!);
          clearTask();
          reject(err);
        }
      }, 2000);
    });
  };

  const handleValidateAll = async () => {
    setIsValidating(true);
    setValidationError(null);
    setValidationProgress(null);
    setValidationData(null);

    try {
      const { task_id } = await startValidation(folderName, undefined, validationCategory || undefined);
      const startTime = Date.now();
      saveTask(task_id, startTime); // persist so refresh can resume
      setTaskStartTime(startTime);
      await startPolling(task_id);
    } catch (err) {
      setValidationError(
        err instanceof Error ? err.message : 'Validation request failed. Is the backend running?',
      );
    } finally {
      setIsValidating(false);
      setValidationProgress(null);
      if (pollRef.current) clearInterval(pollRef.current);
    }
  };

  // ── Per-file validation ─────────────────────────────────────────────────────
  const [validatingFiles, setValidatingFiles] = useState<Set<string>>(new Set());
  const [singleFileProgress, setSingleFileProgress] = useState<Record<string, ValidationProgress>>({});

  const handleValidateFile = async (fileName: string) => {
    setValidatingFiles((prev) => {
      const next = new Set(prev);
      next.add(fileName);
      return next;
    });
    setValidationError(null);
    setValidationData((prev) => {
      if (!prev) return prev;
      return { ...prev, files: prev.files.filter((e) => e.file_details.file_name !== fileName) };
    });
    try {
      const { task_id } = await startValidation(folderName, fileName);
      let finalResult: ValidationApiResponse | null = null;
      let cancelled = false;

      while (!cancelled) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        const status = await pollTaskStatus(folderName, task_id);

        if (status.status === 'completed') {
          const res = await getLatestValidation(folderName);
          finalResult = res;
          break;
        } else if (status.status === 'failed') {
          throw new Error(status.error || 'Validation failed');
        } else {
          setSingleFileProgress((prev) => ({ ...prev, [fileName]: status }));
        }
      }

      if (finalResult) {
        setValidationData(finalResult);
      }
    } catch (err) {
      setValidationError(err instanceof Error ? err.message : `Validation failed for ${fileName}. Is the backend running?`);
    } finally {
      setSingleFileProgress((prev) => {
        const next = { ...prev };
        delete next[fileName];
        return next;
      });
      setValidatingFiles((prev) => {
        const next = new Set(prev);
        next.delete(fileName);
        return next;
      });
    }
  };

  const handleRunAce = async () => {
    setIsAceRunning(true);
    setAceError(null);
    try {
      const report = await runAceReport(folderName);
      setAceReport(report);
      setAceModalOpen(true);
    } catch (err) {
      setAceError(err instanceof Error ? err.message : 'Accessibility check failed');
    } finally {
      setIsAceRunning(false);
    }
  };

  const handleRunEpubCheck = async () => {
    setIsEpubCheckRunning(true);
    setEpubCheckError(null);
    try {
      const report = await runEpubCheckReport(folderName);
      setEpubCheckReport(report);
      setEpubCheckModalOpen(true);
    } catch (err) {
      setEpubCheckError(err instanceof Error ? err.message : 'EPUBCheck failed');
    } finally {
      setIsEpubCheckRunning(false);
    }
  };

  // ── Aggregate issues per file ───────────────────────────────────────────────
  const fileIssues = useMemo(() => {
    const map = new Map<string, { errors: number; warnings: number; infos: number; ignored: number }>();
    if (!validationData) return map;

    for (const entry of validationData.files) {
      const name = entry.file_details.file_name;
      // Skip book-level entries — they are shown in the Book Overview Panel, not on file cards
      if (!name || name === '[book-level]' || name === '') continue;
      const agg = map.get(name) ?? { errors: 0, warnings: 0, infos: 0, ignored: 0 };
      for (const issue of entry.result.issues) {
        if (issue.is_ignored) {
          agg.ignored++;
          continue;
        }
        const cat = (issue.category ?? '').toLowerCase();
        if (cat === 'error') agg.errors++;
        else if (cat === 'warning') agg.warnings++;
        else if (cat === 'info') agg.infos++;
      }
      map.set(name, agg);
    }

    return map;
  }, [validationData]);

  const getFileStatus = (fileName: string): XHTMLFileStatus => {
    const agg = fileIssues.get(fileName);

    // mimetype and container.xml are validated at book-level by STRUCT validators
    if ((fileName === 'mimetype' || fileName === 'container.xml' || fileName === 'META-INF/container.xml') && agg === undefined && validationData) {
      // Check if structure validators passed (STRUCT001, STRUCT002)
      const structValidations = validationData.files.filter(f =>
        (f.rule_id === 'STRUCT001' || f.rule_id === 'STRUCT002') &&
        f.result.issues_count === 0
      );
      if (structValidations.length > 0) return 'passed';
    }

    if (agg === undefined) return 'pending';
    if (agg.errors === 0 && agg.warnings === 0) return 'passed';
    if (agg.errors > 0) return 'failed';
    return 'warning';
  };

  // ── Summary stats ───────────────────────────────────────────────────────────
  const stats = useMemo(() => {
    const allFiles = allBackendFiles;
    const total = allFiles.length;
    let passed = 0, warnings = 0, failed = 0, pending = 0, infos = 0, ignored = 0;
    for (const f of allFiles) {
      const status = getFileStatus(f.file_name);
      if (status === 'passed') passed++;
      else if (status === 'failed') failed++;
      else if (status === 'warning') warnings++;
      else pending++;

      const agg = fileIssues.get(f.file_name);
      if (agg) {
        if (agg.infos > 0) infos += agg.infos;
        if (agg.ignored > 0) ignored += agg.ignored;
      }
    }
    return { total, passed, warnings, failed, pending, infos, ignored };
  }, [allBackendFiles, fileIssues, validationData]);

  const hasValidated = validationData !== null;

  // ── Category Tab & Status & Rule filters ─────────────────────────────────────
  const [activeCategoryTab, setActiveCategoryTab] = useState<'summary' | 'front_matter' | 'chapters' | 'back_matter' | 'css' | 'images' | 'fonts' | 'other' | 'all'>('all');
  const [activeFilter, setActiveFilter] = useState<XHTMLFileStatus | 'info' | 'ignored' | null>(null);
  const [selectedRuleFilter, setSelectedRuleFilter] = useState<string | null>(null);

  const toggleFilter = (status: XHTMLFileStatus | 'info' | 'ignored') => {
    setSelectedRuleFilter(null);
    setActiveFilter((prev) => (prev === status ? null : status));
  };

  const toggleRuleFilter = (ruleKey: string) => {
    setActiveFilter(null);
    setSelectedRuleFilter((prev) => (prev === ruleKey ? null : ruleKey));
  };

  // Aggregate rules across all validation data entries
  const ruleSummary = useMemo(() => {
    if (!validationData || !validationData.files) {
      return { generalBook: [], general: [], customer: [], totalErrors: 0, totalWarnings: 0, customerName: null };
    }

    type RuleAgg = {
      rule_id: string;
      rule_name: string;
      category: string;
      errors: number;
      warnings: number;
      infos: number;
      ignored: number;
      files: Set<string>;
      hasFileEntries: boolean; // true if at least one non-book-level entry exists
    };
    const generalBookMap = new Map<string, RuleAgg>(); // general book-scope rules
    const generalMap = new Map<string, RuleAgg>(); // file-scope general rules
    const customerMap = new Map<string, RuleAgg>(); // customer rules (both scopes)
    let totalErrors = 0;
    let totalWarnings = 0;
    let totalInfos = 0;
    let custName: string | null = validationData.customer || null;

    for (const entry of validationData.files) {
      const isCustomer = entry.origin === 'customer';
      if (isCustomer && entry.customer && !custName) custName = entry.customer;

      // Detect book-scope entries: [book-level] file_name or empty
      const fname = entry.file_details.file_name;
      const isBookScope = !fname || fname === '[book-level]' || fname === '';

      // Customer rules always go to customerMap regardless of scope.
      // General book-scope rules go to generalBookMap; file-scope general rules go to generalMap.
      const targetMap = isCustomer ? customerMap : isBookScope ? generalBookMap : generalMap;
      const key = entry.rule_id || entry.rule_name;

      const item = targetMap.get(key) ?? {
        rule_id: entry.rule_id,
        rule_name: entry.rule_name,
        category: (entry as any).category || 'General Check',
        errors: 0,
        warnings: 0,
        infos: 0,
        ignored: 0,
        files: new Set<string>(),
        hasFileEntries: false,
      };

      let entryHasErrors = false;
      let entryHasWarnings = false;
      let entryHasInfos = false;

      for (const issue of entry.result.issues) {
        if (issue.is_ignored) {
          item.ignored++;
          continue;
        }
        const cat = (issue.category ?? '').toLowerCase();
        if (cat === 'error') {
          item.errors++;
          totalErrors++;
          entryHasErrors = true;
        } else if (cat === 'warning') {
          item.warnings++;
          totalWarnings++;
          entryHasWarnings = true;
        } else if (cat === 'info') {
          item.infos++;
          totalInfos++;
          entryHasInfos = true;
        }
      }

      if (!isBookScope) {
        item.hasFileEntries = true;
        if (entry.result.issues.length > 0 || entryHasErrors || entryHasWarnings || entryHasInfos) {
          item.files.add(fname);
        }
      }

      targetMap.set(key, item);
    }

    return {
      generalBook: Array.from(generalBookMap.values()),
      general: Array.from(generalMap.values()),
      customer: Array.from(customerMap.values()),
      totalErrors,
      totalWarnings,
      totalInfos,
      customerName: custName,
    };
  }, [validationData]);

  // Set of filenames that contain errors/warnings matching the selected rule
  const ruleMatchingFiles = useMemo(() => {
    if (!selectedRuleFilter || !validationData) return null;
    const matching = new Set<string>();
    for (const entry of validationData.files) {
      const key = entry.rule_id || entry.rule_name;
      const name = entry.file_details.file_name;
      // Skip book-level entries — they don't correspond to a file card
      if (!name || name === '[book-level]' || name === '') continue;
      if (key === selectedRuleFilter && entry.result.issues.length > 0) {
        matching.add(name);
      }
    }

    return matching;
  }, [selectedRuleFilter, validationData]);

  const visibleXhtmlFiles = useMemo(() => {
    if (selectedRuleFilter && ruleMatchingFiles) {
      return xhtmlFiles.filter((f) => ruleMatchingFiles.has(f.file_name));
    }
    if (activeFilter) {
      if (activeFilter === 'info') {
        return xhtmlFiles.filter((f) => (fileIssues.get(f.file_name)?.infos ?? 0) > 0);
      }
      if (activeFilter === 'ignored') {
        return xhtmlFiles.filter((f) => (fileIssues.get(f.file_name)?.ignored ?? 0) > 0);
      }
      return xhtmlFiles.filter((f) => getFileStatus(f.file_name) === activeFilter);
    }
    return xhtmlFiles;
  }, [xhtmlFiles, activeFilter, selectedRuleFilter, ruleMatchingFiles, fileIssues]); // eslint-disable-line react-hooks/exhaustive-deps

  const visibleFrontMatterFiles = useMemo(() => visibleXhtmlFiles.filter(f => fileMappings[f.file_name] === "Front Matter"), [visibleXhtmlFiles, fileMappings]);
  const visibleChapterFiles = useMemo(() => visibleXhtmlFiles.filter(f => fileMappings[f.file_name] === "Chapters"), [visibleXhtmlFiles, fileMappings]);
  const visibleBackMatterFiles = useMemo(() => visibleXhtmlFiles.filter(f => fileMappings[f.file_name] === "Back Matter"), [visibleXhtmlFiles, fileMappings]);

  const visibleCssFiles = useMemo(() => {
    if (selectedRuleFilter && ruleMatchingFiles) {
      return cssFiles.filter((f) => ruleMatchingFiles.has(f.file_name));
    }
    if (activeFilter) {
      if (activeFilter === 'info') {
        return cssFiles.filter((f) => (fileIssues.get(f.file_name)?.infos ?? 0) > 0);
      }
      if (activeFilter === 'ignored') {
        return cssFiles.filter((f) => (fileIssues.get(f.file_name)?.ignored ?? 0) > 0);
      }
      return cssFiles.filter((f) => getFileStatus(f.file_name) === activeFilter);
    }
    return cssFiles;
  }, [cssFiles, activeFilter, selectedRuleFilter, ruleMatchingFiles, fileIssues]);

  const visibleImageFiles = useMemo(() => {
    if (selectedRuleFilter && ruleMatchingFiles) {
      return imageFiles.filter((f) => ruleMatchingFiles.has(f.file_name));
    }
    if (activeFilter) {
      if (activeFilter === 'info') {
        return imageFiles.filter((f) => (fileIssues.get(f.file_name)?.infos ?? 0) > 0);
      }
      if (activeFilter === 'ignored') {
        return imageFiles.filter((f) => (fileIssues.get(f.file_name)?.ignored ?? 0) > 0);
      }
      return imageFiles.filter((f) => getFileStatus(f.file_name) === activeFilter);
    }
    return imageFiles;
  }, [imageFiles, activeFilter, selectedRuleFilter, ruleMatchingFiles, fileIssues]);

  const visibleFontFiles = useMemo(() => {
    if (selectedRuleFilter && ruleMatchingFiles) {
      return fontFiles.filter((f) => ruleMatchingFiles.has(f.file_name));
    }
    if (activeFilter) {
      if (activeFilter === 'info') {
        return fontFiles.filter((f) => (fileIssues.get(f.file_name)?.infos ?? 0) > 0);
      }
      if (activeFilter === 'ignored') {
        return fontFiles.filter((f) => (fileIssues.get(f.file_name)?.ignored ?? 0) > 0);
      }
      return fontFiles.filter((f) => getFileStatus(f.file_name) === activeFilter);
    }
    return fontFiles;
  }, [fontFiles, activeFilter, selectedRuleFilter, ruleMatchingFiles, fileIssues]);

  const visibleOtherFiles = useMemo(() => {
    if (selectedRuleFilter && ruleMatchingFiles) {
      return otherFiles.filter((f) => ruleMatchingFiles.has(f.file_name));
    }
    if (activeFilter) {
      if (activeFilter === 'info') {
        return otherFiles.filter((f) => (fileIssues.get(f.file_name)?.infos ?? 0) > 0);
      }
      if (activeFilter === 'ignored') {
        return otherFiles.filter((f) => (fileIssues.get(f.file_name)?.ignored ?? 0) > 0);
      }
      return otherFiles.filter((f) => getFileStatus(f.file_name) === activeFilter);
    }
    return otherFiles;
  }, [otherFiles, activeFilter, selectedRuleFilter, ruleMatchingFiles, fileIssues]); // eslint-disable-line react-hooks/exhaustive-deps

  const totalVisibleCount = visibleXhtmlFiles.length + visibleCssFiles.length + visibleImageFiles.length + visibleFontFiles.length + visibleOtherFiles.length;

  // ── Export state ────────────────────────────────────────────────────────────
  const [isExporting, setIsExporting] = useState(false);
  const [exportErrorMsg, setExportErrorMsg] = useState<string | null>(null);
  const [exportConfirmMsg, setExportConfirmMsg] = useState<string | null>(null);
  const [exportSuccess, setExportSuccess] = useState(false);
  const exportSuccessTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => { if (exportSuccessTimer.current) clearTimeout(exportSuccessTimer.current); }, []);

  function triggerDownload(blob: Blob, filename: string = `${folderName}.epub`) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 100);
  }

  async function doExport(force: boolean) {
    setIsExporting(true);
    setExportErrorMsg(null);
    try {
      const result = await exportEpub(
        folderName,
        { failed: stats.failed, warnings: stats.warnings, pending: stats.pending },
        force,
      );
      if ('blob' in result) {
        triggerDownload(result.blob, result.filename);
        setExportSuccess(true);
        if (exportSuccessTimer.current) clearTimeout(exportSuccessTimer.current);
        exportSuccessTimer.current = setTimeout(() => setExportSuccess(false), 4000);
      } else if ('status' in result && result.status === 'confirm') {
        setExportConfirmMsg(result.message);
      }
    } catch (err) {
      setExportErrorMsg(err instanceof Error ? err.message : 'Export failed');
    } finally {
      setIsExporting(false);
    }
  }

  const handleExport = () => doExport(false);
  const handleExportConfirmed = () => { setExportConfirmMsg(null); doExport(true); };

  const [isCompletingBod, setIsCompletingBod] = useState(false);
  const [showBodCompleteModal, setShowBodCompleteModal] = useState(false);
  // Stage 6 checklist and the stepped modal (checks 1-5 first, then Next -> manual checklist)
  const MANUAL_CHECKS_LIST: { title: string; description: string }[] = [
    { title: 'Cover Page', description: '' },
    { title: 'OPF Metadata Validation', description: 'Verify all OPF metadata is present and accurate' },
    { title: 'Navigation and TOC Validation', description: 'Verify the navigation links and TOC linking (Check in Reader)' },
    { title: 'Frontmatter alignment', description: 'Check the alignment and formatting of all frontmatter elements' },
    { title: 'Copyright Validation', description: 'Verify all copyright information is accurate and present as per Language' },
  ]
  const MANUAL_CHECK_LABELS = MANUAL_CHECKS_LIST.map(c => c.title)
  const [manualChecks, setManualChecks] = useState<boolean[]>(MANUAL_CHECK_LABELS.map(() => false))
  const [modalStep, setModalStep] = useState<'checks' | 'manual'>('checks')
  const manualVerified = manualChecks.every(Boolean)
  const manualCheckedCount = manualChecks.filter(Boolean).length
  const [qcReadiness, setQcReadiness] = useState<any>(null);
  const [isCheckingQc, setIsCheckingQc] = useState(false);
  const [revealedStage, setRevealedStage] = useState<number>(0);

  const [bodJob, setBodJob] = useState<any>(null);
  const [reviseFixNotes, setReviseFixNotes] = useState<Record<string, string>>({});
  const [reviseFixCategories, setReviseFixCategories] = useState<Record<string, string>>({});
  const [openReviseCategoryId, setOpenReviseCategoryId] = useState<string | null>(null);
  const [reviseCategoryPos, setReviseCategoryPos] = useState<{ top: number; left: number } | null>(null);
  const [reviseCategorySearch, setReviseCategorySearch] = useState('');
  const [deliveryNotes, setDeliveryNotes] = useState<{ id: string; text: string; image_filename?: string; saved_filename?: string }[]>([]);

  useEffect(() => {
    if (Array.isArray(bodJob?.stage_history?.delivery_notes)) {
      setDeliveryNotes(bodJob.stage_history.delivery_notes);
    }
  }, [bodJob]);
  const [reviseConfirmed, setReviseConfirmed] = useState(false);

  // Fetch BOD job details if navigating from BOD
  useEffect(() => {
    if (fromSource === 'bod' && bodJobId) {
      api.get(`/bod/jobs/${bodJobId}`)
        .then((res) => setBodJob(res.data?.job || res.data))
        .catch((err) => console.error("Could not fetch BOD job:", err));
    }
  }, [fromSource, bodJobId]);

  const bodStage = bodJob?.current_stage_name;
  const isProductionStage = bodStage === 'Production';
  const canCompleteBodStage = bodStage === 'Production' || bodStage === 'QC';
  const isCheckQcOnly = Boolean(bodStage && !canCompleteBodStage);

  const automaticPassed = ['epubcheck', 'ace', 'customised_check', 'output_epub', 'css_comparison'].every(
    (k) => qcReadiness?.stages?.[k]?.status === 'passed'
  )

  // Trigger sequential stage evaluation when modal opens
  useEffect(() => {
    if (!showBodCompleteModal) {
      setRevealedStage(0);
      setManualChecks(MANUAL_CHECK_LABELS.map(() => false));
      setModalStep('checks');
      setQcReadiness(null);
      setIsCheckingQc(false);
      return;
    }

    let isMounted = true;
    setIsCheckingQc(true);
    setRevealedStage(0);

    api.get(`/post-prod/epub-validator/projects/${folderName}/qc-status`)
      .then((res) => {
        if (!isMounted) return;
        setQcReadiness(res.data);
        setIsCheckingQc(false);
        // Animate sequential revealing of stages
        setTimeout(() => { if (isMounted) setRevealedStage(1); }, 400);
        setTimeout(() => { if (isMounted) setRevealedStage(2); }, 900);
        setTimeout(() => { if (isMounted) setRevealedStage(3); }, 1400);
        setTimeout(() => { if (isMounted) setRevealedStage(4); }, 1900);
        setTimeout(() => { if (isMounted) setRevealedStage(5); }, 2200);
      })
      .catch((err) => {
        if (!isMounted) return;
        setIsCheckingQc(false);
        toast.error("Could not fetch QC readiness status");
      });

    return () => { isMounted = false; };
  }, [showBodCompleteModal, folderName]);

  const completeBodQC = async () => {
    if (!bodJobId || (!canCompleteBodStage && !isCheckQcOnly)) return;
    setIsCompletingBod(true);
    try {
      if (isCheckQcOnly) {
        if (bodStage === 'Ready to Dispatch') {
          const res = await api.post(`/bod/jobs/${bodJobId}/sync-qc-reports-and-complete?advance=false`);
          toast.success(res.data?.message || "QC stages verified! Returned to BOD without moving stage.");
        } else {
          toast.success("All QC stages verified!");
        }
        navigate(`/bod/internal/${bodJobId}`);
        return;
      }
      const res = await api.post(`/bod/jobs/${bodJobId}/sync-qc-reports-and-complete`);
      const msg = res.data?.message || (isProductionStage 
        ? "Production completed! Job moved to QC." 
        : "QC completed! Job moved to Ready to Dispatch.");
      toast.success(msg);
      navigate('/bod/internal');
    } catch (err: any) {
      console.error("Failed to complete BOD stage", err);
      toast.error(err.response?.data?.detail || "Failed to sync reports and complete stage");
    } finally {
      setIsCompletingBod(false);
    }
  };

  // ── Preview modal state ─────────────────────────────────────────────────────
  const [selectedFile, setSelectedFile] = useState<XHTMLFile | null>(null);
  const [modalInitialTab, setModalInitialTab] = useState<ModalTab>('result');
  const [modalAllowedTabs, setModalAllowedTabs] = useState<ModalTab[] | undefined>(undefined);

  const selectedEntries = useMemo(() => {
    if (!selectedFile || !validationData) return [];
    // Only show entries for this specific file — never mix in [book-level] entries
    return validationData.files.filter(
      (e) => e.file_details.file_name === selectedFile.file_name,
    );
  }, [selectedFile, validationData]);

  const renderGroupedRules = (
    rules: typeof ruleSummary.generalBook,
    getToggleFn: (r: typeof ruleSummary.generalBook[0]) => () => void,
    getIsSelected: (r: typeof ruleSummary.generalBook[0], ruleKey: string) => boolean,
    getSubtext: (r: typeof ruleSummary.generalBook[0]) => string,
    activeColorClass: string,
    hoverColorClass: string,
    badgeColorClass: string,
  ) => {
    const grouped = rules.reduce((acc, r) => {
      const cat = r.category || 'General Check';
      if (!acc[cat]) acc[cat] = [];
      acc[cat].push(r);
      return acc;
    }, {} as Record<string, typeof rules>);

    const activeOrder = validationData?.category_order || [];

    const sortedCategories = Object.keys(grouped).sort((a, b) => {
      // Always put 'General Check' at the very bottom
      if (a === 'General Check') return 1;
      if (b === 'General Check') return -1;

      const idxA = activeOrder.indexOf(a.toUpperCase());
      const idxB = activeOrder.indexOf(b.toUpperCase());

      // If both are in the preferred list, sort by their position in the list
      if (idxA !== -1 && idxB !== -1) return idxA - idxB;
      // If only one is in the list, it comes first
      if (idxA !== -1) return -1;
      if (idxB !== -1) return 1;

      // Otherwise, sort alphabetically
      return a.localeCompare(b);
    });

    return (
      <div className="space-y-4 pt-1">
        {sortedCategories.map(cat => {
          const categoryRules = grouped[cat];
          const hasErrors = categoryRules.some(r => r.errors > 0);
          const hasWarnings = categoryRules.some(r => r.warnings > 0);
          const hasInfos = categoryRules.some(r => r.infos > 0);
          const hasIgnored = categoryRules.some(r => r.ignored > 0);

          return (
            <details key={cat} className="group space-y-1.5">
              <summary className="flex items-center justify-between cursor-pointer list-none [&::-webkit-details-marker]:hidden text-[10px] font-bold text-muted-foreground uppercase tracking-widest pl-1 mb-1 select-none hover:text-foreground transition-colors">
                <div className="flex items-center gap-1.5">
                  <ChevronRight className="w-3 h-3 transition-transform group-open:rotate-90 shrink-0" />
                  {cat}
                </div>
                {/* Indicator only visible when collapsed (group-open:hidden) */}
                <div className="flex items-center gap-1 pr-1 group-open:hidden opacity-80">
                  {hasErrors && <XCircle className="w-3 h-3 text-red-500" />}
                  {hasWarnings && !hasErrors && <AlertTriangle className="w-3 h-3 text-amber-500" />}
                  {!hasErrors && !hasWarnings && <CheckCircle2 className="w-3 h-3 text-emerald-500" />}
                  {hasInfos && !hasErrors && !hasWarnings && <InfoIcon className="w-3 h-3 text-sky-500" />}
                  {hasIgnored && !hasErrors && !hasWarnings && <EyeOff className="w-3 h-3 text-slate-400" />}
                </div>
              </summary>
              <div className="space-y-1 pl-1">
                {categoryRules.map(r => {
                  const ruleKey = r.rule_id || r.rule_name;
                  const isSelected = getIsSelected(r, ruleKey);

                  return (
                    <button
                      key={ruleKey}
                      onClick={getToggleFn(r)}
                      className={cn(
                        'w-full text-left p-2.5 rounded-xl transition-all border text-xs flex items-start justify-between gap-2.5',
                        isSelected
                          ? activeColorClass
                          : `bg-card border-border/60 text-foreground transition-all duration-150 ${hoverColorClass}`
                      )}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          {r.rule_id && (
                            <span className={cn("font-mono text-[10px] font-bold px-1 py-0.2 rounded shrink-0", badgeColorClass)}>
                              {r.rule_id}
                            </span>
                          )}
                          <p className="font-medium font-serif truncate leading-tight">
                            {r.rule_name}
                          </p>
                        </div>
                        <p className="text-[10px] text-muted-foreground mt-1 font-mono">
                          {getSubtext(r)}
                        </p>
                      </div>
                      {/* Icons */}
                      <div className="flex items-center gap-1 shrink-0 pt-0.5">
                        {r.errors > 0 && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-bold bg-red-500/10 text-red-600 dark:text-red-400">
                            <XCircle className="w-3 h-3" />
                            {r.errors}
                          </span>
                        )}
                        {r.warnings > 0 && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-bold bg-amber-500/10 text-amber-600 dark:text-amber-400">
                            <AlertTriangle className="w-3 h-3" />
                            {r.warnings}
                          </span>
                        )}
                        {r.infos > 0 && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-bold bg-sky-500/10 text-sky-600 dark:text-sky-400">
                            <InfoIcon className="w-3 h-3" />
                            {r.infos}
                          </span>
                        )}
                        {r.ignored > 0 && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-bold bg-slate-500/10 text-slate-500 dark:text-slate-400" title={`${r.ignored} ignored`}>
                            <EyeOff className="w-3 h-3" />
                            {r.ignored}
                          </span>
                        )}
                        {r.errors === 0 && r.warnings === 0 && r.infos === 0 && r.ignored === 0 && (
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </details>
          );
        })}
      </div>
    );
  };

  return (
    <>
      <AnimatePresence>
        {aceModalOpen && aceReport && (
          <AccessibilityReportModal
            report={aceReport}
            folderName={folderName}
            onClose={() => setAceModalOpen(false)}
          />
        )}
      </AnimatePresence>

      <AnimatePresence>
        {epubCheckModalOpen && epubCheckReport && (
          <EpubCheckReportModal
            report={epubCheckReport}
            folderName={folderName}
            onClose={() => setEpubCheckModalOpen(false)}
          />
        )}
      </AnimatePresence>

      <AnimatePresence>
        {selectedFile && (
          <ValidationDetailModal
            key={selectedFile.file_name}
            file={selectedFile}
            folderName={folderName}
            entries={selectedEntries}
            summaryData={summaryData}
            isRevalidating={validatingFiles.has(selectedFile.file_name)}
            validationProgress={singleFileProgress[selectedFile.file_name]}
            initialTab={modalInitialTab}
            allowedTabs={modalAllowedTabs}
            onClose={() => setSelectedFile(null)}
            onRevalidate={
              !modalAllowedTabs || modalAllowedTabs.includes('result')
                ? () => handleValidateFile(selectedFile.file_name)
                : undefined
            }
            onRenameSuccess={(newName) => {
              queryClient.invalidateQueries({ queryKey: ['epub-projects'] });
              refetchFiles();
              setSelectedFile(prev => prev ? { ...prev, file_name: newName } : prev);
            }}
            onRefreshAnalysis={() => refreshSummaryMutation.mutate()}
            isRefreshingAnalysis={refreshSummaryMutation.isPending || isFetchingSummary || isLoadingSummary}
            onValidationDataChange={() => {
              getLatestValidation(folderName).then((res) => { if (res) setValidationData(res); }).catch(() => undefined);
            }}
          />
        )}
      </AnimatePresence>

      {/* ── Export error modal ────────────────────────────────────────────── */}
      <AnimatePresence>
        {exportErrorMsg && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm">
            <motion.div
              className="bg-background rounded-2xl shadow-2xl border border-border w-full max-w-md mx-4 p-6"
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.95 }}
              transition={{ duration: 0.18 }}
            >
              <div className="flex items-start gap-3 mb-5">
                <XCircle className="w-5 h-5 text-danger shrink-0 mt-0.5" />
                <div>
                  <h2 className="font-semibold text-foreground font-serif">Export Error</h2>
                  <p className="text-sm text-muted-foreground mt-1 font-sans">{exportErrorMsg}</p>
                </div>
              </div>
              <div className="flex justify-end font-sans">
                <Button onClick={() => setExportErrorMsg(null)}>Close</Button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>

      {/* ── Export confirm modal ──────────────────────────────────────────── */}
      <AnimatePresence>
        {exportConfirmMsg && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm">
            <motion.div
              className="bg-background rounded-2xl shadow-2xl border border-border w-full max-w-md mx-4 p-6"
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.95 }}
              transition={{ duration: 0.18 }}
            >
              <div className="flex items-start gap-3 mb-5">
                <AlertTriangle className="w-5 h-5 text-amber-500 shrink-0 mt-0.5" />
                <div>
                  <h2 className="font-semibold text-foreground font-serif">Export with Issues?</h2>
                  <p className="text-sm text-muted-foreground mt-1 font-sans">{exportConfirmMsg}</p>
                </div>
              </div>
              <div className="flex justify-end gap-2 font-sans">
                <Button variant="outline" onClick={() => setExportConfirmMsg(null)}>
                  Cancel
                </Button>
                <Button onClick={handleExportConfirmed}>Proceed</Button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>

      {/* ── BOD Complete QC Confirmation Modal ────────────────────────────── */}
      <AnimatePresence>
        {showBodCompleteModal && (canCompleteBodStage || isCheckQcOnly) && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
            <motion.div
              className="bg-card rounded-2xl shadow-2xl border border-border w-full max-w-3xl max-h-[90vh] flex flex-col overflow-hidden"
              initial={{ opacity: 0, scale: 0.95, y: 10 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.95, y: 10 }}
              transition={{ duration: 0.18 }}
            >
              <div className="p-6 flex flex-col min-h-0 flex-1">
                <div className="flex items-center gap-3 pb-4 border-b border-border/60 shrink-0">
                  <div className="w-10 h-10 rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                    <CheckCircle2 className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-base font-bold text-foreground m-0">
                      {isCheckQcOnly
                        ? "Check QC Verification (Books on Demand)"
                        : (isProductionStage ? "Complete Production (Books on Demand)" : "Quality Control (Books on Demand)")}
                    </h3>
                    <p className="text-xs text-muted-foreground m-0 mt-0.5">
                      {isCheckQcOnly
                        ? `Verify all QC stages and return to BOD (${bodStage}) without moving stage`
                        : (isProductionStage
                          ? "Verify validations and advance job from Production to QC"
                          : "Final verification before advancing to Ready to Dispatch")}
                    </p>
                  </div>
                </div>

                <div className="flex-1 min-h-0 overflow-y-auto pr-1">
                <div className="my-5">
                  <p className="text-xs text-foreground font-medium mb-3">
                    Ensure all stages pass verification before advancing:
                  </p>

                  {modalStep === 'checks' && (
                  <div className="space-y-2.5 bg-background/60 border border-border/60 rounded-xl p-3.5">
                    {/* ── Stage 1: EPUBCheck Validation ── */}
                    <div className="p-2.5 rounded-lg border bg-card/60 border-border/40 transition-all">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2.5 text-xs text-foreground">
                          <div className={`w-5 h-5 rounded-full flex items-center justify-center font-bold text-[10px] shrink-0 border ${revealedStage < 1
                              ? 'bg-muted text-muted-foreground border-border'
                              : qcReadiness?.stages?.epubcheck?.status === 'passed'
                                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30'
                                : 'bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/30'
                            }`}>
                            1
                          </div>
                          <span className="font-semibold">Stage 1:</span>
                          <span className="text-foreground">EPUBCheck Validation</span>
                        </div>
                        {revealedStage < 1 ? (
                          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                            <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
                            <span>Verifying...</span>
                          </div>
                        ) : qcReadiness?.stages?.epubcheck?.status === 'passed' ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
                            <CheckCircle2 className="w-3 h-3" /> Valid (0 errors)
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20">
                            <XCircle className="w-3 h-3" /> Errors detected
                          </span>
                        )}
                      </div>
                      {revealedStage >= 1 && qcReadiness?.stages?.epubcheck && (
                        <p className={`text-[11px] mt-1.5 ml-7.5 ${qcReadiness.stages.epubcheck.status === 'passed' ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'
                          }`}>
                          {qcReadiness.stages.epubcheck.message}
                        </p>
                      )}
                    </div>

                    {/* ── Stage 2: ACE Validation ── */}
                    <div className="p-2.5 rounded-lg border bg-card/60 border-border/40 transition-all">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2.5 text-xs text-foreground">
                          <div className={`w-5 h-5 rounded-full flex items-center justify-center font-bold text-[10px] shrink-0 border ${revealedStage < 2
                              ? 'bg-muted text-muted-foreground border-border'
                              : qcReadiness?.stages?.ace?.status === 'passed'
                                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30'
                                : 'bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/30'
                            }`}>
                            2
                          </div>
                          <span className="font-semibold">Stage 2:</span>
                          <span className="text-foreground">ACE Validation</span>
                        </div>
                        {revealedStage < 2 ? (
                          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                            {revealedStage === 1 ? (
                              <>
                                <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
                                <span>Checking totals...</span>
                              </>
                            ) : (
                              <span>Waiting...</span>
                            )}
                          </div>
                        ) : qcReadiness?.stages?.ace?.status === 'passed' ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
                            <CheckCircle2 className="w-3 h-3" /> 0 Violations
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20">
                            <XCircle className="w-3 h-3" /> Violations found
                          </span>
                        )}
                      </div>
                      {revealedStage >= 2 && qcReadiness?.stages?.ace && (
                        <p className={`text-[11px] mt-1.5 ml-7.5 ${qcReadiness.stages.ace.status === 'passed' ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'
                          }`}>
                          {qcReadiness.stages.ace.message}
                        </p>
                      )}
                    </div>

                    {/* ── Stage 3: Customised Check ── */}
                    <div className="p-2.5 rounded-lg border bg-card/60 border-border/40 transition-all">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2.5 text-xs text-foreground">
                          <div className={`w-5 h-5 rounded-full flex items-center justify-center font-bold text-[10px] shrink-0 border ${revealedStage < 3
                              ? 'bg-muted text-muted-foreground border-border'
                              : qcReadiness?.stages?.customised_check?.status === 'passed'
                                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30'
                                : 'bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/30'
                            }`}>
                            3
                          </div>
                          <span className="font-semibold">Stage 3:</span>
                          <span className="text-foreground">Customised check</span>
                        </div>
                        {revealedStage < 3 ? (
                          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                            {revealedStage === 2 ? (
                              <>
                                <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
                                <span>Verifying all issues = 0...</span>
                              </>
                            ) : (
                              <span>Waiting...</span>
                            )}
                          </div>
                        ) : qcReadiness?.stages?.customised_check?.status === 'passed' ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
                            <CheckCircle2 className="w-3 h-3" /> All rules passed (0)
                            {Number(qcReadiness?.stages?.customised_check?.ignored_count || 0) > 0 && (
                              <span className="text-[10px] font-normal text-muted-foreground ml-1">
                                ({qcReadiness.stages.customised_check.ignored_count} ignored)
                              </span>
                            )}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20">
                            <XCircle className="w-3 h-3" /> {qcReadiness?.stages?.customised_check?.failed_count || 1} rule(s) failed
                            {Number(qcReadiness?.stages?.customised_check?.ignored_count || 0) > 0 && (
                              <span className="text-[10px] font-normal text-muted-foreground ml-1">
                                ({qcReadiness.stages.customised_check.ignored_count} ignored)
                              </span>
                            )}
                          </span>
                        )}
                      </div>
                      {revealedStage >= 3 && qcReadiness?.stages?.customised_check && (
                        <p className={`text-[11px] mt-1.5 ml-7.5 ${qcReadiness.stages.customised_check.status === 'passed' ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'
                          }`}>
                          {qcReadiness.stages.customised_check.message}
                        </p>
                      )}
                    </div>

                    {/* ── Stage 4: Output EPUB Check ── */}
                    <div className="p-2.5 rounded-lg border bg-card/60 border-border/40 transition-all">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2.5 text-xs text-foreground">
                          <div className={`w-5 h-5 rounded-full flex items-center justify-center font-bold text-[10px] shrink-0 border ${revealedStage < 4
                              ? 'bg-muted text-muted-foreground border-border'
                              : qcReadiness?.stages?.output_epub?.status === 'passed'
                                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30'
                                : 'bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/30'
                            }`}>
                            4
                          </div>
                          <span className="font-semibold">Stage 4:</span>
                          <span className="text-foreground">Output EPUB Size Check</span>
                        </div>
                        {revealedStage < 4 ? (
                          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                            {revealedStage === 3 ? (
                              <>
                                <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
                                <span>Checking size...</span>
                              </>
                            ) : (
                              <span>Waiting...</span>
                            )}
                          </div>
                        ) : qcReadiness?.stages?.output_epub?.status === 'passed' ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
                            <CheckCircle2 className="w-3 h-3" /> {qcReadiness?.stages?.output_epub?.file_size_mb} MB (&le; 100 MB)
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20">
                            <XCircle className="w-3 h-3" /> Exceeds size limit
                          </span>
                        )}
                      </div>
                      {revealedStage >= 4 && qcReadiness?.stages?.output_epub && (
                        <p className={`text-[11px] mt-1.5 ml-7.5 ${qcReadiness.stages.output_epub.status === 'passed' ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'
                          }`}>
                          {qcReadiness.stages.output_epub.message}
                        </p>
                      )}
                    </div>

                    {/* ── Stage 5: CSS Comparison ── */}
                    <div className="p-2.5 rounded-lg border bg-card/60 border-border/40 transition-all">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2.5 text-xs text-foreground">
                          <div className={`w-5 h-5 rounded-full flex items-center justify-center font-bold text-[10px] shrink-0 border ${revealedStage < 5
                              ? 'bg-muted text-muted-foreground border-border'
                              : qcReadiness?.stages?.css_comparison?.status === 'passed'
                                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30'
                                : 'bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/30'
                            }`}>
                            5
                          </div>
                          <span className="font-semibold">Stage 5:</span>
                          <span className="text-foreground">CSS Comparison</span>
                        </div>
                        {revealedStage < 5 ? (
                          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                            {revealedStage === 4 ? (
                              <>
                                <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
                                <span>Checking CSS report...</span>
                              </>
                            ) : (
                              <span>Waiting...</span>
                            )}
                          </div>
                        ) : qcReadiness?.stages?.css_comparison?.status === 'passed' ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
                            <CheckCircle2 className="w-3 h-3" /> Report found
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20">
                            <XCircle className="w-3 h-3" /> Run CSS check
                          </span>
                        )}
                      </div>
                      {revealedStage >= 5 && qcReadiness?.stages?.css_comparison && (
                        <p className={`text-[11px] mt-1.5 ml-7.5 ${qcReadiness.stages.css_comparison.status === 'passed' ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400'
                          }`}>
                          {qcReadiness.stages.css_comparison.message}
                        </p>
                      )}
                    </div>

                  </div>
                  )}

                  {modalStep === 'manual' && (() => {
                    const history = Array.isArray(bodJob?.reopen_history) ? bodJob.reopen_history : [];
                    const allRevisePoints = [...history].reverse().flatMap((rev: any) =>
                      Array.isArray(rev.points) ? rev.points.map((pt: any) => ({ ...pt, revision: rev.revision })) : []
                    );
                    const hasRevisePoints = allRevisePoints.length > 0;
                    const fixedCount = allRevisePoints.filter((p: any) => p.status === 'fixed').length;
                    const allFixed = fixedCount === allRevisePoints.length;

                    if (hasRevisePoints && !reviseConfirmed) {
                      return (
                        <div className="space-y-3 bg-background/60 border border-border/60 rounded-xl p-3.5">
                          <div className="p-3 rounded-lg border bg-card/60 border-rose-500/30 space-y-2.5">
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-xs font-semibold text-foreground">
                                Revise Points Verification
                              </span>
                              <span className={`px-2 py-0.5 rounded text-[10px] font-semibold border ${allFixed
                                  ? 'bg-emerald-500/10 text-emerald-600 border-emerald-500/30'
                                  : 'bg-amber-500/10 text-amber-600 border-amber-500/30'
                                }`}>
                                {fixedCount} / {allRevisePoints.length} Fixed
                              </span>
                            </div>
                            <div className="space-y-1.5 max-h-96 overflow-y-auto pr-1">
                              {allRevisePoints.map((pt: any, idx: number) => (
                                <div key={pt.id || idx} className="p-2 rounded border border-border/50 bg-background text-xs space-y-1.5">
                                  <div className="flex flex-col gap-2">
                                    <div className="min-w-0 flex-1 space-y-0.5">
                                      <div className="flex items-center gap-1.5">
                                        {pt.revision && (
                                          <span className="px-1.5 py-0.5 rounded text-[10px] font-bold font-mono bg-rose-500/15 text-rose-600">
                                            {pt.revision}
                                          </span>
                                        )}
                                        <span className="font-bold">#{idx + 1}</span>
                                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${pt.status === 'fixed' ? 'bg-emerald-500/15 text-emerald-600' : 'bg-amber-500/15 text-amber-600'}`}>
                                          {pt.status === 'fixed' ? 'Fixed' : 'Open'}
                                        </span>
                                      </div>
                                      <p className="m-0 text-foreground break-words">{pt.description}</p>
                                      {pt.fix_note && (
                                        <p className="m-0 text-[10px] text-emerald-700 bg-emerald-500/10 px-1.5 py-0.5 rounded">
                                          Note: {pt.fix_note}
                                        </p>
                                      )}
                                      {Array.isArray(pt.attachments) && pt.attachments.length > 0 && (
                                        <div className="flex flex-wrap gap-1.5 pt-1">
                                          {pt.attachments.map((att: any, aIdx: number) => (
                                            <a
                                              key={aIdx}
                                              href={`/api/v2/bod/jobs/${bodJobId}/reopen-attachments/${pt.revision}/${encodeURIComponent(att.saved_filename || att.filename)}`}
                                              target="_blank"
                                              rel="noopener noreferrer"
                                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-card border border-border hover:border-[#F8B88B] text-[10px] text-foreground no-underline"
                                              title={`Open ${att.filename} in new tab`}
                                            >
                                              <Paperclip size={10} className="text-[#EA580C] shrink-0" />
                                              <span className="truncate max-w-[160px]">{att.filename}</span>
                                            </a>
                                          ))}
                                        </div>
                                      )}
                                    </div>
                                    {pt.status !== 'fixed' && (
                                      <div className="flex items-center gap-2 pt-1.5 border-t border-border/40">
                                        <textarea
                                          rows={1}
                                          placeholder="Note (optional)"
                                          value={reviseFixNotes[pt.id] || ''}
                                          onChange={(e) => {
                                            setReviseFixNotes(prev => ({ ...prev, [pt.id]: e.target.value }))
                                            e.target.style.height = 'auto'
                                            e.target.style.height = `${e.target.scrollHeight}px`
                                          }}
                                          className="flex-1 px-2 py-1 text-[11px] bg-card border border-border rounded min-h-[28px] resize-none overflow-hidden focus:outline-none"
                                        />
                                        <div className="relative w-44">
                                          <button
                                            type="button"
                                            onClick={(e) => {
                                              const rect = e.currentTarget.getBoundingClientRect();
                                              setReviseCategoryPos({ top: rect.bottom + 4, left: rect.left });
                                              setReviseCategorySearch('');
                                              setOpenReviseCategoryId(prev => prev === pt.id ? null : pt.id);
                                            }}
                                            className="w-full px-2.5 py-1 text-[11px] bg-card border border-border rounded-md flex items-center justify-between gap-1.5 hover:border-primary/50 focus:outline-none cursor-pointer"
                                          >
                                            <span className={reviseFixCategories[pt.id] ? 'text-foreground font-medium truncate' : 'text-muted-foreground truncate'}>
                                              {reviseFixCategories[pt.id] || 'Select category...'}
                                            </span>
                                            <ChevronDown size={12} className={`text-muted-foreground shrink-0 transition-transform duration-150 ${openReviseCategoryId === pt.id ? 'rotate-180' : ''}`} />
                                          </button>
                                          {openReviseCategoryId === pt.id && (
                                            <div
                                              style={reviseCategoryPos ? { position: 'fixed', top: reviseCategoryPos.top, left: reviseCategoryPos.left } : undefined}
                                              className="z-[9999] w-56 max-h-60 overflow-y-auto bg-card border border-border rounded-xl shadow-xl py-1"
                                            >
                                              <div className="px-2 py-1 sticky top-0 bg-card border-b border-border/60">
                                                <input
                                                  type="text"
                                                  value={reviseCategorySearch}
                                                  onChange={(e) => setReviseCategorySearch(e.target.value)}
                                                  placeholder="Search category..."
                                                  autoFocus
                                                  className="w-full px-2 py-1 text-[11px] bg-background border border-border rounded focus:outline-none focus:border-primary"
                                                />
                                              </div>
                                              {[
                                                'File Name Error', 'Metadata Error', 'EISBN No Error', 'Image Error', 'Entity Error',
                                                'Tagging Error', 'Formatting Error', 'Text Error', 'Para Merge / Split Error', 'Listing Error',
                                                'Alignment / Indent Error', 'Internal Linking Error', 'External Linking Error', 'Text Spacing Error',
                                                'CSS Error', 'Rule Set Error', 'Top / Bottom Spacing Error', 'Epub Validator Error',
                                                'Correction Error', 'Navigation Error', 'Hyphenation Error', 'Table Error',
                                              ]
                                                .filter(c => !reviseCategorySearch.trim() || c.toLowerCase().includes(reviseCategorySearch.trim().toLowerCase()))
                                                .map(c => {
                                                const selected = reviseFixCategories[pt.id] === c;
                                                return (
                                                  <button
                                                    key={c}
                                                    type="button"
                                                    onClick={() => {
                                                      setReviseFixCategories(prev => ({ ...prev, [pt.id]: c }));
                                                      setOpenReviseCategoryId(null);
                                                    }}
                                                    className={`w-full flex items-center justify-between px-3 py-1.5 text-left text-[11px] transition-colors cursor-pointer ${
                                                      selected ? 'bg-primary/10 text-primary font-semibold' : 'text-foreground hover:bg-accent'
                                                    }`}
                                                  >
                                                    <span className="truncate">{c}</span>
                                                    {selected && <Check size={12} className="text-primary shrink-0" />}
                                                  </button>
                                                );
                                              })}
                                            </div>
                                          )}
                                        </div>
                                        <button
                                          type="button"
                                          disabled={!reviseFixCategories[pt.id]}
                                          onClick={async () => {
                                            try {
                                              const { data } = await api.put(`/bod/jobs/${bodJobId}/revise-points/${pt.id}`, {
                                                status: 'fixed',
                                                error_category: reviseFixCategories[pt.id],
                                                fix_note: (reviseFixNotes[pt.id] || '').trim() || undefined,
                                              });
                                              setBodJob((prev: any) => prev ? { ...prev, reopen_history: data.reopen_history } : prev);
                                            } catch (err) {
                                              console.error(err);
                                            }
                                          }}
                                          className="px-2 py-1 rounded text-[10px] font-bold bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                                        >
                                          Mark Fixed
                                        </button>
                                      </div>
                                    )}
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        </div>
                      );
                    }

                    return (
                  <div className="space-y-2.5 bg-background/60 border border-border/60 rounded-xl p-3.5">
                    <div className="p-3 rounded-lg border bg-card/60 border-border/40">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2.5 text-xs text-foreground">
                          <div className={`w-5 h-5 rounded-full flex items-center justify-center font-bold text-[10px] shrink-0 border ${manualVerified
                              ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30'
                              : 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/30'
                            }`}>6</div>
                          <span className="font-semibold">Stage 6:</span>
                          <span className="text-foreground">Manual Verification</span>
                        </div>
                        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold border ${manualVerified
                            ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20'
                            : 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20'
                          }`}>
                          {manualVerified ? <><CheckCircle2 className="w-3 h-3" /> Confirmed</> : `${manualCheckedCount} of ${MANUAL_CHECK_LABELS.length} checked`}
                        </span>
                      </div>

                      <div className="mt-3 h-1.5 w-full rounded-full bg-muted overflow-hidden">
                        <div
                          className="h-full bg-emerald-500 transition-all duration-300"
                          style={{ width: `${(manualCheckedCount / MANUAL_CHECK_LABELS.length) * 100}%` }}
                        />
                      </div>

                      <div className="mt-3 space-y-1.5">
                        {MANUAL_CHECKS_LIST.map(({ title, description }, i) => (
                          <label
                            key={title}
                            className={`flex items-center gap-2.5 px-2.5 py-2 rounded-md border cursor-pointer transition-colors ${manualChecks[i]
                                ? 'bg-emerald-500/5 border-emerald-500/30'
                                : 'bg-background/40 border-border/50 hover:bg-muted/40'
                              }`}
                          >
                            <input
                              type="checkbox"
                              checked={manualChecks[i]}
                              onChange={(e) => setManualChecks(prev => prev.map((v, j) => (j === i ? e.target.checked : v)))}
                              className="rounded border-border text-emerald-600 focus:ring-emerald-500 cursor-pointer h-3.5 w-3.5"
                            />
                            <span className="flex flex-col select-none">
                              <span className={`text-[11px] font-medium ${manualChecks[i] ? 'text-foreground' : 'text-muted-foreground'}`}>
                                {title}
                              </span>
                              {description && (
                                <span className="text-[10px] text-muted-foreground mt-0.5">{description}</span>
                              )}
                            </span>
                          </label>
                        ))}
                      </div>

                      <div className="mt-2.5 flex justify-end">
                        <button
                          type="button"
                          onClick={() => setManualChecks(MANUAL_CHECK_LABELS.map(() => true))}
                          disabled={manualVerified}
                          className="text-[11px] text-primary hover:underline disabled:opacity-40 disabled:no-underline disabled:cursor-not-allowed"
                        >
                          Tick all
                        </button>
                      </div>
                    </div>
                  </div>
                    );
                  })()}

                </div>

                </div>

                <div className="flex items-center justify-end gap-2.5 pt-3 border-t border-border/60 shrink-0">
                  {modalStep === 'checks' ? (
                    <>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setShowBodCompleteModal(false)}
                      disabled={isCompletingBod}
                    >
                      Cancel
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      className="text-white font-semibold bg-emerald-600 hover:bg-emerald-700"
                      onClick={() => setModalStep('manual')}
                      disabled={!automaticPassed || isCheckingQc}
                    >
                      Next: Manual verification
                    </Button>
                    </>
                  ) : (
                  <div className="w-full space-y-3">
                  <div className="p-3 rounded-lg border border-border/60 bg-background/60 space-y-2 text-left">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold text-foreground">Delivery Notes (Optional)</span>
                      <button
                        type="button"
                        disabled={
                          deliveryNotes.length > 0 &&
                          !deliveryNotes[deliveryNotes.length - 1].text.trim() &&
                          !deliveryNotes[deliveryNotes.length - 1].saved_filename
                        }
                        onClick={() =>
                          setDeliveryNotes(prev => [
                            ...prev,
                            { id: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`, text: '' },
                          ])
                        }
                        className="text-[11px] font-semibold text-primary hover:underline disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                      >
                        + Add Note
                      </button>
                    </div>
                    {deliveryNotes.length === 0 ? (
                      <p className="text-[11px] text-muted-foreground m-0">No delivery notes added.</p>
                    ) : (
                      <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
                        {deliveryNotes.map((dn, idx) => (
                          <div key={dn.id} className="p-2 rounded border border-border/50 bg-card space-y-1.5">
                            <div className="flex items-start gap-2">
                              <textarea
                                ref={(el) => {
                                  if (el) {
                                    el.style.height = 'auto';
                                    el.style.height = `${el.scrollHeight}px`;
                                  }
                                }}
                                rows={2}
                                value={dn.text}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  setDeliveryNotes(prev => prev.map((x, i) => (i === idx ? { ...x, text: val } : x)));
                                  e.target.style.height = 'auto';
                                  e.target.style.height = `${e.target.scrollHeight}px`;
                                }}
                                placeholder={`Delivery note #${idx + 1}...`}
                                className="flex-1 px-3 py-2 text-xs bg-background border border-border rounded-lg resize-none overflow-hidden focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary/30"
                              />
                              <button
                                type="button"
                                onClick={() => setDeliveryNotes(prev => prev.filter((_, i) => i !== idx))}
                                className="text-[11px] text-rose-500 hover:text-rose-600 px-1.5 py-1 cursor-pointer"
                                title="Delete note"
                              >
                                ✕
                              </button>
                            </div>
                            <div className="flex items-center justify-between gap-2 text-[11px]">
                              <label className="inline-flex items-center gap-1 text-primary hover:underline cursor-pointer">
                                <Paperclip size={11} />
                                <span>{dn.image_filename ? `Replace image (${dn.image_filename})` : 'Upload image'}</span>
                                <input
                                  type="file"
                                  accept="image/*"
                                  className="hidden"
                                  onChange={async (e) => {
                                    const f = e.target.files?.[0];
                                    e.target.value = '';
                                    if (!f || !bodJobId) return;
                                    const fd = new FormData();
                                    fd.append('file', f);
                                    try {
                                      const { data } = await api.post(`/bod/jobs/${bodJobId}/delivery-notes/upload-image`, fd, {
                                        headers: { 'Content-Type': 'multipart/form-data' },
                                      });
                                      setDeliveryNotes(prev =>
                                        prev.map((x, i) =>
                                          i === idx
                                            ? { ...x, image_filename: data.filename, saved_filename: data.saved_filename }
                                            : x
                                        )
                                      );
                                    } catch (err) {
                                      console.error(err);
                                    }
                                  }}
                                />
                              </label>
                              {dn.saved_filename && bodJobId && (
                                <a
                                  href={`/api/v2/bod/jobs/${bodJobId}/delivery-notes/images/${encodeURIComponent(dn.saved_filename)}`}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="text-[10px] text-muted-foreground hover:text-foreground underline"
                                >
                                  Preview
                                </a>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center justify-end gap-2.5">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setShowBodCompleteModal(false)}
                    disabled={isCompletingBod}
                  >
                    Cancel
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setModalStep('checks')}
                    disabled={isCompletingBod}
                  >
                    Back
                  </Button>
                  {(() => {
                    const history = Array.isArray(bodJob?.reopen_history) ? bodJob.reopen_history : [];
                    const allRevisePoints = history.flatMap((rev: any) =>
                      Array.isArray(rev.points) ? rev.points : []
                    );
                    const hasRevisePoints = allRevisePoints.length > 0;
                    const allFixed = allRevisePoints.every((p: any) => p.status === 'fixed');
                    if (hasRevisePoints && !reviseConfirmed) {
                      return (
                        <Button
                          variant="primary"
                          size="sm"
                          disabled={!allFixed}
                          onClick={() => setReviseConfirmed(true)}
                        >
                          Continue to Manual Verification
                        </Button>
                      );
                    }
                    return (
                  <Button
                    variant="primary"
                    size="sm"
                    className={`text-white font-semibold ${qcReadiness?.all_passed && manualVerified
                        ? 'bg-emerald-600 hover:bg-emerald-700'
                        : 'bg-muted text-muted-foreground opacity-60 cursor-not-allowed'
                      }`}
                    onClick={async () => {
                      if (!qcReadiness?.all_passed || !manualVerified) return;
                      if (bodJobId) {
                        try {
                          await api.put(`/bod/jobs/${bodJobId}/delivery-notes`, { delivery_notes: deliveryNotes });
                        } catch (err) {
                          console.error('Failed to save delivery notes', err);
                        }
                      }
                      setShowBodCompleteModal(false);
                      await completeBodQC();
                    }}
                    disabled={isCompletingBod || isCheckingQc || !qcReadiness?.all_passed || !manualVerified}
                    leftIcon={isCompletingBod ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                  >
                    {isCompletingBod
                      ? (isCheckQcOnly ? 'Returning to BOD…' : (isProductionStage ? 'Completing Production…' : 'Completing QC…'))
                      : (isCheckQcOnly ? 'Verified & Back to BOD' : (isProductionStage ? 'Yes, Complete Production' : 'Yes, Complete QC'))}
                  </Button>
                    );
                  })()}
                  </div>
                  </div>
                  )}
                </div>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>

      <motion.div
        className="space-y-6 w-full p-4 md:p-6 lg:p-8 text-text"
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -8 }}
        transition={{ duration: 0.22 }}
      >
        {/* ── Sticky header ──────────────────────────────────────────────────── */}
        <div className="border-b border-border/60 pb-4 flex flex-row items-start justify-between gap-4 flex-wrap">
          <div className="flex items-start gap-3 min-w-[320px] flex-1">
            <Button
              variant="ghost"
              size="sm"
              onClick={handleBack}
              className="shrink-0 h-9 w-9 p-0 rounded-lg mt-0.5"
            >
              <ArrowLeft className="w-4 h-4" />
            </Button>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2.5 flex-wrap">
                <h1
                  className="text-2xl font-bold font-serif text-text tracking-tight truncate m-0"
                  title={project?.project_name || folderName}
                >
                  {project?.project_name || folderName}
                </h1>
                {project && (
                  <span
                    className={`capitalize font-bold px-2 py-0.5 rounded-md text-[9px] border shrink-0 ${project.validation_status === 'pass' || project.validation_status === 'validated' || project.validation_status === 'Completed'
                      ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600 dark:text-emerald-400'
                      : project.validation_status === 'in_progress' || project.validation_status === 'in-progress' || project.validation_status === 'In Progress'
                        ? 'bg-amber-500/10 border-amber-500/20 text-amber-600 dark:text-amber-400'
                        : 'bg-primary/10 border-primary/20 text-primary'
                      }`}
                  >
                    {project.validation_status === 'pass' || project.validation_status === 'validated' || project.validation_status === 'Completed'
                      ? 'Completed'
                      : project.validation_status === 'in_progress' || project.validation_status === 'in-progress' || project.validation_status === 'In Progress'
                        ? 'In Progress'
                        : 'Active'}
                  </span>
                )}
              </div>
              <div className="text-xs text-muted mt-1.5 flex flex-col gap-1.5 font-sans">
                {project ? (
                  <>
                    <span className="font-medium text-foreground/80">
                      {project.client} {project.client_code && `(${project.client_code})`}
                    </span>
                  </>
                ) : (
                  <span className="font-mono text-[11px] font-semibold">{folderName}</span>
                )}
                {validationData && validationData.customer !== undefined && (
                  <div>
                    {validationData.customer ? (
                      <span
                        className="inline-flex items-center gap-1 rounded-full bg-primary/10 text-primary px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider"
                        title={`Detected customer: ${validationData.customer}`}
                      >
                        {validationData.customer}
                      </span>
                    ) : (
                      <span
                        className="inline-flex items-center rounded-full bg-muted text-muted-foreground px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider"
                        title="No customer rules matched — running general rules only"
                      >
                        General only
                      </span>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          {!isClassificationSetupRequired && (
            <div className="flex flex-col items-start sm:items-end gap-2 font-sans ml-auto">
              {/* Main top action buttons */}
              <div className="flex items-center gap-2 flex-wrap sm:justify-end">
                <button
                  onClick={() => {
                    const id = params.projectId || params.folderName;
                    const qs = searchParams.toString();
                    navigate(`/post-production/epub-validator/${id}/viewer${qs ? `?${qs}` : ''}`);
                  }}
                  className="inline-flex flex-row items-center justify-center gap-2 px-4 py-2 h-9 text-xs font-semibold rounded-lg border bg-card border-border hover:bg-primary/10 text-foreground hover:border-primary/40 hover:text-primary transition-all shadow-xs shrink-0 whitespace-nowrap cursor-pointer"
                  title="Open side-by-side PDF vs EPUB Viewer"
                >
                  <BookMarked className="w-4 h-4 shrink-0" />
                  <span className="whitespace-nowrap">Viewer</span>
                </button>

                <button
                  onClick={() => setActiveCategoryTab('summary')}
                  className={cn(
                    "inline-flex flex-row items-center justify-center gap-2 px-4 py-2 h-9 text-xs font-semibold rounded-lg border transition-all shadow-xs shrink-0 whitespace-nowrap",
                    activeCategoryTab === 'summary'
                      ? "bg-primary text-white border-primary"
                      : "bg-card border-border hover:bg-primary/10 text-foreground hover:border-primary/40 hover:text-primary"
                  )}
                >
                  <BookMarked className="w-4 h-4 shrink-0" />
                  <span className="whitespace-nowrap">Analysis Report</span>
                </button>

                <DropdownMenu.Root>
                  <DropdownMenu.Trigger asChild>
                    <button
                      disabled={isValidating || isLoading}
                      className="inline-flex items-center gap-2 px-3 py-2 h-9 text-xs font-semibold rounded-lg border border-border bg-card hover:bg-muted text-foreground transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                    >
                      <span className="truncate max-w-[140px]">
                        {validationCategory ? validationCategory : 'All Categories'}
                      </span>
                      <ChevronDown className="w-3.5 h-3.5 opacity-50 shrink-0" />
                    </button>
                  </DropdownMenu.Trigger>
                  <DropdownMenu.Portal>
                    <DropdownMenu.Content
                      align="start"
                      sideOffset={4}
                      className="z-50 w-48 bg-card border border-border/80 rounded-lg shadow-lg overflow-hidden font-sans p-1 animate-in fade-in zoom-in-95"
                    >
                      <DropdownMenu.Item
                        onClick={() => setValidationCategory('')}
                        className="flex items-center gap-2 px-2 py-1.5 text-xs rounded-md cursor-pointer outline-none data-[highlighted]:bg-primary/10 data-[highlighted]:text-primary transition-colors text-foreground font-medium"
                      >
                        <span className="flex-1">All Categories</span>
                        {validationCategory === '' && <Check className="w-3.5 h-3.5 text-primary shrink-0" />}
                      </DropdownMenu.Item>

                      {availableCategories.length > 0 && <DropdownMenu.Separator className="h-px bg-border/60 my-1 mx-1" />}

                      {availableCategories.map((cat) => (
                        <DropdownMenu.Item
                          key={cat}
                          onClick={() => setValidationCategory(cat)}
                          className="flex items-center gap-2 px-2 py-1.5 text-xs rounded-md cursor-pointer outline-none data-[highlighted]:bg-primary/10 data-[highlighted]:text-primary transition-colors text-foreground"
                        >
                          <span className="flex-1 truncate">{cat}</span>
                          {validationCategory === cat && <Check className="w-3.5 h-3.5 text-primary shrink-0" />}
                        </DropdownMenu.Item>
                      ))}
                    </DropdownMenu.Content>
                  </DropdownMenu.Portal>
                </DropdownMenu.Root>

                <button
                  onClick={handleValidateAll}
                  disabled={isValidating || isLoading}
                  className="inline-flex flex-row items-center justify-center gap-2 px-4 py-2 h-9 text-xs font-semibold rounded-lg bg-primary text-white hover:bg-primary/90 transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed shrink-0 whitespace-nowrap"
                >
                  {!isValidating && (
                    <Play className="w-4 h-4 shrink-0 text-white fill-white" />
                  )}
                  <span className="whitespace-nowrap text-white">
                    {isValidating
                      ? 'Validating…'
                      : hasValidated ? 'Re-run validation' : 'Validate all'}
                  </span>
                </button>

                <button
                  onClick={handleRunEpubCheck}
                  disabled={isEpubCheckRunning || isLoading || isValidating}
                  className="inline-flex flex-row items-center justify-center gap-2 px-4 py-2 h-9 text-xs font-semibold rounded-lg border border-border bg-card hover:bg-primary/10 text-foreground hover:border-primary/40 hover:text-primary transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed shrink-0 whitespace-nowrap"
                >
                  {isEpubCheckRunning ? (
                    <Loader2 className="w-4 h-4 animate-spin shrink-0" />
                  ) : (
                    <CheckSquare className="w-4 h-4 shrink-0" />
                  )}
                  <span className="whitespace-nowrap">
                    {isEpubCheckRunning ? `EPUBCheck… ${fmtElapsed(epubCheckElapsed)}` : epubCheckReport ? 'Re-run EPUBCheck' : 'Run EPUBCheck'}
                  </span>
                </button>

                <button
                  onClick={handleRunAce}
                  disabled={isAceRunning || isLoading || isValidating}
                  className="inline-flex flex-row items-center justify-center gap-2 px-4 py-2 h-9 text-xs font-semibold rounded-lg border border-border bg-card hover:bg-primary/10 text-foreground hover:border-primary/40 hover:text-primary transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed shrink-0 whitespace-nowrap"
                >
                  {isAceRunning ? (
                    <Loader2 className="w-4 h-4 animate-spin shrink-0" />
                  ) : (
                    <ShieldCheck className="w-4 h-4 shrink-0" />
                  )}
                  <span className="whitespace-nowrap">
                    {isAceRunning ? `Checking… ${fmtElapsed(aceElapsed)}` : aceReport ? 'Re-run accessibility' : 'Accessibility check'}
                  </span>
                </button>

              </div>

              {/* Secondary row below: View report options & Export */}
              <div className="flex items-center gap-2 flex-wrap text-xs pt-0.5 sm:justify-end w-full">
                {aceReport && !isAceRunning && (
                  <button
                    onClick={() => setAceModalOpen(true)}
                    disabled={isValidating}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-semibold bg-primary/10 text-primary hover:bg-primary/20 transition-all border border-primary/20 disabled:opacity-50 disabled:cursor-not-allowed disabled:pointer-events-none"
                  >
                    <Eye className="w-3.5 h-3.5 shrink-0" />
                    <span>View Accessibility Report</span>
                  </button>
                )}

                {epubCheckReport && !isEpubCheckRunning && (
                  <button
                    onClick={() => setEpubCheckModalOpen(true)}
                    disabled={isValidating}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-semibold bg-primary/10 text-primary hover:bg-primary/20 transition-all border border-primary/20 disabled:opacity-50 disabled:cursor-not-allowed disabled:pointer-events-none"
                  >
                    <Eye className="w-3.5 h-3.5 shrink-0" />
                    <span>View EPUBCheck Report</span>
                  </button>
                )}

                {fromSource === 'bod' && bodJobId && (canCompleteBodStage || isCheckQcOnly) && (
                  <button
                    onClick={() => setShowBodCompleteModal(true)}
                    disabled={isCompletingBod || isValidating || isAceRunning || isEpubCheckRunning}
                    className={`inline-flex flex-row items-center justify-center gap-2 px-3.5 py-1.5 h-8 text-xs font-semibold rounded-lg text-white transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed shrink-0 whitespace-nowrap ${
                      isCheckQcOnly ? 'bg-primary hover:bg-primary/90' : 'bg-emerald-600 hover:bg-emerald-700'
                    }`}
                    title={isCheckQcOnly
                      ? "Check all QC stages and return to BOD internal page without moving stage"
                      : (isProductionStage
                        ? "Complete production checks, save validated EPUB to BOD folder, and move job to QC"
                        : "Update latest EPUB, ACE report, and EPUBCheck to BOD folder, archive previous files to _before, and move job to Dispatch")}
                  >
                    {isCompletingBod ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
                    ) : (
                      <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                    )}
                    <span className="whitespace-nowrap">
                      {isCheckQcOnly
                        ? (isCompletingBod ? 'Returning to BOD…' : 'Check QC')
                        : (isCompletingBod
                          ? (isProductionStage ? 'Completing Production…' : 'Completing QC…')
                          : (isProductionStage ? 'Complete Production' : 'Completed QC'))}
                    </span>
                  </button>
                )}

                <button
                  onClick={handleExport}
                  disabled={isExporting || isLoading || isValidating}
                  className="inline-flex flex-row items-center justify-center gap-2 px-3 py-1.5 h-8 text-xs font-semibold rounded-lg border border-border bg-card hover:bg-primary/10 text-foreground hover:border-primary/40 hover:text-primary transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed shrink-0 whitespace-nowrap"
                >
                  {isExporting ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
                  ) : (
                    <Download className="w-3.5 h-3.5 shrink-0" />
                  )}
                  <span className="whitespace-nowrap">{isExporting ? 'Exporting…' : 'Export EPUB'}</span>
                </button>

                {validationData?.customer === 'GWP000' && (
                  <button
                    onClick={async () => {
                      try {
                        setIsExporting(true);
                        const result = await exportQaReport(folderName);
                        triggerDownload(result.blob, result.filename);
                        toast.success('QA Report downloaded');
                      } catch (err) {
                        toast.error(err instanceof Error ? err.message : 'Failed to download report');
                      } finally {
                        setIsExporting(false);
                      }
                    }}
                    disabled={isExporting || isLoading || isValidating}
                    className="inline-flex flex-row items-center justify-center gap-2 px-3 py-1.5 h-8 text-xs font-semibold rounded-lg border border-border bg-card hover:bg-green-500/10 text-green-700 hover:border-green-500/40 hover:text-green-600 transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed shrink-0 whitespace-nowrap"
                  >
                    <Download className="w-3.5 h-3.5 shrink-0" />
                    <span className="whitespace-nowrap">Download QA Report</span>
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        {/* ── Content ────────────────────────────────────────────────────────── */}
        <div className="space-y-6 relative min-h-[60vh]">
          <AnimatePresence>
            {isValidating && (
              <>
                {/* Full-height backdrop with lighter blur */}
                <motion.div
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="absolute -inset-x-4 -inset-y-4 z-40 bg-background/40 backdrop-blur-[3px] rounded-xl h-[calc(100%+2rem)]"
                />

                {/* Fixed modal card so it stays in viewport without taking up document space */}
                <motion.div
                  initial={{ opacity: 0, scale: 0.96 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.96 }}
                  className="fixed inset-0 z-50 flex items-center justify-center pointer-events-none"
                >
                  <div className="bg-card p-8 rounded-2xl shadow-xl border border-border w-full max-w-md flex flex-col items-center pointer-events-auto mt-16">
                    <Loader2 className="w-12 h-12 text-primary animate-spin mb-4" />
                    <h3 className="text-xl font-bold mb-2 text-foreground">Validating EPUB</h3>
                    <p className="text-sm text-muted-foreground mb-8 text-center">
                      Please wait while we check your book against the rules.
                    </p>

                    <div className="w-full space-y-2">
                      {validationProgress?.status === 'running' && (
                        <div className="flex items-center justify-between px-1 text-xs font-mono text-muted-foreground">
                          <span className="truncate max-w-[280px]">
                            {validationProgress.origin === 'customer' ? '🏷 ' : '📋 '}
                            {validationProgress.rule_id} — {validationProgress.rule_name}
                          </span>
                          <span className="shrink-0 ml-2 font-bold tabular-nums">
                            {validationProgress.index} / {validationProgress.total}
                          </span>
                        </div>
                      )}
                      <div className="h-2 w-full bg-muted overflow-hidden relative rounded-full">
                        {validationProgress?.status === 'running' && validationProgress.total ? (
                          <motion.div
                            className="h-full bg-primary rounded-full absolute left-0 top-0"
                            animate={{
                              width: `${Math.round(((validationProgress.index ?? 0) / validationProgress.total) * 100)}%`,
                            }}
                            transition={{ duration: 0.3, ease: 'easeOut' }}
                          />
                        ) : (
                          <motion.div
                            className="h-full w-1/3 bg-primary rounded-full absolute"
                            animate={{ x: ['-100%', '400%'] }}
                            transition={{ repeat: Infinity, duration: 1.4, ease: 'easeInOut' }}
                          />
                        )}
                      </div>
                      <div className="flex justify-between items-center text-xs text-muted-foreground pt-1 px-1 font-semibold">
                        <span>{fmtElapsed(elapsed)}</span>
                        {validationProgress?.status === 'running' && validationProgress.total && (
                          <span>{Math.round(((validationProgress.index ?? 0) / validationProgress.total) * 100)}%</span>
                        )}
                      </div>
                    </div>
                  </div>
                </motion.div>
              </>
            )}
          </AnimatePresence>
          {/* Validation error banner */}
          {validationError && (
            <div className="flex items-center gap-2 px-4 py-3 rounded-lg bg-danger/10 border border-danger/20 text-xs text-danger font-sans">
              <XCircle className="w-4 h-4 flex-shrink-0" />
              {validationError}
            </div>
          )}

          {/* ── File Classification Setup ───────────────────────────────────── */}
          {!isLoading && xhtmlFiles.length > 0 && (!project?.file_mappings || Object.keys(project.file_mappings).length === 0) ? (
            <FileClassificationSetup
              folderName={folderName}
              xhtmlFiles={xhtmlFiles}
              onComplete={() => queryClient.invalidateQueries({ queryKey: ['epub-projects'] })}
            />
          ) : (
            <>
              {/* Accessibility check error banner */}
              {aceError && (
                <div className="flex items-start justify-between gap-3 px-4 py-3 rounded-lg bg-danger/10 border border-danger/20 text-xs text-danger font-sans">
                  <div className="flex items-start gap-2">
                    <XCircle className="w-4 h-4 flex-shrink-0 mt-0.5" />
                    <span>{aceError}</span>
                  </div>
                  <button
                    onClick={() => setAceError(null)}
                    className="text-xs font-semibold hover:underline shrink-0"
                  >
                    Dismiss
                  </button>
                </div>
              )}

              {/* Export success banner */}
              <AnimatePresence>
                {exportSuccess && (
                  <motion.div
                    className="flex items-center gap-2 px-4 py-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-700 dark:bg-emerald-950/30 dark:border-emerald-900/40 dark:text-emerald-400 font-sans"
                    initial={{ opacity: 0, y: -4 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -4 }}
                    transition={{ duration: 0.2 }}
                  >
                    <CheckCircle2 className="w-4 h-4 flex-shrink-0" />
                    EPUB exported successfully — check your downloads.
                  </motion.div>
                )}
              </AnimatePresence>

              {/* ── Categorized file cards layout (with Rules Sidebar if validated) ─────────── */}
              {isLoading ? (
                <SkeletonGrid />
              ) : isError || !filesData?.status ? (
                <EmptyState
                  icon={FileCode2}
                  title="Could not load files"
                  description="Make sure the folder is existing and accessible."
                  action={
                    <Button onClick={() => navigate('/post-production/epub-validator')} className="font-semibold text-xs">
                      Back to Dashboard
                    </Button>
                  }
                />
              ) : allBackendFiles.length === 0 ? (
                <EmptyState
                  icon={FileCode2}
                  title="No files found"
                  description="This EPUB folder doesn't contain any files."
                  action={
                    <Button onClick={() => navigate('/post-production/epub-validator')} className="font-semibold text-xs">
                      Back to Dashboard
                    </Button>
                  }
                />
              ) : (
                <div className="flex flex-col lg:flex-row gap-6 items-start">
                  {/* Left Rules Sidebar (Validation Rules with Scroll Option) */}
                  {hasValidated && (ruleSummary.generalBook.length > 0 || ruleSummary.general.length > 0 || ruleSummary.customer.length > 0) && (
                    <div className="w-full lg:w-80 xl:w-96 shrink-0 bg-card rounded-xl border border-border/80 shadow-sm p-4 space-y-4 font-sans">
                      <div className="flex items-center justify-between border-b border-border/60 pb-2.5">
                        <div>
                          <h2 className="text-xs font-bold uppercase tracking-wider text-muted-foreground font-serif">
                            Validation Rules
                          </h2>
                          <p className="text-[11px] text-muted-foreground mt-0.5 font-sans">
                            Click a rule to explore issues
                          </p>
                        </div>
                        {selectedRuleFilter && (
                          <button
                            onClick={() => setSelectedRuleFilter(null)}
                            className="text-[11px] text-primary hover:underline font-semibold"
                          >
                            Reset
                          </button>
                        )}
                      </div>

                      <div className="space-y-4 max-h-[calc(100vh-14rem)] min-h-[250px] overflow-y-auto pr-1.5 scrollbar-thin scrollbar-thumb-border font-sans">

                        {/* ── General Book Rules (book-scope) ───────────────────── */}
                        {ruleSummary.generalBook.length > 0 && (
                          <div className="space-y-1.5">
                            <div className="flex items-center justify-between px-1">
                              <div className="flex items-center gap-1.5">
                                <BookMarked className="w-3 h-3 text-slate-500" />
                                <span className="text-[11px] font-bold text-slate-600 dark:text-slate-400 uppercase tracking-wide">
                                  General Book
                                </span>
                              </div>
                              <span className="text-[10px] text-muted-foreground font-mono">
                                ({ruleSummary.generalBook.length})
                              </span>
                            </div>
                            <div className="space-y-1">
                              {renderGroupedRules(
                                ruleSummary.generalBook,
                                (r) => () => toggleRuleFilter(r.rule_id || r.rule_name),
                                (r, ruleKey) => selectedRuleFilter === ruleKey,
                                () => 'Book-scope rule',
                                'bg-slate-500/10 border-slate-500/40 ring-1 ring-slate-500/30 text-slate-700 dark:text-slate-300 font-bold shadow-xs',
                                'hover:bg-slate-500/5 hover:border-slate-500/30',
                                'text-slate-500 bg-slate-100 dark:bg-slate-800'
                              )}
                            </div>
                          </div>
                        )}

                        {/* ── General File Rules ─────────────────────────────────── */}
                        {ruleSummary.general.length > 0 && (
                          <div className={cn('space-y-1.5', ruleSummary.generalBook.length > 0 && 'pt-2 border-t border-border/40')}>
                            <div className="flex items-center justify-between px-1">
                              <div className="flex items-center gap-1.5">
                                <FileCode2 className="w-3 h-3 text-foreground/60" />
                                <span className="text-[11px] font-bold text-foreground/80 uppercase tracking-wide">
                                  General
                                </span>
                              </div>
                              <span className="text-[10px] text-muted-foreground font-mono">
                                ({ruleSummary.general.length})
                              </span>
                            </div>
                            <div className="space-y-1">
                              {renderGroupedRules(
                                ruleSummary.general,
                                (r) => () => toggleRuleFilter(r.rule_id || r.rule_name),
                                (r, ruleKey) => selectedRuleFilter === ruleKey,
                                (r) => `${r.files.size} file${r.files.size !== 1 ? 's' : ''} affected`,
                                'bg-slate-500/10 border-slate-500/40 ring-1 ring-slate-500/30 text-slate-700 dark:text-slate-300 font-bold shadow-xs',
                                'hover:bg-slate-500/5 hover:border-slate-500/30',
                                'text-slate-500 bg-slate-100 dark:bg-slate-800'
                              )}
                            </div>
                          </div>
                        )}

                        {/* ── Customer Rules ─────────────────────────────────────── */}
                        {ruleSummary.customer.length > 0 && (
                          <div className="space-y-1.5 pt-2 border-t border-border/40">
                            <div className="flex items-center justify-between px-1">
                              <div className="flex items-center gap-1.5">
                                <User className="w-3 h-3 text-primary" />
                                <span className="text-[11px] font-bold text-primary uppercase tracking-wide">
                                  {ruleSummary.customerName
                                    ? `${ruleSummary.customerName.charAt(0).toUpperCase()}${ruleSummary.customerName.slice(1)} Rules`
                                    : 'Customer Rules'}
                                </span>
                              </div>
                              <span className="text-[10px] text-muted-foreground font-mono">
                                ({ruleSummary.customer.length})
                              </span>
                            </div>
                            <div className="space-y-1">
                              {renderGroupedRules(
                                ruleSummary.customer,
                                (r) => () => toggleRuleFilter(r.rule_id || r.rule_name),
                                (r, ruleKey) => selectedRuleFilter === ruleKey,
                                (r) => r.hasFileEntries
                                  ? (r.files.size > 0 ? `${r.files.size} file${r.files.size !== 1 ? 's' : ''} affected` : 'Passed')
                                  : 'Book-scope rule',
                                'bg-primary/10 border-primary/40 ring-1 ring-primary/30 text-primary font-bold shadow-xs',
                                'hover:bg-primary/5 hover:border-primary/30 hover:text-primary',
                                'text-primary/80 bg-primary/10'
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Main Right Area: Summary Stats + Top Category Tabs on top, Files below */}
                  <div className="flex-1 min-w-0 space-y-6">

                    {/* ── Book Overview Panel (shown when a rule with book-scope issues is selected) ─── */}
                    {selectedRuleFilter && (() => {
                      const bookEntries = validationData?.files.filter(
                        (e) => {
                          if ((e.rule_id || e.rule_name) !== selectedRuleFilter) return false;
                          const fname = e.file_details.file_name;
                          if (!fname || fname === '[book-level]' || fname === '') return true;
                          // If it's mapped to a specific file, check if that file exists in the EPUB.
                          // If the file doesn't exist, we treat it as a book-level issue (e.g. missing file).
                          const relPath = e.file_details.relative_path;
                          const existsInEpub = allBackendFiles.some(bf => bf.path === relPath || bf.file_name === fname);
                          return !existsInEpub;
                        }
                      ) ?? [];

                      const allIssues = bookEntries.flatMap((e) => e.result.issues).filter(i => !i.is_ignored);
                      if (allIssues.length === 0) return null; // Don't show panel if no book-scope issues exist

                      // Look up rule metadata from all lists
                      const bookRule = [...ruleSummary.generalBook, ...ruleSummary.general, ...ruleSummary.customer].find(
                        (r) => (r.rule_id || r.rule_name) === selectedRuleFilter
                      );

                      return (
                        <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/50 p-4 shadow-sm font-sans">
                          {/* Header */}
                          <div className="flex items-start justify-between mb-3 gap-3">
                            <div className="flex items-center gap-2 min-w-0">
                              <BookMarked className="w-4 h-4 text-slate-500 shrink-0" />
                              <div className="min-w-0">
                                <p className="text-sm font-bold text-foreground font-serif truncate">
                                  {bookRule?.rule_name ?? selectedRuleFilter}
                                </p>
                                <p className="text-[11px] font-mono text-slate-500 mt-0.5">{selectedRuleFilter} · Book-scope issues</p>
                              </div>
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                              {(bookRule?.errors ?? 0) > 0 && (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-red-100 dark:bg-red-900/30 text-red-600 dark:text-red-400">
                                  <XCircle className="w-3 h-3" /> {bookRule!.errors} error{bookRule!.errors !== 1 ? 's' : ''}
                                </span>
                              )}
                              {(bookRule?.warnings ?? 0) > 0 && (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-amber-100 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400">
                                  <AlertTriangle className="w-3 h-3" /> {bookRule!.warnings} warning{bookRule!.warnings !== 1 ? 's' : ''}
                                </span>
                              )}
                              <button
                                onClick={() => setSelectedRuleFilter(null)}
                                className="ml-1 p-1 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-500 hover:text-foreground transition-colors"
                                title="Close"
                              >
                                <XIcon className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>

                          {/* Issues list */}
                          {allIssues.length === 0 ? (
                            <div className="flex items-center gap-2 py-2 text-[12px] text-emerald-600 dark:text-emerald-400">
                              <CheckCircle2 className="w-4 h-4" />
                              No issues found for this rule.
                            </div>
                          ) : (
                            <div className="space-y-1.5 max-h-56 overflow-y-auto pr-1 scrollbar-thin scrollbar-thumb-border">
                              {allIssues.map((issue, idx) => {
                                const cat = (issue.category ?? '').toLowerCase();
                                const isError = cat === 'error';
                                const isInfo = cat === 'info';
                                return (
                                  <div
                                    key={idx}
                                    className={cn(
                                      'flex items-start gap-2.5 rounded-lg px-3 py-2 text-xs border',
                                      isError
                                        ? 'bg-red-50 dark:bg-red-950/30 border-red-200 dark:border-red-800/40 text-red-700 dark:text-red-300'
                                        : isInfo
                                          ? 'bg-sky-50 dark:bg-sky-950/30 border-sky-200 dark:border-sky-800/40 text-sky-700 dark:text-sky-300'
                                          : 'bg-amber-50 dark:bg-amber-950/30 border-amber-200 dark:border-amber-800/40 text-amber-700 dark:text-amber-300',
                                    )}
                                  >
                                    {isError ? (
                                      <XCircle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-red-500" />
                                    ) : isInfo ? (
                                      <InfoIcon className="w-3.5 h-3.5 shrink-0 mt-0.5 text-sky-500" />
                                    ) : (
                                      <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-500" />
                                    )}
                                    <span className="leading-relaxed font-sans">{issue.message}</span>
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      );
                    })()}

                    {/* ── 7-stat summary row ─────────────────────────────────────────── */}
                    <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3 font-sans">
                      <StatCard
                        label="Total Files"
                        value={stats.total}
                        total={stats.total}
                        icon={BookOpen}
                        barColor="bg-primary"
                        valueColor="text-foreground"
                      />
                      <StatCard
                        label="Pending"
                        value={stats.pending}
                        total={stats.total}
                        icon={Clock}
                        barColor="bg-slate-400"
                        valueColor={stats.pending > 0 ? 'text-slate-500' : 'text-foreground'}
                        isActive={activeFilter === 'pending'}
                        onClick={() => toggleFilter('pending')}
                      />
                      <StatCard
                        label="Passed"
                        value={stats.passed}
                        total={stats.total}
                        icon={CheckCircle2}
                        barColor="bg-emerald-500"
                        valueColor={hasValidated ? 'text-emerald-600' : 'text-foreground'}
                        isActive={activeFilter === 'passed'}
                        onClick={() => toggleFilter('passed')}
                      />
                      <StatCard
                        label="Warnings"
                        value={stats.warnings}
                        total={stats.total}
                        icon={AlertTriangle}
                        barColor="bg-amber-400"
                        valueColor={hasValidated && stats.warnings > 0 ? 'text-amber-600' : 'text-foreground'}
                        isActive={activeFilter === 'warning'}
                        onClick={() => toggleFilter('warning')}
                      />
                      <StatCard
                        label="Failed"
                        value={stats.failed}
                        total={stats.total}
                        icon={XCircle}
                        barColor="bg-red-500"
                        valueColor={hasValidated && stats.failed > 0 ? 'text-red-500' : 'text-foreground'}
                        isActive={activeFilter === 'failed'}
                        onClick={() => toggleFilter('failed')}
                      />
                      <StatCard
                        label="Revalidate"
                        value={stats.infos}
                        total={stats.total}
                        icon={InfoIcon}
                        barColor="bg-sky-400"
                        valueColor={hasValidated && stats.infos > 0 ? 'text-sky-600' : 'text-foreground'}
                        isActive={activeFilter === 'info'}
                        onClick={() => toggleFilter('info')}
                      />
                      <StatCard
                        label="Ignored"
                        value={stats.ignored}
                        total={stats.total}
                        icon={EyeOff}
                        barColor="bg-slate-400"
                        valueColor={hasValidated && stats.ignored > 0 ? 'text-slate-600' : 'text-foreground'}
                        isActive={activeFilter === 'ignored'}
                        onClick={() => toggleFilter('ignored')}
                      />
                    </div>
                    {/* ── Top Horizontal Category Navigation Tabs ─────────────────────────────────── */}
                    {(() => {
                      const getCategoryTabBadgeStyle = (isTabActive: boolean) => {
                        if (activeFilter === 'failed') {
                          return isTabActive
                            ? 'bg-red-500/20 text-red-600 dark:text-red-400 font-bold border border-red-500/30'
                            : 'bg-red-500/10 text-red-600 dark:text-red-400 font-bold';
                        }
                        if (activeFilter === 'passed') {
                          return isTabActive
                            ? 'bg-emerald-500/20 text-emerald-600 dark:text-emerald-400 font-bold border border-emerald-500/30'
                            : 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-bold';
                        }
                        if (activeFilter === 'warning') {
                          return isTabActive
                            ? 'bg-amber-500/20 text-amber-600 dark:text-amber-400 font-bold border border-amber-500/30'
                            : 'bg-amber-500/10 text-amber-600 dark:text-amber-400 font-bold';
                        }
                        if (activeFilter === 'info') {
                          return isTabActive
                            ? 'bg-sky-500/20 text-sky-600 dark:text-sky-400 font-bold border border-sky-500/30'
                            : 'bg-sky-500/10 text-sky-600 dark:text-sky-400 font-bold';
                        }
                        if (activeFilter === 'ignored') {
                          return isTabActive
                            ? 'bg-slate-500/20 text-slate-600 dark:text-slate-400 font-bold border border-slate-500/30'
                            : 'bg-slate-500/10 text-slate-600 dark:text-slate-400 font-bold';
                        }
                        if (activeFilter === 'pending') {
                          return isTabActive
                            ? 'bg-slate-500/20 text-slate-600 dark:text-slate-400 font-bold border border-slate-500/30'
                            : 'bg-slate-500/10 text-slate-600 dark:text-slate-400 font-bold';
                        }
                        // Default normal / clear filter state -> Chapter / Primary theme color for ALL category counts!
                        return isTabActive
                          ? 'bg-primary/20 text-primary font-bold border border-primary/30'
                          : 'bg-primary/10 text-primary/80 font-semibold';
                      };

                      return (
                        <div className="flex items-center gap-2 border-b border-border/80 pb-px font-sans overflow-x-auto scrollbar-none">
                          {frontMatterFiles.length > 0 && (
                            <button
                              onClick={() => setActiveCategoryTab('front_matter')}
                              className={cn(
                                'flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-all shrink-0 rounded-t-lg',
                                activeCategoryTab === 'front_matter'
                                  ? 'border-orange-500 text-orange-600 dark:text-orange-400 bg-orange-500/10 shadow-xs'
                                  : 'border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/50',
                              )}
                            >
                              <BookOpen className="w-4 h-4 text-orange-500 shrink-0" />
                              <span>Front Matter</span>
                              <span
                                className={cn(
                                  'px-2 py-0.5 rounded-full text-[10px] font-mono transition-colors',
                                  getCategoryTabBadgeStyle(activeCategoryTab === 'front_matter')
                                )}
                              >
                                {visibleFrontMatterFiles.length}
                              </span>
                            </button>
                          )}

                          {chapterFiles.length > 0 && (
                            <button
                              onClick={() => setActiveCategoryTab('chapters')}
                              className={cn(
                                'flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-all shrink-0 rounded-t-lg',
                                activeCategoryTab === 'chapters'
                                  ? 'border-primary text-primary bg-primary/10 shadow-xs'
                                  : 'border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/50',
                              )}
                            >
                              <BookOpen className="w-4 h-4 text-primary shrink-0" />
                              <span>Chapters</span>
                              <span
                                className={cn(
                                  'px-2 py-0.5 rounded-full text-[10px] font-mono transition-colors',
                                  getCategoryTabBadgeStyle(activeCategoryTab === 'chapters')
                                )}
                              >
                                {visibleChapterFiles.length}
                              </span>
                            </button>
                          )}

                          {backMatterFiles.length > 0 && (
                            <button
                              onClick={() => setActiveCategoryTab('back_matter')}
                              className={cn(
                                'flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-all shrink-0 rounded-t-lg',
                                activeCategoryTab === 'back_matter'
                                  ? 'border-fuchsia-500 text-fuchsia-600 dark:text-fuchsia-400 bg-fuchsia-500/10 shadow-xs'
                                  : 'border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/50',
                              )}
                            >
                              <BookOpen className="w-4 h-4 text-fuchsia-500 shrink-0" />
                              <span>Back Matter</span>
                              <span
                                className={cn(
                                  'px-2 py-0.5 rounded-full text-[10px] font-mono transition-colors',
                                  getCategoryTabBadgeStyle(activeCategoryTab === 'back_matter')
                                )}
                              >
                                {visibleBackMatterFiles.length}
                              </span>
                            </button>
                          )}

                          <button
                            onClick={() => setActiveCategoryTab('css')}
                            className={cn(
                              'flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-all shrink-0 rounded-t-lg',
                              activeCategoryTab === 'css'
                                ? 'border-violet-500 text-violet-600 dark:text-violet-400 bg-violet-500/10 shadow-xs'
                                : 'border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/50',
                            )}
                          >
                            <Braces className="w-4 h-4 text-violet-500 shrink-0" />
                            <span>CSS</span>
                            <span
                              className={cn(
                                'px-2 py-0.5 rounded-full text-[10px] font-mono transition-colors',
                                getCategoryTabBadgeStyle(activeCategoryTab === 'css')
                              )}
                            >
                              {visibleCssFiles.length}
                            </span>
                          </button>

                          <button
                            onClick={() => setActiveCategoryTab('images')}
                            className={cn(
                              'flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-all shrink-0 rounded-t-lg',
                              activeCategoryTab === 'images'
                                ? 'border-blue-500 text-blue-600 dark:text-blue-400 bg-blue-500/10 shadow-xs'
                                : 'border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/50',
                            )}
                          >
                            <ImageIcon className="w-4 h-4 text-blue-500 shrink-0" />
                            <span>Images</span>
                            <span
                              className={cn(
                                'px-2 py-0.5 rounded-full text-[10px] font-mono transition-colors',
                                getCategoryTabBadgeStyle(activeCategoryTab === 'images')
                              )}
                            >
                              {visibleImageFiles.length}
                            </span>
                          </button>

                          {fontFiles.length > 0 && (
                            <button
                              onClick={() => setActiveCategoryTab('fonts')}
                              className={cn(
                                'flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-all shrink-0 rounded-t-lg',
                                activeCategoryTab === 'fonts'
                                  ? 'border-indigo-500 text-indigo-600 dark:text-indigo-400 bg-indigo-500/10 shadow-xs'
                                  : 'border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/50',
                              )}
                            >
                              <Type className="w-4 h-4 text-indigo-500 shrink-0" />
                              <span>Fonts</span>
                              <span
                                className={cn(
                                  'px-2 py-0.5 rounded-full text-[10px] font-mono transition-colors',
                                  getCategoryTabBadgeStyle(activeCategoryTab === 'fonts')
                                )}
                              >
                                {visibleFontFiles.length}
                              </span>
                            </button>
                          )}

                          <button
                            onClick={() => setActiveCategoryTab('other')}
                            className={cn(
                              'flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-all shrink-0 rounded-t-lg',
                              activeCategoryTab === 'other'
                                ? 'border-cyan-500 text-cyan-600 dark:text-cyan-400 bg-cyan-500/10 shadow-xs'
                                : 'border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/50',
                            )}
                          >
                            <FileCode2 className="w-4 h-4 text-cyan-500 shrink-0" />
                            <span>Metadata Files</span>
                            <span
                              className={cn(
                                'px-2 py-0.5 rounded-full text-[10px] font-mono transition-colors',
                                getCategoryTabBadgeStyle(activeCategoryTab === 'other')
                              )}
                            >
                              {visibleOtherFiles.length}
                            </span>
                          </button>

                          <button
                            onClick={() => setActiveCategoryTab('all')}
                            className={cn(
                              'flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-all shrink-0 rounded-t-lg sm:ml-auto',
                              activeCategoryTab === 'all'
                                ? 'border-foreground text-foreground bg-muted shadow-xs font-bold'
                                : 'border-transparent text-muted-foreground hover:text-foreground hover:bg-muted/50',
                            )}
                          >
                            <span>All Files</span>
                            <span
                              className={cn(
                                'px-2 py-0.5 rounded-full text-[10px] font-mono transition-colors',
                                getCategoryTabBadgeStyle(activeCategoryTab === 'all')
                              )}
                            >
                              {allBackendFiles.length}
                            </span>
                          </button>
                        </div>
                      );
                    })()}

                    {(activeFilter || selectedRuleFilter) && (
                      <div className="flex items-center justify-between text-xs text-muted-foreground font-sans bg-muted/40 px-3 py-2 rounded-lg border border-border/50">
                        <span>
                          Showing <span className="font-semibold text-foreground">{totalVisibleCount}</span> file{totalVisibleCount !== 1 ? 's' : ''}
                          {activeFilter && <span> matching status <span className="font-semibold text-foreground">{activeFilter === 'info' ? 'revalidate' : activeFilter}</span></span>}
                          {selectedRuleFilter && (
                            <span>
                              {' '}matching rule{' '}
                              <span className="font-semibold text-primary">
                                {[...ruleSummary.general, ...ruleSummary.customer].find((r) => (r.rule_id || r.rule_name) === selectedRuleFilter)?.rule_name || selectedRuleFilter}
                              </span>
                            </span>
                          )}
                        </span>
                        <button
                          onClick={() => { setActiveFilter(null); setSelectedRuleFilter(null); }}
                          className="text-xs text-primary hover:underline font-semibold"
                        >
                          Clear filter
                        </button>
                      </div>
                    )}

                    {/* ── Scrollable Files List Area ───────────────────────────────── */}
                    <div className="flex-1 overflow-y-auto max-h-[calc(100vh-17rem)] min-h-[350px] pr-2 space-y-6 scrollbar-thin scrollbar-thumb-border font-sans pb-4">

                      {/* ── 0. Summary Tab View ────────────────────────────────────────── */}
                      {activeCategoryTab === 'summary' && (
                        <div className="space-y-6">
                          <div className="flex items-center justify-between border-b border-border/60 pb-2">
                            <div className="flex items-center gap-2">
                              <BookMarked className="w-4 h-4 text-primary" />
                              <h2 className="text-xs font-bold text-foreground uppercase tracking-wider font-serif">
                                Job Analysis Report
                              </h2>
                            </div>
                            <div className="flex items-center gap-2">
                              <button
                                onClick={() => setShowFilenames(!showFilenames)}
                                className={`flex items-center gap-1.5 px-2 py-1 rounded text-[10px] font-medium transition-colors ${showFilenames ? 'bg-primary/10 text-primary border border-primary/20' : 'bg-muted/50 text-muted-foreground border border-transparent hover:bg-muted'}`}
                              >
                                <Eye className="w-3 h-3 shrink-0" />
                                <span className="whitespace-nowrap">{showFilenames ? 'Hide Filenames' : 'Show Filenames'}</span>
                              </button>
                              <button
                                onClick={handleRefreshSummary}
                                disabled={refreshSummaryMutation.isPending || isFetchingSummary || isLoadingSummary}
                                className="flex items-center gap-1.5 px-2 py-1 rounded text-[10px] font-medium transition-colors bg-white text-primary border border-primary/20 hover:bg-primary/10 disabled:opacity-50"
                              >
                                <RefreshCcw className={`w-3 h-3 shrink-0 ${refreshSummaryMutation.isPending || isFetchingSummary || isLoadingSummary ? 'animate-spin' : ''}`} />
                                <span className="whitespace-nowrap">{refreshSummaryMutation.isPending || isFetchingSummary || isLoadingSummary ? 'Refreshing...' : 'Refresh Report'}</span>
                              </button>
                            </div>
                          </div>

                          {isLoadingSummary ? (
                            <div className="flex items-center justify-center p-12">
                              <Loader2 className="w-6 h-6 animate-spin text-primary" />
                              <span className="ml-2 text-sm text-muted-foreground">Generating summary...</span>
                            </div>
                          ) : summaryData?.error ? (
                            <div className="p-4 bg-red-50 text-red-600 rounded-lg text-sm border border-red-200">
                              {summaryData.error}
                            </div>
                          ) : (
                            <div className="space-y-6">
                              {/* Top Metric Cards */}
                              <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
                                <Card
                                  className={`shadow-none cursor-pointer transition-all ${activeReportTab === 'chapters' ? 'border-primary bg-primary/10 ring-1 ring-primary/20' : 'border-primary/20 bg-primary/5 hover:bg-primary/10'}`}
                                  onClick={() => setActiveReportTab('chapters')}
                                >
                                  <CardBody className="p-3 flex items-center justify-between">
                                    <div className="flex items-center gap-2">
                                      <BookOpen className="w-4 h-4 text-primary/70" />
                                      <div className="text-[11px] font-bold text-primary/90 uppercase tracking-wider">Chapters</div>
                                    </div>
                                    <div className="text-lg font-black text-primary">{summaryData?.total_chapters || 0}</div>
                                  </CardBody>
                                </Card>
                                <Card
                                  className={`shadow-none cursor-pointer transition-all ${activeReportTab === 'parts' ? 'border-amber-500 bg-amber-500/10 ring-1 ring-amber-500/20' : 'border-amber-500/20 bg-amber-500/5 hover:bg-amber-500/10'}`}
                                  onClick={() => setActiveReportTab('parts')}
                                >
                                  <CardBody className="p-3 flex items-center justify-between">
                                    <div className="flex items-center gap-2">
                                      <Bookmark className="w-4 h-4 text-amber-600/70" />
                                      <div className="text-[11px] font-bold text-amber-600/90 uppercase tracking-wider">Parts</div>
                                    </div>
                                    <div className="text-lg font-black text-amber-600">{summaryData?.total_parts || 0}</div>
                                  </CardBody>
                                </Card>
                                <Card
                                  className={`shadow-none cursor-pointer transition-all ${activeReportTab === 'sections' ? 'border-purple-500 bg-purple-500/10 ring-1 ring-purple-500/20' : 'border-purple-500/20 bg-purple-500/5 hover:bg-purple-500/10'}`}
                                  onClick={() => setActiveReportTab('sections')}
                                >
                                  <CardBody className="p-3 flex items-center justify-between">
                                    <div className="flex items-center gap-2">
                                      <FileText className="w-4 h-4 text-purple-600/70" />
                                      <div className="text-[11px] font-bold text-purple-600/90 uppercase tracking-wider">Sections</div>
                                    </div>
                                    <div className="text-lg font-black text-purple-600">{summaryData?.total_sections || 0}</div>
                                  </CardBody>
                                </Card>
                                <Card
                                  className={`shadow-none cursor-pointer transition-all ${activeReportTab === 'figures' ? 'border-emerald-500 bg-emerald-500/10 ring-1 ring-emerald-500/20' : 'border-emerald-500/20 bg-emerald-500/5 hover:bg-emerald-500/10'}`}
                                  onClick={() => setActiveReportTab('figures')}
                                >
                                  <CardBody className="p-3 flex items-center justify-between">
                                    <div className="flex items-center gap-2">
                                      <ImageIcon className="w-4 h-4 text-emerald-500/70" />
                                      <div className="text-[11px] font-bold text-emerald-600/90 uppercase tracking-wider">Figures</div>
                                    </div>
                                    <div className="text-lg font-black text-emerald-600">{summaryData?.total_figures || 0}</div>
                                  </CardBody>
                                </Card>
                                <Card
                                  className={`shadow-none cursor-pointer transition-all ${activeReportTab === 'tables' ? 'border-blue-500 bg-blue-500/10 ring-1 ring-blue-500/20' : 'border-blue-500/20 bg-blue-500/5 hover:bg-blue-500/10'}`}
                                  onClick={() => setActiveReportTab('tables')}
                                >
                                  <CardBody className="p-3 flex items-center justify-between">
                                    <div className="flex items-center gap-2">
                                      <LayoutGrid className="w-4 h-4 text-blue-500/70" />
                                      <div className="text-[11px] font-bold text-blue-600/90 uppercase tracking-wider">Tables</div>
                                    </div>
                                    <div className="text-lg font-black text-blue-600">{summaryData?.total_tables || 0}</div>
                                  </CardBody>
                                </Card>
                              </div>

                              {/* Figure Labels List */}
                              {activeReportTab === 'figures' && (
                                <Card className="shadow-sm border-border/50 animate-in fade-in slide-in-from-bottom-2 duration-300">
                                  <div className="px-4 py-3 border-b border-border/50 bg-muted/20">
                                    <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                                      <List className="w-4 h-4 text-emerald-500" />
                                      Figure Label List
                                    </h3>
                                  </div>
                                  <CardBody className="p-0">
                                    {sortedFigureLabels.length > 0 ? (
                                      <ul className="divide-y divide-border/50 max-h-[500px] overflow-y-auto">
                                        {sortedFigureLabels.map((label, idx) => {
                                          const match = label.match(/^\s*\[(.*?)\]\s*([\s\S]*)$/);
                                          const filename = match ? match[1] : null;
                                          const text = match ? match[2] : label;

                                          return (
                                            <li key={idx} className="px-4 py-2.5 text-sm hover:bg-muted/30 transition-colors flex items-start gap-3">
                                              <span className="text-muted-foreground font-mono text-xs w-6 text-right shrink-0">{idx + 1}.</span>
                                              <span className="text-foreground leading-snug break-words">
                                                {showFilenames && filename && (
                                                  <span className="text-muted-foreground mr-2 font-mono text-[10.5px] bg-muted/50 px-1 py-0.5 rounded border border-border/50">[{filename}]</span>
                                                )}
                                                {text}
                                              </span>
                                            </li>
                                          );
                                        })}
                                      </ul>
                                    ) : (
                                      <div className="p-8 text-center text-muted-foreground text-sm italic">
                                        No figure labels found.
                                      </div>
                                    )}
                                  </CardBody>
                                </Card>
                              )}

                              {/* Chapter Labels List */}
                              {activeReportTab === 'chapters' && (
                                <Card className="shadow-sm border-border/50 animate-in fade-in slide-in-from-bottom-2 duration-300">
                                  <div className="px-4 py-3 border-b border-border/50 bg-muted/20">
                                    <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                                      <BookOpen className="w-4 h-4 text-primary" />
                                      Chapter List
                                    </h3>
                                  </div>
                                  <CardBody className="p-0">
                                    {sortedChapterLabels.length > 0 ? (
                                      <ul className="divide-y divide-border/50 max-h-[500px] overflow-y-auto">
                                        {sortedChapterLabels.map((label, idx) => (
                                          <li key={idx} className="px-4 py-2.5 text-sm hover:bg-muted/30 transition-colors flex items-start gap-3">
                                            <span className="text-muted-foreground font-mono text-xs w-6 text-right shrink-0">{idx + 1}.</span>
                                            <span className="text-foreground leading-snug break-words">
                                              {showFilenames ? label : label.replace(/\.(xhtml|html)$/i, '')}
                                            </span>
                                          </li>
                                        ))}
                                      </ul>
                                    ) : (
                                      <div className="p-8 text-center text-muted-foreground text-sm italic">
                                        No chapter labels found.
                                      </div>
                                    )}
                                  </CardBody>
                                </Card>
                              )}

                              {/* Table Labels List */}
                              {activeReportTab === 'tables' && (
                                <Card className="shadow-sm border-border/50 animate-in fade-in slide-in-from-bottom-2 duration-300">
                                  <div className="px-4 py-3 border-b border-border/50 bg-muted/20">
                                    <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                                      <LayoutGrid className="w-4 h-4 text-blue-500" />
                                      Table Label List
                                    </h3>
                                  </div>
                                  <CardBody className="p-0">
                                    {sortedTableLabels.length > 0 ? (
                                      <ul className="divide-y divide-border/50 max-h-[500px] overflow-y-auto">
                                        {sortedTableLabels.map((label, idx) => {
                                          const match = label.match(/^\s*\[(.*?)\]\s*([\s\S]*)$/);
                                          const filename = match ? match[1] : null;
                                          const text = match ? match[2] : label;

                                          return (
                                            <li key={idx} className="px-4 py-2.5 text-sm hover:bg-muted/30 transition-colors flex items-start gap-3">
                                              <span className="text-muted-foreground font-mono text-xs w-6 text-right shrink-0">{idx + 1}.</span>
                                              <span className="text-foreground leading-snug break-words">
                                                {showFilenames && filename && (
                                                  <span className="text-muted-foreground mr-2 font-mono text-[10.5px] bg-muted/50 px-1 py-0.5 rounded border border-border/50">[{filename}]</span>
                                                )}
                                                {text}
                                              </span>
                                            </li>
                                          );
                                        })}
                                      </ul>
                                    ) : (
                                      <div className="p-8 text-center text-muted-foreground text-sm italic">
                                        No table labels found.
                                      </div>
                                    )}
                                  </CardBody>
                                </Card>
                              )}

                              {/* Parts List */}
                              {activeReportTab === 'parts' && (
                                <Card className="shadow-sm border-border/50 animate-in fade-in slide-in-from-bottom-2 duration-300">
                                  <div className="px-4 py-3 border-b border-border/50 bg-muted/20">
                                    <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                                      <Bookmark className="w-4 h-4 text-amber-500" />
                                      Part List
                                    </h3>
                                  </div>
                                  <CardBody className="p-0">
                                    {sortedPartLabels.length > 0 ? (
                                      <ul className="divide-y divide-border/50 max-h-[500px] overflow-y-auto">
                                        {sortedPartLabels.map((label, idx) => (
                                          <li key={idx} className="px-4 py-2.5 text-sm hover:bg-muted/30 transition-colors flex items-start gap-3">
                                            <span className="text-muted-foreground font-mono text-xs w-6 text-right shrink-0">{idx + 1}.</span>
                                            <span className="text-foreground leading-snug break-words">
                                              {showFilenames ? label : label.replace(/\.(xhtml|html)$/i, '')}
                                            </span>
                                          </li>
                                        ))}
                                      </ul>
                                    ) : (
                                      <div className="p-8 text-center text-muted-foreground text-sm italic">
                                        No part labels found.
                                      </div>
                                    )}
                                  </CardBody>
                                </Card>
                              )}

                              {/* Sections List */}
                              {activeReportTab === 'sections' && (
                                <Card className="shadow-sm border-border/50 animate-in fade-in slide-in-from-bottom-2 duration-300">
                                  <div className="px-4 py-3 border-b border-border/50 bg-muted/20">
                                    <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
                                      <FileText className="w-4 h-4 text-purple-500" />
                                      Section List
                                    </h3>
                                  </div>
                                  <CardBody className="p-0">
                                    {sortedSectionLabels.length > 0 ? (
                                      <ul className="divide-y divide-border/50 max-h-[500px] overflow-y-auto">
                                        {sortedSectionLabels.map((label, idx) => (
                                          <li key={idx} className="px-4 py-2.5 text-sm hover:bg-muted/30 transition-colors flex items-start gap-3">
                                            <span className="text-muted-foreground font-mono text-xs w-6 text-right shrink-0">{idx + 1}.</span>
                                            <span className="text-foreground leading-snug break-words">
                                              {showFilenames ? label : label.replace(/\.(xhtml|html)$/i, '')}
                                            </span>
                                          </li>
                                        ))}
                                      </ul>
                                    ) : (
                                      <div className="p-8 text-center text-muted-foreground text-sm italic">
                                        No section labels found.
                                      </div>
                                    )}
                                  </CardBody>
                                </Card>
                              )}
                            </div>
                          )}
                        </div>
                      )}

                      {/* ── Front Matter Tab View ────────────────────────────────── */}
                      {(activeCategoryTab === 'front_matter' || activeCategoryTab === 'all') && visibleFrontMatterFiles.length > 0 && (
                        <div className="space-y-3">
                          <div className="flex items-center justify-between border-b border-border/60 pb-2">
                            <div className="flex items-center gap-2">
                              <BookOpen className="w-4 h-4 text-orange-500" />
                              <h2 className="text-xs font-bold text-foreground uppercase tracking-wider font-serif">
                                Front Matter
                              </h2>
                              <span className="text-xs text-muted-foreground font-mono font-semibold">({visibleFrontMatterFiles.length})</span>
                            </div>
                          </div>
                          <motion.div
                            className={cn(
                              layoutMode === 'grid'
                                ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'
                                : 'space-y-2.5',
                            )}
                            variants={containerVariants}
                            initial="hidden"
                            animate="show"
                          >
                            {visibleFrontMatterFiles.map((file, i) => {
                              const status = getFileStatus(file.file_name);
                              const agg = fileIssues.get(file.file_name);
                              return (
                                <motion.div key={`front-${file.file_name}-${i}`} variants={xhtmlCardVariants}>
                                  <XHTMLCard
                                    file={file}
                                    variant="xhtml"
                                    layoutMode={layoutMode}
                                    status={status}
                                    errors={agg?.errors ?? 0}
                                    warnings={agg?.warnings ?? 0}
                                    infos={agg?.infos ?? 0}
                                    ignored={agg?.ignored ?? 0}
                                    isValidating={validatingFiles.has(file.file_name)}
                                    onValidate={() => handleValidateFile(file.file_name)}
                                    onOpen={() => { setModalAllowedTabs(undefined); setModalInitialTab('result'); setSelectedFile(file); }}
                                    onPreview={() => { setModalAllowedTabs(undefined); setModalInitialTab('preview'); setSelectedFile(file); }}
                                    index={i}
                                  />
                                </motion.div>
                              );
                            })}
                          </motion.div>
                        </div>
                      )}

                      {/* ── Chapters Tab View ────────────────────────────────── */}
                      {(activeCategoryTab === 'chapters' || activeCategoryTab === 'all') && visibleChapterFiles.length > 0 && (
                        <div className="space-y-3">
                          <div className="flex items-center justify-between border-b border-border/60 pb-2">
                            <div className="flex items-center gap-2">
                              <BookOpen className="w-4 h-4 text-primary" />
                              <h2 className="text-xs font-bold text-foreground uppercase tracking-wider font-serif">
                                Chapters
                              </h2>
                              <span className="text-xs text-muted-foreground font-mono font-semibold">({visibleChapterFiles.length})</span>
                            </div>
                          </div>
                          <motion.div
                            className={cn(
                              layoutMode === 'grid'
                                ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'
                                : 'space-y-2.5',
                            )}
                            variants={containerVariants}
                            initial="hidden"
                            animate="show"
                          >
                            {visibleChapterFiles.map((file, i) => {
                              const status = getFileStatus(file.file_name);
                              const agg = fileIssues.get(file.file_name);
                              return (
                                <motion.div key={`chapter-${file.file_name}-${i}`} variants={xhtmlCardVariants}>
                                  <XHTMLCard
                                    file={file}
                                    variant="xhtml"
                                    layoutMode={layoutMode}
                                    status={status}
                                    errors={agg?.errors ?? 0}
                                    warnings={agg?.warnings ?? 0}
                                    infos={agg?.infos ?? 0}
                                    ignored={agg?.ignored ?? 0}
                                    isValidating={validatingFiles.has(file.file_name)}
                                    onValidate={() => handleValidateFile(file.file_name)}
                                    onOpen={() => { setModalAllowedTabs(undefined); setModalInitialTab('result'); setSelectedFile(file); }}
                                    onPreview={() => { setModalAllowedTabs(undefined); setModalInitialTab('preview'); setSelectedFile(file); }}
                                    index={i}
                                  />
                                </motion.div>
                              );
                            })}
                          </motion.div>
                        </div>
                      )}

                      {/* ── Back Matter Tab View ────────────────────────────────── */}
                      {(activeCategoryTab === 'back_matter' || activeCategoryTab === 'all') && visibleBackMatterFiles.length > 0 && (
                        <div className="space-y-3">
                          <div className="flex items-center justify-between border-b border-border/60 pb-2">
                            <div className="flex items-center gap-2">
                              <BookOpen className="w-4 h-4 text-rose-500" />
                              <h2 className="text-xs font-bold text-foreground uppercase tracking-wider font-serif">
                                Back Matter
                              </h2>
                              <span className="text-xs text-muted-foreground font-mono font-semibold">({visibleBackMatterFiles.length})</span>
                            </div>
                          </div>
                          <motion.div
                            className={cn(
                              layoutMode === 'grid'
                                ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'
                                : 'space-y-2.5',
                            )}
                            variants={containerVariants}
                            initial="hidden"
                            animate="show"
                          >
                            {visibleBackMatterFiles.map((file, i) => {
                              const status = getFileStatus(file.file_name);
                              const agg = fileIssues.get(file.file_name);
                              return (
                                <motion.div key={`back-${file.file_name}-${i}`} variants={xhtmlCardVariants}>
                                  <XHTMLCard
                                    file={file}
                                    variant="xhtml"
                                    layoutMode={layoutMode}
                                    status={status}
                                    errors={agg?.errors ?? 0}
                                    warnings={agg?.warnings ?? 0}
                                    infos={agg?.infos ?? 0}
                                    ignored={agg?.ignored ?? 0}
                                    isValidating={validatingFiles.has(file.file_name)}
                                    onValidate={() => handleValidateFile(file.file_name)}
                                    onOpen={() => { setModalAllowedTabs(undefined); setModalInitialTab('result'); setSelectedFile(file); }}
                                    onPreview={() => { setModalAllowedTabs(undefined); setModalInitialTab('preview'); setSelectedFile(file); }}
                                    index={i}
                                  />
                                </motion.div>
                              );
                            })}
                          </motion.div>
                        </div>
                      )}

                      {/* ── 2. CSS Tab View ────────────────────────────────────── */}
                      {(activeCategoryTab === 'css' || activeCategoryTab === 'all') && (
                        <div className="space-y-3">
                          <div className="flex items-center justify-between border-b border-border/60 pb-2">
                            <div className="flex items-center gap-2">
                              <Braces className="w-4 h-4 text-violet-500" />
                              <h2 className="text-xs font-bold text-foreground uppercase tracking-wider font-serif">
                                CSS
                              </h2>
                              <span className="text-xs text-muted-foreground font-mono font-semibold">({visibleCssFiles.length})</span>
                            </div>
                          </div>
                          {visibleCssFiles.length === 0 ? (
                            <p className="text-xs text-muted-foreground italic py-1">No CSS files in this section.</p>
                          ) : (
                            <motion.div
                              className={cn(
                                layoutMode === 'grid'
                                  ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'
                                  : 'space-y-2.5',
                              )}
                              variants={containerVariants}
                              initial="hidden"
                              animate="show"
                            >
                              {visibleCssFiles.map((file, i) => {
                                const agg = fileIssues.get(file.file_name) ?? { errors: 0, warnings: 0, infos: 0, ignored: 0 };
                                return (
                                  <motion.div key={`css-${file.file_name}-${i}`} variants={xhtmlCardVariants}>
                                    <XHTMLCard
                                      file={file}
                                      variant="css"
                                      layoutMode={layoutMode}
                                      status={getFileStatus(file.file_name)}
                                      errors={agg.errors}
                                      warnings={agg.warnings}
                                      infos={agg.infos}
                                      ignored={agg.ignored}
                                      onOpen={() => { setModalAllowedTabs(['result']); setModalInitialTab('result'); setSelectedFile(file); }}
                                      index={i}
                                    />
                                  </motion.div>
                                );
                              })}
                            </motion.div>
                          )}
                        </div>
                      )}

                      {/* ── 3. Images Tab View ────────────────────────────────────────── */}
                      {(activeCategoryTab === 'images' || activeCategoryTab === 'all') && (
                        <div className="space-y-3">
                          <div className="flex items-center justify-between border-b border-border/60 pb-2">
                            <div className="flex items-center gap-2">
                              <ImageIcon className="w-4 h-4 text-emerald-500" />
                              <h2 className="text-xs font-bold text-foreground uppercase tracking-wider font-serif">
                                Images
                              </h2>
                              <span className="text-xs text-muted-foreground font-mono font-semibold">({visibleImageFiles.length})</span>
                            </div>
                            {visibleImageFiles.length > 0 && (
                              <button
                                className="inline-flex flex-row items-center justify-center gap-1.5 px-3.5 py-1.5 h-8.5 text-xs font-semibold rounded-lg bg-primary text-white hover:bg-primary/90 transition-all shadow-xs disabled:opacity-50 shrink-0 whitespace-nowrap"
                                onClick={() => {
                                  visibleImageFiles.forEach(f => {
                                    if (!validatingFiles.has(f.file_name)) {
                                      handleValidateFile(f.file_name);
                                    }
                                  });
                                }}
                                disabled={visibleImageFiles.every(f => validatingFiles.has(f.file_name))}
                              >
                                {visibleImageFiles.some(f => validatingFiles.has(f.file_name)) ? (
                                  <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0 text-white" />
                                ) : (
                                  <Play className="w-3.5 h-3.5 shrink-0 text-white fill-white" />
                                )}
                                <span className="whitespace-nowrap text-white">
                                  {visibleImageFiles.some(f => validatingFiles.has(f.file_name)) ? 'Validating…' : 'Validate all'}
                                </span>
                              </button>
                            )}
                          </div>
                          {visibleImageFiles.length === 0 ? (
                            <p className="text-xs text-muted-foreground italic py-1">No image files in this section.</p>
                          ) : (
                            <motion.div
                              className={cn(
                                layoutMode === 'grid'
                                  ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'
                                  : 'space-y-2.5',
                              )}
                              variants={containerVariants}
                              initial="hidden"
                              animate="show"
                            >
                              {visibleImageFiles.map((file, i) => {
                                const agg = fileIssues.get(file.file_name) ?? { errors: 0, warnings: 0, infos: 0, ignored: 0 };
                                return (
                                  <motion.div key={`img-${file.file_name}-${i}`} variants={xhtmlCardVariants}>
                                    <XHTMLCard
                                      file={file}
                                      variant="image"
                                      layoutMode={layoutMode}
                                      status={getFileStatus(file.file_name)}
                                      errors={agg.errors}
                                      warnings={agg.warnings}
                                      infos={agg.infos}
                                      ignored={agg.ignored}
                                      isValidating={validatingFiles.has(file.file_name)}
                                      onValidate={() => handleValidateFile(file.file_name)}
                                      onOpen={() => { setModalAllowedTabs(['result']); setModalInitialTab('result'); setSelectedFile(file); }}
                                      onPreview={() => { setModalAllowedTabs(['result']); setModalInitialTab('result'); setSelectedFile(file); }}
                                      index={i}
                                    />
                                  </motion.div>
                                );
                              })}
                            </motion.div>
                          )}
                        </div>
                      )}

                      {/* ── 4. Fonts Tab View ────────────────────────────────── */}
                      {(activeCategoryTab === 'fonts' || activeCategoryTab === 'all') && (
                        <div className="space-y-3">
                          <div className="flex items-center justify-between border-b border-border/60 pb-2">
                            <div className="flex items-center gap-2 flex-wrap">
                              <Type className="w-4 h-4 text-indigo-500" />
                              <h2 className="text-xs font-bold text-foreground uppercase tracking-wider font-serif">
                                Fonts
                              </h2>
                              <span className="text-xs text-muted-foreground font-mono font-semibold">({visibleFontFiles.length})</span>
                            </div>
                          </div>
                          {visibleFontFiles.length === 0 ? (
                            <p className="text-xs text-muted-foreground italic py-1">No font files in this section.</p>
                          ) : (
                            <motion.div
                              className={cn(
                                layoutMode === 'grid'
                                  ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'
                                  : 'space-y-2.5',
                              )}
                              variants={containerVariants}
                              initial="hidden"
                              animate="show"
                            >
                              {visibleFontFiles.map((file, i) => {
                                const status = getFileStatus(file.file_name);
                                const agg = fileIssues.get(file.file_name);
                                const canValidate = false; // Fonts typically aren't validated directly
                                return (
                                  <motion.div key={`font-${file.file_name}-${i}`} variants={xhtmlCardVariants}>
                                    <XHTMLCard
                                      file={file}
                                      variant="other"
                                      layoutMode={layoutMode}
                                      status={status}
                                      errors={agg?.errors ?? 0}
                                      warnings={agg?.warnings ?? 0}
                                      infos={agg?.infos ?? 0}
                                      ignored={agg?.ignored ?? 0}
                                      isValidating={validatingFiles.has(file.file_name)}
                                      onValidate={canValidate ? () => handleValidateFile(file.file_name) : undefined}
                                      onOpen={() => { setModalAllowedTabs(['result']); setModalInitialTab('result'); setSelectedFile(file); }}
                                      onPreview={() => { setModalAllowedTabs(['result']); setModalInitialTab('result'); setSelectedFile(file); }}
                                      index={i}
                                    />
                                  </motion.div>
                                );
                              })}
                            </motion.div>
                          )}
                        </div>
                      )}

                      {/* ── 5. Other files Tab View ────────────────────────────────── */}
                      {(activeCategoryTab === 'other' || activeCategoryTab === 'all') && (
                        <div className="space-y-3">
                          <div className="flex items-center justify-between border-b border-border/60 pb-2">
                            <div className="flex items-center gap-2 flex-wrap">
                              <FileCode2 className="w-4 h-4 text-sky-500" />
                              <h2 className="text-xs font-bold text-foreground uppercase tracking-wider font-serif">
                                Metadata Files
                              </h2>
                              <span className="text-xs text-muted-foreground font-mono font-semibold">({visibleOtherFiles.length})</span>
                            </div>
                          </div>
                          {visibleOtherFiles.length === 0 ? (
                            <p className="text-xs text-muted-foreground italic py-1">No other files in this section.</p>
                          ) : (
                            <motion.div
                              className={cn(
                                layoutMode === 'grid'
                                  ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'
                                  : 'space-y-2.5',
                              )}
                              variants={containerVariants}
                              initial="hidden"
                              animate="show"
                            >
                              {visibleOtherFiles.map((file, i) => {
                                const status = getFileStatus(file.file_name);
                                const agg = fileIssues.get(file.file_name);
                                const canValidate = file.file_name.endsWith('.xml') || file.file_name.endsWith('.opf') || file.file_name.endsWith('.ncx') || file.file_name.endsWith('.xhtml') || file.file_name.endsWith('.html');
                                return (
                                  <motion.div key={`other-${file.file_name}-${i}`} variants={xhtmlCardVariants}>
                                    <XHTMLCard
                                      file={file}
                                      variant="other"
                                      layoutMode={layoutMode}
                                      status={status}
                                      errors={agg?.errors ?? 0}
                                      warnings={agg?.warnings ?? 0}
                                      infos={agg?.infos ?? 0}
                                      ignored={agg?.ignored ?? 0}
                                      isValidating={validatingFiles.has(file.file_name)}
                                      onValidate={canValidate ? () => handleValidateFile(file.file_name) : undefined}
                                      onOpen={() => {
                                        const isNav = isNavFile(file.file_name, file.path);
                                        setModalAllowedTabs(isNav ? undefined : ['result']);
                                        setModalInitialTab('result');
                                        setSelectedFile(file);
                                      }}
                                      onPreview={() => {
                                        const isNav = isNavFile(file.file_name, file.path);
                                        setModalAllowedTabs(isNav ? undefined : ['result']);
                                        setModalInitialTab(isNav ? 'preview' : 'result');
                                        setSelectedFile(file);
                                      }}
                                      index={i}
                                    />
                                  </motion.div>
                                );
                              })}
                            </motion.div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </motion.div>
    </>
  );
}
