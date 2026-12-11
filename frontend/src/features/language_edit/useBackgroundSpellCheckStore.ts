/**
 * Persistent cross-page store for background Spell Check jobs enqueued
 * from the Language Review page's Close button.
 *
 * Shape and lifecycle:
 *
 *   queued   — bg_token stamped in Redis, Celery hasn't picked it up yet.
 *   running  — Celery worker has started the analyze.
 *   completed — backend wrote job_id + total_findings + typo_findings;
 *              the Review Findings action is enabled.
 *   failed    — Celery raised; the entry exposes ``error`` and offers
 *              Dismiss / Retry on the overlay.
 *
 * The store persists to ``localStorage`` so a tab refresh (or the user
 * navigating away and back) keeps the notifications visible until the
 * reviewer explicitly dismisses them OR 24 hours pass (same TTL as the
 * Redis entry on the backend).
 */
import { create } from 'zustand'
import { persist, createJSONStorage } from 'zustand/middleware'

export type BackgroundSpellCheckStatus =
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'

/** A single background spell-check job. ``bgToken`` is the stable key
 * — it's what the backend returned from POST ``/enqueue-analyze`` and
 * what the status endpoint is polled with. ``jobId`` arrives on the
 * ``completed`` transition and is what Review Findings navigates to. */
export interface BackgroundSpellCheckJob {
  bgToken: string
  fileId: number
  projectId: number | null
  chapterId: number | null
  fileName: string
  status: BackgroundSpellCheckStatus
  queuedAt: string
  startedAt?: string | null
  completedAt?: string | null
  jobId?: string | null
  totalFindings?: number | null
  typoFindings?: number | null
  cached?: boolean | null
  error?: string | null
  /** Set to true by the overlay when the user clicks Dismiss on a
   * completed/failed job — kept in the store so a transient re-poll
   * can't resurrect a notification the reviewer has already closed. */
  dismissed?: boolean
}

interface BackgroundSpellCheckState {
  jobs: Record<string, BackgroundSpellCheckJob>
  addJob: (job: BackgroundSpellCheckJob) => void
  /** Patch-style update: only the fields passed are overwritten. The
   * poller uses this on every status read. */
  updateJob: (bgToken: string, patch: Partial<BackgroundSpellCheckJob>) => void
  removeJob: (bgToken: string) => void
  /** Mark completed/failed so the overlay hides the entry without
   * dropping it from the store (so a re-render / re-poll can't pop
   * it back). */
  dismissJob: (bgToken: string) => void
  /** Returns jobs the user hasn't dismissed, newest first. */
  activeJobs: () => BackgroundSpellCheckJob[]
}

export const useBackgroundSpellCheckStore = create<BackgroundSpellCheckState>()(
  persist(
    (set, get) => ({
      jobs: {},
      addJob(job) {
        set((state) => ({ jobs: { ...state.jobs, [job.bgToken]: job } }))
      },
      updateJob(bgToken, patch) {
        set((state) => {
          const existing = state.jobs[bgToken]
          if (!existing) return state
          return { jobs: { ...state.jobs, [bgToken]: { ...existing, ...patch } } }
        })
      },
      removeJob(bgToken) {
        set((state) => {
          const { [bgToken]: _removed, ...rest } = state.jobs
          return { jobs: rest }
        })
      },
      dismissJob(bgToken) {
        set((state) => {
          const existing = state.jobs[bgToken]
          if (!existing) return state
          return { jobs: { ...state.jobs, [bgToken]: { ...existing, dismissed: true } } }
        })
      },
      activeJobs() {
        return Object.values(get().jobs)
          .filter((j) => !j.dismissed)
          .sort((a, b) => (b.queuedAt || '').localeCompare(a.queuedAt || ''))
      },
    }),
    {
      name: 'bg-spell-check-jobs:v1',
      storage: createJSONStorage(() => localStorage),
      // Only persist the jobs map — methods are rebuilt on each
      // app mount.
      partialize: (state) => ({ jobs: state.jobs }),
    },
  ),
)
