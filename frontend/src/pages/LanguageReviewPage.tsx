import { paraLabel, paraPhrase } from '@/features/editor/noteNumbering'
import React, { useEffect, useState, useMemo, useCallback, useRef } from 'react'
import { useParams, useNavigate, useSearchParams } from 'react-router-dom'
import {
  Languages,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Loader2,
  Search,
  ArrowLeft,
  Download,
  Check,
  Edit3,
  FileText,
  Save,
  ChevronRight,
  RefreshCw,
  Highlighter,
  MessageSquare,
  Plus,
  Trash2,
  MessageCircle,
  Sparkles,
  ArrowRight,
  Eye,
  Smile,
  ExternalLink,
} from 'lucide-react'
import apiClient, { getApiErrorMessage } from '@/api/client'
import { toast } from '@/store/useToastStore'
import { uiPaths } from '@/utils/appPaths'
import { useJournalReviewMode } from '@/features/journals/useJournalReviewMode'
import { useFileXhtmlQuery } from '@/features/technicalReview/useFileXhtmlQuery'
import {
  WysiwygEditor,
  useEditorSave,
  CommentsPanel,
  ChangesReviewPanel,
  ReviewStageProvider,
  humanAuthor,
  type WysiwygEditorHandle,
  type Occurrence
} from '@/features/editor'
import { useCommentsQuery, useCommentMutations } from '@/features/editor/useComments'
import { LockBanner, useFileEditLock } from '@/features/fileLocks'
import { useSessionStore } from '@/stores/sessionStore'
import {
  upperCase,
  lowerCase,
  toTitleCase,
  applyCasePreservingStructure,
  matchCasePattern,
} from '@/features/language_edit/caseTransforms'
import { replaceOptionsFor } from '@/features/language_edit/replaceOptions'
import { isAdvisoryIdentity, isSentenceAdvisory } from '@/features/language_edit/advisoryFinding'
import { displayCategoryFor } from '@/features/language_edit/findingLabel'
import { mwDictionaryUrl, mwSearchUrl } from '@/features/language_edit/mwUrl'
import { SaveRegexAsRuleDialog, type RegexDraft } from '@/features/language_edit/SaveRegexAsRuleDialog'
import { useBackgroundSpellCheckStore } from '@/features/language_edit/useBackgroundSpellCheckStore'
import { buildAbbreviationGroups, isDisplayableGroup, type AbbreviationGroup } from '@/features/language_edit/abbreviationGroups'
import { referenceHighlightKey } from '@/features/editor/ReferenceHighlight'
import { AbbreviationGroupCard } from '@/features/language_edit/AbbreviationGroupCard'
import { computeCategoryWorkflow, isInclusiveFinding, type UnlockCategory } from '@/features/language_edit/categoryWorkflow'
import { IgnoredTermsPanel } from '@/features/language_edit/IgnoredTermsPanel'
import { HighlightedTermsPanel } from '@/features/language_edit/HighlightedTermsPanel'
import { scanForChosenExpansion, extractParagraphsFromEditor } from '@/features/language_edit/ambiguousScan'
import { computeReplacementDisplay } from '@/features/language_edit/replacementLabel'
import {
  DecisionHistory,
  attachDecisionHistory,
  closeUndoStep,
  type DecisionChange,
  type HistoryOutcome,
} from '@/features/language_edit/decisionHistory'

interface Finding {
  id: number
  para_index: number
  start_offset: number
  end_offset: number
  rule_id: string
  category: string
  severity: string
  original_text: string
  suggestion: string
  // Alternate replacements supplied by workbook rules (Dash_Rules
  // Suggestion 2 / Detect_List Suggestion 2/3). Empty / undefined when
  // the rule has only a single replacement — same shape as legacy rules.
  alt_suggestions?: string[]
  message: string
  autofixable: boolean
  status: 'pending' | 'accepted' | 'edited' | 'rejected' | 'highlighted'
  edited_text?: string
  reviewer?: string
  decided_at?: string
  source?: 'rule' | 'term'
  term_list_id?: number | null
  // Advisory findings (passive_voice, max_sentence_length) highlight a
  // passage for reviewer attention without proposing a specific rewrite
  // — original == suggestion by design. The card hides the diff and
  // Accept/Edit actions when this is true so the finding presents as a
  // "consider revising" nudge; Highlight and Ignore stay available.
  advisory?: boolean
  // Structured provenance badge set server-side. Currently only
  // 'LWW-NE' is emitted (workbook-driven). Used by the card renderer
  // to decide whether to display the finding's description — LWW-NE
  // findings ship author-curated rationales worth showing; findings
  // from other sources use the message internally but suppress it in
  // the card so the diff stays the focus.
  source_badge?: 'LWW-NE' | null
  // Fine-grained source label populated by the Basic Grammar workbook
  // serializer. One of 'Basic Grammar' / 'Article Usage' /
  // 'Subject-Verb Agreement' / 'Common Misuse' / 'Word/Phrase Choice' /
  // 'Sentence Structure' / 'Punctuation and Capitalization'. Replaces
  // the generic engine-category text on the card header so reviewers
  // can see which workbook section a finding came from. Null for non-
  // workbook findings; the card then falls back to the existing
  // displayCategory derivation.
  subcategory?: string | null
  // Workbook `rule_subcategory` column (Word/Phrase Choice fine-grain:
  // 'wordiness' / 'informal expression' / 'intensifier or filler' /
  // 'vague word' / 'redundancy' / 'collocation' / 'inclusive wording'
  // / 'jargon' / 'nominalization'). Shown as a secondary chip and
  // used by the no-suggestion WC flow to tell the reviewer why the
  // rule fired when the workbook has no concrete replacement. Null
  // for non-workbook findings.
  rule_subcategory?: string | null
  // Short editorial hint pulled from the workbook `explanation`
  // column. Null when the rule has no explanation.
  editorial_hint?: string | null
  // Phase-2 Abbreviations workbook metadata. Backend GET /findings
  // enriches every row with these keys (nulls for non-Abbreviations
  // rules) so the card renderer can key off them unconditionally.
  // problem_label  — short README-§9 label ("First use", "Do not use",
  //                  "Ambiguous", …) shown as a chip beside the rule_id.
  // note           — per-row reviewer note from the workbook.
  // mw_lookup      — Merriam-Webster URL for abbreviation findings.
  // confidence     — "High" or "Medium - verify".
  // tool_behaviour — workbook's recommended behaviour (DN rows).
  // applies_in     — medication-context string (DN rows).
  // notation       — the raw DN notation glyph ("U", "MS", …).
  // meanings       — AB07 only; ordered best-match-first.
  problem_label?: string | null
  note?: string | null
  mw_lookup?: string | null
  confidence?: string | null
  tool_behaviour?: string | null
  applies_in?: string | null
  notation?: string | null
  source_sheet?: string | null
  subject_area?: string | null
  first_use_rule?: string | null
  ambiguity?: string | null
  meanings?: Array<{ meaning: string; is_best_match: boolean }> | null
  // Grouping fields — populated only for AB rules by the backend's
  // abbreviations_metadata.grouping_fields_for helper. Non-AB findings
  // get all three set to null and the Abbreviations tab falls back to
  // rendering them individually. The frontend groups solely by the
  // opaque ``group_key`` string — mismatches in rule_id / abbreviation
  // / canonical expansion make the key differ and the reducer buckets
  // them separately (requirement: different rules or different
  // expansions ⇒ different groups).
  abbreviation?: string | null
  expansion?: string | null
  group_key?: string | null
  // AB04 "Repeated Definition" only: the document-first valid
  // definition for this abbreviation. Populated server-side via
  // ``_build_first_definition_map`` + ``_first_definition_for``.
  // The card renderer uses it to prepend a non-interactive
  // reference block (grouped-card path) or inline a reference
  // section near the top of the flat card (singleton AB04 path).
  first_definition?: {
    para_index: number
    start_offset: number
    end_offset: number
    text: string
  } | null
  // AB03 "Definition after use" only: the OTHER side of the pair the
  // rule proposes to move. Populated server-side via
  // ``_build_ab03_pair_map`` + ``_related_occurrence_for``. ``role``
  // tells the renderer which label to attach:
  //   'first_use'  — the premature bare-abbreviation use (attached to
  //                  the AB03 finding on the later definition)
  //   'definition' — the later ``expansion (ABBR)`` definition
  //                  (attached to the AB03 finding on the first use)
  // ``null`` / omitted on every non-AB03 row and on AB03 rows whose
  // pair couldn't be resolved (state mismatch, abbr extract failed).
  related_occurrence?: {
    role: 'first_use' | 'definition'
    para_index: number
    start_offset: number
    end_offset: number
    text: string
  } | null
  // Populated server-side only when ``status === 'rejected'``. 'once' =
  // Ignore Once (this occurrence only). 'always' = Ignore Always (every
  // sibling with the same rule_id + original_text was cascade-rejected
  // by the backend). The Ignored Terms panel displays the scope badge
  // and the restore handler uses it to decide whether a confirmation
  // dialog is needed before the cascade restore.
  ignore_scope?: 'once' | 'always' | null
  // AB07 ambiguous-abbreviation manuscript scan. Populated server-side
  // only when the reviewer has already picked a canonical meaning for
  // this finding (``status === 'edited'`` with ``edited_text`` set).
  // Each entry is a related occurrence the reviewer should know about:
  // the first valid definition pattern, later definitions (repeated or
  // inconsistent), standalone expansion phrases, and bare abbreviation
  // tokens. ``null`` / omitted for every non-AB07 row and for AB07
  // rows that have no chosen meaning yet. Pure presentation — the
  // engine never emits ``Finding`` rows from this scan.
  ambiguous_scan?: Array<{
    kind:
      | 'first_definition'
      | 'repeated_definition'
      | 'inconsistent_definition'
      | 'expansion'
      | 'abbreviation'
    para_index: number
    start_offset: number
    end_offset: number
    text: string
    rule_id?: string | null
    conflicting_expansion?: string | null
  }> | null
}

