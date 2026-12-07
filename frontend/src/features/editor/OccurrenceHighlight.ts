import { Extension } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

export interface Occurrence {
  para_index: number;
  match_start: number;
  match_end: number;
  surface: string;
  category?: string;
  in_stylesheet?: boolean;
}

/** Where one occurrence landed in the document (absolute PM positions). */
export interface OccurrencePlacement {
  occIndex: number;
  from: number;
  to: number;
}

interface OccurrencePluginState {
  decorations: DecorationSet;
  occurrences: Occurrence[];
  selectedIndex: number;
  // Whitelist of occurrence categories whose decorations should be painted.
  // ``null`` means "no filter" (every occurrence is decorated — the behaviour
  // before category-aware filtering existed). An empty array hides every
  // finding decoration (used by the Comments / Rules tabs which have no
  // occurrence-backed highlights of their own).
  allowedCategories: string[] | null;
  // Placement of EVERY occurrence (category filter is applied only when
  // decorations are built), so switching tabs or selecting a card rebuilds
  // decorations without re-matching against the document.
  placements: OccurrencePlacement[];
  // True when the document changed since ``placements`` were computed. While
  // stale, placements/decorations are position-mapped through each edit and a
  // debounced full recompute is scheduled by the plugin view.
  stale: boolean;
}

interface BlockInfo {
  pos: number;
  size: number;
  text: string;
  paraIdx: number | null;
}

/** Idle time after the last edit before highlights are re-matched. */
const RECOMPUTE_DEBOUNCE_MS = 300;

export const occurrenceHighlightKey = new PluginKey<OccurrencePluginState>("occurrenceHighlight");

function collectBlocks(doc: PMNode): BlockInfo[] {
  const blocks: BlockInfo[] = [];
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
  return blocks;
}

/**
 * Map each occurrence to the best matching block using content-based and
 * paragraph-distance scoring (score = paraDistance * 1000 + offset distance;
 * lowest wins, ties go to the earliest block).
 *
 * Blocks are visited nearest-paragraph-first and the search stops once no
 * remaining block can beat (or tie) the best score, so an occurrence found in
 * its own paragraph costs O(log n) instead of a scan over every block. The
 * result is identical to a full left-to-right scan.
 *
 * Occurrences whose match lies inside a track-changes ``del`` mark get no
 * placement (decorating deleted text breaks ProseMirror DOM diffing).
 */
export function computeOccurrencePlacements(
  doc: PMNode,
  occurrences: Occurrence[],
): OccurrencePlacement[] {
  const blocks = collectBlocks(doc);
  const n = blocks.length;
  // Distance key per block: data-para-idx when present, else sequential index.
  const keys = blocks.map((b, i) => (b.paraIdx !== null ? b.paraIdx : i));
  const order = keys.map((_, i) => i).sort((a, b) => keys[a] - keys[b] || a - b);
  const sortedKeys = order.map((i) => keys[i]);

  const placements: OccurrencePlacement[] = [];

  occurrences.forEach((occ, occIndex) => {
    if (!occ.surface) return;
    const target = occ.para_index;

    // Lower bound of ``target`` in sortedKeys.
    let lo = 0;
    let hi = n;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (sortedKeys[mid] < target) lo = mid + 1;
      else hi = mid;
    }
    let left = lo - 1;
    let right = lo;

    let bestBlockIdx = -1;
    let bestScore = Infinity;
    let bestMatchStart = -1;

    while (left >= 0 || right < n) {
      let blockIdx: number;
      const dLeft = left >= 0 ? Math.abs(sortedKeys[left] - target) : Infinity;
      const dRight = right < n ? Math.abs(sortedKeys[right] - target) : Infinity;
      if (right >= n || (left >= 0 && dLeft <= dRight)) {
        blockIdx = order[left--];
      } else {
        blockIdx = order[right++];
      }
      const paraDistance = Math.abs(keys[blockIdx] - target);
      // Every block still unvisited is at least this far away, so its score
      // is >= paraDistance * 1000 and cannot beat or tie the best.
      if (paraDistance * 1000 > bestScore) break;

      const block = blocks[blockIdx];
      if (!block.text || !block.text.includes(occ.surface)) continue;

      // Check exact match_start first
      let matchPos = -1;
      if (
        occ.match_start >= 0 &&
        occ.match_start + occ.surface.length <= block.text.length &&
        block.text.substring(occ.match_start, occ.match_start + occ.surface.length) === occ.surface
      ) {
        matchPos = occ.match_start;
      } else {
        // Find all occurrences in block.text and pick closest to occ.match_start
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
        if (score < bestScore || (score === bestScore && blockIdx < bestBlockIdx)) {
          bestScore = score;
          bestBlockIdx = blockIdx;
          bestMatchStart = matchPos;
        }
      }
    }

    if (bestBlockIdx === -1 || bestMatchStart === -1) return;
    const matchedBlock = blocks[bestBlockIdx];
    const nodeStart = matchedBlock.pos + 1;
    const from = nodeStart + bestMatchStart;
    const to = from + occ.surface.length;
    if (from < nodeStart || to > nodeStart + matchedBlock.size) return;

    let hasDelMark = false;
    doc.nodesBetween(from, to, (nd) => {
      if (nd.marks && nd.marks.some((m) => m.type.name === "del")) {
        hasDelMark = true;
      }
    });
    if (hasDelMark) return;

    placements.push({ occIndex, from, to });
  });

  placements.sort((a, b) => a.from - b.from || a.to - b.to);
  return placements;
}

