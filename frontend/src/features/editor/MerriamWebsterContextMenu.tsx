/**
 * Right-click context menu: "Look up {word} in Merriam-Webster".
 *
 * Attaches to the TipTap editor's DOM; on contextmenu we extract the
 * word under the pointer (preferring an existing selection if the
 * user already highlighted one) and offer a single lookup action.
 *
 * Behaviour:
 *
 *   * The menu appears only when a real word can be extracted — on
 *     empty space, whitespace, or lone punctuation the browser's own
 *     context menu is shown unchanged.
 *   * Clicking the item opens the MW dictionary entry in a new tab
 *     via the existing ``mwDictionaryUrl`` helper. The editor state,
 *     document content, and Track Changes marks are NEVER touched —
 *     this is a pure read-only lookup.
 *   * Click outside, Escape, or a scroll gesture dismisses the menu.
 *   * Works on ordinary document text too, not just Spell Check
 *     findings. The existing Spell-Check tab link stays unchanged.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import ReactDOM from "react-dom";
import { Check, ExternalLink, X } from "lucide-react";
import type { Editor } from "@tiptap/core";
import { collectChanges } from "./TrackChanges";

import { mwDictionaryUrl } from "@/features/language_edit/mwUrl";
import {
  captionFor,
  pickWordAtOffset,
  stripSurroundingPunctuation,
} from "./mwContextWord";

interface MenuState {
  word: string;
  x: number;
  y: number;
  /** Range whose tracked changes Accept / Reject resolve (Word right-click), or null. */
  tc: { from: number; to: number } | null;
}

/** Word-style: a selection that touches tracked changes, else the change under the pointer. */
export function trackedRangeUnderPointer(editor: Editor, e: MouseEvent): { from: number; to: number } | null {
  let changes: ReturnType<typeof collectChanges>;
  try {
    changes = collectChanges(editor.state.doc);
  } catch {
    return null;
  }
  if (changes.length === 0) return null;
  const { from, to } = editor.state.selection;
  if (from !== to && changes.some((c) => c.from < to && c.to > from)) return { from, to };
  const hit = editor.view.posAtCoords({ left: e.clientX, top: e.clientY });
  if (!hit) return null;
  let best: (typeof changes)[number] | null = null;
  for (const c of changes) {
    if (c.from <= hit.pos && hit.pos < c.to && (!best || c.to - c.from < best.to - best.from)) best = c;
  }
  return best ? { from: best.from, to: best.to } : null;
}

interface Props {
  editor: Editor | null;
}

/** Extract the word to look up. Preference order:
 *  1. The current non-empty selection (lets the user highlight a
 *     multi-word phrase or pick up a word even when the pointer
 *     falls between letters).
 *  2. The word at the right-click position, resolved via the TipTap
 *     view's ``posAtCoords`` + ProseMirror ``$pos.parentOffset``.
 *  3. ``""`` when nothing word-shaped is under the pointer; the
 *     caller falls through to the browser's native context menu.
 */
function extractWordUnderPointer(editor: Editor, e: MouseEvent): string {
  // 1. Prefer any explicit selection.
  const { from, to } = editor.state.selection;
  if (from !== to) {
    const picked = editor.state.doc.textBetween(from, to, " ", " ").trim();
    const cleaned = stripSurroundingPunctuation(picked);
    // Only honour single-word selections — multi-word phrases fall
    // through so the pointer-based path can grab the specific word
    // under the cursor.
    if (cleaned && !/\s/.test(cleaned)) return cleaned;
  }

  // 2. Fall back to the word at the pointer position.
  const coords = { left: e.clientX, top: e.clientY };
  const pos = editor.view.posAtCoords(coords);
  if (!pos) return "";
  try {
    const $pos = editor.state.doc.resolve(pos.pos);
    const parent = $pos.parent;
    if (!parent.isTextblock) return "";
    const text = parent.textContent;
    return pickWordAtOffset(text, $pos.parentOffset);
  } catch {
    return "";
  }
}

/** Clamp a floating menu's top-left so it stays inside the viewport.
 * Matches the sizes rendered below (approx 320 × 56 px) so a right
 * edge / bottom edge click doesn't push the menu offscreen. */
function clampToViewport(x: number, y: number, w = 320, h = 56) {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const safe = 8;
  return {
    x: Math.min(Math.max(safe, x), vw - w - safe),
    y: Math.min(Math.max(safe, y), vh - h - safe),
  };
}

