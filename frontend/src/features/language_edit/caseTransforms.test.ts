import { describe, it, expect } from 'vitest'
import {
  upperCase,
  lowerCase,
  toTitleCase,
  applyCasePreservingStructure,
  matchCasePattern,
} from './caseTransforms'

// User-reported bug: `anti-anxiety` -> UPPERCASE was producing `ANTIANXIETY`
// (hyphen stripped). These tests lock in the invariant that the three
// Language Editor case-conversion controls change letter case ONLY and
// preserve every other character of the input, including hyphens.

describe('caseTransforms — anti-anxiety regression', () => {
  it('UPPERCASE preserves the hyphen in anti-anxiety', () => {
    expect(upperCase('anti-anxiety')).toBe('ANTI-ANXIETY')
  })

  it('lowercase preserves the hyphen in ANTI-ANXIETY', () => {
    expect(lowerCase('ANTI-ANXIETY')).toBe('anti-anxiety')
  })

  it('Title Case preserves the hyphen in anti-anxiety -> Anti-Anxiety', () => {
    expect(toTitleCase('anti-anxiety')).toBe('Anti-Anxiety')
  })
})

describe('caseTransforms — hyphenated prefixes', () => {
  const samples: Array<[string, string, string, string]> = [
    // input, UPPER, lower, Title
    ['pre-intervention', 'PRE-INTERVENTION', 'pre-intervention', 'Pre-Intervention'],
    ['post-intervention', 'POST-INTERVENTION', 'post-intervention', 'Post-Intervention'],
    ['anti-anxiety', 'ANTI-ANXIETY', 'anti-anxiety', 'Anti-Anxiety'],
    ['non-invasive', 'NON-INVASIVE', 'non-invasive', 'Non-Invasive'],
    ['co-op', 'CO-OP', 'co-op', 'Co-Op'],
    ['self-anti-anxiety', 'SELF-ANTI-ANXIETY', 'self-anti-anxiety', 'Self-Anti-Anxiety'],
  ]
  for (const [input, upper, lower, title] of samples) {
    it(`${JSON.stringify(input)} transforms without losing any hyphen`, () => {
      expect(upperCase(input)).toBe(upper)
      expect(lowerCase(input)).toBe(lower)
      expect(toTitleCase(input)).toBe(title)
    })
  }
})

describe('caseTransforms — idempotence and round-trips', () => {
  it('UPPERCASE applied twice is a no-op on hyphenated terms', () => {
    expect(upperCase(upperCase('anti-anxiety'))).toBe('ANTI-ANXIETY')
  })

  it('lowercase applied twice is a no-op on hyphenated terms', () => {
    expect(lowerCase(lowerCase('anti-anxiety'))).toBe('anti-anxiety')
  })

  it('Title Case normalises any input casing of a hyphenated term', () => {
    expect(toTitleCase('anti-anxiety')).toBe('Anti-Anxiety')
    expect(toTitleCase('ANTI-ANXIETY')).toBe('Anti-Anxiety')
    expect(toTitleCase('Anti-Anxiety')).toBe('Anti-Anxiety')
    expect(toTitleCase('AnTi-AnXiEtY')).toBe('Anti-Anxiety')
  })
})

describe('caseTransforms — non-letter characters are preserved', () => {
  it('spaces survive each transform', () => {
    expect(upperCase('anti anxiety meds')).toBe('ANTI ANXIETY MEDS')
    expect(lowerCase('ANTI ANXIETY MEDS')).toBe('anti anxiety meds')
    expect(toTitleCase('anti anxiety meds')).toBe('Anti Anxiety Meds')
  })

  it('apostrophes stay inside the word for Title Case', () => {
    // Title Case keeps apostrophes as intra-word so possessives read naturally.
    expect(toTitleCase("o'brien")).toBe("O'brien")
    expect(upperCase("don't")).toBe("DON'T")
    expect(lowerCase("DON'T")).toBe("don't")
  })

  it('non-breaking hyphen (U+2011) is preserved', () => {
    const nbhyphen = 'anti‑anxiety'
    expect(upperCase(nbhyphen)).toBe('ANTI‑ANXIETY')
    expect(lowerCase('ANTI‑ANXIETY')).toBe('anti‑anxiety')
    expect(toTitleCase(nbhyphen)).toBe('Anti‑Anxiety')
  })

  it('en-dash (U+2013) between letter runs is preserved', () => {
    const endash = 'anti–anxiety'
    expect(upperCase(endash)).toBe('ANTI–ANXIETY')
    expect(lowerCase('ANTI–ANXIETY')).toBe('anti–anxiety')
    // En-dash is not part of a letter run, so Title Case treats the two sides
    // as separate words — exact same behaviour as a plain hyphen.
    expect(toTitleCase(endash)).toBe('Anti–Anxiety')
  })

  it('digits and other punctuation inside the input survive untouched', () => {
    expect(upperCase('covid-19')).toBe('COVID-19')
    expect(lowerCase('COVID-19')).toBe('covid-19')
    expect(toTitleCase('covid-19')).toBe('Covid-19')
  })

  it('Unicode letter + combining mark is preserved', () => {
    expect(upperCase('naïve')).toBe('NAÏVE')
    expect(lowerCase('NAÏVE')).toBe('naïve')
    expect(toTitleCase('naïve')).toBe('Naïve')
  })
})

