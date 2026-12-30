import type { Stage } from '@/api/stages'

/** A workflow row as getAllStages returns it (only the fields used here). */
interface WfRow {
  workflow_name?: string | null
  stage_name: string
  project_code?: string | null
  division_codes?: string[] | null
}

/** Edit stages › Add: the stages this client can use — in its workflows (not project copies), tagged for it
 *  (Stage Management › Clients), set up for it (own owner / TAT), or new (in no workflow yet) — unless tagged
 *  for other clients only. */
export function clientStageNamesFor(allWfRows: WfRow[], stages: Stage[], division: string | null | undefined): string[] {
  const div = (division || '').trim().toLowerCase()
  if (!div) return []
  const active = stages.filter(s => s.active_status !== false)
  const activeNames = new Set(active.map(s => s.stage_name))
  const inSomeWorkflow = new Set(allWfRows.filter(r => !r.project_code).map(r => r.stage_name))
  const forClient = (m?: Record<string, unknown> | null) => Object.keys(m ?? {}).some(k => k.trim().toLowerCase() === div)
  return Array.from(new Set([
    ...allWfRows
      .filter(r => !r.project_code && (r.division_codes ?? []).some(d => d.trim().toLowerCase() === div))
      .map(r => r.stage_name)
      .filter(n => n && activeNames.has(n)),
    ...active.filter(s => (s.clients ?? []).some(c => c.trim().toLowerCase() === div)).map(s => s.stage_name),
    ...active
      .filter(s => !(s.clients ?? []).length)
      .filter(s => forClient(s.client_owners as Record<string, unknown> | null)
        || forClient(s.client_tat as Record<string, unknown> | null) || !inSomeWorkflow.has(s.stage_name))
      .map(s => s.stage_name),
  ]))
}