export function MerriamWebsterContextMenu({ editor }: Props) {
  const [menu, setMenu] = useState<MenuState | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const dismiss = useCallback(() => setMenu(null), []);

  // Attach the contextmenu listener to the editor's DOM, not the
  // whole window — right-clicks on toolbars, side panels, or any
  // other UI surface keep their native menu.
  useEffect(() => {
    if (!editor) return;
    const dom = editor.view.dom as HTMLElement;
    const onContextMenu = (e: MouseEvent) => {
      const word = extractWordUnderPointer(editor, e);
      const tc = editor.isEditable ? trackedRangeUnderPointer(editor, e) : null;
      if (!word && !tc) {
        // Nothing under the pointer — let the browser's own menu
        // open. We never swallow the event when we have nothing
        // useful to offer.
        return;
      }
      e.preventDefault();
      const { x, y } = clampToViewport(e.clientX, e.clientY, 320, tc ? 120 : 56);
      setMenu({ word, x, y, tc });
    };
    dom.addEventListener("contextmenu", onContextMenu);
    return () => {
      dom.removeEventListener("contextmenu", onContextMenu);
    };
  }, [editor]);

  // Dismissal: click outside the menu, Escape, scroll, viewport
  // resize. The listeners only mount while the menu is open so idle
  // pages don't pay for them.
  useEffect(() => {
    if (!menu) return;
    const onMouseDown = (e: MouseEvent) => {
      const el = menuRef.current;
      if (el && el.contains(e.target as Node)) return;
      dismiss();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") dismiss();
    };
    const onScroll = () => dismiss();
    const onResize = () => dismiss();
    // ``true`` capture so the click that opens another context menu
    // dismisses ours cleanly.
    window.addEventListener("mousedown", onMouseDown, true);
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("mousedown", onMouseDown, true);
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onResize);
    };
  }, [menu, dismiss]);

  if (!menu) return null;

  const href = menu.word ? mwDictionaryUrl(menu.word) : "";
  // No URL means the extracted word didn't survive the helper's
  // sanitisation (empty after trim). Shouldn't happen since we
  // check for ``word`` already — guard anyway.
  if (!href && !menu.tc) return null;

  const onLookup = (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (href) window.open(href, "_blank", "noopener,noreferrer");
    dismiss();
  };

  const onResolve = (accept: boolean) => (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (editor && menu.tc) {
      const chain = editor.chain().focus().setTextSelection(menu.tc);
      (accept ? chain.acceptChangesInSelection() : chain.rejectChangesInSelection()).run();
    }
    dismiss();
  };
  const itemCls =
    "w-full flex items-center gap-2 px-3 py-1.5 text-xs text-left text-slate-700 hover:bg-slate-100 focus:bg-slate-100 focus:outline-none cursor-pointer";

  return ReactDOM.createPortal(
    <div
      ref={menuRef}
      data-testid="mw-context-menu"
      role="menu"
      aria-label="Merriam-Webster lookup"
      className="fixed z-[90] min-w-[18rem] max-w-[22rem] rounded-md bg-white shadow-xl ring-1 ring-slate-200 py-1"
      style={{ left: `${menu.x}px`, top: `${menu.y}px` }}
      // Right-click on the menu itself must not open ANOTHER native
      // context menu over it.
      onContextMenu={(e) => e.preventDefault()}
    >
      {menu.tc && (
        <>
          <button
            type="button"
            role="menuitem"
            onClick={onResolve(true)}
            onMouseDown={(e) => e.stopPropagation()}
            data-testid="tc-context-accept"
            className={itemCls}
          >
            <Check className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
            <span>Accept change</span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={onResolve(false)}
            onMouseDown={(e) => e.stopPropagation()}
            data-testid="tc-context-reject"
            className={itemCls}
          >
            <X className="w-3.5 h-3.5 text-rose-600 shrink-0" />
            <span>Reject change</span>
          </button>
          {href && <div className="my-1 h-px bg-slate-100" />}
        </>
      )}
      {href && (
      <button
        type="button"
        role="menuitem"
        onClick={onLookup}
        // onMouseDown must stopPropagation so the global
        // dismiss-on-mousedown handler doesn't fire first and close
        // the menu before the click completes.
        onMouseDown={(e) => e.stopPropagation()}
        data-testid="mw-context-menu-lookup"
        className="w-full flex items-center gap-2 px-3 py-1.5 text-xs text-left text-slate-700 hover:bg-slate-100 focus:bg-slate-100 focus:outline-none cursor-pointer"
      >
        <ExternalLink className="w-3.5 h-3.5 text-slate-400 shrink-0" />
        <span className="truncate">{captionFor(menu.word)}</span>
      </button>
      )}
    </div>,
    document.body,
  );
}
