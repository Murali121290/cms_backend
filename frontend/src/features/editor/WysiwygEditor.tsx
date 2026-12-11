import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { OrderedList } from "@tiptap/extension-ordered-list";
import { Bold as TiptapBold } from "@tiptap/extension-bold";
import { Italic as TiptapItalic } from "@tiptap/extension-italic";

const CustomOrderedList = OrderedList.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      type: {
        default: null,
        parseHTML: (element) => element.getAttribute("type"),
        renderHTML: (attributes) => {
          if (!attributes.type) return {};
          return { type: attributes.type };
        },
      },
    };
  },
});
import { Table } from "@tiptap/extension-table";
import { TableRow } from "@tiptap/extension-table-row";
import { TableCell } from "@tiptap/extension-table-cell";
import { TableHeader } from "@tiptap/extension-table-header";
import { TextAlign } from "@tiptap/extension-text-align";
import { Underline } from "@tiptap/extension-underline";
import { Color } from "@tiptap/extension-color";
import { Highlight } from "@tiptap/extension-highlight";
import { TextStyle } from "@tiptap/extension-text-style";
import { Placeholder } from "@tiptap/extension-placeholder";
import { FontFamily } from "@tiptap/extension-font-family";
import { Superscript } from "@tiptap/extension-superscript";
import { Subscript } from "@tiptap/extension-subscript";
import { CharacterCount } from "@tiptap/extension-character-count";
import { Link } from "@tiptap/extension-link";
import {
  Bold,
  Italic,
  List,
  ListOrdered,
  AlignLeft,
  AlignCenter,
  AlignRight,
  AlignJustify,
  Undo,
  Redo,
  Download,
  Save,
  Strikethrough,
  Type,
  Maximize2,
  Table2,
  Highlighter,
  Superscript as SuperscriptIcon,
  Subscript as SubscriptIcon,
  Link as LinkIcon,
  Search,
  X,
  FileText,
  Indent,
  Outdent,
  SeparatorHorizontal,
  MessageSquare,
  Check,
  Trash2,
  CornerDownRight,
  CheckCircle2,
  Sigma,
  Omega,
  Image as ImageIcon,
  Eye,
  EyeOff,
  Keyboard,
  Plus,
  History as HistoryIcon,
  ChevronUp,
  ChevronDown,
  MoreHorizontal,
} from "lucide-react";
import { diffWords, diffArrays } from "diff";
import { useState, useEffect, useMemo, useImperativeHandle, forwardRef, useCallback, useRef } from "react";
import { Button } from "@/components/ui/Button";
import { useSidebarStore } from "@/store/useSidebarStore";
import Paragraph from "@tiptap/extension-paragraph";
import Heading from "@tiptap/extension-heading";
import { TrackChanges, collectChanges } from "./TrackChanges";
import { OccurrenceHighlight, type Occurrence } from "./OccurrenceHighlight";
import { ReferenceHighlight } from "./ReferenceHighlight";
import { RunAnchor } from "./RunAnchor";
import { Bookmark } from "./Bookmark";
import { CharStyle } from "./CharStyle";
import { SmallCaps } from "./SmallCaps";
import { trackedReplace, hasChange as docHasChange, rejectChange as docRejectChange, type ReplaceFormat } from "./trackedReplace";
import { FontSize } from "./FontSize";
import { Comment } from "./Comment";
import { CommentDialog } from "./CommentDialog";
import { useCommentsQuery, useCommentMutations } from "./useComments";
import { stageAuthor, useReviewStage, type ReviewStage } from "./reviewStage";
import { SearchReplace } from "./SearchReplace";
import { MathNode } from "./MathNode";
import { Notes } from "./Notes";
import { NoteSettingsDialog } from "./NoteSettingsDialog";
import { NotesPanel } from "./NotesPanel";
import { PageView } from "./PageView";
import { convertMathForSave } from "./convertMathForSave";
import { SdtBlock } from "./SdtBlock";
import { SdtInline } from "./SdtInline";
import { ImageNode, readFileAsDataUrl, normalizeWordClipboardHtml } from "./ImageNode";
import { SpecialSpaceMarks } from "./SpecialSpaceMarks";
import { SpecialCharPicker, insertSpecialChar } from "./SpecialCharPicker";
import { MerriamWebsterContextMenu } from "./MerriamWebsterContextMenu";


/**
 * Helpers for the toolbar's eye toggle (review-mode diff overlay).
 */

const IS_MAC = typeof navigator !== "undefined"
  && /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent || "");

// Format a Windows-style shortcut string ("Ctrl+Shift+L") for the current
// platform. On macOS swap to ⌘/⇧/⌥/⏎ glyphs so tooltips read like native apps.
const kbd = (combo: string): string => {
  if (!IS_MAC) return combo;
  return combo
    .replace(/Ctrl\+/g, "⌘")
    .replace(/Shift\+/g, "⇧")
    .replace(/Alt\+/g, "⌥")
    .replace(/\bEnter\b/g, "⏎");
};

// Split a Windows-form combo ("Ctrl+Shift+X") into per-key tokens for chip
// rendering. On macOS, modifier names are swapped for their Mac glyphs first
// so each chip ends up as a single symbol.
const splitCombo = (combo: string): string[] => {
  if (!IS_MAC) return combo.split("+");
  const macMap: Record<string, string> = { Ctrl: "⌘", Shift: "⇧", Alt: "⌥", Enter: "⏎" };
  return combo.split("+").map((p) => macMap[p] || p);
};

// Explicit-platform variant used by the shortcuts dialog's Mac / Windows
// toggle. Takes the platform as an argument so the dialog can render both
// bindings regardless of which platform the browser detected. Kept separate
// from ``splitCombo`` so toolbar tooltips (which should always follow the
// user's real platform) are not affected.
const splitComboFor = (combo: string, isMac: boolean): string[] => {
  if (!isMac) return combo.split("+");
  const macMap: Record<string, string> = { Ctrl: "⌘", Shift: "⇧", Alt: "⌥", Enter: "⏎" };
  return combo.split("+").map((p) => macMap[p] || p);
};

// Tailwind palette tokens used to tint each shortcut category. Kept in
// expanded form so Tailwind's JIT picks them up.
type SectionAccent = {
  icon: typeof Bold;
  iconWrap: string;     // background + border for the section icon
  iconColor: string;    // icon foreground
  ring: string;         // group hover ring
};

const SHORTCUT_GROUPS: {
  title: string;
  accent: SectionAccent;
  items: { label: string; combo: string }[];
}[] = [
    {
      title: "Text Formatting",
      accent: {
        icon: Bold,
        iconWrap: "bg-indigo-50 border-indigo-100",
        iconColor: "text-indigo-600",
        ring: "hover:ring-indigo-100",
      },
      items: [
        { label: "Bold", combo: "Ctrl+B" },
        { label: "Italic", combo: "Ctrl+I" },
        { label: "Underline", combo: "Ctrl+U" },
        { label: "Strikethrough", combo: "Ctrl+Shift+X" },
        { label: "Superscript", combo: "Ctrl+Shift+=" },
        { label: "Subscript", combo: "Ctrl+=" },
      ],
    },
    {
      title: "Paragraph & Alignment",
      accent: {
        icon: AlignLeft,
        iconWrap: "bg-emerald-50 border-emerald-100",
        iconColor: "text-emerald-600",
        ring: "hover:ring-emerald-100",
      },
      items: [
        { label: "Align Left", combo: "Ctrl+L" },
        { label: "Align Center", combo: "Ctrl+E" },
        { label: "Align Right", combo: "Ctrl+R" },
        { label: "Justify", combo: "Ctrl+J" },
        { label: "Heading 1–6", combo: "Ctrl+Alt+1…6" },
      ],
    },
    {
      title: "Lists",
      accent: {
        icon: List,
        iconWrap: "bg-amber-50 border-amber-100",
        iconColor: "text-amber-600",
        ring: "hover:ring-amber-100",
      },
      items: [
        { label: "Bullet List", combo: "Ctrl+Shift+L" },
        { label: "Numbered List", combo: "Ctrl+Shift+O" },
      ],
    },
    {
      title: "Insert",
      accent: {
        icon: Plus,
        iconWrap: "bg-violet-50 border-violet-100",
        iconColor: "text-violet-600",
        ring: "hover:ring-violet-100",
      },
      items: [
        { label: "Insert / Edit Link", combo: "Ctrl+K" },
        { label: "Insert Table 3×3", combo: "Ctrl+Alt+T" },
        { label: "Insert Page Break", combo: "Ctrl+Enter" },
        { label: "Insert Math Equation", combo: "Ctrl+Alt+E" },
        { label: "Insert Symbol / Special Space", combo: "Ctrl+Alt+S" },
        { label: "Non-breaking Space", combo: "Ctrl+Shift+Space" },
        { label: "Ellipsis …", combo: "Ctrl+Alt+." },
        { label: "En Dash –", combo: "Ctrl+Alt+-" },
        { label: "Em Dash —", combo: "Ctrl+Alt+Shift+-" },
        { label: "Add Comment", combo: "Ctrl+Alt+M" },
      ],
    },
    {
      title: "File & History",
      accent: {
        icon: HistoryIcon,
        iconWrap: "bg-amber-50 border-amber-100",
        iconColor: "text-amber-600",
        ring: "hover:ring-amber-100",
      },
      items: [
        { label: "Save & Convert to DOCX", combo: "Ctrl+S" },
        { label: "Undo", combo: "Ctrl+Z" },
        { label: "Redo", combo: "Ctrl+Y" },
      ],
    },
  ];

const escapeHtml = (s: string) =>
  s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");

/**
 * Extract the visible plain text per block from an HTML string. Returns one
 * trimmed string per paragraph / heading / list item, preserving order. Empty
 * blocks are dropped so a stray trailing `<p></p>` introduced by TipTap can't
 * misalign the diff.
 */
/** Field-wise equality for collectChanges() results (avoids no-op re-renders). */
function sameTrackedChanges(
  a: ReturnType<typeof collectChanges>,
  b: ReturnType<typeof collectChanges>,
): boolean {
  if (a === b) return true;
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    const x = a[i];
    const y = b[i];
    if (
      x.from !== y.from || x.to !== y.to || x.type !== y.type || x.text !== y.text ||
      x.author !== y.author || x.date !== y.date || x.changeId !== y.changeId ||
      (x.move ?? null) !== (y.move ?? null) || (x.where ?? null) !== (y.where ?? null)
    ) {
      return false;
    }
  }
  return true;
}

function extractParagraphs(html: string): string[] {
  if (!html) return [];
  const doc = new DOMParser().parseFromString(html, "text/html");
  const blocks = Array.from(
    doc.body.querySelectorAll("p, h1, h2, h3, h4, h5, h6, li"),
  );
  const lines = blocks.map((el) => {
    const text = (el.textContent || "").replace(/\s+/g, " ").trim();
    if (text) return text;
    const img = el.querySelector("img");
    if (img) {
      const alt = (img.getAttribute("alt") || "").trim();
      return alt ? `[Image: ${alt}]` : "[Image]";
    }
    return "";
  });
  // If the parser produced no block-level children (e.g. raw text), fall back
  // to the whole body text content.
  if (lines.length === 0) {
    const body = (doc.body.textContent || "").replace(/\s+/g, " ").trim();
    return body ? [body] : [];
  }
  return lines.filter((l) => l.length > 0);
}

/**
 * Build the read-only review HTML by diffing two paragraph lists.
 *
 * Strategy:
 *   1. Align paragraphs via `diffArrays` so wholesale insertions/deletions
 *      don't cascade. A removed paragraph followed by an added paragraph is
 *      treated as a paragraph EDIT and word-diffed against each other.
 *   2. Pure additions render as <ins class="rv-ins">…</ins>.
 *   3. Pure removals render as <del class="rv-del">…</del>.
 *   4. Equal paragraphs render as plain text.
 *
 * Result: removed words are red strikethrough, added words are green
 * highlight, unchanged content stays neutral.
 */
function buildReviewHtml(originalParas: string[], currentParas: string[]): string {
  const aligned = diffArrays(originalParas, currentParas);
  const out: string[] = [];

  for (let i = 0; i < aligned.length; i++) {
    const part = aligned[i];
    const next = aligned[i + 1];

    // Paragraph edits: a "removed" group immediately followed by an "added"
    // group represents lines whose text changed. Word-diff each pair so the
    // user sees individual replacements like "the ~~new~~ old change".
    if (part.removed && next && next.added) {
      const oldLines = part.value;
      const newLines = next.value;
      const len = Math.max(oldLines.length, newLines.length);
      for (let j = 0; j < len; j++) {
        const a = oldLines[j] ?? "";
        const b = newLines[j] ?? "";
        if (a === b) {
          out.push(`<p>${escapeHtml(a) || "&nbsp;"}</p>`);
        } else if (!a) {
          out.push(`<p><ins class="rv-ins">${escapeHtml(b)}</ins></p>`);
        } else if (!b) {
          out.push(`<p><del class="rv-del">${escapeHtml(a)}</del></p>`);
        } else {
          const words = diffWords(a, b);
          const inner = words
            .map((w) => {
              const t = escapeHtml(w.value);
              if (w.added) return `<ins class="rv-ins">${t}</ins>`;
              if (w.removed) return `<del class="rv-del">${t}</del>`;
              return t;
            })
            .join("");
          out.push(`<p>${inner || "&nbsp;"}</p>`);
        }
      }
      i++; // consume the paired "added" part
      continue;
    }

    if (part.added) {
      for (const line of part.value) {
        out.push(`<p><ins class="rv-ins">${escapeHtml(line) || "&nbsp;"}</ins></p>`);
      }
    } else if (part.removed) {
      for (const line of part.value) {
        out.push(`<p><del class="rv-del">${escapeHtml(line) || "&nbsp;"}</del></p>`);
      }
    } else {
      for (const line of part.value) {
        out.push(`<p>${escapeHtml(line) || "&nbsp;"}</p>`);
      }
    }
  }

  return out.join("") || "<p>&nbsp;</p>";
}


const CustomParagraph = Paragraph.extend({
  addAttributes() {
    return {
      styleLabel: {
        default: "Normal",
        parseHTML: (element) => {
          // 1. Prioritize existing data attributes or classes (e.g. "Head1", "Head2", "Para-FL")
          const attrLabel =
            element.getAttribute("data-style-label") ||
            element.getAttribute("class");
          if (attrLabel && attrLabel !== "Normal" && attrLabel !== "MsoNormal") {
            return attrLabel;
          }

          return "Normal";
        },
        renderHTML: (attributes) => {
          const label = attributes.styleLabel || "Normal";
          return {
            "data-style-label": label,
            class: label,
          };
        },
      },
      bookmark: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-bookmark"),
        renderHTML: (attributes) =>
          attributes.bookmark ? { "data-bookmark": attributes.bookmark } : {},
      },
      paraIdx: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-para-idx"),
        renderHTML: (attributes) =>
          attributes.paraIdx ? { "data-para-idx": attributes.paraIdx } : {},
      },
    };
  },
});

const CustomHeading = Heading.extend({
  addAttributes() {
    return {
      styleLabel: {
        default: "Head1",
        parseHTML: (element) => {
          // 1. Prioritize existing attributes or classes (e.g. "Head1", "Head2")
          const attrLabel =
            element.getAttribute("data-style-label") ||
            element.getAttribute("class");
          if (attrLabel && attrLabel !== "Normal" && attrLabel !== "MsoNormal") {
            return attrLabel;
          }

          const tag = element.tagName.toLowerCase();
          const level = tag.substring(1);
          return `Head${level}`;
        },
        renderHTML: (attributes) => {
          const label = attributes.styleLabel || "Head1";
          return {
            "data-style-label": label,
            class: label,
          };
        },
      },
      bookmark: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-bookmark"),
        renderHTML: (attributes) =>
          attributes.bookmark ? { "data-bookmark": attributes.bookmark } : {},
      },
      paraIdx: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-para-idx"),
        renderHTML: (attributes) =>
          attributes.paraIdx ? { "data-para-idx": attributes.paraIdx } : {},
      },
    };
  },
});

const CustomBold = TiptapBold.extend({
  renderHTML({ HTMLAttributes }) {
    return ["b", HTMLAttributes, 0];
  },
});

const CustomItalic = TiptapItalic.extend({
  renderHTML({ HTMLAttributes }) {
    return ["i", HTMLAttributes, 0];
  },
});

import { Node as TiptapNode, Extension } from "@tiptap/core";

// Register list shortcuts through Tiptap/prosemirror-keymap (same mechanism
// used by Bold/Italic/etc.) instead of a DOM-level keydown listener. This
// avoids two problems: (1) racing with Tiptap's default Mod-Shift-7 binding
// for OrderedList — the DOM listener fired AFTER Tiptap's keymap and
// double-toggled the list — and (2) browser-level Mod-Shift-O capture
// (Chrome's Bookmark Manager) that sometimes beats DOM listeners.
const CustomListShortcuts = Extension.create({
  name: "customListShortcuts",
  addKeyboardShortcuts() {
    return {
      "Mod-Shift-o": () => this.editor.chain().focus().toggleOrderedList().run(),
      "Mod-Shift-l": () => this.editor.chain().focus().toggleBulletList().run(),
    };
  },
});

const PageBreak = TiptapNode.create({
  name: "pageBreak",
  group: "block",
  atom: true,
  parseHTML() {
    return [
      { tag: "div.page-break" },
      { tag: "hr.page-break" },
    ];
  },
  renderHTML() {
    return ["div", { class: "page-break", "data-type": "page-break" }, ["span", {}, "Page Break"]];
  },
});

export interface WysiwygEditorProps {
  initialContent: string;
  onSave: (html: string) => Promise<void>;
  isSaving?: boolean;
  saveLabel?: string;
  exportHref?: string;
  documentTitle?: string;
  sidePanel?: React.ReactNode;
  leftSidebarSlot?: React.ReactNode;
  height?: string;
  trackChangesEnabled?: boolean;
  onTrackChangesToggle?: (v: boolean) => void;
  occurrences?: Occurrence[];
  selectedOccurrenceIndex?: number;
  onOccurrenceClick?: (index: number) => void;
  // Whitelist of occurrence categories whose highlights should remain
  // visible. ``null`` / omitted ⇒ no filter (every occurrence paints,
  // preserving the historical "show all" behaviour). An empty array ⇒
  // every finding highlight is hidden. Used by the Language Review
  // page to let the category badge filter the in-document decorations
  // without re-running the Language Editing engine. Decoration-only —
  // never mutates document content, finding state, or click targets.
  allowedOccurrenceCategories?: string[] | null;
  onContentChange?: () => void;
  styles?: string[];
  onAddStyle?: (newStyle: string) => void;
  charStyles?: string[];
  onActiveCharStyleChange?: (cls: string | null) => void;
  currentUser?: string;
  // Review stage of the hosting page (tagging | reference | te | le). New tracked changes
  // and comments are signed with its name (S4c_TE …). Defaults to the ReviewStageProvider.
  stage?: ReviewStage;
  fileId?: string;
  toolbarExtras?: React.ReactNode;
  // When true, the sticky rich-text toolbar is not rendered. Used when the
  // editor is embedded inside another workspace that already provides its
  // own toolbar chrome.
  hideToolbar?: boolean;
  // When true, the save/export bar is rendered inline at the bottom of the
  // editor's container (position: relative) instead of pinned to the
  // viewport with position: fixed. Prevents two editors on the same page
  // from stacking their save bars on top of each other.
  inlineSaveBar?: boolean;
  // When true, the primary Save button in the save bar is not rendered.
  // Used when an external panel (e.g. Reference Review's "Save & Export")
  // owns the save action to avoid a duplicate button.
  hideSaveButton?: boolean;
  onSelectionChange?: (selectedText: string) => void;
  onCommentClick?: (commentId: string) => void;
  // Scope D: opens the parent's "Save as rule" modal with the current
  // regex draft. When undefined, the Save-as-rule button is hidden so
  // editors embedded outside the Language workflow stay unaffected.
  onSaveAsRule?: (draft: {
    pattern: string;
    replacement: string;
    caseSensitive: boolean;
    wholeWord: boolean;
    matchCount: number;
    firstMatch: string | null;
    firstReplacement: string | null;
  }) => void;
  // View only: the document can't be edited and Save / Ctrl+S do nothing. Set while another user holds the
  // file lock (download lock, Word, another editor) or after this editor lost its lock.
  readOnly?: boolean;
}

const ToolbarButton = ({
  active,
  onClick,
  disabled,
  children,
  title,
}: {
  active?: boolean;
  onClick: () => void;
  disabled?: boolean;
  children: React.ReactNode;
  title?: string;
}) => (
  <button
    // Preserve the editor's current selection (especially a NodeSelection on
    // a math node) by preventing the button from stealing focus on mousedown.
    // Without this, ProseMirror re-syncs to the DOM selection on blur and
    // our node-selected state is lost before onClick fires.
    onMouseDown={(e) => e.preventDefault()}
    onClick={onClick}
    disabled={disabled}
    title={title}
    className={`p-1.5 rounded-md transition-all duration-150 ${active
      ? "bg-amber-600 text-white shadow-sm shadow-amber-500/10"
      : "text-slate-400 hover:bg-slate-800/80 hover:text-slate-200"
      } ${disabled ? "opacity-35 cursor-not-allowed" : "cursor-pointer"}`}
  >
    {children}
  </button>
);

const ToolbarDivider = () => <div className="w-px h-5 bg-slate-700 mx-1" />;

export interface AppliedChange {
  changeId: string;
  tracked: boolean;
  from: number;
  original: string;
  replacement: string;
}

export interface ReplaceOccurrenceOptions {
  asTrackChanges?: boolean;
  highlightOnly?: boolean;
  /** Author stamped on tool-driven revisions (defaults to stage author, e.g. S4c_TE / S4c_LE). */
  author?: string;
  /** Formatting the chosen option sets (p value italic/roman, bold part labels). */
  format?: ReplaceFormat | null;
  /** An empty replacement deletes the text (the "Delete" option, e.g. a removed ®). */
  deleteText?: boolean;
  /** Called with the change id of the applied fix (for Undo / Revert tracking). */
  onApplied?: (change: AppliedChange) => void;
}

export interface WysiwygEditorHandle {
  editor: any; // TipTap Editor instance
  triggerCommentDialog: () => void;
  addCommentToSelection: (commentId: string) => void;
  scrollToComment: (commentId: string) => void;
  replaceOccurrence: (
    occ: Occurrence,
    replacementText: string,
    options?: ReplaceOccurrenceOptions
  ) => boolean;
  /** True while the document still holds the tracked change (false after Undo / Reject). */
  hasChange: (changeId: string) => boolean;
  /** Reject one tracked change only (Revert), leaving later edits alone. */
  rejectChange: (changeId: string) => boolean;
  /** Current text of paragraphs by their data-para-idx (unsaved edits included), for re-check. */
  getParagraphs: (paraIdxs?: number[]) => { para_index: number; text: string }[];
  /** Paragraph index at the cursor / selection, for "Re-check paragraph / selection". */
  getSelectionParagraphs: () => number[];
  // Dirty-state introspection used by the Language Review page to
  // auto-save editor changes before the analyze endpoint is called
  // (the backend cache keys on the DOCX bytes on disk, so unsaved
  // edits would otherwise return stale cached findings).
  getDirty: () => boolean;
  // Current HTML — same form that ``handleSave`` sends to onSave.
  // Callers that just want to persist should prefer ``save()`` below;
  // this is here for callers that need the string for other purposes.
  getHTML: () => string;
  // Programmatic save — wraps the internal handleSave so callers can
  // persist edits without synthesising a toolbar click. Resolves on
  // completion; rejects / swallows errors in the same way the
  // toolbar Save button does.
  save: () => Promise<void>;
}

