import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Calendar, CheckCircle2, Clock, Search, Sparkles, X } from 'lucide-react'
import api from '@/api/client'
import { Button } from '@/components/ui/Button'

type TimingFilter = 'all' | 'ahead' | 'ontime' | 'delay'

const isJobCompleted = (job: any) =>
  job.status === 'Completed' || job.current_stage_name === 'Archive'

const getCompletedDate = (job: any): string | null =>
  job.dispatched_at ||
  job.stage_history?.Archive?.start_time ||
  job.stage_history?.['Ready to Dispatch']?.end_time ||
  null

const getCompletionTiming = (completedAt: string | null, dueAt: string | null): 'Ahead' | 'On-time' | 'Delay' => {
  if (!completedAt || !dueAt) return 'On-time'
  const c = new Date(completedAt)
  const d = new Date(dueAt)
  c.setHours(0, 0, 0, 0)
  d.setHours(0, 0, 0, 0)
  if (c < d) return 'Ahead'
  if (c > d) return 'Delay'
  return 'On-time'
}

const getDeliveryTimingDate = (job: any): string | null => {
  const archiveRuns = job?.stage_history?.Archive?.runs
  if (Array.isArray(archiveRuns) && archiveRuns.length > 0) {
    const r0 = archiveRuns.find((r: any) => r?.version === 'R0') || archiveRuns[0]
    if (r0?.end_time) return r0.end_time
  }
  return getCompletedDate(job)
}

