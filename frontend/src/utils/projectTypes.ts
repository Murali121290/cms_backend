import type { ProjectServiceType } from '@/api/workflows'

/** Service project types (app/domains/workflow/project_types.py SERVICE_TYPES): they choose the workflows after MA. */
export const PROJECT_SERVICE_TYPES: { code: ProjectServiceType; label: string }[] = [
  { code: 'FULL_SERVICE', label: 'Full service management' },
  { code: 'TYPESETTING', label: 'Only typesetting' },
  { code: 'COPYEDITING', label: 'Only copyediting' },
  { code: 'ART_PROCESS', label: 'Only art process' },
  { code: 'REPRINT', label: 'Reprint' },
  { code: 'RE_EDITION', label: 'Re-edition' },
  { code: 'DESIGN_ONLY', label: 'Design only' },
]

/** Older content types: the PM chooses the workflows in Step A. */
const CONTENT_TYPE_OPTIONS = [
  { value: 'TX', label: 'Text-TX' },
  { value: 'FB', label: 'Full Book-FB' },
  { value: 'ANC', label: 'Ancillary content - ANC' },
  { value: 'PPT', label: 'PPT' },
  { value: 'ART', label: 'ART' },
]

/** Project Type dropdown: service types first (they choose the workflows automatically after MA), then the older ones. */
export const PROJECT_TYPE_OPTIONS: { value: string; label: string }[] = [
  ...PROJECT_SERVICE_TYPES.map(t => ({ value: t.code, label: t.label })),
  ...CONTENT_TYPE_OPTIONS,
]

/** Code (or an old saved label) → label. */
export const PROJECT_TYPE_LABEL_MAP: Record<string, string> = {
  ...Object.fromEntries(PROJECT_TYPE_OPTIONS.map(o => [o.value, o.label])),
  'Text-TX': 'Text-TX',
  'Full Book-FB': 'Full Book-FB',
  'Ancillary content - ANC': 'Ancillary content - ANC',
}

/** True for a type that picks its workflows after MA (see app/domains/workflow/project_types.py). */
export function isServiceProjectType(code: string | null | undefined): boolean {
  return PROJECT_SERVICE_TYPES.some(t => t.code === (code ?? '').trim().toUpperCase())
}
