/**
 * Utilities for rendering a finding's replacement text in the review UI.
 *
 * Shared across the flat per-finding card in LanguageReviewPage and the
 * grouped AbbreviationGroupCard so every entry point renders the same
 * label when a workbook rule's suggestion is empty (deletion-only).
 *
 * Background:
 *   Workbook rows such as WC-079 ("very / really / extremely ...") and
 *   WC-080 ("basically / essentially / actually / literally / simply")
 *   mark the match for deletion by setting the replacement to the
 *   ``∅`` sentinel. The backend turns that into an empty-string
 *   suggestion. If the UI rendered the empty string directly, the
 *   diff would read ``basically →`` with nothing after the arrow,
 *   leaving the reviewer to guess the intended action.
 *
 * The transform is purely presentational — the underlying workbook
 * suggestion ("") is left untouched so Accept still removes the match.
 */

export interface ReplacementDisplay {
  /** True when the suggestion is empty (deletion-only). Lets the
   *  caller add an italic / neutral style so the label visually
   *  signals "action taken" rather than "text inserted". */
  isDeletion: boolean;
  /** What the diff-new span should show. */
  label: string;
}

/** Compute what to render for the "new" side of a diff.
 *
 *  * Non-empty suggestion → returned verbatim (still the real
 *    replacement; no cosmetic rewrite).
 *  * Empty / whitespace-only suggestion → ``Remove "<original>"``.
 *    Whitespace is trimmed for display so ``basically `` (with a
 *    trailing space the detection regex captured) reads as
 *    ``Remove "basically"`` rather than ``Remove "basically "``.
 */
export function computeReplacementDisplay(
  original: string | null | undefined,
  suggestion: string | null | undefined,
): ReplacementDisplay {
  const sug = (suggestion ?? '').trim()
  if (sug === '') {
    const orig = (original ?? '').trim() || '…'
    return { isDeletion: true, label: `Remove "${orig}"` }
  }
  return { isDeletion: false, label: suggestion ?? '' }
}
