import { useEffect, useMemo, useRef, useState, useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw } from "lucide-react";

import { EmptyState } from "@/components/ui/EmptyState";
import { SkeletonCard } from "@/components/ui/SkeletonLoader";
import { getApiErrorMessage } from "@/api/client";
import { WysiwygEditor, useEditorSave, humanAuthor, type Occurrence } from "@/features/editor";
import { useFileXhtmlQuery } from "@/features/technicalReview/useFileXhtmlQuery";
import { useStylesheetsQuery } from "@/features/stylesheets/useStylesheetsQuery";
import { useTechnicalApply } from "@/features/technicalReview/useTechnicalApply";
import { useTechnicalReviewQuery } from "@/features/technicalReview/useTechnicalReviewQuery";
import { UnifiedFindReplaceSidebar } from "@/features/technicalReview/components/UnifiedFindReplaceSidebar";
import { TechnicalApplyConfirmModal } from "@/features/technicalReview/components/TechnicalApplyConfirmModal";
import { useSessionStore } from "@/stores/sessionStore";
import {
  listComments,
  createComment,
  updateComment,
  deleteComment,
  type CommentRecord,
} from "@/api/comments";
import { toast } from "@/store/useToastStore";

interface NewTechnicalReviewPageProps {
  projectId: number;
  chapterId: number;
  fileId: number;
  onComplete: (result: { fileId: number }) => void;
}

