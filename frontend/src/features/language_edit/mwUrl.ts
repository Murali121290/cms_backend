/**
 * Merriam-Webster URL helpers for the Language Review UI.
 *
 * Builds safe public dictionary URLs for a user-provided word. Key
 * properties:
 *
 *   - Uses ``encodeURIComponent`` so punctuation, non-ASCII characters,
 *     and whitespace never produce a malformed URL.
 *   - Strips leading / trailing whitespace before encoding so a
 *     cut-and-paste word with stray spaces still resolves cleanly.
 *   - NEVER includes the backend API key — these URLs are the public
 *     consumer dictionary pages, not the developer API.
 *   - Returns ``null`` for empty / whitespace-only input so the caller
 *     can suppress the link entirely (``<a>`` with no href is useless).
 */

const MW_DICTIONARY_BASE = "https://www.merriam-webster.com/dictionary/";
const MW_SEARCH_BASE = "https://www.merriam-webster.com/search?query=";

function _clean(word: string | null | undefined): string | null {
  if (!word) return null;
  const trimmed = String(word).trim();
  return trimmed.length > 0 ? trimmed : null;
}

/**
 * Direct dictionary entry URL for ``word``. Use this when the word is
 * likely to have a dictionary entry (e.g. a standard English word the
 * reviewer wants to check definition / etymology of). For misspelled
 * words MW's own server-side behavior redirects to the search page,
 * so this URL also works as a safe default.
 */
export function mwDictionaryUrl(word: string | null | undefined): string | null {
  const w = _clean(word);
  if (!w) return null;
  return MW_DICTIONARY_BASE + encodeURIComponent(w);
}

/**
 * Explicit search URL for ``word``. Returns results (and spelling
 * suggestions) when the dictionary has no exact entry. Used as the
 * fallback label in the UI when the finding carries no MW-confirmed
 * suggestions, hinting that MW likely doesn't have a direct entry.
 */
export function mwSearchUrl(word: string | null | undefined): string | null {
  const w = _clean(word);
  if (!w) return null;
  return MW_SEARCH_BASE + encodeURIComponent(w);
}
