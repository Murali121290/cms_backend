import { Fragment, useState, useEffect, useMemo, useCallback, useRef } from 'react'
import { batchLabel } from '@/utils/batchLabel'
import { useParams, useNavigate, useLocation, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Download, CheckCircle2, Layers, Calendar, Flag, AlertTriangle, Edit3, X, History, Sliders, Lock, ChevronDown, ChevronRight } from 'lucide-react'
import { projectsApi } from '@/api/projects'
import apiClient from '@/api/client'
import type { Project } from '@/api/projects'
import { chaptersApi } from '@/api/chapters'
import type { Chapter, ProjectHolds } from '@/api/chapters'
import { HoldChip, ProjectHoldBanner, apiError, fmtDay, todayIso } from '@/components/hold/HoldDialogs'
import { inputsApi, type MaInputsPayload } from '@/api/inputs'
import { WorkflowTrackConfigurator, type TrackKey } from '@/components/projects/WorkflowTrackConfigurator'
import { workflowsApi } from '@/api/workflows'
import type { WorkflowStage } from '@/api/workflows'
import { stagesApi } from '@/api/stages'
import type { Stage } from '@/api/stages'
import { toast } from '@/store/useToastStore'
import { FullPageSpinner, Spinner } from '@/components/ui/Spinner'
import { Button } from '@/components/ui/Button'
import { stageDetailsApi, type StageHistoryEntry, type PlanningEmailPreview } from '@/api/stageDetails'
import { showPlanEmailDrafts } from '@/features/projects/usePlanEmailApproval'
import { useAuthStore } from '@/store/useAuthStore'
import { useSessionStore } from '@/stores/sessionStore'
import { useFirstName, useUsersStore } from '@/stores/usersStore'
import { formatDateTime } from '@/utils/dateUtils'
import { projectIntake } from '@/utils/intake'
import { chapterTrack, isSampleChapter, workflowDisplayName } from '@/utils/chapterTrack'
import { mainWorkflow, mergeStageOrders } from '@/utils/stageOrder'
import { groupStages, stageGroupOf, blockTitle, type StageGroupBlock } from '@/utils/stageGroups'
import { PROJECT_TYPE_LABEL_MAP } from '@/utils/projectTypes'
import { downloadPlanWorkbook, type PlanExportTrack } from '@/utils/planExport'
import { projectTracksApi, type SampleWorkflow, type PlanTrack, type PlanRecipients } from '@/api/projectTracks'
import { SampleWorkflowBar } from '@/features/projects/tracks/SampleWorkflowBar'
import { EditStagesDialog } from '@/features/projects/tracks/EditStagesDialog'
import { clientStageNamesFor } from '@/utils/clientStages'
import { useElementHeight } from '@/hooks/useElementHeight'
import { uiPaths } from '@/utils/appPaths'
import { ART_PART_OPTIONS, artLabel, artPartInput, cleanArtNo, compareArtRows, parseArtLabel } from '@/utils/artLabels'
import { ART_PLANNED_KEY, WEEK_DAYS, dailyPageNorm, effectiveRule, levelIndex, stageDays, tatSummary, weekCount, weekTolerance, type TatChapter, type TatKind, type TatRule } from '@/utils/tat'

function getUserFullName(u?: { first_name?: string | null; last_name?: string | null; username?: string } | null): string | null {
  if (!u) return null
  const fn = (u.first_name || '').trim()
  const ln = (u.last_name || '').trim()
  if (fn && ln) {
    if (fn.endsWith(` ${ln}`) || fn.endsWith(ln)) {
      return fn
    }
    return `${fn} ${ln}`
  }
  return fn || ln || u.username || null
}

// ── Helpers ────────────────────────────────────────────────────────────────────

// "Design" and "CE support" are organizational folders created alongside every project
// (see create_project_with_initial_files), not real manuscript chapters — they shouldn't
// take up rows in the per-chapter planning/scheduling grid.
const VIRTUAL_CHAPTER_NAMES = new Set(['Design', 'CE support'])

/** One Art row in Step A. src: 'saved' = art chapter already exists, 'ma' = from the MA art plan, '' = added here. */
interface StepAArtRow {
  part: string
  no: string
  art: string
  path: string
  src: 'saved' | 'ma' | ''
}

/** A sample whose (optional) Sample workflow is not chosen yet: it is not planned until it has one. */
function sampleWithoutWorkflow(ch: { chapters: string; workflow?: string | null }): boolean {
  return isSampleChapter(ch.chapters) && !(ch.workflow || '').trim()
}

function isInputsChapterName(name: string | null | undefined): boolean {
  const low = (name || '').trim().toLowerCase()
  return low === 'inputs' || /^inputs\s+b\d+$/i.test(low)
}

function orderStages(stages: WorkflowStage[]): WorkflowStage[] {
  const byName = new Map(stages.map(s => [s.stage_name, s]))
  const first = stages.find(s => !s.previous_stage)
  if (!first) return stages
  const result: WorkflowStage[] = []
  const visited = new Set<string>()
  let cur: WorkflowStage | undefined = first
  while (cur && !visited.has(cur.stage_name)) {
    visited.add(cur.stage_name)
    result.push(cur)
    cur = cur.next_stage ? byName.get(cur.next_stage) : undefined
  }
  stages.forEach(s => { if (!visited.has(s.stage_name)) result.push(s) })
  return result
}

function fmt(d: Date): string {
  return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
}

function fmtDateTime(dateStr: string): string {
  return formatDateTime(dateStr)
}

/** "Chapter 3", "Front matter", "Appendix A"… (same text as the planning rows). */
function chapterLabel(name: string): string {
  return name === '00' ? 'Book 00' : name === 'FM' ? 'Front matter' : name === 'BM' ? 'Back matter'
    : /^[A-Za-z]$/.test(name) ? `Appendix ${name}` : /^\d+$/.test(name) ? `Chapter ${name}` : name
}

function serviceTypeLabel(code: string | null | undefined): string {
  return PROJECT_TYPE_LABEL_MAP[(code ?? '').trim()] ?? (code || '—')
}

/** Planning layout: stage groups as rows × chapters as columns, or the classic chapter rows. Remembered per browser. */
type PlanLayout = 'grouped' | 'classic'
const PLAN_LAYOUT_KEY = 'planning.layout'

function sortChapters(a: { chapters: string }, b: { chapters: string }) {
  function getOrderValue(ch: string) {
    if (ch === 'FM') return { type: 1, val: 0, str: '' }
    if (/^\d+$/.test(ch)) return { type: 2, val: parseInt(ch, 10), str: '' }
    if (ch === 'BM') return { type: 3, val: 0, str: '' }
    if (/^[A-Za-z]$/.test(ch)) return { type: 4, val: 0, str: ch }
    return { type: 5, val: 0, str: ch }
  }
  const orderA = getOrderValue(a.chapters)
  const orderB = getOrderValue(b.chapters)
  if (orderA.type !== orderB.type) return orderA.type - orderB.type
  if (orderA.type === 2) return orderA.val - orderB.val
  return orderA.str.localeCompare(orderB.str)
}

/** Stage TAT for this project's client (client override → stage rule → legacy SLA/pages fields). */
function stageRule(stage: Stage, clientCode?: string | null): TatRule | null {
  return effectiveRule(stage, clientCode)
}

/** Base days for the level (days, or the default days of a page/count stage, or the corrections estimate). */
function pickSla(stage: Stage, composition: string | null, clientCode?: string | null): number | null {
  return stageDays(stageRule(stage, clientCode), levelIndex(composition), {}).days
}

/** Pages per working day used for pooling (pages/week → rate ÷ 5). */
function pickPages(stage: Stage, composition: string | null, clientCode?: string | null): number | null {
  return dailyPageNorm(stageRule(stage, clientCode), levelIndex(composition))
}

/** What a chapter brings to the TAT formula. */
function chapterTatInput(ch: Chapter, stageName: string): TatChapter {
  const tc = ch.tat_counts ?? {}
  const pages = ch.manuscript_pages != null ? ch.manuscript_pages : (ch.word_count ? Math.ceil(ch.word_count / 250) : null)
  return {
    pages,
    proof_pages: tc.proof_pages ?? null,
    // Art files found (0 = none uploaded yet, not "zero art": then the PM's planned art count is used)
    counts: { conversions: ch.art_count ? ch.art_count : null, ...(tc.counts ?? {}) },
    corrections: tc.corrections?.[stageName] ?? null,
  }
}

/** Stage TAT for the planner: rule per stage + the project's level. */
interface PlanTat {
  rules: Map<string, TatRule | null>
  level: number
}

interface StageSchedule {
  stageName: string
  start: Date
  due: Date
  slaDays: number | null
  pageNorm?: number | null
  /** How the days were worked out (tooltip), e.g. "78 pp ÷ 150/week × 5 = 3 d". */
  how?: string
  /** Corrections stage planned on the estimate (real count not entered yet). */
  estimated?: boolean
  tatKind?: TatKind
  /** Header text for TAT types the old "(N pgs)" label can't show, e.g. "150 pgs/week". */
  tatText?: string
  /** Weekly page stages: the chapter's weekly group (n, total pages, weekly rate, weeks). */
  week?: { n: number; pages: number; rate: number; weeks: number }
  /** Saved days differ from what the TAT gives now (e.g. corrections entered): the suggested days. */
  tatNow?: { days: number; how?: string }
}

/** Amber "TAT now Nd" suggestion; in Adjust Planning a click puts the value in the cell. */
function TatNowChip({ tatNow, onUse }: { tatNow: { days: number; how?: string }; onUse?: () => void }) {
  const title = `${tatNow.how ? tatNow.how + ' — ' : ''}${onUse ? 'click to use it' : 'use Adjust Planning to apply it'}`
  return onUse ? (
    <button type="button" onClick={onUse} title={title}
      className="ml-1 text-[9px] font-bold px-1.5 rounded-full border border-amber-300 bg-amber-50 text-amber-700 hover:bg-amber-100">
      TAT now {tatNow.days}d
    </button>
  ) : (
    <span title={title} className="ml-1 text-[9px] font-bold px-1.5 rounded-full border border-amber-300 bg-amber-50 text-amber-700">
      TAT now {tatNow.days}d
    </span>
  )
}

function validDate(s: string | null | undefined): Date {
  if (!s) return new Date()
  const d = new Date(s)
  return isNaN(d.getTime()) ? new Date() : d
}

function toLocalISOString(date: Date): string {
  const tzoffset = date.getTimezoneOffset() * 60000; // offset in milliseconds
  const localISOTime = (new Date(date.getTime() - tzoffset)).toISOString().slice(0, -1);
  const offset = date.getTimezoneOffset();
  const absOffset = Math.abs(offset);
  const hours = String(Math.floor(absOffset / 60)).padStart(2, '0');
  const minutes = String(absOffset % 60).padStart(2, '0');
  const sign = offset <= 0 ? '+' : '-';
  return `${localISOTime}${sign}${hours}:${minutes}`;
}

// ── Calendar & Working Days ───────────────────────────────────────────────────

export interface HolidayItem {
  date: string
  name: string
  holiday_type?: string
}

export interface OverrideItem {
  date: string
  override_type: 'Holiday' | 'Working Day' | string
  name?: string
  holiday_type?: string
}

export interface CalendarData {
  holidays: HolidayItem[]
  overrides: OverrideItem[]
}

/**
 * Returns true if a date is a holiday/weekend based on company policy:
 * 1. All Sundays are OFF.
 * 2. 2nd and 4th Saturdays of the month are OFF (1st, 3rd, and 5th Saturdays are working).
 * 3. Dates in PeopleHub `holidays` (published) are OFF.
 * 4. `holiday_overrides`:
 *    - If override_type is "Working Day" -> force working (NOT off)
 *    - If override_type is "Holiday" -> force holiday (OFF)
 */
