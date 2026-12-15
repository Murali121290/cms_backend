import type { Chapter } from '@/api/chapters'
import type { SampleWorkflow } from '@/api/projectTracks'
import { linkedChapter, workflowDisplayName } from '@/utils/chapterTrack'

/**
 * Planning › Samples tab: which Sample workflow's table is shown (a book can need two kinds of sample), and —
 * before a sample is planned — moving it to another of the client's sample workflows.
 */
export function SampleWorkflowBar({
  groups, active, onSelect, samples, planned, options, saving, onChangeWorkflow,
}: {
  /** workflows in use by the samples ('' = samples without a workflow yet) */
  groups: string[]
  active: string
  onSelect: (wf: string) => void
  samples: Chapter[]
  /** chapter labels that already have plan rows */
  planned: Set<string>
  options: SampleWorkflow[] | null
  saving: boolean
  onChangeWorkflow: (workflow: string, chapters: string[]) => void
}) {
  const unplanned = samples.filter(c => !planned.has(c.chapters))
  const withoutWf = samples.filter(c => !(c.workflow || '').trim())
  const forChapter = (label: string) => {
    const n = linkedChapter(label)
    return n === 'Book' ? 'Whole book' : n === 'FM' ? 'Front matter' : n === 'BM' ? 'Back matter' : n ? `Chapter ${n}` : ''
  }
  return (
    <div className="px-6 py-2 bg-violet-50/60 border-b border-violet-200 text-xs flex flex-col gap-2" data-testid="sample-workflow-bar">
      {withoutWf.length > 0 && (
        <p className="text-red-700 font-medium">
          Choose the Sample workflow for {withoutWf.map(c => c.chapters).join(', ')} — in Step A or below. Approve stays blocked until then.
        </p>
      )}
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-muted">Sample workflow:</span>
        {groups.map(g => (
          <button
            key={g || 'none'}
            type="button"
            onClick={() => onSelect(g)}
            className={`px-2.5 py-1 rounded-lg border font-semibold ${g === active
              ? 'bg-violet-600 text-white border-violet-600'
              : 'bg-card text-text border-violet-200 hover:bg-violet-100'}`}
          >
            {g ? workflowDisplayName(g) : 'No workflow yet'}
            <span className="ml-1 font-normal opacity-80">({samples.filter(c => (c.workflow || '').trim() === g).length})</span>
          </button>
        ))}
      </div>
      {unplanned.length > 0 && options && options.length > 0 && (
        <div className="flex items-center gap-3 flex-wrap">
          <span className="text-muted">Before approval, a sample can use another sample workflow:</span>
          {unplanned.map(c => (
            <label key={c.id} className="inline-flex items-center gap-1.5">
              <span className="font-semibold text-text">{c.chapters}</span>
              <span className="text-muted">{forChapter(c.chapters)}</span>
              <select
                aria-label={`Workflow for ${c.chapters}`}
                value={(c.workflow || '').trim()}
                disabled={saving}
                onChange={e => { if (e.target.value) onChangeWorkflow(e.target.value, [c.chapters]) }}
                className="h-7 px-1.5 rounded border border-violet-200 bg-card"
              >
                <option value="">— choose —</option>
                {options.map(o => <option key={o.name} value={o.name}>{o.name}</option>)}
              </select>
            </label>
          ))}
        </div>
      )}
      {options && options.length === 0 && (
        <p className="text-amber-800">This client has no sample workflow yet. Create one in Settings › Workflow Management with Track = Sample.</p>
      )}
    </div>
  )
}
