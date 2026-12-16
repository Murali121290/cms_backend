import React, { useEffect, useMemo, useRef, useState, useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  RefreshCw,
  X,
  CheckCircle,
  Minimize2,
  ChevronLeft,
  ChevronRight,
  PanelRightClose,
  PanelRightOpen,
} from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { getApiErrorMessage } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { SkeletonCard } from "@/components/ui/SkeletonLoader";
import { useTechnicalApply } from "@/features/technicalReview/useTechnicalApply";
import { useTechnicalReviewQuery } from "@/features/technicalReview/useTechnicalReviewQuery";
import { useFileXhtmlQuery } from "@/features/technicalReview/useFileXhtmlQuery";
import { getTechnicalReview, recordTeDecisions, removeTeDecisions, recheckTeParagraphs } from "@/api/technicalReview";
import { DELETE_REPLACEMENT, isDeleteReplacement } from "@/features/technicalReview/deleteToken";
import {
  WysiwygEditor,
  useEditorSave,
  CommentsPanel,
  ReviewStageProvider,
  humanAuthor,
  type Occurrence,
  type OnlyOfficeEditorHandle,
} from "@/features/editor";
import { useCommentsQuery, useCommentMutations } from "@/features/editor/useComments";
import { useSessionStore } from "@/stores/sessionStore";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useJournalReviewMode } from "@/features/journals/useJournalReviewMode";
import { uiPaths } from "@/utils/appPaths";
import { toast } from "@/store/useToastStore";
import { useStylesheetsQuery, useCeRulesQuery } from "@/features/stylesheets/useStylesheetsQuery";
import {
  upperCase,
  lowerCase,
  toTitleCase,
  applyCasePreservingStructure,
} from "@/features/language_edit/caseTransforms";

// Subcomponents
import { TechnicalReviewHeader } from "@/features/technicalReview/components/TechnicalReviewHeader";
import {
  UnifiedFindReplaceSidebar,
  isDeleteFix,
  type AppliedChangeEntry,
  type RightDockTab,
} from "@/features/technicalReview/components/UnifiedFindReplaceSidebar";
import { TechnicalApplyConfirmModal } from "@/features/technicalReview/components/TechnicalApplyConfirmModal";
import { OverviewDashboardTab } from "@/features/technicalReview/components/OverviewDashboardTab";

// The "Manuscript Canvas" sub-toolbar above the editor (title + finding stepper) is hidden;
// the sidebar inspector has its own stepper. Set to true to show it again.
const SHOW_CANVAS_TOOLBAR = false;

/**
 * A house-style error the rule may correct by itself (the backend sets `replacement` only
 * then). Suggest-only findings carry just `suggestion`; queries and flags carry neither.
 */
function isAutoFix(f: any): boolean {
  if (f.ce_rule_no) return f.ce_status === "error" && Boolean(f.replacement);
  return Boolean(f.replacement);
}

function isRedFlag(f: any): boolean {
  return Boolean(
    f.ce_rule_no === 125 ||
      f.category === "red_flag" ||
      f.rule_id === "red_flag" ||
      f.severity === "critical"
  );
}

function isEponym(f: any): boolean {
  return Boolean(
    f.ce_rule_no === 124 ||
      f.rule_id === "eponyms" ||
      f.category === "eponym"
  );
}

