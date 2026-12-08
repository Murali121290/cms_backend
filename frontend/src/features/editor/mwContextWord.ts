/**
 * Word-extraction helpers for the Merriam-Webster context-menu lookup.
 *
 * Kept pure (no React, no ProseMirror imports) so both the TipTap
 * integration AND the unit tests can exercise the same functions.
 * The MW lookup URL builder lives next door in
 * ``@/features/language_edit/mwUrl``; we don't duplicate it here.
 */

/** Strip common surrounding punctuation from a candidate word. Leaves
 * interior apostrophes / hyphens intact so possessives (``nurse's``)
 * and hyphenated compounds (``ad-hoc``) survive. Trailing
 * ``'s`` possessive is NOT stripped — MW's search redirects the
 * possessive to the base entry, and leaving the exact token in the
 * URL lets the reviewer verify they looked up the thing they
 * clicked. */
export function stripSurroundingPunctuation(raw: string): string {
  if (!raw) return "";
  // ``\p{P}`` = any Unicode punctuation; ``\p{S}`` catches the stray
  // symbol glyphs (§, ©) that crop up in medical copy. Trim both.
  return raw.replace(/^[\p{P}\p{S}\s]+|[\p{P}\p{S}\s]+$/gu, "");
}

/** Words include letters, digits, apostrophes (straight + curly) and
 * hyphens. Whitespace and other punctuation break words. ``u``
 * (Unicode) + ``\p{L}\p{N}`` picks up medical terms with diacritics
 * (``café``) and non-Latin scripts without us enumerating ranges. */
const _WORD_RE = /[\p{L}\p{N}][\p{L}\p{N}'’\-]*[\p{L}\p{N}]|[\p{L}\p{N}]/gu;

/** Find the word containing position ``offset`` inside ``text``. Returns
 * ``""`` when the offset lies on whitespace / punctuation between
 * words (so the caller falls back to the native context menu). */
export function pickWordAtOffset(text: string, offset: number): string {
  if (!text || offset < 0 || offset > text.length) return "";
  _WORD_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = _WORD_RE.exec(text)) !== null) {
    const start = match.index;
    const end = start + match[0].length;
    // Right-clicking AT a word boundary counts as "on the word":
    // ``offset === end`` is inclusive so clicking immediately after
    // the last letter still picks up the word. Same for ``start`` at
    // the leading edge.
    if (offset >= start && offset <= end) {
      return stripSurroundingPunctuation(match[0]);
    }
    // ``exec`` on a global regex advances lastIndex; break early
    // once we've passed the offset so we don't scan the rest of
    // the paragraph.
    if (start > offset) break;
  }
  return "";
}

/** Caption rendered in the menu item. Truncates long compounds so the
 * menu stays a sane width while still showing enough context to
 * confirm what's being looked up. */
export function captionFor(word: string): string {
  if (!word) return "Look up in Merriam-Webster";
  const display = word.length > 32 ? word.slice(0, 32) + "…" : word;
  return `Look up “${display}” in Merriam-Webster`;
}