function buildDecorations(
  doc: PMNode,
  placements: OccurrencePlacement[],
  occurrences: Occurrence[],
  selectedIndex: number,
  allowedCategories: string[] | null,
): DecorationSet {
  // `null` disables filtering entirely so the "All" tab keeps the pre-filter
  // behaviour verbatim. An empty whitelist ⇒ no occurrence ever passes (used
  // by Comments / Rules tabs). Occurrences without a category (e.g.
  // stylesheet term highlights) hide when any specific whitelist is active.
  const allowedSet = allowedCategories ? new Set(allowedCategories) : null;
  const decorations: Decoration[] = [];
  for (const p of placements) {
    const occ = occurrences[p.occIndex];
    if (!occ) continue;
    if (allowedSet && (!occ.category || !allowedSet.has(occ.category))) continue;
    const isSelected = p.occIndex === selectedIndex;
    const classes = ["occurrence-highlight"];
    if (isSelected) {
      classes.push("occurrence-highlight-selected");
    }
    if (occ.in_stylesheet) {
      classes.push(isSelected ? "occurrence-stylesheet-selected" : "occurrence-stylesheet");
    } else if (occ.category) {
      classes.push(`occurrence-${occ.category}`);
      if (isSelected) {
        classes.push(`occurrence-${occ.category}-selected`);
      }
    }
    decorations.push(
      Decoration.inline(p.from, p.to, {
        class: classes.join(" "),
        title: `${occ.category || "Finding"}: ${occ.surface}`,
        "data-occ-index": String(p.occIndex),
      })
    );
  }
  // ProseMirror REQUIRES decorations sorted by start position; placements
  // are already sorted.
  return DecorationSet.create(doc, decorations);
}

