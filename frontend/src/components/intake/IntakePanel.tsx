import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FolderInput, Upload, Link2 } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { inputsApi, type ParallelPayload } from '@/api/inputs'
import { projectIntake, type ProjectIntake } from '@/utils/intake'
import { toast } from '@/store/useToastStore'
import { IntakeChip } from './IntakeChip'
import { useFirstName } from '@/stores/usersStore'

interface Props {
  projectId: number
  fileDetails: unknown
  /** The PM (or an Admin / PM-level manager) may send; the Estimation Team only sees the state. */
  canSend: boolean
  onSent?: (intake: ProjectIntake | null) => void
}

/** Project page · Inputs: Manuscript → Manuscript Analysis, for projects created without inputs. */
export function IntakePanel({ projectId, fileDetails, canSend, onSent }: Props) {
  const navigate = useNavigate()
  const intake = projectIntake(fileDetails)
  const [mode, setMode] = useState<'path' | 'upload'>('path')
  const [path, setPath] = useState('')
  const [note, setNote] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [sending, setSending] = useState(false)
  const firstName = useFirstName()
  // Stages in parallel with MA for this client (Stage Management: CE assessment, Art Analysis): ticked by
  // default, the PM can untick per batch. Their owners get the MA mail too.
  const [parallel, setParallel] = useState<ParallelPayload['available']>([])
  const [unticked, setUnticked] = useState<Set<string>>(new Set())
  const awaitingNow = intake?.manuscript?.state === 'awaiting_pm'
  useEffect(() => {
    if (!canSend || !awaitingNow) return
    let alive = true
    inputsApi.parallelStages(projectId).then(r => { if (alive) setParallel(r.available || []) }).catch(() => {})
    return () => { alive = false }
  }, [projectId, canSend, awaitingNow])
  const ticked = parallel.filter(p => !unticked.has(p.stage)).map(p => p.stage)

  const ms = intake?.manuscript
  // Not needed once the project is planned: every batch and its path stay on the Project Input card.
  if (!intake || ms?.state === 'planned') return null
  const awaiting = ms?.state === 'awaiting_pm'
  const ready = mode === 'path' ? path.trim().length > 0 : files.length > 0

  async function send() {
    if (!ready) return
    setSending(true)
    try {
      const res = await inputsApi.sendToMa(projectId, {
        files: mode === 'upload' ? files : undefined,
        path: mode === 'path' ? path.trim() : undefined,
        note: note.trim() || undefined,
        ...(parallel.length > 0 ? { parallel_stages: ticked } : {}),
      })
      const extra = (res.parallel_stages || []).map(p => p.stage)
      toast.success(`Sent to the MA team${extra.length ? ` + ${extra.join(' + ')}` : ''} · Project Input/${res.folder}/`)
      onSent?.(res.intake)
    } catch (err: unknown) {
      toast.error(String((err as any)?.response?.data?.detail || 'Could not send to the MA team'))
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="bg-card border border-border rounded-2xl shadow-sm overflow-hidden" data-testid="intake-panel">
      <div className="px-5 py-3 bg-surface/60 border-b border-border flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-sm font-bold text-text">
          <FolderInput size={16} className="text-muted" />
          Inputs · Manuscript → Manuscript Analysis
        </div>
        <IntakeChip fileDetails={fileDetails} />
      </div>

      {!awaiting && ms && (
        <div className="px-5 py-3 text-xs text-muted space-y-1">
          {ms.path && <div>Path: <span className="font-mono text-text break-all">{ms.path}</span></div>}
          {ms.note && <div>Note: <span className="text-text">{ms.note}</span></div>}
          <div>
            Sent by {ms.by ? firstName(ms.by) : '—'}{ms.due ? ` · MA due ${ms.due}` : ''}
            {ms.state === 'with_pm' && ms.done_by ? ` · MA done by ${firstName(ms.done_by)}` : ''}
          </div>
          {ms.state === 'with_pm' && canSend && (
            <div className="pt-1">
              <Button size="sm" onClick={() => navigate(`/projects/${projectId}/planning`)}>Plan the project →</Button>
            </div>
          )}
        </div>
      )}

      {awaiting && !canSend && (
        <div className="px-5 py-3 text-xs text-muted">Waiting for the PM to send the manuscript to the MA team.</div>
      )}

      {awaiting && canSend && (
        <div className="p-5 space-y-3 text-xs">
          <div className="inline-flex rounded-lg border border-border overflow-hidden">
            {(['path', 'upload'] as const).map(m => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`px-3 py-1.5 inline-flex items-center gap-1.5 ${mode === m ? 'bg-primary text-white' : 'bg-card text-text hover:bg-surface'}`}
              >
                {m === 'path' ? <><Link2 size={12} /> Give path</> : <><Upload size={12} /> Upload files</>}
              </button>
            ))}
          </div>

          {mode === 'path' ? (
            <label className="block space-y-1">
              <span className="font-medium text-text">Path to the manuscript files</span>
              <input
                value={path}
                onChange={e => setPath(e.target.value)}
                placeholder="\\\\server\\share\\project\\incoming"
                className="w-full h-8 px-2.5 rounded-lg border border-border bg-surface font-mono"
              />
              <span className="text-muted">Shown to the MA team as instructions; they copy the files into an empty Inputs folder.</span>
            </label>
          ) : (
            <label className="block space-y-1">
              <span className="font-medium text-text">Files (ZIP or loose files)</span>
              <input type="file" multiple onChange={e => setFiles(Array.from(e.target.files || []))} />
            </label>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-[1fr_180px] gap-3">
            <label className="block space-y-1">
              <span className="font-medium text-text">Note for the MA team</span>
              <input value={note} onChange={e => setNote(e.target.value)} className="w-full h-8 px-2.5 rounded-lg border border-border bg-surface" />
            </label>
            <div className="block space-y-1" data-testid="ma-due-fixed">
              <span className="font-medium text-text">MA due</span>
              <div className="h-8 px-2.5 flex items-center rounded-lg border border-border bg-surface/60 text-xs"><span className="font-semibold text-text">2 working days</span> <span className="text-muted">(fixed)</span></div>
            </div>
          </div>

          {parallel.length > 0 && (
            <div className="rounded-lg border border-pink-200 bg-pink-50/50 px-3 py-2 space-y-1.5" data-testid="parallel-ticks">
              <div className="font-semibold text-text">Also at the same time as MA, on the same files · 2 working days</div>
              {parallel.map(p => (
                <label key={p.stage} className="flex items-center gap-2" data-testid={`parallel-tick-${p.kind}`}>
                  <input
                    type="checkbox"
                    checked={!unticked.has(p.stage)}
                    onChange={e => setUnticked(prev => {
                      const n = new Set(prev)
                      if (e.target.checked) n.delete(p.stage); else n.add(p.stage)
                      return n
                    })}
                  />
                  <span className="font-medium text-text">{p.stage}</span>
                  <span className="text-muted">· {p.owner ? firstName(p.owner) : 'no owner set'} · {p.kind === 'art' ? 'art files' : 'text files'}</span>
                </label>
              ))}
              <div className="text-muted">The MA mail goes to them too. Planning waits for them, or the PM approves with a reason.</div>
            </div>
          )}

          <div className="flex justify-end">
            <Button size="sm" disabled={!ready} isLoading={sending} onClick={send}>{ticked.length ? `Send to MA team + ${ticked.length} more` : 'Send to MA team'}</Button>
          </div>
        </div>
      )}
    </div>
  )
}
