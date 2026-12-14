import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, Ban, Calendar, Search, X } from 'lucide-react'
import api from '@/api/client'
import { Button } from '@/components/ui/Button'

const toLocalDateStr = (iso: string | null | undefined) => {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

export const BodSuspendedPage: React.FC = () => {
  const navigate = useNavigate()
  const [jobs, setJobs] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [searchQuery, setSearchQuery] = useState('')
  const [receivedDateFilter, setReceivedDateFilter] = useState('')
  const [expandedJobId, setExpandedJobId] = useState<number | null>(null)

  useEffect(() => {
    let active = true
    setLoading(true)
    api
      .get('/bod/jobs')
      .then((res) => {
        if (!active) return
        setJobs(Array.isArray(res.data) ? res.data : [])
      })
      .catch(() => {
        if (active) setJobs([])
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  const suspendedJobs = useMemo(
    () =>
      jobs
        .filter((j) => j.status === 'Suspended')
        .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()),
    [jobs]
  )

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return suspendedJobs.filter((j) => {
      if (receivedDateFilter && toLocalDateStr(j.created_at) !== receivedDateFilter) return false
      if (!q) return true
      return (
        (j.project_name || '').toLowerCase().includes(q) ||
        (j.pdf_filename || '').toLowerCase().includes(q) ||
        (j.eisbn || '').toLowerCase().includes(q) ||
        (j.isbn || '').toLowerCase().includes(q) ||
        (j.title || '').toLowerCase().includes(q)
      )
    })
  }, [suspendedJobs, searchQuery, receivedDateFilter])

  const hasFilters = Boolean(searchQuery.trim() || receivedDateFilter)

  return (
    <div className="p-4 sm:p-6 max-w-7xl mx-auto space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            size="sm"
            onClick={() => navigate('/bod/internal')}
            className="h-9 px-3 rounded-lg border-border/80 hover:bg-accent"
          >
            <ArrowLeft size={14} className="mr-1.5" />
            Back to Jobs
          </Button>
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20">
              <Ban size={20} />
            </div>
            <div>
              <h1 className="text-xl font-bold tracking-tight text-text">Suspended Jobs</h1>
              <p className="text-xs text-muted-foreground">
                Showing <span className="font-semibold text-text">{filtered.length}</span> of {suspendedJobs.length} suspended jobs
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="bg-card border border-border/80 rounded-xl p-3 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search by ISBN, eISBN, title, or filename..."
            className="w-full h-9 pl-9 pr-3 text-xs rounded-lg border border-border bg-background text-text focus:outline-none focus:ring-2 focus:ring-rose-500/30 focus:border-rose-500"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex items-center gap-1.5 text-xs text-muted-foreground bg-background border border-border rounded-lg px-2.5 h-9">
            <Calendar size={13} className="text-muted-foreground shrink-0" />
            <span className="font-medium">Received:</span>
            <input
              type="date"
              value={receivedDateFilter}
              onChange={(e) => setReceivedDateFilter(e.target.value)}
              className="text-xs bg-transparent text-text focus:outline-none"
            />
          </label>

          {hasFilters && (
            <button
              type="button"
              onClick={() => {
                setSearchQuery('')
                setReceivedDateFilter('')
              }}
              className="h-9 px-3 text-xs font-medium rounded-lg border border-border bg-background text-muted-foreground hover:text-text hover:bg-accent flex items-center gap-1 transition-colors"
            >
              <X size={13} />
              Clear
            </button>
          )}
        </div>
      </div>

      {/* Table */}
      <div className="bg-card border border-border/80 rounded-xl shadow-xs overflow-hidden">
        {loading ? (
          <div className="p-12 text-center text-sm text-muted-foreground">Loading suspended jobs...</div>
        ) : filtered.length === 0 ? (
          <div className="p-12 text-center space-y-1">
            <p className="text-sm font-medium text-text">No suspended jobs found</p>
            <p className="text-xs text-muted-foreground">Try adjusting your search or date filters.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-muted/40 border-b border-border text-left text-[11px] font-bold text-muted-foreground uppercase tracking-wider">
                <tr>
                  <th className="px-4 py-3">ISBN</th>
                  <th className="px-4 py-3">eISBN</th>
                  <th className="px-4 py-3">Title</th>
                  <th className="px-4 py-3">Stage</th>
                  <th className="px-4 py-3">Reason</th>
                  <th className="px-4 py-3">Received At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {filtered.map((job) => {
                  const allSuspensions = Object.entries(job.stage_history || {}).flatMap(([stageName, st]: [string, any]) =>
                    Array.isArray(st?.suspensions)
                      ? st.suspensions.map((s: any) => ({ ...s, stage: stageName }))
                      : []
                  )
                  const stageSuspensions = job.stage_history?.[job.current_stage_name]?.suspensions
                  const activeSuspension = Array.isArray(stageSuspensions)
                    ? ([...stageSuspensions].reverse().find((s: any) => !s?.revoked_at) || stageSuspensions[stageSuspensions.length - 1])
                    : null
                  const reason = activeSuspension?.reason || job.suspend_reason || job.suspended_reason || job.reason || '—'
                  const count = allSuspensions.length
                  const isExpanded = expandedJobId === job.id

                  return (
                    <React.Fragment key={job.id}>
                      <tr
                        onClick={() => navigate(`/bod/internal/${job.id}?from=suspended`)}
                        className="hover:bg-accent/50 cursor-pointer transition-colors group"
                      >
                        <td className="px-4 py-3 font-mono font-semibold text-text group-hover:text-rose-600 dark:group-hover:text-rose-400 transition-colors">
                          {job.isbn || job.project_name || '—'}
                        </td>
                        <td className="px-4 py-3 font-mono text-muted-foreground">{job.eisbn || '—'}</td>
                        <td className="px-4 py-3 font-medium text-text max-w-xs truncate">{job.title || '—'}</td>
                        <td className="px-4 py-3">
                          <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-rose-500/12 text-rose-700 dark:text-rose-300 border border-rose-500/25">
                            <span className="w-1.5 h-1.5 rounded-full bg-rose-500" />
                            {job.current_stage_name || '—'}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-text max-w-xs">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate">{reason}</span>
                            {count > 1 && (
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation()
                                  setExpandedJobId(isExpanded ? null : job.id)
                                }}
                                className="shrink-0 px-1.5 py-0.5 rounded bg-rose-500/15 hover:bg-rose-500/25 text-rose-700 dark:text-rose-300 text-[10px] font-bold transition-colors"
                                title="Click to view all suspension reasons"
                              >
                                {count}x
                              </button>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                          {job.created_at ? new Date(job.created_at).toLocaleString() : '—'}
                        </td>
                      </tr>
                      {isExpanded && count > 1 && (
                        <tr className="bg-muted/25">
                          <td colSpan={6} className="px-4 py-3">
                            <div className="space-y-1.5 text-xs">
                              <div className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
                                Suspension History ({count})
                              </div>
                              <div className="grid gap-1.5">
                                {allSuspensions.map((s: any, idx: number) => (
                                  <div
                                    key={idx}
                                    className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg bg-background border border-border/70"
                                  >
                                    <div className="flex items-center gap-2">
                                      <span className="font-bold text-rose-600 dark:text-rose-400">#{idx + 1}</span>
                                      <span className="px-1.5 py-0.5 rounded bg-muted text-[10px] font-semibold text-muted-foreground">
                                        {s.stage}
                                      </span>
                                      <span className="font-medium text-text">{s.reason || '—'}</span>
                                    </div>
                                    <div className="text-[11px] text-muted-foreground flex items-center gap-3">
                                      {s.suspended_by && <span>By: {s.suspended_by}</span>}
                                      {s.suspended_at && <span>At: {new Date(s.suspended_at).toLocaleString()}</span>}
                                      {s.revoked_at && (
                                        <span className="text-emerald-600 dark:text-emerald-400">
                                          Revoked: {new Date(s.revoked_at).toLocaleString()}
                                        </span>
                                      )}
                                    </div>
                                  </div>
                                ))}
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

export default BodSuspendedPage
