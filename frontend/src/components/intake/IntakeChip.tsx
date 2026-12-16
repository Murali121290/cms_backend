import { INTAKE_LABEL, projectIntake, type IntakeState } from '@/utils/intake'

const TONE: Record<IntakeState, string> = {
  awaiting_pm: 'bg-amber-50 text-amber-800 border-amber-200',
  with_team: 'bg-sky-50 text-sky-800 border-sky-200',
  with_pm: 'bg-violet-50 text-violet-800 border-violet-200',
  planned: 'bg-emerald-50 text-emerald-700 border-emerald-200',
}

/** Intake status of a project created without inputs. Renders nothing for every other project. */
export function IntakeChip({ fileDetails, className = '' }: { fileDetails: unknown; className?: string }) {
  const state = projectIntake(fileDetails)?.manuscript?.state
  if (!state || !(state in INTAKE_LABEL)) return null
  return (
    <span
      data-testid="intake-chip"
      className={`inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full border whitespace-nowrap ${TONE[state]} ${className}`}
    >
      {INTAKE_LABEL[state]}
    </span>
  )
}
