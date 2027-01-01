import React, { useState, useEffect, useRef } from 'react'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Dropdown } from '@/components/ui/Dropdown'
import { Loader2, Search, Calendar, FileText, CheckCircle2, Clock, Download, Layers, RefreshCw, BarChart2, AlertCircle, ArrowUpDown, ArrowUp, ArrowDown, X, Filter, Zap, PauseCircle, RotateCcw, MessageSquare, Paperclip, File, CheckCircle, ExternalLink, Table, Image as ImageIcon, FileSpreadsheet, Eye, Info, ChevronDown, ChevronLeft, ChevronRight, Mail } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import api from '@/api/client'
import { toast } from '@/store/useToastStore'
import * as XLSX from 'xlsx'
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, AreaChart, Area, PieChart, Pie, Cell } from 'recharts'
import { formatDateTime as fmtUtcDateTime, formatDate, parseUtcDate } from '@/utils/dateUtils'
import { resolveBodJobIsbn } from './bodTimelineUtils'
import { useRBAC } from '@/hooks/useRBAC'

export function BodCustomerReportPage() {
  const navigate = useNavigate()
  const { hasRole } = useRBAC()
  const isCustomer = hasRole('Customer') || hasRole('Customer Manager')
  const isCustomerOnly = hasRole('Customer') && !hasRole('Customer Manager')
  const [report, setReport] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [togglingFastrackId, setTogglingFastrackId] = useState<number | null>(null)

  // Fastrack expected date modal state
  const [fastrackModalJob, setFastrackModalJob] = useState<any | null>(null)
  const [fastrackExpectedDate, setFastrackExpectedDate] = useState('')
  const [fastrackReason, setFastrackReason] = useState('')
  const [savingFastrack, setSavingFastrack] = useState(false)
  const [bodCustomerAssignees, setBodCustomerAssignees] = useState<{ username: string; name: string; languages?: string[] }[]>([])
  const [selectedReviewJobIds, setSelectedReviewJobIds] = useState<number[]>([])
  const [reviewEmailModalOpen, setReviewEmailModalOpen] = useState(false)
  const [bulkAssignModalOpen, setBulkAssignModalOpen] = useState(false)
  const [bulkAssignLang, setBulkAssignLang] = useState('')
  const [bulkAssignStatus, setBulkAssignStatus] = useState('')
  const [bulkAssignSelectedIds, setBulkAssignSelectedIds] = useState<number[]>([])
  const [bulkAssignAssignee, setBulkAssignAssignee] = useState('')
  const [bulkAssignSaving, setBulkAssignSaving] = useState(false)
  const [approveModalJob, setApproveModalJob] = useState<BodJob | null>(null)
  const [approveNotes, setApproveNotes] = useState('')
  const [approveSaving, setApproveSaving] = useState(false)
  const [sendingReviewEmail, setSendingReviewEmail] = useState(false)

  // Customer Hold Response Modal state
  const [holdAnswerJob, setHoldAnswerJob] = useState<any | null>(null)
  // Per-query drafts (keyed by Hold ticket id) so each query can be answered independently, in any order
  const [holdDrafts, setHoldDrafts] = useState<Record<string, { text: string; files: File[] }>>({})
  const [submittingTicketId, setSubmittingTicketId] = useState<string | null>(null)

  // Customer Reopen / Revise Modal state
  const [reopenModalJob, setReopenModalJob] = useState<any | null>(null)
  const [reopenReason, setReopenReason] = useState('')
  const [reopenFiles, setReopenFiles] = useState<File[]>([])
  const [reopenPoints, setReopenPoints] = useState<{ description: string; files: File[]; draftAttachments?: { filename: string; saved_filename: string }[] }[]>([{ description: '', files: [], draftAttachments: [] }])
  const [submittingReopen, setSubmittingReopen] = useState(false)

  // Load & auto-save Reopen draft per job in DB (survives refresh & works across browsers/windows; cleared on final submit)
  const reopenDraftLoadedIdRef = useRef<number | null>(null)
  useEffect(() => {
    const jobId = reopenModalJob?.id
    if (!jobId) {
      reopenDraftLoadedIdRef.current = null
      return
    }
    let cancelled = false
    reopenDraftLoadedIdRef.current = null
    const initialDraft = Array.isArray(reopenModalJob.reopen_draft) ? reopenModalJob.reopen_draft : []
    if (initialDraft.length > 0) {
      setReopenPoints(initialDraft.map((p: any) => ({
        description: String(p?.description || ''),
        files: [],
        draftAttachments: Array.isArray(p?.attachments) ? p.attachments : [],
      })))
    } else {
      setReopenPoints([{ description: '', files: [], draftAttachments: [] }])
    }
    api.get(`/bod/jobs/${jobId}/reopen-draft`).then(({ data }) => {
      if (cancelled) return
      const fresh = Array.isArray(data?.reopen_draft) ? data.reopen_draft : []
      if (fresh.length > 0) {
        setReopenPoints(fresh.map((p: any) => ({
          description: String(p?.description || ''),
          files: [],
          draftAttachments: Array.isArray(p?.attachments) ? p.attachments : [],
        })))
      }
      reopenDraftLoadedIdRef.current = jobId
    }).catch(() => {
      if (!cancelled) reopenDraftLoadedIdRef.current = jobId
    })
    return () => { cancelled = true }
  }, [reopenModalJob?.id])

  useEffect(() => {
    const jobId = reopenModalJob?.id
    if (!jobId || reopenDraftLoadedIdRef.current !== jobId) return
    const timer = window.setTimeout(async () => {
      const payloadPoints = reopenPoints
        .filter(p => p.description.trim() || (p.draftAttachments && p.draftAttachments.length > 0))
        .map(p => ({ description: p.description, attachments: p.draftAttachments || [] }))
      try {
        await api.put(`/bod/jobs/${jobId}/reopen-draft`, { points: payloadPoints })
        setReport(prev => prev.map(j => j.id === jobId ? { ...j, reopen_draft: payloadPoints } : j))
      } catch {
        // ignore
      }
    }, 400)
    return () => window.clearTimeout(timer)
  }, [reopenModalJob?.id, reopenPoints])

  // Customer Revise Info Modal (view submitted corrections & attachments)
  const [viewReviseJob, setViewReviseJob] = useState<any | null>(null)

  // Active view: 'chart' | 'table' (persisted in URL ?tab=table so refresh keeps Records)
  const [searchParams, setSearchParams] = useSearchParams()
  const activeTab: 'chart' | 'table' = isCustomerOnly ? 'table' : (searchParams.get('tab') === 'table' ? 'table' : 'chart')
  const setActiveTab = (tab: 'chart' | 'table') => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (tab === 'chart') next.delete('tab')
      else next.set('tab', tab)
      return next
    }, { replace: true })
  }

  // Filters
  const [search, setSearch] = useState('')
  type QuickFilter = 'all' | 'total_all' | 'total_intake' | 'total_backlog' | 'yts' | 'yts_fresh' | 'yts_other' | 'in_progress' | 'in_progress_wip' | 'hold' | 'reopen' | 'suspended' | 'completed' | 'completed_ahead' | 'completed_ontime' | 'completed_delay' | 'overdue'
  const [cardFilter, setCardFilter] = useState<QuickFilter>('all')
  useEffect(() => {
    if (cardFilter !== 'all') setActiveTab('table')
  }, [cardFilter])

  // Date Filter states (identical to internal page)
  const [datePreset, setDatePreset] = useState<'all' | 'today' | 'yesterday' | 'tomorrow' | 'month' | 'custom'>('month')
  const currentMonthStr = (() => {
    const t = new Date()
    return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}`
  })()
  const [inflowGranularity, setInflowGranularity] = useState<'daily' | 'weekly' | 'monthly'>('monthly')
  const [deliveriesGranularity, setDeliveriesGranularity] = useState<'daily' | 'weekly' | 'monthly'>('monthly')
  const [inflowMonth, setInflowMonth] = useState<string>(currentMonthStr)
  const [deliveriesMonth, setDeliveriesMonth] = useState<string>(currentMonthStr)
  const [selectedYear, setSelectedYear] = useState<number>(() => new Date().getFullYear())
  const [yearInput, setYearInput] = useState<string>(() => String(new Date().getFullYear()))
  const [selectedMonth, setSelectedMonth] = useState<number>(() => new Date().getMonth())
  const [monthMenuOpen, setMonthMenuOpen] = useState(false)
  const [analyticsMonthMenuOpen, setAnalyticsMonthMenuOpen] = useState(false)
  const monthMenuRef = useRef<HTMLDivElement>(null)
  const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  const updateYear = (y: number) => {
    const clamped = Math.max(2000, Math.min(2100, y))
    setSelectedYear(clamped)
    setYearInput(String(clamped))
  }
  const getMonthEndDay = (month: number, year: number, now: Date) => {
    const isCurrentMonth = month === now.getMonth() && year === now.getFullYear()
    return isCurrentMonth ? now.getDate() : new Date(year, month + 1, 0).getDate()
  }
  useEffect(() => {
    if (!monthMenuOpen) return
    const handleOutsideClick = (e: MouseEvent) => {
      if (monthMenuRef.current && !monthMenuRef.current.contains(e.target as Node)) {
        setMonthMenuOpen(false)
      }
    }
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMonthMenuOpen(false)
    }
    document.addEventListener('mousedown', handleOutsideClick)
    document.addEventListener('keydown', handleEsc)
    return () => {
      document.removeEventListener('mousedown', handleOutsideClick)
      document.removeEventListener('keydown', handleEsc)
    }
  }, [monthMenuOpen])
  const [customFromDate, setCustomFromDate] = useState('')
  const [customToDate, setCustomToDate] = useState('')

  // Table heading filters & sorting
  const [colFilters, setColFilters] = useState({
    job: '',
    pages: '',
    type: 'all',
    language: 'all',
    created: '',
    dueDate: '',
    delivered: '',
    prodStatus: 'all',
    prodTiming: '',
    qcStatus: 'all',
    qcTiming: '',
    finalStatus: 'all',
    fastrack: 'all',
    bodAssignee: 'all',
    reviewStatus: 'all'
  })
  const [sortField, setSortField] = useState<string | null>(null)
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc'>('asc')

  const handleSort = (field: string) => {
    if (sortField === field) {
      if (sortDirection === 'asc') {
        setSortDirection('desc')
      } else {
        setSortField(null)
        setSortDirection('asc')
      }
    } else {
      setSortField(field)
      setSortDirection('asc')
    }
  }

  const renderSortIcon = (field: string) => {
    if (sortField !== field) {
      return <ArrowUpDown size={11} className="opacity-35 group-hover:opacity-100 transition-opacity ml-1 shrink-0" />
    }
    return sortDirection === 'asc' ? (
      <ArrowUp size={11} className="text-primary font-bold ml-1 shrink-0" />
    ) : (
      <ArrowDown size={11} className="text-primary font-bold ml-1 shrink-0" />
    )
  }

  const resetColFilters = () => {
    setColFilters({
      job: '',
      pages: '',
      type: 'all',
      language: 'all',
      created: '',
      dueDate: '',
      delivered: '',
      prodStatus: 'all',
      prodTiming: '',
      qcStatus: 'all',
      qcTiming: '',
      finalStatus: 'all',
      fastrack: 'all',
      bodAssignee: 'all',
      reviewStatus: 'all'
    })
    setSortField(null)
    setSortDirection('asc')
  }

  const hasActiveColFilters = Object.values(colFilters).some(v => v !== '' && v !== 'all')

  useEffect(() => {
    fetchReport()
    api.get<{ assignees: { username: string; name: string }[] }>('/bod/customer-assignees')
      .then(res => setBodCustomerAssignees(res.data?.assignees || []))
      .catch(() => { })
  }, [])

  const fetchReport = async () => {
    setLoading(true)
    try {
      // Fetch all customer report data and filter client-side for immediate responsive presets
      const { data } = await api.get(`/bod/report`)
      setReport(data.jobs || [])
    } catch (err) {
      console.error(err)
    } finally {
      setLoading(false)
    }
  }

  const handleOpenHoldAnswerModal = (e: React.MouseEvent, job: any) => {
    e.stopPropagation()
    setHoldAnswerJob(job)
    setHoldDrafts({})
  }

  const handleOpenReopenModal = (e: React.MouseEvent, job: any) => {
    e.stopPropagation()
    setReopenModalJob(job)
    setReopenReason('')
    setReopenFiles([])
    setReopenPoints([{ description: '', files: [] }])
  }

  const submitReopenJob = async (e: React.FormEvent) => {
    e.preventDefault()
    const validPoints = reopenPoints.filter(p => p.description.trim())
    if (!reopenModalJob || validPoints.length === 0) return

    setSubmittingReopen(true)
    try {
      const formData = new FormData()
      const combinedReason = validPoints.map((p, idx) => `${idx + 1}. ${p.description.trim()}`).join('\n')
      formData.append('reason', combinedReason)
      formData.append('points_json', JSON.stringify(validPoints.map(p => ({
        description: p.description.trim(),
        file_count: p.files.length,
        draft_attachments: p.draftAttachments || [],
      }))))

      validPoints.forEach((pt) => {
        pt.files.forEach((file) => {
          formData.append('files', file)
        })
      })

      const { data } = await api.post(`/bod/jobs/${reopenModalJob.id}/reopen`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })

      // Update state in table & cards (remove immediately for Customer-only since bod_assignee is cleared)
      if (isCustomerOnly) {
        setReport(prev => prev.filter(j => j.id !== reopenModalJob.id))
      } else {
        setReport(prev => prev.map(j => j.id === reopenModalJob.id ? {
          ...j,
          status: data.job?.status || 'Active',
          current_stage: data.job?.current_stage_name || 'QC',
          revision: data.revision || data.job?.revision,
          version: data.revision || data.job?.revision,
          reopen_history: data.reopen_history || j.reopen_history,
          reopen_draft: [],
          bod_assignee: null,
          stage_history: data.job?.stage_history || j.stage_history
        } : j))
      }

      toast.success(data.message || `Job reopened for revision ${data.revision || 'R1'}!`)
      setReopenModalJob(null)
    } catch (err: any) {
      console.error(err)
      toast.error(err.response?.data?.detail || "Failed to reopen job")
    } finally {
      setSubmittingReopen(false)
    }
  }

  // Open Hold tickets of the job being answered, oldest first. Each one must be answered separately.
  const openHoldTickets = (job: any) =>
    (job?.hold_support_history || []).filter((h: any) => h.type === 'Hold' && h.status === 'Open')

  const setDraftText = (ticketId: string, text: string) =>
    setHoldDrafts(prev => ({ ...prev, [ticketId]: { text, files: prev[ticketId]?.files || [] } }))

  const addDraftFiles = (ticketId: string, files: File[]) =>
    setHoldDrafts(prev => ({ ...prev, [ticketId]: { text: prev[ticketId]?.text || '', files: [...(prev[ticketId]?.files || []), ...files] } }))

  const removeDraftFile = (ticketId: string, index: number) =>
    setHoldDrafts(prev => ({ ...prev, [ticketId]: { text: prev[ticketId]?.text || '', files: (prev[ticketId]?.files || []).filter((_, i) => i !== index) } }))

  const submitTicketAnswer = async (job: any, ticket: any) => {
    const draft = holdDrafts[ticket.id]
    if (!draft || !draft.text.trim()) return

    setSubmittingTicketId(ticket.id)
    try {
      const formData = new FormData()
      formData.append('description', draft.text.trim())
      draft.files.forEach((file) => formData.append('files', file))

      const { data } = await api.put(`/bod/jobs/${job.id}/hold-tickets/${ticket.id}/answer`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })

      const updatedJob = {
        ...job,
        status: data.new_status || job.status,
        hold_support_history: data.hold_support_history || job.hold_support_history,
        due_date_history: data.due_date_history || job.due_date_history,
      }
      setReport(prev => prev.map(j => j.id === job.id ? updatedJob : j))
      setHoldDrafts(prev => {
        const next = { ...prev }
        delete next[ticket.id]
        return next
      })

      const remaining = openHoldTickets(updatedJob).length
      if (remaining > 0) {
        setHoldAnswerJob(updatedJob)
        toast.success(`Response submitted. ${remaining} ${remaining === 1 ? 'query remains' : 'queries remain'} open.`)
      } else {
        setHoldAnswerJob(null)
        toast.success("Response submitted. Production has resumed.")
      }
    } catch (err: any) {
      console.error(err)
      toast.error(err.response?.data?.detail || "Failed to submit response")
    } finally {
      setSubmittingTicketId(null)
    }
  }

  const handleFastrackClick = (e: React.MouseEvent, job: any) => {
    e.stopPropagation()
    setFastrackModalJob(job)
    setFastrackReason('')
    if (job.is_fastrack && job.fastrack_requested_date) {
      const raw = String(job.fastrack_requested_date).split('T')[0]
      setFastrackExpectedDate(raw)
    } else {
      const now = new Date()
      setFastrackExpectedDate(now.toISOString().slice(0, 10))
    }
  }

  const handleTurnOffFastrack = async () => {
    if (!fastrackModalJob) return
    const jobId = fastrackModalJob.id
    setSavingFastrack(true)
    try {
      const { data } = await api.put(`/bod/jobs/${jobId}/fastrack`, {
        is_fastrack: false,
        reason: fastrackReason.trim() || undefined
      })
      setReport(prev => prev.map(j => j.id === jobId ? {
        ...j,
        is_fastrack: false,
        fastrack_requested_date: null,
        due_date_history: data.due_date_history || j.due_date_history
      } : j))
      toast.success("Fastrack turned off")
      setFastrackModalJob(null)
    } catch (err: any) {
      console.error(err)
      toast.error(err.response?.data?.detail || "Failed to turn off Fastrack")
    } finally {
      setSavingFastrack(false)
    }
  }

  const submitFastrackEnable = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!fastrackModalJob || !fastrackExpectedDate) return

    // Ensure expected date is on or before current due date if one exists
    if (fastrackModalJob.due_date) {
      const maxDate = parseUtcDate(fastrackModalJob.due_date)
      const chosenDate = new Date(`${fastrackExpectedDate}T23:59:59`)
      if (maxDate && chosenDate.getTime() > maxDate.getTime() + 60000) {
        toast.error(`Expected date must be on or before the due date (${formatDate(fastrackModalJob.due_date)})`)
        return
      }
    }

    setSavingFastrack(true)
    const finalDateStr = fastrackExpectedDate // e.g. "2026-10-30"

    try {
      const { data } = await api.put(`/bod/jobs/${fastrackModalJob.id}/fastrack`, {
        is_fastrack: true,
        fastrack_requested_date: finalDateStr,
        reason: fastrackReason.trim() || undefined
      })
      setReport(prev => prev.map(j => j.id === fastrackModalJob.id ? {
        ...j,
        is_fastrack: true,
        fastrack_requested_date: data.fastrack_requested_date || finalDateStr,
        due_date_history: data.due_date_history || j.due_date_history
      } : j))
      toast.success(fastrackModalJob.is_fastrack ? "Fastrack expected date updated" : "Fastrack enabled with expected completion date")
      setFastrackModalJob(null)
    } catch (err: any) {
      console.error(err)
      toast.error(err.response?.data?.detail || "Failed to update Fastrack")
    } finally {
      setSavingFastrack(false)
    }
  }

  const formatDateTime = (dateStr: string | null) => {
    if (!dateStr) return '-'
    return fmtUtcDateTime(dateStr)
  }

  const parseSafeDate = (dateStr: string | null | undefined): Date | null => {
    if (!dateStr) return null
    if (/([+-]\d{2}:?\d{2}|Z)$/.test(dateStr)) {
      return new Date(dateStr)
    }
    return new Date(dateStr + 'Z')
  }

  const isJobCompleted = (job: any) => job.status === 'Completed' || job.current_stage === 'Archive'

  const isJobRevised = (job: any) => Boolean(job.revision) || (job.reopen_history && job.reopen_history.length > 0)

  const getCompletedDate = (job: any): string | null => {
    const history = job.stage_history || {}
    if (history['Archive']?.end_time) return history['Archive'].end_time
    if (history['Archive']?.start_time) return history['Archive'].start_time
    if (history['Ready to Dispatch']?.end_time) return history['Ready to Dispatch'].end_time
    if (job.status === 'Completed' && job.updated_at) return job.updated_at
    return null
  }

  const getCompletionTiming = (completedAtStr: string | null, dueDateStr: string | null): 'Ahead' | 'On-time' | 'Delay' => {
    if (!dueDateStr || !completedAtStr) return 'On-time'

    const compDate = parseSafeDate(completedAtStr)
    const dueDate = parseSafeDate(dueDateStr)

    if (!compDate || !dueDate || isNaN(compDate.getTime()) || isNaN(dueDate.getTime())) return 'On-time'

    const compDay = compDate.toISOString().slice(0, 10)
    const dueDay = dueDate.toISOString().slice(0, 10)

    if (compDay < dueDay) {
      return 'Ahead'
    } else if (compDay === dueDay) {
      return 'On-time'
    } else {
      return 'Delay'
    }
  }

  const getDeliveryTimingDate = (job: any): string | null => {
    const archiveRuns = job?.stage_history?.Archive?.runs
    if (Array.isArray(archiveRuns) && archiveRuns.length > 0) {
      const r0 = archiveRuns.find((r: any) => r?.version === 'R0') || archiveRuns[0]
      if (r0?.end_time) return r0.end_time
    }
    return getCompletedDate(job)
  }

  const isOverdue = (dateStr: string | null | undefined, asOfDate?: Date) => {
    const dueDate = parseSafeDate(dateStr)
    if (!dueDate || isNaN(dueDate.getTime())) return false
    const ref = asOfDate ? new Date(asOfDate) : new Date()
    ref.setHours(0, 0, 0, 0)
    dueDate.setHours(0, 0, 0, 0)
    return dueDate < ref
  }

  const isDueTomorrow = (dateStr: string | null | undefined) => {
    const dueDate = parseSafeDate(dateStr)
    if (!dueDate || isNaN(dueDate.getTime())) return false
    const now = new Date()
    now.setHours(0, 0, 0, 0)
    const tomorrow = new Date(now)
    tomorrow.setDate(tomorrow.getDate() + 1)
    dueDate.setHours(0, 0, 0, 0)
    return dueDate.getTime() === tomorrow.getTime()
  }

  const isDateInPreset = (dateStr: string | null | undefined, preset: string): boolean => {
    if (!dateStr) return false
    const d = parseSafeDate(dateStr)
    if (!d || isNaN(d.getTime())) return false
    const now = new Date()
    const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0)
    const startOfTomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 0, 0, 0, 0)
    const startOfAfterTomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 2, 0, 0, 0, 0)
    const startOfYesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1, 0, 0, 0, 0)
    const startOfMonth = new Date(now.getFullYear(), now.getMonth(), 1, 0, 0, 0, 0)

    if (preset === 'today') return d >= startOfToday && d < startOfTomorrow
    if (preset === 'yesterday') return d >= startOfYesterday && d < startOfToday
    if (preset === 'tomorrow') return d >= startOfTomorrow && d < startOfAfterTomorrow
    if (preset === 'month') return d >= startOfMonth && d < startOfTomorrow
    if (preset === 'custom') {
      if (customFromDate) {
        const from = new Date(`${customFromDate}T00:00:00`)
        if (d < from) return false
      }
      if (customToDate) {
        const to = new Date(`${customToDate}T23:59:59.999`)
        if (d > to) return false
      }
      return true
    }
    return true
  }

  const matchesDateFilter = (job: any): boolean => {
    if (datePreset === 'all' && !customFromDate && !customToDate) return true

    const now = new Date()
    const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0)
    const startOfTomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 0, 0, 0, 0)
    const startOfAfterTomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 2, 0, 0, 0, 0)
    const startOfYesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1, 0, 0, 0, 0)
    const startOfMonth = new Date(now.getFullYear(), now.getMonth(), 1, 0, 0, 0, 0)

    const dateMatchesPreset = (dateStr: string | null | undefined): boolean => {
      if (!dateStr) return false
      const d = parseSafeDate(dateStr)
      if (!d || isNaN(d.getTime())) return false

      if (datePreset === 'today') return d >= startOfToday && d < startOfTomorrow
      if (datePreset === 'yesterday') return d >= startOfYesterday && d < startOfToday
      if (datePreset === 'tomorrow') return d >= startOfTomorrow && d < startOfAfterTomorrow
      if (datePreset === 'month') {
        const mStart = new Date(selectedYear, selectedMonth, 1)
        const endDay = getMonthEndDay(selectedMonth, selectedYear, now)
        const mEnd = new Date(selectedYear, selectedMonth, endDay + 1)
        return d >= mStart && d < mEnd
      }
      if (datePreset === 'custom') {
        if (customFromDate) {
          const from = new Date(`${customFromDate}T00:00:00`)
          if (d < from) return false
        }
        if (customToDate) {
          const to = new Date(`${customToDate}T23:59:59.999`)
          if (d > to) return false
        }
        return true
      }
      return true
    }

    // When filtering specifically for completed jobs (Total Completed, Ahead, On-time, Delay),
    // include all completed jobs unless user explicitly requested a specific historical date window
    if (cardFilter === 'completed' || cardFilter === 'completed_ahead' || cardFilter === 'completed_ontime' || cardFilter === 'completed_delay') {
      if (datePreset === 'all') return true
      const compDateStr = getCompletedDate(job)
      // If user selected Today but 0 completed today, allow completed jobs to show under Completed filter
      if (datePreset === 'today') return true
      return dateMatchesPreset(job.created_at)
    }

    // For tomorrow and future days, no jobs completed in the future
    if (datePreset === 'tomorrow') {
      return false
    }

    // Completed jobs are included only if created within the selected date window
    return dateMatchesPreset(job.created_at)
  }

  const isDateFilterActive = datePreset !== 'all' || Boolean(customFromDate || customToDate)

  const getOverdueDateRef = (): Date | null => {
    const now = new Date()
    now.setHours(0, 0, 0, 0)
    if (datePreset === 'tomorrow') {
      return null
    }
    if (datePreset === 'today' || datePreset === 'all') {
      return now
    }
    if (datePreset === 'yesterday') {
      const yest = new Date(now)
      yest.setDate(yest.getDate() - 1)
      return yest
    }
    if (datePreset === 'custom' && customFromDate) {
      const from = new Date(`${customFromDate}T00:00:00`)
      if (!isNaN(from.getTime())) return from
    }
    if (datePreset === 'month') {
      return now
    }
    return now
  }
  const overdueRefDate = getOverdueDateRef()

  const getJobStatuses = (job: any) => {
    const history = job.stage_history || {}
    let finalStatus = 'YTS'
    let completionTiming: 'Ahead' | 'On-time' | 'Delay' | null = null

    if (isJobCompleted(job)) {
      completionTiming = getCompletionTiming(getDeliveryTimingDate(job), job.due_date)
      finalStatus = completionTiming ? `Delivered (${completionTiming})` : 'Delivered'
    } else if (job.status === 'Hold') {
      finalStatus = 'Hold'
    } else if (job.status === 'Suspended') {
      finalStatus = 'Suspended'
    } else if (isJobRevised(job)) {
      // Reopened / Revised jobs are in Revise cycle and must NOT be marked Overdue
      finalStatus = 'Revise'
    } else {
      if (overdueRefDate && isOverdue(job.due_date, overdueRefDate)) {
        finalStatus = 'Overdue'
      } else if (job.current_stage === 'Add job') {
        finalStatus = 'YTS'
      } else if (job.current_stage === 'Job Analysis' || job.current_stage === 'Production' || job.current_stage === 'QC' || job.current_stage === 'Ready to Dispatch') {
        finalStatus = 'In-progress'
      }
    }

    const prodData = history['Production'] || {}
    let prodStatus = 'YTS'
    if (prodData.start_time) prodStatus = prodData.end_time ? 'Completed' : 'In-progress'

    const qcData = history['QC'] || {}
    let qcStatus = 'YTS'
    if (qcData.start_time) qcStatus = qcData.end_time ? 'Completed' : 'In-progress'

    return { finalStatus, prodStatus, qcStatus, prodData, qcData, completionTiming }
  }

  // Base jobs filtered by Search and Date Filter
  const baseJobs = report.filter(job => {
    const textMatch = !search.trim() ||
      job.pdf_filename.toLowerCase().includes(search.toLowerCase().trim()) ||
      (job.client_name && job.client_name.toLowerCase().includes(search.toLowerCase().trim()))

    if (activeTab === 'chart') {
      const ym = (job.created_at || '').slice(0, 7)
      if (!ym) return false
      if (!inflowMonth) {
        return textMatch
      }
      return textMatch && ym === inflowMonth
    }
    return textMatch && matchesDateFilter(job)
  })

  // Quick Card Filtering
  const filteredReport = baseJobs.filter(job => {
    if (cardFilter === 'all' || cardFilter === 'total_all') return true

    const completed = isJobCompleted(job)
    const { finalStatus } = getJobStatuses(job)

    if (cardFilter === 'total_intake') {
      return isDateInPreset(job.created_at, datePreset === 'all' ? 'today' : datePreset)
    }
    if (cardFilter === 'total_backlog') {
      return !isDateInPreset(job.created_at, datePreset === 'all' ? 'today' : datePreset)
    }
    if (cardFilter === 'yts') {
      return !completed && job.status !== 'Hold' && !isJobRevised(job) && job.current_stage === 'Add job'
    }
    if (cardFilter === 'in_progress') {
      return !completed && job.status !== 'Hold' && job.status !== 'Suspended' && !isJobRevised(job) && (job.current_stage === 'Job Analysis' || job.current_stage === 'Production' || job.current_stage === 'QC' || job.current_stage === 'Ready to Dispatch')
    }
    if (cardFilter === 'in_progress_wip') {
      return !completed && job.status !== 'Hold' && job.status !== 'Suspended' && !isJobRevised(job) && (job.current_stage === 'Job Analysis' || job.current_stage === 'Production' || job.current_stage === 'QC' || job.current_stage === 'Ready to Dispatch') && !(overdueRefDate && isOverdue(job.due_date, overdueRefDate))
    }
    if (cardFilter === 'hold') {
      return !completed && job.status === 'Hold'
    }
    if (cardFilter === 'suspended') {
      return !completed && job.status === 'Suspended'
    }
    if (cardFilter === 'reopen') {
      return !completed && (Boolean(job.revision) || (job.reopen_history && job.reopen_history.length > 0))
    }
    if (cardFilter === 'overdue') {
      return !completed && job.status !== 'Hold' && job.status !== 'Suspended' && !isJobRevised(job) && Boolean(overdueRefDate && isOverdue(job.due_date, overdueRefDate))
    }
    if (cardFilter === 'completed') {
      return completed
    }
    if (cardFilter === 'completed_ahead') {
      return completed && (finalStatus === 'Ahead' || finalStatus === 'Delivered (Ahead)')
    }
    if (cardFilter === 'completed_ontime') {
      return completed && (finalStatus === 'On-time' || finalStatus === 'Delivered (On-time)')
    }
    if (cardFilter === 'completed_delay') {
      return completed && (finalStatus === 'Delay' || finalStatus === 'Delivered (Delay)')
    }
    return true
  })

  // Metrics counts computed dynamically from baseJobs
  const totalJobs = baseJobs.length
  const totalIntakeJobs = baseJobs.filter(j => isDateInPreset(j.created_at, datePreset === 'all' ? 'today' : datePreset)).length
  const totalBacklogJobs = baseJobs.filter(j => !isDateInPreset(j.created_at, datePreset === 'all' ? 'today' : datePreset)).length

  // YTS: Add job stage only (excludes Hold and Revise)
  const ytsJobs = baseJobs.filter(j => !isJobCompleted(j) && j.status !== 'Hold' && j.status !== 'Suspended' && !isJobRevised(j) && j.current_stage === 'Add job').length

  // In-Progress (Production): Job Analysis, Production, QC, Ready to Dispatch (excludes Add job, Hold and Revise)
  const inProgressJobs = baseJobs.filter(j => !isJobCompleted(j) && j.status !== 'Hold' && j.status !== 'Suspended' && !isJobRevised(j) && (j.current_stage === 'Job Analysis' || j.current_stage === 'Production' || j.current_stage === 'QC' || j.current_stage === 'Ready to Dispatch')).length
  const productionOverdueJobs = baseJobs.filter(j => !isJobCompleted(j) && j.status !== 'Hold' && j.status !== 'Suspended' && !isJobRevised(j) && (j.current_stage === 'Job Analysis' || j.current_stage === 'Production' || j.current_stage === 'QC' || j.current_stage === 'Ready to Dispatch') && Boolean(overdueRefDate && isOverdue(j.due_date, overdueRefDate))).length
  const productionWipJobs = inProgressJobs - productionOverdueJobs
  const suspendedJobs = baseJobs.filter(j => !isJobCompleted(j) && j.status === 'Suspended').length

  // Hold: Active jobs on Hold (Customer Query)
  const holdJobs = baseJobs.filter(j => !isJobCompleted(j) && j.status === 'Hold').length

  // Reopen / Revise: Active jobs with revision or reopen history
  const reopenJobs = baseJobs.filter(j => !isJobCompleted(j) && (Boolean(j.revision) || (j.reopen_history && j.reopen_history.length > 0))).length

  // Overdue (excludes revised, hold, and suspended jobs)
  const overdueJobs = baseJobs.filter(j => !isJobCompleted(j) && j.status !== 'Hold' && j.status !== 'Suspended' && !isJobRevised(j) && Boolean(overdueRefDate && isOverdue(j.due_date, overdueRefDate))).length

  // Completed metrics
  const completedJobs = baseJobs.filter(isJobCompleted).length
  const completedAhead = baseJobs.filter(j => isJobCompleted(j) && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'Ahead').length
  const completedOnTime = baseJobs.filter(j => isJobCompleted(j) && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'On-time').length
  const completedDelay = baseJobs.filter(j => isJobCompleted(j) && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'Delay').length
  const completionPercentage = totalJobs > 0 ? Math.round((completedJobs / totalJobs) * 100) : 0


  const chartDataMap = new Map<string, { date: string, inflow: number, due: number, completed: number, delay: number }>()

  const getDateKey = (dateStr: string | null) => {
    if (!dateStr) return null
    const hasTz = dateStr.endsWith('Z') || dateStr.includes('+') || !!dateStr.match(/-\d{2}:\d{2}$/)
    const validStr = hasTz ? dateStr : `${dateStr}Z`
    const d = new Date(validStr)
    if (isNaN(d.getTime())) return null
    return d.toISOString().split('T')[0]
  }

  filteredReport.forEach(job => {
    const createdDate = getDateKey(job.created_at)
    const dueDate = getDateKey(job.due_date)
    const completedDate = (job.status === 'Completed' || job.current_stage === 'Archive') ? getDateKey(getCompletedDate(job)) : null

    if (createdDate) {
      if (!chartDataMap.has(createdDate)) chartDataMap.set(createdDate, { date: createdDate, inflow: 0, due: 0, completed: 0, delay: 0, hold: 0 })
      chartDataMap.get(createdDate)!.inflow += 1
    }

    if (dueDate) {
      if (!chartDataMap.has(dueDate)) chartDataMap.set(dueDate, { date: dueDate, inflow: 0, due: 0, completed: 0, delay: 0, hold: 0 })
      if (job.status !== 'Suspended') {
        chartDataMap.get(dueDate)!.due += 1
      }
      if (job.status === 'Hold') {
        chartDataMap.get(dueDate)!.hold += 1
      }

      let delayed = false
      if (job.status !== 'Completed' && job.current_stage !== 'Archive' && job.status !== 'Suspended' && job.status !== 'Hold') {
        if (new Date(job.due_date) < new Date()) delayed = true
      } else if (job.status === 'Completed' || job.current_stage === 'Archive') {
        const comp = getCompletedDate(job)
        if (comp && getDateKey(comp)! > getDateKey(job.due_date)!) delayed = true
      }
      if (delayed) {
        chartDataMap.get(dueDate)!.delay += 1
      }
    }

    if (completedDate) {
      if (!chartDataMap.has(completedDate)) chartDataMap.set(completedDate, { date: completedDate, inflow: 0, due: 0, completed: 0, delay: 0, hold: 0 })
      chartDataMap.get(completedDate)!.completed += 1
    }
  })

  const chartData = Array.from(chartDataMap.values()).sort((a, b) => a.date.localeCompare(b.date))

  const [chartPage, setChartPage] = useState<0 | 1 | 2>(0)

  const aggregateChartData = (granularity: 'daily' | 'weekly' | 'monthly', selectedMonth: string) => {
    const byDate = new Map(chartData.map((r) => [r.date, r]))
    const [yStr, mStr] = (selectedMonth || currentMonthStr).split('-')
    const year = Number(yStr)
    const monthIdx = Number(mStr) - 1
    const daysInMonth = new Date(year, monthIdx + 1, 0).getDate()

    if (granularity === 'daily') {
      const today = new Date()
      const isCurrentMonth = year === today.getFullYear() && monthIdx === today.getMonth()
      const ymPrefix = `${yStr}-${mStr}-`
      let maxDataDay = 0
      for (const r of chartData) {
        if (r.date.startsWith(ymPrefix) && (r.due > 0 || r.inflow > 0 || r.completed > 0 || r.delay > 0)) {
          const dNum = Number(r.date.slice(8, 10))
          if (dNum > maxDataDay) maxDataDay = dNum
        }
      }
      const maxDay = isCurrentMonth ? Math.min(daysInMonth, Math.max(today.getDate(), maxDataDay)) : daysInMonth
      const days: { date: string, inflow: number, due: number, completed: number, delay: number, hold: number }[] = []
      for (let day = 1; day <= maxDay; day++) {
        const key = `${yStr}-${mStr}-${String(day).padStart(2, '0')}`
        days.push(byDate.get(key) || { date: key, inflow: 0, due: 0, completed: 0, delay: 0, hold: 0 })
      }
      return days
    }
    if (granularity === 'weekly') {
      const getIsoWeek = (d: Date) => {
        const tmp = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()))
        const dayNum = tmp.getUTCDay() || 7
        tmp.setUTCDate(tmp.getUTCDate() + 4 - dayNum)
        const yearStart = new Date(Date.UTC(tmp.getUTCFullYear(), 0, 1))
        return Math.ceil((((tmp.getTime() - yearStart.getTime()) / 86400000) + 1) / 7)
      }
      const maxDay = daysInMonth
      const weeks = new Map<number, { date: string, inflow: number, due: number, completed: number, delay: number }>()
      for (let day = 1; day <= maxDay; day++) {
        const wkNum = getIsoWeek(new Date(year, monthIdx, day))
        if (!weeks.has(wkNum)) weeks.set(wkNum, { date: `Wk ${wkNum}`, inflow: 0, due: 0, completed: 0, delay: 0 })
        const dateKey = `${yStr}-${mStr}-${String(day).padStart(2, '0')}`
        const row = byDate.get(dateKey)
        if (row) {
          const acc = weeks.get(wkNum)!
          acc.inflow += row.inflow
          acc.due += row.due
          acc.completed += row.completed
          acc.delay += row.delay
        }
      }
      return Array.from(weeks.values())
    }
    const grouped = new Map<string, { date: string, inflow: number, due: number, completed: number, delay: number, hold: number }>()
    for (const row of chartData) {
      const key = row.date.slice(0, 7)
      if (!grouped.has(key)) grouped.set(key, { date: key, inflow: 0, due: 0, completed: 0, delay: 0, hold: 0 })
      const acc = grouped.get(key)!
      acc.inflow += row.inflow
      acc.due += row.due
      acc.completed += row.completed
      acc.delay += row.delay
      acc.hold += row.hold
    }
    const months: { date: string, inflow: number, due: number, completed: number, delay: number, hold: number }[] = []
    for (let i = 5; i >= 0; i--) {
      const d = new Date(year, monthIdx - i, 1)
      const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
      months.push(grouped.get(key) || { date: key, inflow: 0, due: 0, completed: 0, delay: 0, hold: 0 })
    }
    return months
  }

  const formatChartDateLabel = (raw: string, granularity: 'daily' | 'weekly' | 'monthly') => {
    if (granularity === 'monthly') {
      const [y, m] = raw.split('-')
      const d = new Date(Number(y), Number(m) - 1, 1)
      return Number.isNaN(d.getTime()) ? raw : d.toLocaleDateString('en-GB', { month: 'short', year: 'numeric' })
    }
    if (granularity === 'weekly') {
      return raw
    }
    const d = new Date(`${raw}T00:00:00`)
    return Number.isNaN(d.getTime()) ? raw : d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
  }

  const inflowChartData = aggregateChartData(inflowGranularity, inflowMonth)
  const deliveriesChartData = aggregateChartData(deliveriesGranularity, deliveriesMonth)

  // Status Distribution for Donut Chart (Easy Customer Understanding)
  const statusPieData = [
    { name: 'Delivered', value: completedJobs, color: '#10b981' },
    { name: 'Revise', value: reopenJobs, color: '#C2410C' },
    { name: 'Hold (Query)', value: holdJobs, color: '#89c0e4ff' },
    { name: 'WIP', value: Math.max(0, inProgressJobs - overdueJobs), color: '#a855f7' },
    { name: 'Overdue', value: overdueJobs, color: '#ef4444' },
    { name: 'Suspended', value: suspendedJobs, color: '#64748b' },
  ].filter(d => d.value > 0)

  // Delivery Timeliness (Ahead, On-time, Delay)
  const deliveryTimingData = [
    { name: 'Delivered (Ahead)', count: completedAhead, fill: '#10b981' },
    { name: 'Delivered (On-time)', count: completedOnTime, fill: '#3b82f6' },
    { name: 'Delivered (Delay)', count: completedDelay, fill: '#ef4444' },
  ]

  const uniqueTypes = Array.from(
    new Set(report.map(j => (j.pdf_type || '').trim()).filter(Boolean))
  ).sort()

  const uniqueLanguages = Array.from(
    new Set(report.map(j => (j.pdf_language || '').trim()).filter(Boolean))
  ).sort()

  const tableJobs = filteredReport.filter(job => {
    const { finalStatus, prodStatus, qcStatus, prodData, qcData } = getJobStatuses(job)

    // 1. Job
    if (colFilters.job.trim()) {
      const q = colFilters.job.trim().toLowerCase()
      const match = (job.pdf_filename && job.pdf_filename.toLowerCase().includes(q)) ||
        (job.client_name && job.client_name.toLowerCase().includes(q)) ||
        (job.epub_filename && job.epub_filename.toLowerCase().includes(q))
      if (!match) return false
    }

    // 2. Pages
    if (colFilters.pages.trim()) {
      const q = colFilters.pages.trim()
      const pages = job.pdf_page_count ?? 0
      if (q.startsWith('>=')) {
        const n = parseInt(q.slice(2), 10)
        if (isNaN(n) || pages < n) return false
      } else if (q.startsWith('>')) {
        const n = parseInt(q.slice(1), 10)
        if (isNaN(n) || pages <= n) return false
      } else if (q.startsWith('<=')) {
        const n = parseInt(q.slice(2), 10)
        if (isNaN(n) || pages > n) return false
      } else if (q.startsWith('<')) {
        const n = parseInt(q.slice(1), 10)
        if (isNaN(n) || pages >= n) return false
      } else {
        if (!String(job.pdf_page_count ?? '').includes(q)) return false
      }
    }

    // 3. Type
    if (colFilters.type !== 'all') {
      if ((job.pdf_type || '').toLowerCase() !== colFilters.type.toLowerCase()) return false
    }

    // 4. Language
    if (colFilters.language !== 'all') {
      if ((job.pdf_language || '').toLowerCase() !== colFilters.language.toLowerCase()) return false
    }

    // 5. Created At
    if (colFilters.created) {
      if (getDateKey(job.created_at) !== colFilters.created) return false
    }

    // 6. Due Date
    if (colFilters.dueDate) {
      if (getDateKey(job.due_date) !== colFilters.dueDate) return false
    }
    if (colFilters.delivered) {
      const delivDate = isJobCompleted(job) ? getCompletedDate(job) : null
      if (!delivDate || getDateKey(delivDate) !== colFilters.delivered) return false
    }

    // 7. Production Status
    if (colFilters.prodStatus !== 'all') {
      if (prodStatus !== colFilters.prodStatus) return false
    }

    // 8. Production Timing
    if (colFilters.prodTiming.trim()) {
      const q = colFilters.prodTiming.trim().toLowerCase()
      const s = prodData.start_time ? formatDateTime(prodData.start_time).toLowerCase() : ''
      const e = prodData.end_time ? formatDateTime(prodData.end_time).toLowerCase() : ''
      if (!s.includes(q) && !e.includes(q)) return false
    }

    // 9. QC Status
    if (colFilters.qcStatus !== 'all') {
      if (qcStatus !== colFilters.qcStatus) return false
    }

    // 10. QC Timing
    if (colFilters.qcTiming.trim()) {
      const q = colFilters.qcTiming.trim().toLowerCase()
      const s = qcData.start_time ? formatDateTime(qcData.start_time).toLowerCase() : ''
      const e = qcData.end_time ? formatDateTime(qcData.end_time).toLowerCase() : ''
      if (!s.includes(q) && !e.includes(q)) return false
    }

    // 11. Final Status
    if (colFilters.finalStatus !== 'all') {
      if (colFilters.finalStatus === 'Completed' || colFilters.finalStatus === 'Delivered') {
        if (!finalStatus.startsWith('Delivered') && !finalStatus.startsWith('Completed')) return false
      } else if (colFilters.finalStatus === 'Ahead') {
        if (finalStatus !== 'Delivered (Ahead)') return false
      } else if (colFilters.finalStatus === 'On-time') {
        if (finalStatus !== 'Delivered (On-time)') return false
      } else if (colFilters.finalStatus === 'Delay') {
        if (finalStatus !== 'Delivered (Delay)') return false
      } else if (finalStatus !== colFilters.finalStatus) {
        return false
      }
    }
    if (colFilters.bodAssignee !== 'all') {
      if (colFilters.bodAssignee === 'unassigned') {
        if (job.bod_assignee) return false
      } else if (job.bod_assignee !== colFilters.bodAssignee) {
        return false
      }
    }
    if (colFilters.reviewStatus !== 'all') {
      if ((job.bod_review_status || '') !== colFilters.reviewStatus) {
        return false
      }
    }

    // 12. Fastrack
    if (colFilters.fastrack !== 'all') {
      const isFast = Boolean(job.is_fastrack)
      if (colFilters.fastrack === 'fastrack' && !isFast) return false
      if (colFilters.fastrack === 'normal' && isFast) return false
    }

    return true
  }).sort((a, b) => {
    if (!sortField) return 0
    const { finalStatus: finalA, prodStatus: prodA, qcStatus: qcA, prodData: pDataA, qcData: qDataA } = getJobStatuses(a)
    const { finalStatus: finalB, prodStatus: prodB, qcStatus: qcB, prodData: pDataB, qcData: qDataB } = getJobStatuses(b)

    let valA: any = ''
    let valB: any = ''

    if (sortField === 'job') {
      valA = (a.pdf_filename || '').toLowerCase()
      valB = (b.pdf_filename || '').toLowerCase()
    } else if (sortField === 'pages') {
      valA = a.pdf_page_count || 0
      valB = b.pdf_page_count || 0
    } else if (sortField === 'type') {
      valA = (a.pdf_type || '').toLowerCase()
      valB = (b.pdf_type || '').toLowerCase()
    } else if (sortField === 'language') {
      valA = (a.pdf_language || '').toLowerCase()
      valB = (b.pdf_language || '').toLowerCase()
    } else if (sortField === 'created') {
      valA = a.created_at ? new Date(a.created_at).getTime() : 0
      valB = b.created_at ? new Date(b.created_at).getTime() : 0
    } else if (sortField === 'dueDate') {
      valA = a.due_date ? new Date(a.due_date).getTime() : 0
      valB = b.due_date ? new Date(b.due_date).getTime() : 0
    } else if (sortField === 'fastrack') {
      valA = a.is_fastrack ? 1 : 0
      valB = b.is_fastrack ? 1 : 0
    } else if (sortField === 'prodStatus') {
      valA = prodA
      valB = prodB
    } else if (sortField === 'prodTiming') {
      valA = pDataA.start_time ? new Date(pDataA.start_time).getTime() : 0
      valB = pDataB.start_time ? new Date(pDataB.start_time).getTime() : 0
    } else if (sortField === 'qcStatus') {
      valA = qcA
      valB = qcB
    } else if (sortField === 'qcTiming') {
      valA = qDataA.start_time ? new Date(qDataA.start_time).getTime() : 0
      valB = qDataB.start_time ? new Date(qDataB.start_time).getTime() : 0
    } else if (sortField === 'finalStatus') {
      valA = finalA
      valB = finalB
    }

    if (valA < valB) return sortDirection === 'asc' ? -1 : 1
    if (valA > valB) return sortDirection === 'asc' ? 1 : -1
    return 0
  })

  const downloadReport = () => {
    const headers = [
      'ISBN',
      'eISBN',
      'Revised',
      'Fastrack',
      'Fastrack Expected Date',
      'PDF Type',
      'PDF Language',
      'PDF Page',
      'Receipt Date',
      'Due Date',
      'Delivered Date',
      'Status'
    ]
    const data = [headers]
    const dataToExport = tableJobs.length > 0 ? tableJobs : filteredReport

    dataToExport.forEach(job => {
      const { finalStatus } = getJobStatuses(job)
      const deliveredDateStr = getCompletedDate(job)

      data.push([
        job.isbn || job.project_name || '-',
        job.eisbn || '-',
        job.revision || (job.reopen_history?.length ? `R${job.reopen_history.length}` : '-'),
        job.is_fastrack ? 'Yes' : 'No',
        job.is_fastrack && job.fastrack_requested_date ? formatDateTime(job.fastrack_requested_date) : '-',
        job.pdf_type || '-',
        job.pdf_language || '-',
        job.pdf_page_count || '-',
        formatDateTime(job.created_at),
        job.due_date ? formatDate(job.due_date) : '-',
        deliveredDateStr ? formatDateTime(deliveredDateStr) : '-',
        finalStatus
      ])
    })

    const wb = XLSX.utils.book_new()
    const ws = XLSX.utils.aoa_to_sheet(data)
    XLSX.utils.book_append_sheet(wb, ws, "Report")

    const now = new Date()
    const todayStr = now.toISOString().split('T')[0]
    let filename = `report_${datePreset}_${todayStr}.xlsx`

    if (datePreset === 'custom') {
      const start = customFromDate || 'beginning'
      const end = customToDate || todayStr
      filename = `report_${start}_to_${end}.xlsx`
    }

    XLSX.writeFile(wb, filename)
  }

  const handleDownloadEpub = async (e: React.MouseEvent, jobId: number, filename: string) => {
    e.stopPropagation()
    try {
      const response = await api.get(`/bod/jobs/${jobId}/download-epub`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', filename)
      document.body.appendChild(link)
      link.click()
      link.parentNode?.removeChild(link)
    } catch (err) {
      console.error('Failed to download EPUB:', err)
      alert('Failed to download EPUB file.')
    }
  }

  return (
    <div className="min-h-screen bg-background/50 p-6">
      <div className="w-full space-y-5">

        {/* Header Section */}
        <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
          <div className="flex items-center gap-3">
            <div className="p-3 bg-primary/10 rounded-xl">
              <BarChart2 className="w-8 h-8 text-primary" />
            </div>
            <div>
              <h1 className="text-3xl font-bold font-serif text-text tracking-tight">
                Books on Demand
              </h1>
              <p className="text-muted text-sm mt-1">Real-time status and historical timeline of all books.</p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* View Switcher: Analytics vs Records */}
            <div className="flex items-center bg-card border border-border rounded-lg p-0.5 shrink-0 shadow-xs">
              {!isCustomerOnly && (
                <button
                  type="button"
                  onClick={() => setActiveTab('chart')}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold transition-all ${activeTab === 'chart'
                    ? 'bg-primary text-white shadow-sm'
                    : 'text-muted hover:text-text hover:bg-muted/40'
                    }`}
                  title="View Production Analytics & Trends"
                >
                  <BarChart2 size={14} className={activeTab === 'chart' ? 'text-white' : 'text-primary'} />
                  <span>Analytics</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => setActiveTab('table')}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-bold transition-all ${activeTab === 'table'
                  ? 'bg-primary text-white shadow-sm'
                  : 'text-muted hover:text-text hover:bg-muted/40'
                  }`}
                title="View Detailed Job Records"
              >
                <Table size={14} className={activeTab === 'table' ? 'text-white' : 'text-primary'} />
                <span>Titles</span>
              </button>
            </div>

            {!isCustomer && (
              <button
                onClick={() => navigate('/bod/internal')}
                className="flex items-center gap-2 px-4 py-2.5 bg-card border border-border hover:bg-muted/30 text-text font-medium rounded-lg transition-colors shadow-sm text-sm"
              >
                <Layers size={16} className="text-primary" /> Productions
              </button>
            )}
            <button onClick={downloadReport} className="flex items-center gap-2 bg-emerald-600 hover:bg-emerald-700 text-white px-4 py-2.5 rounded-lg font-medium text-sm transition-colors shadow-sm">
              <Download size={16} /> Export Report
            </button>
          </div>
        </div>

        {/* Action Bar: Chart Period on Analytics tab, Date Presets on Records tab */}
        {activeTab === 'chart' ? (
          <div className="relative z-30 flex flex-wrap items-center justify-between gap-3 bg-card/60 border border-border/70 px-3 py-2 rounded-xl backdrop-blur-md shadow-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Calendar size={14} className="text-primary" />
              <span className="text-xs font-semibold text-muted">Analytics Period:</span>
              {(() => {
                const now = new Date()
                const [ayStr, amStr] = (inflowMonth || currentMonthStr).split('-')
                const aYear = parseInt(ayStr, 10) || now.getFullYear()
                const aMonthIdx = (parseInt(amStr, 10) || (now.getMonth() + 1)) - 1
                const setAnalyticsYearMonth = (y: number, mIdx: number) => {
                  const val = `${y}-${String(mIdx + 1).padStart(2, '0')}`
                  setInflowMonth(val)
                  setDeliveriesMonth(val)
                  setSelectedYear(y)
                  setSelectedMonth(mIdx)
                  setDatePreset('month')
                }
                return (
                  <div className="relative">
                    <button
                      type="button"
                      onClick={() => setAnalyticsMonthMenuOpen(o => !o)}
                      className="h-7 px-2.5 text-xs font-semibold rounded-lg border border-border/80 bg-background/80 text-text hover:bg-accent/50 transition-colors flex items-center gap-1.5 cursor-pointer"
                    >
                      <span>{MONTH_NAMES[aMonthIdx]} {aYear}</span>
                      <ChevronDown size={12} className={`transition-transform duration-150 ${analyticsMonthMenuOpen ? 'rotate-180' : ''}`} />
                    </button>
                    {analyticsMonthMenuOpen && (
                      <div className="absolute left-0 top-full mt-1.5 z-50 w-56 rounded-xl border border-border bg-white shadow-xl p-3">
                        <div className="flex items-center justify-between gap-1.5 mb-2.5">
                          <div className="flex items-center gap-0.5 rounded-lg border border-border px-1 py-0.5">
                            <button
                              type="button"
                              onClick={() => setAnalyticsYearMonth(aYear - 1, aMonthIdx)}
                              className="p-1 rounded-md text-muted hover:text-text hover:bg-accent/60 transition-colors cursor-pointer"
                              title="Previous year"
                            >
                              <ChevronLeft size={12} />
                            </button>
                            <span className="w-11 text-center text-[11px] font-bold text-text">{aYear}</span>
                            <button
                              type="button"
                              onClick={() => setAnalyticsYearMonth(aYear + 1, aMonthIdx)}
                              className="p-1 rounded-md text-muted hover:text-text hover:bg-accent/60 transition-colors cursor-pointer"
                              title="Next year"
                            >
                              <ChevronRight size={12} />
                            </button>
                          </div>
                          <button
                            type="button"
                            onClick={() => {
                              const n = new Date()
                              setAnalyticsYearMonth(n.getFullYear(), n.getMonth())
                              setAnalyticsMonthMenuOpen(false)
                            }}
                            className="px-2 py-1 rounded-md text-[10px] font-semibold text-primary bg-primary/10 hover:bg-primary/20 transition-colors cursor-pointer"
                          >
                            This Month
                          </button>
                        </div>
                        <div className="grid grid-cols-3 gap-1">
                          {MONTH_NAMES.map((mName, idx) => {
                            const isSelected = aMonthIdx === idx
                            const isCurrent = idx === now.getMonth() && aYear === now.getFullYear()
                            return (
                              <button
                                key={mName}
                                type="button"
                                onClick={() => {
                                  setAnalyticsYearMonth(aYear, idx)
                                  setAnalyticsMonthMenuOpen(false)
                                }}
                                className={`px-2 py-1.5 rounded-lg text-[11px] font-semibold transition-all cursor-pointer ${isSelected
                                  ? 'bg-primary text-white shadow-xs'
                                  : isCurrent
                                    ? 'bg-primary/10 text-primary hover:bg-primary/20'
                                    : 'text-text hover:bg-accent/70'
                                  }`}
                              >
                                {mName}
                              </button>
                            )
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )
              })()}
              <div className="inline-flex rounded-lg border border-border bg-background p-0.5 text-[11px] font-semibold">
                <button
                  type="button"
                  onClick={() => {
                    if (!inflowMonth) {
                      setInflowMonth(currentMonthStr)
                      setDeliveriesMonth(currentMonthStr)
                      setDatePreset('month')
                    } else {
                      setInflowMonth('')
                      setDeliveriesMonth('')
                      setInflowGranularity('monthly')
                      setDeliveriesGranularity('monthly')
                      setDatePreset('all')
                    }
                  }}
                  className={`px-2.5 py-0.5 rounded-md transition-colors cursor-pointer ${!inflowMonth ? 'bg-primary text-white' : 'text-muted hover:text-text'}`}
                >
                  All
                </button>
                {(['daily', 'weekly', 'monthly'] as const).map((g) => {
                  const isDisabled = !inflowMonth && (g === 'daily' || g === 'weekly')
                  return (
                    <button
                      key={g}
                      type="button"
                      disabled={isDisabled}
                      onClick={() => {
                        if (!inflowMonth) {
                          setInflowMonth(currentMonthStr)
                          setDeliveriesMonth(currentMonthStr)
                          setDatePreset('month')
                        }
                        setInflowGranularity(g)
                        setDeliveriesGranularity(g)
                      }}
                      className={`px-2.5 py-0.5 rounded-md capitalize transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${inflowMonth && inflowGranularity === g ? 'bg-primary text-white' : 'text-muted hover:text-text'
                        }`}
                    >
                      {g}
                    </button>
                  )
                })}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/25">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-700">Completion</span>
                <span className="font-bold text-emerald-600">{completionPercentage}%</span>
                <span className="text-[10px] text-emerald-700/70">({completedJobs}/{totalJobs})</span>
              </div>
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-blue-500/10 border border-blue-500/25">
                <span className="w-1.5 h-1.5 rounded-full bg-blue-500" />
                <span className="text-[10px] font-bold uppercase tracking-wider text-blue-700">On-Time/Ahead</span>
                <span className="font-bold text-blue-600">
                  {completedJobs > 0 ? Math.round(((completedAhead + completedOnTime) / completedJobs) * 100) : 0}%
                </span>
                <span className="text-[10px] text-blue-700/70">({completedAhead + completedOnTime}/{completedJobs || 0})</span>
              </div>
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-purple-500/10 border border-purple-500/25">
                <span className="w-1.5 h-1.5 rounded-full bg-purple-500" />
                <span className="text-[10px] font-bold uppercase tracking-wider text-purple-700">Production</span>
                <span className="font-bold text-purple-600">{inProgressJobs}</span>
              </div>
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-sky-500/10 border border-sky-500/25">
                <span className="w-1.5 h-1.5 rounded-full bg-sky-500" />
                <span className="text-[10px] font-bold uppercase tracking-wider text-sky-800">Hold</span>
                <span className="font-bold text-sky-900">{holdJobs}</span>
              </div>
            </div>
          </div>
        ) : (
          <div className="relative z-30 flex flex-col lg:flex-row items-stretch lg:items-center justify-start gap-3 bg-card/60 border border-border/70 p-3 rounded-xl backdrop-blur-md shadow-xs">
            {/* Date Presets Toolbar */}
            <div className="flex items-center gap-2 flex-wrap">
              <div className="flex items-center gap-1 bg-background/80 border border-border/80 rounded-lg p-1">
                <div className="flex items-center gap-1 px-1.5 text-muted">
                  <Calendar size={13} className="text-primary" />
                  <span className="text-[10px] font-bold uppercase tracking-wider text-primary hidden sm:inline">Date:</span>
                </div>
                {[
                  { id: 'all', label: 'All' },
                  { id: 'yesterday', label: 'Yesterday' },
                  { id: 'today', label: 'Today' },
                  { id: 'tomorrow', label: 'Tomorrow' },
                ].map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => { setDatePreset(p.id as any); setMonthMenuOpen(false) }}
                    className={`px-2 py-0.5 rounded text-[10px] font-semibold transition-all border ${datePreset === p.id
                      ? 'bg-primary text-white border-primary shadow-xs'
                      : 'bg-transparent border-transparent text-muted hover:text-text hover:bg-accent/50'
                      }`}
                  >
                    {p.label}
                  </button>
                ))}

                <div className="relative" ref={monthMenuRef}>
                  {(() => {
                    const now = new Date()
                    const activeEndDay = getMonthEndDay(selectedMonth, selectedYear, now)
                    const isMonthActive = datePreset === 'month'
                    return (
                      <>
                        <button
                          type="button"
                          onClick={() => setMonthMenuOpen((o) => !o)}
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold transition-all border cursor-pointer ${isMonthActive
                            ? 'bg-primary text-white border-primary shadow-xs'
                            : 'bg-transparent border-transparent text-muted hover:text-text hover:bg-accent/50'
                            }`}
                          title="Filter by month & year (current month counts from day 1 up to today)"
                        >
                          <span>
                            {isMonthActive
                              ? `${MONTH_NAMES[selectedMonth]} ${selectedYear} (1–${activeEndDay})`
                              : 'Month'}
                          </span>
                          <ChevronDown
                            size={10}
                            className={`transition-transform duration-150 ${monthMenuOpen ? 'rotate-180' : ''}`}
                          />
                        </button>

                        {monthMenuOpen && (
                          <div className="absolute left-0 top-[calc(100%+6px)] w-[238px] bg-card border border-border/90 rounded-xl shadow-[0_12px_36px_-8px_rgba(0,0,0,0.22)] p-2 z-50 backdrop-blur-xl ring-1 ring-black/5">
                            <div className="flex items-center justify-between gap-1 px-0.5 pb-1.5 mb-1.5 border-b border-border/60">
                              <div className="inline-flex items-center bg-background/80 border border-border/70 rounded-lg px-0.5 py-0.5">
                                <button
                                  type="button"
                                  onClick={() => updateYear(selectedYear - 1)}
                                  className="p-1 rounded-md text-muted hover:text-text hover:bg-accent/60 transition-colors cursor-pointer"
                                  title="Previous year"
                                >
                                  <ChevronLeft size={12} />
                                </button>
                                <input
                                  type="text"
                                  inputMode="numeric"
                                  maxLength={4}
                                  value={yearInput}
                                  onChange={(e) => {
                                    const digits = e.target.value.replace(/\D/g, '').slice(0, 4)
                                    setYearInput(digits)
                                    if (digits.length === 4) {
                                      const parsed = Number(digits)
                                      if (parsed >= 2000 && parsed <= 2100) {
                                        setSelectedYear(parsed)
                                      }
                                    }
                                  }}
                                  onBlur={() => {
                                    const parsed = Number(yearInput)
                                    if (yearInput.length === 4 && parsed >= 2000 && parsed <= 2100) {
                                      setSelectedYear(parsed)
                                    } else {
                                      setYearInput(String(selectedYear))
                                    }
                                  }}
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                      const parsed = Number(yearInput)
                                      if (yearInput.length === 4 && parsed >= 2000 && parsed <= 2100) {
                                        setSelectedYear(parsed)
                                      } else {
                                        setYearInput(String(selectedYear))
                                      }
                                      e.currentTarget.blur()
                                    } else if (e.key === 'ArrowUp') {
                                      e.preventDefault()
                                      updateYear(selectedYear + 1)
                                    } else if (e.key === 'ArrowDown') {
                                      e.preventDefault()
                                      updateYear(selectedYear - 1)
                                    }
                                  }}
                                  aria-label="Year"
                                  className="w-11 text-center text-[11px] font-bold text-text bg-transparent focus:outline-none focus:bg-accent/50 rounded px-0.5"
                                />
                                <button
                                  type="button"
                                  onClick={() => updateYear(selectedYear + 1)}
                                  className="p-1 rounded-md text-muted hover:text-text hover:bg-accent/60 transition-colors cursor-pointer"
                                  title="Next year"
                                >
                                  <ChevronRight size={12} />
                                </button>
                              </div>
                              <button
                                type="button"
                                onClick={() => {
                                  const n = new Date()
                                  updateYear(n.getFullYear())
                                  setSelectedMonth(n.getMonth())
                                  setDatePreset('month')
                                  setMonthMenuOpen(false)
                                }}
                                className="px-2 py-1 rounded-md text-[10px] font-semibold text-primary bg-primary/10 hover:bg-primary/20 transition-colors cursor-pointer"
                              >
                                This Month
                              </button>
                            </div>

                            <div className="grid grid-cols-3 gap-1">
                              {MONTH_NAMES.map((mName, idx) => {
                                const isSelected = isMonthActive && selectedMonth === idx
                                const isCurrent = idx === now.getMonth() && selectedYear === now.getFullYear()
                                return (
                                  <button
                                    key={mName}
                                    type="button"
                                    onClick={() => {
                                      setSelectedMonth(idx)
                                      setDatePreset('month')
                                      setMonthMenuOpen(false)
                                    }}
                                    className={`px-2 py-1.5 rounded-lg text-[11px] font-semibold transition-all cursor-pointer ${isSelected
                                      ? 'bg-primary text-white shadow-xs'
                                      : isCurrent
                                        ? 'bg-primary/10 text-primary hover:bg-primary/20'
                                        : 'text-text hover:bg-accent/70'
                                      }`}
                                  >
                                    {mName}
                                  </button>
                                )
                              })}
                            </div>
                          </div>
                        )}
                      </>
                    )
                  })()}
                </div>

                <button
                  type="button"
                  onClick={() => { setDatePreset('custom'); setMonthMenuOpen(false) }}
                  className={`px-2 py-0.5 rounded text-[10px] font-semibold transition-all border ${datePreset === 'custom'
                    ? 'bg-primary text-white border-primary shadow-xs'
                    : 'bg-transparent border-transparent text-muted hover:text-text hover:bg-accent/50'
                    }`}
                >
                  Custom
                </button>
              </div>

              {datePreset === 'custom' && (
                <div className="flex items-center gap-1.5 bg-background/80 border border-border/80 rounded-lg px-2 py-1 text-[10px]">
                  <span className="text-[9px] text-muted uppercase font-bold">From</span>
                  <input
                    type="date"
                    value={customFromDate}
                    onChange={(e) => setCustomFromDate(e.target.value)}
                    className="bg-transparent border-0 text-[10px] text-text p-0 focus:outline-none focus:ring-0 cursor-pointer"
                  />
                  <span className="text-[9px] text-muted uppercase font-bold ml-1">To</span>
                  <input
                    type="date"
                    value={customToDate}
                    onChange={(e) => setCustomToDate(e.target.value)}
                    className="bg-transparent border-0 text-[10px] text-text p-0 focus:outline-none focus:ring-0 cursor-pointer"
                  />
                </div>
              )}

              {isDateFilterActive && (
                <button
                  type="button"
                  onClick={() => {
                    setDatePreset('all')
                    setCustomFromDate('')
                    setCustomToDate('')
                  }}
                  className="text-[10px] text-muted hover:text-red-500 font-semibold px-2 py-1 rounded hover:bg-red-500/10 transition-colors border border-border/60"
                  title="Reset to All"
                >
                  Reset
                </button>
              )}
            </div>
          </div>
        )}

        {/* Metrics Row: Total Books, YTS, Production, Completed, Overdue, Hold, Revise */}
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 xl:grid-cols-[3.5fr_6.5fr_5fr_3.5fr_3.5fr_3.5fr_3.5fr] gap-2.5">
          {/* 1. Total Books */}
          <div
            onClick={() => setCardFilter(cardFilter === 'total_all' ? 'all' : 'total_all')}
            className={`bg-card border rounded-xl px-3 py-2 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[72px] ${cardFilter === 'total_all' ? 'border-primary/60 ring-2 ring-primary/20' : 'border-border/80 hover:border-primary/40'}`}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                <div className="p-1 bg-primary/10 text-primary rounded-md">
                  <Layers size={13} />
                </div>
                <span className="text-[10px] text-primary font-bold uppercase tracking-wider">Total Books</span>
              </div>
              <span className="px-1.5 py-0.5 rounded text-[8px] font-semibold bg-primary/10 text-primary">Total</span>
            </div>
            <div className="flex items-baseline justify-between mt-2">
              <span className="text-xl font-bold text-primary leading-none">{totalJobs}</span>
              <span className="text-[9px] font-bold text-primary truncate">
                {baseJobs.reduce((sum, j) => sum + (Number(j.pdf_page_count) || 0), 0).toLocaleString()} pp
              </span>
            </div>
          </div>

          {/* 2. Delivered: 3 split (Ahead, On-time, Delay) */}
          <div
            className={`bg-card border rounded-xl px-3 py-2 flex flex-col justify-between transition-all duration-200 shadow-xs hover:shadow-sm min-h-[72px] ${(cardFilter === 'completed' || cardFilter.startsWith('completed_')) ? 'border-emerald-500/60 ring-2 ring-emerald-500/20' : 'border-border/80 hover:border-emerald-500/30'}`}
          >
            <div className="flex items-center justify-between pb-1 border-b border-border/50">
              <div
                onClick={() => setCardFilter(cardFilter === 'completed' ? 'all' : 'completed')}
                className="flex items-center gap-1.5 cursor-pointer select-none group/title"
                title="Show all Delivered jobs"
              >
                <div className="p-1 bg-emerald-500/10 text-emerald-600 rounded-md">
                  <CheckCircle2 size={13} />
                </div>
                <span className="text-[10px] font-bold text-emerald-600 uppercase tracking-wider group-hover/title:underline">Delivered</span>
              </div>
              <button
                type="button"
                onClick={() => setCardFilter(cardFilter === 'completed' ? 'all' : 'completed')}
                className={`px-1.5 py-0.5 rounded text-[9px] font-bold transition-colors ${cardFilter === 'completed' ? 'bg-emerald-600 text-white' : 'bg-emerald-500/10 text-emerald-600 hover:bg-emerald-500/20'}`}
              >
                Total {completedJobs} ({completionPercentage}%)
              </button>
            </div>

            <div className="grid grid-cols-3 gap-1 pt-1.5">
              <button
                type="button"
                onClick={() => setCardFilter(cardFilter === 'completed_ahead' ? 'all' : 'completed_ahead')}
                className={`px-1 py-1 rounded text-left transition-all border ${cardFilter === 'completed_ahead' ? 'bg-emerald-500/10 border-emerald-500/40 ring-1 ring-emerald-500/30' : 'bg-background/60 border-border/60 hover:border-emerald-500/30 hover:bg-accent/40'}`}
                title="Delivered ahead of schedule"
              >
                <div className="flex items-center justify-between gap-0.5">
                  <span className="text-[7.5px] font-bold uppercase tracking-wider text-emerald-600 flex items-center gap-0.5 truncate">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0"></span>
                    Ahead
                  </span>
                  <span className="text-[11px] font-bold text-text shrink-0">{completedAhead}</span>
                </div>
              </button>

              <button
                type="button"
                onClick={() => setCardFilter(cardFilter === 'completed_ontime' ? 'all' : 'completed_ontime')}
                className={`px-1 py-1 rounded text-left transition-all border ${cardFilter === 'completed_ontime' ? 'bg-blue-500/10 border-blue-500/40 ring-1 ring-blue-500/30' : 'bg-background/60 border-border/60 hover:border-blue-500/30 hover:bg-accent/40'}`}
                title="Delivered on time"
              >
                <div className="flex items-center justify-between gap-0.5">
                  <span className="text-[7.5px] font-bold uppercase tracking-wider text-blue-600 flex items-center gap-0.5 truncate">
                    <span className="w-1.5 h-1.5 rounded-full bg-blue-500 shrink-0"></span>
                    On-time
                  </span>
                  <span className="text-[11px] font-bold text-text shrink-0">{completedOnTime}</span>
                </div>
              </button>

              <button
                type="button"
                onClick={() => setCardFilter(cardFilter === 'completed_delay' ? 'all' : 'completed_delay')}
                className={`px-1 py-1 rounded text-left transition-all border ${cardFilter === 'completed_delay' ? 'bg-rose-500/10 border-rose-500/40 ring-1 ring-rose-500/30' : 'bg-background/60 border-border/60 hover:border-rose-500/30 hover:bg-accent/40'}`}
                title="Delivered with delay"
              >
                <div className="flex items-center justify-between gap-0.5">
                  <span className="text-[7.5px] font-bold uppercase tracking-wider text-rose-600 flex items-center gap-0.5 truncate">
                    <span className="w-1.5 h-1.5 rounded-full bg-rose-500 shrink-0"></span>
                    Delay
                  </span>
                  <span className="text-[11px] font-bold text-text shrink-0">{completedDelay}</span>
                </div>
              </button>
            </div>
            <div className="grid grid-cols-2 gap-1 pt-1">
              <button
                type="button"
                onClick={() => {
                  const next = colFilters.reviewStatus === 'WIP' ? '' : 'WIP'
                  setColFilters(prev => ({ ...prev, reviewStatus: next }))
                  setCardFilter(next ? 'completed' : 'all')
                  setActiveTab('table')
                }}
                className={`px-1.5 py-0.5 rounded text-left transition-all border ${colFilters.reviewStatus === 'WIP' ? 'bg-amber-500/10 border-amber-500/40 ring-1 ring-amber-500/30' : 'bg-background/60 border-border/60 hover:border-amber-500/30 hover:bg-accent/40'}`}
                title="Delivered books with Review Status: WIP"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[7.5px] font-bold uppercase tracking-wider text-amber-600 flex items-center gap-1 truncate">
                    <span className="w-1.5 h-1.5 rounded-full bg-amber-500 shrink-0"></span>
                    Review WIP
                  </span>
                  <span className="text-[10px] font-bold text-text shrink-0">
                    {baseJobs.filter(j => isJobCompleted(j) && (j.bod_review_status || 'WIP') === 'WIP').length}
                  </span>
                </div>
              </button>
              <button
                type="button"
                onClick={() => {
                  const next = colFilters.reviewStatus === 'Approved' ? '' : 'Approved'
                  setColFilters(prev => ({ ...prev, reviewStatus: next }))
                  setCardFilter(next ? 'completed' : 'all')
                  setActiveTab('table')
                }}
                className={`px-1.5 py-0.5 rounded text-left transition-all border ${colFilters.reviewStatus === 'Approved' ? 'bg-emerald-500/10 border-emerald-500/40 ring-1 ring-emerald-500/30' : 'bg-background/60 border-border/60 hover:border-emerald-500/30 hover:bg-accent/40'}`}
                title="Delivered books with Review Status: Approved"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[7.5px] font-bold uppercase tracking-wider text-emerald-600 flex items-center gap-1 truncate">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0"></span>
                    Approved
                  </span>
                  <span className="text-[10px] font-bold text-text shrink-0">
                    {baseJobs.filter(j => isJobCompleted(j) && j.bod_review_status === 'Approved').length}
                  </span>
                </div>
              </button>
            </div>
          </div>

          {/* 3. Production: 2 split (WIP, Overdue) */}
          <div
            className={`bg-card border rounded-xl px-3 py-2 flex flex-col justify-between transition-all duration-200 shadow-xs hover:shadow-sm min-h-[72px] ${(cardFilter === 'in_progress' || cardFilter === 'in_progress_wip' || cardFilter === 'overdue') ? 'border-purple-500/60 ring-2 ring-purple-500/20' : 'border-border/80 hover:border-purple-500/40'}`}
          >
            <div className="flex items-center justify-between pb-1 border-b border-border/50">
              <div
                onClick={() => setCardFilter(cardFilter === 'in_progress' ? 'all' : 'in_progress')}
                className="flex items-center gap-1.5 cursor-pointer select-none group/title"
                title="Show all Production jobs"
              >
                <div className="p-1 bg-purple-500/10 text-purple-600 rounded-md">
                  <RefreshCw size={13} />
                </div>
                <span className="text-[10px] text-purple-600 font-bold uppercase tracking-wider group-hover/title:underline">Production</span>
              </div>
              <button
                type="button"
                onClick={() => setCardFilter(cardFilter === 'in_progress' ? 'all' : 'in_progress')}
                className={`px-1.5 py-0.5 rounded text-[9px] font-bold transition-colors ${cardFilter === 'in_progress' ? 'bg-purple-600 text-white' : 'bg-purple-500/10 text-purple-600 hover:bg-purple-500/20'}`}
              >
                Total {inProgressJobs}
              </button>
            </div>

            <div className="grid grid-cols-2 gap-1.5 pt-1.5">
              <button
                type="button"
                onClick={() => setCardFilter(cardFilter === 'in_progress_wip' ? 'all' : 'in_progress_wip')}
                className={`px-1.5 py-1 rounded text-left transition-all border ${cardFilter === 'in_progress_wip' ? 'bg-purple-500/10 border-purple-500/40 ring-1 ring-purple-500/30' : 'bg-background/60 border-border/60 hover:border-purple-500/30 hover:bg-accent/40'}`}
                title="Work in progress"
              >
                <div className="flex items-center justify-between">
                  <span className="text-[8px] font-bold uppercase tracking-wider text-purple-600 flex items-center gap-1 truncate">
                    <span className="w-1.5 h-1.5 rounded-full bg-purple-500 shrink-0"></span>
                    WIP
                  </span>
                  <span className="text-xs font-bold text-text ml-1 shrink-0">{productionWipJobs}</span>
                </div>
              </button>

              <button
                type="button"
                onClick={() => setCardFilter(cardFilter === 'overdue' ? 'all' : 'overdue')}
                className={`px-1.5 py-1 rounded text-left transition-all border ${cardFilter === 'overdue' ? 'bg-red-500/10 border-red-500/40 ring-1 ring-red-500/30' : 'bg-background/60 border-border/60 hover:border-red-500/30 hover:bg-accent/40'}`}
                title="Past customer due"
              >
                <div className="flex items-center justify-between">
                  <span className="text-[8px] font-bold uppercase tracking-wider text-red-600 flex items-center gap-1 truncate">
                    <span className="w-1.5 h-1.5 rounded-full bg-red-500 shrink-0"></span>
                    Overdue
                  </span>
                  <span className="text-xs font-bold text-text ml-1 shrink-0">{productionOverdueJobs}</span>
                </div>
              </button>
            </div>
          </div>

          {/* 5. YTS (Add job stage) */}
          <div
            onClick={() => setCardFilter(cardFilter === 'yts' ? 'all' : 'yts')}
            className={`bg-card border rounded-xl px-3 py-2 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[72px] ${cardFilter === 'yts' ? 'border-amber-500/60 ring-2 ring-amber-500/20' : 'border-border/80 hover:border-amber-500/40'}`}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                <div className="p-1 bg-amber-500/10 text-amber-600 rounded-md">
                  <Clock size={13} />
                </div>
                <span className="text-[10px] text-amber-600 font-bold uppercase tracking-wider">YTS</span>
              </div>
              <span className="px-1.5 py-0.5 rounded text-[8px] font-semibold bg-amber-500/10 text-amber-600">Intake</span>
            </div>
            <div className="flex items-baseline justify-between mt-2">
              <span className="text-xl font-bold text-amber-600 leading-none">{ytsJobs}</span>
              <span className="text-[9px] text-amber-600/80 truncate">Incomplete Assets</span>
            </div>
          </div>

          {/* 6. Hold */}
          <div
            onClick={() => setCardFilter(cardFilter === 'hold' ? 'all' : 'hold')}
            className={`bg-card border rounded-xl px-3 py-2 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[72px] ${cardFilter === 'hold' ? 'border-sky-400 ring-2 ring-sky-300/40' : 'border-border/80 hover:border-sky-300'}`}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                <div className="p-1 bg-[#E0F2FE] text-sky-800 rounded-md">
                  <PauseCircle size={13} />
                </div>
                <span className="text-[10px] text-sky-800 font-bold uppercase tracking-wider">Hold</span>
              </div>
              <span className="px-1.5 py-0.5 rounded text-[8px] font-semibold bg-[#E0F2FE] text-sky-800">Query</span>
            </div>
            <div className="flex items-baseline justify-between mt-2">
              <span className="text-xl font-bold text-sky-900 leading-none">{holdJobs}</span>
              <span className="text-[9px] text-sky-700/80 truncate">Awaiting response</span>
            </div>
          </div>

          {/* 6. Revise (Reopen) */}
          <div
            onClick={() => setCardFilter(cardFilter === 'reopen' ? 'all' : 'reopen')}
            className={`bg-card border rounded-xl px-3 py-2 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[72px] ${cardFilter === 'reopen' ? 'border-[#F8B88B] ring-2 ring-[#FCE4D6]/60 bg-[#FCE4D6]' : 'border-border/80 hover:border-[#F8B88B]'}`}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                <div className="p-1 bg-[#FCE4D6] text-[#C2410C] rounded-md">
                  <RotateCcw size={13} className="text-[#EA580C]" />
                </div>
                <span className="text-[10px] text-[#9A3412] font-bold uppercase tracking-wider">Revise</span>
              </div>
              <span className="px-1.5 py-0.5 rounded text-[8px] font-semibold bg-[#FCE4D6] text-[#9A3412]">WIP</span>
            </div>
            <div className="flex items-baseline justify-between mt-2">
              <span className="text-xl font-bold text-[#7C2D12] leading-none">{reopenJobs}</span>
              <span className="text-[9px] text-[#C2410C]/80 truncate">Revise Cycle</span>
            </div>
          </div>

          {/* 7. Suspended */}
          <div
            onClick={() => setCardFilter(cardFilter === 'suspended' ? 'all' : 'suspended')}
            className={`bg-card border rounded-xl px-3 py-2 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[72px] ${cardFilter === 'suspended' ? 'border-slate-500/60 ring-2 ring-slate-500/20' : 'border-border/80 hover:border-slate-500/40'}`}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5">
                <div className="p-1 bg-slate-500/10 text-slate-600 rounded-md">
                  <AlertCircle size={13} />
                </div>
                <span className="text-[10px] text-slate-600 font-bold uppercase tracking-wider">Suspended</span>
              </div>
            </div>
            <div className="flex items-baseline justify-between mt-2">
              <span className="text-xl font-bold text-slate-600 leading-none">{suspendedJobs}</span>
              <span className="text-[9px] text-slate-500/80 truncate">Withdrawn</span>
            </div>
          </div>
        </div>

        {/* Split Views: Analytics (Charts) vs Records (Table) */}
        {activeTab === 'chart' && (
          <div className="space-y-4 mt-4">
            {/* Chart Section Switcher */}
            <div className="flex flex-wrap items-center justify-between gap-2 bg-card/60 border border-border/70 px-3 py-2 rounded-xl">
              <div className="flex flex-wrap items-center gap-1.5">
                {[
                  { id: 0 as const, label: 'Inflow & Deliveries' },
                  { id: 1 as const, label: 'Deadlines & Speed' },
                  { id: 2 as const, label: 'Status Breakdown' },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setChartPage(tab.id)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${chartPage === tab.id
                      ? 'bg-primary text-white shadow-xs'
                      : 'text-muted hover:text-text hover:bg-accent/60'
                      }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setChartPage((p) => (p > 0 ? ((p - 1) as 0 | 1 | 2) : 2))}
                  className="h-7 w-7 flex items-center justify-center rounded-lg border border-border bg-background text-text hover:bg-accent transition-colors text-xs font-bold"
                  title="Previous charts"
                >
                  ‹
                </button>
                <span className="text-[11px] font-semibold text-muted px-1">{chartPage + 1} / 3</span>
                <button
                  type="button"
                  onClick={() => setChartPage((p) => (p < 2 ? ((p + 1) as 0 | 1 | 2) : 0))}
                  className="h-7 w-7 flex items-center justify-center rounded-lg border border-border bg-background text-text hover:bg-accent transition-colors text-xs font-bold"
                  title="Next charts"
                >
                  ›
                </button>
              </div>
            </div>
            {/* Row 1: Time Series Charts */}
            {chartData.length > 0 ? (
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                {chartPage === 0 && (
                  <>
                    {/* Chart 1A: Production Inflow */}
                    <div className="bg-card border border-border/70 rounded-2xl p-5 shadow-sm hover:shadow-md transition-shadow">
                      <div className="mb-4">
                        <h3 className="text-base font-bold font-serif text-text">Production Inflow</h3>
                        <p className="text-xs text-muted mt-0.5">Incoming books over time.</p>
                      </div>
                      <div className="flex w-full">
                        {inflowGranularity === 'daily' && (
                          <div className="w-[38px] shrink-0 h-[205px]">
                            <ResponsiveContainer width="100%" height="100%">
                              <AreaChart data={inflowChartData} margin={{ top: 10, right: 0, left: -20, bottom: 26 }}>
                                <YAxis stroke="currentColor" className="text-muted text-xs" tickLine={false} axisLine={false} allowDecimals={false} />
                                <Area type="monotone" dataKey="inflow" stroke="none" fill="none" />
                              </AreaChart>
                            </ResponsiveContainer>
                          </div>
                        )}
                        <div
                          className="flex-1 min-w-0 overflow-x-auto"
                          ref={(el) => { if (el && inflowGranularity === 'daily') el.scrollLeft = el.scrollWidth }}
                        >
                          <div
                            className="h-[205px]"
                            style={{ minWidth: inflowGranularity === 'daily' ? `${Math.max(inflowChartData.length * 46, 520)}px` : '100%' }}
                          >
                            <ResponsiveContainer width="100%" height="100%">
                              <AreaChart data={inflowChartData} margin={{ top: 10, right: 10, left: inflowGranularity === 'daily' ? 0 : -20, bottom: 0 }}>
                                <defs>
                                  <linearGradient id="colorInflow" x1="0" y1="0" x2="0" y2="1">
                                    <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.3} />
                                    <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                                  </linearGradient>
                                </defs>
                                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="currentColor" className="text-border/40" />
                                <XAxis
                                  dataKey="date"
                                  interval={0}
                                  padding={{ left: 14, right: 14 }}
                                  tick={{ fontSize: 10 }}
                                  tickFormatter={(v) => formatChartDateLabel(String(v), inflowGranularity)}
                                  stroke="currentColor"
                                  className="text-muted text-xs"
                                  tickLine={false}
                                  axisLine={false}
                                  dy={10}
                                />
                                <YAxis hide={inflowGranularity === 'daily'} stroke="currentColor" className="text-muted text-xs" tickLine={false} axisLine={false} allowDecimals={false} />
                                <Tooltip
                                  labelFormatter={(v) => inflowGranularity === 'daily' ? formatDate(String(v)) : formatChartDateLabel(String(v), inflowGranularity)}
                                  contentStyle={{ backgroundColor: '#ffffff', border: '1px solid #e2e8f0', borderRadius: '12px', color: '#0f172a', boxShadow: '0 4px 20px rgba(0,0,0,0.12)' }}
                                  itemStyle={{ fontWeight: 600 }}
                                />
                                <Area type="monotone" dataKey="inflow" name="Incoming Books" stroke="#3b82f6" strokeWidth={3} fillOpacity={1} fill="url(#colorInflow)" />
                              </AreaChart>
                            </ResponsiveContainer>
                          </div>
                        </div>
                      </div>
                    </div>

                    {/* Chart 1B: Deliveries */}
                    <div className="bg-card border border-border/70 rounded-2xl p-5 shadow-sm hover:shadow-md transition-shadow">
                      <div className="mb-4">
                        <h3 className="text-base font-bold font-serif text-text">Deliveries</h3>
                        <p className="text-xs text-muted mt-0.5">Completed &amp; delivered books over time.</p>
                      </div>
                      <div className="flex w-full">
                        {deliveriesGranularity === 'daily' && (
                          <div className="w-[38px] shrink-0 h-[205px]">
                            <ResponsiveContainer width="100%" height="100%">
                              <AreaChart data={deliveriesChartData} margin={{ top: 10, right: 0, left: -20, bottom: 26 }}>
                                <YAxis stroke="currentColor" className="text-muted text-xs" tickLine={false} axisLine={false} allowDecimals={false} />
                                <Area type="monotone" dataKey="completed" stroke="none" fill="none" />
                              </AreaChart>
                            </ResponsiveContainer>
                          </div>
                        )}
                        <div
                          className="flex-1 min-w-0 overflow-x-auto"
                          ref={(el) => { if (el && inflowGranularity === 'daily') el.scrollLeft = el.scrollWidth }}
                        >
                          <div
                            className="h-[205px]"
                            style={{ minWidth: deliveriesGranularity === 'daily' ? `${Math.max(deliveriesChartData.length * 46, 520)}px` : '100%' }}
                          >
                            <ResponsiveContainer width="100%" height="100%">
                              <AreaChart data={deliveriesChartData} margin={{ top: 10, right: 10, left: deliveriesGranularity === 'daily' ? 0 : -20, bottom: 0 }}>
                                <defs>
                                  <linearGradient id="colorCompleted" x1="0" y1="0" x2="0" y2="1">
                                    <stop offset="5%" stopColor="#10b981" stopOpacity={0.3} />
                                    <stop offset="95%" stopColor="#10b981" stopOpacity={0} />
                                  </linearGradient>
                                </defs>
                                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="currentColor" className="text-border/40" />
                                <XAxis
                                  dataKey="date"
                                  interval={0}
                                  padding={{ left: 14, right: 14 }}
                                  tick={{ fontSize: 10 }}
                                  tickFormatter={(v) => formatChartDateLabel(String(v), deliveriesGranularity)}
                                  stroke="currentColor"
                                  className="text-muted text-xs"
                                  tickLine={false}
                                  axisLine={false}
                                  dy={10}
                                />
                                <YAxis hide={deliveriesGranularity === 'daily'} stroke="currentColor" className="text-muted text-xs" tickLine={false} axisLine={false} allowDecimals={false} />
                                <Tooltip
                                  labelFormatter={(v) => deliveriesGranularity === 'daily' ? formatDate(String(v)) : formatChartDateLabel(String(v), deliveriesGranularity)}
                                  contentStyle={{ backgroundColor: '#ffffff', border: '1px solid #e2e8f0', borderRadius: '12px', color: '#0f172a', boxShadow: '0 4px 20px rgba(0,0,0,0.12)' }}
                                  itemStyle={{ fontWeight: 600 }}
                                />
                                <Area type="monotone" dataKey="completed" name="Delivered Books" stroke="#10b981" strokeWidth={3} fillOpacity={1} fill="url(#colorCompleted)" />
                              </AreaChart>
                            </ResponsiveContainer>
                          </div>
                        </div>
                      </div>
                    </div>
                  </>
                )}

                {/* Chart 2: Due vs Delays (Bar) */}
                {chartPage === 1 && (
                  <>
                    <div className="bg-card border border-border/70 rounded-2xl p-4 shadow-sm hover:shadow-md transition-shadow">
                      <div className="mb-2">
                        <h3 className="text-base font-bold font-serif text-text">Deadlines & Schedule Adherence</h3>
                        <p className="text-xs text-muted mt-0.5">Books due in each {inflowGranularity === 'daily' ? 'day' : inflowGranularity === 'weekly' ? 'week' : 'month'} vs. those that missed their deadline (late or overdue).</p>
                      </div>
                      <div className="flex w-full">
                        {inflowGranularity === 'daily' && (
                          <div className="w-[38px] shrink-0 h-[205px]">
                            <ResponsiveContainer width="100%" height="100%">
                              <BarChart data={inflowChartData} margin={{ top: 10, right: 0, left: -20, bottom: 38 }}>
                                <YAxis stroke="currentColor" className="text-muted text-xs" tickLine={false} axisLine={false} allowDecimals={false} />
                                <Bar dataKey="due" fill="none" />
                              </BarChart>
                            </ResponsiveContainer>
                          </div>
                        )}
                        <div
                          className="flex-1 min-w-0 overflow-x-auto"
                          ref={(el) => { if (el && inflowGranularity === 'daily') el.scrollLeft = el.scrollWidth }}
                        >
                          <div
                            className="h-[205px]"
                            style={{ minWidth: inflowGranularity === 'daily' ? `${Math.max(inflowChartData.length * 46, 520)}px` : '100%' }}
                          >
                            <ResponsiveContainer width="100%" height="100%">
                              <BarChart
                                data={inflowGranularity === 'daily' ? inflowChartData.map((r) => ({ ...r, delay: r.date > new Date().toLocaleDateString('en-CA') ? null : r.delay })) : inflowChartData}
                                margin={{ top: 10, right: 10, left: inflowGranularity === 'daily' ? 0 : -20, bottom: 0 }}
                              >
                                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="currentColor" className="text-border/40" />
                                <XAxis
                                  dataKey="date"
                                  interval={0}
                                  tick={{ fontSize: 10 }}
                                  tickFormatter={(v) => formatChartDateLabel(String(v), inflowGranularity)}
                                  stroke="currentColor"
                                  className="text-muted text-xs"
                                  tickLine={false}
                                  axisLine={false}
                                  dy={10}
                                />
                                <YAxis hide={inflowGranularity === 'daily'} stroke="currentColor" className="text-muted text-xs" tickLine={false} axisLine={false} allowDecimals={false} />
                                <Tooltip
                                  cursor={{ fill: 'rgba(99, 102, 241, 0.08)' }}
                                  content={({ active, payload, label }) => {
                                    if (!active || !payload?.length) return null
                                    const row = payload[0]?.payload
                                    const formattedLabel = inflowGranularity === 'daily' ? formatDate(String(label)) : formatChartDateLabel(String(label), inflowGranularity)
                                    return (
                                      <div className="bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs text-slate-900 shadow-lg space-y-1">
                                        <div className="font-semibold text-slate-700">{formattedLabel}</div>
                                        {payload.map((entry: any) => (
                                          <div key={entry.dataKey} className="font-semibold" style={{ color: entry.color }}>
                                            {entry.name} : {entry.value}
                                          </div>
                                        ))}
                                        {row?.hold > 0 && (
                                          <div className="font-semibold" style={{ color: '#0284c7' }}>
                                            Hold : {row.hold}
                                          </div>
                                        )}
                                      </div>
                                    )
                                  }}
                                />
                                <Legend wrapperStyle={{ paddingTop: '15px', fontSize: '11px' }} iconType="circle" />
                                <Bar dataKey="due" name="Scheduled Due" fill="#6366f1" radius={[4, 4, 0, 0]} barSize={14} />
                                <Bar dataKey="delay" name="Missed Deadline" fill="#ef4444" radius={[4, 4, 0, 0]} barSize={14} />
                              </BarChart>
                            </ResponsiveContainer>
                          </div>
                        </div>
                      </div>
                    </div>

                    {/* Delivery Performance Breakdown */}
                    <div className="bg-card border border-border/70 rounded-2xl p-4 shadow-sm hover:shadow-md transition-shadow">
                      <div className="mb-2">
                        <h3 className="text-base font-bold font-serif text-text">Delivery Speed Performance</h3>
                        <p className="text-xs text-muted mt-0.5">Analysis of completed deliveries: ahead of time, on-time, or delayed.</p>
                      </div>
                      <div className="h-[205px] w-full flex items-center justify-center">
                        <ResponsiveContainer width="100%" height="100%">
                          <BarChart
                            layout="vertical"
                            data={deliveryTimingData}
                            margin={{ top: 10, right: 30, left: 40, bottom: 5 }}
                          >
                            <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="currentColor" className="text-border/40" />
                            <XAxis type="number" stroke="currentColor" className="text-muted text-xs" allowDecimals={false} />
                            <YAxis type="category" dataKey="name" stroke="currentColor" className="text-muted text-[11px]" tickLine={false} axisLine={false} width={130} />
                            <Tooltip
                              contentStyle={{ backgroundColor: '#ffffff', border: '1px solid #e2e8f0', borderRadius: '12px', color: '#0f172a', boxShadow: '0 4px 20px rgba(0,0,0,0.12)' }}
                            />
                            <Bar dataKey="count" name="Jobs" radius={[0, 6, 6, 0]} barSize={22}>
                              {deliveryTimingData.map((entry, index) => (
                                <Cell key={`timing-cell-${index}`} fill={entry.fill} />
                              ))}
                            </Bar>
                          </BarChart>
                        </ResponsiveContainer>
                      </div>
                    </div>
                  </>
                )}
              </div>
            ) : (chartPage === 0 || chartPage === 1) ? (
              <div className="bg-card border border-border/70 rounded-2xl p-12 shadow-sm flex flex-col items-center justify-center text-center">
                <BarChart2 size={32} className="text-muted/50 mb-2" />
                <p className="text-sm font-semibold text-text m-0">No data found</p>
                <p className="text-xs text-muted mt-1 m-0">There are no records for the selected period.</p>
              </div>
            ) : null}

            {/* Row 2: Status Breakdown */}
            {chartPage === 2 && (
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                {/* Donut Chart: Current Work Distribution */}
                <div className="bg-card border border-border/70 rounded-2xl p-4 shadow-sm hover:shadow-md transition-shadow">
                  <div className="mb-2">
                    <h3 className="text-base font-bold font-serif text-text">Current Work Status Breakdown</h3>
                    <p className="text-xs text-muted mt-0.5">Overall distribution of all books by operational status.</p>
                  </div>
                  {statusPieData.length > 0 ? (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-5 items-center">
                      <div className="relative h-[205px] w-full flex items-center justify-center">
                        <ResponsiveContainer width="100%" height="100%">
                          <PieChart>
                            <Pie
                              data={statusPieData}
                              dataKey="value"
                              nameKey="name"
                              cx="50%"
                              cy="50%"
                              innerRadius={56}
                              outerRadius={84}
                              paddingAngle={3}
                            >
                              {statusPieData.map((entry, idx) => (
                                <Cell key={`status-cell-${idx}`} fill={entry.color} />
                              ))}
                            </Pie>
                            <Tooltip
                              contentStyle={{ backgroundColor: '#ffffff', border: '1px solid #e2e8f0', borderRadius: '12px', color: '#0f172a', boxShadow: '0 4px 20px rgba(0,0,0,0.12)' }}
                            />
                          </PieChart>
                        </ResponsiveContainer>
                        <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                          <span className="text-2xl font-bold text-text">{totalJobs}</span>
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">Total Books</span>
                        </div>
                      </div>

                      <div className="space-y-1.5">
                        {statusPieData.map((item) => {
                          const pct = totalJobs > 0 ? Math.round((item.value / totalJobs) * 100) : 0
                          return (
                            <div key={item.name} className="px-2.5 py-1.5 rounded-lg bg-background/70 border border-border/60">
                              <div className="flex items-center justify-between text-xs mb-1">
                                <div className="flex items-center gap-2 font-semibold text-text">
                                  <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: item.color }} />
                                  <span>{item.name}</span>
                                </div>
                                <div className="flex items-center gap-2">
                                  <span className="font-bold text-text">{item.value}</span>
                                  <span className="text-[11px] font-semibold text-muted w-9 text-right">{pct}%</span>
                                </div>
                              </div>
                              <div className="w-full h-1.5 rounded-full bg-muted/30 overflow-hidden">
                                <div className="h-full rounded-full transition-all" style={{ width: `${pct}%`, backgroundColor: item.color }} />
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  ) : (
                    <div className="h-[220px] flex items-center justify-center text-xs text-muted">
                      No active job distribution data
                    </div>
                  )}
                </div>

                {/* Donut Chart: Delivered Review Status Breakdown */}
                {(() => {
                  const deliveredJobs = baseJobs.filter(j => isJobCompleted(j))
                  const wipCount = deliveredJobs.filter(j => (j.bod_review_status || 'WIP') === 'WIP').length
                  const reviseCount = baseJobs.filter(j => j.bod_review_status === 'Revise').length
                  const approvedCount = deliveredJobs.filter(j => j.bod_review_status === 'Approved').length
                  const reviewPieData = [
                    { name: 'WIP', value: wipCount, color: '#f59e0b' },
                    { name: 'Approved', value: approvedCount, color: '#10b981' },
                    { name: 'Revise', value: reviseCount, color: '#ea580c' },
                  ].filter(d => d.value > 0)
                  const totalDelivered = wipCount + reviseCount + approvedCount

                  return (
                    <div className="bg-card border border-border/70 rounded-2xl p-4 shadow-sm hover:shadow-md transition-shadow">
                      <div className="mb-2">
                        <h3 className="text-base font-bold font-serif text-text">Review Status Breakdown</h3>
                        <p className="text-xs text-muted mt-0.5">Distribution of delivered books by customer review status.</p>
                      </div>
                      {reviewPieData.length > 0 ? (
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-5 items-center">
                          <div className="relative h-[205px] w-full flex items-center justify-center">
                            <ResponsiveContainer width="100%" height="100%">
                              <PieChart>
                                <Pie
                                  data={reviewPieData}
                                  dataKey="value"
                                  nameKey="name"
                                  cx="50%"
                                  cy="50%"
                                  innerRadius={56}
                                  outerRadius={84}
                                  paddingAngle={3}
                                >
                                  {reviewPieData.map((entry, idx) => (
                                    <Cell key={`review-cell-${idx}`} fill={entry.color} />
                                  ))}
                                </Pie>
                                <Tooltip
                                  contentStyle={{ backgroundColor: '#ffffff', border: '1px solid #e2e8f0', borderRadius: '12px', color: '#0f172a', boxShadow: '0 4px 20px rgba(0,0,0,0.12)' }}
                                />
                              </PieChart>
                            </ResponsiveContainer>
                            <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                              <span className="text-2xl font-bold text-text">{totalDelivered}</span>
                              <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">Delivered</span>
                            </div>
                          </div>

                          <div className="space-y-1.5">
                            {reviewPieData.map((item) => {
                              const pct = totalDelivered > 0 ? Math.round((item.value / totalDelivered) * 100) : 0
                              return (
                                <div key={item.name} className="px-2.5 py-1.5 rounded-lg bg-background/70 border border-border/60">
                                  <div className="flex items-center justify-between text-xs mb-1">
                                    <div className="flex items-center gap-2 font-semibold text-text">
                                      <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: item.color }} />
                                      <span>{item.name}</span>
                                    </div>
                                    <div className="flex items-center gap-2">
                                      <span className="font-bold text-text">{item.value}</span>
                                      <span className="text-[11px] font-medium text-muted">({pct}%)</span>
                                    </div>
                                  </div>
                                  <div className="w-full h-1.5 rounded-full bg-muted/30 overflow-hidden">
                                    <div className="h-full rounded-full transition-all" style={{ width: `${pct}%`, backgroundColor: item.color }} />
                                  </div>
                                </div>
                              )
                            })}
                          </div>
                        </div>
                      ) : (
                        <div className="h-[220px] flex items-center justify-center text-xs text-muted">
                          No delivered books to review
                        </div>
                      )}
                    </div>
                  )
                })()}
              </div>
            )}
          </div>
        )}

        {/* Data Table */}
        {activeTab === 'table' && (
          <Card className="overflow-hidden border-border/50 shadow-sm bg-card/80 backdrop-blur-xl mt-4">
            <div className="flex items-center justify-between px-3.5 py-2 border-b border-border/50 bg-muted/15 text-xs">
              <div className="flex items-center gap-2">
                <span className="text-muted font-medium">
                  Showing <strong className="text-text">{tableJobs.length}</strong> of {filteredReport.length} jobs
                </span>
                {hasActiveColFilters && (
                  <span className="px-1.5 py-0.5 rounded text-[10px] bg-primary/10 text-primary font-semibold">
                    Filtered
                  </span>
                )}
                {selectedReviewJobIds.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setReviewEmailModalOpen(true)}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-semibold bg-primary text-white hover:bg-primary/90 shadow-xs transition-colors cursor-pointer whitespace-nowrap shrink-0"
                  >
                    <Mail size={12} />
                    <span>Email Assignee ({selectedReviewJobIds.length})</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setBulkAssignLang('')
                    setBulkAssignStatus('')
                    setBulkAssignSelectedIds([])
                    setBulkAssignAssignee('')
                    setBulkAssignModalOpen(true)
                  }}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-semibold bg-card text-text border border-border hover:bg-muted/40 shadow-xs transition-colors cursor-pointer whitespace-nowrap shrink-0"
                >
                  <span>Group Assignee</span>
                </button>
              </div>
              {(hasActiveColFilters || sortField !== null) && (
                <button
                  onClick={resetColFilters}
                  className="flex items-center gap-1 text-[11px] text-primary hover:underline font-semibold"
                >
                  <X size={12} /> Reset sort & table filters
                </button>
              )}
            </div>

            <div className="overflow-auto max-h-[calc(100vh-350px)] min-h-[400px]">
              <table className="w-full text-left border-collapse">
                <thead className="sticky top-0 z-10 shadow-sm bg-card">
                  {/* Header Row with Sort */}
                  <tr className="bg-muted/30 border-b border-border/50 backdrop-blur-md">
                    <th onClick={() => handleSort('job')} className="px-2 py-2.5 cursor-pointer hover:bg-muted/50 transition-colors group select-none w-[11%]">
                      <div className="flex items-center gap-1.5">
                        {(() => {
                          const selectableIds = tableJobs
                            .filter(j => {
                              if (j.bod_review_status !== 'WIP' || !j.bod_assignee) return false
                              const hist = Array.isArray((j as any).bod_assignee_history) ? (j as any).bod_assignee_history : []
                              let lastAssignedIdx = -1
                              let lastEmailIdx = -1
                              for (let i = 0; i < hist.length; i++) {
                                if (hist[i]?.assigned_at) lastAssignedIdx = i
                                if (hist[i]?.email_sent_at) lastEmailIdx = i
                              }
                              const emailSentForCurrent = lastEmailIdx > lastAssignedIdx && (!hist[lastEmailIdx]?.assignee || hist[lastEmailIdx].assignee === j.bod_assignee)
                              return !emailSentForCurrent
                            })
                            .map(j => j.id)
                          const allSelected = selectableIds.length > 0 && selectableIds.every(id => selectedReviewJobIds.includes(id))
                          return selectableIds.length > 0 ? (
                            <input
                              type="checkbox"
                              checked={allSelected}
                              onClick={(e) => e.stopPropagation()}
                              onChange={(e) => {
                                e.stopPropagation()
                                if (e.target.checked) {
                                  setSelectedReviewJobIds(prev => Array.from(new Set([...prev, ...selectableIds])))
                                } else {
                                  setSelectedReviewJobIds(prev => prev.filter(id => !selectableIds.includes(id)))
                                }
                              }}
                              className="h-3.5 w-3.5 rounded border-border text-primary focus:ring-primary cursor-pointer"
                              title="Select all assigned WIP books"
                            />
                          ) : null
                        })()}
                        <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">ISBN</span>
                        {renderSortIcon('job')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('fastrack')} className="px-2 py-2.5 cursor-pointer hover:bg-muted/50 transition-colors group select-none text-center w-[9%]">
                      <div className="flex items-center justify-center gap-0.5">
                        <Zap size={10} className="text-amber-500 fill-amber-500" />
                        <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Fastrack</span>
                        {renderSortIcon('fastrack')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('pages')} className="px-2 py-2.5 cursor-pointer hover:bg-muted/50 transition-colors group select-none text-center w-[6%]">
                      <div className="flex items-center justify-center gap-0.5">
                        <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Pages</span>
                        {renderSortIcon('pages')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('type')} className="px-2 py-2.5 cursor-pointer hover:bg-muted/50 transition-colors group select-none w-[8%]">
                      <div className="flex items-center gap-1">
                        <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Type</span>
                        {renderSortIcon('type')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('language')} className="px-2 py-2.5 cursor-pointer hover:bg-muted/50 transition-colors group select-none w-[8%]">
                      <div className="flex items-center gap-1">
                        <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Language</span>
                        {renderSortIcon('language')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('created')} className="px-2 py-2.5 cursor-pointer hover:bg-muted/50 transition-colors group select-none w-[9%]">
                      <div className="flex items-center gap-1">
                        <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Received On</span>
                        {renderSortIcon('created')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('dueDate')} className="px-1.5 py-2.5 cursor-pointer hover:bg-muted/50 transition-colors group select-none w-[7%] max-w-[95px]">
                      <div className="flex items-center gap-1">
                        <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Due Date</span>
                        {renderSortIcon('dueDate')}
                      </div>
                    </th>
                    <th className="px-1.5 py-2.5 select-none w-[7%] max-w-[95px]">
                      <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Delivered On</span>
                    </th>
                    <th onClick={() => handleSort('finalStatus')} className="px-2 py-2.5 cursor-pointer hover:bg-muted/50 transition-colors group select-none w-[105px]">
                      <div className="flex items-center gap-1">
                        <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Status</span>
                        {renderSortIcon('finalStatus')}
                      </div>
                    </th>
                    <th className="px-1.5 py-2.5 text-left whitespace-nowrap w-[9%] max-w-[110px]">
                      <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Assignee</span>
                    </th>
                    <th className="px-1.5 py-2.5 text-left whitespace-nowrap">
                      <span className="text-[10px] font-semibold text-muted uppercase tracking-wider">Review Status</span>
                    </th>
                  </tr>

                  {/* Filter Row */}
                  <tr className="border-b border-border/50 bg-muted/20 font-normal normal-case tracking-normal">
                    {/* Job */}
                    <th className="px-1.5 py-1.5 font-normal w-[115px] max-w-[115px]">
                      <div className="relative">
                        <input
                          type="text"
                          value={colFilters.job}
                          onChange={(e) => setColFilters(prev => ({ ...prev, job: e.target.value }))}
                          placeholder="Filter..."
                          className="w-full bg-background border border-border/60 rounded px-1.5 py-0.5 text-[11px] text-text placeholder:text-muted/50 focus:outline-none focus:border-primary transition-colors font-sans font-normal"
                        />
                        {colFilters.job && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, job: '' }))}
                            className="absolute right-1 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                            title="Clear"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Fastrack filter */}
                    <th className="px-1.5 py-1.5 font-normal w-[115px] max-w-[115px]">
                      <Dropdown
                        variant="inline"
                        value={colFilters.fastrack}
                        onChange={(v) => setColFilters(prev => ({ ...prev, fastrack: v }))}
                        className="w-full text-[11px] h-6 px-1.5"
                        options={[
                          { value: 'all', label: 'All' },
                          { value: 'fastrack', label: '⚡ Fastrack' },
                          { value: 'normal', label: 'Normal' },
                        ]}
                      />
                    </th>

                    {/* Pages */}
                    <th className="px-1 py-1.5 font-normal">
                      <div className="relative">
                        <input
                          type="text"
                          value={colFilters.pages}
                          onChange={(e) => setColFilters(prev => ({ ...prev, pages: e.target.value }))}
                          placeholder="e.g. >250"
                          className="w-full bg-background border border-border/60 rounded px-1 py-0.5 text-[11px] text-center text-text placeholder:text-muted/50 focus:outline-none focus:border-primary transition-colors font-sans font-normal"
                        />
                        {colFilters.pages && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, pages: '' }))}
                            className="absolute right-1 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                            title="Clear"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Type */}
                    <th className="px-1.5 py-1.5 font-normal w-[115px] max-w-[115px]">
                      <Dropdown
                        variant="inline"
                        value={colFilters.type}
                        onChange={(v) => setColFilters(prev => ({ ...prev, type: v }))}
                        className="w-full text-[11px] h-6 px-1.5"
                        options={[
                          { value: 'all', label: 'All Types' },
                          ...uniqueTypes.map(t => ({ value: t, label: t })),
                        ]}
                      />
                    </th>

                    {/* Language */}
                    <th className="px-1.5 py-1.5 font-normal w-[115px] max-w-[115px]">
                      <Dropdown
                        variant="inline"
                        value={colFilters.language}
                        onChange={(v) => setColFilters(prev => ({ ...prev, language: v }))}
                        className="w-full text-[11px] h-6 px-1.5"
                        searchable={uniqueLanguages.length > 6}
                        options={[
                          { value: 'all', label: 'All Langs' },
                          ...uniqueLanguages.map(l => ({ value: l, label: l })),
                        ]}
                      />
                    </th>

                    {/* Created At */}
                    <th className="px-1.5 py-1.5 font-normal w-[115px] max-w-[115px]">
                      <div className="relative">
                        <input
                          type="date"
                          value={colFilters.created}
                          onChange={(e) => setColFilters(prev => ({ ...prev, created: e.target.value }))}
                          className="w-[84px] bg-background border border-border/60 rounded px-1 py-0.5 text-[10px] text-text focus:outline-none focus:border-primary transition-colors font-sans font-normal cursor-pointer"
                          style={{ colorScheme: 'light dark' }}
                        />
                        {colFilters.created && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, created: '' }))}
                            className="absolute right-1 top-1/2 -translate-y-1/2 text-muted hover:text-text bg-background"
                            title="Clear"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Due Date */}
                    <th className="px-1 py-1.5 font-normal w-[88px] max-w-[88px]">
                      <div className="relative">
                        <input
                          type="date"
                          value={colFilters.dueDate}
                          onChange={(e) => setColFilters(prev => ({ ...prev, dueDate: e.target.value }))}
                          className="w-[84px] bg-background border border-border/60 rounded px-1 py-0.5 text-[10px] text-text focus:outline-none focus:border-primary transition-colors font-sans font-normal cursor-pointer"
                          style={{ colorScheme: 'light dark' }}
                        />
                        {colFilters.dueDate && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, dueDate: '' }))}
                            className="absolute right-1 top-1/2 -translate-y-1/2 text-muted hover:text-text bg-background"
                            title="Clear"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Delivered */}
                    <th className="px-1 py-1.5 font-normal w-[88px] max-w-[88px]">
                      <div className="relative">
                        <input
                          type="date"
                          value={colFilters.delivered}
                          onChange={(e) => setColFilters(prev => ({ ...prev, delivered: e.target.value }))}
                          className="w-[84px] bg-background border border-border/60 rounded px-1 py-0.5 text-[10px] text-text focus:outline-none focus:border-primary transition-colors font-sans font-normal cursor-pointer"
                        />
                        {colFilters.delivered && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, delivered: '' }))}
                            className="absolute right-1 top-1/2 -translate-y-1/2 text-muted hover:text-text bg-background"
                            title="Clear"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Final Status */}
                    <th className="px-1.5 py-1.5 font-normal w-[110px] max-w-[110px]">
                      <Dropdown
                        variant="inline"
                        value={colFilters.finalStatus}
                        onChange={(v) => setColFilters(prev => ({ ...prev, finalStatus: v }))}
                        className="w-[110px] text-[11px] h-6 px-1.5"
                        options={[
                          { value: 'all', label: 'All' },
                          { value: 'Completed', label: 'Delivered (All)' },
                          { value: 'Ahead', label: 'Delivered (Ahead)' },
                          { value: 'On-time', label: 'Delivered (On-time)' },
                          { value: 'Delay', label: 'Delivered (Delay)' },
                          { value: 'In-progress', label: 'WIP' },
                          { value: 'Hold', label: 'Hold' },
                          { value: 'Suspended', label: 'Suspended' },
                          { value: 'Revise', label: 'Revise' },
                          { value: 'Overdue', label: 'Overdue' },
                          { value: 'YTS', label: 'YTS' },
                        ]}
                      />
                    </th>
                    <th className="px-1.5 py-1.5 font-normal">
                      <Dropdown
                        variant="inline"
                        searchable
                        value={colFilters.bodAssignee}
                        onChange={(v) => setColFilters(prev => ({ ...prev, bodAssignee: v }))}
                        className="w-[95px] text-[11px] h-6 px-1.5"
                        options={[
                          { value: 'all', label: 'All' },
                          { value: 'unassigned', label: 'Unassigned' },
                          ...bodCustomerAssignees.map(a => ({ value: a.username, label: a.name })),
                        ]}
                      />
                    </th>
                    <th className="px-1.5 py-1.5 font-normal">
                      <Dropdown
                        variant="inline"
                        value={colFilters.reviewStatus}
                        onChange={(v) => setColFilters(prev => ({ ...prev, reviewStatus: v }))}
                        className="w-[90px] text-[11px] h-6 px-1.5"
                        options={[
                          { value: 'all', label: 'All' },
                          { value: 'WIP', label: 'WIP' },
                          { value: 'Revise', label: 'Revise' },
                          { value: 'Approved', label: 'Approved' },
                        ]}
                      />
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50">
                  {loading ? (
                    <tr>
                      <td colSpan={11} className="px-6 py-12 text-center">
                        <div className="flex flex-col items-center justify-center text-muted">
                          <Loader2 className="h-8 w-8 animate-spin mb-2 text-primary" />
                          <p>Loading report data...</p>
                        </div>
                      </td>
                    </tr>
                  ) : tableJobs.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="px-6 py-12 text-center text-muted">
                        No matching records found.
                      </td>
                    </tr>
                  ) : (
                    tableJobs.map((job) => {
                      const { finalStatus } = getJobStatuses(job)

                      const getStatusColor = (s: string) => {
                        if (s === 'Delivered (Ahead)' || s === 'Ahead') return 'bg-emerald-500/10 text-emerald-600 border-emerald-500/30 font-bold'
                        if (s === 'Delivered (On-time)' || s === 'On-time') return 'bg-blue-500/10 text-blue-600 border-blue-500/30 font-bold'
                        if (s === 'Delivered (Delay)' || s === 'Delay') return 'bg-rose-500/10 text-rose-600 border-rose-500/30 font-bold'
                        if (s === 'Completed') return 'bg-emerald-500/10 text-emerald-600 border-emerald-500/20 font-bold'
                        if (s === 'In-progress' || s === 'WIP') return 'bg-purple-500/10 text-purple-600 border-purple-500/20 font-bold'
                        if (s === 'Hold') return 'bg-[#E0F2FE] text-sky-900 border-sky-300 font-bold'
                        if (s === 'Revise') return 'bg-[#FCE4D6] text-[#9A3412] border-[#F8B88B] font-bold'
                        if (s === 'Overdue') return 'bg-red-500/10 text-red-600 border-red-500/20'
                        if (s === 'YTS') return 'bg-amber-50 text-amber-700 border-amber-200 font-bold'
                        return 'bg-muted/10 text-muted-foreground border-border/50'
                      }

                      const lastEmail = (() => {
                        const hist = Array.isArray((job as any).bod_assignee_history) ? (job as any).bod_assignee_history : []
                        let lastAssignedIdx = -1
                        let lastEmailIdx = -1
                        for (let i = 0; i < hist.length; i++) {
                          if (hist[i]?.assigned_at) lastAssignedIdx = i
                          if (hist[i]?.email_sent_at) lastEmailIdx = i
                        }
                        if (lastEmailIdx === -1 || lastEmailIdx < lastAssignedIdx) return null
                        const entry = hist[lastEmailIdx]
                        if (job.bod_assignee && entry?.assignee && entry.assignee !== job.bod_assignee) return null
                        return entry
                      })()

                      return (
                        <tr key={job.id} className="hover:bg-muted/5 transition-colors group">
                          <td className="px-2 py-3 whitespace-nowrap">
                            <div className="flex items-center gap-1.5 flex-nowrap">
                              {job.bod_review_status === 'WIP' && job.bod_assignee && !lastEmail && (
                                <input
                                  type="checkbox"
                                  checked={selectedReviewJobIds.includes(job.id)}
                                  onClick={(e) => e.stopPropagation()}
                                  onChange={(e) => {
                                    e.stopPropagation()
                                    setSelectedReviewJobIds(prev =>
                                      e.target.checked ? [...prev, job.id] : prev.filter(id => id !== job.id)
                                    )
                                  }}
                                  className="h-3.5 w-3.5 rounded border-border text-primary focus:ring-primary cursor-pointer shrink-0"
                                  title="Select for review email"
                                />
                              )}
                              <span className="font-sans text-[11px] font-medium text-text whitespace-nowrap" title={job.pdf_filename}>
                                {resolveBodJobIsbn(job) || '-'}
                              </span>
                            </div>
                          </td>
                          <td className="px-2 py-3 text-center">
                            {(() => {
                              const completed = isJobCompleted(job)
                              const suspended = Boolean(job.is_suspended) || job.status === 'Suspended'
                              const fastrackLocked = completed || suspended
                              return (
                                <div className="flex flex-col items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      if (fastrackLocked) return
                                      handleFastrackClick(e, job)
                                    }}
                                    disabled={fastrackLocked || togglingFastrackId === job.id}
                                    className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-[10px] font-bold border transition-all shadow-xs select-none ${fastrackLocked
                                      ? job.is_fastrack
                                        ? 'bg-amber-500/10 border-amber-500/30 text-amber-600/60 opacity-60 cursor-not-allowed'
                                        : 'bg-background/40 border-border/40 text-muted/50 opacity-50 cursor-not-allowed'
                                      : job.is_fastrack
                                        ? 'bg-amber-500/15 border-amber-500/50 text-amber-600 hover:bg-amber-500/25 ring-1 ring-amber-500/30 cursor-pointer'
                                        : 'bg-background/80 border-border/70 text-muted hover:text-text hover:border-border hover:bg-muted/30 cursor-pointer'
                                      }`}
                                    title={
                                      suspended
                                        ? "Job suspended — Fastrack status is locked"
                                        : completed
                                          ? "Job completed — Fastrack status is locked"
                                          : job.is_fastrack
                                            ? "Fastrack Enabled — Click to disable"
                                            : "Normal — Click to enable Fastrack and set target date"
                                    }
                                  >
                                    {togglingFastrackId === job.id ? (
                                      <Loader2 size={11} className="animate-spin text-amber-500" />
                                    ) : (
                                      <Zap size={11} className={job.is_fastrack ? "text-amber-500 fill-amber-500" : "text-muted/60"} />
                                    )}
                                    <span>{job.is_fastrack ? "Fastrack" : "Normal"}</span>
                                  </button>
                                </div>
                              )
                            })()}
                          </td>
                          <td className="px-2 py-3 text-[10px] text-muted text-center">
                            {job.pdf_page_count || '-'}
                          </td>
                          <td className="px-2 py-3 text-[10px] font-medium text-muted">
                            {job.pdf_type || '-'}
                          </td>
                          <td className="px-2 py-3 text-[10px] font-medium text-muted">
                            {job.pdf_language && job.pdf_language !== 'None' ? job.pdf_language : '-'}
                          </td>
                          <td className="px-2 py-3 text-[10px] text-muted whitespace-nowrap">
                            {job.created_at ? (
                              <div className="flex flex-col leading-tight">
                                <div className="flex items-center gap-1.5">
                                  <Calendar size={10} className="text-muted-foreground/60 shrink-0" />
                                  <span>{formatDate(job.created_at)}</span>
                                </div>
                                <span className="text-[9px] text-muted-foreground/80 pl-4">
                                  {formatDateTime(job.created_at).split(', ')[1] || ''}
                                </span>
                              </div>
                            ) : '-'}
                          </td>
                          <td className="px-2 py-3 text-[10px] text-muted whitespace-nowrap">
                            <div>
                              <div className="flex items-center gap-1.5">
                                <Calendar size={10} className="text-amber-500/80" />
                                <span>{job.due_date ? formatDate(job.due_date) : '-'}</span>
                              </div>
                              {job.is_fastrack && job.fastrack_requested_date && (
                                <div
                                  className="flex items-center gap-1 mt-0.5 text-[9px] font-semibold text-amber-600"
                                  title={`Requested completion date: ${formatDate(job.fastrack_requested_date)}`}
                                >
                                  <Clock size={8} className="shrink-0 text-amber-500" />
                                  <span>Fastrack: {formatDate(job.fastrack_requested_date)}</span>
                                </div>
                              )}
                            </div>
                          </td>
                          <td className="px-2 py-3 text-[10px] text-muted whitespace-nowrap">
                            {isJobCompleted(job) && getCompletedDate(job) ? (
                              <div className="flex items-center gap-1.5 text-emerald-600 font-medium">
                                <CheckCircle2 size={10} />
                                {formatDate(getCompletedDate(job))}
                              </div>
                            ) : (
                              '-'
                            )}
                          </td>
                          <td className="px-2 py-3 whitespace-nowrap">
                            <div className="flex items-center gap-2">
                              <div className="flex flex-col items-start gap-0.5">
                                <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-[10px] font-bold border shadow-sm ${getStatusColor(finalStatus)}`}>
                                  {(finalStatus === 'Delivered (Ahead)' || finalStatus === 'Ahead') && <CheckCircle2 size={10} className="mr-1 text-emerald-500" />}
                                  {(finalStatus === 'Delivered (On-time)' || finalStatus === 'On-time') && <CheckCircle2 size={10} className="mr-1 text-blue-500" />}
                                  {(finalStatus === 'Delivered (Delay)' || finalStatus === 'Delay') && <AlertCircle size={10} className="mr-1 text-rose-500" />}
                                  {finalStatus === 'Completed' && <CheckCircle2 size={10} className="mr-1 text-emerald-500" />}
                                  {(finalStatus === 'In-progress' || finalStatus === 'WIP') && <RefreshCw size={10} className="mr-1 animate-spin-slow" />}
                                  {finalStatus === 'Revise' && <RotateCcw size={10} className="mr-1 text-[#EA580C]" />}
                                  {finalStatus === 'Hold' && <PauseCircle size={10} className="mr-1 text-sky-600" />}
                                  {finalStatus === 'Overdue' && <AlertCircle size={10} className="mr-1" />}
                                  {finalStatus === 'In-progress' ? 'WIP' : finalStatus}
                                </span>
                                {finalStatus === 'YTS' && (
                                  <span className="text-[10px] font-medium text-amber-700 pl-0.5 leading-tight whitespace-normal break-words max-w-[115px]">
                                    {(job.pdf_size === 0 || job.file_size === 0 || job.is_empty_pdf)
                                      ? 'PDF is 0 KB. Please upload a valid PDF via FTP.'
                                      : (!job.pdf_filename || job.awaiting_pdf)
                                        ? 'PDF missing. Please provide it via FTP.'
                                        : 'CSV missing. Please provide it via FTP.'}
                                  </span>
                                )}
                              </div>
                              {job.revision && (
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation()
                                    setViewReviseJob(job)
                                  }}
                                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-mono font-bold bg-[#FCE4D6] hover:bg-[#F8B88B]/60 text-[#9A3412] border border-[#F8B88B]/60 shadow-xs transition-all cursor-pointer group/rev"
                                  title="Click to view revision info, correction reasons & attachments"
                                >
                                  <span>{job.revision}</span>
                                  <Info size={10} className="text-[#C2410C] opacity-75 group-hover/rev:opacity-100" />
                                </button>
                              )}
                              {job.status === 'Hold' && (
                                <button
                                  type="button"
                                  onClick={(e) => handleOpenHoldAnswerModal(e, job)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[10px] font-bold bg-sky-600 hover:bg-sky-700 text-white shadow-xs transition-all animate-pulse hover:animate-none"
                                  title="Click to review query and provide your response to resume job"
                                >
                                  <MessageSquare size={11} />
                                  <span>Query</span>
                                </button>
                              )}

                            </div>
                          </td>
                          <td className="px-1.5 py-3 text-[10px] font-medium text-text whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                            {(job.status === 'Hold' || isJobCompleted(job) || finalStatus === 'YTS') ? (
                              <Dropdown
                                variant="inline"
                                searchable
                                value={job.bod_assignee || ''}
                                onChange={async (val) => {
                                  try {
                                    await api.put(`/bod/jobs/${job.id}/bod-assignee`, { assignee: val })
                                    setReport(prev => prev.map(j => j.id === job.id ? { ...j, bod_assignee: val || null } : j))
                                    const assigneeName = bodCustomerAssignees.find(a => a.username === val)?.name || val
                                    const isbnLabel = resolveBodJobIsbn(job) || job.pdf_filename || `Job #${job.id}`
                                    toast.success(val ? `${isbnLabel} assigned to ${assigneeName}` : `${isbnLabel} unassigned`)
                                  } catch (err: any) {
                                    toast.error(err?.response?.data?.detail || 'Failed to update assignee')
                                  }
                                }}
                                className="h-7 px-1.5 text-[10px] min-w-[100px]"
                                options={[
                                  { value: '', label: 'Unassigned' },
                                  ...(() => {
                                    const jobLang = (job.pdf_language && job.pdf_language !== 'None' && job.pdf_language !== '-') ? job.pdf_language.trim().toLowerCase() : ''
                                    const langMatched = jobLang
                                      ? bodCustomerAssignees.filter(a => (a.languages || []).some(l => l.toLowerCase() === jobLang))
                                      : []
                                    const list = langMatched.length > 0 ? langMatched : bodCustomerAssignees
                                    return list.map(a => ({ value: a.username, label: a.name }))
                                  })(),
                                ]}
                              />
                            ) : (
                              <span className="text-muted">-</span>
                            )}
                          </td>
                          <td className="px-1.5 py-3 text-[10px] font-medium whitespace-nowrap">
                            {(() => {
                              const mailIcon = lastEmail ? <Mail size={10} className="shrink-0" /> : null
                              const mailTooltip = lastEmail ? (
                                <div className="pointer-events-none opacity-0 group-hover/mail:opacity-100 transition-opacity duration-150 absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 z-50 w-max max-w-[230px] rounded-lg bg-slate-900 text-white px-2.5 py-2 shadow-lg border border-slate-700/80 text-[10px] leading-relaxed whitespace-normal">
                                  <div className="flex items-center gap-1 font-semibold text-emerald-300 mb-0.5">
                                    <Mail size={10} />
                                    <span>Review Email Sent</span>
                                  </div>
                                  <div className="text-slate-200 truncate">{lastEmail.email_sent_to || 'Assignee'}</div>
                                  <div className="text-slate-400 text-[9px] mt-0.5">{new Date(lastEmail.email_sent_at).toLocaleString()}</div>
                                  <div className="absolute top-full left-1/2 -translate-x-1/2 -mt-px border-4 border-transparent border-t-slate-900" />
                                </div>
                              ) : null

                              if (isJobCompleted(job)) {
                                return (
                                  <div className="flex items-center gap-1.5">
                                    <div className="relative group/mail inline-flex">
                                      <span
                                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold border ${job.bod_review_status === 'Approved'
                                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                          : job.bod_review_status === 'Revise'
                                            ? 'bg-[#FCE4D6] text-[#9A3412] border-[#F8B88B]'
                                            : 'bg-amber-50 text-amber-700 border-amber-200'
                                          }`}
                                      >
                                        {job.bod_review_status || '-'}
                                        {mailIcon}
                                      </span>
                                      {mailTooltip}
                                    </div>
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation()
                                        const params = new URLSearchParams({
                                          pdfUrl: `/bod/jobs/${job.id}/download-pdf`,
                                          epubUrl: `/bod/jobs/${job.id}/download-epub`,
                                          downloadUrl: `/bod/jobs/${job.id}/download-package`,
                                          coverUrl: `/bod/jobs/${job.id}/download-cover`,
                                          title: job.isbn || job.project_name || `Job #${job.id}`,
                                          backUrl: '/bod/report?tab=table',
                                        })
                                        window.open(`/bod/viewer?${params.toString()}`, '_blank', 'noopener,noreferrer')
                                      }}
                                      className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md text-[10px] font-bold bg-indigo-50 hover:bg-indigo-100 text-indigo-700 border border-indigo-200 shadow-xs transition-all cursor-pointer"
                                      title="Open PDF vs EPUB Viewer"
                                    >
                                      <Eye size={10} />
                                      <span>View</span>
                                    </button>
                                    {job.bod_review_status !== 'Approved' && (
                                      <>
                                        <button
                                          type="button"
                                          onClick={(e) => {
                                            e.stopPropagation()
                                            setApproveModalJob(job)
                                            setApproveNotes('')
                                          }}
                                          className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md text-[10px] font-bold bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200 shadow-xs transition-all cursor-pointer"
                                          title="Approve delivered book"
                                        >
                                          <CheckCircle2 size={10} />
                                          <span>Approve</span>
                                        </button>
                                        <button
                                          type="button"
                                          onClick={(e) => handleOpenReopenModal(e, job)}
                                          className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md text-[10px] font-bold bg-[#FCE4D6] hover:bg-[#F8B88B]/40 text-[#9A3412] border border-[#F8B88B] shadow-xs transition-all cursor-pointer"
                                          title="Reopen completed job for correction / revise"
                                        >
                                          <RotateCcw size={10} className="text-[#C2410C]" />
                                          <span>Revise</span>
                                        </button>
                                      </>
                                    )}
                                  </div>
                                )
                              }
                              if (job.bod_review_status === 'Revise') {
                                return (
                                  <div className="relative group/mail inline-flex">
                                    <span
                                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold border bg-[#FCE4D6] text-[#9A3412] border-[#F8B88B]"
                                    >
                                      Revise
                                      {mailIcon}
                                    </span>
                                    {mailTooltip}
                                  </div>
                                )
                              }
                              return <span className="text-muted">-</span>
                            })()}
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        )}
      </div>

      {/* Fastrack Management Modal */}
      {fastrackModalJob && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4 animate-in fade-in duration-150">
          <div className="bg-card w-full max-w-sm rounded-xl shadow-2xl border border-border flex flex-col p-5 gap-4">
            <div className="flex items-center justify-between border-b border-border/60 pb-3">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-amber-500/15 text-amber-600">
                  <Zap size={16} className="fill-amber-500 text-amber-500" />
                </div>
                <div>
                  <h3 className="font-bold text-text text-sm m-0">
                    {fastrackModalJob.is_fastrack ? 'Manage Fastrack' : 'Enable Fastrack'}
                  </h3>
                  <p className="text-[10px] text-muted m-0 truncate max-w-[200px]" title={resolveBodJobIsbn(fastrackModalJob) || fastrackModalJob.pdf_filename}>
                    {resolveBodJobIsbn(fastrackModalJob) || fastrackModalJob.pdf_filename}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setFastrackModalJob(null)}
                className="text-muted hover:text-text transition-colors p-1 rounded-md"
              >
                <X size={16} />
              </button>
            </div>

            <form onSubmit={submitFastrackEnable} className="flex flex-col gap-4">
              <div className="bg-muted/30 border border-border/60 rounded-lg p-2.5 text-xs text-muted flex flex-col gap-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-text">Current Status:</span>
                  <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${fastrackModalJob.is_fastrack
                    ? 'bg-amber-500/20 text-amber-600 border border-amber-500/40'
                    : 'bg-muted text-muted-foreground'
                    }`}>
                    {fastrackModalJob.is_fastrack ? 'Fastrack Active' : 'Normal Priority'}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-text">Current Due Date:</span>
                  <span className="font-mono text-amber-600 font-bold">
                    {fastrackModalJob.due_date ? formatDate(fastrackModalJob.due_date) : 'No due date set'}
                  </span>
                </div>
                {fastrackModalJob.is_fastrack && fastrackModalJob.fastrack_requested_date && (
                  <div className="flex items-center justify-between border-t border-border/40 pt-1">
                    <span className="font-semibold text-text">Expected Date:</span>
                    <span className="font-mono text-emerald-600 font-bold">
                      {formatDate(fastrackModalJob.fastrack_requested_date)}
                    </span>
                  </div>
                )}
                <p className="text-[10px] text-muted-foreground m-0">
                  {fastrackModalJob.is_fastrack
                    ? "Update the expected completion date or turn off Fastrack to return to standard priority."
                    : "Specify when you need this job completed by (must be on or before the current due date)."}
                </p>
              </div>

              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-bold text-text flex items-center gap-1">
                  <Calendar size={12} className="text-amber-500" />
                  Expected Completion Date
                </label>
                <input
                  type="date"
                  required
                  value={fastrackExpectedDate}
                  max={(() => {
                    const parsed = parseUtcDate(fastrackModalJob.due_date)
                    return parsed ? parsed.toISOString().slice(0, 10) : undefined
                  })()}
                  onChange={(e) => setFastrackExpectedDate(e.target.value)}
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-xs text-text focus:outline-none focus:ring-2 focus:ring-amber-500/20 focus:border-amber-500 transition-all shadow-xs"
                  style={{ colorScheme: 'light dark' }}
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-bold text-text flex items-center justify-between">
                  <span>Reason / Note <span className="text-[10px] text-muted font-normal">(optional)</span></span>
                </label>
                <input
                  type="text"
                  placeholder={fastrackModalJob.is_fastrack ? "e.g., Client requested deadline adjustment" : "e.g., Priority customer request"}
                  value={fastrackReason}
                  onChange={(e) => setFastrackReason(e.target.value)}
                  className="w-full px-3 py-2 bg-background border border-border rounded-lg text-xs text-text placeholder:text-muted/60 focus:outline-none focus:ring-2 focus:ring-amber-500/20 focus:border-amber-500 transition-all shadow-xs"
                />
              </div>

              <div className="pt-2 flex items-center justify-between gap-2 border-t border-border/60">
                {fastrackModalJob.is_fastrack ? (
                  <button
                    type="button"
                    onClick={handleTurnOffFastrack}
                    disabled={savingFastrack}
                    className="px-2.5 py-1.5 bg-rose-500/10 hover:bg-rose-500/20 text-rose-600 border border-rose-500/30 font-semibold rounded-lg transition-colors text-xs flex items-center gap-1 shadow-xs disabled:opacity-50"
                    title="Turn off Fastrack and return job to normal priority"
                  >
                    {savingFastrack && <Loader2 size={11} className="animate-spin" />}
                    Turn Off Fastrack
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => setFastrackModalJob(null)}
                    disabled={savingFastrack}
                    className="px-3 py-1.5 bg-background border border-border hover:bg-muted/50 text-text font-semibold rounded-lg transition-colors text-xs"
                  >
                    Cancel
                  </button>
                )}

                <div className="flex items-center gap-2 ml-auto">
                  {fastrackModalJob.is_fastrack && (
                    <button
                      type="button"
                      onClick={() => setFastrackModalJob(null)}
                      disabled={savingFastrack}
                      className="px-2.5 py-1.5 bg-background border border-border hover:bg-muted/50 text-text font-semibold rounded-lg transition-colors text-xs"
                    >
                      Cancel
                    </button>
                  )}
                  <button
                    type="submit"
                    disabled={savingFastrack || !fastrackExpectedDate}
                    className="px-3.5 py-1.5 bg-amber-500 hover:bg-amber-600 text-white font-bold rounded-lg transition-colors flex items-center gap-1.5 text-xs shadow-xs disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {savingFastrack && <Loader2 size={12} className="animate-spin" />}
                    {fastrackModalJob.is_fastrack ? "Update Date" : "Confirm & Enable Fastrack"}
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}
      {/* Customer Hold Query Answer Modal */}
      {holdAnswerJob && (() => {
        const tickets = openHoldTickets(holdAnswerJob)
        const total = tickets.length
        return (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-150">
            <div className="bg-card w-full max-w-2xl max-h-[90vh] rounded-xl shadow-2xl border border-border flex flex-col">
              {/* Header */}
              <div className="flex items-start justify-between gap-3 p-5 border-b border-border/60">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="p-2 rounded-lg bg-[#E0F2FE] text-sky-800 shrink-0">
                    <MessageSquare size={18} className="text-sky-600" />
                  </div>
                  <div className="min-w-0">
                    <h3 className="font-bold text-text text-sm m-0">Customer Support Queries</h3>
                    <p className="text-[11px] text-muted m-0 truncate" title={holdAnswerJob.pdf_filename}>
                      {resolveBodJobIsbn(holdAnswerJob) || holdAnswerJob.pdf_filename}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setHoldAnswerJob(null)}
                  className="text-muted hover:text-text transition-colors p-1 rounded-md shrink-0"
                  aria-label="Close"
                >
                  <X size={16} />
                </button>
              </div>

              {/* Summary (only shown when multiple queries are open) */}
              {total > 1 && (
                <div className="px-5 py-3 bg-sky-50 border-b border-sky-200 text-xs text-sky-900">
                  <span className="font-bold">{total} queries are open.</span>{' '}
                  Respond to each query below. You can respond to them in any order. Each query is resolved when you submit your response.
                </div>
              )}

              {/* Query list */}
              <div className="flex-1 overflow-y-auto p-5 space-y-4">
                {tickets.map((ticket: any, idx: number) => {
                  const draft = holdDrafts[ticket.id] || { text: '', files: [] }
                  const isSubmitting = submittingTicketId === ticket.id
                  return (
                    <div key={ticket.id} className="border border-sky-200 rounded-lg p-4 space-y-3 bg-background">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-sky-900 uppercase tracking-wider">
                          {total === 1 ? 'Query' : `Query ${idx + 1} of ${total}`}
                          {(ticket.title || ticket.query_title) && (
                            <span className="normal-case font-semibold text-text ml-1.5">— {ticket.title || ticket.query_title}</span>
                          )}
                        </span>
                        <span className="text-[10px] text-muted">
                          {ticket.created_at ? formatDateTime(ticket.created_at) : ''}
                        </span>
                      </div>

                      <div className="text-xs text-text whitespace-pre-wrap bg-card p-3 rounded border border-border/60 leading-relaxed">
                        {(ticket.finding || ticket.customer_question) ? (
                          <div>{ticket.finding || ticket.customer_question}</div>
                        ) : (
                          <div>{ticket.query_reason || 'Waiting for customer clarification.'}</div>
                        )}
                      </div>

                      {ticket.attachments && ticket.attachments.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {ticket.attachments.map((att: any, aIdx: number) => (
                            <a
                              key={aIdx}
                              href={`/api/v2/bod/jobs/${holdAnswerJob.id}/hold-attachments/${ticket.id}/${encodeURIComponent(att.saved_filename || att.filename)}`}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-card border border-border text-primary hover:underline shadow-xs"
                            >
                              <Paperclip size={10} className="text-amber-500" />
                              <span className="truncate max-w-[160px]">{att.filename}</span>
                            </a>
                          ))}
                        </div>
                      )}

                      <div className="flex flex-col gap-1.5">
                        <label className="text-xs font-bold text-text">
                          {total === 1 ? 'Your response for Query' : `Your response for Query ${idx + 1}`} <span className="text-rose-500">*</span>
                        </label>
                        <textarea
                          rows={3}
                          placeholder="Provide your response or instruction for this query..."
                          value={draft.text}
                          disabled={isSubmitting}
                          onChange={(e) => setDraftText(ticket.id, e.target.value)}
                          className="w-full p-2.5 bg-card border border-border rounded-lg text-xs text-text placeholder:text-muted/60 focus:outline-none focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 transition-all resize-y shadow-xs"
                        />
                      </div>

                      <div className="flex flex-col gap-1.5">
                        <label className="text-[11px] font-semibold text-muted flex items-center gap-1">
                          <Paperclip size={11} className="text-amber-500" />
                          Attach reference file (optional)
                        </label>
                        <input
                          type="file"
                          id={`customer-hold-files-${ticket.id}`}
                          multiple
                          accept="image/*,.pdf,.xlsx,.xls,.csv,.doc,.docx"
                          disabled={isSubmitting}
                          onChange={(e) => {
                            if (e.target.files) {
                              addDraftFiles(ticket.id, Array.from(e.target.files))
                              e.target.value = ''
                            }
                          }}
                          className="hidden"
                        />
                        <label
                          htmlFor={`customer-hold-files-${ticket.id}`}
                          className="cursor-pointer self-start text-[11px] font-semibold text-emerald-600 hover:underline"
                        >
                          Click to attach file
                        </label>
                        {draft.files.length > 0 && (
                          <div className="flex flex-wrap gap-1.5">
                            {draft.files.map((file, fIdx) => (
                              <span key={fIdx} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-muted/20 text-[10px] text-text border border-border">
                                <File size={10} className="text-muted" />
                                <span className="truncate max-w-[160px]">{file.name}</span>
                                <button
                                  type="button"
                                  onClick={() => removeDraftFile(ticket.id, fIdx)}
                                  disabled={isSubmitting}
                                  className="text-muted hover:text-rose-500"
                                  aria-label="Remove file"
                                >
                                  <X size={10} />
                                </button>
                              </span>
                            ))}
                          </div>
                        )}
                      </div>

                      <div className="flex justify-end pt-1">
                        <button
                          type="button"
                          onClick={() => submitTicketAnswer(holdAnswerJob, ticket)}
                          disabled={isSubmitting || !draft.text.trim() || submittingTicketId !== null}
                          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-bold bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                        >
                          {isSubmitting ? <Loader2 size={13} className="animate-spin" /> : <CheckCircle size={13} />}
                          {total === 1 ? 'Submit response for Query' : `Submit response for Query ${idx + 1}`}
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>

              {/* Footer */}
              <div className="flex justify-end px-5 py-3 border-t border-border/60">
                <button
                  type="button"
                  onClick={() => setHoldAnswerJob(null)}
                  className="px-4 py-2 rounded-lg text-xs font-semibold border border-border text-text hover:bg-accent"
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        )
      })()}

      {/* Reopen / Revise Job Modal for Customer */}
      {reopenModalJob && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setReopenModalJob(null)} />
          <div className="relative bg-card rounded-xl shadow-2xl w-full max-w-lg flex flex-col border border-border animate-in fade-in zoom-in-95 duration-150">
            <div className="px-6 py-4 border-b border-border flex justify-between items-center bg-[#FCE4D6]/50 rounded-t-xl">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-[#FCE4D6] text-[#C2410C]">
                  <RotateCcw size={18} className="text-[#EA580C]" />
                </div>
                <div>
                  <h2 className="text-base font-bold text-[#7C2D12] m-0">
                    Reopen Job for Revision
                  </h2>
                  <p className="text-[10px] text-muted m-0 truncate max-w-[260px]" title={resolveBodJobIsbn(reopenModalJob) || reopenModalJob.pdf_filename}>
                    {resolveBodJobIsbn(reopenModalJob) || reopenModalJob.pdf_filename}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setReopenModalJob(null)}
                className="text-muted hover:text-text transition-colors p-1 rounded-md"
              >
                <X size={18} />
              </button>
            </div>

            <form onSubmit={submitReopenJob}>
              <div className="p-6 space-y-4 max-h-[65vh] overflow-y-auto">
                <div className="flex items-center justify-between gap-2">
                  <label className="block text-xs font-bold uppercase tracking-wider text-muted">
                    Revise Points / Issues <span className="text-rose-500">*</span>
                  </label>
                  <span className="text-[10px] font-medium text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded">
                    Draft auto-saved
                  </span>
                </div>

                <div className="space-y-3">
                  {reopenPoints.map((pt, pIdx) => (
                    <div key={pIdx} className="p-3.5 rounded-lg border border-border bg-background space-y-2.5">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-bold text-[#9A3412]">Issue #{pIdx + 1}</span>
                        {reopenPoints.length > 1 && (
                          <button
                            type="button"
                            onClick={() => setReopenPoints(prev => prev.filter((_, i) => i !== pIdx))}
                            className="text-[11px] text-rose-500 hover:underline cursor-pointer"
                          >
                            Remove
                          </button>
                        )}
                      </div>
                      <textarea
                        rows={2}
                        required
                        placeholder={`Describe issue #${pIdx + 1}...`}
                        value={pt.description}
                        onChange={(e) => {
                          const val = e.target.value
                          setReopenPoints(prev => prev.map((item, i) => i === pIdx ? { ...item, description: val } : item))
                        }}
                        className="w-full p-2.5 bg-card border border-border rounded-lg text-xs text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-[#F8B88B]/40 focus:border-[#F8B88B] resize-y"
                      />
                      <div>
                        <input
                          type="file"
                          id={`reopen-pt-file-${pIdx}`}
                          multiple
                          accept="image/*,.pdf,.txt,.xlsx,.xls,.csv,.doc,.docx"
                          onChange={async (e) => {
                            if (e.target.files && reopenModalJob?.id) {
                              const newFiles = Array.from(e.target.files)
                              e.target.value = ''
                              for (const f of newFiles) {
                                try {
                                  const fd = new FormData()
                                  fd.append('file', f)
                                  const { data } = await api.post(`/bod/jobs/${reopenModalJob.id}/reopen-draft/upload`, fd, {
                                    headers: { 'Content-Type': 'multipart/form-data' },
                                  })
                                  setReopenPoints(prev => prev.map((item, i) => i === pIdx ? {
                                    ...item,
                                    draftAttachments: [...(item.draftAttachments || []), { filename: data.filename, saved_filename: data.saved_filename }],
                                  } : item))
                                } catch {
                                  setReopenPoints(prev => prev.map((item, i) => i === pIdx ? { ...item, files: [...item.files, f] } : item))
                                }
                              }
                            }
                          }}
                          className="hidden"
                        />
                        <label
                          htmlFor={`reopen-pt-file-${pIdx}`}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-semibold border border-dashed border-border bg-accent/20 hover:bg-accent/40 text-muted hover:text-text cursor-pointer"
                        >
                          <Paperclip size={12} className="text-[#EA580C]" />
                          <span>Attach files (.txt, .pdf, img)</span>
                        </label>
                        {((pt.draftAttachments && pt.draftAttachments.length > 0) || pt.files.length > 0) && (
                          <div className="mt-2 space-y-1">
                            {(pt.draftAttachments || []).map((att, aIdx) => (
                              <div key={`draft-${aIdx}`} className="flex items-center justify-between gap-2 px-2 py-1 rounded bg-muted/20 text-[11px]">
                                <span className="truncate max-w-[240px] text-text">{att.filename}</span>
                                <button
                                  type="button"
                                  onClick={() => setReopenPoints(prev => prev.map((item, i) => i === pIdx ? { ...item, draftAttachments: (item.draftAttachments || []).filter((_, ai) => ai !== aIdx) } : item))}
                                  className="text-rose-500 hover:text-rose-700 cursor-pointer"
                                >
                                  <X size={12} />
                                </button>
                              </div>
                            ))}
                            {pt.files.map((file, fIdx) => (
                              <div key={fIdx} className="flex items-center justify-between gap-2 px-2 py-1 rounded bg-muted/20 text-[11px]">
                                <span className="truncate max-w-[240px] text-text">{file.name}</span>
                                <button
                                  type="button"
                                  onClick={() => setReopenPoints(prev => prev.map((item, i) => i === pIdx ? { ...item, files: item.files.filter((_, fi) => fi !== fIdx) } : item))}
                                  className="text-rose-500 hover:text-rose-700 cursor-pointer"
                                >
                                  <X size={12} />
                                </button>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
                <button
                  type="button"
                  disabled={!reopenPoints.length || !reopenPoints[reopenPoints.length - 1].description.trim()}
                  onClick={() => setReopenPoints(prev => [...prev, { description: '', files: [] }])}
                  className="w-full py-2 rounded-lg text-xs font-bold bg-[#FCE4D6]/60 hover:bg-[#FCE4D6] text-[#9A3412] border border-dashed border-[#F8B88B] transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                  title={!reopenPoints.length || !reopenPoints[reopenPoints.length - 1].description.trim() ? 'Fill the current issue before adding another' : 'Add another issue'}
                >
                  + Add Issue
                </button>
              </div>

              <div className="px-6 py-4 border-t border-border flex justify-end gap-3 bg-muted/5 rounded-b-xl">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setReopenModalJob(null)}
                  disabled={submittingReopen}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  disabled={submittingReopen || reopenPoints.every(p => !p.description.trim())}
                  className="bg-[#EA580C] hover:bg-[#C2410C] text-white min-w-[130px]"
                >
                  {submittingReopen ? (
                    <span className="flex items-center gap-2"><Loader2 size={16} className="animate-spin" /> Submitting...</span>
                  ) : (
                    <span className="flex items-center gap-1.5"><RotateCcw size={14} /> Submit Revise to QC</span>
                  )}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* View Revise Information Modal for Customer */}
      {viewReviseJob && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setViewReviseJob(null)} />
          <div className="relative bg-card rounded-xl shadow-2xl w-full max-w-lg max-h-[85vh] flex flex-col border border-border animate-in fade-in zoom-in-95 duration-150">
            <div className="px-6 py-4 border-b border-border flex justify-between items-center bg-[#FCE4D6]/50 rounded-t-xl shrink-0">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-[#FCE4D6] text-[#C2410C]">
                  <RotateCcw size={18} className="text-[#EA580C]" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-base font-bold text-[#7C2D12] m-0">
                      Revision Details
                    </h2>
                    {viewReviseJob.revision && (
                      <span className="font-mono text-[10px] font-bold px-2 py-0.5 rounded bg-[#FCE4D6] text-[#9A3412] border border-[#F8B88B]">
                        {viewReviseJob.revision}
                      </span>
                    )}
                  </div>
                  <p className="text-[10px] text-muted m-0 truncate max-w-[280px]" title={viewReviseJob.pdf_filename}>
                    {resolveBodJobIsbn(viewReviseJob) || viewReviseJob.pdf_filename}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setViewReviseJob(null)}
                className="text-muted hover:text-text transition-colors p-1 rounded-md"
              >
                <X size={18} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 custom-scrollbar space-y-4">
              {viewReviseJob.reopen_history && Array.isArray(viewReviseJob.reopen_history) && viewReviseJob.reopen_history.length > 0 ? (
                <div className="space-y-3">
                  {[...viewReviseJob.reopen_history].reverse().map((record: any, idx: number) => (
                    <div
                      key={idx}
                      className="bg-background border border-[#F8B88B]/60 rounded-xl p-3.5 space-y-3 ring-1 ring-[#FCE4D6]/50 shadow-xs"
                    >
                      <div className="flex items-center justify-between gap-2 border-b border-border/50 pb-2">
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] font-bold font-mono px-2 py-0.5 rounded bg-[#FCE4D6] border border-[#F8B88B] text-[#9A3412]">
                            {record.revision || `R${viewReviseJob.reopen_history.length - idx}`}
                          </span>
                          <span className="text-[10px] font-semibold text-muted">
                            Current Stage: <strong className="text-text">{viewReviseJob.current_stage || viewReviseJob.current_stage_name || 'QC'}{viewReviseJob.status === 'Hold' ? ' (Hold)' : ''}</strong>
                          </span>
                        </div>
                        <span className="text-[10px] text-muted font-mono">
                          {record.reopened_at ? fmtUtcDateTime(record.reopened_at) : '-'}
                        </span>
                      </div>

                      {record.points && Array.isArray(record.points) && record.points.length > 0 ? (
                        <div className="space-y-2">
                          <div className="flex items-center justify-between">
                            <p className="text-[10px] font-bold uppercase tracking-wider text-muted m-0">
                              Revise Points ({record.points.filter((p: any) => p.status === 'fixed').length} / {record.points.length} Fixed)
                            </p>
                            <p className="text-[10px] text-muted m-0">
                              Submitted by <strong className="text-text/90">{record.reopened_by || 'Customer'}</strong>
                            </p>
                          </div>
                          <div className="space-y-2">
                            {record.points.map((pt: any, ptIdx: number) => (
                              <div key={pt.id || ptIdx} className="p-2.5 rounded-lg border border-border bg-background space-y-1.5 text-xs">
                                <div className="flex items-center gap-1.5">
                                  <span className="font-bold text-text">#{ptIdx + 1}</span>
                                  <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${pt.status === 'fixed' ? 'bg-emerald-500/15 text-emerald-700' : 'bg-amber-500/15 text-amber-700'}`}>
                                    {pt.status === 'fixed' ? 'Fixed' : 'Open'}
                                  </span>
                                </div>
                                <p className="m-0 text-text break-words whitespace-pre-wrap">{pt.description}</p>
                                {pt.fix_note && (
                                  <p className="m-0 text-[11px] text-emerald-700 bg-emerald-500/10 px-2 py-1 rounded">
                                    Note: {pt.fix_note}
                                  </p>
                                )}
                                {pt.fixed_by && (
                                  <p className="m-0 text-[10px] text-muted">
                                    Fixed by {pt.fixed_by} {pt.fixed_at ? `on ${fmtUtcDateTime(pt.fixed_at)}` : ''}
                                  </p>
                                )}
                                {Array.isArray(pt.attachments) && pt.attachments.length > 0 && (
                                  <div className="flex flex-wrap gap-1.5 pt-1 border-t border-border/40">
                                    {pt.attachments.map((att: any, aIdx: number) => (
                                      <a
                                        key={aIdx}
                                        href={`/api/v2/bod/jobs/${viewReviseJob.id}/reopen-attachments/${record.revision}/${encodeURIComponent(att.saved_filename || att.filename)}`}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="inline-flex items-center gap-1 px-2 py-1 rounded bg-card border border-border hover:border-[#F8B88B] text-[11px] text-text no-underline"
                                      >
                                        <Paperclip size={10} className="text-[#EA580C] shrink-0" />
                                        <span className="truncate max-w-[180px]">{att.filename}</span>
                                      </a>
                                    ))}
                                  </div>
                                )}
                              </div>
                            ))}
                          </div>
                        </div>
                      ) : (
                        <div className="space-y-1">
                          <p className="text-[10px] font-bold uppercase tracking-wider text-muted m-0">Correction Reason / Request</p>
                          <p className="text-xs text-text leading-relaxed bg-accent/40 p-2.5 rounded border border-border/40 m-0 break-words font-sans whitespace-pre-wrap">
                            {record.reason}
                          </p>
                          <p className="text-[10px] text-muted m-0 pt-0.5">
                            Submitted by <strong className="text-text/90">{record.reopened_by || 'Customer'}</strong>
                          </p>
                        </div>
                      )}

                      {/* Attached Files (only when no structured points) */}
                      {(!record.points || record.points.length === 0) && record.attachments && Array.isArray(record.attachments) && record.attachments.length > 0 && (
                        <div className="space-y-1.5 pt-1 border-t border-border/40">
                          <p className="text-[10px] font-bold uppercase tracking-wider text-muted m-0 flex items-center gap-1">
                            <Paperclip size={11} className="text-[#EA580C]" />
                            Attached Files ({record.attachments.length})
                          </p>
                          <div className="space-y-1.5">
                            {record.attachments.map((att: any, aIdx: number) => {
                              const rev = record.revision
                              const downloadUrl = `/api/v2/bod/jobs/${viewReviseJob.id}/reopen-attachments/${rev}/${encodeURIComponent(att.saved_filename || att.filename)}`
                              const ext = (att.filename || '').split('.').pop()?.toLowerCase()
                              const isImg = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(ext)
                              const isPdf = ext === 'pdf'
                              const isViewable = isImg || isPdf || ext === 'txt'
                              const isSheet = ['xlsx', 'xls', 'csv'].includes(ext)

                              return (
                                <a
                                  key={aIdx}
                                  href={downloadUrl}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  {...(!isViewable ? { download: att.filename } : {})}
                                  className="flex items-center justify-between gap-2 p-2 rounded-lg bg-background border border-border hover:border-[#F8B88B] hover:bg-[#FCE4D6]/20 transition-all group/att"
                                >
                                  <div className="flex items-center gap-2 min-w-0">
                                    <div className="p-1 rounded bg-[#FCE4D6]/50 text-[#C2410C] shrink-0">
                                      {isImg ? <ImageIcon size={13} /> : isSheet ? <FileSpreadsheet size={13} /> : <FileText size={13} />}
                                    </div>
                                    <div className="min-w-0">
                                      <p className="text-xs font-medium text-text group-hover/att:text-[#C2410C] truncate m-0">
                                        {att.filename}
                                      </p>
                                      {att.size ? (
                                        <p className="text-[10px] text-muted m-0">
                                          {(att.size / 1024).toFixed(1)} KB
                                        </p>
                                      ) : null}
                                    </div>
                                  </div>
                                  <Download size={13} className="text-muted group-hover/att:text-[#C2410C] shrink-0" />
                                </a>
                              )
                            })}
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-center py-8 text-muted text-xs">
                  No revision history records found for this job.
                </div>
              )}
            </div>

            <div className="px-6 py-3.5 border-t border-border flex justify-end bg-muted/5 rounded-b-xl shrink-0">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setViewReviseJob(null)}
              >
                Close
              </Button>
            </div>
          </div>
        </div>
      )}
      {/* Review Email Preview Modal */}
      {bulkAssignModalOpen && (() => {
        const assignableJobs = tableJobs.filter(j => {
          const st = String(j.status || '')
          return st === 'Delivered' || st === 'YTS' || st === 'Hold' || st === 'Query' || isJobCompleted(j)
        })
        const availableLangs = Array.from(new Set(
          assignableJobs.map(j => String(j.pdf_language || '').trim()).filter(Boolean)
        )).sort()
        const jobsForLangAll = bulkAssignLang
          ? assignableJobs.filter(j => String(j.pdf_language || '').trim().toLowerCase() === bulkAssignLang.toLowerCase())
          : []
        const availableStatuses = Array.from(new Set(
          jobsForLangAll.map(j => String(j.status || '').trim()).filter(Boolean)
        )).sort()
        const jobsForLang = bulkAssignStatus
          ? jobsForLangAll.filter(j => String(j.status || '').trim().toLowerCase() === bulkAssignStatus.toLowerCase())
          : []
        const langMatchedAssignees = bulkAssignLang
          ? bodCustomerAssignees.filter(a =>
            Array.isArray(a.languages) &&
            a.languages.some(l => l.trim().toLowerCase() === bulkAssignLang.toLowerCase())
          )
          : []
        const assigneeOptions = langMatchedAssignees.length > 0 ? langMatchedAssignees : bodCustomerAssignees
        const allLangSelected = jobsForLang.length > 0 && jobsForLang.every(j => bulkAssignSelectedIds.includes(j.id))

        return (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4" onClick={() => setBulkAssignModalOpen(false)}>
            <div className="bg-card border border-border rounded-xl shadow-xl w-full max-w-xl overflow-hidden" onClick={(e) => e.stopPropagation()}>
              <div className="px-5 py-3.5 border-b border-border flex items-center justify-between bg-muted/20">
                <h3 className="text-sm font-bold text-text">Group Assignee</h3>
                <button
                  type="button"
                  onClick={() => setBulkAssignModalOpen(false)}
                  className="text-muted hover:text-text cursor-pointer"
                >
                  <X size={16} />
                </button>
              </div>
              <div className="p-5 space-y-4 max-h-[75vh] overflow-y-auto">
                <div>
                  <label className="block text-[11px] font-semibold text-muted uppercase tracking-wider mb-1.5">
                    1. Select Language
                  </label>
                  <Dropdown
                    value={bulkAssignLang}
                    onChange={(val) => {
                      setBulkAssignLang(val)
                      setBulkAssignStatus('')
                      setBulkAssignSelectedIds([])
                      setBulkAssignAssignee('')
                    }}
                    placeholder="-- Select Language --"
                    options={availableLangs.map(lang => ({ value: lang, label: lang }))}
                    className="w-full"
                  />
                </div>

                {bulkAssignLang && (
                  <div>
                    <label className="block text-[11px] font-semibold text-muted uppercase tracking-wider mb-1.5">
                      2. Select Status
                    </label>
                    <Dropdown
                      value={bulkAssignStatus}
                      onChange={(val) => {
                        setBulkAssignStatus(val)
                        setBulkAssignSelectedIds([])
                      }}
                      placeholder="-- Select Status --"
                      options={availableStatuses.map(st => ({ value: st, label: st }))}
                      className="w-full"
                    />
                  </div>
                )}

                {bulkAssignLang && bulkAssignStatus && (
                  <div>
                    <div className="flex items-center justify-between mb-1.5">
                      <label className="text-[11px] font-semibold text-muted uppercase tracking-wider">
                        3. Select Jobs ({bulkAssignSelectedIds.length} / {jobsForLang.length})
                      </label>
                      {jobsForLang.length > 0 && (
                        <div className="flex items-center gap-3">
                          <button
                            type="button"
                            onClick={() => {
                              const unassignedIds = jobsForLang.filter(j => !j.bod_assignee).map(j => j.id)
                              setBulkAssignSelectedIds(unassignedIds)
                            }}
                            className="text-[11px] font-semibold text-primary hover:underline cursor-pointer"
                          >
                            Select Unassigned
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              if (allLangSelected) {
                                setBulkAssignSelectedIds([])
                              } else {
                                setBulkAssignSelectedIds(jobsForLang.map(j => j.id))
                              }
                            }}
                            className="text-[11px] font-semibold text-primary hover:underline cursor-pointer"
                          >
                            {allLangSelected ? 'Unselect All' : 'Select All'}
                          </button>
                        </div>
                      )}
                    </div>
                    <div className="border border-border rounded-lg max-h-48 overflow-y-auto divide-y divide-border/50 bg-background">
                      {jobsForLang.length === 0 ? (
                        <div className="p-3 text-xs text-muted text-center">No assignable jobs for {bulkAssignLang}</div>
                      ) : (
                        jobsForLang.map(j => {
                          const checked = bulkAssignSelectedIds.includes(j.id)
                          const assigneeLabel = j.bod_assignee
                            ? (bodCustomerAssignees.find(a => a.username === j.bod_assignee)?.name || j.bod_assignee)
                            : 'Unassigned'
                          return (
                            <label key={j.id} className="flex items-center gap-2.5 px-3 py-2 hover:bg-muted/20 cursor-pointer text-xs">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) => {
                                  setBulkAssignSelectedIds(prev =>
                                    e.target.checked ? [...prev, j.id] : prev.filter(id => id !== j.id)
                                  )
                                }}
                                className="h-3.5 w-3.5 rounded border-border text-primary focus:ring-primary cursor-pointer"
                              />
                              <span className="font-medium text-text flex-1 truncate">{resolveBodJobIsbn(j) || j.pdf_filename || `Job #${j.id}`}</span>
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted/40 text-muted">{String(j.status || '-')}</span>
                              <span className="text-[10px] text-muted truncate max-w-[130px]">{assigneeLabel}</span>
                            </label>
                          )
                        })
                      )}
                    </div>
                  </div>
                )}

                {bulkAssignLang && bulkAssignStatus && (
                  <div>
                    <label className="block text-[11px] font-semibold text-muted uppercase tracking-wider mb-1.5">
                      4. Select Assignee
                    </label>
                    <Dropdown
                      value={bulkAssignAssignee}
                      onChange={(val) => setBulkAssignAssignee(val)}
                      placeholder="-- Select Assignee --"
                      searchable
                      options={assigneeOptions.map(a => ({ value: a.username, label: a.name || a.username }))}
                      className="w-full"
                    />
                  </div>
                )}
              </div>
              <div className="px-5 py-3 border-t border-border bg-muted/10 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setBulkAssignModalOpen(false)}
                  className="px-3 py-1.5 rounded-lg text-xs font-semibold text-muted hover:text-text hover:bg-muted/30 transition-colors cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={bulkAssignSaving || bulkAssignSelectedIds.length === 0 || !bulkAssignAssignee}
                  onClick={async () => {
                    setBulkAssignSaving(true)
                    try {
                      await Promise.all(
                        bulkAssignSelectedIds.map(id =>
                          api.put(`/bod/jobs/${id}/bod-assignee`, { assignee: bulkAssignAssignee })
                        )
                      )
                      const assigneeObj = bodCustomerAssignees.find(a => a.username === bulkAssignAssignee)
                      const assigneeName = assigneeObj?.name || bulkAssignAssignee
                      setReport(prev => prev.map(j =>
                        bulkAssignSelectedIds.includes(j.id)
                          ? { ...j, bod_assignee: bulkAssignAssignee }
                          : j
                      ))
                      toast.success(`Assigned ${bulkAssignSelectedIds.length} job(s) to ${assigneeName}`)
                      setBulkAssignModalOpen(false)
                    } catch (err: any) {
                      toast.error(err?.response?.data?.detail || 'Failed to assign')
                    } finally {
                      setBulkAssignSaving(false)
                    }
                  }}
                  className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-primary text-white hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed shadow-xs transition-colors cursor-pointer"
                >
                  {bulkAssignSaving ? <Loader2 size={12} className="animate-spin" /> : null}
                  <span>Update</span>
                </button>
              </div>
            </div>
          </div>
        )
      })()}

      {approveModalJob && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4" onClick={() => !approveSaving && setApproveModalJob(null)}>
          <div className="bg-card border border-border rounded-xl shadow-xl w-full max-w-md overflow-hidden" onClick={(e) => e.stopPropagation()}>
            <div className="px-5 py-3.5 border-b border-border flex items-center justify-between bg-muted/20">
              <h3 className="text-sm font-bold text-text flex items-center gap-1.5">
                <CheckCircle2 size={15} className="text-emerald-600" />
                <span>Confirm Approval</span>
              </h3>
              <button
                type="button"
                disabled={approveSaving}
                onClick={() => setApproveModalJob(null)}
                className="text-muted hover:text-text cursor-pointer"
              >
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-3">
              <p className="text-xs text-text">
                Are you sure you want to mark{' '}
                <span className="font-semibold">
                  {resolveBodJobIsbn(approveModalJob) || approveModalJob.pdf_filename || `Job #${approveModalJob.id}`}
                </span>{' '}
                as <span className="font-semibold text-emerald-700">Approved</span>?
              </p>
              <div>
                <label className="block text-[11px] font-semibold text-muted uppercase tracking-wider mb-1.5">
                  Notes (Optional)
                </label>
                <textarea
                  rows={3}
                  value={approveNotes}
                  onChange={(e) => setApproveNotes(e.target.value)}
                  placeholder="Add optional approval notes..."
                  className="w-full px-3 py-2 text-xs bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 resize-none"
                />
              </div>
            </div>
            <div className="px-5 py-3 border-t border-border bg-muted/10 flex items-center justify-end gap-2">
              <button
                type="button"
                disabled={approveSaving}
                onClick={() => setApproveModalJob(null)}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold text-muted hover:text-text hover:bg-muted/30 transition-colors cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={approveSaving}
                onClick={async () => {
                  setApproveSaving(true)
                  try {
                    const trimmedNotes = approveNotes.trim()
                    await api.put(`/bod/jobs/${approveModalJob.id}/review-status`, {
                      status: 'Approved',
                      ...(trimmedNotes ? { notes: trimmedNotes } : {}),
                    })
                    if (isCustomerOnly) {
                      setReport(prev => prev.filter(j => j.id !== approveModalJob.id))
                    } else {
                      setReport(prev => prev.map(j => j.id === approveModalJob.id ? { ...j, bod_review_status: 'Approved', bod_assignee: null } : j))
                    }
                    toast.success(`${resolveBodJobIsbn(approveModalJob) || approveModalJob.pdf_filename || `Job #${approveModalJob.id}`} approved`)
                    setApproveModalJob(null)
                  } catch (err: any) {
                    toast.error(err?.response?.data?.detail || 'Failed to approve')
                  } finally {
                    setApproveSaving(false)
                  }
                }}
                className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50 shadow-xs transition-colors cursor-pointer"
              >
                {approveSaving ? <Loader2 size={12} className="animate-spin" /> : <CheckCircle2 size={12} />}
                <span>Confirm Approve</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {reviewEmailModalOpen && (() => {
        const selectedJobs = report.filter(j => selectedReviewJobIds.includes(j.id) && j.bod_assignee)
        const grouped: Record<string, any[]> = {}
        selectedJobs.forEach(j => {
          if (!grouped[j.bod_assignee]) grouped[j.bod_assignee] = []
          grouped[j.bod_assignee].push(j)
        })
        const entries = Object.entries(grouped)
        return (
          <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4" onClick={() => !sendingReviewEmail && setReviewEmailModalOpen(false)}>
            <div className="bg-card border border-border rounded-xl shadow-2xl max-w-lg w-full max-h-[85vh] flex flex-col overflow-hidden" onClick={e => e.stopPropagation()}>
              <div className="px-5 py-4 border-b border-border flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Mail size={16} className="text-primary" />
                  <h3 className="text-sm font-bold text-text m-0">Review Email Preview</h3>
                </div>
                <button type="button" onClick={() => !sendingReviewEmail && setReviewEmailModalOpen(false)} className="text-muted hover:text-text">
                  <X size={16} />
                </button>
              </div>
              <div className="p-5 overflow-y-auto space-y-4">
                {entries.length === 0 ? (
                  <p className="text-xs text-muted m-0">No assigned WIP books selected.</p>
                ) : entries.map(([username, jobsList]) => {
                  const assigneeName = bodCustomerAssignees.find(a => a.username === username)?.name || username
                  return (
                    <div key={username} className="border border-border rounded-lg p-3.5 bg-background space-y-2">
                      <div className="text-xs font-bold text-text">To: {assigneeName} ({username})</div>
                      <p className="text-xs text-muted m-0">Below books are in review. Please get the files from FTP, review them, and update the status:</p>
                      <ul className="list-disc pl-5 text-xs font-semibold text-text space-y-0.5 m-0">
                        {jobsList.map(j => (
                          <li key={j.id}>{resolveBodJobIsbn(j) || j.pdf_filename || `Job #${j.id}`}</li>
                        ))}
                      </ul>
                    </div>
                  )
                })}
              </div>
              <div className="px-5 py-3 border-t border-border flex justify-end gap-2">
                <Button variant="outline" size="sm" onClick={() => setReviewEmailModalOpen(false)} disabled={sendingReviewEmail}>Cancel</Button>
                <Button
                  size="sm"
                  disabled={sendingReviewEmail || entries.length === 0}
                  onClick={async () => {
                    setSendingReviewEmail(true)
                    try {
                      const { data } = await api.post('/bod/send-review-email', { job_ids: selectedReviewJobIds })
                      toast.success(data?.message || 'Review email sent')
                      setReviewEmailModalOpen(false)
                      setSelectedReviewJobIds([])
                    } catch (err: any) {
                      toast.error(err?.response?.data?.detail || 'Failed to send email')
                    } finally {
                      setSendingReviewEmail(false)
                    }
                  }}
                >
                  {sendingReviewEmail ? 'Sending...' : 'Send Email'}
                </Button>
              </div>
            </div>
          </div>
        )
      })()}
    </div>
  )
}