const toLocalDateStr = (iso: string | null | undefined) => {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

export const BodDispatchedPage: React.FC = () => {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTiming = (searchParams.get('timing') as TimingFilter) || 'all'

  const [jobs, setJobs] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [searchQuery, setSearchQuery] = useState('')
  const [timingFilter, setTimingFilter] = useState<TimingFilter>(initialTiming)
  const [receivedDateFilter, setReceivedDateFilter] = useState('')
  const [dispatchedDateFilter, setDispatchedDateFilter] = useState('')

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

  const completedJobs = useMemo(
    () =>
      jobs
        .filter(isJobCompleted)
        .sort((a, b) => {
          const da = getCompletedDate(a) || a.created_at
          const db = getCompletedDate(b) || b.created_at
          return new Date(db).getTime() - new Date(da).getTime()
        }),
    [jobs]
  )

  const counts = useMemo(() => {
    let ahead = 0
    let ontime = 0
    let delay = 0
    for (const j of completedJobs) {
      const t = getCompletionTiming(getDeliveryTimingDate(j), j.due_date)
      if (t === 'Ahead') ahead++
      else if (t === 'Delay') delay++
      else ontime++
    }
    return { total: completedJobs.length, ahead, ontime, delay }
  }, [completedJobs])

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return completedJobs.filter((j) => {
      const completedAt = getCompletedDate(j)
      const timing = getCompletionTiming(getDeliveryTimingDate(j), j.due_date)
      if (timingFilter === 'ahead' && timing !== 'Ahead') return false
      if (timingFilter === 'ontime' && timing !== 'On-time') return false
      if (timingFilter === 'delay' && timing !== 'Delay') return false
      if (receivedDateFilter && toLocalDateStr(j.created_at) !== receivedDateFilter) return false
      if (dispatchedDateFilter && toLocalDateStr(completedAt) !== dispatchedDateFilter) return false
      if (!q) return true
      return (
        (j.project_name || '').toLowerCase().includes(q) ||
        (j.pdf_filename || '').toLowerCase().includes(q) ||
        (j.eisbn || '').toLowerCase().includes(q) ||
        (j.isbn || '').toLowerCase().includes(q) ||
        (j.title || '').toLowerCase().includes(q)
      )
    })
  }, [completedJobs, searchQuery, timingFilter, receivedDateFilter, dispatchedDateFilter])

  const handleTimingChange = (next: TimingFilter) => {
    setTimingFilter(next)
    if (next === 'all') {
      searchParams.delete('timing')
      setSearchParams(searchParams, { replace: true })
    } else {
      setSearchParams({ timing: next }, { replace: true })
    }
  }

  const hasFilters = Boolean(searchQuery.trim() || timingFilter !== 'all' || receivedDateFilter || dispatchedDateFilter)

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
            <div className="p-2 rounded-xl bg-emerald-500/10 text-emerald-600 border border-emerald-500/20">
              <CheckCircle2 size={20} />
            </div>
            <div>
              <h1 className="text-xl font-bold tracking-tight text-text">Dispatched / Completed Jobs</h1>
              <p className="text-xs text-muted-foreground">
                Showing <span className="font-semibold text-text">{filtered.length}</span> of {completedJobs.length} completed jobs
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <button
          type="button"
          onClick={() => handleTimingChange('all')}
          className={`text-left p-3.5 rounded-xl border bg-card transition-all shadow-xs hover:shadow-sm ${
            timingFilter === 'all'
              ? 'border-emerald-500/60 ring-2 ring-emerald-500/15'
              : 'border-border/80 hover:border-emerald-500/30'
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">Total Dispatched</span>
            <Sparkles size={14} className="text-emerald-500" />
          </div>
          <div className="mt-1.5 text-2xl font-bold text-text">{counts.total}</div>
        </button>

        <button
          type="button"
          onClick={() => handleTimingChange(timingFilter === 'ahead' ? 'all' : 'ahead')}
          className={`text-left p-3.5 rounded-xl border bg-card transition-all shadow-xs hover:shadow-sm ${
            timingFilter === 'ahead'
              ? 'border-emerald-500/60 ring-2 ring-emerald-500/15'
              : 'border-border/80 hover:border-emerald-500/30'
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-600">Ahead</span>
            <span className="w-2 h-2 rounded-full bg-emerald-500" />
          </div>
          <div className="mt-1.5 text-2xl font-bold text-text">{counts.ahead}</div>
        </button>

        <button
          type="button"
          onClick={() => handleTimingChange(timingFilter === 'ontime' ? 'all' : 'ontime')}
          className={`text-left p-3.5 rounded-xl border bg-card transition-all shadow-xs hover:shadow-sm ${
            timingFilter === 'ontime'
              ? 'border-blue-500/60 ring-2 ring-blue-500/15'
              : 'border-border/80 hover:border-blue-500/30'
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-blue-600">On Time</span>
            <span className="w-2 h-2 rounded-full bg-blue-500" />
          </div>
          <div className="mt-1.5 text-2xl font-bold text-text">{counts.ontime}</div>
        </button>

        <button
          type="button"
          onClick={() => handleTimingChange(timingFilter === 'delay' ? 'all' : 'delay')}
          className={`text-left p-3.5 rounded-xl border bg-card transition-all shadow-xs hover:shadow-sm ${
            timingFilter === 'delay'
              ? 'border-rose-500/60 ring-2 ring-rose-500/15'
              : 'border-border/80 hover:border-rose-500/30'
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-rose-600">Delay</span>
            <span className="w-2 h-2 rounded-full bg-rose-500" />
          </div>
          <div className="mt-1.5 text-2xl font-bold text-text">{counts.delay}</div>
        </button>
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
            className="w-full h-9 pl-9 pr-3 text-xs rounded-lg border border-border bg-background text-text focus:outline-none focus:ring-2 focus:ring-emerald-500/30 focus:border-emerald-500"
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

          <label className="flex items-center gap-1.5 text-xs text-muted-foreground bg-background border border-border rounded-lg px-2.5 h-9">
            <Clock size={13} className="text-muted-foreground shrink-0" />
            <span className="font-medium">Dispatched:</span>
            <input
              type="date"
              value={dispatchedDateFilter}
              onChange={(e) => setDispatchedDateFilter(e.target.value)}
              className="text-xs bg-transparent text-text focus:outline-none"
            />
          </label>

          {hasFilters && (
            <button
              type="button"
              onClick={() => {
                setSearchQuery('')
                setReceivedDateFilter('')
                setDispatchedDateFilter('')
                handleTimingChange('all')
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
          <div className="p-12 text-center text-sm text-muted-foreground">Loading dispatched jobs...</div>
        ) : filtered.length === 0 ? (
          <div className="p-12 text-center space-y-1">
            <p className="text-sm font-medium text-text">No dispatched jobs found</p>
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
                  <th className="px-4 py-3">Timing</th>
                  <th className="px-4 py-3">Due Date</th>
                  <th className="px-4 py-3">Received At</th>
                  <th className="px-4 py-3">Dispatched At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {filtered.map((job) => {
                  const completedAt = getCompletedDate(job)
                  const timing = getCompletionTiming(getDeliveryTimingDate(job), job.due_date)
                  const archiveRuns = job?.stage_history?.Archive?.runs
                  const revVersion =
                    Array.isArray(archiveRuns) && archiveRuns.length > 1
                      ? archiveRuns[archiveRuns.length - 1]?.version || `R${archiveRuns.length - 1}`
                      : job.reopen_count > 0
                      ? `R${job.reopen_count}`
                      : null
                  return (
                    <tr
                      key={job.id}
                      onClick={() => navigate(`/bod/internal/${job.id}?from=dispatched`)}
                      className="hover:bg-accent/50 cursor-pointer transition-colors group"
                    >
                      <td className="px-4 py-3 font-mono font-semibold text-text group-hover:text-emerald-600 transition-colors">
                        <div className="flex items-center gap-1.5">
                          <span>{job.isbn || job.project_name || '—'}</span>
                          {revVersion && (
                            <span className="text-[10px] font-mono font-bold px-1.5 py-0.5 rounded bg-rose-500/10 border border-rose-500/30 text-rose-600">
                              {revVersion}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 font-mono text-muted-foreground">{job.eisbn || '—'}</td>
                      <td className="px-4 py-3 font-medium text-text max-w-xs truncate">{job.title || '—'}</td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${
                            timing === 'Ahead'
                              ? 'bg-emerald-500/12 text-emerald-700 border border-emerald-500/25'
                              : timing === 'Delay'
                              ? 'bg-rose-500/12 text-rose-700 border border-rose-500/25'
                              : 'bg-blue-500/12 text-blue-700 border border-blue-500/25'
                          }`}
                        >
                          <span
                            className={`w-1.5 h-1.5 rounded-full ${
                              timing === 'Ahead' ? 'bg-emerald-500' : timing === 'Delay' ? 'bg-rose-500' : 'bg-blue-500'
                            }`}
                          />
                          {timing}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                        {job.due_date ? new Date(job.due_date).toLocaleDateString() : '—'}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                        {job.created_at ? new Date(job.created_at).toLocaleString() : '—'}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                        {completedAt ? new Date(completedAt).toLocaleString() : '—'}
                      </td>
                    </tr>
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

export default BodDispatchedPage
