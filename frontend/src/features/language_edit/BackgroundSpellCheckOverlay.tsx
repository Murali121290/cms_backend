/**
 * Global overlay + poller for background Spell Check jobs.
 *
 * Mounted ONCE at the application root (see ``main.tsx`` /
 * ``App.tsx``) so a background spell-check started on one page
 * continues to update its notification while the user navigates to
 * any other page.
 *
 * Responsibilities split:
 *
 *   * ``BackgroundSpellCheckPoller`` — React Query ``useQueries`` fan-
 *     out that polls every active (queued / running) job from the
 *     Zustand store every ~4 seconds. Terminal statuses
 *     (completed / failed) stop polling automatically via
 *     ``refetchInterval`` returning ``false``.
 *   * ``BackgroundSpellCheckOverlay`` — the visible floating stack of
 *     notification cards. Each card has:
 *         queued   → "Queued to check {filename}"
 *         running  → animated spinner + elapsed time
 *         completed → typo count + "Review Findings" action
 *         failed   → error message + Dismiss
 *     The overlay also tolerates a 404 from the status endpoint by
 *     garbage-collecting the job silently — the Redis TTL (24h)
 *     makes this a normal occurrence after a long idle.
 */
import { useEffect, useMemo } from 'react'
import { useQueries } from '@tanstack/react-query'
import { CheckCircle2, AlertCircle, Loader2, X, FileText } from 'lucide-react'
import apiClient from '@/api/client'
import { navigateApp } from '@/routes/navigate'
import { uiPaths } from '@/utils/appPaths'
import {
  useBackgroundSpellCheckStore,
  type BackgroundSpellCheckJob,
} from './useBackgroundSpellCheckStore'

const POLL_INTERVAL_MS = 4000

interface StatusResponse {
  bg_token: string
  status: BackgroundSpellCheckJob['status']
  file_id: number
  project_id: number | null
  chapter_id: number | null
  file_name: string
  queued_at?: string
  started_at?: string
  completed_at?: string
  job_id?: string
  total_findings?: number
  typo_findings?: number
  cached?: boolean
  error?: string
}

/* --------------------------------------------------------------------
 * Poller
 * ------------------------------------------------------------------ */

