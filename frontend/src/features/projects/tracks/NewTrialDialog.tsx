import { useEffect, useState } from 'react'
import { Modal } from '@/components/ui/Modal'
import { getApiErrorMessage } from '@/api/client'
import { projectTracksApi } from '@/api/projectTracks'
import { toast } from '@/store/useToastStore'

/**
 * A trial project: sample work for a client before the book is awarded. Only the project is created here; the
 * samples then come in like chapters — Inputs → MA team → chapter mapping (Type = Sample) → Step A → Planning.
 * It stays out of production reports until it is converted to production.
 */
export function NewTrialDialog({
  open, onClose, clientId, clientLabel, pmOptions, onCreated,
}: {
  open: boolean
  onClose: () => void
  clientId: number
  clientLabel: string
  pmOptions: { value: string; label: string }[]
  onCreated: (projectId: number) => void
}) {
  const [code, setCode] = useState('')
  const [title, setTitle] = useState('')
  const [author, setAuthor] = useState('')
  const [pm, setPm] = useState('')
  const [due, setDue] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!open) return
    setCode(''); setTitle(''); setAuthor(''); setPm(''); setDue('')
  }, [open])

  const canSave = !saving && code.trim() !== ''

  async function save() {
    setSaving(true)
    try {
      const r = await projectTracksApi.createTrial({
        code: code.trim(), client_id: clientId, title: title.trim() || null, author_name: author.trim() || null,
        project_manager: pm || null, due_date: due || null,
      })
      toast.success(`Trial project ${r.code} created — send the sample files on the Inputs page`)
      onCreated(r.id)
      onClose()
    } catch (e) {
      toast.error(getApiErrorMessage(e, 'Could not create the trial project.'))
    } finally {
      setSaving(false)
    }
  }

  const inputCls = 'w-full rounded-lg border border-border px-3 py-2 bg-card'
  return (
    <Modal isOpen={open} onClose={() => { if (!saving) onClose() }} title="New trial project" size="md"
      description={`${clientLabel} · sample work before the book is awarded. Not counted in production reports.`}>
      <div className="space-y-3 text-sm">
        <div className="grid grid-cols-2 gap-3">
          <label className="block">
            <span className="block text-xs font-semibold text-muted mb-1">Project code *</span>
            <input aria-label="Project code" value={code} onChange={e => setCode(e.target.value)} className={inputCls} />
          </label>
          <label className="block">
            <span className="block text-xs font-semibold text-muted mb-1">Project manager</span>
            <select aria-label="Project manager" value={pm} onChange={e => setPm(e.target.value)} className={inputCls}>
              <option value="">—</option>
              {pmOptions.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </label>
          <label className="block">
            <span className="block text-xs font-semibold text-muted mb-1">Title</span>
            <input aria-label="Title" value={title} onChange={e => setTitle(e.target.value)} className={inputCls} />
          </label>
          <label className="block">
            <span className="block text-xs font-semibold text-muted mb-1">Author</span>
            <input aria-label="Author" value={author} onChange={e => setAuthor(e.target.value)} className={inputCls} />
          </label>
        </div>
        <label className="block">
          <span className="block text-xs font-semibold text-muted mb-1">Due date (optional)</span>
          <input type="date" aria-label="Due date" value={due} onChange={e => setDue(e.target.value)} className={inputCls} />
        </label>
        <p className="rounded-lg border border-violet-200 bg-violet-50 px-3 py-2 text-xs text-violet-800">
          Next, like any book: send the sample files on the <b>Inputs</b> page → MA team → chapter mapping with
          Type = <b>Sample</b> → choose the Sample workflow in Step A → Planning.
        </p>
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} disabled={saving}
            className="px-3 py-1.5 rounded-lg border border-border text-xs font-medium hover:bg-surface">Cancel</button>
          <button type="button" onClick={save} disabled={!canSave}
            className="px-3 py-1.5 rounded-lg bg-amber-600 text-white text-xs font-medium hover:bg-amber-700 disabled:opacity-50">
            {saving ? 'Creating…' : 'Create trial project'}
          </button>
        </div>
      </div>
    </Modal>
  )
}
