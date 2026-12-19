/**
 * Stage groups: the planning page shows one row per group, expanding to its stages.
 *
 * A stage's group = its workflow row's `stage_group` (per-workflow override)
 * → the Stage Master `stage_group` → none (the stage is shown as its own row).
 * Same rule as app/domains/workflow/project_types.py `stage_group_of`.
 */

export interface StageGroupBlock {
  /** Row label: the group name, or the stage name for an ungrouped stage. */
  label: string
  /** Group name; null for an ungrouped stage shown on its own. */
  group: string | null
  /** Stage names in workflow order. */
  stages: string[]
  /** 1-based number when the same group appears more than once in the workflow ("PM Stages (2)"); else null. */
  repeat: number | null
}

/** Group of one stage: workflow override → Stage Master default → null. */
export function stageGroupOf(
  stageName: string,
  override: string | null | undefined,
  masterGroups: ReadonlyMap<string, string | null | undefined> | Record<string, string | null | undefined>,
): string | null {
  const o = (override ?? '').trim()
  if (o) return o
  const m = masterGroups instanceof Map
    ? masterGroups.get(stageName)
    : (masterGroups as Record<string, string | null | undefined>)[stageName]
  const g = (m ?? '').trim()
  return g || null
}

/**
 * Consecutive stages with the same group become one block, in workflow order.
 * A group that comes back later (e.g. "PM Stages" at the start and again near the end) is a
 * separate block, numbered "(1)", "(2)" so every row keeps its place in the order of work.
 */
export function groupStages(
  orderedStages: readonly string[],
  groupOf: (stageName: string) => string | null,
): StageGroupBlock[] {
  const blocks: StageGroupBlock[] = []
  for (const st of orderedStages) {
    const g = groupOf(st)
    const last = blocks[blocks.length - 1]
    if (g && last && last.group === g) { last.stages.push(st); continue }
    blocks.push({ label: g ?? st, group: g, stages: [st], repeat: null })
  }
  const count = new Map<string, number>()
  for (const b of blocks) if (b.group) count.set(b.group, (count.get(b.group) ?? 0) + 1)
  const seen = new Map<string, number>()
  for (const b of blocks) {
    if (!b.group || (count.get(b.group) ?? 0) < 2) continue
    const n = (seen.get(b.group) ?? 0) + 1
    seen.set(b.group, n)
    b.repeat = n
  }
  return blocks
}

/** "PM Stages (2)" for repeats, else the plain label. */
export function blockTitle(b: StageGroupBlock): string {
  return b.repeat ? `${b.label} (${b.repeat})` : b.label
}
