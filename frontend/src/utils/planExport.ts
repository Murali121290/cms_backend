import * as XLSX from 'xlsx'
import { groupStages, blockTitle } from './stageGroups'

/** One planned stage × chapter, as the Planning page shows it. */
export interface PlanCell {
  start: Date
  due: Date
  /** working days (TAT) */
  days: number | null
  done: boolean
  delayDays: number
}

export interface PlanExportTrack {
  /** Sheet name: Manuscript · Art · Design · Sample */
  name: string
  workflows: string[]
  chapters: { label: string; title: string; workflow: string }[]
  /** Stages in workflow order (all workflows of the track merged). */
  stages: string[]
  groupOf: (stage: string) => string | null
  /** cell(chapterIndex, stage) → the plan, or null when the stage is not in that chapter's workflow */
  cell: (chapterIndex: number, stage: string) => PlanCell | null
}

export interface PlanExportInput {
  project: { code: string; title: string; client: string; pm: string; due: string; composition: string; startDate: string; status: string }
  tracks: PlanExportTrack[]
}

const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate())

/** Track sheet laid out like the Planning page: stage groups and their stages as rows, each chapter a Start | Due pair. */
function trackSheet(t: PlanExportTrack): XLSX.WorkSheet {
  const head1: (string | null)[] = ['Stage group', 'Stage']
  const head2: (string | null)[] = ['', '']
  for (const ch of t.chapters) { head1.push(ch.label, null); head2.push('Start', 'Due') }
  const aoa: unknown[][] = [head1, head2]
  for (const b of groupStages(t.stages, t.groupOf)) {
    if (b.group) {
      // group row: first start → last due of the group's stages for each chapter
      const row: unknown[] = [blockTitle(b), `${b.stages.length} stage${b.stages.length !== 1 ? 's' : ''}`]
      t.chapters.forEach((_, i) => {
        const cells = b.stages.map(s => t.cell(i, s)).filter((c): c is PlanCell => c !== null)
        if (!cells.length) { row.push('—', '—'); return }
        row.push(day(cells.reduce((m, c) => (c.start < m ? c.start : m), cells[0].start)),
          day(cells.reduce((m, c) => (c.due > m ? c.due : m), cells[0].due)))
      })
      aoa.push(row)
    }
    for (const st of b.stages) {
      const row: unknown[] = [b.group ? '' : '(no group)', st]
      t.chapters.forEach((_, i) => {
        const c = t.cell(i, st)
        if (c) row.push(day(c.start), day(c.due))
        else row.push('—', '—')
      })
      aoa.push(row)
    }
  }
  const ws = XLSX.utils.aoa_to_sheet(aoa, { cellDates: true, dateNF: 'dd-mmm-yyyy' })
  ws['!merges'] = t.chapters.map((_, i) => ({ s: { r: 0, c: 2 + i * 2 }, e: { r: 0, c: 3 + i * 2 } }))
  ws['!cols'] = [{ wch: 22 }, { wch: 38 }, ...t.chapters.flatMap(() => [{ wch: 12 }, { wch: 12 }])]
  ws['!freeze'] = { xSplit: 2, ySplit: 2 }
  return ws
}

/** Every stage × chapter as a list (filter / sort in Excel). */
function listSheet(tracks: PlanExportTrack[]): XLSX.WorkSheet {
  const aoa: unknown[][] = [['Track', 'Chapter', 'Title', 'Workflow', 'Stage group', 'Stage', 'Start', 'Due', 'TAT (days)', 'Status', 'Delay (days)']]
  for (const t of tracks) {
    t.chapters.forEach((ch, i) => {
      for (const st of t.stages) {
        const c = t.cell(i, st)
        if (!c) continue
        aoa.push([t.name, ch.label, ch.title, ch.workflow, t.groupOf(st) ?? '', st, day(c.start), day(c.due), c.days ?? '',
          c.done ? 'Completed' : 'Planned', c.delayDays || ''])
      }
    })
  }
  const ws = XLSX.utils.aoa_to_sheet(aoa, { cellDates: true, dateNF: 'dd-mmm-yyyy' })
  ws['!cols'] = [10, 18, 30, 26, 18, 38, 12, 12, 10, 11, 11].map(wch => ({ wch }))
  ws['!autofilter'] = { ref: XLSX.utils.encode_range({ s: { r: 0, c: 0 }, e: { r: Math.max(0, aoa.length - 1), c: 10 } }) }
  return ws
}

export function buildPlanWorkbook(input: PlanExportInput): XLSX.WorkBook {
  const wb = XLSX.utils.book_new()
  const p = input.project
  const tracks = input.tracks.filter(t => t.chapters.length > 0 && t.stages.length > 0)
  const summary: unknown[][] = [
    ['Project', p.code], ['Title', p.title], ['Client', p.client], ['PM', p.pm], ['Status', p.status],
    ['Composition', p.composition], ['Planning start', p.startDate], ['Project due', p.due], [],
    ['Track', 'Workflow(s)', 'Chapters', 'First start', 'Last due'],
  ]
  for (const t of tracks) {
    const cells = t.chapters.flatMap((_, i) => t.stages.map(s => t.cell(i, s))).filter((c): c is PlanCell => c !== null)
    summary.push([t.name, t.workflows.join(', '), t.chapters.length,
      cells.length ? day(cells.reduce((m, c) => (c.start < m ? c.start : m), cells[0].start)) : '',
      cells.length ? day(cells.reduce((m, c) => (c.due > m ? c.due : m), cells[0].due)) : ''])
  }
  const ws = XLSX.utils.aoa_to_sheet(summary, { cellDates: true, dateNF: 'dd-mmm-yyyy' })
  ws['!cols'] = [{ wch: 16 }, { wch: 48 }, { wch: 10 }, { wch: 13 }, { wch: 13 }]
  XLSX.utils.book_append_sheet(wb, ws, 'Summary')
  for (const t of tracks) XLSX.utils.book_append_sheet(wb, trackSheet(t), t.name.slice(0, 31))
  XLSX.utils.book_append_sheet(wb, listSheet(tracks), 'All stages')
  return wb
}

export function planFileName(code: string, today = new Date()): string {
  const d = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`
  return `${(code || 'project').replace(/[^\w.-]+/g, '_')}_plan_${d}.xlsx`
}

export function downloadPlanWorkbook(input: PlanExportInput): void {
  XLSX.writeFile(buildPlanWorkbook(input), planFileName(input.project.code))
}
