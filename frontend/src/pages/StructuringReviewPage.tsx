import { useState, useRef, useEffect, useLayoutEffect, useCallback, createContext, useContext } from "react";
import { createPortal } from "react-dom";
import {
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Clock,
  Download,
  FileText,
  Info,
  Layers,
  LayoutDashboard,
  Library,
  Maximize2,
  MessageSquare,
  Minimize2,
  X,
  Keyboard,
  Sparkles,
} from "lucide-react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { getApiErrorMessage } from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SkeletonCard } from "@/components/ui/SkeletonLoader";
import { useStructuringReviewQuery } from "@/features/structuringReview/useStructuringReviewQuery";
import { WysiwygEditor, useEditorSaveRuns, type WysiwygEditorHandle, OnlyOfficeEditor, OnlyOfficeSidePanel, type OnlyOfficeEditorHandle, CollaboraSidePanel, ChangesReviewPanel, ReviewStageProvider, humanAuthor } from "@/features/editor";
import { useSessionStore } from "@/stores/sessionStore";
import { useFileXhtmlRunsQuery } from "@/features/technicalReview/useFileXhtmlRunsQuery";
import { LeftStructuringSidebar } from "@/features/structuringReview/components/LeftStructuringSidebar";
import { CommentsPanel } from "@/features/structuringReview/components/CommentsPanel";
import { StylesPanel } from "@/features/structuringReview/components/EditorStylesPanel";
import { VersionHistoryPanel } from "@/features/structuringReview/components/VersionHistoryPanel";
import { useParagraphStyles } from "@/features/editor/useParagraphStyles";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useJournalReviewMode } from "@/features/journals/useJournalReviewMode";
import { uiPaths } from "@/utils/appPaths";
import { ReferenceReviewSidePanel } from "@/features/referenceReview/components/ReferenceReviewSidePanel";
import { DesignPdfViewer } from "@/features/structuringReview/components/DesignPdfViewer";
import { getChapterFiles, getProjectChapters } from "@/api/projects";
import { getPersistedCustomStyles, savePersistedCustomStyle } from "@/utils/customStylesStorage";
import { useStyleShortcuts } from "@/features/structuringReview/shortcuts/useStyleShortcuts";
import { LockBanner, useFileEditLock } from "@/features/fileLocks";
import { resolveClientKey } from "@/features/structuringReview/shortcuts/shortcutsStorage";
import { QuickStylePalette } from "@/features/structuringReview/components/QuickStylePalette";
import { StyleShortcutsDialog } from "@/features/structuringReview/components/StyleShortcutsDialog";

type StructuringTab = "overview" | "editor" | "onlyoffice" | "collabora";

const ToolbarPopoverContext = createContext<{
  openId: string | null;
  setOpenId: (id: string | null) => void;
}>({ openId: null, setOpenId: () => {} });

function ToolbarPopoverGroup({ children }: { children: React.ReactNode }) {
  const [openId, setOpenId] = useState<string | null>(null);
  return (
    <ToolbarPopoverContext.Provider value={{ openId, setOpenId }}>
      {children}
    </ToolbarPopoverContext.Provider>
  );
}

interface ToolbarPopoverProps {
  id: string;
  icon: React.ReactNode;
  label: string;
  title?: string;
  sticky?: boolean;
  width?: number;
  hideHeader?: boolean;
  children: React.ReactNode;
}