// Sub-view rendered by UnifiedReviewEditorPage for the Technical Editing
// stage. OccurrencesChecklistSidebar and OccurrenceInspectorPanel are fully
// controlled ("dumb") components — TechnicalReviewPage.tsx owns all of the
// filtering/selection/apply orchestration around them, so that logic is
// ported here verbatim (same derivations, same handlers) rather than
// rebuilt differently, giving full feature parity. Only the alternate
// OnlyOffice/Collabora view modes, the Dashboard tab, and fullscreen are
// dropped — this unified workflow only uses the local WYSIWYG editor.
export function NewTechnicalReviewPage({ projectId, chapterId, fileId, onComplete }: NewTechnicalReviewPageProps) {
  const queryClient = useQueryClient();

  const [selectedStylesheetId, setSelectedStylesheetId] = useState<number | null>(null);
  const [editorFileId, setEditorFileId] = useState<number>(fileId);

  const technicalReviewQuery = useTechnicalReviewQuery(editorFileId, selectedStylesheetId);
  const stylesheetsQuery = useStylesheetsQuery(projectId);
  const technicalApply = useTechnicalApply({ projectId, chapterId, fileId: editorFileId });
  const editorSave = useEditorSave(editorFileId, "te");
  const xhtmlQuery = useFileXhtmlQuery(editorFileId);
  const editorRef = useRef<any>(null);
  const viewer = useSessionStore((s) => s.viewer);
  const currentUser = humanAuthor(viewer);

  const [leftSidebarCollapsed, setLeftSidebarCollapsed] = useState(false);
  const [rightSidebarCollapsed, setRightSidebarCollapsed] = useState(false);

  const [searchTerm, setSearchTerm] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [stylesheetFilter, setStylesheetFilter] = useState<"all" | "in_stylesheet" | "other">("all");
  const [selectedRuleFilter, setSelectedRuleFilter] = useState<string | null>(null);

  const [checkedIds, setCheckedIds] = useState<Record<string, boolean>>({});
  const [actionTypes, setActionTypes] = useState<Record<string, "fix" | "highlight">>({});
  const [customReplacements, setCustomReplacements] = useState<Record<string, string>>({});
  const [selectedOccurrenceIndex, setSelectedOccurrenceIndex] = useState<number>(0);
  const [appliedKeys, setAppliedKeys] = useState<Set<string>>(new Set());
  const [trackChangesEnabled, setTrackChangesEnabled] = useState(false);
  const [rightSidebarTab, setRightSidebarTab] = useState<"findings" | "trackedChanges" | "comments">("findings");

  // Comments / Author Queries (AQ) state
  const [comments, setComments] = useState<CommentRecord[]>([]);
  const [commentsLoading, setCommentsLoading] = useState(false);
  const [newCommentText, setNewCommentText] = useState("");
  const [submittingComment, setSubmittingComment] = useState(false);
  const [filterUnresolved, setFilterUnresolved] = useState(false);
  const [selectedEditorText, setSelectedEditorText] = useState<string>("");
  const [selectedCommentId, setSelectedCommentId] = useState<string | null>(null);

  const [applyWarning, setApplyWarning] = useState<string | null>(null);
  const [confirmApply, setConfirmApply] = useState(false);
  const [pendingApplyLists, setPendingApplyLists] = useState<{
    selectedList: any[];
    highlightList: any[];
  } | null>(null);

  const hasAutoSelectedStylesheet = useRef(false);

  const findings = useMemo(() => {
    const raw = technicalReviewQuery.data?.findings ?? [];
    return [...raw].sort((a: any, b: any) => {
      if (a.para_index !== b.para_index) return a.para_index - b.para_index;
      return a.match_start - b.match_start;
    });
  }, [technicalReviewQuery.data]);

  // Fetch comments
  const fetchComments = useCallback(async () => {
    if (!editorFileId) return;
    setCommentsLoading(true);
    try {
      const list = await listComments(editorFileId);
      setComments(list);
    } catch (err) {
      console.error("Failed to load comments:", err);
    } finally {
      setCommentsLoading(false);
    }
  }, [editorFileId]);

  const handleCreateComment = async (customText?: string) => {
    const textToPost = customText || newCommentText;
    if (!editorFileId || !textToPost.trim()) return;
    setSubmittingComment(true);
    try {
      const commentUuid = `cm-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      await createComment(editorFileId, commentUuid, textToPost.trim());

      if (selectedEditorText && editorRef.current) {
        editorRef.current.addCommentToSelection(commentUuid);
      }

      setNewCommentText("");
      toast.success("AQ Comment posted!");
      fetchComments();
    } catch (err) {
      toast.error("Failed to post comment.");
    } finally {
      setSubmittingComment(false);
    }
  };

  const handleToggleResolveComment = async (commentUuid: string, currentResolved: boolean) => {
    if (!editorFileId) return;
    try {
      await updateComment(editorFileId, commentUuid, { resolved: !currentResolved });
      toast.success(!currentResolved ? "Comment resolved" : "Comment reopened");
      fetchComments();
    } catch (err) {
      toast.error("Failed to update comment status.");
    }
  };

  const handleDeleteComment = async (commentUuid: string) => {
    if (!editorFileId) return;
    try {
      await deleteComment(editorFileId, commentUuid);
      toast.success("Comment deleted");
      fetchComments();
    } catch (err) {
      toast.error("Failed to delete comment.");
    }
  };

  useEffect(() => {
    fetchComments();
  }, [fetchComments]);

  // Parse XHTML inline comments on load
  useEffect(() => {
    if (xhtmlQuery.data?.content) {
      try {
        const parser = new DOMParser();
        const doc = parser.parseFromString(xhtmlQuery.data.content, "text/html");
        const commentNodes = doc.querySelectorAll("span[data-comment-id], span.comment[data-comment], [data-comment-id]");
        const parsedComments: CommentRecord[] = [];

        commentNodes.forEach((el, idx) => {
          const uuid = el.getAttribute("data-comment-id") || `xhtml-cm-${idx}`;
          const commentText = el.getAttribute("data-comment") || el.getAttribute("title") || "Inline XHTML Comment";
          const quotedText = el.textContent?.trim() || "";

          parsedComments.push({
            comment_uuid: uuid,
            author_id: null,
            author_name: "Author Query",
            text: commentText + (quotedText ? ` (On: "${quotedText}")` : ""),
            resolved: false,
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          });
        });

        if (parsedComments.length > 0) {
          setComments((prev) => {
            const existingUuids = new Set(prev.map((c) => c.comment_uuid));
            const newInline = parsedComments.filter((c) => !existingUuids.has(c.comment_uuid));
            return [...prev, ...newInline];
          });
        }
      } catch (e) {
        console.error("Failed to parse XHTML comments:", e);
      }
    }
  }, [xhtmlQuery.data?.content, editorFileId]);

  useEffect(() => {
    if (!hasAutoSelectedStylesheet.current && technicalReviewQuery.data?.active_stylesheet?.id) {
      setSelectedStylesheetId(technicalReviewQuery.data.active_stylesheet.id);
      setStylesheetFilter("in_stylesheet");
      hasAutoSelectedStylesheet.current = true;
    }
  }, [technicalReviewQuery.data?.active_stylesheet?.id]);

  useEffect(() => {
    if (findings.length > 0) {
      const draftKey = editorFileId ? `tr-draft-${editorFileId}` : null;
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
        setAppliedKeys(new Set(savedApplied));
        const savedIdx: number = typeof draft.selectedIndex === "number" ? draft.selectedIndex : 0;
        setSelectedOccurrenceIndex(Math.max(0, savedIdx));
      } else {
        const initialChecked: Record<string, boolean> = {};
        const initialActions: Record<string, "fix" | "highlight"> = {};
        const initialCustoms: Record<string, string> = {};

        findings.forEach((f: any) => {
          const key = `${f.para_index}-${f.match_start}-${f.surface}`;
          initialChecked[key] = true;
          const isTePoint = f.category === "te_point";
          initialActions[key] = isTePoint && f.replacement ? "fix" : "highlight";
          initialCustoms[key] = f.replacement ?? "";
        });

        setCheckedIds(initialChecked);
        setActionTypes(initialActions);
        setCustomReplacements(initialCustoms);
        setAppliedKeys(new Set());
        setSelectedOccurrenceIndex(0);
      }
    }
  }, [findings, editorFileId]);

  useEffect(() => {
    if (!editorFileId || Object.keys(checkedIds).length === 0) return;
    const draftKey = `tr-draft-${editorFileId}`;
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
  }, [checkedIds, actionTypes, customReplacements, appliedKeys, selectedOccurrenceIndex, editorFileId]);

  const filteredFindings = useMemo(() => {
    return findings.filter((f: any) => {
      const key = `${f.para_index}-${f.match_start}-${f.surface}`;
      if (appliedKeys.has(key)) return false;

      const matchesSearch =
        f.surface.toLowerCase().includes(searchTerm.toLowerCase()) ||
        f.context.toLowerCase().includes(searchTerm.toLowerCase()) ||
        (f.rule_label || "").toLowerCase().includes(searchTerm.toLowerCase());

      const matchesCategory =
        categoryFilter === "all" ||
        (categoryFilter === "te_point" && f.category === "te_point") ||
        (categoryFilter === "mechanical" && f.category !== "te_point");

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

  useEffect(() => {
    if (filteredFindings.length > 0 && selectedOccurrenceIndex >= filteredFindings.length) {
      setSelectedOccurrenceIndex(Math.max(0, filteredFindings.length - 1));
    }
  }, [filteredFindings.length, selectedOccurrenceIndex]);

  const activeStylesheet = technicalReviewQuery.data?.active_stylesheet ?? null;
  const activeStylesheetName =
    stylesheetsQuery.data?.stylesheets?.find((s) => s.id === selectedStylesheetId)?.name ||
    activeStylesheet?.name ||
    null;

  const activeOccurrence = filteredFindings[selectedOccurrenceIndex] || null;

  const editorOccurrences = useMemo(() => {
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
  }, [filteredFindings]);

  useEffect(() => {
    return () => {
      queryClient.removeQueries({ queryKey: ["technical-review"] });
    };
  }, [queryClient]);

  const categoriesList = useMemo(() => {
    const cats = new Set<string>();
    findings.forEach((f: any) => {
      if (f.category) cats.add(f.category);
    });
    return Array.from(cats);
  }, [findings]);

  const isAllChecked = useMemo(() => {
    if (filteredFindings.length === 0) return false;
    return filteredFindings.every((f: any) => {
      const key = `${f.para_index}-${f.match_start}-${f.surface}`;
      return checkedIds[key];
    });
  }, [filteredFindings, checkedIds]);

  function handleToggleAll() {
    const newChecked = { ...checkedIds };
    filteredFindings.forEach((f: any) => {
      const key = `${f.para_index}-${f.match_start}-${f.surface}`;
      newChecked[key] = !isAllChecked;
    });
    setCheckedIds(newChecked);
  }

  function handleToggleSingleCheck(key: string) {
    setCheckedIds((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  const reviewedCount = useMemo(() => {
    return filteredFindings.filter((f: any) => {
      const key = `${f.para_index}-${f.match_start}-${f.surface}`;
      return key in actionTypes;
    }).length;
  }, [filteredFindings, actionTypes]);

  function handleBatchFixCategory(category: string) {
    const newActions = { ...actionTypes };
    const newReplacements = { ...customReplacements };
    findings
      .filter((f: any) => f.category === category && f.replacement)
      .forEach((f: any) => {
        const key = `${f.para_index}-${f.match_start}-${f.surface}`;
        newActions[key] = "fix";
        newReplacements[key] = f.replacement;
      });
    setActionTypes(newActions);
    setCustomReplacements(newReplacements);
  }

  function handleBatchFixRule(ruleId: string, rep: string) {
    const newActions = { ...actionTypes };
    const newReplacements = { ...customReplacements };
    let count = 0;
    findings
      .filter((f: any) => f.rule_id === ruleId)
      .forEach((f: any) => {
        const key = `${f.para_index}-${f.match_start}-${f.surface}`;
        newActions[key] = "fix";
        newReplacements[key] = rep || f.replacement || f.surface;
        count++;
      });
    setActionTypes(newActions);
    setCustomReplacements(newReplacements);
    toast.success(`Updated ${count} occurrence${count !== 1 ? "s" : ""} to "${rep}"`);
  }

  function handleClearDraft() {
    if (!editorFileId) return;
    try {
      localStorage.removeItem(`tr-draft-${editorFileId}`);
    } catch {
      /* ignore */
    }
    const newChecked: Record<string, boolean> = {};
    const newActions: Record<string, "fix" | "highlight"> = {};
    const newCustoms: Record<string, string> = {};
    findings.forEach((f: any) => {
      const key = `${f.para_index}-${f.match_start}-${f.surface}`;
      newChecked[key] = true;
      const isTePoint = f.category === "te_point";
      newActions[key] = isTePoint && f.replacement ? "fix" : "highlight";
      newCustoms[key] = f.replacement ?? "";
    });
    setCheckedIds(newChecked);
    setActionTypes(newActions);
    setCustomReplacements(newCustoms);
    setAppliedKeys(new Set());
  }

  function handleReplaceInEditor(occ: any, rep: string, asTrackChanges: boolean, highlightOnly?: boolean) {
    if (!editorRef.current?.replaceOccurrence) return;
    const key = `${occ.para_index}-${occ.match_start}-${occ.surface}`;
    if (appliedKeys.has(key)) return;

    const ok = editorRef.current.replaceOccurrence(occ, rep, { asTrackChanges, highlightOnly });
    if (ok) {
      setAppliedKeys((prev) => new Set([...prev, key]));
      setCheckedIds((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      if (!highlightOnly && rep) {
        setCustomReplacements((prev) => ({ ...prev, [key]: rep }));
      }
      if (asTrackChanges) {
        setActionTypes((prev) => ({ ...prev, [key]: "fix" }));
      } else if (highlightOnly) {
        setActionTypes((prev) => ({ ...prev, [key]: "highlight" }));
      }
    }
  }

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
          replacement: customReplacements[key] || f.replacement || "",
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

      const nextFileId = res && res.new_file_id ? res.new_file_id : editorFileId;
      if (nextFileId !== editorFileId) {
        setEditorFileId(nextFileId);
      }
      // Applying is the completion signal for the Technical stage.
      onComplete({ fileId: nextFileId });
    } catch (e) {
      console.error(e);
    }
  }

  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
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
  }, [filteredFindings, selectedOccurrenceIndex]);

  if (technicalReviewQuery.isPending) {
    return (
      <div className="flex-1 flex items-center justify-center p-10">
        <SkeletonCard />
      </div>
    );
  }

  if (technicalReviewQuery.isError || !technicalReviewQuery.data) {
    return (
      <div className="flex-1 flex items-center justify-center p-10">
        <div className="bg-white rounded-xl shadow-card p-10 max-w-md w-full text-center space-y-4 border border-slate-200">
          <EmptyState
            title="Technical review unavailable"
            description={getApiErrorMessage(
              technicalReviewQuery.error,
              "The technical review contract returned no data.",
            )}
          />
        </div>
      </div>
    );
  }

  const file = technicalReviewQuery.data.file;
  const activeKey = activeOccurrence
    ? `${activeOccurrence.para_index}-${activeOccurrence.match_start}-${activeOccurrence.surface}`
    : "";
  const selectedCount = Object.values(checkedIds).filter(Boolean).length;

  return (
    <div className="flex-1 min-h-0 flex flex-col bg-slate-50">
      {stylesheetsQuery.data && !selectedStylesheetId && !technicalReviewQuery.data.active_stylesheet && (
        <div className="mx-4 mt-2 p-3.5 bg-amber-50 border border-amber-300 rounded-lg flex items-start gap-3 shrink-0">
          <AlertTriangle className="w-5 h-5 text-amber-600 mt-0.5 shrink-0" />
          <div className="flex-1 text-xs font-bold text-amber-900">
            This project does not have an active editorial stylesheet. Configure one in Project Stylesheets before
            reviewing stylesheet rule occurrences.
          </div>
        </div>
      )}

      {technicalApply.statusMessage && (
        <div className="mx-4 mt-2 px-4 py-2.5 rounded-lg text-xs font-semibold border bg-blue-50 border-blue-200 text-blue-800 shrink-0">
          {technicalApply.statusMessage}
        </div>
      )}
      {technicalApply.errorMessage && (
        <div className="mx-4 mt-2 px-4 py-2.5 rounded-lg text-xs font-semibold border bg-rose-50 border-rose-200 text-rose-800 shrink-0">
          {technicalApply.errorMessage}
        </div>
      )}

      <div className="flex-1 min-h-0 flex overflow-hidden">
        {/* Expanded Editor Canvas */}
        <main className="flex-1 flex flex-col min-w-0 bg-slate-100 overflow-hidden relative">
          <div className="flex-1 relative min-h-0 overflow-hidden">
            {xhtmlQuery.isPending ? (
              <div className="absolute inset-0 flex flex-col items-center justify-center p-10 text-center space-y-3 bg-slate-100">
                <RefreshCw className="w-8 h-8 text-blue-600 animate-spin" />
                <div className="text-sm font-bold text-slate-800">Loading Document Manuscript...</div>
              </div>
            ) : (
              <WysiwygEditor
                ref={editorRef}
                key={`unified-technical-${editorFileId}-${file.version}`}
                initialContent={xhtmlQuery.data?.content ?? ""}
                onSave={async (html) => {
                  const res = await editorSave.save(html);
                  if (res && res.file_id && res.file_id !== editorFileId) {
                    setEditorFileId(res.file_id);
                  }
                }}
                isSaving={editorSave.isPending}
                saveLabel="Save Edits to DOCX"
                documentTitle={file.filename}
                height="100%"
                occurrences={editorOccurrences}
                selectedOccurrenceIndex={selectedOccurrenceIndex}
                onOccurrenceClick={(idx) => setSelectedOccurrenceIndex(idx)}
                onSelectionChange={(text) => setSelectedEditorText(text)}
                onCommentClick={(commentId) => {
                  setRightSidebarTab("comments");
                  setSelectedCommentId(commentId);
                }}
                trackChangesEnabled={trackChangesEnabled}
                onTrackChangesToggle={setTrackChangesEnabled}
                currentUser={currentUser}
                stage="te"
                fileId={editorFileId.toString()}
              />
            )}
          </div>
        </main>

        {/* Consolidated Single Review Sidebar */}
        <UnifiedFindReplaceSidebar
          findings={findings}
          filteredFindings={filteredFindings}
          activeOccurrence={activeOccurrence}
          selectedIndex={selectedOccurrenceIndex}
          onSelectIndex={setSelectedOccurrenceIndex}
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
          selectedRuleFilter={selectedRuleFilter}
          onSelectedRuleFilterChange={(rule) => {
            setSelectedRuleFilter(rule);
            setSelectedOccurrenceIndex(0);
          }}
          actionType={actionTypes[activeKey] || "fix"}
          onActionTypeChange={(act) => setActionTypes((prev) => ({ ...prev, [activeKey]: act }))}
          customReplacement={
            activeKey in customReplacements && customReplacements[activeKey] !== ""
              ? customReplacements[activeKey]
              : (activeOccurrence?.replacement ?? "")
          }
          onCustomReplacementChange={(val) => setCustomReplacements((prev) => ({ ...prev, [activeKey]: val }))}
          onReplaceAndNext={(rep, asTrack) => {
            handleReplaceInEditor(activeOccurrence, rep, asTrack, false);
            if (selectedOccurrenceIndex < filteredFindings.length - 1) {
              setSelectedOccurrenceIndex(selectedOccurrenceIndex + 1);
            }
          }}
          onHighlightAndNext={() => {
            handleReplaceInEditor(activeOccurrence, "", false, true);
            if (selectedOccurrenceIndex < filteredFindings.length - 1) {
              setSelectedOccurrenceIndex(selectedOccurrenceIndex + 1);
            }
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
          filterUnresolved={filterUnresolved}
          onToggleFilterUnresolved={() => setFilterUnresolved((v) => !v)}
          selectedEditorText={selectedEditorText}
          selectedCommentId={selectedCommentId}
          onSelectCommentId={(uuid) => {
            setSelectedCommentId(uuid);
            editorRef.current?.scrollToComment(uuid);
          }}
        />
      </div>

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
    </div>
  );
}
