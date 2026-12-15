/**
 * One stage order for a track whose chapters run on different workflows (e.g. after "Edit stages" added
 * Art Corrections for Chapter 19 only: the base workflow + the project copy).
 *
 * Starts from the first list (the track's main workflow) and inserts every stage the other lists add right after
 * the stage that comes before it there (or at the front). Order within each list is kept; nothing is duplicated.
 */
export function mergeStageOrders(lists: string[][]): string[] {
  const out: string[] = []
  for (const list of lists) {
    let prevIdx = -1 // position in `out` of the last stage of this list already placed
    for (const st of list) {
      const at = out.indexOf(st)
      if (at >= 0) {
        prevIdx = at
        continue
      }
      out.splice(prevIdx + 1, 0, st)
      prevIdx += 1
    }
  }
  return out
}

/** The workflow most chapters of a track run on (ties: the first seen). */
export function mainWorkflow(workflows: (string | null | undefined)[]): string {
  const count = new Map<string, number>()
  for (const w of workflows) {
    const k = (w || '').trim()
    if (k) count.set(k, (count.get(k) ?? 0) + 1)
  }
  let best = ''
  let n = 0
  for (const [k, c] of count) if (c > n) { best = k; n = c }
  return best
}
