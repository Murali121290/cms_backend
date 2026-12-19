import { useEffect, useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { ArrowLeft, CheckCircle2, Loader2, Paperclip, RotateCcw } from 'lucide-react'
import api from '@/api/client'
import { toast } from 'sonner'

export function BodInternalReopenPage() {
  const { jobId } = useParams<{ jobId: string }>()
  const navigate = useNavigate()
  const [job, setJob] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [fixNotes, setFixNotes] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!jobId) return
    setLoading(true)
    api.get(`/bod/jobs/${jobId}`)
      .then(({ data }) => setJob(data))
      .catch(() => toast.error('Failed to load job details'))
      .finally(() => setLoading(false))
  }, [jobId])

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background">
        <Loader2 className="animate-spin text-primary" size={28} />
      </div>
    )
  }

  if (!job) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center bg-background gap-3">
        <p className="text-sm text-muted">Job not found.</p>
        <button
          type="button"
          onClick={() => navigate(`/bod/internal/${jobId}`)}
          className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-primary text-white cursor-pointer"
        >
          Back to Job
        </button>
      </div>
    )
  }

  const history = Array.isArray(job.reopen_history) ? [...job.reopen_history].reverse() : []

  return (
    <div className="min-h-screen bg-background text-text p-6">
      <div className="max-w-4xl mx-auto space-y-5">
        <div className="flex items-center justify-between gap-4 bg-card border border-border rounded-xl p-4 shadow-xs">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => navigate(`/bod/internal/${job.id}`)}
              className="p-2 rounded-lg border border-border hover:bg-muted/30 text-muted hover:text-text transition-colors cursor-pointer"
              title="Back to Job"
            >
              <ArrowLeft size={16} />
            </button>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <RotateCcw size={16} className="text-rose-500 shrink-0" />
                <h1 className="text-base font-bold text-text m-0 truncate">
                  {job.pdf_filename || `Job #${job.id}`}
                </h1>
                {job.revision && (
                  <span className="text-[11px] font-bold font-mono px-2 py-0.5 rounded bg-rose-500/15 border border-rose-500/40 text-rose-600">
                    {job.revision}
                  </span>
                )}
              </div>
              <p className="text-xs text-muted m-0 mt-0.5">
                Reopen History &amp; Revise Points
              </p>
            </div>
          </div>
        </div>

        {history.length === 0 ? (
          <div className="bg-card border border-border rounded-xl p-8 text-center text-sm text-muted">
            No reopen history found for this job.
          </div>
        ) : (
          <div className="space-y-4">
            {history.map((record: any, idx: number) => (
              <div
                key={idx}
                className="bg-card border border-rose-500/30 rounded-xl p-5 space-y-4 shadow-xs"
              >
                <div className="flex items-center justify-between gap-2 border-b border-border/60 pb-3">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold font-mono px-2.5 py-0.5 rounded bg-rose-500/15 border border-rose-500/40 text-rose-600">
                      {record.revision}
                    </span>
                    <span className="text-xs text-muted">
                      Reopened by <strong className="text-text">{record.reopened_by || 'Unknown'}</strong>
                    </span>
                  </div>
                  <span className="text-xs text-muted">
                    {record.reopened_at ? new Date(record.reopened_at).toLocaleString() : ''}
                  </span>
                </div>

                {Array.isArray(record.points) && record.points.length > 0 ? (
                  <div className="space-y-2.5">
                    <p className="text-[11px] font-bold uppercase tracking-wider text-muted m-0">
                      Revise Points ({record.points.filter((p: any) => p.status === 'fixed').length} / {record.points.length} Fixed)
                    </p>
                    <div className="space-y-2.5">
                      {record.points.map((pt: any, ptIdx: number) => (
                        <div key={pt.id || ptIdx} className="p-3.5 rounded-lg border border-border bg-background space-y-2.5">
                          <div className="flex items-start justify-between gap-3">
                            <div className="space-y-1 min-w-0 flex-1">
                              <div className="flex items-center gap-2">
                                <span className="text-xs font-bold text-text">#{ptIdx + 1}</span>
                                <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${pt.status === 'fixed' ? 'bg-emerald-500/15 text-emerald-600' : 'bg-amber-500/15 text-amber-600'}`}>
                                  {pt.status === 'fixed' ? 'Fixed' : 'Open'}
                                </span>
                              </div>
                              <p className="m-0 text-sm text-text whitespace-pre-wrap break-words">{pt.description}</p>
                              {pt.fix_note && (
                                <p className="m-0 text-xs text-emerald-700 bg-emerald-500/10 px-2.5 py-1.5 rounded">
                                  Note: {pt.fix_note}
                                </p>
                              )}
                              {pt.fixed_by && (
                                <p className="m-0 text-[11px] text-muted">
                                  Fixed by {pt.fixed_by} {pt.fixed_at ? `on ${new Date(pt.fixed_at).toLocaleString()}` : ''}
                                </p>
                              )}
                            </div>
                            {pt.status !== 'fixed' && (
                              <div className="flex items-center gap-2 shrink-0">
                                <input
                                  type="text"
                                  placeholder="Optional note..."
                                  value={fixNotes[pt.id] || ''}
                                  onChange={(e) => setFixNotes(prev => ({ ...prev, [pt.id]: e.target.value }))}
                                  className="px-2.5 py-1 text-xs bg-card border border-border rounded-md w-40 focus:outline-none focus:ring-1 focus:ring-primary"
                                />
                                <button
                                  type="button"
                                  onClick={async () => {
                                    try {
                                      const { data } = await api.put(`/bod/jobs/${job.id}/revise-points/${pt.id}`, {
                                        status: 'fixed',
                                        fix_note: (fixNotes[pt.id] || '').trim() || undefined,
                                      })
                                      setJob((prev: any) => prev ? { ...prev, reopen_history: data.reopen_history } : prev)
                                      toast.success(`Point #${ptIdx + 1} marked as fixed`)
                                    } catch (err: any) {
                                      toast.error(err?.response?.data?.detail || 'Failed to mark fixed')
                                    }
                                  }}
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-bold bg-emerald-600 text-white hover:bg-emerald-700 cursor-pointer"
                                >
                                  <CheckCircle2 size={12} />
                                  <span>Mark Fixed</span>
                                </button>
                              </div>
                            )}
                          </div>
                          {Array.isArray(pt.attachments) && pt.attachments.length > 0 && (
                            <div className="flex flex-wrap gap-2 pt-2 border-t border-border/40">
                              {pt.attachments.map((att: any, aIdx: number) => (
                                <a
                                  key={aIdx}
                                  href={`/api/v2/bod/jobs/${job.id}/reopen-attachments/${record.revision}/${encodeURIComponent(att.saved_filename || att.filename)}`}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-card border border-border hover:border-primary/50 text-xs text-text no-underline"
                                >
                                  <Paperclip size={11} className="text-rose-500 shrink-0" />
                                  <span className="truncate max-w-[220px]">{att.filename}</span>
                                </a>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <p className="text-xs text-text bg-accent/30 p-3 rounded-lg m-0">{record.reason}</p>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