function ToolbarPopover({ id, icon, label, title, sticky, width = 320, hideHeader, children }: ToolbarPopoverProps) {
  const { openId, setOpenId } = useContext(ToolbarPopoverContext);
  const open = openId === id;
  const btnRef = useRef<HTMLButtonElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ top: number; right: number; maxHeight: number } | null>(null);

  useLayoutEffect(() => {
    if (!open) return;
    const rect = btnRef.current?.getBoundingClientRect();
    if (!rect) return;
    const top = rect.bottom + 6;
    // Cap the popover so its bottom edge stays well inside the viewport —
    // otherwise the inner scrollbar's bottom can sit off-screen and a few
    // rows at the end are unreachable.
    const maxHeight = Math.max(200, window.innerHeight - top - 24);
    setPos({ top, right: window.innerWidth - rect.right, maxHeight });
  }, [open]);

  useEffect(() => {
    if (!open || sticky) return;
    const handle = (e: MouseEvent) => {
      const t = e.target as Node;
      if (popRef.current?.contains(t)) return;
      if (btnRef.current?.contains(t)) return;
      setOpenId(null);
    };
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, [open, sticky, setOpenId]);

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        onClick={() => setOpenId(open ? null : id)}
        title={title ?? label}
        className={`px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md border shrink-0 inline-flex items-center gap-1.5 transition-all duration-150 cursor-pointer ${
          open
            ? "bg-amber-600 text-white border-amber-500"
            : "bg-slate-900 text-slate-300 border-slate-800 hover:bg-slate-800 hover:text-slate-100"
        }`}
      >
        {icon}
        {label}
      </button>
      {open && pos && createPortal(
        <div
          ref={popRef}
          style={{ position: "fixed", top: pos.top, right: pos.right, width, maxHeight: pos.maxHeight }}
          className="z-50 bg-white border border-border rounded-lg shadow-2xl flex flex-col overflow-hidden"
        >
          {!hideHeader && (
            <div className="flex items-center justify-between px-3 py-2 border-b border-border bg-slate-50 shrink-0">
              <span className="text-[11px] font-bold uppercase tracking-wider text-text inline-flex items-center gap-1.5">
                {icon}
                {title ?? label}
              </span>
              <button
                type="button"
                onClick={() => setOpenId(null)}
                className="p-1 rounded hover:bg-slate-200 text-muted hover:text-text cursor-pointer border-none bg-transparent"
                title="Close"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
          <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain">
            {children}
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}

export function StructuringReviewPage() {
  const navigate = useNavigate();
  const { projectId, chapterId, fileId } = useParams();
  const parsedProjectId = Number.parseInt(projectId ?? "", 10);
  const parsedChapterId = Number.parseInt(chapterId ?? "", 10);
  const parsedFileId = Number.parseInt(fileId ?? "", 10);
  const normalizedProjectId =
    Number.isInteger(parsedProjectId) && parsedProjectId > 0 ? parsedProjectId : null;
  const normalizedChapterId =
    Number.isInteger(parsedChapterId) && parsedChapterId > 0 ? parsedChapterId : null;
  const normalizedFileId =
    Number.isInteger(parsedFileId) && parsedFileId > 0 ? parsedFileId : null;
  // Journal articles open this page on a shadow book file with no chapter (see useJournalReviewMode).
  const journal = useJournalReviewMode();

  const editorRef = useRef<WysiwygEditorHandle>(null);
  const reviewQuery = useStructuringReviewQuery(normalizedFileId);
  const xhtmlQuery = useFileXhtmlRunsQuery(normalizedFileId);
  // Structuring stage: new tracked changes and comments are signed S4c_tagging
  const editorSave = useEditorSaveRuns(normalizedFileId, "tagging");
  const stylesQuery = useParagraphStyles(normalizedFileId);

  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get("tab");
  // Legacy `?tab=reference` URLs now land on the unified Structuring Review
  // workspace (which contains both the editor and the Reference Review panel
  // side by side), so map them to `editor`.
  const defaultTab: StructuringTab =
    tabParam === "reference"
      ? "editor"
      : (tabParam === "editor" || tabParam === "onlyoffice" || tabParam === "collabora" || tabParam === "overview")
        ? tabParam
        : "overview";
  const [activeTab, setActiveTab] = useState<StructuringTab>(defaultTab);
  // Persist selected tab in the URL so a reload restores the same tab.
  const selectTab = useCallback(
    (next: StructuringTab) => {
      setActiveTab(next);
      setSearchParams(
        (prev) => {
          const params = new URLSearchParams(prev);
          params.set("tab", next);
          return params;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );
  const [isFullscreen, setIsFullscreen] = useState(false);
  // Track Changes is on by default on every review page (the toggle stays)
  const [trackChangesEnabled, setTrackChangesEnabled] = useState(true);
  const [showChangesPanel, setShowChangesPanel] = useState(false);
  const [sidePanelTab, setSidePanelTab] = useState<"styles" | "changes">("styles");
  const [showReferencePanel, setShowReferencePanel] = useState(false);
  const [isDesignSplitActive, setIsDesignSplitActive] = useState(false);
  const [designPdfUrl, setDesignPdfUrl] = useState<string | null>(null);
  const [designPdfFilename, setDesignPdfFilename] = useState<string>("Design PDF");

  useEffect(() => {
    if (!normalizedProjectId || !normalizedChapterId) return;

    let isMounted = true;

    const isPdfFile = (f: { filename?: string; category?: string }) => {
      return (
        f.filename?.toLowerCase().endsWith(".pdf") ||
        f.category?.toLowerCase() === "pdf" ||
        f.category?.toLowerCase() === "design"
      );
    };

    const fetchDesignPdf = async () => {
      try {
        // 1. Try current chapter files
        const currentRes = await getChapterFiles(normalizedProjectId, normalizedChapterId);
        let pdfFile = currentRes.files?.find(isPdfFile);

        // 2. If not found in current chapter, try the project's Design chapter or all project chapters
        if (!pdfFile) {
          const chaptersRes = await getProjectChapters(normalizedProjectId);
          const chapters = chaptersRes.chapters || [];

          // Find Design chapter first (e.g. number="design" or title contains "design")
          const designChap = chapters.find(
            (c: any) =>
              c.number?.toLowerCase() === "design" ||
              c.title?.toLowerCase().includes("design")
          );

          if (designChap) {
            const designRes = await getChapterFiles(normalizedProjectId, designChap.id);
            pdfFile = designRes.files?.find(isPdfFile);
          }

          // Fallback: search all other chapters in the project if still not found
          if (!pdfFile) {
            for (const chap of chapters) {
              if (chap.id === normalizedChapterId || chap.id === designChap?.id) continue;
              const chapRes = await getChapterFiles(normalizedProjectId, chap.id);
              pdfFile = chapRes.files?.find(isPdfFile);
              if (pdfFile) break;
            }
          }
        }

        if (isMounted) {
          if (pdfFile) {
            const chFolder = `chapter-${pdfFile.chapter_id}`;
            const url = `/api/uploads/${normalizedProjectId}/chapter/${chFolder}/${pdfFile.category || "Pdf"}/${encodeURIComponent(pdfFile.filename)}/download?chapter_id=${pdfFile.chapter_id}`;
            setDesignPdfUrl(url);
            setDesignPdfFilename(pdfFile.filename);
          } else {
            setDesignPdfUrl(null);
          }
        }
      } catch (err) {
        console.error("Failed to load design PDF:", err);
        if (isMounted) setDesignPdfUrl(null);
      }
    };

    fetchDesignPdf();

    return () => {
      isMounted = false;
    };
  }, [normalizedProjectId, normalizedChapterId]);

  const location = useLocation();
  const xsltContent = (location.state as { xsltContent?: string } | null)?.xsltContent;

  const viewer = useSessionStore((s) => s.viewer);
  const currentUser = humanAuthor(viewer);
  const [customStyles, setCustomStyles] = useState<string[]>(getPersistedCustomStyles);
  const onlyofficeRef = useRef<OnlyOfficeEditorHandle>(null);
  const [ooConnector, setOoConnector] = useState<any>(null);
  const collaboraIframeRef = useRef<HTMLIFrameElement>(null);
  const [isPaletteOpen, setIsPaletteOpen] = useState(false);
  const [isShortcutsDialogOpen, setIsShortcutsDialogOpen] = useState(false);

  const clientKey = resolveClientKey(
    reviewQuery.data?.client_name,
    reviewQuery.data?.tag_set,
    stylesQuery.data || reviewQuery.data?.styles
  );

  useStyleShortcuts({
    editorRef,
    clientKey,
    onOpenPalette: () => setIsPaletteOpen((prev) => !prev),
    enabled: Boolean(reviewQuery.data && (activeTab === "editor" || isFullscreen)),
  });

  // WYSIWYG tab holds the file's editor lock; OnlyOffice / Collabora take theirs server-side.
  const editLock = useFileEditLock({ fileId: normalizedFileId }, {
    kind: "editor_wysiwyg",
    enabled: (activeTab === "editor" || isFullscreen) && activeTab !== "onlyoffice" && activeTab !== "collabora",
  });

  useDocumentTitle(
    normalizedFileId === null
      ? "Structuring Review — S4 Carlisle CMS"
      : `Structuring Review #${normalizedFileId} — S4 Carlisle CMS`,
  );

  // ── Invalid params ────────────────────────────────────────────────────────
  if (normalizedProjectId === null || (normalizedChapterId === null && !journal) || normalizedFileId === null) {
    return (
      <main className="page-enter min-h-screen bg-surface-100 p-6 flex items-center justify-center">
        <div className="bg-white rounded-lg shadow-card p-10 max-w-md w-full text-center space-y-4">
          <EmptyState
            title="Invalid structuring review route"
            description="The selected project, chapter, or file identifier is not valid."
          />
          <Link to={uiPaths.projects}>
            <Button variant="primary">Back to Projects</Button>
          </Link>
        </div>
      </main>
    );
  }

  const backHref = journal ? journal.backHref : uiPaths.chapterDetail(normalizedProjectId, normalizedChapterId as number);
  const backLabel = journal ? journal.backLabel : "Back to Chapter";
  const reviewPath = (id: number, tab: string) =>
    journal
      ? journal.reviewHref("structuring", normalizedProjectId, id, tab)
      : uiPaths.structuringReview(normalizedProjectId, normalizedChapterId as number, id) + `?tab=${tab}`;

  // Top-level tab strip: Document Overview | Structuring Review.
  // The Structuring Review tab renders a unified workspace containing both
  // the WYSIWYG editor and the Reference Review panel side by side — there
  // is no separate top-level or sub-level Reference Review tab.
  const renderTabStrip = (showOnlyOffice: boolean) => (
    <div className="flex border-b border-navy-200">
      <button
        onClick={() => selectTab("overview")}
        className={`py-3 px-6 font-semibold text-sm flex items-center gap-2 border-b-2 transition-all ${activeTab === "overview"
          ? "border-navy-600 text-navy-800"
          : "border-transparent text-navy-400 hover:text-navy-600"
          }`}
      >
        <LayoutDashboard className="w-4 h-4" />
        Document Overview
      </button>
      <button
        onClick={() => selectTab("editor")}
        className={`py-3 px-6 font-semibold text-sm flex items-center gap-2 border-b-2 transition-all ${activeTab === "editor"
          ? "border-navy-600 text-navy-800"
          : "border-transparent text-navy-400 hover:text-navy-600"
          }`}
      >
        <FileText className="w-4 h-4" />
        Structuring Review
      </button>
      {showOnlyOffice && (
        <button
          onClick={() => selectTab("onlyoffice")}
          className={`py-3 px-6 font-semibold text-sm flex items-center gap-2 border-b-2 transition-all ${activeTab === "onlyoffice"
            ? "border-navy-600 text-navy-800"
            : "border-transparent text-navy-400 hover:text-navy-600"
            }`}
        >
          <BookOpen className="w-4 h-4" />
          Office Editor
        </button>
      )}
    </div>
  );

  // Shell used by loading/error/no-data screens so the user can still switch
  // to Document Overview when structuring metadata is unavailable.
  const withTabShell = (body: React.ReactNode) => (
    <main className="page-enter min-h-screen bg-surface-100 flex flex-col px-6 pt-3 pb-6">
      <div className="w-full flex-1 flex flex-col px-4 space-y-3">
        {renderTabStrip(false)}
        <div className="flex-1 flex items-center justify-center">{body}</div>
      </div>
    </main>
  );

  // ── Loading ───────────────────────────────────────────────────────────────
  if (reviewQuery.isPending) {
    return withTabShell(
      <div className="max-w-6xl w-full mx-auto space-y-6">
        <div className="h-14 skeleton-shimmer rounded-md" aria-hidden="true" />
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <SkeletonCard key={i} />
            ))}
          </div>
          <div className="space-y-4">
            <SkeletonCard />
            <SkeletonCard />
          </div>
        </div>
      </div>,
    );
  }

  // ── Error ─────────────────────────────────────────────────────────────────
  if (reviewQuery.isError) {
    return withTabShell(
      <div className="bg-white rounded-lg shadow-card p-10 max-w-md w-full text-center space-y-4">
        <EmptyState
          title="Structuring review unavailable"
          description={getApiErrorMessage(
            reviewQuery.error,
            "The frontend shell could not load the structuring review metadata.",
          )}
        />
        <div className="flex items-center justify-center gap-3">
          <Button variant="primary" onClick={() => void reviewQuery.refetch()}>
            Try Again
          </Button>
          <Link to={backHref}>
            <Button variant="secondary">{backLabel}</Button>
          </Link>
        </div>
      </div>,
    );
  }

  // ── No data ───────────────────────────────────────────────────────────────
  if (!reviewQuery.data) {
    return withTabShell(
      <div className="bg-white rounded-lg shadow-card p-10 max-w-md w-full text-center space-y-4">
        <EmptyState
          title="Structuring review unavailable"
          description="The structuring review contract returned no data."
        />
        <Link to={backHref}>
          <Button variant="primary">{backLabel}</Button>
        </Link>
      </div>,
    );
  }

  const review = reviewQuery.data;

  // Synchronized styles state using client-specific publisher styles (or fallback review styles) + custom styles
  const publisherStyles = stylesQuery.data || [];
  const baseStyles = publisherStyles.length > 0 ? publisherStyles : (review?.styles || []);
  const allStyles = Array.from(new Set([...baseStyles, ...customStyles])).sort();

  const handleAddStyle = (newStyleName: string) => {
    if (!newStyleName || !newStyleName.trim()) return;
    const updated = savePersistedCustomStyle(newStyleName);
    setCustomStyles(updated);
  };

  // ── Computed info ─────────────────────────────────────────────────────────
  const styleCount = review.styles.length;
  const editorMode = review.editor.mode;
  const saveMode = review.editor.save_mode;
  const wopiMode = review.editor.wopi_mode;
  const onlyoffice_available = false; // Boolean(review.editor.onlyoffice_available);
  const hasCollabora = Boolean(review.editor.collabora_url);

  // ── Render ────────────────────────────────────────────────────────────────
  return (
    <ReviewStageProvider stage="tagging">
    <main className={`page-enter min-h-screen bg-surface-100 flex flex-col ${isFullscreen ? "p-2" : "px-6 pt-3 pb-6"}`}>
      <div className={`w-full flex-1 flex flex-col ${
        isFullscreen
          ? "max-w-none px-0"
          : activeTab === "editor"
            ? "px-4 space-y-3"
            : "max-w-[1600px] mx-auto px-4 space-y-3"
      }`}>

        {/* Page Header */}
        {!isFullscreen && (
          <PageHeader
            breadcrumb={
              <div className="flex items-center gap-3">
                <button
                  onClick={() => navigate(backHref)}
                  className="p-2 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors -ml-2"
                >
                  <ArrowLeft size={18} />
                </button>
                <span className="text-sm font-medium text-navy-700 whitespace-nowrap">{backLabel}</span>
                <span className="text-navy-300">·</span>
                <span className="text-sm font-semibold text-text truncate">{review.file.filename}</span>
              </div>
            }
            title=""
            secondaryActions={[
              <Button
                key="fullscreen"
                variant="secondary"
                leftIcon={<Maximize2 className="w-4 h-4" />}
                onClick={() => setIsFullscreen(true)}
              >
                Fullscreen
              </Button>,
            ]}
          />
        )}

        {/* Tab Controls */}
        {!isFullscreen && renderTabStrip(onlyoffice_available)}

        {/* Error banner only — success feedback comes from the save button's state */}
        {editorSave.errorMessage && (
          <div className="px-4 py-3 rounded-md text-sm font-medium border bg-error-100 border-error-100 text-error-600">
            {editorSave.errorMessage}
          </div>
        )}

        {/* ── TAB 1: OVERVIEW DASHBOARD ──────────────────────────── */}
        {(activeTab === "overview" || isFullscreen) && !isFullscreen && (
          <div className="space-y-6 page-enter">
            {/* Summary metric cards */}
            <div className="grid grid-cols-1 md:grid-cols-4 gap-5">
              <div className="bg-white p-5 rounded-xl border border-slate-100 shadow-sm transition-shadow duration-150 hover:shadow-md border-t-[3.5px] border-t-blue-500">
                <span className="text-[10px] uppercase font-bold text-slate-400 tracking-wider">Editor Mode</span>
                <div className="text-xl font-extrabold text-slate-900 mt-1 capitalize">{editorMode}</div>
                <p className="text-[11px] text-slate-500 mt-1.5">Document processing mode</p>
              </div>

              <div className="bg-white p-5 rounded-xl border border-slate-100 shadow-sm transition-shadow duration-150 hover:shadow-md border-t-[3.5px] border-t-amber-500">
                <span className="text-[10px] uppercase font-bold text-slate-400 tracking-wider">Styles Applied</span>
                <div className="text-3xl font-extrabold text-slate-900 mt-1">{styleCount}</div>
                <p className="text-[11px] text-slate-500 mt-1.5">Document paragraph styles</p>
              </div>

              <div className="bg-white p-5 rounded-xl border border-slate-100 shadow-sm transition-shadow duration-150 hover:shadow-md border-t-[3.5px] border-t-emerald-500">
                <span className="text-[10px] uppercase font-bold text-slate-400 tracking-wider">Save Mode</span>
                <div className="text-sm font-extrabold text-slate-900 mt-2 capitalize">{saveMode.replace(/_/g, " ")}</div>
                <p className="text-[11px] text-slate-500 mt-1.5">WOPI autosave enabled</p>
              </div>

              <div className="bg-white p-5 rounded-xl border border-slate-100 shadow-sm transition-shadow duration-150 hover:shadow-md border-t-[3.5px] border-t-purple-500">
                <span className="text-[10px] uppercase font-bold text-slate-400 tracking-wider">WOPI Mode</span>
                <div className="text-xl font-extrabold text-slate-900 mt-1 capitalize">{wopiMode}</div>
                <p className="text-[11px] text-slate-500 mt-1.5">Web Office Protocol Interface</p>
              </div>
            </div>

            {/* Body split */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
              {/* Left: File info + Styles */}
              <div className="lg:col-span-6 space-y-6">
                {/* File information */}
                <div className="bg-white rounded-lg shadow-card p-6">
                  <h3 className="text-sm font-semibold text-navy-900 mb-5 flex items-center gap-2">
                    <Info className="w-4 h-4 text-navy-500" />
                    Document Information
                  </h3>
                  <dl className="space-y-3">
                    <div className="grid grid-cols-2 gap-4">
                      <div className="p-3 bg-surface-100 rounded-lg">
                        <dt className="text-[10px] uppercase font-bold text-navy-400 tracking-wider">Source File</dt>
                        <dd className="text-xs font-semibold text-navy-700 mt-1 break-all">{review.file.filename}</dd>
                      </div>
                      <div className="p-3 bg-surface-100 rounded-lg">
                        <dt className="text-[10px] uppercase font-bold text-navy-400 tracking-wider">Processed File</dt>
                        <dd className="text-xs font-semibold text-navy-700 mt-1 break-all">{review.processed_file.filename}</dd>
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-4">
                      <div className="p-3 bg-surface-100 rounded-lg">
                        <dt className="text-[10px] uppercase font-bold text-navy-400 tracking-wider">File ID</dt>
                        <dd className="text-sm font-bold text-navy-800 mt-1 font-mono">{review.file.id}</dd>
                      </div>
                      <div className="p-3 bg-surface-100 rounded-lg">
                        <dt className="text-[10px] uppercase font-bold text-navy-400 tracking-wider">Collabora</dt>
                        <dd className="mt-1">
                          <Badge variant={hasCollabora ? "success" : "error"} size="sm">
                            {hasCollabora ? "Available" : "Unavailable"}
                          </Badge>
                        </dd>
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-4">
                      <div className="p-3 bg-surface-100 rounded-lg">
                        <dt className="text-[10px] uppercase font-bold text-navy-400 tracking-wider">Version</dt>
                        <dd className="text-sm font-bold text-navy-800 mt-1 font-mono">v{review.file.version}</dd>
                      </div>
                      <div className="p-3 bg-surface-100 rounded-lg">
                        <dt className="text-[10px] uppercase font-bold text-navy-400 tracking-wider">Lock</dt>
                        <dd className="mt-1">
                          <Badge variant={review.file.lock.is_checked_out ? "warning" : "success"} size="sm">
                            {review.file.lock.is_checked_out
                              ? `Locked by ${review.file.lock.checked_out_by_username ?? "user"}`
                              : "Available"}
                          </Badge>
                        </dd>
                      </div>
                    </div>
                  </dl>
                </div>

                {/* Quick actions */}
                <div className="bg-white rounded-lg shadow-card p-6">
                  <h3 className="text-sm font-semibold text-navy-900 mb-4 flex items-center gap-2">
                    <ChevronRight className="w-4 h-4 text-navy-500" />
                    Quick Actions
                  </h3>
                  <div className="space-y-3">
                    <button
                      type="button"
                      onClick={() => setActiveTab("editor")}
                      className="w-full flex items-center justify-between px-4 py-3 bg-navy-50 hover:bg-navy-100 rounded-lg transition-colors group"
                    >
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-md bg-navy-800 flex items-center justify-center">
                          <FileText className="w-4 h-4 text-white" />
                        </div>
                        <div className="text-left">
                          <p className="text-sm font-semibold text-navy-800">Open Editor Workspace</p>
                          <p className="text-xs text-navy-500">Review and save structuring changes</p>
                        </div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-navy-400 group-hover:text-navy-700 transition-colors" />
                    </button>

                    <a
                      href={review.actions.export_href}
                      className="w-full flex items-center justify-between px-4 py-3 bg-emerald-50 hover:bg-emerald-100 rounded-lg transition-colors group no-underline"
                      download
                    >
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-md bg-emerald-600 flex items-center justify-center">
                          <Download className="w-4 h-4 text-white" />
                        </div>
                        <div className="text-left">
                          <p className="text-sm font-semibold text-emerald-800">Export Processed File</p>
                          <p className="text-xs text-emerald-600">Download the structured document</p>
                        </div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-emerald-400 group-hover:text-emerald-700 transition-colors" />
                    </a>
                  </div>
                </div>

                {/* Version history panel */}
                <VersionHistoryPanel
                  fileId={normalizedFileId}
                  currentFileId={normalizedFileId}
                  onOpenVersion={(versionId) => {
                    navigate(reviewPath(versionId, "overview"));
                  }}
                />
              </div>

              {/* Right: Styles list */}
              <div className="lg:col-span-6 space-y-6">
                <div className="bg-white rounded-lg shadow-card p-6">
                  <h3 className="text-sm font-semibold text-navy-900 mb-4 flex items-center justify-between">
                    <span className="flex items-center gap-2">
                      <BookOpen className="w-4 h-4 text-gold-600" />
                      Document Paragraph Styles
                    </span>
                    <Badge variant="default">{styleCount} styles</Badge>
                  </h3>

                  {styleCount === 0 ? (
                    <div className="text-center py-10 text-navy-400 text-sm">
                      No paragraph styles detected in the processed document.
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-navy-100 text-navy-400 font-bold bg-surface-100 uppercase tracking-wider text-[10px]">
                            <th className="py-2 px-3">#</th>
                            <th className="py-2 px-3">Style Name</th>
                            <th className="py-2 px-3 text-right">Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {review.styles.map((style, idx) => (
                            <tr key={idx} className="border-b border-navy-50 hover:bg-surface-50 transition-colors">
                              <td className="py-2.5 px-3 text-navy-400 font-mono">{idx + 1}</td>
                              <td className="py-2.5 px-3 font-semibold text-navy-800">{style}</td>
                              <td className="py-2.5 px-3 text-right">
                                <Badge variant="success" size="sm">Applied</Badge>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* ── TAB 2: STRUCTURING REVIEW WORKSPACE ────────────────────
             Unified two-column layout: the WYSIWYG editor sits on the left
             and the full Reference Review workspace (its own editor +
             validation sidebar with Citations / References / Changes /
             Issues / Missing / Validate / Save / Export) sits on the right.
             The right panel is hidden in fullscreen so the editor gets the
             full viewport. */}
        {(activeTab === "editor" || isFullscreen) && activeTab !== "onlyoffice" && (
          <div className={`flex-1 flex min-h-0 page-enter gap-3 ${isFullscreen ? "" : "mt-3"}`}>
            {/* If Design 50/50 Split View is active, render DesignPdfViewer on the left (50% width) */}
            {isDesignSplitActive && (
              <div className="w-1/2 min-w-0 flex flex-col min-h-0">
                <DesignPdfViewer
                  pdfUrl={designPdfUrl}
                  filename={designPdfFilename}
                  onClose={() => setIsDesignSplitActive(false)}
                  className="h-full"
                />
              </div>
            )}

            <div className={`${isDesignSplitActive ? "w-1/2" : "flex-1"} min-w-0 flex flex-col min-h-0`}>
            {xhtmlQuery.isPending && !xsltContent ? (
              <div style={{ padding: "24px", textAlign: "center" }}>Loading document…</div>
            ) : (
              <>
              <LockBanner lock={editLock} fileId={normalizedFileId} filename={review.file.filename} />
              <WysiwygEditor
                ref={editorRef}
              key={`editor-${normalizedFileId}`}
              initialContent={xsltContent ?? xhtmlQuery.data?.content ?? ""}
              readOnly={!editLock.canEdit}
              onSave={async (html) => {
                const res = await editorSave.save(html);
                editLock.markSaved();
                if (res && res.file_id && res.file_id !== normalizedFileId) {
                  navigate(reviewPath(res.file_id, "editor"));
                } else {
                  void reviewQuery.refetch();
                }
              }}
              isSaving={editorSave.isPending}
              saveLabel="Save & Convert to DOCX"
              hideSaveButton
              documentTitle={review.file.filename}
              trackChangesEnabled={trackChangesEnabled}
              onTrackChangesToggle={setTrackChangesEnabled}
              height={isFullscreen ? "calc(100vh - 20px)" : "calc(100vh - 160px)"}
              styles={allStyles}
              onAddStyle={handleAddStyle}
              currentUser={currentUser}
              stage="tagging"
              fileId={normalizedFileId?.toString()}
              leftSidebarSlot={
                <LeftStructuringSidebar
                  fileId={normalizedFileId}
                  allStyles={allStyles}
                  charStyles={review.char_styles}
                  onAddStyle={handleAddStyle}
                  editorRef={editorRef}
                  isDesignViewActive={isDesignSplitActive}
                  onToggleDesignView={() => setIsDesignSplitActive((prev) => !prev)}
                  clientKey={clientKey}
                  onOpenQuickPalette={() => setIsPaletteOpen(true)}
                  onOpenShortcutsDialog={() => setIsShortcutsDialogOpen(true)}
                  onOpenVersion={(versionId) => {
                    if (normalizedProjectId && (normalizedChapterId || journal)) {
                      navigate(reviewPath(versionId, "editor"));
                    }
                  }}
                />
              }
              toolbarExtras={
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setIsPaletteOpen(true)}
                    title="Quick Style Palette (Alt+S)"
                    className="px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md border shrink-0 inline-flex items-center gap-1.5 transition-all duration-150 cursor-pointer bg-slate-900 text-slate-300 border-slate-800 hover:bg-slate-800 hover:text-slate-100"
                  >
                    <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                    Palette
                    <kbd className="text-[9px] bg-slate-800 border border-slate-700 px-1 py-0.2 rounded text-slate-400 font-mono">Alt+S</kbd>
                  </button>
                  <button
                    type="button"
                    onClick={() => setIsShortcutsDialogOpen(true)}
                    title="Style Shortcuts Manager"
                    className="px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md border shrink-0 inline-flex items-center gap-1.5 transition-all duration-150 cursor-pointer bg-slate-900 text-slate-300 border-slate-800 hover:bg-slate-800 hover:text-slate-100"
                  >
                    <Keyboard className="w-3.5 h-3.5 text-blue-400" />
                    Shortcuts
                  </button>
                  <button
                    type="button"
                    aria-pressed={showReferencePanel}
                    onClick={() => setShowReferencePanel((prev) => !prev)}
                    title="Reference Review — citations, references, and validation"
                    className={`px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md border shrink-0 inline-flex items-center gap-1.5 transition-all duration-150 cursor-pointer ${
                      showReferencePanel
                        ? "bg-orange-600 text-white border-orange-500"
                        : "bg-slate-900 text-slate-300 border-slate-800 hover:bg-slate-800 hover:text-slate-100"
                    }`}
                  >
                    <Library className="w-3.5 h-3.5" />
                    Reference Review
                  </button>
                  <button
                    type="button"
                    aria-pressed={showChangesPanel}
                    onClick={() => setShowChangesPanel((prev) => !prev)}
                    title="Tracked changes from every stage: accept / reject by change or by author"
                    className={`px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md border shrink-0 inline-flex items-center gap-1.5 transition-all duration-150 cursor-pointer ${
                      showChangesPanel
                        ? "bg-emerald-700 text-white border-emerald-600"
                        : "bg-slate-900 text-slate-300 border-slate-800 hover:bg-slate-800 hover:text-slate-100"
                    }`}
                  >
                    Tracked Changes
                  </button>
                </div>
              }
            />
              </>
            )}
            </div>

            {/* Right column: compact Reference Review side panel.
                Hidden by default; the toolbar's Reference Review toggle
                opens and closes it. When closed, the editor reflows to
                the full available width. Also hidden in fullscreen so
                the editor gets the whole viewport. */}
            {!isFullscreen && showReferencePanel && (
              <div
                className="w-[380px] shrink-0 flex flex-col bg-white rounded-lg border border-slate-200 shadow-sm overflow-hidden sticky top-3 self-start"
                style={{ height: "calc(100vh - 160px)" }}
              >
                <ReferenceReviewSidePanel fileId={normalizedFileId} editorRef={editorRef} />
              </div>
            )}
            {!isFullscreen && showChangesPanel && (
              <div
                className="w-[340px] shrink-0 flex flex-col sticky top-3 self-start"
                style={{ height: "calc(100vh - 160px)" }}
              >
                <ChangesReviewPanel editor={editorRef.current?.editor ?? null} />
              </div>
            )}
          </div>
        )}

        {activeTab === "onlyoffice" && onlyoffice_available && (
          <div className="flex-1 flex flex-col min-h-0 page-enter">
            {/* OnlyOffice Toolbar */}
            <div className="bg-white border-b border-navy-200 px-4 py-3 flex items-center gap-4 shadow-sm">
              <div className="flex items-center gap-2 px-3 py-1.5 bg-emerald-50 border border-emerald-200 rounded">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                <span className="text-xs font-medium text-emerald-700">Auto-saving via OnlyOffice callback</span>
              </div>
            </div>

            {/* Split pane: tabbed sidebar + OnlyOffice Editor.
                Use a definite height (not min-height) so the side panel's list
                can scroll internally instead of growing past the viewport. */}
            <div className="flex-1 flex min-h-0 gap-0" style={{ height: isFullscreen ? "calc(100vh - 90px)" : "calc(100vh - 240px)" }}>
              {/* <OnlyOfficeSidePanel
                connector={ooConnector}
                styles={allStyles}
                fileId={normalizedFileId}
                onOpenVersion={(versionId) =>
                  navigate(reviewPath(versionId, "onlyoffice"))
                }
                onAddStyle={handleAddStyle}
              /> */}

              <OnlyOfficeEditor
                ref={onlyofficeRef}
                fileId={normalizedFileId}
                mode="structuring"
                height={isFullscreen ? "calc(100vh - 90px)" : "calc(100vh - 240px)"}
                onConnectorReady={setOoConnector}
              />
            </div>
          </div>
        )}

        {activeTab === "collabora" && review.editor.collabora_url && (
          <div className="flex-1 flex flex-col min-h-0 page-enter">
            {/* Collabora Toolbar */}
            <div className="bg-white border-b border-navy-200 px-4 py-3 flex items-center gap-4 shadow-sm">
              <div className="flex items-center gap-2 px-3 py-1.5 bg-emerald-50 border border-emerald-200 rounded">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                <span className="text-xs font-medium text-emerald-700">Auto-saving via WOPI</span>
              </div>
            </div>

            {/* Split pane: tabbed sidebar + Collabora Editor */}
            <div className="flex-1 flex min-h-0 gap-0" style={{ minHeight: isFullscreen ? "calc(100vh - 80px)" : "600px" }}>
              {/* <CollaboraSidePanel
                iframeRef={collaboraIframeRef}
                styles={allStyles}
                fileId={normalizedFileId}
                onOpenVersion={(versionId) =>
                  navigate(reviewPath(versionId, "collabora"))
                }
              /> */}

              {/* Collabora iframe */}
              <iframe
                ref={collaboraIframeRef}
                src={review.editor.collabora_url}
                className="flex-1 w-full border-0 overflow-hidden"
                allow="clipboard-read; clipboard-write"
                allowFullScreen
                title="Collabora Editor"
              />
            </div>
          </div>
        )}

      </div>

      {/* Floating Fullscreen Exit Button */}
      {isFullscreen && (
        <div style={{ position: "fixed", top: "16px", right: "16px", zIndex: 1000 }}>
          <Button
            variant="secondary"
            leftIcon={<Minimize2 className="w-4 h-4" />}
            onClick={() => setIsFullscreen(false)}
            style={{ boxShadow: "0 4px 12px rgba(0,0,0,0.15)", backgroundColor: "#FFFFFF" }}
          >
            Exit Fullscreen
          </Button>
        </div>
      )}

      {/* Quick Style Palette Modal */}
      <QuickStylePalette
        isOpen={isPaletteOpen}
        onClose={() => setIsPaletteOpen(false)}
        editorRef={editorRef}
        clientKey={clientKey}
        allStyles={allStyles}
        charStyles={review?.char_styles}
      />

      {/* Style Shortcuts Configuration Dialog */}
      <StyleShortcutsDialog
        isOpen={isShortcutsDialogOpen}
        onClose={() => setIsShortcutsDialogOpen(false)}
        activeClientKey={clientKey}
      />
    </main>
    </ReviewStageProvider>
  );
}