describe('caseTransforms — empty and whitespace input', () => {
  it('empty string stays empty for all three', () => {
    expect(upperCase('')).toBe('')
    expect(lowerCase('')).toBe('')
    expect(toTitleCase('')).toBe('')
  })

  it('whitespace-only input is preserved', () => {
    expect(upperCase('   ')).toBe('   ')
    expect(lowerCase('   ')).toBe('   ')
    expect(toTitleCase('   ')).toBe('   ')
  })
})

describe('applyCasePreservingStructure — restores hyphens stripped by backend suggestions', () => {
  // Backend rule GP009 can emit a suggestion that drops the hyphen
  // (`non-nurturing` → `nonnurturing`). When the user clicks UPPERCASE on
  // the prefilled suggestion they expect the hyphen back.

  it('non-nurturing: UPPERCASE on `nonnurturing` yields `NON-NURTURING`', () => {
    expect(applyCasePreservingStructure('nonnurturing', 'non-nurturing', upperCase))
      .toBe('NON-NURTURING')
  })

  it('anti-anxiety: UPPERCASE on `antianxiety` yields `ANTI-ANXIETY`', () => {
    expect(applyCasePreservingStructure('antianxiety', 'anti-anxiety', upperCase))
      .toBe('ANTI-ANXIETY')
  })

  it('pre-intervention: UPPERCASE on `preintervention` yields `PRE-INTERVENTION`', () => {
    expect(applyCasePreservingStructure('preintervention', 'pre-intervention', upperCase))
      .toBe('PRE-INTERVENTION')
  })

  it('post-intervention: UPPERCASE on `postintervention` yields `POST-INTERVENTION`', () => {
    expect(applyCasePreservingStructure('postintervention', 'post-intervention', upperCase))
      .toBe('POST-INTERVENTION')
  })

  it('lowercase route: already-lower input stays with hyphen from original', () => {
    expect(applyCasePreservingStructure('NONNURTURING', 'non-nurturing', lowerCase))
      .toBe('non-nurturing')
  })

  it('Title Case restores hyphens', () => {
    expect(applyCasePreservingStructure('nonnurturing', 'non-nurturing', toTitleCase))
      .toBe('Non-Nurturing')
  })

  it('when input is a letter-identical variant with no original, falls back to input', () => {
    expect(applyCasePreservingStructure('nonnurturing', '', upperCase)).toBe('NONNURTURING')
    expect(applyCasePreservingStructure('nonnurturing', undefined, upperCase)).toBe('NONNURTURING')
    expect(applyCasePreservingStructure('nonnurturing', null, upperCase)).toBe('NONNURTURING')
  })

  it('when input and original are letter-different, respect the input', () => {
    // Typo correction: original `recieved` → suggestion `received`. User
    // clicks UPPERCASE on `received`; the result must NOT reach into the
    // original (which would say `RECIEVED` — reintroducing the typo).
    expect(applyCasePreservingStructure('received', 'recieved', upperCase))
      .toBe('RECEIVED')
  })

  it('restores the hyphen even if the user hand-edits the suggestion', () => {
    // User cleared the input and retyped the stripped form by hand.
    // Still the same letter sequence as original → UPPERCASE should re-add
    // the hyphen.
    expect(applyCasePreservingStructure('NonNurturing', 'non-nurturing', upperCase))
      .toBe('NON-NURTURING')
  })

  it('idempotence: UPPERCASE twice yields the same hyphenated form', () => {
    const once = applyCasePreservingStructure('nonnurturing', 'non-nurturing', upperCase)
    const twice = applyCasePreservingStructure(once, 'non-nurturing', upperCase)
    expect(twice).toBe('NON-NURTURING')
  })

  it('does not inject hyphens the original did not have', () => {
    // Original was plain, suggestion is a fresh typing. UPPERCASE should
    // not fabricate structure.
    expect(applyCasePreservingStructure('hello', 'hello', upperCase)).toBe('HELLO')
  })

  it('replacement length differs from original: letter signature still drives the lookup', () => {
    // Suggestion added characters the original didn't have (e.g. an edit
    // that changes letters). The signatures differ → apply transform to
    // the input only, don't try to overlay original.
    expect(applyCasePreservingStructure('nonnurtured', 'non-nurturing', upperCase))
      .toBe('NONNURTURED')
  })
})

