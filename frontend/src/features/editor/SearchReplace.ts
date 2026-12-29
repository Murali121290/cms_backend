import { Extension } from "@tiptap/core";
import { Plugin, PluginKey, Selection } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { trackedReplace } from "./trackedReplace";

declare module '@tiptap/core' {
  interface Commands<ReturnType> {
    searchReplace: {
      setSearchTerm: (term: string) => ReturnType;
      findNext: () => ReturnType;
      findPrev: () => ReturnType;
      replaceCurrent: (text: string) => ReturnType;
      replaceAll: (text: string) => ReturnType;
      setWholeWord: (enabled: boolean) => ReturnType;
      setRegexMode: (enabled: boolean) => ReturnType;
      setCaseSensitive: (enabled: boolean) => ReturnType;
      setSearchScope: (
        scope: SearchScope,
        range?: { from: number; to: number } | null
      ) => ReturnType;
      setSearchDirection: (direction: SearchDirection) => ReturnType;
      applySearchPattern: (preset: SearchPatternPreset) => ReturnType;
      findEmptyParagraphs: () => ReturnType;
      setFormatFilter: (filter: FormatFilter | null) => ReturnType;
    }
  }
}

export type SearchScope = "document" | "selection";
export type SearchDirection = "forward" | "backward";

/**
 * Formatting attributes a search can filter on. Every true entry is a
 * REQUIRED mark — the filter ANDs the entries together (so passing
 * ``{bold: true, italic: true}`` only matches text runs that carry BOTH
 * marks, matching Word's Find > Format > Font behaviour).
 *
 * Format filtering reads marks from the ProseMirror text nodes so the
 * highlighted ranges match the authoritative document model, not the
 * rendered HTML (which can wrap/split identical marks into different
 * <strong>/<b> tags for the same logical bold run).
 */
export type FormatFilter = {
  bold?: boolean;
  italic?: boolean;
  superscript?: boolean;
  subscript?: boolean;
};

export function isFormatFilterActive(filter: FormatFilter | null): boolean {
  if (!filter) return false;
  return !!(filter.bold || filter.italic || filter.superscript || filter.subscript);
}
/**
 * The five quick-pattern presets exposed in the UI. Each one maps to a
 * plain regular expression (``PATTERN_PRESETS`` below). ``empty-paragraphs``
 * is special-cased by ``findEmptyParagraphs`` — it is not a text regex
 * but a node-level scan, since an empty textblock contains no characters
 * for a regex to match against.
 */
export type SearchPatternPreset =
  | "multiple-spaces"
  | "repeated-words"
  | "tab-characters"
  | "empty-paragraphs"
  | "repeated-punctuation";

/**
 * Regex sources for the non-empty-paragraph presets. Kept at module scope
 * so the UI can reach the same strings for preview / display without
 * duplicating them. ``empty-paragraphs`` has no entry because it is a
 * node-level scan, not a text regex.
 */
export const PATTERN_PRESET_REGEX: Record<
  Exclude<SearchPatternPreset, "empty-paragraphs">,
  string
> = {
  // Two-or-more consecutive spaces. Greedy so a single highlight spans
  // the whole run rather than overlapping 2-char slices.
  "multiple-spaces": "  +",
  // A word immediately followed by the same word (case-insensitive is
  // handled by the Match-case toggle; backreference \1 enforces identity).
  "repeated-words": "\\b(\\w+)\\s+\\1\\b",
  // Literal TAB character.
  "tab-characters": "\\t",
  // Two-or-more of the same sentence-terminal or clause punctuation.
  "repeated-punctuation": "([.!?,;:])\\1+",
};

export const searchReplaceKey = new PluginKey("searchReplace");

export interface SearchReplaceResult {
  from: number;
  to: number;
  // When regex mode is on, captured groups are retained so Save-as-rule
  // can preview the first match with its \1, \2 ... expansion.
  groups?: string[];
}

const scrollToPos = (view: any, pos: number) => {
  try {
    const domInfo = view.domAtPos(pos);
    const el = domInfo.node.nodeType === Node.TEXT_NODE
      ? domInfo.node.parentElement
      : (domInfo.node as Element);
    el?.scrollIntoView({ behavior: "smooth", block: "center" });
  } catch (e) {
    // ignore
  }
};

