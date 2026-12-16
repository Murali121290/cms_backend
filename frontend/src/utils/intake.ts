/** Intake state on projects created without inputs (file_details.intake): Estimation → PM → MA → PM plans. */
export type IntakeState = 'awaiting_pm' | 'with_team' | 'with_pm' | 'planned'

export interface ProjectIntake {
  created_by?: string | null
  created_role?: string | null
  created_team?: string | null
  created_at?: string | null
  manuscript?: {
    state: IntakeState
    path?: string | null
    note?: string | null
    due?: string | null
    by?: string | null
    at?: string | null
    batch?: number
    files?: number
    done_by?: string | null
  }
  planned_at?: string | null
  planned_by?: string | null
}

export const INTAKE_LABEL: Record<IntakeState, string> = {
  awaiting_pm: 'Awaiting inputs (PM)',
  with_team: 'With MA',
  with_pm: 'Ready for planning',
  planned: 'Planned',
}

/** The project's intake, or null for every project that was not created without inputs. */
export function projectIntake(fileDetails: unknown): ProjectIntake | null {
  const fd = fileDetails as Record<string, unknown> | null | undefined
  const it = fd && typeof fd === 'object' ? fd.intake : null
  return it && typeof it === 'object' ? (it as ProjectIntake) : null
}
