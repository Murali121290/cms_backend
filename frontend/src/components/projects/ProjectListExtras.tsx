/**
 * Additive elements for the Projects views (grid / list / table) — B5/B6.
 * These are rendered NEXT TO the existing card/row content; they never replace it.
 */
import type { MouseEvent, ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { ChapterStatusCounts, ProjectSummary } from '@/types/api'
import { uiPaths } from '@/utils/appPaths'

type ExtrasProject = Pick<
  ProjectSummary,
  'id' | 'chapter_status_counts' | 'current_stages' | 'ms_pages' | 'proof_pages' | 'wms_chapter_total'
> & { project_code?: string | null; code?: string }

const stop = (e: MouseEvent) => e.stopPropagation()

/** True for a project created with "Manuscript Analysis first" (file_details.ma_first.enabled). */
export function isMaFirstProject(project: { file_details?: Record<string, unknown> | null }): boolean {
  const ma = project.file_details?.ma_first as { enabled?: boolean } | undefined
  // Created without inputs (Estimation → PM): the project page holds the Inputs card the PM sends to MA from.
  return !!ma?.enabled || !!project.file_details?.intake
}

/**
 * A project still in Planning normally can't be opened (no approved schedule yet). A "Manuscript Analysis first"
 * project is the exception: its project page holds the Project Input card the MA team works from.
 */
export function blockedByPlanning(project: { status?: string | null; file_details?: Record<string, unknown> | null }): boolean {
  return project.status === 'Planning' && !isMaFirstProject(project)
}

export const HISTORY_TOOLTIP = 'Number of times the due date was changed — click for details'
export const PAGES_TOOLTIP =
  'Est. = estimated pages entered at project setup · act. = actual pages (when recorded) · ' +
  'MS = manuscript pages of all chapters · Proof = pages in each chapter’s latest proof PDF'

export const STATUS_SEGMENTS: { key: keyof ChapterStatusCounts; label: string; color: string }[] = [
  { key: 'not_started', label: 'Not started', color: 'bg-slate-300 dark:bg-slate-600' },
  { key: 'in_progress', label: 'In progress', color: 'bg-blue-500' },
  { key: 'with_qa', label: 'With QA', color: 'bg-amber-500' },
  { key: 'ready_to_move', label: 'Ready to move', color: 'bg-violet-500' },
  { key: 'completed', label: 'Completed', color: 'bg-emerald-500' },
]

/**
 * A real <a> around text that sits inside a clickable card/row. A plain left click is left to the
 * card/row handler (so its existing checks, e.g. "Planning not approved yet", still run); ctrl/cmd/shift
 * click and middle click open the link natively (new tab / window). Adds hover underline only.
 */
export function RowLink({ to, title, className = '', children, ...rest }: {
  to: string
  title?: string
  className?: string
  children: ReactNode
  'data-testid'?: string
}) {
  return (
    <Link
      to={to}
      title={title}
      className={`hover:underline ${className}`}
      onClick={e => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) {
          e.stopPropagation()
          return
        }
        e.preventDefault()
      }}
      {...rest}
    >
      {children}
    </Link>
  )
}

/** Small bold mono chip with the job id, linking to the project. */
export function JobIdChip({ code, href }: { code?: string | null; href: string }) {
  if (!code) return null
  return (
    <span className="block mb-0.5 leading-none">
      <RowLink
        to={href}
        title={`Open ${code}`}
        data-testid="job-id-chip"
        className="inline-block max-w-full truncate font-mono font-bold text-[10px] leading-tight px-1.5 py-0.5 rounded bg-surface border border-border text-text"
      >
        {code}
      </RowLink>
    </span>
  )
}

function stagesSummary(stages: { stage: string; count: number }[]) {
  return stages.map(s => `${s.count} in ${s.stage}`).join(', ')
}

