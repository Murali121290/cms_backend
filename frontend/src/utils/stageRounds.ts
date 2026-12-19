/** Stage rounds: the same stage more than once in a workflow ("Design correction · Round 2").
 *  Mirrors app/domains/workflow/rounds.py — each round is its own stage, created from the original. */

const SEP = ' · Round '
const RE = /^(.+?) · Round (\d+)$/

export function roundName(base: string, n: number): string {
  return n <= 1 ? base : `${base}${SEP}${n}`
}

export function parseRound(name: string): { base: string; round: number } | null {
  const m = RE.exec((name ?? '').trim())
  return m ? { base: m[1], round: Number(m[2]) } : null
}

export const roundBase = (name: string) => parseRound(name)?.base ?? name
export const roundNo = (name: string) => parseRound(name)?.round ?? 1

/** The next round of `stage` (or of the stage it is a round of) after the rounds already in `names`. */
export function nextRound(stage: string, names: string[]): string {
  const base = roundBase(stage)
  const top = Math.max(0, ...names.filter(n => roundBase(n) === base).map(roundNo))
  return roundName(base, Math.max(top, 1) + 1)
}