// "Term from list: <name>" or "Term from list: <name> (also in: <names>)"
const TERM_MESSAGE_RE = /^Term from list:\s*([^(]+?)(?:\s*\(also in:\s*(.+)\))?\s*$/
function parseTermMeta(message: string): { listName: string | null; alsoIn: string[] } {
  const m = TERM_MESSAGE_RE.exec(message || '')
  if (!m) return { listName: null, alsoIn: [] }
  const listName = m[1]?.trim() || null
  const alsoIn = m[2] ? m[2].split(',').map(s => s.trim()).filter(Boolean) : []
  return { listName, alsoIn }
}

// Walk up from ``el`` and return the first ancestor that actually
// scrolls vertically. Used to centre a text range inside the editor's
// own scroll pane rather than scrolling the page body.
function findScrollableAncestor(el: HTMLElement | null): HTMLElement | null {
  let node: HTMLElement | null = el?.parentElement ?? null
  while (node) {
    const s = getComputedStyle(node)
    if (
      (s.overflowY === 'auto' || s.overflowY === 'scroll') &&
      node.scrollHeight > node.clientHeight
    ) {
      return node
    }
    node = node.parentElement
  }
  return null
}

// Scroll the editor's scrollable ancestor so ``rect`` (viewport-space
// coords from getBoundingClientRect/getClientRects) sits in the
// vertical centre of the visible area, with the scroller's sticky
// toolbar excluded from the visible region. No DOM mutation — no
// highlight, selection, or decoration is applied; the target simply
// becomes visible, mimicking Word's Find navigation.
function scrollRectIntoEditorCenter(editorDom: HTMLElement, rect: DOMRect): void {
  const scroller = findScrollableAncestor(editorDom)
  if (!scroller) {
    // No internal scroll pane — fall back to window-level scroll.
    const docEl = document.documentElement
    const toolbarH = (document.querySelector('.sticky.top-0') as HTMLElement | null)?.offsetHeight ?? 0
    const visibleH = window.innerHeight - toolbarH
    const rectCenterAbs = rect.top + window.scrollY + rect.height / 2
    const target = rectCenterAbs - toolbarH - visibleH / 2
    window.scrollTo({ top: Math.max(0, Math.min(target, docEl.scrollHeight)), behavior: 'smooth' })
    return
  }
  const stickyToolbar = scroller.querySelector(':scope > .sticky') as HTMLElement | null
  const toolbarH = stickyToolbar?.offsetHeight ?? 0
  const scRect = scroller.getBoundingClientRect()
  const rectCenterInScroller =
    rect.top - scRect.top + scroller.scrollTop + rect.height / 2
  const visibleH = scRect.height - toolbarH
  const target = rectCenterInScroller - toolbarH - visibleH / 2
  const max = scroller.scrollHeight - scroller.clientHeight
  scroller.scrollTo({
    top: Math.max(0, Math.min(target, max)),
    behavior: 'smooth',
  })
}

interface JobData {
  job_id: string
  file_id: number
  project_id: number
  status: string
  total_findings: number
  accepted_count: number
  edited_count: number
  rejected_count: number
}

interface StyleProfile {
  name: string
  description: string
  variant_to_canonical: Record<string, string>
  rules: any[]
}

export function LanguageReviewPage() {
  const navigate = useNavigate()
  const { projectId, chapterId, fileId } = useParams<{ projectId: string; chapterId: string; fileId: string }>()
  const [searchParams] = useSearchParams()

  const parsedProjectId = Number.parseInt(projectId ?? '', 10)
  const parsedChapterId = Number.parseInt(chapterId ?? '', 10)
  const parsedFileId = Number.parseInt(fileId ?? '', 10)
  const normalizedFileId = Number.isInteger(parsedFileId) && parsedFileId > 0 ? parsedFileId : null
  // Journal articles open this page on a shadow book file with no chapter (see useJournalReviewMode).
  const journal = useJournalReviewMode()

  // ``bias`` is the Inclusive tab (it also folds in the former Terms
  // findings — see the ``inclusiveFindings`` memo). ``sentence`` is the
  // Punctuation and Capitalization tab. ``hyphenation`` is labelled
  // "Hyphenated Words" in the UI. Backend finding categories stay the
  // same — this change is presentation + grouping only.
  const [activeRightTab, setActiveRightTab] = useState<'all' | 'grammar' | 'spelling' | 'sentence' | 'bias' | 'typo' | 'hyphenation' | 'abbreviations' | 'medical_terms' | 'genus_species' | 'project_specific' | 'comments' | 'rules' | 'ignored' | 'highlights'>('all')
  // Remembers which tab the reviewer was on when they clicked the
  // ``Ignored Items`` button, so the panel's Back affordance returns
  // them exactly where they came from. Falls back to 'all' when the
  // user opens the Ignored view some other way (e.g. a direct deep
  // link, or a browser back-navigation that skipped the entry point).
  const [preIgnoredTab, setPreIgnoredTab] = useState<'all' | 'grammar' | 'spelling' | 'sentence' | 'bias' | 'typo' | 'hyphenation' | 'abbreviations' | 'medical_terms' | 'genus_species' | 'project_specific' | 'comments' | 'rules'>('all')
  const openIgnoredPanel = useCallback(() => {
    setActiveRightTab(prev => {
      if (prev !== 'ignored') {
        setPreIgnoredTab(prev as any)
      }
      return 'ignored'
    })
  }, [])
  const closeIgnoredPanel = useCallback(() => {
    setActiveRightTab(preIgnoredTab)
  }, [preIgnoredTab])
  // Ignored Terms panel local UI state. Kept at the page level (not inside
  // the panel component) so the search/filter survive a tab switch and so
  // the restore-confirmation modal can be rendered next to the editor
  // modal stack instead of inside the scrollable sidebar.
  const [ignoredSearchQuery, setIgnoredSearchQuery] = useState<string>('')
  const [ignoredCategoryFilter, setIgnoredCategoryFilter] = useState<string>('all')
  const [restoringFindingIds, setRestoringFindingIds] = useState<Set<number>>(new Set())

  // Highlighted Terms — mirrors the Ignored Items architecture but
  // keeps its OWN removal path. A finding reaches this list when
  // the reviewer clicks its per-row Highlight action
  // (``handleDecide(id, 'highlighted')``). The panel then surfaces
  // the whole set, scoped to this job. "Remove" calls the dedicated
  // ``/unhighlight`` endpoint — it does NOT share the Ignored Items
  // Restore flow, so a bug in one can't surface via the other's
  // validation or error messages.
  const [highlightsSearchQuery, setHighlightsSearchQuery] = useState<string>('')
  const [highlightsCategoryFilter, setHighlightsCategoryFilter] = useState<string>('all')
  const [removingHighlightIds, setRemovingHighlightIds] = useState<Set<number>>(new Set())
  const [preHighlightsTab, setPreHighlightsTab] = useState<
    'all' | 'grammar' | 'spelling' | 'sentence' | 'bias' | 'typo' | 'hyphenation' | 'abbreviations' | 'medical_terms' | 'genus_species' | 'project_specific' | 'comments' | 'rules'
  >('all')
  const openHighlightsPanel = useCallback(() => {
    setActiveRightTab(prev => {
      if (prev !== 'highlights') {
        setPreHighlightsTab(prev as any)
      }
      return 'highlights'
    })
  }, [])
  const closeHighlightsPanel = useCallback(() => {
    setActiveRightTab(preHighlightsTab)
  }, [preHighlightsTab])

  // Dedicated removal handler for manually-highlighted findings.
  // Hits ``/language-edit/findings/{id}/unhighlight`` — never the
  // Restore endpoint. On success it patches the finding in local
  // state so the badge count and the panel list update
  // synchronously, matching the Ignored Items optimistic shape
  // without sharing its code path.
  const executeUnhighlight = useCallback(async (finding: Finding) => {
    if (removingHighlightIds.has(finding.id)) return
    setRemovingHighlightIds(prev => {
      const next = new Set(prev); next.add(finding.id); return next
    })
    try {
      const resp = await apiClient.post(
        `/language-edit/findings/${finding.id}/unhighlight`,
      )
      const data = resp?.data as any
      if (data?.finding) {
        setFindings(prev =>
          prev.map(f => (f.id === data.finding.id ? (data.finding as Finding) : f)),
        )
      } else {
        // Defensive local flip — the backend always returns ``finding``
        // today, but if a future response omits it we still want the
        // badge count and list to drop the row.
        setFindings(prev =>
          prev.map(f => (f.id === finding.id
            ? { ...f, status: 'pending', reviewer: undefined, decided_at: undefined }
            : f)),
        )
      }
      if (data?.job) {
        setJob(prev => prev ? {
          ...prev,
          total_findings: data.job.total_findings ?? prev.total_findings,
          accepted_count: data.job.accepted_count ?? prev.accepted_count,
          edited_count: data.job.edited_count ?? prev.edited_count,
          rejected_count: data.job.rejected_count ?? prev.rejected_count,
        } : prev)
      }
      toast.success('Highlight removed.')
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to remove highlight'))
    } finally {
      setRemovingHighlightIds(prev => {
        if (!prev.has(finding.id)) return prev
        const next = new Set(prev); next.delete(finding.id); return next
      })
    }
  }, [removingHighlightIds])

  const isRemovingHighlight = useCallback(
    (id: number) => removingHighlightIds.has(id),
    [removingHighlightIds],
  )
  // Auto-spell-check-on-close flow state. ``idle`` → nothing happening;
  // ``saving`` → persisting dirty editor content before analyze;
  // ``analyzing`` → analyze request in flight; ``results`` → modal is
  // showing match counts + Review / Close-Without-Reviewing;
  // ``error`` → analyze failed, the user is told they can still close.
  // The flow never auto-corrects, never navigates away on its own, and
  // never drops unsaved content (dirty editor is saved first).
  // ``saving`` → persisting dirty editor content. ``enqueuing`` →
  // posting the bg analyze request (<500ms). ``error`` → save or
  // enqueue surfaced an error we can recover from (user stays on
  // the editor). The old ``analyzing`` / ``results`` states were
  // removed when the close flow was changed to enqueue + navigate
  // — the overlay now shows the real-time analysis status
  // independently of this page.
  // Close-flow state machine, driven by the Back/Close button.
  //   confirm            → user clicked Back; the three-option dialog is open
  //                        (Review Findings / Close Without Review / Cancel).
  //   reviewing-saving   → "Review Findings" chosen, editor is dirty; persisting
  //                        before Spell Check runs.
  //   reviewing-running  → spell-check-only POST + findings GET in flight.
  //   reviewing-results  → done; the popup lists the typo findings inline. The
  //                        side panel is NEVER touched — the main findings pool
  //                        / chip counts / activeRightTab all stay as they were.
  //   reviewing-error    → spell-check-only failed; popup shows the failure +
  //                        Return to Editor.
  //   idle               → nothing happening; the dialog is closed.
  //
  // "Close Without Review" does NOT have its own state — the handler
  // dismisses the modal immediately on click and runs the save
  // silently in the background, surfacing a failure via toast.
  const [closeFlow, setCloseFlow] = useState<
    | 'idle'
    | 'confirm'
    | 'reviewing-saving'
    | 'reviewing-running'
    | 'reviewing-results'
    | 'reviewing-error'
  >('idle')
  const [closeFlowError, setCloseFlowError] = useState<string | null>(null)
  // Typo findings rendered inside the popup during ``reviewing-results``.
  // Lives separate from the page's ``findings`` state so the Review
  // Findings action never contaminates the side panel.
  const [closeFlowReviewResults, setCloseFlowReviewResults] = useState<Finding[]>([])
  // Prevents a double-click on the Close button from firing two save /
  // analyze round-trips. Mirrors the ``initJobInFlightFor`` sentinel
  // used by the mount-time analyze.
  const closeFlowInFlight = useRef(false)
  const [loading, setLoading] = useState(false)
  // Three-phase loading message driven by the analyze endpoint's
  // behaviour: the POST both checks the cache and (on miss) runs the
  // engine, so the client can't observe the phase boundary directly.
  // We therefore use a short timeout heuristic: cache checks resolve
  // in <~100ms, so if the POST hasn't returned after ~800ms the engine
  // is almost certainly running. The message switches to the cached-vs-
  // fresh form once the POST actually returns and we can read the
  // ``cached`` flag.
  const [loadingMessage, setLoadingMessage] = useState<string>('Checking Language Editing results…')
  const [exporting, setExporting] = useState(false)
  const [job, setJob] = useState<JobData | null>(null)
  const [findings, setFindings] = useState<Finding[]>([])
  const [fileName, setFileName] = useState<string>('')
  const [selectedFindingId, setSelectedFindingId] = useState<number | null>(null)
  const [editingFindingId, setEditingFindingId] = useState<number | null>(null)

  // Inline context-menu popover anchored to a clicked occurrence span.
  interface InlinePopover {
    findingId: number
    originalText: string
    anchor: { top: number; left: number; width: number; height: number }
  }
  const [inlinePopover, setInlinePopover] = useState<InlinePopover | null>(null)
  const [inlineInput, setInlineInput] = useState('')
  const inlinePopoverRef = useRef<HTMLDivElement | null>(null)

  // Comments / Author Queries (AQ) state
  const [newCommentText, setNewCommentText] = useState('')
  const [submittingComment, setSubmittingComment] = useState(false)
  const [filterUnresolved, setFilterUnresolved] = useState(false)
  const [selectedEditorText, setSelectedEditorText] = useState<string>('')
  const [selectedCommentId, setSelectedCommentId] = useState<string | null>(null)

  // Scope D: Save-as-rule dialog state. ``savedRuleDraft`` captures the
  // regex + replacement + match stats at the moment the user clicks
  // "Save as rule" in the editor's Find bar, so the modal can preview
  // the first match + its $1-expanded replacement.
  const [savedRuleDraft, setSavedRuleDraft] = useState<RegexDraft | null>(null)

  // Editor and Save Hooks
  const editorRef = useRef<WysiwygEditorHandle>(null)
  const cardRefs = useRef<Record<number, HTMLDivElement | null>>({})
  const commentCardRefs = useRef<Record<string, HTMLDivElement | null>>({})
  const xhtmlQuery = useFileXhtmlQuery(normalizedFileId)
  // Language Review stage: new tracked changes and comments are signed S4c_LE
  const editorSave = useEditorSave(normalizedFileId, 'le')
  // Opening the manuscript here takes the file's editor lock (released when the page closes).
  const editLock = useFileEditLock({ fileId: normalizedFileId }, { kind: 'editor_wysiwyg' })

  // Read the TC toggle that lives inside WysiwygEditor at the moment of each
  // replace. The TrackChanges extension writes `enabled` into the editor's
  // shared storage on every toolbar click; reading it dynamically keeps the
  // single source of truth (the TC button in the editor toolbar) and avoids
  // a second toggle on this page.
  const isTrackChangesEnabled = useCallback((): boolean => {
    const ed = editorRef.current?.editor as any
    return !!ed?.storage?.trackChanges?.enabled
  }, [])

  // ── Ctrl+Z / Redo of decisions made from the findings tabs ──────
  // Each Accept / Edit / Highlight that writes into the editor is
  // remembered with the editor's undo depth. When Ctrl+Z takes its text
  // back, the finding returns to its tab (and to pending on the server);
  // Redo applies the decision again. See decisionHistory.ts.
  const decisionWiringRef = useRef<{
    editor: any
    record: (changes: DecisionChange[]) => void
    detach: () => void
  } | null>(null)
  // Server writes per finding, chained so an undo waits for the decide it reverts
  const findingWritesRef = useRef<Map<number, Promise<unknown>>>(new Map())
  const chainFindingWrite = useCallback((id: number, write: () => Promise<unknown>) => {
    const prev = findingWritesRef.current.get(id) ?? Promise.resolve()
    const next = prev.catch(() => undefined).then(write)
    findingWritesRef.current.set(id, next)
    return next
  }, [])
  const applyHistoryOutcomeRef = useRef<(o: HistoryOutcome) => void>(() => {})
  const ensureDecisionWiring = useCallback(() => {
    const ed = editorRef.current?.editor as any
    if (!ed || ed.isDestroyed) return null
    if (decisionWiringRef.current?.editor !== ed) {
      decisionWiringRef.current?.detach()
      const wiring = attachDecisionHistory(ed, new DecisionHistory(), (o) => applyHistoryOutcomeRef.current(o))
      decisionWiringRef.current = { editor: ed, ...wiring }
    }
    return decisionWiringRef.current
  }, [])
  useEffect(() => () => decisionWiringRef.current?.detach(), [])
  /** Call right before a decision's editor edit: it gets an undo step of its own. */
  const beginDecisionEdit = useCallback(() => {
    const wiring = ensureDecisionWiring()
    if (wiring) closeUndoStep(wiring.editor)
  }, [ensureDecisionWiring])
  /** Call right after a decision's editor edit succeeded. */
  const recordDecisionEdit = useCallback((changes: DecisionChange[]) => {
    ensureDecisionWiring()?.record(changes)
  }, [ensureDecisionWiring])

  const viewer = useSessionStore((s) => s.viewer)
  const currentUser = humanAuthor(viewer)

  // Search & Filters
  const [searchQuery, setSearchQuery] = useState<string>('')
  const [editedInputs, setEditedInputs] = useState<Record<number, string>>({})

  // Rule Manager (CE Support) state
  const [savingRules, setSavingRules] = useState(false)
  const [selectedProfileKey, setSelectedProfileKey] = useState<string>('uk')
  const [availableProfiles, setAvailableProfiles] = useState<Record<string, StyleProfile>>({})
  const [activeRulesConfig, setActiveRulesConfig] = useState<any>(null)

  // Comments: the shared store (Word comments + every stage's, replies, soft delete)
  const commentsQuery = useCommentsQuery(normalizedFileId)
  const commentMutations = useCommentMutations(normalizedFileId, 'le')
  const comments = useMemo(
    () => (commentsQuery.data ?? []).filter((c) => !c.parent_uuid),
    [commentsQuery.data]
  )

  const handleCreateComment = async (customText?: string) => {
    const textToPost = customText || newCommentText
    if (!normalizedFileId || !textToPost.trim()) return
    setSubmittingComment(true)
    try {
      const commentUuid = crypto.randomUUID()
      await commentMutations.create.mutateAsync({ commentUuid, text: textToPost.trim() })
      if (selectedEditorText && editorRef.current) {
        editorRef.current.addCommentToSelection(commentUuid)
      }
      setNewCommentText('')
      toast.success('AQ Comment posted!')
    } catch (err) {
      toast.error('Failed to post comment.')
    } finally {
      setSubmittingComment(false)
    }
  }

  // Scroll active comment card into view when selectedCommentId changes
  useEffect(() => {
    if (selectedCommentId && commentCardRefs.current[selectedCommentId]) {
      commentCardRefs.current[selectedCommentId]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    }
  }, [selectedCommentId])

  // Fast, independent fetch of the uploaded filename for the header. Runs on
  // mount (and whenever fileId changes) so the real filename appears without
  // waiting for the heavy analyze pass. Separate from `initJob` so a slow or
  // failing analyze never leaves a stale/generic title on screen.
  useEffect(() => {
    if (!parsedFileId) {
      setFileName('')
      return
    }
    // Reset before fetching so a previous document's name never leaks onto
    // the next one while the new fetch is in flight.
    setFileName('')
    let cancelled = false
    apiClient
      .get(`/files/${parsedFileId}/language-edit/info`)
      .then(res => {
        if (!cancelled && res.data?.file_name) {
          setFileName(res.data.file_name)
        }
      })
      .catch(() => {
        /* fall back to analyze's file_name below; header will keep showing
           the File-# placeholder in the meantime. */
      })
    return () => {
      cancelled = true
    }
  }, [parsedFileId])

  // Dedup guard: React StrictMode double-fires useEffect in dev, and a
  // fast re-navigation can trigger initJob twice before the first POST
  // completes. Both would hit the backend cache (which dedupes
  // correctly via the UNIQUE constraint on language_edit_jobs), but
  // collapsing to one network round-trip avoids spurious loading
  // flicker and backend work. Keyed by fileId so navigating to a
  // different file still re-analyzes.
  const initJobInFlightFor = useRef<number | null>(null)
  // Signal to abort the in-flight analyze/findings fetch so the
  // Cancel button on the loading overlay actually stops the work
  // instead of letting it finish silently in the background. Replaced
  // on every ``initJob`` so a fresh click gets its own controller.
  const initJobAbortRef = useRef<AbortController | null>(null)
  // Error surface for the loading overlay — a hard failure in the
  // mount-time analyze now renders an actionable panel (Retry / Back
  // to Chapter) in place of a silent toast + empty spinner.
  const [initJobError, setInitJobError] = useState<string | null>(null)

  // Initialize analysis job
  const initJob = useCallback(async () => {
    if (!parsedFileId) return
    if (initJobInFlightFor.current === parsedFileId) return
    initJobInFlightFor.current = parsedFileId

    // Fresh abort controller per invocation. The Cancel button on
    // the loading overlay calls ``abort()`` on this ref.
    const controller = new AbortController()
    initJobAbortRef.current = controller

    setLoading(true)
    setInitJobError(null)
    setLoadingMessage('Checking Language Editing results…')

    // Cache lookups resolve in <~100ms; if the POST is still pending
    // after ~800ms the engine is almost certainly running (cache miss).
    // Switch the message so the reviewer knows the longer wait is a
    // real analyze and not a stuck request. Timer is cleared the
    // moment the POST returns so a fast cache hit never shows this.
    const analyzeFallbackTimer = setTimeout(() => {
      setLoadingMessage('Analyzing document…')
    }, 800)

    try {
      // If the editor has unsaved changes, persist them before analyze
      // runs — the backend cache keys on the DOCX bytes on disk, so an
      // unsaved edit would otherwise produce stale cached findings.
      // On save failure, abort analyze entirely and surface the error
      // so the reviewer doesn't look at pre-edit findings while believing
      // their new edits are reflected. (Normal F5 refresh wipes editor
      // state before mount, so this branch only fires on in-SPA
      // re-navigation where the editor instance survives.)
      if (editorRef.current?.getDirty?.()) {
        try {
          await editorRef.current.save()
        } catch (err: any) {
          console.error('Save failed before analyze:', err)
          toast.error('Failed to save editor changes. Analysis aborted — please save manually and retry.')
          setInitJobError('Could not save your unsaved changes before analysis. Save manually from the toolbar and retry.')
          return
        }
      }

      const res = await apiClient.post(
        `/files/${parsedFileId}/language-edit/analyze`,
        undefined,
        { signal: controller.signal },
      )
      clearTimeout(analyzeFallbackTimer)

      // The analyze response carries ``cached: boolean``. A cache hit
      // means the engine did not run; we're just about to fetch the
      // persisted findings. A miss means the engine already ran
      // synchronously inside the POST — the "Analyzing document…"
      // message set by the fallback timer (if long enough) was correct.
      if (res.data?.cached) {
        setLoadingMessage('Loading existing Language Editing results…')
      } else {
        // Engine ran fresh; findings load in the next GET. Keep the
        // analyze message if the fallback timer fired, otherwise the
        // POST returned fast enough that no message change is needed
        // (findings arrive almost immediately).
        setLoadingMessage('Analyzing document…')
      }

      const jobId = res.data.job_id
      if (res.data.file_name) setFileName(res.data.file_name)
      const findingsRes = await apiClient.get(
        `/language-edit/jobs/${jobId}/findings`,
        { signal: controller.signal },
      )
      setJob(findingsRes.data.job)
      const fetchedFindings: Finding[] = findingsRes.data.findings || []
      setFindings(fetchedFindings)

      if (fetchedFindings.length > 0) {
        setSelectedFindingId(fetchedFindings[0].id)
      }

      const editsMap: Record<number, string> = {}
      for (const f of fetchedFindings) {
        editsMap[f.id] = f.edited_text || f.suggestion
      }
      setEditedInputs(editsMap)
    } catch (err: any) {
      // Cancel button fired ``controller.abort()`` — this is NOT an
      // error, the user asked to stop. Clean up silently so no toast
      // and no error panel appear; the Cancel handler itself drives
      // the navigation.
      const isAbort =
        err?.name === 'CanceledError'
        || err?.name === 'AbortError'
        || err?.code === 'ERR_CANCELED'
      if (isAbort) {
        console.info('Language Edit analysis canceled by user.')
        return
      }
      console.error('Failed to run Language Edit analysis:', err)
      const detail =
        err?.response?.data?.detail
        || err?.message
        || 'Failed to run Language Edit analysis.'
      setInitJobError(detail)
      toast.error(detail)
    } finally {
      clearTimeout(analyzeFallbackTimer)
      setLoading(false)
      // Clear the in-flight sentinel so a legitimate re-trigger (e.g.
      // user navigates away and back) can run again.
      initJobInFlightFor.current = null
      if (initJobAbortRef.current === controller) {
        initJobAbortRef.current = null
      }
    }
  }, [parsedFileId])

  // Cancel the in-flight mount-time analyze and navigate back to the
  // parent context. Exposed to the loading overlay Cancel button.
  // Preserves unsaved content: the handler never calls ``save()``, it
  // only aborts the analyze POST / findings GET. The user is returned
  // to the chapter screen; re-opening the file re-runs analyze.
  const cancelInitJob = useCallback(() => {
    initJobAbortRef.current?.abort()
    initJobInFlightFor.current = null
    setLoading(false)
    setInitJobError(null)
    navigate(
      journal
        ? journal.backHref
        : uiPaths.chapterDetail(parsedProjectId, parsedChapterId),
    )
  }, [navigate, journal, parsedProjectId, parsedChapterId])

  // Auto-spell-check on Close ---------------------------------------
  //
  // Clicking the header's Back / Close button no longer just navigates
  // away. It first routes through this handler, which — depending on
  // state — either reuses the existing results pool or runs a fresh
  // save + analyze, then opens a compact modal letting the reviewer
  // choose Review Findings or Close Without Reviewing. The modal also
  // exposes Cancel / Return to Editor so the reviewer never feels
  // trapped.
  //
  // The handler intentionally does NOT auto-correct anything: it only
  // routes the reviewer to the existing Spell Check tab where the
  // normal Accept / Reject controls live. Track Changes is preserved
  // because this flow never touches the editor beyond saving its
  // current content.
  const runAnalyzeForCloseFlow = useCallback(async () => {
    if (!parsedFileId) return
    // Backend returns ``total_findings`` + ``spell_check_available``
    // on the analyze response, but the per-category breakdown lives on
    // the findings endpoint. Load both the same way ``initJob`` does
    // so the counts match what the Spell Check tab will show once the
    // reviewer clicks Review Findings.
    const res = await apiClient.post(`/files/${parsedFileId}/language-edit/analyze`)
    const jobId = res.data.job_id
    if (res.data.file_name) setFileName(res.data.file_name)
    const findingsRes = await apiClient.get(`/language-edit/jobs/${jobId}/findings`)
    setJob(findingsRes.data.job)
    const fetched: Finding[] = findingsRes.data.findings || []
    setFindings(fetched)
    return fetched
  }, [parsedFileId])

  const summariseTypoFindings = useCallback((list: Finding[]) => {
    // Pending (undecided) typos only — matches the Spell Check tab's
    // visible-count chip so the modal number equals what the reviewer
    // will land on after clicking Review Findings. Suggestion count
    // counts typos that carry at least one suggestion (primary OR an
    // entry in alt_suggestions) so the reviewer can tell at a glance
    // how many are actionable vs flagged-only.
    const pending = list.filter(
      f => f.category === 'typo'
        && f.status !== 'accepted'
        && f.status !== 'edited'
        && f.status !== 'rejected',
    )
    const withSuggestion = pending.filter(
      f => (f.suggestion && f.suggestion.length > 0)
        || (f.alt_suggestions && f.alt_suggestions.length > 0),
    )
    return { total: pending.length, withSuggestion: withSuggestion.length }
  }, [])

  const navigateAwayFromEditor = useCallback(() => {
    navigate(journal ? journal.backHref : uiPaths.chapterDetail(parsedProjectId, parsedChapterId))
  }, [navigate, journal, parsedProjectId, parsedChapterId])

  const addBackgroundJob = useBackgroundSpellCheckStore((s) => s.addJob)

  // New close flow — save locally, enqueue the spell check as a
  // Celery background job, and navigate away immediately. The
  // reviewer sees a floating notification card (from
  // ``BackgroundSpellCheckOverlay`` mounted at the app root) that
  // transitions through queued → running → completed with a
  // Review Findings action.
  //
  // Guarantees preserved from the earlier blocking flow:
  //   * Dirty editor content is persisted BEFORE enqueue so the
  //     worker analyses the latest bytes (the backend cache keys on
  //     the DOCX bytes on disk).
  //   * Save failure blocks the close so unsaved work is never lost.
  //   * Analyze enqueue failure does NOT block the close (the user
  //     can finish their session even if the broker is down); a
  //     toast tells them the background check didn't start.
  //   * Duplicate clicks are swallowed via ``closeFlowInFlight``.
  // Clicking the Back button opens the three-option confirmation
  // dialog. The dialog itself does NO network work; each option has
  // its own handler below. This replaces the earlier
  // "save + enqueue + navigate immediately" auto-flow, which bypassed
  // the confirmation entirely and made the editor feel like it
  // exited unexpectedly.
  const handleCloseRequest = useCallback(() => {
    if (closeFlowInFlight.current) return
    setCloseFlow('confirm')
  }, [])

  // Abort controller for the spell-check-only request chain. Owned
  // by the close-flow popup and NOT shared with the mount-time
  // ``initJob`` — the two paths must not cancel each other.
  const reviewAbortRef = useRef<AbortController | null>(null)

  // Review Findings — runs ONLY the pyspellchecker + MW pass (the
  // same engine the Spell Check tab uses) and renders the resulting
  // typo findings INSIDE THE CONFIRMATION POPUP. The page's side
  // panel is never touched: ``findings``, ``activeRightTab``,
  // ``selectedFindingId`` stay exactly as they were. The reviewer
  // leaves the popup with Close Without Review (save + navigate)
  // or Return to Editor (dismiss).
  const handleCloseFlowReview = useCallback(async () => {
    if (!parsedFileId) return
    // Guard against a second click while we're already fetching —
    // ``reviewAbortRef.current`` being non-null means the previous
    // click is still running; don't start a parallel pass.
    if (reviewAbortRef.current) return

    const controller = new AbortController()
    reviewAbortRef.current = controller
    setCloseFlowError(null)

    try {
      if (editorRef.current?.getDirty?.()) {
        setCloseFlow('reviewing-saving')
        try {
          await editorRef.current.save()
        } catch (err: any) {
          console.error('Save failed before spell-check-only:', err)
          setCloseFlowError(
            err?.response?.data?.detail
              || err?.message
              || 'Could not save your changes before Spell Check ran.',
          )
          setCloseFlow('reviewing-error')
          return
        }
      }

      setCloseFlow('reviewing-running')
      const res = await apiClient.post(
        `/files/${parsedFileId}/language-edit/spell-check-only`,
        undefined,
        { signal: controller.signal },
      )
      const jobId = res.data?.job_id
      if (!jobId) throw new Error('Spell check did not return a job id.')

      const findingsRes = await apiClient.get(
        `/language-edit/jobs/${jobId}/findings`,
        { signal: controller.signal },
      )
      const fetched: Finding[] = findingsRes.data.findings || []
      // Belt-and-suspenders: the endpoint already emits only typo
      // rows, but we filter here too so a future backend change
      // can't accidentally leak other categories into the popup.
      const typoOnly = fetched.filter((f) => f.category === 'typo')
      setCloseFlowReviewResults(typoOnly)
      setCloseFlow('reviewing-results')
    } catch (err: any) {
      const isAbort =
        err?.name === 'CanceledError'
        || err?.name === 'AbortError'
        || err?.code === 'ERR_CANCELED'
      if (isAbort) {
        console.info('Spell-check-only canceled.')
        setCloseFlow('idle')
        return
      }
      console.error('Spell-check-only failed:', err)
      setCloseFlowError(
        err?.response?.data?.detail
          || err?.message
          || 'Could not run Spell Check.',
      )
      setCloseFlow('reviewing-error')
    } finally {
      if (reviewAbortRef.current === controller) {
        reviewAbortRef.current = null
      }
    }
  }, [parsedFileId])

  // Close Without Review — direct exit. Save the latest edits
  // (dirty-only) through the normal save mechanism, then navigate
  // away. No Spell Check, no analyze call, no "Saving your changes…"
  // modal, no additional popup. closeFlowInFlight gates the Back
  // toolbar button so a double-click during the in-flight save
  // can't re-open the confirm dialog.
  //
  // Error handling: if save fails we DO NOT navigate (that would
  // silently drop unsaved content). The user is left on the editor
  // with their dirty content still in TipTap, and a toast surfaces
  // the failure — the toolbar Save can be retried.
  const handleCloseFlowSkipReview = useCallback(async () => {
    if (closeFlowInFlight.current) return
    closeFlowInFlight.current = true

    // Dismiss the confirmation dialog immediately — per the spec,
    // no additional popup or loading modal should appear while the
    // save is in flight. Save runs silently in the background.
    setCloseFlow('idle')
    setCloseFlowError(null)

    const t0 = performance.now()
    const phaseTimings: Record<string, number> = {}
    try {
      const dirty = !!editorRef.current?.getDirty?.()
      if (dirty) {
        const tSave = performance.now()
        try {
          await editorRef.current!.save()
        } catch (saveErr: any) {
          console.error('Save failed on Close Without Review:', saveErr)
          toast.error(
            saveErr?.response?.data?.detail
              || saveErr?.message
              || 'Could not save your changes. Your edits are still in the editor.',
          )
          return  // stay on the editor — unsaved content is preserved
        }
        phaseTimings.save_ms = Math.round(performance.now() - tSave)
      }
      navigateAwayFromEditor()
    } finally {
      closeFlowInFlight.current = false
      phaseTimings.total_ms = Math.round(performance.now() - t0)
      console.info('[close-flow] timings', phaseTimings)
    }
  }, [navigateAwayFromEditor])

  // F7 keyboard shortcut — triggers the same Spell Check flow as the
  // close dialog's Review Findings button. Works on Windows and
  // macOS: ``e.code === "F7"`` matches the physical function key
  // regardless of layout; Mac users whose keyboard settings require
  // Fn+F7 to generate the F7 code will have their OS translate the
  // combo before the browser sees it, so no special handling is
  // needed here. Modifier-free only — F7 by itself.
  //
  // Duplicate-trigger protection:
  //   * Ignored while the modal is already running a spell check
  //     (``reviewing-saving`` / ``reviewing-running``).
  //   * ``handleCloseFlowReview`` has its own ``reviewAbortRef``
  //     guard, so even racing keydowns through the state check
  //     collapse to a single network request.
  useEffect(() => {
    if (!parsedFileId) return
    const handler = (e: KeyboardEvent) => {
      // Match the physical F7 key (``e.code``) and the logical key
      // (``e.key``) so both standard and media-key-remapped Macs
      // work. Reject any modifier combination so this doesn't
      // collide with browser / OS shortcuts (Shift+F7, Ctrl+F7,
      // etc.) that users may have bound separately.
      if (e.code !== 'F7' && e.key !== 'F7') return
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return
      if (
        closeFlow === 'reviewing-saving'
        || closeFlow === 'reviewing-running'
      ) {
        e.preventDefault()
        return
      }
      e.preventDefault()
      e.stopPropagation()
      handleCloseFlowReview()
    }
    // ``capture: true`` so we see the event before TipTap / anything
    // else can swallow it. Removed on unmount so navigation away
    // doesn't leak the listener.
    window.addEventListener('keydown', handler, true)
    return () => window.removeEventListener('keydown', handler, true)
  }, [parsedFileId, closeFlow, handleCloseFlowReview])

  const returnToEditorFromCloseFlow = useCallback(() => {
    // Abort the spell-check-only request if one is in flight — the
    // reviewer asked to go back to the editor, no point finishing a
    // request whose results we won't show.
    reviewAbortRef.current?.abort()
    reviewAbortRef.current = null
    setCloseFlow('idle')
    setCloseFlowError(null)
    setCloseFlowReviewResults([])
  }, [])

  // Load Rule Profiles for CE Support
  const loadRulesConfig = useCallback(async () => {
    if (!parsedProjectId) return
    try {
      const res = await apiClient.get(`/projects/${parsedProjectId}/language-rules`)
      setAvailableProfiles(res.data.available_profiles || {})
      setActiveRulesConfig(res.data.active_rules || null)
      if (res.data.active_rules?.profile_key) {
        setSelectedProfileKey(res.data.active_rules.profile_key)
      }
    } catch (err) {
      console.error('Failed to load language rules:', err)
    }
  }, [parsedProjectId])

  // Comments load through useCommentsQuery on mount; no explicit refetch here.
  useEffect(() => {
    initJob()
    loadRulesConfig()
  }, [initJob, loadRulesConfig])

  // ``?tab=typo`` deep link — the background-spell-check overlay's
  // Review Findings action navigates here with this query string. Set
  // it on mount so the user lands directly on the Spell Check chip
  // instead of the default "All" view. Only honoured once on initial
  // mount so a user's manual chip click isn't overwritten by a stale
  // URL param.
  const _tabQueryHandled = useRef(false)
  useEffect(() => {
    if (_tabQueryHandled.current) return
    const tab = searchParams.get('tab')
    if (!tab) return
    const ALLOWED = new Set([
      'all', 'grammar', 'spelling', 'sentence', 'bias', 'typo',
      'hyphenation', 'abbreviations', 'medical_terms', 'genus_species',
      'comments', 'rules', 'ignored',
    ])
    if (ALLOWED.has(tab)) {
      setActiveRightTab(tab as any)
      _tabQueryHandled.current = true
    }
  }, [searchParams])

  // Scroll active finding card into view when selectedFindingId changes
  useEffect(() => {
    if (selectedFindingId && cardRefs.current[selectedFindingId]) {
      cardRefs.current[selectedFindingId]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    }
  }, [selectedFindingId])

  // In-flight decide requests. Prevents the common "I clicked Accept
  // but nothing happened, so I clicked again" failure mode we saw in
  // nginx logs (five back-to-back POSTs to the same finding id within
  // 18 seconds). Every pending decide is tracked here; the Accept /
  // Edit / Highlight / Ignore buttons check this set to disable
  // themselves until the backend confirms.
  const [savingFindingIds, setSavingFindingIds] = useState<Set<number>>(new Set())
  const isFindingSaving = useCallback(
    (id: number) => savingFindingIds.has(id),
    [savingFindingIds],
  )

  // Bulk-selection state. A single Set is shared across every card so
  // category-level ``Accept Selected`` / ``Ignore Selected`` can
  // aggregate choices across multiple group cards (useful when a
  // reviewer wants to Accept, say, every pending first-use definition
  // across three different abbreviations). Rows know they are selected
  // when their ``f.id`` is in the Set; actions dispatch with the
  // intersection of the Set and the current category's pending IDs.
  const [selectedFindingIds, setSelectedFindingIds] = useState<Set<number>>(new Set())
  const toggleFindingSelection = useCallback((id: number) => {
    setSelectedFindingIds(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])
  const addFindingsToSelection = useCallback((ids: number[]) => {
    setSelectedFindingIds(prev => {
      const next = new Set(prev)
      for (const id of ids) next.add(id)
      return next
    })
  }, [])
  const removeFindingsFromSelection = useCallback((ids: number[]) => {
    setSelectedFindingIds(prev => {
      const next = new Set(prev)
      for (const id of ids) next.delete(id)
      return next
    })
  }, [])
  const clearSelection = useCallback(() => setSelectedFindingIds(new Set()), [])

  // Undo / Redo in the editor reached decisions made from the tabs:
  // put each finding back (revert) or decide it again (reapply), locally
  // at once and on the server in order behind any decide still in flight.
  applyHistoryOutcomeRef.current = (o: HistoryOutcome) => {
    const moves = [
      ...o.revert.map((c) => ({ c, status: c.from, text: null as string | null | undefined })),
      ...o.reapply.map((c) => ({ c, status: c.to, text: c.editedText })),
    ]
    if (!moves.length) return
    const bucket = (s: string) =>
      s === 'accepted' ? 'accepted_count' : s === 'edited' ? 'edited_count' : s === 'rejected' ? 'rejected_count' : null
    setFindings((prev) =>
      prev.map((f) => {
        const m = moves.filter((x) => x.c.id === f.id).pop()
        return m ? { ...f, status: m.status, edited_text: m.status === 'edited' ? (m.text ?? f.edited_text) : f.edited_text } : f
      }),
    )
    setJob((prev) => {
      if (!prev) return prev
      const next: any = { ...prev }
      for (const m of moves) {
        const fromStatus = m.status === m.c.from ? m.c.to : m.c.from
        const out = bucket(fromStatus)
        const inn = bucket(m.status)
        if (out) next[out] = Math.max(0, (next[out] || 0) - 1)
        if (inn) next[inn] = (next[inn] || 0) + 1
      }
      return next
    })
    for (const m of moves) {
      const id = m.c.id
      const current = m.status === m.c.from ? m.c.to : m.c.from
      chainFindingWrite(id, async () => {
        try {
          // back to pending first, then to the wanted status
          if (current === 'highlighted') await apiClient.post(`/language-edit/findings/${id}/unhighlight`)
          else if (current !== 'pending') await apiClient.post(`/language-edit/findings/${id}/restore`)
          if (m.status !== 'pending') {
            await apiClient.post(`/language-edit/findings/${id}/decide`, {
              status: m.status,
              edited_text: m.status === 'edited' ? (m.text ?? undefined) : undefined,
              reviewer: 'editor',
            })
          }
        } catch (err) {
          console.warn('Could not save the undone / redone decision', id, err)
        }
      })
    }
    if (o.revert.length) {
      toast.info(`Undo: ${o.revert.length} finding${o.revert.length === 1 ? '' : 's'} back in the tab`)
    } else {
      toast.info(`Redo: ${o.reapply.length} finding${o.reapply.length === 1 ? '' : 's'} applied again`)
    }
  }

  // Handle Finding Decision
  //
  // ``Ignore`` is now a single action — the backend defaults scope to
  // 'once' when none is provided and never cascades without an
  // explicit 'always' payload (dormant path kept for restore + any
  // pre-existing 'always' rows).
  const handleDecide = async (
    findingId: number,
    status: 'accepted' | 'edited' | 'rejected' | 'highlighted',
  ) => {
    // Duplicate-click guard: if a prior click's POST is still in
    // flight for this finding, drop the new click. Browser Network
    // tab shows one request, server receives one write, counters
    // move once.
    if (savingFindingIds.has(findingId)) return
    const finding = findings.find(f => f.id === findingId)
    // Idempotency guard: if the finding is already in the requested
    // state (a stale click on an already-handled card can reach this
    // path during a re-analysis state-replace), skip. No visible UI
    // change expected; the server shouldn't get the same decision
    // twice. ``edited`` always re-submits because the editor may
    // have entered new ``edited_text`` since the last save.
    if (finding && finding.status === status && status !== 'edited') return
    const editedText = editedInputs[findingId] ?? finding?.suggestion ?? ''

    setSavingFindingIds(prev => {
      const next = new Set(prev)
      next.add(findingId)
      return next
    })

    // ── Snapshot for rollback on backend failure ────────────────────
    const prevStatus = finding?.status
    const prevEditedText = finding?.edited_text
    const prevJobSnapshot = job
      ? {
          accepted_count: job.accepted_count,
          edited_count: job.edited_count,
          rejected_count: job.rejected_count,
          total_findings: job.total_findings,
        }
      : null

    // ── OPTIMISTIC UPDATES — apply before the network hop so the
    //    reviewer sees the accepted / edited / highlighted / ignored
    //    change immediately. The backend confirmation still arrives
    //    asynchronously; the Accept button keeps its spinner until
    //    then. On failure the catch block rolls every bit of this
    //    back.

    // 1) Editor replacement / highlight overlay — must NOT wait on the
    //    HTTP round-trip or the server-side AB re-analysis (which can
    //    take seconds on large documents). The reviewer sees the
    //    document mutate the moment they click.
    let editorMutated = false
    if (editorRef.current && finding && status !== 'rejected') beginDecisionEdit()
    if (editorRef.current && finding) {
      const occ: Occurrence = {
        para_index: finding.para_index,
        match_start: finding.start_offset,
        match_end: finding.end_offset,
        surface: finding.original_text,
        category: finding.category,
      }
      try {
        if (status === 'highlighted') {
          editorMutated = editorRef.current.replaceOccurrence(
            occ, '', replaceOptionsFor('highlighted', false),
          ) !== false
        } else if (status === 'accepted' || status === 'edited') {
          const repText = status === 'edited' ? editedText : (finding.suggestion || '')
          // Honor the editor's TC toggle: ON ⇒ record a del+ins pair so the
          // original stays visible as a tracked deletion and the new text is
          // an identifiable insertion; OFF ⇒ plain in-place replace.
          editorMutated = editorRef.current.replaceOccurrence(
            occ, repText, replaceOptionsFor(status, isTrackChangesEnabled()),
          ) !== false
        }
      } catch {
        // replaceOccurrence throws should not block the decide call —
        // the server still owns the authoritative state. Continue.
        editorMutated = false
      }
      if (editorMutated && prevStatus) {
        recordDecisionEdit([{
          id: findingId,
          from: prevStatus,
          to: status,
          editedText: status === 'edited' ? editedText : finding.edited_text,
        }])
      }
    }

    // 2) Optimistically update the finding so the sidebar card
    //    transitions out of pending at the same moment. The real
    //    backend response may replace this later with a full
    //    re-analysed list (AB only).
    setFindings(prev =>
      prev.map(f => (f.id === findingId
        ? { ...f, status, edited_text: editedText }
        : f))
    )

    // 3) Optimistic job-counter delta so the header progress bar
    //    moves instantly. The backend's refreshed job counters still
    //    overwrite this when they arrive.
    setJob(prev => {
      if (!prev) return prev
      let accepted = prev.accepted_count
      let edited = prev.edited_count
      let rejected = prev.rejected_count
      if (prevStatus === 'accepted') accepted--
      if (prevStatus === 'edited') edited--
      if (prevStatus === 'rejected') rejected--
      if (status === 'accepted') accepted++
      if (status === 'edited') edited++
      if (status === 'rejected') rejected++
      return { ...prev, accepted_count: accepted, edited_count: edited, rejected_count: rejected }
    })

    if (editingFindingId === findingId) {
      setEditingFindingId(null)
    }

    try {
      const decideCall = chainFindingWrite(findingId, () => apiClient.post(`/language-edit/findings/${findingId}/decide`, {
        status,
        edited_text: status === 'edited' ? editedText : undefined,
        reviewer: 'editor',
      }))
      const resp = (await decideCall) as any

      // AB Accept / Edit triggers a server-side re-analysis
      // (``_reanalyze_abbreviations_for_job``). The response carries
      // ``reanalyzed: true`` and a refreshed ``findings`` list.
      // Replace local state atomically so group cards reflect the
      // post-edit document — unchanged pending AB rows keep their
      // ids (the diff-based re-analysis preserves them), so the
      // user's current card references stay valid. Non-AB decides
      // leave the optimistic patch untouched.
      const refreshed = (resp?.data && Array.isArray((resp.data as any).findings))
        ? ((resp.data as any).findings as Finding[])
        : null
      if (refreshed) {
        setFindings(refreshed)
      }

      // Trust the backend's job counters whenever they come back so
      // the dashboard stays accurate after re-analysis.
      const refreshedJob = (resp?.data && (resp.data as any).job) || null
      if (refreshedJob) {
        setJob(prev => prev ? {
          ...prev,
          total_findings: refreshedJob.total_findings ?? prev.total_findings,
          accepted_count: refreshedJob.accepted_count ?? prev.accepted_count,
          edited_count: refreshedJob.edited_count ?? prev.edited_count,
          rejected_count: refreshedJob.rejected_count ?? prev.rejected_count,
        } : prev)
      }

      toast.success(status === 'rejected' ? 'Ignored' : `Finding ${status}`)
    } catch (err) {
      // ── Rollback every optimistic mutation so the UI matches the
      //    unchanged server state and the reviewer can retry. ──
      // 1) Finding status reverts to its prior value.
      setFindings(prev =>
        prev.map(f =>
          f.id === findingId
            ? { ...f, status: prevStatus as Finding['status'], edited_text: prevEditedText }
            : f,
        ),
      )
      // 2) Job counters revert to their pre-click snapshot.
      if (prevJobSnapshot) {
        setJob(prev => prev ? { ...prev, ...prevJobSnapshot } : prev)
      }
      // 3) Editor replacement revert via the TipTap history. We only
      //    call undo when the optimistic replace actually mutated the
      //    doc (replaceOccurrence returned truthy). The duplicate-
      //    click guard above means no other finding's transaction can
      //    have been interleaved between our dispatch and this
      //    rollback, so the TipTap history's last entry IS our
      //    transaction and ``undo()`` reverses exactly it.
      if (editorMutated) {
        try {
          editorRef.current?.editor?.commands?.undo?.()
        } catch {
          // Nothing more we can do — reviewer sees the toast; they
          // can use the editor's native Undo or re-trigger the
          // analyse to resync.
        }
      }
      toast.error(getApiErrorMessage(err, 'Failed to save decision'))
    } finally {
      // Always clear the in-flight marker so retries and subsequent
      // actions are possible whether the call succeeded or failed.
      setSavingFindingIds(prev => {
        if (!prev.has(findingId)) return prev
        const next = new Set(prev)
        next.delete(findingId)
        return next
      })
    }
  }

  // ── Restore (Ignored Terms → Pending) ───────────────────────────
  // Reverses an earlier Ignore decision. On an Ignore Once row this is
  // a single-finding flip; on an Ignore Always row the backend cascade-
  // restores every sibling that shares (rule_id, original_text). The
  // caller (the Ignored Terms panel's Restore button) decides whether
  // to open a confirmation modal first — see ``requestRestore`` below.
  const executeRestore = useCallback(async (finding: Finding) => {
    if (restoringFindingIds.has(finding.id)) return
    setRestoringFindingIds(prev => {
      const next = new Set(prev)
      next.add(finding.id)
      return next
    })
    try {
      const resp = await apiClient.post(`/language-edit/findings/${finding.id}/restore`)
      const data = resp?.data as any
      // Preferred shape when the cascade touched more than one row: the
      // backend sends ``findings`` for atomic client-side replace.
      if (Array.isArray(data?.findings)) {
        setFindings(data.findings as Finding[])
      } else if (data?.finding) {
        setFindings(prev =>
          prev.map(f => (f.id === data.finding.id ? (data.finding as Finding) : f)),
        )
      } else {
        // Minimal fallback — just flip our local state. Covers the case
        // where the backend returned an older shape (shouldn't happen
        // but keeps the UI consistent).
        setFindings(prev =>
          prev.map(f => (f.id === finding.id
            ? { ...f, status: 'pending', reviewer: undefined, decided_at: undefined, ignore_scope: null }
            : f)),
        )
      }
      if (data?.job) {
        setJob(prev => prev ? {
          ...prev,
          total_findings: data.job.total_findings ?? prev.total_findings,
          accepted_count: data.job.accepted_count ?? prev.accepted_count,
          edited_count: data.job.edited_count ?? prev.edited_count,
          rejected_count: data.job.rejected_count ?? prev.rejected_count,
        } : prev)
      }
      const restoredCount = Array.isArray(data?.restored_ids) ? data.restored_ids.length : 1
      toast.success(
        restoredCount > 1
          ? `Restored ${restoredCount} findings to pending`
          : 'Finding restored to pending',
      )
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to restore finding'))
    } finally {
      setRestoringFindingIds(prev => {
        if (!prev.has(finding.id)) return prev
        const next = new Set(prev)
        next.delete(finding.id)
        return next
      })
    }
  }, [restoringFindingIds])

  // Entry point used by the Ignored Items panel. Always a single-row
  // restore now — the UI no longer surfaces Ignore Always, so there's
  // no cascade to confirm. The backend still cascade-restores any
  // pre-existing 'always'-scoped sibling rows if a legacy database
  // carried them; the response's ``findings`` array is applied
  // atomically either way.
  const requestRestore = useCallback((finding: Finding) => {
    executeRestore(finding)
  }, [executeRestore])

  const isRestoringFinding = useCallback(
    (id: number) => restoringFindingIds.has(id),
    [restoringFindingIds],
  )

  // Category-level bulk decide. Calls the single-shot
  // ``POST /jobs/{job_id}/batch-decide`` endpoint which wraps every
  // row in one DB transaction and runs the AB re-analysis AT MOST
  // once per batch (regardless of how many AB findings are in the
  // list). The frontend applies the editor replacements optimistically
  // before the network hop so bulk Accept feels instant for the
  // reviewer; on partial failure the failed ids are rolled back
  // individually and reported in a toast.
  //
  // ``onlyPending`` is enforced client-side AND server-side: the
  // helper filters ``ids`` through ``findings`` first, and the
  // backend additionally skips any row whose status is already
  // accepted/edited/rejected (``already_resolved`` in the ``failed``
  // list of the response).
  const handleBulkDecide = async (
    ids: number[],
    status: 'accepted' | 'rejected',
  ) => {
    if (!job?.job_id) return
    // Resolve the ids against current findings — skip anything
    // already decided, already saving, or absent from state.
    const targets = findings.filter(
      (f) =>
        ids.includes(f.id) &&
        f.status !== 'accepted' &&
        f.status !== 'edited' &&
        f.status !== 'rejected' &&
        !savingFindingIds.has(f.id),
    )
    if (targets.length === 0) {
      toast.info('No pending findings selected.')
      return
    }

    // Mark every target as in-flight so individual cards show the
    // Saving… spinner for the duration of the batch call.
    const targetIds = new Set(targets.map((f) => f.id))
    setSavingFindingIds((prev) => {
      const next = new Set(prev)
      for (const id of targetIds) next.add(id)
      return next
    })

    // Snapshot for rollback on failure.
    const prevStatuses = new Map(targets.map((f) => [f.id, f.status]))
    const prevEdited = new Map(targets.map((f) => [f.id, f.edited_text]))
    const prevJob = job
      ? { ...job }
      : null

    // ── Optimistic updates ─────────────────────────────────────────
    // Editor replacements for every accepted target, applied in
    // document order so earlier changes don't shift later ranges.
    if (status === 'accepted' && editorRef.current) {
      const sorted = [...targets].sort((a, b) => {
        if (a.para_index !== b.para_index) return a.para_index - b.para_index
        return a.start_offset - b.start_offset
      })
      // Apply from LAST to FIRST so each replacement's offsets stay
      // valid: later positions don't get disturbed by earlier text
      // length changes.
      for (const f of [...sorted].reverse()) {
        try {
          beginDecisionEdit()
          const ok = editorRef.current.replaceOccurrence(
            {
              para_index: f.para_index,
              match_start: f.start_offset,
              match_end: f.end_offset,
              surface: f.original_text,
              category: f.category,
            },
            f.suggestion || '',
            replaceOptionsFor('accepted', isTrackChangesEnabled()),
          )
          // one undo step per finding: Ctrl+Z brings them back one by one
          if (ok !== false) recordDecisionEdit([{ id: f.id, from: f.status, to: 'accepted' }])
        } catch {
          // Single-replace failures are non-fatal; the backend still
          // owns the authoritative state and will report any issues
          // in the ``failed`` list.
        }
      }

      // QA #23: after a single Accept, scroll the editor back to the
      // affected range and paint it with the reference-highlight so
      // the user can visually verify the change without having to
      // scroll or re-locate the spot. Deliberately scoped to single-
      // target Accepts — batch Accept would scroll chaotically. The
      // ``requestAnimationFrame`` defers one tick so the editor has
      // committed its DOM re-render before we compute client rects.
      if (targets.length === 1 && targets[0]) {
        const t = targets[0]
        const sugLen = (t.suggestion || '').length
        const origLen = (t.original_text || '').length
        // With Track Changes ON the original stays as <del> and the
        // suggestion lands as <ins> — visible span covers both halves.
        // Without TC it's a pure in-place swap of length sugLen.
        const visibleLen = isTrackChangesEnabled()
          ? origLen + sugLen
          : Math.max(sugLen, origLen)
        requestAnimationFrame(() => {
          scrollEditorToParaIndex(
            t.para_index,
            t.start_offset,
            t.start_offset + visibleLen,
          )
        })
      }
    }

    // Finding state: flip every target to the new status.
    setFindings((prev) =>
      prev.map((f) => (targetIds.has(f.id) ? { ...f, status } : f)),
    )

    try {
      const batchCall = apiClient.post(
        `/language-edit/jobs/${job.job_id}/batch-decide`,
        {
          status,
          decisions: targets.map((f) => ({ finding_id: f.id })),
        },
      )
      // an undo of one of these waits for the batch to be saved first
      for (const f of targets) {
        findingWritesRef.current.set(f.id, batchCall.catch(() => undefined))
      }
      const resp = await batchCall
      const data: any = resp?.data || {}
      const processed: number[] = Array.isArray(data.processed) ? data.processed : []
      const failedList: Array<{ finding_id: number; reason: string }> =
        Array.isArray(data.failed) ? data.failed : []
      const refreshed: Finding[] | null = Array.isArray(data.findings)
        ? (data.findings as Finding[])
        : null
      const refreshedJob = data.job || null

      // Backend's refreshed findings take precedence over the
      // optimistic patch when an AB re-analysis ran.
      if (refreshed) {
        setFindings(refreshed)
      } else if (failedList.length > 0) {
        // Roll back only the failed subset — processed ones stay
        // in their new status from the optimistic patch above.
        const failedIds = new Set(failedList.map((x) => x.finding_id))
        setFindings((prev) =>
          prev.map((f) =>
            failedIds.has(f.id)
              ? {
                  ...f,
                  status: (prevStatuses.get(f.id) as Finding['status']) || f.status,
                  edited_text: prevEdited.get(f.id) ?? f.edited_text,
                }
              : f,
          ),
        )
      }
      if (refreshedJob) {
        setJob((prev) =>
          prev
            ? {
                ...prev,
                total_findings:
                  refreshedJob.total_findings ?? prev.total_findings,
                accepted_count:
                  refreshedJob.accepted_count ?? prev.accepted_count,
                edited_count:
                  refreshedJob.edited_count ?? prev.edited_count,
                rejected_count:
                  refreshedJob.rejected_count ?? prev.rejected_count,
              }
            : prev,
        )
      }
      // Drop the bulk selection — everyone's been actioned.
      clearSelection()
      const pLabel = status === 'accepted' ? 'accepted' : 'ignored'
      if (failedList.length === 0) {
        toast.success(`${processed.length} finding${processed.length === 1 ? '' : 's'} ${pLabel}`)
      } else {
        toast.info(
          `${processed.length} ${pLabel}; ${failedList.length} skipped (${failedList
            .map((x) => x.reason)
            .filter((v, i, a) => a.indexOf(v) === i)
            .join(', ')})`,
        )
      }
    } catch (err) {
      // Full rollback: restore every target's prior status + the job
      // counter snapshot. Editor changes are reverted via TipTap's
      // undo (one call per replacement).
      setFindings((prev) =>
        prev.map((f) =>
          targetIds.has(f.id)
            ? {
                ...f,
                status: (prevStatuses.get(f.id) as Finding['status']) || f.status,
                edited_text: prevEdited.get(f.id) ?? f.edited_text,
              }
            : f,
        ),
      )
      if (prevJob) {
        setJob((prev) =>
          prev
            ? {
                ...prev,
                accepted_count: prevJob.accepted_count,
                edited_count: prevJob.edited_count,
                rejected_count: prevJob.rejected_count,
                total_findings: prevJob.total_findings,
              }
            : prev,
        )
      }
      if (status === 'accepted' && editorRef.current?.editor?.commands?.undo) {
        for (let i = 0; i < targets.length; i++) {
          try {
            editorRef.current.editor.commands.undo()
          } catch {
            break
          }
        }
      }
      toast.error(getApiErrorMessage(err, 'Bulk action failed'))
    } finally {
      setSavingFindingIds((prev) => {
        if (!targetIds.size) return prev
        const next = new Set(prev)
        for (const id of targetIds) next.delete(id)
        return next
      })
    }
  }

  // Batch Accept All
  const handleAcceptAll = async () => {
    // Skip advisory-identity findings — they have no replacement to
    // apply, so "Accept" is meaningless. An advisory finding that
    // happens to carry a real text change would fall through this
    // filter and still be accepted. They remain pending until the
    // reviewer explicitly Highlights or Ignores them.
    const pending = findings.filter(f => f.status === 'pending' && !isAdvisoryIdentity(f))
    if (pending.length === 0) {
      toast.info('No pending findings to accept.')
      return
    }

    for (const f of pending) {
      await handleDecide(f.id, 'accepted')
    }
    toast.success(`Accepted all ${pending.length} findings!`)
  }

  // Batch Highlight All Pending
  const handleHighlightAll = async () => {
    const pending = findings.filter(f => f.status === 'pending')
    if (pending.length === 0) {
      toast.info('No pending findings to highlight.')
      return
    }

    for (const f of pending) {
      await handleDecide(f.id, 'highlighted')
    }
    toast.success(`Highlighted all ${pending.length} pending findings!`)
  }

  // Export Redlined DOCX
  const handleExportRedline = async () => {
    if (!job?.job_id) return
    setExporting(true)
    try {
      const response = await apiClient.post(
        `/language-edit/jobs/${job.job_id}/export`,
        {},
        { responseType: 'blob' }
      )

      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      const stem = (fileName || `file_${parsedFileId ?? ''}`).replace(/\.[^/.]+$/, '')
      link.setAttribute('download', `${stem}_redline.docx`)
      document.body.appendChild(link)
      link.click()
      link.remove()

      toast.success('Redlined DOCX exported!')
    } catch (err) {
      toast.error('Failed to export redlined DOCX.')
    } finally {
      setExporting(false)
    }
  }

  // Save Rule Configuration to CE Support
  const handleSaveRulesToCESupport = async () => {
    if (!parsedProjectId || !activeRulesConfig) return
    setSavingRules(true)
    try {
      await apiClient.post(`/projects/${parsedProjectId}/language-rules`, {
        profile_key: selectedProfileKey,
        rules: activeRulesConfig.rules,
        variant_to_canonical: activeRulesConfig.variant_to_canonical,
        profile_name: activeRulesConfig.name
      })
      // Re-fetch so ``activeRulesConfig`` picks up the just-saved
      // ``is_user_selected: true`` + any server-side reconciliation
      // (document_variant, profile_keys ordering). The editorial-style
      // badge next to the filename is derived from this config and
      // would otherwise stay stale until the next full page load.
      await loadRulesConfig()
      toast.success('Language rules saved to project CE support directory!')
    } catch (err) {
      toast.error('Failed to save language rules.')
    } finally {
      setSavingRules(false)
    }
  }

  // Map findings to editor occurrences.
  //
  // Decoration lifecycle, scoped per finding (per-finding — this is why we
  // don't throw out the whole occurrence array when a single finding is
  // resolved; term highlights and other unrelated findings keep their
  // decorations because their `surface` is untouched):
  //   * pending / highlighted → decorate the original word.
  //   * edited → decorate the user's new text (the original is no longer in
  //     the document). Without this swap OccurrenceHighlight can't locate
  //     the surface and the user perceives the highlight as "disappeared"
  //     even though the finding is still live.
  //   * accepted → replaceOccurrence left `<del>` on the old span and
  //     inserted `<ins>` for the new text; OccurrenceHighlight already
  //     skips any range covered by `<del>`. We clear surface to make this
  //     explicit (the plugin treats empty surfaces as "no decoration").
  //   * rejected → user has dismissed this finding; clear surface so just
  //     this one's decoration is removed, no index renumbering.
  //
  // We keep this array index-aligned with `findings`: the decoration's
  // data-occ-index comes from this array's position, and handleOccurrenceClick
  // looks up `findings[idx]` to find the matching card.
  const editorOccurrences = useMemo(() => {
    return findings.map((f) => {
      let surface = f.original_text
      if (f.status === 'edited') {
        surface = f.edited_text || f.suggestion || f.original_text
      } else if (f.status === 'accepted' || f.status === 'rejected') {
        surface = ''
      }
      return {
        para_index: f.para_index,
        match_start: f.start_offset,
        match_end: f.end_offset,
        surface,
        category: f.category,
      } as Occurrence
    })
  }, [findings])

  const selectedOccurrenceIndex = useMemo(() => {
    if (selectedFindingId === null) return -1
    return findings.findIndex((f) => f.id === selectedFindingId)
  }, [findings, selectedFindingId])

  // Which occurrence categories the editor should paint highlights for,
  // driven by the sidebar category badge.
  //   * ``null`` ⇒ no filter (All) — the OccurrenceHighlight plugin
  //     reverts to its historical "decorate everything" behaviour.
  //   * array ⇒ only occurrences whose ``category`` is in the list get
  //     a decoration. Buckets mirror the sidebar's own category groups
  //     (Hyphenated Words absorbs legacy ``compounds`` / ``compound``;
  //     Inclusive folds in ``article`` and the term-matcher category
  //     ``term`` so clicking Inclusive highlights match the
  //     ``inclusiveFindings`` filter).
  //   * ``[]`` ⇒ hide every finding highlight (Comments / Rules tabs
  //     have no occurrence-backed highlights of their own; Comment
  //     marks remain visible because they live in document content,
  //     not in this decoration set).
  //
  // Filtering happens inside the ProseMirror plugin, so switching tabs
  // only triggers a decoration recompute — the document is not
  // reloaded, findings/statuses/counts are untouched, and Accept /
  // Edit / Highlight / Ignore keep their existing wiring (clicks still
  // land on ``findings[idx]`` via the decoration's ``data-occ-index``).
  const allowedOccurrenceCategories = useMemo<string[] | null>(() => {
    switch (activeRightTab) {
      case 'all':
        return null
      case 'grammar':
        return ['grammar']
      case 'spelling':
        return ['spelling']
      case 'sentence':
        return ['sentence']
      case 'typo':
        return ['typo']
      case 'hyphenation':
        return ['hyphenation', 'compounds', 'compound']
      case 'abbreviations':
        return ['abbreviations']
      case 'medical_terms':
        return ['medical_terms']
      case 'genus_species':
        return ['genus_species']
      case 'bias':
        return ['bias', 'article', 'term']
      case 'comments':
      case 'rules':
      case 'ignored':
        return []
      default:
        return null
    }
  }, [activeRightTab])

  // Direct scroll-to-span via the OccurrenceHighlight decoration's data-occ-index
  // attribute. This bypasses the WysiwygEditor useEffect roundtrip (which can
  // miss when selectedFindingId doesn't change value or when the found block
  // isn't a <p>/<h*>), so clicking any finding card reliably focuses its span.
  const focusOccurrenceInEditor = useCallback((findingId: number) => {
    const occIdx = findings.findIndex(ff => ff.id === findingId)
    if (occIdx < 0) return
    // Clicking a finding supersedes the "First Occurrence · Reference"
    // highlight — the user is moving focus to a real finding row.
    const ed: any = editorRef.current?.editor
    if (ed && !ed.isDestroyed) {
      ed.view.dispatch(ed.state.tr.setMeta(referenceHighlightKey, null))
    }
    const tryScroll = () => {
      const editorDom = (editorRef.current?.editor as any)?.view?.dom as HTMLElement | undefined
      if (!editorDom) return false
      const el = editorDom.querySelector<HTMLElement>(`[data-occ-index="${occIdx}"]`)
      if (!el) return false
      scrollRectIntoEditorCenter(editorDom, el.getBoundingClientRect())
      return true
    }
    // Two RAFs: first lets React commit, second lets ProseMirror re-render decorations.
    requestAnimationFrame(() => {
      if (tryScroll()) return
      requestAnimationFrame(() => { tryScroll() })
    })
  }, [findings])

  // Scroll the editor to a DOCX paragraph / character range. Used by
  // the AB02 + AB04 "First Occurrence" reference rows, which carry no finding
  // id (so ``focusOccurrenceInEditor`` can't be used). We walk the
  // TipTap doc for a block whose ``paraIdx`` attribute matches the
  // DOCX para, resolve ProseMirror positions for ``[startOffset,
  // endOffset)``, build a DOM Range spanning that exact text, and
  // centre its bounding rect in the editor's scroll container —
  // emulating Word's Find navigation. No highlight, selection, or
  // decoration is applied.
  const scrollEditorToParaIndex = useCallback(
    (paraIndex: number, startOffset?: number, endOffset?: number) => {
      const ed: any = editorRef.current?.editor
      if (!ed || ed.isDestroyed) return
      const doc = ed.state.doc
      let blockPos: number | null = null
      let blockSize = 0
      doc.descendants((node: any, pos: number) => {
        if (blockPos !== null) return false
        if (
          node.isBlock &&
          (node.type.name === 'paragraph' || node.type.name.startsWith('heading'))
        ) {
          const raw = node.attrs?.paraIdx
          const pi = raw != null ? parseInt(String(raw), 10) : NaN
          if (Number.isFinite(pi) && pi === paraIndex) {
            blockPos = pos
            blockSize = node.content.size
            return false
          }
        }
        return true
      })
      if (blockPos === null) return

      const clampedStart = Math.max(0, Math.min(blockSize, startOffset ?? 0))
      const clampedEnd =
        endOffset != null
          ? Math.max(clampedStart, Math.min(blockSize, endOffset))
          : clampedStart
      const fromPos = blockPos + 1 + clampedStart
      const toPos = blockPos + 1 + clampedEnd
      const editorDom = ed.view.dom as HTMLElement

      // Paint the reference range with the same visual as a selected
      // finding (green outline + fill) so clicking the "First Definition
      // · Reference" row surfaces the exact phrase exactly like clicking
      // a Repeated Definition row does. ``null`` signals "no target"
      // and is used by focusOccurrenceInEditor to clear it.
      if (clampedEnd > clampedStart) {
        ed.view.dispatch(
          ed.state.tr.setMeta(referenceHighlightKey, {
            paraIndex,
            startOffset: clampedStart,
            endOffset: clampedEnd,
          }),
        )
      } else {
        ed.view.dispatch(ed.state.tr.setMeta(referenceHighlightKey, null))
      }

      try {
        if (clampedEnd > clampedStart) {
          const fromInfo = ed.view.domAtPos(fromPos)
          const toInfo = ed.view.domAtPos(toPos)
          const range = document.createRange()
          range.setStart(fromInfo.node, fromInfo.offset)
          range.setEnd(toInfo.node, toInfo.offset)
          const rects = range.getClientRects()
          const rect = rects.length > 0 ? rects[0] : range.getBoundingClientRect()
          if (rect && (rect.width > 0 || rect.height > 0)) {
            scrollRectIntoEditorCenter(editorDom, rect)
            return
          }
        }
        const info = ed.view.domAtPos(fromPos)
        const el: Element | null =
          info?.node?.nodeType === Node.TEXT_NODE
            ? info.node.parentElement
            : (info?.node as Element)
        if (el) scrollRectIntoEditorCenter(editorDom, el.getBoundingClientRect())
      } catch {
        // Positions can briefly fall outside the mapped doc during
        // re-renders; swallow and let the next click retry.
      }
    },
    [],
  )

  // Close inline popover: clear state + input.
  const closeInlinePopover = useCallback(() => {
    setInlinePopover(null)
    setInlineInput('')
  }, [])

  // Apply the user's replacement text to the exact occurrence span in the editor.
  // Mutates the editor state (dirties it) but does NOT persist to DOCX — the user
  // must still click "Save Edits to DOCX".
  const applyInlineReplace = useCallback((rawText: string) => {
    if (!inlinePopover) return
    const target = findings.find(f => f.id === inlinePopover.findingId)
    if (!target) { closeInlinePopover(); return }
    const newText = rawText
    if (!newText || newText === target.original_text) { closeInlinePopover(); return }

    const occ: Occurrence = {
      para_index: target.para_index,
      match_start: target.start_offset,
      match_end: target.end_offset,
      surface: target.original_text,
      category: target.category,
    }
    // Honor the editor's TC toggle: ON ⇒ record a del+ins pair (same as the
    // sidebar Accept/Edit path and the editor's Backspace behavior), OFF ⇒
    // plain in-place replace that preserves surrounding marks without new
    // track-changes markup. The case-conversion buttons feed through this
    // same path, so UPPERCASE/lowercase/Title Case replacements are tracked
    // when TC is ON.
    beginDecisionEdit()
    const ok = editorRef.current?.replaceOccurrence(
      occ,
      newText,
      replaceOptionsFor('edited', isTrackChangesEnabled()),
    )
    if (!ok) {
      toast.error('Could not locate the exact text to replace. The document may have changed.')
      closeInlinePopover()
      return
    }
    recordDecisionEdit([{ id: target.id, from: target.status, to: 'edited', editedText: newText }])

    // Persist decision — non-blocking.
    chainFindingWrite(target.id, () => apiClient.post(`/language-edit/findings/${target.id}/decide`, {
      status: 'edited',
      edited_text: newText,
      reviewer: 'editor',
    })).catch(err => console.warn('Failed to persist edit decision:', err))

    // Mark this finding `edited` and record the new text. editorOccurrences
    // reads `edited_text` as the new decoration surface so the highlight
    // tracks onto the replacement, preserving navigation + status while
    // leaving unrelated findings' decorations untouched.
    //
    // Side-effect of status becoming 'edited': the finding drops out of
    // ``pendingFindings`` and therefore disappears from the sidebar
    // panel + chip counts in the same render. The DOM write above has
    // already succeeded (we returned early on falsy ``ok``) so the
    // card is only removed after a confirmed document replacement.
    const prevStatus = target.status
    setFindings(prev => prev.map(f => f.id === target.id
      ? { ...f, status: 'edited', edited_text: newText }
      : f
    ))

    // Mirror handleDecide's counter update so the header's "N of M
    // resolved" progress moves immediately. Decrement the old bucket
    // first (in case this finding was already resolved and is being
    // re-edited), then increment edited.
    setJob(prev => {
      if (!prev) return prev
      let accepted = prev.accepted_count
      let edited = prev.edited_count
      let rejected = prev.rejected_count
      if (prevStatus === 'accepted') accepted = Math.max(0, accepted - 1)
      if (prevStatus === 'edited') edited = Math.max(0, edited - 1)
      if (prevStatus === 'rejected') rejected = Math.max(0, rejected - 1)
      edited += 1
      return { ...prev, accepted_count: accepted, edited_count: edited, rejected_count: rejected }
    })

    toast.success('Replaced')
    closeInlinePopover()
  }, [inlinePopover, findings, closeInlinePopover, beginDecisionEdit, recordDecisionEdit, chainFindingWrite])

  // Bi-directional click: when user clicks an occurrence in WysiwygEditor canvas,
  // (a) select the matching sidebar card, (b) open the inline edit popover.
  const handleOccurrenceClick = useCallback((idx: number) => {
    const target = findings[idx]
    if (!target) return
    setSelectedFindingId(target.id)
    // Map finding categories to the tab that now holds them:
    //   * Legacy 'compounds' / 'compound' (pre-merge analyze runs)
    //     share the Hyphenated Words tab.
    //   * 'term' and 'article' were folded into the Inclusive tab
    //     ('bias'), so a click on a term-list highlight or an article
    //     finding selects Inclusive instead of a now-removed tab.
    let resolvedCat = target.category
    if (resolvedCat === 'compounds' || resolvedCat === 'compound') {
      resolvedCat = 'hyphenation'
    } else if (resolvedCat === 'term' || resolvedCat === 'article') {
      resolvedCat = 'bias'
    }
    if (activeRightTab !== 'all' && ['grammar', 'spelling', 'sentence', 'bias', 'typo', 'hyphenation', 'abbreviations', 'medical_terms', 'genus_species'].includes(resolvedCat)) {
      setActiveRightTab(resolvedCat as any)
    }

    // Advisory-identity findings have no replacement to propose — skip
    // the inline "Edit occurrence" popover (it would show original ==
    // replacement, which is confusing). The card in the sidebar is
    // still selected so the reviewer can Highlight or Ignore. Advisory
    // findings that ship a real suggestion still open the popover.
    if (isAdvisoryIdentity(target)) return

    // Anchor the popover to the clicked span's rect. Two RAFs so ProseMirror
    // has finished its decoration render before we read the DOM.
    requestAnimationFrame(() => {
      const dom = (editorRef.current?.editor as any)?.view?.dom as HTMLElement | undefined
      const el = dom?.querySelector<HTMLElement>(`[data-occ-index="${idx}"]`)
      if (!el) return
      const r = el.getBoundingClientRect()
      setInlinePopover({
        findingId: target.id,
        originalText: target.original_text,
        anchor: { top: r.top, left: r.left, width: r.width, height: r.height },
      })
      // Case preservation: if the reviewer already hand-edited the text,
      // trust ``edited_text`` verbatim. Otherwise prefill with the rule's
      // suggestion reshaped to match the original's casing pattern (so
      // "The all" → suggestion "all the" becomes "All the", "THE ALL" →
      // "ALL THE", etc.). Fallback to original_text when there is no
      // suggestion at all.
      const rawInitial = target.edited_text || target.suggestion || target.original_text
      const initial = target.edited_text
        ? rawInitial
        : (target.suggestion
            ? matchCasePattern(target.suggestion, target.original_text)
            : rawInitial)
      setInlineInput(initial)
    })
  }, [findings, activeRightTab])

  // Esc closes popover; click outside the popover also closes.
  useEffect(() => {
    if (!inlinePopover) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.stopPropagation(); closeInlinePopover() }
    }
    const onPointerDown = (e: MouseEvent) => {
      const el = inlinePopoverRef.current
      if (el && !el.contains(e.target as Node)) {
        // Clicking another occurrence span will immediately re-open the popover
        // via handleOccurrenceClick, so this close + reopen is harmless.
        closeInlinePopover()
      }
    }
    window.addEventListener('keydown', onKey, true)
    window.addEventListener('mousedown', onPointerDown, true)
    return () => {
      window.removeEventListener('keydown', onKey, true)
      window.removeEventListener('mousedown', onPointerDown, true)
    }
  }, [inlinePopover, closeInlinePopover])

  // Category counts & filtered findings
  //
  // Resolved findings (status ∈ {accepted, edited, rejected}) drop out
  // of the display + chip counts the moment the status updates, so
  // clicking Accept / Edit / Replace / Ignore makes the card vanish
  // from the panel and the chip count decrements. Highlighted findings
  // stay visible — Highlight is not a resolution (matches the header's
  // "resolved" semantics which exclude highlighted).
  const pendingFindings = useMemo(
    () => findings.filter(f => f.status !== 'accepted' && f.status !== 'edited' && f.status !== 'rejected'),
    [findings],
  )
  const grammarFindings = useMemo(() => pendingFindings.filter(f => f.category === 'grammar'), [pendingFindings])
  const spellingFindings = useMemo(() => pendingFindings.filter(f => f.category === 'spelling'), [pendingFindings])
  // "Punctuation and Capitalization" is the display label — the chip
  // still keys off ``category === 'sentence'`` so the existing engine
  // and persisted findings stay untouched.
  const sentenceFindings = useMemo(() => pendingFindings.filter(f => f.category === 'sentence'), [pendingFindings])
  // Inclusive now folds in what used to be the standalone Terms chip:
  // both backend categories ``bias`` / ``article`` AND term-matcher
  // highlights (``category === 'term'`` or ``source === 'term'``) land
  // here so reviewers see one combined bucket. Rule IDs, actions and
  // review status are all preserved on each finding.
  const inclusiveFindings = useMemo(
    () => pendingFindings.filter(
      f => f.category === 'bias'
        || f.category === 'article'
        || f.category === 'term'
        || f.source === 'term',
    ),
    [pendingFindings],
  )
  const typoFindings = useMemo(() => pendingFindings.filter(f => f.category === 'typo'), [pendingFindings])
  // Hyphenation absorbs the old Compounds category (single tab per the
  // Option B merge). Legacy jobs persisted with category='compounds' /
  // 'compound' still show up here so previously-analysed documents keep
  // rendering their MC_COMPOUNDS findings without re-analyze.
  const hyphenationFindings = useMemo(
    () => pendingFindings.filter(f => f.category === 'hyphenation' || f.category === 'compounds' || f.category === 'compound'),
    [pendingFindings],
  )
  // Abbreviations workbook findings (abbreviations.py + LWW-NE rows
  // routed to 'abbreviations'). Distinct from Terms (term_matcher) and
  // Spell Check (typo) — these are workbook-driven expansions and
  // first-use enforcement.
  const abbreviationFindings = useMemo(
    () => pendingFindings.filter(f => f.category === 'abbreviations'),
    [pendingFindings],
  )
  // Medical Terminology workbook findings (medical_terms.py). Kept
  // separate from Terms so reviewers can triage medical vocabulary
  // independently of project-defined term lists.
  const medicalTermsFindings = useMemo(
    () => pendingFindings.filter(f => f.category === 'medical_terms'),
    [pendingFindings],
  )
  // Genus-Species workbook findings (genus_species.py). Separate chip
  // so reviewers can triage binomial-name issues (first-use expansion,
  // capitalisation, italic reminder, ambiguous abbreviation, Salmonella
  // serovar nomenclature) independently of the generic Medical
  // Terminology list.
  const genusSpeciesFindings = useMemo(
    () => pendingFindings.filter(f => f.category === 'genus_species'),
    [pendingFindings],
  )

  // Project-Specific Terms — new category populated by the backend
  // per-project detector. Configuration lives on the Project row;
  // the CE seeds via the dedicated endpoints and the sidebar surfaces
  // results. Chip visibility is gated on the PROJECT CONFIGURATION
  // (enabled + at least one term) — not on per-chapter finding
  // counts — so the CE always sees the chip while the feature is
  // active, even when the current chapter happens to have zero
  // matches. Field report: "the chip never appeared" — resolved by
  // dropping the ``findings.length > 0`` gate below.
  const projectSpecificFindings = useMemo(
    () => pendingFindings.filter(f => f.category === 'project_specific'),
    [pendingFindings],
  )
  // Full Project-Specific config: used both by the chip visibility
  // gate and by the inline Manage Terms panel. ``terms`` carries
  // ``{id, term, selected, preferred, case_insensitive, group?}``
  // mirroring the backend shape.
  type ProjectSpecificTerm = {
    id: string
    term: string
    selected: boolean
    preferred: boolean
    case_insensitive?: boolean
    group?: string | null
  }
  type ProjectSpecificConfig = {
    configured: boolean
    enabled: boolean
    label: string | null
    terms: ProjectSpecificTerm[]
  }
  const emptyProjectSpecificConfig: ProjectSpecificConfig = {
    configured: false, enabled: false, label: null, terms: [],
  }
  const [projectSpecificConfig, setProjectSpecificConfig] =
    useState<ProjectSpecificConfig>(emptyProjectSpecificConfig)
  const [projectSpecificSaving, setProjectSpecificSaving] = useState<boolean>(false)
  const [projectSpecificSeeding, setProjectSpecificSeeding] = useState<boolean>(false)
  const projectSpecificConfigured =
    projectSpecificConfig.configured && projectSpecificConfig.enabled

  const refreshProjectSpecificConfig = useCallback(async () => {
    if (!parsedProjectId) return
    try {
      const res = await apiClient.get(`/projects/${parsedProjectId}/project-specific`)
      const data = res.data as any
      // eslint-disable-next-line no-console
      console.info('[project_specific] config fetched', {
        configured: data?.configured,
        enabled: data?.enabled,
        terms: Array.isArray(data?.terms) ? data.terms.length : 0,
      })
      setProjectSpecificConfig({
        configured: Boolean(data?.configured),
        enabled: Boolean(data?.enabled),
        label: data?.label ?? null,
        terms: Array.isArray(data?.terms) ? data.terms as ProjectSpecificTerm[] : [],
      })
    } catch (err) {
      // eslint-disable-next-line no-console
      console.warn('[project_specific] config fetch failed', err)
      setProjectSpecificConfig(emptyProjectSpecificConfig)
    }
  }, [parsedProjectId])

  useEffect(() => { refreshProjectSpecificConfig() }, [refreshProjectSpecificConfig])

  const updateProjectSpecificTerm = useCallback(
    (id: string, patch: Partial<ProjectSpecificTerm>) => {
      setProjectSpecificConfig(prev => ({
        ...prev,
        terms: prev.terms.map(t => (t.id === id ? { ...t, ...patch } : t)),
      }))
    },
    [],
  )

  // "Preferred" is per-variant group — at most one preferred row per
  // group. Choosing a preferred clears the flag on sibling rows that
  // share the same group so the backend's group-aware detector gets
  // an unambiguous target.
  const setProjectSpecificPreferred = useCallback((id: string) => {
    setProjectSpecificConfig(prev => {
      const row = prev.terms.find(t => t.id === id)
      if (!row) return prev
      const group = row.group || null
      return {
        ...prev,
        terms: prev.terms.map(t => {
          if (t.id === id) return { ...t, preferred: true, selected: true }
          if (group && t.group === group) return { ...t, preferred: false }
          return t
        }),
      }
    })
  }, [])

  const clearProjectSpecificPreferred = useCallback((id: string) => {
    updateProjectSpecificTerm(id, { preferred: false })
  }, [updateProjectSpecificTerm])

  const saveProjectSpecificConfig = useCallback(async () => {
    if (!parsedProjectId) return
    setProjectSpecificSaving(true)
    try {
      const body = {
        enabled: projectSpecificConfig.enabled,
        label: projectSpecificConfig.label,
        terms: projectSpecificConfig.terms.map(t => ({
          id: t.id,
          term: t.term,
          selected: t.selected,
          preferred: t.preferred,
          case_insensitive: Boolean(t.case_insensitive),
          group: t.group ?? null,
        })),
      }
      const res = await apiClient.put(
        `/projects/${parsedProjectId}/project-specific`,
        body,
      )
      const saved = res.data?.config
      if (saved && Array.isArray(saved.terms)) {
        setProjectSpecificConfig(prev => ({
          ...prev,
          configured: true,
          enabled: Boolean(saved.enabled),
          label: saved.label ?? prev.label,
          terms: saved.terms as ProjectSpecificTerm[],
        }))
      }
      toast.success('Project-Specific terms saved for this project.')
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to save project-specific terms'))
    } finally {
      setProjectSpecificSaving(false)
    }
  }, [parsedProjectId, projectSpecificConfig])

  const seedProjectSpecificJensen = useCallback(async () => {
    if (!parsedProjectId) return
    setProjectSpecificSeeding(true)
    try {
      await apiClient.post(`/projects/${parsedProjectId}/project-specific/seed-jensen`)
      await refreshProjectSpecificConfig()
      toast.success('Jensen defaults installed. Review and save.')
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to seed Jensen defaults'))
    } finally {
      setProjectSpecificSeeding(false)
    }
  }, [parsedProjectId, refreshProjectSpecificConfig])

  // Ignored Terms list — every finding the reviewer has ignored
  // (status === 'rejected'). Sourced from the full ``findings`` array,
  // not ``pendingFindings`` (which excludes rejected rows by design), so
  // the panel surfaces the complete ignored set regardless of scope.
  // Preserves individual occurrences — abbreviation group rows each
  // have their own Finding record and therefore appear as separate
  // Ignored Terms entries.
  const ignoredFindings = useMemo(
    () => findings.filter(f => f.status === 'rejected'),
    [findings],
  )
  const filteredIgnoredFindings = useMemo(() => {
    const q = ignoredSearchQuery.trim().toLowerCase()
    return ignoredFindings.filter(f => {
      if (ignoredCategoryFilter !== 'all' && f.category !== ignoredCategoryFilter) return false
      if (!q) return true
      return (
        (f.original_text || '').toLowerCase().includes(q) ||
        (f.suggestion || '').toLowerCase().includes(q) ||
        (f.rule_id || '').toLowerCase().includes(q) ||
        (f.message || '').toLowerCase().includes(q)
      )
    })
  }, [ignoredFindings, ignoredSearchQuery, ignoredCategoryFilter])
  // Category options derived from the actual ignored set so the dropdown
  // only lists categories that have at least one ignored finding — avoids
  // a confusing filter with empty results.
  const ignoredCategoryOptions = useMemo(() => {
    const set = new Set<string>()
    for (const f of ignoredFindings) {
      if (f.category) set.add(f.category)
    }
    return Array.from(set).sort()
  }, [ignoredFindings])

  // Highlighted Terms list — every finding the reviewer has marked
  // with the per-row Highlight action (``status === 'highlighted'``).
  // Mirrors ``ignoredFindings`` exactly so the two sections render in
  // parallel shape.
  const highlightedFindings = useMemo(
    () => findings.filter(f => f.status === 'highlighted'),
    [findings],
  )
  const filteredHighlightedFindings = useMemo(() => {
    const q = highlightsSearchQuery.trim().toLowerCase()
    return highlightedFindings.filter(f => {
      if (highlightsCategoryFilter !== 'all' && f.category !== highlightsCategoryFilter) return false
      if (!q) return true
      return (
        (f.original_text || '').toLowerCase().includes(q) ||
        (f.suggestion || '').toLowerCase().includes(q) ||
        (f.rule_id || '').toLowerCase().includes(q) ||
        (f.message || '').toLowerCase().includes(q)
      )
    })
  }, [highlightedFindings, highlightsSearchQuery, highlightsCategoryFilter])
  const highlightsCategoryOptions = useMemo(() => {
    const set = new Set<string>()
    for (const f of highlightedFindings) {
      if (f.category) set.add(f.category)
    }
    return Array.from(set).sort()
  }, [highlightedFindings])

  const activeCategoryFindings = useMemo(() => {
    let list: Finding[] = []
    if (activeRightTab === 'all') list = pendingFindings
    else if (activeRightTab === 'grammar') list = grammarFindings
    else if (activeRightTab === 'spelling') list = spellingFindings
    else if (activeRightTab === 'sentence') list = sentenceFindings
    else if (activeRightTab === 'bias') list = inclusiveFindings
    else if (activeRightTab === 'typo') list = typoFindings
    else if (activeRightTab === 'hyphenation') list = hyphenationFindings
    else if (activeRightTab === 'abbreviations') list = abbreviationFindings
    else if (activeRightTab === 'medical_terms') list = medicalTermsFindings
    else if (activeRightTab === 'genus_species') list = genusSpeciesFindings
    else if (activeRightTab === 'project_specific') list = projectSpecificFindings

    if (!searchQuery.trim()) return list
    const q = searchQuery.toLowerCase()
    return list.filter(
      (f) =>
        f.original_text.toLowerCase().includes(q) ||
        f.message.toLowerCase().includes(q) ||
        f.rule_id.toLowerCase().includes(q),
    )
  }, [activeRightTab, pendingFindings, grammarFindings, spellingFindings, sentenceFindings, inclusiveFindings, typoFindings, hyphenationFindings, abbreviationFindings, medicalTermsFindings, genusSpeciesFindings, projectSpecificFindings, searchQuery])

  // Abbreviation grouping — AB-tab only. Coalesces occurrences that
  // share (rule_id, abbreviation, canonical expansion) into a single
  // visual card. The backend sets ``group_key`` on AB findings only;
  // anything without a group_key (non-AB rows that slip into the
  // panel, or AB findings whose abbreviation couldn't be extracted)
  // falls back to its own singleton group and renders as today.
  //
  // Single-occurrence groups also render flat (no header, no
  // collapse) — a group header for a lone finding is noise.
  //
  // The result is a document-order-sorted array of groups; within
  // each group, members are also in document order. The sort key is
  // the paragraph index of the earliest member.
  const abbreviationGroups = useMemo(() => {
    if (activeRightTab !== 'abbreviations') return []
    return buildAbbreviationGroups(activeCategoryFindings)
  }, [activeRightTab, activeCategoryFindings])

  // Collapse state for AB groups. Empty by default — groups start
  // expanded so the reviewer sees every occurrence; clicking the
  // header toggles. Keyed by group_key.
  const [collapsedAbbrGroups, setCollapsedAbbrGroups] = useState<Set<string>>(new Set())
  const toggleAbbrGroup = useCallback((key: string) => {
    setCollapsedAbbrGroups(prev => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }, [])

  // Realtime progress statistics
  const totalFindingsCount = job?.total_findings || findings.length || 0
  const resolvedCount = (job?.accepted_count || 0) + (job?.edited_count || 0) + (job?.rejected_count || 0)
  const remainingCount = Math.max(0, totalFindingsCount - resolvedCount)
  const progressPercentage = totalFindingsCount > 0 ? Math.min(100, Math.round((resolvedCount / totalFindingsCount) * 100)) : 0

  // Editorial-style badge beside the filename. Shows the profile(s)
  // the reviewer / PM explicitly saved on the project's Rules page —
  // never the backend's UK fallback (``is_user_selected: false`` from
  // ``get_project_language_rules``), and never a frontend-side default.
  // Multiple selected profiles are joined (e.g. "APA · NE") per spec.
  // Returns an empty array when no badge should render so the JSX can
  // stay a single ``.length > 0`` gate.
  const editorialStyleLabels = useMemo<string[]>(() => {
    if (!activeRulesConfig?.is_user_selected) return []
    const keysRaw: unknown = activeRulesConfig?.profile_keys
    const keys: string[] = Array.isArray(keysRaw)
      ? keysRaw.filter((k): k is string => typeof k === 'string' && k.length > 0)
      : (typeof activeRulesConfig?.profile_key === 'string' && activeRulesConfig.profile_key)
        ? [activeRulesConfig.profile_key]
        : []
    // Short display forms that match how the house styles are referred
    // to in print (APA, AMA, NE, UK, US). Fallback is the key itself
    // in UPPER CASE so a newly-added profile still renders a
    // recognisable badge without a frontend change.
    const SHORT: Record<string, string> = {
      apa: 'APA',
      ama: 'AMA',
      uk: 'UK',
      us: 'US',
      ne: 'NE',
      lww_ne: 'NE',
      canadian: 'Canadian',
      chicago: 'Chicago',
      medical_pharmaceutical: 'Medical',
    }
    return keys.map((k) => SHORT[k.toLowerCase()] ?? k.toUpperCase())
  }, [activeRulesConfig])

  // Category chip visibility. Post-revert the sidebar renders every
  // actionable chip from first load, and Inclusive + Comments appear
  // alongside — no sequential unlock. ``computeCategoryWorkflow`` now
  // reports ``visible`` as the full chain and
  // ``allActionableCategoriesComplete`` as ``true`` always, so the
  // JSX gates below become no-ops that stay in place for defensive
  // consistency (and so any future per-chip hiding can key off the
  // same hook). ``completed`` / ``nextUnlocked`` continue to track
  // resolution progress for telemetry / tooling.
  const categoryWorkflow = useMemo(() => computeCategoryWorkflow(findings), [findings])

  // Defensive snap-back: if the hook ever reports an active tab as
  // not-visible (e.g. a future gated variant comes back), the panel
  // returns the reviewer to the always-accessible "All" view so no
  // orphan content keeps rendering under a hidden chip. With the
  // current always-visible policy this effect is a no-op.
  //
  // ``highlights`` is exempted alongside ``ignored``: both are
  // meta-views, not categories gated by ``computeCategoryWorkflow``,
  // so ``categoryWorkflow.visible.has('highlights')`` would always
  // be ``false`` and the panel would immediately snap the reviewer
  // back to ``all`` the instant they opened it. Field report:
  // clicking the "Highlighted Terms (N)" badge opened the list and
  // then auto-switched to All.
  useEffect(() => {
    const t = activeRightTab
    if (t === 'all' || t === 'rules' || t === 'ignored' || t === 'highlights' || t === 'project_specific') return
    if (t === 'bias' || t === 'comments') {
      if (!categoryWorkflow.allActionableCategoriesComplete) {
        setActiveRightTab('all')
      }
      return
    }
    if (!categoryWorkflow.visible.has(t as UnlockCategory)) {
      setActiveRightTab('all')
    }
  }, [categoryWorkflow, activeRightTab])

  // Chip-visibility predicate used by the JSX below. Post-revert
  // this always returns true for every actionable category; kept
  // so the JSX structure stays identical and a future per-chip
  // hiding hook can plug straight back in.
  const isChipVisible = (cat: UnlockCategory): boolean => categoryWorkflow.visible.has(cat)

  // Thin wrapper: renders the presentational AbbreviationGroupCard
  // with the page's handlers wired in. Kept as a function so the
  // JSX render path can call it as ``renderAbbreviationGroupCard(group)``
  // uniformly with ``renderFlatFindingCard(f)``.
  const renderAbbreviationGroupCard = (group: AbbreviationGroup<Finding>) => (
    <AbbreviationGroupCard
      key={group.key}
      group={group}
      collapsed={collapsedAbbrGroups.has(group.key)}
      onToggleCollapse={toggleAbbrGroup}
      selectedFindingId={selectedFindingId}
      editingFindingId={editingFindingId}
      editedInputs={editedInputs}
      onSelectFinding={(id) => {
        setSelectedFindingId(id)
        focusOccurrenceInEditor(id)
      }}
      onDecide={handleDecide}
      onToggleEdit={(id) => setEditingFindingId(prev => prev === id ? null : id)}
      onEditInputChange={(id, value) => setEditedInputs({ ...editedInputs, [id]: value })}
      onRowMount={(id, el) => { cardRefs.current[id] = el as any }}
      isFindingSaving={isFindingSaving}
      selectedFindingIds={selectedFindingIds}
      onToggleSelect={toggleFindingSelection}
      onSelectAllInGroup={addFindingsToSelection}
      onClearSelectionInGroup={removeFindingsFromSelection}
      onJumpToDocPosition={scrollEditorToParaIndex}
    />
  )


  // Extracted from the former inline ``activeCategoryFindings.map(f => {...})``
  // body. Rendering logic for a single flat finding card — used by
  // every non-Abbreviations tab AND by the Abbreviations tab for
  // singleton AB groups / findings without a group_key (DN rules,
  // findings whose abbreviation couldn't be extracted). The AB tab's
  // multi-occurrence groups render via ``renderAbbreviationGroupCard``
  // above — a single outer card containing compact occurrence rows,
  // not the flat per-card layout.
  const renderFlatFindingCard = (f: Finding) => {
    const isSelected = f.id === selectedFindingId
    const isAccepted = f.status === 'accepted'
    const isEdited = f.status === 'edited'
    const isRejected = f.status === 'rejected'
    const isTerm = f.category === 'term' || f.source === 'term'

    const catColorMap: Record<string, { border: string; text: string; bg: string }> = {
      grammar: { border: 'border-l-orange-400', text: 'text-orange-600', bg: 'bg-orange-50' },
      spelling: { border: 'border-l-sky-400', text: 'text-sky-600', bg: 'bg-sky-50' },
      sentence: { border: 'border-l-yellow-400', text: 'text-yellow-700', bg: 'bg-yellow-50' },
      // Hyphenation absorbs the old Compounds category. Legacy
      // category values stay in the map (teal) so pre-merge
      // jobs render consistently alongside new findings.
      hyphenation: { border: 'border-l-teal-400', text: 'text-teal-600', bg: 'bg-teal-50' },
      compounds:   { border: 'border-l-teal-400', text: 'text-teal-600', bg: 'bg-teal-50' },
      compound:    { border: 'border-l-teal-400', text: 'text-teal-600', bg: 'bg-teal-50' },
      bias: { border: 'border-l-rose-400', text: 'text-rose-600', bg: 'bg-rose-50' },
      article: { border: 'border-l-rose-400', text: 'text-rose-600', bg: 'bg-rose-50' },
      term: { border: 'border-l-violet-400', text: 'text-violet-700', bg: 'bg-violet-50' },
      typo: { border: 'border-l-red-400', text: 'text-red-600', bg: 'bg-red-50' },
      medical_terms: { border: 'border-l-green-500', text: 'text-green-700', bg: 'bg-green-50' },
      abbreviations: { border: 'border-l-indigo-400', text: 'text-indigo-600', bg: 'bg-indigo-50' },
    }

    const catStyle = catColorMap[f.category] || { border: 'border-l-violet-400', text: 'text-violet-600', bg: 'bg-violet-50' }
    // Card header label — delegates to the shared helper
    // so the logic is unit-tested in isolation. Sidebar
    // grouping is driven by ``f.category`` upstream,
    // not by this label.
    const displayCategory = displayCategoryFor(f)
    // Provenance badge: distinguishes rule sources without
    // needing separate filter tabs. Hyphenation findings
    // get "Workbook" (hyphen/dash workbook) vs "LWW list"
    // (hardcoded compound_* rules). All categories gain
    // an "LWW-NE" badge when the finding came from the
    // LWW-NE workbook — identified via the structured
    // ``source_badge`` field set server-side in the GET
    // /findings serializer, not by prefix-matching on
    // the rule name here.
    const isLwwNe = f.source_badge === 'LWW-NE'
    const hyphSource = isLwwNe
      ? 'LWW-NE'
      : displayCategory === 'hyphenation'
        ? (f.rule_id?.startsWith('compound_') ? 'LWW list' : 'Workbook')
        : null

    // Phase-3 Abbreviations UI flags. DN rules are
    // patient-safety notations (DN01-DN32) — rendered
    // with a red stripe + "Do not use" banner so they
    // stand out from style/grammar findings. AB07 is
    // the ambiguous-abbreviation rule and gets a
    // meaning picker instead of a single-suggestion
    // diff.
    const isDnRule = !!f.rule_id && f.rule_id.startsWith('DN')
    const isAb07 = f.rule_id === 'AB07'
    const meanings = Array.isArray(f.meanings) ? f.meanings : []
    const hasAb07Meanings = isAb07 && meanings.length > 0

    // AB07 ambiguous scan — related occurrences shown beneath the
    // meaning picker once the reviewer has chosen a canonical meaning.
    // Prefers the backend's serialized scan (``f.ambiguous_scan``) for
    // already-edited rows; falls back to a live editor scan while the
    // reviewer is still previewing their pick (``editedInputs[f.id]``
    // set but Accept hasn't fired yet). ``f.abbreviation`` +
    // ``f.meanings`` come from the backend AB07 payload so the scan
    // stays generic — never hardcoding any specific term.
    const chosenMeaningRaw = (editedInputs[f.id] ?? f.edited_text ?? '').trim()
    const ab07Scan: Array<{
      kind: 'first_definition' | 'repeated_definition' | 'inconsistent_definition' | 'expansion' | 'abbreviation'
      para_index: number
      start_offset: number
      end_offset: number
      text: string
      rule_id?: string | null
      conflicting_expansion?: string | null
    }> | null = (() => {
      if (!hasAb07Meanings) return null
      // Prefer the authoritative server scan when the row has been
      // persisted — it uses the real DOCX text + engine exclusions.
      if (Array.isArray(f.ambiguous_scan) && f.ambiguous_scan.length > 0) {
        return f.ambiguous_scan
      }
      if (!chosenMeaningRaw) return null
      const abbr = (f.abbreviation || f.original_text || '').trim()
      if (!abbr) return null
      const otherExpansions = meanings
        .map(m => m.meaning)
        .filter(m => m && m.trim().toLowerCase() !== chosenMeaningRaw.toLowerCase())
      const paragraphs = extractParagraphsFromEditor(editorRef.current?.editor)
      if (paragraphs.length === 0) return null
      try {
        return scanForChosenExpansion({
          paragraphs,
          abbreviation: abbr,
          chosenExpansion: chosenMeaningRaw,
          otherExpansions,
        })
      } catch {
        return null
      }
    })()

    if (isTerm) {
      const { listName, alsoIn } = parseTermMeta(f.message)
      return (
        <div
          key={f.id}
          ref={(el) => (cardRefs.current[f.id] = el)}
          onClick={() => {
            setSelectedFindingId(f.id)
            focusOccurrenceInEditor(f.id)
          }}
          className={`finding-card card-enter p-4 rounded-2xl border border-slate-100 bg-white shadow-sm hover:shadow-md transition-all cursor-pointer border-l-4 ${catStyle.border} ${
            isSelected ? 'ring-2 ring-violet-400 border-violet-400 shadow-md' : ''
          }`}
        >
          <div className="flex items-center justify-between">
            <span className={`text-[11px] font-bold uppercase tracking-wide ${catStyle.text}`}>
              Term
            </span>
            <span className="text-[11px] text-slate-400">
              {paraLabel(f.para_index)}
            </span>
          </div>

          <div className="mt-2 flex items-center gap-2 flex-wrap">
            <span className="inline-flex items-center px-2 py-1 rounded-lg bg-violet-100 text-violet-800 text-sm font-semibold">
              {f.original_text}
            </span>
            {listName && (
              <span className="inline-flex items-center px-2 py-0.5 rounded-full border border-violet-200 bg-white text-violet-700 text-[11px] font-medium">
                {listName}
              </span>
            )}
          </div>

          {alsoIn.length > 0 && (
            <p className="text-[11px] text-slate-500 mt-2">
              Also in: {alsoIn.join(', ')}
            </p>
          )}

          {/* Description (``f.message``) is shown only
              for LWW-NE findings across every category.
              Other sources (term_matcher, workbook,
              profile rules, …) suppress the description
              so the card stays focused on the surface
              + replacement. */}
          {!listName && isLwwNe && (
            <p className="text-xs text-slate-500 mt-2 leading-snug">{f.message}</p>
          )}
        </div>
      )
    }

    return (
      <div
        key={f.id}
        ref={(el) => (cardRefs.current[f.id] = el)}
        onClick={() => {
          setSelectedFindingId(f.id)
          focusOccurrenceInEditor(f.id)
        }}
        className={`finding-card card-enter p-4 rounded-2xl border border-slate-100 bg-white shadow-sm hover:shadow-md transition-all cursor-pointer border-l-4 ${isDnRule ? 'border-l-rose-500 bg-rose-50/30' : catStyle.border} ${
          isSelected
            ? 'ring-2 ring-violet-400 border-violet-400 shadow-md'
            : isAccepted
            ? 'bg-emerald-50/40 opacity-70 border-emerald-200'
            : isEdited
            ? 'bg-amber-50/40 opacity-80 border-amber-200'
            : isRejected
            ? 'bg-slate-100/60 opacity-40'
            : ''
        }`}
      >
        {/* Card Header */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className={`text-[11px] font-bold uppercase tracking-wide ${isDnRule ? 'text-rose-700' : catStyle.text}`}>
              {displayCategory}
            </span>
            {/* Phase 3 — README §9 problem label chip
                (First use / Do not use / Ambiguous / …).
                Falls back silently for non-Abbreviations
                findings whose problem_label is null. DN
                rows get a red chip so patient-safety
                flags remain visually distinct even when
                scanning the sidebar. */}
            {f.problem_label && (
              <span
                className={`px-1.5 py-0.5 rounded text-[9px] font-semibold uppercase tracking-wide border ${
                  isDnRule
                    ? 'bg-rose-100 text-rose-700 border-rose-300'
                    : 'bg-indigo-50 text-indigo-700 border-indigo-200'
                }`}
                title={
                  isDnRule
                    ? 'Do-not-use notation — patient-safety flag from the Abbreviations workbook'
                    : 'Abbreviations rule category (README §9)'
                }
              >
                {f.problem_label}
              </span>
            )}
            {hyphSource && (
              <span
                className="px-1.5 py-0.5 rounded text-[9px] font-semibold uppercase tracking-wide bg-slate-100 text-slate-500 border border-slate-200"
                title={
                  hyphSource === 'Workbook'
                    ? 'Rule from the hyphen & en-dash workbook'
                    : hyphSource === 'LWW list'
                      ? 'Rule from the LWW curated compound list'
                      : hyphSource === 'LWW-NE'
                        ? 'Rule from the LWW-NE language-tool workbook'
                        : ''
                }
              >
                {hyphSource}
              </span>
            )}
            {isAdvisoryIdentity(f) && (
              <span
                className="px-1.5 py-0.5 rounded text-[9px] font-semibold uppercase tracking-wide bg-slate-100 text-slate-500 border border-slate-200"
                title="Advisory finding — highlights a passage for your judgement without proposing a specific rewrite. Use Highlight to flag it or Ignore to dismiss."
              >
                Advisory
              </span>
            )}
          </div>
          <div className="flex items-center gap-2 flex-shrink-0">
            {/* Rule ID — muted monospace label so QC
                reviewers can reference a specific rule
                when discussing findings. */}
            {f.rule_id && (
              <span
                className="text-[10px] font-mono text-slate-400"
                title={`Rule ID: ${f.rule_id}`}
              >
                {f.rule_id}
              </span>
            )}
            <span className="text-[11px] text-slate-400">
              {paraLabel(f.para_index)}
            </span>
          </div>
        </div>

        {/* Finding description — displayed ONLY for
            LWW-NE findings (identified via the
            ``source_badge`` provenance field). Every
            other source suppresses the description so
            the diff + actions stay the primary focus.
            Scope is category-agnostic: a LWW-NE rule in
            Hyphenation, Grammar, Spelling, Inclusive,
            Abbreviations, Medical Terms, Punctuation
            etc. all surface their description; a
            non-LWW-NE finding in any category hides it. */}
        {isLwwNe && (
          <p className="text-sm text-slate-700 mt-1.5 font-medium leading-snug">
            {f.message}
          </p>
        )}

        {/* Reference row for repeated-occurrence AB findings — shows
            the document-first valid definition for the abbreviation so
            the reviewer sees exactly where it was already defined.
            Rendered for every AB02 (Repeated Expansion) and AB04
            (Repeated Definition) finding card, including singletons
            that render as flat cards instead of grouped cards.
            Non-interactive — no checkbox, no actions — and
            intentionally excluded from Accept All / Ignore All /
            selection since it's not a finding, just the reference.
            Suppressed when no earlier valid definition exists
            (``first_definition`` null) or when the server detected
            this card itself IS the first-use position. */}
        {(f.rule_id === 'AB02' || f.rule_id === 'AB04') && f.first_definition && (() => {
          const ref = f.first_definition
          // IMPORTANT: pass endOffset so scrollEditorToParaIndex paints
          // the amber reference-highlight decoration over the exact
          // phrase. Without endOffset the plugin treats the click as
          // "clear" (dispatches null) and the user sees scroll-only,
          // no highlight. Backend ``first_definition`` always carries
          // ``end_offset``, but fall back to ``start + text.length``
          // for forward compatibility if an older cached job is served
          // whose payload predates the end_offset field.
          const refEndOffset =
            ref.end_offset != null && ref.end_offset > ref.start_offset
              ? ref.end_offset
              : ref.start_offset + (ref.text?.length ?? 0)
          const jumpToReference = (e: React.MouseEvent | React.KeyboardEvent) => {
            e.stopPropagation()
            scrollEditorToParaIndex(ref.para_index, ref.start_offset, refEndOffset)
          }
          return (
            <div
              className="mt-2 px-3 py-2 rounded-lg bg-emerald-50/60 border border-emerald-100 text-xs cursor-pointer"
              data-testid="flat-ab-reference"
              onClick={jumpToReference}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') jumpToReference(e)
              }}
              role="button"
              tabIndex={0}
              title={`Jump to the first occurrence in ${paraPhrase(ref.para_index)}`}
            >
              <div className="flex items-center gap-2 mb-1">
                <span className="px-1.5 py-0.5 rounded text-[9px] font-semibold uppercase tracking-wide bg-emerald-50 text-emerald-700 border border-emerald-200">
                  ★ First Occurrence · Reference
                </span>
                <span className="text-[10px] font-semibold uppercase tracking-wide text-emerald-700/80">
                  {paraLabel(ref.para_index)}
                </span>
                <span className="ml-auto px-1.5 py-0.5 rounded text-[9px] font-semibold uppercase tracking-wide bg-slate-100 text-slate-500 border border-slate-200">
                  View only
                </span>
              </div>
              <div
                className="text-slate-700 leading-snug"
                data-testid="flat-ab-reference-text"
              >
                {ref.text}
              </div>
            </div>
          )
        })()}

        {/* AB03 "Definition after use" paired-location reference — shows
            the OTHER side of the move this finding proposes so the
            reviewer sees both the premature use AND the later definition
            on the same card. Rendered for the singleton (flat-card) path;
            the grouped-card renderer surfaces the same payload. */}
        {f.rule_id === 'AB03' && f.related_occurrence && (() => {
          const ref = f.related_occurrence
          // Same endOffset requirement as the AB02/AB04 branch above.
          const refEndOffset =
            ref.end_offset != null && ref.end_offset > ref.start_offset
              ? ref.end_offset
              : ref.start_offset + (ref.text?.length ?? 0)
          const jumpToRelated = (e: React.MouseEvent | React.KeyboardEvent) => {
            e.stopPropagation()
            scrollEditorToParaIndex(ref.para_index, ref.start_offset, refEndOffset)
          }
          const isFirstUse = ref.role === 'first_use'
          const label = isFirstUse
            ? '★ First Use · Before Definition'
            : '★ Later Definition · Reference'
          const titleHelp = isFirstUse
            ? `Jump to the premature first use in ${paraPhrase(ref.para_index)}`
            : `Jump to the later definition in ${paraPhrase(ref.para_index)}`
          return (
            <div
              className="mt-2 px-3 py-2 rounded-lg bg-amber-50/60 border border-amber-100 text-xs cursor-pointer"
              data-testid="flat-ab03-related"
              data-ref-role={ref.role}
              onClick={jumpToRelated}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') jumpToRelated(e)
              }}
              role="button"
              tabIndex={0}
              title={titleHelp}
            >
              <div className="flex items-center gap-2 mb-1">
                <span className="px-1.5 py-0.5 rounded text-[9px] font-semibold uppercase tracking-wide bg-amber-50 text-amber-700 border border-amber-200">
                  {label}
                </span>
                <span className="text-[10px] font-semibold uppercase tracking-wide text-amber-700/80">
                  {paraLabel(ref.para_index)}
                </span>
                <span className="ml-auto px-1.5 py-0.5 rounded text-[9px] font-semibold uppercase tracking-wide bg-slate-100 text-slate-500 border border-slate-200">
                  View only
                </span>
              </div>
              <div
                className="text-slate-700 leading-snug"
                data-testid="flat-ab03-related-text"
              >
                {ref.text}
              </div>
            </div>
          )
        })()}

        {/* DN notation banner — the workbook's
            intended-meaning + applies_in context are
            the key patient-safety signals. Shown only
            for DN rows so style/grammar findings stay
            visually quiet. */}
        {isDnRule && (f.applies_in || f.tool_behaviour) && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-rose-700">
            {f.applies_in && (
              <span className="px-1.5 py-0.5 rounded bg-rose-100 border border-rose-200">
                Applies in: {f.applies_in}
              </span>
            )}
            {f.tool_behaviour && (
              <span className="px-1.5 py-0.5 rounded bg-rose-100 border border-rose-200">
                {f.tool_behaviour}
              </span>
            )}
          </div>
        )}

        {/* Visual Diff Box.
            Case 1 — AB07 (ambiguous abbreviation):
              render a meaning picker instead of a
              fixed diff. Reviewer must choose which
              meaning the author intended; Accept
              applies the chosen meaning. Best-cue
              match is badged but NEVER pre-selected
              (per README §7 — defaulting a meaning
              would mask reviewer judgement).
            Case 2 — advisory identity: show the
              referenced phrase once, muted italic.
            Case 3 — replacement: standard red→green diff. */}
        {hasAb07Meanings ? (
          <div data-testid="ab07-meanings" className="mt-3">
            <div className="flex items-center gap-2 text-sm font-medium flex-wrap">
              <span data-testid="diff-old" className="diff-old px-2 py-1 rounded-lg">
                {f.original_text}
              </span>
              <ArrowRight size={14} className="text-slate-300 flex-shrink-0" />
              <span className="text-[11px] text-slate-500 italic">choose a meaning</span>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {meanings.map((m, idx) => {
                const isChosen = editedInputs[f.id] === m.meaning
                return (
                  <button
                    key={`${f.id}-meaning-${idx}`}
                    data-testid="ab07-meaning"
                    onClick={(e) => {
                      e.stopPropagation()
                      setEditedInputs({ ...editedInputs, [f.id]: m.meaning })
                    }}
                    className={`px-2 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                      isChosen
                        ? 'bg-indigo-600 text-white border-indigo-600'
                        : 'bg-white text-slate-700 border-slate-200 hover:bg-indigo-50 hover:border-indigo-300'
                    }`}
                    title={m.is_best_match ? 'Best contextual match from cue words nearby' : undefined}
                  >
                    {m.meaning}
                    {m.is_best_match && (
                      <span className={`ml-1 text-[9px] font-semibold uppercase ${isChosen ? 'text-indigo-100' : 'text-indigo-500'}`}>
                        best match
                      </span>
                    )}
                  </button>
                )
              })}
            </div>

            {/* AB07 related-occurrence scan. Fires the moment the
                reviewer picks a meaning; stays visible after Accept
                via the backend-serialized ``ambiguous_scan`` payload.
                Nothing is rendered when the chosen expansion + its
                abbreviation never appear elsewhere in the manuscript
                — ``no false findings`` per spec. */}
            {chosenMeaningRaw && ab07Scan && ab07Scan.length > 0 && (
              <div
                className="mt-3 rounded-xl border border-slate-200 bg-slate-50/60 overflow-hidden"
                data-testid="ab07-ambiguous-scan"
                onClick={(e) => e.stopPropagation()}
              >
                <div className="px-3 py-2 text-[11px] font-semibold text-slate-600 bg-white border-b border-slate-200 flex items-center justify-between">
                  <span>
                    Occurrences of “{(f.abbreviation || f.original_text || '').trim()}” /{' '}
                    “{chosenMeaningRaw}”
                  </span>
                  <span className="text-slate-400 font-normal">
                    {ab07Scan.length} found
                  </span>
                </div>
                <ul className="divide-y divide-slate-200">
                  {ab07Scan.map((hit, hitIdx) => {
                    const kindMeta: Record<typeof hit.kind, { label: string; cls: string }> = {
                      first_definition: { label: 'First definition', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
                      repeated_definition: { label: 'Repeated definition', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
                      inconsistent_definition: { label: 'Inconsistent definition', cls: 'bg-rose-50 text-rose-700 border-rose-200' },
                      expansion: { label: 'Expansion', cls: 'bg-sky-50 text-sky-700 border-sky-200' },
                      abbreviation: { label: 'Abbreviation', cls: 'bg-slate-100 text-slate-600 border-slate-200' },
                    }
                    const meta = kindMeta[hit.kind]
                    return (
                      <li
                        key={`${f.id}-scan-${hitIdx}`}
                        data-testid="ab07-scan-row"
                        data-finding-id={f.id}
                        data-kind={hit.kind}
                        className="px-3 py-2 hover:bg-white transition-colors"
                      >
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <div className="flex items-center gap-2 flex-wrap text-[11px]">
                            <span
                              className={`px-2 py-0.5 rounded-full border text-[10px] font-semibold uppercase tracking-wide ${meta.cls}`}
                              data-testid="ab07-scan-kind"
                            >
                              {meta.label}
                            </span>
                            {hit.rule_id && (
                              <span className="font-mono text-slate-400">{hit.rule_id}</span>
                            )}
                            <button
                              type="button"
                              data-testid="ab07-scan-goto"
                              onClick={(e) => {
                                e.stopPropagation()
                                scrollEditorToParaIndex(hit.para_index, hit.start_offset, hit.end_offset)
                              }}
                              className="text-slate-500 hover:text-indigo-700 underline decoration-dotted"
                              title="Jump to this occurrence in the editor"
                            >
                              {paraLabel(hit.para_index)}
                            </button>
                            {hit.conflicting_expansion && (
                              <span className="italic text-rose-600">
                                (defines “{hit.conflicting_expansion}”)
                              </span>
                            )}
                          </div>
                        </div>
                        <div className="mt-1 text-[12.5px] text-slate-700 leading-snug" data-testid="ab07-scan-text">
                          {hit.text}
                        </div>
                      </li>
                    )
                  })}
                </ul>
              </div>
            )}
          </div>
        ) : isAdvisoryIdentity(f) ? (
          <div className="mt-3 flex items-center gap-2 text-sm font-medium flex-wrap">
            <span
              data-testid="advisory-phrase"
              className="px-2 py-1 rounded-lg bg-slate-50 border border-slate-200 text-slate-600 italic"
            >
              {f.original_text}
            </span>
          </div>
        ) : (
          (() => {
            // Workbook rows that mark the match for the reviewer's
            // judgement (WC-* intensifiers / vague words / informal
            // expressions / …) carry a ``rule_subcategory`` and
            // ``editorial_hint`` from the imported workbook. When
            // there's NO concrete replacement to offer, show a
            // subcategory chip + the hint + "Does this need to be
            // revised?" Yes/No prompt — matching the editorial
            // workflow (the reviewer decides, the tool doesn't
            // invent). Yes opens the existing Edit field with an
            // empty default; Save applies via the standard Track
            // Changes workflow (replaceOccurrence already handles the
            // empty → deletion case). No marks the finding Ignored.
            const suggestionText = (f.edited_text || f.suggestion || '').trim()
            const needsReviewerPick =
              f.status === 'pending'
              && !suggestionText
              && !!(f.rule_subcategory || f.editorial_hint)
            if (needsReviewerPick) {
              const isEditing = editingFindingId === f.id
              return (
                <div
                  data-testid="needs-revision-card"
                  className="mt-3 flex flex-col gap-2"
                  onClick={(e) => e.stopPropagation()}
                >
                  <div className="flex items-center gap-2 flex-wrap text-sm">
                    <span
                      data-testid="wc-subcategory-chip"
                      className="px-1.5 py-0.5 rounded text-[9px] font-semibold uppercase tracking-wide bg-slate-100 text-slate-700 border border-slate-300"
                    >
                      {f.rule_subcategory || 'Style'}
                    </span>
                    <span className="diff-old px-2 py-0.5 rounded-lg text-sm font-medium">
                      {f.original_text}
                    </span>
                  </div>
                  {f.editorial_hint && (
                    <div
                      data-testid="wc-editorial-hint"
                      className="text-[12px] text-slate-600 italic leading-snug"
                    >
                      {f.editorial_hint}
                    </div>
                  )}
                  {isEditing ? (
                    <div
                      data-testid="wc-edit-row"
                      className="flex items-center gap-2 pt-1"
                    >
                      <input
                        type="text"
                        autoFocus
                        value={editedInputs[f.id] ?? ''}
                        onChange={(e) => setEditedInputs({ ...editedInputs, [f.id]: e.target.value })}
                        placeholder={`Replacement for "${(f.original_text || '').trim()}" — leave empty to remove`}
                        className="flex-1 text-sm border border-violet-200 rounded-xl px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-violet-200 bg-slate-50"
                      />
                      <button
                        data-testid="wc-save-edit"
                        onClick={() => handleDecide(f.id, 'edited')}
                        className="px-3.5 py-1.5 rounded-full bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold transition-colors"
                      >
                        Apply
                      </button>
                      <button
                        data-testid="wc-cancel-edit"
                        onClick={() => setEditingFindingId(null)}
                        className="px-3 py-1.5 rounded-full border border-slate-200 hover:bg-slate-50 text-slate-600 text-xs font-semibold transition-colors"
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-2 pt-0.5">
                      <span className="text-[12px] text-slate-600 font-medium">
                        Does this need to be revised?
                      </span>
                      <button
                        data-testid="wc-needs-revision-yes"
                        onClick={() => {
                          setEditingFindingId(f.id)
                          setEditedInputs((prev) => ({ ...prev, [f.id]: prev[f.id] ?? '' }))
                        }}
                        className="px-3 py-1 rounded-full bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors"
                      >
                        Yes, revise
                      </button>
                      <button
                        data-testid="wc-needs-revision-no"
                        onClick={() => handleDecide(f.id, 'rejected')}
                        className="px-3 py-1 rounded-full border border-slate-300 hover:bg-slate-50 text-slate-600 text-xs font-semibold transition-colors"
                      >
                        No, keep as is
                      </button>
                    </div>
                  )}
                </div>
              )
            }
            const disp = computeReplacementDisplay(
              f.original_text,
              f.edited_text || f.suggestion,
            )
            // For Spell Check findings (category='typo'), make the
            // misspelled word itself a link to its Merriam-Webster
            // dictionary page. Requirements (user-approved spec):
            //   - URL is safely constructed via mwUrl helpers
            //     (``encodeURIComponent``, NEVER the API key).
            //   - Opens in a new tab (``target="_blank"`` +
            //     ``rel="noopener noreferrer"`` to prevent reverse-tabnabbing
            //     and referrer leakage).
            //   - We DO NOT stopPropagation on the click — the outer
            //     card's onClick (which selects the finding + focuses
            //     the occurrence in the editor) still fires. The user
            //     sees both: the editor scrolls, AND MW opens in a
            //     background tab.
            //   - Accept / Edit / Ignore buttons live below and already
            //     stopPropagation — unaffected.
            //   - When pyspellchecker has no suggestions AND MW's
            //     ``alt_suggestions`` is also empty, prefer the MW
            //     search URL so the reviewer still gets something
            //     actionable (per requirement #3).
            //   - Falls back to the plain span when the word isn't a
            //     typo (every other finding category renders as before).
            const isTypoFinding = f.category === 'typo'
            const wordForMw = (f.original_text || '').trim()
            const hasAnySuggestion =
              !!(f.suggestion && f.suggestion !== f.original_text) ||
              (Array.isArray(f.alt_suggestions) && f.alt_suggestions.length > 0)
            const mwHref = isTypoFinding
              ? (hasAnySuggestion
                  ? mwDictionaryUrl(wordForMw)
                  : (mwSearchUrl(wordForMw) || mwDictionaryUrl(wordForMw)))
              : null
            const diffOldClass =
              'diff-old px-2 py-1 rounded-lg' +
              (mwHref ? ' cursor-pointer hover:underline decoration-dotted' : '')
            return (
              <div className="mt-3 flex items-center gap-2 text-sm font-medium flex-wrap">
                {mwHref ? (
                  <a
                    href={mwHref}
                    target="_blank"
                    rel="noopener noreferrer"
                    data-testid="mw-word-link"
                    title="View in Merriam-Webster"
                    aria-label={`View “${wordForMw}” in Merriam-Webster`}
                    className="inline-flex items-center gap-1 align-middle no-underline"
                    // Robust real-browser behaviour: (1) ``stopPropagation``
                    // prevents the outer finding-card onClick (which runs
                    // ``focusOccurrenceInEditor`` → ``editor.commands.focus()``
                    // → ``view.focus()`` and ``scrollIntoView``) from
                    // interleaving with the browser's native anchor
                    // navigation. On real Chrome/Edge/Safari these TipTap
                    // focus side-effects can swallow the user-gesture
                    // activation window before the browser dispatches the
                    // default new-tab action, producing the "clicking
                    // does nothing" symptom QA reported (Playwright is
                    // permissive about this). (2) An explicit
                    // ``window.open`` guarantees the open happens from
                    // the still-live user-gesture context, bypassing
                    // popup-blocker heuristics. (3) ``preventDefault``
                    // suppresses the browser's own target=_blank nav so
                    // the two paths don't race and open two tabs. The
                    // ``href`` is preserved so right-click "Open in new
                    // tab", middle-click, and keyboard activation still
                    // follow native anchor behaviour.
                    onClick={(e) => {
                      // Only hijack primary-button, no-modifier clicks.
                      // ``e.button`` isn't exposed on React synthetic
                      // keyboard events; fall through when the gesture
                      // includes modifier keys so power-user shortcuts
                      // (Ctrl+click → background tab, Shift+click → new
                      // window) use the native path.
                      if (e.button !== 0) return;
                      if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
                      e.stopPropagation();
                      e.preventDefault();
                      try {
                        window.open(mwHref, '_blank', 'noopener,noreferrer');
                      } catch {
                        // If window.open is blocked, fall back to the
                        // native anchor path — undo the preventDefault
                        // indirectly by doing nothing (the click event
                        // is already cancelled, so we'd need to retry).
                        // In practice modern browsers allow user-gesture
                        // window.open; this catch is defensive.
                      }
                    }}
                  >
                    <span data-testid="diff-old" className={diffOldClass}>
                      {f.original_text}
                    </span>
                    {/* Small lucide ``external-link`` icon beside the
                        typo word, giving the reviewer a clear visual
                        signal that clicking opens an external page.
                        Shares the anchor's single click handler and
                        tooltip so the whole ``word + icon`` surface is
                        one atomic affordance. ``w-3 h-3`` keeps the
                        icon inside the existing diff row's vertical
                        rhythm — no card-height change. ``opacity-60``
                        + muted slate colour keeps it subtle; the
                        anchor's hover underline still fires on the
                        word, not the icon. ``aria-hidden`` because the
                        anchor's ``aria-label`` already names the
                        action for screen readers. */}
                    <ExternalLink
                      data-testid="mw-word-link-icon"
                      className="w-3 h-3 text-slate-400 group-hover:text-indigo-500 opacity-70 shrink-0"
                      aria-hidden="true"
                    />
                  </a>
                ) : (
                  <span data-testid="diff-old" className={diffOldClass}>
                    {f.original_text}
                  </span>
                )}
                <ArrowRight size={14} className="text-slate-300 flex-shrink-0" data-testid="diff-arrow" />
                <span
                  data-testid="diff-new"
                  data-deletion={disp.isDeletion || undefined}
                  className={`diff-new px-2 py-1 rounded-lg${disp.isDeletion ? ' diff-new-deletion italic' : ''}`}
                >
                  {disp.label}
                </span>
              </div>
            )
          })()
        )}

        {/* Phase-3 — workbook note + Merriam-Webster
            lookup + confidence pill. All three are
            optional: keys are null for non-Abbreviations
            findings. Rendered as one soft row below the
            diff so the reviewer sees the "why" without
            opening a tooltip. */}
        {(f.note || f.mw_lookup || f.confidence) && (
          <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
            {f.note && (
              <span data-testid="finding-note" className="text-slate-600 italic leading-snug">
                {f.note}
              </span>
            )}
            {f.mw_lookup && (
              <a
                data-testid="mw-lookup"
                href={f.mw_lookup}
                target="_blank"
                rel="noopener noreferrer"
                onClick={(e) => e.stopPropagation()}
                className="underline decoration-dotted text-indigo-600 hover:text-indigo-800"
              >
                Merriam-Webster
              </a>
            )}
            {f.confidence && (
              <span
                data-testid="confidence-pill"
                className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold border ${
                  /verify/i.test(f.confidence)
                    ? 'bg-amber-50 text-amber-700 border-amber-200'
                    : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                }`}
                title="Workbook confidence level"
              >
                {f.confidence}
              </span>
            )}
          </div>
        )}

        {/* Action Buttons — Case 2 (advisory identity)
            drops Accept + Edit (nothing to apply /
            replace) and keeps Highlight + Ignore only.
            View-only (Inclusive) findings drop Accept +
            Edit + Ignore; Highlight remains because the
            spec explicitly scopes "view-only" to the
            three resolution actions only. */}
        <div className="mt-3 flex items-center gap-2 flex-wrap">
          {!isAdvisoryIdentity(f) && !isInclusiveFinding(f) && (() => {
            // AB07 accepts the reviewer's chosen meaning
            // (stored in editedInputs on click) by routing
            // through the 'edited' decision so the server
            // records the specific meaning the editor
            // picked. Disabled until a meaning is picked
            // — never pre-select, per README §7.
            const ab07NeedsChoice = hasAb07Meanings && !editedInputs[f.id]
            const acceptStatus: 'accepted' | 'edited' = hasAb07Meanings ? 'edited' : 'accepted'
            const saving = isFindingSaving(f.id)
            const acceptDisabled = ab07NeedsChoice || saving
            return (
              <>
                <button
                  data-testid="action-accept"
                  onClick={(e) => {
                    e.stopPropagation()
                    handleDecide(f.id, acceptStatus)
                  }}
                  disabled={acceptDisabled}
                  aria-busy={saving}
                  title={
                    saving ? 'Saving…'
                      : ab07NeedsChoice ? 'Pick a meaning above to continue'
                      : undefined
                  }
                  className={`flex-1 py-1.5 rounded-full text-white text-xs font-semibold transition-colors flex items-center justify-center gap-1 shadow-sm ${
                    acceptDisabled
                      ? 'bg-slate-300 cursor-not-allowed'
                      : 'bg-emerald-600 hover:bg-emerald-500'
                  }`}
                >
                  {saving ? (
                    <span className="inline-block w-3 h-3 border-2 border-white border-t-transparent rounded-full animate-spin" aria-hidden="true" />
                  ) : (
                    <Check size={13} />
                  )}
                  {saving ? 'Saving…' : 'Accept'}
                </button>

                <button
                  data-testid="action-edit"
                  onClick={(e) => {
                    e.stopPropagation()
                    setEditingFindingId(prev => prev === f.id ? null : f.id)
                  }}
                  disabled={saving}
                  className="px-3 py-1.5 rounded-full border border-slate-200 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed text-xs font-semibold text-slate-600 transition-colors"
                >
                  Edit
                </button>
              </>
            )
          })()}

          {/* Highlight — hidden for sentence
              advisories (passive_voice,
              max_sentence_length, SL001, SL005).
              Those findings have no meaningful
              "highlight in document" action; Ignore
              is the only action the reviewer takes.
              Highlight stays available for Inclusive
              findings — only Accept/Edit/Ignore are
              suppressed there. */}
          {!isSentenceAdvisory(f) && (
            <button
              data-testid="action-highlight"
              onClick={(e) => {
                e.stopPropagation()
                handleDecide(f.id, 'highlighted')
              }}
              disabled={isFindingSaving(f.id)}
              className={`${isAdvisoryIdentity(f) ? 'flex-1' : 'px-3'} py-1.5 rounded-full border border-amber-200 bg-amber-50 hover:bg-amber-100 disabled:opacity-50 disabled:cursor-not-allowed text-xs font-semibold text-amber-700 transition-colors`}
            >
              Highlight
            </button>
          )}

          {!isInclusiveFinding(f) && (
            <button
              data-testid="action-ignore"
              onClick={(e) => {
                e.stopPropagation()
                handleDecide(f.id, 'rejected')
              }}
              disabled={isFindingSaving(f.id)}
              aria-busy={isFindingSaving(f.id)}
              className={`${isSentenceAdvisory(f) ? 'flex-1' : 'px-3'} py-1.5 rounded-full border border-slate-200 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed text-xs font-semibold text-slate-400 transition-colors`}
            >
              {isFindingSaving(f.id) ? 'Saving…' : 'Ignore'}
            </button>
          )}
        </div>

        {/* Inline Custom Edit Row — Case 2 findings
            never open the Edit input (Edit button is
            hidden above). Skipped for WC "needs
            revision?" cards which render their OWN edit
            row inside the question block above so we
            don't duplicate inputs. */}
        {!isAdvisoryIdentity(f) && editingFindingId === f.id && !(
          f.status === 'pending'
          && !((f.edited_text || f.suggestion || '').trim())
          && !!(f.rule_subcategory || f.editorial_hint)
        ) && (
          <div className="mt-3 pt-3 border-t border-slate-100 flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
            <input
              type="text"
              value={editedInputs[f.id] ?? f.suggestion}
              onChange={(e) => setEditedInputs({ ...editedInputs, [f.id]: e.target.value })}
              className="flex-1 text-sm border border-violet-200 rounded-xl px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-violet-200 bg-slate-50"
              placeholder="Type custom text..."
            />
            <button
              onClick={() => handleDecide(f.id, 'edited')}
              className="px-3.5 py-1.5 rounded-full bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold transition-colors"
            >
              Save Edit
            </button>
          </div>
        )}
      </div>
    )
  }

  return (
    <ReviewStageProvider stage="le">
    <div className="h-screen flex flex-col bg-slate-50 text-slate-800 font-sans antialiased overflow-hidden">
      
      {/* Dynamic CSS for Clarity design system highlights & diffs */}
      <style>{`
        /* Replacement diff styling (finding cards, actual
           replacements only — advisory findings render as muted
           italic text without the diff). Red strikethrough for the
           original, green for the suggestion. No background colors
           so the diff reads cleanly against the card without visual
           weight competing with the finding message above. Padding
           + rounded corners are kept so layout spacing is unchanged;
           only the fills are removed. */
        .diff-old { text-decoration: line-through; color: #b91c1c; background-color: transparent; }
        .diff-new { color: #047857; background-color: transparent; }
        .chip { transition: all 0.15s ease; }
        .card-enter { animation: cardIn 0.25s ease; }
        @keyframes cardIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }

        .occurrence-highlight { border-radius: 3px; padding: 0 2px; cursor: pointer; transition: all 0.15s ease; box-decoration-break: clone; }
        .occurrence-highlight:hover { filter: brightness(0.92); }
        /* Category palette per spec (consistent with sidebar legend/chips):
             Sentence   = soft yellow        #fef9c3
             Term       = light lavender     #ede9fe
             Grammar    = soft orange        #ffedd5
             Spelling   = light blue         #e0f2fe
             Compounds  = soft green         #d1fae5
             Inclusive  = soft pink          #ffe4e6
           All opaque pastels so when decorations overlap (ProseMirror nests
           spans by range), the inner (more specific / later) decoration shows
           its own distinct color instead of blending into mud with the outer.
           Higher-specificity selector (.ProseMirror .occurrence-*) + !important
           beats the WysiwygEditor base .occurrence-highlight !important rule,
           preventing the base orange from ever leaking through — this is the
           "generic rule overriding category colors" case from req #5. */
        .ProseMirror .occurrence-grammar    { background-color: #ffedd5 !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        .ProseMirror .occurrence-spelling   { background-color: #e0f2fe !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        .ProseMirror .occurrence-sentence   { background-color: #fef9c3 !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        .ProseMirror .occurrence-bias       { background-color: #ffe4e6 !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        .ProseMirror .occurrence-term       { background-color: #ede9fe !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        /* Typo (pyspellchecker) — soft red/salmon so it's unmistakable but
           not alarming. Distinct from the Spelling (house-style) soft blue. */
        .ProseMirror .occurrence-typo       { background-color: #fecaca !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        /* Hyphenation (workbook: Dash_Rules + Detect_List + En_Dash_Terms +
           the LWW curated compound list). Teal pastel.
           '.occurrence-compounds' is aliased to the same teal so legacy jobs
           persisted with the pre-merge 'compounds' category render
           consistently alongside new 'hyphenation' findings. */
        .ProseMirror .occurrence-hyphenation,
        .ProseMirror .occurrence-compounds,
        .ProseMirror .occurrence-compound   { background-color: #ccfbf1 !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        /* Abbreviations (Do_Not_Use regex + Phase-B expansion rules).
           Soft indigo — distinct from Hyphenation teal but shares the
           cool-palette family. */
        .ProseMirror .occurrence-abbreviations { background-color: #e0e7ff !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        /* Medical Terms workbook — pale green highlight so medical findings
           are visually distinct from the teal (Hyphenation) and indigo
           (Abbreviations) workbook categories. */
        .ProseMirror .occurrence-medical_terms { background-color: #d1fae5 !important; box-shadow: none !important; border-bottom: 0 !important; text-decoration: none !important; }
        .ProseMirror .occurrence-medical_terms:hover { background-color: #a7f3d0 !important; }
        .ProseMirror .occurrence-grammar:hover   { background-color: #fed7aa !important; }
        .ProseMirror .occurrence-spelling:hover  { background-color: #bae6fd !important; }
        .ProseMirror .occurrence-sentence:hover  { background-color: #fef08a !important; }
        .ProseMirror .occurrence-bias:hover      { background-color: #fecdd3 !important; }
        .ProseMirror .occurrence-term:hover      { background-color: #ddd6fe !important; }
        .ProseMirror .occurrence-typo:hover      { background-color: #fca5a5 !important; }
        .ProseMirror .occurrence-hyphenation:hover,
        .ProseMirror .occurrence-compounds:hover,
        .ProseMirror .occurrence-compound:hover  { background-color: #99f6e4 !important; }
        .ProseMirror .occurrence-abbreviations:hover { background-color: #c7d2fe !important; }
        /* Selected (click-to-edit focus) — distinct green, no underline, no
           pulsing animation. The decoration only wraps the finding's exact
           range (never the paragraph node), so even for a long sentence
           finding this colors exactly its surface — not the paragraph. Higher
           specificity (.ProseMirror + 2 attrs) beats the WysiwygEditor base
           [class*=][class*=] rule that would otherwise force a thick green
           border-bottom underline. */
        /* Detected-text indicator. Green outline only — no background fill.
           A background fill collides with the user's <mark> highlight and
           overrides the actual document text colour. The outline alone is
           enough to signal "detected"; the outline property naturally wraps
           inline across multiple lines (each visual line gets its own
           bordered segment). Text color inherits so the document's
           original colour shows through. */
        .ProseMirror .occurrence-highlight-selected,
        .ProseMirror [class*="occurrence-"][class*="-selected"] {
          background-color: transparent !important;
          border-bottom: 0 !important;
          box-shadow: 0 0 0 2px rgba(22, 163, 74, 0.6) !important;
          color: inherit !important;
          font-weight: 600 !important;
          text-decoration: none !important;
          outline: 2px solid #16a34a !important;
          outline-offset: 1px !important;
          border-radius: 4px !important;
          animation: none !important;
        }
        /* First Occurrence Reference highlight — the data-reference-
           highlight attribute is painted when the reviewer clicks the
           reference row on an AB02 / AB04 / AB03 group card. Uses an
           amber palette distinct from the green finding-selected
           highlight so both can coexist on the page without reading
           as the same thing. A one-shot pulse grabs the reviewer eye
           at paint time; the background stays after the pulse so the
           span remains obviously the referenced text until a new
           reference is clicked (or the user clicks a finding row,
           which clears it via focusOccurrenceInEditor). Highest
           specificity + !important so this rule wins against both
           base .occurrence-* colours and the generic -selected block
           above when both class patterns are present. */
        .ProseMirror [data-reference-highlight="true"],
        .ProseMirror .occurrence-reference-active {
          background-color: rgba(251, 191, 36, 0.28) !important;
          color: inherit !important;
          font-weight: 600 !important;
          text-decoration: none !important;
          outline: 2px solid #d97706 !important;
          outline-offset: 1px !important;
          border-radius: 4px !important;
          box-shadow: 0 0 0 4px rgba(217, 119, 6, 0.18) !important;
          animation: reference-pulse 1.2s ease-out 1 !important;
        }
        @keyframes reference-pulse {
          0%   { box-shadow: 0 0 0 0 rgba(217, 119, 6, 0.55); background-color: rgba(251, 191, 36, 0.55); }
          40%  { box-shadow: 0 0 0 8px rgba(217, 119, 6, 0.12); background-color: rgba(251, 191, 36, 0.38); }
          100% { box-shadow: 0 0 0 4px rgba(217, 119, 6, 0.18); background-color: rgba(251, 191, 36, 0.28); }
        }
        /* Keep DOCX-origin yellow highlights (TipTap <mark>) distinguishable
           from the finding overlays: use a warmer saturated yellow with a
           subtle shadow outline, so <mark> reads as "manually highlighted
           by Word" vs the finding palette's pastels. Scoped to editor root
           to avoid touching mark badges elsewhere. */
        .ProseMirror mark { background-color: #fde047 !important; color: #713f12 !important; box-shadow: inset 0 0 0 1px rgba(161, 98, 7, 0.35) !important; }
      `}</style>

      {/* ══ HEADER BAR (CLARITY DESIGN) ════════════════════════════════════════ */}
      <header className="bg-white border-b border-slate-200 px-6 py-3 flex items-center justify-between flex-shrink-0 shadow-sm z-20">
        <div className="flex items-center gap-3">
          <button
            onClick={handleCloseRequest}
            data-testid="language-review-close-button"
            disabled={closeFlow === 'reviewing-saving'}
            className="p-2 rounded-full text-slate-400 hover:text-slate-700 hover:bg-slate-100 disabled:opacity-40 disabled:hover:bg-transparent transition-colors"
            title={journal ? journal.backLabel : 'Back to Chapter'}
          >
            <ArrowLeft size={18} />
          </button>
          <div>
            {/* Breadcrumb row (``Project #N / Chapter #M`` / ``Journal
                article #N``) removed per UX request — the review
                header now shows only the document filename. The Back
                button to the left still navigates to the right parent
                context. */}
            <div className="flex items-center gap-2">
              <span
                className="font-semibold text-slate-800 text-sm"
                title={fileName || undefined}
              >
                {fileName || (parsedFileId ? `File #${parsedFileId}` : 'Loading…')}
              </span>
              {editorialStyleLabels.length > 0 && (
                <span
                  data-testid="editorial-style-badge"
                  className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-sky-50 text-sky-700 border border-sky-200"
                  title={`Editorial style: ${editorialStyleLabels.join(', ')}`}
                >
                  {editorialStyleLabels.join(' · ')}
                </span>
              )}
              <span className="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-violet-100 text-violet-600">
                Language Review
              </span>
            </div>
          </div>
        </div>

        {/* Realtime Progress Bar */}
        <div className="flex items-center gap-3 flex-1 max-w-md mx-8">
          <span className="text-xs font-medium text-slate-500 whitespace-nowrap">
            {resolvedCount} of {totalFindingsCount} resolved
          </span>
          <div className="flex-1 h-2 rounded-full bg-slate-100 overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-violet-500 to-emerald-500 rounded-full transition-all duration-300"
              style={{ width: `${progressPercentage}%` }}
            />
          </div>
          <span className="text-xs font-semibold text-violet-600">{progressPercentage}%</span>
        </div>

        {/* Action Pills */}
        <div className="flex items-center gap-2">
          <button
            onClick={handleAcceptAll}
            className="px-3.5 py-2 rounded-full text-xs font-semibold text-slate-600 border border-slate-200 hover:bg-slate-50 transition-colors flex items-center gap-1.5"
          >
            <Check size={14} /> Accept remaining
          </button>
          <button
            onClick={handleHighlightAll}
            className="px-3.5 py-2 rounded-full text-xs font-semibold text-amber-700 bg-amber-50 border border-amber-200 hover:bg-amber-100 transition-colors flex items-center gap-1.5"
          >
            <Highlighter size={14} /> Highlight pending
          </button>
          <button
            onClick={handleExportRedline}
            disabled={exporting}
            className="px-4 py-2 rounded-full text-xs font-semibold text-white bg-violet-600 hover:bg-violet-500 shadow-sm shadow-violet-200 transition-colors flex items-center gap-1.5 disabled:opacity-50"
          >
            {exporting ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
            Export clean copy
          </button>
        </div>
      </header>

      {/* ══ SPLIT SCREEN WORKSPACE ═════════════════════════════════════════════
          The manuscript renders as soon as its XHTML arrives; the language
          analysis (``loading``) only gates the findings list in the sidebar. */}
      {(
        <div className="flex-1 flex overflow-hidden">
          
          {/* ── LEFT SIDE: WYSIWYG MANUSCRIPT CANVAS (FULL WIDTH) ── */}
          <main className="flex-1 bg-white flex flex-col border-r border-slate-200 overflow-hidden relative w-full h-full">
            <div className="w-full flex-1 flex flex-col overflow-hidden relative">
              {/* Category legend bar removed per UX request — the chip
                  colours are documented in the right-side category
                  filter chips. Category filtering, highlights, and
                  editor annotations are unaffected. */}

              <div className="flex-1 relative min-h-0 overflow-hidden bg-white text-slate-800">
                {xhtmlQuery.isPending ? (
                  <div className="absolute inset-0 flex flex-col items-center justify-center p-10 text-center space-y-3 bg-white text-slate-500">
                    <RefreshCw className="w-8 h-8 text-violet-600 animate-spin" />
                    <div className="text-sm font-bold text-slate-800">Loading Document Manuscript...</div>
                    <div className="text-xs text-slate-400">Preparing interactive document layout</div>
                  </div>
                ) : xhtmlQuery.isError ? (
                  (() => {
                    // Surface the actual backend error to the reviewer
                    // so a missing / unreadable DOCX reads as an
                    // actionable problem rather than a blank page.
                    // Axios error payload shape mirrors the backend's
                    // ``_error_response`` (``code`` + ``message``);
                    // non-axios errors (network / timeout) fall
                    // through to the generic label.
                    const err = xhtmlQuery.error as any
                    const status = err?.response?.status
                    const body = err?.response?.data ?? {}
                    const code: string = body?.code || ''
                    const backendMessage: string = body?.message || body?.detail || ''
                    let title = 'Manuscript View Unavailable'
                    let hint = 'Failed to fetch XHTML document. Verify file status.'
                    if (code === 'PHYSICAL_FILE_MISSING' || /physical file missing/i.test(backendMessage)) {
                      title = 'Source DOCX Missing'
                      hint = 'The uploaded document is no longer on the server. Please re-upload the file from the chapter screen to restore the manuscript view.'
                    } else if (code === 'FILE_NOT_FOUND' || status === 404) {
                      title = 'File Not Found'
                      hint = 'This file ID no longer exists. Go back to the chapter and reopen the manuscript.'
                    } else if (code === 'XHTML_GENERATION_FAILED' || code === 'XHTML_READ_FAILED') {
                      title = 'Conversion Failed'
                      hint = backendMessage || 'The server could not convert the DOCX to the editor format. Try re-uploading or contact support.'
                    } else if (status === 401 || code === 'AUTH_REQUIRED') {
                      title = 'Session Expired'
                      hint = 'Please sign in again and reload this page.'
                    } else if (backendMessage) {
                      hint = backendMessage
                    }
                    return (
                      <div
                        data-testid="xhtml-error"
                        data-error-code={code || undefined}
                        className="absolute inset-0 flex flex-col items-center justify-center p-10 text-center space-y-3 bg-white"
                      >
                        <AlertTriangle className="w-8 h-8 text-rose-500" />
                        <div className="text-sm font-bold text-slate-800">{title}</div>
                        <div className="text-xs text-slate-500 max-w-md leading-relaxed">{hint}</div>
                        {status != null && (
                          <div className="text-[10px] text-slate-400 font-mono">
                            {code ? `${code} · ` : ''}HTTP {status}
                          </div>
                        )}
                        <button
                          type="button"
                          onClick={() => xhtmlQuery.refetch()}
                          className="mt-2 px-3 py-1 rounded-full border border-slate-300 hover:bg-slate-50 text-slate-700 text-xs font-semibold transition-colors"
                        >
                          Retry
                        </button>
                      </div>
                    )
                  })()
                ) : (
                  <div className="h-full flex flex-col min-h-0">
                  <LockBanner lock={editLock} fileId={normalizedFileId} filename={fileName} />
                  <div className="flex-1 min-h-0">
                  <WysiwygEditor
                    ref={editorRef}
                    key={`editor-${parsedFileId}`}
                    initialContent={xhtmlQuery.data?.content ?? ''}
                    readOnly={!editLock.canEdit}
                    onSave={async (html) => {
                      await editorSave.save(html)
                      editLock.markSaved()
                    }}
                    isSaving={editorSave.isPending}
                    saveLabel="Save Edits to DOCX"
                    documentTitle={fileName}
                    height="100%"
                    // Track Changes defaults ON for every opened document so
                    // Accept / Edit / popover Replace / case-conversion
                    // produce visible red-strikethrough + green-highlight
                    // revisions out of the box. The toolbar's TC toggle is
                    // still the live source of truth — if the editor
                    // switches it OFF, the plugin's storage.enabled follows
                    // and subsequent replacements are plain in-place swaps.
                    // The parent `key={editor-${parsedFileId}}` remounts the
                    // editor whenever the file changes, so switching
                    // documents (or chapters) resets the default back to ON
                    // for the next document — a manual OFF never leaks past
                    // the current document session.
                    trackChangesEnabled={true}
                    occurrences={editorOccurrences}
                    selectedOccurrenceIndex={selectedOccurrenceIndex}
                    onOccurrenceClick={handleOccurrenceClick}
                    allowedOccurrenceCategories={allowedOccurrenceCategories}
                    onSelectionChange={(text) => setSelectedEditorText(text)}
                    onCommentClick={(commentId) => {
                      setActiveRightTab('comments')
                      setSelectedCommentId(commentId)
                    }}
                    currentUser={currentUser}
                    stage="le"
                    fileId={parsedFileId.toString()}
                    onSaveAsRule={Number.isInteger(parsedProjectId) && parsedProjectId > 0
                      ? (draft) => setSavedRuleDraft(draft)
                      : undefined}
                  />
                  </div>
                  </div>
                )}
              </div>
            </div>
          </main>

          {/* Scope D: Save-as-rule modal (opens from the editor Find bar) */}
          {Number.isInteger(parsedProjectId) && parsedProjectId > 0 && (
            <SaveRegexAsRuleDialog
              open={!!savedRuleDraft}
              projectId={parsedProjectId}
              draft={savedRuleDraft}
              onClose={() => setSavedRuleDraft(null)}
              onSaved={(rule) => {
                toast.success(
                  `Saved custom rule "${rule.message ?? rule.id}". It will fire on the next analyze.`,
                )
              }}
            />
          )}

          {/* Auto-spell-check-on-close modal. Rendered when the Back
              button kicks off ``handleCloseRequest`` and transitions
              through saving → analyzing → results (or → error). The
              editor keeps its content throughout: dirty content is
              saved before analyze runs, and the user can Cancel at
              any state to return to the editor without losing work. */}
          {closeFlow !== 'idle' && (
            <div
              className="fixed inset-0 z-[95] flex items-center justify-center p-4 bg-slate-950/50 backdrop-blur-sm"
              onClick={(e) => {
                // Only block cancel-via-backdrop during an in-flight
                // save (the user would lose the save ack). During all
                // other states the backdrop acts as "Return to editor".
                if (
                  e.target === e.currentTarget
                  && closeFlow !== 'reviewing-saving'
                ) {
                  returnToEditorFromCloseFlow()
                }
              }}
              role="dialog"
              aria-modal="true"
              aria-label="Spell Check on close"
              data-testid="close-flow-modal"
            >
              <div className="bg-white rounded-xl shadow-2xl w-full max-w-md overflow-hidden flex flex-col max-h-[85vh]">
                {/* Header. Icon + title track the current state. */}
                <div
                  className={`px-5 py-3.5 border-b flex items-center gap-2 ${
                    closeFlow === 'reviewing-error'
                      ? 'bg-gradient-to-r from-rose-50 to-amber-50 border-rose-200'
                      : closeFlow === 'reviewing-results'
                        ? 'bg-gradient-to-r from-emerald-50 to-sky-50 border-emerald-200'
                        : 'bg-gradient-to-r from-slate-50 to-sky-50 border-slate-200'
                  }`}
                >
                  {closeFlow === 'reviewing-error' ? (
                    <AlertTriangle className="w-4 h-4 text-rose-600" />
                  ) : closeFlow === 'reviewing-results' ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  ) : (closeFlow === 'reviewing-saving' || closeFlow === 'reviewing-running') ? (
                    <Loader2 className="w-4 h-4 text-sky-600 animate-spin" />
                  ) : (
                    <FileText className="w-4 h-4 text-sky-600" />
                  )}
                  <h2 className="text-sm font-bold text-slate-900" data-testid="close-flow-title">
                    {closeFlow === 'confirm' && 'Close Language Editor'}
                    {closeFlow === 'reviewing-saving' && 'Saving your changes…'}
                    {closeFlow === 'reviewing-running' && 'Running Spell Check…'}
                    {closeFlow === 'reviewing-results' && (
                      `Spell Check Completed — ${closeFlowReviewResults.length} ${
                        closeFlowReviewResults.length === 1 ? 'finding' : 'findings'
                      }`
                    )}
                    {closeFlow === 'reviewing-error' && 'Spell Check failed'}
                  </h2>
                </div>

                <div className="px-5 py-4 text-sm text-slate-700 overflow-y-auto">
                  {closeFlow === 'confirm' && (
                    <p>
                      How would you like to close this file? Review Findings runs Spell Check and shows the results here, in this dialog, without touching the side panel. Close Without Review saves your edits and returns to the chapter without running Spell Check.
                    </p>
                  )}
                  {closeFlow === 'reviewing-saving' && (
                    // Review Findings path — the save is a prerequisite
                    // of the spell-check-only POST so the backend keys
                    // its cache on the latest DOCX bytes.
                    <p>Persisting your latest edits so Spell Check analyses the saved content.</p>
                  )}
                  {closeFlow === 'reviewing-running' && (
                    <>
                      {/* Caption first, then the bar, per the brief:
                          the spelling engine does not stream progress
                          — it either hits the content-hash cache
                          (returns in <100ms) or runs the full doc
                          pass to completion. An indeterminate bar is
                          honest about that: it tells the user work is
                          happening without pretending to know the
                          percentage. */}
                      <p
                        data-testid="close-flow-running-caption"
                        className="font-medium text-slate-700"
                      >
                        Running Spell Check…
                      </p>
                      <div
                        role="progressbar"
                        aria-label="Spell Check progress"
                        aria-busy="true"
                        data-testid="close-flow-progress"
                        className="mt-3 w-full h-1.5 rounded bg-slate-200 overflow-hidden relative"
                      >
                        {/* The sliding chunk is styled with inline
                            keyframes below so Tailwind JIT doesn't
                            need a config entry just for this one
                            animation. */}
                        <span className="cf-indeterminate-bar absolute top-0 left-0 h-full w-1/3 rounded bg-sky-500" />
                      </div>
                      <style>{`
                        @keyframes cf-indeterminate {
                          0%   { transform: translateX(-100%); }
                          50%  { transform: translateX(150%); }
                          100% { transform: translateX(300%); }
                        }
                        .cf-indeterminate-bar {
                          animation: cf-indeterminate 1.6s cubic-bezier(.65,0,.35,1) infinite;
                        }
                      `}</style>
                    </>
                  )}
                  {closeFlow === 'reviewing-results' && (
                    closeFlowReviewResults.length === 0 ? (
                      <div
                        data-testid="close-flow-no-findings"
                        className="text-sm text-emerald-700 bg-emerald-50 border border-emerald-200 rounded px-3 py-2"
                      >
                        No spelling issues found in the current content.
                      </div>
                    ) : (
                      <ul
                        data-testid="close-flow-findings-list"
                        className="divide-y divide-slate-100 border border-slate-200 rounded overflow-hidden"
                      >
                        {closeFlowReviewResults.map((f) => (
                          <li
                            key={f.id}
                            data-testid="close-flow-finding-item"
                            className="px-3 py-2 flex items-start gap-3 text-xs"
                          >
                            <span className="min-w-[1.5rem] text-slate-400 font-mono shrink-0 pt-0.5">
                              ¶{f.para_index + 1}
                            </span>
                            <div className="flex-1 min-w-0">
                              <div className="flex flex-wrap items-baseline gap-x-2">
                                <span className="font-semibold text-rose-600 line-through">
                                  {f.original_text}
                                </span>
                                {f.suggestion && f.suggestion !== f.original_text && (
                                  <>
                                    <span className="text-slate-400">→</span>
                                    <span className="font-semibold text-emerald-700">
                                      {f.suggestion}
                                    </span>
                                  </>
                                )}
                              </div>
                              {f.alt_suggestions && f.alt_suggestions.length > 0 && (
                                <div className="mt-0.5 text-[10.5px] text-slate-500">
                                  alt: {f.alt_suggestions.slice(0, 3).join(', ')}
                                </div>
                              )}
                              {f.message && (
                                <div className="mt-0.5 text-[10.5px] text-slate-500 leading-snug">
                                  {f.message}
                                </div>
                              )}
                            </div>
                          </li>
                        ))}
                      </ul>
                    )
                  )}
                  {closeFlow === 'reviewing-error' && (
                    <div className="space-y-2">
                      <p className="text-sm">
                        Spell Check did not finish, but your edits are safe.
                      </p>
                      {closeFlowError && (
                        <p className="text-xs font-mono text-rose-700 bg-rose-50 border border-rose-200 rounded px-2 py-1">
                          {closeFlowError}
                        </p>
                      )}
                    </div>
                  )}
                </div>

                <div className="px-5 py-3 border-t border-slate-200 bg-slate-50 flex items-center justify-end gap-2">
                  {closeFlow === 'confirm' && (
                    <>
                      <button
                        type="button"
                        onClick={returnToEditorFromCloseFlow}
                        data-testid="close-flow-cancel"
                        className="px-3 py-1.5 text-xs font-semibold text-slate-700 rounded border border-slate-300 bg-white hover:bg-slate-100 transition-colors cursor-pointer"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        onClick={handleCloseFlowSkipReview}
                        data-testid="close-flow-close-without-review"
                        className="px-3 py-1.5 text-xs font-semibold text-slate-700 rounded border border-slate-300 bg-white hover:bg-slate-100 transition-colors cursor-pointer"
                      >
                        Close Without Review
                      </button>
                      <button
                        type="button"
                        onClick={handleCloseFlowReview}
                        data-testid="close-flow-review"
                        className="px-3 py-1.5 text-xs font-semibold text-white rounded border border-sky-500 bg-sky-600 hover:bg-sky-700 transition-colors cursor-pointer"
                      >
                        Review Findings
                      </button>
                    </>
                  )}
                  {closeFlow === 'reviewing-running' && (
                    <button
                      type="button"
                      onClick={returnToEditorFromCloseFlow}
                      data-testid="close-flow-cancel-review"
                      className="px-3 py-1.5 text-xs font-semibold text-slate-700 rounded border border-slate-300 bg-white hover:bg-slate-100 transition-colors cursor-pointer"
                    >
                      Cancel
                    </button>
                  )}
                  {closeFlow === 'reviewing-results' && (
                    <>
                      <button
                        type="button"
                        onClick={returnToEditorFromCloseFlow}
                        data-testid="close-flow-return"
                        className="px-3 py-1.5 text-xs font-semibold text-slate-700 rounded border border-slate-300 bg-white hover:bg-slate-100 transition-colors cursor-pointer"
                      >
                        Return to Editor
                      </button>
                      <button
                        type="button"
                        onClick={handleCloseFlowSkipReview}
                        data-testid="close-flow-close-after-review"
                        className="px-3 py-1.5 text-xs font-semibold text-white rounded border border-slate-500 bg-slate-600 hover:bg-slate-700 transition-colors cursor-pointer"
                      >
                        Close
                      </button>
                    </>
                  )}
                  {closeFlow === 'reviewing-error' && (
                    <button
                      type="button"
                      onClick={returnToEditorFromCloseFlow}
                      data-testid="close-flow-return"
                      className="px-3 py-1.5 text-xs font-semibold text-slate-700 rounded border border-slate-300 bg-white hover:bg-slate-100 transition-colors cursor-pointer"
                    >
                      Return to Editor
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}


          {/* ── RIGHT SIDE: SIDE PANEL (CLARITY DESIGN) ── */}
          <aside className="w-[420px] bg-white border-l border-slate-100 flex flex-col flex-shrink-0 overflow-hidden">
            
            {/* Right-panel header — search + category filter chips.
                Progress greeting removed per UX request; the overall
                resolved progress bar in the top header already carries
                the same signal. */}
            <div className="p-5 border-b border-slate-100 flex-shrink-0">
              {/* Pill Search Input */}
              {activeRightTab !== 'rules' && activeRightTab !== 'comments' && activeRightTab !== 'ignored' && (
                <div className="relative">
                  <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                  <input
                    type="text"
                    placeholder="Search suggestions…"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    className="w-full bg-slate-50 border border-slate-200 rounded-full pl-9 pr-3 py-2 text-sm text-slate-800 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-violet-200 focus:border-violet-300 transition-all"
                  />
                </div>
              )}

              {/* Category Filter Chips */}
              <div
                className={`flex items-center gap-1.5 flex-wrap ${
                  activeRightTab !== 'rules' && activeRightTab !== 'comments' && activeRightTab !== 'ignored' ? 'mt-3' : ''
                }`}
              >
                <button
                  onClick={() => setActiveRightTab('all')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-semibold ${
                    activeRightTab === 'all'
                      ? 'bg-violet-600 text-white shadow-sm'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                  }`}
                  data-testid="chip-all"
                >
                  All {pendingFindings.length}
                </button>

                {/* Chip order:
                      1. Abbreviations       (actionable)
                      2. Medical Terms       (actionable)
                      3. Hyphenation         (actionable)
                      4. Grammar             (actionable)
                      5. Spelling            (actionable)
                      6. Punctuation and
                         Capitalization      (actionable; internal id "sentence")
                      7. Spell Check         (actionable; internal id "typo")
                      8. Inclusive           (VIEW-ONLY)
                      9. Comments            (VIEW-ONLY)
                    All chips render from first load. ``isChipVisible``
                    always returns true for actionable categories, and
                    ``allActionableCategoriesComplete`` is hard-coded
                    true so the Inclusive + Comments gates below let
                    them through immediately. Backend ``category``
                    values and ``activeRightTab`` identifiers
                    unchanged — this is a presentation-only policy. */}
                {isChipVisible('abbreviations') && (
                <button
                  onClick={() => setActiveRightTab('abbreviations')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'abbreviations'
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'bg-indigo-50 text-indigo-700 hover:bg-indigo-100'
                  }`}
                  title="Abbreviation expansion and first-use rules (workbook-driven)"
                  data-testid="chip-abbreviations"
                >
                  Abbreviations {abbreviationFindings.length}
                </button>
                )}

                {isChipVisible('medical_terms') && (
                <button
                  onClick={() => setActiveRightTab('medical_terms')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'medical_terms'
                      ? 'bg-emerald-600 text-white shadow-sm'
                      : 'bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                  }`}
                  title="Medical Terminology workbook rules"
                  data-testid="chip-medical_terms"
                >
                  Medical Terms {medicalTermsFindings.length}
                </button>
                )}

                {isChipVisible('genus_species') && (
                <button
                  onClick={() => setActiveRightTab('genus_species')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'genus_species'
                      ? 'bg-lime-600 text-white shadow-sm'
                      : 'bg-lime-50 text-lime-700 hover:bg-lime-100'
                  }`}
                  title="Genus-Species binomial name validation (first-use, capitalisation, italic reminder, ambiguous abbreviations, Salmonella serovar)"
                  data-testid="chip-genus_species"
                >
                  Genus-Species {genusSpeciesFindings.length}
                </button>
                )}

                {/* Project-Specific — visible whenever the project has
                    the feature configured AND enabled (not gated on
                    per-chapter finding count). Keeps the chip row quiet
                    on non-opted-in projects (eg. non-Jensen titles)
                    while letting the CE see at a glance that the
                    feature is active for the current chapter even when
                    this chapter has zero matches. */}
                {projectSpecificConfigured && (
                <button
                  onClick={() => setActiveRightTab('project_specific')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'project_specific'
                      ? 'bg-fuchsia-600 text-white shadow-sm'
                      : 'bg-fuchsia-50 text-fuchsia-700 hover:bg-fuchsia-100'
                  }`}
                  title="Project-Specific term consistency — selected terms validated across every chapter in the project"
                  data-testid="chip-project_specific"
                >
                  Project-Specific {projectSpecificFindings.length}
                </button>
                )}

                {isChipVisible('hyphenation') && (
                <button
                  onClick={() => setActiveRightTab('hyphenation')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'hyphenation'
                      ? 'bg-teal-500 text-white shadow-sm'
                      : 'bg-teal-50 text-teal-700 hover:bg-teal-100'
                  }`}
                  title="Hyphen and en-dash workbook rules"
                  data-testid="chip-hyphenation"
                >
                  Hyphenated Words {hyphenationFindings.length}
                </button>
                )}

                {isChipVisible('grammar') && (
                <button
                  onClick={() => setActiveRightTab('grammar')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'grammar'
                      ? 'bg-orange-500 text-white shadow-sm'
                      : 'bg-orange-50 text-orange-700 hover:bg-orange-100'
                  }`}
                  data-testid="chip-grammar"
                >
                  Grammar {grammarFindings.length}
                </button>
                )}

                {isChipVisible('spelling') && (
                <button
                  onClick={() => setActiveRightTab('spelling')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'spelling'
                      ? 'bg-sky-500 text-white shadow-sm'
                      : 'bg-sky-50 text-sky-700 hover:bg-sky-100'
                  }`}
                  data-testid="chip-spelling"
                >
                  Spelling {spellingFindings.length}
                </button>
                )}

                {isChipVisible('sentence') && (
                <button
                  onClick={() => setActiveRightTab('sentence')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'sentence'
                      ? 'bg-yellow-500 text-white shadow-sm'
                      : 'bg-yellow-50 text-yellow-700 hover:bg-yellow-100'
                  }`}
                  title="Punctuation and capitalization (long sentences, passive voice, terminal punctuation, start capital, …)"
                  data-testid="chip-sentence"
                >
                  Punctuation and Capitalization {sentenceFindings.length}
                </button>
                )}

                {isChipVisible('typo') && (
                <button
                  onClick={() => setActiveRightTab('typo')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'typo'
                      ? 'bg-red-500 text-white shadow-sm'
                      : 'bg-red-50 text-red-700 hover:bg-red-100'
                  }`}
                  title="Likely typos detected by the spell checker"
                  data-testid="chip-typo"
                >
                  Spell Check {typoFindings.length}
                </button>
                )}

                {/* Inclusive — VIEW-ONLY. Hidden until every actionable
                    category chip is fully resolved. Accept/Edit/Ignore
                    are suppressed inside the Inclusive tab (see the
                    renderFlatFindingCard view-only branch). Highlight
                    stays available because the spec explicitly covers
                    only the three resolution actions. */}
                {categoryWorkflow.allActionableCategoriesComplete && (
                <button
                  onClick={() => setActiveRightTab('bias')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium ${
                    activeRightTab === 'bias'
                      ? 'bg-rose-500 text-white shadow-sm'
                      : 'bg-rose-50 text-rose-700 hover:bg-rose-100'
                  }`}
                  title="Inclusive language findings + term-list highlights (view-only)"
                  data-testid="chip-bias"
                >
                  Inclusive {inclusiveFindings.length}
                </button>
                )}

                {/* Comments — VIEW-ONLY reviewer annotations. Follows
                    Inclusive in the chain: unlocks once every actionable
                    category is complete. */}
                {categoryWorkflow.allActionableCategoriesComplete && (
                <button
                  onClick={() => setActiveRightTab('comments')}
                  className={`chip px-3 py-1.5 rounded-full text-xs font-medium flex items-center gap-1 ${
                    activeRightTab === 'comments'
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'bg-indigo-50 text-indigo-700 hover:bg-indigo-100'
                  }`}
                  data-testid="chip-comments"
                >
                  <MessageSquare size={12} />
                  Comments {comments.length}
                </button>
                )}

                {/* CE Support Rules Manager chip (Sliders icon) removed
                    from the badges row per UX request. The rules tab's
                    content panel below stays wired up, so programmatic
                    callers / Editorial Standards → Rules continue to
                    manage the rule configuration. */}
              </div>
            </div>

            {/* Panel Content Body */}
            <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-slate-50/50">
              {activeRightTab === 'comments' ? (
                /* ── DEDICATED COMMENTS / AUTHOR QUERIES (AQ) TAB ── */
                <div className="space-y-4">
                  {/* Compose New AQ Comment */}
                  <div className="bg-white p-4 rounded-2xl border border-slate-100 shadow-sm space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-slate-800 flex items-center gap-1.5">
                        <MessageCircle size={14} className="text-violet-600" /> Post Author Query / AQ Comment
                      </span>
                      <span className="text-[10px] text-slate-400">Attached to document</span>
                    </div>

                    {/* Attached Selection Badge */}
                    {selectedEditorText ? (
                      <div className="bg-amber-50 border border-amber-200 rounded-xl p-2.5 text-xs text-amber-800 flex items-center justify-between shadow-xs">
                        <span className="truncate max-w-[280px]">
                          <strong>Attached to selection:</strong> "{selectedEditorText}"
                        </span>
                        <span className="text-[10px] bg-amber-200 text-amber-900 px-2 py-0.5 rounded-full font-bold uppercase shrink-0">Selected</span>
                      </div>
                    ) : (
                      <div className="bg-slate-50 border border-slate-200 rounded-xl p-2.5 text-xs text-slate-500 italic">
                        💡 Select text in the document editor to anchor your AQ comment directly.
                      </div>
                    )}

                    {/* Quick Preset Buttons */}
                    <div className="flex flex-wrap gap-1.5">
                      {[
                        'AQ: Please cite reference in text.',
                        'AQ: Define abbreviation on first use.',
                        'AQ: Verify numerical data accuracy.',
                        'AQ: Confirm author name spelling.'
                      ].map((preset, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => handleCreateComment(preset)}
                          className="px-2 py-1 rounded-full bg-slate-100 hover:bg-slate-200 text-slate-600 text-[10px] font-medium transition-colors flex items-center gap-1"
                        >
                          <Plus size={10} /> {preset}
                        </button>
                      ))}
                    </div>

                    <textarea
                      rows={3}
                      placeholder="Type an Author Query (AQ) comment or editor note..."
                      value={newCommentText}
                      onChange={(e) => setNewCommentText(e.target.value)}
                      className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 text-xs text-slate-800 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-violet-200 resize-none"
                    />

                    <div className="flex justify-end">
                      <button
                        onClick={() => handleCreateComment()}
                        disabled={submittingComment || !newCommentText.trim()}
                        className="px-4 py-1.5 rounded-full bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold flex items-center gap-1.5 shadow-sm transition-all disabled:opacity-50"
                      >
                        {submittingComment ? <Loader2 size={13} className="animate-spin" /> : <MessageSquare size={13} />}
                        Post AQ Comment
                      </button>
                    </div>
                  </div>

                  {/* Shared comments panel: threads, replies, resolve, delete / restore, stage history */}
                  <div className="bg-white rounded-2xl border border-slate-100 shadow-sm overflow-hidden">
                    <CommentsPanel fileId={normalizedFileId} editorRef={editorRef} />
                  </div>

                  {/* Tracked changes from every stage: accept / reject per change or by author */}
                  <div className="h-[420px]">
                    <ChangesReviewPanel editor={editorRef.current?.editor ?? null} />
                  </div>
                </div>
              ) : activeRightTab === 'ignored' ? (
                <IgnoredTermsPanel
                  findings={filteredIgnoredFindings}
                  totalCount={ignoredFindings.length}
                  categoryOptions={ignoredCategoryOptions}
                  searchQuery={ignoredSearchQuery}
                  onSearchChange={setIgnoredSearchQuery}
                  categoryFilter={ignoredCategoryFilter}
                  onCategoryFilterChange={setIgnoredCategoryFilter}
                  onRestore={(ignored) => {
                    // The panel's narrower ``IgnoredFinding`` shape is a
                    // structural subset of ``Finding``; look up the full
                    // record so ``requestRestore`` can inspect fields the
                    // panel doesn't carry (e.g. the live ``ignore_scope``
                    // + any sibling references used to decide whether to
                    // confirm the cascade).
                    const full = findings.find(f => f.id === ignored.id)
                    if (full) requestRestore(full)
                  }}
                  isRestoring={isRestoringFinding}
                  onBack={closeIgnoredPanel}
                />
              ) : activeRightTab === 'highlights' ? (
                <HighlightedTermsPanel
                  findings={filteredHighlightedFindings}
                  totalCount={highlightedFindings.length}
                  categoryOptions={highlightsCategoryOptions}
                  searchQuery={highlightsSearchQuery}
                  onSearchChange={setHighlightsSearchQuery}
                  categoryFilter={highlightsCategoryFilter}
                  onCategoryFilterChange={setHighlightsCategoryFilter}
                  onNavigate={(h) => {
                    scrollEditorToParaIndex(h.para_index, h.start_offset, h.end_offset)
                  }}
                  onRemove={(highlighted) => {
                    // Dedicated ``/unhighlight`` path — never the
                    // Ignored Items Restore endpoint. The panel's
                    // ``HighlightedFinding`` shape is a structural
                    // subset of ``Finding`` so we look up the full
                    // record to keep the handler signature stable.
                    const full = findings.find(f => f.id === highlighted.id)
                    if (full) executeUnhighlight(full)
                  }}
                  isRemoving={isRemovingHighlight}
                  onBack={closeHighlightsPanel}
                />
              ) : activeRightTab === 'project_specific' ? (
                <div className="space-y-3" data-testid="project-specific-view">
                  {/* Manage Terms — inline panel so the CE doesn't need
                      a modal. Lists every configured term with a
                      per-row enable / preferred control, then shows the
                      Save button. Findings for THIS chapter render
                      below so the CE can edit the configuration and see
                      which matches would survive in one place. */}
                  <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-4 space-y-3" data-testid="project-specific-manage">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div>
                        <h3 className="text-xs font-semibold text-slate-800">
                          Manage Project-Specific Terms
                          {projectSpecificConfig.label ? (
                            <span className="ml-2 text-fuchsia-700">· {projectSpecificConfig.label}</span>
                          ) : null}
                        </h3>
                        <p className="text-[11px] text-slate-500 mt-0.5">
                          Project-level configuration. Changes apply to every chapter in this project on the next analyze.
                        </p>
                      </div>
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600 whitespace-nowrap">
                          <input
                            type="checkbox"
                            checked={projectSpecificConfig.enabled}
                            onChange={e => setProjectSpecificConfig(prev => ({ ...prev, enabled: e.target.checked }))}
                            data-testid="project-specific-enabled"
                          />
                          Feature enabled
                        </label>
                        {projectSpecificConfig.terms.length === 0 && (
                          <button
                            type="button"
                            onClick={seedProjectSpecificJensen}
                            disabled={projectSpecificSeeding}
                            className="px-2.5 py-1 rounded-full bg-white hover:bg-fuchsia-50 border border-fuchsia-200 text-[11px] font-semibold text-fuchsia-700 flex items-center gap-1 transition-colors disabled:opacity-50 whitespace-nowrap"
                            data-testid="project-specific-seed"
                          >
                            {projectSpecificSeeding ? <Loader2 size={11} className="animate-spin" /> : null}
                            Install Jensen defaults
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={saveProjectSpecificConfig}
                          disabled={projectSpecificSaving}
                          className="px-3 py-1 rounded-full bg-fuchsia-600 hover:bg-fuchsia-500 text-white text-[11px] font-semibold flex items-center gap-1 transition-colors disabled:opacity-50 whitespace-nowrap"
                          data-testid="project-specific-save"
                        >
                          {projectSpecificSaving ? <Loader2 size={11} className="animate-spin" /> : null}
                          Save
                        </button>
                      </div>
                    </div>

                    {projectSpecificConfig.terms.length === 0 ? (
                      <div className="py-8 text-center text-slate-400 text-xs border border-dashed border-slate-200 rounded-xl">
                        No terms configured for this project yet.
                        Click <strong className="text-slate-600">Install Jensen defaults</strong> to pre-populate the 10 canonical variants.
                      </div>
                    ) : (
                      <ul className="divide-y divide-slate-100" data-testid="project-specific-term-list">
                        {projectSpecificConfig.terms.map(t => {
                          const group = t.group || null
                          const preferredOnOtherInGroup =
                            group
                              ? projectSpecificConfig.terms.some(x => x.id !== t.id && x.group === group && x.preferred)
                              : false
                          return (
                            <li
                              key={t.id}
                              data-testid="project-specific-term-row"
                              data-term-id={t.id}
                              className="py-2 flex items-start gap-3 flex-wrap"
                            >
                              <label className="inline-flex items-center gap-1.5 pt-0.5">
                                <input
                                  type="checkbox"
                                  checked={t.selected}
                                  onChange={e => updateProjectSpecificTerm(t.id, { selected: e.target.checked })}
                                  data-testid="project-specific-term-selected"
                                  data-term-id={t.id}
                                />
                              </label>
                              <div className="flex-1 min-w-0">
                                <div className="text-sm text-slate-800 font-medium break-words">
                                  {t.term}
                                </div>
                                <div className="text-[11px] text-slate-500 flex items-center gap-2 flex-wrap mt-0.5">
                                  <span className="font-mono text-slate-400">{t.id}</span>
                                  {group ? (
                                    <span className="inline-flex items-center px-1.5 py-0.5 rounded-full bg-slate-100 text-slate-600">
                                      group: {group}
                                    </span>
                                  ) : (
                                    <span className="italic text-slate-400">standalone — no sibling variants</span>
                                  )}
                                </div>
                              </div>
                              <div className="flex items-center gap-2 whitespace-nowrap">
                                {group ? (
                                  <label className="inline-flex items-center gap-1 text-[11px] text-slate-600">
                                    <input
                                      type="radio"
                                      name={`ps-preferred-${group}`}
                                      checked={t.preferred}
                                      onChange={() => setProjectSpecificPreferred(t.id)}
                                      data-testid="project-specific-term-preferred"
                                      data-term-id={t.id}
                                    />
                                    Preferred
                                  </label>
                                ) : null}
                                {t.preferred && (
                                  <button
                                    type="button"
                                    onClick={() => clearProjectSpecificPreferred(t.id)}
                                    className="text-[11px] text-slate-400 hover:text-slate-600 underline decoration-dotted"
                                    data-testid="project-specific-term-preferred-clear"
                                  >
                                    clear
                                  </button>
                                )}
                                {!group && preferredOnOtherInGroup ? null : null}
                              </div>
                            </li>
                          )
                        })}
                      </ul>
                    )}
                  </div>

                  {/* Live findings list for THIS chapter. Reuses the
                      per-finding card renderer so the cards look and
                      behave identically to every other category. The
                      "configured terms" count (above) is deliberately
                      independent of this "findings" count (below) —
                      selecting more terms does not immediately create
                      findings; they appear on the next analyze. */}
                  {projectSpecificFindings.length === 0 ? (
                    <div className="py-8 text-center text-slate-400 text-xs bg-white rounded-2xl border border-slate-100 p-6 shadow-sm">
                      No project-specific matches in this chapter.
                      Open the <strong className="text-slate-600">All Chapters</strong> endpoint or navigate to another chapter to see matches elsewhere in the project.
                    </div>
                  ) : (
                    activeCategoryFindings.map(renderFlatFindingCard)
                  )}
                </div>
              ) : activeRightTab !== 'rules' ? (
                loading ? (
                  <div
                    data-testid="findings-loading"
                    className="py-12 flex flex-col items-center gap-2 text-center text-slate-500 text-xs"
                  >
                    <Loader2 className="animate-spin text-violet-600" size={20} />
                    <span className="font-medium">{loadingMessage}</span>
                  </div>
                ) : initJobError ? (
                  <div
                    data-testid="findings-error"
                    className="py-12 flex flex-col items-center gap-3 text-center text-slate-600 text-xs"
                  >
                    <AlertTriangle className="text-rose-500" size={22} />
                    <div className="text-sm font-bold text-slate-800">
                      Could not load findings
                    </div>
                    <div className="max-w-xs leading-relaxed text-slate-500">
                      {initJobError}
                    </div>
                    <div className="mt-2 flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => { setInitJobError(null); initJob() }}
                        className="px-3 py-1 text-[11px] font-semibold text-white bg-sky-600 hover:bg-sky-700 border border-sky-500 rounded transition-colors cursor-pointer"
                      >
                        Retry
                      </button>
                      <button
                        type="button"
                        onClick={cancelInitJob}
                        className="px-3 py-1 text-[11px] font-semibold text-slate-700 bg-white hover:bg-slate-100 border border-slate-300 rounded transition-colors cursor-pointer"
                      >
                        Back to Chapter
                      </button>
                    </div>
                  </div>
                ) : activeCategoryFindings.length === 0 ? (
                  <div className="py-12 text-center text-slate-400 text-xs">
                    No suggestions found in this category.
                  </div>
                ) : (
                  <>
                    {(() => {
                      // Category-level action bar. Rendered for every
                      // ACTIONABLE finding category — not for ``all``,
                      // ``bias`` (Inclusive is view-only per spec), or
                      // ``comments``. Shows Accept All / Ignore All
                      // against the full pending set, plus Accept
                      // Selected / Ignore Selected when the user has
                      // ticked individual checkboxes.
                      const ACTIONABLE_TABS = new Set([
                        'abbreviations', 'medical_terms', 'genus_species',
                        'hyphenation', 'grammar', 'spelling', 'sentence', 'typo',
                      ])
                      if (!ACTIONABLE_TABS.has(activeRightTab)) return null
                      const pendingIds = activeCategoryFindings
                        .filter(f => f.status !== 'accepted' && f.status !== 'edited' && f.status !== 'rejected')
                        .map(f => f.id)
                      const selectedInCategory = pendingIds.filter(id => selectedFindingIds.has(id))
                      if (pendingIds.length === 0) return null
                      return (
                        <div
                          className="sticky top-0 z-10 mb-3 flex items-center justify-between gap-2 flex-wrap px-3 py-2 rounded-xl border border-slate-200 bg-white/95 backdrop-blur-sm shadow-sm"
                          data-testid="category-action-bar"
                        >
                          <div className="flex items-center gap-2 text-xs text-slate-600 flex-wrap min-w-0">
                            <span className="font-semibold text-slate-800 whitespace-nowrap">
                              {pendingIds.length} pending
                            </span>
                            {selectedInCategory.length > 0 && (
                              <span className="text-indigo-600 font-medium whitespace-nowrap">
                                · {selectedInCategory.length} selected
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-1.5 flex-wrap justify-end min-w-0">
                            {selectedInCategory.length > 0 ? (
                              <>
                                <button
                                  type="button"
                                  onClick={() => handleBulkDecide(selectedInCategory, 'accepted')}
                                  className="px-2.5 py-1 rounded-full bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-semibold"
                                  data-testid="category-accept-selected"
                                >
                                  Accept Selected ({selectedInCategory.length})
                                </button>
                                <button
                                  type="button"
                                  onClick={() => {
                                    if (
                                      window.confirm(
                                        `Ignore ${selectedInCategory.length} selected finding${selectedInCategory.length === 1 ? '' : 's'}?`,
                                      )
                                    ) {
                                      handleBulkDecide(selectedInCategory, 'rejected')
                                    }
                                  }}
                                  className="px-2.5 py-1 rounded-full border border-slate-200 hover:bg-slate-50 text-[11px] font-semibold text-slate-600"
                                  data-testid="category-ignore-selected"
                                >
                                  Ignore Selected ({selectedInCategory.length})
                                </button>
                                <button
                                  type="button"
                                  onClick={clearSelection}
                                  className="px-2.5 py-1 text-[11px] text-slate-400 hover:text-slate-600 underline decoration-dotted"
                                  data-testid="category-clear-selection"
                                >
                                  Clear
                                </button>
                              </>
                            ) : (
                              <>
                                <button
                                  type="button"
                                  onClick={() => handleBulkDecide(pendingIds, 'accepted')}
                                  className="px-2.5 py-1 rounded-full bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-semibold whitespace-nowrap"
                                  data-testid="category-accept-all"
                                >
                                  Accept All ({pendingIds.length})
                                </button>
                                <button
                                  type="button"
                                  onClick={() => {
                                    if (
                                      window.confirm(
                                        `Ignore all ${pendingIds.length} pending finding${pendingIds.length === 1 ? '' : 's'} in this category?`,
                                      )
                                    ) {
                                      handleBulkDecide(pendingIds, 'rejected')
                                    }
                                  }}
                                  className="px-2.5 py-1 rounded-full border border-slate-200 hover:bg-slate-50 text-[11px] font-semibold text-slate-600 whitespace-nowrap"
                                  data-testid="category-ignore-all"
                                >
                                  Ignore All ({pendingIds.length})
                                </button>
                                {/* Ignored Items + Highlighted Terms — the
                                    two review queues live on this bar per
                                    the revised spec. Counts reflect the
                                    whole document (not just this category)
                                    so the reviewer sees the full backlog
                                    from any actionable tab. Muted-indigo
                                    for Ignored vs. amber for Highlighted
                                    mirrors the colour used on each
                                    finding card's Ignore / Highlight
                                    buttons so the toolbar entries connect
                                    visually to the per-row action that
                                    populates them. ``whitespace-nowrap``
                                    keeps each button's text un-broken so
                                    the surrounding ``flex-wrap`` parent
                                    can move buttons to the next line as
                                    whole units instead of mid-label. */}
                                <button
                                  type="button"
                                  onClick={openIgnoredPanel}
                                  className="px-2.5 py-1 rounded-full bg-indigo-50 hover:bg-indigo-100 border border-indigo-200 text-[11px] font-semibold text-indigo-700 flex items-center gap-1 whitespace-nowrap transition-colors"
                                  data-testid="category-ignored-items"
                                  title="Review and restore ignored findings"
                                >
                                  <XCircle size={11} />
                                  Ignored Items ({ignoredFindings.length})
                                </button>
                                <button
                                  type="button"
                                  onClick={openHighlightsPanel}
                                  className="px-2.5 py-1 rounded-full bg-amber-50 hover:bg-amber-100 border border-amber-200 text-[11px] font-semibold text-amber-800 flex items-center gap-1 whitespace-nowrap transition-colors"
                                  data-testid="category-highlighted-terms"
                                  title="Review and remove highlighted terms"
                                >
                                  <Highlighter size={11} />
                                  Highlighted Terms ({highlightedFindings.length})
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      )
                    })()}
                    {activeRightTab === 'abbreviations' ? (
                  // Grouped-card render path — multi-occurrence AB
                  // groups render as ONE outer card containing a
                  // header and compact occurrence rows (see
                  // ``renderAbbreviationGroupCard`` just above the
                  // return). Singleton AB groups and findings
                  // without a group_key (ungrouped) fall through
                  // to the flat ``renderFlatFindingCard`` renderer
                  // so DN rules and lone abbreviations keep their
                  // existing look.
                  abbreviationGroups.flatMap(group =>
                    isDisplayableGroup(group)
                      ? [renderAbbreviationGroupCard(group)]
                      : group.items.map(renderFlatFindingCard)
                  )
                ) : (
                  activeCategoryFindings.map(renderFlatFindingCard)
                )}
                  </>
                )
              ) : (
                /* ── CE SUPPORT RULES MANAGER TAB ── */
                <div className="space-y-4">
                  <div className="bg-white p-5 rounded-2xl border border-slate-100 shadow-sm space-y-3">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-semibold text-slate-800">CE Support Rules Manager</h3>
                      <button
                        onClick={handleSaveRulesToCESupport}
                        disabled={savingRules}
                        className="px-3.5 py-1.5 rounded-full bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold transition-colors disabled:opacity-50 shadow-sm"
                      >
                        {savingRules ? 'Saving...' : 'Save to CE Support'}
                      </button>
                    </div>
                    <p className="text-xs text-slate-500">Select active style profile template for project:</p>
                    <select
                      value={selectedProfileKey}
                      onChange={e => setSelectedProfileKey(e.target.value)}
                      className="w-full bg-slate-50 border border-slate-200 rounded-xl p-2.5 text-xs text-slate-800 focus:outline-none focus:ring-2 focus:ring-violet-200 font-medium"
                    >
                      {Object.entries(availableProfiles).map(([key, prof]) => (
                        <option key={key} value={key}>{prof.name}</option>
                      ))}
                    </select>
                  </div>
                </div>
              )}
            </div>
          </aside>

        </div>
      )}

      {/* ══ INLINE EDIT CONTEXT POPOVER ═══════════════════════════════════════ */}
      {inlinePopover && (() => {
        const target = findings.find(f => f.id === inlinePopover.findingId)
        const dict: Record<string, string> = activeRulesConfig?.variant_to_canonical || {}
        const expansion = dict[inlinePopover.originalText] || dict[inlinePopover.originalText.toLowerCase()] || null
        // Mirror the Replace-with pre-fill: the chip label and its
        // click-to-apply value both reshape the raw backend suggestion to
        // match the original's casing pattern so the reviewer sees ONE
        // consistent cased suggestion in the popover.
        const rawSuggestion = target?.suggestion && target.suggestion !== target.original_text ? target.suggestion : null
        const ruleSuggestion = rawSuggestion ? matchCasePattern(rawSuggestion, inlinePopover.originalText) : null
        // Position below the span, clamp to viewport.
        const POPOVER_W = 320
        const top = inlinePopover.anchor.top + inlinePopover.anchor.height + 6
        const left = Math.max(8, Math.min(window.innerWidth - POPOVER_W - 8, inlinePopover.anchor.left))
        return (
          <div
            ref={inlinePopoverRef}
            style={{ position: 'fixed', top, left, width: POPOVER_W, zIndex: 100 }}
            className="bg-white border border-slate-200 shadow-2xl rounded-2xl p-3 text-slate-800"
            onMouseDown={e => e.stopPropagation()}
          >
            <div className="flex items-center justify-between mb-2">
              <span className="text-[10px] font-bold uppercase tracking-wide text-violet-600">Edit occurrence</span>
              <button
                onClick={closeInlinePopover}
                className="text-slate-400 hover:text-slate-700 text-xs leading-none"
                title="Close (Esc)"
                aria-label="Close"
              >✕</button>
            </div>

            <div className="text-[11px] text-slate-500 mb-1">Original</div>
            <div className="text-xs font-mono bg-slate-50 border border-slate-200 rounded-md px-2 py-1 mb-2 break-words">
              {inlinePopover.originalText}
            </div>

            {(expansion || ruleSuggestion || (target?.alt_suggestions && target.alt_suggestions.length > 0)) && (
              <div className="mb-2 flex flex-wrap gap-1">
                {expansion && (
                  <button
                    type="button"
                    onClick={() => setInlineInput(expansion)}
                    className="px-2 py-1 rounded-full text-[11px] font-medium bg-violet-50 text-violet-700 border border-violet-200 hover:bg-violet-100"
                    title="From project dictionary"
                  >
                    Expand: {expansion}
                  </button>
                )}
                {ruleSuggestion && (
                  <button
                    type="button"
                    onClick={() => setInlineInput(ruleSuggestion)}
                    className="px-2 py-1 rounded-full text-[11px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100"
                    title="Rule suggestion"
                  >
                    Suggestion: {ruleSuggestion}
                  </button>
                )}
                {/* Alternate replacements shipped by workbook rules (Dash_Rules
                    Suggestion 2 / Detect_List Suggestion 2 & 3). Picking an
                    alt writes it into the input; the existing Replace flow
                    then applies the chosen value through Track Changes. */}
                {target?.alt_suggestions?.map((alt, i) => {
                  const casedAlt = matchCasePattern(alt, inlinePopover.originalText)
                  return (
                    <button
                      key={`alt-${i}`}
                      type="button"
                      onClick={() => setInlineInput(casedAlt)}
                      className="px-2 py-1 rounded-full text-[11px] font-medium bg-teal-50 text-teal-700 border border-teal-200 hover:bg-teal-100"
                      title="Alternate suggestion"
                    >
                      Alt: {casedAlt}
                    </button>
                  )
                })}
              </div>
            )}

            <div className="text-[11px] text-slate-500 mb-1">Replace with</div>
            <input
              autoFocus
              type="text"
              value={inlineInput}
              onChange={e => setInlineInput(e.target.value)}
              onKeyDown={e => {
                if (e.key === 'Enter') { e.preventDefault(); applyInlineReplace(inlineInput) }
                else if (e.key === 'Escape') { e.preventDefault(); closeInlinePopover() }
              }}
              className="w-full text-sm px-2.5 py-1.5 bg-white border border-violet-300 rounded-md focus:outline-none focus:ring-2 focus:ring-violet-200"
              placeholder="Type replacement…"
            />

            <div className="flex flex-wrap gap-1 mt-2">
              <button
                type="button"
                onClick={() => setInlineInput(
                  applyCasePreservingStructure(inlineInput, inlinePopover.originalText, upperCase),
                )}
                className="px-2 py-1 rounded-md text-[11px] font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200"
              >UPPERCASE</button>
              <button
                type="button"
                onClick={() => setInlineInput(
                  applyCasePreservingStructure(inlineInput, inlinePopover.originalText, lowerCase),
                )}
                className="px-2 py-1 rounded-md text-[11px] font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200"
              >lowercase</button>
              <button
                type="button"
                onClick={() => setInlineInput(
                  applyCasePreservingStructure(inlineInput, inlinePopover.originalText, toTitleCase),
                )}
                className="px-2 py-1 rounded-md text-[11px] font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200"
              >Title Case</button>
            </div>

            <div className="flex gap-2 mt-3">
              <button
                type="button"
                onClick={() => applyInlineReplace(inlineInput)}
                disabled={!inlineInput || inlineInput === inlinePopover.originalText}
                className="flex-1 py-1.5 rounded-full bg-violet-600 text-white text-xs font-semibold hover:bg-violet-500 disabled:opacity-40 disabled:cursor-not-allowed"
              >Replace</button>
              <button
                type="button"
                onClick={closeInlinePopover}
                className="px-3 py-1.5 rounded-full border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50"
              >Cancel</button>
            </div>
          </div>
        )
      })()}
    </div>
    </ReviewStageProvider>
  )
}