/** Segmented chapter-status bar + counts + "📍 n in Stage" links. Renders nothing when the data is absent. */
export function ChapterStatusBlock({ project, compact = false, bare = false }: { project: ExtrasProject; compact?: boolean; /** Inside an existing "Chapters" section: no own header or divider, keeps the counts. */ bare?: boolean }) {
  const counts = project.chapter_status_counts
  const total = project.wms_chapter_total ?? 0
  if (!counts || total <= 0) return null
  const stages = project.current_stages ?? []
  const title = STATUS_SEGMENTS.map(s => `${s.label}: ${counts[s.key] ?? 0}`).join(' · ')
  return (
    <div data-testid="chapter-status-block" className={compact || bare ? 'space-y-1.5' : 'mt-2 pt-2 border-t border-border/70 space-y-1.5'}>
      {!bare && (
        <div className="flex items-center justify-between text-[10px] text-muted">
          <span className="font-medium">Chapter status</span>
          <span>{total} chapter{total !== 1 ? 's' : ''}</span>
        </div>
      )}
      <div className="flex h-1.5 w-full rounded-full overflow-hidden bg-border" title={title} role="img" aria-label={title}>
        {STATUS_SEGMENTS.map(s => {
          const n = counts[s.key] ?? 0
          if (!n) return null
          return <div key={s.key} className={s.color} style={{ width: `${(n / total) * 100}%` }} />
        })}
      </div>
      {!compact && (
        <div className="flex flex-wrap gap-x-2.5 gap-y-0.5 text-[10px] text-muted">
          {STATUS_SEGMENTS.map(s => (
            <span key={s.key} className="inline-flex items-center gap-1">
              <span className={`w-1.5 h-1.5 rounded-full ${s.color}`} />
              {s.label} <strong className="text-text font-semibold">{counts[s.key] ?? 0}</strong>
            </span>
          ))}
        </div>
      )}
      {stages.length > 0 && (
        <div className="text-[10px] text-muted truncate" title={stagesSummary(stages)}>
          <span aria-hidden>📍 </span>
          {stages.map((s, i) => (
            <span key={s.stage}>
              {i > 0 && ', '}
              <Link to={uiPaths.workspaceStage(s.stage)} onClick={stop} className="hover:underline">
                {s.count} in {s.stage}
              </Link>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

/** "MS 230 · Proof 212" chips, placed after the existing Pages text. Proof shows only once proofs exist. */
export function PageChips({ project }: { project: ExtrasProject }) {
  const ms = project.ms_pages
  const proof = project.proof_pages
  if (!ms && !proof) return null
  const chip = 'inline-flex items-center text-[10px] font-semibold px-1.5 py-0.5 rounded border'
  return (
    <span className="inline-flex items-center gap-1" data-testid="page-chips">
      {ms ? (
        <span className={`${chip} bg-surface border-border text-text`} title="Manuscript pages (sum of chapter manuscript pages)">
          MS {ms}
        </span>
      ) : null}
      {proof ? (
        <span className={`${chip} bg-emerald-500/10 border-emerald-500/30 text-emerald-700 dark:text-emerald-400`} title="Typeset pages (latest proof PDF of each chapter)">
          Proof {proof}
        </span>
      ) : null}
    </span>
  )
}

/** Header labels of the columns appended at the end of the table view. */
export const EXTRA_TABLE_HEADERS = ['Chapter status', 'Current stage(s)'] as const

/** The appended table cells (same order as EXTRA_TABLE_HEADERS). */
export function ExtraTableCells({ project }: { project: ExtrasProject }) {
  const stages = project.current_stages ?? []
  return (
    <>
      <td className="px-4 py-3 text-xs min-w-[140px]">
        {project.chapter_status_counts && (project.wms_chapter_total ?? 0) > 0
          ? <ChapterStatusBlock project={{ ...project, current_stages: [] }} bare />
          : <span className="text-muted">—</span>}
      </td>
      <td className="px-4 py-3 text-xs text-muted whitespace-nowrap max-w-[260px] truncate" title={stagesSummary(stages)}>
        {stages.length > 0
          ? stages.map((s, i) => (
            <span key={s.stage}>
              {i > 0 && ', '}
              <Link to={uiPaths.workspaceStage(s.stage)} onClick={stop} className="hover:underline">
                {s.count} in {s.stage}
              </Link>
            </span>
          ))
          : '—'}
      </td>
    </>
  )
}