export const WysiwygEditor = forwardRef<WysiwygEditorHandle, WysiwygEditorProps>(
  function WysiwygEditor(
    {
      initialContent,
      onSave,
      isSaving = false,
      saveLabel = "Save & Convert to DOCX",
      exportHref,
      documentTitle,
      sidePanel,
      height = "calc(100vh - 280px)",
      trackChangesEnabled = false,
      onTrackChangesToggle,
      occurrences = [],
      selectedOccurrenceIndex = -1,
      onOccurrenceClick,
      allowedOccurrenceCategories = null,
      onContentChange,
      styles,
      onAddStyle,
      charStyles,
      onActiveCharStyleChange,
      currentUser,
      stage: stageProp,
      fileId,
      toolbarExtras,
      leftSidebarSlot,
      hideToolbar = false,
      inlineSaveBar = true,
      hideSaveButton = false,
      onSelectionChange,
      onCommentClick,
      onSaveAsRule,
      readOnly = false,
    }: WysiwygEditorProps,
    ref
  ) {
    const sidebarCollapsed = useSidebarStore((s) => s.collapsed);
    const ctxStage = useReviewStage();
    // Tool/tab edits and comments carry the stage author (S4c_TE, S4c_LE, ...);
    // human/manual edits carry the signed-in user's author (S4c_<first_name>).
    const toolAuthor = stageAuthor(stageProp ?? ctxStage) ?? currentUser ?? "Unknown";
    const manualAuthor = currentUser || stageAuthor(stageProp ?? ctxStage) || "Unknown";
    const [tcEnabled, setTcEnabled] = useState(trackChangesEnabled);

    useEffect(() => {
      setTcEnabled(trackChangesEnabled);
    }, [trackChangesEnabled]);

    // Extract dynamic CSS rules embedded from docx styles.xml
    const lastDocxStylesRef = useRef<string>("");
    const extractedDocxStyles = useMemo(() => {
      if (!initialContent) return lastDocxStylesRef.current;
      const match = initialContent.match(/<style[^>]*class="docx-styles"[^>]*>([\s\S]*?)<\/style>/i);
      if (match && match[1]) {
        lastDocxStylesRef.current = match[1];
        return match[1];
      }
      return lastDocxStylesRef.current;
    }, [initialContent]);

    const [activeGutter, setActiveGutter] = useState<{
      pos: number;
      element: HTMLElement;
      styleLabel: string;
      clientX: number;
      clientY: number;
      pageLeft: number;
      pageTop: number;
    } | null>(null);
    const [isDirty, setIsDirty] = useState(false);
    const [savedAt, setSavedAt] = useState<Date | null>(null);
    // Find & Replace state
    const [showFindReplace, setShowFindReplace] = useState(false);
    // Whether the "More options" panel (case / whole-word / regex /
    // replace) is revealed in the floating Find popover. Default closed
    // so the first paint matches Word's compact Find-in-Document card.
    const [showFindOptions, setShowFindOptions] = useState(false);
    const [findTerm, setFindTerm] = useState("");
    const [replaceTerm, setReplaceTerm] = useState("");
    // Draggable Find-panel position relative to the editor workspace
    // (the ``relative`` flex-row that hosts the popover). ``null`` =
    // default top-right anchor; once the user drags the header we
    // persist the pixel position so subsequent opens reappear in place.
    const [findPanelPos, setFindPanelPos] = useState<{ x: number; y: number } | null>(null);
    const findPanelRef = useRef<HTMLDivElement | null>(null);
    const findDragOffsetRef = useRef<{ x: number; y: number } | null>(null);
    // Link dialog state
    const [showLinkDialog, setShowLinkDialog] = useState(false);
    const [linkUrl, setLinkUrl] = useState("");
    // Keyboard shortcuts dialog
    const [showShortcuts, setShowShortcuts] = useState(false);
    const [shortcutQuery, setShortcutQuery] = useState("");
    // Which OS's bindings the Shortcuts dialog displays. Defaults to the
    // browser's detected platform so the first open feels native, but the
    // header tabs let a Mac user preview Windows combos (and vice versa)
    // without changing the toolbar tooltip behaviour, which continues to
    // follow the real platform via ``kbd()`` / ``splitCombo()``.
    const [shortcutsOs, setShortcutsOs] = useState<"mac" | "win">(IS_MAC ? "mac" : "win");
    // Review-mode toggle (eye icon): when ON, swap the editor for a read-only
    // inline diff of the originally-loaded content vs the user's current edits.
    // Turning it OFF restores the editable HTML the user was last working with.
    // The baseline is stored as an array of plain-text paragraphs so the
    // comparison can never drift from TipTap's HTML re-serialisation quirks.
    const [reviewMode, setReviewMode] = useState(false);
    const originalParagraphsRef = useRef<string[]>([]);
    const preReviewHtmlRef = useRef<string>("");
    // Color picker refs
    const textColorRef = useRef<HTMLInputElement>(null);
    const highlightColorRef = useRef<HTMLInputElement>(null);
    // Track whether content has been initialised to avoid skipping loads
    const contentInitialised = useRef(false);

    // Comments: server-persisted via the backend; the editor only owns the
    // dialog state. `fileId` here is a string-or-undefined prop, so we coerce
    // to number for the hook.
    const numericFileId = fileId ? Number(fileId) : null;
    const commentsQuery = useCommentsQuery(Number.isFinite(numericFileId) ? numericFileId : null);
    const commentMutations = useCommentMutations(Number.isFinite(numericFileId) ? numericFileId : null);
    const comments: Record<string, any> = useMemo(
      () =>
        (commentsQuery.data ?? []).reduce(
          (acc, c) => {
            acc[c.comment_uuid] = c;
            return acc;
          },
          {} as Record<string, any>,
        ),
      [commentsQuery.data],
    );
    const [commentDialog, setCommentDialog] = useState<
      | { mode: "create"; commentUuid: string; quotedText: string }
      | { mode: "edit"; commentUuid: string; initialText: string; quotedText: string }
      | null
    >(null);
    const [showSpecialChars, setShowSpecialChars] = useState(false);
    const [showNoteSettings, setShowNoteSettings] = useState(false);
    const [showNotesPanel, setShowNotesPanel] = useState(false);
    const [pageViewOn, setPageViewOn] = useState(true);
    const closeSpecialChars = useCallback(() => setShowSpecialChars(false), []);
    const specialCharAnchorRef = useRef<HTMLDivElement>(null);
    const imageInputRef = useRef<HTMLInputElement>(null);
    const liveEditorRef = useRef<any>(null);
    const [currentFontSize, setCurrentFontSize] = useState("default");
    const [currentFontFamily, setCurrentFontFamily] = useState("default");

    const editor = useEditor({
      extensions: [
        TrackChanges,
        StarterKit.configure({
          paragraph: false,
          heading: false,
          bold: false,
          italic: false,
          orderedList: false,
          // Underline and Link are registered explicitly below; disable the
          // StarterKit-bundled copies to avoid duplicate-extension warnings.
          link: false,
          underline: false,
        }),
        CustomOrderedList,
        CustomBold,
        CustomItalic,
        CustomParagraph,
        CustomHeading,
        Table.configure({ resizable: true }),
        TableRow,
        TableCell,
        TableHeader,
        TextAlign.configure({ types: ["heading", "paragraph"] }),
        Underline,
        TextStyle,
        Color,
        FontSize,
        Highlight.configure({ multicolor: true }),
        Placeholder.configure({
          placeholder: "Start typing your document...",
        }),
        FontFamily,
        Superscript,
        Subscript,
        CharacterCount,
        Link.configure({
          openOnClick: false,
          HTMLAttributes: { rel: "noopener noreferrer", target: "_blank" },
        }),
        OccurrenceHighlight,
        ReferenceHighlight,
        RunAnchor,
        Bookmark,
        CharStyle,
        SmallCaps,
        PageBreak,
        Comment,
        SearchReplace,
        MathNode,
        Notes,
        PageView,
        SdtBlock,
        SdtInline,
        ImageNode,
        SpecialSpaceMarks,
        CustomListShortcuts,
      ],
      content: "",
      editorProps: {
        attributes: {
          class:
            "prose prose-sm focus:outline-none max-w-none px-0 py-0 text-base leading-relaxed",
        },
        handlePaste: (_view, event) => {
          const dt = event.clipboardData;
          if (!dt) return false;
          const imgFiles: File[] = [];
          for (const item of Array.from(dt.items || [])) {
            if (item.kind === "file" && item.type.startsWith("image/")) {
              const f = item.getAsFile();
              if (f) imgFiles.push(f);
            }
          }
          if (imgFiles.length === 0 && dt.files) {
            for (const f of Array.from(dt.files)) {
              if (f.type.startsWith("image/")) imgFiles.push(f);
            }
          }
          if (imgFiles.length === 0) return false;

          const pastedHtml = dt.getData("text/html") || "";
          const hasWordFileImg = /<img[^>]+src=["'](?:file:|cid:)/i.test(pastedHtml);
          const hasPlainText = Boolean((dt.getData("text/plain") || "").trim());

          // Intercept when clipboard carries a Word file:// image or raw image binary
          if (!hasWordFileImg && pastedHtml.trim() && hasPlainText) {
            return false;
          }

          event.preventDefault();
          void (async () => {
            const ed = liveEditorRef.current;
            if (!ed || ed.isDestroyed) return;
            try {
              const firstDataUri = await readFileAsDataUrl(imgFiles[0]);
              if (hasWordFileImg) {
                const { html: normalized, replacedCount } = normalizeWordClipboardHtml(
                  pastedHtml,
                  firstDataUri,
                );
                if (replacedCount > 0) {
                  ed.chain().focus().insertContent(normalized).run();
                  return;
                }
              }
              for (const f of imgFiles) {
                const dataUri = f === imgFiles[0] ? firstDataUri : await readFileAsDataUrl(f);
                ed.chain().focus().insertImage({ src: dataUri, alt: f.name || "Pasted image" }).run();
              }
            } catch (err) {
              console.error("[WysiwygEditor] Failed to paste image:", err);
            }
          })();
          return true;
        },
        handleDrop: (view, event, _slice, moved) => {
          if (moved) return false;
          const files = Array.from(event.dataTransfer?.files || []).filter((f) =>
            f.type.startsWith("image/"),
          );
          if (files.length === 0) return false;

          event.preventDefault();
          const coords = view.posAtCoords({ left: event.clientX, top: event.clientY });
          void (async () => {
            const ed = liveEditorRef.current;
            if (!ed || ed.isDestroyed) return;
            try {
              if (coords?.pos != null) {
                ed.chain().focus().setTextSelection(coords.pos).run();
              }
              for (const f of files) {
                const dataUri = await readFileAsDataUrl(f);
                ed.chain().focus().insertImage({ src: dataUri, alt: f.name || "Dropped image" }).run();
              }
            } catch (err) {
              console.error("[WysiwygEditor] Failed to drop image:", err);
            }
          })();
          return true;
        },
      },
      onUpdate: () => {
        setIsDirty(true);
        onContentChange?.();
      },
      onSelectionUpdate: ({ editor }) => {
        if (onSelectionChange) {
          const { from, to } = editor.state.selection;
          const text = editor.state.doc.textBetween(from, to, " ").trim();
          onSelectionChange(text);
        }
      },
    });

    liveEditorRef.current = editor;

    const prevInitialContentRef = useRef<string | null>(null);

    // Load HTML into the editor WITHOUT triggering the TrackChanges plugin.
    // TipTap's ``setContent`` dispatches a document-replacing transaction;
    // the TC plugin's ``appendTransaction`` would otherwise iterate every
    // step's new range and stamp the entire freshly-loaded document as an
    // insertion (QA #26 "After saving the document, the document gets
    // tracked fully"). The plugin reads ``extension.storage.enabled`` fresh
    // on every transaction, so toggling it off → setContent → on contains
    // the suppression to exactly the content-load call. User typing,
    // Accept/Edit/Highlight, and all other real edits go through separate
    // transactions and remain tracked normally.
    const loadContentWithoutTracking = useCallback(
      (html: string, options?: Record<string, unknown>) => {
        if (!editor) return;
        const tcStorage = (editor.storage as any)?.trackChanges;
        const prevEnabled = tcStorage?.enabled;
        try {
          if (tcStorage) tcStorage.enabled = false;
          if (options) {
            (editor.commands as any).setContent(html, options);
          } else {
            editor.commands.setContent(html);
          }
        } finally {
          if (tcStorage) tcStorage.enabled = prevEnabled;
        }
      },
      [editor],
    );

    // Initialize content or update when parent provides new content (e.g. after apply)
    useEffect(() => {
      if (editor && initialContent && initialContent !== prevInitialContentRef.current) {
        prevInitialContentRef.current = initialContent;
        contentInitialised.current = true;
        loadContentWithoutTracking(initialContent);
        // Snapshot the baseline as plain-text paragraphs straight from the
        // initialContent prop. We deliberately do NOT use editor.getHTML()
        // here — at this moment TipTap has just finished setContent and a
        // delayed normalisation pass can still alter what getHTML returns,
        // causing the very first eye-toggle to paint the whole tail of the
        // document as "inserted". Reading the raw initialContent + extracting
        // paragraph text is deterministic and immune to that race.
        originalParagraphsRef.current = extractParagraphs(initialContent);
        setIsDirty(false);

        // Re-dispatch occurrences onto the newly populated document
        if (occurrences.length > 0) {
          const store = (editor as any).storage?.occurrenceHighlight;
          if (store) {
            store.occurrences = occurrences;
            store.selectedIndex = selectedOccurrenceIndex;
            store.onOccurrenceClick = onOccurrenceClick ?? null;
            store.allowedCategories = allowedOccurrenceCategories;
          }
          const tr = editor.state.tr.setMeta("occurrenceHighlight", {
            occurrences,
            selectedIndex: selectedOccurrenceIndex,
            onOccurrenceClick,
            allowedCategories: allowedOccurrenceCategories,
          });
          editor.view.dispatch(tr);
        }
      }
    }, [editor, initialContent, occurrences, selectedOccurrenceIndex, onOccurrenceClick, allowedOccurrenceCategories]);

    // Eye toggle: switch between editable current view and read-only diff view.
    // setContent uses { emitUpdate: false } so the toggle never flags the
    // document as dirty or fires onContentChange. Routed through
    // ``loadContentWithoutTracking`` so the TC plugin doesn't stamp the
    // swapped-in HTML as inserted (same mechanism as the initial load).
    const handleToggleReviewMode = useCallback(() => {
      if (!editor) return;
      if (!reviewMode) {
        preReviewHtmlRef.current = editor.getHTML();
        const currentParas = extractParagraphs(preReviewHtmlRef.current);
        const diffHtml = buildReviewHtml(originalParagraphsRef.current, currentParas);
        editor.setEditable(false);
        loadContentWithoutTracking(diffHtml, { emitUpdate: false });
      } else {
        loadContentWithoutTracking(
          preReviewHtmlRef.current || editor.getHTML(),
          { emitUpdate: false },
        );
        // Back to editing, unless the file is locked by someone else (view only)
        editor.setEditable(!readOnly);
      }
      setReviewMode((on) => !on);
    }, [editor, reviewMode, readOnly, loadContentWithoutTracking]);

    // File lock: someone else holds the file (or our lock was lost) -> view only, saving disabled.
    useEffect(() => {
      if (!editor || reviewMode) return;
      editor.setEditable(!readOnly);
    }, [editor, readOnly, reviewMode]);

    // Handle track changes. The TrackChanges plugin reads storage via the editor's
    // shared storage map (editor.storage.trackChanges) — that's the live, mutable
    // reference the plugin's closure sees. Mutating storage through an extension
    // instance pulled from extensionManager does not propagate, because that path
    // returns a fresh object on each access.
    useEffect(() => {
      if (editor) {
        const store = (editor as any).storage?.trackChanges;
        if (store) {
          store.enabled = tcEnabled;
          if (onTrackChangesToggle) {
            onTrackChangesToggle(tcEnabled);
          }
        }
      }
    }, [tcEnabled, editor, onTrackChangesToggle]);

    // Handle track changes author (manual typing, Backspace/Delete, Cut, SpecialChar, toolbar Find & Replace)
    useEffect(() => {
      if (editor) {
        const store = (editor as any).storage?.trackChanges;
        if (store) {
          store.author = manualAuthor;
        }
      }
    }, [manualAuthor, editor]);

    // Helpers for routing formatting to a selected math node vs. text ranges.
    // Detects two cases:
    //   1. A ProseMirror NodeSelection whose node is a math node (from a
    //      single click on the equation preview span).
    //   2. A TextSelection whose current position happens to point at a
    //      math node (e.g. caret placed just before the equation).
    const getSelectedMathNodeInfo = () => {
      if (!editor) return null;
      const { state } = editor;
      const sel = state.selection as any;
      // NodeSelection carries a `node` reference to the node it wraps — but
      // that reference goes STALE after setNodeMarkup, so always re-fetch
      // the live node from doc.nodeAt(pos) to see the latest attrs.
      if (sel && sel.node && sel.node.type?.name === "mathNode") {
        const fresh = state.doc.nodeAt(sel.from);
        const attrs = fresh && fresh.type.name === "mathNode" ? fresh.attrs : sel.node.attrs;
        return { pos: sel.from, attrs };
      }
      const { from } = sel;
      const node = state.doc.nodeAt(from);
      if (node && node.type.name === "mathNode") {
        return { pos: from, attrs: node.attrs };
      }
      return null;
    };
    const patchSelectedMathNode = (patch: Record<string, any>) => {
      const info = getSelectedMathNodeInfo();
      if (!info || !editor) return false;
      const { tr } = editor.state;
      tr.setNodeMarkup(info.pos, undefined, { ...info.attrs, ...patch });
      editor.view.dispatch(tr);
      return true;
    };

    // Update heading level, font size, font family, and charStyle on selection updates
    useEffect(() => {
      if (editor) {
        const updateSelectionStates = () => {
          // If the current selection is a math node, reflect its wrapper
          // attrs in the toolbar dropdowns so users see the current state.
          const mathInfo = getSelectedMathNodeInfo();
          if (mathInfo) {
            setCurrentFontSize(mathInfo.attrs.wrapperFontSize || "default");
            setCurrentFontFamily(mathInfo.attrs.wrapperFontFamily || "default");
          } else {
            // Font size
            const attrs = editor.getAttributes("textStyle");
            if (attrs && attrs.fontSize) {
              setCurrentFontSize(attrs.fontSize.replace("pt", ""));
            } else {
              setCurrentFontSize("default");
            }
            // Font family
            setCurrentFontFamily(attrs?.fontFamily || "default");
          }

          // Active character style callback
          if (onActiveCharStyleChange) {
            const charStyleAttrs = editor.getAttributes("charStyle");
            onActiveCharStyleChange(charStyleAttrs?.class || null);
          }
        };
        editor.on("selectionUpdate", updateSelectionStates);
        editor.on("update", updateSelectionStates);
        return () => {
          editor.off("selectionUpdate", updateSelectionStates);
          editor.off("update", updateSelectionStates);
        };
      }
    }, [editor, onActiveCharStyleChange]);

    // Update occurrences highlighting and wire click callback
    useEffect(() => {
      if (editor && !editor.isDestroyed) {
        const store = (editor as any).storage?.occurrenceHighlight;
        if (store) {
          store.occurrences = occurrences;
          store.selectedIndex = selectedOccurrenceIndex;
          store.onOccurrenceClick = onOccurrenceClick ?? null;
          store.allowedCategories = allowedOccurrenceCategories;
        }

        const tr = editor.state.tr.setMeta("occurrenceHighlight", {
          occurrences,
          selectedIndex: selectedOccurrenceIndex,
          onOccurrenceClick,
          allowedCategories: allowedOccurrenceCategories,
        });
        editor.view.dispatch(tr);

        // Scroll to selected occurrence with center alignment
        if (selectedOccurrenceIndex >= 0 && occurrences.length > selectedOccurrenceIndex) {
          const occ = occurrences[selectedOccurrenceIndex];
          const blocks: { pos: number; size: number; text: string; paraIdx: number | null }[] = [];
          editor.state.doc.descendants((node, pos) => {
            if (node.isBlock && (node.type.name === "paragraph" || node.type.name.startsWith("heading"))) {
              const rawParaIdx = node.attrs?.paraIdx != null ? parseInt(node.attrs.paraIdx, 10) : null;
              blocks.push({
                pos,
                size: node.content.size,
                text: node.textContent,
                paraIdx: Number.isFinite(rawParaIdx) ? rawParaIdx : null,
              });
            }
          });

          let bestBlock: typeof blocks[0] | null = null;
          let bestScore = Infinity;
          let bestMatchStart = -1;

          for (let blockIdx = 0; blockIdx < blocks.length; blockIdx++) {
            const block = blocks[blockIdx];
            if (!block.text || !block.text.includes(occ.surface)) continue;

            const paraDistance =
              block.paraIdx !== null
                ? Math.abs(block.paraIdx - occ.para_index)
                : Math.abs(blockIdx - occ.para_index);

            let matchPos = -1;
            if (
              occ.match_start >= 0 &&
              occ.match_start + occ.surface.length <= block.text.length &&
              block.text.substring(occ.match_start, occ.match_start + occ.surface.length) === occ.surface
            ) {
              matchPos = occ.match_start;
            } else {
              let searchIdx = 0;
              let closestDist = Infinity;
              while (searchIdx <= block.text.length - occ.surface.length) {
                const foundAt = block.text.indexOf(occ.surface, searchIdx);
                if (foundAt === -1) break;
                const dist = Math.abs(foundAt - occ.match_start);
                if (dist < closestDist) {
                  closestDist = dist;
                  matchPos = foundAt;
                }
                searchIdx = foundAt + 1;
              }
            }

            if (matchPos !== -1) {
              const score = paraDistance * 1000 + Math.abs(matchPos - occ.match_start);
              if (score < bestScore) {
                bestScore = score;
                bestBlock = block;
                bestMatchStart = matchPos;
              }
            }
          }

          if (bestBlock && bestMatchStart !== -1) {
            const from = bestBlock.pos + 1 + bestMatchStart;
            try {
              const domInfo = editor.view.domAtPos(from);
              const el =
                domInfo.node.nodeType === Node.TEXT_NODE
                  ? domInfo.node.parentElement
                  : (domInfo.node as Element);
              el?.scrollIntoView({ behavior: "smooth", block: "center" });
            } catch { /* ignore */ }
          }
        }
      }
    }, [editor, occurrences, selectedOccurrenceIndex, onOccurrenceClick, allowedOccurrenceCategories]);

    // Ref to the search panel's input so Ctrl/Cmd+F can focus it even
    // when the panel is already open (Word's behaviour: the shortcut
    // opens the Navigation pane on the first press and re-focuses the
    // input on every subsequent press until Escape closes the panel).
    const searchInputRef = useRef<HTMLInputElement | null>(null);

    // Keyboard shortcut: Ctrl+F / Cmd+F to open the search panel on the
    // left side of the document, mirroring Microsoft Word's Ctrl+F
    // Navigation pane. The window-level listener and
    // ``e.preventDefault()`` suppress the browser's native Find dialog
    // so the custom panel always wins. Escape closes the panel and
    // returns focus to the editor.
    useEffect(() => {
      const handleKeyDown = (e: KeyboardEvent) => {
        // Use ``e.code`` to match the physical F key regardless of
        // keyboard layout (prevents misfires on Dvorak / AZERTY).
        const isFindShortcut =
          (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey
          && (e.code === "KeyF" || e.key === "f" || e.key === "F");
        if (isFindShortcut) {
          e.preventDefault();
          e.stopPropagation();
          setShowFindReplace(true);
          // Defer focus / select so React has rendered the input.
          requestAnimationFrame(() => {
            const input = searchInputRef.current;
            if (input) {
              input.focus();
              input.select();
            }
          });
          return;
        }
        if (e.key === "Escape" && showFindReplace) {
          // Only close if the panel actually owns focus, or if focus
          // is in the editor — avoids stealing Escape from other
          // modal dialogs that may be stacked above us.
          const active = document.activeElement as HTMLElement | null;
          const panel = searchInputRef.current?.closest("[data-search-panel]");
          const editorEl = editor?.view.dom as HTMLElement | undefined;
          const insidePanel = !!(active && panel && panel.contains(active));
          const insideEditor = !!(active && editorEl && editorEl.contains(active));
          if (insidePanel || insideEditor || active === document.body) {
            e.preventDefault();
            setShowFindReplace(false);
            setFindTerm("");
            editor?.commands.setSearchTerm("");
            editor?.commands.focus();
          }
        }
      };
      window.addEventListener("keydown", handleKeyDown, true);
      return () => window.removeEventListener("keydown", handleKeyDown, true);
    }, [showFindReplace, editor]);

    // Drag the Find-in-Document panel by its header. Only the title bar
    // is a drag source; clicks on any control inside the bar (close
    // button, future icons) bail out so interactive elements keep their
    // native click behaviour. The pointer offset is captured once per
    // drag so the panel tracks the cursor without jumping, and the
    // computed left/top is clamped to the parent container so the panel
    // can never be dragged off the visible editor workspace.
    const handleFindDragStart = (e: React.MouseEvent | React.TouchEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && target.closest("button, input, select, textarea, a, label, [role='button'], [role='checkbox'], [role='menuitem']")) {
        return;
      }
      const panel = findPanelRef.current;
      if (!panel) return;
      const parent = panel.offsetParent as HTMLElement | null;
      if (!parent) return;
      const parentRect = parent.getBoundingClientRect();
      const panelRect = panel.getBoundingClientRect();
      const pointer = "touches" in e
        ? { x: e.touches[0].clientX, y: e.touches[0].clientY }
        : { x: e.clientX, y: e.clientY };
      findDragOffsetRef.current = {
        x: pointer.x - panelRect.left,
        y: pointer.y - panelRect.top,
      };
      // Prevent native text selection / drag-image while the header is
      // held. ``preventDefault`` on touchstart also suppresses the
      // simulated mouse events that would otherwise double-fire.
      if ("preventDefault" in e) e.preventDefault();

      const moveTo = (clientX: number, clientY: number) => {
        const p = findPanelRef.current;
        if (!p || !findDragOffsetRef.current) return;
        const pr = (p.offsetParent as HTMLElement | null)?.getBoundingClientRect();
        const rr = p.getBoundingClientRect();
        if (!pr) return;
        const maxX = Math.max(0, pr.width - rr.width);
        const maxY = Math.max(0, pr.height - rr.height);
        const nextX = clientX - findDragOffsetRef.current.x - pr.left;
        const nextY = clientY - findDragOffsetRef.current.y - pr.top;
        setFindPanelPos({
          x: Math.min(Math.max(nextX, 0), maxX),
          y: Math.min(Math.max(nextY, 0), maxY),
        });
      };
      const onMouseMove = (ev: MouseEvent) => moveTo(ev.clientX, ev.clientY);
      const onTouchMove = (ev: TouchEvent) => {
        if (ev.touches.length === 0) return;
        // Avoid scrolling the page while dragging on touch devices.
        ev.preventDefault();
        moveTo(ev.touches[0].clientX, ev.touches[0].clientY);
      };
      const onEnd = () => {
        findDragOffsetRef.current = null;
        document.removeEventListener("mousemove", onMouseMove);
        document.removeEventListener("mouseup", onEnd);
        document.removeEventListener("touchmove", onTouchMove);
        document.removeEventListener("touchend", onEnd);
        document.removeEventListener("touchcancel", onEnd);
      };
      document.addEventListener("mousemove", onMouseMove);
      document.addEventListener("mouseup", onEnd);
      document.addEventListener("touchmove", onTouchMove, { passive: false });
      document.addEventListener("touchend", onEnd);
      document.addEventListener("touchcancel", onEnd);
    };

    // Re-clamp the Find panel when the viewport (and therefore the
    // editor workspace) shrinks, so a previously-valid position can't
    // leave the panel partly off-screen.
    useEffect(() => {
      if (!findPanelPos) return;
      const onResize = () => {
        const panel = findPanelRef.current;
        if (!panel) return;
        const parent = panel.offsetParent as HTMLElement | null;
        if (!parent) return;
        const parentRect = parent.getBoundingClientRect();
        const panelRect = panel.getBoundingClientRect();
        setFindPanelPos((cur) => {
          if (!cur) return cur;
          const maxX = Math.max(0, parentRect.width - panelRect.width);
          const maxY = Math.max(0, parentRect.height - panelRect.height);
          const nx = Math.min(Math.max(cur.x, 0), maxX);
          const ny = Math.min(Math.max(cur.y, 0), maxY);
          if (nx === cur.x && ny === cur.y) return cur;
          return { x: nx, y: ny };
        });
      };
      window.addEventListener("resize", onResize);
      return () => window.removeEventListener("resize", onResize);
    }, [findPanelPos]);

    // (Removed: a per-keystroke pass that measured every comment mark with
    // coordsAtPos and stored the result in state that nothing ever read.
    // It forced a layout and a full re-render of this component on every
    // update and selection change.)

    // Click on an inline comment highlight → open the edit dialog. Attached to
    // the ProseMirror DOM so it works regardless of which paragraph the mark
    // lands in.
    useEffect(() => {
      if (!editor) return;
      const dom = editor.view.dom as HTMLElement;
      const handle = (e: MouseEvent) => {
        const target = (e.target as HTMLElement | null)?.closest?.("span[data-comment-id]") as HTMLElement | null;
        if (!target) return;
        const uuid = target.getAttribute("data-comment-id");
        if (!uuid) return;
        if (onCommentClick) {
          onCommentClick(uuid);
        } else {
          const existing = comments[uuid];
          setCommentDialog({
            mode: "edit",
            commentUuid: uuid,
            initialText: existing?.text ?? "",
            quotedText: (target.textContent || "").trim(),
          });
        }
      };
      dom.addEventListener("click", handle);
      return () => dom.removeEventListener("click", handle);
    }, [editor, comments, onCommentClick]);

    const searchResults = (editor?.storage as any)?.searchReplace?.results || [];
    const activeSearchIndex = (editor?.storage as any)?.searchReplace?.activeIndex ?? -1;
    const searchMatchCount = searchResults.length;
    const currentSearchMatch = searchMatchCount > 0 ? activeSearchIndex + 1 : 0;
    const wholeWord = (editor?.storage as any)?.searchReplace?.wholeWord ?? false;
    const regexMode = (editor?.storage as any)?.searchReplace?.regexMode ?? false;
    const caseSensitive = (editor?.storage as any)?.searchReplace?.caseSensitive ?? false;
    const searchError: string | null = (editor?.storage as any)?.searchReplace?.error ?? null;
    const searchScope: "document" | "selection" =
      (editor?.storage as any)?.searchReplace?.scope ?? "document";
    const searchDirection: "forward" | "backward" =
      (editor?.storage as any)?.searchReplace?.direction ?? "forward";
    const formatFilter: {
      bold?: boolean;
      italic?: boolean;
      superscript?: boolean;
      subscript?: boolean;
    } | null = (editor?.storage as any)?.searchReplace?.formatFilter ?? null;
    const formatBold = !!formatFilter?.bold;
    const formatItalic = !!formatFilter?.italic;
    const formatSuperscript = !!formatFilter?.superscript;
    const formatSubscript = !!formatFilter?.subscript;
    const toggleFormatFilter = (key: "bold" | "italic" | "superscript" | "subscript") => {
      const next = {
        bold: formatBold,
        italic: formatItalic,
        superscript: formatSuperscript,
        subscript: formatSubscript,
        [key]: !(formatFilter?.[key] ?? false),
      };
      const anyActive =
        !!next.bold || !!next.italic || !!next.superscript || !!next.subscript;
      editor?.commands.setFormatFilter(anyActive ? next : null);
    };

    // Open the comment-creation dialog from whatever is selected in the
    // editor. Used by both the in-toolbar button and the page-level
    // CommentsPanel (via the ref), so both entry points behave identically.
    const openCommentDialog = useCallback(() => {
      if (!editor) return;
      // Make sure the editor has focus so the selection is current.
      editor.commands.focus();
      const { empty, from, to } = editor.state.selection;
      if (empty) {
        alert("Please select some text to comment on.");
        return;
      }
      const quoted = editor.state.doc.textBetween(from, to, " ").trim();
      const commentId = crypto.randomUUID();
      setCommentDialog({ mode: "create", commentUuid: commentId, quotedText: quoted });
    }, [editor]);

    // Imperative replace occurrence logic: replaces the matched occurrence text with the
    // replacement text in the editor. Supports revision marks (track changes) or direct edit.
    const replaceOccurrence = useCallback(
      (
        occ: Occurrence,
        replacementText: string,
        options?: ReplaceOccurrenceOptions
      ): boolean => {
        if (!editor || editor.isDestroyed || !occ?.surface) return false;

        const doc = editor.state.doc;
        const blocks: { pos: number; size: number; text: string; paraIdx: number | null }[] = [];
        doc.descendants((node, pos) => {
          if (node.isBlock && (node.type.name === "paragraph" || node.type.name.startsWith("heading"))) {
            const rawParaIdx = node.attrs?.paraIdx != null ? parseInt(node.attrs.paraIdx, 10) : null;
            blocks.push({
              pos,
              size: node.content.size,
              text: node.textContent,
              paraIdx: Number.isFinite(rawParaIdx) ? rawParaIdx : null,
            });
          }
        });

        let bestBlock: typeof blocks[0] | null = null;
        let bestScore = Infinity;
        let bestMatchStart = -1;

        for (let blockIdx = 0; blockIdx < blocks.length; blockIdx++) {
          const block = blocks[blockIdx];
          if (!block.text || !block.text.includes(occ.surface)) continue;

          const paraDistance =
            block.paraIdx !== null
              ? Math.abs(block.paraIdx - occ.para_index)
              : Math.abs(blockIdx - occ.para_index);

          let matchPos = -1;
          if (
            occ.match_start >= 0 &&
            occ.match_start + occ.surface.length <= block.text.length &&
            block.text.substring(occ.match_start, occ.match_start + occ.surface.length) === occ.surface
          ) {
            matchPos = occ.match_start;
          } else {
            let searchIdx = 0;
            let closestDist = Infinity;
            while (searchIdx <= block.text.length - occ.surface.length) {
              const foundAt = block.text.indexOf(occ.surface, searchIdx);
              if (foundAt === -1) break;
              const dist = Math.abs(foundAt - occ.match_start);
              if (dist < closestDist) {
                closestDist = dist;
                matchPos = foundAt;
              }
              searchIdx = foundAt + 1;
            }
          }

          if (matchPos !== -1) {
            const score = paraDistance * 1000 + Math.abs(matchPos - occ.match_start);
            if (score < bestScore) {
              bestScore = score;
              bestBlock = block;
              bestMatchStart = matchPos;
            }
          }
        }

        if (!bestBlock || bestMatchStart === -1) return false;

        const from = bestBlock.pos + 1 + bestMatchStart;
        const to = from + occ.surface.length;

        // Protection: Guard against double-replacement on text that was already deleted / track-changed
        let isAlreadyTracked = false;
        doc.nodesBetween(from, to, (n) => {
          if (n.marks && n.marks.some((m) => m.type.name === "del")) {
            isAlreadyTracked = true;
          }
        });
        if (isAlreadyTracked && options?.asTrackChanges) {
          // Already replaced with revision mark — do not insert duplicates!
          return false;
        }

        const tr = editor.state.tr;
        const schema = editor.schema;
        const asTrack = options?.asTrackChanges ?? false;
        const isHighlightOnly = options?.highlightOnly ?? false;
        const highlightMarkType = schema.marks.highlight;
        // An empty replacement only deletes when the caller says so (the "Delete" option);
        // otherwise an empty value means "no fix" and the text is highlighted for review.
        const isDelete = !!options?.deleteText && !replacementText;

        if (isHighlightOnly || (!replacementText && !isDelete)) {
          // Highlight Only: Apply yellow highlight mark without modifying/deleting the text!
          if (highlightMarkType) {
            tr.addMark(from, to, highlightMarkType.create({ color: "#fef08a" }));
          }
          tr.setMeta("preventTrackChanges", true);
        } else {
          // The replacement keeps the formatting of the text it replaces (italic, bold,
          // superscript, small caps …); a format option (p value, part label) changes only its mark.
          const changeId = crypto.randomUUID();
          // Upstream ``trackedReplace`` helper factors the mark-
          // inheritance pattern this branch originally added inline:
          // ``marksOfRange`` snapshots the formatting of the deleted
          // range's first character, ``contentMarks`` strips review
          // marks (del / ins / occurrenceHighlight / …), and the
          // helper applies them to the inserted text alongside the
          // ``ins`` mark. So the TC-replacement font inheritance
          // this round shipped is still in place — just via the
          // shared helper now, which the rest of the editor
          // (SpecialCharPicker, Replace & Next, Apply All, …) also
          // uses so every path stays consistent.
          trackedReplace(tr, schema, from, to, replacementText, {
            track: asTrack,
            author: options?.author ?? toolAuthor,
            date: new Date().toISOString(),
            changeId,
            format: options?.format ?? null,
          });
          options?.onApplied?.({ changeId, tracked: asTrack, from, original: occ.surface, replacement: replacementText });
        }

        editor.view.dispatch(tr);
        setIsDirty(true);
        onContentChange?.();

        // Scroll to the modified position safely after DOM update
        setTimeout(() => {
          try {
            if (editor && !editor.isDestroyed && editor.view?.dom) {
              const domInfo = editor.view.domAtPos(from);
              const el =
                domInfo.node.nodeType === Node.TEXT_NODE
                  ? domInfo.node.parentElement
                  : (domInfo.node as Element);
              el?.scrollIntoView({ behavior: "smooth", block: "center" });
            }
          } catch {
            /* ignore safely */
          }
        }, 50);

        return true;
      },
      [editor, toolAuthor, onContentChange]
    );

    const addCommentToSelection = useCallback(
      (commentId: string) => {
        if (!editor || editor.isDestroyed) return;
        editor.chain().focus().setMark("comment", { commentId }).run();
      },
      [editor]
    );

    const scrollToComment = useCallback(
      (commentId: string) => {
        if (!editor || editor.isDestroyed) return;
        let targetPos: number | null = null;
        editor.state.doc.descendants((node, pos) => {
          if (targetPos === null) {
            const mark = node.marks.find(
              (m) => m.type.name === "comment" && m.attrs.commentId === commentId
            );
            if (mark) {
              targetPos = pos;
            }
          }
        });

        let el: HTMLElement | null = null;
        if (targetPos !== null) {
          try {
            const domInfo = editor.view.domAtPos(targetPos);
            el = (domInfo.node.nodeType === Node.TEXT_NODE ? domInfo.node.parentElement : domInfo.node) as HTMLElement;
          } catch {
            /* ignore */
          }
        }
        if (!el) {
          el = editor.view.dom.querySelector(`span[data-comment-id="${commentId}"]`);
        }
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
          el.classList.add("bg-amber-300", "text-slate-900");
          setTimeout(() => {
            el.classList.remove("bg-amber-300", "text-slate-900");
          }, 2000);
        }
      },
      [editor]
    );

    // Expose editor instance + imperative comment & occurrence triggers to parent via ref
    useImperativeHandle(
      ref,
      () => ({
        editor: editor as any,
        triggerCommentDialog: openCommentDialog,
        addCommentToSelection,
        scrollToComment,
        replaceOccurrence,
        hasChange: (changeId: string) => !!editor && !editor.isDestroyed && docHasChange(editor.state.doc, changeId),
        rejectChange: (changeId: string) => {
          if (!editor || editor.isDestroyed) return false;
          const tr = editor.state.tr;
          if (!docRejectChange(tr, editor.schema, changeId)) return false;
          editor.view.dispatch(tr);
          setIsDirty(true);
          onContentChange?.();
          return true;
        },
        getParagraphs: (paraIdxs?: number[]) => {
          const out: { para_index: number; text: string }[] = [];
          if (!editor || editor.isDestroyed) return out;
          const want = paraIdxs ? new Set(paraIdxs) : null;
          let blockIdx = 0;
          editor.state.doc.descendants((node) => {
            if (node.isBlock && (node.type.name === "paragraph" || node.type.name.startsWith("heading"))) {
              const raw = node.attrs?.paraIdx != null ? parseInt(node.attrs.paraIdx, 10) : NaN;
              const idx = Number.isFinite(raw) ? raw : blockIdx;
              blockIdx += 1;
              if (!want || want.has(idx)) {
                // Visible text only: tracked deletions are not part of the current text
                let text = "";
                node.descendants((child) => {
                  if (child.isText && !child.marks.some((m) => m.type.name === "del")) text += child.text ?? "";
                  return true;
                });
                out.push({ para_index: idx, text });
              }
              return false;
            }
            return true;
          });
          return out;
        },
        getSelectionParagraphs: () => {
          if (!editor || editor.isDestroyed) return [];
          const { from, to } = editor.state.selection;
          const idxs: number[] = [];
          let blockIdx = 0;
          editor.state.doc.descendants((node, pos) => {
            if (node.isBlock && (node.type.name === "paragraph" || node.type.name.startsWith("heading"))) {
              const raw = node.attrs?.paraIdx != null ? parseInt(node.attrs.paraIdx, 10) : NaN;
              const idx = Number.isFinite(raw) ? raw : blockIdx;
              blockIdx += 1;
              if (pos + node.nodeSize >= from && pos <= to) idxs.push(idx);
              return false;
            }
            return true;
          });
          return idxs;
        },
        getDirty: () => isDirty,
        getHTML: () => {
          try {
            return editor?.getHTML?.() ?? "";
          } catch (err) {
            console.error("[WysiwygEditor.getHTML] failed:", err);
            return "";
          }
        },
        save: async () => {
          // Delegate to the live handleSave ref so the latest closure
          // runs (otherwise we'd capture the first render's onSave).
          await handleSaveRef.current();
        },
      }),
      [editor, openCommentDialog, addCommentToSelection, scrollToComment, replaceOccurrence, isDirty],
    );

    // ── Keyboard shortcuts ───────────────────────────────────────────────────
    // Listener is attached to editor.view.dom so it only fires while the
    // editor itself has keyboard focus (matches the "shortcuts work only when
    // editor is focused" requirement). Mod = Ctrl on Win/Linux, Cmd on macOS.
    useEffect(() => {
      if (!editor) return;
      const dom = editor.view.dom as HTMLElement;

      const onKeyDown = (e: KeyboardEvent) => {
        const mod = e.ctrlKey || e.metaKey;
        if (!mod) return;
        // Use e.code (physical key) instead of e.key: on macOS Option+letter
        // produces special characters (Alt+T = "†", Alt+M = "µ", Alt+E = "´"),
        // so e.key never matches "t"/"m"/"e". e.code stays "KeyT" / "KeyM" /
        // "KeyE" regardless of modifiers or keyboard layout.
        const code = e.code;
        const fire = (fn: () => void) => { e.preventDefault(); e.stopPropagation(); fn(); };

        // Mod + key (no Shift / Alt)
        if (!e.shiftKey && !e.altKey) {
          switch (code) {
            case "KeyL": return fire(() => editor.chain().focus().setTextAlign("left").run());
            case "KeyE": return fire(() => editor.chain().focus().setTextAlign("center").run());
            case "KeyR": return fire(() => editor.chain().focus().setTextAlign("right").run());
            case "KeyJ": return fire(() => editor.chain().focus().setTextAlign("justify").run());
            case "KeyK": return fire(() => {
              const existing = editor.getAttributes("link")?.href || "";
              setLinkUrl(existing);
              setShowLinkDialog(true);
            });
            case "Enter":
            case "NumpadEnter": return fire(() =>
              editor.chain().focus().insertContent({ type: "pageBreak" }).run()
            );
            case "Equal": return fire(() => editor.chain().focus().toggleSubscript().run());
            // Ctrl+S / Cmd+S — persist current editor state via the same
            // handleSave the Save button uses (no export, no download). Ref
            // indirection keeps this closure fresh without re-binding the
            // listener on every render.
            case "KeyS": return fire(() => handleSaveRef.current());
          }
        }

        // Mod + Shift + key
        // Note: bullet/ordered list shortcuts (Mod-Shift-L / Mod-Shift-O) are
        // registered via the CustomListShortcuts Tiptap extension instead of
        // here — going through prosemirror-keymap is more reliable and
        // avoids racing with Tiptap's own Mod-Shift-7 / Mod-Shift-8 defaults.
        if (e.shiftKey && !e.altKey) {
          switch (code) {
            case "KeyX": return fire(() => editor.chain().focus().toggleStrike().run());
            case "Equal": return fire(() => editor.chain().focus().toggleSuperscript().run());
            // Word-style non-breaking space
            case "Space": return fire(() => insertSpecialChar(editor, " "));
          }
        }

        // Mod + Alt + Shift + key
        if (e.altKey && e.shiftKey) {
          switch (code) {
            case "Minus":
            case "NumpadSubtract": return fire(() => insertSpecialChar(editor, "—")); // em dash
          }
        }

        // Mod + Alt + key
        if (e.altKey && !e.shiftKey) {
          switch (code) {
            case "Period": return fire(() => insertSpecialChar(editor, "…")); // ellipsis
            case "Minus":
            case "NumpadSubtract": return fire(() => insertSpecialChar(editor, "–")); // en dash
            case "KeyS": return fire(() => setShowSpecialChars(true));
            case "KeyT": return fire(() =>
              editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()
            );
            case "KeyM": return fire(() => openCommentDialog());
            case "KeyE": return fire(() =>
              (editor.chain().focus() as any).insertMathNode({ openOnMount: true }).run()
            );
          }
        }
      };

      dom.addEventListener("keydown", onKeyDown);
      return () => dom.removeEventListener("keydown", onKeyDown);
    }, [editor, openCommentDialog]);

    const handleToggleTrackChanges = () => setTcEnabled(!tcEnabled);

    // ─── Track Changes navigation (Word-style Previous / Next) ───────────
    // Keep an ordered snapshot of every tracked change in the document.
    // ``collectChanges`` walks the live ProseMirror doc, so saved-and-
    // reopened DOCX changes (which round-trip through the Ins / Del marks)
    // are included without any separate tracking mechanism. The snapshot
    // refreshes on every editor update so Accept / Reject / inline edits
    // keep the Prev / Next buttons honest.
    const [trackedChanges, setTrackedChanges] = useState<ReturnType<typeof collectChanges>>([]);
    // Selection snapshot (from / to). Refreshed on every selectionUpdate
    // so Prev / Next, the counter, and the disabled states all stay in
    // sync with where the reviewer's cursor actually is. Previous
    // implementation stored only a "last-navigated-to" change id and
    // walked relative to that — meaning Next after clicking in the
    // middle of a paragraph jumped relative to the last click, not the
    // cursor. Word navigates from the cursor; so do we now.
    const [selSnap, setSelSnap] = useState<{ from: number; to: number }>({ from: 0, to: 0 });

    useEffect(() => {
      if (!editor || editor.isDestroyed) return;
      // collectChanges walks the whole document, so coalesce bursts of
      // keystrokes into one walk per animation frame, and only re-render
      // when the list of changes actually differs.
      let changesFrame: number | null = null;
      const computeChanges = () => {
        changesFrame = null;
        if (editor.isDestroyed) return;
        let next: ReturnType<typeof collectChanges>;
        try {
          next = collectChanges(editor.state.doc);
        } catch {
          next = [];
        }
        setTrackedChanges((prev) => (sameTrackedChanges(prev, next) ? prev : next));
      };
      const refreshChanges = () => {
        if (changesFrame === null) changesFrame = requestAnimationFrame(computeChanges);
      };
      const refreshSel = () => {
        const s = editor.state.selection;
        setSelSnap((prev) => (prev.from === s.from && prev.to === s.to ? prev : { from: s.from, to: s.to }));
      };
      computeChanges();
      refreshSel();
      editor.on("update", refreshChanges);
      editor.on("update", refreshSel);
      editor.on("selectionUpdate", refreshSel);
      return () => {
        if (changesFrame !== null) cancelAnimationFrame(changesFrame);
        editor.off("update", refreshChanges);
        editor.off("update", refreshSel);
        editor.off("selectionUpdate", refreshSel);
      };
    }, [editor]);

    // ───────── Cursor-relative navigation (Word parity) ─────────
    //
    // The semantics: ask "what's the change I'm currently sitting on /
    // in?" and navigate relative to THAT.
    //
    //   - Current  = the change whose range covers the cursor, OR the
    //                last change ending at-or-before the cursor.
    //   - Next     = the first change whose START is strictly after the
    //                selection's END (so clicking Next while already
    //                selected on change #3 advances to #4, and clicking
    //                Next from a free-floating cursor between #3 and #4
    //                advances to #4).
    //   - Previous = the last change whose END is strictly before the
    //                selection's START.
    //
    // This matches how Word's Review ribbon arrows behave: they always
    // step relative to the cursor, not to a hidden "last visited" state.
    const containingChangeIdx = useMemo(() => {
      if (trackedChanges.length === 0) return -1;
      // Prefer a change whose full range contains the selection.
      for (let i = 0; i < trackedChanges.length; i++) {
        const c = trackedChanges[i];
        if (c.from <= selSnap.from && selSnap.to <= c.to) return i;
      }
      return -1;
    }, [trackedChanges, selSnap.from, selSnap.to]);

    const nextChangeIdx = useMemo(() => {
      if (trackedChanges.length === 0) return -1;
      for (let i = 0; i < trackedChanges.length; i++) {
        if (trackedChanges[i].from >= selSnap.to) {
          // Avoid returning the same change we're already sitting on
          // (when selection sits right at a change's start, from>=to).
          if (containingChangeIdx === i) continue;
          return i;
        }
      }
      return -1;
    }, [trackedChanges, selSnap.to, containingChangeIdx]);

    const prevChangeIdx = useMemo(() => {
      if (trackedChanges.length === 0) return -1;
      let found = -1;
      for (let i = 0; i < trackedChanges.length; i++) {
        const c = trackedChanges[i];
        if (c.to <= selSnap.from) {
          // Same-span guard: don't return the change we're already on.
          if (containingChangeIdx === i) break;
          found = i;
        } else {
          break;
        }
      }
      return found;
    }, [trackedChanges, selSnap.from, containingChangeIdx]);

    // The counter label — prefer "the change we're currently on",
    // otherwise show the bullet to signal "no active change at cursor".
    const displayedIdx = containingChangeIdx;

    // Focus a change: scroll its first DOM element into view and select
    // its range so the browser's selection paint highlights the surface.
    // Reuses the ``handleJumpTo`` pattern from ChangesReviewPanel so
    // both navigators are byte-identical in behaviour.
    const focusChange = useCallback(
      (change: { from: number; to: number; changeId: string }) => {
        if (!editor || editor.isDestroyed) return;
        try {
          editor.commands.focus();
          editor.commands.setTextSelection({ from: change.from, to: change.to });
          const domInfo = editor.view.domAtPos(change.from);
          const el =
            domInfo?.node?.nodeType === Node.TEXT_NODE
              ? (domInfo.node as Text).parentElement
              : (domInfo?.node as Element | null);
          el?.scrollIntoView({ behavior: "smooth", block: "center" });
        } catch {
          // Positions can briefly fall outside the mapped doc during a
          // decoration recompute; swallow — the next click retries.
        }
      },
      [editor],
    );

    const goToNextChange = useCallback(() => {
      if (nextChangeIdx >= 0) focusChange(trackedChanges[nextChangeIdx]);
    }, [nextChangeIdx, trackedChanges, focusChange]);

    const goToPrevChange = useCallback(() => {
      if (prevChangeIdx >= 0) focusChange(trackedChanges[prevChangeIdx]);
    }, [prevChangeIdx, trackedChanges, focusChange]);

    // Button disabled rules — strict cursor-relative semantics, no
    // wrap-around. Both buttons disable at the document boundaries so
    // the reviewer gets clear feedback that there is nothing beyond.
    const prevDisabled = trackedChanges.length === 0 || prevChangeIdx < 0;
    const nextDisabled = trackedChanges.length === 0 || nextChangeIdx < 0;

    const handleSave = async () => {
      if (!editor || readOnly) return;
      let html = "";
      let cleanHtml = "";
      try {
        html = editor.getHTML();
      } catch (err) {
        console.error("[Save] editor.getHTML failed:", err);
        return;
      }
      try {
        cleanHtml = convertMathForSave(html);
      } catch (err) {
        console.error("[Save] convertMathForSave failed — falling back to raw HTML:", err);
        cleanHtml = html;
      }
      try {
        await onSave(cleanHtml);
        setIsDirty(false);
        setSavedAt(new Date());
      } catch (err) {
        console.error("[Save] onSave rejected:", err);
      }
    };

    // Keep a live ref to handleSave so the Ctrl+S keydown listener (attached
    // once per editor mount) always invokes the latest closure — otherwise it
    // would capture the first render's onSave prop and go stale.
    const handleSaveRef = useRef(handleSave);
    handleSaveRef.current = handleSave;

    const lastEditTimeRef = useRef<number>(0);

    // Track document updates to record last edit time
    useEffect(() => {
      if (!editor) return;
      const onUpdateHandler = () => {
        lastEditTimeRef.current = Date.now();
      };
      editor.on("update", onUpdateHandler);
      return () => {
        editor.off("update", onUpdateHandler);
      };
    }, [editor]);

    // Autosave disabled: manual save via Save button or Ctrl+S

    const applyStyle = (styleName: string, pos: number) => {
      if (!editor) return;

      const headingMap: Record<string, number> = {
        "H1": 1,
        "H2": 2,
        "H3": 3,
        "H4": 4,
        "H5": 5,
        "H6": 6,
      };

      const headingLevel = headingMap[styleName];

      // Select the paragraph node position
      let chain = editor.chain().focus().setTextSelection({ from: pos, to: pos });

      if (headingLevel) {
        chain = chain.setHeading({ level: headingLevel as any }).updateAttributes("heading", { styleLabel: styleName });
      } else {
        const label = (styleName === "Normal" || styleName === "Body Text") ? "Normal" : styleName;

        // Determine synchronously if the node at target position is currently a heading
        const $pos = editor.state.doc.resolve(pos);
        const isHeading = $pos.parent && $pos.parent.type.name === "heading";

        // Convert to paragraph only if it's currently a heading, to avoid lifting list items out of lists
        if (isHeading) {
          chain = chain.setParagraph();
        }
        chain = chain.updateAttributes("paragraph", { styleLabel: label });
      }

      chain.run();
      setIsDirty(true);
      onContentChange?.();
    };

    const handleAddNewStyleFromGutter = (styleName: string, pos: number) => {
      if (!styleName.trim()) return;
      const cleanName = styleName.trim();
      if (onAddStyle) {
        onAddStyle(cleanName);
      }
      applyStyle(cleanName, pos);
      setActiveGutter(null);
    };

    const handleInsertLink = () => {
      if (!linkUrl) return;
      editor?.chain().focus().setLink({ href: linkUrl }).run();
      setLinkUrl("");
      setShowLinkDialog(false);
    };

    const wordCount = editor?.storage.characterCount?.words() ?? 0;
    const charCount = editor?.storage.characterCount?.characters() ?? 0;

    return (
      <div className="flex flex-col bg-[#e8e8e8] w-full" style={{ height }}>

        {/* Comment dialog (modal, fixed position) */}
        {commentDialog && (
          <CommentDialog
            open
            mode={commentDialog.mode}
            author={toolAuthor}
            quotedText={commentDialog.quotedText}
            initialText={commentDialog.mode === "edit" ? commentDialog.initialText : ""}
            onCancel={() => setCommentDialog(null)}
            onSubmit={(text) => {
              const uuid = commentDialog.commentUuid;
              if (commentDialog.mode === "create") {
                editor?.chain().focus().addComment(uuid).run();
                commentMutations.create.mutate({ commentUuid: uuid, text });
              } else {
                commentMutations.update.mutate({ commentUuid: uuid, text });
              }
              setCommentDialog(null);
            }}
            onDelete={
              commentDialog.mode === "edit"
                ? () => {
                  const uuid = commentDialog.commentUuid;
                  editor?.chain().focus().removeComment(uuid).run();
                  commentMutations.remove.mutate({ commentUuid: uuid });
                  setCommentDialog(null);
                }
                : undefined
            }
          />
        )}

        {/* â”€â”€ Toolbar â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
        {!hideToolbar && (
          <div className="sticky top-0 z-10 bg-[#090d16] border-b border-slate-800 px-3 py-2 flex items-center gap-1.5 overflow-x-auto shadow-md flex-wrap">

            {/* Font Family */}
            <select
              value={currentFontFamily}
              onChange={(e) => {
                const font = e.target.value;
                if (patchSelectedMathNode({ wrapperFontFamily: font === "default" ? "" : font })) {
                  setCurrentFontFamily(font);
                  return;
                }
                if (font === "default") {
                  editor?.chain().focus().unsetFontFamily().run();
                } else {
                  editor?.chain().focus().setFontFamily(font).run();
                }
                setCurrentFontFamily(font);
              }}
              className="px-2 py-1 text-[11px] font-bold border border-slate-700 rounded-md bg-slate-900 text-slate-200 hover:bg-slate-800 focus:outline-none max-w-[110px] shrink-0"
              title="Font Family"
            >
              <option value="default">Font</option>
              {["Calibri", "Cambria", "Arial", "Times New Roman", "Georgia", "Garamond", "Verdana", "Tahoma", "Trebuchet MS", "Courier New", "Consolas", "Helvetica"].map(f => (
                <option key={f} value={f}>{f}</option>
              ))}
            </select>

            {/* Font Size */}
            <select
              value={currentFontSize}
              onChange={(e) => {
                const size = e.target.value;
                if (patchSelectedMathNode({ wrapperFontSize: size === "default" ? "" : size })) {
                  setCurrentFontSize(size);
                  return;
                }
                if (size === "default") {
                  editor?.chain().focus().unsetFontSize().run();
                } else {
                  editor?.chain().focus().setFontSize(`${size}pt`).run();
                }
                setCurrentFontSize(size);
              }}
              className="px-2 py-1 text-[11px] font-bold border border-slate-700 rounded-md bg-slate-900 text-slate-200 hover:bg-slate-800 focus:outline-none w-16 shrink-0"
              title="Font Size"
            >
              <option value="default">Size</option>
              {[8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 36, 48].map(s => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>

            <ToolbarDivider />

            {/* Text Formatting */}
            <ToolbarButton
              active={editor?.isActive("bold") || !!getSelectedMathNodeInfo()?.attrs.wrapperBold}
              onClick={() => {
                const info = getSelectedMathNodeInfo();
                if (info) {
                  patchSelectedMathNode({ wrapperBold: !info.attrs.wrapperBold });
                  return;
                }
                editor?.chain().focus().toggleBold().run();
              }}
              title={`Bold (${kbd("Ctrl+B")})`}
            >
              <Bold className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton
              active={editor?.isActive("italic") || !!getSelectedMathNodeInfo()?.attrs.wrapperItalic}
              onClick={() => {
                const info = getSelectedMathNodeInfo();
                if (info) {
                  patchSelectedMathNode({ wrapperItalic: !info.attrs.wrapperItalic });
                  return;
                }
                editor?.chain().focus().toggleItalic().run();
              }}
              title={`Italic (${kbd("Ctrl+I")})`}
            >
              <Italic className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton active={editor?.isActive("underline")} onClick={() => editor?.chain().focus().toggleUnderline().run()} title={`Underline (${kbd("Ctrl+U")})`}>
              <Type className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton active={editor?.isActive("strike")} onClick={() => editor?.chain().focus().toggleStrike().run()} title={`Strikethrough (${kbd("Ctrl+Shift+X")})`}>
              <Strikethrough className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton active={editor?.isActive("superscript")} onClick={() => editor?.chain().focus().toggleSuperscript().run()} title={`Superscript (${kbd("Ctrl+Shift+=")})`}>
              <SuperscriptIcon className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton active={editor?.isActive("subscript")} onClick={() => editor?.chain().focus().toggleSubscript().run()} title={`Subscript (${kbd("Ctrl+=")})`}>
              <SubscriptIcon className="w-4 h-4" />
            </ToolbarButton>

            <ToolbarDivider />

            {/* Color Controls */}
            {/* Text Color */}
            <div className="relative" title="Text Color">
              <button
                onClick={() => textColorRef.current?.click()}
                className="p-1.5 rounded-md text-slate-400 hover:bg-slate-800/80 hover:text-slate-200 transition-all duration-150 cursor-pointer flex flex-col items-center gap-0.5"
              >
                <span className="text-[10px] font-bold leading-none">A</span>
                <span
                  className="h-1 w-4 rounded-full"
                  style={{ backgroundColor: editor?.getAttributes("textStyle").color || "#ffffff" }}
                />
              </button>
              <input
                ref={textColorRef}
                type="color"
                defaultValue="#000000"
                onChange={(e) => {
                  if (patchSelectedMathNode({ wrapperColor: e.target.value })) return;
                  editor?.chain().focus().setColor(e.target.value).run();
                }}
                className="absolute inset-0 opacity-0 w-0 h-0 cursor-pointer"
              />
            </div>

            {/* Highlight Color */}
            <div className="relative" title="Highlight Color">
              <button
                onClick={() => highlightColorRef.current?.click()}
                className="p-1.5 rounded-md text-slate-400 hover:bg-slate-800/80 hover:text-slate-200 transition-all duration-150 cursor-pointer"
              >
                <Highlighter className="w-4 h-4" />
              </button>
              <input
                ref={highlightColorRef}
                type="color"
                defaultValue="#fef08a"
                onChange={(e) => {
                  if (patchSelectedMathNode({ wrapperBgColor: e.target.value })) return;
                  editor?.chain().focus().toggleHighlight({ color: e.target.value }).run();
                }}
                className="absolute inset-0 opacity-0 w-0 h-0 cursor-pointer"
              />
            </div>

            <ToolbarDivider />

            {/* Alignment */}
            <ToolbarButton active={editor?.isActive({ textAlign: "left" })} onClick={() => editor?.chain().focus().setTextAlign("left").run()} title={`Align Left (${kbd("Ctrl+L")})`}>
              <AlignLeft className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton active={editor?.isActive({ textAlign: "center" })} onClick={() => editor?.chain().focus().setTextAlign("center").run()} title={`Align Center (${kbd("Ctrl+E")})`}>
              <AlignCenter className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton active={editor?.isActive({ textAlign: "right" })} onClick={() => editor?.chain().focus().setTextAlign("right").run()} title={`Align Right (${kbd("Ctrl+R")})`}>
              <AlignRight className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton active={editor?.isActive({ textAlign: "justify" })} onClick={() => editor?.chain().focus().setTextAlign("justify").run()} title={`Justify (${kbd("Ctrl+J")})`}>
              <AlignJustify className="w-4 h-4" />
            </ToolbarButton>

            <ToolbarDivider />

            {/* Lists */}
            <ToolbarButton active={editor?.isActive("bulletList")} onClick={() => editor?.chain().focus().toggleBulletList().run()} title={`Bullet List (${kbd("Ctrl+Shift+L")})`}>
              <List className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton active={editor?.isActive("orderedList")} onClick={() => editor?.chain().focus().toggleOrderedList().run()} title={`Numbered List (${kbd("Ctrl+Shift+O")})`}>
              <ListOrdered className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton
              onClick={() => {
                if (editor?.isActive("bulletList") || editor?.isActive("orderedList")) {
                  editor.chain().focus().sinkListItem("listItem").run();
                }
              }}
              disabled={!editor?.isActive("bulletList") && !editor?.isActive("orderedList")}
              title="Indent (List Item)"
            >
              <Indent className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton
              onClick={() => {
                if (editor?.isActive("bulletList") || editor?.isActive("orderedList")) {
                  editor.chain().focus().liftListItem("listItem").run();
                }
              }}
              disabled={!editor?.isActive("bulletList") && !editor?.isActive("orderedList")}
              title="Outdent (List Item)"
            >
              <Outdent className="w-4 h-4" />
            </ToolbarButton>

            <ToolbarDivider />

            {/* Insert Table */}
            <ToolbarButton onClick={() => editor?.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()} title={`Insert Table 3×3 (${kbd("Ctrl+Alt+T")})`}>
              <Table2 className="w-4 h-4" />
            </ToolbarButton>

            {/* Insert Page Break */}
            <ToolbarButton onClick={() => editor?.chain().focus().insertContent({ type: 'pageBreak' }).run()} title={`Insert Page Break (${kbd("Ctrl+Enter")})`}>
              <SeparatorHorizontal className="w-4 h-4 text-emerald-400" />
            </ToolbarButton>

            {/* Table Tools (Only visible when cursor is inside a table) */}
            {editor?.isActive("table") && (
              <>
                <ToolbarDivider />
                <div className="flex items-center gap-1 bg-[#131b2e] border border-slate-700/60 rounded-md p-0.5" title="Table Tools">
                  <button onClick={() => editor.chain().focus().addRowBefore().run()} className="px-1.5 py-1 hover:bg-slate-800 text-[10px] font-bold text-slate-200 rounded" title="Insert Row Above">+ Row Above</button>
                  <button onClick={() => editor.chain().focus().addRowAfter().run()} className="px-1.5 py-1 hover:bg-slate-800 text-[10px] font-bold text-slate-200 rounded" title="Insert Row Below">+ Row Below</button>
                  <div className="w-px h-3.5 bg-slate-800" />
                  <button onClick={() => editor.chain().focus().addColumnBefore().run()} className="px-1.5 py-1 hover:bg-slate-800 text-[10px] font-bold text-slate-200 rounded" title="Insert Column Left">+ Col Left</button>
                  <button onClick={() => editor.chain().focus().addColumnAfter().run()} className="px-1.5 py-1 hover:bg-slate-800 text-[10px] font-bold text-slate-200 rounded" title="Insert Column Right">+ Col Right</button>
                  <div className="w-px h-3.5 bg-slate-800" />
                  <button onClick={() => editor.chain().focus().mergeCells().run()} className="p-1 hover:bg-slate-800 text-[10px] font-bold text-slate-200 rounded" title="Merge Cells">Merge</button>
                  <button onClick={() => editor.chain().focus().splitCell().run()} className="p-1 hover:bg-slate-800 text-[10px] font-bold text-slate-200 rounded" title="Split Cell">Split</button>
                  <div className="w-px h-3.5 bg-slate-800" />
                  <button onClick={() => editor.chain().focus().deleteRow().run()} className="px-1.5 py-1 hover:bg-slate-800 text-[10px] font-bold text-rose-400 rounded" title="Delete Row">Delete Row</button>
                  <button onClick={() => editor.chain().focus().deleteColumn().run()} className="px-1.5 py-1 hover:bg-slate-800 text-[10px] font-bold text-rose-400 rounded" title="Delete Column">Delete Col</button>
                  <button onClick={() => editor.chain().focus().deleteTable().run()} className="px-1.5 py-1 hover:bg-slate-850 text-[10px] font-bold text-rose-500 rounded" title="Delete Table">Delete Table</button>
                </div>
              </>
            )}

            {/* Insert Link */}
            <ToolbarButton
              active={editor?.isActive("link")}
              onClick={() => {
                if (editor?.isActive("link")) {
                  editor.chain().focus().unsetLink().run();
                } else {
                  const url = editor?.getAttributes("link").href ?? "";
                  setLinkUrl(url);
                  setShowLinkDialog(true);
                }
              }}
              title={`Insert / Remove Link (${kbd("Ctrl+K")})`}
            >
              <LinkIcon className="w-4 h-4" />
            </ToolbarButton>

            <ToolbarDivider />

            {/* History */}
            <ToolbarButton onClick={() => editor?.chain().focus().undo().run()} disabled={!editor?.can().undo()} title={`Undo (${kbd("Ctrl+Z")})`}>
              <Undo className="w-4 h-4" />
            </ToolbarButton>
            <ToolbarButton onClick={() => editor?.chain().focus().redo().run()} disabled={!editor?.can().redo()} title={`Redo (${kbd("Ctrl+Y")})`}>
              <Redo className="w-4 h-4" />
            </ToolbarButton>

            <ToolbarDivider />

            {/* Character Style Dropdown (Gated) */}
            {charStyles && charStyles.length > 0 && (
              <>
                <select
                  onChange={(e) => {
                    const styleClass = e.target.value;
                    if (!styleClass || styleClass === "CLEAR") {
                      editor?.chain().focus().unsetMark("charStyle").run();
                    } else {
                      editor?.chain().focus().setMark("charStyle", { class: styleClass }).run();
                    }
                    e.target.value = "";
                  }}
                  className="px-2 py-1 text-[11px] font-bold border border-slate-700 rounded bg-slate-900 text-slate-200 hover:bg-slate-800 focus:outline-none shrink-0"
                  title="Character Style"
                >
                  <option value="">Character Style</option>
                  <option value="CLEAR">Clear Style</option>
                  <optgroup label="Bibliography Styles">
                    {charStyles
                      .filter((s) => s.startsWith("bib_"))
                      .map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                  </optgroup>
                  <optgroup label="Citation Styles">
                    {charStyles
                      .filter((s) => s.startsWith("cite_"))
                      .map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                  </optgroup>
                </select>
                <ToolbarDivider />
              </>
            )}

            {/* Add Comment Button — opens the dialog; the Tiptap mark and the
              backend record are only created once the user submits text. */}
            <ToolbarButton
              onClick={openCommentDialog}
              title={`Add Comment on selection (${kbd("Ctrl+Alt+M")})`}
            >
              <MessageSquare className="w-4 h-4 text-sky-400" />
            </ToolbarButton>

            {/* Insert Equation Button */}
            <ToolbarButton
              onClick={() => {
                if (!editor) return;
                (editor.chain().focus() as any).insertMathNode({ openOnMount: true }).run();
              }}
              title={`Insert Math Equation (${kbd("Ctrl+Alt+E")})`}
            >
              <Sigma className="w-4 h-4 text-amber-500" />
            </ToolbarButton>

            {/* Insert Image Button */}
            <input
              ref={imageInputRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (!file || !editor) return;
                void readFileAsDataUrl(file).then((dataUri) => {
                  editor.chain().focus().insertImage({ src: dataUri, alt: file.name || "Image" }).run();
                });
              }}
            />
            <ToolbarButton
              onClick={() => imageInputRef.current?.click()}
              title="Insert Image"
            >
              <ImageIcon className="w-4 h-4 text-sky-500" />
            </ToolbarButton>

            {/* Footnotes / endnotes: insert at the cursor (tracked when Track Changes is on)
                and Word's Footnote & Endnote settings (number format, start, restart) */}
            <ToolbarButton
              onClick={() => editor && (editor.chain().focus() as any).insertNote("footnote").run()}
              disabled={readOnly}
              title={`Insert Footnote (${kbd("Ctrl+Alt+F")})`}
            >
              <span className="text-[11px] font-bold text-sky-400 leading-none">fn<sup>1</sup></span>
            </ToolbarButton>
            <ToolbarButton
              onClick={() => editor && (editor.chain().focus() as any).insertNote("endnote").run()}
              disabled={readOnly}
              title={`Insert Endnote (${kbd("Ctrl+Alt+D")})`}
            >
              <span className="text-[11px] font-bold text-amber-400 leading-none">en<sup>i</sup></span>
            </ToolbarButton>
            <ToolbarButton
              onClick={() => setShowNoteSettings(true)}
              disabled={readOnly}
              title="Footnote and Endnote settings (number format, start at, numbering)"
            >
              <span className="text-[11px] font-bold text-slate-300 leading-none">1&#8596;i</span>
            </ToolbarButton>
            <ToolbarButton
              active={showNotesPanel}
              onClick={() => setShowNotesPanel((v) => !v)}
              title="Footnotes and endnotes list (locate, go to reference, delete)"
            >
              <span className="text-[10px] font-bold text-slate-300 leading-none">Notes</span>
            </ToolbarButton>
            <ToolbarButton
              active={pageViewOn}
              onClick={() => {
                const next = !pageViewOn;
                setPageViewOn(next);
                (editor?.commands as any)?.togglePageView?.(next);
              }}
              title="Page view: footnotes at the bottom of each page, endnotes after the text (off: notes listed after the text)"
            >
              <span className="text-[10px] font-bold text-slate-300 leading-none">Pages</span>
            </ToolbarButton>
            <NoteSettingsDialog editor={editor} open={showNoteSettings} onClose={() => setShowNoteSettings(false)} />
            <NotesPanel
              editor={editor}
              open={showNotesPanel}
              onClose={() => setShowNotesPanel(false)}
              onOpenSettings={() => setShowNoteSettings(true)}
              readOnly={readOnly}
            />

            {/* Insert Symbol / Special Space picker */}
            <div ref={specialCharAnchorRef} data-special-char-toggle>
              <ToolbarButton
                active={showSpecialChars}
                onClick={() => setShowSpecialChars((v) => !v)}
                title={`Insert Symbol / Special Space (${kbd("Ctrl+Alt+S")})`}
              >
                <Omega className="w-4 h-4 text-amber-500" />
              </ToolbarButton>
              <SpecialCharPicker
                editor={editor}
                open={showSpecialChars}
                onClose={closeSpecialChars}
                anchorRef={specialCharAnchorRef}
              />
            </div>

            {/* Keyboard Shortcuts Reference */}
            <ToolbarButton
              onClick={() => setShowShortcuts(true)}
              title="Keyboard Shortcuts"
            >
              <Keyboard className="w-4 h-4" />
            </ToolbarButton>

            <ToolbarDivider />

            {/* Review-mode (compare with original) Toggle */}
            <button
              onClick={handleToggleReviewMode}
              className={`p-1.5 rounded-md transition-all duration-150 border shrink-0 ${reviewMode
                ? "bg-sky-950/40 text-sky-300 border-sky-800/80 shadow-sm"
                : "bg-slate-900 text-slate-400 border-slate-800 hover:bg-slate-800 hover:text-slate-200"
                }`}
              title={
                reviewMode
                  ? "Reviewing changes vs. original — click to return to current view"
                  : "Show changes vs. original (review mode)"
              }
              aria-pressed={reviewMode}
            >
              {reviewMode ? <Eye className="w-4 h-4" /> : <EyeOff className="w-4 h-4" />}
            </button>

            {/* Track Changes Toggle */}
            <button
              onClick={handleToggleTrackChanges}
              disabled={reviewMode}
              className={`px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all duration-150 border shrink-0 ${tcEnabled
                ? "bg-emerald-950/40 text-emerald-400 border-emerald-800/80 shadow-sm"
                : "bg-slate-900 text-slate-400 border-slate-800 hover:bg-slate-800 hover:text-slate-200"
                } ${reviewMode ? "opacity-40 cursor-not-allowed" : ""}`}
              title={reviewMode ? "Track Changes is disabled in review mode" : "Toggle Track Changes"}
            >
              TC {tcEnabled ? "ON" : "OFF"}
            </button>

            {/* Accept/Reject All Buttons (when TC is ON) */}
            {tcEnabled && (
              <div className="flex items-center gap-1 bg-[#0c1b30] border border-emerald-900/60 rounded-md p-0.5 shrink-0" title="Bulk Resolve Changes">
                <button
                  onClick={() => {
                    editor?.commands.acceptAllChanges();
                  }}
                  className="p-1 hover:bg-slate-800 text-[10px] font-bold text-emerald-400 rounded flex items-center gap-0.5 cursor-pointer border-none bg-transparent"
                  title="Accept All Changes"
                >
                  <Check className="w-3 h-3" /> All
                </button>
                <div className="w-px h-3 bg-emerald-900/40" />
                <button
                  onClick={() => {
                    editor?.commands.rejectAllChanges();
                  }}
                  className="p-1 hover:bg-slate-800 text-[10px] font-bold text-rose-400 rounded flex items-center gap-0.5 cursor-pointer border-none bg-transparent"
                  title="Reject All Changes"
                >
                  <X className="w-3.5 h-3.5" /> All
                </button>
              </div>
            )}

            {/* Track Changes navigation (Word-style Previous / Next).
                Always visible when the document carries ANY tracked
                changes — INDEPENDENT of the TC toggle state — so a
                reviewer can walk through legacy changes restored from
                a saved DOCX even with TC OFF. Hidden entirely when the
                doc is clean to keep the toolbar quiet. */}
            {trackedChanges.length > 0 && (
              <div
                className="flex items-center gap-0.5 bg-slate-900 border border-amber-900/50 rounded-md p-0.5 shrink-0"
                title={`${trackedChanges.length} tracked change${
                  trackedChanges.length === 1 ? "" : "s"
                } in this document — click ↑ / ↓ to walk through them`}
                data-testid="tc-nav"
              >
                {/* Left identifier — makes it unmistakable that this
                    group navigates Track Changes (vs. being a generic
                    scroll / page control). A history icon + "Changes"
                    label mirrors how Word labels its Review ribbon's
                    Previous / Next change buttons. */}
                <span
                  className="flex items-center gap-1 pl-1.5 pr-1 text-[10px] font-bold uppercase tracking-wider text-amber-400 select-none border-r border-amber-900/50"
                  aria-hidden="true"
                >
                  <HistoryIcon className="w-3.5 h-3.5" />
                  Changes
                </span>
                <button
                  type="button"
                  onClick={goToPrevChange}
                  disabled={prevDisabled}
                  className={`p-1 rounded text-[10px] font-bold flex items-center gap-0.5 border-none bg-transparent transition-colors ${
                    prevDisabled
                      ? "text-slate-600 cursor-not-allowed"
                      : "text-amber-300 hover:bg-slate-800 hover:text-amber-100 cursor-pointer"
                  }`}
                  title="Previous Change"
                  aria-label="Previous tracked change"
                  data-testid="tc-nav-prev"
                >
                  <ChevronUp className="w-3.5 h-3.5" />
                </button>
                <span
                  className="px-1.5 text-[10px] font-mono font-semibold text-slate-300 select-none min-w-[4.5rem] text-center"
                  data-testid="tc-nav-counter"
                >
                  {displayedIdx >= 0
                    ? `${displayedIdx + 1} of ${trackedChanges.length}`
                    : `— of ${trackedChanges.length}`}
                </span>
                <button
                  type="button"
                  onClick={goToNextChange}
                  disabled={nextDisabled}
                  className={`p-1 rounded text-[10px] font-bold flex items-center gap-0.5 border-none bg-transparent transition-colors ${
                    nextDisabled
                      ? "text-slate-600 cursor-not-allowed"
                      : "text-amber-300 hover:bg-slate-800 hover:text-amber-100 cursor-pointer"
                  }`}
                  title="Next Change"
                  aria-label="Next tracked change"
                  data-testid="tc-nav-next"
                >
                  <ChevronDown className="w-3.5 h-3.5" />
                </button>
              </div>
            )}

            <ToolbarDivider />

            {/* Clear Formatting */}
            <ToolbarButton
              onClick={() => editor?.chain().focus().clearNodes().unsetAllMarks().run()}
              title="Clear All Formatting"
            >
              <Maximize2 className="w-4 h-4" />
            </ToolbarButton>

            <ToolbarDivider />

            {/* Top Toolbar Save Button */}
            <button
              type="button"
              onClick={handleSave}
              disabled={isSaving}
              title={`Save edits to DOCX (${kbd("Ctrl+S")})`}
              className={`px-3 py-1 text-xs font-bold rounded-md transition-all duration-150 shrink-0 inline-flex items-center gap-1.5 cursor-pointer shadow-sm ${isSaving
                ? "bg-blue-900/60 text-blue-300 border border-blue-700/50 opacity-75 cursor-not-allowed"
                : isDirty
                  ? "bg-amber-600 hover:bg-amber-500 text-white border border-amber-500 shadow-amber-900/30"
                  : "bg-blue-600 hover:bg-blue-500 text-white border border-blue-500 shadow-blue-900/30"
                }`}
            >
              <Save className={`w-3.5 h-3.5 ${isSaving ? "animate-spin" : ""}`} />
              <span>{isSaving ? "Saving..." : isDirty ? "Save *" : "Save"}</span>
            </button>

            {toolbarExtras && (
              <div className="ml-auto flex items-center gap-1.5 shrink-0 pl-2">
                {toolbarExtras}
              </div>
            )}
          </div>
        )}

        {/* Find & Replace bar used to live here as a full-width panel
            beneath the toolbar. It now renders as a left-docked
            Navigation pane next to the document — see the
            ``showFindReplace`` block inside the Document Area below. */}

        {/* â”€â”€ Link Dialog â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
        {showLinkDialog && (
          <div className="bg-slate-900 border-b border-slate-700 px-4 py-2 flex items-center gap-3">
            <LinkIcon className="w-4 h-4 text-blue-400 shrink-0" />
            <input
              autoFocus
              type="url"
              value={linkUrl}
              onChange={(e) => setLinkUrl(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") handleInsertLink(); if (e.key === "Escape") setShowLinkDialog(false); }}
              placeholder="https://..."
              className="flex-1 px-2.5 py-1 bg-slate-800 border border-slate-600 rounded-md text-xs text-slate-200 focus:outline-none focus:border-blue-500"
            />
            <button onClick={handleInsertLink} className="px-3 py-1 bg-blue-600 text-white text-[10px] font-bold rounded-md hover:bg-blue-700 transition-colors shrink-0">
              Insert Link
            </button>
            <button onClick={() => setShowLinkDialog(false)} className="p-1 text-slate-400 hover:text-slate-200 transition-colors">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* ── Keyboard Shortcuts Dialog ──────────────────────────────────────── */}
        {showShortcuts && (() => {
          const q = shortcutQuery.trim().toLowerCase();
          const filtered = SHORTCUT_GROUPS
            .map((g) => ({
              ...g,
              items: q
                ? g.items.filter(
                  (it) =>
                    it.label.toLowerCase().includes(q) ||
                    it.combo.toLowerCase().includes(q),
                )
                : g.items,
            }))
            .filter((g) => g.items.length > 0);
          const totalCount = SHORTCUT_GROUPS.reduce((s, g) => s + g.items.length, 0);
          const close = () => { setShowShortcuts(false); setShortcutQuery(""); };
          return (
            <div
              className="fixed inset-0 z-[80] flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-md animate-in fade-in duration-150"
              onClick={close}
              onKeyDown={(e) => { if (e.key === "Escape") close(); }}
              role="dialog"
              aria-modal="true"
              aria-label="Keyboard shortcuts"
            >
              <div
                className="relative w-[780px] max-w-full max-h-[88vh] flex flex-col bg-white rounded-2xl shadow-[0_30px_80px_-20px_rgba(15,23,42,0.45)] border border-slate-200/80 overflow-hidden animate-in fade-in zoom-in-95 duration-200"
                onClick={(e) => e.stopPropagation()}
              >
                {/* Header */}
                <div className="relative px-6 pt-5 pb-4 bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900 text-white">
                  <div className="absolute inset-0 opacity-[0.07] pointer-events-none"
                    style={{ backgroundImage: "radial-gradient(circle at 1px 1px, white 1px, transparent 0)", backgroundSize: "16px 16px" }} />
                  <div className="relative flex items-start justify-between gap-4">
                    <div className="flex items-center gap-3">
                      <div className="w-10 h-10 rounded-xl bg-white/10 border border-white/15 flex items-center justify-center backdrop-blur-sm">
                        <Keyboard className="w-5 h-5 text-amber-300" />
                      </div>
                      <div>
                        <h2 className="text-base font-bold tracking-tight">Keyboard Shortcuts</h2>
                        <p className="text-[11px] text-slate-300/90 mt-0.5">
                          {totalCount} shortcuts · works while the editor is focused
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {/* OS toggle — lets Mac users preview the Windows
                          combos (and vice versa) directly in the dialog.
                          Defaults to the detected platform. */}
                      <div
                        role="tablist"
                        aria-label="Shortcut platform"
                        className="inline-flex p-0.5 rounded-lg border border-white/15 bg-white/5 backdrop-blur-sm"
                        data-testid="shortcuts-os-toggle"
                      >
                        <button
                          type="button"
                          role="tab"
                          aria-selected={shortcutsOs === "mac"}
                          onClick={() => setShortcutsOs("mac")}
                          data-testid="shortcuts-os-mac"
                          className={`px-2.5 py-1 rounded-md text-[11px] font-semibold transition-colors ${
                            shortcutsOs === "mac"
                              ? "bg-white text-slate-900 shadow-sm"
                              : "text-slate-300 hover:text-white"
                          }`}
                        >
                          macOS
                        </button>
                        <button
                          type="button"
                          role="tab"
                          aria-selected={shortcutsOs === "win"}
                          onClick={() => setShortcutsOs("win")}
                          data-testid="shortcuts-os-win"
                          className={`px-2.5 py-1 rounded-md text-[11px] font-semibold transition-colors ${
                            shortcutsOs === "win"
                              ? "bg-white text-slate-900 shadow-sm"
                              : "text-slate-300 hover:text-white"
                          }`}
                        >
                          Windows
                        </button>
                      </div>
                      <button
                        onClick={close}
                        className="w-8 h-8 rounded-lg flex items-center justify-center text-slate-300 hover:text-white hover:bg-white/10 transition-colors"
                        aria-label="Close"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    </div>
                  </div>

                  {/* Search */}
                  <div className="relative mt-4">
                    <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                    <input
                      autoFocus
                      type="text"
                      value={shortcutQuery}
                      onChange={(e) => setShortcutQuery(e.target.value)}
                      placeholder="Search shortcuts…"
                      className="w-full pl-9 pr-9 py-2 text-xs bg-white/95 text-slate-800 rounded-lg border border-white/20 focus:outline-none focus:ring-2 focus:ring-amber-400/60 placeholder-slate-400 shadow-inner"
                    />
                    {shortcutQuery && (
                      <button
                        onClick={() => setShortcutQuery("")}
                        className="absolute right-2 top-1/2 -translate-y-1/2 p-0.5 text-slate-400 hover:text-slate-700 rounded"
                        aria-label="Clear search"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                {/* Body */}
                <div className="flex-1 overflow-y-auto p-6 bg-slate-50/50">
                  {filtered.length === 0 ? (
                    <div className="text-center py-12 text-slate-400 text-xs">
                      No shortcuts match <span className="font-semibold text-slate-600">"{shortcutQuery}"</span>.
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {filtered.map((group) => {
                        const Icon = group.accent.icon;
                        return (
                          <section
                            key={group.title}
                            className={`bg-white border border-slate-200/70 rounded-xl p-4 shadow-sm hover:shadow-md transition-shadow ring-1 ring-transparent ${group.accent.ring}`}
                          >
                            <header className="flex items-center gap-2.5 mb-3 pb-2 border-b border-slate-100">
                              <div className={`w-7 h-7 rounded-lg border flex items-center justify-center ${group.accent.iconWrap}`}>
                                <Icon className={`w-3.5 h-3.5 ${group.accent.iconColor}`} />
                              </div>
                              <h3 className="text-[12px] font-bold text-slate-800 tracking-tight">
                                {group.title}
                              </h3>
                              <span className="ml-auto text-[10px] font-semibold text-slate-400 bg-slate-100 px-1.5 py-0.5 rounded-full">
                                {group.items.length}
                              </span>
                            </header>
                            <ul className="space-y-1">
                              {group.items.map((item) => {
                                const isMacView = shortcutsOs === "mac";
                                const parts = splitComboFor(item.combo, isMacView);
                                return (
                                  <li
                                    key={item.label}
                                    className="group flex items-center justify-between gap-3 px-2 py-1.5 rounded-md hover:bg-slate-50 transition-colors"
                                  >
                                    <span className="text-[12px] text-slate-700 group-hover:text-slate-900 truncate">
                                      {item.label}
                                    </span>
                                    <span className="inline-flex items-center gap-1 shrink-0">
                                      {parts.map((p, i) => (
                                        <span key={i} className="inline-flex items-center gap-1">
                                          {i > 0 && !isMacView && (
                                            <span className="text-[10px] text-slate-400 font-medium">+</span>
                                          )}
                                          <kbd className="inline-flex items-center justify-center min-w-[22px] h-[22px] px-1.5 bg-gradient-to-b from-white to-slate-50 border border-slate-300 rounded-md text-[10.5px] font-mono font-semibold text-slate-700 shadow-[0_1px_0_rgba(15,23,42,0.08),inset_0_-1px_0_rgba(15,23,42,0.04)]">
                                            {p}
                                          </kbd>
                                        </span>
                                      ))}
                                    </span>
                                  </li>
                                );
                              })}
                            </ul>
                          </section>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Footer */}
                <div className="px-6 py-3 border-t border-slate-200 bg-white flex items-center justify-between text-[11px] text-slate-500">
                  <div className="flex items-center gap-1.5">
                    <span>Press</span>
                    <kbd className="inline-flex items-center justify-center px-1.5 h-[20px] bg-slate-100 border border-slate-300 rounded text-[10px] font-mono font-semibold text-slate-700">Esc</kbd>
                    <span>to close</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-slate-400" data-testid="shortcuts-os-label">
                    <span>{shortcutsOs === "mac" ? "macOS" : "Windows / Linux"} bindings</span>
                  </div>
                </div>
              </div>
            </div>
          );
        })()}

        {/* â”€â”€ Document Area â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
        {/* Non-scrolling flex row that owns the Find popover anchor —
            ``position: relative`` here, ``overflow-hidden`` on parent.
            The popover is a SIBLING of the inner scrolling column, so
            its ``absolute top-3 right-4`` coordinates stay pinned to
            the top-right of the editor area while the document
            scrolls. Previously the popover lived INSIDE the scroller
            and scrolled off-screen with the document. */}
        <div className="flex-1 flex overflow-hidden min-h-0 relative">
          {leftSidebarSlot}

            {/* Find in Document — a Word-style floating popover
                anchored near the top-right of the document canvas.
                Opens on Ctrl/Cmd+F, closes on Escape, and reuses the
                existing SearchReplace Tiptap extension verbatim (same
                regex / case / whole-word toggles, same highlight
                decorations, same scroll-to-match behaviour). The
                popover floats over the document rather than reflowing
                it, matching Word's compact "Find" card. It lives as a
                SIBLING of the inner scrolling column (rather than a
                child) so its ``absolute top-3 right-4`` coordinates
                are relative to the non-scrolling flex-row parent and
                the popover STAYS PINNED to the top-right of the
                editor area while the document scrolls beneath it. All
                power features (match case / whole word / regex /
                replace / save as rule) stay reachable via the ⋯ More
                options reveal so no existing functionality is lost. */}
            {showFindReplace && (
              <div
                data-search-panel
                ref={findPanelRef}
                className={`absolute z-30 w-[22rem] max-w-[calc(100%-2rem)] bg-white rounded-md shadow-2xl ring-1 ring-slate-200 text-slate-800 ${findPanelPos ? "" : "top-3 right-4"}`}
                style={{
                  boxShadow: "0 10px 30px rgba(15, 23, 42, 0.22), 0 2px 6px rgba(15, 23, 42, 0.12)",
                  ...(findPanelPos ? { left: `${findPanelPos.x}px`, top: `${findPanelPos.y}px` } : null),
                }}
                onKeyDown={(e) => {
                  if (e.key === "Escape") {
                    e.preventDefault();
                    setShowFindReplace(false);
                    setFindTerm("");
                    editor?.commands.setSearchTerm("");
                    editor?.commands.focus();
                  }
                }}
              >
                {/* Title bar — "Find in Document" with close affordance.
                    Doubles as the drag handle: mouse/touch down on empty
                    header area starts a drag; interactive controls inside
                    the bar (close button) short-circuit the handler so
                    they keep their normal click behaviour. */}
                <div
                  className="flex items-center justify-between px-3 h-9 border-b border-slate-200 bg-slate-50 rounded-t-md cursor-move select-none"
                  onMouseDown={handleFindDragStart}
                  onTouchStart={handleFindDragStart}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="inline-block w-2.5 h-2.5 rounded-full bg-rose-500" aria-hidden="true" />
                    <span className="text-sm font-semibold text-slate-700 truncate">Find in Document</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setShowFindReplace(false);
                      setFindTerm("");
                      editor?.commands.setSearchTerm("");
                      editor?.commands.focus();
                    }}
                    title="Close (Esc)"
                    aria-label="Close search popover"
                    className="p-1 rounded text-slate-500 hover:text-slate-800 hover:bg-slate-200/70 transition-colors cursor-pointer border-none bg-transparent"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>

                {/* Body — search input + chevrons + more-options toggle. */}
                <div className="px-3 py-2.5 flex flex-col gap-1.5">
                  <div className="flex items-center gap-1">
                    <div className="relative flex-1">
                      <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
                      <input
                        ref={searchInputRef}
                        type="text"
                        value={findTerm}
                        onChange={(e) => {
                          const val = e.target.value;
                          setFindTerm(val);
                          editor?.commands.setSearchTerm(val);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            // Enter follows the direction toggle: forward
                            // → findNext, backward → findPrev. Shift always
                            // flips, matching Word's Shift+F3 convention,
                            // so users can still step the other way without
                            // reaching for the direction chip.
                            const forward =
                              searchDirection === "backward" ? e.shiftKey : !e.shiftKey;
                            if (forward) editor?.commands.findNext();
                            else editor?.commands.findPrev();
                          }
                        }}
                        placeholder={regexMode ? "\\b(ICU|ER)\\b" : "Search (type ^# for digits)"}
                        aria-label="Find in document"
                        className={`w-full pl-8 pr-2 py-1.5 bg-white border rounded-md text-sm text-slate-800 focus:outline-none focus:ring-2 ${
                          searchError
                            ? "border-rose-400 focus:border-rose-500 focus:ring-rose-200"
                            : regexMode
                              ? "border-emerald-400 focus:border-emerald-500 focus:ring-emerald-200 font-mono"
                              : "border-slate-300 focus:border-blue-500 focus:ring-blue-200"
                        }`}
                      />
                    </div>
                    <button
                      type="button"
                      onClick={() => editor?.commands.findPrev()}
                      disabled={searchMatchCount === 0}
                      title="Previous match (Shift+Enter)"
                      aria-label="Previous match"
                      className="p-1 rounded text-slate-500 hover:text-slate-900 hover:bg-slate-100 disabled:opacity-40 disabled:hover:bg-transparent disabled:cursor-not-allowed cursor-pointer border-none bg-transparent"
                    >
                      <ChevronUp className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => editor?.commands.findNext()}
                      disabled={searchMatchCount === 0}
                      title="Next match (Enter)"
                      aria-label="Next match"
                      className="p-1 rounded text-slate-500 hover:text-slate-900 hover:bg-slate-100 disabled:opacity-40 disabled:hover:bg-transparent disabled:cursor-not-allowed cursor-pointer border-none bg-transparent"
                    >
                      <ChevronDown className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setShowFindOptions(v => !v)}
                      title="More options"
                      aria-label="More options"
                      aria-expanded={showFindOptions}
                      className={`p-1 rounded text-slate-500 hover:text-slate-900 hover:bg-slate-100 cursor-pointer border-none bg-transparent ${showFindOptions ? "text-blue-600" : ""}`}
                    >
                      <MoreHorizontal className="w-4 h-4" />
                    </button>
                  </div>

                  {/* Match count / status line — mirrors Word's helper text.
                      Also shows the "N of M" count when the user has no
                      text term but IS filtering by format (navigates
                      formatted runs directly). */}
                  <div className="text-[11px] text-slate-500 px-0.5 min-h-[14px]">
                    {searchError
                      ? <span className="text-slate-400">Type to search the document</span>
                      : (findTerm || (formatBold || formatItalic || formatSuperscript || formatSubscript))
                        ? (searchMatchCount > 0
                            ? <span><span className="font-mono text-slate-700">{currentSearchMatch}</span> of <span className="font-mono text-slate-700">{searchMatchCount}</span> {searchMatchCount === 1 ? "match" : "matches"}</span>
                            : <span className="text-slate-500">No matches found</span>)
                        : <span className="text-slate-400">Type to search the document</span>}
                  </div>

                  {searchError && (
                    <div className="text-[11px] text-rose-600 font-mono px-0.5">
                      {searchError}
                    </div>
                  )}

                  {/* More options — expanded via the ⋯ button. Keeps every
                      power feature from the old top-bar panel reachable
                      without cluttering the default compact view. */}
                  {showFindOptions && (
                    <div className="mt-1 pt-2 border-t border-slate-200 flex flex-col gap-2">
                      <div className="flex items-center gap-1 flex-wrap">
                        <button
                          type="button"
                          onClick={() => editor?.commands.setCaseSensitive(!caseSensitive)}
                          title="Match case"
                          aria-pressed={caseSensitive}
                          className={`px-2 py-0.5 text-[11px] font-semibold rounded border transition-colors cursor-pointer ${
                            caseSensitive
                              ? "bg-blue-600 text-white border-blue-500"
                              : "bg-white text-slate-700 border-slate-300 hover:bg-slate-100"
                          }`}
                        >
                          Aa
                        </button>
                        <button
                          type="button"
                          onClick={() => editor?.commands.setWholeWord(!wholeWord)}
                          title="Match whole words only"
                          aria-pressed={wholeWord}
                          className={`px-2 py-0.5 text-[11px] font-semibold rounded border transition-colors cursor-pointer ${
                            wholeWord
                              ? "bg-blue-600 text-white border-blue-500"
                              : "bg-white text-slate-700 border-slate-300 hover:bg-slate-100"
                          }`}
                        >
                          Whole word
                        </button>
                        <button
                          type="button"
                          onClick={() => editor?.commands.setRegexMode(!regexMode)}
                          title="Regex mode"
                          aria-pressed={regexMode}
                          className={`px-2 py-0.5 text-[11px] font-semibold rounded border transition-colors cursor-pointer font-mono ${
                            regexMode
                              ? "bg-emerald-600 text-white border-emerald-500"
                              : "bg-white text-slate-700 border-slate-300 hover:bg-slate-100"
                          }`}
                        >
                          .*
                        </button>
                      </div>

                      {/* Formatting filter — Word-style "Find > Format >
                          Font" toggles. Each chip ANDs with the text
                          term and the other chips, so ``Bold`` + ``Italic``
                          only matches text that carries both marks. With
                          an empty search box the toggles navigate every
                          formatted run directly. Reads the canonical
                          ProseMirror marks, not the rendered tags, so the
                          match is independent of ``<strong>`` vs ``<b>``. */}
                      <div className="flex items-center gap-2 text-[11px] text-slate-500">
                        <span className="min-w-[48px] shrink-0">Format</span>
                        <div className="flex flex-wrap gap-1">
                          <button
                            type="button"
                            onClick={() => toggleFormatFilter("bold")}
                            title="Only match bold text"
                            aria-label="Filter: bold"
                            aria-pressed={formatBold}
                            className={`px-2 py-0.5 text-[11px] font-bold rounded border transition-colors cursor-pointer ${
                              formatBold
                                ? "bg-blue-600 text-white border-blue-500"
                                : "bg-white text-slate-700 border-slate-300 hover:bg-slate-100"
                            }`}
                          >
                            B
                          </button>
                          <button
                            type="button"
                            onClick={() => toggleFormatFilter("italic")}
                            title="Only match italic text"
                            aria-label="Filter: italic"
                            aria-pressed={formatItalic}
                            className={`px-2 py-0.5 text-[11px] italic font-semibold rounded border transition-colors cursor-pointer ${
                              formatItalic
                                ? "bg-blue-600 text-white border-blue-500"
                                : "bg-white text-slate-700 border-slate-300 hover:bg-slate-100"
                            }`}
                          >
                            I
                          </button>
                          <button
                            type="button"
                            onClick={() => toggleFormatFilter("superscript")}
                            title="Only match superscript text"
                            aria-label="Filter: superscript"
                            aria-pressed={formatSuperscript}
                            className={`px-2 py-0.5 text-[11px] font-semibold rounded border transition-colors cursor-pointer ${
                              formatSuperscript
                                ? "bg-blue-600 text-white border-blue-500"
                                : "bg-white text-slate-700 border-slate-300 hover:bg-slate-100"
                            }`}
                          >
                            x<sup>2</sup>
                          </button>
                          <button
                            type="button"
                            onClick={() => toggleFormatFilter("subscript")}
                            title="Only match subscript text"
                            aria-label="Filter: subscript"
                            aria-pressed={formatSubscript}
                            className={`px-2 py-0.5 text-[11px] font-semibold rounded border transition-colors cursor-pointer ${
                              formatSubscript
                                ? "bg-blue-600 text-white border-blue-500"
                                : "bg-white text-slate-700 border-slate-300 hover:bg-slate-100"
                            }`}
                          >
                            x<sub>2</sub>
                          </button>
                          {(formatBold || formatItalic || formatSuperscript || formatSubscript) && (
                            <button
                              type="button"
                              onClick={() => editor?.commands.setFormatFilter(null)}
                              title="Clear formatting filter"
                              aria-label="Clear format filter"
                              className="px-2 py-0.5 text-[11px] font-semibold rounded border border-slate-300 bg-white text-slate-500 hover:bg-slate-100 transition-colors cursor-pointer"
                            >
                              Clear
                            </button>
                          )}
                        </div>
                      </div>

                      {/* Scope + direction — paired label/chips rows so
                          the panel stays compact and scannable. */}
                      <div className="flex items-center gap-2 text-[11px] text-slate-500">
                        <span className="min-w-[48px] shrink-0">Scope</span>
                        <div className="inline-flex rounded border border-slate-300 overflow-hidden">
                          <button
                            type="button"
                            onClick={() => editor?.commands.setSearchScope("document")}
                            aria-pressed={searchScope === "document"}
                            title="Search the entire chapter in the editor"
                            className={`px-2 py-0.5 text-[11px] font-semibold transition-colors cursor-pointer border-none ${
                              searchScope === "document"
                                ? "bg-blue-600 text-white"
                                : "bg-white text-slate-700 hover:bg-slate-100"
                            }`}
                          >
                            Document
                          </button>
                          <button
                            type="button"
                            onClick={() => editor?.commands.setSearchScope("selection")}
                            aria-pressed={searchScope === "selection"}
                            title="Search only inside the current selection (select text first)"
                            className={`px-2 py-0.5 text-[11px] font-semibold transition-colors cursor-pointer border-l border-slate-300 ${
                              searchScope === "selection"
                                ? "bg-blue-600 text-white border-blue-500"
                                : "bg-white text-slate-700 hover:bg-slate-100"
                            }`}
                          >
                            In Selection
                          </button>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 text-[11px] text-slate-500">
                        <span className="min-w-[48px] shrink-0">Direction</span>
                        <div className="inline-flex rounded border border-slate-300 overflow-hidden">
                          <button
                            type="button"
                            onClick={() => editor?.commands.setSearchDirection("forward")}
                            aria-pressed={searchDirection === "forward"}
                            aria-label="Search forward"
                            title="Enter goes forward (top → bottom)"
                            className={`px-2 py-0.5 flex items-center gap-1 text-[11px] font-semibold transition-colors cursor-pointer border-none ${
                              searchDirection === "forward"
                                ? "bg-blue-600 text-white"
                                : "bg-white text-slate-700 hover:bg-slate-100"
                            }`}
                          >
                            <ChevronDown className="w-3 h-3" /> Forward
                          </button>
                          <button
                            type="button"
                            onClick={() => editor?.commands.setSearchDirection("backward")}
                            aria-pressed={searchDirection === "backward"}
                            aria-label="Search backward"
                            title="Enter goes backward (bottom → top)"
                            className={`px-2 py-0.5 flex items-center gap-1 text-[11px] font-semibold transition-colors cursor-pointer border-l border-slate-300 ${
                              searchDirection === "backward"
                                ? "bg-blue-600 text-white border-blue-500"
                                : "bg-white text-slate-700 hover:bg-slate-100"
                            }`}
                          >
                            <ChevronUp className="w-3 h-3" /> Backward
                          </button>
                        </div>
                      </div>

                      {/* Quick-pattern chips. Each click fills the search
                          box with a preset regex (or runs an empty-paragraph
                          scan) — helps editors who know what structural
                          issue they want to find but don't want to type the
                          regex each time. */}
                      <div className="flex items-start gap-2 text-[11px] text-slate-500">
                        <span className="min-w-[48px] shrink-0 pt-0.5">Patterns</span>
                        <div className="flex flex-wrap gap-1">
                          {[
                            { key: "multiple-spaces", label: "Multiple spaces" },
                            { key: "repeated-words", label: "Repeated words" },
                            { key: "tab-characters", label: "Tabs" },
                            { key: "empty-paragraphs", label: "Empty ¶" },
                            { key: "repeated-punctuation", label: "Repeated punct." },
                          ].map((p) => (
                            <button
                              key={p.key}
                              type="button"
                              onClick={() => {
                                editor?.commands.applySearchPattern(p.key as any);
                                // Keep the input in sync so users can see
                                // (and refine) the regex that the preset
                                // populated. Empty-paragraph mode leaves
                                // the input blank — that's intentional
                                // since it isn't a text pattern.
                                const nextTerm =
                                  (editor?.storage as any)?.searchReplace?.searchTerm ?? "";
                                setFindTerm(nextTerm);
                              }}
                              title={`Insert the ${p.label.toLowerCase()} preset`}
                              className="px-1.5 py-0.5 text-[10.5px] font-medium rounded border border-slate-300 bg-white text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer"
                            >
                              {p.label}
                            </button>
                          ))}
                        </div>
                      </div>

                      <div className="flex items-center gap-1">
                        <input
                          type="text"
                          value={replaceTerm}
                          onChange={(e) => setReplaceTerm(e.target.value)}
                          placeholder={regexMode ? "$1 (backrefs)" : "Replace with"}
                          aria-label="Replace with"
                          className={`flex-1 px-2 py-1 bg-white border border-slate-300 rounded text-sm text-slate-800 focus:outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200 ${regexMode ? "font-mono" : ""}`}
                        />
                        <button
                          type="button"
                          onClick={() => editor?.commands.replaceCurrent(replaceTerm)}
                          disabled={searchMatchCount === 0}
                          className="px-2 py-1 bg-slate-100 text-slate-800 text-[11px] font-semibold rounded border border-slate-300 hover:bg-slate-200 disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
                        >
                          Replace
                        </button>
                        <button
                          type="button"
                          onClick={() => editor?.commands.replaceAll(replaceTerm)}
                          disabled={searchMatchCount === 0}
                          className="px-2 py-1 bg-blue-600 text-white text-[11px] font-semibold rounded border border-blue-500 hover:bg-blue-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
                        >
                          All
                        </button>
                      </div>
                      {onSaveAsRule && regexMode && (
                        <button
                          type="button"
                          onClick={() => {
                            if (!findTerm || searchError || searchMatchCount === 0) return;
                            const first = searchResults[0] as { from: number; to: number; groups?: string[] } | undefined;
                            let firstMatch: string | null = null;
                            let firstReplacement: string | null = null;
                            if (first && editor) {
                              try {
                                firstMatch = editor.state.doc.textBetween(first.from, first.to, "");
                                if (replaceTerm) {
                                  const groups = first.groups ?? [];
                                  firstReplacement = replaceTerm.replace(/\$(\d{1,2})/g, (_m: string, k: string) => {
                                    const idx = parseInt(k, 10);
                                    return Number.isNaN(idx) || idx < 1 ? "" : (groups[idx - 1] ?? "");
                                  });
                                }
                              } catch { /* ignore */ }
                            }
                            onSaveAsRule({
                              pattern: findTerm,
                              replacement: replaceTerm,
                              caseSensitive,
                              wholeWord,
                              matchCount: searchMatchCount,
                              firstMatch,
                              firstReplacement,
                            });
                          }}
                          disabled={!findTerm || !!searchError || searchMatchCount === 0}
                          title="Save this regex as a reusable rule for the project"
                          className="self-start px-2 py-1 bg-emerald-600 text-white text-[11px] font-semibold rounded border border-emerald-500 hover:bg-emerald-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
                        >
                          Save as rule
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </div>
            )}

          <div className="flex-1 overflow-y-auto bg-gradient-to-tr from-slate-200 to-slate-100 px-6 pt-0 pb-20 flex items-start justify-center overflow-x-auto">
            <div className={sidePanel ? "flex gap-6 max-w-[1400px] justify-start lg:justify-center" : "flex justify-center"}>
              {/* Word-style A4 Document Page — fixed width so it looks like a
                physical sheet on the canvas, regardless of viewport width. */}
              <div
                className="bg-white text-sm transition-shadow duration-300 relative shrink-0"
                style={{
                  fontFamily: "'Times New Roman', Times, serif",
                  lineHeight: "2",
                  width: "8.27in",          // A4 width (210mm)
                  minHeight: "11.69in",     // A4 height (297mm)
                  padding: "1in 1in",       // Word default margins
                  boxShadow: "0 4px 20px rgba(0,0,0,0.08), 0 12px 36px rgba(0,0,0,0.06)",
                  border: "1px solid rgba(203, 213, 225, 0.9)",
                  overflow: "visible",
                  borderRadius: "2px",
                }}
                onClick={(e) => {
                  if (!editor) return;
                  const target = e.target as HTMLElement;
                  const blockEl = target.closest(".ProseMirror > p, .ProseMirror > h1, .ProseMirror > h2, .ProseMirror > h3, .ProseMirror > h4, .ProseMirror > h5, .ProseMirror > h6");
                  if (!blockEl) return;

                  const rect = blockEl.getBoundingClientRect();
                  const offsetLeft = e.clientX - rect.left;

                  if (offsetLeft >= -130 && offsetLeft <= -10) {
                    e.preventDefault();
                    e.stopPropagation();

                    try {
                      const pos = editor.view.posAtDOM(blockEl, 0);
                      const styleLabel = blockEl.getAttribute("data-style-label") || blockEl.tagName;

                      const pageRect = e.currentTarget.getBoundingClientRect();
                      const pageLeft = rect.left - pageRect.left;
                      const pageTop = rect.top - pageRect.top;

                      setActiveGutter({
                        pos,
                        element: blockEl as HTMLElement,
                        styleLabel,
                        clientX: e.clientX,
                        clientY: e.clientY,
                        pageLeft: pageLeft - 105,
                        pageTop: pageTop,
                      });
                    } catch (err) {
                      console.error(err);
                    }
                  }
                }}
              >
                {documentTitle && (
                  <div className="text-center text-sm text-slate-400 mb-8 pb-4 border-b border-slate-100 font-sans tracking-wide">
                    {documentTitle}
                  </div>
                )}
                <EditorContent editor={editor} />
                {/* Right-click "Look up in Merriam-Webster" menu.
                    Lives at the editor root (not inside TipTap) so
                    the lookup never modifies the document, Track
                    Changes, or caret position — it's pure read. */}
                <MerriamWebsterContextMenu editor={editor as any} />

                {/* Gutter Style Selector Popup */}
                {activeGutter && (
                  <>
                    <div
                      className="fixed inset-0 z-40 bg-transparent"
                      onClick={() => setActiveGutter(null)}
                    />
                    <div
                      className="absolute z-50 bg-[#0c1222]/98 border border-slate-700/80 text-slate-200 rounded-lg shadow-2xl p-2.5 w-60 flex flex-col backdrop-blur-md transition-all duration-200"
                      style={{
                        left: `${activeGutter.pageLeft}px`,
                        top: `${activeGutter.pageTop + 24}px`,
                        boxShadow: "0 10px 30px -10px rgba(0,0,0,0.5), 0 1px 3px rgba(255,255,255,0.05)"
                      }}
                    >
                      <div className="px-2 py-1 text-[10px] uppercase tracking-wider font-bold text-slate-400 border-b border-slate-800 mb-1.5 flex items-center justify-between">
                        <span>Change Style</span>
                        <span className="px-1.5 py-0.5 bg-slate-800 text-blue-400 rounded text-[9px] font-mono">
                          {activeGutter.styleLabel}
                        </span>
                      </div>
                      <div className="max-h-60 overflow-y-auto pr-1 flex flex-col gap-0.5 styles-scrollbar">
                        {(styles || [
                          "Normal",
                          "H1",
                          "H2",
                          "H3",
                          "H4",
                          "H5",
                          "H6",
                          "CN",
                          "APX-TXT-FLUSH",
                          "EPI",
                          "ACKTXT",
                          "FootnoteText",
                          "EndnoteText"
                        ]).map((style) => (
                          <button
                            key={style}
                            onClick={() => {
                              applyStyle(style, activeGutter.pos);
                              setActiveGutter(null);
                            }}
                            className={`w-full text-left px-2.5 py-1.5 rounded text-xs transition-colors font-semibold flex items-center justify-between cursor-pointer ${activeGutter.styleLabel === style
                              ? "bg-blue-600 text-white font-bold"
                              : "hover:bg-slate-800 text-slate-300 hover:text-white"
                              }`}
                          >
                            <span>{style}</span>
                            {activeGutter.styleLabel === style && <span className="w-1.5 h-1.5 rounded-full bg-white" />}
                          </button>
                        ))}
                      </div>

                      {/* Inline Add Style input */}
                      <div className="border-t border-slate-800/80 mt-2 pt-2">
                        <input
                          type="text"
                          placeholder="Add new style..."
                          className="w-full px-2 py-1.5 bg-slate-900 border border-slate-700/60 rounded text-xs text-slate-200 focus:outline-none focus:border-blue-500 placeholder-slate-500 font-semibold"
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              handleAddNewStyleFromGutter(e.currentTarget.value, activeGutter.pos);
                            }
                          }}
                        />
                        <p className="text-[9px] text-slate-500 mt-1 px-1 font-medium">Press Enter to create and apply style</p>
                      </div>
                    </div>
                  </>
                )}
                {/* Comments managed via Comments popover in toolbar + click dialog;
                  old margin rail retired (its disclaimer was stale once Phase 2
                  wired comments into DOCX export). */}
              </div>

              {/* Side Panel */}
              {sidePanel && (
                <div
                  className="w-80 flex-shrink-0 min-h-0 sticky top-0 self-start"
                  style={{
                    height: `calc(${height} - 180px)`,
                    maxHeight: `calc(${height} - 180px)`,
                  }}
                >
                  {sidePanel}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* â”€â”€ Save Bar â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
        <div
          className={
            inlineSaveBar
              ? "border-t border-slate-200 bg-white px-4 py-2 flex items-center gap-3 flex-wrap shrink-0"
              : `fixed bottom-0 right-0 z-30 border-t border-slate-200 bg-white/95 backdrop-blur-sm px-6 py-3 flex items-center gap-3 shadow-[0_-2px_12px_rgba(15,23,42,0.08)] ${sidebarCollapsed ? "left-16" : "left-60"
              }`
          }
        >
          {!hideSaveButton && (
            <Button
              variant="primary"
              onClick={handleSave}
              disabled={isSaving}
              leftIcon={isSaving ? undefined : <Save className="w-4 h-4" />}
            >
              {isSaving ? "Saving..." : saveLabel}
            </Button>
          )}

          {exportHref && (
            <a href={exportHref} download className="no-underline">
              <Button variant="secondary" leftIcon={<Download className="w-4 h-4" />}>
                Export
              </Button>
            </a>
          )}

          {/* Dirty-state / saved indicator */}
          <div className="ml-2 flex items-center gap-2">
            {isDirty && !isSaving && (
              <span className="flex items-center gap-1.5 text-xs font-semibold text-amber-600">
                <span className="w-2 h-2 rounded-full bg-amber-500 animate-pulse" />
                Unsaved changes
              </span>
            )}
            {!isDirty && savedAt && !isSaving && (
              <span className="flex items-center gap-1.5 text-xs font-semibold text-emerald-600">
                <span className="w-2 h-2 rounded-full bg-emerald-500" />
                Saved {savedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </span>
            )}
          </div>

          <div className="ml-auto flex items-center gap-4">
            {/* Word / char count */}
            <span className="flex items-center gap-1.5 text-[11px] text-slate-400 font-mono">
              <FileText className="w-3.5 h-3.5" />
              {wordCount.toLocaleString()} words Â· {charCount.toLocaleString()} chars
            </span>

            {tcEnabled && (
              <span className="text-xs font-semibold px-3 py-1 bg-emerald-50 text-emerald-700 rounded-full border border-emerald-200">
                Track Changes ON
              </span>
            )}
          </div>
        </div>

        {/* â”€â”€ Editor CSS â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */}
        <style>{`
        /* ── SDT Block (Word Content Control) ─────────────────────────────── */
        .sdt-block {
          position: relative;
          border: 1.5px solid #4f83cc;
          border-radius: 3px;
          padding: 6px 8px 6px 32px;
          margin: 6px 0;
          background: rgba(79, 131, 204, 0.04);
        }
        .sdt-block::before {
          content: attr(data-alias);
          position: absolute; top: 0; left: 0;
          background: #4f83cc; color: #fff;
          font-size: 8px; font-weight: 700; font-family: monospace;
          padding: 1px 4px; border-radius: 2px 0 2px 0;
          text-transform: uppercase; letter-spacing: 0.5px; line-height: 1.6;
          max-width: 120px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }
        .sdt-block .sdt-block {
          border-color: #7c3aed;
          background: rgba(124, 58, 237, 0.04);
        }
        .sdt-block .sdt-block::before { background: #7c3aed; }

        /* ── Dynamic Group Styles (Content Control Color Coding) ──────────── */
        /* Table / tbl_ Theme (Teal) */
        .sdt-block[data-alias*="Table"], .sdt-block[data-alias*="tbl_"] {
          border-color: #0d9488;
          background: rgba(13, 148, 136, 0.03);
        }
        .sdt-block[data-alias*="Table"]::before, .sdt-block[data-alias*="tbl_"]::before {
          background: #0d9488;
        }
        .sdt-inline[data-alias*="Table"], .sdt-inline[data-alias*="tbl_"] {
          background: rgba(13, 148, 136, 0.08) !important;
          border-top: 1px solid rgba(13, 148, 136, 0.4) !important;
          border-bottom: 1px solid rgba(13, 148, 136, 0.4) !important;
        }
        .sdt-inline[data-alias*="Table"]::before, .sdt-inline[data-alias*="tbl_"]::before {
          background: #0d9488 !important;
        }

        /* Figure / fig_ Theme (Orange) */
        .sdt-block[data-alias*="Figure"], .sdt-block[data-alias*="fig_"] {
          border-color: #ea580c;
          background: rgba(234, 88, 12, 0.03);
        }
        .sdt-block[data-alias*="Figure"]::before, .sdt-block[data-alias*="fig_"]::before {
          background: #ea580c;
        }
        .sdt-inline[data-alias*="Figure"], .sdt-inline[data-alias*="fig_"] {
          background: rgba(234, 88, 12, 0.08) !important;
          border-top: 1px solid rgba(234, 88, 12, 0.4) !important;
          border-bottom: 1px solid rgba(234, 88, 12, 0.4) !important;
        }
        .sdt-inline[data-alias*="Figure"]::before, .sdt-inline[data-alias*="fig_"]::before {
          background: #ea580c !important;
        }

        /* Chapters / Sections / Sequences (Pink/Rose) */
        .sdt-block[data-alias*="Chap"], .sdt-block[data-alias*="Seq"] {
          border-color: #be185d;
          background: rgba(190, 24, 93, 0.03);
        }
        .sdt-block[data-alias*="Chap"]::before, .sdt-block[data-alias*="Seq"]::before {
          background: #be185d;
        }
        .sdt-inline[data-alias*="Chap"], .sdt-inline[data-alias*="Seq"] {
          background: rgba(190, 24, 93, 0.08) !important;
          border-top: 1px solid rgba(190, 24, 93, 0.4) !important;
          border-bottom: 1px solid rgba(190, 24, 93, 0.4) !important;
        }
        .sdt-inline[data-alias*="Chap"]::before, .sdt-inline[data-alias*="Seq"]::before {
          background: #be185d !important;
        }

        /* Bibliography / References / bib_ / cite_ (Indigo/Purple) */
        .sdt-block[data-alias*="Bib"], .sdt-block[data-alias*="Ref"] {
          border-color: #6366f1;
          background: rgba(99, 102, 241, 0.03);
        }
        .sdt-block[data-alias*="Bib"]::before, .sdt-block[data-alias*="Ref"]::before {
          background: #6366f1;
        }
        .sdt-inline[data-alias*="Bib"], .sdt-inline[data-alias*="Ref"] {
          background: rgba(99, 102, 241, 0.08) !important;
          border-top: 1px solid rgba(99, 102, 241, 0.4) !important;
          border-bottom: 1px solid rgba(99, 102, 241, 0.4) !important;
        }
        .sdt-inline[data-alias*="Bib"]::before, .sdt-inline[data-alias*="Ref"]::before {
          background: #6366f1 !important;
        }

        /* ── Word & Pasted Images ─────────────────────────────────────────── */
        .ProseMirror img {
          max-width: 100%;
          height: auto;
          border-radius: 4px;
        }
        .ProseMirror img[data-display="block"] {
          display: block;
          margin: 10px auto;
        }
        .ProseMirror img[data-display="inline"] {
          display: inline-block;
          vertical-align: middle;
          margin: 0 3px;
        }
        .ProseMirror img.ProseMirror-selectednode {
          outline: 2px solid #2563eb;
          outline-offset: 2px;
        }

        /* ── Special spaces (on-screen markers only, never saved) ───────── */
        .ProseMirror .special-space {
          background: rgba(245, 158, 11, 0.22);
          border-radius: 1px;
          box-shadow: inset 0 -1px 0 rgba(217, 119, 6, 0.6);
        }
        .ProseMirror .special-space--nbsp {
          position: relative;
        }
        .ProseMirror .special-space--nbsp::after {
          content: "°";
          position: absolute;
          left: 50%;
          top: -0.35em;
          transform: translateX(-50%);
          font-size: 0.7em;
          line-height: 1;
          color: rgba(217, 119, 6, 0.9);
          pointer-events: none;
        }

        /* ── SDT Inline ───────────────────────────────────────────────────── */
        .sdt-inline {
          background: rgba(79, 131, 204, 0.12);
          border-top: 1px solid rgba(79, 131, 204, 0.35);
          border-bottom: 1px solid rgba(79, 131, 204, 0.35);
          padding: 1px 0;
        }
        /* Alias pill — only on the FIRST span in a consecutive group */
        .sdt-inline[data-alias]::before {
          content: attr(data-alias);
          font-size: 7px; font-weight: 700; font-family: monospace;
          color: #fff; background: #4f83cc;
          padding: 0 3px; border-radius: 2px; margin-right: 3px;
          vertical-align: 1px; text-transform: uppercase; letter-spacing: 0.3px;
        }
        /* Suppress repeat pill — Case 1: sdt-inline spans are direct siblings */
        .sdt-inline + .sdt-inline::before { display: none; }
        /* Suppress repeat pill — Case 2: each sdt-inline is nested inside a run span */
        [data-run] + [data-run] > .sdt-inline::before { display: none; }

        /* ── Dynamic Word Styles (extracted from docx styles.xml) ────────── */
        ${extractedDocxStyles}

        /* ── Character Styles Color & Typographic Treatments ──────────────── */

        /* Formatting character styles from pipeline Step 7 */
        .ProseMirror span.bold { font-weight: bold; }
        .ProseMirror span.italic { font-style: italic; }
        .ProseMirror span.bolditalics { font-weight: bold; font-style: italic; }
        .ProseMirror span.singleunderline { text-decoration: underline; }
        .ProseMirror span.doubleunderline { text-decoration: underline double; }
        .ProseMirror span.superscript { vertical-align: super; font-size: 0.75em; }
        .ProseMirror span.subscript { vertical-align: sub; font-size: 0.75em; }
        .ProseMirror span.allcaps { text-transform: uppercase; }
        .ProseMirror span.smallcaps { font-variant-caps: small-caps; }
        .ProseMirror span.boldsingleunderline { font-weight: bold; text-decoration: underline; }
        .ProseMirror span.bolddoubleunderline { font-weight: bold; text-decoration: underline double; }
        .ProseMirror span.boldsuperscript { font-weight: bold; vertical-align: super; font-size: 0.75em; }
        .ProseMirror span.boldsubscript { font-weight: bold; vertical-align: sub; font-size: 0.75em; }
        .ProseMirror span.boldallcaps { font-weight: bold; text-transform: uppercase; }
        .ProseMirror span.boldsmallcaps { font-weight: bold; font-variant-caps: small-caps; }
        .ProseMirror span.italicsingleunderline { font-style: italic; text-decoration: underline; }
        .ProseMirror span.italicdoubleunderline { font-style: italic; text-decoration: underline double; }
        .ProseMirror span.italicsuperscript { font-style: italic; vertical-align: super; font-size: 0.75em; }
        .ProseMirror span.italicsubscript { font-style: italic; vertical-align: sub; font-size: 0.75em; }
        .ProseMirror span.italicallcaps { font-style: italic; text-transform: uppercase; }
        .ProseMirror span.italicsmallcaps { font-style: italic; font-variant-caps: small-caps; }
        .ProseMirror span.bolditalicsuperscript { font-weight: bold; font-style: italic; vertical-align: super; font-size: 0.75em; }
        .ProseMirror span.bolditalicsubscript { font-weight: bold; font-style: italic; vertical-align: sub; font-size: 0.75em; }
        .ProseMirror span.bolditalicallcaps { font-weight: bold; font-style: italic; text-transform: uppercase; }
        .ProseMirror span.bolditalicsmallcaps { font-weight: bold; font-style: italic; font-variant-caps: small-caps; }
        /* Caption character styles from pipeline Step 8 */
        .ProseMirror span.FigureCitation { background-color: rgba(255, 255, 0, 0.35); }
        .ProseMirror span.TableCitation { background-color: rgba(146, 208, 80, 0.35); }
        .ProseMirror span[class="FIG-NUM"] { background-color: rgba(255, 255, 0, 0.35); }
        .ProseMirror span.TN { background-color: rgba(146, 208, 80, 0.35); }

        /* Default Bibliography Spans */
        span[class^="bib_"], span[class*=" bib_"] {
          background-color: rgba(16, 185, 129, 0.06);
          color: #059669;
          border-bottom: 1px dotted rgba(16, 185, 129, 0.4);
          padding: 1px 0;
        }
        /* Default Citation Spans */
        span[class^="cite_"], span[class*=" cite_"] {
          background-color: rgba(249, 115, 22, 0.06);
          color: #ea580c;
          border-bottom: 1px dotted rgba(249, 115, 22, 0.4);
          padding: 1px 0;
        }
        
        /* Specific Bibliography styles (exact shading from UTP.dotm) */
        .bib_fname {
          font-weight: 700;
          color: #1e293b !important;
          background-color: #ffffcc !important;
        }
        .bib_surname {
          font-weight: 700;
          color: #1e293b !important;
          background-color: #ccff99 !important;
        }
        .bib_year {
          font-weight: 700;
          color: #1e293b !important;
          background-color: #ffccff !important;
        }
        .bib_title {
          color: #1e293b !important;
          background-color: #d99594 !important;
        }
        .bib_journal {
          font-style: italic;
          color: #1e293b !important;
          background-color: #f9decf !important;
        }
        .bib_volume {
          font-weight: 700;
          color: #1e293b !important;
          background-color: #ccecff !important;
        }
        .bib_doi {
          text-decoration: underline;
          color: #1e293b !important;
          background-color: #ccffcc !important;
        }
        .bib_url {
          text-decoration: underline;
          color: #1e293b !important;
          background-color: #ccff66 !important;
        }

        /* Specific Citation styles */
        .cite_bib {
          font-style: italic;
          font-weight: 600;
          color: #7c3aed !important;
          background-color: rgba(139, 92, 246, 0.08) !important;
          border-bottom: 1px dotted rgba(139, 92, 246, 0.4) !important;
        }
        .cite_fig, .cite_tbl {
          font-weight: 700;
          color: #d97706 !important;
          background-color: rgba(245, 158, 11, 0.08) !important;
          border-bottom: 1px dotted rgba(245, 158, 11, 0.4) !important;
        }
        .cite_eq, .cite_app {
          font-style: italic;
          font-weight: 600;
          color: #0891b2 !important;
          background-color: rgba(6, 182, 212, 0.08) !important;
          border-bottom: 1px dotted rgba(6, 182, 212, 0.4) !important;
        }

        .ProseMirror {
          outline: none;
          position: relative;
          word-wrap: break-word;
          white-space: normal;
          color: #0f172a !important;
        }
        .ProseMirror p,
        .ProseMirror div,
        .ProseMirror h1,
        .ProseMirror h2,
        .ProseMirror h3,
        .ProseMirror h4,
        .ProseMirror h5,
        .ProseMirror h6,
        .ProseMirror li,
        .ProseMirror td,
        .ProseMirror th {
          color: #0f172a;
        }
        .ProseMirror p.is-editor-empty:first-child::before {
          color: #adb5bd;
          content: attr(data-placeholder);
          float: left;
          height: 0;
          pointer-events: none;
        }
        /* Track changes — replacement diff rendered INSIDE the editor
           canvas. Font-only: green for insertions, red strikethrough
           for deletions. No background fills (matches the finding-
           card diff styling). Yellow Highlight (mark / .tc-highlight)
           is a separate action and keeps its background. */
        ins, .tc-insert {
          background-color: transparent !important;
          text-decoration: underline !important;
          text-decoration-color: rgb(22, 163, 74) !important;
          color: rgb(21, 128, 61) !important;
        }
        del, .tc-delete {
          background-color: transparent !important;
          text-decoration: line-through !important;
          text-decoration-color: rgb(220, 38, 38) !important;
          color: rgba(127, 29, 29, 0.8) !important;
          /* No per-element padding: when TipTap's Del mark fragments into
             multiple adjacent spans (e.g. a run of Backspace keystrokes),
             padding would add visible gaps between every character and
             render "THE STUDY" as "T H E  S T U D Y". The mark-merge
             logic in TrackChanges.ts collapses same-session runs into a
             single <del>, but this rule has to stay padding-free so any
             genuinely-separate adjacent deletions still read as one
             continuous word. */
        }
        del:hover, .tc-delete:hover {
          background-color: transparent !important;
        }
        /* Moves (Word moveFrom / moveTo) and formatting changes (rPrChange) */
        del[data-move], ins[data-move] {
          text-decoration-style: double !important;
        }
        .tc-format {
          text-decoration: underline dotted rgb(124, 58, 237) !important;
          text-underline-offset: 3px;
        }
        mark, .tc-highlight {
          background-color: #fef08a !important;
          color: #854d0e !important;
          padding: 1px 3px !important;
          border-radius: 2px !important;
        }
        /* ── Review mode (eye toggle) — original vs current diff overlay.
           Same font-only treatment as the track-changes rendering above. */
        .rv-del {
          background-color: transparent;
          color: rgb(153, 27, 27);
          text-decoration: line-through;
          text-decoration-color: rgb(220, 38, 38);
          padding: 1px 3px;
          border-radius: 2px;
        }
        .rv-ins {
          background-color: transparent;
          color: rgb(6, 95, 70);
          padding: 1px 3px;
          border-radius: 2px;
        }
        /* Occurrence highlights */
        .occurrence-highlight {
          padding: 1px 3px !important;
          border-radius: 3px !important;
          cursor: pointer !important;
          transition: all 0.18s ease-in-out !important;
          background-color: rgba(249, 115, 22, 0.22) !important;
          border-bottom: 2px solid rgba(249, 115, 22, 0.85) !important;
          color: inherit !important;
        }

        .occurrence-highlight:hover {
          background-color: rgba(249, 115, 22, 0.38) !important;
        }

        /* --- Active Selection (Vivid Focus Pulsating Highlights) --- */
        @keyframes green-highlight-pulse {
          0% {
            box-shadow: 0 0 0 2px rgba(34, 197, 94, 0.5), 0 0 10px rgba(34, 197, 94, 0.35);
          }
          50% {
            box-shadow: 0 0 0 5px rgba(34, 197, 94, 0.85), 0 0 16px rgba(34, 197, 94, 0.55);
          }
          100% {
            box-shadow: 0 0 0 2px rgba(34, 197, 94, 0.5), 0 0 10px rgba(34, 197, 94, 0.35);
          }
        }

        .occurrence-highlight-selected,
        .occurrence-stylesheet-selected,
        [class*="occurrence-"][class*="-selected"] {
          background-color: rgba(34, 197, 94, 0.55) !important;
          border-bottom: 3px solid #16a34a !important;
          color: #052e16 !important;
          font-weight: 700 !important;
          padding: 2px 5px !important;
          border-radius: 4px !important;
          outline: 2px solid #22c55e !important;
          outline-offset: 1px !important;
          animation: green-highlight-pulse 1.8s infinite ease-in-out !important;
          transition: all 0.18s ease-in-out !important;
          opacity: 1 !important;
          display: inline !important;
        }


        /* Style indicators on the Left Margin */
        .ProseMirror h1,
        .ProseMirror h2,
        .ProseMirror h3,
        .ProseMirror h4,
        .ProseMirror h5,
        .ProseMirror h6,
        .ProseMirror p {
          position: relative !important;
        }
        .ProseMirror h1::after,
        .ProseMirror h2::after,
        .ProseMirror h3::after,
        .ProseMirror h4::after,
        .ProseMirror h5::after,
        .ProseMirror h6::after,
        .ProseMirror p::after {
          content: attr(data-style-label) !important;
          position: absolute !important;
          left: -1.25in !important;
          top: 0.35rem !important;
          min-width: 0.85in !important;
          max-width: 1.15in !important;
          text-align: center !important;
          padding: 0.15rem 0.35rem !important;
          font-size: 0.65rem !important;
          font-weight: 600 !important;
          background-color: rgba(59, 130, 246, 0.07) !important;
          border: 1px solid rgba(59, 130, 246, 0.28) !important;
          color: #1d4ed8 !important;
          border-radius: 0.25rem !important;
          text-transform: none !important;
          letter-spacing: 0.02em !important;
          white-space: nowrap !important;
          overflow: hidden !important;
          text-overflow: ellipsis !important;
          pointer-events: auto !important;
          cursor: pointer !important;
          line-height: 1.1 !important;
          font-family: system-ui, -apple-system, sans-serif !important;
          transition: all 0.15s ease !important;
        }

        .ProseMirror p[data-style-label]:hover::after,
        .ProseMirror h1[data-style-label]:hover::after,
        .ProseMirror h2[data-style-label]:hover::after,
        .ProseMirror h3[data-style-label]:hover::after,
        .ProseMirror h4[data-style-label]:hover::after,
        .ProseMirror h5[data-style-label]:hover::after,
        .ProseMirror h6[data-style-label]:hover::after {
          background-color: rgba(59, 130, 246, 0.18) !important;
          border-color: rgba(59, 130, 246, 0.6) !important;
          color: #1e3a8a !important;
          box-shadow: 0 1px 3px rgba(0,0,0,0.06) !important;
        }

        /* Fallback badge text for elements missing data-style-label */
        .ProseMirror p:not([data-style-label])::after,
        .ProseMirror p[data-style-label=""]::after,
        .ProseMirror h1:not([data-style-label])::after,
        .ProseMirror h1[data-style-label=""]::after,
        .ProseMirror h2:not([data-style-label])::after,
        .ProseMirror h2[data-style-label=""]::after,
        .ProseMirror h3:not([data-style-label])::after,
        .ProseMirror h3[data-style-label=""]::after,
        .ProseMirror h4:not([data-style-label])::after,
        .ProseMirror h4[data-style-label=""]::after,
        .ProseMirror h5:not([data-style-label])::after,
        .ProseMirror h5[data-style-label=""]::after,
        .ProseMirror h6:not([data-style-label])::after,
        .ProseMirror h6[data-style-label=""]::after {
          content: "Normal" !important;
        }

        /* ── Table Style Badges: Move-Over (Hover) Only ───────────────────── */
        /* Hide style badges inside table cells by default so text is 100% clean */
        .ProseMirror table p::after,
        .ProseMirror table h1::after,
        .ProseMirror table h2::after,
        .ProseMirror table h3::after,
        .ProseMirror table h4::after,
        .ProseMirror table h5::after,
        .ProseMirror table h6::after {
          opacity: 0 !important;
          visibility: hidden !important;
          pointer-events: none !important;
          transition: opacity 0.15s ease, visibility 0.15s ease !important;
        }

        /* Reveal floating style badge on mouse over (hover) at top-right of cell */
        .ProseMirror table p:hover::after,
        .ProseMirror table td:hover p::after,
        .ProseMirror table tr:hover p::after,
        .ProseMirror table h1:hover::after,
        .ProseMirror table h2:hover::after,
        .ProseMirror table h3:hover::after,
        .ProseMirror table h4:hover::after,
        .ProseMirror table h5:hover::after,
        .ProseMirror table h6:hover::after {
          opacity: 1 !important;
          visibility: visible !important;
          pointer-events: auto !important;
          position: absolute !important;
          left: auto !important;
          right: 4px !important;
          top: -6px !important;
          z-index: 50 !important;
          background-color: #1e40af !important;
          border: 1px solid #3b82f6 !important;
          color: #ffffff !important;
          font-weight: 700 !important;
          box-shadow: 0 4px 10px rgba(0, 0, 0, 0.2) !important;
        }

        /* Bullet & Numbered List Styling */
        .ProseMirror ul {
          list-style-type: disc !important;
          margin-left: 2rem !important;
          padding-left: 0.5rem !important;
          margin-top: 0.5rem !important;
          margin-bottom: 0.5rem !important;
        }
        .ProseMirror ul ul {
          list-style-type: circle !important;
        }
        .ProseMirror ul ul ul {
          list-style-type: square !important;
        }
        .ProseMirror ul ul ul ul {
          list-style-type: disc !important;
        }

        .ProseMirror ol {
          margin-left: 2rem !important;
          padding-left: 0.5rem !important;
          margin-top: 0.5rem !important;
          margin-bottom: 0.5rem !important;
        }
        /* Fallback nested list styles when type attribute is not explicitly set */
        .ProseMirror ol:not([type]) {
          list-style-type: decimal !important;
        }
        .ProseMirror ol ol:not([type]) {
          list-style-type: lower-alpha !important;
        }
        .ProseMirror ol ol ol:not([type]) {
          list-style-type: lower-roman !important;
        }
        .ProseMirror ol ol ol ol:not([type]) {
          list-style-type: upper-alpha !important;
        }

        /* Pure HTML type attribute selectors (A, 1, a, I, i) */
        .ProseMirror ol[type="A"] {
          list-style-type: upper-alpha !important;
        }
        .ProseMirror ol[type="1"] {
          list-style-type: decimal !important;
        }
        .ProseMirror ol[type="a"] {
          list-style-type: lower-alpha !important;
        }
        .ProseMirror ol[type="I"] {
          list-style-type: upper-roman !important;
        }
        .ProseMirror ol[type="i"] {
          list-style-type: lower-roman !important;
        }

        .ProseMirror li {
          margin-bottom: 0.25rem !important;
          line-height: 1.8 !important;
        }

        /* Extracts and BlockQuotes Styling (Word-like indents) */
        .ProseMirror blockquote,
        .ProseMirror p.EXT-FIRST,
        .ProseMirror p.EXT-MID,
        .ProseMirror p.EXT-LAST,
        .ProseMirror p.EXT-ONLY,
        .ProseMirror p.Extract,
        .ProseMirror p.Quote,
        .ProseMirror p.BlockQuote,
        .ProseMirror p[data-style-label="EXT-FIRST"],
        .ProseMirror p[data-style-label="EXT-MID"],
        .ProseMirror p[data-style-label="EXT-LAST"],
        .ProseMirror p[data-style-label="EXT-ONLY"],
        .ProseMirror p[data-style-label="Extract"],
        .ProseMirror p[data-style-label="Quote"],
        .ProseMirror p[data-style-label="BlockQuote"],
        .ProseMirror p[data-style-label="Block Quote"] {
          margin-left: 3rem !important;
          margin-right: 3rem !important;
          font-size: 0.95em !important;
          border-left: 3px solid #cbd5e1 !important;
          padding-left: 1rem !important;
          margin-top: 0.5rem !important;
          margin-bottom: 0.5rem !important;
          line-height: 1.6 !important;
        }

        /* Custom Page Break Node Styling */
        .ProseMirror .page-break {
          border: none !important;
          margin: 2.5rem 0 !important;
          padding: 0 !important;
          display: flex !important;
          align-items: center !important;
          justify-content: center !important;
          position: relative !important;
          user-select: none !important;
        }
        .ProseMirror .page-break::before {
          content: "" !important;
          position: absolute !important;
          left: 0 !important;
          right: 0 !important;
          height: 1px !important;
          border-top: 2px dashed #94a3b8 !important;
          z-index: 1 !important;
        }
        .ProseMirror .page-break span {
          background: #ffffff !important;
          padding: 2px 12px !important;
          color: #64748b !important;
          font-size: 11px !important;
          font-weight: 600 !important;
          text-transform: uppercase !important;
          letter-spacing: 0.1em !important;
          z-index: 2 !important;
          border: 1px solid #cbd5e1 !important;
          border-radius: 4px !important;
          font-family: system-ui, -apple-system, sans-serif !important;
        }

        /* Premium Table Borders & Header Styling */
        .ProseMirror table {
          border-collapse: collapse !important;
          table-layout: fixed !important;
          width: 100% !important;
          margin: 1.5rem 0 !important;
          overflow: hidden !important;
          border: 1px solid #cbd5e1 !important;
          box-shadow: 0 1px 3px rgba(0,0,0,0.02) !important;
        }
        .ProseMirror td,
        .ProseMirror th {
          min-width: 1em !important;
          border: 1px solid #cbd5e1 !important;
          padding: 10px 14px !important;
          vertical-align: top !important;
          box-sizing: border-box !important;
          position: relative !important;
        }
        .ProseMirror th {
          font-weight: bold !important;
          text-align: left !important;
          background-color: #f8fafc !important;
          border-bottom: 2px solid #94a3b8 !important;
        }
        .ProseMirror .selectedCell:after {
          z-index: 2 !important;
          position: absolute !important;
          content: "" !important;
          left: 0 !important; right: 0 !important; top: 0 !important; bottom: 0 !important;
          background: rgba(200, 200, 250, 0.3) !important;
          pointer-events: none !important;
        }
        .ProseMirror .column-resize-handle {
          position: absolute !important;
          right: -2px !important;
          top: 0 !important;
          bottom: -2px !important;
          width: 4px !important;
          background-color: #3b82f6 !important;
          pointer-events: none !important;
        }

        /* Link styling */
        .ProseMirror a {
          color: #2563eb !important;
          text-decoration: underline !important;
          cursor: pointer !important;
        }
        .ProseMirror a:hover {
          color: #1d4ed8 !important;
        }

        /* Superscript / Subscript */
        .ProseMirror sup { vertical-align: super; font-size: 0.75em; }
        .ProseMirror sub { vertical-align: sub; font-size: 0.75em; }

        /* Footnotes / endnotes (Notes.ts): reference marks, the notes sections after the
           text (continuous view) and each note with its label, like Word's note area. */
        .ProseMirror sup.note-ref {
          color: #1d4ed8; font-weight: 600; cursor: pointer; padding: 0 1px;
          border-radius: 2px; font-size: 0.72em; vertical-align: super; line-height: 0;
        }
        .ProseMirror sup.note-ref:hover { background: rgba(59, 130, 246, 0.15); }
        .ProseMirror sup.note-ref.ProseMirror-selectednode { outline: 2px solid #3b82f6; }
        .ProseMirror ins sup.note-ref, .ProseMirror ins.tc-insert sup.note-ref { color: #15803d; text-decoration: underline; }
        .ProseMirror del sup.note-ref, .ProseMirror del.tc-delete sup.note-ref { color: #b91c1c; text-decoration: line-through; }
        .ProseMirror section.notes {
          margin-top: 28px; padding-top: 10px; border-top: 1px solid #cbd5e1;
          font-size: 0.86rem; line-height: 1.55;
        }
        .ProseMirror section.notes .notes-heading {
          font-size: 10px; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase;
          color: #64748b; margin-bottom: 6px; user-select: none;
        }
        .ProseMirror section.notes[data-note="footnote"] .notes-heading::before {
          content: ""; display: block; width: 33%; border-top: 1px solid #475569; margin-bottom: 8px;
        }
        .ProseMirror div.note { display: flex; gap: 6px; padding: 2px 4px; border-radius: 4px; }
        .ProseMirror div.note > .note-label {
          flex: none; min-width: 1.4em; font-size: 0.75em; font-weight: 700; color: #1d4ed8;
          cursor: pointer; user-select: none; padding-top: 1px;
        }
        .ProseMirror div.note > .note-body { flex: 1; min-width: 0; }
        .ProseMirror div.note > .note-body > p { margin: 0 0 4px 0; }
        .ProseMirror section.notes[data-note="endnote"] div.note > .note-label { color: #b45309; }
        .ProseMirror .note-flash { animation: noteFlash 1.6s ease-out; }
        /* Page view (PageView.ts): pages with footnotes at the bottom */
        .ProseMirror.page-view { position: relative; }
        .ProseMirror.page-view section.notes[data-note="footnote"] {
          position: absolute; top: 0; left: 0; right: 0; height: 0; margin: 0; padding: 0; border: 0;
        }
        .ProseMirror.page-view section.notes[data-note="footnote"] > .notes-heading { display: none; }
        .ProseMirror.page-view section.notes[data-note="footnote"] div.note { position: absolute; left: 0; right: 0; }
        .ProseMirror.page-view section.notes[data-note="footnote"] div.note:not(.pv-placed) { visibility: hidden; }
        .ProseMirror.page-view div.note.pv-orphan { opacity: 0.75; }
        .ProseMirror .pv-break { position: relative; pointer-events: none; user-select: none; }
        .ProseMirror .pv-break .pv-gap {
          position: absolute; left: -24px; right: -24px; bottom: 0;
          background: repeating-linear-gradient(0deg, #e2e8f0, #e2e8f0 1px, #f1f5f9 1px, #f1f5f9 4px);
          border-top: 1px solid #cbd5e1; border-bottom: 1px solid #cbd5e1;
        }
        .ProseMirror .pv-break .pv-page-label {
          position: absolute; right: 0; bottom: 40px; font-size: 9px; color: #94a3b8; letter-spacing: 0.05em;
        }
        .ProseMirror .pv-break .pv-footnote-separator {
          position: absolute; left: 0; width: 33%; border-top: 1px solid #475569;
        }
        @keyframes noteFlash { 0% { background: rgba(250, 204, 21, 0.55); } 100% { background: transparent; } }

        /* Reference Validation Character Style Highlights (no borders) */
        .ProseMirror span.bib_alt-year, .ProseMirror span.bib_alt_year { background-color: #cc99ff !important; }
        .ProseMirror span.bib_article { background-color: #ccffff !important; }
        .ProseMirror span.bib_book { background-color: #99ccff !important; }
        .ProseMirror span.bib_chapterno { background-color: #d9d9d9 !important; }
        .ProseMirror span.bib_chaptertitle { background-color: #ff9d5b !important; }
        .ProseMirror span.bib_comment { background-color: #e5e7eb !important; }
        .ProseMirror span.bib_confacronym { background-color: #fd77f3 !important; }
        .ProseMirror span.bib_confdate { background-color: #3ce0c1 !important; }
        .ProseMirror span.bib_conference { background-color: #9cb3fe !important; }
        .ProseMirror span.bib_conflocation { background-color: #ec493c !important; }
        .ProseMirror span.bib_confpaper { background-color: #86efac !important; }
        .ProseMirror span.bib_confproceedings { background-color: #fbbf24 !important; }
        .ProseMirror span.bib_day { background-color: #fef08a !important; }
        .ProseMirror span.bib_doi { background-color: #fef08a !important; }
        .ProseMirror span.bib_ed-etal { background-color: #22d3ee !important; }
        .ProseMirror span.bib_ed-fname { background-color: #fef08a !important; }
        .ProseMirror span.bib_editionno { background-color: #facc15 !important; }
        .ProseMirror span.bib_ed-organization { background-color: #fbcfe8 !important; }
        .ProseMirror span.bib_ed-suffix { background-color: #a7f3d0 !important; }
        .ProseMirror span.bib_ed-surname { background-color: #facc15 !important; }
        .ProseMirror span.bib_etal { background-color: #bef264 !important; }
        .ProseMirror span.bib_extlink { background-color: #5eead4 !important; }
        .ProseMirror span.bib_fname { background-color: #fef9c3 !important; }
        .ProseMirror span.bib_fpage { background-color: #fef9c3 !important; }
        .ProseMirror span.bib_institution { background-color: #d1fae5 !important; }
        .ProseMirror span.bib_isbn { background-color: #f3f4f6 !important; }
        .ProseMirror span.bib_issue { background-color: #bfdbfe !important; }
        .ProseMirror span.bib_journal { background-color: #ffedd5 !important; }
        .ProseMirror span.bib_location { background-color: #fecdd3 !important; }
        .ProseMirror span.bib_lpage { background-color: #e5e7eb !important; }
        .ProseMirror span.bib_medline { background-color: #bae6fd !important; }
        .ProseMirror span.bib_month { background-color: #bef264 !important; }
        .ProseMirror span.bib_number { background-color: #c084fc !important; }
        .ProseMirror span.bib_organization { background-color: #d1fae5 !important; }
        .ProseMirror span.bib_pagecount { background-color: #22c55e !important; }
        .ProseMirror span.bib_papernumber { background-color: #fef08a !important; }
        .ProseMirror span.bib_patent { background-color: #38bdf8 !important; }
        .ProseMirror span.bib_publisher { background-color: #f472b6 !important; }
        .ProseMirror span.bib_reportnum { background-color: #818cf8 !important; }
        .ProseMirror span.bib_school { background-color: #fb923c !important; }
        .ProseMirror span.bib_season { background-color: #ea580c !important; }
        .ProseMirror span.bib_series { background-color: #ffedd5 !important; }
        .ProseMirror span.bib_seriesno { background-color: #fef08a !important; }
        .ProseMirror span.bib_suppl { background-color: #fef9c3 !important; }
        .ProseMirror span.bib_surname { background-color: #bef264 !important; }
        .ProseMirror span.bib_title { background-color: #fbcfe8 !important; }
        .ProseMirror span.bib_trans { background-color: #bef264 !important; }
        .ProseMirror span.bib_url { background-color: #d9f99d !important; }
        .ProseMirror span.bib_volcount { background-color: #22c55e !important; }
        .ProseMirror span.bib_volume { background-color: #bae6fd !important; }
        .ProseMirror span.bib_year { background-color: #e9d5ff !important; }

        .ProseMirror span.cite_app { background-color: #bef264 !important; }
        .ProseMirror span.cite_bib { background-color: #cffafe !important; }
        .ProseMirror span.cite_eq { background-color: #fdba74 !important; }
        .ProseMirror span.cite_fig { background-color: #bbf7d0 !important; }
        .ProseMirror span.cite_fn { background-color: #fbcfe8 !important; }
        .ProseMirror span.cite_sec { background-color: #fecdd3 !important; }
        .ProseMirror span.cite_tbl { background-color: #fca5a5 !important; }
        .ProseMirror span.cite_tfn { background-color: #fed7aa !important; }

        /* Custom Comment and Find/Replace Styles */
        .ProseMirror span.tc-comment {
          background-color: rgba(147, 197, 253, 0.4) !important;
          border-bottom: 2px solid #2563eb !important;
          cursor: pointer;
        }
        .ProseMirror span.search-result {
          background-color: rgba(254, 240, 138, 0.8) !important;
        }
        .ProseMirror span.search-result-active {
          background-color: #f97316 !important;
          color: white !important;
        }
        /* Empty-paragraph finder: node-level decoration — the paragraph
           itself gets an outlined background so the "match" is visible
           even though the block contains no text. */
        .ProseMirror .search-result-empty {
          outline: 1px dashed rgba(234, 179, 8, 0.9);
          outline-offset: 2px;
          background-color: rgba(254, 240, 138, 0.35);
          min-height: 1em;
        }
        .ProseMirror .search-result-empty-active {
          outline: 2px solid #f97316;
          outline-offset: 2px;
          background-color: rgba(249, 115, 22, 0.25);
          min-height: 1em;
        }

        /* ── Structured Bullet List Styles (Word-like lists converted to flat <p> elements) ── */
        .ProseMirror p[data-style-label="BL-FIRST"],
        .ProseMirror p[data-style-label="BL-MID"],
        .ProseMirror p[data-style-label="BL-LAST"],
        .ProseMirror p[data-style-label="TBL-FIRST"],
        .ProseMirror p[data-style-label="TBL-MID"],
        .ProseMirror p[data-style-label="TBL-LAST"],
        .ProseMirror p[data-style-label="TBL-BL-FIRST"],
        .ProseMirror p[data-style-label="TBL-BL-MID"],
        .ProseMirror p[data-style-label="TBL-BL-LAST"],
        .ProseMirror p[data-style-label="TB-BulletList1"],
        .ProseMirror p[data-style-label="TB-BulletList"],
        .ProseMirror p[data-style-label="UN-TB-BulletList1"],
        .ProseMirror p[data-style-label="BX1-BL-FIRST"],
        .ProseMirror p[data-style-label="BX1-BL-MID"],
        .ProseMirror p[data-style-label="BX1-BL-LAST"],
        .ProseMirror p[data-style-label="BX1-UL-FIRST"],
        .ProseMirror p[data-style-label="BX1-UL-MID"],
        .ProseMirror p[data-style-label="BX1-UL-LAST"],
        .ProseMirror p[data-style-label="FN-BL-FIRST"],
        .ProseMirror p[data-style-label="FN-BL-MID"],
        .ProseMirror p[data-style-label="FN-BL-LAST"],
        .ProseMirror p[data-style-label="KP-BL-FIRST"],
        .ProseMirror p[data-style-label="KP-BL-LAST"],
        .ProseMirror p[data-style-label="KP-BL-MID"],
        .ProseMirror p[data-style-label="KT-BL-FIRST"],
        .ProseMirror p[data-style-label="KT-BL-LAST"],
        .ProseMirror p[data-style-label="KT-BL-MID"],
        .ProseMirror p[data-style-label="NBX-BL-FIRST"],
        .ProseMirror p[data-style-label="NBX-BL-MID"],
        .ProseMirror p[data-style-label="NBX-BL-LAST"],
        .ProseMirror p[data-style-label="OBJ-BL-FIRST"],
        .ProseMirror p[data-style-label="OBJ-BL-LAST"],
        .ProseMirror p[data-style-label="OBJ-BL-MID"],
        .ProseMirror p[data-style-label="OBJ-UL-FIRST"],
        .ProseMirror p[data-style-label="OBJ-UL-LAST"],
        .ProseMirror p[data-style-label="OBJ-UL-MID"],
        .ProseMirror p[data-style-label="SBBL-FIRST"],
        .ProseMirror p[data-style-label="SBBL-LAST"],
        .ProseMirror p[data-style-label="SBBL-MID"],
        .ProseMirror p[data-style-label="SBUL-FIRST"],
        .ProseMirror p[data-style-label="SBUL"],
        .ProseMirror p[data-style-label="TFN-BL-FIRST"],
        .ProseMirror p[data-style-label="TFN-BL-MID"],
        .ProseMirror p[data-style-label="TFN-BL-LAST"],
        .ProseMirror p[data-style-label="TUL-FIRST"],
        .ProseMirror p[data-style-label="TUL-MID"],
        .ProseMirror p[data-style-label="UL-FIRST"],
        .ProseMirror p[data-style-label="UL-LAST"],
        .ProseMirror p[data-style-label="UL-MID"],
        .ProseMirror p[data-style-label="UNBX-BL"],
        .ProseMirror p[data-style-label="UNBX-UL"],
        .ProseMirror p[data-style-label="UNT-BL"],
        .ProseMirror p[data-style-label="UNT-UL"],
        .ProseMirror p[data-style-label="GLOS-BL-FIRST"],
        .ProseMirror p[data-style-label="GLOS-BL-MID"],
        .ProseMirror p[data-style-label*="BulletList1"],
        .ProseMirror p[data-style-label*="TB-Bullet"],
        .ProseMirror p.TBL-FIRST,
        .ProseMirror p.TBL-MID,
        .ProseMirror p.TBL-LAST,
        .ProseMirror p.TBL-BL-FIRST,
        .ProseMirror p.TBL-BL-MID,
        .ProseMirror p.TBL-BL-LAST,
        .ProseMirror p.TB-BulletList1,
        .ProseMirror p.BL-FIRST,
        .ProseMirror p.BL-MID,
        .ProseMirror p.BL-LAST,
        .ProseMirror p.UL-FIRST,
        .ProseMirror p.UL-MID,
        .ProseMirror p.UL-LAST {
          position: relative !important;
          margin-left: 1.75rem !important;
          padding-left: 0.25rem !important;
          margin-top: 0.25rem !important;
          margin-bottom: 0.25rem !important;
        }

        .ProseMirror p[data-style-label="BL-FIRST"]::before,
        .ProseMirror p[data-style-label="BL-MID"]::before,
        .ProseMirror p[data-style-label="BL-LAST"]::before,
        .ProseMirror p[data-style-label="TBL-FIRST"]::before,
        .ProseMirror p[data-style-label="TBL-MID"]::before,
        .ProseMirror p[data-style-label="TBL-LAST"]::before,
        .ProseMirror p[data-style-label="TBL-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="TBL-BL-MID"]::before,
        .ProseMirror p[data-style-label="TBL-BL-LAST"]::before,
        .ProseMirror p[data-style-label="TB-BulletList1"]::before,
        .ProseMirror p[data-style-label="TB-BulletList"]::before,
        .ProseMirror p[data-style-label="UN-TB-BulletList1"]::before,
        .ProseMirror p[data-style-label="BX1-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="BX1-BL-MID"]::before,
        .ProseMirror p[data-style-label="BX1-BL-LAST"]::before,
        .ProseMirror p[data-style-label="BX1-UL-FIRST"]::before,
        .ProseMirror p[data-style-label="BX1-UL-MID"]::before,
        .ProseMirror p[data-style-label="BX1-UL-LAST"]::before,
        .ProseMirror p[data-style-label="FN-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="FN-BL-MID"]::before,
        .ProseMirror p[data-style-label="FN-BL-LAST"]::before,
        .ProseMirror p[data-style-label="KP-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="KP-BL-LAST"]::before,
        .ProseMirror p[data-style-label="KP-BL-MID"]::before,
        .ProseMirror p[data-style-label="KT-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="KT-BL-LAST"]::before,
        .ProseMirror p[data-style-label="KT-BL-MID"]::before,
        .ProseMirror p[data-style-label="NBX-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="NBX-BL-MID"]::before,
        .ProseMirror p[data-style-label="NBX-BL-LAST"]::before,
        .ProseMirror p[data-style-label="OBJ-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="OBJ-BL-LAST"]::before,
        .ProseMirror p[data-style-label="OBJ-BL-MID"]::before,
        .ProseMirror p[data-style-label="OBJ-UL-FIRST"]::before,
        .ProseMirror p[data-style-label="OBJ-UL-LAST"]::before,
        .ProseMirror p[data-style-label="OBJ-UL-MID"]::before,
        .ProseMirror p[data-style-label="SBBL-FIRST"]::before,
        .ProseMirror p[data-style-label="SBBL-LAST"]::before,
        .ProseMirror p[data-style-label="SBBL-MID"]::before,
        .ProseMirror p[data-style-label="SBUL-FIRST"]::before,
        .ProseMirror p[data-style-label="SBUL"]::before,
        .ProseMirror p[data-style-label="TFN-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="TFN-BL-MID"]::before,
        .ProseMirror p[data-style-label="TFN-BL-LAST"]::before,
        .ProseMirror p[data-style-label="TUL-FIRST"]::before,
        .ProseMirror p[data-style-label="TUL-MID"]::before,
        .ProseMirror p[data-style-label="UL-FIRST"]::before,
        .ProseMirror p[data-style-label="UL-LAST"]::before,
        .ProseMirror p[data-style-label="UL-MID"]::before,
        .ProseMirror p[data-style-label="UNBX-BL"]::before,
        .ProseMirror p[data-style-label="UNBX-UL"]::before,
        .ProseMirror p[data-style-label="UNT-BL"]::before,
        .ProseMirror p[data-style-label="UNT-UL"]::before,
        .ProseMirror p[data-style-label="GLOS-BL-FIRST"]::before,
        .ProseMirror p[data-style-label="GLOS-BL-MID"]::before,
        .ProseMirror p[data-style-label*="BulletList1"]::before,
        .ProseMirror p[data-style-label*="TB-Bullet"]::before,
        .ProseMirror p.TBL-FIRST::before,
        .ProseMirror p.TBL-MID::before,
        .ProseMirror p.TBL-LAST::before,
        .ProseMirror p.TBL-BL-FIRST::before,
        .ProseMirror p.TBL-BL-MID::before,
        .ProseMirror p.TBL-BL-LAST::before,
        .ProseMirror p.TB-BulletList1::before,
        .ProseMirror p.BL-FIRST::before,
        .ProseMirror p.BL-MID::before,
        .ProseMirror p.BL-LAST::before,
        .ProseMirror p.UL-FIRST::before,
        .ProseMirror p.UL-MID::before,
        .ProseMirror p.UL-LAST::before {
          content: "•" !important;
          position: absolute !important;
          left: -1rem !important;
          top: 0 !important;
          font-weight: bold !important;
          color: inherit !important;
        }

        /* Level 2 Bullet List Styles */
        .ProseMirror p[data-style-label="BL2-MID"],
        .ProseMirror p[data-style-label="BL2-FIRST"],
        .ProseMirror p[data-style-label="BL2-LAST"],
        .ProseMirror p[data-style-label="TBL2-FIRST"],
        .ProseMirror p[data-style-label="TBL2-MID"],
        .ProseMirror p[data-style-label="TBL2-LAST"],
        .ProseMirror p[data-style-label="TB-BulletList2"],
        .ProseMirror p[data-style-label="BX1-BL2-MID"],
        .ProseMirror p[data-style-label="NBX-BL2-MID"],
        .ProseMirror p.TBL2-FIRST,
        .ProseMirror p.TBL2-MID,
        .ProseMirror p.TBL2-LAST,
        .ProseMirror p.BL2-MID {
          position: relative !important;
          margin-left: 2.75rem !important;
          padding-left: 0.25rem !important;
          margin-top: 0.25rem !important;
          margin-bottom: 0.25rem !important;
        }
        .ProseMirror p[data-style-label="BL2-MID"]::before,
        .ProseMirror p[data-style-label="BL2-FIRST"]::before,
        .ProseMirror p[data-style-label="BL2-LAST"]::before,
        .ProseMirror p[data-style-label="TBL2-FIRST"]::before,
        .ProseMirror p[data-style-label="TBL2-MID"]::before,
        .ProseMirror p[data-style-label="TBL2-LAST"]::before,
        .ProseMirror p[data-style-label="TB-BulletList2"]::before,
        .ProseMirror p[data-style-label="BX1-BL2-MID"]::before,
        .ProseMirror p[data-style-label="NBX-BL2-MID"]::before,
        .ProseMirror p.TBL2-FIRST::before,
        .ProseMirror p.TBL2-MID::before,
        .ProseMirror p.TBL2-LAST::before,
        .ProseMirror p.BL2-MID::before {
          content: "◦" !important;
          position: absolute !important;
          left: -1rem !important;
          top: 0 !important;
          font-weight: bold !important;
          color: inherit !important;
        }

        /* Level 3 Bullet List Styles */
        .ProseMirror p[data-style-label="BL3-MID"],
        .ProseMirror p[data-style-label="TBL3-FIRST"],
        .ProseMirror p[data-style-label="TBL3-MID"],
        .ProseMirror p[data-style-label="TBL3-LAST"],
        .ProseMirror p[data-style-label="TB-BulletList3"],
        .ProseMirror p.TBL3-MID {
          position: relative !important;
          margin-left: 3.75rem !important;
          padding-left: 0.25rem !important;
          margin-top: 0.25rem !important;
          margin-bottom: 0.25rem !important;
        }
        .ProseMirror p[data-style-label="BL3-MID"]::before,
        .ProseMirror p[data-style-label="TBL3-FIRST"]::before,
        .ProseMirror p[data-style-label="TBL3-MID"]::before,
        .ProseMirror p[data-style-label="TBL3-LAST"]::before,
        .ProseMirror p[data-style-label="TB-BulletList3"]::before,
        .ProseMirror p.TBL3-MID::before {
          content: "▪" !important;
          position: absolute !important;
          left: -1rem !important;
          top: 0 !important;
          font-weight: bold !important;
          color: inherit !important;
        }

        /* Levels 4, 5, 6 Bullet List Styles */
        .ProseMirror p[data-style-label="BL4-MID"] {
          position: relative !important;
          margin-left: 5rem !important;
          padding-left: 0.25rem !important;
          margin-top: 0.25rem !important;
          margin-bottom: 0.25rem !important;
        }
        .ProseMirror p[data-style-label="BL4-MID"]::before {
          content: "•" !important;
          position: absolute !important;
          left: -1rem !important;
          top: 0 !important;
          font-weight: bold !important;
          color: inherit !important;
        }

        .ProseMirror p[data-style-label="BL5-MID"] {
          position: relative !important;
          margin-left: 6.25rem !important;
          padding-left: 0.25rem !important;
          margin-top: 0.25rem !important;
          margin-bottom: 0.25rem !important;
        }
        .ProseMirror p[data-style-label="BL5-MID"]::before {
          content: "◦" !important;
          position: absolute !important;
          left: -1rem !important;
          top: 0 !important;
          font-weight: bold !important;
          color: inherit !important;
        }

        .ProseMirror p[data-style-label="BL6-MID"] {
          position: relative !important;
          margin-left: 7.5rem !important;
          padding-left: 0.25rem !important;
          margin-top: 0.25rem !important;
          margin-bottom: 0.25rem !important;
        }
        .ProseMirror p[data-style-label="BL6-MID"]::before {
          content: "▪" !important;
          position: absolute !important;
          left: -1rem !important;
          top: 0 !important;
          font-weight: bold !important;
          color: inherit !important;
        }

        /* Numbered List Styles Indentation */
        .ProseMirror p[data-style-label="NL-FIRST"],
        .ProseMirror p[data-style-label="NL-MID"],
        .ProseMirror p[data-style-label="NL-LAST"],
        .ProseMirror p[data-style-label="TNL-FIRST"],
        .ProseMirror p[data-style-label="TNL-MID"],
        .ProseMirror p[data-style-label="TNL-LAST"],
        .ProseMirror p[data-style-label="TBL-NL-FIRST"],
        .ProseMirror p[data-style-label="TBL-NL-MID"],
        .ProseMirror p[data-style-label="TBL-NL-LAST"],
        .ProseMirror p[data-style-label="BX1-NL-FIRST"],
        .ProseMirror p[data-style-label="BX1-NL-MID"],
        .ProseMirror p[data-style-label="BX1-NL-LAST"],
        .ProseMirror p[data-style-label="NBX-NL-FIRST"],
        .ProseMirror p[data-style-label="NBX-NL-MID"],
        .ProseMirror p[data-style-label="NBX-NL-LAST"],
        .ProseMirror p[data-style-label="OBJ-NL-FIRST"],
        .ProseMirror p[data-style-label="OBJ-NL-MID"],
        .ProseMirror p[data-style-label="OBJ-NL-LAST"],
        .ProseMirror p[data-style-label="EX-NL-FIRST"],
        .ProseMirror p[data-style-label="EX-NL-MID"],
        .ProseMirror p[data-style-label="EX-NL-LAST"],
        .ProseMirror p[data-style-label="KP-NL-FIRST"],
        .ProseMirror p[data-style-label="KP-NL-MID"],
        .ProseMirror p[data-style-label="KP-NL-LAST"],
        .ProseMirror p[data-style-label="KT-NL-FIRST"],
        .ProseMirror p[data-style-label="KT-NL-MID"],
        .ProseMirror p[data-style-label="KT-NL-LAST"],
        .ProseMirror p[data-style-label="RQ-NL-FIRST"],
        .ProseMirror p[data-style-label="RQ-NL-MID"],
        .ProseMirror p[data-style-label="RQ-NL-LAST"],
        .ProseMirror p[data-style-label="GLOS-NL-FIRST"],
        .ProseMirror p[data-style-label="GLOS-NL-MID"],
        .ProseMirror p[data-style-label="UNBX-NL"],
        .ProseMirror p[data-style-label^="TNL-"],
        .ProseMirror p[data-style-label*="-TNL-"],
        .ProseMirror p[data-style-label^="EXER-"][data-style-label*="-NL-"],
        .ProseMirror p[data-style-label*="NumberList"],
        .ProseMirror p.TNL-FIRST,
        .ProseMirror p.TNL-MID,
        .ProseMirror p.TNL-LAST,
        .ProseMirror p.NL-MID {
          position: relative !important;
          margin-left: 1.75rem !important;
          padding-left: 0.25rem !important;
          margin-top: 0.25rem !important;
          margin-bottom: 0.25rem !important;
        }

        /* Numbered List Auto-numbering */
        .ProseMirror {
          counter-reset: structured-num-list;
        }

        /* Reset the counter for a new sequence of consecutive numbered list items */
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p[data-style-label^="NL-"],
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p[data-style-label*="-NL-"],
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p[data-style-label$="-NL"],
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p[data-style-label^="TNL-"],
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p[data-style-label*="-TNL-"],
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p[data-style-label^="EXER-"][data-style-label*="-NL-"],
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p[data-style-label*="NumberList"],
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p.TNL-MID,
        .ProseMirror > *:not(p[data-style-label^="NL-"]):not(p[data-style-label*="-NL-"]):not(p[data-style-label$="-NL"]):not(p[data-style-label^="TNL-"]):not(p[data-style-label*="-TNL-"]):not(p[data-style-label$="-TNL"]):not(p[data-style-label^="EXER-"][data-style-label*="-NL-"]):not(p[data-style-label*="NumberList"]):not(p.TNL-MID):not(p.NL-MID) + p.NL-MID {
          counter-reset: structured-num-list;
        }

        /* Increment counter for each list item */
        .ProseMirror p[data-style-label^="NL-"],
        .ProseMirror p[data-style-label*="-NL-"],
        .ProseMirror p[data-style-label$="-NL"],
        .ProseMirror p[data-style-label^="TNL-"],
        .ProseMirror p[data-style-label*="-TNL-"],
        .ProseMirror p[data-style-label$="-TNL"],
        .ProseMirror p[data-style-label^="EXER-"][data-style-label*="-NL-"],
        .ProseMirror p[data-style-label*="NumberList"],
        .ProseMirror p.TNL-MID,
        .ProseMirror p.NL-MID {
          counter-increment: structured-num-list;
        }

        /* Display the counter value */
        .ProseMirror p[data-style-label^="NL-"]::before,
        .ProseMirror p[data-style-label*="-NL-"]::before,
        .ProseMirror p[data-style-label$="-NL"]::before,
        .ProseMirror p[data-style-label^="TNL-"]::before,
        .ProseMirror p[data-style-label*="-TNL-"]::before,
        .ProseMirror p[data-style-label$="-TNL"]::before,
        .ProseMirror p[data-style-label^="EXER-"][data-style-label*="-NL-"]::before,
        .ProseMirror p[data-style-label*="NumberList"]::before,
        .ProseMirror p.TNL-MID::before,
        .ProseMirror p.NL-MID::before {
          content: counter(structured-num-list) ". " !important;
          position: absolute !important;
          left: -1rem !important;
          top: 0 !important;
          font-weight: bold !important;
          color: inherit !important;
        }
      `}</style>
      </div>
    );
  }
);

interface CommentCardProps {
  comment: {
    id: string;
    text: string;
    author: string;
    date: string;
    resolved: boolean;
    replies: { text: string; author: string; date: string }[];
  };
  currentUser: string;
  onSaveText: (id: string, text: string) => void;
  onAddReply: (id: string, replyText: string) => void;
  onToggleResolve: (id: string) => void;
  onDelete: (id: string) => void;
}

function CommentCard({
  comment,
  currentUser,
  onSaveText,
  onAddReply,
  onToggleResolve,
  onDelete,
}: CommentCardProps) {
  const [isEditing, setIsEditing] = useState(!comment.text);
  const [editText, setEditText] = useState(comment.text);
  const [replyText, setReplyText] = useState("");

  const handleSave = () => {
    if (!editText.trim()) {
      alert("Comment cannot be empty.");
      return;
    }
    onSaveText(comment.id, editText.trim());
    setIsEditing(false);
  };

  const handleAddReply = () => {
    if (!replyText.trim()) return;
    onAddReply(comment.id, replyText.trim());
    setReplyText("");
  };

  return (
    <div
      className={`bg-slate-900 border text-xs rounded-lg shadow-xl overflow-hidden transition-all duration-200 ${comment.resolved
        ? "border-slate-800 opacity-60 hover:opacity-100"
        : "border-slate-700/80 hover:border-amber-500/50"
        }`}
    >
      {/* Header */}
      <div className="bg-slate-950 px-3 py-2 border-b border-slate-800 flex items-center justify-between">
        <div className="flex flex-col">
          <span className="font-extrabold text-slate-200 truncate max-w-[120px]">
            {comment.author}
          </span>
          <span className="text-[9px] text-slate-500 font-mono">
            {new Date(comment.date).toLocaleDateString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            onClick={() => onToggleResolve(comment.id)}
            className={`p-1 rounded hover:bg-slate-800 transition-colors cursor-pointer border-none bg-transparent ${comment.resolved ? "text-emerald-400" : "text-slate-400 hover:text-emerald-400"
              }`}
            title={comment.resolved ? "Reopen comment" : "Resolve comment"}
          >
            <CheckCircle2 className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => onDelete(comment.id)}
            className="p-1 text-slate-400 hover:text-rose-400 hover:bg-slate-800 rounded transition-colors cursor-pointer border-none bg-transparent"
            title="Delete comment"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Content */}
      <div className="p-3 space-y-2">
        {isEditing ? (
          <div className="space-y-2">
            <textarea
              value={editText}
              onChange={(e) => setEditText(e.target.value)}
              className="w-full min-h-[50px] p-2 bg-slate-800 border border-slate-700 rounded text-xs text-slate-200 focus:outline-none focus:border-amber-500 font-sans"
              placeholder="Write a comment..."
            />
            <div className="flex justify-end gap-1.5">
              {comment.text && (
                <button
                  onClick={() => {
                    setEditText(comment.text);
                    setIsEditing(false);
                  }}
                  className="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded text-[9px] font-bold uppercase cursor-pointer"
                >
                  Cancel
                </button>
              )}
              <button
                onClick={handleSave}
                className="px-2 py-1 bg-amber-600 hover:bg-amber-700 text-white rounded text-[9px] font-bold uppercase cursor-pointer flex items-center gap-1"
              >
                <Save className="w-3 h-3" /> Save
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-1">
            <p
              onClick={() => setIsEditing(true)}
              className="text-slate-200 whitespace-pre-wrap leading-relaxed cursor-pointer hover:bg-slate-850 p-1 rounded font-sans"
              title="Click to edit comment"
            >
              {comment.text}
            </p>
          </div>
        )}

        {/* Replies */}
        {comment.replies.length > 0 && (
          <div className="pt-2 border-t border-slate-800 space-y-2.5 max-h-[150px] overflow-y-auto pr-1">
            {comment.replies.map((reply, index) => (
              <div key={index} className="flex gap-2 items-start pl-1 text-[11px] font-sans">
                <CornerDownRight className="w-3.5 h-3.5 text-slate-500 mt-0.5 shrink-0" />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-1.5 mb-0.5">
                    <span className="font-bold text-slate-300 truncate">{reply.author}</span>
                    <span className="text-[8px] text-slate-500 font-mono">
                      {new Date(reply.date).toLocaleDateString([], { month: "short", day: "numeric" })}
                    </span>
                  </div>
                  <p className="text-slate-400 whitespace-pre-wrap leading-relaxed">{reply.text}</p>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Add Reply Input */}
        {!isEditing && (
          <div className="pt-2 border-t border-slate-800 flex gap-1.5 items-center">
            <input
              type="text"
              value={replyText}
              onChange={(e) => setReplyText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleAddReply();
              }}
              placeholder="Reply..."
              className="flex-1 px-2.5 py-1 bg-slate-800 border border-slate-700 rounded text-[11px] text-slate-200 focus:outline-none focus:border-amber-500 font-sans"
            />
            <button
              onClick={handleAddReply}
              className="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded text-[9px] font-bold uppercase transition-colors cursor-pointer border-none"
            >
              Reply
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
