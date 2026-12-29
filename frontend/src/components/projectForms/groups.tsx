import { useQuery } from '@tanstack/react-query'
import { createContext, useContext, useMemo } from 'react'
import { projectFormsApi, type FormGroup, type FormGroups } from '@/api/projectForms'
import { ALL_STAGES, FORM_STAGES, STAGE_HINTS, shortStage } from '@/utils/formStages'

/**
 * The project's own stage groups for the Instruction Sheet / Query Form (GET /projects/{ref}/form-groups):
 * "Manuscript › Language Editing", "Art › Art", "Design › Cover", PM. A project with no workflow stages yet keeps
 * the old fixed list (legacy). Until the groups load, the old list is used too.
 */
export interface ProjectGroups {
  legacy: boolean
  loading: boolean
  groups: FormGroup[]
  /** Group keys, PM last. */
  forms: string[]
  /** All stages + forms (the Instruction Sheet's "To stage"). */
  sheet: string[]
  label: (key?: string | null) => string
  short: (key?: string | null) => string
  track: (key?: string | null) => string | undefined
  /** What the stages of the group are (tooltip / box hint). */
  hint: (key: string) => string
  /** An old fixed name (email Suggest, checklist) → this project's row. */
  fromLegacy: (name: string) => string
}

const TRACK_HEAD: Record<string, string> = { manuscript: 'Manuscript', art: 'Art', design: 'Design', pm: 'PM' }

function legacyGroups(): FormGroup[] {
  return FORM_STAGES.map(s => ({
    key: s, label: s, stages: [], workflows: [],
    track: s === 'PM' ? 'pm' : s === 'Art' ? 'art' : s === 'Design' ? 'design' : 'manuscript',
  }))
}

export function buildGroups(data?: FormGroups | null, loading = false): ProjectGroups {
  const legacy = !data || data.legacy
  const groups = legacy ? legacyGroups() : data!.groups
  const byKey = new Map(groups.map(g => [g.key, g]))
  const map = data?.legacy_map ?? {}
  const forms = groups.map(g => g.key)
  const label = (k?: string | null) => (!k ? '' : k === ALL_STAGES ? ALL_STAGES : byKey.get(k)?.label ?? k)
  const hintFromLegacy = (k: string) => Object.entries(map).find(([, v]) => v[0] === k)?.[0]
  return {
    legacy, loading, groups, forms, sheet: [ALL_STAGES, ...forms], label,
    short: k => (!k ? '' : legacy ? shortStage(k) : k === ALL_STAGES ? 'All' : k),
    track: k => (k ? byKey.get(k)?.track : undefined),
    hint: k => {
      if (k === ALL_STAGES) return STAGE_HINTS[ALL_STAGES]
      const g = byKey.get(k)
      if (!legacy && g?.stages.length) return g.stages.join(', ')
      const old = legacy ? k : hintFromLegacy(k)
      return (old && STAGE_HINTS[old]) || g?.label || k
    },
    fromLegacy: name => {
      if (byKey.has(name) || name === ALL_STAGES) return name
      return map[name]?.[0] ?? (legacy ? name : ALL_STAGES)
    },
  }
}

export function useProjectGroups(projectRef?: string | number | null): ProjectGroups {
  const q = useQuery({
    queryKey: ['form-groups', String(projectRef ?? '')],
    queryFn: () => projectFormsApi.formGroups(projectRef!),
    enabled: projectRef != null && projectRef !== '',
    staleTime: 60_000,
  })
  return useMemo(() => buildGroups(q.data, q.isLoading), [q.data, q.isLoading])
}

const Ctx = createContext<ProjectGroups | null>(null)
export const ProjectGroupsProvider = Ctx.Provider
/** The groups provided by the page (ProjectFormsPage); the old list when there is no provider. */
export function useGroups(): ProjectGroups {
  return useContext(Ctx) ?? buildGroups(null)
}

/** <option>s for a stage dropdown, grouped by track (Manuscript / Art / Design / PM), "Track › Group" labels. */
export function GroupOptions({ pg, keys, withAll = false, current }: {
  pg: ProjectGroups; keys?: string[]; withAll?: boolean; current?: string | null
}) {
  const list = keys ?? pg.forms
  const known = new Set(list)
  const order = ['manuscript', 'art', 'design', 'pm']
  const byTrack = new Map<string, string[]>()
  for (const k of list) {
    const t = pg.track(k) ?? 'manuscript'
    byTrack.set(t, [...(byTrack.get(t) ?? []), k])
  }
  const tracks = [...byTrack.keys()].sort((a, b) => order.indexOf(a) - order.indexOf(b))
  const opt = (k: string) => <option key={k} value={k} title={pg.hint(k)}>{pg.legacy ? k : pg.label(k)}</option>
  return (
    <>
      {withAll && <option value={ALL_STAGES}>{ALL_STAGES}</option>}
      {current && current !== ALL_STAGES && !known.has(current) && <option value={current}>{pg.label(current)}</option>}
      {pg.legacy || tracks.length < 2
        ? list.map(opt)
        : tracks.map(t => <optgroup key={t} label={TRACK_HEAD[t] ?? t}>{(byTrack.get(t) ?? []).map(opt)}</optgroup>)}
    </>
  )
}
