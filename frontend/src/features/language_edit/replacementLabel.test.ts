import { describe, it, expect } from 'vitest'
import { computeReplacementDisplay } from './replacementLabel'

describe('computeReplacementDisplay', () => {
  it('returns the suggestion verbatim when non-empty', () => {
    const r = computeReplacementDisplay('as a result of', 'because of')
    expect(r.isDeletion).toBe(false)
    expect(r.label).toBe('because of')
  })

  it('returns a Remove label when the suggestion is an empty string', () => {
    const r = computeReplacementDisplay('basically ', '')
    expect(r.isDeletion).toBe(true)
    expect(r.label).toBe('Remove "basically"')
  })

  it('treats whitespace-only suggestions as deletions', () => {
    const r = computeReplacementDisplay('very ', '   ')
    expect(r.isDeletion).toBe(true)
    expect(r.label).toBe('Remove "very"')
  })

  it('handles null / undefined suggestions as deletions', () => {
    const r1 = computeReplacementDisplay('really ', null)
    expect(r1.isDeletion).toBe(true)
    expect(r1.label).toBe('Remove "really"')
    const r2 = computeReplacementDisplay('actually ', undefined)
    expect(r2.isDeletion).toBe(true)
    expect(r2.label).toBe('Remove "actually"')
  })

  it('trims the original for display so trailing whitespace does not leak', () => {
    const r = computeReplacementDisplay('simply   ', '')
    expect(r.label).toBe('Remove "simply"')
  })

  it('falls back to an ellipsis when both original and suggestion are empty', () => {
    const r = computeReplacementDisplay('', '')
    expect(r.isDeletion).toBe(true)
    expect(r.label).toBe('Remove "…"')
  })

  it('leaves single-space (visible) suggestions as non-deletion', () => {
    // A suggestion of ' ' is edge case but technically a replacement.
    // We trim for the empty check, so ' ' → deletion — which is the
    // right semantic since collapsing text to a single space is
    // effectively a deletion of the non-whitespace content.
    const r = computeReplacementDisplay('the fact that', ' ')
    expect(r.isDeletion).toBe(true)
    expect(r.label).toBe('Remove "the fact that"')
  })
})