export function isDayOff(date: Date, calendarData?: CalendarData): boolean {
  const dateStr = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`

  // Check holiday_overrides first (highest priority)
  // If override_type says "Holiday" -> strictly do NOT plan (it is OFF)
  // If override_type says "Working Day" / "Working" -> plan it (it is a working day, NOT off)
  if (calendarData?.overrides?.length) {
    const override = calendarData.overrides.find(o => {
      const oDate = String(o.date).split('T')[0].trim()
      return oDate === dateStr
    })
    if (override && override.override_type) {
      const typeStr = override.override_type.trim().toLowerCase()
      if (typeStr === 'working day' || typeStr === 'working') {
        return false // Explicitly a Working Day -> DO NOT exclude, plan it!
      }
      if (typeStr === 'holiday') {
        return true // Explicitly a Holiday -> Exclude, do NOT plan it!
      }
    }
  }

  // Check published holidays (do NOT plan)
  if (calendarData?.holidays?.length) {
    const isHoliday = calendarData.holidays.some(h => {
      const hDate = String(h.date).split('T')[0].trim()
      return hDate === dateStr
    })
    if (isHoliday) return true
  }

  const dayOfWeek = date.getDay() // 0 = Sunday, 6 = Saturday

  // All Sundays are off
  if (dayOfWeek === 0) return true

  // 2nd and 4th Saturdays are off
  if (dayOfWeek === 6) {
    const dayOfMonth = date.getDate()
    const saturdayIndex = Math.ceil(dayOfMonth / 7)
    if (saturdayIndex === 2 || saturdayIndex === 4) {
      return true
    }
  }

  return false
}

/**
 * If the given date is a non-working day, advance it to the next working day.
 */
export function ensureWorkingDay(date: Date, calendarData?: CalendarData): Date {
  const d = new Date(date)
  while (isDayOff(d, calendarData)) {
    d.setDate(d.getDate() + 1)
  }
  return d
}

/**
 * Add N working business days to a date, skipping all non-working days.
 */
export function addWorkingDays(startDate: Date, days: number, calendarData?: CalendarData): Date {
  const current = new Date(startDate)
  // Ensure we start on a valid working day
  if (isDayOff(current, calendarData)) {
    const adjusted = ensureWorkingDay(current, calendarData)
    current.setTime(adjusted.getTime())
  }
  let added = 0
  while (added < days) {
    current.setDate(current.getDate() + 1)
    if (!isDayOff(current, calendarData)) {
      added++
    }
  }
  return current
}

/**
 * Due date for an SLA of `sla` working days, counting the start day as day 1
 * (inclusive). A 1-day SLA is due on the start day; a 2-day SLA is due the next working day.
 */
export function slaDueDate(startDate: Date, sla: number, calendarData?: CalendarData): Date {
  if (sla <= 1) return ensureWorkingDay(startDate, calendarData)
  return addWorkingDays(startDate, sla - 1, calendarData)
}

/**
 * Get next working day after a date (for stage transitions).
 */
export function getNextWorkingDay(date: Date, calendarData?: CalendarData): Date {
  const next = new Date(date)
  next.setDate(next.getDate() + 1)
  return ensureWorkingDay(next, calendarData)
}

/**
 * Count working days between start (exclusive) and end (inclusive).
 */
export function countWorkingDays(start: Date, end: Date, calendarData?: CalendarData): number {
  const cur = new Date(start)
  cur.setHours(0, 0, 0, 0)
  const target = new Date(end)
  target.setHours(0, 0, 0, 0)
  if (target <= cur) return 0
  let count = 0
  while (cur < target) {
    cur.setDate(cur.getDate() + 1)
    if (!isDayOff(cur, calendarData)) {
      count++
    }
  }
  return count
}

export function matchSampleChapter(chapterStr: string, sampleStr?: string | null): boolean {
  if (!sampleStr || !chapterStr) return false
  const cleanSample = String(sampleStr).trim().toLowerCase().replace(/chapter|ch|\.|\s+/g, '').replace(/^0+/, '')
  const cleanCh = String(chapterStr).trim().toLowerCase().replace(/chapter|ch|\.|\s+/g, '').replace(/^0+/, '')
  if (cleanSample && cleanCh && cleanSample === cleanCh) return true
  const sLower = String(sampleStr).trim().toLowerCase()
  const cLower = String(chapterStr).trim().toLowerCase()
  return sLower === cLower || cLower.includes(sLower) || sLower.includes(cLower)
}

function buildBaseSchedule(
  orderedStages: WorkflowStage[],
  masterMap: Map<string, Stage>,
  composition: string | null,
  projectCreatedAt: string,
  calendarData?: CalendarData,
  clientCode?: string | null,
): StageSchedule[] {
  const result: StageSchedule[] = []
  const initialDate = validDate(projectCreatedAt)
  let cursor = ensureWorkingDay(initialDate, calendarData)
  for (const ws of orderedStages) {
    const master = masterMap.get(ws.stage_name)
    const slaDays = master ? pickSla(master, composition, clientCode) : null
    const pageNorm = master ? pickPages(master, composition, clientCode) : null
    const rule = master ? stageRule(master, clientCode) : null
    const tatKind = rule?.kind
    const tatText = rule && (master?.tat_rule || rule.kind !== 'days') && rule.kind !== 'days' && !(rule.kind === 'pages_per_day' && !rule.extra_days && rule.basis !== 'proof_pages')
      ? tatSummary(rule, levelIndex(composition)) : undefined
    const start = new Date(cursor)
    let due: Date
    if (slaDays && slaDays > 0) {
      due = slaDueDate(start, slaDays, calendarData)
    } else {
      due = new Date(start)
    }
    result.push({ stageName: ws.stage_name, start, due, slaDays, pageNorm, tatKind, tatText, estimated: rule?.kind === 'corrections' })
    // Next stage starts the next working day after this one is due
    cursor = getNextWorkingDay(due, calendarData)
  }
  return result
}

export function buildTrackSchedules(
  trackChapters: Chapter[],
  orderedStages: WorkflowStage[],
  baseSlaMap: Map<string, number | null>,
  cellSlas: Record<number, Record<string, number | null>>,
  effectiveAnchor: string,
  pageNormMap?: Map<string, number | null>,
  projectCreatedAt?: string,
  dbDates?: Record<string, { start: Date; due: Date }>,
  checkCompleted?: (chapter: Chapter, stageName: string) => boolean,
  alreadyApproved?: boolean,
  isAdjusting?: boolean,
  plannedChapterNumbers?: Set<string>,
  cellStarts?: Record<number, Record<string, string>>,
  calendarData?: CalendarData,
  tat?: PlanTat,
  /** "chapters||stage" → the stage's real start (rows that have started). In Adjust Planning the stage a chapter
   *  is in keeps its real start; later stages follow on from it. */
  actualStarts?: Record<string, Date>,
): Map<number, StageSchedule[]> {
  const result = new Map<number, StageSchedule[]>()
  if (trackChapters.length === 0 || orderedStages.length === 0) return result

  const sorted = [...trackChapters].sort(sortChapters)

  // Track the operator work finish date per stage across chapters
  const plannedStagePrevDue = new Map<string, Date>()
  const unplannedStagePrevDue = new Map<string, Date>()

  // Running cumulative pages allocated per stage
  const plannedCumulativePages = new Map<string, number>()
  const unplannedCumulativePages = new Map<string, number>()

  // Also maintain chapter's previous stage due date: chapterId -> due date of previous stage
  const chapterPrevStageDue = new Map<number, Date>()

  // Weekly page stages: the open group per "planned|unplanned + stage"
  const weekState = new Map<string, {
    n: number; start: Date; due: Date; pages: number; open: boolean
    members: { chId: number; entry: StageSchedule }[]
  }>()

  for (let stageIdx = 0; stageIdx < orderedStages.length; stageIdx++) {
    const ws = orderedStages[stageIdx]
    const pageNorm = pageNormMap ? pageNormMap.get(ws.stage_name) : null
    const rule = tat?.rules.get(ws.stage_name) ?? null
    const extraDays = rule?.extra_days ?? 0
    // Corrections / counts stages: days per chapter from its own count (no page pooling)
    const perChapterKind = rule?.kind === 'corrections' || rule?.kind === 'counts_per_day'

    for (const ch of sorted) {
      const isUnplanned = alreadyApproved && plannedChapterNumbers && !plannedChapterNumbers.has(ch.chapters)
      const stageTracker = isUnplanned ? unplannedStagePrevDue : plannedStagePrevDue
      const cumPagesTracker = isUnplanned ? unplannedCumulativePages : plannedCumulativePages

      const anchor = isUnplanned
        ? (effectiveAnchor || new Date().toISOString())
        : (alreadyApproved && !isAdjusting ? (projectCreatedAt || effectiveAnchor) : effectiveAnchor)

      const isCompleted = checkCompleted ? checkCompleted(ch, ws.stage_name) : false
      const dbKey = `${ch.chapters}||${ws.stage_name}`

      const chOverrides = cellSlas[ch.id] ?? {}
      const chStartOverrides = cellStarts?.[ch.id] ?? {}
      const tatIn = chapterTatInput(ch, ws.stage_name)
      const tatRes = rule ? stageDays(rule, tat!.level, tatIn) : null
      const chPages = rule?.basis === 'proof_pages' && tatIn.proof_pages
        ? tatIn.proof_pages
        : (ch.manuscript_pages != null
          ? ch.manuscript_pages
          : (ch.word_count ? Math.ceil(ch.word_count / 250) : null))

      // Chapter-level standalone page SLA
      const pageBasedSla = (pageNorm && chPages != null && chPages > 0)
        ? Math.max(1, Math.ceil(chPages / pageNorm)) + extraDays
        : null
      const chapterSla = perChapterKind ? (tatRes?.days ?? null) : null

      const slaDays = ws.stage_name in chOverrides
        ? chOverrides[ws.stage_name]
        : (chapterSla ?? pageBasedSla ?? baseSlaMap.get(ws.stage_name) ?? null)

      let start: Date
      let due: Date
      let weekMember: StageSchedule['week'] | null = null

      if (isCompleted && dbDates && dbDates[dbKey]) {
        start = new Date(dbDates[dbKey].start)
        due = new Date(dbDates[dbKey].due)
      } else {
        // Determine start date:
        // If user explicitly overrode start date for this cell, use it.
        // Otherwise:
        // For Stage 0, starts on the project anchor date (adjusted to working day).
        // For Stage > 0, starts the next working day after this chapter's preceding stage is due.
        if (chStartOverrides[ws.stage_name]) {
          start = new Date(chStartOverrides[ws.stage_name] + 'T00:00:00')
        } else if (isAdjusting && actualStarts?.[dbKey]) {
          // Adjust Planning: the in-progress stage keeps its real start date
          const a = actualStarts[dbKey]
          start = new Date(a.getFullYear(), a.getMonth(), a.getDate())
        } else if (stageIdx === 0) {
          start = ensureWorkingDay(validDate(anchor), calendarData)
        } else {
          const prevDue = chapterPrevStageDue.get(ch.id) ?? validDate(anchor)
          start = getNextWorkingDay(prevDue, calendarData)
        }

        if (ws.stage_name in chOverrides) {
          // Manual override explicitly set by user for this cell
          due = slaDays != null && slaDays > 0 ? slaDueDate(start, slaDays, calendarData) : new Date(start)
          stageTracker.set(ws.stage_name, new Date(due))
        } else if (rule?.kind === 'pages_per_week' && pageNorm != null && pageNorm > 0 && chPages != null && chPages > 0) {
          // Weekly groups of "around" the weekly rate (same packing as weekGroups()):
          // group 1 starts on the stage start, each next group the next working day after the previous group's
          // start (never before its chapters are ready); a group is due 5 working days × weeks after its start.
          const rate = pageNorm * 5
          const tol = weekTolerance(rule)
          const limit = rate * (1 + tol)
          const key = `${isUnplanned ? 'u' : 'p'}|${ws.stage_name}`
          const ready = stageIdx === 0 ? ensureWorkingDay(validDate(anchor), calendarData) : start
          let g = weekState.get(key)
          const fits = !!g && g.open && g.pages + chPages <= limit + 1e-9
            && Math.abs(rate - (g.pages + chPages)) <= Math.abs(rate - g.pages) + 1e-9
          if (!g || !fits) {
            const gStart = g ? (ready > getNextWorkingDay(g.start, calendarData) ? ready : getNextWorkingDay(g.start, calendarData)) : ready
            g = { n: (g?.n ?? 0) + 1, start: gStart, due: gStart, pages: 0, open: true, members: [] }
            weekState.set(key, g)
          } else if (ready > g.start) {
            g.start = ready  // a group can't start before all its chapters are ready
          }
          g.pages += chPages
          g.open = chPages <= limit
          const weeks = weekCount(g.pages, rate, tol)
          g.due = addWorkingDays(g.start, WEEK_DAYS * weeks + extraDays, calendarData)
          start = new Date(g.start)
          due = new Date(g.due)
          weekMember = { n: g.n, pages: g.pages, rate, weeks }
          // Earlier chapters of the same group follow the group's (possibly later) start / due
          for (const m of g.members) {
            m.entry.start = new Date(g.start)
            m.entry.due = new Date(g.due)
            m.entry.slaDays = countWorkingDays(g.start, g.due, calendarData) + 1
            m.entry.week = { n: g.n, pages: g.pages, rate, weeks }
            chapterPrevStageDue.set(m.chId, new Date(g.due))
          }
          stageTracker.set(ws.stage_name, new Date(due))
        } else if (pageNorm != null && pageNorm > 0 && chPages != null && chPages > 0) {
          // Continuous cumulative page pooling:
          const totalPrevPages = cumPagesTracker.get(ws.stage_name) ?? 0
          const newTotalPages = totalPrevPages + chPages
          cumPagesTracker.set(ws.stage_name, newTotalPages)

          // Calculate cumulative days needed from the baseline start
          const totalDaysNeeded = Math.max(1, Math.ceil(newTotalPages / pageNorm)) + extraDays
          
          // Stage 0 calculates directly from the anchor start
          // Subsequent stages also ensure due date is >= start date + chapter's minimal days
          const baseAnchor = stageIdx === 0 ? ensureWorkingDay(validDate(anchor), calendarData) : start
          const calculatedDue = slaDueDate(baseAnchor, totalDaysNeeded, calendarData)

          const prevDue = stageTracker.get(ws.stage_name)
          if (prevDue && calculatedDue < prevDue) {
            // Due date must never go backwards
            due = new Date(prevDue)
          } else {
            due = calculatedDue
          }

          stageTracker.set(ws.stage_name, new Date(due))
        } else {
          // Standard SLA calculation (no pageNorm or no page count, e.g. Job Initiation with default 1d SLA)
          // Every chapter simply starts at 'start' and finishes after slaDays (excluding non-working days)
          due = slaDays != null && slaDays > 0 ? slaDueDate(start, slaDays, calendarData) : new Date(start)
          stageTracker.set(ws.stage_name, new Date(due))
        }
      }

      // Record this chapter's due date for the stage
      chapterPrevStageDue.set(ch.id, new Date(due))

      let chSched = result.get(ch.id)
      if (!chSched) {
        chSched = []
        result.set(ch.id, chSched)
      }
      const overridden = ws.stage_name in chOverrides
      // What the TAT gives now for count-based stages (a corrections / art count entered after approval). Shown as
      // a "TAT now" suggestion when it differs from the saved days; page / fixed-day stages keep the PM's days.
      const tatNowDays = perChapterKind && !tatRes?.estimated ? chapterSla : null
      const entry: StageSchedule = {
        stageName: ws.stage_name, start, due,
        // weekly groups: the days the group's dates span (start day = day 1), so a saved plan reloads the same dates
        slaDays: weekMember ? countWorkingDays(start, due, calendarData) + 1 : slaDays,
        pageNorm,
        how: overridden ? undefined : tatRes?.how,
        estimated: !overridden && Boolean(tatRes?.estimated),
        tatKind: rule?.kind,
        week: weekMember ?? undefined,
        tatNow: overridden && !isCompleted && tatNowDays != null && tatNowDays !== chOverrides[ws.stage_name]
          ? { days: tatNowDays, how: tatRes?.how } : undefined,
      }
      chSched.push(entry)
      if (weekMember) weekState.get(`${isUnplanned ? 'u' : 'p'}|${ws.stage_name}`)?.members.push({ chId: ch.id, entry })
    }
  }

  return result
}

/** Corrections stage planned on the estimate until the real count is entered on the move. */
function EstChip() {
  return (
    <span className="ml-1 text-[9px] font-semibold px-1 rounded border border-orange-200 bg-orange-50 text-orange-700"
      title="Estimated corrections — the real count is entered when the chapter is moved into this stage">Est.</span>
  )
}

// ── Planning Table Header ────────────────────────────────────────────────────────

function PlanningTableHeader({
  stages,
  activeTab = 'manuscript',
  allSelected,
  someSelected,
  onToggleAll,
}: {
  stages: StageSchedule[]
  activeTab?: 'manuscript' | 'art' | 'design' | 'cover' | 'sample'
  allSelected?: boolean
  someSelected?: boolean
  onToggleAll?: () => void
}) {
  if (activeTab === 'art') {
    return (
      <thead>
        <tr className="bg-background border-b-2 border-border">
          <th className="px-3 py-3 text-center text-xs font-semibold text-muted uppercase tracking-wider sticky left-0 z-20 bg-background whitespace-nowrap w-[44px] min-w-[44px] max-w-[44px] shadow-[inset_-1px_0_0_var(--color-border)]">
            <input
              type="checkbox"
              checked={allSelected}
              ref={el => { if (el) el.indeterminate = !!(!allSelected && someSelected) }}
              onChange={onToggleAll}
              className="rounded border-border text-primary focus:ring-primary/30 cursor-pointer h-3.5 w-3.5"
              title="Select all chapters"
            />
          </th>
          <th className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider sticky left-[44px] z-20 bg-background whitespace-nowrap w-[144px] min-w-[144px] max-w-[144px] shadow-[inset_-1px_0_0_var(--color-border)]">
            Chapter
          </th>
          <th className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider sticky left-[188px] z-20 bg-background whitespace-nowrap w-[176px] min-w-[176px] max-w-[176px] shadow-[inset_-1px_0_0_var(--color-border)]">
            File Name
          </th>
          <th className="px-4 py-3 text-center text-xs font-semibold text-muted uppercase tracking-wider sticky left-[364px] z-20 bg-background whitespace-nowrap w-[112px] min-w-[112px] max-w-[112px] shadow-[inset_-2px_0_0_var(--color-border)]">
            Art Count
          </th>
          {stages.map(s => (
            <th key={s.stageName} className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider whitespace-nowrap min-w-56 border-r border-border last:border-r-0">
              <div className="flex flex-col gap-0.5">
                <span>{s.stageName}</span>
                {(s.slaDays != null || s.pageNorm != null) && (
                  <span className="text-[10px] font-normal normal-case tracking-normal text-muted/70 flex items-center gap-1">
                    {s.slaDays != null && <span>Default: {s.slaDays}d</span>}
                    {s.tatText ? <span>({s.tatText})</span> : s.pageNorm != null && <span>({s.pageNorm} pgs)</span>}
                  </span>
                )}
              </div>
            </th>
          ))}
        </tr>
      </thead>
    )
  }

  if (activeTab === 'design') {
    return (
      <thead>
        <tr className="bg-background border-b-2 border-border">
          <th className="px-3 py-3 text-center text-xs font-semibold text-muted uppercase tracking-wider sticky left-0 z-20 bg-background whitespace-nowrap w-[44px] min-w-[44px] max-w-[44px] shadow-[inset_-1px_0_0_var(--color-border)]">
            <input
              type="checkbox"
              checked={allSelected}
              ref={el => { if (el) el.indeterminate = !!(!allSelected && someSelected) }}
              onChange={onToggleAll}
              className="rounded border-border text-primary focus:ring-primary/30 cursor-pointer h-3.5 w-3.5"
              title="Select all chapters"
            />
          </th>
          <th className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider sticky left-[44px] z-20 bg-background whitespace-nowrap w-[144px] min-w-[144px] max-w-[144px] shadow-[inset_-1px_0_0_var(--color-border)]">
            Chapter
          </th>
          <th className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider sticky left-[188px] z-20 bg-background whitespace-nowrap w-[176px] min-w-[176px] max-w-[176px] shadow-[inset_-2px_0_0_var(--color-border)]">
            File Name
          </th>
          {stages.map(s => (
            <th key={s.stageName} className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider whitespace-nowrap min-w-56 border-r border-border last:border-r-0">
              <div className="flex flex-col gap-0.5">
                <span>{s.stageName}</span>
                {(s.slaDays != null || s.pageNorm != null) && (
                  <span className="text-[10px] font-normal normal-case tracking-normal text-muted/70 flex items-center gap-1">
                    {s.slaDays != null && <span>Default: {s.slaDays}d</span>}
                    {s.tatText ? <span>({s.tatText})</span> : s.pageNorm != null && <span>({s.pageNorm} pgs)</span>}
                  </span>
                )}
              </div>
            </th>
          ))}
        </tr>
      </thead>
    )
  }

  return (
    <thead>
      <tr className="bg-background border-b-2 border-border">
        <th className="px-3 py-3 text-center text-xs font-semibold text-muted uppercase tracking-wider sticky left-0 z-20 bg-background whitespace-nowrap w-[44px] min-w-[44px] max-w-[44px] shadow-[inset_-1px_0_0_var(--color-border)]">
          <input
            type="checkbox"
            checked={allSelected}
            ref={el => { if (el) el.indeterminate = !!(!allSelected && someSelected) }}
            onChange={onToggleAll}
            className="rounded border-border text-primary focus:ring-primary/30 cursor-pointer h-3.5 w-3.5"
            title="Select all chapters"
          />
        </th>
        <th className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider sticky left-[44px] z-20 bg-background whitespace-nowrap w-[144px] min-w-[144px] max-w-[144px] shadow-[inset_-1px_0_0_var(--color-border)]">
          Chapter
        </th>
        <th className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider sticky left-[188px] z-20 bg-background whitespace-nowrap w-[176px] min-w-[176px] max-w-[176px] shadow-[inset_-1px_0_0_var(--color-border)]">
          File Name
        </th>
        <th className="px-4 py-3 text-center text-xs font-semibold text-muted uppercase tracking-wider sticky left-[364px] z-20 bg-background whitespace-nowrap w-[112px] min-w-[112px] max-w-[112px] shadow-[inset_-1px_0_0_var(--color-border)]">
          MS Pages
        </th>
        <th className="px-4 py-3 text-center text-xs font-semibold text-muted uppercase tracking-wider sticky left-[476px] z-20 bg-background whitespace-nowrap w-[96px] min-w-[96px] max-w-[96px] shadow-[inset_-2px_0_0_var(--color-border)]">
          CE Pages
        </th>
        {stages.map(s => (
          <th key={s.stageName} className="px-4 py-3 text-left text-xs font-semibold text-muted uppercase tracking-wider whitespace-nowrap min-w-56 border-r border-border last:border-r-0">
            <div className="flex flex-col gap-0.5">
              <span>{s.stageName}</span>
              {(s.slaDays != null || s.pageNorm != null) && (
                <span className="text-[10px] font-normal normal-case tracking-normal text-muted/70 flex items-center gap-1">
                  {s.slaDays != null && <span>Default: {s.slaDays}d</span>}
                  {s.tatText ? <span>({s.tatText})</span> : s.pageNorm != null && <span>({s.pageNorm} pgs)</span>}
                </span>
              )}
            </div>
          </th>
        ))}
      </tr>
    </thead>
  )
}

// ── Page ───────────────────────────────────────────────────────────────────────

export function ProjectPlanningPage() {
  const { projectId } = useParams<{ projectId: string }>()
  const navigate = useNavigate()
  const location = useLocation()
  const viewer = useSessionStore(s => s.viewer)
  const { user } = useAuthStore()
  const currentUserFullName = getUserFullName(viewer) || getUserFullName(user) || null
  const id = Number(projectId)

  const [project, setProject] = useState<Project | null>(null)
  const [chapters, setChapters] = useState<Chapter[]>([])
  // HOLD: open holds. Resume happens here: ?resume=project or ?resume=chapter&chapter=<id> (PM / Admin).
  const [holds, setHolds] = useState<ProjectHolds | null>(null)
  const [searchParams] = useSearchParams()
  const resumeParam = searchParams.get('resume')
  const resumeChapterParam = Number(searchParams.get('chapter') || 0)
  const [resumeDate, setResumeDate] = useState(todayIso())
  const [resuming, setResuming] = useState(false)
  const reloadHolds = useCallback(() => {
    if (!id) return
    chaptersApi.holds(id).then(setHolds).catch(() => setHolds(null))
  }, [id])
  useEffect(() => { reloadHolds() }, [reloadHolds])
  const [wfStagesMap, setWfStagesMap] = useState<Record<string, WorkflowStage[]>>({})
  const [stageMasters, setStageMasters] = useState<Stage[]>([])
  const [loading, setLoading] = useState(true)
  const [approving, setApproving] = useState(false)
  const [approvingNew, setApprovingNew] = useState(false)
  const [isAdjusting, setIsAdjusting] = useState(false)
  const [previewComposition, setPreviewComposition] = useState<string | null>(null)
  const [planningStartDate, setPlanningStartDate] = useState<string | null>(null)
  // ── Planning by track: own start date, Adjust / Edit stages / Approve per track ──
  const [trackStarts, setTrackStarts] = useState<Partial<Record<PlanTrack, string | null>>>({})
  const [sameStart, setSameStart] = useState(false)
  /** The one track being adjusted (null with isAdjusting = every track, e.g. resume from hold). */
  const [adjustingTrack, setAdjustingTrack] = useState<PlanTrack | null>(null)
  /** What the reason popup re-approves: these chapters, mailed to this track's owners. */
  const [pendingApprove, setPendingApprove] = useState<{ targets?: Chapter[]; track?: PlanTrack | null } | null>(null)
  const [trackView, setTrackView] = useState<'schedule' | 'stages'>('schedule')
  const [recipients, setRecipients] = useState<PlanRecipients | null>(null)
  /** Edit stages — <track> (add / remove a stage for this track, this project only) */
  const [editStagesOpen, setEditStagesOpen] = useState(false)
  // Header stays on screen; the track cards + toolbar stick right under it
  const [headerRef, headerH] = useElementHeight<HTMLDivElement>()
  const [calendarData, setCalendarData] = useState<CalendarData>({ holidays: [], overrides: [] })
  const [cellSlas, setCellSlas] = useState<Record<number, Record<string, number | null>>>({})
  const [cellStarts, setCellStarts] = useState<Record<number, Record<string, string>>>({})
  const [delayMap, setDelayMap] = useState<Map<string, { days: number; isOverdue: boolean }>>(new Map())
  const [actualFinalDue, setActualFinalDue] = useState<Date | null>(null)
  const [dbDates, setDbDates] = useState<Record<string, { start: Date; due: Date }>>({})
  // Real start of stages that have started and are not finished ("chapters||stage")
  const [actualStarts, setActualStarts] = useState<Record<string, Date>>({})
  const [completedStages, setCompletedStages] = useState<Set<string>>(new Set())
  const [stageHistoryMap, setStageHistoryMap] = useState<Map<string, StageHistoryEntry[]>>(new Map())
  const [isReasonModalOpen, setIsReasonModalOpen] = useState(false)
  const [adjustmentReason, setAdjustmentReason] = useState('')
  const [viewingHistory, setViewingHistory] = useState<{ chapter: string; stageName: string; history: StageHistoryEntry[] } | null>(null)
  const [selectedChapterIds, setSelectedChapterIds] = useState<Set<number>>(new Set())
  // ?track=art|design opens that track (after adding Art / Design chapters from the project page)
  const [activeTab, setActiveTab] = useState<'manuscript' | 'art' | 'design' | 'cover' | 'sample'>(() => {
    const t = new URLSearchParams(location.search).get('track')
    return t === 'art' || t === 'design' || t === 'cover' ? t : 'manuscript'
  })
  const [isCustomizeStagesOpen, setIsCustomizeStagesOpen] = useState(false)
  const [localSkippedStages, setLocalSkippedStages] = useState<Record<string, string[]>>({})
  const [skipReason, setSkipReason] = useState('')
  const [sendPlanningEmail, setSendPlanningEmail] = useState(true)
  const [emailPreview, setEmailPreview] = useState<PlanningEmailPreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)

  // MA-first Step A state (choose workflows & stages after MA completes)
  const [allWorkflowStages, setAllWorkflowStages] = useState<WorkflowStage[]>([])
  const [maInputsData, setMaInputsData] = useState<MaInputsPayload | null>(null)
  const [stepADesignEnabled, setStepADesignEnabled] = useState(false)
  const [stepADesignWf, setStepADesignWf] = useState('')
  // Cover track (like Design): this client's Track = Cover workflows
  const [stepACoverEnabled, setStepACoverEnabled] = useState(false)
  const [stepACoverWf, setStepACoverWf] = useState('')
  const [stepAMsEnabled, setStepAMsEnabled] = useState(true)
  const [stepAMsWf, setStepAMsWf] = useState('')
  const [stepAArtEnabled, setStepAArtEnabled] = useState(false)
  const [stepAArtWf, setStepAArtWf] = useState('')
  const [stepASkipped, setStepASkipped] = useState<Record<TrackKey | 'sample' | 'cover', string[]>>({
    design: ['Manuscript Analysis'],
    cover: ['Manuscript Analysis'],
    manuscript: ['Manuscript Analysis'],
    art: ['Manuscript Analysis'],
    sample: ['Manuscript Analysis'],
  })
  // Sample track: the PM chooses the workflow (client's Track = Sample workflows); nothing is pre-selected
  const [stepASampleWf, setStepASampleWf] = useState('')
  const [sampleWfOptions, setSampleWfOptions] = useState<SampleWorkflow[] | null>(null)
  const [selectedSampleWf, setSelectedSampleWf] = useState('')
  const [savingSampleWf, setSavingSampleWf] = useState(false)
  const [stepAExpanded, setStepAExpanded] = useState(true)
  // Approve while a stage run in parallel with MA is open: the PM's reason popup
  const [parallelGate, setParallelGate] = useState<{
    mode?: 'approve' | 'new'
    reason?: string; targets: Chapter[]; opts?: { notify?: boolean; track?: PlanTrack | null }
    held: { batch: number; stage: string; owner: string | null; due: string | null; chapters: string[] }[]
  } | null>(null)
  const [parallelReason, setParallelReason] = useState('')
  const [applyingWorkflows, setApplyingWorkflows] = useState(false)
  // Art track rows the PM plans (chapter no + art count → "Ch NN - Art", days from the art count) and the Design title
  // part: CH | Book | FM | BM | App | PT (utils/artLabels); src: 'saved' = an art chapter already planned,
  // 'ma' = filled from the MA team's art plan, '' = added here.
  const [stepAArtRows, setStepAArtRows] = useState<StepAArtRow[]>([])
  const [maArtPlanBy, setMaArtPlanBy] = useState<{ by: string | null; at: string | null } | null>(null)
  const firstNameOf = useFirstName()
  const [stepADesignTitle, setStepADesignTitle] = useState('')

  const loadPlanningData = useCallback(async (opts?: { silent?: boolean }) => {
    if (!id) return
    if (!opts?.silent) setLoading(true)
    try {
      const response = await projectsApi.getById(id)
      const proj = response.project as unknown as Project
      setProject(proj)
      setPreviewComposition(proj.composition ?? 'Medium')
      const initialSkipped = ((proj.file_details as Record<string, unknown> | null)?.skipped_stages as Record<string, string[]> | undefined) || {}
      setLocalSkippedStages(initialSkipped)
      // Each track's own start date (tracks arrive at different times), or one date for all tracks
      const fdStarts = (proj.file_details as Record<string, unknown> | null)?.track_start_dates
      const storedStarts = fdStarts && typeof fdStarts === 'object' ? fdStarts as Partial<Record<PlanTrack, string | null>> : {}
      const storedSame = !!(proj.file_details as Record<string, unknown> | null)?.track_start_same
      setTrackStarts(storedStarts)
      setSameStart(storedSame)
      if (storedSame) {
        const one = Object.values(storedStarts).find(Boolean)
        if (one) setPlanningStartDate(one)
      }
      const projectCode = proj.code || proj.project_code || ''

      // Ensure WMS chapter_details are in sync with CMS chapters
      await apiClient.post(`/projects/${id}/sync-chapters`).catch(() => undefined)

      const [chsRaw, masters, stageDetails, calData, allWfsRaw] = await Promise.all([
        chaptersApi.getByProject(projectCode)
          .then(list => list.filter(c => {
            const name = (c.chapters || '').trim().toLowerCase()
            return name !== 'ce support' && !isInputsChapterName(c.chapters)
          }))
          .catch(() => [] as Chapter[]),
        stagesApi.list().catch(() => [] as Stage[]),
        projectCode
          ? stageDetailsApi.listByProject(projectCode).catch(() => [])
          : Promise.resolve([]),
        apiClient.get<CalendarData>('/calendar/holidays').then(r => r.data).catch(() => ({ holidays: [], overrides: [] })),
        workflowsApi.getAllStages().catch(() => [] as WorkflowStage[]),
      ])
      if (calData) setCalendarData(calData)
      setAllWorkflowStages(allWfsRaw || [])

      const fd = (proj.file_details as Record<string, any> | null) || {}
      const maFirstMeta = fd.ma_first && typeof fd.ma_first === 'object' ? fd.ma_first : null
      const maEnabled = Boolean(maFirstMeta?.enabled)

      if (maEnabled) {
        const inp = await inputsApi.get(id).catch(() => null)
        setMaInputsData(inp)
        const tw = (fd.track_workflows && typeof fd.track_workflows === 'object' ? fd.track_workflows : {}) as Record<string, string>
        // Workflows chosen from the project type after MA (app/services/auto_workflows.py) fill blank picks
        const autoPick = (t: string): string => String(fd.auto_workflows?.tracks?.[t]?.workflow || '')
        const hasDesignFiles = Boolean(inp?.files?.some(f => !f.not_needed && f.type === 'Design')) || chsRaw.some(c => c.chapters === 'Design')
        const hasArtChs = chsRaw.some(c => c.chapters.toLowerCase().includes('art'))
        const hasMsChs = chsRaw.some(c => chapterTrack(c.chapters) === 'manuscript')

        setStepADesignEnabled(Boolean(tw.design || hasDesignFiles))
        setStepADesignWf(tw.design || autoPick('design'))
        const hasCoverFiles = Boolean(inp?.files?.some(f => !f.not_needed && f.type === 'Cover')) || chsRaw.some(c => c.chapters === 'Cover')
        setStepACoverEnabled(Boolean(tw.cover || hasCoverFiles))
        setStepACoverWf(tw.cover || autoPick('cover'))
        setStepAMsEnabled(Boolean(tw.manuscript || hasMsChs || (!tw.design && !tw.art)))
        setStepAMsWf(tw.manuscript || proj.workflow_name || autoPick('manuscript'))
        const maPlan = maFirstMeta?.art_plan && typeof maFirstMeta.art_plan === 'object' ? maFirstMeta.art_plan : null
        const maPlanRows: any[] = Array.isArray(maPlan?.rows) ? maPlan.rows : []
        setStepAArtEnabled(Boolean(tw.art || hasArtChs || maPlanRows.length > 0))
        setStepAArtWf(tw.art || autoPick('art'))
        setMaArtPlanBy(maPlanRows.length ? { by: maPlan?.saved_by || null, at: maPlan?.saved_at || null } : null)
        // Art chapters already planned keep their values; the MA art plan fills blanks and adds missing rows.
        const merged = new Map<string, StepAArtRow>()
        for (const c of chsRaw) {
          const parsed = parseArtLabel(c.chapters)
          if (!parsed) continue
          const planned = c.tat_counts?.counts?.[ART_PLANNED_KEY]
          merged.set(artLabel(parsed.part, parsed.no), {
            part: parsed.part,
            no: parsed.no,
            art: planned != null ? String(planned) : '',
            path: c.input_path || '',
            src: 'saved',
          })
        }
        for (const r of maPlanRows) {
          const part = String(r?.part || 'CH')
          const no = String(r?.no ?? '')
          const label = artLabel(part, no)
          if (!label) continue
          const art = r?.art != null ? String(r.art) : ''
          const path = String(r?.path || '')
          const have = merged.get(label)
          if (have) {
            merged.set(label, { ...have, art: have.art || art, path: have.path || path })
          } else {
            const p = parseArtLabel(label)
            merged.set(label, { part: p?.part || part, no: p?.no ?? no, art, path, src: 'ma' })
          }
        }
        setStepAArtRows(Array.from(merged.values()).sort(compareArtRows))
        setStepADesignTitle(chsRaw.find(c => c.chapters === 'Design')?.chapter_title || '')

        const ensureMaSkipped = (arr?: string[]) => Array.from(new Set([...(arr || []), 'Manuscript Analysis']))
        setStepASkipped({
          design: ensureMaSkipped(initialSkipped.design),
          cover: ensureMaSkipped((initialSkipped as Record<string, string[] | undefined>).cover),
          manuscript: ensureMaSkipped(initialSkipped.manuscript),
          art: ensureMaSkipped(initialSkipped.art),
          sample: ensureMaSkipped((initialSkipped as Record<string, string[] | undefined>).sample),
        })
        setStepASampleWf(tw.sample || '')
        const needsStepA = !proj.workflow_name && chsRaw.some(c => !c.workflow?.trim())
        setStepAExpanded(needsStepA)
      } else {
        setMaInputsData(null)
      }

      // Only redirect to mapping if project is still in Planning status AND has no chapters AND is not MA-first.
      // If the project is already Active or Completed and chapters were deleted, stay on the planning page.
      const isAlreadyApproved = proj.status === 'Active' || proj.status === 'Completed' || proj.status === 'On Hold'
      if (!isAlreadyApproved && !maEnabled && chsRaw.filter(c => c.chapters !== 'Design').length === 0) {
        navigate(`/projects/${id}/mapping`, { replace: true })
        return
      }

      // Samples come in through MA like chapters and are planned here on their own Sample workflow.
      setChapters(chsRaw)
      if (chsRaw.some(c => isSampleChapter(c.chapters))) {
        projectTracksApi.sampleWorkflows(proj.id).then(r => setSampleWfOptions(r.workflows)).catch(() => setSampleWfOptions([]))
      }
      setStageMasters(masters)

      // Find unique workflows across all chapters, including default project workflow
      const uniqueWfs = Array.from(new Set(chsRaw.map(c => c.workflow).filter(Boolean))) as string[]
      if (proj.workflow_name && !uniqueWfs.includes(proj.workflow_name)) {
        uniqueWfs.push(proj.workflow_name)
      }

      // Fetch all unique workflows stages
      const wfPromises = uniqueWfs.map(wf =>
        workflowsApi.getWorkflow(wf)
          .then(stages => ({ workflowName: wf, stages }))
          .catch(() => ({ workflowName: wf, stages: [] as WorkflowStage[] }))
      )
      const wfsList = await Promise.all(wfPromises)

      const wfMapObj: Record<string, WorkflowStage[]> = {}
      wfsList.forEach(({ workflowName, stages }) => {
        wfMapObj[workflowName] = orderStages(stages)
      })
      setWfStagesMap(wfMapObj)

      let loaded: Record<number, Record<string, number | null>> = {}
      let dMap = new Map<string, { days: number; isOverdue: boolean }>()
      let datesMap: Record<string, { start: Date; due: Date }> = {}
      const startsMap: Record<string, Date> = {}
      let compStages = new Set<string>()
      let histMap = new Map<string, StageHistoryEntry[]>()
      let maxDue: Date | null = null

      if (stageDetails.length > 0 && chsRaw.length > 0) {
        const sorted = [...stageDetails].sort(
          (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
        )
        const slaSeen = new Set<string>()

        for (const d of sorted) {
          const key = `${d.chapters}||${d.stage_name}`
          if (d.stage_status === 'Completed') {
            compStages.add(key)
          }
          if (d.history && Array.isArray(d.history) && d.history.length > 0 && !histMap.has(key)) {
            histMap.set(key, d.history)
          }
          if (!slaSeen.has(key) && d.sla != null) {
            slaSeen.add(key)
            const ch = chsRaw.find(c => c.chapters === d.chapters)
            if (ch) {
              if (!loaded[ch.id]) loaded[ch.id] = {}
              loaded[ch.id][d.stage_name] = d.sla
            }
          }
          if (d.actual_start_date && !d.actual_end_date && d.stage_status !== 'Completed' && !startsMap[key]) {
            startsMap[key] = new Date(d.actual_start_date)
          }
          if (d.planned_start_date && d.planned_end_date) {
            if (!datesMap[key]) {
              datesMap[key] = {
                start: new Date(d.planned_start_date),
                due: new Date(d.planned_end_date)
              }
            }
          }
          if (d.planned_end_date) {
            const due = new Date(d.planned_end_date)
            if (!maxDue || due > maxDue) maxDue = due
          }
        }

        // Calculate delays & overdue days per chapter stage matching workflow logic
        const todayStr = new Date().toISOString().split('T')[0]
        const byChMap = new Map<string, any[]>()
        stageDetails.forEach((d: any) => {
          if (!byChMap.has(d.chapters)) byChMap.set(d.chapters, [])
          byChMap.get(d.chapters)!.push(d)
        })

        byChMap.forEach((chDetails, chName) => {
          const chSorted = [...chDetails].sort((a: any, b: any) => (a.id || 0) - (b.id || 0))
          const chObj = chsRaw.find(c => c.chapters === chName)
          let activeIdx = -1
          if (chObj?.stage_name) {
            activeIdx = chSorted.findIndex(s => s.stage_name?.trim().toLowerCase() === chObj.stage_name?.trim().toLowerCase())
          }
          if (activeIdx === -1) {
            activeIdx = chSorted.findIndex(s => {
              const st = (s.stage_status || '').toLowerCase()
              return st !== 'completed' && st !== 'complete' && !s.actual_end_date
            })
          }
          if (activeIdx === -1) {
            activeIdx = chSorted.length - 1
          }

          chSorted.forEach((s, idx) => {
            if (idx > activeIdx) return
            const sEnd = s.planned_end_date ? s.planned_end_date.split('T')[0] : ''
            const aEnd = s.actual_end_date ? s.actual_end_date.split('T')[0] : ''
            const isCompleted = Boolean(aEnd || (s.stage_status || '').toLowerCase() === 'completed')
            const cellKey = `${chName}||${s.stage_name}`

            if (isCompleted && sEnd && aEnd && aEnd > sEnd) {
              const diff = Math.floor((new Date(aEnd).getTime() - new Date(sEnd).getTime()) / (1000 * 60 * 60 * 24))
              dMap.set(cellKey, { days: Math.max(1, diff), isOverdue: false })
            } else if (!isCompleted && idx === activeIdx && sEnd && sEnd < todayStr) {
              const diff = Math.floor((new Date(todayStr).getTime() - new Date(sEnd).getTime()) / (1000 * 60 * 60 * 24))
              dMap.set(cellKey, { days: Math.max(1, diff), isOverdue: true })
            } else if (s.delayed && s.delay_days != null && s.delay_days > 0) {
              dMap.set(cellKey, { days: s.delay_days, isOverdue: false })
            }
          })
        })
      }
      setCompletedStages(compStages)
      setStageHistoryMap(histMap)
      setCellSlas(loaded)
      setDelayMap(dMap)
      setDbDates(datesMap)
      setActualStarts(startsMap)
      setActualFinalDue(maxDue)
    } catch {
      toast.error('Failed to load project')
    } finally {
      if (!opts?.silent) setLoading(false)
    }
  }, [id])

  const isStageCompleted = useCallback((chapter: Chapter, stageName: string) => {
    if (chapter.status === 'Completed') return true
    const key = `${chapter.chapters}||${stageName}`
    if (completedStages.has(key)) return true

    // Progression check: if chapter has moved past this stage in its workflow, it is completed
    if (chapter.stage_name) {
      const wfName = chapter.workflow || project?.workflow_name || ''
      const wfStages = wfStagesMap[wfName] ?? []
      const curIdx = wfStages.findIndex(ws => ws.stage_name === chapter.stage_name)
      const stageIdx = wfStages.findIndex(ws => ws.stage_name === stageName)
      if (curIdx !== -1 && stageIdx !== -1 && stageIdx < curIdx) {
        return true
      }
    }
    return false
  }, [completedStages, wfStagesMap, project?.workflow_name])

  useEffect(() => { loadPlanningData() }, [loadPlanningData])


  const isFirstCompChange = useRef(true)
  useEffect(() => {
    if (isFirstCompChange.current) {
      if (previewComposition !== null) {
        isFirstCompChange.current = false
      }
      return
    }
    setCellSlas({})
  }, [previewComposition])

  // Edit stages › Add: the stages this client can use
  const clientStageNames = useMemo(
    () => clientStageNamesFor(allWorkflowStages, stageMasters, project?.division_code),
    [allWorkflowStages, stageMasters, project?.division_code])

  const masterMap = useMemo(() => {
    const m = new Map<string, Stage>()
    stageMasters.forEach(s => m.set(s.stage_name, s))
    return m
  }, [stageMasters])

  // Partition chapters into Design, Manuscripts, and Art tracks
  const designChapters = useMemo(() => chapters.filter(c => c.chapters === 'Design'), [chapters])
  const coverChapters = useMemo(() => chapters.filter(c => c.chapters === 'Cover'), [chapters])
  const manuscriptChapters = useMemo(() => chapters.filter(c => c.chapters !== 'Design' && c.chapters !== 'Cover' && !isSampleChapter(c.chapters) && !c.chapters.toLowerCase().includes('art')), [chapters])
  const artChapters = useMemo(() => chapters.filter(c => !isSampleChapter(c.chapters) && c.chapters.toLowerCase().includes('art')), [chapters])
  // Samples (Type = Sample at chapter mapping): each runs its own Sample workflow; one table per workflow
  const sampleChapters = useMemo(() => chapters.filter(c => isSampleChapter(c.chapters)), [chapters])
  const sampleWorkflowGroups = useMemo(
    () => Array.from(new Set(sampleChapters.map(c => (c.workflow || '').trim()))).sort((a, b) => (a ? 1 : 0) - (b ? 1 : 0) || a.localeCompare(b)),
    [sampleChapters])
  const activeSampleWf = sampleWorkflowGroups.includes(selectedSampleWf) ? selectedSampleWf : (sampleWorkflowGroups.find(Boolean) ?? sampleWorkflowGroups[0] ?? '')
  const samplesWithoutWorkflow = useMemo(() => sampleChapters.filter(c => !(c.workflow || '').trim()), [sampleChapters])

  // Select active track chapters
  const activeChapters = useMemo(() => {
    if (activeTab === 'design') return designChapters
    if (activeTab === 'cover') return coverChapters
    if (activeTab === 'art') return artChapters
    if (activeTab === 'sample') return sampleChapters.filter(c => (c.workflow || '').trim() === activeSampleWf)
    return manuscriptChapters
  }, [activeTab, designChapters, coverChapters, artChapters, manuscriptChapters, sampleChapters, activeSampleWf])

  // Get active workflow and stages based on the selected tab
  const activeWorkflowName = useMemo(() => {
    if (activeTab === 'design') return mainWorkflow(designChapters.map(c => c.workflow)) || project?.workflow_name || ''
    if (activeTab === 'cover') return mainWorkflow(coverChapters.map(c => c.workflow)) || ''
    if (activeTab === 'art') return mainWorkflow(artChapters.map(c => c.workflow)) || project?.workflow_name || ''
    if (activeTab === 'sample') return activeSampleWf
    return mainWorkflow(manuscriptChapters.map(c => c.workflow)) || project?.workflow_name || ''
  }, [activeTab, designChapters, coverChapters, artChapters, manuscriptChapters, project, activeSampleWf])

  // Chapters of this tab on another workflow (a project copy made by Edit stages) → "Chapter 19: … · v1"
  const otherWorkflowChapters = useMemo(() => {
    if (activeTab === 'sample') return [] as { wf: string; chapters: string[] }[]
    const m = new Map<string, string[]>()
    for (const c of activeChapters) {
      const wf = (c.workflow || '').trim()
      if (wf && wf !== activeWorkflowName) m.set(wf, [...(m.get(wf) ?? []), c.chapters])
    }
    return Array.from(m, ([wf, chapters]) => ({ wf, chapters }))
  }, [activeTab, activeChapters, activeWorkflowName])

  const currentOrderedStages = useMemo(() => {
    const main = wfStagesMap[activeWorkflowName] ?? []
    const others = otherWorkflowChapters.map(o => wfStagesMap[o.wf] ?? [])
    const byName = new Map<string, WorkflowStage>()
    for (const list of [main, ...others]) for (const st of list) if (!byName.has(st.stage_name)) byName.set(st.stage_name, st)
    const raw = others.length === 0 ? main
      : mergeStageOrders([main, ...others].map(l => l.map(st => st.stage_name))).map(n => byName.get(n)!)
    const skippedList = localSkippedStages[activeTab] || []
    if (skippedList.length === 0) return raw
    const skippedSet = new Set(skippedList)
    return raw.filter(s => !skippedSet.has(s.stage_name))
  }, [activeWorkflowName, otherWorkflowChapters, wfStagesMap, localSkippedStages, activeTab])

  const sampleChapterName = useMemo(() => {
    const fd = project?.file_details as Record<string, unknown> | null
    return (fd?.sample_chapter as string) || (fd?.sample_chapter_name as string) || null
  }, [project])

  /** A track's schedule starts on its own date ("Same start date for all tracks" = the one date), else the project start. */
  const trackAnchor = useCallback((t: PlanTrack): string => {
    const own = sameStart ? null : trackStarts[t]
    return own || planningStartDate || project?.created_at || new Date().toISOString()
  }, [sameStart, trackStarts, planningStartDate, project?.created_at])
  /** Only the track being adjusted has editable dates; with no track named (resume from hold) every track does. */
  const adjustingOf = useCallback(
    (t: PlanTrack) => isAdjusting && (adjustingTrack == null || adjustingTrack === t),
    [isAdjusting, adjustingTrack],
  )

  const baseSchedule = useMemo((): StageSchedule[] => {
    if (!project || currentOrderedStages.length === 0) return []
    return buildBaseSchedule(currentOrderedStages, masterMap, previewComposition, trackAnchor(activeTab), calendarData, project.division_code)
  }, [project, currentOrderedStages, masterMap, previewComposition, trackAnchor, activeTab, calendarData])

  const baseSlaMap = useMemo(() => {
    const m = new Map<string, number | null>()
    baseSchedule.forEach(s => m.set(s.stageName, s.slaDays))
    return m
  }, [baseSchedule])

  // ── Stage groups (planning rows): workflow override → Stage Master group → the stage on its own ──
  const masterGroupMap = useMemo(
    () => new Map(stageMasters.map(st => [st.stage_name, st.stage_group ?? null])),
    [stageMasters],
  )
  const wfGroupMap = useMemo(
    () => new Map(currentOrderedStages.map(st => [st.stage_name, st.stage_group ?? null])),
    [currentOrderedStages],
  )
  const planBlocks = useMemo(
    () => groupStages(baseSchedule.map(st => st.stageName), st => stageGroupOf(st, wfGroupMap.get(st), masterGroupMap)),
    [baseSchedule, wfGroupMap, masterGroupMap],
  )
  const hasStageGroups = planBlocks.some(b => b.group)
  const [planLayout, setPlanLayoutState] = useState<PlanLayout>(() => {
    try { return localStorage.getItem(PLAN_LAYOUT_KEY) === 'classic' ? 'classic' : 'grouped' } catch { return 'grouped' }
  })
  const setPlanLayout = (v: PlanLayout) => {
    setPlanLayoutState(v)
    try { localStorage.setItem(PLAN_LAYOUT_KEY, v) } catch { /* private mode */ }
  }
  const showGrouped = hasStageGroups && planLayout === 'grouped'
  /** Open group rows, keyed `${tab}:${block index}`. */
  const [openBlocks, setOpenBlocks] = useState<Set<string>>(new Set())
  /** "Show" filter: '' = all groups, else the block index. */
  const [groupShow, setGroupShow] = useState('')
  useEffect(() => { setGroupShow('') }, [activeTab, activeWorkflowName])

  const pageNormMap = useMemo(() => {
    const m = new Map<string, number | null>()
    baseSchedule.forEach(s => m.set(s.stageName, s.pageNorm ?? null))
    return m
  }, [baseSchedule])

  const alreadyApproved = project?.status === 'Active' || project?.status === 'Completed' || project?.status === 'On Hold'
  const isEditable = !alreadyApproved || adjustingOf(activeTab)

  // Project deadline ceiling (cannot be exceeded)
  const projectDueDateStr = project?.due_date ? String(project.due_date).split('T')[0] : null
  const projectDueDate = useMemo(() => {
    if (!projectDueDateStr) return null
    return new Date(projectDueDateStr + 'T00:00:00')
  }, [projectDueDateStr])

  // Chapters with at least one persisted StageDetail row (i.e. already planned/approved).
  // A chapter added after the project was approved has none of these yet and needs its
  // own pass through planning — it must never be silently folded into the locked table.
  const plannedChapterNumbers = useMemo(() => {
    const s = new Set<string>()
    Object.keys(dbDates).forEach(key => s.add(key.split('||')[0]))
    return s
  }, [dbDates])

  // Step A stays open until manuscript / art / design work is planned. Samples planned first (the client's
  // sample before the live chapters) make the project Active, but the live chapters still need their workflows.
  const productionPlanned = useMemo(
    () => [...plannedChapterNumbers].some(c => ['manuscript', 'art', 'design', 'cover'].includes(chapterTrack(c))),
    [plannedChapterNumbers],
  )
  const stepALocked = alreadyApproved && productionPlanned

  // ── Resume from hold (Planning page) ──
  // The PM sets the received date of the current stage; Adjust mode re-plans the not-completed stages from it;
  // "Approve & resume" saves those dates (no planning email) and then closes the hold.
  const ownHeldLabels = useMemo(() => new Set((holds?.chapter_holds ?? []).map(h => h.chapters || '')), [holds])
  const resumeMode = useMemo(() => {
    if (resumeParam === 'project' && holds?.project_hold) {
      return { kind: 'project' as const, hold: holds.project_hold, chapterId: 0, label: '' }
    }
    if (resumeParam === 'chapter' && holds && !holds.project_hold) {
      const ch = chapters.find(c => c.id === resumeChapterParam)
      const h = ch ? holds.chapter_holds.find(x => x.chapters === ch.chapters) : undefined
      if (ch && h) return { kind: 'chapter' as const, hold: h, chapterId: ch.id, label: ch.chapters }
    }
    return null
  }, [resumeParam, resumeChapterParam, holds, chapters])
  const resumeTargets = useMemo(() => {
    if (!resumeMode) return [] as Chapter[]
    if (resumeMode.kind === 'chapter') return chapters.filter(c => c.id === resumeMode.chapterId)
    // project: every planned, not-completed chapter that isn't on its own hold
    return chapters.filter(c => plannedChapterNumbers.has(c.chapters) && c.status !== 'complete' && !ownHeldLabels.has(c.chapters))
  }, [resumeMode, chapters, plannedChapterNumbers, ownHeldLabels])
  const ownHeldCount = resumeMode?.kind === 'project' ? ownHeldLabels.size : 0
  const resumeTargetKey = resumeTargets.map(c => `${c.id}:${c.stage_name ?? ''}`).join(',')
  useEffect(() => {
    if (!resumeMode || resumeTargets.length === 0) return
    setAdjustingTrack(null)   // resume re-plans every held chapter, whatever its track
    setIsAdjusting(true)
    setCellStarts(prev => {
      const next = { ...prev }
      for (const c of resumeTargets) {
        if (c.stage_name) next[c.id] = { ...(next[c.id] ?? {}), [c.stage_name]: resumeDate }
      }
      return next
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resumeMode?.kind, resumeMode?.chapterId, resumeTargetKey, resumeDate])

  function cancelResume() {
    setCellStarts({})
    setIsAdjusting(false)
    navigate(`/projects/${id}/planning`, { replace: true })
  }

  async function handleApproveAndResume() {
    if (!project || !resumeMode) return
    setResuming(true)
    try {
      const saved = await executeApprove(`Resumed from hold — received ${resumeDate}`, resumeTargets, { notify: false })
      if (!saved) return
      try {
        const closed = resumeMode.kind === 'project'
          ? await chaptersApi.closeProjectHold(project.id, resumeDate)
          : await chaptersApi.closeChapterHold(project.id, resumeMode.chapterId, resumeDate)
        // "Chapter / Project Resumed" email to the stage owners (replaces "Plan Updated"): sent only if approved
        showPlanEmailDrafts(closed)
      } catch (err) {
        toast.error(apiError(err, 'The new dates are saved, but the hold could not be closed — press Approve & resume again.'))
        return
      }
      toast.success(resumeMode.kind === 'project'
        ? 'Project resumed — chapters are back in production.'
        : `${resumeMode.label} resumed — back in production.`)
      setCellStarts({})
      navigate(`/projects/${id}/planning`, { replace: true })
      reloadHolds()
      await loadPlanningData({ silent: true })
    } finally {
      setResuming(false)
    }
  }

  // Track-level schedules computed with staggered delivery windows across chapters
  const allTrackSchedules = useMemo(() => {
    if (!project || chapters.length === 0) return new Map<number, StageSchedule[]>()
    const resultMap = new Map<number, StageSchedule[]>()
    const planTat = (stages: WorkflowStage[]): PlanTat => ({
      level: levelIndex(previewComposition),
      rules: new Map(stages.map(ws => {
        const m = masterMap.get(ws.stage_name)
        return [ws.stage_name, m ? stageRule(m, project.division_code) : null]
      })),
    })

    // Manuscript / Art / Design: chapters are planned on their OWN workflow. After "Edit stages" only some
    // chapters move to a project copy (e.g. Art Corrections for Chapter 19), so each workflow group gets its own
    // stage list — a chapter never shows a stage its workflow doesn't have.
    const trackGroups: { key: 'manuscript' | 'art' | 'design' | 'cover'; chs: Chapter[]; fallback: string }[] = [
      { key: 'manuscript', chs: manuscriptChapters, fallback: project.workflow_name || '' },
      { key: 'art', chs: artChapters, fallback: '' },
      { key: 'design', chs: designChapters, fallback: '' },
      { key: 'cover', chs: coverChapters, fallback: '' },
    ]
    for (const { key, chs, fallback } of trackGroups) {
      if (chs.length === 0) continue
      const anchor = trackAnchor(key)
      const adjusting = adjustingOf(key)
      const trackDefault = mainWorkflow(chs.map(c => c.workflow)) || fallback
      const skipped = new Set(localSkippedStages[key] || [])
      const byWf = new Map<string, Chapter[]>()
      for (const c of chs) {
        const wf = (c.workflow || '').trim() || trackDefault
        if (!byWf.has(wf)) byWf.set(wf, [])
        byWf.get(wf)!.push(c)
      }
      for (const [wf, group] of byWf) {
        const stages = (wfStagesMap[wf] ?? []).filter(st => !skipped.has(st.stage_name))
        const base = buildBaseSchedule(stages, masterMap, previewComposition, anchor, calendarData, project.division_code)
        const baseSla = new Map<string, number | null>()
        const pageNorm = new Map<string, number | null>()
        base.forEach(st => {
          baseSla.set(st.stageName, st.slaDays)
          pageNorm.set(st.stageName, st.pageNorm ?? null)
        })
        const scheds = buildTrackSchedules(
          group,
          stages,
          baseSla,
          cellSlas,
          anchor,
          pageNorm,
          anchor,
          dbDates,
          isStageCompleted,
          alreadyApproved,
          adjusting,
          plannedChapterNumbers,
          cellStarts,
          calendarData,
          planTat(stages),
          actualStarts,
        )
        scheds.forEach((v, k) => resultMap.set(k, v))
      }
    }

    // Sample track: one schedule per Sample workflow (a sample without a workflow has none until the PM chooses)
    const sampleSkipped = new Set(localSkippedStages['sample'] || [])
    const anchor = trackAnchor('sample')
    for (const wf of new Set(sampleChapters.map(c => (c.workflow || '').trim()))) {
      if (!wf) continue
      const smpStages = (wfStagesMap[wf] ?? []).filter(s => !sampleSkipped.has(s.stage_name))
      if (smpStages.length === 0) continue
      const smpBase = buildBaseSchedule(smpStages, masterMap, previewComposition, anchor, calendarData, project.division_code)
      const smpBaseSla = new Map<string, number | null>()
      const smpPageNorm = new Map<string, number | null>()
      smpBase.forEach(s => {
        smpBaseSla.set(s.stageName, s.slaDays)
        smpPageNorm.set(s.stageName, s.pageNorm ?? null)
      })
      const smpScheds = buildTrackSchedules(
        sampleChapters.filter(c => (c.workflow || '').trim() === wf),
        smpStages,
        smpBaseSla,
        cellSlas,
        anchor,
        smpPageNorm,
        anchor,
        dbDates,
        isStageCompleted,
        alreadyApproved,
        adjustingOf('sample'),
        plannedChapterNumbers,
        cellStarts,
        calendarData,
        planTat(smpStages),
        actualStarts,
      )
      smpScheds.forEach((v, k) => resultMap.set(k, v))
    }

    return resultMap
  }, [project, chapters, manuscriptChapters, artChapters, designChapters, coverChapters, sampleChapters, localSkippedStages, wfStagesMap, masterMap, previewComposition, trackAnchor, adjustingOf, cellSlas, cellStarts, dbDates, actualStarts, isStageCompleted, alreadyApproved, plannedChapterNumbers, calendarData])

  const chapterSchedules = allTrackSchedules

  function handleCellSlaChange(chId: number, stageName: string, raw: string) {
    if (raw === '') {
      setCellSlas(prev => {
        const next = { ...prev, [chId]: { ...(prev[chId] ?? {}) } }
        delete next[chId][stageName]
        return next
      })
    } else {
      const val = parseInt(raw, 10)
      if (!isNaN(val) && val >= 0) {
        setCellSlas(prev => ({ ...prev, [chId]: { ...(prev[chId] ?? {}), [stageName]: val } }))
      }
    }
  }

  function handleStartDateChange(chId: number, stageName: string, newDateStr: string, currentSla: number | null) {
    if (!newDateStr) {
      setCellStarts(prev => {
        const next = { ...prev, [chId]: { ...(prev[chId] ?? {}) } }
        delete next[chId][stageName]
        return next
      })
      return
    }

    if (projectDueDateStr && newDateStr > projectDueDateStr) {
      toast.error(`Start date cannot be after the project due date (${fmt(new Date(projectDueDateStr + 'T00:00:00'))})`)
      return
    }

    setCellStarts(prev => ({
      ...prev,
      [chId]: { ...(prev[chId] ?? {}), [stageName]: newDateStr }
    }))
  }

  function handleDueDateChange(chId: number, stageName: string, startDate: Date, newDateStr: string) {
    if (!newDateStr) return
    const newDue = new Date(newDateStr + 'T00:00:00')
    const startZero = ensureWorkingDay(new Date(startDate), calendarData)
    startZero.setHours(0, 0, 0, 0)
    // Inverse of slaDueDate: working days from start to due, counting start as day 1
    const diffDays = newDue.getTime() < startZero.getTime()
      ? 0
      : countWorkingDays(startZero, newDue, calendarData) + 1

    if (projectDueDateStr && newDateStr > projectDueDateStr) {
      toast.error(`Date cannot be above the project due date (${fmt(new Date(projectDueDateStr + 'T00:00:00'))})`)
      return
    }

    setCellSlas(prev => ({
      ...prev,
      [chId]: { ...(prev[chId] ?? {}), [stageName]: diffDays }
    }))
  }

  async function openEmailPreview() {
    if (!project) return
    setPreviewLoading(true)
    try {
      // Re-approval: preview the real "Plan updated" mail with the unsaved dates (one track's owners when adjusting a track)
      if (alreadyApproved && pendingApprove) {
        const chs = (pendingApprove.targets ?? chapters).filter(c => !sampleWithoutWorkflow(c))
        const items = chs.flatMap(ch => getScheduleForChapter(ch).map(s => ({
          chapters: ch.chapters,
          stage_name: s.stageName,
          planned_start_date: toLocalISOString(s.start),
          planned_end_date: toLocalISOString(s.due),
        })))
        setEmailPreview(await stageDetailsApi.planUpdatedPreview({
          project: project.code || project.project_code || '',
          workflow: project.workflow_name || undefined,
          reason: adjustmentReason.trim() || undefined,
          track: pendingApprove.track ?? null,
          items,
        }))
        return
      }
      const preview = await stageDetailsApi.planningEmailPreview({
        project: project.code || project.project_code || '',
        workflow: project.workflow_name || undefined,
        reason: adjustmentReason.trim() || undefined,
      })
      setEmailPreview(preview)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      toast.error(`Could not load email preview: ${msg}`)
    } finally {
      setPreviewLoading(false)
    }
  }

  const unplannedChapters = useMemo(
    () => alreadyApproved ? chapters.filter(ch => !plannedChapterNumbers.has(ch.chapters) && !sampleWithoutWorkflow(ch)) : [],
    [alreadyApproved, chapters, plannedChapterNumbers]
  )

  // "Batch 3 ready to plan · Manuscript: 61, 62 · Art: Ch 61 - Art (18 art)" — which MA batch made these chapters.
  const newBatchSummary = useMemo(() => {
    const fd = (project?.file_details as Record<string, any> | null) || {}
    const batches = fd?.ma_first?.batches && typeof fd.ma_first.batches === 'object' ? fd.ma_first.batches : {}
    const names = new Set(unplannedChapters.map(c => c.chapters))
    const nos = Object.entries(batches as Record<string, any>)
      .filter(([, b]) => Array.isArray(b?.created_chapters) && b.created_chapters.some((x: string) => names.has(String(x))))
      .map(([k]) => Number(k))
      .filter(n => Number.isFinite(n))
      .sort((a, b) => a - b)
    const title = nos.length ? `${nos.map(n => batchLabel(n)).join(' + ')} ready to plan` : 'New batch'
    const ms: string[] = []
    const art: string[] = []
    const other: string[] = []
    const sample: string[] = []
    for (const c of unplannedChapters) {
      if (isSampleChapter(c.chapters)) {
        sample.push(c.chapters)
      } else if (parseArtLabel(c.chapters) || /\bart\b/i.test(c.chapters)) {
        const n = c.tat_counts?.counts?.[ART_PLANNED_KEY]
        art.push(n != null ? `${c.chapters} (${n} art)` : c.chapters)
      } else if (c.chapters === 'Design') {
        other.push('Design')
      } else {
        ms.push(c.chapters)
      }
    }
    return { title, ms, art, other, sample }
  }, [project?.file_details, unplannedChapters])

  const plannedChapters = useMemo(
    () => alreadyApproved ? chapters.filter(ch => plannedChapterNumbers.has(ch.chapters)) : chapters,
    [alreadyApproved, chapters, plannedChapterNumbers]
  )

  const getScheduleForChapter = useCallback((ch: Chapter) => {
    return allTrackSchedules.get(ch.id) ?? []
  }, [allTrackSchedules])

  const manuscriptFinalDue = useMemo(() => {
    let max: Date | null = null
    for (const ch of manuscriptChapters) {
      const sched = allTrackSchedules.get(ch.id)
      const last = sched && sched.length > 0 ? sched[sched.length - 1].due : null
      if (last && (!max || last > max)) max = last
    }
    return max
  }, [manuscriptChapters, allTrackSchedules])

  const artFinalDue = useMemo(() => {
    let max: Date | null = null
    for (const ch of artChapters) {
      const sched = allTrackSchedules.get(ch.id)
      const last = sched && sched.length > 0 ? sched[sched.length - 1].due : null
      if (last && (!max || last > max)) max = last
    }
    return max
  }, [artChapters, allTrackSchedules])

  const designFinalDue = useMemo(() => {
    let max: Date | null = null
    for (const ch of designChapters) {
      const sched = allTrackSchedules.get(ch.id)
      const last = sched && sched.length > 0 ? sched[sched.length - 1].due : null
      if (last && (!max || last > max)) max = last
    }
    return max
  }, [designChapters, allTrackSchedules])

  const coverFinalDue = useMemo(() => {
    let max: Date | null = null
    for (const ch of coverChapters) {
      const sched = allTrackSchedules.get(ch.id)
      const last = sched && sched.length > 0 ? sched[sched.length - 1].due : null
      if (last && (!max || last > max)) max = last
    }
    return max
  }, [coverChapters, allTrackSchedules])

  // Samples: their own last due (never the book's final due)
  const sampleFinalDue = useMemo(() => {
    let max: Date | null = null
    for (const ch of sampleChapters) {
      const sched = allTrackSchedules.get(ch.id)
      const last = sched && sched.length > 0 ? sched[sched.length - 1].due : null
      if (last && (!max || last > max)) max = last
    }
    return max
  }, [sampleChapters, allTrackSchedules])

  // Combined final due used for Approve (latest across all tracks)
  const bookFinalDue = useMemo(() => {
    const candidates = [manuscriptFinalDue, artFinalDue, designFinalDue, coverFinalDue].filter(Boolean) as Date[]
    return candidates.length > 0 ? candidates.reduce((a, b) => (b > a ? b : a)) : null
  }, [manuscriptFinalDue, artFinalDue, designFinalDue, coverFinalDue])
  // A batch with samples only (live chapters come later) is approved on the samples' last due
  const finalDue = bookFinalDue ?? sampleFinalDue

  // Check if final deliverable date exceeds the project due date
  const isExceedingDueDate = useMemo(() => {
    if (!projectDueDateStr || !finalDue) return false
    const finalDueStr = toLocalDateStr(finalDue)
    return finalDueStr > projectDueDateStr
  }, [projectDueDateStr, finalDue])

  // Final due for the currently visible tab
  const activeTabFinalDue = useMemo(() => {
    if (activeTab === 'art') return artFinalDue
    if (activeTab === 'design') return designFinalDue
    if (activeTab === 'cover') return coverFinalDue
    if (activeTab === 'sample') return sampleFinalDue
    return manuscriptFinalDue
  }, [activeTab, manuscriptFinalDue, artFinalDue, designFinalDue, coverFinalDue, sampleFinalDue])

  // ── Planning by track: each track card / toolbar reads these (one source per track) ──
  const trackInfo = useMemo(() => {
    const defs: { key: PlanTrack; icon: string; label: string; chs: Chapter[]; finish: Date | null }[] = [
      { key: 'manuscript', icon: '📚', label: 'Manuscripts', chs: manuscriptChapters, finish: manuscriptFinalDue },
      { key: 'art', icon: '📐', label: 'Art Tracks', chs: artChapters, finish: artFinalDue },
      { key: 'design', icon: '🎨', label: 'Design', chs: designChapters, finish: designFinalDue },
      { key: 'cover', icon: '📕', label: 'Cover', chs: coverChapters, finish: coverFinalDue },
      { key: 'sample', icon: '🧪', label: 'Samples', chs: sampleChapters, finish: sampleFinalDue },
    ]
    return defs.map(d => {
      const planned = d.chs.filter(c => plannedChapterNumbers.has(c.chapters))
      const unplanned = alreadyApproved ? d.chs.filter(c => !plannedChapterNumbers.has(c.chapters) && !sampleWithoutWorkflow(c)) : []
      const workflow = d.key === 'sample'
        ? Array.from(new Set(d.chs.map(c => (c.workflow || '').trim()).filter(Boolean))).join(', ')
        : (mainWorkflow(d.chs.map(c => c.workflow)) || (d.key === 'manuscript' ? project?.workflow_name || '' : ''))
      return { ...d, planned, unplanned, approved: planned.length > 0, workflow }
    })
  }, [manuscriptChapters, artChapters, designChapters, coverChapters, sampleChapters, manuscriptFinalDue, artFinalDue, designFinalDue,
    coverFinalDue, sampleFinalDue, plannedChapterNumbers, alreadyApproved, project?.workflow_name])
  const activeTrack = trackInfo.find(t => t.key === activeTab) ?? trackInfo[0]
  const activeUnplanned = activeTrack.unplanned

  /** Save a track's start date (or the one date of every track). The schedule moves at once; the server keeps it. */
  async function saveTrackStart(track: PlanTrack | null, value: string | null, same: boolean) {
    if (!project) return
    if (same) setPlanningStartDate(value)
    else if (track) setTrackStarts(prev => ({ ...prev, [track]: value }))
    setSameStart(same)
    try {
      const r = await projectTracksApi.setTrackStart(project.id, { track, start_date: value, same_for_all: same })
      setTrackStarts(r.track_start_dates)
      setSameStart(r.same_for_all)
    } catch (err) {
      toast.error(apiError(err, 'The start date was not saved'))
    }
  }

  function startAdjusting(track: PlanTrack) {
    setAdjustingTrack(track)
    setIsAdjusting(true)
  }

  function cancelAdjusting() {
    // Discard unsaved adjustments: loadPlanningData resets due/SLA, but the start-date overrides live outside it.
    setCellStarts({})
    setIsAdjusting(false)
    setAdjustingTrack(null)
    loadPlanningData({ silent: true })
  }

  function toLocalDateStr(d: Date): string {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  }

  async function handleApprove(targetChaptersParam?: Chapter[], track?: PlanTrack | null) {
    if (!project || !finalDue) return

    // Guard: Final due cannot exceed project due date
    if (projectDueDateStr && toLocalDateStr(finalDue) > projectDueDateStr) {
      toast.error(`Adjusted final deliverable date (${fmt(finalDue)}) cannot be above the project due date (${fmt(projectDueDate!)})`)
      return
    }

    // Prompt for adjustment reason if re-approving an existing plan
    setSendPlanningEmail(true)
    if (alreadyApproved) {
      setAdjustmentReason('')
      setPendingApprove({ targets: targetChaptersParam, track: track ?? null })
      setRecipients(null)
      if (track) {
        // "Mail to" box: only this track's workflow stage owners (PM in CC)
        projectTracksApi.planRecipients(project.id, track).then(setRecipients).catch(() => setRecipients(null))
      }
      setIsReasonModalOpen(true)
      return
    }

    await executeApprove(undefined, targetChaptersParam, { track })
  }

  /** Returns true when the plan was saved. `opts.notify` overrides the planning-email toggle (resume from hold: no email).
   *  `opts.track`: only this track was changed, so only its owners get the "Plan updated" mail. */
  /** The server held the chapters for an open parallel stage (409 PARALLEL_STAGE_OPEN): ask for the reason. */
  function openGateFromServer(err: unknown, gate: { mode: 'approve' | 'new'; reason?: string; targets: Chapter[]; opts?: { notify?: boolean; track?: PlanTrack | null } }): boolean {
    const d = (err as any)?.response?.data?.detail
    if ((err as any)?.response?.status !== 409 || d?.code !== 'PARALLEL_STAGE_OPEN') return false
    setParallelGate({ ...gate, held: (d.stages || []).map((x: any) => ({ batch: x.batch_no, stage: x.stage, owner: x.owner ?? null, due: x.due ?? null, chapters: x.chapters || [] })) })
    setParallelReason('')
    return true
  }

  async function executeApprove(reason?: string, targetChaptersParam?: Chapter[], opts?: { notify?: boolean; track?: PlanTrack | null; parallelReason?: string }): Promise<boolean> {
    if (!project || !finalDue) return false

    // Target chapters to approve: if specified use them, else if selection exists use selection, else all
    // A sample with no workflow yet (the Sample workflow is optional) stays unplanned until one is chosen.
    const targetChs = (targetChaptersParam || (
      selectedChapterIds.size > 0
        ? chapters.filter(c => selectedChapterIds.has(c.id))
        : chapters
    )).filter(c => !sampleWithoutWorkflow(c))

    if (targetChs.length === 0) {
      toast.error('No chapters selected to approve.')
      return false
    }

    // A stage run in parallel with MA is still open for some of these chapters: ask for a reason first
    // (nothing is saved until then)
    const held = parallelBlocking(targetChs)
    if (held.length > 0 && !opts?.parallelReason?.trim()) {
      setParallelGate({ mode: 'approve', reason, targets: targetChs, opts, held })
      setParallelReason('')
      return false
    }

    setApproving(true)
    try {
      await projectsApi.update(project.id, {
        status: 'Active',
        due_date: project.due_date || (bookFinalDue ? toLocalDateStr(bookFinalDue) : undefined),
        composition: previewComposition ?? undefined,
        skipped_stages: localSkippedStages,
        reason: reason || undefined,
      })
    } catch {
      toast.error('Failed to approve planning')
      setApproving(false)
      return false
    }
    let saved = true

    const prjCode = project.code || project.project_code
    const wfName = project.workflow_name
    if (prjCode) {
      // Update only approved chapters to In-progress
      await Promise.all(targetChs.map(c => chaptersApi.update(c.id, { stage_status: 'In-progress', status: 'In-progress' })))
        .catch(e => console.error('[Planning step 2]', e))

      if (targetChs.length > 0) {
        if (previewComposition) {
          Promise.all(targetChs.map(ch =>
            chaptersApi.update(ch.id, { complexity_level: previewComposition })
          )).catch(e => console.error('[Planning step 3]', e))
        }

        const items = targetChs.flatMap(ch => {
          const chSched = getScheduleForChapter(ch)
          return chSched
            .filter(s => !isStageCompleted(ch, s.stageName))
            .map(s => ({
              chapters: ch.chapters,
              stage_name: s.stageName,
              planned_start_date: toLocalISOString(s.start),
              planned_end_date: toLocalISOString(s.due),
              sla: s.slaDays,
              workflow: ch.workflow || wfName || '',
            }))
        })
        try {
          const planRes = await stageDetailsApi.createPlanningRows({
            client: project.division_code ?? '',
            project: prjCode,
            workflow: wfName ?? '',
            complexity_level: previewComposition,
            project_manager_name: project.project_manager ?? null,
            reason: reason || null,
            changed_by: currentUserFullName || project.project_manager || null,
            items,
            notify: opts?.notify ?? sendPlanningEmail,
            ...(opts?.track ? { track: opts.track } : {}),
            ...(opts?.parallelReason ? { parallel_override_reason: opts.parallelReason } : {}),
          })
          showPlanEmailDrafts(planRes?.email_drafts)
        } catch (err: unknown) {
          if (openGateFromServer(err, { mode: 'approve', reason, targets: targetChs, opts })) {
            setApproving(false)
            return false
          }
          const msg = err instanceof Error ? err.message : String(err)
          console.error('[Planning step 4] stage_detail insert failed:', msg)
          toast.error(`Stage details not saved: ${msg}`)
          saved = false
        }

        Promise.all(targetChs.map(ch => {
          const chSched = getScheduleForChapter(ch)
          const stageSched = ch.stage_name
            ? (chSched.find(s => s.stageName === ch.stage_name) ?? chSched[0])
            : chSched[0]
          if (!stageSched) return Promise.resolve()
          return chaptersApi.update(ch.id, { due_date: toLocalDateStr(stageSched.due) })
        })).catch(e => console.error('[Planning step 5]', e))
      }
    }

    toast.success(
      targetChs.length === chapters.length
        ? (alreadyApproved ? 'Planning re-approved for all chapters' : 'Planning approved for all chapters — project is now Active')
        : `Planning approved for ${targetChs.length} chapter(s)`
    )
    setIsAdjusting(false)
    setAdjustingTrack(null)
    setPendingApprove(null)
    setIsReasonModalOpen(false)
    setAdjustmentReason('')
    setSelectedChapterIds(new Set())
    await loadPlanningData({ silent: true })
    setApproving(false)
    return saved
  }

  /** Approve the new (unplanned) chapters of one track only: other tracks plan their own new chapters. */
  async function handleApproveNewChapters(targets?: Chapter[]) {
    return approveNewChapters(targets ?? unplannedChapters)
  }

  async function approveNewChapters(unplannedChapters: Chapter[], parallelReasonText?: string) {
    if (!project || unplannedChapters.length === 0) return
    // A stage run in parallel with MA is still open for some of these chapters: ask for a reason first
    const held = parallelBlocking(unplannedChapters)
    if (held.length > 0 && !parallelReasonText?.trim()) {
      setParallelGate({ mode: 'new', targets: unplannedChapters, held })
      setParallelReason('')
      return
    }
    setApprovingNew(true)
    const prjCode = project.code || project.project_code
    const wfName = project.workflow_name
    try {
      if (prjCode) {
        if (previewComposition) {
          await Promise.all(unplannedChapters.map(ch =>
            chaptersApi.update(ch.id, { complexity_level: previewComposition })
          )).catch(e => console.error('[New chapter planning] complexity update failed', e))
        }

        const items = unplannedChapters.flatMap(ch => {
          const chSched = getScheduleForChapter(ch)
          return chSched.map(s => ({
            chapters: ch.chapters,
            stage_name: s.stageName,
            planned_start_date: toLocalISOString(s.start),
            planned_end_date: toLocalISOString(s.due),
            sla: s.slaDays,
            workflow: ch.workflow || wfName || '',
          }))
        })
        const newPlanRes = await stageDetailsApi.createPlanningRows({
          client: project.division_code ?? '',
          project: prjCode,
          workflow: wfName ?? '',
          complexity_level: previewComposition,
          project_manager_name: project.project_manager ?? null,
          changed_by: currentUserFullName || project.project_manager || null,
          items,
          ...(parallelReasonText?.trim() ? { parallel_override_reason: parallelReasonText.trim() } : {}),
        })
        showPlanEmailDrafts(newPlanRes?.email_drafts)

        await Promise.all(unplannedChapters.map(ch => {
          const chSched = getScheduleForChapter(ch)
          const stageSched = ch.stage_name
            ? (chSched.find(s => s.stageName === ch.stage_name) ?? chSched[0])
            : chSched[0]
          if (!stageSched) return Promise.resolve()
          return chaptersApi.update(ch.id, { due_date: toLocalDateStr(stageSched.due), status: 'In-progress' })
        })).catch(e => console.error('[New chapter planning] due date update failed', e))
      }
      toast.success(`Planning approved for ${unplannedChapters.length} new chapter${unplannedChapters.length !== 1 ? 's' : ''}`)
      await loadPlanningData({ silent: true })
    } catch (err: unknown) {
      if (openGateFromServer(err, { mode: 'new', targets: unplannedChapters })) return
      const msg = err instanceof Error ? err.message : String(err)
      toast.error(`Failed to approve new chapter planning: ${msg}`)
    } finally {
      setApprovingNew(false)
    }
  }

  // `editable` is per-row, not the global `alreadyApproved` flag — a chapter added after
  // approval must show editable SLA inputs even while the rest of the project is locked.
  function renderChapterRow(ch: Chapter, editable: boolean) {
    const chSched = chapterSchedules.get(ch.id) ?? baseSchedule
    const isSample = matchSampleChapter(ch.chapters, sampleChapterName)
    const isSelected = selectedChapterIds.has(ch.id)

    return (
      <tr
        key={ch.id}
        className={`border-b border-border transition-colors group ${
          isSample
            ? 'bg-amber-50/70 hover:bg-amber-100/60'
            : isSelected
              ? 'bg-primary/5 hover:bg-primary/10'
              : 'hover:bg-accent bg-card'
        }`}
      >
        <td className={`px-3 py-3 text-center sticky left-0 z-10 whitespace-nowrap w-[44px] min-w-[44px] max-w-[44px] shadow-[inset_-1px_0_0_var(--color-border)] transition-colors ${
          isSample ? 'bg-amber-50/90' : 'bg-card group-hover:bg-accent'
        }`}>
          <input
            type="checkbox"
            checked={isSelected}
            onChange={() => {
              setSelectedChapterIds(prev => {
                const next = new Set(prev)
                if (next.has(ch.id)) next.delete(ch.id)
                else next.add(ch.id)
                return next
              })
            }}
            className="rounded border-border text-primary focus:ring-primary/30 cursor-pointer h-3.5 w-3.5"
          />
        </td>
        <td className={`px-4 py-3 font-semibold text-text sticky left-[44px] z-10 whitespace-nowrap w-[144px] min-w-[144px] max-w-[144px] shadow-[inset_-1px_0_0_var(--color-border)] transition-colors ${
          isSample ? 'bg-amber-50/90' : 'bg-card group-hover:bg-accent'
        }`}>
          <div className="flex items-center gap-1.5 flex-wrap">
            <span>{ch.chapters === '00' ? 'Book 00' : ch.chapters === 'FM' ? 'Front matter' : ch.chapters === 'BM' ? 'Back matter' : /^[A-Za-z]$/.test(ch.chapters) ? `Appendix ${ch.chapters}` : /^\d+$/.test(ch.chapters) ? `Chapter ${ch.chapters}` : ch.chapters}</span>
            {isSample && (
              <span className="inline-flex items-center gap-1 text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-800 border border-amber-300 shadow-sm" title="Sample Chapter from PO">
                ★ Sample
              </span>
            )}
            {(ch.revision ?? 1) > 1 && (
              <span className="text-[10px] font-bold px-1.5 py-0.2 rounded bg-purple-100 text-purple-700 border border-purple-200">
                Rev {ch.revision}
              </span>
            )}
            {(() => {
              const h = holds?.chapter_holds.find(x => x.chapters === ch.chapters)
              return h ? (
                <>
                  <HoldChip hold={h} compact />
                  {!holds?.project_hold && resumeMode?.kind !== 'chapter' && (
                    <button
                      type="button"
                      onClick={() => navigate(`/projects/${id}/planning?resume=chapter&chapter=${ch.id}`, { replace: true })}
                      className="text-[10px] font-semibold px-1.5 py-0.5 rounded border border-slate-300 text-slate-700 hover:bg-slate-100"
                    >
                      Resume
                    </button>
                  )}
                </>
              ) : null
            })()}
          </div>
        </td>
        <td className={`px-4 py-3 text-xs text-muted sticky left-[188px] z-10 whitespace-nowrap w-[176px] min-w-[176px] max-w-[176px] truncate transition-colors ${
          activeTab === 'design' ? 'shadow-[inset_-2px_0_0_var(--color-border)]' : 'shadow-[inset_-1px_0_0_var(--color-border)]'
        } ${isSample ? 'bg-amber-50/90' : 'bg-card group-hover:bg-accent'}`}>
          {ch.chapter_title || '—'}
        </td>
        {activeTab === 'manuscript' && (
          <>
            <td className={`px-4 py-3 text-xs text-center sticky left-[364px] z-10 whitespace-nowrap w-[112px] min-w-[112px] max-w-[112px] shadow-[inset_-1px_0_0_var(--color-border)] font-medium text-text transition-colors ${
              isSample ? 'bg-amber-50/90' : 'bg-card group-hover:bg-accent'
            }`}>
              {ch.manuscript_pages != null ? ch.manuscript_pages : '—'}
            </td>
            <td className={`px-4 py-3 text-xs text-center sticky left-[476px] z-10 whitespace-nowrap w-[96px] min-w-[96px] max-w-[96px] shadow-[inset_-2px_0_0_var(--color-border)] font-medium text-text transition-colors ${
              isSample ? 'bg-amber-50/90' : 'bg-card group-hover:bg-accent'
            }`}>
              {ch.word_count != null ? Math.floor(ch.word_count / 250) : '—'}
            </td>
          </>
        )}
        {activeTab === 'art' && (
          <td className={`px-4 py-3 text-xs text-center sticky left-[364px] z-10 whitespace-nowrap w-[112px] min-w-[112px] max-w-[112px] shadow-[inset_-2px_0_0_var(--color-border)] font-medium text-text transition-colors ${
            isSample ? 'bg-amber-50/90' : 'bg-card group-hover:bg-accent'
          }`}>
            {ch.art_count != null && ch.art_count > 0
              ? ch.art_count
              : ch.tat_counts?.counts?.[ART_PLANNED_KEY] != null
                ? <span title="Art count planned by the PM (no art files yet)">{ch.tat_counts.counts[ART_PLANNED_KEY]} planned</span>
                : 'no arts'}
          </td>
        )}
        {(chapterSchedules.has(ch.id) ? baseSchedule : chSched).map(col => renderStageTd(ch, col.stageName, editable))}
      </tr>
    )
  }

  /** One stage × chapter planning cell (dates, SLA, history). Used by the classic rows and the stage-group view. */
  function renderStageTd(ch: Chapter, stageName: string, editable: boolean) {
    const chSched = chapterSchedules.get(ch.id) ?? baseSchedule
    const chEffectivePages = ch.manuscript_pages != null
      ? ch.manuscript_pages
      : (ch.word_count ? Math.ceil(ch.word_count / 250) : null)
    const s = chSched.find(x => x.stageName === stageName)
    if (!s) {
      return (
        <td key={stageName} className="px-4 py-3 text-xs text-muted text-center border-l border-border"
          title={`${stageName} is not in this chapter's workflow (${ch.workflow || '—'})`}>
          —
        </td>
      )
    }
    const isCellEdited = s.slaDays !== (baseSlaMap.get(s.stageName) ?? null)
    const delayInfo = delayMap.get(`${ch.chapters}||${s.stageName}`)
    const delayDays = delayInfo ? delayInfo.days : (ch.delayed_stages?.[s.stageName] ?? 0)
    const isOverdue = delayInfo ? delayInfo.isOverdue : false
    const dbKey = `${ch.chapters}||${s.stageName}`
    const isCompleted = isStageCompleted(ch, s.stageName)
    const isCellEditable = editable && !isCompleted
    const stageHist = stageHistoryMap.get(dbKey)

    const displayStart = dbDates[dbKey] && (!editable || isCompleted) ? dbDates[dbKey].start : s.start
    const startStr = toLocalDateStr(displayStart)
    const displayDue = dbDates[dbKey] && (!editable || isCompleted) ? dbDates[dbKey].due : s.due
    const dueStr = toLocalDateStr(displayDue)
    const cellExceedsDue = projectDueDateStr ? dueStr > projectDueDateStr : false
    return (
      <td
        key={s.stageName}
        className={`px-4 py-3 border-r border-border/50 last:border-r-0 ${isCompleted ? 'bg-surface/40' : ''
          }`}
      >
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-xs">
            <span className="w-9 text-[10px] font-semibold text-muted uppercase tracking-wide">Start</span>
            {isCompleted || !isCellEditable ? (
              <span className="text-text font-medium">{fmt(displayStart)}</span>
            ) : (
              <div className="flex items-center gap-1">
                <input
                  type="date"
                  value={startStr}
                  max={projectDueDateStr || undefined}
                  onChange={e => handleStartDateChange(ch.id, s.stageName, e.target.value, s.slaDays)}
                  className="w-[124px] text-[11px] border rounded px-1.5 py-0.5 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 bg-background border-border"
                  title={projectDueDateStr ? `Cannot be above ${projectDueDateStr}` : undefined}
                />
              </div>
            )}
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="w-9 text-[10px] font-semibold text-muted uppercase tracking-wide">Due</span>
            {isCompleted ? (
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="text-text font-medium">{fmt(displayDue)}</span>
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-700 bg-emerald-50">
                  <CheckCircle2 size={10} className="text-emerald-600 flex-shrink-0" />
                </span>
                {delayDays > 0 && (
                  <span
                    className="inline-flex items-center text-[9px] font-bold px-1.5 py-0.2 rounded-full bg-red-50 text-red-700 border border-red-200"
                    title={`Completed with ${delayDays} day${delayDays > 1 ? 's' : ''} delay`}
                  >
                    +{delayDays}d delayed
                  </span>
                )}
              </div>
            ) : !isCellEditable ? (
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className={`font-medium ${cellExceedsDue ? 'text-red-600 font-bold' : isCellEdited ? 'text-primary font-bold' : 'text-text'}`}>
                  {fmt(displayDue)}
                  {cellExceedsDue && (
                    <span className="text-[10px] ml-1 text-red-500 font-bold" title={`Exceeds project due date (${projectDueDateStr})`}>⚠️</span>
                  )}
                </span>
                {delayDays > 0 && (
                  <span
                    className="inline-flex items-center text-[9px] font-bold px-1.5 py-0.2 rounded-full bg-red-50 text-red-700 border border-red-200"
                    title={isOverdue ? `${delayDays} day${delayDays > 1 ? 's' : ''} overdue` : `Delayed by ${delayDays} day${delayDays > 1 ? 's' : ''}`}
                  >
                    {isOverdue ? `${delayDays}d overdue` : `+${delayDays}d delayed`}
                  </span>
                )}
              </div>
            ) : (
              <div className="flex items-center gap-1">
                <input
                  type="date"
                  value={dueStr}
                  max={projectDueDateStr || undefined}
                  onChange={e => handleDueDateChange(ch.id, s.stageName, s.start, e.target.value)}
                  className={`w-[124px] text-[11px] border rounded px-1.5 py-0.5 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 ${cellExceedsDue
                    ? 'border-red-400 bg-red-50 text-red-700 font-semibold'
                    : isCellEdited
                      ? 'border-amber-400 bg-amber-50/60 text-amber-800'
                      : 'bg-background border-border'
                    }`}
                  title={projectDueDateStr ? `Cannot be above ${projectDueDateStr}` : undefined}
                />
              </div>
            )}
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="w-9 text-[10px] font-semibold text-muted uppercase tracking-wide">SLA</span>
            {isCompleted ? (
              <span className="text-[10px] font-medium text-muted">
                {s.slaDays != null ? `${s.slaDays}d` : '—'}
              </span>
            ) : !isCellEditable ? (
              <>
                {s.slaDays != null && (
                  <span className="text-[10px] font-bold text-primary" title={s.how || undefined}>{s.slaDays}d</span>
                )}
                {s.estimated && <EstChip />}
                {s.tatNow && <TatNowChip tatNow={s.tatNow} />}
                {s.pageNorm != null && chEffectivePages != null && chEffectivePages > 0 && (
                  <span
                    className="text-[9px] text-muted/70 ml-1 whitespace-nowrap"
                    title={s.week
                      ? `Weekly group ${s.week.n}: ${s.week.pages} pages of ${s.week.rate}/week → ${s.week.weeks} week${s.week.weeks !== 1 ? 's' : ''}, due ${s.week.weeks * 5} working days after the group starts`
                      : `${chEffectivePages} pages ÷ ${s.pageNorm} pgs/day norm = ${Math.ceil(chEffectivePages / s.pageNorm)}d`}
                  >
                    {s.week
                      ? `(group ${s.week.n}: ${s.week.pages}p of ${s.week.rate}/wk · ${s.week.weeks} wk)`
                      : `(${chEffectivePages}p ÷ ${s.pageNorm})`}
                  </span>
                )}
              </>
            ) : (
              <div className="flex items-center gap-1">
                <input
                  type="number"
                  min={0}
                  value={s.slaDays ?? ''}
                  onChange={e => handleCellSlaChange(ch.id, s.stageName, e.target.value)}
                  placeholder="—"
                  className={`w-12 text-[11px] border rounded px-1.5 py-0.5 text-text focus:outline-none focus:ring-1 focus:ring-primary/40 ${cellExceedsDue
                    ? 'border-red-400 bg-red-50 text-red-700 font-semibold'
                    : isCellEdited
                      ? 'border-amber-400 bg-amber-50/60 text-amber-800'
                      : 'bg-background border-border'
                    }`}
                />
                <span className="text-[10px] text-muted" title={s.how || undefined}>d</span>
                {s.estimated && <EstChip />}
                {s.tatNow && <TatNowChip tatNow={s.tatNow} onUse={() => handleCellSlaChange(ch.id, s.stageName, String(s.tatNow!.days))} />}
                {s.pageNorm != null && chEffectivePages != null && chEffectivePages > 0 && (
                  <span
                    className="text-[9px] text-muted/70 ml-0.5 whitespace-nowrap"
                    title={s.week
                      ? `Weekly group ${s.week.n}: ${s.week.pages} pages of ${s.week.rate}/week → ${s.week.weeks} week${s.week.weeks !== 1 ? 's' : ''}, due ${s.week.weeks * 5} working days after the group starts`
                      : `${chEffectivePages} pages ÷ ${s.pageNorm} pgs/day norm = ${Math.ceil(chEffectivePages / s.pageNorm)}d`}
                  >
                    {s.week
                      ? `(group ${s.week.n}: ${s.week.pages}p of ${s.week.rate}/wk · ${s.week.weeks} wk)`
                      : `(${chEffectivePages}p ÷ ${s.pageNorm})`}
                  </span>
                )}
              </div>
            )}
          </div>
          {stageHist && stageHist.length > 0 && (
            <div className="pt-1 border-t border-border/40 flex items-center justify-between">
              <button
                type="button"
                onClick={() => setViewingHistory({ chapter: ch.chapters, stageName: s.stageName, history: stageHist })}
                className="inline-flex items-center gap-1 text-[10px] font-medium text-primary hover:text-primary-hover hover:underline transition-colors"
                title="View adjustment history"
              >
                <History size={10} className="flex-shrink-0" />
                <span>{stageHist.length} adjustment{stageHist.length !== 1 ? 's' : ''}</span>
              </button>
            </div>
          )}
        </div>
      </td>
    )
  }

  /** Dates / status of one stage × chapter as the cell shows them (null when the stage is not in the chapter's workflow). */
  function stageCellInfo(ch: Chapter, stageName: string, editable: boolean, useBase = true) {
    const chSched = chapterSchedules.get(ch.id) ?? (useBase ? baseSchedule : [])
    const s = chSched.find(x => x.stageName === stageName)
    if (!s) return null
    const dbKey = `${ch.chapters}||${stageName}`
    const completed = isStageCompleted(ch, stageName)
    const fromDb = Boolean(dbDates[dbKey]) && (!editable || completed)
    const delayInfo = delayMap.get(dbKey)
    return {
      start: fromDb ? dbDates[dbKey].start : s.start,
      due: fromDb ? dbDates[dbKey].due : s.due,
      completed,
      delayDays: delayInfo ? delayInfo.days : (ch.delayed_stages?.[stageName] ?? 0),
      days: s.slaDays,
    }
  }

  /** Whole plan (Manuscript, Art, Design, Sample) as an Excel workbook: one sheet per track + Summary + All stages. */
  function handleDownloadPlan() {
    if (!project) return
    const tracks: [string, string, Chapter[]][] = [
      ['Manuscript', 'manuscript', manuscriptChapters], ['Art', 'art', artChapters],
      ['Design', 'design', designChapters], ['Sample', 'sample', sampleChapters],
    ]
    const out: PlanExportTrack[] = tracks.map(([name, key, list]) => {
      const chs = [...list].sort(sortChapters)
      const wfs = Array.from(new Set(chs.map(c => (c.workflow || '').trim()).filter(Boolean)))
      const skipped = new Set(localSkippedStages[key] || [])
      const stages = mergeStageOrders(wfs.map(w => (wfStagesMap[w] ?? []).map(st => st.stage_name)))
        .filter(st => !skipped.has(st))
      const rowGroup = new Map<string, string | null>()
      for (const w of wfs) for (const st of wfStagesMap[w] ?? []) if (!rowGroup.has(st.stage_name)) rowGroup.set(st.stage_name, st.stage_group ?? null)
      return {
        name,
        workflows: wfs.map(w => workflowDisplayName(w)),
        chapters: chs.map(c => ({ label: chapterLabel(c.chapters), title: c.chapter_title || '', workflow: c.workflow || '' })),
        stages,
        groupOf: st => stageGroupOf(st, rowGroup.get(st), masterGroupMap),
        cell: (i, st) => {
          const info = stageCellInfo(chs[i], st, isEditable, false)
          return info ? { start: info.start, due: info.due, days: info.days, done: info.completed, delayDays: info.delayDays } : null
        },
      }
    })
    if (!out.some(t => t.chapters.length && t.stages.length)) {
      toast.warning('Nothing planned yet — choose the workflows first.')
      return
    }
    downloadPlanWorkbook({
      project: {
        code: project.project_code || '', title: project.project_title || '', client: project.client_name || '',
        pm: project.project_manager || '', status: project.status || '',
        due: projectDueDateStr || '', composition: previewComposition || project.composition || '',
        startDate: planningStartDate || '',
      },
      tracks: out,
    })
  }

  /** Group row cell: first start → last due of the group's stages for this chapter, with progress. */
  function renderGroupSummaryTd(ch: Chapter, b: StageGroupBlock, editable: boolean, onOpen: () => void) {
    const infos = b.stages.map(st => stageCellInfo(ch, st, editable)).filter((x): x is NonNullable<typeof x> => x !== null)
    if (infos.length === 0) {
      return <td key={ch.id} className="px-3 py-2 text-xs text-muted text-center border-l border-border">—</td>
    }
    const start = infos.reduce((m, x) => (x.start < m ? x.start : m), infos[0].start)
    const due = infos.reduce((m, x) => (x.due > m ? x.due : m), infos[0].due)
    const done = infos.filter(x => x.completed).length
    const delay = Math.max(0, ...infos.map(x => x.delayDays))
    const exceeds = projectDueDateStr ? toLocalDateStr(due) > projectDueDateStr : false
    return (
      <td key={ch.id} className="px-3 py-2 border-l border-border align-top cursor-pointer" onClick={onOpen}
        data-testid={`group-cell-${b.label}-${ch.chapters}`}
        title={`${blockTitle(b)} · ${chapterLabel(ch.chapters)}: ${infos.length} stage${infos.length !== 1 ? 's' : ''} — click to see them`}>
        <div className="text-xs whitespace-nowrap">
          <span className="text-muted">{fmt(start)} → </span>
          <span className={`font-semibold ${exceeds ? 'text-red-600' : 'text-text'}`}>{fmt(due)}</span>
        </div>
        <div className="mt-0.5 flex items-center gap-1.5 text-[10px]">
          {done === infos.length
            ? <span className="inline-flex items-center gap-0.5 font-semibold text-emerald-700"><CheckCircle2 size={10} /> Done</span>
            : <span className="text-muted">{done > 0 ? `${done}/${infos.length} done` : `${infos.length} stage${infos.length !== 1 ? 's' : ''}`}</span>}
          {delay > 0 && (
            <span className="font-bold px-1.5 rounded-full bg-red-50 text-red-700 border border-red-200">+{delay}d</span>
          )}
        </div>
      </td>
    )
  }

  /** Stage groups as rows × chapters as columns; a group row opens to its stages (same cells as the classic view). */
  function renderGroupedTable(chapters: Chapter[], editable: boolean, selectable: boolean) {
    const visible = planBlocks
      .map((b, i) => ({ b, i }))
      .filter(({ i }) => groupShow === '' || String(i) === groupShow)
    const allSel = chapters.length > 0 && chapters.every(ch => selectedChapterIds.has(ch.id))
    const toggle = (key: string) => setOpenBlocks(prev => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
    const stickyCell = 'sticky left-0 z-10 w-[280px] min-w-[280px] max-w-[280px] shadow-[inset_-2px_0_0_var(--color-border)]'
    return (
      <table className="border-collapse text-sm min-w-max" data-testid="planning-grouped">
        <thead className="sticky top-0 z-20 bg-surface">
          <tr className="border-b border-border">
            <th className={`${stickyCell} bg-surface px-4 py-2.5 text-left text-xs font-semibold text-muted uppercase tracking-wider`}>
              <div className="flex items-center gap-2">
                {selectable && (
                  <input type="checkbox" aria-label="Select all chapters" checked={allSel}
                    onChange={() => setSelectedChapterIds(allSel ? new Set() : new Set(chapters.map(c => c.id)))}
                    className="rounded border-border text-primary h-3.5 w-3.5 cursor-pointer" />
                )}
                Stage group
              </div>
            </th>
            {chapters.map(ch => {
              const isSample = matchSampleChapter(ch.chapters, sampleChapterName)
              return (
                <th key={ch.id} className={`px-3 py-2.5 text-left border-l border-border min-w-[200px] align-top ${isSample ? 'bg-amber-50' : ''}`}>
                  <label className="flex items-center gap-1.5 text-xs font-semibold text-text cursor-pointer whitespace-nowrap">
                    {selectable && (
                      <input type="checkbox" checked={selectedChapterIds.has(ch.id)}
                        onChange={() => setSelectedChapterIds(prev => {
                          const next = new Set(prev)
                          if (next.has(ch.id)) next.delete(ch.id)
                          else next.add(ch.id)
                          return next
                        })}
                        className="rounded border-border text-primary h-3.5 w-3.5 cursor-pointer" />
                    )}
                    {chapterLabel(ch.chapters)}
                    {isSample && <span className="text-[10px] font-bold px-1.5 rounded-full bg-amber-100 text-amber-800 border border-amber-300">★ Sample</span>}
                  </label>
                  {ch.chapter_title && <div className="text-[10.5px] font-normal text-muted truncate max-w-[190px]" title={ch.chapter_title}>{ch.chapter_title}</div>}
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody>
          {chapters.length === 0 ? (
            <tr><td colSpan={1 + chapters.length} className="px-4 py-16 text-center text-sm text-muted">No active chapters found for this track.</td></tr>
          ) : visible.map(({ b, i }) => {
            const key = `${activeTab}:${i}`
            const open = openBlocks.has(key)
            if (!b.group) {
              // ungrouped stage: shown as its own row, no expand
              const st = b.stages[0]
              return (
                <tr key={key} className="border-b border-border bg-card">
                  <td className={`${stickyCell} bg-card px-4 py-2 text-xs font-medium text-text`} title="Not in a stage group">
                    <span className="pl-5">{st}</span>
                  </td>
                  {chapters.map(ch => renderStageTd(ch, st, editable))}
                </tr>
              )
            }
            return (
              <Fragment key={key}>
                <tr className="border-b border-border bg-primary/[0.04] hover:bg-primary/[0.07]">
                  <td className={`${stickyCell} bg-surface px-3 py-2`}>
                    <button type="button" onClick={() => toggle(key)} aria-expanded={open}
                      className="flex items-center gap-1.5 text-left w-full text-sm font-semibold text-text">
                      {open ? <ChevronDown size={14} className="text-primary flex-shrink-0" /> : <ChevronRight size={14} className="text-primary flex-shrink-0" />}
                      <span className="truncate">{blockTitle(b)}</span>
                      <span className="ml-auto text-[10px] font-medium text-muted whitespace-nowrap">{b.stages.length} stage{b.stages.length !== 1 ? 's' : ''}</span>
                    </button>
                  </td>
                  {chapters.map(ch => renderGroupSummaryTd(ch, b, editable, () => { if (!open) toggle(key) }))}
                </tr>
                {open && b.stages.map(st => (
                  <tr key={`${key}:${st}`} className="border-b border-border/60 bg-card">
                    <td className={`${stickyCell} bg-card pl-9 pr-3 py-2 text-xs text-text`}>
                      <span className="block truncate" title={st}>{st}</span>
                    </td>
                    {chapters.map(ch => renderStageTd(ch, st, editable))}
                  </tr>
                ))}
              </Fragment>
            )
          })}
        </tbody>
      </table>
    )
  }

  async function handleBack() {
    if (location.state?.from) {
      navigate(location.state.from)
    } else if (window.history.length > 1) {
      navigate(-1)
    } else if (project?.client_id) {
      navigate(`/clients/${project.client_id}/projects`)
    } else {
      navigate('/clients')
    }
  }

  const maMeta = useMemo(() => {
    const fd = project?.file_details as Record<string, any> | null | undefined
    return (fd?.ma_first && typeof fd.ma_first === 'object') ? fd.ma_first as Record<string, any> : null
  }, [project])
  const maEnabled = Boolean(maMeta?.enabled)
  /** Workflows chosen from the project type after MA (app/services/auto_workflows.py). */
  const autoWorkflows = useMemo(() => {
    const fd = project?.file_details as Record<string, any> | null | undefined
    const a = fd?.auto_workflows
    return a && typeof a === 'object'
      ? a as { project_type: string; applied: boolean; error?: string | null; tracks?: Record<string, { workflow: string | null; reason?: string }> }
      : null
  }, [project])
  const maRootLocked = Boolean(maEnabled && (maMeta?.step === 'analysis' || maMeta?.step === 'prepare'))
  // Stages run at the same time as MA on the same files (CE assessment, Art Analysis): open ones per batch.
  // New chapters of their track wait for them, or the PM approves with a reason (server: parallel_stages.py).
  const openParallel = useMemo(() => {
    const fd = (project?.file_details as Record<string, any> | null) || {}
    const all = fd.parallel_stages && typeof fd.parallel_stages === 'object' ? fd.parallel_stages : {}
    const batches = fd.ma_first?.batches && typeof fd.ma_first.batches === 'object' ? fd.ma_first.batches : {}
    const out: { batch: number; stage: string; kind: string; owner: string | null; due: string | null; override: any; created: string[] }[] = []
    for (const [b, stages] of Object.entries(all as Record<string, Record<string, any>>)) {
      for (const [stage, st] of Object.entries(stages || {})) {
        if (!st || st.status === 'done') continue
        out.push({ batch: Number(b), stage, kind: st.kind || 'ce', owner: st.owner ?? null, due: st.due ?? null,
          override: st.override ?? null, created: (batches[b]?.created_chapters ?? []) as string[] })
      }
    }
    return out
  }, [project?.file_details])

  /** The open parallel stages (no override) that hold any of these new chapters (same rule as the server). */
  function parallelBlocking(chs: Chapter[]) {
    const fresh = chs.filter(c => !plannedChapterNumbers.has(c.chapters)).map(c => c.chapters)
    return openParallel.filter(p => !p.override).map(p => {
      const created = p.created.length > 0 || p.batch !== 1 ? new Set(p.created) : new Set(fresh)
      const tracks = p.kind === 'art' ? ['art'] : ['manuscript', 'sample']
      return { ...p, chapters: fresh.filter(c => created.has(c) && tracks.includes(chapterTrack(c))) }
    }).filter(p => p.chapters.length > 0)
  }

  const maOpenBatch = useMemo(() => {
    const batches = (maMeta?.batches || {}) as Record<string, any>
    return Object.values(batches).find(b => b?.step === 'analysis' || b?.step === 'prepare') || null
  }, [maMeta])

  const stepAWorkflowMap = useMemo(() => {
    const m = new Map<string, WorkflowStage[]>()
    for (const s of allWorkflowStages) {
      const arr = m.get(s.workflow_name) ?? []
      arr.push(s)
      m.set(s.workflow_name, arr)
    }
    return m
  }, [allWorkflowStages])

  const stepAWorkflowNames = useMemo(() => {
    const div = (project?.division_code || '').trim().toLowerCase()
    return Array.from(stepAWorkflowMap.entries())
      .filter(([, stgs]) => {
        if (stgs[0]?.active_status === false) return false
        if (!div) return true
        const divs = stgs.flatMap(s => s.division_codes ?? [])
        return divs.some(d => d.trim().toLowerCase() === div)
      })
      .map(([name]) => name)
      .sort((a, b) => a.localeCompare(b))
  }, [stepAWorkflowMap, project?.division_code])

  /** Set the Sample workflow: all unplanned samples (chapters undefined) or just these. */
  async function saveSampleWorkflow(workflow: string, chs?: string[]) {
    if (!project || !workflow) return
    setSavingSampleWf(true)
    try {
      await projectTracksApi.setSampleWorkflow(project.id, { workflow, chapters: chs ?? null })
      toast.success(chs ? `${chs.join(', ')} → ${workflow}` : `Sample workflow: ${workflow}`)
      setSelectedSampleWf(workflow)
      await loadPlanningData({ silent: true })
    } catch (err: unknown) {
      toast.error(String((err as any)?.response?.data?.detail || 'Could not set the Sample workflow'))
    } finally {
      setSavingSampleWf(false)
    }
  }

  const stepACoverNames = useMemo(
    () => stepAWorkflowNames.filter(n => (stepAWorkflowMap.get(n) ?? []).some(s => s.track === 'cover')),
    [stepAWorkflowNames, stepAWorkflowMap])

  async function handleApplyWorkflows() {
    if (!project) return
    const tracks: { design?: string | null; cover?: string | null; manuscript?: string | null; art?: string | null; sample?: string | null } = {}
    if (stepADesignEnabled && stepADesignWf) tracks.design = stepADesignWf
    if (stepACoverEnabled && stepACoverWf) tracks.cover = stepACoverWf
    if (stepAMsEnabled && stepAMsWf) tracks.manuscript = stepAMsWf
    if (stepAArtEnabled && stepAArtWf) tracks.art = stepAArtWf
    if (sampleChapters.length > 0 && stepASampleWf) tracks.sample = stepASampleWf  // optional
    if (!tracks.design && !tracks.cover && !tracks.manuscript && !tracks.art && !tracks.sample) {
      toast.error('Choose at least one track workflow before applying.')
      return
    }
    // Projects created without inputs plan Art from the PM's rows; others keep one art chapter per manuscript
    // chapter unless the PM entered rows.
    const artRows = stepAArtRows
      .filter(r => artPartInput(r.part) === null || r.no.trim())
      .map(r => ({ part: r.part, no: r.no.trim(), art: r.art.trim() === '' ? null : Number(r.art), path: r.path.trim() }))
    const sendArtRows = Boolean(tracks.art) && (Boolean(projectIntake(project.file_details)) || artRows.length > 0)
    if (sendArtRows && artRows.length === 0) {
      toast.error('Add at least one art chapter (chapter no + art count), or turn the Art track off.')
      return
    }
    setApplyingWorkflows(true)
    try {
      await projectsApi.applyWorkflows(project.id, {
        tracks,
        skipped_stages: stepASkipped,
        ...(sendArtRows ? { art_rows: artRows } : {}),
        ...(tracks.design && stepADesignTitle.trim() ? { design_title: stepADesignTitle.trim() } : {}),
      })
      toast.success('Workflows applied — schedule built below without Manuscript Analysis')
      setStepAExpanded(false)
      await loadPlanningData({ silent: true })
    } catch (err: unknown) {
      const msg = (err as any)?.response?.data?.detail || 'Failed to apply workflows'
      toast.error(String(msg))
    } finally {
      setApplyingWorkflows(false)
    }
  }

  if (loading) return <FullPageSpinner />
  if (!project) return (
    <div className="flex items-center justify-center h-64 text-muted text-sm">Project not found</div>
  )

  return (
    <div className="flex flex-col min-h-full">

      {/* Header */}
      <div ref={headerRef} className="sticky top-0 z-40 px-6 py-3.5 border-b border-border bg-card flex items-center justify-between gap-4 flex-shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={handleBack}
            className="p-1.5 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors flex-shrink-0"
            title="Back"
          >
            <ArrowLeft size={18} />
          </button>
          <div className="min-w-0">
            <h1
              className="text-base sm:text-lg font-bold text-text truncate max-w-[240px] sm:max-w-xs md:max-w-sm lg:max-w-md xl:max-w-xl"
              title={project.project_title || project.title || project.code || project.project_code || `Project #${project.id}`}
            >
              {project.project_title || project.title || project.code || project.project_code || `Project #${project.id}`}
            </h1>
            <p className="text-xs text-muted flex items-center gap-1.5 mt-0.5 whitespace-nowrap">
              <Layers size={11} className="flex-shrink-0" />
              <span className="truncate">{project.workflow_name || 'No workflow'} · Project Planning</span>
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2.5 flex-shrink-0">
          <div className="flex items-center gap-2 flex-shrink-0" data-testid="same-start">
            <label className="flex items-center gap-1.5 text-xs text-muted font-medium whitespace-nowrap cursor-pointer select-none"
              title="Tick when every track starts on the same day. Untick to give each track its own start date in its toolbar.">
              <input
                type="checkbox"
                checked={sameStart}
                onChange={e => {
                  const one = planningStartDate || trackAnchor(activeTab).split('T')[0]
                  void saveTrackStart(e.target.checked ? null : activeTab, one, e.target.checked)
                }}
                className="rounded border-border text-primary focus:ring-primary/30 h-3.5 w-3.5"
              />
              Same start date for all tracks
            </label>
            {sameStart && (
              <input
                type="date"
                aria-label="Start date for all tracks"
                value={(planningStartDate || (project.created_at ? toLocalDateStr(new Date(project.created_at)) : toLocalDateStr(new Date()))).split('T')[0]}
                disabled={alreadyApproved && !isAdjusting && unplannedChapters.length === 0}
                onChange={e => { void saveTrackStart(null, e.target.value || null, true) }}
                className="text-xs bg-surface border border-border rounded-lg px-2.5 h-8 text-text focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
              />
            )}
          </div>

          <div className="flex items-center gap-2 flex-shrink-0">
            <label className="text-xs text-muted font-medium whitespace-nowrap">Composition:</label>
            <select
              value={previewComposition ?? 'Medium'}
              onChange={e => setPreviewComposition(e.target.value)}
              disabled={alreadyApproved && !isAdjusting && unplannedChapters.length === 0}
              className="text-xs bg-surface border border-border rounded-lg px-2.5 h-8 text-text focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
            >
              <option value="Low">Low</option>
              <option value="Medium">Medium</option>
              <option value="High">Complex</option>
              <option value="High Complex">High Complex</option>
              <option value="Special">Special</option>
            </select>
            {previewComposition !== (project.composition ?? 'Medium') && (
              <span className="text-[10px] font-semibold text-amber-600 bg-amber-50 border border-amber-200 px-1.5 py-0.5 rounded whitespace-nowrap">
                Preview only
              </span>
            )}
          </div>

          {/* Project Due Date Badge */}
          {projectDueDate && (
            <div
              className={`inline-flex items-center gap-1.5 text-xs font-medium px-2.5 h-8 rounded-lg border whitespace-nowrap flex-shrink-0 ${isExceedingDueDate
                ? 'text-red-700 bg-red-50 border-red-300 font-semibold'
                : 'text-text bg-surface/80 border-border'
                }`}
              title={`Project Due Date: ${fmt(projectDueDate)}`}
            >
              <Calendar size={13} className={isExceedingDueDate ? 'text-red-600 flex-shrink-0' : 'text-muted flex-shrink-0'} />
              <span>Due: <span className="font-semibold text-text">{fmt(projectDueDate)}</span></span>
            </div>
          )}

          {activeTabFinalDue && (
            <div className="flex flex-col items-end gap-0.5 flex-shrink-0">
              <div
                className={`inline-flex items-center gap-1.5 text-xs font-medium px-2.5 h-8 rounded-lg border whitespace-nowrap ${isExceedingDueDate
                  ? 'text-red-700 bg-red-50 border-red-300 font-semibold'
                  : alreadyApproved
                    ? 'text-emerald-700 bg-emerald-50 border-emerald-200'
                    : 'text-primary bg-primary/10 border-primary/20'
                  }`}
                title={`${activeTab === 'art' ? 'Art' : activeTab === 'design' ? 'Design' : 'Manuscript'} Final Deliverable: ${fmt(activeTabFinalDue)}`}
              >
                <Flag size={12} className="flex-shrink-0" />
                <span>
                  {activeTab === 'art' ? 'Art' : activeTab === 'design' ? 'Design' : 'Manuscript'} Target: <span className="font-semibold">{fmt(activeTabFinalDue)}</span>
                </span>
              </div>
              {alreadyApproved && actualFinalDue && finalDue && actualFinalDue > finalDue && (
                <div className="inline-flex items-center gap-1 text-[10px] font-semibold text-red-600 bg-red-50 border border-red-200 px-1.5 py-0.5 rounded-md whitespace-nowrap">
                  <Flag size={9} className="flex-shrink-0" /> Updated: {fmt(actualFinalDue)} due to delays
                </div>
              )}
            </div>
          )}

          {/* Adjust plan / Edit stages / Approve live in each track's toolbar (below), so a change never touches another track */}
          {!resumeMode && alreadyApproved && (
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 h-8 px-2.5 rounded-lg whitespace-nowrap flex-shrink-0">
              <CheckCircle2 size={13} className="text-emerald-600 flex-shrink-0" /> Planning Approved
            </span>
          )}
        </div>
      </div>

      {holds?.project_hold && resumeMode?.kind !== 'project' && (
        <div className="mt-4">
          <ProjectHoldBanner hold={holds.project_hold}
            onResume={() => navigate(`/projects/${id}/planning?resume=project`, { replace: true })} />
        </div>
      )}
      {resumeMode && (
        <div className="mt-4 rounded-xl border border-teal-300 border-l-4 border-l-teal-600 bg-teal-50/60 px-4 py-3 text-sm text-text space-y-2" data-testid="resume-panel">
          <div className="font-semibold">
            {resumeMode.kind === 'project'
              ? <>Resuming project {project.code || project.project_code}</>
              : <>Resuming {resumeMode.label}</>}
            <span className="font-normal text-muted"> · on hold since {fmtDay(resumeMode.hold.held_at)} · {resumeMode.hold.reason}</span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-teal-600 text-white text-[11px] font-bold">1</span>
            <label className="font-medium" htmlFor="resume-received">Received date for the current stage</label>
            <input id="resume-received" type="date" value={resumeDate} onChange={e => setResumeDate(e.target.value || todayIso())}
              className="text-xs bg-card border border-border rounded-lg px-2.5 h-8" />
            <span className="text-xs text-muted">
              {resumeMode.kind === 'project'
                ? `Applies to every chapter's current stage (${resumeTargets.length}); change any one chapter in its row.`
                : 'Only this chapter is re-planned; all other chapters stay as they are.'}
            </span>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-teal-600 text-white text-[11px] font-bold">2</span>
            Check the new dates below — only stages not completed are re-planned with the TAT rules. Completed stages never change.
            {resumeMode.kind === 'project' && ownHeldCount > 0 && ` ${ownHeldCount} chapter(s) on their own hold stay on hold.`}
          </div>
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-teal-600 text-white text-[11px] font-bold">3</span>
            <Button size="sm" isLoading={resuming} disabled={resumeTargets.length === 0} onClick={handleApproveAndResume}>
              {resumeMode.kind === 'project' ? 'Approve & resume project' : `Approve & resume ${resumeMode.label}`}
            </Button>
            <Button size="sm" variant="ghost" onClick={cancelResume}>Cancel (stays on hold)</Button>
          </div>
        </div>
      )}

      {/* MA Lock Screen (Planning stays locked while initial MA runs) */}
      {maRootLocked ? (
        <div className="p-8 max-w-2xl mx-auto w-full">
          <div className="bg-card border border-border rounded-2xl p-6 shadow-sm space-y-4 text-center">
            <div className="mx-auto w-11 h-11 rounded-full bg-amber-50 text-amber-600 border border-amber-200 flex items-center justify-center">
              <Lock size={20} />
            </div>
            <div className="space-y-1">
              <h2 className="text-base font-bold text-text">
                Waiting for Manuscript Analysis {maMeta?.due ? `(due ${maMeta.due})` : ''}
              </h2>
              <p className="text-xs text-muted">
                Planning unlocks automatically once the MA team finishes analysing inputs, renaming files, and creating chapters ({maMeta?.step === 'prepare' ? 'currently in Step ② Prepare' : 'currently in Step ① Analyse'}).
              </p>
            </div>
            <div className="pt-1">
              <Button size="sm" onClick={() => navigate(`/projects/${project.id}/inputs`)}>
                View Inputs ①②③
              </Button>
            </div>
          </div>
        </div>
      ) : (
        <>
          {maOpenBatch && (
            <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-2.5 flex items-center justify-between gap-3 text-xs">
              <span className="text-amber-900">
                <strong>{batchLabel(maOpenBatch.batch_no)}</strong> inputs are currently in Manuscript Analysis
                {maOpenBatch.due ? ` (due ${maOpenBatch.due})` : ''}. Its new chapters will appear here once MA completes.
              </span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate(`/projects/${project.id}/inputs?batch=${maOpenBatch.batch_no}`)}
              >
                View {batchLabel(maOpenBatch.batch_no)} Inputs
              </Button>
            </div>
          )}

          {openParallel.length > 0 && (
            <div className="mt-4 rounded-xl border border-pink-200 bg-pink-50/60 px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs" data-testid="parallel-open-banner">
              <span className="text-pink-900">
                {openParallel.map((p, i) => (
                  <span key={`${p.batch}-${p.stage}`}>
                    {i > 0 && ' · '}
                    <strong>{p.stage}</strong> ({batchLabel(p.batch)}) still open — {p.owner ? firstNameOf(p.owner) : 'no owner'}{p.due ? `, due ${p.due}` : ''}
                    {p.override ? ' · approved without it' : ''}
                  </span>
                ))}
                . Approving their chapters waits for them (CE assessment → manuscripts, Art Analysis → art), or give a reason.
              </span>
              <Button variant="outline" size="sm" onClick={() => navigate(`/projects/${project.id}/inputs${openParallel[0].batch > 1 ? `?batch=${openParallel[0].batch}` : ''}`)}>
                View Inputs
              </Button>
            </div>
          )}

          {/* Step A · Choose workflows & stages (after MA completes on MA-first projects) */}
          {maEnabled && maMeta?.step === 'done' && (
            <div className="mt-4 bg-card border border-border rounded-2xl shadow-sm overflow-hidden">
              <div
                onClick={() => setStepAExpanded(v => !v)}
                className="px-5 py-3.5 bg-surface/60 border-b border-border flex flex-wrap items-center justify-between gap-3 cursor-pointer"
              >
                <div className="flex items-center gap-2.5">
                  {stepAExpanded ? <ChevronDown size={16} className="text-muted" /> : <ChevronRight size={16} className="text-muted" />}
                  <div>
                    <div className="text-sm font-bold text-text flex items-center gap-2">
                      Step A · Choose workflows &amp; stages
                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
                        ✓ MA done
                      </span>
                    </div>
                    <p className="text-[11px] text-muted">
                      {manuscriptChapters.length} manuscript chapter(s), {artChapters.length} art track(s)
                      {maInputsData?.files ? `, ${maInputsData.files.filter(f => !f.not_needed && f.type === 'Design').length} design file(s)` : ''}
                      {maInputsData?.format?.name ? ` · Format: ${maInputsData.format.name}` : ''}
                    </p>
                  </div>
                </div>
                <div className="text-xs text-muted">
                  {activeWorkflowName ? `Current: ${activeWorkflowName}` : 'Choose workflows → Apply'}
                </div>
              </div>

              {autoWorkflows && (
                <div
                  data-testid="auto-workflows"
                  className={`px-5 py-2.5 border-b text-xs flex flex-wrap items-center gap-x-3 gap-y-1 ${autoWorkflows.applied
                    ? 'bg-emerald-50/70 border-emerald-200 text-emerald-900'
                    : 'bg-amber-50 border-amber-200 text-amber-900'}`}
                >
                  <span className="font-semibold">
                    {autoWorkflows.applied ? 'Chosen from project type' : 'Project type'} · {serviceTypeLabel(autoWorkflows.project_type)}
                  </span>
                  {Object.entries(autoWorkflows.tracks || {}).map(([t, v]) => (
                    <span key={t}>
                      {t === 'manuscript' ? 'Manuscript' : t === 'art' ? 'Art' : 'Design'} →{' '}
                      {v?.workflow ? <b>{workflowDisplayName(v.workflow)}</b> : <b className="text-red-700">Pick one</b>}
                    </span>
                  ))}
                  {autoWorkflows.error && <span>{autoWorkflows.error}</span>}
                  {!stepAExpanded && (
                    <button type="button" onClick={() => setStepAExpanded(true)} className="ml-auto font-semibold text-primary hover:underline">
                      Change
                    </button>
                  )}
                </div>
              )}

              {stepAExpanded && (
                <div className="p-5 space-y-4">
                  <WorkflowTrackConfigurator
                    selectedDivisionCode={project.division_code || ''}
                    workflowNames={stepAWorkflowNames}
                    designWfEnabled={stepADesignEnabled}
                    onDesignEnabledChange={setStepADesignEnabled}
                    designWfName={stepADesignWf}
                    onDesignWfNameChange={setStepADesignWf}
                    msWfEnabled={stepAMsEnabled}
                    onMsEnabledChange={setStepAMsEnabled}
                    msWfName={stepAMsWf}
                    onMsWfNameChange={setStepAMsWf}
                    artWfEnabled={stepAArtEnabled}
                    onArtEnabledChange={setStepAArtEnabled}
                    artWfName={stepAArtWf}
                    onArtWfNameChange={setStepAArtWf}
                    sampleWorkflowNames={sampleChapters.length > 0 ? (sampleWfOptions ?? []).map(w => w.name) : undefined}
                    sampleWfName={stepASampleWf}
                    onSampleWfNameChange={wf => {
                      setStepASampleWf(wf)
                      // After approval Step A can't be re-applied: set the Sample workflow on the unplanned samples now
                      if (alreadyApproved && wf) void saveSampleWorkflow(wf)
                    }}
                    renderSampleExtras={wf => {
                      const steps = sampleWfOptions?.find(w => w.name === wf)?.stages ?? []
                      return steps.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5" data-testid="sample-steps">
                          {steps.map(st => (
                            <span key={st} className="px-2 py-0.5 rounded-lg border border-violet-200 bg-card text-[11px]">{st}</span>
                          ))}
                        </div>
                      ) : null
                    }}
                    renderTrackExtras={(track, wfName) => {
                      const stages = orderStages(stepAWorkflowMap.get(wfName) ?? [])
                      if (!stages.length) return null
                      const skipped = new Set(stepASkipped[track] || [])
                      const level = levelIndex(previewComposition ?? project.composition)
                      const planStages = stages.filter(st =>
                        st.stage_name.trim().toLowerCase() !== 'manuscript analysis' && !skipped.has(st.stage_name))
                      const masterOf = (name: string) => stageMasters.find(m => m.stage_name === name)
                      const msNos = new Set(manuscriptChapters.map(c => c.chapters.trim()).filter(c => /^\d+$/.test(c)).map(c => c.padStart(2, '0')))
                      return (
                        <>
                        {track === 'art' && (
                          <div className="pt-2 border-t border-border/60 space-y-1.5" data-testid="art-rows">
                            <div className="text-[11px] font-medium text-muted">
                              Art chapters · chapter no + art count (days per stage come from the art count) · 00 = complete book
                            </div>
                            {maArtPlanBy && (
                              <div className="text-[11px] text-muted" data-testid="art-rows-from-ma">
                                Rows filled from the MA art plan
                                {maArtPlanBy.by ? ` (${firstNameOf(maArtPlanBy.by)}${maArtPlanBy.at ? `, ${maArtPlanBy.at.slice(0, 10)}` : ''})` : ''}
                                {' — '}
                                <span className="px-1.5 py-px rounded-full border text-[10px] bg-emerald-50 text-emerald-700 border-emerald-200">from MA</span>
                                {' / '}
                                <span className="px-1.5 py-px rounded-full border text-[10px] bg-blue-50 text-blue-700 border-blue-200">saved</span>
                                {' = art chapter already planned. You can change any value.'}
                              </div>
                            )}
                            <table className="text-xs">
                              <thead>
                                <tr className="text-muted">
                                  <th className="text-left font-medium pr-2">Part</th>
                                  <th className="text-left font-medium pr-2">Chapter</th>
                                  <th className="text-left font-medium pr-2">Art count</th>
                                  <th className="text-left font-medium pr-2">Path to art files</th>
                                  {planStages.map(st => <th key={st.stage_name} className="text-left font-medium pr-2">{st.stage_name}</th>)}
                                  <th />
                                </tr>
                              </thead>
                              <tbody>
                                {stepAArtRows.map((r, i) => {
                                  const nn = r.part === 'CH' && r.no.trim() ? r.no.trim().padStart(2, '0') : ''
                                  const artN = r.art.trim() === '' ? null : Number(r.art)
                                  const noKind = artPartInput(r.part)
                                  const label = artLabel(r.part, r.no)
                                  return (
                                    <tr key={i}>
                                      <td className="pr-2 py-0.5">
                                        <select
                                          aria-label="Art part"
                                          value={r.part}
                                          disabled={stepALocked}
                                          onChange={e => setStepAArtRows(prev => prev.map((x, j) => j === i ? { ...x, part: e.target.value, no: '' } : x))}
                                          className="h-7 px-1 rounded border border-border bg-surface"
                                        >
                                          {ART_PART_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                                        </select>
                                      </td>
                                      <td className="pr-2 py-0.5 whitespace-nowrap">
                                        {noKind ? (
                                          <input
                                            aria-label="Art chapter no"
                                            value={r.no}
                                            placeholder={noKind === 'letter' ? 'A' : '01'}
                                            disabled={stepALocked}
                                            onChange={e => setStepAArtRows(prev => prev.map((x, j) => j === i ? { ...x, no: cleanArtNo(x.part, e.target.value) } : x))}
                                            className="w-12 h-7 px-1.5 rounded border border-border bg-surface"
                                          />
                                        ) : (
                                          <span className="inline-block w-12 text-muted">—</span>
                                        )}
                                        <span className="ml-1 text-muted">{label}</span>
                                        {nn && msNos.has(nn) && <span className="ml-1 text-emerald-600" title="Manuscript chapter exists">✓</span>}
                                        {r.src === 'ma' && (
                                          <span className="ml-1 px-1.5 py-px rounded-full border text-[10px] bg-emerald-50 text-emerald-700 border-emerald-200" title="Filled from the MA art plan">from MA</span>
                                        )}
                                        {r.src === 'saved' && maArtPlanBy && (
                                          <span className="ml-1 px-1.5 py-px rounded-full border text-[10px] bg-blue-50 text-blue-700 border-blue-200" title="Art chapter already planned — its values are kept">saved</span>
                                        )}
                                      </td>
                                      <td className="pr-2 py-0.5">
                                        <input
                                          aria-label="Art count"
                                          type="number"
                                          min={0}
                                          value={r.art}
                                          disabled={stepALocked}
                                          onChange={e => setStepAArtRows(prev => prev.map((x, j) => j === i ? { ...x, art: e.target.value } : x))}
                                          className="w-16 h-7 px-1.5 rounded border border-border bg-surface"
                                        />
                                      </td>
                                      <td className="pr-2 py-0.5">
                                        <input
                                          aria-label="Path to art files"
                                          value={r.path}
                                          placeholder="\\server\share\…\Art"
                                          title={r.path || 'Where the Art team gets this chapter\'s files (shown with Copy on the chapter)'}
                                          disabled={stepALocked}
                                          onChange={e => setStepAArtRows(prev => prev.map((x, j) => j === i ? { ...x, path: e.target.value } : x))}
                                          className="w-56 h-7 px-1.5 rounded border border-border bg-surface font-mono"
                                        />
                                      </td>
                                      {planStages.map(st => {
                                        const m = masterOf(st.stage_name)
                                        const res = m ? stageDays(stageRule(m, project.division_code), level, artN != null ? { counts: { [ART_PLANNED_KEY]: artN } } : {}) : null
                                        return (
                                          <td key={st.stage_name} className="pr-2 py-0.5 text-muted" title={res?.how || undefined}>
                                            {res?.days != null ? `${res.days} d` : '—'}
                                          </td>
                                        )
                                      })}
                                      <td className="py-0.5">
                                        {!stepALocked && (
                                          <button
                                            type="button"
                                            aria-label="Remove art chapter"
                                            onClick={() => setStepAArtRows(prev => prev.filter((_, j) => j !== i))}
                                            className="p-1 text-muted hover:text-red-600"
                                          >
                                            <X size={12} />
                                          </button>
                                        )}
                                      </td>
                                    </tr>
                                  )
                                })}
                              </tbody>
                            </table>
                            {!stepALocked && (
                              <div className="flex items-center gap-4">
                                <button
                                  type="button"
                                  onClick={() => setStepAArtRows(prev => [...prev, { part: 'CH', no: '', art: '', path: '', src: '' }])}
                                  className="text-xs font-medium text-primary hover:underline"
                                >
                                  + Add art chapter
                                </button>
                                {!stepAArtRows.some(r => artLabel(r.part, r.no) === 'Book 00 - Art') && (
                                  <button
                                    type="button"
                                    onClick={() => setStepAArtRows(prev => [...prev, { part: 'Book', no: '', art: '', path: '', src: '' }])}
                                    className="text-xs font-medium text-primary hover:underline"
                                    title="One art chapter for the complete book: Book 00 - Art"
                                  >
                                    + Complete book art (Book 00)
                                  </button>
                                )}
                                {(['FM', 'BM', 'App'] as const).map(p => (
                                  <button
                                    key={p}
                                    type="button"
                                    onClick={() => setStepAArtRows(prev => [...prev, { part: p, no: '', art: '', path: '', src: '' }])}
                                    className="text-xs font-medium text-primary hover:underline"
                                  >
                                    + {p === 'App' ? 'Appendix' : p} art
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                        {track === 'design' && (
                          <div className="pt-2 border-t border-border/60 space-y-1.5" data-testid="design-item">
                            <label className="text-[11px] font-medium text-muted flex items-center gap-2">
                              Design item
                              <input
                                value={stepADesignTitle}
                                placeholder="Design"
                                disabled={stepALocked}
                                onChange={e => setStepADesignTitle(e.target.value)}
                                className="h-7 px-1.5 rounded border border-border bg-surface text-xs text-text"
                              />
                            </label>
                            <div className="flex flex-wrap gap-2 text-[11px] text-muted">
                              {planStages.map(st => {
                                const m = masterOf(st.stage_name)
                                const d = m ? stageDays(stageRule(m, project.division_code), level, {}).days : null
                                return <span key={st.stage_name}>{st.stage_name}: <strong className="text-text">{d != null ? `${d} d` : '—'}</strong></span>
                              })}
                            </div>
                          </div>
                        )}
                        <div className="pt-2 border-t border-border/60 space-y-1.5">
                          <div className="text-[11px] font-medium text-muted">
                            Stages for {track} track (Manuscript Analysis locked as already done):
                          </div>
                          <div className="flex flex-wrap gap-2">
                            {stages.map(st => {
                              const isMa = st.stage_name.trim().toLowerCase() === 'manuscript analysis'
                              const checked = !isMa && !skipped.has(st.stage_name)
                              return (
                                <label
                                  key={st.stage_name}
                                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs ${
                                    isMa
                                      ? 'bg-emerald-50/70 border-emerald-200 text-emerald-800 cursor-not-allowed'
                                      : checked
                                        ? 'bg-card border-border text-text cursor-pointer'
                                        : 'bg-surface border-border text-muted line-through cursor-pointer'
                                  }`}
                                >
                                  <input
                                    type="checkbox"
                                    disabled={isMa || stepALocked}
                                    checked={isMa ? true : checked}
                                    onChange={() => {
                                      if (isMa) return
                                      setStepASkipped(prev => {
                                        const cur = new Set(prev[track] || [])
                                        if (cur.has(st.stage_name)) cur.delete(st.stage_name)
                                        else cur.add(st.stage_name)
                                        cur.add('Manuscript Analysis')
                                        return { ...prev, [track]: Array.from(cur) }
                                      })
                                    }}
                                    className="rounded border-border text-primary"
                                  />
                                  <span>{st.stage_name}</span>
                                  {isMa && <span className="text-[10px] font-semibold">(Done · skipped)</span>}
                                </label>
                              )
                            })}
                          </div>
                        </div>
                        </>
                      )
                    }}
                  />

                  {/* Cover track (like Design): its own workflow, chapter "Cover" with Input / InDesign / Images / Font / Pdf folders */}
                  <div className="rounded-xl border border-rose-200 bg-rose-50/40 p-3 space-y-2" data-testid="stepa-cover-row">
                    <div className="flex flex-wrap items-center gap-3">
                      <label className="flex items-center gap-2 text-sm font-semibold">
                        <input
                          type="checkbox"
                          checked={stepACoverEnabled}
                          disabled={stepALocked}
                          onChange={e => setStepACoverEnabled(e.target.checked)}
                          data-testid="stepa-cover-enabled"
                        />
                        📕 Cover
                      </label>
                      <select
                        className="h-8 rounded-lg border border-border bg-card px-2 text-sm min-w-[220px]"
                        value={stepACoverWf}
                        disabled={stepALocked || !stepACoverEnabled}
                        onChange={e => setStepACoverWf(e.target.value)}
                        data-testid="stepa-cover-wf"
                      >
                        <option value="">Choose the Cover workflow…</option>
                        {stepACoverWf && !stepACoverNames.includes(stepACoverWf) && <option value={stepACoverWf}>{stepACoverWf}</option>}
                        {stepACoverNames.map(n => <option key={n} value={n}>{n}</option>)}
                      </select>
                      {stepACoverNames.length === 0 && (
                        <span className="text-[11px] text-muted">No Cover workflow for this client — create one in Workflow Management with Track = Cover.</span>
                      )}
                    </div>
                    {stepACoverEnabled && stepACoverWf && (
                      <div className="flex flex-wrap gap-1.5" data-testid="stepa-cover-stages">
                        {orderStages(stepAWorkflowMap.get(stepACoverWf) ?? []).map(st => {
                          const isMa = st.stage_name.trim().toLowerCase() === 'manuscript analysis'
                          const skipped = (stepASkipped.cover || []).includes(st.stage_name)
                          return (
                            <button
                              key={st.stage_name}
                              type="button"
                              disabled={stepALocked || isMa}
                              title={skipped ? 'Skipped — click to include' : 'Click to skip this stage'}
                              onClick={() => setStepASkipped(prev => {
                                const cur = new Set(prev.cover || [])
                                if (cur.has(st.stage_name)) cur.delete(st.stage_name); else cur.add(st.stage_name)
                                return { ...prev, cover: Array.from(cur) }
                              })}
                              className={`px-2 py-0.5 rounded-lg border text-[11px] ${skipped ? 'border-border text-muted line-through bg-surface' : 'border-rose-200 bg-card'}`}
                            >
                              {st.stage_name}
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </div>

                  {!stepALocked && (
                    <div className="flex justify-end pt-2">
                      <Button
                        size="sm"
                        disabled={applyingWorkflows}
                        isLoading={applyingWorkflows}
                        onClick={handleApplyWorkflows}
                      >
                        {applyingWorkflows ? 'Applying…' : 'Apply workflows → build schedule'}
                      </Button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

      <div className="sticky z-30 bg-background" style={{ top: headerH }} data-testid="track-sticky">
      {/* Track cards = the tabs. Each track has its own start date, schedule, workflow stages, Adjust plan,
          Edit stages and Approve, so a change in one track never touches (or mails) another. */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5 pt-4 pb-2 flex-shrink-0" data-testid="track-cards">
        {trackInfo.filter(t => (t.key !== 'sample' && t.key !== 'cover') || t.chs.length > 0).map(t => {
          const on = t.key === activeTab
          const status = t.chs.length === 0
            ? { text: t.key === 'design' ? 'Not enabled' : 'Nothing yet', cls: 'bg-stone-100 text-stone-500 border-stone-300' }
            : t.approved && t.unplanned.length === 0
              ? { text: 'Plan approved', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' }
              : t.approved
                ? { text: `${t.unplanned.length} new to plan`, cls: 'bg-amber-50 text-amber-800 border-amber-300' }
                : { text: 'Awaiting approval', cls: 'bg-amber-50 text-amber-800 border-amber-300' }
          const start = trackAnchor(t.key)
          return (
            <button
              key={t.key}
              type="button"
              onClick={() => setActiveTab(t.key)}
              aria-pressed={on}
              data-testid={`track-card-${t.key}`}
              className={`text-left rounded-xl border px-3 py-2 transition-all ${on
                ? 'border-2 border-primary bg-primary/5 shadow-sm'
                : 'border-border bg-card hover:border-primary/40'}`}
            >
              <div className="flex items-center gap-1.5 text-sm font-bold text-text">
                <span>{t.icon}</span> {t.label}
                <span className="px-1.5 rounded-full bg-surface text-[11px] font-semibold text-muted">{t.chs.length}</span>
              </div>
              <div className="text-[11px] text-muted mt-0.5 truncate" title={t.workflow}>
                Workflow: <span className="font-semibold text-text">{t.workflow ? workflowDisplayName(t.workflow) : '—'}</span>
              </div>
              <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                <span className={`inline-block rounded-full border px-2 text-[10.5px] ${status.cls}`}>{status.text}</span>
                {t.chs.length > 0 && (
                  <span className="text-[11px] text-muted">
                    Start <span className="font-semibold text-text">{fmt(new Date(start.length <= 10 ? start + 'T00:00:00' : start))}</span>
                    {t.finish && <> → <span className="font-semibold text-text">{fmt(t.finish)}</span></>}
                  </span>
                )}
              </div>
            </button>
          )
        })}
      </div>

      {/* Toolbar of the open track: every action says which track it changes */}
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 border border-border border-t-[3px] border-t-primary rounded-t-xl bg-primary/5 text-xs flex-shrink-0"
        data-testid="track-toolbar">
        <span className="text-sm font-bold text-text">{activeTrack.icon} {activeTrack.label}</span>
        {!sameStart && activeTrack.chs.length > 0 && (
          <label className="flex items-center gap-1.5 text-muted">
            Start date
            <input
              type="date"
              aria-label={`Start date — ${activeTrack.label}`}
              value={trackAnchor(activeTab).split('T')[0]}
              disabled={alreadyApproved && activeUnplanned.length === 0 && !adjustingOf(activeTab)}
              title={alreadyApproved && activeUnplanned.length === 0 && !adjustingOf(activeTab)
                ? `Press Adjust plan — ${activeTrack.label} to move this track's dates` : `This track's schedule starts on this date (working days)`}
              onChange={e => { void saveTrackStart(activeTab, e.target.value || null, false) }}
              className="text-xs bg-card border border-border rounded-lg px-2 h-7 text-text disabled:opacity-50 disabled:cursor-not-allowed"
            />
          </label>
        )}
        <span className="flex-1" />
        {!resumeMode && (() => {
          const t = activeTrack
          const selectedInTrack = t.chs.filter(c => selectedChapterIds.has(c.id))
          const adjustingThis = isAdjusting && adjustingTrack === t.key
          const otherAdjusting = isAdjusting && adjustingTrack != null && adjustingTrack !== t.key
          const btn = 'text-xs whitespace-nowrap h-7 px-3 font-medium'
          if (!alreadyApproved) {
            return (
              <Button
                size="sm"
                className={btn}
                leftIcon={<CheckCircle2 size={13} />}
                onClick={() => handleApprove(selectedInTrack.length > 0 ? selectedInTrack : t.chs, t.key)}
                disabled={maRootLocked || isExceedingDueDate || approving || !finalDue || t.chs.length === 0}
                isLoading={approving}
                title={isExceedingDueDate ? `Cannot exceed Project Due Date (${projectDueDateStr})`
                  : t.key === 'sample' ? 'Samples first: the project launch mail goes when the first production track is approved'
                  : 'The first production track approved sends the Project launch mail to every track\'s owners'}
                data-testid="approve-track"
              >
                {approving ? 'Approving…' : selectedInTrack.length > 0
                  ? `Approve selected (${selectedInTrack.length}) — ${t.label}`
                  : `Approve plan — ${t.label}`}
              </Button>
            )
          }
          return (
            <>
              {t.approved && !adjustingThis && (
                <Button variant="outline" size="sm" className={btn} leftIcon={<Edit3 size={13} />}
                  onClick={() => startAdjusting(t.key)} disabled={otherAdjusting}
                  title={otherAdjusting ? 'Finish or cancel the other track\'s adjustment first' : `Change only ${t.label} dates; only its owners are mailed`}
                  data-testid="adjust-track">
                  Adjust plan — {t.label}
                </Button>
              )}
              {adjustingThis && (
                <>
                  <Button variant="ghost" size="sm" className={`${btn} text-muted`} leftIcon={<X size={13} />} onClick={cancelAdjusting}>
                    Cancel
                  </Button>
                  <Button size="sm" className={btn} leftIcon={<CheckCircle2 size={13} />}
                    variant={isExceedingDueDate ? 'outline' : 'primary'}
                    onClick={() => handleApprove(selectedInTrack.length > 0 ? selectedInTrack : t.planned, t.key)}
                    disabled={isExceedingDueDate || approving || !finalDue}
                    isLoading={approving}
                    title={isExceedingDueDate ? `Cannot exceed Project Due Date (${projectDueDateStr})` : undefined}
                    data-testid="reapprove-track">
                    {approving ? 'Re-approving…' : selectedInTrack.length > 0
                      ? `Re-approve selected (${selectedInTrack.length}) — ${t.label}`
                      : `Re-approve — ${t.label}`}
                  </Button>
                </>
              )}
              {t.approved && project && (
                <Button variant="outline" size="sm" className={btn} leftIcon={<Layers size={13} />}
                  onClick={() => setEditStagesOpen(true)}
                  disabled={isAdjusting}
                  title={`Add or remove a stage for ${t.label} in this project only (other tracks and projects are not changed)`}
                  data-testid="edit-stages-track">
                  Edit stages — {t.label}
                </Button>
              )}
              {t.unplanned.length > 0 && (
                <Button size="sm" className={btn} leftIcon={<CheckCircle2 size={13} />}
                  onClick={() => handleApproveNewChapters(t.unplanned)} disabled={approvingNew || isAdjusting} isLoading={approvingNew}
                  data-testid="approve-new-track">
                  {approvingNew ? 'Approving…' : t.approved
                    ? `Approve ${t.unplanned.length} new — ${t.label}`
                    : `Approve plan — ${t.label}`}
                </Button>
              )}
            </>
          )
        })()}
      </div>
      <div className="flex gap-1 px-3 border-x border-b border-border bg-card rounded-b-xl text-xs flex-shrink-0 mb-2" role="tablist">
        {([['schedule', '📅 Schedule'], ['stages', '🔗 Workflow stages']] as const).map(([v, label]) => (
          <button key={v} type="button" role="tab" aria-selected={trackView === v} onClick={() => setTrackView(v)}
            className={`px-3 py-2 border-b-2 ${trackView === v ? 'border-primary text-text font-semibold' : 'border-transparent text-muted hover:text-text'}`}>
            {label}
          </button>
        ))}
      </div>
      </div>

      {activeTab === 'sample' && (
        <SampleWorkflowBar
          groups={sampleWorkflowGroups}
          active={activeSampleWf}
          onSelect={setSelectedSampleWf}
          samples={sampleChapters}
          planned={plannedChapterNumbers}
          options={sampleWfOptions}
          saving={savingSampleWf}
          onChangeWorkflow={(wf, chs) => { void saveSampleWorkflow(wf, chs) }}
        />
      )}
      {!(activeTab === 'design' && designChapters.length === 0) && (
        <div className="px-6 py-2 bg-surface border-b border-border text-xs text-muted flex items-center justify-between flex-shrink-0 gap-4 flex-wrap">
          <div className="flex items-center gap-3 flex-wrap">
            <span>Active Workflow: <strong>{activeWorkflowName || 'None'}</strong></span>
            {otherWorkflowChapters.map(o => (
              <span key={o.wf} className="px-2 py-0.5 rounded-md bg-amber-50 text-amber-800 border border-amber-200" title={o.wf}
                data-testid="edited-workflow-note">
                {o.chapters.map(c => /^\d+$/.test(c) ? `Chapter ${c}` : c).join(', ')}: {workflowDisplayName(o.wf)}
              </span>
            ))}
            {isEditable && (
              <button
                type="button"
                onClick={() => setIsCustomizeStagesOpen(true)}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold border transition-all shadow-sm ${
                  (localSkippedStages[activeTab]?.length || 0) > 0
                    ? 'bg-amber-50 text-amber-800 border-amber-300 hover:bg-amber-100'
                    : 'bg-card text-text border-border hover:bg-surface'
                }`}
                title="Customize which stages are active or skipped for this book"
              >
                <Sliders size={12} className="text-primary" />
                Customize Stages
                {(localSkippedStages[activeTab]?.length || 0) > 0 && (
                  <span className="px-1.5 py-0.2 rounded-full text-[10px] font-bold bg-amber-200 text-amber-900">
                    {localSkippedStages[activeTab].length} skipped
                  </span>
                )}
              </button>
            )}
            {sampleChapterName && (
              <button
                type="button"
                onClick={() => {
                  const sampleCh = activeChapters.find(c => matchSampleChapter(c.chapters, sampleChapterName))
                  if (sampleCh) {
                    setSelectedChapterIds(new Set([sampleCh.id]))
                    toast.info(`Selected Sample Chapter: ${sampleCh.chapters}`)
                  } else {
                    toast.warning(`Sample chapter "${sampleChapterName}" not found in this track`)
                  }
                }}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-300 hover:bg-amber-100 transition-all shadow-sm cursor-pointer"
                title={`Select sample chapter (${sampleChapterName}) only`}
              >
                <span>★ Select Sample Chapter Only ({sampleChapterName})</span>
              </button>
            )}
            {selectedChapterIds.size > 0 && (
              <button
                type="button"
                onClick={() => setSelectedChapterIds(new Set())}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs text-muted hover:text-text border border-border bg-card hover:bg-surface transition-all cursor-pointer"
              >
                Clear Selection ({selectedChapterIds.size})
              </button>
            )}
            {activeTab === 'manuscript' && activeChapters.reduce((sum, ch) => sum + (ch.manuscript_pages || 0), 0) > 0 && (
              <>
                <span className="text-border">|</span>
                <span>Total MS Pages: <strong className="text-text">{activeChapters.reduce((sum, ch) => sum + (ch.manuscript_pages || 0), 0).toLocaleString()} pgs</strong></span>
                {baseSchedule.filter(s => s.pageNorm != null && s.pageNorm > 0).map(s => (
                  <span key={s.stageName} className="flex items-center gap-1.5 text-primary font-medium">
                    <span className="text-border">|</span>
                    <span>
                      {s.stageName}: {s.tatKind === 'pages_per_week' && s.tatText
                        ? <strong title="Chapters are planned in weekly groups of around this many pages; each group is due 5 working days after it starts">{s.tatText}</strong>
                        : <strong>{s.pageNorm} pgs/day</strong>}
                    </span>
                  </span>
                ))}
              </>
            )}
          </div>
          <div className="flex items-center gap-3">
            <span>Chapters count: <strong>{activeChapters.length}</strong></span>
            <button
              type="button"
              onClick={handleDownloadPlan}
              data-testid="download-plan"
              title="Manuscript, Art, Design and Sample plans — one sheet each, plus Summary and All stages"
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold border border-primary/40 text-primary bg-card hover:bg-primary/5 shadow-sm"
            >
              <Download size={12} /> Download plan (Excel)
            </button>
          </div>
        </div>
      )}

      {/* Planning Table */}
      <div className="flex-1 overflow-auto">
        {trackView === 'stages' ? (
          <div className="px-6 py-4 text-xs" data-testid="track-stages">
            {planBlocks.length === 0 ? (
              <p className="text-muted">Choose this track's workflow first (Step A).</p>
            ) : (
              <>
                <p className="text-muted mb-2">
                  Stages of <strong className="text-text">{activeWorkflowName ? workflowDisplayName(activeWorkflowName) : '—'}</strong> for this project, in order.
                  {' '}Skipped: {(localSkippedStages[activeTab] || []).length ? (localSkippedStages[activeTab] || []).join(', ') : 'none'}.
                </p>
                <table className="w-full border-collapse">
                  <thead>
                    <tr className="text-left text-[10.5px] uppercase tracking-wide text-muted bg-surface">
                      <th className="px-2 py-1.5 w-10">#</th><th className="px-2 py-1.5 w-56">Stage group</th><th className="px-2 py-1.5">Stages</th>
                    </tr>
                  </thead>
                  <tbody>
                    {planBlocks.map((b, i) => (
                      <tr key={i} className="border-b border-border align-top">
                        <td className="px-2 py-2 text-muted">{i + 1}</td>
                        <td className="px-2 py-2">
                          {b.group
                            ? <span className="inline-block rounded-md border border-blue-200 bg-blue-50 text-blue-700 px-2 py-0.5">{blockTitle(b)}</span>
                            : <span className="text-muted">—</span>}
                        </td>
                        <td className="px-2 py-2">
                          <div className="flex flex-wrap items-center gap-1">
                            {b.stages.map((st, j) => (
                              <Fragment key={st}>
                                <span className="rounded-md border border-border bg-card px-2 py-0.5">{st}</span>
                                {j < b.stages.length - 1 && <span className="text-muted">›</span>}
                              </Fragment>
                            ))}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {otherWorkflowChapters.length > 0 && (
                  <p className="mt-2 text-amber-800">
                    {otherWorkflowChapters.map(o => `${o.chapters.join(', ')}: ${workflowDisplayName(o.wf)}`).join(' · ')}
                  </p>
                )}
              </>
            )}
          </div>
        ) : activeTab === 'design' && designChapters.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-24 text-muted">
            <Layers size={40} className="mb-3 opacity-30" />
            <p className="text-sm">Design track is not enabled for this project.</p>
          </div>
        ) : baseSchedule.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-24 text-muted">
            <Calendar size={40} className="mb-3 opacity-30" />
            <p className="text-sm">No workflow stages found for active workflow '{activeWorkflowName}'.</p>
          </div>
        ) : (
          <>
            {alreadyApproved && activeUnplanned.length > 0 && (
              <div className="sticky left-0 z-30 w-fit min-w-full px-4 pt-4 pb-2 flex items-center justify-between gap-3 bg-amber-50 border-b border-amber-200">
                <p className="text-xs text-amber-800 flex items-center gap-1.5">
                  <Calendar size={13} />
                  <span data-testid="new-batch-summary">
                    <strong>{newBatchSummary.title}</strong> · {unplannedChapters.length} new chapter{unplannedChapters.length !== 1 ? 's' : ''} awaiting planning
                    {newBatchSummary.ms.length > 0 && <> · 📄 Manuscript: {newBatchSummary.ms.join(', ')}</>}
                    {newBatchSummary.art.length > 0 && <> · 🎨 Art: {newBatchSummary.art.join(', ')}</>}
                    {newBatchSummary.other.length > 0 && <> · {newBatchSummary.other.join(', ')}</>}
                    {newBatchSummary.sample.length > 0 && <> · 🧪 Sample: {newBatchSummary.sample.join(', ')}</>}
                    {' '}— press <strong>Approve</strong> in the {activeTrack.label} toolbar above to plan it and draft the Batch email.
                  </span>
                </p>
              </div>
            )}
            {isExceedingDueDate && (
              <div className="sticky left-0 z-30 w-fit min-w-full px-6 py-2.5 bg-red-50 border-b border-red-200 flex items-center justify-between text-xs text-red-800">
                <div className="flex items-center gap-2">
                  <AlertTriangle size={15} className="text-red-600 flex-shrink-0" />
                  <span>
                    <strong>Due Date Exceeded:</strong> Calculated final deliverable date (<strong>{fmt(finalDue!)}</strong>) is above the project due date (<strong>{fmt(projectDueDate!)}</strong>). You must adjust stage dates or SLA days so the schedule finishes on or before <strong>{fmt(projectDueDate!)}</strong> before approving.
                  </span>
                </div>
              </div>
            )}
            {hasStageGroups && (
              <div className="sticky left-0 z-30 w-fit min-w-full px-4 py-2 flex flex-wrap items-center gap-2 border-b border-border bg-card text-xs" data-testid="planning-layout-bar">
                <div className="inline-flex rounded-lg border border-border overflow-hidden" role="group" aria-label="Planning layout">
                  {(['grouped', 'classic'] as const).map(v => (
                    <button key={v} type="button" aria-pressed={planLayout === v} onClick={() => setPlanLayout(v)}
                      className={`px-2.5 py-1 font-semibold ${planLayout === v ? 'bg-primary text-white' : 'bg-card text-text hover:bg-surface'}`}>
                      {v === 'grouped' ? 'Stage groups' : 'Classic'}
                    </button>
                  ))}
                </div>
                {showGrouped && (
                  <>
                    <label className="flex items-center gap-1.5 text-muted">Show
                      <select value={groupShow} onChange={e => setGroupShow(e.target.value)} aria-label="Show stage group"
                        className="px-2 py-1 border border-border rounded-lg bg-background text-text">
                        <option value="">All groups ({planBlocks.length})</option>
                        {planBlocks.map((b, i) => <option key={i} value={String(i)}>{blockTitle(b)}</option>)}
                      </select>
                    </label>
                    <button type="button" className="px-2 py-1 rounded-lg border border-border hover:bg-surface"
                      onClick={() => setOpenBlocks(prev => new Set([...prev, ...planBlocks.map((_, i) => `${activeTab}:${i}`)]))}>
                      Expand all
                    </button>
                    <button type="button" className="px-2 py-1 rounded-lg border border-border hover:bg-surface"
                      onClick={() => setOpenBlocks(prev => new Set([...prev].filter(k => !k.startsWith(`${activeTab}:`))))}>
                      Collapse all
                    </button>
                    <span className="text-muted">Click a group to see its stages and change their dates.</span>
                  </>
                )}
              </div>
            )}
            {/* A track with only new chapters (first Art batch) shows just the "Pending Planning" table below */}
            {alreadyApproved && activeTrack.planned.length === 0 && activeUnplanned.length > 0 ? null : showGrouped ? renderGroupedTable(
              [...activeChapters].filter(ch => !alreadyApproved || plannedChapterNumbers.has(ch.chapters)).sort(sortChapters),
              isEditable, true,
            ) : (
            <table className="w-full border-collapse text-sm min-w-max">
              <PlanningTableHeader
                stages={baseSchedule}
                activeTab={activeTab}
                allSelected={activeChapters.length > 0 && activeChapters.every(ch => selectedChapterIds.has(ch.id))}
                someSelected={activeChapters.some(ch => selectedChapterIds.has(ch.id))}
                onToggleAll={() => {
                  const allSel = activeChapters.every(ch => selectedChapterIds.has(ch.id))
                  if (allSel) {
                    setSelectedChapterIds(new Set())
                  } else {
                    setSelectedChapterIds(new Set(activeChapters.map(c => c.id)))
                  }
                }}
              />
              <tbody>
                {activeChapters.filter(ch => !alreadyApproved || plannedChapterNumbers.has(ch.chapters)).length === 0 ? (
                  <tr>
                    <td colSpan={(activeTab === 'manuscript' ? 5 : activeTab === 'art' ? 4 : 3) + baseSchedule.length} className="px-4 py-16 text-center text-sm text-muted">
                      No active chapters found for this track.
                    </td>
                  </tr>
                ) : (
                  [...activeChapters]
                    .filter(ch => !alreadyApproved || plannedChapterNumbers.has(ch.chapters))
                    .sort(sortChapters)
                    .map(ch => renderChapterRow(ch, isEditable))
                )}
              </tbody>
            </table>
            )}

            {alreadyApproved && activeChapters.filter(ch => !plannedChapterNumbers.has(ch.chapters)).length > 0 && (
              <>
                <div className="sticky left-0 z-30 w-fit min-w-full mt-6 px-4 py-2 text-left text-xs font-semibold text-amber-800 bg-amber-50 border-y border-amber-200">
                  New Chapters in {activeTab === 'manuscript' ? 'Manuscript' : activeTab === 'art' ? 'Art' : activeTab === 'sample' ? 'Sample' : 'Design'} Track — Pending Planning
                </div>
                {showGrouped ? renderGroupedTable(
                  [...activeChapters].filter(ch => !plannedChapterNumbers.has(ch.chapters)).sort(sortChapters),
                  true, false,
                ) : (
                <table className="w-full border-collapse text-sm min-w-max">
                  <PlanningTableHeader stages={baseSchedule} activeTab={activeTab} />
                  <tbody>
                    {[...activeChapters]
                      .filter(ch => !plannedChapterNumbers.has(ch.chapters))
                      .sort(sortChapters)
                      .map(ch => renderChapterRow(ch, true))}
                  </tbody>
                </table>
                )}
              </>
            )}
          </>
        )}
      </div>
        </>
      )}

      {/* Customize Stages Modal */}
      {isCustomizeStagesOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm animate-in fade-in duration-200">
          <div className="bg-card border border-border rounded-xl shadow-2xl max-w-md w-full p-6 space-y-4" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between pb-2 border-b border-border">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-lg bg-primary/10 text-primary">
                  <Sliders size={18} />
                </div>
                <div>
                  <h3 className="text-base font-semibold text-text">Customize Stages</h3>
                  <p className="text-xs text-muted">
                    {activeTab === 'manuscript' ? 'Manuscript Track' : activeTab === 'art' ? 'Art Track' : 'Design Track'} — {activeWorkflowName}
                  </p>
                </div>
              </div>
              <button
                onClick={() => setIsCustomizeStagesOpen(false)}
                className="text-muted hover:text-text p-1 rounded-lg hover:bg-surface transition-colors"
              >
                <X size={18} />
              </button>
            </div>

            <div className="space-y-3">
              <p className="text-xs text-muted">
                Uncheck any stages that are not needed for this book. The schedule and workflow rail will automatically omit skipped stages.
              </p>

              <div className="max-h-60 overflow-y-auto space-y-1.5 border border-border rounded-lg p-2.5 bg-surface/50">
                {(wfStagesMap[activeWorkflowName] ?? []).map((stage, idx) => {
                  const isMaLocked = maEnabled && stage.stage_name.trim().toLowerCase() === 'manuscript analysis'
                  const currentSkipped = localSkippedStages[activeTab] || []
                  const isChecked = !isMaLocked && !currentSkipped.includes(stage.stage_name)
                  return (
                    <label
                      key={stage.stage_name}
                      className={`flex items-center gap-2.5 p-2 rounded-md border transition-colors select-none text-xs ${
                        isMaLocked
                          ? 'bg-emerald-50/50 border-emerald-200 cursor-not-allowed'
                          : 'hover:bg-card border-transparent hover:border-border cursor-pointer'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={isMaLocked ? false : isChecked}
                        disabled={isMaLocked}
                        onChange={() => {
                          if (isMaLocked) return
                          const nextSkipped = isChecked
                            ? [...currentSkipped, stage.stage_name]
                            : currentSkipped.filter(s => s !== stage.stage_name)
                          setLocalSkippedStages(prev => ({
                            ...prev,
                            [activeTab]: nextSkipped
                          }))
                        }}
                        className="rounded border-border text-primary focus:ring-primary/40 h-4 w-4"
                      />
                      <span className="w-5 text-[11px] font-bold text-muted">{idx + 1}.</span>
                      <span className={`font-medium ${isMaLocked ? 'text-emerald-800' : isChecked ? 'text-text' : 'text-muted line-through'}`}>
                        {stage.stage_name}{isMaLocked ? ' (Completed in MA first — skipped)' : ''}
                      </span>
                    </label>
                  )
                })}
              </div>

              {alreadyApproved && (
                <div className="space-y-1.5 pt-1">
                  <label className="text-xs font-semibold text-text block">
                    Reason for Skipping / Changing Stages <span className="text-red-500">*</span>
                  </label>
                  <input
                    type="text"
                    value={skipReason}
                    onChange={e => setSkipReason(e.target.value)}
                    placeholder="e.g. Non-XML and Indexing not required by client"
                    className="w-full text-xs bg-surface border border-border rounded-lg px-3 py-2 text-text placeholder:text-muted/60 focus:outline-none focus:ring-1 focus:ring-primary/40"
                  />
                  <p className="text-[10px] text-muted">Who, when, and this reason will be preserved in the audit log.</p>
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setIsCustomizeStagesOpen(false)}
                className="text-xs h-8 px-3"
              >
                Close
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  if (alreadyApproved && !skipReason.trim()) {
                    toast.error('Please enter a reason for changing the stages')
                    return
                  }
                  if (alreadyApproved) {
                    setAdjustmentReason(skipReason.trim())
                  }
                  setIsCustomizeStagesOpen(false)
                  toast.success('Stages updated. Review recalculated schedule and approve when ready.')
                }}
                className="text-xs h-8 px-3 font-medium"
              >
                Apply & Replan
              </Button>
            </div>
          </div>
        </div>
      )}

      {editStagesOpen && project && (
        <EditStagesDialog
          open
          onClose={() => setEditStagesOpen(false)}
          projectId={project.id}
          track={activeTab}
          stages={currentOrderedStages.map(s => s.stage_name)}
          allStageNames={clientStageNames.length > 0 ? clientStageNames : stageMasters.filter(s => s.active_status !== false).map(s => s.stage_name)}
          stageScopeLabel={clientStageNames.length > 0 ? `${project.client_name || project.division_code || 'This client'}'s workflows and new stages` : undefined}
          chapters={activeChapters.filter(c => plannedChapterNumbers.has(c.chapters)).map(c => c.chapters)}
          initialChapters={activeTab === 'sample' ? activeChapters.map(c => c.chapters) : undefined}
          onDone={() => { void loadPlanningData({ silent: true }) }}
        />
      )}

      {/* Adjustment Reason Modal */}
      {parallelGate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm" data-testid="parallel-gate">
          <div className="bg-card border border-border rounded-xl shadow-2xl max-w-md w-full p-6 space-y-4 text-sm">
            <div>
              <h3 className="text-base font-semibold text-text">Still open at the same time as MA</h3>
              <p className="text-xs text-muted">These chapters normally wait for the assessment. Approve now only with a reason; the assessment stays open and can still be completed.</p>
            </div>
            <ul className="text-xs space-y-1.5">
              {parallelGate.held.map(p => (
                <li key={`${p.batch}-${p.stage}`} className="rounded-lg border border-pink-200 bg-pink-50/60 px-3 py-1.5">
                  <strong>{p.stage}</strong> · {batchLabel(p.batch)} · {p.owner ? firstNameOf(p.owner) : 'no owner'}{p.due ? ` · due ${p.due}` : ''}
                  <div className="text-muted">Chapters: {p.chapters.join(', ')}</div>
                </li>
              ))}
            </ul>
            <label className="block space-y-1 text-xs">
              <span className="font-medium text-text">Reason to approve without it</span>
              <textarea rows={3} value={parallelReason} onChange={e => setParallelReason(e.target.value)}
                placeholder="e.g. Client needs the schedule today; CE level to follow"
                className="w-full px-2.5 py-1.5 rounded-lg border border-border bg-surface" />
            </label>
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="outline" onClick={() => setParallelGate(null)}>Wait for it</Button>
              <Button
                size="sm"
                disabled={!parallelReason.trim() || approving}
                onClick={() => {
                  const g = parallelGate
                  setParallelGate(null)
                  if (g.mode === 'new') void approveNewChapters(g.targets, parallelReason.trim())
                  else void executeApprove(g.reason, g.targets, { ...(g.opts || {}), parallelReason: parallelReason.trim() })
                }}
              >
                Approve with reason
              </Button>
            </div>
          </div>
        </div>
      )}

      {isReasonModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm animate-in fade-in duration-200">
          <div className="bg-card border border-border rounded-xl shadow-2xl max-w-md w-full p-6 space-y-4">
            <div className="flex items-center justify-between pb-2 border-b border-border">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-lg bg-primary/10 text-primary">
                  <History size={18} />
                </div>
                <div>
                  <h3 className="text-base font-semibold text-text">Adjustment Reason</h3>
                  <p className="text-xs text-muted">Provide a reason for re-approving planning changes</p>
                </div>
              </div>
              <button
                onClick={() => {
                  setIsReasonModalOpen(false)
                  setAdjustmentReason('')
                  setPendingApprove(null)
                }}
                className="text-muted hover:text-text p-1 rounded-lg hover:bg-surface transition-colors"
              >
                <X size={18} />
              </button>
            </div>

            <div className="space-y-2">
              <label className="text-xs font-medium text-text block">
                Reason for Date / SLA Change <span className="text-red-500">*</span>
              </label>
              <textarea
                rows={3}
                value={adjustmentReason}
                onChange={e => setAdjustmentReason(e.target.value)}
                placeholder="e.g., Client requested extension due to late manuscript delivery, author review delay..."
                className="w-full text-xs bg-surface border border-border rounded-lg p-3 text-text placeholder:text-muted/60 focus:outline-none focus:ring-2 focus:ring-primary/40 resize-none"
                autoFocus
              />
              <p className="text-[11px] text-muted">
                This reason will be recorded in the stage audit history alongside the before and after dates.
              </p>
            </div>

            <div className="space-y-2 pt-3 border-t border-border">
              <div className="flex items-center justify-between gap-3">
                <label className="flex items-center gap-2 text-xs font-medium text-text cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={sendPlanningEmail}
                    onChange={e => setSendPlanningEmail(e.target.checked)}
                    className="rounded border-border text-primary focus:ring-primary/30 h-4 w-4"
                  />
                  Send planning email to stage owners
                </label>
                <Button variant="outline" size="sm" onClick={openEmailPreview} isLoading={previewLoading}>
                  Preview email
                </Button>
              </div>
              <p className="text-[11px] text-muted">
                {sendPlanningEmail
                  ? 'After you confirm, the email draft opens so you can check it and choose to send it or not.'
                  : 'No email will be sent for this re-approval.'}
              </p>
              {sendPlanningEmail && pendingApprove?.track && (
                <div className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-[11.5px] space-y-1" data-testid="mail-to-box">
                  <div>
                    ✉ <strong>Mail to</strong> — stage owners of the <strong>{trackInfo.find(t => t.key === pendingApprove.track)?.label}</strong> track only:
                  </div>
                  {!recipients ? (
                    <div className="text-muted">Loading…</div>
                  ) : (
                    <>
                      <div className="flex flex-wrap gap-1">
                        {recipients.to.length === 0
                          ? <span className="text-muted">No stage owners set for this track</span>
                          : recipients.to.map(p => (
                            <span key={p.email} title={p.email} className="rounded-full border border-sky-200 bg-card px-2">{p.name}</span>
                          ))}
                      </div>
                      {recipients.cc.length > 0 && (
                        <div><strong>CC</strong> {recipients.cc.map(p => p.name).join(', ')}</div>
                      )}
                      {recipients.not_mailed.length > 0 && (
                        <div className="text-muted">
                          Not mailed (other tracks): <span className="line-through">{recipients.not_mailed.map(p => p.name).join(', ')}</span>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setIsReasonModalOpen(false)
                  setAdjustmentReason('')
                  setPendingApprove(null)
                }}
                disabled={approving}
              >
                Cancel
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => {
                  if (!adjustmentReason.trim()) {
                    toast.error('Please enter a reason for the adjustment')
                    return
                  }
                  executeApprove(adjustmentReason.trim(), pendingApprove?.targets, { track: pendingApprove?.track ?? null })
                }}
                isLoading={approving}
                disabled={!adjustmentReason.trim() || approving}
                leftIcon={<CheckCircle2 size={14} />}
              >
                Confirm & Re-approve
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Planning Email Preview Modal */}
      {emailPreview && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm">
          <div className="bg-card border border-border rounded-xl shadow-2xl max-w-3xl w-full p-6 space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-border">
              <h3 className="text-base font-semibold text-text">Planning Email Preview</h3>
              <button
                onClick={() => setEmailPreview(null)}
                className="text-muted hover:text-text p-1.5 rounded-lg hover:bg-surface transition-colors"
              >
                <X size={18} />
              </button>
            </div>
            <div className="space-y-1 text-xs">
              <div><span className="font-semibold text-muted">To:</span> <span className="text-text">{emailPreview.to.join(', ') || '—'}</span></div>
              <div><span className="font-semibold text-muted">Cc:</span> <span className="text-text">{emailPreview.cc.join(', ') || '—'}</span></div>
              <div><span className="font-semibold text-muted">Subject:</span> <span className="text-text">{emailPreview.subject}</span></div>
            </div>
            <iframe
              title="Planning email preview"
              srcDoc={emailPreview.html_body}
              sandbox=""
              className="w-full h-[480px] rounded-lg border border-border bg-background"
            />
            <div className="flex justify-end pt-2 border-t border-border">
              <Button size="sm" variant="outline" onClick={() => setEmailPreview(null)}>Close</Button>
            </div>
          </div>
        </div>
      )}

      {/* Viewing Adjustment History Modal */}
      {viewingHistory && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm animate-in fade-in duration-200">
          <div className="bg-card border border-border rounded-xl shadow-2xl max-w-lg w-full p-6 space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-border">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-lg bg-primary/10 text-primary">
                  <History size={18} />
                </div>
                <div>
                  <h3 className="text-base font-semibold text-text">Adjustment History</h3>
                  <p className="text-xs text-muted">
                    {viewingHistory.chapter === '00' ? 'Book 00' : `Chapter ${viewingHistory.chapter}`} · {viewingHistory.stageName}
                  </p>
                </div>
              </div>
              <button
                onClick={() => setViewingHistory(null)}
                className="text-muted hover:text-text p-1.5 rounded-lg hover:bg-surface transition-colors"
              >
                <X size={18} />
              </button>
            </div>

            <div className="max-h-80 overflow-y-auto space-y-3 pr-1">
              {viewingHistory.history.map((entry, idx) => (
                <div key={idx} className="bg-surface/60 border border-border/80 rounded-lg p-3 text-xs space-y-2">
                  <div className="flex items-center justify-between text-muted">
                    <div className="flex items-center gap-1.5">
                      <span className="font-semibold text-text">Revision #{idx + 1}</span>
                      {entry.changed_by && (
                        <span className="px-1.5 py-0.5 rounded bg-primary/10 text-primary font-medium text-[10px]">
                          by {useUsersStore.getState().getUserDisplayNameByUsername(entry.changed_by)}
                        </span>
                      )}
                    </div>
                    <span className="text-[11px]">{fmtDateTime(entry.changed_at)}</span>
                  </div>
                  <div className="bg-background/80 rounded p-2 text-text font-medium text-[11px]">
                    <span className="text-muted block text-[10px] uppercase font-semibold">Reason:</span>
                    {entry.reason}
                  </div>
                  <div className="grid grid-cols-2 gap-2 text-[11px]">
                    <div className="p-2 rounded bg-amber-50/60 border border-amber-200/60 text-amber-900">
                      <span className="font-bold text-[10px] block uppercase text-amber-700">Before</span>
                      <div>Start: {entry.before?.planned_start_date ? fmt(new Date(entry.before.planned_start_date)) : '—'}</div>
                      <div>Due: {entry.before?.planned_end_date ? fmt(new Date(entry.before.planned_end_date)) : '—'}</div>
                      <div>SLA: {entry.before?.sla != null ? `${entry.before.sla}d` : '—'}</div>
                    </div>
                    <div className="p-2 rounded bg-emerald-50/60 border border-emerald-200/60 text-emerald-900">
                      <span className="font-bold text-[10px] block uppercase text-emerald-700">After</span>
                      <div>Start: {entry.after?.planned_start_date ? fmt(new Date(entry.after.planned_start_date)) : '—'}</div>
                      <div>Due: {entry.after?.planned_end_date ? fmt(new Date(entry.after.planned_end_date)) : '—'}</div>
                      <div>SLA: {entry.after?.sla != null ? `${entry.after.sla}d` : '—'}</div>
                    </div>
                  </div>
                </div>
              ))}
            </div>

            <div className="flex justify-end pt-2 border-t border-border">
              <Button size="sm" variant="outline" onClick={() => setViewingHistory(null)}>
                Close
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}