describe('matchCasePattern — reshape a suggestion to the original casing', () => {
  // User-reported bug: original "The all", backend suggestion "all the"
  // was prefilling the Replace-with field verbatim. The popover now
  // mirrors the original's casing pattern onto the suggestion so the
  // reviewer sees a sentence-cased "All the" instead.

  it('sentence case: "The all" → "All the"', () => {
    expect(matchCasePattern('all the', 'The all')).toBe('All the')
  })

  it('lowercase: "the all" → "all the"', () => {
    expect(matchCasePattern('All THE', 'the all')).toBe('all the')
  })

  it('UPPERCASE: "THE ALL" → "ALL THE"', () => {
    expect(matchCasePattern('all the', 'THE ALL')).toBe('ALL THE')
  })

  it('Title Case (2+ words): "The All" → "All The"', () => {
    expect(matchCasePattern('all the', 'The All')).toBe('All The')
  })

  it('multi-word Title Case: "First Second Third" reshapes all-lower suggestion', () => {
    expect(matchCasePattern('third second first', 'First Second Third')).toBe('Third Second First')
  })

  it('single-word original with initial cap is Sentence, not Title', () => {
    // One-word original "All" could be either, but the Title-Case branch
    // requires 2+ words, so "all" → "All" via the Sentence-case branch.
    expect(matchCasePattern('xyz', 'All')).toBe('Xyz')
  })

  it('preserves the suggestion when the original is mixed case ("iPhone")', () => {
    // No clean pattern matches — don't guess.
    expect(matchCasePattern('smartphone', 'iPhone')).toBe('smartphone')
    expect(matchCasePattern('smartphone', 'McDonald')).toBe('smartphone')
  })

  it('original with no letters leaves the suggestion untouched', () => {
    expect(matchCasePattern('hello', '123 — !!')).toBe('hello')
    expect(matchCasePattern('hello', '')).toBe('hello')
  })

  it('preserves non-letters in the suggestion across all patterns', () => {
    expect(matchCasePattern('two-part thing', 'The All')).toBe('Two-Part Thing')
    expect(matchCasePattern('two-part thing', 'THE ALL')).toBe('TWO-PART THING')
    expect(matchCasePattern('two-part thing', 'the all')).toBe('two-part thing')
    expect(matchCasePattern('two-part thing', 'The all')).toBe('Two-part thing')
  })

  it('digits in the original do not confuse letter counting', () => {
    expect(matchCasePattern('abc 42', 'The 42 all')).toBe('Abc 42') // sentence
    expect(matchCasePattern('abc 42', 'The 42 All')).toBe('Abc 42') // 2 words with cap first letters; "42" has no first letter so wordFirstLetters = ['T','A'] → Title Case
  })

  it('empty suggestion returns empty', () => {
    expect(matchCasePattern('', 'ANYTHING')).toBe('')
  })

  it('leading punctuation in Title-Case original still detected', () => {
    // Opening quote in front of word → word first letter is still `H`.
    expect(matchCasePattern('yelled bob', '"Hello" "World"')).toBe('Yelled Bob')
  })
})

describe('matchCasePattern — Sentence case does not fabricate Title Case', () => {
  // Explicit guard against the "blindly uppercase the first character"
  // anti-pattern. A Sentence-case original must uppercase ONLY the
  // suggestion's first letter and lowercase the rest, not every word.

  it('one-word original "All" + multi-word suggestion stays Sentence', () => {
    expect(matchCasePattern('hello world', 'All')).toBe('Hello world')
  })

  it('"The all" + 3-word suggestion lowercases every word after the first', () => {
    expect(matchCasePattern('ONE two three', 'The all')).toBe('One two three')
  })
})

describe('caseTransforms — hyphen character count invariant', () => {
  // Every character other than letters is preserved exactly, so the number of
  // hyphens in the output must equal the number in the input across all three
  // transforms. This catches any future regression that word-tokenises the
  // input and drops separators.
  const inputs = [
    'anti-anxiety',
    'pre-intervention',
    'post-intervention',
    'self-anti-anxiety-pre',
    'covid-19',
    '-leading-and-trailing-',
  ]
  for (const input of inputs) {
    it(`hyphen count is preserved for ${JSON.stringify(input)}`, () => {
      const expected = (input.match(/-/g) || []).length
      expect((upperCase(input).match(/-/g) || []).length).toBe(expected)
      expect((lowerCase(input).match(/-/g) || []).length).toBe(expected)
      expect((toTitleCase(input).match(/-/g) || []).length).toBe(expected)
    })
  }
})
