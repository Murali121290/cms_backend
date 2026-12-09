import { create } from 'zustand'
import { extractEmailDrafts, type PlanEmailDraft } from '@/api/stageDetails'

/**
 * Plan emails are never sent automatically: actions return `email_drafts`, which queue here and
 * are shown one at a time by <PlanEmailApprovalHost/> (mounted once in App) for Approve & send / Don't send.
 */
interface PlanEmailDraftsState {
  drafts: PlanEmailDraft[]
  enqueue: (drafts: PlanEmailDraft[]) => void
  /** Drop the first (current) draft. */
  shift: () => void
  clear: () => void
}

export const usePlanEmailDraftsStore = create<PlanEmailDraftsState>(set => ({
  drafts: [],
  enqueue: drafts => set(s => ({ drafts: [...s.drafts, ...drafts] })),
  shift: () => set(s => ({ drafts: s.drafts.slice(1) })),
  clear: () => set({ drafts: [] }),
}))

/**
 * Queue the drafts of an action response for approval. Accepts the draft list or the whole response;
 * absent / empty `email_drafts` does nothing. Safe to call outside React components.
 */
export function showPlanEmailDrafts(source: PlanEmailDraft[] | unknown): void {
  const drafts = Array.isArray(source) ? (source as PlanEmailDraft[]) : extractEmailDrafts(source)
  if (drafts.length > 0) usePlanEmailDraftsStore.getState().enqueue(drafts)
}

/** Hook form for components: `const { showDrafts } = usePlanEmailApproval(); showDrafts(res.email_drafts)`. */
export function usePlanEmailApproval() {
  return { showDrafts: showPlanEmailDrafts }
}