export const OccurrenceHighlight = Extension.create({
  name: "occurrenceHighlight",

  addStorage() {
    return {
      occurrences: [] as Occurrence[],
      selectedIndex: -1,
      onOccurrenceClick: null as ((index: number) => void) | null,
      // Mirrors the plugin-state field; used by the apply() fallback path
      // that re-seeds state from storage when an unrelated transaction
      // triggers recompute without a meta payload.
      allowedCategories: null as string[] | null,
    };
  },

  addProseMirrorPlugins() {
    const extension = this;

    return [
      new Plugin<OccurrencePluginState>({
        key: occurrenceHighlightKey,
        state: {
          init() {
            return {
              decorations: DecorationSet.empty,
              occurrences: [] as Occurrence[],
              selectedIndex: -1,
              allowedCategories: null as string[] | null,
              placements: [],
              stale: false,
            };
          },
          apply(tr, pluginState, _oldState, newState) {
            const meta = tr.getMeta(occurrenceHighlightKey) || tr.getMeta("occurrenceHighlight");
            let occurrences = pluginState?.occurrences || extension.storage.occurrences || [];
            let selectedIndex = pluginState?.selectedIndex ?? extension.storage.selectedIndex ?? -1;
            let allowedCategories: string[] | null =
              pluginState?.allowedCategories !== undefined
                ? pluginState.allowedCategories
                : (extension.storage.allowedCategories ?? null);
            let occurrencesChanged = false;
            let viewChanged = false; // selection / category filter only
            let forceRecompute = false;

            if (meta) {
              if (meta.recompute) forceRecompute = true;
              if (meta.occurrences !== undefined && meta.occurrences !== occurrences) {
                occurrences = meta.occurrences;
                occurrencesChanged = true;
              }
              if (meta.selectedIndex !== undefined && meta.selectedIndex !== selectedIndex) {
                selectedIndex = meta.selectedIndex;
                viewChanged = true;
              }
              // `null` is a valid payload ("show everything"), so key off
              // property presence rather than truthiness. Reference compare
              // is enough because the page wraps the array in useMemo keyed
              // on the active category tab.
              if (
                Object.prototype.hasOwnProperty.call(meta, "allowedCategories") &&
                meta.allowedCategories !== allowedCategories
              ) {
                allowedCategories = meta.allowedCategories ?? null;
                viewChanged = true;
              }
            } else if (
              extension.storage.occurrences &&
              extension.storage.occurrences.length > 0 &&
              extension.storage.occurrences !== occurrences
            ) {
              occurrences = extension.storage.occurrences;
              selectedIndex = extension.storage.selectedIndex ?? -1;
              allowedCategories = extension.storage.allowedCategories ?? null;
              occurrencesChanged = true;
            }

            if (!occurrences || occurrences.length === 0) {
              if (pluginState && pluginState.occurrences.length === 0 && !occurrencesChanged) {
                return pluginState;
              }
              return {
                decorations: DecorationSet.empty,
                occurrences: [],
                selectedIndex: -1,
                allowedCategories,
                placements: [],
                stale: false,
              };
            }

            const wasStale = pluginState?.stale ?? false;

            // Full re-match: new findings, an explicit (debounced) recompute,
            // or any page-driven update arriving while positions are stale.
            if (occurrencesChanged || forceRecompute || (wasStale && meta) || !pluginState) {
              const placements = computeOccurrencePlacements(newState.doc, occurrences);
              return {
                decorations: buildDecorations(newState.doc, placements, occurrences, selectedIndex, allowedCategories),
                occurrences,
                selectedIndex,
                allowedCategories,
                placements,
                stale: false,
              };
            }

            if (tr.docChanged) {
              // Typing / replacing: keep highlights attached to their text by
              // mapping positions, and let the plugin view schedule a full
              // re-match once the user pauses.
              const placements: OccurrencePlacement[] = [];
              for (const p of pluginState.placements) {
                const from = tr.mapping.map(p.from, 1);
                const to = tr.mapping.map(p.to, -1);
                if (to > from) placements.push({ occIndex: p.occIndex, from, to });
              }
              const decorations = viewChanged
                ? buildDecorations(newState.doc, placements, occurrences, selectedIndex, allowedCategories)
                : pluginState.decorations.map(tr.mapping, tr.doc);
              return {
                decorations,
                occurrences,
                selectedIndex,
                allowedCategories,
                placements,
                stale: true,
              };
            }

            if (viewChanged) {
              // Only the selected card or the category tab changed: restyle
              // from cached placements, no document scan.
              return {
                ...pluginState,
                selectedIndex,
                allowedCategories,
                decorations: buildDecorations(
                  newState.doc, pluginState.placements, occurrences, selectedIndex, allowedCategories,
                ),
              };
            }

            return pluginState;
          },
        },
        view() {
          let timer: ReturnType<typeof setTimeout> | null = null;
          return {
            update(view, prevState) {
              const st = occurrenceHighlightKey.getState(view.state);
              if (!st?.stale) return;
              // Restart the idle timer on every document change.
              if (view.state.doc === prevState.doc && timer) return;
              if (timer) clearTimeout(timer);
              timer = setTimeout(() => {
                timer = null;
                if ((view as any).isDestroyed) return;
                const cur = occurrenceHighlightKey.getState(view.state);
                if (!cur?.stale) return;
                view.dispatch(view.state.tr.setMeta(occurrenceHighlightKey, { recompute: true }));
              }, RECOMPUTE_DEBOUNCE_MS);
            },
            destroy() {
              if (timer) clearTimeout(timer);
              timer = null;
            },
          };
        },
        props: {
          decorations(state) {
            const pluginState = occurrenceHighlightKey.getState(state);
            return pluginState?.decorations ?? DecorationSet.empty;
          },
          handleClick(_view, _pos, event) {
            // NOTE: can't read the occ index from `deco.spec` — Decoration.inline
            // stores its 3rd argument in `type.attrs` (DOM attrs), and the real
            // `spec` object is empty unless an explicit 4th argument is passed.
            // Walk up the clicked DOM target to find the data-occ-index attribute.
            const cb = extension.storage.onOccurrenceClick;
            if (!cb) return false;
            const target = event?.target as HTMLElement | null;
            const el = target?.closest?.("[data-occ-index]") as HTMLElement | null;
            if (!el) return false;
            const idxStr = el.getAttribute("data-occ-index");
            if (idxStr == null) return false;
            const idx = parseInt(idxStr, 10);
            if (!Number.isFinite(idx)) return false;
            cb(idx);
            return true;
          },
        },
      }),
    ];
  },
});