export function TechnicalReviewPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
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
  const technicalPath = (id: number, query = "") =>
    journal
      ? journal.reviewHref("technical", normalizedProjectId!, id) + query.replace("?", "&")
      : uiPaths.technicalReview(normalizedProjectId!, normalizedChapterId!, id) + query;
  const backHref = journal
    ? journal.backHref
    : normalizedProjectId && normalizedChapterId
      ? uiPaths.chapterDetail(normalizedProjectId, normalizedChapterId)
      : uiPaths.projects;
  const backLabel = journal ? journal.backLabel : "Back to Chapter";

  const [selectedStylesheetId, setSelectedStylesheetId] = useState<number | null>(null);
  const [editorFileId, setEditorFileId] = useState<number | null>(normalizedFileId);

  const technicalReviewQuery = useTechnicalReviewQuery(editorFileId, selectedStylesheetId);
  const stylesheetsQuery = useStylesheetsQuery(normalizedProjectId);
  const ceRulesQuery = useCeRulesQuery();
  const technicalApply = useTechnicalApply({
    projectId: normalizedProjectId,
    chapterId: normalizedChapterId,
    fileId: editorFileId,
  });
  // Technical Review stage: new tracked changes and comments are signed S4c_TE
  const editorSave = useEditorSave(editorFileId, "te");

  const [viewMode] = useState<"onlyoffice" | "collabora" | "local">("local");
  const onlyofficeRef = useRef<OnlyOfficeEditorHandle>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const xhtmlQuery = useFileXhtmlQuery(editorFileId);

  const [activeTab, setActiveTab] = useState<"dashboard" | "reviewer">("reviewer");

  // Right dock collapse state for responsive layout
  const [rightSidebarCollapsed, setRightSidebarCollapsed] = useState(false);

  // Three display modes: "highlights" | "diff" | "clean"
  const [displayMode, setDisplayMode] = useState<"highlights" | "diff" | "clean">("highlights");

  // Consolidated Right Dock 4-tab switcher
  const [rightSidebarTab, setRightSidebarTab] = useState<RightDockTab>("findings");

  // Search and filters for occurrences sidebar
  const [searchTerm, setSearchTerm] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [stylesheetFilter, setStylesheetFilter] = useState<"all" | "in_stylesheet" | "other">("all");
  const [selectedRuleFilter, setSelectedRuleFilter] = useState<string | null>(null);

  // Occurrence reviewer states
  const [checkedIds, setCheckedIds] = useState<Record<string, boolean>>({});
  const [actionTypes, setActionTypes] = useState<Record<string, "fix" | "highlight">>({});
  const [customReplacements, setCustomReplacements] = useState<Record<string, string>>({});
  const [selectedOccurrenceIndex, setSelectedOccurrenceIndex] = useState<number>(0);
  const [appliedKeys, setAppliedKeys] = useState<Set<string>>(new Set());
  // Fixes applied in this session (change id per finding key): Undo / Revert bring the
  // finding back, the Applied tab lists them. Newest first.
  const [appliedChanges, setAppliedChanges] = useState<AppliedChangeEntry[]>([]);
  // Findings re-checked on the current editor text, per paragraph (replace the scan's ones)
  const [recheckedByPara, setRecheckedByPara] = useState<Record<number, any[]>>({});
  const [isRechecking, setIsRechecking] = useState(false);
  // Track Changes is on by default on every review page (the toggle stays)
  const [trackChangesEnabled, setTrackChangesEnabled] = useState(true);
  const [isReloadingRules, setIsReloadingRules] = useState(false);
  const [isRescanning, setIsRescanning] = useState(false);

  // Inline suggestion & edit popover anchored to clicked occurrence in WYSIWYG editor
  interface TechnicalInlinePopover {
    index: number;
    findingKey: string;
    originalText: string;
    anchor: { top: number; left: number; width: number; height: number };
  }
  const [inlinePopover, setInlinePopover] = useState<TechnicalInlinePopover | null>(null);
  const [inlineInput, setInlineInput] = useState("");
  const inlinePopoverRef = useRef<HTMLDivElement | null>(null);

  // Comments / Author Queries (AQ) state
  const [newCommentText, setNewCommentText] = useState("");
  const [submittingComment, setSubmittingComment] = useState(false);
  const [filterUnresolved, setFilterUnresolved] = useState(false);
  const [selectedEditorText, setSelectedEditorText] = useState<string>("");
  const [selectedCommentId, setSelectedCommentId] = useState<string | null>(null);

  const viewer = useSessionStore((s) => s.viewer);
  const currentUser = humanAuthor(viewer);
  const editorRef = useRef<any>(null);
  const [showNoStylesheetWarning, setShowNoStylesheetWarning] = useState(false);
  const [applyWarning, setApplyWarning] = useState<string | null>(null);
  const [confirmApply, setConfirmApply] = useState(false);
  const [pendingApplyLists, setPendingApplyLists] = useState<{
    selectedList: any[];
    highlightList: any[];
  } | null>(null);

  const hasAutoSelectedStylesheet = useRef(false);

  useDocumentTitle(
    normalizedFileId === null
      ? "Technical Review — S4 Carlisle CMS"
      : `Technical Review #${normalizedFileId} — S4 Carlisle CMS`,
  );

  const allRules = useMemo(() => {
    return ceRulesQuery.data?.rules || [];
  }, [ceRulesQuery.data]);

  const findings = useMemo(() => {
    const scanned = technicalReviewQuery.data?.findings ?? [];
    const rechecked = Object.keys(recheckedByPara).map(Number);
    const raw = rechecked.length
      ? [
          ...scanned.filter((f: any) => !(f.para_index in recheckedByPara)),
          ...rechecked.flatMap((i) => recheckedByPara[i]),
        ]
      : scanned;
    return [...raw].sort((a: any, b: any) => {
      if (a.para_index !== b.para_index) {
        return a.para_index - b.para_index;
      }
      return a.match_start - b.match_start;
    });
  }, [technicalReviewQuery.data, recheckedByPara]);

  // Comments: the shared store (Word comments + every stage's, replies, soft delete)
  const commentsQuery = useCommentsQuery(editorFileId);
  const commentMutations = useCommentMutations(editorFileId, "te");
  const comments = useMemo(
    () => (commentsQuery.data ?? []).filter((c) => !c.parent_uuid),
    [commentsQuery.data],
  );
  const commentsLoading = commentsQuery.isLoading;

  const handleCreateComment = async (customText?: string) => {
    const textToPost = customText || newCommentText;
    if (!editorFileId || !textToPost.trim()) return;
    setSubmittingComment(true);
    try {
      const commentUuid = crypto.randomUUID();
      await commentMutations.create.mutateAsync({ commentUuid, text: textToPost.trim() });
      if (selectedEditorText && editorRef.current?.addCommentToSelection) {
        editorRef.current.addCommentToSelection(commentUuid);
      }
      setNewCommentText("");
      toast.success("AQ Comment posted!");
    } catch (err) {
      toast.error("Failed to post comment.");
    } finally {
      setSubmittingComment(false);
    }
  };

  const handleToggleResolveComment = async (commentUuid: string, currentResolved: boolean) => {
    if (!editorFileId) return;
    try {
      await commentMutations.update.mutateAsync({ commentUuid, resolved: !currentResolved });
      toast.success(!currentResolved ? "Comment resolved" : "Comment reopened");
    } catch (err) {
      toast.error("Failed to update comment status.");
    }
  };

  const handleDeleteComment = async (commentUuid: string) => {
    if (!editorFileId) return;
    if (!window.confirm("Delete this comment and its replies? You can restore it until the file is exported.")) return;
    try {
      // Remove the highlight too (it used to stay in the text after a delete)
      editorRef.current?.editor?.chain().removeComment(commentUuid).run();
      await commentMutations.remove.mutateAsync({ commentUuid });
      toast.success("Comment deleted");
    } catch (err) {
      toast.error("Failed to delete comment.");
    }
  };

  // The backend already applies the project's active stylesheet, so there is no need to
  // re-fetch with its id: just open on the Stylesheet tab.
  useEffect(() => {
    if (!hasAutoSelectedStylesheet.current && technicalReviewQuery.data?.active_stylesheet?.id) {
      setStylesheetFilter("in_stylesheet");
      hasAutoSelectedStylesheet.current = true;
    }
  }, [technicalReviewQuery.data?.active_stylesheet?.id]);

  // A draft is only valid for the rules it was made with: key it by rule-engine version and
  // the active stylesheet's last change, so edited rules start from fresh defaults.
  const draftStorageKey = useMemo(() => {
    if (!editorFileId) return null;
    const data: any = technicalReviewQuery.data;
    const engine = data?.engine_version ?? "v0";
    const ss = data?.active_stylesheet;
    const ssStamp = ss ? `${ss.id}-${ss.updated_at ?? ""}` : "none";
    return `tr-draft-${editorFileId}-${engine}-${ssStamp}`;
  }, [editorFileId, technicalReviewQuery.data]);

  // Restore draft + appliedKeys + position from localStorage on first load for this file
  useEffect(() => {
    if (findings.length > 0) {
      const draftKey = draftStorageKey;
      let draft: any = null;
      if (draftKey) {
        try {
          draft = JSON.parse(localStorage.getItem(draftKey) || "null");
        } catch {
          /* ignore */
        }
      }

      if (draft) {
        setCheckedIds(draft.checkedIds ?? {});
        setActionTypes(draft.actionTypes ?? {});
        setCustomReplacements(draft.customReplacements ?? {});
        const savedApplied: string[] = Array.isArray(draft.appliedKeys) ? draft.appliedKeys : [];
        const serverApplied = findings
          .filter((f: any) => f.decision === "applied")
          .map((f: any) => `${f.para_index}-${f.match_start}-${f.surface}`);
        setAppliedKeys(new Set([...savedApplied, ...serverApplied]));
        const savedIdx: number = typeof draft.selectedIndex === "number" ? draft.selectedIndex : 0;
        setSelectedOccurrenceIndex(Math.max(0, savedIdx));
      } else {
        const initialChecked: Record<string, boolean> = {};
        const initialActions: Record<string, "fix" | "highlight"> = {};
        const initialCustoms: Record<string, string> = {};

        findings.forEach((f: any) => {
          const key = `${f.para_index}-${f.match_start}-${f.surface}`;
          // Only house-style errors the rule may auto-correct are pre-selected. Suggestions
          // (suggest-only rules) show their fix but wait for the editor; queries and flags
          // are highlights for the editor to decide.
          initialChecked[key] = isAutoFix(f);
          const isTePoint = f.category === "te_point";
          const isQueryOrFlag = f.ce_status === "query" || f.ce_status === "flag";
          const initialRep = f.replacement || f.suggestion || "";
          initialActions[key] = !isQueryOrFlag && (isTePoint || f.suggestion) && initialRep ? "fix" : "highlight";
          initialCustoms[key] = initialRep;
        });

        setCheckedIds(initialChecked);
        setActionTypes(initialActions);
        setCustomReplacements(initialCustoms);
        setAppliedKeys(
          new Set(
            findings
              .filter((f: any) => f.decision === "applied")
              .map((f: any) => `${f.para_index}-${f.match_start}-${f.surface}`),
          ),
        );
        setSelectedOccurrenceIndex(0);
      }
    }
  }, [findings, draftStorageKey]);

  // Persist draft + appliedKeys + current position to localStorage on every change
  useEffect(() => {
    if (!draftStorageKey || Object.keys(checkedIds).length === 0) return;
    const draftKey = draftStorageKey;
    try {
      localStorage.setItem(
        draftKey,
        JSON.stringify({
          checkedIds,
          actionTypes,
          customReplacements,
          appliedKeys: Array.from(appliedKeys),
          selectedIndex: selectedOccurrenceIndex,
        }),
      );
    } catch {
      /* ignore */
    }
  }, [checkedIds, actionTypes, customReplacements, appliedKeys, selectedOccurrenceIndex, draftStorageKey]);

  // Filtered occurrences — exclude already applied items so checklist count reduces
  const filteredFindings = useMemo(() => {
    return findings.filter((f: any) => {
      const key = `${f.para_index}-${f.match_start}-${f.surface}`;
      if (appliedKeys.has(key)) return false;

      const matchesSearch =
        f.surface.toLowerCase().includes(searchTerm.toLowerCase()) ||
        f.context.toLowerCase().includes(searchTerm.toLowerCase()) ||
        (f.rule_label || "").toLowerCase().includes(searchTerm.toLowerCase());

      let matchesCategory = true;
      if (categoryFilter === "redflag") {
        matchesCategory = isRedFlag(f);
      } else if (categoryFilter === "eponym") {
        matchesCategory = isEponym(f);
      } else if (categoryFilter === "abbreviations") {
        matchesCategory =
          f.ce_rule_no === 31 ||
          f.rule_id?.startsWith("abbrev_") ||
          (f.rule_label && f.rule_label.toLowerCase().includes("abbrev"));
      } else if (categoryFilter === "style") {
        matchesCategory = !isRedFlag(f) && !isEponym(f);
      } else if (categoryFilter === "in_stylesheet") {
        matchesCategory = f.in_stylesheet === true;
      } else if (categoryFilter === "te_point") {
        matchesCategory = f.category === "te_point";
      } else if (categoryFilter === "mechanical") {
        matchesCategory = f.category !== "te_point";
      }

      const matchesStylesheet =
        stylesheetFilter === "all" ||
        (stylesheetFilter === "in_stylesheet" && f.in_stylesheet === true) ||
        (stylesheetFilter === "other" && f.in_stylesheet !== true);

      const matchesRule =
        !selectedRuleFilter ||
        f.rule_label === selectedRuleFilter ||
        f.rule_id === selectedRuleFilter ||
        (f.ce_rule_no !== undefined && f.ce_rule_no !== null && `R${f.ce_rule_no}` === selectedRuleFilter);

      return matchesSearch && matchesCategory && matchesStylesheet && matchesRule;
    });
  }, [findings, searchTerm, categoryFilter, stylesheetFilter, selectedRuleFilter, appliedKeys]);

  // Findings that can be batch-fixed automatically:
  // Must NOT be Rule 125 Red Flags (which require author query), must have a replacement or suggestion,
  // and replacement must be different from current surface text.
  // Suggest-only findings (replacement null, suggestion set) are never batch auto-fixed.
  const autoFixableFindings = useMemo(() => {
    return filteredFindings.filter((f: any) => {
      const rep = (f.replacement || "").trim();
      return !isRedFlag(f) && isAutoFix(f) && Boolean(rep) && rep !== f.surface.trim();
    });
  }, [filteredFindings]);

  // Keep selectedOccurrenceIndex within bounds as items are resolved
  useEffect(() => {
    if (filteredFindings.length > 0 && selectedOccurrenceIndex >= filteredFindings.length) {
      setSelectedOccurrenceIndex(Math.max(0, filteredFindings.length - 1));
    }
  }, [filteredFindings.length, selectedOccurrenceIndex]);

  const activeOccurrence = filteredFindings[selectedOccurrenceIndex] || null;

  // Occurrences passed to WYSIWYG editor
  // If in Clean View mode, suppress all highlight marks to show clean preview
  const editorOccurrences = useMemo(() => {
    if (displayMode === "clean") {
      return [];
    }
    return filteredFindings.map(
      (f: any) =>
        ({
          para_index: f.para_index,
          match_start: f.match_start,
          match_end: f.match_end ?? f.match_start + f.surface.length,
          surface: f.surface,
          category: f.category,
          in_stylesheet: f.in_stylesheet,
        }) as Occurrence,
    );
  }, [filteredFindings, displayMode]);

  // Send navigation command to OnlyOffice when occurrence is selected
  useEffect(() => {
    if (activeOccurrence && viewMode === "onlyoffice" && onlyofficeRef.current?.connector) {
      const { surface } = activeOccurrence;
      if (surface) {
        try {
          onlyofficeRef.current.connector.executeMethod("SearchAndReplace", [
            {
              searchString: surface,
              replaceString: "",
              matchCase: true,
              findNext: true,
            },
          ]);
        } catch (e) {
          console.error("Failed to navigate in OnlyOffice:", e);
        }
      }
    }
  }, [activeOccurrence, viewMode]);

  // When technical apply completes, update editorFileId
  useEffect(() => {
    if (technicalApply.result?.new_file_id) {
      setEditorFileId(technicalApply.result.new_file_id);
    }
  }, [technicalApply.result?.new_file_id]);

  // Clean cache on unmount
  useEffect(() => {
    return () => {
      queryClient.removeQueries({ queryKey: ["technical-review"] });
    };
  }, [queryClient]);

  function handleBatchFixRule(ruleId: string, rep: string) {
    const newActions = { ...actionTypes };
    const newReplacements = { ...customReplacements };
    let count = 0;
    findings
      .filter((f: any) => f.rule_id === ruleId)
      .forEach((f: any) => {
        const key = `${f.para_index}-${f.match_start}-${f.surface}`;
        const value = rep || f.replacement || f.suggestion;
        if (!value || value === f.surface) return; // never a no-op "fix"
        newActions[key] = "fix";
        newReplacements[key] = value;
        count++;
      });
    setActionTypes(newActions);
    setCustomReplacements(newReplacements);
    toast.success(`Updated ${count} occurrence${count !== 1 ? "s" : ""} to "${rep}"`);
  }

  const handleReplaceInEditor = useCallback(
    (occ: any, rep: string, asTrackChanges: boolean, highlightOnly?: boolean) => {
      if (!editorRef.current?.replaceOccurrence || !occ) return;
      const key = `${occ.para_index}-${occ.match_start}-${occ.surface}`;
      if (appliedKeys.has(key)) return; // Already applied — prevent duplicate replacement!

      // "Delete" (an empty option or the Delete chip) removes the text; a format option
      // (p value italic/roman, bold part label) also changes that mark on the new text.
      const deleteText = isDeleteReplacement(rep) || (!highlightOnly && rep === "" && isDeleteFix(occ));
      const text = isDeleteReplacement(rep) ? "" : rep;
      let applied: { changeId: string; tracked: boolean } | null = null;
      const ok = editorRef.current.replaceOccurrence(occ, text, {
        asTrackChanges,
        highlightOnly,
        deleteText,
        format: highlightOnly ? null : occ.replacement_format ?? null,
        onApplied: (c: { changeId: string; tracked: boolean }) => {
          applied = c;
        },
      });
      if (ok && applied && !highlightOnly) {
        const change = applied as { changeId: string; tracked: boolean };
        const entry: AppliedChangeEntry = {
          key,
          changeId: change.changeId,
          tracked: change.tracked,
          original: occ.surface,
          replacement: text,
          para_index: occ.para_index,
          match_start: occ.match_start,
          ruleNo: occ.ce_rule_no ?? null,
          ruleLabel: occ.ce_rule_name || occ.rule_label,
          fingerprint: occ.fingerprint,
          at: Date.now(),
        };
        setAppliedChanges((prev) => [entry, ...prev.filter((e) => e.key !== key)]);
        if (editorFileId && occ.fingerprint) {
          recordTeDecisions(editorFileId, [
            { fingerprint: occ.fingerprint, action: "applied", rule_id: occ.rule_id, surface: occ.surface, change_id: change.changeId },
          ]).catch(() => undefined);
        }
      }
      if (ok) {
        // 1. Mark as applied so it is removed from active findings and cannot be replaced twice
        setAppliedKeys((prev) => new Set([...prev, key]));

        // 2. Remove from checkedIds so ready-to-apply count reduces immediately
        setCheckedIds((prev) => {
          const next = { ...prev };
          delete next[key];
          return next;
        });

        if (!highlightOnly && (rep || deleteText)) {
          setCustomReplacements((prev) => ({ ...prev, [key]: rep || DELETE_REPLACEMENT }));
        }
        if (asTrackChanges) {
          setActionTypes((prev) => ({ ...prev, [key]: "fix" }));
        } else if (highlightOnly) {
          setActionTypes((prev) => ({ ...prev, [key]: "highlight" }));
        }
      }
    },
    [appliedKeys, editorFileId]
  );

  // Quick 1-click Fix for a finding
  const handleQuickFixFinding = useCallback(
    (finding: any) => {
      if (!finding) return;
      const key = `${finding.para_index}-${finding.match_start}-${finding.surface}`;
      const rep =
        customReplacements[key] || finding.replacement || finding.suggestion || (isDeleteFix(finding) ? DELETE_REPLACEMENT : "");
      if (!rep) {
        toast.error("No house style replacement specified for this finding.");
        return;
      }
      handleReplaceInEditor(finding, rep, true, false);
      toast.success(isDeleteReplacement(rep) ? `Deleted "${finding.surface}"` : `Applied house style fix: "${rep}"`);
    },
    [customReplacements, handleReplaceInEditor]
  );

  // Mark occurrence for manual review (highlight only) from sidebar card
  const handleHighlightFinding = useCallback(
    (finding: any) => {
      if (!finding) return;
      handleReplaceInEditor(finding, "", false, true);
      toast.info(`Marked "${finding.surface}" for manual review`);
    },
    [handleReplaceInEditor]
  );

  // Ignore / dismiss finding from sidebar card
  const handleIgnoreFinding = useCallback(
    (finding: any) => {
      if (!finding) return;
      const key = `${finding.para_index}-${finding.match_start}-${finding.surface}`;
      setAppliedKeys((prev) => new Set([...prev, key]));
      if (editorFileId && finding.fingerprint) {
        recordTeDecisions(editorFileId, [
          { fingerprint: finding.fingerprint, action: "ignored", rule_id: finding.rule_id, surface: finding.surface },
        ]).catch(() => toast.error("Could not save the Ignore on the server; it lasts until reload."));
      }
      toast.info(`Ignored finding "${finding.surface}"`);
    },
    [editorFileId],
  );

  // Delete the finding's text (replace with nothing)
  const handleDeleteFinding = useCallback(
    (finding: any) => {
      if (!finding) return;
      handleReplaceInEditor(finding, DELETE_REPLACEMENT, true, false);
      toast.success(`Deleted "${finding.surface}"`);
    },
    [handleReplaceInEditor],
  );

  // Locate: scroll the manuscript to the finding (re-select to re-trigger the scroll)
  const handleLocateFinding = useCallback((idx: number) => {
    setSelectedOccurrenceIndex(-1);
    requestAnimationFrame(() => setSelectedOccurrenceIndex(idx));
  }, []);

  // Re-check paragraphs on the CURRENT editor text (unsaved edits and undos included)
  const recheckParagraphs = useCallback(
    async (paraIdxs: number[]) => {
      if (!editorFileId || !editorRef.current?.getParagraphs || paraIdxs.length === 0) return;
      const paragraphs = editorRef.current.getParagraphs(paraIdxs);
      if (!paragraphs.length) return;
      setIsRechecking(true);
      try {
        const res = await recheckTeParagraphs(editorFileId, paragraphs, selectedStylesheetId ?? undefined);
        const byPara: Record<number, any[]> = {};
        for (const i of res.para_indexes) byPara[i] = [];
        for (const f of res.findings) (byPara[f.para_index] ||= []).push(f);
        setRecheckedByPara((prev) => ({ ...prev, ...byPara }));
        // keys of the re-checked paragraphs are fresh: clear their applied state
        setAppliedKeys((prev) => {
          const next = new Set(prev);
          for (const k of prev) if (res.para_indexes.includes(Number(k.split("-")[0]))) next.delete(k);
          return next;
        });
      } catch (err) {
        toast.error(`Re-check failed: ${getApiErrorMessage(err)}`);
      } finally {
        setIsRechecking(false);
      }
    },
    [editorFileId, selectedStylesheetId],
  );

  const handleRecheckSelection = useCallback(() => {
    const idxs: number[] = editorRef.current?.getSelectionParagraphs?.() ?? [];
    if (!idxs.length) {
      toast.info("Place the cursor in a paragraph (or select several) to re-check it.");
      return;
    }
    recheckParagraphs(idxs).then(() => toast.success(`Re-checked ${idxs.length} paragraph${idxs.length > 1 ? "s" : ""}`));
  }, [recheckParagraphs]);

  // A fix that is no longer in the document (Ctrl+Z, Undo button, rejected tracked change,
  // Revert) is taken back: its finding returns, editable, checked on the current text.
  const appliedChangesRef = useRef<AppliedChangeEntry[]>([]);
  appliedChangesRef.current = appliedChanges;
  const undoCheckTimer = useRef<number | null>(null);
  const autoRecheckTimer = useRef<number | null>(null);
  const handleEditorContentChange = useCallback(() => {
    if (undoCheckTimer.current) window.clearTimeout(undoCheckTimer.current);
    undoCheckTimer.current = window.setTimeout(() => {
      const ed = editorRef.current;
      if (!ed?.hasChange) return;
      const gone = appliedChangesRef.current.filter((e) => {
        if (e.tracked) return !ed.hasChange(e.changeId);
        const para = ed.getParagraphs?.([e.para_index])?.[0]?.text ?? "";
        return para.includes(e.original) && (e.replacement === "" ? true : !para.includes(e.replacement));
      });
      if (!gone.length) return;
      setAppliedChanges((prev) => prev.filter((e) => !gone.some((g) => g.key === e.key && g.changeId === e.changeId)));
      setAppliedKeys((prev) => {
        const next = new Set(prev);
        for (const g of gone) next.delete(g.key);
        return next;
      });
      const fps = gone.map((g) => g.fingerprint).filter(Boolean) as string[];
      if (editorFileId && fps.length) removeTeDecisions(editorFileId, fps).catch(() => undefined);
      recheckParagraphs(Array.from(new Set(gone.map((g) => g.para_index))));
    }, 350);
    // Manual typing in a paragraph that has findings: re-check it after a short pause
    if (autoRecheckTimer.current) window.clearTimeout(autoRecheckTimer.current);
    autoRecheckTimer.current = window.setTimeout(() => {
      const idxs: number[] = editorRef.current?.getSelectionParagraphs?.() ?? [];
      const withFindings = idxs.filter((i) => findings.some((f: any) => f.para_index === i));
      if (withFindings.length) recheckParagraphs(withFindings);
    }, 1500);
  }, [editorFileId, recheckParagraphs, findings]);

  // Revert one fix only (later edits stay), or every fix of a rule
  const handleRevertApplied = useCallback((entry: AppliedChangeEntry) => {
    const ed = editorRef.current;
    if (!ed) return;
    let ok = false;
    if (entry.tracked) {
      ok = ed.rejectChange?.(entry.changeId) ?? false;
    } else {
      ok = ed.replaceOccurrence(
        { surface: entry.replacement, para_index: entry.para_index, match_start: entry.match_start } as any,
        entry.original,
        { asTrackChanges: false },
      );
    }
    if (!ok) toast.error("This fix is no longer in the document (already undone or edited).");
    else toast.info(`Reverted: "${entry.replacement || "(deleted)"}" → "${entry.original}"`);
  }, []);

  const handleRevertRule = useCallback(
    (ruleNo: number) => {
      const list = appliedChangesRef.current.filter((e) => e.ruleNo === ruleNo);
      list.forEach((e) => handleRevertApplied(e));
      toast.info(`Reverted ${list.length} fix${list.length === 1 ? "" : "es"} of R${ruleNo}`);
    },
    [handleRevertApplied],
  );

  const handleLocateApplied = useCallback((entry: AppliedChangeEntry) => {
    const ed = editorRef.current?.editor;
    if (!ed) return;
    let target: number | null = null;
    ed.state.doc.descendants((node: any, pos: number) => {
      if (target !== null) return false;
      if (node.isText && node.marks?.some((m: any) => m.attrs?.changeId === entry.changeId)) {
        target = pos;
        return false;
      }
      return true;
    });
    if (target === null) {
      toast.info("Fix not found in the document (undone or edited).");
      return;
    }
    try {
      const dom = ed.view.domAtPos(target);
      const el = (dom.node.nodeType === 3 ? dom.node.parentElement : dom.node) as HTMLElement | null;
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
    } catch {
      /* ignore */
    }
  }, []);

  // Close inline suggestion popover: clear state + input
  const closeInlinePopover = useCallback(() => {
    setInlinePopover(null);
    setInlineInput("");
  }, []);

  // Open inline suggestion popover anchored to occurrence in WYSIWYG editor
  const openInlinePopoverForIndex = useCallback(
    (idx: number) => {
      setSelectedOccurrenceIndex(idx);
      const target = filteredFindings[idx];
      if (!target) return;

      requestAnimationFrame(() => {
        const dom = (editorRef.current?.editor as any)?.view?.dom as HTMLElement | undefined;
        const el = dom?.querySelector<HTMLElement>(`[data-occ-index="${idx}"]`);
        if (!el) return;
        const r = el.getBoundingClientRect();
        setInlinePopover({
          index: idx,
          findingKey: `${target.para_index}-${target.match_start}-${target.surface}`,
          originalText: target.surface,
          anchor: { top: r.top, left: r.left, width: r.width, height: r.height },
        });
        const initial =
          customReplacements[`${target.para_index}-${target.match_start}-${target.surface}`] ||
          target.replacement ||
          target.suggestion ||
          target.surface;
        setInlineInput(initial);
      });
    },
    [filteredFindings, customReplacements]
  );

  // Bi-directional click: when user clicks an occurrence on the WysiwygEditor canvas,
  // select the matching inspector occurrence and open the inline suggestion popover.
  const handleOccurrenceClick = useCallback(
    (idx: number) => {
      setSelectedOccurrenceIndex(idx);
      setRightSidebarTab("inspector");
      setRightSidebarCollapsed(false);
      openInlinePopoverForIndex(idx);
    },
    [openInlinePopoverForIndex]
  );

  // Apply replacement text via inline popover with Track Changes
  const applyInlineReplace = useCallback(
    (rawText: string) => {
      if (!inlinePopover) return;
      const target =
        filteredFindings[inlinePopover.index] &&
        `${filteredFindings[inlinePopover.index].para_index}-${filteredFindings[inlinePopover.index].match_start}-${filteredFindings[inlinePopover.index].surface}` ===
          inlinePopover.findingKey
          ? filteredFindings[inlinePopover.index]
          : filteredFindings.find(
              (f: any) =>
                `${f.para_index}-${f.match_start}-${f.surface}` === inlinePopover.findingKey
            );
      if (!target) {
        closeInlinePopover();
        return;
      }
      const newText = rawText;
      if (!newText || newText === target.surface) {
        closeInlinePopover();
        return;
      }

      handleReplaceInEditor(target, newText, true, false);
      toast.success(`Replaced "${target.surface}" with "${newText}"`);
      closeInlinePopover();
    },
    [inlinePopover, filteredFindings, handleReplaceInEditor, closeInlinePopover]
  );

  // Mark occurrence for manual review via inline popover (highlight only)
  const applyInlineHighlight = useCallback(() => {
    if (!inlinePopover) return;
    const target =
      filteredFindings[inlinePopover.index] &&
      `${filteredFindings[inlinePopover.index].para_index}-${filteredFindings[inlinePopover.index].match_start}-${filteredFindings[inlinePopover.index].surface}` ===
        inlinePopover.findingKey
        ? filteredFindings[inlinePopover.index]
        : filteredFindings.find(
            (f: any) =>
              `${f.para_index}-${f.match_start}-${f.surface}` === inlinePopover.findingKey
          );
      if (!target) {
        closeInlinePopover();
        return;
      }
      handleReplaceInEditor(target, "", false, true);
      toast.success(`Marked "${target.surface}" for manual review`);
      closeInlinePopover();
    },
    [inlinePopover, filteredFindings, handleReplaceInEditor, closeInlinePopover]
  );

  // Esc closes popover; click outside the popover also closes.
  useEffect(() => {
    if (!inlinePopover) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        closeInlinePopover();
      }
    };
    const onPointerDown = (e: MouseEvent) => {
      const el = inlinePopoverRef.current;
      if (el && !el.contains(e.target as Node)) {
        closeInlinePopover();
      }
    };
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("mousedown", onPointerDown, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("mousedown", onPointerDown, true);
    };
  }, [inlinePopover, closeInlinePopover]);

  // Batch Auto-Fix All Routine House Style Occurrences
  const handleBatchAutoFix = useCallback(() => {
    if (!editorRef.current?.replaceOccurrence) {
      toast.error("Manuscript editor is not ready for batch auto-fix.");
      return;
    }
    if (autoFixableFindings.length === 0) {
      toast.info("No routine auto-fixable occurrences found in current filter.");
      return;
    }

    let appliedCount = 0;
    const newlyAppliedKeys = new Set(appliedKeys);
    const newChecked = { ...checkedIds };
    const newActions = { ...actionTypes };
    const newCustoms = { ...customReplacements };

    autoFixableFindings.forEach((f: any) => {
      const key = `${f.para_index}-${f.match_start}-${f.surface}`;
      if (newlyAppliedKeys.has(key)) return;

      const replacement = customReplacements[key] || f.replacement || f.suggestion;
      if (!replacement) return;

      const ok = editorRef.current.replaceOccurrence(f, replacement, {
        asTrackChanges: true,
        highlightOnly: false,
      });

      if (ok) {
        newlyAppliedKeys.add(key);
        delete newChecked[key];
        newActions[key] = "fix";
        newCustoms[key] = replacement;
        appliedCount++;
      }
    });

    setAppliedKeys(newlyAppliedKeys);
    setCheckedIds(newChecked);
    setActionTypes(newActions);
    setCustomReplacements(newCustoms);

    if (appliedCount > 0) {
      toast.success(
        `Batch auto-fixed ${appliedCount} house style occurrence${appliedCount !== 1 ? "s" : ""}!`
      );
    } else {
      toast.info("No occurrences were replaced.");
    }
  }, [autoFixableFindings, appliedKeys, checkedIds, actionTypes, customReplacements]);

  // Save changes directly to DOCX file
  const handleSaveToDocx = useCallback(async () => {
    if (editorRef.current?.save) {
      try {
        await editorRef.current.save();
        toast.success("Document saved successfully to DOCX!");
      } catch (err) {
        toast.error("Failed to save document.");
      }
    } else if (editorRef.current?.getHTML) {
      try {
        const html = editorRef.current.getHTML();
        const res = await editorSave.save(html);
        if (res && res.file_id && res.file_id !== editorFileId) {
          setEditorFileId(res.file_id);
          navigate(technicalPath(res.file_id));
        }
        toast.success("Document saved successfully to DOCX!");
      } catch (err) {
        toast.error("Failed to save document.");
      }
    }
  }, [editorSave, editorFileId, navigate, technicalPath]);

  // Scenario 1: Reload updated stylesheet rules without full document re-parse
  const handleReloadRules = useCallback(async () => {
    if (!editorFileId) return;
    setIsReloadingRules(true);
    try {
      if (normalizedProjectId) {
        await queryClient.invalidateQueries({ queryKey: ["stylesheets", normalizedProjectId] });
      }
      const updated = await getTechnicalReview(editorFileId, selectedStylesheetId, { reload_rules: true });
      queryClient.setQueryData(["technical-review", editorFileId, selectedStylesheetId ?? null], updated);
      toast.success("Stylesheet rules reloaded successfully!");
    } catch (err) {
      console.error("Failed to reload stylesheet rules:", err);
      toast.error("Failed to reload stylesheet rules.");
    } finally {
      setIsReloadingRules(false);
    }
  }, [editorFileId, selectedStylesheetId, normalizedProjectId, queryClient]);

  // Scenario 2: Re-scan chapter manuscript from physical DOCX against stylesheet
  const handleRescanChapter = useCallback(async () => {
    if (!editorFileId) return;
    setIsRescanning(true);
    try {
      const fresh = await getTechnicalReview(editorFileId, selectedStylesheetId, { rescan: true });
      queryClient.setQueryData(["technical-review", editorFileId, selectedStylesheetId ?? null], fresh);
      setCheckedIds({});
      // Refresh the editor's XHTML view as well so any saved edits are synced
      await xhtmlQuery.refetch();
      toast.success("Chapter re-scanned successfully with latest manuscript edits!");
    } catch (err) {
      console.error("Failed to re-scan chapter:", err);
      toast.error("Failed to re-scan chapter.");
    } finally {
      setIsRescanning(false);
    }
  }, [editorFileId, selectedStylesheetId, queryClient, xhtmlQuery]);

  function handleApplySelected() {
    const selectedList: any[] = [];
    const highlightList: any[] = [];

    filteredFindings.forEach((f: any) => {
      const key = `${f.para_index}-${f.match_start}-${f.surface}`;
      if (checkedIds[key]) {
        const payloadItem = {
          para_index: f.para_index,
          match_start: f.match_start,
          surface: f.surface,
          replacement: customReplacements[key] || f.replacement || f.suggestion || "",
          source: f.source || "body",
          region: f.region || "body",
          rule_id: f.rule_id,
        };

        const shouldFix = actionTypes[key] === "fix";
        if (shouldFix && payloadItem.replacement) {
          selectedList.push(payloadItem);
        } else {
          highlightList.push(payloadItem);
        }
      }
    });

    if (selectedList.length === 0 && highlightList.length === 0) {
      setApplyWarning("Please select at least one occurrence to apply changes.");
      return;
    }

    setApplyWarning(null);
    setPendingApplyLists({ selectedList, highlightList });
    setConfirmApply(true);
  }

  async function handleConfirmApply() {
    if (!pendingApplyLists) return;
    try {
      const res = await technicalApply.apply(
        null,
        pendingApplyLists.selectedList,
        pendingApplyLists.highlightList,
      );
      setConfirmApply(false);

      const batchAppliedKeys = new Set(
        [...pendingApplyLists.selectedList, ...pendingApplyLists.highlightList].map(
          (item: any) => `${item.para_index}-${item.match_start}-${item.surface}`,
        ),
      );
      setCheckedIds((prev) => {
        const next = { ...prev };
        batchAppliedKeys.forEach((k) => delete next[k]);
        return next;
      });
      setActionTypes((prev) => {
        const next = { ...prev };
        batchAppliedKeys.forEach((k) => delete next[k]);
        return next;
      });
      setCustomReplacements((prev) => {
        const next = { ...prev };
        batchAppliedKeys.forEach((k) => delete next[k]);
        return next;
      });
      setAppliedKeys((prev) => new Set([...prev, ...batchAppliedKeys]));

      setPendingApplyLists(null);

      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["technical-review", editorFileId] }),
        queryClient.invalidateQueries({ queryKey: ["file-xhtml", editorFileId] }),
      ]);

      if (res && res.new_file_id && res.new_file_id !== editorFileId) {
        setEditorFileId(res.new_file_id);
        navigate(technicalPath(res.new_file_id));
      }
    } catch (e) {
      console.error(e);
    }
  }

  // Keyboard navigation shortcuts
  useEffect(() => {
    if (activeTab !== "reviewer") return;
    const handleKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (target?.isContentEditable || target?.closest?.(".ProseMirror")) return; // typing in the manuscript
      if (e.key === "ArrowDown" || e.key === "j") {
        e.preventDefault();
        setSelectedOccurrenceIndex((i) => Math.min(filteredFindings.length - 1, i + 1));
      } else if (e.key === "ArrowUp" || e.key === "k") {
        e.preventDefault();
        setSelectedOccurrenceIndex((i) => Math.max(0, i - 1));
      } else if (e.key === " ") {
        e.preventDefault();
        const f = filteredFindings[selectedOccurrenceIndex];
        if (f) {
          const key = `${f.para_index}-${f.match_start}-${f.surface}`;
          setCheckedIds((prev) => ({ ...prev, [key]: !prev[key] }));
        }
      }
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [activeTab, filteredFindings, selectedOccurrenceIndex]);

  // Route error states
  if (normalizedProjectId === null || (normalizedChapterId === null && !journal) || normalizedFileId === null) {
    return (
      <main className="min-h-screen bg-slate-50 p-6 flex items-center justify-center">
        <div className="bg-white rounded-xl shadow-card p-10 max-w-md w-full text-center space-y-4 border border-slate-200">
          <EmptyState
            title="Invalid technical review route"
            description="The selected project, chapter, or file identifier is not valid."
          />
          <Link to={uiPaths.projects}>
            <Button variant="primary">Back to Projects</Button>
          </Link>
        </div>
      </main>
    );
  }

  if (technicalReviewQuery.isPending) {
    return (
      <main className="min-h-screen bg-slate-50 p-6">
        <div className="max-w-6xl mx-auto space-y-6">
          <div className="h-14 bg-slate-200 animate-pulse rounded-lg" aria-hidden="true" />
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
        </div>
      </main>
    );
  }

  if (technicalReviewQuery.isError) {
    return (
      <main className="min-h-screen bg-slate-50 p-6 flex items-center justify-center">
        <div className="bg-white rounded-xl shadow-card p-10 max-w-md w-full text-center space-y-4 border border-slate-200">
          <EmptyState
            title="Technical review unavailable"
            description={getApiErrorMessage(
              technicalReviewQuery.error,
              "The frontend shell could not load the technical review contract.",
            )}
          />
          <div className="flex items-center justify-center gap-3">
            <Button variant="primary" onClick={() => void technicalReviewQuery.refetch()}>
              Try Again
            </Button>
            <Link to={backHref}>
              <Button variant="secondary">{backLabel}</Button>
            </Link>
          </div>
        </div>
      </main>
    );
  }

  if (!technicalReviewQuery.data) {
    return (
      <main className="min-h-screen bg-slate-50 p-6 flex items-center justify-center">
        <div className="bg-white rounded-xl shadow-card p-10 max-w-md w-full text-center space-y-4 border border-slate-200">
          <EmptyState
            title="Technical review unavailable"
            description="The technical review contract returned no data."
          />
          <Link to={backHref}>
            <Button variant="primary">{backLabel}</Button>
          </Link>
        </div>
      </main>
    );
  }

  const file = technicalReviewQuery.data.file;
  const activeStylesheet = technicalReviewQuery.data.active_stylesheet ?? null;
  const activeStylesheetName =
    stylesheetsQuery.data?.stylesheets.find((s) => s.id === selectedStylesheetId)?.name ||
    activeStylesheet?.name ||
    null;

  const activeKey = activeOccurrence
    ? `${activeOccurrence.para_index}-${activeOccurrence.match_start}-${activeOccurrence.surface}`
    : "";

  // Count exactly what "Apply" will post (the checked findings in the current filter)
  const selectedCount = filteredFindings.filter(
    (f: any) => checkedIds[`${f.para_index}-${f.match_start}-${f.surface}`],
  ).length;
  const isTrackChangesActive = displayMode === "diff" || trackChangesEnabled;

  return (
    <ReviewStageProvider stage="te">
    <div className="h-screen w-full flex bg-slate-50 overflow-hidden font-sans">
      {/* Left column: header + manuscript. The tools dock (Findings / Inspector / Queries / Rules)
          runs full height on the right so its tabs sit at the very top of the page. */}
      <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
      {/* Top Header */}
      <TechnicalReviewHeader
        filename={file.filename}
        chapterTitle={journal ? `Journal article #${journal.articleId}` : `Chapter #${normalizedChapterId}`}
        activeStylesheetName={activeStylesheetName}
        compliantHidden={(technicalReviewQuery.data as any)?.stats?.compliant_hidden ?? 0}
        stylesheetSource={(technicalReviewQuery.data as any)?.stylesheet_source ?? null}
        activeTab={activeTab}
        reviewedCount={appliedKeys.size}
        totalFindings={findings.length}
        onTabChange={(tab) => {
          if (tab === "reviewer") {
            const hasStylesheet = !!(activeStylesheet || selectedStylesheetId);
            if (!hasStylesheet) {
              setShowNoStylesheetWarning(true);
              return;
            }
            setShowNoStylesheetWarning(false);
          }
          setActiveTab(tab);
        }}
        isFullscreen={isFullscreen}
        onToggleFullscreen={() => setIsFullscreen(!isFullscreen)}
        onBack={() => navigate(backHref)}
        displayMode={displayMode}
        onDisplayModeChange={setDisplayMode}
        batchFixCount={autoFixableFindings.length}
        onBatchFix={handleBatchAutoFix}
        canSave={true}
        onSave={handleSaveToDocx}
        isSaving={editorSave.isPending}
        onReloadRules={handleReloadRules}
        isReloadingRules={isReloadingRules}
        onRescanChapter={handleRescanChapter}
        isRescanning={isRescanning}
        onToggleRightSidebar={() => setRightSidebarCollapsed(!rightSidebarCollapsed)}
        rightSidebarCollapsed={rightSidebarCollapsed}
      />

      {/* No Stylesheet Alert Banner */}
      {showNoStylesheetWarning && (
        <div className="mx-4 mt-2 p-3.5 bg-amber-50 border border-amber-300 rounded-lg flex items-start gap-3 shrink-0">
          <AlertTriangle className="w-5 h-5 text-amber-600 mt-0.5 shrink-0" />
          <div className="flex-1">
            <p className="text-xs font-bold text-amber-900">Active Stylesheet Required</p>
            <p className="text-xs text-amber-800 mt-0.5">
              {journal
                ? "This journal has no IA rules selected yet. Choose them in"
                : "This project does not have an active editorial stylesheet. Please configure one in"}{" "}
              <Link
                to={journal ? journal.iaRulesHref : `/projects/${normalizedProjectId}/stylesheets`}
                className="underline font-bold hover:text-amber-950"
              >
                {journal ? "Journal settings → IA rules" : "Project Stylesheets"}
              </Link>{" "}
              before reviewing stylesheet rule occurrences.
            </p>
          </div>
          <button
            onClick={() => setShowNoStylesheetWarning(false)}
            className="text-amber-600 hover:text-amber-800 p-0.5"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Apply Status/Error Banner */}
      {technicalApply.statusMessage && (
        <div
          className={`mx-4 mt-2 px-4 py-2.5 rounded-lg text-xs font-semibold border flex items-center justify-between shrink-0 ${
            technicalApply.isPending
              ? "bg-blue-50 border-blue-200 text-blue-800"
              : "bg-emerald-50 border-emerald-200 text-emerald-800"
          }`}
        >
          <span>{technicalApply.statusMessage}</span>
          <button
            onClick={technicalApply.clearMessages}
            className="text-slate-400 hover:text-slate-700"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
      {technicalApply.errorMessage && (
        <div className="mx-4 mt-2 px-4 py-2.5 rounded-lg text-xs font-semibold border bg-rose-50 border-rose-200 text-rose-800 flex items-center justify-between shrink-0">
          <span>{technicalApply.errorMessage}</span>
          <button
            onClick={technicalApply.clearMessages}
            className="text-rose-400 hover:text-rose-700"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Apply Result Card */}
      {technicalApply.result && (
        <div className="mx-4 mt-2 bg-white rounded-lg border border-emerald-200 p-3 flex items-center justify-between gap-3 shadow-xs shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-md bg-emerald-100 text-emerald-700 flex items-center justify-center shrink-0">
              <CheckCircle className="w-4 h-4" />
            </div>
            <div className="text-xs">
              <span className="font-bold text-slate-900">Modifications Applied: </span>
              <span className="text-slate-600">
                Created version{" "}
                <span className="font-mono font-bold text-slate-800">
                  {technicalApply.result.new_file.filename}
                </span>{" "}
                (File #{technicalApply.result.new_file_id})
              </span>
            </div>
          </div>
          <Button variant="ghost" size="sm" onClick={technicalApply.clearMessages}>
            Dismiss
          </Button>
        </div>
      )}

      {/* Main Tab Content */}
      <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
        {activeTab === "dashboard" ? (
          <OverviewDashboardTab
            findings={findings}
            rawScanData={technicalReviewQuery.data?.raw_scan}
            spellingVariants={(technicalReviewQuery.data?.spelling_summary as any)?.variants || []}
            editorFileId={editorFileId}
            onOpenVersion={(versionId) => {
              setEditorFileId(versionId);
              navigate(technicalPath(versionId, "?tab=dashboard"));
            }}
          />
        ) : (
          /* Reviewer Workspace: 2-column layout (Expanded Left/Center Editor + Consolidated Right Dock) */
          <div className="flex-1 min-h-0 flex overflow-hidden">
            {/* Left/Center: Manuscript Document Canvas (Takes Full Space) */}
            <main className="flex-1 flex flex-col min-w-0 bg-slate-100 overflow-hidden relative">
              {/* Document Sub-Toolbar ("Manuscript Canvas" + finding stepper): hidden on request */}
              <div className={`h-11 bg-white border-b border-slate-200 px-3 items-center justify-between shrink-0 ${SHOW_CANVAS_TOOLBAR ? "flex" : "hidden"}`}>
                <div className="flex items-center gap-2">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                    <span className="w-2.5 h-2.5 rounded-full bg-emerald-500" />
                    <span>Manuscript Canvas</span>
                    {displayMode === "diff" && (
                      <span className="px-1.5 py-0.2 rounded bg-indigo-50 text-indigo-700 border border-indigo-200 text-[10px] font-bold">
                        Track Changes (Diff)
                      </span>
                    )}
                    {displayMode === "clean" && (
                      <span className="px-1.5 py-0.2 rounded bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-bold">
                        Clean View
                      </span>
                    )}
                  </div>
                </div>

                {/* Occurrence Quick Stepper in Center Toolbar */}
                <div className="flex items-center gap-2">
                  {filteredFindings.length > 0 && (
                    <div className="flex items-center gap-1 bg-slate-50 border border-slate-200 px-2 py-1 rounded-md text-xs">
                      <button
                        onClick={() => {
                          const newIdx = Math.max(0, selectedOccurrenceIndex - 1);
                          setSelectedOccurrenceIndex(newIdx);
                        }}
                        disabled={selectedOccurrenceIndex === 0}
                        className="p-0.5 hover:bg-slate-200 rounded disabled:opacity-30 text-slate-600 transition-colors cursor-pointer"
                        title="Previous finding"
                      >
                        <ChevronLeft className="w-3.5 h-3.5" />
                      </button>
                      <span className="font-mono font-bold text-slate-700 text-[11px] px-1">
                        {selectedOccurrenceIndex + 1} / {filteredFindings.length}
                      </span>
                      <button
                        onClick={() => {
                          const newIdx = Math.min(filteredFindings.length - 1, selectedOccurrenceIndex + 1);
                          setSelectedOccurrenceIndex(newIdx);
                        }}
                        disabled={selectedOccurrenceIndex >= filteredFindings.length - 1}
                        className="p-0.5 hover:bg-slate-200 rounded disabled:opacity-30 text-slate-600 transition-colors cursor-pointer"
                        title="Next finding"
                      >
                        <ChevronRight className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  )}

                  <div className="h-4 w-px bg-slate-200" />

                  <button
                    onClick={() => setRightSidebarCollapsed(!rightSidebarCollapsed)}
                    className="p-1.5 rounded-md hover:bg-slate-100 text-slate-500 hover:text-slate-800 transition-colors cursor-pointer"
                    title={rightSidebarCollapsed ? "Expand Tools Dock" : "Collapse Tools Dock"}
                  >
                    {rightSidebarCollapsed ? (
                      <PanelRightOpen className="w-4 h-4 text-indigo-600" />
                    ) : (
                      <PanelRightClose className="w-4 h-4" />
                    )}
                  </button>
                </div>
              </div>

              {/* Document Editor Area */}
              <div className="flex-1 relative min-h-0 overflow-hidden technical-review-canvas">
                <style>{`
                  /* Hide paragraph style markup badges in Technical Review canvas */
                  .technical-review-canvas .ProseMirror p::after,
                  .technical-review-canvas .ProseMirror h1::after,
                  .technical-review-canvas .ProseMirror h2::after,
                  .technical-review-canvas .ProseMirror h3::after,
                  .technical-review-canvas .ProseMirror h4::after,
                  .technical-review-canvas .ProseMirror h5::after,
                  .technical-review-canvas .ProseMirror h6::after {
                    display: none !important;
                  }
                `}</style>
                {xhtmlQuery.isPending ? (
                  <div className="absolute inset-0 flex flex-col items-center justify-center p-10 text-center space-y-3 bg-slate-100">
                    <RefreshCw className="w-8 h-8 text-blue-600 animate-spin" />
                    <div className="text-sm font-bold text-slate-800">
                      Loading Document Manuscript...
                    </div>
                    <div className="text-xs text-slate-500">
                      Preparing WYSIWYG document layout
                    </div>
                  </div>
                ) : xhtmlQuery.isError ? (
                  <div className="absolute inset-0 flex flex-col items-center justify-center p-10 text-center space-y-3 bg-slate-100">
                    <AlertTriangle className="w-8 h-8 text-rose-500" />
                    <div className="text-sm font-bold text-slate-800">
                      Manuscript View Unavailable
                    </div>
                    <div className="text-xs text-slate-500 max-w-sm">
                      Failed to fetch XHTML document. Verify file conversion status.
                    </div>
                  </div>
                ) : (
                  <WysiwygEditor
                    ref={editorRef}
                    key={`editor-${editorFileId}-${file.version}`}
                    initialContent={xhtmlQuery.data?.content ?? ""}
                    onSave={async (html) => {
                      const res = await editorSave.save(html);
                      if (res && res.file_id && res.file_id !== editorFileId) {
                        setEditorFileId(res.file_id);
                        navigate(technicalPath(res.file_id));
                      }
                    }}
                    isSaving={editorSave.isPending}
                    saveLabel="Save Edits to DOCX"
                    documentTitle={file.filename}
                    height="100%"
                    occurrences={editorOccurrences}
                    selectedOccurrenceIndex={selectedOccurrenceIndex}
                    onOccurrenceClick={handleOccurrenceClick}
                    onSelectionChange={(text) => setSelectedEditorText(text)}
                    onCommentClick={(commentId) => {
                      setRightSidebarTab("queries");
                      setSelectedCommentId(commentId);
                      setRightSidebarCollapsed(false);
                    }}
                    trackChangesEnabled={isTrackChangesActive}
                    onTrackChangesToggle={setTrackChangesEnabled}
                    onContentChange={handleEditorContentChange}
                    currentUser={currentUser}
                    stage="te"
                    fileId={editorFileId?.toString()}
                  />
                )}
              </div>
            </main>

          </div>
        )}
      </div>
      </div>

      {/* Right: Consolidated 4-Tab Right Tools Dock (full height) */}
      {activeTab !== "dashboard" && (
        <UnifiedFindReplaceSidebar
          findings={findings}
          filteredFindings={filteredFindings}
          activeOccurrence={activeOccurrence}
          selectedIndex={selectedOccurrenceIndex}
          onSelectIndex={(idx) => {
            setSelectedOccurrenceIndex(idx);
          }}
          searchTerm={searchTerm}
          onSearchChange={setSearchTerm}
          categoryFilter={categoryFilter}
          onCategoryFilterChange={setCategoryFilter}
          stylesheetFilter={stylesheetFilter}
          onStylesheetFilterChange={(filter) => {
            setStylesheetFilter(filter);
            setSelectedOccurrenceIndex(0);
          }}
          hasActiveStylesheet={Boolean(activeStylesheet || selectedStylesheetId)}
          activeStylesheetName={activeStylesheetName}
          activeStylesheet={activeStylesheet}
          selectedRuleFilter={selectedRuleFilter}
          onSelectedRuleFilterChange={(rule) => {
            setSelectedRuleFilter(rule);
            setSelectedOccurrenceIndex(0);
          }}
          actionType={actionTypes[activeKey] || "fix"}
          onActionTypeChange={(act) =>
            setActionTypes((prev) => ({ ...prev, [activeKey]: act }))
          }
          customReplacement={
            activeKey in customReplacements && customReplacements[activeKey] !== ""
              ? customReplacements[activeKey]
              : (activeOccurrence?.replacement ?? "")
          }
          onCustomReplacementChange={(val) =>
            setCustomReplacements((prev) => ({ ...prev, [activeKey]: val }))
          }
          onReplaceAndNext={(rep, asTrack) => {
            // The applied item leaves the list: the same index now holds the next finding
            // (adding 1 skipped one).
            handleReplaceInEditor(activeOccurrence, rep, asTrack, false);
          }}
          onHighlightAndNext={() => {
            handleReplaceInEditor(activeOccurrence, "", false, true);
          }}
          onSkipNext={() => {
            if (selectedOccurrenceIndex < filteredFindings.length - 1) {
              setSelectedOccurrenceIndex(selectedOccurrenceIndex + 1);
            }
          }}
          onBatchFixRule={handleBatchFixRule}
          onApplySelected={handleApplySelected}
          isApplying={technicalApply.isPending}
          selectedCount={selectedCount}
          applyWarning={applyWarning}
          editorRef={editorRef}
          isCollapsed={rightSidebarCollapsed}
          onToggleCollapse={() => setRightSidebarCollapsed(!rightSidebarCollapsed)}
          comments={comments}
          commentsLoading={commentsLoading}
          newCommentText={newCommentText}
          onNewCommentTextChange={setNewCommentText}
          submittingComment={submittingComment}
          onPostComment={handleCreateComment}
          onToggleResolveComment={handleToggleResolveComment}
          onDeleteComment={handleDeleteComment}
          commentsPanel={<CommentsPanel fileId={editorFileId} editorRef={editorRef} />}
          filterUnresolved={filterUnresolved}
          onToggleFilterUnresolved={() => setFilterUnresolved((v) => !v)}
          selectedEditorText={selectedEditorText}
          selectedCommentId={selectedCommentId}
          onSelectCommentId={(uuid) => {
            setSelectedCommentId(uuid);
            editorRef.current?.scrollToComment?.(uuid);
          }}
          activeTab={rightSidebarTab}
          onActiveTabChange={setRightSidebarTab}
          rules={allRules}
          onQuickFixFinding={handleQuickFixFinding}
          onOpenInlinePopover={openInlinePopoverForIndex}
          onHighlightFinding={handleHighlightFinding}
          onIgnoreFinding={handleIgnoreFinding}
          onLocateFinding={handleLocateFinding}
          onDeleteFinding={handleDeleteFinding}
          onRecheckSelection={handleRecheckSelection}
          isRechecking={isRechecking}
          appliedChanges={appliedChanges}
          onLocateApplied={handleLocateApplied}
          onRevertApplied={handleRevertApplied}
          onRevertRule={handleRevertRule}
          onReloadRules={handleReloadRules}
          isReloadingRules={isReloadingRules}
          onRescanChapter={handleRescanChapter}
          isRescanning={isRescanning}
        />
      )}

      {/* Floating Exit Fullscreen Button */}
      {isFullscreen && (
        <div className="fixed top-3 right-3 z-50">
          <Button
            variant="secondary"
            size="sm"
            leftIcon={<Minimize2 className="w-3.5 h-3.5" />}
            onClick={() => setIsFullscreen(false)}
            className="shadow-lg bg-white"
          >
            Exit Fullscreen
          </Button>
        </div>
      )}

      {/* Confirmation Modal */}
      <TechnicalApplyConfirmModal
        isOpen={confirmApply}
        onClose={() => {
          setConfirmApply(false);
          setPendingApplyLists(null);
        }}
        onConfirm={handleConfirmApply}
        isPending={technicalApply.isPending}
        fixesCount={pendingApplyLists?.selectedList.length ?? 0}
        highlightsCount={pendingApplyLists?.highlightList.length ?? 0}
      />

      {/* ══ INLINE EDIT CONTEXT POPOVER ═══════════════════════════════════════ */}
      {inlinePopover && (() => {
        const target =
          filteredFindings[inlinePopover.index] &&
          `${filteredFindings[inlinePopover.index].para_index}-${filteredFindings[inlinePopover.index].match_start}-${filteredFindings[inlinePopover.index].surface}` ===
            inlinePopover.findingKey
            ? filteredFindings[inlinePopover.index]
            : filteredFindings.find(
                (f: any) =>
                  `${f.para_index}-${f.match_start}-${f.surface}` === inlinePopover.findingKey
              );
        if (!target) return null;

        const ruleSuggestion =
          target.suggestion && target.suggestion !== target.surface ? target.suggestion : null;
        const ruleReplacement =
          target.replacement &&
          target.replacement !== target.surface &&
          target.replacement !== ruleSuggestion
            ? target.replacement
            : null;

        const altOptions: string[] = [];
        if (Array.isArray(target.replacement_options)) {
          target.replacement_options.forEach((opt: string) => {
            if (
              opt &&
              opt !== target.surface &&
              opt !== ruleSuggestion &&
              opt !== ruleReplacement &&
              !altOptions.includes(opt)
            ) {
              altOptions.push(opt);
            }
          });
        }
        if (target.option_replacements && typeof target.option_replacements === "object") {
          Object.values(target.option_replacements).forEach((val: any) => {
            if (
              val &&
              typeof val === "string" &&
              val !== "QUERY" &&
              val !== target.surface &&
              val !== ruleSuggestion &&
              val !== ruleReplacement &&
              !altOptions.includes(val)
            ) {
              altOptions.push(val);
            }
          });
        }

        const POPOVER_W = 340;
        const POPOVER_H = 290;
        const fitsBelow =
          inlinePopover.anchor.top + inlinePopover.anchor.height + 6 + POPOVER_H < window.innerHeight;
        const top = fitsBelow
          ? inlinePopover.anchor.top + inlinePopover.anchor.height + 6
          : Math.max(8, inlinePopover.anchor.top - POPOVER_H - 6);
        const left = Math.max(8, Math.min(window.innerWidth - POPOVER_W - 8, inlinePopover.anchor.left));

        return (
          <div
            ref={inlinePopoverRef}
            style={{ position: "fixed", top, left, width: POPOVER_W, zIndex: 100 }}
            className="bg-white border border-slate-200 shadow-2xl rounded-2xl p-3 text-slate-800"
            onMouseDown={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between mb-2">
              <span className="text-[10px] font-bold uppercase tracking-wide text-violet-600">
                Edit occurrence
              </span>
              <button
                type="button"
                onClick={closeInlinePopover}
                className="text-slate-400 hover:text-slate-700 text-xs leading-none p-1 cursor-pointer"
                title="Close (Esc)"
                aria-label="Close"
              >
                ✕
              </button>
            </div>

            <div className="text-[11px] text-slate-500 mb-1">Original</div>
            <div className="text-xs font-mono bg-slate-50 border border-slate-200 rounded-md px-2 py-1 mb-2 break-words">
              {inlinePopover.originalText}
            </div>

            {(ruleSuggestion || ruleReplacement || altOptions.length > 0) && (
              <div className="mb-2 flex flex-wrap gap-1 max-h-24 overflow-y-auto">
                {ruleSuggestion && (
                  <button
                    type="button"
                    onClick={() => setInlineInput(ruleSuggestion)}
                    className="px-2 py-1 rounded-full text-[11px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100 cursor-pointer"
                    title="Rule suggestion"
                  >
                    Suggestion: {ruleSuggestion}
                  </button>
                )}
                {ruleReplacement && (
                  <button
                    type="button"
                    onClick={() => setInlineInput(ruleReplacement)}
                    className="px-2 py-1 rounded-full text-[11px] font-medium bg-teal-50 text-teal-700 border border-teal-200 hover:bg-teal-100 cursor-pointer"
                    title="House style replacement"
                  >
                    Fix: {ruleReplacement}
                  </button>
                )}
                {altOptions.map((alt, i) => (
                  <button
                    key={`alt-${i}`}
                    type="button"
                    onClick={() => setInlineInput(alt)}
                    className="px-2 py-1 rounded-full text-[11px] font-medium bg-indigo-50 text-indigo-700 border border-indigo-200 hover:bg-indigo-100 cursor-pointer truncate max-w-full"
                    title="Alternative option"
                  >
                    Alt: {alt}
                  </button>
                ))}
              </div>
            )}

            <div className="text-[11px] text-slate-500 mb-1">Replace with</div>
            <input
              autoFocus
              type="text"
              value={inlineInput}
              onChange={(e) => setInlineInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  applyInlineReplace(inlineInput);
                } else if (e.key === "Escape") {
                  e.preventDefault();
                  closeInlinePopover();
                }
              }}
              className="w-full text-sm px-2.5 py-1.5 bg-white border border-violet-300 rounded-md focus:outline-none focus:ring-2 focus:ring-violet-200 font-mono"
              placeholder="Type replacement…"
            />

            <div className="flex flex-wrap gap-1 mt-2">
              <button
                type="button"
                onClick={() =>
                  setInlineInput(
                    applyCasePreservingStructure(inlineInput, inlinePopover.originalText, upperCase)
                  )
                }
                className="px-2 py-1 rounded-md text-[11px] font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200 cursor-pointer"
              >
                UPPERCASE
              </button>
              <button
                type="button"
                onClick={() =>
                  setInlineInput(
                    applyCasePreservingStructure(inlineInput, inlinePopover.originalText, lowerCase)
                  )
                }
                className="px-2 py-1 rounded-md text-[11px] font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200 cursor-pointer"
              >
                lowercase
              </button>
              <button
                type="button"
                onClick={() =>
                  setInlineInput(
                    applyCasePreservingStructure(inlineInput, inlinePopover.originalText, toTitleCase)
                  )
                }
                className="px-2 py-1 rounded-md text-[11px] font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200 cursor-pointer"
              >
                Title Case
              </button>
            </div>

            <div className="flex gap-2 mt-3">
              <button
                type="button"
                onClick={() => applyInlineReplace(inlineInput)}
                disabled={!inlineInput || inlineInput === inlinePopover.originalText}
                className="flex-1 py-1.5 rounded-full bg-violet-600 text-white text-xs font-semibold hover:bg-violet-500 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer shadow-xs transition-colors"
              >
                Replace
              </button>
              <button
                type="button"
                onClick={applyInlineHighlight}
                className="px-3 py-1.5 rounded-full border border-amber-300 bg-amber-50 text-xs font-semibold text-amber-800 hover:bg-amber-100 cursor-pointer transition-colors"
                title="Highlight occurrence for review without changing text"
              >
                Highlight
              </button>
              <button
                type="button"
                onClick={closeInlinePopover}
                className="px-3 py-1.5 rounded-full border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50 cursor-pointer transition-colors"
              >
                Cancel
              </button>
            </div>
          </div>
        );
      })()}
    </div>
    </ReviewStageProvider>
  );
}

export default TechnicalReviewPage;
