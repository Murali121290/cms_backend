import { formatLocalYmd, parseUtcDate } from '@/utils/dateUtils'

export interface TimelineEvent {
  stageName: string
  cycleVersion: string | null
  startTime: string | null
  endTime: string | null
  assignee: string | null
  dispatchedBy: string | null
  isCurrent: boolean
}

const STANDARD_STAGE_ORDER = [
  'Add job',
  'Job Analysis',
  'Production',
  'QC',
  'Ready to Dispatch',
  'Archive',
]

/**
 * Reconstruct chronological stage events for a BOD job, falling back to
 * assigned_users and current_assignee when legacy stage_history entries lack assignee.
 */
export function getChronologicalStageTimeline(
  jobObj: any,
  isJobDone: boolean
): TimelineEvent[] {
  if (!jobObj) return []
  const assigned: any[] = Array.isArray(jobObj.assigned_users) ? jobObj.assigned_users : []
  const stageHist = jobObj.stage_history || {}
  const reopens: any[] = Array.isArray(jobObj.reopen_history) ? jobObj.reopen_history : []

  if (reopens.length === 0) {
    const stageAssigneeMap: Record<string, string | null> = {}
    for (const entry of assigned) {
      const st = entry?.stage
      if (!st) continue
      if (entry.user_id) {
        stageAssigneeMap[st] = entry.user_id
      } else if (entry.action === 'Unassigned') {
        stageAssigneeMap[st] = null
      }
    }

    const items: TimelineEvent[] = []
    for (const s of STANDARD_STAGE_ORDER) {
      const d = stageHist[s]
      if (!d && s !== jobObj.current_stage_name) continue
      const isCurrent = s === jobObj.current_stage_name && !isJobDone
      const assignee =
        d?.assignee ||
        (isCurrent ? jobObj.current_assignee : null) ||
        stageAssigneeMap[s] ||
        null

      items.push({
        stageName: s,
        cycleVersion: null,
        startTime: d?.start_time || null,
        endTime: d?.end_time || null,
        assignee,
        dispatchedBy: d?.dispatched_by || null,
        isCurrent,
      })
    }
    return items
  }

  const events: TimelineEvent[] = []
  const addJobData = stageHist['Add job'] || {}
  events.push({
    stageName: 'Add job',
    cycleVersion: null,
    startTime: addJobData.start_time || null,
    endTime: addJobData.end_time || null,
    assignee: addJobData.assignee || null,
    dispatchedBy: null,
    isCurrent: false,
  })

  let currEvent: TimelineEvent | null = null
  let currCycleVersion: string | null = null

  for (const entry of assigned) {
    const st = entry.stage
    const action = entry.action || ''
    const user = entry.user_id
    const t = entry.time

    if (action.includes('Reopened to QC')) {
      const m = action.match(/\((R\d+)\)/)
      currCycleVersion = m ? m[1] : 'Reopen'
    }

    if (!currEvent || currEvent.stageName !== st) {
      if (currEvent) {
        if (!currEvent.endTime) {
          currEvent.endTime = t
        }
        events.push(currEvent)
      }

      let startT = t
      if (currCycleVersion === null) {
        if (st === 'Production' && stageHist['Production']?.start_time) {
          startT = stageHist['Production'].start_time
        } else if (st === 'Job Analysis' && stageHist['Job Analysis']?.start_time) {
          startT = stageHist['Job Analysis'].start_time
        } else if (st === 'QC' && stageHist['Production']?.end_time) {
          startT = stageHist['Production'].end_time
        }
      }

      currEvent = {
        stageName: st,
        cycleVersion: currCycleVersion,
        startTime: startT,
        endTime: null,
        assignee: user,
        dispatchedBy: null,
        isCurrent: false,
      }
    } else if (user) {
      currEvent.assignee = user
    }

    if (
      (action.includes('Dispatched to FTP by') || action.includes('Manual dispatch (ZIP downloaded) by')) &&
      currEvent
    ) {
      const dispUser = user || entry.assigned_by
      currEvent.dispatchedBy = dispUser
      currEvent.endTime = t
      events.push(currEvent)

      events.push({
        stageName: 'Archive',
        cycleVersion: currCycleVersion,
        startTime: t,
        endTime: t,
        assignee: dispUser,
        dispatchedBy: dispUser,
        isCurrent: false,
      })
      currEvent = null
    }
  }

  if (currEvent) {
    events.push(currEvent)
  }

  if (isJobDone && events.length > 0 && events[events.length - 1].stageName !== 'Archive') {
    const last = events[events.length - 1]
    const archiveTime = jobObj?.stage_history?.Archive?.end_time || jobObj?.dispatched_at || last.endTime || last.startTime
    const archiveUser = jobObj?.dispatched_by || last.dispatchedBy || last.assignee
    if (!last.endTime && archiveTime) {
      last.endTime = archiveTime
    }
    events.push({
      stageName: 'Archive',
      cycleVersion: last.cycleVersion,
      startTime: archiveTime,
      endTime: archiveTime,
      assignee: archiveUser,
      dispatchedBy: archiveUser,
      isCurrent: false,
    })
  }

  for (let idx = 0; idx < events.length; idx++) {
    const isCur = idx === events.length - 1 && !isJobDone
    events[idx].isCurrent = isCur
    if (isCur) {
      events[idx].endTime = null
    }
  }

  return events
}

/**
 * Calculate BOD default due date in local calendar YYYY-MM-DD,
 * counting only Monday to Friday (4 working days for Text PDF, 7 for Image PDF).
 */
export function calculateDefaultBodDueDate(
  pdfType: string | null | undefined,
  baseDate?: string | Date | null
): string {
  const isImage = (pdfType || '').toLowerCase().includes('image')
  const days = isImage ? 7 : 4

  const parsed =
    baseDate instanceof Date
      ? new Date(baseDate.getTime())
      : baseDate
        ? parseUtcDate(baseDate) || new Date()
        : new Date()

  const current = new Date(parsed.getTime())
  let added = 0
  while (added < days) {
    current.setDate(current.getDate() + 1)
    const day = current.getDay()
    if (day !== 0 && day !== 6) {
      added += 1
    }
  }
  return formatLocalYmd(current)
}

/**
 * Resolve the canonical 10/13-digit ISBN string for a BOD job
 * (job.isbn > 10/13-digit prefix/number in pdf_filename or project_name > stem).
 */
export function resolveBodJobIsbn(jobObj: any): string {
  const direct = (jobObj?.isbn || '').trim()
  if (direct) return direct
  for (const candidate of [jobObj?.pdf_filename, jobObj?.project_name]) {
    if (candidate) {
      const raw = String(candidate).trim()
      const stem = raw.replace(/\.[^.]+$/, '')
      if (stem.includes('_')) {
        const prefix = stem.split('_', 1)[0].trim()
        if (/^\d{10}$|^\d{13}$/.test(prefix)) return prefix
      }
      const m = raw.match(/(\d{10,13})/)
      if (m) return m[1]
    }
  }
  if (jobObj?.pdf_filename) return String(jobObj.pdf_filename).replace(/\.[^.]+$/, '').trim()
  if (jobObj?.project_name) return String(jobObj.project_name).trim()
  return ''
}

export const resolveBodJobEisbn = resolveBodJobIsbn