/**
 * Build the search regex. In literal mode the term is escaped; in regex
 * mode it is compiled raw and ``error`` captures any SyntaxError so the
 * UI can show it inline without the extension throwing on every keystroke.
 */
/**
 * Word-style search shorthands the user can type into the search box
 * even when Regex mode is OFF. Each entry maps the literal source (e.g.
 * ``^#`` — Word's "any digit") to the regex equivalent. Applied AFTER
 * the term is regex-escaped so an unrelated ``^`` or ``#`` elsewhere in
 * the query keeps its literal meaning; only the exact escape sequence
 * (``\^#`` after escaping) is swapped to the intended regex class.
 */
const WORD_ESCAPE_CODES: Array<{ escaped: RegExp; replacement: string }> = [
  // ``^#`` → one or more digits, so a run like ``2026`` lights up as a
  // single highlight rather than four adjacent 1-char highlights.
  { escaped: /\\\^#/g, replacement: "\\d+" },
];

function applyWordEscapes(escapedTerm: string): string {
  let out = escapedTerm;
  for (const { escaped, replacement } of WORD_ESCAPE_CODES) {
    out = out.replace(escaped, replacement);
  }
  return out;
}

/**
 * A space in a plain (non-regex) search matches any space-like character:
 * documents hold non-breaking / thin / narrow spaces (older typing, Word),
 * and "human immunodeficiency" typed with normal spaces must still find them.
 */
export const ANY_SPACE_CLASS = "[ \\u00a0\\u2002\\u2003\\u2007\\u2008\\u2009\\u200a\\u202f]";
const SPACE_IN_TERM = /[ \u00a0\u2002\u2003\u2007\u2008\u2009\u200a\u202f]/g;

function buildRegex(
  term: string,
  opts: { regexMode: boolean; wholeWord: boolean; caseSensitive: boolean }
): { regex: RegExp | null; error: string | null } {
  if (!term) return { regex: null, error: null };
  try {
    let pattern: string;
    if (opts.regexMode) {
      pattern = opts.wholeWord ? `\\b(?:${term})\\b` : term;
    } else {
      const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const withCodes = applyWordEscapes(escaped).replace(SPACE_IN_TERM, ANY_SPACE_CLASS);
      pattern = opts.wholeWord ? `\\b${withCodes}\\b` : withCodes;
    }
    const flags = opts.caseSensitive ? "g" : "gi";
    return { regex: new RegExp(pattern, flags), error: null };
  } catch (err: any) {
    return { regex: null, error: err?.message ?? "Invalid regex" };
  }
}

/**
 * Walk the document and return every contiguous text range whose nodes
 * carry ALL marks required by ``filter``. Each matching text node is
 * merged with its neighbour when they live in the same textblock and
 * sit at adjacent ProseMirror positions, so a long bold run split into
 * several text nodes (by a highlight, a tracked-change mark, or an
 * inline math node that broke the run) still produces ONE highlight
 * span, not many.
 *
 * Reads from the ProseMirror doc model rather than the rendered HTML:
 * (a) semantic marks (``bold`` / ``italic`` / ``superscript`` /
 * ``subscript``) are canonical here, whereas the DOM may render the
 * same mark with different tag names (``<strong>`` vs ``<b>``); and
 * (b) non-text inline nodes (images, math) are naturally skipped.
 */
function collectFormatRanges(
  doc: any,
  filter: FormatFilter,
): SearchReplaceResult[] {
  const required: string[] = [];
  if (filter.bold) required.push("bold");
  if (filter.italic) required.push("italic");
  if (filter.superscript) required.push("superscript");
  if (filter.subscript) required.push("subscript");
  if (required.length === 0) return [];

  const out: SearchReplaceResult[] = [];
  let current: SearchReplaceResult | null = null;
  const flush = () => {
    if (current) {
      out.push(current);
      current = null;
    }
  };

  doc.descendants((node: any, pos: number) => {
    if (node.isTextblock) {
      // A new textblock breaks contiguity even if its first text node
      // happens to carry the same marks as the previous block's last.
      flush();
      return true;
    }
    if (!node.isText || !node.text) {
      flush();
      return false;
    }
    const names: Set<string> = new Set(
      node.marks.map((m: any) => m.type.name),
    );
    const matches = required.every((n) => names.has(n));
    if (!matches) {
      flush();
      return false;
    }
    const from = pos;
    const to = pos + node.nodeSize;
    if (current && current.to === from) {
      current.to = to;
    } else {
      flush();
      current = { from, to };
    }
    return false;
  });
  flush();
  return out;
}

export const SearchReplace = Extension.create({
  name: "searchReplace",

  addStorage() {
    return {
      searchTerm: "",
      results: [] as SearchReplaceResult[],
      activeIndex: -1,
      caseSensitive: false,
      wholeWord: false,
      regexMode: false,
      error: null as string | null,
      // Scope defaults to the whole document. When the user picks
      // "In Selection", the current editor selection is snapshotted
      // into ``scopeFrom`` / ``scopeTo`` and ``runSearch`` filters
      // results to that range. Note: subsequent Replace / Replace All
      // calls may shift later positions — the snapshot is refreshed by
      // the UI if the user re-toggles.
      scope: "document" as SearchScope,
      scopeFrom: null as number | null,
      scopeTo: null as number | null,
      // Direction only affects two things: which match is selected as
      // the initial activeIndex after ``setSearchTerm`` and which way
      // the Enter key moves when wired through the UI. Both findNext
      // and findPrev remain always available independent of direction.
      direction: "forward" as SearchDirection,
      // When set, ``findEmptyParagraphs`` writes zero-width results
      // and the decoration plugin renders a ``search-result-empty``
      // node-level highlight instead of the usual inline decoration.
      emptyParagraphMode: false,
      // Formatting filter — bold / italic / superscript / subscript.
      // When any entry is true the search runner adds a mark-based
      // pass: if ``searchTerm`` is also set, matches are intersected
      // with the format ranges; if the term is empty the format
      // ranges ARE the results so the user can navigate the formatted
      // runs directly, Word-style.
      formatFilter: null as FormatFilter | null,
    };
  },

  addCommands() {
    return {
      setSearchTerm: (term: string) => ({ state, dispatch }) => {
        const storage = this.storage;
        storage.searchTerm = term;
        storage.results = [];
        storage.activeIndex = -1;
        storage.error = null;
        // A regular text search leaves the empty-paragraph bucket
        // behind. Without this reset, an old ``findEmptyParagraphs``
        // run would keep its zero-width decorations showing.
        storage.emptyParagraphMode = false;

        // Format-only path: no text term + at least one active
        // formatting attribute → emit every contiguous mark run as a
        // result. Lets the reviewer navigate ``find all bold text``
        // without typing anything.
        const formatActive = isFormatFilterActive(storage.formatFilter);
        if (!term && formatActive) {
          const ranges = collectFormatRanges(state.doc, storage.formatFilter!);
          const scoped = filterByScope(
            ranges, storage.scope, storage.scopeFrom, storage.scopeTo,
          );
          storage.results = scoped;
          if (scoped.length > 0) {
            storage.activeIndex =
              storage.direction === "backward" ? scoped.length - 1 : 0;
          }
          if (dispatch) {
            dispatch(state.tr.setMeta("searchReplaceUpdate", true));
            if (scoped.length > 0 && storage.activeIndex !== -1) {
              const active = scoped[storage.activeIndex];
              const tr = state.tr.setSelection(
                Selection.near(state.tr.doc.resolve(active.from)),
              );
              dispatch(tr);
              setTimeout(() => scrollToPos(this.editor.view, active.from), 50);
            }
          }
          return true;
        }

        if (term) {
          const { regex, error } = buildRegex(term, {
            regexMode: !!storage.regexMode,
            wholeWord: !!storage.wholeWord,
            caseSensitive: !!storage.caseSensitive,
          });
          if (error) {
            storage.error = error;
          } else if (regex) {
            const results: SearchReplaceResult[] = [];
            // Hard safety cap — a careless `.*` in regex mode on a big doc
            // can produce tens of thousands of matches and lock the UI.
            const MAX_RESULTS = 5000;
            let aborted = false;

            // For each textblock, build a FLAT text buffer joining every
            // inline text child, plus a per-character ``pmPos`` map
            // translating flat-text indices back to ProseMirror positions.
            //
            // Running the regex against the flat buffer (rather than each
            // text node in isolation) lets a search phrase match ACROSS
            // text-node boundaries. Those boundaries appear whenever
            // inline marks differ — language-edit highlights,
            // OccurrenceHighlight decorations, bold/italic, tracked-
            // change ins/del marks, hard breaks, etc. Previously a phrase
            // like "psychiatric-mental health nurse practitioner" would
            // only match the subsequence that happened to live inside a
            // single run; after the fix every real occurrence is counted
            // regardless of how many marks split it.
            //
            // Non-text inline nodes (images, hard breaks, …) contribute a
            // single ``U+FFFC`` placeholder character to the buffer so
            // their ProseMirror position stays accounted for but the
            // regex won't accidentally match across them (image alt-text
            // or similar is not considered part of the surrounding text).
            state.doc.descendants((node, pos) => {
              if (aborted) return false;
              if (!node.isTextblock) return true;

              interface CharEntry { ch: string; pmPos: number; }
              const chars: CharEntry[] = [];
              let cursor = pos + 1; // first content position inside the block
              node.content.forEach((child) => {
                if (child.isText && child.text) {
                  const t = child.text;
                  for (let i = 0; i < t.length; i++) {
                    chars.push({ ch: t[i], pmPos: cursor + i });
                  }
                  cursor += t.length;
                } else {
                  // Non-text inline node; reserve one slot in the buffer.
                  chars.push({ ch: "￼", pmPos: cursor });
                  cursor += child.nodeSize;
                }
              });
              if (chars.length === 0) return false;

              const flatText = chars.map((c) => c.ch).join("");
              regex.lastIndex = 0;
              let match: RegExpExecArray | null;
              while ((match = regex.exec(flatText)) !== null) {
                if (match[0].length === 0) { regex.lastIndex++; continue; }
                const startChar = chars[match.index];
                const endChar = chars[match.index + match[0].length - 1];
                if (!startChar || !endChar) break;
                results.push({
                  from: startChar.pmPos,
                  to: endChar.pmPos + 1,
                  groups: match.slice(1),
                });
                if (results.length >= MAX_RESULTS) {
                  aborted = true;
                  break;
                }
              }

              // Already walked every inline child above — don't descend.
              return false;
            });

            // Format filter: when the user has required a formatting
            // attribute (bold / italic / sub / sup), keep only text
            // matches whose entire range sits inside a run carrying
            // ALL required marks. Done BEFORE the scope filter so a
            // scoped "N of M" count reflects both filters together.
            let filtered: SearchReplaceResult[] = results;
            if (formatActive) {
              const formatRanges = collectFormatRanges(
                state.doc, storage.formatFilter!,
              );
              filtered = results.filter((r) =>
                formatRanges.some((fr) => fr.from <= r.from && fr.to >= r.to),
              );
            }

            // Scope filter: when "In Selection" is active, keep only
            // the matches whose entire range sits inside the saved
            // selection snapshot. Done AFTER the full scan so the
            // match-count line still shows "N of M" against the full
            // scoped pool (not against the unfiltered universe).
            const scoped = filterByScope(
              filtered,
              storage.scope,
              storage.scopeFrom,
              storage.scopeTo,
            );

            storage.results = scoped;
            if (aborted) {
              storage.error = `Too many matches (showing first ${MAX_RESULTS}). Narrow the pattern.`;
            }
            if (scoped.length > 0) {
              // Direction = "backward" starts at the last match in the
              // scoped list so Shift+Enter / the Prev button steps
              // upward through the document first; forward starts at 0
              // for the usual "step down from the top" behaviour.
              storage.activeIndex =
                storage.direction === "backward" ? scoped.length - 1 : 0;
            }
          }
        }

        if (dispatch) {
          dispatch(state.tr.setMeta("searchReplaceUpdate", true));
        }

        if (storage.results.length > 0 && storage.activeIndex !== -1) {
          const active = storage.results[storage.activeIndex];
          if (dispatch) {
            const tr = state.tr.setSelection(
              Selection.near(state.tr.doc.resolve(active.from))
            );
            dispatch(tr);
            setTimeout(() => scrollToPos(this.editor.view, active.from), 50);
          }
        }

        return true;
      },

      setWholeWord: (enabled: boolean) => ({ dispatch }) => {
        const storage = this.storage;
        storage.wholeWord = !!enabled;
        if (storage.searchTerm) {
          this.editor.commands.setSearchTerm(storage.searchTerm);
        } else if (dispatch) {
          dispatch(this.editor.state.tr.setMeta("searchReplaceUpdate", true));
        }
        return true;
      },

      setRegexMode: (enabled: boolean) => ({ dispatch }) => {
        const storage = this.storage;
        storage.regexMode = !!enabled;
        if (storage.searchTerm) {
          this.editor.commands.setSearchTerm(storage.searchTerm);
        } else if (dispatch) {
          dispatch(this.editor.state.tr.setMeta("searchReplaceUpdate", true));
        }
        return true;
      },

      setCaseSensitive: (enabled: boolean) => ({ dispatch }) => {
        const storage = this.storage;
        storage.caseSensitive = !!enabled;
        if (storage.searchTerm) {
          this.editor.commands.setSearchTerm(storage.searchTerm);
        } else if (dispatch) {
          dispatch(this.editor.state.tr.setMeta("searchReplaceUpdate", true));
        }
        return true;
      },

      setFormatFilter:
        (filter: FormatFilter | null) =>
        ({ state, dispatch }) => {
          const storage = this.storage;
          storage.formatFilter = filter;
          // Re-run the pipeline so the results list reflects the new
          // filter. ``setSearchTerm`` re-enters the format-only vs
          // text+format branches correctly whether or not the search
          // term is empty, so it is the one re-entry point we need.
          this.editor.commands.setSearchTerm(storage.searchTerm);
          if (dispatch && !storage.searchTerm && !isFormatFilterActive(filter)) {
            // Both inputs cleared → tell the decoration plugin to
            // repaint (clear) in case a prior run left highlights on.
            dispatch(state.tr.setMeta("searchReplaceUpdate", true));
          }
          return true;
        },

      setSearchScope:
        (scope: SearchScope, range?: { from: number; to: number } | null) =>
        ({ state, dispatch }) => {
          const storage = this.storage;
          storage.scope = scope;
          if (scope === "selection") {
            // If the caller passed a range, use it. Otherwise snapshot
            // the current editor selection. An empty selection falls
            // back to "document" scope so the user is not stuck with a
            // zero-width filter that silently hides every match.
            let effective = range ?? null;
            if (!effective) {
              const sel = state.selection;
              if (!sel.empty) {
                effective = { from: sel.from, to: sel.to };
              }
            }
            if (effective && effective.to > effective.from) {
              storage.scopeFrom = effective.from;
              storage.scopeTo = effective.to;
            } else {
              storage.scope = "document";
              storage.scopeFrom = null;
              storage.scopeTo = null;
            }
          } else {
            storage.scopeFrom = null;
            storage.scopeTo = null;
          }
          if (storage.searchTerm) {
            this.editor.commands.setSearchTerm(storage.searchTerm);
          } else if (dispatch) {
            dispatch(state.tr.setMeta("searchReplaceUpdate", true));
          }
          return true;
        },

      setSearchDirection:
        (direction: SearchDirection) =>
        ({ state, dispatch }) => {
          const storage = this.storage;
          storage.direction = direction;
          // Direction never changes WHICH matches exist, only which
          // one is initially active. Re-running the search is only
          // needed so activeIndex flips sides; a tr.setMeta alone
          // would leave the UI pointing at the old match.
          if (storage.searchTerm && storage.results.length > 0) {
            storage.activeIndex =
              direction === "backward" ? storage.results.length - 1 : 0;
            if (dispatch) {
              const active = storage.results[storage.activeIndex];
              const tr = state.tr.setSelection(
                Selection.near(state.tr.doc.resolve(active.from)),
              );
              dispatch(tr.setMeta("searchReplaceUpdate", true));
              setTimeout(() => scrollToPos(this.editor.view, active.from), 50);
            }
          } else if (dispatch) {
            dispatch(state.tr.setMeta("searchReplaceUpdate", true));
          }
          return true;
        },

      applySearchPattern:
        (preset: SearchPatternPreset) =>
        () => {
          if (preset === "empty-paragraphs") {
            return this.editor.commands.findEmptyParagraphs();
          }
          const pattern = PATTERN_PRESET_REGEX[preset];
          if (!pattern) return false;
          // Presets are regular expressions, so we flip into regex
          // mode. Whole-word is cleared because the ``\b`` guards are
          // already baked into the presets that need them, and leaving
          // it on would wrap the whole pattern in another pair of
          // ``\b`` which silently breaks matches starting with ``\s``.
          this.storage.regexMode = true;
          this.storage.wholeWord = false;
          return this.editor.commands.setSearchTerm(pattern);
        },

      findEmptyParagraphs:
        () =>
        ({ state, dispatch }) => {
          const storage = this.storage;
          // Clear the regular-search bucket so the match count line
          // and decorations reflect the node-level scan instead.
          storage.searchTerm = "";
          storage.error = null;
          storage.emptyParagraphMode = true;
          const found: SearchReplaceResult[] = [];
          state.doc.descendants((node, pos) => {
            if (!node.isTextblock) return true;
            if (node.content.size === 0) {
              // Zero-width result at the first position inside the
              // empty block — ``scrollToPos`` can still resolve the
              // containing <p> and the node-level decoration lights up
              // the whole empty paragraph.
              found.push({ from: pos + 1, to: pos + 1 });
            }
            // Empty paragraphs can't contain more paragraphs, but we
            // still return false to match the regular-search traversal
            // shape (no nested inline walk needed).
            return false;
          });
          const scoped = filterByScope(
            found,
            storage.scope,
            storage.scopeFrom,
            storage.scopeTo,
          );
          storage.results = scoped;
          storage.activeIndex = scoped.length > 0 ? 0 : -1;
          if (dispatch) {
            if (scoped.length > 0) {
              const active = scoped[storage.activeIndex];
              const tr = state.tr.setSelection(
                Selection.near(state.tr.doc.resolve(active.from)),
              );
              dispatch(tr.setMeta("searchReplaceUpdate", true));
              setTimeout(() => scrollToPos(this.editor.view, active.from), 50);
            } else {
              dispatch(state.tr.setMeta("searchReplaceUpdate", true));
            }
          }
          return true;
        },

      findNext: () => ({ state, dispatch }) => {
        const storage = this.storage;
        if (storage.results.length === 0) return false;

        storage.activeIndex = (storage.activeIndex + 1) % storage.results.length;
        const active = storage.results[storage.activeIndex];

        if (dispatch) {
          const tr = state.tr.setSelection(
            Selection.near(state.tr.doc.resolve(active.from))
          );
          dispatch(tr.setMeta("searchReplaceUpdate", true));
          setTimeout(() => scrollToPos(this.editor.view, active.from), 50);
        }

        return true;
      },

      findPrev: () => ({ state, dispatch }) => {
        const storage = this.storage;
        if (storage.results.length === 0) return false;

        storage.activeIndex = (storage.activeIndex - 1 + storage.results.length) % storage.results.length;
        const active = storage.results[storage.activeIndex];

        if (dispatch) {
          const tr = state.tr.setSelection(
            Selection.near(state.tr.doc.resolve(active.from))
          );
          dispatch(tr.setMeta("searchReplaceUpdate", true));
          setTimeout(() => scrollToPos(this.editor.view, active.from), 50);
        }

        return true;
      },

      replaceCurrent: (text: string) => ({ state, dispatch }) => {
        const storage = this.storage;
        if (storage.results.length === 0 || storage.activeIndex === -1) return false;

        const active = storage.results[storage.activeIndex];
        // Regex mode supports $1, $2 ... backreferences via the captured
        // groups snapshot. Literal mode replaces verbatim.
        const replacement = storage.regexMode
          ? expandBackrefs(text, active.groups ?? [])
          : text;

        if (dispatch) {
          const tcStorage = (this.editor.storage as any)?.trackChanges;
          const tcOn = !!tcStorage?.enabled;
          const author = tcStorage?.author || "Unknown";
          const tr = state.tr;
          trackedReplace(tr, state.schema, active.from, active.to, replacement, {
            track: tcOn,
            author,
            changeId: crypto.randomUUID(),
          });
          dispatch(tr);
          const nextTerm = storage.searchTerm;
          this.editor.commands.setSearchTerm(nextTerm);
        }

        return true;
      },

      replaceAll: (text: string) => ({ state, dispatch }) => {
        const storage = this.storage;
        if (storage.results.length === 0) return false;

        if (dispatch) {
          const tcStorage = (this.editor.storage as any)?.trackChanges;
          const tcOn = !!tcStorage?.enabled;
          const author = tcStorage?.author || "Unknown";
          const tr = state.tr;
          const sorted = [...storage.results].sort((a, b) => b.from - a.from);
          sorted.forEach(res => {
            const replacement = storage.regexMode
              ? expandBackrefs(text, res.groups ?? [])
              : text;
            trackedReplace(tr, state.schema, res.from, res.to, replacement, {
              track: tcOn,
              author,
              changeId: crypto.randomUUID(),
            });
          });
          dispatch(tr);
          this.editor.commands.setSearchTerm("");
        }

        return true;
      },
    };
  },

  addProseMirrorPlugins() {
    const extension = this;

    return [
      new Plugin({
        key: searchReplaceKey,
        state: {
          init() {
            return DecorationSet.empty;
          },
          apply(tr, oldDeco, oldState, newState) {
            if (tr.docChanged || tr.getMeta("searchReplaceUpdate")) {
              const { results, activeIndex, emptyParagraphMode } = extension.storage;
              if (results.length === 0) {
                return DecorationSet.empty;
              }

              const decos = results.map((res: SearchReplaceResult, index: number) => {
                const active = index === activeIndex;
                if (emptyParagraphMode) {
                  // Node-level decoration on the containing textblock
                  // so the whole empty paragraph lights up. We resolve
                  // the parent of the zero-width position and attach
                  // the class to the paragraph node itself.
                  const $pos = newState.doc.resolve(res.from);
                  const blockStart = $pos.before($pos.depth);
                  const blockEnd = $pos.after($pos.depth);
                  const className = active
                    ? "search-result-empty-active"
                    : "search-result-empty";
                  return Decoration.node(blockStart, blockEnd, { class: className });
                }
                const className = active ? "search-result-active" : "search-result";
                return Decoration.inline(res.from, res.to, { class: className });
              });

              return DecorationSet.create(newState.doc, decos);
            }

            return oldDeco.map(tr.mapping, newState.doc);
          },
        },
        props: {
          decorations(state) {
            return searchReplaceKey.getState(state) || DecorationSet.empty;
          },
        },
      }),
    ];
  },
});

/** Expand ``$1``, ``$2`` ... in ``template`` using the given captured groups.
 * Wrap the whole pattern in a group and use ``$1`` if you want the full
 * match in the replacement — we don't support ``$&`` to keep semantics
 * aligned with Python ``re.Match.expand`` which is what the backend uses
 * when the rule later fires through the engine. */
function expandBackrefs(template: string, groups: string[]): string {
  return template.replace(/\$(\d{1,2})/g, (_m, key) => {
    const idx = parseInt(key, 10);
    if (Number.isNaN(idx) || idx < 1) return "";
    return groups[idx - 1] ?? "";
  });
}

/** Keep only the results that fall entirely inside the saved selection
 * range. When scope is ``"document"`` or the range is missing, pass
 * everything through unchanged — the filter is a no-op in that case so
 * the normal whole-document search path stays allocation-light. */
function filterByScope(
  results: SearchReplaceResult[],
  scope: SearchScope,
  from: number | null,
  to: number | null,
): SearchReplaceResult[] {
  if (scope !== "selection" || from == null || to == null) return results;
  return results.filter((r) => r.from >= from && r.to <= to);
}