export function BackgroundSpellCheckPoller() {
  const jobs = useBackgroundSpellCheckStore((s) => s.jobs)
  const updateJob = useBackgroundSpellCheckStore((s) => s.updateJob)
  const removeJob = useBackgroundSpellCheckStore((s) => s.removeJob)

  // Only poll jobs that are still in flight. Completed / failed /
  // dismissed entries are rendered by the overlay but don't need a
  // status refresh.
  const activeBgTokens = useMemo(
    () =>
      Object.values(jobs)
        .filter((j) => !j.dismissed && (j.status === 'queued' || j.status === 'running'))
        .map((j) => j.bgToken),
    [jobs],
  )

  const queries = useQueries({
    queries: activeBgTokens.map((bgToken) => ({
      queryKey: ['bg-spell-check', bgToken] as const,
      queryFn: async (): Promise<StatusResponse | null> => {
        try {
          const res = await apiClient.get(`/language-edit/jobs/bg/${bgToken}`)
          return res.data as StatusResponse
        } catch (err: any) {
          // 404 = Redis TTL expired OR the bg_token never existed.
          // Treat as a soft drop: don't noisy-log, don't error out,
          // just signal upstream so the store can remove the entry.
          if (err?.response?.status === 404) {
            return null
          }
          throw err
        }
      },
      refetchInterval: (q: any) => {
        const data: StatusResponse | null | undefined = q.state.data
        if (!data) return POLL_INTERVAL_MS
        if (data.status === 'completed' || data.status === 'failed') return false
        return POLL_INTERVAL_MS
      },
      refetchOnWindowFocus: true,
      staleTime: 0,
    })),
  })

  useEffect(() => {
    queries.forEach((q, idx) => {
      const bgToken = activeBgTokens[idx]
      if (!bgToken) return
      if (q.status !== 'success') return
      if (q.data === null) {
        // 404 → prune
        removeJob(bgToken)
        return
      }
      const d = q.data
      updateJob(bgToken, {
        status: d.status,
        startedAt: d.started_at ?? null,
        completedAt: d.completed_at ?? null,
        jobId: d.job_id ?? null,
        totalFindings: typeof d.total_findings === 'number' ? d.total_findings : null,
        typoFindings: typeof d.typo_findings === 'number' ? d.typo_findings : null,
        cached: d.cached ?? null,
        error: d.error ?? null,
      })
    })
    // We intentionally depend on the stringified data signature to
    // avoid an infinite loop from the queries array identity changing
    // every render. React Query already memoises the inner data.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(queries.map((q) => [q.status, q.data?.status, q.data?.job_id]))])

  return null
}

/* --------------------------------------------------------------------
 * Overlay — floating card stack bottom-right
 * ------------------------------------------------------------------ */

interface CardProps {
  job: BackgroundSpellCheckJob
  onDismiss: (bgToken: string) => void
  onReview: (job: BackgroundSpellCheckJob) => void
}

function JobCard({ job, onDismiss, onReview }: CardProps) {
  const title = (() => {
    if (job.status === 'queued') return 'Spell Check queued'
    if (job.status === 'running') return 'Spell Check running'
    if (job.status === 'completed') return 'Spell Check completed'
    return 'Spell Check failed'
  })()

  const subtitle = (() => {
    if (job.status === 'completed') {
      const n = job.typoFindings ?? 0
      if (n === 0) return 'No spelling issues found.'
      return `${n} possible spelling ${n === 1 ? 'issue' : 'issues'} found.`
    }
    if (job.status === 'failed') return job.error || 'Background analysis failed.'
    if (job.status === 'running') return 'Analysing the latest saved content…'
    return 'Waiting to start — your file is already closed.'
  })()

  const Icon =
    job.status === 'completed' ? CheckCircle2
    : job.status === 'failed'    ? AlertCircle
    :                              Loader2
  const iconClass =
    job.status === 'completed' ? 'text-emerald-600'
    : job.status === 'failed'    ? 'text-rose-600'
    : 'text-sky-600 animate-spin'
  const ringClass =
    job.status === 'completed' ? 'ring-emerald-200'
    : job.status === 'failed'    ? 'ring-rose-200'
    : 'ring-sky-200'

  const canReview = job.status === 'completed' && !!job.jobId
    && !!job.projectId && !!job.chapterId && (job.typoFindings ?? 0) >= 0

  return (
    <div
      data-testid="bg-spell-check-card"
      data-bg-token={job.bgToken}
      className={`w-80 rounded-lg bg-white shadow-xl ring-1 ${ringClass} overflow-hidden`}
    >
      <div className="flex items-start gap-2.5 px-3.5 py-2.5">
        <Icon className={`w-4 h-4 mt-0.5 shrink-0 ${iconClass}`} />
        <div className="flex-1 min-w-0">
          <p className="text-sm font-semibold text-slate-800 leading-tight">{title}</p>
          <p className="mt-0.5 text-[11px] text-slate-500 flex items-center gap-1 min-w-0">
            <FileText className="w-3 h-3 shrink-0" />
            <span className="truncate" title={job.fileName}>{job.fileName}</span>
          </p>
          <p className="mt-1 text-xs text-slate-600 leading-snug">{subtitle}</p>
          {canReview && (
            <button
              type="button"
              onClick={() => onReview(job)}
              data-testid="bg-spell-check-review"
              className="mt-2 inline-flex items-center px-2.5 py-1 text-[11px] font-semibold rounded border border-sky-500 bg-sky-600 text-white hover:bg-sky-700 cursor-pointer"
            >
              Review Findings
            </button>
          )}
        </div>
        <button
          type="button"
          onClick={() => onDismiss(job.bgToken)}
          aria-label="Dismiss notification"
          className="shrink-0 p-1 rounded-sm text-slate-400 hover:text-slate-700 hover:bg-slate-100"
        >
          <X className="w-3 h-3" />
        </button>
      </div>
    </div>
  )
}

export function BackgroundSpellCheckOverlay() {
  // Select the raw jobs map — that's a stable reference between
  // renders unless the store actually mutates. Deriving the filtered
  // + sorted list inside a ``useMemo`` keeps the selector stable so
  // Zustand's Object.is equality check doesn't report a change on
  // every render, which would otherwise infinite-loop in StrictMode.
  const jobs = useBackgroundSpellCheckStore((s) => s.jobs)
  const dismissJob = useBackgroundSpellCheckStore((s) => s.dismissJob)

  const visible = useMemo(() => {
    return Object.values(jobs)
      .filter((j) => !j.dismissed)
      .sort((a, b) => (b.queuedAt || '').localeCompare(a.queuedAt || ''))
      .slice(0, 4)
  }, [jobs])

  if (visible.length === 0) return null

  const onReview = (job: BackgroundSpellCheckJob) => {
    // Stale localStorage entries (pre-chapter-id persistence) can have
    // null projectId/chapterId. Fall back to the chapter-detail route
    // rather than silently doing nothing, which previously left the
    // user confused ("I clicked Review Findings and nothing happened").
    if (job.projectId == null) {
      dismissJob(job.bgToken)
      return
    }
    // Mounted beside <RouterProvider> (not inside it), so useNavigate() is not available here:
    // use the registered router navigation bridge to avoid an import cycle with @/routes.
    const to = job.chapterId != null
      ? uiPaths.languageReview(job.projectId, job.chapterId, job.fileId) + '?tab=typo'
      : uiPaths.chapterDetail(job.projectId, 0)
    navigateApp(to)
    dismissJob(job.bgToken)
  }

  return (
    <div
      aria-live="polite"
      aria-label="Background spell check notifications"
      className="fixed bottom-4 right-4 z-[80] flex flex-col gap-2 pointer-events-none"
    >
      {visible.map((j) => (
        <div key={j.bgToken} className="pointer-events-auto">
          <JobCard job={j} onDismiss={dismissJob} onReview={onReview} />
        </div>
      ))}
    </div>
  )
}

/**
 * Single mount component — drop this at the app root to get both the
 * poller and the overlay. Keeps the ``App.tsx`` import surface at one
 * symbol.
 */
export function BackgroundSpellCheckRoot() {
  return (
    <>
      <BackgroundSpellCheckPoller />
      <BackgroundSpellCheckOverlay />
    </>
  )
}
