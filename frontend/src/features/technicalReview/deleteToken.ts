/**
 * Marker for "replace with nothing" (delete the text) on the review pages.
 *
 * An empty replacement string already means "no custom replacement, use the default" in
 * the review state, so a deletion needs its own value. Handlers turn it into an empty
 * replacement with `deleteText: true` when applying.
 */
export const DELETE_REPLACEMENT = "⁣__delete__";

export function isDeleteReplacement(value: string | null | undefined): boolean {
  return value === DELETE_REPLACEMENT;
}
