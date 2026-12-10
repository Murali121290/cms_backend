// Case-conversion helpers for the Language Editor's inline edit popover.
//
// Invariant: these functions only change letter casing. Hyphens, apostrophes,
// spaces, and other punctuation in the input are preserved byte-for-byte so
// hyphenated compounds like `anti-anxiety`, `pre-intervention`, and
// `post-intervention` keep their structure across all three transforms.
//
// `toUpperCase()` / `toLowerCase()` are native JS and already case-only; they
// are re-exported here as named helpers so the three popover buttons go
// through one audited surface and the Vitest regression tests cover them
// together.

export function upperCase(s: string): string {
  return s.toUpperCase()
}

export function lowerCase(s: string): string {
  return s.toLowerCase()
}

// Title Case: capitalize each contiguous letter run's first letter and
// lowercase the rest. The regex matches letters + combining marks + apostrophe
// only — hyphens, en-dashes, non-breaking hyphens, spaces, and other
// punctuation are NOT part of a "word" and therefore survive unchanged, so
// `anti-anxiety` becomes `Anti-Anxiety` (two separate runs) rather than
// `Antianxiety`.
//
// Doesn't apply English small-word rules (and/of/the) — those vary by house
// style and belong in a separate rule, not in this generic transform.
export function toTitleCase(s: string): string {
  return s.replace(
    /\p{L}[\p{L}\p{M}']*/gu,
    w => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase()
  )
}

// Strip to the bare letter sequence (lowercase). Used only for the
// "same word, different structure" check in `applyCasePreservingStructure`.
function letterSignature(s: string): string {
  return (s.match(/\p{L}/gu) || []).join('').toLowerCase()
}

/**
 * Detect the casing pattern of `original` and apply the same pattern to
 * `suggestion` so a backend suggestion inherits the surface casing the
 * author chose. Returns `suggestion` unchanged when the original has no
 * letters (can't detect anything), or when its casing doesn't match one
 * of the four supported patterns (keeps the suggestion exactly as the
 * rule emitted it rather than guessing).
 *
 * Supported patterns, in priority order:
 *   1. UPPERCASE  — every letter is upper AND at least one letter
 *      ("THE ALL" → "ALL THE")
 *   2. lowercase  — every letter is lower
 *      ("the all" → "all the")
 *   3. Title Case — every whitespace-delimited word whose first letter
 *      is a letter starts with an uppercase letter, and the original
 *      has 2+ such words. Avoids false positives on single words where
 *      Sentence and Title case look identical ("All" could be either).
 *      ("The All" → "All The")
 *   4. Sentence   — first letter is upper, every remaining letter is
 *      lower. One-word originals ("The" → "All") also land here.
 *      ("The all" → "All the")
 *
 * Mixed-case originals ("iPhone", "McDonald", "preDi") fall through and
 * return `suggestion` untouched so we don't blindly reshape a word the
 * author deliberately styled.
 */
export function matchCasePattern(suggestion: string, original: string): string {
  if (!suggestion) return suggestion
  const letters = original.match(/\p{L}/gu) ?? []
  if (letters.length === 0) return suggestion

  const allUpper = letters.every((l) => l === l.toUpperCase() && l !== l.toLowerCase())
  const allLower = letters.every((l) => l === l.toLowerCase() && l !== l.toUpperCase())

  if (allUpper) return upperCase(suggestion)
  if (allLower) return lowerCase(suggestion)

  // Whitespace-delimited word-starts carrying a letter. ``\p{L}`` anchors
  // ignore punctuation prefixes like opening quotes.
  const words = original.split(/\s+/).filter(Boolean)
  const wordFirstLetters = words
    .map((w) => w.match(/\p{L}/u)?.[0])
    .filter((c): c is string => !!c)

  if (
    wordFirstLetters.length >= 2
    && wordFirstLetters.every((c) => c === c.toUpperCase() && c !== c.toLowerCase())
  ) {
    return toTitleCase(suggestion)
  }

  // Sentence case: the first letter in the original is upper and every
  // OTHER letter is lower. One-word originals ("All" → "All") also land
  // here because the Title-Case branch above required 2+ words.
  const firstLetter = letters[0]
  const firstIsUpper = firstLetter === firstLetter.toUpperCase() && firstLetter !== firstLetter.toLowerCase()
  const restAllLower = letters.slice(1).every((l) => l === l.toLowerCase())
  if (firstIsUpper && restAllLower) {
    // Rebuild the suggestion with its first letter upper, the rest lower.
    // Can't reuse ``toTitleCase`` here — it would upper-case every word.
    let seenFirst = false
    return suggestion.replace(/\p{L}/gu, (ch) => {
      if (!seenFirst) {
        seenFirst = true
        return ch.toUpperCase()
      }
      return ch.toLowerCase()
    })
  }

  return suggestion
}

// Apply a case transform while preserving the original word's structural
// characters (hyphens, apostrophes, spaces).
//
// Context: the Language Editor's house-style rules can emit a suggestion that
// drops punctuation — e.g. GP009 maps `non-nurturing` → `nonnurturing`. The
// popover prefills with that suggestion, so clicking UPPERCASE on the
// prefilled text would produce `NONNURTURING` and users perceive this as
// "uppercase removed the hyphen". That mental model is right: when the user
// re-cases a word, they expect its SHAPE to come back.
//
// Rule: if `current` is just a punctuation-stripped variant of `original`
// (same letter sequence, case-insensitive), apply the transform to `original`
// so hyphens/apostrophes/spaces survive. Otherwise the user is editing a
// genuinely different string (e.g. accepted a typo suggestion `received`
// over `recieved`) and we respect their input.
export function applyCasePreservingStructure(
  current: string,
  original: string | undefined | null,
  transform: (s: string) => string,
): string {
  const base =
    original && letterSignature(current) === letterSignature(original)
      ? original
      : current
  return transform(base)
}
