import React, { Fragment, useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { Plus, RefreshCw, ChevronLeft, ChevronRight, ChevronDown, ArrowLeft, XCircle, Upload, CheckCircle2, CheckCircle, Layers, AlertCircle, User, Search, Filter, FolderOpen, ArrowRight, Trash2, LayoutGrid, List, Clock, Download, Sparkles, Calendar, Edit3, ArrowUp, ArrowDown, ArrowUpDown, X, Send, Loader2, Zap, History, FileText, PauseCircle, HelpCircle, RotateCcw, Paperclip, FileSpreadsheet, Image as ImageIcon } from 'lucide-react'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useRBAC } from '@/hooks/useRBAC'
import { useSessionStore } from '@/stores/sessionStore'
import { useUsersStore } from '@/stores/usersStore'
import { usersApi } from '@/api/users'
import { Button } from '@/components/ui/Button'
import { Dropdown } from '@/components/ui/Dropdown'
import { toast } from '@/store/useToastStore'
import api, { getApiErrorMessage } from '@/api/client'
import { getUserDisplayName as formatUserDisplayName } from '@/utils/userUtils'
import { formatDateTime, formatDate, formatLocalYmd, parseUtcDate } from '@/utils/dateUtils'
import {
  calculateDefaultBodDueDate,
  getChronologicalStageTimeline as buildChronologicalStageTimeline,
  resolveBodJobIsbn,
  resolveBodJobEisbn,
} from './bodTimelineUtils'

export function BodInternalPage() {
  useDocumentTitle('Books on Demand — S4Carlisle CMS')
  useUsersStore(s => s.usersByUsername) // re-render once names load ("Uploaded By")
  const navigate = useNavigate()
  const { isAdmin, isManager, hasRole } = useRBAC()
  // What this user may do on the BOD page; the server decides (roles are set in config.py)
  const [bodPerms, setBodPerms] = useState<{ can_delete: boolean; can_fastrack: boolean }>({ can_delete: false, can_fastrack: false })
  const canDeleteBodJob = bodPerms.can_delete
  const viewer = useSessionStore(s => s.viewer)

  const [jobs, setJobs] = useState<any[]>([])
  const [users, setUsers] = useState<any[]>([])
  const [csvPendingItems, setCsvPendingItems] = useState<any[]>([])
  const [csvExpandedId, setCsvExpandedId] = useState<number | null>(null)
  const [bodAssignees, setBodAssignees] = useState<any[]>([])

  useEffect(() => {
    api.get('/bod/permissions')
      .then(({ data }) => setBodPerms({ can_delete: !!data?.can_delete, can_fastrack: !!data?.can_fastrack }))
      .catch(() => setBodPerms({ can_delete: false, can_fastrack: false }))
  }, [])
  // Table rows are rendered in pages; more rows load as the user scrolls to the bottom
  const TABLE_PAGE_SIZE = 50
  const [tableVisibleCount, setTableVisibleCount] = useState(TABLE_PAGE_SIZE)
  const tableScrollRef = useRef<HTMLDivElement>(null)
  const tableSentinelRef = useRef<HTMLTableRowElement>(null)

  // Selection states for bulk dispatch
  const [selectedJobIds, setSelectedJobIds] = useState<number[]>([])
  const [isDownloadingPdfs, setIsDownloadingPdfs] = useState(false)
  const [showDownloadPdfsModal, setShowDownloadPdfsModal] = useState(false)
  const [modalPdfJobIds, setModalPdfJobIds] = useState<number[]>([])
  const [isBulkDispatching, setIsBulkDispatching] = useState(false)
  const [isBulkManualDispatching, setIsBulkManualDispatching] = useState(false)
  const [dispatchingJobId, setDispatchingJobId] = useState<number | null>(null)

  // Form states
  const [showAddJobModal, setShowAddJobModal] = useState(false)
  const [pdfFile, setPdfFile] = useState<File | null>(null)
  const [coverFile, setCoverFile] = useState<File | null>(null)
  const [uploading, setUploading] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // Filter states
  const [searchQuery, setSearchQuery] = useState('')
  type QuickFilter = 'all' | 'total_all' | 'fastrack' | 'hold' | 'support' | 'reopen' | 'suspended' | 'total_intake' | 'total_backlog' | 'add_job_all' | 'add_job_awaiting_csv' | 'add_job_awaiting_pdf' | 'analysis_all' | 'analysis_today' | 'analysis_previous' | 'fresh_all' | 'fresh_today' | 'fresh_previous' | 'prod_all' | 'prod_yts' | 'prod_in_progress' | 'prod_in_progress_inform' | 'prod_in_progress_inform_qc' | 'prod_in_progress_accessibility' | 'qc_all' | 'qc_yts' | 'qc_in_progress' | 'qc_revise' | 'ready_to_dispatch' | 'ready_to_dispatch_fresh' | 'ready_to_dispatch_revise' | 'overdue' | 'today_due' | 'tomorrow_due' | 'completed' | 'completed_all' | 'completed_ahead' | 'completed_ontime' | 'completed_delay'
  const [cardFilter, setCardFilter] = useState<QuickFilter>('all')
  const [assigneeFilter, setAssigneeFilter] = useState('all')
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('list')
  const [togglingFastrackId, setTogglingFastrackId] = useState<number | null>(null)

  // Fastrack modal state
  const [fastrackModalJob, setFastrackModalJob] = useState<any | null>(null)
  const [fastrackExpectedDate, setFastrackExpectedDate] = useState('')
  const [fastrackReason, setFastrackReason] = useState('')
  const [savingFastrack, setSavingFastrack] = useState(false)

  // Date Filter states
  const [datePreset, setDatePreset] = useState<'all' | 'today' | 'yesterday' | 'tomorrow' | 'week' | 'month' | 'custom'>('all')
  const [selectedYear, setSelectedYear] = useState<number>(() => new Date().getFullYear())
  const [yearInput, setYearInput] = useState<string>(() => String(new Date().getFullYear()))
  const [selectedMonth, setSelectedMonth] = useState<number>(() => new Date().getMonth())
  const [monthMenuOpen, setMonthMenuOpen] = useState(false)
  const monthMenuRef = useRef<HTMLDivElement>(null)
  const [customFromDate, setCustomFromDate] = useState('')
  const [customToDate, setCustomToDate] = useState('')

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

  // History Drawer state
  const [historyJob, setHistoryJob] = useState<any | null>(null)
  const [historyActiveTab, setHistoryActiveTab] = useState<'stage' | 'assignment' | 'duedate' | 'priority' | 'files' | 'all_files' | 'status' | 'reopen' | 'delivery_notes'>('stage')
  const [drawerHoldSupportFilter, setDrawerHoldSupportFilter] = useState<'all' | 'Hold' | 'Support'>('all')

  // Table heading filters & sorting
  const [colFilters, setColFilters] = useState({
    name: '',
    eisbn: '',
    revision: 'all',
    fastrack: 'all',
    pages: '',
    type: 'all',
    language: 'all',
    assignee: 'all',
    status: 'all',
    stage: 'all',
    created: '',
    dueDate: '',
    dispatchedDate: '',
  })
  const [sortField, setSortField] = useState<string | null>('created')
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc'>('asc')

  // Delete Modal states
  const [showDeleteModal, setShowDeleteModal] = useState<number | null>(null)
  const [missingCoverDownloadJob, setMissingCoverDownloadJob] = useState<any>(null)
  const [isDownloadingSourceZip, setIsDownloadingSourceZip] = useState(false)

  // Dispatch Confirmation Modal states
  const [confirmDispatchModal, setConfirmDispatchModal] = useState<{
    type: 'single' | 'bulk';
    mode?: 'ftp' | 'manual';
    jobId?: number;
    jobName?: string;
    jobIds?: number[];
  } | null>(null)
  const [manualSendEmail, setManualSendEmail] = useState(false)
  const [manualToEmail, setManualToEmail] = useState('')
  const [manualCcEmails, setManualCcEmails] = useState('')
  const [manualCustomerContact, setManualCustomerContact] = useState('Customer')
  const [manualDeliveryPath, setManualDeliveryPath] = useState('')

  // Admin-only Ignore Analysis modal states
  const [showIgnoreAnalysisModal, setShowIgnoreAnalysisModal] = useState(false)
  const [ignoreStartDate, setIgnoreStartDate] = useState('')
  const [ignoreEndDate, setIgnoreEndDate] = useState('')
  const [ignoreReportItems, setIgnoreReportItems] = useState<any[]>([])
  const [loadingIgnoreReport, setLoadingIgnoreReport] = useState(false)

  const fetchIgnoreAnalysisReport = async (start = ignoreStartDate, end = ignoreEndDate) => {
    setLoadingIgnoreReport(true)
    try {
      const { data } = await api.get('/bod/ignored-issues-report', {
        params: { start_date: start || undefined, end_date: end || undefined }
      })
      setIgnoreReportItems(data?.items || [])
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to load ignore analysis report'))
    } finally {
      setLoadingIgnoreReport(false)
    }
  }

  const downloadIgnoreAnalysisCsv = async (start = ignoreStartDate, end = ignoreEndDate) => {
    try {
      const response = await api.get('/bod/ignored-issues-report', {
        params: { format: 'csv', start_date: start || undefined, end_date: end || undefined },
        responseType: 'blob'
      })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', `bod_ignored_issues_${start || 'all'}_to_${end || 'all'}.csv`)
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to download ignore analysis CSV'))
    }
  }

  // Edit Due Date Modal states
  const [showEditDueDateModal, setShowEditDueDateModal] = useState<any>(null)
  const [newDueDate, setNewDueDate] = useState('')
  const [dueDateReason, setDueDateReason] = useState('')
  const [savingDueDate, setSavingDueDate] = useState(false)


  const fetchJobs = async () => {
    try {
      const { data } = await api.get('/bod/jobs')
      setJobs(data)
    } catch (err) {
      console.error('Failed to fetch jobs', err)
    }
    try {
      const { data } = await api.get('/bod/csv-pending')
      console.log('[BOD test] csv-pending response', { count: data?.count, items: data?.items?.length, raw: data })
      setCsvPendingItems(data?.items ?? [])
    } catch (err) {
      console.error('[BOD test] csv-pending FAILED', err)
    }
  }

  const fetchUsers = async () => {
    try {
      const uList = await usersApi.list()
      setUsers(uList)
      api.get('/bod/assignees').then(({ data }) => setBodAssignees(Array.isArray(data) ? data : [])).catch(() => setBodAssignees([]))
    } catch (err) {
      console.error('Failed to fetch users', err)
    }
  }

  useEffect(() => {
    fetchJobs()
    fetchUsers()
    const timer = setInterval(() => {
      fetchJobs()
    }, 5000)
    return () => clearInterval(timer)
  }, [])
  const handleJobClick = (job: any) => {
    const assigned = (job.current_assignee || '').trim().toLowerCase()
    const myUsername = (viewer?.username || '').trim().toLowerCase()

    if (!assigned) {
      toast.error('This job is not assigned to anyone. Assign it to open it.')
      return
    }

    if (assigned && myUsername && assigned !== myUsername) {
      toast.error(`This job is assigned to ${getUserDisplayName(job.current_assignee)}. You cannot open it.`)
      return
    }

    navigate(`/bod/internal/${job.id}`)
  }

  const handleDeleteCsvPending = async (entryId: number) => {
    if (!window.confirm('Delete this CSV row? It is only removed from the awaiting queue.')) return
    try {
      await api.delete(`/bod/csv-pending/${entryId}`)
      fetchJobs()
    } catch (err: any) {
      alert(err?.response?.data?.detail || 'Failed to delete CSV row')
    }
  }

  const handleAddJob = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!pdfFile) return

    setUploading(true)
    setErrorMsg(null)
    const formData = new FormData()
    formData.append('file', pdfFile)
    if (coverFile) {
      formData.append('cover_file', coverFile)
    }

    try {
      await api.post('/bod/jobs', formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      toast.success("Job created successfully")

      setPdfFile(null)
      setCoverFile(null)
      setShowAddJobModal(false)
      fetchJobs()
    } catch (err: any) {
      setErrorMsg(err.response?.data?.detail || 'Failed to create job')
    } finally {
      setUploading(false)
    }
  }



  const assignUser = async (jobId: number, username: string) => {
    try {
      await api.post(`/bod/jobs/${jobId}/assign`, { user_id: username })
      toast.success("User assigned")
      fetchJobs()
    } catch (err) {
      toast.error("Failed to assign user")
    }
  }

  const handleAdvanceJob = async (jobId: number) => {
    try {
      await api.post(`/bod/jobs/${jobId}/advance`)
      toast.success("Job moved to Production stage")
      fetchJobs()
    } catch (err: any) {
      toast.error(err.response?.data?.detail || "Failed to proceed to Production")
    }
  }

  const deleteJob = async (jobId: number) => {
    try {
      await api.delete(`/bod/jobs/${jobId}`)
      toast.success("Job deleted successfully")
      setShowDeleteModal(null)
      fetchJobs()
    } catch (err: any) {
      toast.error(err.response?.data?.detail || "Failed to delete job")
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
      toast.success("Fastrack turned off")
      setJobs(prev => prev.map(j => j.id === jobId ? {
        ...j,
        is_fastrack: false,
        fastrack_requested_date: null,
        due_date_history: data.due_date_history || j.due_date_history
      } : j))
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
      toast.success(fastrackModalJob.is_fastrack ? "Fastrack expected date updated" : "Fastrack enabled with expected completion date")
      setJobs(prev => prev.map(j => j.id === fastrackModalJob.id ? {
        ...j,
        is_fastrack: true,
        fastrack_requested_date: data.fastrack_requested_date || finalDateStr,
        due_date_history: data.due_date_history || j.due_date_history
      } : j))
      setFastrackModalJob(null)
    } catch (err: any) {
      console.error(err)
      toast.error(err.response?.data?.detail || "Failed to update Fastrack")
    } finally {
      setSavingFastrack(false)
    }
  }

  const updateDueDate = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!showEditDueDateModal || !newDueDate || !dueDateReason) return
    setSavingDueDate(true)
    try {
      // Create a local date at 23:59:59, then convert to UTC ISO string
      const localDate = new Date(`${newDueDate}T23:59:59`)
      const finalDate = localDate.toISOString()

      await api.put(`/bod/jobs/${showEditDueDateModal.id}/due-date`, {
        due_date: finalDate,
        reason: dueDateReason
      })
      toast.success("Due date updated")
      setShowEditDueDateModal(null)
      fetchJobs()
    } catch (err) {
      toast.error("Failed to update due date")
    } finally {
      setSavingDueDate(false)
    }
  }

  // Calculate metrics
  const isJobCompleted = (job: any) => job.status === 'Completed' || job.current_stage_name === 'Archive'
  const isJobRevised = (job: any) => Boolean(job.revision) || (job.reopen_history && job.reopen_history.length > 0)

  // Build chronological sequence of stage events (without artificial grouping, preserving full cycle progression)
  const getChronologicalStageTimeline = (jobObj: any) => {
    if (!jobObj) return []
    return buildChronologicalStageTimeline(jobObj, isJobCompleted(jobObj))
  }

  const getCompletedDate = (job: any): string | null => {
    const history = job.stage_history || {}
    if (history['Archive']?.end_time) return history['Archive'].end_time
    if (history['Archive']?.start_time) return history['Archive'].start_time
    if (history['Ready to Dispatch']?.end_time) return history['Ready to Dispatch'].end_time
    if (job.status === 'Completed' && job.updated_at) return job.updated_at
    return null
  }

  const parseSafeDate = (dateStr: string | null | undefined): Date | null => {
    if (!dateStr) return null
    if (/([+-]\d{2}:?\d{2}|Z)$/.test(dateStr)) {
      return new Date(dateStr)
    }
    return new Date(dateStr + 'Z')
  }

  const isOverdue = (dateStr: string | null | undefined, asOfDate?: Date) => {
    const dueDate = parseSafeDate(dateStr)
    if (!dueDate || isNaN(dueDate.getTime())) return false
    const ref = asOfDate ? new Date(asOfDate) : new Date()
    ref.setHours(0, 0, 0, 0)
    dueDate.setHours(0, 0, 0, 0)
    return dueDate < ref
  }

  const isDueToday = (dateStr: string | null | undefined) => {
    const dueDate = parseSafeDate(dateStr)
    if (!dueDate || isNaN(dueDate.getTime())) return false
    const now = new Date()
    now.setHours(0, 0, 0, 0)
    dueDate.setHours(0, 0, 0, 0)
    return dueDate.getTime() === now.getTime()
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

  const isCreatedToday = (dateStr: string | null | undefined) => {
    const d = parseSafeDate(dateStr)
    if (!d || isNaN(d.getTime())) return false
    const now = new Date()
    now.setHours(0, 0, 0, 0)
    const tomorrow = new Date(now)
    tomorrow.setDate(tomorrow.getDate() + 1)
    return d >= now && d < tomorrow
  }

  const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const

  const getMonthEndDay = (monthIdx: number, year: number, now: Date): number => {
    if (year === now.getFullYear() && monthIdx === now.getMonth()) {
      return now.getDate()
    }
    return new Date(year, monthIdx + 1, 0).getDate()
  }

  const getMonthRange = (monthIdx: number, year: number, now: Date) => {
    const start = new Date(year, monthIdx, 1, 0, 0, 0, 0)
    // For the current month & year, cap at today (e.g., Dec 1-3 when today is Dec 3) instead of end of month
    const endExclusive =
      year === now.getFullYear() && monthIdx === now.getMonth()
        ? new Date(year, monthIdx, now.getDate() + 1, 0, 0, 0, 0)
        : new Date(year, monthIdx + 1, 1, 0, 0, 0, 0)
    return { start, endExclusive }
  }

  const updateYear = (nextYear: number) => {
    const clamped = Math.max(2000, Math.min(2100, nextYear))
    setSelectedYear(clamped)
    setYearInput(String(clamped))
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
    const startOfWeek = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 7, 0, 0, 0, 0)

    if (preset === 'today') return d >= startOfToday && d < startOfTomorrow
    if (preset === 'yesterday') return d >= startOfYesterday && d < startOfToday
    if (preset === 'tomorrow') return d >= startOfTomorrow && d < startOfAfterTomorrow
    if (preset === 'week') return d >= startOfWeek && d < startOfTomorrow
    if (preset === 'month') {
      const { start, endExclusive } = getMonthRange(selectedMonth, selectedYear, now)
      return d >= start && d < endExclusive
    }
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
    if (datePreset === 'all' && !customFromDate && !customToDate) {
      return true
    }

    return isDateInPreset(job.created_at, datePreset)
  }

  const isDateFilterActive = datePreset !== 'all' || Boolean(customFromDate || customToDate)
  const dateFilteredCount = jobs.filter(matchesDateFilter).length

  const allAssignees = new Set<string>()
  jobs.forEach(j => {
    if (j.current_assignee) {
      allAssignees.add(j.current_assignee)
    }
  })
  const assigneeOptions = Array.from(allAssignees).sort()

  const uniqueLanguages = React.useMemo(() => {
    const langs = new Set<string>()
    jobs.forEach(j => {
      if (j.pdf_language && j.pdf_language.trim()) {
        langs.add(j.pdf_language.trim())
      }
    })
    return Array.from(langs).sort()
  }, [jobs])

  const uniqueTypes = React.useMemo(() => {
    const types = new Set<string>(['Text PDF', 'Image PDF'])
    jobs.forEach(j => {
      if (j.pdf_type && j.pdf_type.trim()) {
        types.add(j.pdf_type.trim())
      }
    })
    return Array.from(types).sort()
  }, [jobs])

  const hasColFilters = Boolean(
    colFilters.name ||
    colFilters.eisbn ||
    (colFilters.revision && colFilters.revision !== 'all') ||
    (colFilters.fastrack && colFilters.fastrack !== 'all') ||
    colFilters.pages ||
    (colFilters.type && colFilters.type !== 'all') ||
    (colFilters.language && colFilters.language !== 'all') ||
    (colFilters.assignee && colFilters.assignee !== 'all') ||
    (colFilters.status && colFilters.status !== 'all') ||
    (colFilters.stage && colFilters.stage !== 'all') ||
    colFilters.created ||
    colFilters.dueDate ||
    colFilters.dispatchedDate
  )

  const clearColFilters = () => {
    setColFilters({
      name: '',
      eisbn: '',
      revision: 'all',
      fastrack: 'all',
      pages: '',
      type: 'all',
      language: 'all',
      assignee: 'all',
      status: 'all',
      stage: 'all',
      created: '',
      dueDate: '',
      dispatchedDate: '',
    })
  }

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
      return <ArrowUpDown size={11} className="opacity-35 group-hover:opacity-100 transition-opacity" />
    }
    return sortDirection === 'asc' ? (
      <ArrowUp size={11} className="text-primary font-bold" />
    ) : (
      <ArrowDown size={11} className="text-primary font-bold" />
    )
  }

  const effectiveAssigneeFilter = colFilters.assignee !== 'all' ? colFilters.assignee : assigneeFilter
  const hasBaseFiltersActive = searchQuery.trim() !== '' || effectiveAssigneeFilter !== 'all' || isDateFilterActive

  // Base jobs filtered by base filters (Search, Assignee, Date)
  const baseJobs = jobs.filter(j => {
    const query = searchQuery.trim().toLowerCase()
    const matchesSearch = !query
      || resolveBodJobIsbn(j).toLowerCase().includes(query)
      || (j.isbn && String(j.isbn).toLowerCase().includes(query))
      || (j.eisbn && String(j.eisbn).toLowerCase().includes(query))
      || j.pdf_filename.toLowerCase().includes(query)
      || (j.client_name && j.client_name.toLowerCase().includes(query))

    const currentAssignee = j.current_assignee || null
    const matchesAssignee = effectiveAssigneeFilter === 'all'
      || (effectiveAssigneeFilter === 'unassigned' ? !currentAssignee : currentAssignee === effectiveAssigneeFilter)

    const matchesDate = matchesDateFilter(j)

    return matchesSearch && matchesAssignee && matchesDate
  })


  const getCompletionTiming = (completedAtStr: string | null, dueDateStr: string | null): 'Ahead' | 'On-time' | 'Delay' => {
    if (!dueDateStr || !completedAtStr) return 'On-time'
    const compDate = new Date(completedAtStr.endsWith('Z') || completedAtStr.includes('+') ? completedAtStr : `${completedAtStr}Z`)
    const dueDate = new Date(dueDateStr.endsWith('Z') || dueDateStr.includes('+') ? dueDateStr : `${dueDateStr}Z`)
    if (isNaN(compDate.getTime()) || isNaN(dueDate.getTime())) return 'On-time'
    const compDay = compDate.toISOString().slice(0, 10)
    const dueDay = dueDate.toISOString().slice(0, 10)
    if (compDay < dueDay) return 'Ahead'
    if (compDay === dueDay) return 'On-time'
    return 'Delay'
  }

  const getDeliveryTimingDate = (job: any): string | null => {
    const archiveRuns = job?.stage_history?.Archive?.runs
    if (Array.isArray(archiveRuns) && archiveRuns.length > 0) {
      const r0 = archiveRuns.find((r: any) => r?.version === 'R0') || archiveRuns[0]
      if (r0?.end_time) return r0.end_time
    }
    return getCompletedDate(job)
  }

  // Fastrack, Hold, Support, and Reopen counts derived from date/search-filtered baseJobs
  const fastrackJobsCount = baseJobs.filter(j => !isJobCompleted(j) && j.status !== 'Suspended' && Boolean(j.is_fastrack)).length

  // Hold & Support counts: active jobs on Hold or Support
  const holdJobsCount = baseJobs.filter(j => !isJobCompleted(j) && j.status === 'Hold').length
  const supportJobsCount = baseJobs.filter(j => !isJobCompleted(j) && j.status === 'Support').length

  // Reopen count: active jobs that have been reopened (have revision / reopen history)
  const reopenJobsCount = baseJobs.filter(j => !isJobCompleted(j) && (Boolean(j.revision) || (j.reopen_history && j.reopen_history.length > 0))).length

  // Metric card counts computed dynamically from baseJobs
  const totalJobs = baseJobs.length
  const totalIntakeJobs = baseJobs.filter(j => isDateInPreset(j.created_at, datePreset === 'all' ? 'today' : datePreset)).length
  const totalBacklogJobs = baseJobs.filter(j => !isDateInPreset(j.created_at, datePreset === 'all' ? 'today' : datePreset)).length
  const completedJobs = baseJobs.filter(isJobCompleted).length
  const activeJobs = baseJobs.filter(j => !isJobCompleted(j))
  const completedAhead = baseJobs.filter(j => isJobCompleted(j) && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'Ahead').length
  const completedOnTime = baseJobs.filter(j => isJobCompleted(j) && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'On-time').length
  const completedDelay = baseJobs.filter(j => isJobCompleted(j) && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'Delay').length

  // Add job stage (FTP fetched, awaiting CSV match)
  const addJobStageJobs = activeJobs.filter(j => j.current_stage_name === 'Add job' && j.status !== 'Hold')
  const addJobPdfOnlyCount = addJobStageJobs.length          // PDF received, no CSV row matched
  const addJobCsvOnlyCount = csvPendingItems.length          // CSV row received, no PDF yet
  const addJobTotal = addJobPdfOnlyCount + addJobCsvOnlyCount

  // Job Analysis stage (CSV matched or manually advanced, excluding Suspended)
  const analysisAllJobs = activeJobs.filter(j => j.current_stage_name === 'Job Analysis' && j.status !== 'Suspended' && j.status !== 'Hold')
  const suspendedJobsCount = activeJobs.filter(j => j.status === 'Suspended').length
  const analysisTotal = analysisAllJobs.length
  const analysisTodayJobs = analysisAllJobs.filter(j => isCreatedToday(j.created_at)).length
  const analysisPreviousJobs = analysisAllJobs.filter(j => !isCreatedToday(j.created_at)).length

  // Legacy alias for fresh filters
  const freshAllJobs = analysisAllJobs.length > 0 ? analysisAllJobs : addJobStageJobs
  const freshTotal = analysisTotal + addJobTotal

  // Production: sub divided into YTS (pending PDF download) and In Progress (PDF downloaded)
  const prodJobs = activeJobs.filter(j => j.current_stage_name === 'Production' && j.status !== 'Hold')
  const prodTotal = prodJobs.length
  const prodInProgressJobs = prodJobs.filter(j => Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded)).length
  const prodInProgressInformJobs = prodJobs.filter(j => Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) && !j.epub_filepath).length
  const prodInProgressInformQcJobs = prodJobs.filter(j => Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) && Boolean(j.epub_filepath) && !j.stage_history?.Production?.inform_qc_completed).length
  const prodInProgressAccessibilityJobs = prodJobs.filter(j => Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) && Boolean(j.epub_filepath) && Boolean(j.stage_history?.Production?.inform_qc_completed)).length
  const prodYtsJobs = prodJobs.filter(j => !j.pdf_downloaded && !j.stage_history?.Production?.pdf_downloaded).length

  // QC: sub divided into YTS (not started in validator) and In Progress (started in validator)
  const qcJobs = activeJobs.filter(j => j.current_stage_name === 'QC' && j.status !== 'Hold')
  const isReviseQcJob = (j: any) =>
    Boolean(
      (j.reopen_count ?? 0) > 0 ||
      (j.stage_history?.QC?.version && j.stage_history.QC.version !== 'R0') ||
      (Array.isArray(j.stage_history?.QC?.runs) && j.stage_history.QC.runs.length > 1)
    )
  const qcTotal = qcJobs.length
  const qcYtsJobs = qcJobs.filter(j => !isReviseQcJob(j) && !j.stage_history?.QC?.qc_started).length
  const qcInProgressJobs = qcJobs.filter(j => !isReviseQcJob(j) && Boolean(j.stage_history?.QC?.qc_started)).length
  const qcReviseJobs = qcJobs.filter(isReviseQcJob).length

  // Ready to Dispatch: QC finished, awaiting FTP upload
  const dispatchJobs = activeJobs.filter(j => j.current_stage_name === 'Ready to Dispatch' && j.status !== 'Hold')
  const dispatchTotal = dispatchJobs.length

  // Determine the effective reference date for Overdue based on active date filter:
  // e.g. for "today", reference is start of today.
  // for "yesterday", reference is start of yesterday (jobs due before yesterday).
  // for "tomorrow", overdue is 0 as we don't know future overdue.
  // for "custom", if customFromDate is set, jobs due before customFromDate.
  const getOverdueDateRef = (): Date | null => {
    const now = new Date()
    now.setHours(0, 0, 0, 0)
    if (datePreset === 'tomorrow') {
      return null // No overdue for future dates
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
    if (datePreset === 'week') {
      const wk = new Date(now)
      wk.setDate(wk.getDate() - 7)
      return wk
    }
    if (datePreset === 'month') {
      return new Date(selectedYear, selectedMonth, 1, 0, 0, 0, 0)
    }
    return now
  }
  const overdueRefDate = getOverdueDateRef()

  // Overdue: crossed due date before selected date window (active jobs only); Today Due: all jobs due in selected date filter (active + completed); Tomorrow Due: due tomorrow
  let overdueJobs = 0
  let todayDueJobs = 0
  let todayDueTotalJobs = 0
  let todayDueCompletedJobs = 0
  let dueSoonJobs = 0
  const activePreset = datePreset === 'all' ? 'today' : datePreset

  activeJobs.forEach(job => {
    if (job.due_date) {
      if (overdueRefDate && job.status !== 'Hold' && job.status !== 'Suspended' && !isJobRevised(job) && isOverdue(job.due_date, overdueRefDate)) overdueJobs++
      if (isDueTomorrow(job.due_date)) dueSoonJobs++
    }
  })

  // Count completed vs total (non-suspended) jobs due in the active preset/date range
  baseJobs.forEach(job => {
    if (job.status !== 'Suspended' && job.due_date && isDateInPreset(job.due_date, activePreset)) {
      todayDueTotalJobs++
      if (isJobCompleted(job)) {
        todayDueCompletedJobs++
      } else {
        todayDueJobs++
      }
    }
  })

  // Download PDF & Cover ZIP handler (starts work if in production)
  const executeDownloadSourceZip = async (job: any) => {
    setIsDownloadingSourceZip(true)
    try {
      const eisbn = resolveBodJobEisbn(job) || `job_${job.id}`
      const response = await api.get(`/bod/jobs/${job.id}/download-source-zip`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', `${eisbn}.zip`)
      document.body.appendChild(link)
      link.click()
      link.parentNode?.removeChild(link)
      window.URL.revokeObjectURL(url)
      toast.success(
        job.current_stage_name === 'Production'
          ? `Downloaded ${eisbn}.zip. Work in progress.`
          : `Downloaded ${eisbn}.zip`
      )
      setMissingCoverDownloadJob(null)
      fetchJobs()
    } catch (err: any) {
      let errMsg = "Failed to download ZIP"
      if (err?.response?.data instanceof Blob) {
        try {
          const text = await err.response.data.text()
          const parsed = JSON.parse(text)
          if (parsed?.detail) errMsg = parsed.detail
        } catch {
          // keep default
        }
      } else if (err?.response?.data?.detail) {
        errMsg = err.response.data.detail
      }
      toast.error(errMsg)
    } finally {
      setIsDownloadingSourceZip(false)
    }
  }

  const handleDownloadPdf = (e: React.MouseEvent, job: any) => {
    e.stopPropagation()
    const hasCover = Boolean(job.cover_filename || job.cover_filepath)
    if (!hasCover) {
      setMissingCoverDownloadJob(job)
      return
    }
    executeDownloadSourceZip(job)
  }

  // Download dispatch package (ZIP containing EPUB, history.csv, ACE, EPUBCheck)
  const handleDownloadDispatchPackage = async (e: React.MouseEvent | null, jobId: number, filename?: string) => {
    if (e) e.stopPropagation()
    try {
      const response = await api.get(`/bod/jobs/${jobId}/download-dispatch-package`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      const dlName = filename ? (filename.endsWith('.zip') ? filename : `${filename.replace(/\.[^/.]+$/, "")}.zip`) : `deliverable_${jobId}.zip`
      link.setAttribute('download', dlName)
      document.body.appendChild(link)
      link.click()
      link.parentNode?.removeChild(link)
      toast.success("Dispatch package downloaded successfully!")
    } catch (err: any) {
      let errMsg = "Failed to download dispatch package"
      if (err.response?.data instanceof Blob) {
        try {
          const text = await err.response.data.text()
          const json = JSON.parse(text)
          if (json.detail) errMsg = json.detail
        } catch (_) { }
      } else if (err.response?.data?.detail) {
        errMsg = err.response.data.detail
      }
      toast.error(errMsg)
    }
  }

  // Assignee options for a job: BOD customer access AND a role that allows the job's current stage
  // (Admin and Manager are allowed every stage). Rules are on the server, in config.py.
  const assigneesForStage = (stage: string) =>
    bodAssignees
      .filter(a => Array.isArray(a.stages) && a.stages.includes(stage))
      .map(a => ({
        value: a.user_name,
        label: `${a.first_name} ${a.last_name}`.trim() || a.user_name,
      }))

  const getUserDisplayName = (username: string | null | undefined) => {
    if (!username) return ''
    if (!users || users.length === 0) return username
    const u = users.find(user => user.user_name === username || (user as any).username === username || String(user.id) === String(username))
    if (u) {
      return formatUserDisplayName(u)
    }
    return username
  }


  const getJobStatusInfo = (job: any) => {
    if (isJobCompleted(job)) {
      const timing = getCompletionTiming(getDeliveryTimingDate(job), job.due_date)
      if (timing === 'Ahead') {
        return {
          label: 'Completed (Ahead)',
          badgeClass: 'bg-emerald-500/10 border-emerald-500/30 text-emerald-600 font-bold',
          timing: 'Ahead',
          isOverdue: false,
          isTomorrow: false,
        }
      } else if (timing === 'Delay') {
        return {
          label: 'Completed (Delay)',
          badgeClass: 'bg-rose-500/10 border-rose-500/30 text-rose-600 font-bold',
          timing: 'Delay',
          isOverdue: false,
          isTomorrow: false,
        }
      } else {
        return {
          label: 'Completed (On-time)',
          badgeClass: 'bg-blue-500/10 border-blue-500/30 text-blue-600 font-bold',
          timing: 'On-time',
          isOverdue: false,
          isTomorrow: false,
        }
      }
    }

    const isOverdueJob = !isJobRevised(job) && isOverdue(job.due_date)
    const isTomorrowJob = isDueTomorrow(job.due_date)

    if (job.status === 'Hold') {
      return {
        label: 'Hold',
        badgeClass: 'bg-[#E0F2FE] border-sky-300 text-sky-900 font-bold',
        sublabel: 'Customer Query',
        isOverdue: isOverdueJob,
        isTomorrow: isTomorrowJob,
      }
    }

    if (job.status === 'Support') {
      return {
        label: 'Support',
        badgeClass: 'bg-[#BFDBFE] border-blue-300 text-blue-900 font-bold',
        sublabel: 'Internal Help',
        isOverdue: isOverdueJob,
        isTomorrow: isTomorrowJob,
      }
    }

    if (job.status === 'Suspended') {
      return {
        label: 'Suspended',
        badgeClass: 'bg-rose-500/10 border-rose-500/30 text-rose-600 font-bold',
        sublabel: 'Withdrawn',
        isOverdue: false,
        isTomorrow: false,
      }
    }

    if (job.current_stage_name === 'Add job') {
      return {
        label: 'Awaiting CSV',
        badgeClass: 'bg-blue-500/10 border-blue-500/30 text-blue-600 font-bold',
        sublabel: 'Add job',
        isOverdue: false,
        isTomorrow: false,
      }
    }

    if (job.current_stage_name === 'Job Analysis') {
      const addedToday = isCreatedToday(job.created_at)
      return {
        label: addedToday ? 'Analysis (Today)' : 'Analysis (Backlog)',
        badgeClass: addedToday
          ? 'bg-cyan-500/10 border-cyan-500/30 text-cyan-600 font-bold'
          : 'bg-cyan-500/10 border-cyan-500/20 text-cyan-600',
        sublabel: addedToday ? 'Added Today' : 'Backlog',
        isOverdue: isOverdueJob,
        isTomorrow: isTomorrowJob,
      }
    }

    if (job.current_stage_name === 'Production') {
      const isDownloaded = Boolean(job.pdf_downloaded || job.stage_history?.Production?.pdf_downloaded)
      if (isDownloaded) {
        const hasEpub = Boolean(job.epub_filename)
        const isInformQcDone = Boolean(job.stage_history?.Production?.inform_qc_completed)
        return {
          label: hasEpub
            ? (isInformQcDone ? 'In-Progress (Accessibility)' : 'In-Progress (In-Form QC)')
            : 'In-Progress (In-Form)',
          badgeClass: hasEpub
            ? (isInformQcDone
              ? 'bg-indigo-500/10 border-indigo-500/20 text-indigo-600'
              : 'bg-fuchsia-500/10 border-fuchsia-500/20 text-fuchsia-600')
            : 'bg-purple-500/10 border-purple-500/20 text-purple-600',
          isOverdue: isOverdueJob,
          isTomorrow: isTomorrowJob,
        }
      } else {
        return {
          label: 'YTS',
          badgeClass: 'bg-amber-500/10 border-amber-500/20 text-amber-600',
          isOverdue: isOverdueJob,
          isTomorrow: isTomorrowJob,
        }
      }
    }

    if (job.current_stage_name === 'QC') {
      if (job.stage_history?.QC?.qc_started) {
        return {
          label: 'In-Progress',
          badgeClass: 'bg-blue-500/10 border-blue-500/20 text-blue-600',
          isOverdue: isOverdueJob,
          isTomorrow: isTomorrowJob,
        }
      } else {
        return {
          label: 'YTS',
          badgeClass: 'bg-amber-500/10 border-amber-500/20 text-amber-600',
          isOverdue: isOverdueJob,
          isTomorrow: isTomorrowJob,
        }
      }
    }

    if (job.current_stage_name === 'Ready to Dispatch') {
      return {
        label: 'Ready to Dispatch',
        badgeClass: 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600 font-bold',
        isOverdue: isOverdueJob,
        isTomorrow: isTomorrowJob,
      }
    }

    return {
      label: job.status || 'Active',
      badgeClass: 'bg-primary/10 border-primary/20 text-primary',
      isOverdue: isOverdueJob,
      isTomorrow: isTomorrowJob,
    }
  }

  const getStagePercent = (job: any) => {
    if (isJobCompleted(job)) return 100
    if (job.current_stage_name === 'Add job') return 10
    if (job.current_stage_name === 'Job Analysis') return 25
    if (job.current_stage_name === 'Production') return 50
    if (job.current_stage_name === 'QC') return 75
    if (job.current_stage_name === 'Ready to Dispatch') return 90
    return Math.min(95, Math.round((job.current_stage_index / 5) * 100))
  }

  const getStatusBadgeClass = (job: any) => getJobStatusInfo(job).badgeClass
  const getStatusText = (job: any) => getJobStatusInfo(job).label

  const filteredJobs = baseJobs.filter(j => {
    const jobCompleted = isJobCompleted(j)
    if (jobCompleted || j.status === 'Suspended') return false

    let matchesFilter = true
    if (cardFilter === 'total_all' || cardFilter === 'all') {
      matchesFilter = true
    } else if (cardFilter === 'fastrack') {
      matchesFilter = !jobCompleted && Boolean(j.is_fastrack)
    } else if (cardFilter === 'hold') {
      matchesFilter = !jobCompleted && j.status === 'Hold'
    } else if (cardFilter === 'support') {
      matchesFilter = !jobCompleted && j.status === 'Support'
    } else if (cardFilter === 'reopen') {
      matchesFilter = !jobCompleted && (Boolean(j.revision) || (j.reopen_history && j.reopen_history.length > 0))
    } else if (cardFilter === 'total_intake') {
      matchesFilter = isDateInPreset(j.created_at, datePreset === 'all' ? 'today' : datePreset)
    } else if (cardFilter === 'total_backlog') {
      matchesFilter = !isDateInPreset(j.created_at, datePreset === 'all' ? 'today' : datePreset)
    } else if (cardFilter === 'add_job_all') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Add job'
    } else if (cardFilter === 'add_job_awaiting_csv') {
      // PDF received, no CSV yet: only the Add job PDFs
      matchesFilter = !jobCompleted && j.current_stage_name === 'Add job'
    } else if (cardFilter === 'add_job_awaiting_pdf') {
      // CSV received, no PDF yet: the table shows only the CSV-only rows
      matchesFilter = false
    } else if (cardFilter === 'suspended') {
      matchesFilter = !jobCompleted && j.status === 'Suspended'
    } else if (cardFilter === 'analysis_all' || cardFilter === 'fresh_all' || (cardFilter as any) === 'fresh') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Job Analysis' && j.status !== 'Suspended' && j.status !== 'Hold'
    } else if (cardFilter === 'analysis_today' || cardFilter === 'fresh_today') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Job Analysis' && j.status !== 'Suspended' && j.status !== 'Hold' && isCreatedToday(j.created_at)
    } else if (cardFilter === 'analysis_previous' || cardFilter === 'fresh_previous') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Job Analysis' && j.status !== 'Suspended' && j.status !== 'Hold' && !isCreatedToday(j.created_at)
    } else if (cardFilter === 'prod_all') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Production' && j.status !== 'Hold'
    } else if (cardFilter === 'prod_yts') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Production' && j.status !== 'Hold' && !j.pdf_downloaded && !j.stage_history?.Production?.pdf_downloaded
    } else if (cardFilter === 'prod_in_progress') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Production' && j.status !== 'Hold' && Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded)
    } else if (cardFilter === 'prod_in_progress_inform') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Production' && j.status !== 'Hold' && Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) && !j.epub_filepath
    } else if (cardFilter === 'prod_in_progress_inform_qc') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Production' && j.status !== 'Hold' && Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) && Boolean(j.epub_filepath) && !j.stage_history?.Production?.inform_qc_completed
    } else if (cardFilter === 'prod_in_progress_accessibility') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Production' && j.status !== 'Hold' && Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) && Boolean(j.epub_filepath) && Boolean(j.stage_history?.Production?.inform_qc_completed)
    } else if (cardFilter === 'qc_all') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'QC' && j.status !== 'Hold'
    } else if (cardFilter === 'qc_yts') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'QC' && j.status !== 'Hold' && !isReviseQcJob(j) && !j.stage_history?.QC?.qc_started
    } else if (cardFilter === 'qc_in_progress') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'QC' && j.status !== 'Hold' && !isReviseQcJob(j) && Boolean(j.stage_history?.QC?.qc_started)
    } else if (cardFilter === 'qc_revise') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'QC' && j.status !== 'Hold' && isReviseQcJob(j)
    } else if (cardFilter === 'ready_to_dispatch') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Ready to Dispatch' && j.status !== 'Hold'
    } else if (cardFilter === 'ready_to_dispatch_fresh') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Ready to Dispatch' && j.status !== 'Hold' && !isReviseQcJob(j)
    } else if (cardFilter === 'ready_to_dispatch_revise') {
      matchesFilter = !jobCompleted && j.current_stage_name === 'Ready to Dispatch' && j.status !== 'Hold' && isReviseQcJob(j)
    } else if (cardFilter === 'overdue') {
      matchesFilter = Boolean(overdueRefDate && !jobCompleted && j.status !== 'Hold' && !isJobRevised(j) && isOverdue(j.due_date, overdueRefDate))
    } else if (cardFilter === 'today_due') {
      matchesFilter = isDateInPreset(j.due_date, datePreset === 'all' ? 'today' : datePreset)
    } else if (cardFilter === 'tomorrow_due') {
      matchesFilter = !jobCompleted && isDueTomorrow(j.due_date)
    } else if (cardFilter === 'completed' || cardFilter === 'completed_all') {
      matchesFilter = jobCompleted
    } else if (cardFilter === 'completed_ahead') {
      matchesFilter = jobCompleted && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'Ahead'
    } else if (cardFilter === 'completed_ontime') {
      matchesFilter = jobCompleted && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'On-time'
    } else if (cardFilter === 'completed_delay') {
      matchesFilter = jobCompleted && getCompletionTiming(getDeliveryTimingDate(j), j.due_date) === 'Delay'
    }

    if (!matchesFilter) return false

    // Column Filters from table heading
    if (colFilters.name) {
      const q = colFilters.name.toLowerCase().trim()
      const isbnVal = resolveBodJobIsbn(j).toLowerCase()
      const matchName = isbnVal.includes(q) ||
        (j.isbn && String(j.isbn).toLowerCase().includes(q)) ||
        (j.pdf_filename && j.pdf_filename.toLowerCase().includes(q))
      if (!matchName) return false
    }

    if (colFilters.eisbn) {
      const q = colFilters.eisbn.toLowerCase().trim()
      if (!j.eisbn || !String(j.eisbn).toLowerCase().includes(q)) return false
    }

    if (colFilters.revision && colFilters.revision !== 'all') {
      const v = (j.revision || '').toLowerCase()
      if (colFilters.revision === 'reopened') {
        if (!j.revision && (!j.reopen_history || j.reopen_history.length === 0)) return false
      } else if (colFilters.revision === 'original') {
        if (j.revision || (j.reopen_history && j.reopen_history.length > 0)) return false
      } else if (v !== colFilters.revision.toLowerCase()) {
        return false
      }
    }

    if (colFilters.fastrack && colFilters.fastrack !== 'all') {
      if (colFilters.fastrack === 'fastrack' && !j.is_fastrack) return false
      if (colFilters.fastrack === 'normal' && j.is_fastrack) return false
    }

    if (colFilters.pages) {
      const p = colFilters.pages.trim()
      const pagesStr = String(j.pdf_page_count || '')
      if (!pagesStr.includes(p)) return false
    }

    if (colFilters.type && colFilters.type !== 'all') {
      if ((j.pdf_type || '').toLowerCase() !== colFilters.type.toLowerCase()) return false
    }

    if (colFilters.language && colFilters.language !== 'all') {
      if ((j.pdf_language || '').toLowerCase() !== colFilters.language.toLowerCase()) return false
    }

    if (colFilters.assignee && colFilters.assignee !== 'all') {
      if (colFilters.assignee === 'unassigned') {
        if (j.current_assignee) return false
      } else {
        if (j.current_assignee !== colFilters.assignee) return false
      }
    }

    if (colFilters.status && colFilters.status !== 'all') {
      const statusInfo = getJobStatusInfo(j)
      if (colFilters.status === 'completed') {
        if (!jobCompleted) return false
      } else if (colFilters.status === 'completed_ahead') {
        if (!jobCompleted || (statusInfo as any).timing !== 'Ahead') return false
      } else if (colFilters.status === 'completed_ontime') {
        if (!jobCompleted || (statusInfo as any).timing !== 'On-time') return false
      } else if (colFilters.status === 'completed_delay') {
        if (!jobCompleted || (statusInfo as any).timing !== 'Delay') return false
      } else if (colFilters.status === 'active') {
        if (jobCompleted) return false
      } else if (colFilters.status === 'overdue') {
        if (!statusInfo.isOverdue || jobCompleted) return false
      } else if (colFilters.status === 'tomorrow_due') {
        if (!statusInfo.isTomorrow || jobCompleted) return false
      } else if (colFilters.status === 'fresh') {
        if (jobCompleted || j.current_stage_name !== 'Add job') return false
      } else if (colFilters.status === 'yts') {
        if (jobCompleted) return false
        const isYts = (j.current_stage_name === 'Production' && !j.pdf_downloaded && !j.stage_history?.Production?.pdf_downloaded) ||
          (j.current_stage_name === 'QC' && !j.stage_history?.QC?.qc_started)
        if (!isYts) return false
      } else if (colFilters.status === 'in_progress') {
        if (jobCompleted) return false
        const isInProgress = (j.current_stage_name === 'Production' && Boolean(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded)) ||
          (j.current_stage_name === 'QC' && Boolean(j.stage_history?.QC?.qc_started))
        if (!isInProgress) return false
      } else if (colFilters.status === 'in_progress_inform') {
        if (jobCompleted || j.current_stage_name !== 'Production' || !(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) || j.epub_filename) return false
      } else if (colFilters.status === 'in_progress_inform_qc') {
        if (jobCompleted || j.current_stage_name !== 'Production' || !(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) || !j.epub_filename || Boolean(j.stage_history?.Production?.inform_qc_completed)) return false
      } else if (colFilters.status === 'in_progress_accessibility') {
        if (jobCompleted || j.current_stage_name !== 'Production' || !(j.pdf_downloaded || j.stage_history?.Production?.pdf_downloaded) || !j.epub_filename || !j.stage_history?.Production?.inform_qc_completed) return false
      } else if (colFilters.status === 'suspended') {
        if (jobCompleted || j.status !== 'Suspended') return false
      } else if (colFilters.status === 'ready_to_dispatch') {
        if (jobCompleted || j.current_stage_name !== 'Ready to Dispatch') return false
      } else if (colFilters.status === 'hold') {
        if (jobCompleted || j.status !== 'Hold') return false
      } else if (colFilters.status === 'support') {
        if (jobCompleted || j.status !== 'Support') return false
      }
    }

    if (colFilters.stage && colFilters.stage !== 'all') {
      if (colFilters.stage === 'Completed') {
        if (!jobCompleted) return false
      } else {
        if (j.current_stage_name !== colFilters.stage || jobCompleted) return false
      }
    }

    if (colFilters.created) {
      if (!j.created_at) return false
      const d = parseSafeDate(j.created_at)
      if (!d || isNaN(d.getTime())) return false
      const year = d.getFullYear()
      const month = String(d.getMonth() + 1).padStart(2, '0')
      const day = String(d.getDate()).padStart(2, '0')
      const dateStr = `${year}-${month}-${day}`
      if (dateStr !== colFilters.created) return false
    }

    if (colFilters.dueDate) {
      if (!j.due_date) return false
      const d = parseSafeDate(j.due_date)
      if (!d || isNaN(d.getTime())) return false
      const year = d.getFullYear()
      const month = String(d.getMonth() + 1).padStart(2, '0')
      const day = String(d.getDate()).padStart(2, '0')
      const dateStr = `${year}-${month}-${day}`
      if (dateStr !== colFilters.dueDate) return false
    }

    if (colFilters.dispatchedDate) {
      const dispDate = j.dispatched_at || getCompletedDate(j)
      if (!dispDate) return false
      const d = parseSafeDate(dispDate)
      if (!d || isNaN(d.getTime())) return false
      const year = d.getFullYear()
      const month = String(d.getMonth() + 1).padStart(2, '0')
      const day = String(d.getDate()).padStart(2, '0')
      const dateStr = `${year}-${month}-${day}`
      if (dateStr !== colFilters.dispatchedDate) return false
    }

    return true
  }).sort((a, b) => {
    if (sortField) {
      let valA: any = ''
      let valB: any = ''

      if (sortField === 'name') {
        valA = resolveBodJobIsbn(a).toLowerCase()
        valB = resolveBodJobIsbn(b).toLowerCase()
      } else if (sortField === 'eisbn') {
        valA = (a.eisbn || '').toLowerCase()
        valB = (b.eisbn || '').toLowerCase()
      } else if (sortField === 'revision') {
        valA = (a.revision || '').toLowerCase()
        valB = (b.revision || '').toLowerCase()
      } else if (sortField === 'fastrack') {
        valA = a.is_fastrack ? 1 : 0
        valB = b.is_fastrack ? 1 : 0
      } else if (sortField === 'pages') {
        valA = Number(a.pdf_page_count) || 0
        valB = Number(b.pdf_page_count) || 0
      } else if (sortField === 'type') {
        valA = (a.pdf_type || '').toLowerCase()
        valB = (b.pdf_type || '').toLowerCase()
      } else if (sortField === 'language') {
        valA = (a.pdf_language || '').toLowerCase()
        valB = (b.pdf_language || '').toLowerCase()
      } else if (sortField === 'assignee') {
        valA = getUserDisplayName(a.current_assignee).toLowerCase()
        valB = getUserDisplayName(b.current_assignee).toLowerCase()
      } else if (sortField === 'status') {
        valA = getStatusText(a).toLowerCase()
        valB = getStatusText(b).toLowerCase()
      } else if (sortField === 'progress') {
        valA = a.status === 'Completed' ? 100 : Math.round((a.current_stage_index / 3) * 100)
        valB = b.status === 'Completed' ? 100 : Math.round((b.current_stage_index / 3) * 100)
      } else if (sortField === 'created') {
        valA = a.created_at ? new Date(a.created_at).getTime() : 0
        valB = b.created_at ? new Date(b.created_at).getTime() : 0
        if (valA === valB) {
          valA = a.id || 0
          valB = b.id || 0
        }
      } else if (sortField === 'dueDate') {
        valA = a.due_date ? new Date(a.due_date).getTime() : 0
        valB = b.due_date ? new Date(b.due_date).getTime() : 0
      } else if (sortField === 'dispatchedDate') {
        const dateA = a.dispatched_at || getCompletedDate(a)
        const dateB = b.dispatched_at || getCompletedDate(b)
        valA = dateA ? new Date(dateA).getTime() : 0
        valB = dateB ? new Date(dateB).getTime() : 0
      }

      if (valA < valB) return sortDirection === 'asc' ? -1 : 1
      if (valA > valB) return sortDirection === 'asc' ? 1 : -1
      return 0
    }

    const aIsCompleted = isJobCompleted(a)
    const bIsCompleted = isJobCompleted(b)
    if (aIsCompleted && !bIsCompleted) return 1
    if (!aIsCompleted && bIsCompleted) return -1

    const aIsSuspended = a.status === 'Suspended'
    const bIsSuspended = b.status === 'Suspended'
    if (aIsSuspended && !bIsSuspended) return 1
    if (!aIsSuspended && bIsSuspended) return -1

    // Both active
    if (!aIsCompleted && !bIsCompleted) {
      return new Date(a.created_at).getTime() - new Date(b.created_at).getTime()
    }

    // Both completed
    return new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
  })

  const hasActiveFilters = searchQuery.trim() !== '' || cardFilter !== 'all' || assigneeFilter !== 'all' || isDateFilterActive || hasColFilters || sortField !== null
  const clearFilters = () => {
    setSearchQuery('')
    setCardFilter('all')
    setAssigneeFilter('all')
    setDatePreset('all')
    setCustomFromDate('')
    setCustomToDate('')
    clearColFilters()
    setSortField(null)
    setSortDirection('asc')
  }

  // CSV rows still awaiting their PDF, shown in the table under the Add Job / All views.
  // Only the ISBN, eISBN and language column filters narrow them; job-only filters hide them.
  const csvTableRows = (() => {
    const csvViews = ['all', 'total_all', 'add_job_all', 'add_job_awaiting_pdf']
    if (!csvViews.includes(cardFilter)) return []
    if (colFilters.status !== 'all' || colFilters.assignee !== 'all' || colFilters.stage !== 'all' ||
      colFilters.type !== 'all' || colFilters.revision !== 'all' || colFilters.fastrack !== 'all' ||
      colFilters.pages || colFilters.created || colFilters.dueDate || colFilters.dispatchedDate) {
      return []
    }
    const isbnQ = colFilters.name.toLowerCase().trim()
    const eisbnQ = colFilters.eisbn.toLowerCase().trim()
    const langQ = colFilters.language !== 'all' ? colFilters.language.toLowerCase() : ''
    return csvPendingItems.filter(item => {
      if (isbnQ && !(item.isbn || '').toLowerCase().includes(isbnQ)) return false
      if (eisbnQ && !(item.eisbn || '').toLowerCase().includes(eisbnQ)) return false
      if (langQ && (item.language || '').toLowerCase() !== langQ) return false
      return true
    })
  })()

  // Lazy rendering: jobs first, then CSV-only rows, sliced to the visible count
  const totalTableRows = filteredJobs.length + csvTableRows.length
  const visibleJobRows = filteredJobs.slice(0, tableVisibleCount)
  const visibleCsvRows = csvTableRows.slice(0, Math.max(0, tableVisibleCount - filteredJobs.length))

  // Test logging: what the table is working with on each render
  useEffect(() => {
    console.log('[BOD test] table state', {
      viewMode,
      cardFilter,
      jobs: jobs.length,
      csvPendingItems: csvPendingItems.length,
      filteredJobs: filteredJobs.length,
      csvTableRows: csvTableRows.length,
      visibleJobRows: visibleJobRows.length,
      visibleCsvRows: visibleCsvRows.length,
      tableVisibleCount,
    })
  }, [viewMode, cardFilter, jobs.length, csvPendingItems.length, filteredJobs.length, csvTableRows.length, tableVisibleCount])

  // Start again from the first page whenever the filters change
  useEffect(() => {
    setTableVisibleCount(TABLE_PAGE_SIZE)
    if (tableScrollRef.current) tableScrollRef.current.scrollTop = 0
  }, [cardFilter, datePreset, assigneeFilter, searchQuery, JSON.stringify(colFilters)])

  // Load the next page when the sentinel row at the bottom scrolls into view
  useEffect(() => {
    const root = tableScrollRef.current
    const sentinel = tableSentinelRef.current
    if (!root || !sentinel || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some(e => e.isIntersecting)) {
          setTableVisibleCount(c => c + TABLE_PAGE_SIZE)
        }
      },
      { root, rootMargin: '200px' }
    )
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [tableVisibleCount, totalTableRows])

  // Jobs eligible for dispatch in the currently filtered list (must be in Ready to Dispatch, not completed, and have completed QC deliverables)
  const dispatchableJobs = filteredJobs.filter(j => j.current_stage_name === 'Ready to Dispatch' && !isJobCompleted(j) && (j.is_dispatchable !== false))
  const allDispatchableSelected = dispatchableJobs.length > 0 && dispatchableJobs.every(j => selectedJobIds.includes(j.id))

  const toggleSelectAllDispatchable = () => {
    if (allDispatchableSelected) {
      setSelectedJobIds(prev => prev.filter(id => !dispatchableJobs.some(j => j.id === id)))
    } else {
      setSelectedJobIds(prev => Array.from(new Set([...prev, ...dispatchableJobs.map(j => j.id)])))
    }
  }

  const toggleSelectJob = (jobId: number) => {
    setSelectedJobIds(prev =>
      prev.includes(jobId) ? prev.filter(id => id !== jobId) : [...prev, jobId]
    )
  }

  const handleSingleDispatch = async (e: React.MouseEvent, jobId: number, jobName?: string) => {
    e.stopPropagation()
    setConfirmDispatchModal({
      type: 'single',
      jobId,
      jobName: jobName || `Job #${jobId}`
    })
  }

  const executeSingleDispatch = async (jobId: number) => {
    setConfirmDispatchModal(null)
    setDispatchingJobId(jobId)
    try {
      await api.post(`/bod/jobs/${jobId}/dispatch`, {
        dispatched_by: viewer?.username || undefined
      })
      toast.success("Job dispatched successfully and uploaded to FTP!")
      setSelectedJobIds(prev => prev.filter(id => id !== jobId))
      fetchJobs()
    } catch (err: any) {
      toast.error(err.response?.data?.detail || "Failed to dispatch job to FTP")
    } finally {
      setDispatchingJobId(null)
    }
  }

  const handleBulkDispatch = async () => {
    if (selectedJobIds.length === 0) return
    setManualSendEmail(false)
    try {
      const { data } = await api.get('/bod/jobs/dispatch-email-defaults')
      setManualToEmail(data?.to_email || '')
      setManualCcEmails(data?.cc_emails || '')
      setManualCustomerContact(data?.customer_contact || 'Customer')
      setManualDeliveryPath(data?.delivery_path || '')
    } catch {
      // Fallback to empty defaults if endpoint is unavailable
    }
    setConfirmDispatchModal({
      type: 'bulk',
      mode: 'ftp',
      jobIds: [...selectedJobIds]
    })
  }

  const handleBulkManualDispatch = async () => {
    if (selectedJobIds.length === 0) return
    setManualSendEmail(false)
    try {
      const { data } = await api.get('/bod/jobs/dispatch-email-defaults')
      setManualToEmail(data?.to_email || '')
      setManualCcEmails(data?.cc_emails || '')
      setManualCustomerContact(data?.customer_contact || 'Customer')
      setManualDeliveryPath(data?.delivery_path || '')
    } catch {
      // Fallback to empty defaults if endpoint is unavailable
    }
    setConfirmDispatchModal({
      type: 'bulk',
      mode: 'manual',
      jobIds: selectedJobIds
    })
  }

  const executeBulkManualDispatch = async (jobIds: number[]) => {
    if (jobIds.length === 0) return
    setConfirmDispatchModal(null)
    setIsBulkManualDispatching(true)
    try {
      const response = await api.post(
        '/bod/jobs/bulk-manual-dispatch',
        {
          job_ids: jobIds,
          dispatched_by: viewer?.username || undefined,
          send_email: manualSendEmail,
          to_email: manualToEmail,
          cc_emails: manualCcEmails,
        },
        { responseType: 'blob' }
      )
      const disposition = response.headers?.['content-disposition'] as string | undefined
      const match = disposition?.match(/filename[^;=\n]*=((['"]).*?\2|[^;\n]*)/)
      const filename = match?.[1]?.replace(/['"]/g, '') || `bod_manual_dispatch.zip`

      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', filename)
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)

      toast.success(`Manual dispatch completed for ${jobIds.length} job(s)!`)
      setSelectedJobIds([])
      fetchJobs()
    } catch (err: any) {
      let msg = getApiErrorMessage(err, 'Failed to complete bulk manual dispatch')
      if (err?.response?.data instanceof Blob) {
        try {
          const text = await err.response.data.text()
          const parsed = JSON.parse(text)
          if (parsed?.detail) msg = String(parsed.detail)
        } catch {
          // ignore
        }
      }
      toast.error(msg)
    } finally {
      setIsBulkManualDispatching(false)
    }
  }

  const executeBulkDispatch = async (jobIds: number[]) => {
    setConfirmDispatchModal(null)
    setIsBulkDispatching(true)
    try {
      const { data } = await api.post('/bod/jobs/bulk-dispatch', {
        job_ids: jobIds,
        dispatched_by: viewer?.username || undefined,
        send_email: manualSendEmail,
        to_email: manualToEmail,
        cc_emails: manualCcEmails,
      })
      if (data.failed_count === 0) {
        toast.success(`All ${data.success_count} job(s) dispatched successfully to FTP!`)
        setSelectedJobIds([])
      } else if (data.success_count === 0) {
        const failedItems = data.results
          .filter((r: any) => !r.success)
          .map((r: any) => `Job #${r.job_id}${r.job_name ? ` (${r.job_name})` : ''}: ${r.error}`)
          .join('\n')
        toast.error(`Dispatch failed for all jobs:\n${failedItems}`)
      } else {
        const failedIds = data.results.filter((r: any) => !r.success).map((r: any) => r.job_id)
        const failedNames = data.results
          .filter((r: any) => !r.success)
          .map((r: any) => `Job #${r.job_id}${r.job_name ? ` (${r.job_name})` : ''}`)
          .join(', ')
        toast.warning(
          `${data.success_count} job(s) dispatched, ${data.failed_count} failed. Failed: ${failedNames}`
        )
        setSelectedJobIds(failedIds)
      }
      fetchJobs()
    } catch (err: any) {
      toast.error(err.response?.data?.detail || "Failed to execute bulk dispatch")
    } finally {
      setIsBulkDispatching(false)
    }
  }

  return (
    <div className="space-y-6 w-full mx-auto p-6 text-text">
      {/* Header */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-4">

          {(isAdmin || hasRole('Accessibility Specialist Manager')) && (
            <button
              onClick={() => navigate('/bod/report')}
              className="p-1.5 text-muted hover:text-text hover:bg-white/5 rounded-md transition-colors"
            >
              <ArrowLeft size={18} />
            </button>
          )}
          <div className="flex items-center gap-3">
            <div className="p-2 bg-accent rounded-lg">
              <FolderOpen size={20} className="text-primary" />
            </div>
            <div>
              <h1 className="text-xl font-bold font-serif text-text m-0">Books on Demand</h1>
              <p className="text-sm text-muted">
                {totalJobs} job{totalJobs !== 1 ? 's' : ''} {hasBaseFiltersActive && totalJobs !== jobs.length ? `(filtered from ${jobs.length})` : ''}
              </p>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex items-center bg-card border border-border rounded-lg p-0.5 shrink-0">
            <button
              onClick={() => setViewMode('grid')}
              className={`p-1.5 rounded-md transition-colors ${viewMode === 'grid' ? 'bg-accent text-primary shadow-sm' : 'text-muted hover:text-text'}`}
              title="Grid View"
            >
              <LayoutGrid size={15} />
            </button>
            <button
              onClick={() => setViewMode('list')}
              className={`p-1.5 rounded-md transition-colors ${viewMode === 'list' ? 'bg-accent text-primary shadow-sm' : 'text-muted hover:text-text'}`}
              title="List View"
            >
              <List size={15} />
            </button>
          </div>

          {(() => {
            const jobAnalysisList = jobs.filter(
              j =>
                j.current_stage_name === 'Job Analysis' &&
                !isJobCompleted(j) &&
                j.status !== 'Suspended' &&
                j.status !== 'Hold' &&
                Boolean(j.current_assignee) &&
                Boolean(viewer) &&
                (String(j.current_assignee) === String(viewer?.username || '') ||
                  String(j.current_assignee) === String(viewer?.id || ''))
            )
            if (!isAdmin && !isManager && !hasRole('Accessibility Specialist Manager') && jobAnalysisList.length === 0) {
              return null
            }
            return (
              <Button
                variant="outline"
                disabled={jobAnalysisList.length === 0}
                onClick={() => {
                  setModalPdfJobIds(jobAnalysisList.map(j => j.id))
                  setShowDownloadPdfsModal(true)
                }}
                leftIcon={<Download size={15} />}
              >
                Download PDFs ({jobAnalysisList.length})
              </Button>
            )
          })()}

          <Button
            variant="outline"
            onClick={() => navigate('/bod/ignore-analysis-report')}
            leftIcon={<AlertCircle size={15} />}
          >
            Ignored Errors Report
          </Button>

          {(isAdmin || hasRole('Accessibility Specialist Manager')) && (
            <Button onClick={() => setShowAddJobModal(true)} leftIcon={<Plus size={15} />}>
              Create Job
            </Button>
          )}
        </div>
      </div>

      {/* Metrics Section: 2 Compact Rows */}
      <div className="space-y-1.5">
        {/* Row 1: Deadlines & Dates (Overdue, Fastrack, Today Due, Today Receipt, Date Filters, Total) */}
        <div>
          <div className="flex items-center justify-between mb-1 px-0.5">
            <span className="text-[10px] font-bold tracking-wider uppercase text-muted flex items-center gap-1.5">
              <Clock size={12} className="text-orange-500" />
              Deadlines & Date Filters
            </span>
            {isDateFilterActive && (
              <span className="text-[9px] text-primary font-medium bg-primary/10 px-2 py-0.5 rounded-full">
                Date filter active: {dateFilteredCount} matching job{dateFilteredCount !== 1 ? 's' : ''}
              </span>
            )}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-9 gap-2">
            {/* 1. Overdue */}
            <div
              onClick={() => setCardFilter(cardFilter === 'overdue' ? 'all' : 'overdue')}
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm col-span-1 min-h-[62px] ${cardFilter === 'overdue' ? 'border-red-500/60 ring-2 ring-red-500/20' : 'border-border/80 hover:border-red-500/40'}`}
            >
              <div className="flex items-center justify-between">
                <span className="text-[9px] text-red-500 font-bold uppercase tracking-wider">Overdue</span>
                <div className="p-1 bg-red-500/10 text-red-600 rounded">
                  <Clock size={12} />
                </div>
              </div>
              <div className="flex items-baseline justify-between mt-1">
                <span className="text-lg font-bold text-red-600 leading-none">{overdueJobs}</span>
                <span className="text-[8px] text-red-500/80 truncate">Past due</span>
              </div>
            </div>

            {/* 2. Fastrack (placed before Today Due) */}
            <div
              onClick={() => setCardFilter(cardFilter === 'fastrack' ? 'all' : 'fastrack')}
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm col-span-1 min-h-[62px] ${cardFilter === 'fastrack' ? 'border-amber-500/60 ring-2 ring-amber-500/20 bg-amber-500/[0.04]' : 'border-border/80 hover:border-amber-500/40'}`}
              title="Click to view all active Fastrack jobs"
            >
              <div className="flex items-center justify-between">
                <span className="text-[9px] text-amber-600 font-bold uppercase tracking-wider truncate">Fastrack</span>
                <div className="p-1 bg-amber-500/10 text-amber-600 rounded">
                  <Zap size={12} className="fill-amber-500 text-amber-500" />
                </div>
              </div>
              <div className="flex items-baseline justify-between mt-1">
                <span className="text-lg font-bold text-amber-600 leading-none">{fastrackJobsCount}</span>
                <span className="text-[8px] text-amber-600/80 truncate">Priority</span>
              </div>
            </div>

            {/* 3. Today / Selected Date Due (Light Butter #FEF3C7) */}
            <div
              onClick={() => setCardFilter(cardFilter === 'today_due' ? 'all' : 'today_due')}
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm col-span-1 min-h-[62px] ${cardFilter === 'today_due' ? 'border-[#FCD34D] ring-2 ring-[#FEF3C7]/60 bg-[#FEF3C7]' : 'border-border/80 hover:border-[#FCD34D]'}`}
            >
              <div className="flex items-center justify-between">
                <span className="text-[9px] text-[#B45309] font-bold uppercase tracking-wider truncate">
                  {datePreset === 'today' || datePreset === 'all'
                    ? 'Today Due'
                    : datePreset === 'tomorrow'
                      ? 'Tomorrow Due'
                      : datePreset === 'yesterday'
                        ? 'Yesterday Due'
                        : datePreset === 'month'
                          ? `${MONTH_NAMES[selectedMonth]} ${selectedYear} Due`
                          : 'Period Due'}
                </span>
                <div className="p-1 bg-[#FEF3C7] text-[#B45309] rounded">
                  <Calendar size={12} className="text-[#D97706]" />
                </div>
              </div>
              <div className="flex items-baseline justify-between mt-1">
                <span className="text-lg font-bold text-[#92400E] leading-none">{todayDueTotalJobs}</span>
                <span className="text-[8px] text-[#B45309]/80 truncate">
                  {/* {datePreset === 'today' || datePreset === 'all'
                    ? 'Due today'
                    : datePreset === 'tomorrow'
                      ? 'Due tomorrow'
                      : datePreset === 'yesterday'
                        ? 'Due yesterday'
                        : datePreset === 'month'
                          ? `1–${getMonthEndDay(selectedMonth, selectedYear, new Date())} ${MONTH_NAMES[selectedMonth]}`
                          : 'Due in range'} */}
                  Dispatched {todayDueCompletedJobs}
                </span>
              </div>
            </div>

            {/* 4. Today / Selected Date Receipt */}
            <div
              onClick={() => setCardFilter(cardFilter === 'total_intake' ? 'all' : 'total_intake')}
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm col-span-1 min-h-[62px] ${cardFilter === 'total_intake' ? 'border-primary/60 ring-2 ring-primary/20' : 'border-border/80 hover:border-primary/40'}`}
            >
              <div className="flex items-center justify-between">
                <span className="text-[9px] text-primary font-bold uppercase tracking-wider truncate">
                  {datePreset === 'today' || datePreset === 'all'
                    ? 'Today Receipt'
                    : datePreset === 'yesterday'
                      ? 'Yesterday Receipt'
                      : datePreset === 'tomorrow'
                        ? 'Tomorrow Receipt'
                        : datePreset === 'month'
                          ? `${MONTH_NAMES[selectedMonth]} ${selectedYear} Receipt`
                          : 'Period Receipt'}
                </span>
                <div className="p-1 bg-primary/10 text-primary rounded">
                  <Layers size={12} />
                </div>
              </div>
              <div className="flex items-baseline justify-between mt-1">
                <span className="text-lg font-bold text-primary leading-none">{totalIntakeJobs}</span>
                <span className="text-[9px] font-bold text-primary truncate">
                  {datePreset === 'month'
                    ? `1–${getMonthEndDay(selectedMonth, selectedYear, new Date())} ${MONTH_NAMES[selectedMonth]}`
                    : 'Intake count'}
                </span>
              </div>
            </div>

            {/* 5. Date Filters Card */}
            <div
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between transition-all duration-200 shadow-xs col-span-1 sm:col-span-2 lg:col-span-3 xl:col-span-4 min-h-[62px] ${isDateFilterActive ? 'border-primary/60 ring-2 ring-primary/20 bg-primary/[0.02]' : 'border-border/80 hover:border-primary/30'}`}
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5 pb-1 border-b border-border/50">
                <div className="flex items-center gap-1.5">
                  <div className="p-0.5 bg-primary/10 text-primary rounded">
                    <Calendar size={11} />
                  </div>
                  <span className="text-[9px] font-bold text-primary uppercase tracking-wider">Date Filters</span>
                </div>

                {isDateFilterActive && (
                  <div className="flex items-center gap-1">
                    <span className="text-[8px] text-primary font-bold bg-primary/10 px-1.5 py-0.5 rounded">
                      {dateFilteredCount} jobs
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setDatePreset('all')
                        setCustomFromDate('')
                        setCustomToDate('')
                      }}
                      className="text-[8px] text-muted hover:text-red-500 font-semibold px-1 py-0.5 rounded hover:bg-red-500/10 transition-colors"
                      title="Clear date filter"
                    >
                      Reset
                    </button>
                  </div>
                )}
              </div>

              {/* Preset buttons + Month dropdown + Custom Date Picker */}
              <div className="flex flex-wrap items-center justify-between gap-1 pt-1">
                <div className="flex items-center gap-1 flex-wrap">
                  {[
                    { id: 'all', label: 'All' },
                    { id: 'yesterday', label: 'Yesterday' },
                    { id: 'today', label: 'Today' },
                    { id: 'tomorrow', label: 'Tomorrow' },
                  ].map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => setDatePreset(p.id as any)}
                      className={`px-1.5 py-0.5 rounded text-[9px] font-semibold transition-all border ${datePreset === p.id
                        ? 'bg-primary text-primary-foreground border-primary shadow-xs'
                        : 'bg-background/60 border-border/60 text-muted hover:text-text hover:bg-accent/50'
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
                            className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-semibold transition-all border cursor-pointer ${isMonthActive
                              ? 'bg-primary text-primary-foreground border-primary shadow-xs'
                              : 'bg-background/60 border-border/60 text-muted hover:text-text hover:bg-accent/50'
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
                                    className="w-11 text-center bg-transparent border-0 text-[11px] font-bold text-text py-0.5 focus:outline-none focus:ring-0"
                                    title="Type year or use < > buttons"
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
                                    updateYear(now.getFullYear())
                                    setSelectedMonth(now.getMonth())
                                    setDatePreset('month')
                                    setMonthMenuOpen(false)
                                  }}
                                  className="text-[8px] font-semibold text-primary bg-primary/10 hover:bg-primary/20 px-1.5 py-0.5 rounded-full transition-colors cursor-pointer"
                                  title="Jump to current month & year"
                                >
                                  This Month
                                </button>
                              </div>
                              <div className="grid grid-cols-3 gap-1">
                                {MONTH_NAMES.map((mName, mIdx) => {
                                  const isCurrentCalMonth =
                                    selectedYear === now.getFullYear() && mIdx === now.getMonth()
                                  const endDay = getMonthEndDay(mIdx, selectedYear, now)
                                  const isSelected = isMonthActive && selectedMonth === mIdx
                                  return (
                                    <button
                                      key={mName}
                                      type="button"
                                      onClick={() => {
                                        setSelectedMonth(mIdx)
                                        setDatePreset('month')
                                        setMonthMenuOpen(false)
                                      }}
                                      className={`flex flex-col items-start px-2 py-1.5 rounded-lg border text-left transition-all cursor-pointer ${isSelected
                                        ? 'bg-primary text-primary-foreground border-primary shadow-xs'
                                        : 'bg-background/60 border-border/50 text-text hover:bg-accent/60 hover:border-primary/40'
                                        }`}
                                    >
                                      <div className="flex items-center justify-between w-full">
                                        <span className="text-[10px] font-bold leading-none">{mName}</span>
                                        {isCurrentCalMonth && (
                                          <span
                                            className={`w-1.5 h-1.5 rounded-full ${isSelected ? 'bg-primary-foreground' : 'bg-primary'
                                              }`}
                                          />
                                        )}
                                      </div>
                                      <span
                                        className={`text-[8px] mt-0.5 leading-none ${isSelected ? 'text-primary-foreground/85' : 'text-muted'
                                          }`}
                                      >
                                        1–{endDay}
                                      </span>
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
                    onClick={() => setDatePreset('custom')}
                    className={`px-1.5 py-0.5 rounded text-[9px] font-semibold transition-all border ${datePreset === 'custom'
                      ? 'bg-primary text-primary-foreground border-primary shadow-xs'
                      : 'bg-background/60 border-border/60 text-muted hover:text-text hover:bg-accent/50'
                      }`}
                  >
                    Custom
                  </button>
                </div>

                {datePreset === 'custom' && (
                  <div className="flex items-center gap-1 text-[9px]">
                    <div className="flex items-center gap-1 bg-background/60 border border-border/70 rounded px-1 py-0.5">
                      <span className="text-[8px] text-muted uppercase font-bold">From</span>
                      <input
                        type="date"
                        value={customFromDate}
                        onChange={(e) => setCustomFromDate(e.target.value)}
                        className="bg-transparent border-0 text-[9px] text-text p-0 focus:outline-none focus:ring-0 cursor-pointer"
                      />
                    </div>
                    <div className="flex items-center gap-1 bg-background/60 border border-border/70 rounded px-1 py-0.5">
                      <span className="text-[8px] text-muted uppercase font-bold">To</span>
                      <input
                        type="date"
                        value={customToDate}
                        onChange={(e) => setCustomToDate(e.target.value)}
                        className="bg-transparent border-0 text-[9px] text-text p-0 focus:outline-none focus:ring-0 cursor-pointer"
                      />
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* 6. Total Jobs (placed next to Date Filters) */}
            <div
              onClick={() => setCardFilter(cardFilter === 'total_all' || cardFilter === 'all' ? 'all' : 'total_all')}
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm col-span-1 min-h-[62px] ${(cardFilter === 'total_all' || (cardFilter === 'all' && hasActiveFilters)) ? 'border-primary/60 ring-2 ring-primary/20' : 'border-border/80 hover:border-primary/40'}`}
              title="Show all jobs"
            >
              <div className="flex items-center justify-between">
                <span className="text-[9px] font-bold text-primary uppercase tracking-wider truncate">Total</span>
                <div className="p-1 bg-primary/10 text-primary rounded">
                  <Layers size={12} />
                </div>
              </div>
              <div className="flex items-baseline justify-between mt-1">
                <span className="text-lg font-bold text-text leading-none">
                  {baseJobs.filter(j => j.status !== 'Suspended').length}
                </span>
                <span className="text-xs font-bold text-primary truncate">
                  {baseJobs.filter(j => j.status !== 'Suspended').reduce((sum, j) => sum + (Number(j.pdf_page_count) || 0), 0).toLocaleString()} pp
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Row 2: Workflow Stages */}
        <div>
          <div className="flex items-center justify-between mb-1 px-0.5">
            <span className="text-[10px] font-bold tracking-wider uppercase text-muted flex items-center gap-1.5">
              <Layers size={12} className="text-primary" />
              Workflow Stages
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-9 gap-2">
            {/* 1. Add Job Stage */}
            <div
              onClick={() => setCardFilter(cardFilter === 'add_job_all' ? 'all' : 'add_job_all')}
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm col-span-1 min-h-[62px] ${cardFilter === 'add_job_all' ? 'border-blue-400 ring-2 ring-blue-300/40' : 'border-border/80 hover:border-blue-500/40'}`}
              title="Awaiting queue: PDFs received without a CSV match, and CSV rows without a PDF yet"
            >
              <div className="flex items-center justify-between pb-1 border-b border-border/50">
                <div className="flex items-center gap-1">
                  <div className="p-0.5 bg-blue-500/10 text-blue-600 rounded">
                    <FileText size={11} />
                  </div>
                  <span className="text-[9px] font-bold text-blue-600 uppercase tracking-wider truncate">Add Job</span>
                </div>
                <span className="px-1 py-0.5 rounded text-[8px] font-bold bg-blue-500/10 text-blue-600 whitespace-nowrap">
                  Total {addJobTotal}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-1 pt-1">
                <div
                  onClick={(e) => { e.stopPropagation(); setCardFilter(cardFilter === 'add_job_awaiting_csv' ? 'add_job_all' : 'add_job_awaiting_csv') }}
                  className={`flex items-center justify-between px-1 py-0.5 rounded bg-blue-500/5 cursor-pointer hover:bg-blue-500/15 ${cardFilter === 'add_job_awaiting_csv' ? 'ring-1 ring-blue-400' : ''}`}
                  title="PDF received, not in any CSV. Click to show only these">
                  <span className="text-[7.5px] font-semibold text-blue-600 leading-tight">
                    <span className="block">Awaiting</span>
                    <span className="block font-bold">CSV</span>
                  </span>
                  <span className="text-[10px] font-bold text-text">{addJobPdfOnlyCount}</span>
                </div>
                <div
                  onClick={(e) => { e.stopPropagation(); setCardFilter(cardFilter === 'add_job_awaiting_pdf' ? 'add_job_all' : 'add_job_awaiting_pdf') }}
                  className={`flex items-center justify-between px-1 py-0.5 rounded bg-blue-500/5 cursor-pointer hover:bg-blue-500/15 ${cardFilter === 'add_job_awaiting_pdf' ? 'ring-1 ring-blue-400' : ''}`}
                  title="CSV row received, PDF not yet received. Click to show only these">
                  <span className="text-[7.5px] font-semibold text-blue-600 leading-tight">
                    <span className="block">Awaiting</span>
                    <span className="block font-bold">PDF</span>
                  </span>
                  <span className="text-[10px] font-bold text-text">{addJobCsvOnlyCount}</span>
                </div>
              </div>
            </div>

            {/* Container for Job Analysis, Production & QC */}
            <div className="col-span-1 sm:col-span-2 lg:col-span-3 xl:col-span-5 grid grid-cols-1 sm:grid-cols-12 gap-2 min-w-0">
              {/* 2. Job Analysis */}
              <div
                className={`bg-card border rounded-lg px-2 py-1.5 flex flex-col justify-between transition-all duration-200 shadow-xs hover:shadow-sm min-h-[62px] min-w-0 sm:col-span-3 ${cardFilter.startsWith('analysis') || cardFilter.startsWith('fresh') ? 'border-cyan-500/60 ring-2 ring-cyan-500/20' : 'border-border/80 hover:border-cyan-500/30'}`}
              >
                <div className="flex items-center justify-between pb-1 border-b border-border/50 gap-1">
                  <div
                    onClick={() => setCardFilter(cardFilter === 'analysis_all' ? 'all' : 'analysis_all')}
                    className="flex items-center gap-1 cursor-pointer select-none group/title min-w-0"
                    title="Show all Job Analysis jobs"
                  >
                    <div className="p-0.5 bg-cyan-500/10 text-cyan-600 rounded group-hover/title:bg-cyan-500/20 transition-colors shrink-0">
                      <Plus size={11} />
                    </div>
                    <span className="text-[9px] font-bold text-cyan-600 uppercase tracking-wider group-hover/title:underline truncate">Job Analysis</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'analysis_all' ? 'all' : 'analysis_all')}
                    className={`px-1 py-0.5 rounded text-[8px] font-bold transition-colors shrink-0 whitespace-nowrap ${cardFilter === 'analysis_all' ? 'bg-cyan-600 text-white' : 'bg-cyan-500/10 text-cyan-600 hover:bg-cyan-500/20'}`}
                    title="Show all Job Analysis jobs"
                  >
                    Total {analysisTotal}
                  </button>
                </div>

                <div className="grid grid-cols-2 gap-1 pt-1 min-w-0">
                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'analysis_previous' ? 'all' : 'analysis_previous')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'analysis_previous' ? 'bg-cyan-500/10 border-cyan-500/40 ring-1 ring-cyan-500/30' : 'bg-background/60 border-border/60 hover:border-cyan-500/30 hover:bg-accent/40'}`}
                    title="Job Analysis jobs added in previous days"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7.5px] font-bold uppercase tracking-tight text-cyan-600/80 flex items-center gap-0.5 truncate">
                        <span className="w-1.5 h-1.5 rounded-full bg-cyan-400/60 shrink-0"></span>
                        Backlog
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{analysisPreviousJobs}</span>
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'analysis_today' ? 'all' : 'analysis_today')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'analysis_today' ? 'bg-cyan-500/10 border-cyan-500/40 ring-1 ring-cyan-500/30' : 'bg-background/60 border-border/60 hover:border-cyan-500/30 hover:bg-accent/40'}`}
                    title="Job Analysis jobs added today"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7.5px] font-bold uppercase tracking-tight text-cyan-600 flex items-center gap-0.5 truncate">
                        <span className="w-1.5 h-1.5 rounded-full bg-cyan-500 animate-pulse shrink-0"></span>
                        Today
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{analysisTodayJobs}</span>
                    </div>
                  </button>
                </div>
              </div>

              {/* 3. Production: subdivided into YTS, In-Form, In-Form QC, and Accessibility */}
              <div
                className={`bg-card border rounded-lg px-2 py-1.5 flex flex-col justify-between transition-all duration-200 shadow-xs hover:shadow-sm min-h-[62px] min-w-0 sm:col-span-5 ${cardFilter.startsWith('prod_') ? 'border-purple-500/60 ring-2 ring-purple-500/20' : 'border-border/80 hover:border-purple-500/30'}`}
              >
                <div className="flex items-center justify-between pb-1 border-b border-border/50 gap-1">
                  <div
                    onClick={() => setCardFilter(cardFilter === 'prod_all' ? 'all' : 'prod_all')}
                    className="flex items-center gap-1 cursor-pointer select-none group/title min-w-0"
                    title="Show all Production jobs"
                  >
                    <div className="p-0.5 bg-purple-500/10 text-purple-600 rounded group-hover/title:bg-purple-500/20 transition-colors shrink-0">
                      <RefreshCw size={11} />
                    </div>
                    <span className="text-[9px] font-bold text-purple-600 uppercase tracking-wider group-hover/title:underline truncate">Production</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'prod_all' ? 'all' : 'prod_all')}
                    className={`px-1 py-0.5 rounded text-[8px] font-bold transition-colors shrink-0 whitespace-nowrap ${cardFilter === 'prod_all' ? 'bg-purple-600 text-white' : 'bg-purple-500/10 text-purple-600 hover:bg-purple-500/20'}`}
                    title="Show all Production jobs"
                  >
                    Total {prodTotal}
                  </button>
                </div>

                <div className="grid grid-cols-4 gap-1 pt-1 min-w-0">
                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'prod_yts' ? 'all' : 'prod_yts')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'prod_yts' ? 'bg-amber-500/10 border-amber-500/40 ring-1 ring-amber-500/30' : 'bg-background/60 border-border/60 hover:border-amber-500/30 hover:bg-accent/40'}`}
                    title="Assigned, pending PDF download"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7px] font-bold uppercase tracking-tight text-amber-600 flex items-center gap-0.5 truncate">
                        <span className="w-1.5 h-1.5 rounded-full bg-amber-500 shrink-0"></span>
                        YTS
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{prodYtsJobs}</span>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'prod_in_progress_inform' ? 'all' : 'prod_in_progress_inform')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'prod_in_progress_inform' ? 'bg-purple-500/10 border-purple-500/40 ring-1 ring-purple-500/30' : 'bg-background/60 border-border/60 hover:border-purple-500/30 hover:bg-accent/40'}`}
                    title="In-Progress (In-Form)"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7px] font-bold uppercase tracking-tight text-purple-600 flex items-center gap-0.5 truncate">
                        <span className="w-1.5 h-1.5 rounded-full bg-purple-500 animate-pulse shrink-0"></span>
                        IN-FORM
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{prodInProgressInformJobs}</span>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'prod_in_progress_inform_qc' ? 'all' : 'prod_in_progress_inform_qc')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'prod_in_progress_inform_qc' ? 'bg-fuchsia-500/10 border-fuchsia-500/40 ring-1 ring-fuchsia-500/30' : 'bg-background/60 border-border/60 hover:border-fuchsia-500/30 hover:bg-accent/40'}`}
                    title="In-Progress (In-Form QC)"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7px] font-bold uppercase tracking-tight text-fuchsia-600 flex items-center gap-0.5 truncate">
                        <span className="w-1.5 h-1.5 rounded-full bg-fuchsia-500 animate-pulse shrink-0"></span>
                        IN-FORM QC
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{prodInProgressInformQcJobs}</span>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'prod_in_progress_accessibility' ? 'all' : 'prod_in_progress_accessibility')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'prod_in_progress_accessibility' ? 'bg-indigo-500/10 border-indigo-500/40 ring-1 ring-indigo-500/30' : 'bg-background/60 border-border/60 hover:border-indigo-500/30 hover:bg-accent/40'}`}
                    title="In-Progress (Accessibility)"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7px] font-bold uppercase tracking-tight text-indigo-600 flex items-center gap-0.5 truncate">
                        <span className="w-1.5 h-1.5 rounded-full bg-indigo-500 animate-pulse shrink-0"></span>
                        ACCESSIBILITY
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{prodInProgressAccessibilityJobs}</span>
                    </div>
                  </button>
                </div>
              </div>

              {/* 4. QC: subdivided into YTS and In Progress */}
              <div
                className={`bg-card border rounded-lg px-2 py-1.5 flex flex-col justify-between transition-all duration-200 shadow-xs hover:shadow-sm min-h-[62px] min-w-0 sm:col-span-4 ${cardFilter.startsWith('qc_') ? 'border-blue-500/60 ring-2 ring-blue-500/20' : 'border-border/80 hover:border-blue-500/30'}`}
              >
                <div className="flex items-center justify-between pb-1 border-b border-border/50 gap-1">
                  <div
                    onClick={() => setCardFilter(cardFilter === 'qc_all' ? 'all' : 'qc_all')}
                    className="flex items-center gap-1 cursor-pointer select-none group/title min-w-0"
                    title="Show all QC jobs"
                  >
                    <div className="p-0.5 bg-blue-500/10 text-blue-600 rounded group-hover/title:bg-blue-500/20 transition-colors shrink-0">
                      <CheckCircle2 size={11} />
                    </div>
                    <span className="text-[9px] font-bold text-blue-600 uppercase tracking-wider group-hover/title:underline truncate">QC</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'qc_all' ? 'all' : 'qc_all')}
                    className={`px-1 py-0.5 rounded text-[8px] font-bold transition-colors shrink-0 whitespace-nowrap ${cardFilter === 'qc_all' ? 'bg-blue-600 text-white' : 'bg-blue-500/10 text-blue-600 hover:bg-blue-500/20'}`}
                    title="Show all QC jobs"
                  >
                    Total {qcTotal}
                  </button>
                </div>

                <div className="grid grid-cols-3 gap-1 pt-1 min-w-0">
                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'qc_yts' ? 'all' : 'qc_yts')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'qc_yts' ? 'bg-amber-500/10 border-amber-500/40 ring-1 ring-amber-500/30' : 'bg-background/60 border-border/60 hover:border-amber-500/30 hover:bg-accent/40'}`}
                    title="Unassigned in QC"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7.5px] font-bold uppercase tracking-tight text-amber-600 flex items-center gap-0.5 truncate">
                        <span className="w-1.5 h-1.5 rounded-full bg-amber-500 shrink-0"></span>
                        YTS
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{qcYtsJobs}</span>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'qc_in_progress' ? 'all' : 'qc_in_progress')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'qc_in_progress' ? 'bg-blue-500/10 border-blue-500/40 ring-1 ring-blue-500/30' : 'bg-background/60 border-border/60 hover:border-blue-500/30 hover:bg-accent/40'}`}
                    title="Assigned in QC"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7.5px] font-bold uppercase tracking-tight text-blue-600 flex items-center gap-0.5 truncate">
                        <span className="w-1.5 h-1.5 rounded-full bg-blue-500 animate-pulse shrink-0"></span>
                        IN PROG
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{qcInProgressJobs}</span>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setCardFilter(cardFilter === 'qc_revise' ? 'all' : 'qc_revise')}
                    className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'qc_revise' ? 'bg-rose-500/10 border-rose-500/40 ring-1 ring-rose-500/30' : 'bg-background/60 border-border/60 hover:border-rose-500/30 hover:bg-accent/40'}`}
                    title="Revise QC jobs"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[7px] font-bold uppercase tracking-tight text-rose-600 flex items-center gap-0.5 leading-tight">
                        <span className="w-1.5 h-1.5 rounded-full bg-rose-500 shrink-0"></span>
                        <span>
                          <span className="block">Revise</span>
                          <span className="block font-bold">In Prog</span>
                        </span>
                      </span>
                      <span className="text-xs font-bold text-text shrink-0">{qcReviseJobs}</span>
                    </div>
                  </button>
                </div>
              </div>
            </div>

            {/* 5. Ready to Dispatch (Soft Emerald #D1FAE5) */}
            <div
              onClick={() => setCardFilter(cardFilter === 'ready_to_dispatch' ? 'all' : 'ready_to_dispatch')}
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm col-span-1 min-h-[62px] ${cardFilter === 'ready_to_dispatch' ? 'border-[#6EE7B7] ring-2 ring-[#D1FAE5]/60 bg-[#D1FAE5]' : 'border-border/80 hover:border-[#6EE7B7]'}`}
            >
              <div className="flex items-center justify-between pb-1 border-b border-border/50 gap-1">
                <div className="flex items-center gap-1 min-w-0">
                  <div className="p-0.5 bg-[#D1FAE5] text-[#047857] rounded shrink-0">
                    <Send size={11} className="text-[#059669]" />
                  </div>
                  <span className="text-[8.5px] font-bold text-[#065F46] uppercase tracking-tight whitespace-nowrap truncate">Ready to Dispatch</span>
                </div>
                <span className="px-1 py-0.5 rounded text-[8px] font-bold bg-[#D1FAE5] text-[#065F46] whitespace-nowrap shrink-0">
                  Total {dispatchTotal}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-1 pt-1 min-w-0">
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    setCardFilter(cardFilter === 'ready_to_dispatch_fresh' ? 'all' : 'ready_to_dispatch_fresh')
                  }}
                  className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'ready_to_dispatch_fresh' ? 'bg-emerald-500/15 border-emerald-500/50 ring-1 ring-emerald-500/30' : 'bg-background/60 border-border/60 hover:border-emerald-500/30 hover:bg-accent/40'}`}
                  title="Fresh Ready to Dispatch jobs"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[7px] font-bold uppercase tracking-tight text-emerald-700 flex items-center gap-0.5 truncate">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0"></span>
                      FRESH
                    </span>
                    <span className="text-xs font-bold text-text shrink-0">
                      {activeJobs.filter(j => j.current_stage_name === 'Ready to Dispatch' && j.status !== 'Hold' && !isReviseQcJob(j)).length}
                    </span>
                  </div>
                </button>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    setCardFilter(cardFilter === 'ready_to_dispatch_revise' ? 'all' : 'ready_to_dispatch_revise')
                  }}
                  className={`px-1 py-0.5 rounded text-left transition-all border min-w-0 ${cardFilter === 'ready_to_dispatch_revise' ? 'bg-rose-500/10 border-rose-500/40 ring-1 ring-rose-500/30' : 'bg-background/60 border-border/60 hover:border-rose-500/30 hover:bg-accent/40'}`}
                  title="Revise Ready to Dispatch jobs"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[7px] font-bold uppercase tracking-tight text-rose-600 flex items-center gap-0.5 truncate">
                      <span className="w-1.5 h-1.5 rounded-full bg-rose-500 shrink-0"></span>
                      REVISE
                    </span>
                    <span className="text-xs font-bold text-text shrink-0">
                      {activeJobs.filter(j => j.current_stage_name === 'Ready to Dispatch' && j.status !== 'Hold' && isReviseQcJob(j)).length}
                    </span>
                  </div>
                </button>
              </div>
            </div>

            {/* 6. Dispatched (placed next to Ready to Dispatch): subdivided into Ahead, On Time, and Delay */}
            <div
              className={`bg-card border rounded-lg px-2.5 py-1.5 flex flex-col justify-between transition-all duration-200 shadow-xs hover:shadow-sm col-span-1 sm:col-span-2 lg:col-span-2 xl:col-span-2 min-h-[62px] ${(cardFilter === 'completed' || cardFilter.startsWith('completed_')) ? 'border-emerald-500/60 ring-2 ring-emerald-500/20' : 'border-border/80 hover:border-emerald-500/30'}`}
            >
              <div className="flex items-center justify-between pb-1 border-b border-border/50">
                <div
                  onClick={() => navigate('/bod/dispatched')}
                  className="flex items-center gap-1 cursor-pointer select-none group/title"
                  title="Show all Completed jobs"
                >
                  <div className="p-0.5 bg-emerald-500/10 text-emerald-600 rounded group-hover/title:bg-emerald-500/20 transition-colors">
                    <CheckCircle2 size={11} />
                  </div>
                  <span className="text-[9px] font-bold text-emerald-600 uppercase tracking-wider group-hover/title:underline">Dispatched</span>
                </div>
                <div className="flex items-center gap-1">
                  <span className="px-1.5 py-0.5 rounded text-[8px] font-bold bg-emerald-500/10 text-emerald-700 whitespace-nowrap">
                    {baseJobs.filter(j => isJobCompleted(j)).reduce((sum, j) => sum + (Number(j.pdf_page_count) || 0), 0).toLocaleString()} pp
                  </span>
                  <button
                    type="button"
                    onClick={() => navigate('/bod/dispatched')}
                    className={`px-1.5 py-0.5 rounded text-[8px] font-bold transition-colors ${(cardFilter === 'completed' || cardFilter === 'completed_all') ? 'bg-emerald-600 text-white' : 'bg-emerald-500/10 text-emerald-600 hover:bg-emerald-500/20'}`}
                    title="Show all Completed jobs"
                  >
                    Total {completedJobs}
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-0.5 pt-1">
                <button
                  type="button"
                  onClick={() => navigate('/bod/dispatched?timing=ahead')}
                  className={`px-1.5 py-1 rounded text-left transition-all border ${cardFilter === 'completed_ahead' ? 'bg-emerald-500/10 border-emerald-500/40 ring-1 ring-emerald-500/30' : 'bg-background/60 border-border/60 hover:border-emerald-500/30 hover:bg-accent/40'}`}
                  title="Completed ahead of schedule"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[8px] font-bold uppercase tracking-wider text-emerald-600 flex items-center gap-1 truncate">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0"></span>
                      Ahead
                    </span>
                    <span className="text-xs font-bold text-text">{completedAhead}</span>
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => navigate('/bod/dispatched?timing=ontime')}
                  className={`px-1.5 py-1 rounded text-left transition-all border ${cardFilter === 'completed_ontime' ? 'bg-blue-500/10 border-blue-500/40 ring-1 ring-blue-500/30' : 'bg-background/60 border-border/60 hover:border-blue-500/30 hover:bg-accent/40'}`}
                  title="Completed on time"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[8px] font-bold uppercase tracking-wider text-blue-600 flex items-center gap-1 truncate">
                      <span className="w-1.5 h-1.5 rounded-full bg-blue-500 shrink-0"></span>
                      On Time
                    </span>
                    <span className="text-xs font-bold text-text">{completedOnTime}</span>
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => navigate('/bod/dispatched?timing=delay')}
                  className={`px-1.5 py-1 rounded text-left transition-all border ${cardFilter === 'completed_delay' ? 'bg-rose-500/10 border-rose-500/40 ring-1 ring-rose-500/30' : 'bg-background/60 border-border/60 hover:border-rose-500/30 hover:bg-accent/40'}`}
                  title="Completed with delay"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[8px] font-bold uppercase tracking-wider text-rose-600 flex items-center gap-1 truncate">
                      <span className="w-1.5 h-1.5 rounded-full bg-rose-500 shrink-0"></span>
                      Delay
                    </span>
                    <span className="text-xs font-bold text-text">{completedDelay}</span>
                  </div>
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Row 3: Special Status & Priority (Hold, Support, Revise) */}
        <div>
          <div className="flex items-center justify-between mb-1 px-0.5">
            <span className="text-[10px] font-bold tracking-wider uppercase text-muted flex items-center gap-1.5">
              <AlertCircle size={12} className="text-amber-500" />
              Special Attention & Status
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
            {/* 1. Hold */}
            <div
              onClick={() => setCardFilter(cardFilter === 'hold' ? 'all' : 'hold')}
              className={`bg-card border rounded-lg px-3 py-2 flex items-center justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[58px] ${cardFilter === 'hold' ? 'border-sky-400 ring-2 ring-sky-300/40' : 'border-border/80 hover:border-sky-300'}`}
              title="Click to view all active jobs on Hold (Customer Query)"
            >
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-[#E0F2FE] text-sky-800 rounded-lg">
                  <PauseCircle size={16} className="text-sky-600" />
                </div>
                <div>
                  <span className="text-[10px] font-bold text-sky-800 uppercase tracking-wider block">Hold</span>
                  <span className="text-[9px] text-muted">Customer Query / Clarification</span>
                </div>
              </div>
              <div className="text-right">
                <span className="text-xl font-bold text-sky-900 leading-none">{holdJobsCount}</span>
                <span className="text-[9px] text-sky-700/80 block mt-0.5">Customer</span>
              </div>
            </div>

            {/* 3. Support (Powder Blue #BFDBFE theme) */}
            <div
              onClick={() => setCardFilter(cardFilter === 'support' ? 'all' : 'support')}
              className={`bg-card border rounded-lg px-3 py-2 flex items-center justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[58px] ${cardFilter === 'support' ? 'border-blue-400 ring-2 ring-blue-300/50 bg-[#BFDBFE]' : 'border-border/80 hover:border-blue-300'}`}
              title="Click to view all active jobs on Support (Internal Help)"
            >
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-[#BFDBFE] text-blue-800 rounded-lg">
                  <HelpCircle size={16} className="text-blue-600" />
                </div>
                <div>
                  <span className="text-[10px] font-bold text-blue-900 uppercase tracking-wider block">Support</span>
                  <span className="text-[9px] text-muted">Internal Technical Help</span>
                </div>
              </div>
              <div className="text-right">
                <span className="text-xl font-bold text-blue-950 leading-none">{supportJobsCount}</span>
                <span className="text-[9px] text-blue-700/80 block mt-0.5">Internal</span>
              </div>
            </div>

            {/* 4. Reopen (Pastel Apricot #FCE4D6 theme - correction cycles R1, R2) */}
            <div
              onClick={() => setCardFilter(cardFilter === 'reopen' ? 'all' : 'reopen')}
              className={`bg-card border rounded-lg px-3 py-2 flex items-center justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[58px] ${cardFilter === 'reopen' ? 'border-[#F8B88B] ring-2 ring-[#FCE4D6]/60 bg-[#FCE4D6]' : 'border-border/80 hover:border-[#F8B88B]'}`}
              title="Click to view all reopened jobs undergoing correction"
            >
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-[#FCE4D6] text-[#C2410C] rounded-lg">
                  <RotateCcw size={16} className="text-[#EA580C]" />
                </div>
                <div>
                  <span className="text-[10px] font-bold text-[#9A3412] uppercase tracking-wider block">Revise</span>
                  <span className="text-[9px] text-muted">Revise Cycle</span>
                </div>
              </div>
              <div className="text-right">
                <span className="text-xl font-bold text-[#7C2D12] leading-none">{reopenJobsCount}</span>
                <span className="text-[9px] text-[#C2410C]/80 block mt-0.5">Active</span>
              </div>
            </div>

            {/* 5. Suspended */}
            <div
              onClick={() => navigate('/bod/suspended')}
              className={`bg-card border rounded-lg px-3 py-2 flex items-center justify-between cursor-pointer transition-all duration-200 shadow-xs hover:shadow-sm min-h-[58px] ${cardFilter === 'suspended' ? 'border-slate-500/60 ring-2 ring-slate-500/20 bg-slate-500/5' : 'border-border/80 hover:border-slate-500/40'}`}
              title="Click to view all suspended jobs"
            >
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-slate-500/10 text-slate-600 rounded-lg">
                  <XCircle size={16} />
                </div>
                <div>
                  <span className="text-[10px] font-bold text-slate-600 uppercase tracking-wider block">Suspended</span>
                  <span className="text-[9px] text-muted">Withdrawn</span>
                </div>
              </div>
              <div className="text-right">
                <span className="text-xl font-bold text-slate-600 leading-none">{suspendedJobsCount}</span>
                <span className="text-[9px] font-bold text-slate-500 block mt-0.5">
                  {baseJobs.filter(j => j.status === 'Suspended').reduce((sum, j) => sum + (Number(j.pdf_page_count) || 0), 0).toLocaleString()} pp
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Bulk dispatch toolbar */}
      {selectedJobIds.length > 0 && (
        <div className="bg-emerald-500/10 border border-emerald-500/30 rounded-lg px-4 py-2.5 flex items-center justify-between shadow-xs animate-fadeIn">
          <div className="flex items-center gap-2.5">
            <div className="p-1.5 bg-emerald-500/20 text-emerald-600 rounded-md">
              <Send size={15} />
            </div>
            <div>
              <span className="text-xs font-bold text-emerald-700">
                {selectedJobIds.length} job{selectedJobIds.length > 1 ? 's' : ''} selected for dispatch
              </span>
              <span className="hidden sm:inline text-[11px] text-muted ml-2">
                (Click Dispatch to package deliverables and upload to FTP server)
              </span>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              onClick={handleBulkDispatch}
              disabled={isBulkDispatching || isBulkManualDispatching}
              className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs h-7 px-3 flex items-center gap-1.5"
              leftIcon={isBulkDispatching ? <Loader2 size={13} className="animate-spin" /> : <Send size={13} />}
            >
              {isBulkDispatching ? 'Dispatching to FTP...' : `Dispatch to FTP Selected (${selectedJobIds.length})`}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={handleBulkManualDispatch}
              disabled={isBulkDispatching || isBulkManualDispatching}
              className="text-xs h-7 px-3 flex items-center gap-1.5"
              leftIcon={isBulkManualDispatching ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
            >
              {isBulkManualDispatching ? 'Downloading...' : `Dispatch (${selectedJobIds.length})`}
            </Button>
            <button
              onClick={() => setSelectedJobIds([])}
              disabled={isBulkDispatching || isBulkManualDispatching}
              className="text-xs text-muted hover:text-text px-2 py-1 transition-colors font-medium"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {/* Grid listing of all active jobs */}
      {
        jobs.length === 0 && csvPendingItems.length === 0 ? (
          <div className="text-center py-16 text-muted border border-dashed border-border rounded-xl bg-card/10">
            <p className="text-xs font-medium">No jobs added yet</p>
            <button
              onClick={() => setShowAddJobModal(true)}
              className="mt-2 text-xs text-primary hover:underline font-bold"
            >
              Create first job
            </button>
          </div>
        ) : viewMode === 'list' ? (
          <div className="bg-card border border-border rounded-xl overflow-hidden shadow-sm">
            {/* Scrolls inside the card so the header stays visible */}
            <div ref={tableScrollRef} className="overflow-auto max-h-[calc(100vh-240px)] min-h-[240px]">
              <table className="w-full text-left text-xs text-text table-fixed">
                <thead className="sticky top-0 z-10 bg-card [&_th]:bg-accent/50 border-b border-border text-[11px] font-bold text-muted uppercase tracking-wider shadow-[0_1px_0_0_var(--border)]">
                  <tr className="select-none">
                    <th className="px-1 py-2 text-center w-[2.5%] overflow-hidden">
                      <input
                        type="checkbox"
                        checked={allDispatchableSelected}
                        onChange={toggleSelectAllDispatchable}
                        disabled={dispatchableJobs.length === 0}
                        title={dispatchableJobs.length === 0 ? "No dispatchable jobs in view" : "Select all Ready to Dispatch jobs"}
                        className="w-3.5 h-3.5 rounded border-border text-emerald-600 focus:ring-emerald-500 cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed"
                      />
                    </th>
                    <th onClick={() => handleSort('name')} className="px-2 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[9.5%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">ISBN</span>
                        {renderSortIcon('name')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('eisbn')} className="px-2 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[9.5%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">eISBN</span>
                        {renderSortIcon('eisbn')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('revision')} className="px-1 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[5.5%] text-center overflow-hidden">
                      <div className="flex items-center justify-center gap-0.5">
                        <RotateCcw size={11} className="text-rose-500" />
                        <span className="truncate font-bold">Revision</span>
                        {renderSortIcon('revision')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('fastrack')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[6.5%] text-center overflow-hidden">
                      <div className="flex items-center justify-center gap-0.5">
                        <Zap size={11} className="text-amber-500 fill-amber-500" />
                        <span className="truncate font-bold">Fastrack</span>
                        {renderSortIcon('fastrack')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('pages')} className="px-1 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[4.5%] text-center overflow-hidden">
                      <div className="flex items-center justify-center gap-0.5">
                        <span className="truncate">Pages</span>
                        {renderSortIcon('pages')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('type')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[6%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">Type</span>
                        {renderSortIcon('type')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('language')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[6%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">Language</span>
                        {renderSortIcon('language')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('created')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[7.5%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">Received On</span>
                        {renderSortIcon('created')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('dueDate')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[7%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">Due Date</span>
                        {renderSortIcon('dueDate')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('dispatchedDate')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[7.5%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">Dispatched Date</span>
                        {renderSortIcon('dispatchedDate')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('assignee')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[9%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">Assignee</span>
                        {renderSortIcon('assignee')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('progress')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[7.5%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">Progress</span>
                        {renderSortIcon('progress')}
                      </div>
                    </th>
                    <th onClick={() => handleSort('status')} className="px-1.5 py-2 cursor-pointer hover:bg-accent/80 transition-colors group w-[8%] overflow-hidden">
                      <div className="flex items-center gap-1">
                        <span className="truncate">Status</span>
                        {renderSortIcon('status')}
                      </div>
                    </th>
                    <th className="px-1 py-2 text-center w-[3.5%]"></th>
                  </tr>

                  <tr className="border-b border-border bg-accent/20 font-normal normal-case tracking-normal">
                    {/* Select All placeholder */}
                    <th className="px-1 py-1 font-normal text-center overflow-hidden"></th>

                    {/* ISBN */}
                    <th className="px-1.5 py-1 font-normal overflow-hidden">
                      <div className="relative">
                        <input
                          type="text"
                          value={colFilters.name}
                          onChange={(e) => setColFilters(prev => ({ ...prev, name: e.target.value }))}
                          placeholder="Filter ISBN..."
                          className="w-full h-[26px] bg-background/90 hover:bg-background border border-border/80 hover:border-primary/50 focus:border-primary rounded-md px-2 text-[11px] font-medium text-text placeholder:text-muted/50 focus:outline-none focus:ring-1 focus:ring-primary/20 transition-all font-sans shadow-xs"
                        />
                        {colFilters.name && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, name: '' }))}
                            className="absolute right-1.5 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                            title="Clear"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* eISBN */}
                    <th className="px-1.5 py-1 font-normal overflow-hidden">
                      <div className="relative">
                        <input
                          type="text"
                          value={colFilters.eisbn}
                          onChange={(e) => setColFilters(prev => ({ ...prev, eisbn: e.target.value }))}
                          placeholder="Filter eISBN..."
                          className="w-full h-[26px] bg-background/90 hover:bg-background border border-border/80 hover:border-primary/50 focus:border-primary rounded-md px-2 text-[11px] font-medium text-text placeholder:text-muted/50 focus:outline-none focus:ring-1 focus:ring-primary/20 transition-all font-sans shadow-xs"
                        />
                        {colFilters.eisbn && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, eisbn: '' }))}
                            className="absolute right-1.5 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                            title="Clear"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Revision filter */}
                    <th className="px-1 py-1 font-normal overflow-visible">
                      <Dropdown
                        options={[
                          { value: 'all', label: 'All' },
                          { value: 'reopened', label: 'Reopened' },
                          { value: 'original', label: 'Original' },
                        ]}
                        value={colFilters.revision}
                        onChange={(val) => setColFilters(prev => ({ ...prev, revision: val }))}
                        className="h-[26px] py-0 px-1 text-[11px] font-medium bg-background/90 hover:bg-background border-border/80 rounded-md shadow-xs truncate text-center"
                      />
                    </th>

                    {/* Fastrack filter */}
                    <th className="px-1 py-1 font-normal overflow-visible">
                      <Dropdown
                        options={[
                          { value: 'all', label: 'All' },
                          { value: 'fastrack', label: '⚡ Fastrack' },
                          { value: 'normal', label: 'Normal' },
                        ]}
                        value={colFilters.fastrack}
                        onChange={(val) => setColFilters(prev => ({ ...prev, fastrack: val }))}
                        className="h-[26px] py-0 px-1 text-[11px] font-medium bg-background/90 hover:bg-background border-border/80 rounded-md shadow-xs truncate"
                      />
                    </th>

                    {/* Pages */}
                    <th className="px-1 py-1 font-normal overflow-hidden">
                      <div className="relative">
                        <input
                          type="text"
                          value={colFilters.pages}
                          onChange={(e) => setColFilters(prev => ({ ...prev, pages: e.target.value }))}
                          placeholder="Pages"
                          className="w-full h-[26px] bg-background/90 hover:bg-background border border-border/80 hover:border-primary/50 focus:border-primary rounded-md px-1 text-[11px] text-center font-medium text-text placeholder:text-muted/50 focus:outline-none focus:ring-1 focus:ring-primary/20 transition-all font-sans shadow-xs"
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
                    <th className="px-1.5 py-1 font-normal overflow-visible">
                      <Dropdown
                        options={[
                          { value: 'all', label: 'All Types' },
                          ...uniqueTypes.map(t => ({ value: t, label: t }))
                        ]}
                        value={colFilters.type}
                        onChange={(val) => setColFilters(prev => ({ ...prev, type: val }))}
                        className="h-[26px] py-0 px-2 text-[11px] font-medium bg-background/90 hover:bg-background border-border/80 rounded-md shadow-xs truncate"
                      />
                    </th>

                    {/* Language */}
                    <th className="px-1.5 py-1 font-normal overflow-visible">
                      <Dropdown
                        options={[
                          { value: 'all', label: 'All Langs' },
                          ...uniqueLanguages.map(l => ({ value: l, label: l }))
                        ]}
                        value={colFilters.language}
                        onChange={(val) => setColFilters(prev => ({ ...prev, language: val }))}
                        className="h-[26px] py-0 px-2 text-[11px] font-medium bg-background/90 hover:bg-background border-border/80 rounded-md shadow-xs truncate"
                      />
                    </th>

                    {/* Created */}
                    <th className="px-1 py-1 font-normal overflow-hidden">
                      <div className="relative">
                        <input
                          type="date"
                          value={colFilters.created}
                          onChange={(e) => setColFilters(prev => ({ ...prev, created: e.target.value }))}
                          className="w-full h-[26px] bg-background/90 hover:bg-background border border-border/80 hover:border-primary/50 focus:border-primary rounded-md px-1.5 text-[10px] font-medium text-text focus:outline-none focus:ring-1 focus:ring-primary/20 transition-all font-sans shadow-xs"
                        />
                        {colFilters.created && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, created: '' }))}
                            className="absolute right-4 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                            title="Clear date"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Due Date */}
                    <th className="px-1 py-1 font-normal overflow-hidden">
                      <div className="relative">
                        <input
                          type="date"
                          value={colFilters.dueDate}
                          onChange={(e) => setColFilters(prev => ({ ...prev, dueDate: e.target.value }))}
                          className="w-full h-[26px] bg-background/90 hover:bg-background border border-border/80 hover:border-primary/50 focus:border-primary rounded-md px-1.5 text-[10px] font-medium text-text focus:outline-none focus:ring-1 focus:ring-primary/20 transition-all font-sans shadow-xs"
                        />
                        {colFilters.dueDate && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, dueDate: '' }))}
                            className="absolute right-4 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                            title="Clear date"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Dispatched Date */}
                    <th className="px-1 py-1 font-normal overflow-hidden">
                      <div className="relative">
                        <input
                          type="date"
                          value={colFilters.dispatchedDate}
                          onChange={(e) => setColFilters(prev => ({ ...prev, dispatchedDate: e.target.value }))}
                          className="w-full h-[26px] bg-background/90 hover:bg-background border border-border/80 hover:border-primary/50 focus:border-primary rounded-md px-1.5 text-[10px] font-medium text-text focus:outline-none focus:ring-1 focus:ring-primary/20 transition-all font-sans shadow-xs"
                        />
                        {colFilters.dispatchedDate && (
                          <button
                            onClick={() => setColFilters(prev => ({ ...prev, dispatchedDate: '' }))}
                            className="absolute right-4 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                            title="Clear date"
                          >
                            <X size={10} />
                          </button>
                        )}
                      </div>
                    </th>

                    {/* Assignee */}
                    <th className="px-1.5 py-1 font-normal overflow-visible">
                      <Dropdown
                        searchable
                        searchPlaceholder="Filter assignees..."
                        options={[
                          { value: 'all', label: 'All Assignees' },
                          { value: 'unassigned', label: 'Unassigned' },
                          ...assigneeOptions.map(a => ({ value: a, label: getUserDisplayName(a) }))
                        ]}
                        value={colFilters.assignee}
                        onChange={(val) => setColFilters(prev => ({ ...prev, assignee: val }))}
                        className="h-[26px] py-0 px-2 text-[11px] font-medium bg-background/90 hover:bg-background border-border/80 rounded-md shadow-xs truncate"
                      />
                    </th>

                    {/* Progress (Stage) */}
                    <th className="px-1.5 py-1 font-normal overflow-visible">
                      <Dropdown
                        options={[
                          { value: 'all', label: 'All Stages' },
                          { value: 'Add job', label: 'Add job' },
                          { value: 'Job Analysis', label: 'Job Analysis' },
                          { value: 'Production', label: 'Production' },
                          { value: 'QC', label: 'QC' },
                          { value: 'Ready to Dispatch', label: 'Ready to Dispatch' },
                          { value: 'Completed', label: 'Completed' },
                        ]}
                        value={colFilters.stage}
                        onChange={(val) => setColFilters(prev => ({ ...prev, stage: val }))}
                        className="h-[26px] py-0 px-2 text-[11px] font-medium bg-background/90 hover:bg-background border-border/80 rounded-md shadow-xs truncate"
                      />
                    </th>

                    {/* Status */}
                    <th className="px-1.5 py-1 font-normal overflow-visible">
                      <Dropdown
                        options={[
                          { value: 'all', label: 'All Status' },
                          { value: 'hold', label: 'Hold' },
                          { value: 'support', label: 'Support' },
                          { value: 'yts', label: 'YTS' },
                          { value: 'in_progress', label: 'In-Progress' },
                          { value: 'in_progress_inform', label: 'In-Progress (In-Form)' },
                          { value: 'in_progress_inform_qc', label: 'In-Progress (In-Form QC)' },
                          { value: 'in_progress_accessibility', label: 'In-Progress (Accessibility)' },
                          { value: 'suspended', label: 'Suspended' },
                          { value: 'ready_to_dispatch', label: 'Ready to Dispatch' },
                          { value: 'overdue', label: 'Overdue' },
                          { value: 'completed', label: 'Dispatched (All)' },
                          { value: 'completed_ahead', label: 'Dispatched (Ahead)' },
                          { value: 'completed_ontime', label: 'Dispatched (On-time)' },
                          { value: 'completed_delay', label: 'Dispatched (Delay)' },
                        ]}
                        value={colFilters.status}
                        onChange={(val) => setColFilters(prev => ({ ...prev, status: val }))}
                        className="h-[26px] py-0 px-2 text-[11px] font-medium bg-background/90 hover:bg-background border-border/80 rounded-md shadow-xs truncate"
                      />
                    </th>

                    {/* Clear action */}
                    <th className="px-1 py-1 font-normal text-center overflow-hidden">
                      {hasColFilters ? (
                        <button
                          onClick={clearColFilters}
                          className="p-1 text-rose-500 hover:text-rose-600 hover:bg-rose-500/10 rounded transition-colors inline-flex items-center justify-center"
                          title="Clear all column filters"
                        >
                          <X size={13} />
                        </button>
                      ) : null}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {filteredJobs.length === 0 && csvTableRows.length === 0 ? (
                    <tr>
                      <td colSpan={15} className="text-center py-16 text-muted">
                        <p className="text-xs font-medium">No jobs match the current filters</p>
                        <button
                          onClick={clearFilters}
                          className="mt-2 text-xs text-primary hover:underline font-bold inline-block"
                        >
                          Clear filters
                        </button>
                      </td>
                    </tr>
                  ) : (
                    visibleJobRows.map((job) => {
                      const percent = getStagePercent(job)
                      const currentAssignee = job.current_assignee || null

                      const assigneeOptions = [
                        { value: '', label: '— Unassigned —' },
                        ...assigneesForStage(job.current_stage_name),
                      ]
                      if (currentAssignee && !assigneeOptions.some(o => o.value === currentAssignee)) {
                        assigneeOptions.push({ value: currentAssignee, label: getUserDisplayName(currentAssignee) })
                      }

                      const completed = isJobCompleted(job)

                      return (
                        <tr
                          key={job.id}
                          onClick={() => handleJobClick(job)}
                          className="hover:bg-accent/30 cursor-pointer transition-colors"
                        >
                          <td className="px-1 py-2 text-center overflow-hidden" onClick={(e) => e.stopPropagation()}>
                            {job.current_stage_name === 'Ready to Dispatch' && !isJobCompleted(job) ? (
                              <input
                                type="checkbox"
                                checked={selectedJobIds.includes(job.id)}
                                onChange={() => toggleSelectJob(job.id)}
                                className="w-3.5 h-3.5 rounded border-border text-emerald-600 focus:ring-emerald-500 cursor-pointer"
                                title="Select for bulk dispatch"
                              />
                            ) : (
                              <input
                                type="checkbox"
                                disabled
                                className="w-3.5 h-3.5 rounded border-border opacity-20 cursor-not-allowed"
                                title="Only jobs in Ready to Dispatch stage can be dispatched"
                              />
                            )}
                          </td>
                          <td className="px-2 py-2 overflow-hidden">
                            {(() => {
                              const isbnValue = resolveBodJobIsbn(job) || job.pdf_filename || '—'
                              return (
                                <h3
                                  className="font-semibold font-mono text-xs truncate m-0 text-text"
                                  title={job.pdf_filename ? `ISBN: ${isbnValue} • PDF: ${job.pdf_filename}` : isbnValue}
                                >
                                  {isbnValue}
                                </h3>
                              )
                            })()}
                          </td>
                          <td className="px-2 py-2 overflow-hidden">
                            {job.eisbn ? (
                              <span
                                className="font-medium font-mono text-xs truncate block text-text"
                                title={job.eisbn}
                              >
                                {job.eisbn}
                              </span>
                            ) : (
                              <span className="text-[10px] text-muted/60">—</span>
                            )}
                          </td>
                          <td className="px-1 py-2 text-center overflow-hidden">
                            {(job.revision) ? (
                              <span
                                className="inline-block font-mono font-bold px-2 py-0.5 rounded text-xs bg-[#FCE4D6] border border-[#F8B88B] text-[#9A3412] tracking-wider shadow-2xs"
                                title={`Revision: ${job.revision}`}
                              >
                                {job.revision}
                              </span>
                            ) : (
                              <span className="text-[10px] text-muted/60">—</span>
                            )}
                          </td>
                          <td className="px-1.5 py-2 text-center overflow-hidden" onClick={(e) => e.stopPropagation()}>
                            <div className="flex flex-col items-center gap-0.5">
                              <button
                                type="button"
                                onClick={(e) => {
                                  if (completed) return
                                  handleFastrackClick(e, job)
                                }}
                                disabled={completed || !bodPerms.can_fastrack || togglingFastrackId === job.id}
                                className={`inline-flex items-center gap-1.5 px-2 py-1 rounded text-xs font-bold border transition-all select-none shadow-2xs ${completed
                                  ? job.is_fastrack
                                    ? 'bg-amber-500/10 border-amber-500/30 text-amber-600/60 opacity-60 cursor-not-allowed'
                                    : 'bg-background/40 border-border/40 text-muted/50 opacity-50 cursor-not-allowed'
                                  : job.is_fastrack
                                    ? 'bg-amber-500/15 border-amber-500/50 text-amber-600 hover:bg-amber-500/25 ring-1 ring-amber-500/30 cursor-pointer'
                                    : 'bg-background/80 border-border/70 text-muted hover:text-text hover:border-border hover:bg-muted/30 cursor-pointer'
                                  }`}
                                title={
                                  completed
                                    ? "Job completed — Fastrack status is locked"
                                    : job.is_fastrack
                                      ? "Fastrack Enabled — Click to disable"
                                      : "Normal — Click to enable Fastrack and set target date"
                                }
                              >
                                {togglingFastrackId === job.id ? (
                                  <Loader2 size={12} className="animate-spin text-amber-500" />
                                ) : (
                                  <Zap size={12} className={job.is_fastrack ? "text-amber-500 fill-amber-500" : "text-muted/60"} />
                                )}
                                <span>{job.is_fastrack ? "Fastrack" : "Normal"}</span>
                              </button>
                            </div>
                          </td>
                          <td className="px-1 py-2 text-center text-xs text-muted font-mono overflow-hidden">
                            {job.pdf_page_count || '-'}
                          </td>
                          <td className="px-1.5 py-2 text-xs text-muted font-medium truncate overflow-hidden" title={job.pdf_type || ''}>
                            {job.pdf_type ? job.pdf_type : '-'}
                          </td>
                          <td className="px-1.5 py-2 text-xs text-muted font-medium truncate overflow-hidden" title={job.pdf_language || ''}>
                            {job.pdf_language ? job.pdf_language : '-'}
                          </td>
                          <td className="px-1.5 py-2 text-[11px] text-muted font-medium overflow-hidden">
                            <p className="text-[11px] font-medium text-text m-0 truncate">{formatDate(job.created_at)}</p>
                            <p className="text-[9px] text-muted m-0 truncate">
                              {parseUtcDate(job.created_at)?.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', hour12: true })}
                            </p>
                          </td>
                          <td
                            className={`px-1.5 py-2 text-[11px] font-medium overflow-hidden ${isManager ? 'text-primary hover:underline cursor-pointer' : 'text-muted'}`}
                            onClick={(e) => {
                              if (isManager) {
                                e.stopPropagation()
                                setShowEditDueDateModal(job)
                                setNewDueDate(job.due_date ? formatLocalYmd(job.due_date) : '')
                                setDueDateReason('')
                              }
                            }}
                          >
                            {job.due_date ? (
                              <div>
                                <p className={`text-[11px] font-medium m-0 truncate flex items-center gap-1 ${getJobStatusInfo(job).isOverdue ? 'text-red-600 font-semibold' : getJobStatusInfo(job).isTomorrow ? 'text-orange-600 font-semibold' : ''}`}>
                                  {getJobStatusInfo(job).isOverdue && <Clock size={10} className="shrink-0" />}
                                  {getJobStatusInfo(job).isTomorrow && <Clock size={10} className="shrink-0" />}
                                  <span className="truncate">{formatDate(job.due_date)}</span>
                                </p>
                                {job.is_fastrack && job.fastrack_requested_date && (
                                  <p
                                    className="text-[9px] font-semibold text-amber-600 m-0 truncate flex items-center gap-0.5 mt-0.5"
                                    title={`Fastrack target: ${formatDate(job.fastrack_requested_date)}`}
                                  >
                                    <Clock size={8} className="shrink-0 text-amber-500" />
                                    <span>Fastrack: {formatDate(job.fastrack_requested_date)}</span>
                                  </p>
                                )}
                              </div>
                            ) : (
                              <div>
                                {isManager ? <span className="text-primary text-[11px]">Set Date</span> : '-'}
                                {job.is_fastrack && job.fastrack_requested_date && (
                                  <p
                                    className="text-[9px] font-semibold text-amber-600 m-0 truncate flex items-center gap-0.5 mt-0.5"
                                    title={`Fastrack target: ${formatDate(job.fastrack_requested_date)}`}
                                  >
                                    <Clock size={8} className="shrink-0 text-amber-500" />
                                    <span>Fastrack: {formatDate(job.fastrack_requested_date)}</span>
                                  </p>
                                )}
                              </div>
                            )}
                          </td>
                          <td className="px-1.5 py-2 text-[11px] text-muted font-medium overflow-hidden">
                            {(() => {
                              const dispDate = job.dispatched_at || getCompletedDate(job)
                              if (!dispDate) return <span className="text-muted/60">-</span>
                              return (
                                <div>
                                  <p className="text-[11px] font-medium text-emerald-600 m-0 truncate">
                                    {formatDate(dispDate)}
                                  </p>
                                  <p className="text-[9px] text-muted m-0 truncate">
                                    {parseUtcDate(dispDate)?.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', hour12: true })}
                                  </p>
                                </div>
                              )
                            })()}
                          </td>
                          <td className="px-1 py-2 overflow-visible" onClick={(e) => e.stopPropagation()}>
                            <div className="flex items-center gap-1 text-muted min-w-0">
                              <User size={11} className="text-muted/70 shrink-0" />
                              <div className="min-w-0 flex-1 truncate">
                                <Dropdown
                                  variant="inline"
                                  searchable
                                  searchPlaceholder="Search assignees..."
                                  value={currentAssignee || ''}
                                  onChange={(val) => assignUser(job.id, val)}
                                  className="bg-transparent border-0 text-primary font-medium p-0 hover:text-primary-hover w-full shadow-none h-auto min-h-0 focus:border-transparent focus:ring-0 text-[10.5px] truncate"
                                  options={assigneeOptions}
                                />
                              </div>
                            </div>
                          </td>
                          <td className="px-1 py-2 overflow-hidden">
                            <div className="flex items-center justify-between text-[8.5px] text-muted font-bold mb-0.5">
                              <span className="truncate">{job.current_stage_name}</span>
                              <span className="shrink-0 ml-0.5">{percent}%</span>
                            </div>
                            <div className="h-1 w-full bg-border rounded-full overflow-hidden">
                              <div
                                className="h-full bg-primary transition-all duration-500 rounded-full"
                                style={{ width: `${percent}%` }}
                              />
                            </div>
                          </td>
                          <td className="px-1.5 py-2 overflow-hidden">
                            <span className={`capitalize font-bold px-1.5 py-0.5 rounded text-[9px] border truncate inline-block max-w-full ${getStatusBadgeClass(job)}`}>
                              {getStatusText(job)}
                            </span>
                          </td>
                          <td className="px-1 py-2 text-center overflow-hidden" onClick={(e) => e.stopPropagation()}>
                            <div className="flex items-center justify-center gap-1">
                              {job.current_stage_name === 'Ready to Dispatch' && !isJobCompleted(job) && (
                                <>
                                  <button
                                    onClick={(e) => handleDownloadDispatchPackage(e, job.id, job.project_name || job.pdf_filename)}
                                    className="p-1 text-muted hover:text-emerald-600 hover:bg-emerald-50 rounded transition-colors"
                                    title="Download Deliverables Package (.zip)"
                                  >
                                    <Download size={15} />
                                  </button>
                                </>
                              )}
                              <button
                                onClick={(e) => {
                                  e.stopPropagation()
                                  setHistoryJob(job)
                                  setHistoryActiveTab('stage')
                                }}
                                className="p-1 text-muted hover:text-primary hover:bg-primary/10 rounded transition-colors"
                                title="View History (Stages, Assignments, Updates, Files)"
                              >
                                <History size={15} />
                              </button>
                              {canDeleteBodJob && (
                                <button
                                  onClick={(e) => { e.stopPropagation(); setShowDeleteModal(job.id); }}
                                  className="p-1 text-muted hover:text-red-500 hover:bg-red-50 rounded transition-colors"
                                  title="Delete Job"
                                >
                                  <Trash2 size={15} />
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      )
                    }))}
                  {visibleCsvRows.map((item) => {
                    const expanded = csvExpandedId === item.id
                    return (
                      <Fragment key={`csv-${item.id}`}>
                        <tr className="bg-blue-500/[0.03] text-muted">
                          <td className="px-1 py-2 text-center">
                            <input type="checkbox" disabled className="w-3.5 h-3.5 rounded border-border opacity-20 cursor-not-allowed" />
                          </td>
                          <td className="px-2 py-2 overflow-hidden">
                            <h3 className="font-semibold font-mono text-xs truncate m-0 text-text">{item.isbn || '-'}</h3>
                          </td>
                          <td className="px-2 py-2 overflow-hidden">
                            <span className="font-mono text-xs truncate block">{item.eisbn || '-'}</span>
                          </td>
                          {/* REVISION, FASTRACK, PAGES, TYPE */}
                          <td className="px-2 py-2 text-xs">-</td>
                          <td className="px-2 py-2 text-xs">-</td>
                          <td className="px-2 py-2 text-xs">-</td>
                          <td className="px-2 py-2 text-xs">-</td>
                          {/* LANGUAGE */}
                          <td className="px-2 py-2 text-xs truncate">{item.language || '-'}</td>
                          {/* RECEIVED, DUE DATE, DISPATCHED, ASSIGNEE */}
                          <td className="px-2 py-2 text-xs">-</td>
                          <td className="px-2 py-2 text-xs">-</td>
                          <td className="px-2 py-2 text-xs">-</td>
                          <td className="px-2 py-2 text-xs">-</td>
                          {/* PROGRESS: same as job rows (Add job stage = 10%) */}
                          <td className="px-1 py-2 overflow-hidden">
                            <div className="flex items-center justify-between text-[8.5px] text-muted font-bold mb-0.5">
                              <span className="truncate">Add job</span>
                              <span className="shrink-0 ml-0.5">10%</span>
                            </div>
                            <div className="h-1 w-full bg-border rounded-full overflow-hidden">
                              <div className="h-full bg-primary transition-all duration-500 rounded-full" style={{ width: '10%' }} />
                            </div>
                          </td>
                          {/* STATUS: same badge style as "Awaiting CSV" on PDF jobs */}
                          <td className="px-1.5 py-2 overflow-hidden">
                            <span className="capitalize font-bold px-1.5 py-0.5 rounded text-[9px] border truncate inline-block max-w-full bg-blue-500/10 border-blue-500/30 text-blue-600">
                              Awaiting PDF
                            </span>
                          </td>
                          {/* ACTIONS: history + delete (same icons as job rows) */}
                          <td className="px-1 py-2 text-center overflow-hidden" onClick={(e) => e.stopPropagation()}>
                            <div className="flex items-center justify-center gap-1">
                              <button
                                type="button"
                                onClick={() => setCsvExpandedId(expanded ? null : item.id)}
                                className={`p-1 rounded transition-colors ${expanded ? 'text-blue-600 bg-blue-500/10' : 'text-muted hover:text-text hover:bg-accent/30'}`}
                                title="CSV row details"
                              >
                                <History size={15} />
                              </button>
                              {canDeleteBodJob && (
                                <button
                                  type="button"
                                  onClick={() => handleDeleteCsvPending(item.id)}
                                  className="p-1 text-muted hover:text-red-500 hover:bg-red-50 rounded transition-colors"
                                  title="Delete CSV row"
                                >
                                  <Trash2 size={15} />
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                        {expanded && (
                          <tr className="bg-blue-500/[0.03]">
                            <td colSpan={15} className="px-4 py-2 text-[11px] text-muted">
                              <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-6 gap-y-1">
                                <div><span className="font-semibold text-text">Title:</span> {item.title || '-'}</div>
                                <div><span className="font-semibold text-text">Author:</span> {item.author || '-'}</div>
                                <div><span className="font-semibold text-text">Publisher:</span> {item.publisher || '-'}</div>
                                <div><span className="font-semibold text-text">Language:</span> {item.language || '-'}</div>
                                <div><span className="font-semibold text-text">Country:</span> {item.bod_country || '-'}</div>
                                <div><span className="font-semibold text-text">Type:</span> {item.type || '-'}</div>
                                <div><span className="font-semibold text-text">Client:</span> {item.client || '-'}</div>
                                <div><span className="font-semibold text-text">Version:</span> {item.version || '-'}</div>
                                <div><span className="font-semibold text-text">DOI:</span> {item.doi || '-'}</div>
                                <div><span className="font-semibold text-text">Priority:</span> {item.priority || '-'}</div>
                                <div><span className="font-semibold text-text">CSV file:</span> {item.source_csv_filename || '-'}</div>
                                <div><span className="font-semibold text-text">Received:</span> {item.created_at ? new Date(item.created_at).toLocaleString() : '-'}</div>
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                  {tableVisibleCount < totalTableRows && (
                    <tr ref={tableSentinelRef}>
                      <td colSpan={15} className="text-center py-2 text-[11px] text-muted">
                        Showing {Math.min(tableVisibleCount, totalTableRows)} of {totalTableRows} — scroll for more
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        ) : filteredJobs.length === 0 ? (
          <div className="text-center py-16 text-muted border border-dashed border-border rounded-xl bg-card/10">
            <p className="text-xs font-medium">No jobs match the current filters</p>
            <button
              onClick={clearFilters}
              className="mt-2 text-xs text-primary hover:underline font-bold"
            >
              Clear filters
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {filteredJobs.map((job) => {
              const percent = getStagePercent(job)
              const currentAssignee = job.current_assignee || null

              const assigneeOptions = [
                { value: '', label: '— Unassigned —' },
                ...assigneesForStage(job.current_stage_name),
              ]
              if (currentAssignee && !assigneeOptions.some(o => o.value === currentAssignee)) {
                assigneeOptions.push({ value: currentAssignee, label: getUserDisplayName(currentAssignee) })
              }

              return (
                <div
                  key={job.id}
                  onClick={() => handleJobClick(job)}
                  className="p-4 rounded-xl border bg-card border-border shadow-sm flex flex-col justify-between cursor-pointer hover:border-primary/50 transition-colors"
                >
                  <div>
                    <div className="flex justify-between items-start gap-2">
                      <div className="flex items-start gap-2 min-w-0">
                        {job.current_stage_name === 'Ready to Dispatch' && !isJobCompleted(job) && (
                          <div onClick={(e) => e.stopPropagation()} className="pt-0.5 shrink-0">
                            <input
                              type="checkbox"
                              checked={selectedJobIds.includes(job.id)}
                              onChange={() => toggleSelectJob(job.id)}
                              className="w-3.5 h-3.5 rounded border-border text-emerald-600 focus:ring-emerald-500 cursor-pointer"
                              title="Select for bulk dispatch"
                            />
                          </div>
                        )}
                        <div className="min-w-0">
                          {(() => {
                            const isbnValue = resolveBodJobIsbn(job) || job.pdf_filename || '—'
                            return (
                              <h3
                                className="font-semibold font-mono text-sm text-text truncate m-0"
                                title={job.pdf_filename ? `ISBN: ${isbnValue} • PDF: ${job.pdf_filename}` : isbnValue}
                              >
                                {isbnValue}
                              </h3>
                            )
                          })()}
                          {job.eisbn && (
                            <p className="text-[10px] text-muted font-mono truncate mt-0.5" title={`eISBN: ${job.eisbn}`}>
                              eISBN: {job.eisbn}
                            </p>
                          )}
                          <p className="text-[11px] text-muted mt-0.5 flex items-center flex-wrap gap-2">
                            {job.pdf_page_count ? `${job.pdf_page_count} Pages` : 'No Pages Info'}
                            {job.pdf_type && (
                              <span>({job.pdf_type})</span>
                            )}
                            {job.pdf_language && (
                              <span className="bg-primary/10 text-primary px-1.5 py-0.5 rounded text-[10px] font-bold">{job.pdf_language}</span>
                            )}
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          onClick={(e) => handleDownloadPdf(e, job)}
                          className="p-1.5 text-muted hover:text-primary hover:bg-primary/10 rounded transition-colors"
                          title="Download PDF & Cover ZIP (Starts Work in Production)"
                        >
                          <Download size={15} />
                        </button>
                        {canDeleteBodJob && (
                          <button
                            onClick={(e) => { e.stopPropagation(); setShowDeleteModal(job.id); }}
                            className="p-1.5 text-muted hover:text-red-500 hover:bg-red-50 rounded transition-colors"
                            title="Delete Job"
                          >
                            <Trash2 size={16} />
                          </button>
                        )}
                        <ChevronRight size={18} className="text-muted" />
                      </div>
                    </div>

                    <div className="mt-3 flex items-center justify-between text-[11px]">
                      <div className="flex items-center gap-1 text-muted" onClick={(e) => e.stopPropagation()}>
                        <User size={12} className="text-muted/70" />
                        <Dropdown
                          variant="inline"
                          searchable
                          searchPlaceholder="Search assignees..."
                          value={currentAssignee || ''}
                          onChange={(val) => assignUser(job.id, val)}
                          className="bg-transparent border-0 text-primary font-medium p-0 hover:text-primary-hover w-auto shadow-none h-auto min-h-0 focus:border-transparent focus:ring-0 text-[11px]"
                          dropdownClassName="w-56 text-[11px] font-normal"
                          options={assigneeOptions}
                        />
                      </div>
                      <div className="flex items-center gap-1">
                        <div className="flex flex-col items-end gap-0.5">
                          <button
                            type="button"
                            onClick={(e) => {
                              if (isJobCompleted(job)) return
                              handleFastrackClick(e, job)
                            }}
                            disabled={isJobCompleted(job) || !bodPerms.can_fastrack || togglingFastrackId === job.id}
                            className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-bold border transition-all select-none ${isJobCompleted(job)
                              ? job.is_fastrack
                                ? 'bg-amber-500/10 border-amber-500/30 text-amber-600/60 opacity-60 cursor-not-allowed'
                                : 'bg-background/40 border-border/40 text-muted/50 opacity-50 cursor-not-allowed'
                              : job.is_fastrack
                                ? 'bg-amber-500/15 border-amber-500/50 text-amber-600 hover:bg-amber-500/25 ring-1 ring-amber-500/30 cursor-pointer'
                                : 'bg-background/80 border-border/70 text-muted hover:text-text hover:border-border hover:bg-muted/30 cursor-pointer'
                              }`}
                            title={
                              isJobCompleted(job)
                                ? "Job completed — Fastrack status is locked"
                                : job.is_fastrack
                                  ? "Fastrack Enabled — Click to disable"
                                  : "Normal — Click to enable Fastrack and set target date"
                            }
                          >
                            {togglingFastrackId === job.id ? (
                              <Loader2 size={10} className="animate-spin text-amber-500" />
                            ) : (
                              <Zap size={10} className={job.is_fastrack ? "text-amber-500 fill-amber-500" : "text-muted/60"} />
                            )}
                            <span>{job.is_fastrack ? "Fastrack" : "Normal"}</span>
                          </button>
                          {job.is_fastrack && job.fastrack_requested_date && (
                            <span
                              className="text-[8px] font-semibold text-amber-600 flex items-center gap-0.5 whitespace-nowrap"
                              title={`Expected by customer: ${formatDate(job.fastrack_requested_date)}`}
                            >
                              <Clock size={8} className="shrink-0" />
                              {formatDate(job.fastrack_requested_date)}
                            </span>
                          )}
                        </div>
                        <span className={`capitalize font-bold px-2 py-0.5 rounded-md text-[9px] border ${getStatusBadgeClass(job)}`}>
                          {getStatusText(job)}
                        </span>
                        {getJobStatusInfo(job).isOverdue && (
                          <span className="font-bold px-1.5 py-0.5 rounded text-[9px] bg-red-500/10 border border-red-500/20 text-red-600">
                            Overdue
                          </span>
                        )}
                        {getJobStatusInfo(job).isTomorrow && (
                          <span className="font-bold px-1.5 py-0.5 rounded text-[9px] bg-orange-500/10 border border-orange-500/20 text-orange-600">
                            Due Soon
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Progress bar visual indicator */}
                    <div className="mt-3 mb-3">
                      <div className="flex items-center justify-between text-[10px] text-muted font-bold mb-1">
                        <span>Progress</span>
                        <span>Stage: {job.current_stage_name}</span>
                      </div>
                      <div className="h-1.5 w-full bg-border rounded-full overflow-hidden">
                        <div
                          className="h-full bg-primary transition-all duration-500 rounded-full"
                          style={{ width: `${percent}%` }}
                        />
                      </div>
                    </div>
                  </div>

                  <div className="mt-4 pt-2.5 border-t border-border/60 flex items-center justify-between text-[10px] text-muted font-medium">
                    <div className="flex flex-col gap-0.5">
                      <span>Created: {formatDateTime(job.created_at)}</span>
                      <span
                        className={isManager ? 'text-primary hover:underline cursor-pointer' : ''}
                        onClick={(e) => {
                          if (isManager) {
                            e.stopPropagation()
                            setShowEditDueDateModal(job)
                            setNewDueDate(job.due_date ? formatLocalYmd(job.due_date) : '')
                            setDueDateReason('')
                          }
                        }}
                      >
                        Due: {job.due_date ? (
                          <span className={getJobStatusInfo(job).isOverdue ? 'text-red-500 font-semibold' : getJobStatusInfo(job).isTomorrow ? 'text-orange-500 font-semibold' : ''}>
                            {formatDate(job.due_date)}
                          </span>
                        ) : (isManager ? 'Set Date' : '-')}
                      </span>
                      {job.is_fastrack && job.fastrack_requested_date && (
                        <span className="text-[9px] font-semibold text-amber-600 flex items-center gap-0.5">
                          <Clock size={8} className="shrink-0 text-amber-500" />
                          <span>Fastrack: {formatDate(job.fastrack_requested_date)}</span>
                        </span>
                      )}
                    </div>
                    <span className="flex items-center gap-1 text-primary">View Details <ArrowRight size={10} /></span>
                  </div>
                </div>
              )
            })}
          </div>
        )
      }

      {/* Add Job Modal */}
      {
        showAddJobModal && (
          <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 z-50 animate-in fade-in duration-200">
            <div className="bg-card border border-border rounded-xl max-w-md w-full p-5 shadow-xl space-y-4">
              <div className="flex justify-between items-start border-b border-border/60 pb-2">
                <div>
                  <h3 className="text-base font-bold text-text m-0">Add New Job</h3>
                  <p className="text-[10px] text-muted mt-0.5">Upload a PDF for Books on Demand</p>
                </div>
                <button
                  onClick={() => {
                    setShowAddJobModal(false)
                    setErrorMsg(null)
                  }}
                  className="text-muted hover:text-text transition-colors p-1"
                >
                  <XCircle size={18} />
                </button>
              </div>

              {errorMsg && (
                <div className="p-2.5 bg-red-500/10 border border-red-500/20 text-red-600 rounded-lg text-xs flex items-center gap-1.5">
                  <AlertCircle size={14} className="shrink-0" />
                  <span>{errorMsg}</span>
                </div>
              )}

              <form onSubmit={handleAddJob} className="space-y-3.5">
                <div>
                  <label className="block text-[10px] font-bold text-muted uppercase tracking-wider mb-1.5">Upload PDF Document</label>
                  <div className="border border-dashed border-border hover:border-primary/60 rounded-lg p-5 text-center cursor-pointer transition-colors bg-background/50">
                    <input
                      type="file"
                      accept=".pdf"
                      onChange={e => e.target.files && setPdfFile(e.target.files[0])}
                      className="hidden"
                      id="pdf-upload"
                      required
                    />
                    <label htmlFor="pdf-upload" className="cursor-pointer space-y-1.5 block">
                      <Upload className="mx-auto text-muted/80" size={22} />
                      <p className="text-xs font-semibold text-text">Click to choose PDF</p>
                      <p className="text-[9px] text-muted">Must be a valid PDF file</p>
                    </label>
                  </div>
                  {pdfFile && (
                    <div className="mt-2 bg-background border border-border rounded-lg p-2 text-xs text-muted flex items-center justify-between">
                      <span className="truncate max-w-[280px] font-medium text-text">{pdfFile.name}</span>
                      <button
                        type="button"
                        onClick={() => setPdfFile(null)}
                        className="text-red-600 hover:text-red-500 font-bold text-[10px]"
                      >
                        Remove
                      </button>
                    </div>
                  )}
                </div>

                <div>
                  <label className="block text-[10px] font-bold text-muted uppercase tracking-wider mb-1.5">
                    Cover Image <span className="text-muted/60 normal-case font-normal">(Optional — .jpg, .jpeg)</span>
                  </label>
                  <div className="border border-dashed border-border hover:border-primary/60 rounded-lg p-3 text-center cursor-pointer transition-colors bg-background/50">
                    <input
                      type="file"
                      accept=".jpg,.jpeg"
                      onChange={e => e.target.files && setCoverFile(e.target.files[0])}
                      className="hidden"
                      id="cover-upload"
                    />
                    <label htmlFor="cover-upload" className="cursor-pointer space-y-1 block">
                      <p className="text-xs font-semibold text-text">Click to choose Cover Image</p>
                      <p className="text-[9px] text-muted">Supports JPG, JPEG</p>
                    </label>
                  </div>
                  {coverFile && (
                    <div className="mt-2 bg-background border border-border rounded-lg p-2 text-xs text-muted flex items-center justify-between">
                      <span className="truncate max-w-[280px] font-medium text-emerald-600">{coverFile.name}</span>
                      <button
                        type="button"
                        onClick={() => setCoverFile(null)}
                        className="text-red-600 hover:text-red-500 font-bold text-[10px]"
                      >
                        Remove
                      </button>
                    </div>
                  )}
                </div>

                <div className="pt-2 flex justify-end gap-2.5">
                  <button
                    type="button"
                    onClick={() => {
                      setShowAddJobModal(false)
                      setErrorMsg(null)
                    }}
                    className="px-3.5 py-1.5 bg-background border border-border hover:bg-accent text-text font-bold rounded-lg transition-colors text-xs"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={uploading || !pdfFile}
                    className="px-3.5 py-1.5 bg-primary text-primary-foreground font-bold rounded-lg hover:bg-primary/95 transition-colors disabled:opacity-45 disabled:cursor-not-allowed flex items-center gap-1.5 text-xs"
                  >
                    {uploading ? 'Uploading...' : 'Create Job'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )
      }

      {/* Delete Confirmation Modal */}
      {
        showDeleteModal !== null && (
          <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 z-50 animate-in fade-in duration-200">
            <div className="bg-card border border-border rounded-xl max-w-sm w-full p-5 shadow-xl space-y-4">
              <div className="flex justify-between items-start border-b border-border/60 pb-2">
                <div>
                  <h3 className="text-base font-bold text-text m-0 flex items-center gap-2">
                    <AlertCircle size={18} className="text-red-500" />
                    Confirm Deletion
                  </h3>
                </div>
                <button
                  onClick={() => setShowDeleteModal(null)}
                  className="text-muted hover:text-text transition-colors p-1"
                >
                  <XCircle size={18} />
                </button>
              </div>

              <p className="text-sm text-muted">
                Are you sure you want to delete this job and its files? This action cannot be undone.
              </p>

              <div className="pt-2 flex justify-end gap-2.5">
                <button
                  onClick={() => setShowDeleteModal(null)}
                  className="px-3.5 py-1.5 bg-background border border-border hover:bg-accent text-text font-bold rounded-lg transition-colors text-xs"
                >
                  Cancel
                </button>
                <button
                  onClick={() => deleteJob(showDeleteModal)}
                  className="px-3.5 py-1.5 bg-red-500 text-white font-bold rounded-lg hover:bg-red-600 transition-colors flex items-center gap-1.5 text-xs"
                >
                  Delete Job
                </button>
              </div>
            </div>
          </div>
        )
      }

      {/* Dispatch to FTP Confirmation Modal */}
      {
        confirmDispatchModal !== null && (
          <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 z-50 animate-in fade-in duration-200">
            <div className="bg-card border border-border rounded-xl max-w-3xl w-full p-5 shadow-2xl space-y-4">
              <div className="flex justify-between items-start border-b border-border/60 pb-3">
                <div className="flex items-center gap-2.5">
                  <div className="w-9 h-9 rounded-lg bg-emerald-500/10 text-emerald-600 flex items-center justify-center shrink-0">
                    <Send size={18} />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-text m-0">
                      {confirmDispatchModal.mode === 'manual' ? 'Confirm Manual Dispatch' : 'Confirm FTP Dispatch'}
                    </h3>
                    <p className="text-[11px] text-muted m-0 mt-0.5">
                      {confirmDispatchModal.mode === 'manual'
                        ? 'Skip FTP upload and download dispatch package'
                        : 'Package deliverables and upload to FTP server'}
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => setConfirmDispatchModal(null)}
                  className="text-muted hover:text-text transition-colors p-1"
                >
                  <XCircle size={18} />
                </button>
              </div>

              <div className="space-y-2 text-xs text-text">
                {confirmDispatchModal.type === 'single' ? (
                  <p>
                    Are you sure you want to dispatch <span className="font-bold text-foreground">{confirmDispatchModal.jobName}</span> to the Books on Demand FTP server?
                  </p>
                ) : (
                  <div className="space-y-3">
                    {confirmDispatchModal.mode === 'manual' ? (
                      <p>
                        Are you sure you want to manually dispatch <span className="font-bold text-emerald-600">{confirmDispatchModal.jobIds?.length} selected job(s)</span> (skip FTP upload and download ZIP)?
                      </p>
                    ) : (
                      <p>
                        Are you sure you want to dispatch <span className="font-bold text-emerald-600">{confirmDispatchModal.jobIds?.length} selected job(s)</span> to the Books on Demand FTP server?
                      </p>
                    )}

                    <div className="p-2.5 rounded-lg border border-border bg-background/60 space-y-2.5">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-text">Send Dispatch Summary Email?</span>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => setManualSendEmail(true)}
                            className={`px-2.5 py-1 rounded text-[11px] font-bold transition-colors ${manualSendEmail ? 'bg-emerald-600 text-white' : 'bg-card border border-border text-muted hover:text-text'}`}
                          >
                            Yes
                          </button>
                          <button
                            type="button"
                            onClick={() => setManualSendEmail(false)}
                            className={`px-2.5 py-1 rounded text-[11px] font-bold transition-colors ${!manualSendEmail ? 'bg-slate-600 text-white' : 'bg-card border border-border text-muted hover:text-text'}`}
                          >
                            No
                          </button>
                        </div>
                      </div>

                      {manualSendEmail && (
                        <div className="space-y-2 pt-1 border-t border-border/60">
                          <div>
                            <label className="block text-[11px] font-semibold text-muted mb-0.5">To</label>
                            <input
                              type="email"
                              value={manualToEmail}
                              onChange={(e) => setManualToEmail(e.target.value)}
                              placeholder="customer@example.com"
                              className="w-full px-2.5 py-1.5 text-xs rounded border border-border bg-card text-text focus:outline-none focus:ring-1 focus:ring-emerald-500"
                            />
                          </div>
                          <div>
                            <label className="block text-[11px] font-semibold text-muted mb-0.5">CC (comma-separated)</label>
                            <input
                              type="text"
                              value={manualCcEmails}
                              onChange={(e) => setManualCcEmails(e.target.value)}
                              placeholder="manager@example.com, team@example.com"
                              className="w-full px-2.5 py-1.5 text-xs rounded border border-border bg-card text-text focus:outline-none focus:ring-1 focus:ring-emerald-500"
                            />
                          </div>

                          <div className="rounded border border-border bg-card overflow-hidden">
                            <div className="bg-[#1e3a8a] text-white px-3 py-2 flex items-center justify-between">
                              <div>
                                <div className="text-xs font-bold">Books on Demand – Dispatch Summary</div>
                                {manualDeliveryPath && (
                                  <div className="text-[10px] text-blue-100">
                                    FTP Path: {manualDeliveryPath}
                                  </div>
                                )}
                              </div>
                              <span className="text-[10px] font-bold bg-[#3b5998] px-2 py-0.5 rounded">
                                Date: {new Date().toLocaleDateString('en-US')}
                              </span>
                            </div>
                            <div className="p-2.5 space-y-1.5 text-[11px] text-text">
                              <div>Dear {manualCustomerContact},</div>
                              <div>
                                The following {(confirmDispatchModal.jobIds?.length ?? 0) === 1 ? 'title has' : 'titles have'} been dispatched via FTP:
                              </div>
                              <div className="max-h-28 overflow-y-auto border border-border rounded">
                                <table className="w-full text-[10px] border-collapse">
                                  <thead className="bg-muted/30">
                                    <tr>
                                      <th className="px-2 py-1 text-left border-b border-border">ISBN</th>
                                      <th className="px-2 py-1 text-left border-b border-border">Title</th>
                                      <th className="px-2 py-1 text-center border-b border-border">Pages</th>
                                      <th className="px-2 py-1 text-left border-b border-border">Delivery Notes</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {(confirmDispatchModal.jobIds || []).map((jid) => {
                                      const j = jobs.find(item => item.id === jid)
                                      const notes: Array<{ text?: string; image_filename?: string | null }> = j?.stage_history?.delivery_notes || []
                                      return (
                                        <tr key={jid} className="border-b border-border/50 last:border-b-0 align-top">
                                          <td className="px-2 py-1 text-left whitespace-nowrap">{j?.isbn || '-'}</td>
                                          <td className="px-2 py-1 text-left truncate max-w-[180px]">{j?.title || j?.project_name || '-'}</td>
                                          <td className="px-2 py-1 text-center whitespace-nowrap">{j?.pdf_page_count ?? '-'}</td>
                                          <td className="px-2 py-1 text-left">
                                            {notes.length === 0 ? (
                                              <span className="text-muted">-</span>
                                            ) : (
                                              <ul className="space-y-0.5 list-disc list-inside m-0 p-0">
                                                {notes.map((n, idx) => (
                                                  <li key={idx} className="text-[10px] leading-snug">
                                                    {n.text || ''}
                                                    {n.image_filename && (
                                                      <span className="text-muted ml-1">[{n.image_filename}]</span>
                                                    )}
                                                  </li>
                                                ))}
                                              </ul>
                                            )}
                                          </td>
                                        </tr>
                                      )
                                    })}
                                  </tbody>
                                </table>
                              </div>
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {(() => {
                  const targetJob = confirmDispatchModal.type === 'single'
                    ? jobs.find(j => j.id === confirmDispatchModal.jobId)
                    : null;
                  const hasEpub = targetJob ? Boolean(targetJob.has_epub || targetJob.epub_filepath) : true;
                  const hasHistory = targetJob ? Boolean(targetJob.has_history_csv) : true;
                  const hasAce = targetJob ? Boolean(targetJob.has_ace || targetJob.ace_report_filepath) : true;
                  const hasEpubcheck = targetJob ? Boolean(targetJob.has_epubcheck || targetJob.epubcheck_report_filepath) : true;
                  const hasCssReport = targetJob ? Boolean(targetJob.has_css_report || targetJob.css_report_filepath) : false;
                  const isReady = hasEpub && hasHistory && hasAce && hasEpubcheck;

                  return (
                    <div className="bg-muted/15 border border-border/50 rounded-lg p-3 text-[11px] text-muted space-y-1.5">
                      <div className="flex items-center justify-between text-foreground font-semibold">
                        <span className="flex items-center gap-1.5">
                          <CheckCircle2 size={13} className={isReady ? "text-emerald-500" : "text-amber-500"} />
                          Deliverables status:
                        </span>
                        {!isReady && (
                          <span className="text-[10px] text-rose-500 font-bold">Missing QC deliverables</span>
                        )}
                      </div>
                      <ul className="space-y-1 pl-1 text-[11px]">
                        <li className="flex items-center gap-1.5">
                          {hasEpub ? <CheckCircle2 size={12} className="text-emerald-500 shrink-0" /> : <XCircle size={12} className="text-rose-500 shrink-0" />}
                          <span className={hasEpub ? "text-foreground" : "text-rose-500 font-medium"}>Validated EPUB file</span>
                        </li>
                        <li className="flex items-center gap-1.5">
                          {hasHistory ? <CheckCircle2 size={12} className="text-emerald-500 shrink-0" /> : <XCircle size={12} className="text-rose-500 shrink-0" />}
                          <span className={hasHistory ? "text-foreground" : "text-rose-500 font-medium"}>history.csv (with WCAG Conformance Level)</span>
                        </li>
                        <li className="flex items-center gap-1.5">
                          {hasAce ? <CheckCircle2 size={12} className="text-emerald-500 shrink-0" /> : <XCircle size={12} className="text-rose-500 shrink-0" />}
                          <span className={hasAce ? "text-foreground" : "text-rose-500 font-medium"}>ACE Accessibility report</span>
                        </li>
                        <li className="flex items-center gap-1.5">
                          {hasEpubcheck ? <CheckCircle2 size={12} className="text-emerald-500 shrink-0" /> : <XCircle size={12} className="text-rose-500 shrink-0" />}
                          <span className={hasEpubcheck ? "text-foreground" : "text-rose-500 font-medium"}>EPUBCheck validation log</span>
                        </li>
                        <li className="flex items-center gap-1.5">
                          {hasCssReport ? <CheckCircle2 size={12} className="text-emerald-500 shrink-0" /> : <CheckCircle2 size={12} className="text-muted shrink-0" />}
                          <span className={hasCssReport ? "text-foreground" : "text-muted"}>
                            CSS Match HTML report {!hasCssReport && '(optional / if generated)'}
                          </span>
                        </li>
                      </ul>
                    </div>
                  );
                })()}
              </div>

              <div className="pt-2 flex items-center justify-between gap-2.5 border-t border-border/60">
                <div>
                  {confirmDispatchModal.type === 'single' && confirmDispatchModal.jobId && (
                    <button
                      type="button"
                      onClick={() => handleDownloadDispatchPackage(null, confirmDispatchModal.jobId!, confirmDispatchModal.jobName)}
                      className="px-3 py-1.5 bg-secondary text-secondary-foreground hover:bg-secondary/80 font-semibold rounded-lg transition-colors flex items-center gap-1.5 text-xs border border-border/60"
                      title="Download the complete deliverable ZIP before dispatching"
                    >
                      <Download size={13} />
                      Download Package (.zip)
                    </button>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setConfirmDispatchModal(null)}
                    className="px-3.5 py-1.5 bg-background border border-border hover:bg-accent text-text font-bold rounded-lg transition-colors text-xs"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={() => {
                      if (confirmDispatchModal.type === 'single' && confirmDispatchModal.jobId) {
                        executeSingleDispatch(confirmDispatchModal.jobId)
                      } else if (confirmDispatchModal.type === 'bulk' && confirmDispatchModal.jobIds) {
                        if (confirmDispatchModal.mode === 'manual') {
                          executeBulkManualDispatch(confirmDispatchModal.jobIds)
                        } else {
                          executeBulkDispatch(confirmDispatchModal.jobIds)
                        }
                      }
                    }}
                    className="px-4 py-1.5 bg-emerald-600 text-white font-bold rounded-lg hover:bg-emerald-700 transition-colors flex items-center gap-1.5 text-xs shadow-xs"
                  >
                    {confirmDispatchModal.mode === 'manual' ? <Download size={13} /> : <Send size={13} />}
                    {confirmDispatchModal.mode === 'manual' ? 'Yes, Manual Dispatch' : 'Yes, Dispatch to FTP'}
                  </button>
                </div>
              </div>
            </div>
          </div>
        )
      }

      {/* Missing Cover Confirmation Modal */}
      {missingCoverDownloadJob && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4"
          onClick={() => !isDownloadingSourceZip && setMissingCoverDownloadJob(null)}
        >
          <div
            className="bg-card w-full max-w-md rounded-xl shadow-2xl border border-border overflow-hidden animate-in fade-in zoom-in-95 duration-200"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-6 py-4 border-b border-border flex items-center justify-between bg-amber-500/5">
              <div className="flex items-center gap-2.5 text-amber-600">
                <AlertCircle size={20} />
                <h3 className="text-base font-bold m-0 text-text">Cover Missing</h3>
              </div>
              <button
                onClick={() => setMissingCoverDownloadJob(null)}
                className="text-muted hover:text-text p-1 rounded-lg transition-colors"
                disabled={isDownloadingSourceZip}
              >
                <X size={18} />
              </button>
            </div>
            <div className="p-6 space-y-2 text-sm text-text/90">
              <p className="m-0">
                Cover image is missing for <span className="font-semibold text-text">{missingCoverDownloadJob.pdf_filename}</span>.
              </p>
              <p className="m-0 text-xs text-muted">
                Only the PDF will be included in <span className="font-mono font-semibold text-text">{resolveBodJobEisbn(missingCoverDownloadJob) || `job_${missingCoverDownloadJob.id}`}.zip</span>. Do you want to download anyway or cancel?
              </p>
            </div>
            <div className="px-6 py-4 border-t border-border flex justify-end gap-3 bg-muted/5">
              <button
                type="button"
                onClick={() => setMissingCoverDownloadJob(null)}
                disabled={isDownloadingSourceZip}
                className="px-3.5 py-1.5 bg-background border border-border hover:bg-accent text-text font-semibold rounded-lg transition-colors text-xs"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => executeDownloadSourceZip(missingCoverDownloadJob)}
                disabled={isDownloadingSourceZip}
                className="px-4 py-1.5 bg-primary text-white font-semibold rounded-lg hover:bg-primary/90 transition-colors flex items-center gap-1.5 text-xs shadow-xs"
              >
                {isDownloadingSourceZip ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
                {isDownloadingSourceZip ? 'Downloading...' : 'Download Anyway'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Edit Due Date Modal */}
      {
        showEditDueDateModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm">
            <div className="bg-card w-full max-w-sm rounded-xl shadow-xl border border-border flex flex-col p-5 gap-4">
              <div className="flex items-center justify-between">
                <h3 className="font-bold text-text text-sm">Update Due Date</h3>
                <button
                  onClick={() => setShowEditDueDateModal(null)}
                  className="text-muted hover:text-text transition-colors p-1"
                >
                  <XCircle size={18} />
                </button>
              </div>

              <form onSubmit={updateDueDate} className="flex flex-col gap-4">
                <div className="flex flex-col gap-1.5">
                  <div className="flex items-center justify-between">
                    <label className="text-xs font-bold text-muted">New Due Date</label>
                    {showEditDueDateModal && (
                      <button
                        type="button"
                        onClick={() => {
                          setNewDueDate(
                            calculateDefaultBodDueDate(
                              showEditDueDateModal.pdf_type,
                              showEditDueDateModal.created_at
                            )
                          )
                        }}
                        className="text-[11px] text-primary hover:underline font-semibold"
                        title="Calculate based on: Text (3 days) | Image (6 days)"
                      >
                      </button>
                    )}
                  </div>
                  <div className="relative">
                    <input
                      type="date"
                      required
                      value={newDueDate}
                      onChange={(e) => setNewDueDate(e.target.value)}
                      className="w-full px-4 py-2.5 bg-background border border-border rounded-xl text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary transition-all shadow-sm appearance-none cursor-pointer [&::-webkit-calendar-picker-indicator]:cursor-pointer [&::-webkit-calendar-picker-indicator]:opacity-50 hover:[&::-webkit-calendar-picker-indicator]:opacity-100"
                      style={{ colorScheme: 'light dark' }}
                    />
                  </div>
                </div>

                <div className="flex flex-col gap-1.5">
                  <label className="text-xs font-bold text-muted">Reason for Change</label>
                  <textarea
                    required
                    value={dueDateReason}
                    onChange={(e) => setDueDateReason(e.target.value)}
                    placeholder="Why is the date changing?"
                    className="px-3 py-2 bg-background border border-border rounded-lg text-sm text-text focus:outline-none focus:border-primary transition-colors min-h-[80px] resize-none"
                  />
                </div>

                <div className="pt-2 flex justify-end gap-2.5">
                  <button
                    type="button"
                    onClick={() => setShowEditDueDateModal(null)}
                    className="px-3.5 py-1.5 bg-background border border-border hover:bg-accent text-text font-bold rounded-lg transition-colors text-xs"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={savingDueDate}
                    className="px-3.5 py-1.5 bg-primary text-white font-bold rounded-lg hover:bg-primary/90 transition-colors text-xs disabled:opacity-70"
                  >
                    {savingDueDate ? 'Saving...' : 'Save Date'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )
      }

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
                  <p className="text-[10px] text-muted m-0 truncate max-w-[200px]" title={fastrackModalJob.pdf_filename}>
                    {fastrackModalJob.pdf_filename}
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

      {/* History Slide-over Drawer */}
      {historyJob && (
        <div className="fixed inset-0 z-50 flex justify-end animate-in fade-in duration-200">
          <div
            className="fixed inset-0 bg-black/40 backdrop-blur-xs"
            onClick={() => setHistoryJob(null)}
          />
          <div className="relative w-full max-w-lg bg-card border-l border-border shadow-2xl h-full flex flex-col z-10 animate-in slide-in-from-right duration-200">
            {/* Header */}
            <div className="px-5 py-4 border-b border-border flex items-center justify-between bg-muted/20">
              <div className="min-w-0 pr-3">
                <div className="flex items-center gap-2">
                  <div className="p-1.5 bg-primary/10 text-primary rounded-lg">
                    <History size={16} />
                  </div>
                  <h3 className="text-sm font-bold text-text truncate m-0">
                    {historyJob.pdf_filename || historyJob.project_name || `Job #${historyJob.id}`}
                  </h3>
                </div>
                <p className="text-[11px] text-muted mt-0.5 truncate m-0">
                  Stage: <span className="font-semibold text-text">{historyJob.current_stage_name}</span> • Assignee: <span className="font-medium text-text">{getUserDisplayName(historyJob.current_assignee) || 'Unassigned'}</span>
                </p>
              </div>
              <button
                onClick={() => setHistoryJob(null)}
                className="p-1.5 text-muted hover:text-text rounded-lg hover:bg-muted transition-colors shrink-0"
              >
                <X size={16} />
              </button>
            </div>

            {/* Tabs */}
            <div className="flex items-center gap-4 px-5 pt-3 border-b border-border bg-card overflow-x-auto hide-scrollbar shrink-0">
              <button
                onClick={() => setHistoryActiveTab('stage')}
                className={`pb-2.5 text-xs font-bold transition-colors border-b-2 ${historyActiveTab === 'stage' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                  }`}
              >
                Stage History
              </button>
              {historyJob.assigned_users && Array.isArray(historyJob.assigned_users) && historyJob.assigned_users.length > 0 && (
                <button
                  onClick={() => setHistoryActiveTab('assignment')}
                  className={`pb-2.5 text-xs font-bold transition-colors border-b-2 ${historyActiveTab === 'assignment' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                    }`}
                >
                  Assignment History
                </button>
              )}
              {historyJob.due_date_history && Array.isArray(historyJob.due_date_history) && historyJob.due_date_history.some((h: any) =>
                (!h.changes || h.changes.length === 0) || h.changes.some((c: any) => c.field === 'Due Date')
              ) && (
                  <button
                    onClick={() => setHistoryActiveTab('duedate')}
                    className={`pb-2.5 text-xs font-bold transition-colors border-b-2 ${historyActiveTab === 'duedate' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                      }`}
                  >
                    Due Date History
                  </button>
                )}
              {historyJob.due_date_history && Array.isArray(historyJob.due_date_history) && historyJob.due_date_history.some((h: any) =>
                h.changes && h.changes.some((c: any) => c.field === 'Priority' || c.field === 'Fastrack Date')
              ) && (
                  <button
                    onClick={() => setHistoryActiveTab('priority')}
                    className={`pb-2.5 text-xs font-bold transition-colors border-b-2 ${historyActiveTab === 'priority' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                      }`}
                  >
                    Priority History
                  </button>
                )}
              {historyJob.file_history && Array.isArray(historyJob.file_history) && historyJob.file_history.length > 0 && (
                <button
                  onClick={() => setHistoryActiveTab('files')}
                  className={`pb-2.5 text-xs font-bold transition-colors border-b-2 ${historyActiveTab === 'files' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                    }`}
                >
                  File History
                </button>
              )}
              {((historyJob.hold_support_history && historyJob.hold_support_history.length > 0) || (historyJob.due_date_history && Array.isArray(historyJob.due_date_history) && historyJob.due_date_history.some((h: any) =>
                h.field === 'Status' || (h.changes && h.changes.some((c: any) => c.field === 'Status'))
              ))) && (
                  <button
                    onClick={() => setHistoryActiveTab('status')}
                    className={`pb-2.5 text-xs font-bold transition-colors border-b-2 flex items-center gap-1.5 ${historyActiveTab === 'status' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                      }`}
                  >
                    Hold & Support History
                    {historyJob.hold_support_history && historyJob.hold_support_history.length > 0 && (
                      <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-accent border border-border text-text font-mono font-normal">
                        {historyJob.hold_support_history.length}
                      </span>
                    )}
                  </button>
                )}
              {((historyJob.reopen_history && historyJob.reopen_history.length > 0) || (historyJob.due_date_history && Array.isArray(historyJob.due_date_history) && historyJob.due_date_history.some((h: any) =>
                h.field === 'Reopen' || (h.changes && h.changes.some((c: any) => c.field === 'Reopen'))
              ))) && (
                  <button
                    onClick={() => setHistoryActiveTab('reopen')}
                    className={`pb-2.5 text-xs font-bold transition-colors border-b-2 flex items-center gap-1.5 ${historyActiveTab === 'reopen' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                      }`}
                  >
                    Reopen History
                    {historyJob.reopen_history && historyJob.reopen_history.length > 0 && (
                      <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-rose-500/10 border border-rose-500/30 text-rose-600 font-mono font-bold">
                        {historyJob.reopen_history.length}
                      </span>
                    )}
                  </button>
                )}
              <button
                type="button"
                onClick={() => setHistoryActiveTab('all_files')}
                className={`pb-2.5 text-xs font-bold transition-colors border-b-2 flex items-center gap-1.5 ${historyActiveTab === 'all_files' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                  }`}
              >
                Files
              </button>
              <button
                type="button"
                onClick={() => setHistoryActiveTab('delivery_notes')}
                className={`pb-2.5 text-xs font-bold transition-colors border-b-2 flex items-center gap-1.5 ${historyActiveTab === 'delivery_notes' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                  }`}
              >
                Delivery Notes
                {(() => {
                  const currentCount = Array.isArray(historyJob.stage_history?.delivery_notes) ? historyJob.stage_history.delivery_notes.length : 0
                  const historyCount = Array.isArray(historyJob.stage_history?.delivery_notes_history) ? historyJob.stage_history.delivery_notes_history.length : 0
                  const total = currentCount + historyCount
                  return total > 0 ? (
                    <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-primary/10 border border-primary/30 text-primary font-mono font-bold">
                      {total}
                    </span>
                  ) : null
                })()}
              </button>
            </div>

            {/* Tab Contents */}
            <div className="flex-1 overflow-y-auto p-5 custom-scrollbar space-y-3">
              {historyActiveTab === 'delivery_notes' && (
                <div className="space-y-4">
                  {(() => {
                    const currentNotes: any[] = Array.isArray(historyJob.stage_history?.delivery_notes) ? historyJob.stage_history.delivery_notes : []
                    const archivedBatches: any[] = Array.isArray(historyJob.stage_history?.delivery_notes_history) ? historyJob.stage_history.delivery_notes_history : []
                    const auditEntries: any[] = Array.isArray(historyJob.stage_history?.delivery_notes_audit) ? historyJob.stage_history.delivery_notes_audit : []

                    if (currentNotes.length === 0 && archivedBatches.length === 0 && auditEntries.length === 0) {
                      return (
                        <div className="p-6 text-center text-xs text-muted border border-dashed border-border rounded-lg">
                          No delivery notes recorded for this job.
                        </div>
                      )
                    }

                    return (
                      <div className="space-y-5">
                        {currentNotes.length > 0 && (
                          <div className="space-y-2">
                            <div className="text-[11px] font-bold uppercase tracking-wider text-primary">
                              Current Delivery Notes ({currentNotes.length})
                            </div>
                            <div className="space-y-2">
                              {currentNotes.map((dn: any, idx: number) => (
                                <div key={dn.id || idx} className="p-3 rounded-lg border border-border bg-card space-y-1.5">
                                  {dn.text && <p className="text-xs text-text whitespace-pre-wrap m-0">{dn.text}</p>}
                                  {dn.saved_filename && (
                                    <div className="pt-1">
                                      <a
                                        href={`/api/v2/bod/jobs/${historyJob.id}/delivery-notes/images/${encodeURIComponent(dn.saved_filename)}`}
                                        target="_blank"
                                        rel="noreferrer"
                                        className="text-[11px] text-primary hover:underline inline-flex items-center gap-1"
                                      >
                                        📎 {dn.image_filename || dn.saved_filename}
                                      </a>
                                    </div>
                                  )}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {archivedBatches.length > 0 && (
                          <div className="space-y-2">
                            <div className="text-[11px] font-bold uppercase tracking-wider text-muted">
                              Dispatched Delivery Notes History ({archivedBatches.length})
                            </div>
                            <div className="space-y-3">
                              {[...archivedBatches].reverse().map((batch: any, bIdx: number) => (
                                <div key={bIdx} className="p-3 rounded-lg border border-border/70 bg-background/50 space-y-2">
                                  <div className="flex items-center justify-between text-[10px] font-semibold text-muted">
                                    <span className="px-1.5 py-0.5 rounded bg-primary/10 text-primary font-mono font-bold">
                                      {batch.revision || 'R0'}
                                    </span>
                                    <span>Dispatched: {batch.dispatched_at ? new Date(batch.dispatched_at).toLocaleString() : '-'}</span>
                                  </div>
                                  <div className="space-y-1.5">
                                    {(batch.notes || []).map((dn: any, nIdx: number) => (
                                      <div key={dn.id || nIdx} className="p-2 rounded border border-border/50 bg-card space-y-1">
                                        {dn.text && <p className="text-xs text-text whitespace-pre-wrap m-0">{dn.text}</p>}
                                        {dn.saved_filename && (
                                          <a
                                            href={`/api/v2/bod/jobs/${historyJob.id}/delivery-notes/images/${encodeURIComponent(dn.saved_filename)}`}
                                            target="_blank"
                                            rel="noreferrer"
                                            className="text-[11px] text-primary hover:underline inline-flex items-center gap-1"
                                          >
                                            📎 {dn.image_filename || dn.saved_filename}
                                          </a>
                                        )}
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {auditEntries.length > 0 && (
                          <div className="space-y-2">
                            <div className="text-[11px] font-bold uppercase tracking-wider text-muted">
                              Production / QC Edit Audit ({auditEntries.length})
                            </div>
                            <div className="space-y-2">
                              {[...auditEntries].reverse().map((entry: any, eIdx: number) => (
                                <div key={eIdx} className="p-2.5 rounded-lg border border-border/60 bg-background/40 space-y-1.5">
                                  <div className="flex items-center justify-between text-[10px] text-muted">
                                    <span className="flex items-center gap-1.5">
                                      <span className="px-1.5 py-0.5 rounded bg-primary/10 text-primary font-mono font-bold">
                                        {entry.revision || 'R0'}
                                      </span>
                                      <span>Stage: <strong className="text-text">{entry.stage || '-'}</strong> • By: <strong className="text-text">{entry.updated_by || '-'}</strong></span>
                                    </span>
                                    <span>{entry.updated_at ? new Date(entry.updated_at).toLocaleString() : '-'}</span>
                                  </div>
                                  <ul className="space-y-1 list-disc list-inside m-0 p-0 text-xs text-text">
                                    {(entry.notes || []).map((dn: any, nIdx: number) => (
                                      <li key={dn.id || nIdx}>
                                        {dn.text || ''}
                                        {dn.image_filename && <span className="text-muted ml-1">[{dn.image_filename}]</span>}
                                      </li>
                                    ))}
                                  </ul>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    )
                  })()}
                </div>
              )}
              {historyActiveTab === 'stage' && (
                <div className="space-y-3">
                  {getChronologicalStageTimeline(historyJob).map((event: any, idx: number) => {
                    const isCurrent = event.isCurrent
                    return (
                      <div
                        key={idx}
                        className={`p-3.5 rounded-xl border transition-all ${isCurrent
                          ? 'bg-primary/5 border-primary/30 shadow-xs ring-1 ring-primary/10'
                          : 'bg-background/80 border-border'
                          }`}
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <span
                              className={`w-2 h-2 rounded-full ${isCurrent ? 'bg-primary animate-pulse' : 'bg-emerald-500'
                                }`}
                            />
                            <span className="text-xs font-bold text-text">{event.stageName}</span>
                            {event.cycleVersion && (
                              <span className="text-[10px] font-mono font-bold px-1.5 py-0.2 rounded bg-rose-500/10 border border-rose-500/30 text-rose-600">
                                {event.cycleVersion}
                              </span>
                            )}
                          </div>
                          {isCurrent && (
                            <span className="text-[10px] bg-primary/10 text-primary font-bold px-2 py-0.5 rounded-full">
                              In Progress
                            </span>
                          )}
                        </div>

                        <div className="mt-2.5 grid grid-cols-2 gap-2 text-[11px] text-muted border-t border-border/50 pt-2">
                          <div>
                            <span className="block text-[9px] uppercase tracking-wider text-muted-foreground">Started</span>
                            <span className="font-medium text-text">{event.startTime ? formatDateTime(event.startTime) : '-'}</span>
                          </div>
                          <div>
                            <span className="block text-[9px] uppercase tracking-wider text-muted-foreground">Completed</span>
                            <span className="font-medium text-text">{event.endTime ? formatDateTime(event.endTime) : (isCurrent ? 'Ongoing' : '-')}</span>
                          </div>
                        </div>

                        {event.dispatchedBy ? (
                          <div className="mt-2 text-[11px] text-muted flex items-center gap-1.5">
                            <Send size={12} className="text-emerald-600" /> Dispatched by: <span className="font-medium text-text">{getUserDisplayName(event.dispatchedBy)}</span>
                          </div>
                        ) : event.assignee ? (
                          <div className="mt-2 text-[11px] text-muted">
                            Assignee: <span className="font-medium text-text">{getUserDisplayName(event.assignee)}</span>
                          </div>
                        ) : null}

                        {event.stageName === 'Production' && historyJob?.stage_history?.Production?.pdf_downloaded_at && (() => {
                          const prod = historyJob.stage_history.Production
                          return (
                            <div className="mt-2 pl-2.5 border-l-2 border-border/70 space-y-1 text-[11px] text-muted">
                              <div>
                                <span className="font-semibold text-purple-600">In-Form:</span>{' '}
                                {formatDateTime(prod.pdf_downloaded_at)}
                                {prod.inform_completed_at ? ` → ${formatDateTime(prod.inform_completed_at)}` : ' → In Progress'}
                                {prod.inform_by && <span className="text-text/80"> ({getUserDisplayName(prod.inform_by)})</span>}
                              </div>
                              {prod.inform_completed_at && (
                                <div>
                                  <span className="font-semibold text-fuchsia-600">In-Form QC:</span>{' '}
                                  {formatDateTime(prod.inform_completed_at)}
                                  {prod.inform_qc_completed_at ? ` → ${formatDateTime(prod.inform_qc_completed_at)}` : ' → In Progress'}
                                  {prod.inform_qc_by && <span className="text-text/80"> ({getUserDisplayName(prod.inform_qc_by)})</span>}
                                </div>
                              )}
                              {prod.inform_qc_completed_at && (
                                <div>
                                  <span className="font-semibold text-indigo-600">Accessibility:</span>{' '}
                                  {formatDateTime(prod.inform_qc_completed_at)}
                                  {event.endTime ? ` → ${formatDateTime(event.endTime)}` : ' → In Progress'}
                                  {event.assignee && <span className="text-text/80"> ({getUserDisplayName(event.assignee)})</span>}
                                </div>
                              )}
                            </div>
                          )
                        })()}
                      </div>
                    )
                  })}
                </div>
              )}

              {historyActiveTab === 'assignment' && historyJob.assigned_users && (
                <div className="space-y-3">
                  {[...historyJob.assigned_users].reverse().map((assignment: any, idx: number) => (
                    <div key={idx} className="flex items-center justify-between bg-background border border-border rounded-xl p-3">
                      <div className="flex items-center gap-3 min-w-0">
                        <div className="p-2 bg-primary/10 text-primary rounded-lg shrink-0">
                          {assignment.action && assignment.action.toLowerCase().includes('dispatch') ? (
                            <Send size={14} className="text-emerald-600" />
                          ) : (
                            <User size={14} />
                          )}
                        </div>
                        <div className="min-w-0">
                          <p className="text-xs font-bold text-text m-0 truncate">
                            {getUserDisplayName(assignment.username || assignment.user_id) || 'Unassigned'}
                          </p>
                          <p className="text-[10px] text-muted m-0 mt-0.5 truncate">
                            Stage: <span className="font-semibold text-text">{assignment.stage}</span>
                            {assignment.assigned_by && (
                              <span> • By {getUserDisplayName(assignment.assigned_by)}</span>
                            )}
                          </p>
                        </div>
                      </div>
                      <div className="text-[11px] text-muted font-medium shrink-0 text-right whitespace-nowrap pl-2">
                        {formatDateTime(assignment.time)}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {historyActiveTab === 'duedate' && historyJob.due_date_history && (
                <div className="space-y-3">
                  {[...historyJob.due_date_history]
                    .filter((historyItem: any) =>
                      (!historyItem.changes || historyItem.changes.length === 0) ||
                      historyItem.changes.some((c: any) => c.field === 'Due Date')
                    )
                    .reverse().map((historyItem: any, idx: number) => {
                      const hasChanges = Array.isArray(historyItem.changes) && historyItem.changes.length > 0;
                      return (
                        <div key={idx} className="bg-background border border-border rounded-xl p-3.5 space-y-2">
                          <div className="flex items-start justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <div className="p-1.5 bg-amber-500/10 text-amber-600 rounded-md">
                                <Calendar size={13} />
                              </div>
                              <span className="text-xs font-bold text-text">
                                {historyItem.date ? formatDate(historyItem.date) : 'Due Date Update'}
                              </span>
                            </div>
                            <span className="text-[11px] text-muted font-medium">
                              {formatDateTime(historyItem.timestamp)}
                            </span>
                          </div>

                          {hasChanges && (
                            <div className="space-y-1 pt-1 border-t border-border/50">
                              {historyItem.changes.filter((c: any) => c.field === 'Due Date').map((change: any, cIdx: number) => (
                                <div key={cIdx} className="flex flex-wrap items-center gap-1.5 text-xs">
                                  <span className="font-semibold text-text bg-accent px-1.5 py-0.5 rounded text-[10px]">
                                    {change.field}
                                  </span>
                                  {change.old !== undefined && change.old !== null && change.old !== '' && change.old !== 'None' ? (
                                    <>
                                      <span className="text-muted line-through text-[11px]">{String(change.old)}</span>
                                      <span className="text-muted text-[10px]">→</span>
                                      <span className="font-semibold text-emerald-600 text-[11px]">{String(change.new)}</span>
                                    </>
                                  ) : (
                                    <span className="font-semibold text-emerald-600 text-[11px]">set to {String(change.new)}</span>
                                  )}
                                </div>
                              ))}
                            </div>
                          )}

                          {historyItem.reason && (
                            <p className="text-xs text-text/80 m-0 break-words bg-muted/20 p-2 rounded-lg">
                              <span className="text-muted font-medium">Reason:</span> {historyItem.reason}
                            </p>
                          )}
                          <p className="text-[10px] text-muted m-0">
                            Changed By: <span className="font-medium text-text">{historyItem.changed_by || 'Unknown'}</span>
                          </p>
                        </div>
                      )
                    })}
                </div>
              )}

              {historyActiveTab === 'priority' && historyJob.due_date_history && (
                <div className="space-y-3">
                  {[...historyJob.due_date_history]
                    .filter((historyItem: any) =>
                      historyItem.changes && historyItem.changes.some((c: any) => c.field === 'Priority' || c.field === 'Fastrack Date')
                    )
                    .reverse().map((historyItem: any, idx: number) => (
                      <div key={idx} className="bg-background border border-border rounded-xl p-3.5 space-y-2">
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <div className="p-1.5 bg-amber-500/10 text-amber-600 rounded-md">
                              <Zap size={13} className="fill-amber-500 text-amber-500" />
                            </div>
                            <span className="text-xs font-bold text-text">
                              Fastrack / Priority Update
                            </span>
                          </div>
                          <span className="text-[11px] text-muted font-medium">
                            {formatDateTime(historyItem.timestamp)}
                          </span>
                        </div>

                        <div className="space-y-1 pt-1 border-t border-border/50">
                          {historyItem.changes.filter((c: any) => c.field === 'Priority' || c.field === 'Fastrack Date').map((change: any, cIdx: number) => (
                            <div key={cIdx} className="flex flex-wrap items-center gap-1.5 text-xs">
                              <span className="font-semibold text-text bg-accent px-1.5 py-0.5 rounded text-[10px]">
                                {change.field}
                              </span>
                              {change.old !== undefined && change.old !== null && change.old !== '' && change.old !== 'None' ? (
                                <>
                                  <span className="text-muted line-through text-[11px]">{String(change.old)}</span>
                                  <span className="text-muted text-[10px]">→</span>
                                  <span className="font-semibold text-amber-600 text-[11px]">{String(change.new)}</span>
                                </>
                              ) : (
                                <span className="font-semibold text-amber-600 text-[11px]">set to {String(change.new)}</span>
                              )}
                            </div>
                          ))}
                        </div>

                        {historyItem.reason && (
                          <p className="text-xs text-text/80 m-0 break-words bg-muted/20 p-2 rounded-lg">
                            <span className="text-muted font-medium">Reason / Note:</span> {historyItem.reason}
                          </p>
                        )}
                        <p className="text-[10px] text-muted m-0">
                          Changed By: <span className="font-medium text-text">{historyItem.changed_by || 'Unknown'}</span>
                        </p>
                      </div>
                    ))}
                </div>
              )}

              {historyActiveTab === 'files' && historyJob.file_history && (
                <div className="space-y-3">
                  {[...historyJob.file_history].reverse().map((fItem: any, idx: number) => (
                    <div key={idx} className="bg-background border border-border rounded-xl p-3.5 space-y-1.5">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <div className="p-1.5 bg-primary/10 text-primary rounded-md shrink-0">
                            <FileText size={13} />
                          </div>
                          <span className="text-xs font-bold text-text truncate">
                            {fItem.new_filename || fItem.original_filename || fItem.cover_filename || fItem.uploaded_filename || fItem.filename || 'File'}
                          </span>
                        </div>
                        <span className="text-[11px] text-muted font-medium shrink-0">
                          {formatDateTime(fItem.timestamp)}
                        </span>
                      </div>
                      {fItem.backup_filename && (
                        <p className="text-[10px] text-muted font-mono break-all m-0 bg-muted/20 p-1.5 rounded">
                          Backed up: <span className="text-amber-600">{fItem.backup_filename}</span>
                        </p>
                      )}
                      <p className="text-[10px] text-muted m-0 pt-1">
                        Stage: <span className="font-semibold text-text">{fItem.stage || 'QC'}</span> • Uploaded By: <span className="font-medium text-text">{fItem.user ? useUsersStore.getState().firstNameOf(fItem.user) : 'Unknown'}</span>
                      </p>
                    </div>
                  ))}
                </div>
              )}

              {historyActiveTab === 'status' && (
                <div className="space-y-4">
                  {/* 1. Structured Hold & Support Resolution History */}
                  {historyJob.hold_support_history && Array.isArray(historyJob.hold_support_history) && historyJob.hold_support_history.length > 0 ? (
                    <div className="space-y-3">
                      <div className="flex items-center justify-between gap-2 mb-2 pb-1 border-b border-border/40">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-muted">
                          Hold & Support Tickets ({historyJob.hold_support_history.length})
                        </span>
                        {/* Filter Buttons: Hold and Support */}
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => setDrawerHoldSupportFilter(drawerHoldSupportFilter === 'Hold' ? 'all' : 'Hold')}
                            className={`text-[10px] font-bold px-2 py-0.5 rounded transition-all border ${drawerHoldSupportFilter === 'Hold'
                              ? 'bg-sky-600 text-white border-sky-600 shadow-xs ring-1 ring-sky-400'
                              : 'bg-[#E0F2FE] border-sky-300 text-sky-900 hover:bg-sky-100'
                              }`}
                            title={drawerHoldSupportFilter === 'Hold' ? 'Click to show both Hold and Support' : 'Click to filter Hold only'}
                          >
                            Hold {historyJob.hold_support_history.filter((h: any) => h.type === 'Hold').length > 0 && `(${historyJob.hold_support_history.filter((h: any) => h.type === 'Hold').length})`}
                          </button>
                          <button
                            type="button"
                            onClick={() => setDrawerHoldSupportFilter(drawerHoldSupportFilter === 'Support' ? 'all' : 'Support')}
                            className={`text-[10px] font-bold px-2 py-0.5 rounded transition-all border ${drawerHoldSupportFilter === 'Support'
                              ? 'bg-blue-600 text-white border-blue-600 shadow-xs ring-1 ring-blue-400'
                              : 'bg-[#BFDBFE] border-blue-300 text-blue-900 hover:bg-blue-200'
                              }`}
                            title={drawerHoldSupportFilter === 'Support' ? 'Click to show both Hold and Support' : 'Click to filter Support only'}
                          >
                            Support {historyJob.hold_support_history.filter((h: any) => h.type === 'Support').length > 0 && `(${historyJob.hold_support_history.filter((h: any) => h.type === 'Support').length})`}
                          </button>
                        </div>
                      </div>
                      {[...historyJob.hold_support_history]
                        .filter((record: any) => drawerHoldSupportFilter === 'all' || record.type === drawerHoldSupportFilter)
                        .reverse()
                        .map((record: any, idx: number) => {
                          const isOpen = record.status === 'Open'
                          const isHold = record.type === 'Hold'
                          const isSupport = record.type === 'Support'

                          return (
                            <div
                              key={record.id || idx}
                              className={`bg-background border rounded-lg p-3.5 space-y-3 ${isOpen
                                ? isHold
                                  ? 'border-sky-400 ring-1 ring-sky-300/40'
                                  : 'border-blue-400 ring-1 ring-blue-300/40'
                                : 'border-border'
                                }`}
                            >
                              {/* Header */}
                              <div className="flex items-center justify-between gap-2 border-b border-border/50 pb-2">
                                <div className="flex items-center gap-2">
                                  <span className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded border ${isHold
                                    ? 'bg-[#E0F2FE] border-sky-300 text-sky-900'
                                    : isSupport
                                      ? 'bg-[#BFDBFE] border-blue-300 text-blue-900'
                                      : 'bg-accent border-border text-text'
                                    }`}>
                                    {record.type}
                                  </span>
                                  <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${isOpen
                                    ? 'bg-amber-500/20 text-amber-700 animate-pulse'
                                    : 'bg-emerald-500/15 text-emerald-700'
                                    }`}>
                                    {isOpen ? '● Pending / Open' : '✓ Resolved'}
                                  </span>
                                </div>
                                <span className="text-[11px] font-mono text-muted">
                                  {record.id}
                                </span>
                              </div>

                              {/* Query Reason */}
                              <div className="space-y-1">
                                <p className="text-[11px] font-bold uppercase tracking-wider text-muted m-0">Query / Reason</p>
                                <p className="text-xs text-text leading-relaxed bg-accent/40 p-2.5 rounded border border-border/40 m-0 break-words font-sans">
                                  {record.query_reason}
                                </p>
                                <p className="text-[10px] text-muted m-0 pt-0.5">
                                  Reported by <strong className="text-text/90">{record.created_by || 'Unknown'}</strong> at stage "{record.stage_at_hold || historyJob.current_stage_name}" • {formatDateTime(record.created_at)}
                                </p>
                              </div>

                              {/* Attachments for query */}
                              {record.attachments && Array.isArray(record.attachments) && record.attachments.length > 0 && (
                                <div className="space-y-1.5 pt-1 border-t border-border/40">
                                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted m-0 flex items-center gap-1">
                                    <Paperclip size={11} className="text-amber-500" />
                                    Attached Screenshots / Files ({record.attachments.length})
                                  </p>
                                  <div className="space-y-1.5">
                                    {record.attachments.map((att: any, aIdx: number) => {
                                      const downloadUrl = `/api/v2/bod/jobs/${historyJob.id}/hold-attachments/${record.id}/${encodeURIComponent(att.saved_filename || att.filename)}`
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
                                          className="flex items-center justify-between gap-2 p-2 rounded-lg bg-background border border-border hover:border-amber-500/40 hover:bg-amber-500/5 transition-all group/att"
                                        >
                                          <div className="flex items-center gap-2 min-w-0">
                                            <div className="p-1 rounded bg-muted/20 text-muted group-hover/att:text-amber-600 group-hover/att:bg-amber-500/10 shrink-0">
                                              {isImg ? <ImageIcon size={13} /> : isSheet ? <FileSpreadsheet size={13} /> : <FileText size={13} />}
                                            </div>
                                            <div className="min-w-0">
                                              <p className="text-xs font-medium text-text group-hover/att:text-amber-600 truncate m-0">
                                                {att.filename}
                                              </p>
                                              <p className="text-[10px] text-muted m-0">
                                                {((att.size || 0) / 1024).toFixed(1)} KB
                                              </p>
                                            </div>
                                          </div>
                                          <Download size={13} className="text-muted group-hover/att:text-amber-600 shrink-0" />
                                        </a>
                                      )
                                    })}
                                  </div>
                                </div>
                              )}

                              {/* Resolution Details */}
                              {record.status === 'Resolved' && (
                                <div className="space-y-1 bg-emerald-500/5 p-2.5 rounded border border-emerald-500/20">
                                  <p className="text-[11px] font-bold uppercase tracking-wider text-emerald-600 m-0 flex items-center gap-1">
                                    <CheckCircle size={12} /> Resolution Notes
                                  </p>
                                  <p className="text-xs text-text leading-relaxed m-0 break-words font-sans">
                                    {record.resolution_notes || <span className="text-muted italic">No resolution notes recorded</span>}
                                  </p>
                                  <p className="text-[10px] text-muted m-0 pt-0.5">
                                    Resolved by <strong className="text-text/90">{record.resolved_by || 'Unknown'}</strong> • {formatDateTime(record.resolved_at)}
                                  </p>
                                  {record.resolution_attachments && Array.isArray(record.resolution_attachments) && record.resolution_attachments.length > 0 && (
                                    <div className="space-y-1 pt-1.5 border-t border-emerald-500/20">
                                      <p className="text-[10px] font-bold uppercase tracking-wider text-emerald-600 m-0 flex items-center gap-1">
                                        <Paperclip size={11} /> Resolution Attachments ({record.resolution_attachments.length})
                                      </p>
                                      <div className="space-y-1">
                                        {record.resolution_attachments.map((att: any, aIdx: number) => {
                                          const downloadUrl = `/api/v2/bod/jobs/${historyJob.id}/hold-attachments/${record.id}/${encodeURIComponent(att.saved_filename || att.filename)}`
                                          const ext = (att.filename || '').split('.').pop()?.toLowerCase()
                                          const isViewable = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'pdf', 'txt'].includes(ext)
                                          return (
                                            <a
                                              key={aIdx}
                                              href={downloadUrl}
                                              target="_blank"
                                              rel="noopener noreferrer"
                                              {...(!isViewable ? { download: att.filename } : {})}
                                              className="flex items-center justify-between gap-2 p-1.5 rounded bg-background border border-emerald-500/20 hover:border-emerald-500/40 text-xs transition-all"
                                            >
                                              <span className="truncate text-[11px] font-medium text-text">{att.filename}</span>
                                              <Download size={12} className="text-muted shrink-0" />
                                            </a>
                                          )
                                        })}
                                      </div>
                                    </div>
                                  )}
                                </div>
                              )}
                            </div>
                          )
                        })}
                    </div>
                  ) : null}

                  {/* 2. Timeline fallback / Status transitions */}
                  {/* {historyJob.due_date_history && Array.isArray(historyJob.due_date_history) && historyJob.due_date_history.some((h: any) => h.field === 'Status' || (h.changes && h.changes.some((c: any) => c.field === 'Status'))) && (
                    <div className="space-y-2 pt-2">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-muted block">
                        Status Change Activity Log
                      </span>
                      {[...historyJob.due_date_history]
                        .filter((h: any) => h.field === 'Status' || (h.changes && h.changes.some((c: any) => c.field === 'Status')))
                        .reverse()
                        .map((historyItem: any, idx: number) => (
                          <div key={idx} className="bg-background border border-border rounded-xl p-3.5 space-y-2">
                            <div className="flex items-center justify-between">
                              <span className="text-xs font-bold text-text">Status Change</span>
                              <span className="text-[11px] text-muted font-medium">
                                {formatDateTime(historyItem.timestamp)}
                              </span>
                            </div>
                            <div className="space-y-1 pt-1 border-t border-border/50">
                              {historyItem.changes ? (
                                historyItem.changes.filter((c: any) => c.field === 'Status').map((change: any, cIdx: number) => (
                                  <div key={cIdx} className="flex flex-wrap items-center gap-1.5 text-xs">
                                    <span className="text-muted line-through text-[11px]">{String(change.old)}</span>
                                    <span className="text-muted text-[10px]">→</span>
                                    <span className="font-semibold text-primary text-[11px]">{String(change.new)}</span>
                                  </div>
                                ))
                              ) : (
                                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                                  <span className="text-muted line-through text-[11px]">{String(historyItem.old_value)}</span>
                                  <span className="text-muted text-[10px]">→</span>
                                  <span className="font-semibold text-primary text-[11px]">{String(historyItem.new_value)}</span>
                                </div>
                              )}
                            </div>
                            {historyItem.reason && (
                              <p className="text-xs text-text/80 m-0 break-words bg-muted/20 p-2 rounded-lg">
                                <span className="text-muted font-medium">Reason / Note:</span> {historyItem.reason}
                              </p>
                            )}
                            <p className="text-[10px] text-muted m-0">
                              Changed By: <span className="font-medium text-text">{historyItem.changed_by || 'Unknown'}</span>
                            </p>
                          </div>
                        ))}
                    </div>
                  )} */}
                </div>
              )}

              {historyActiveTab === 'all_files' && (() => {
                const inputFiles = [
                  historyJob.pdf_filename ? { label: 'Source PDF', tag: 'Inputs', name: historyJob.pdf_filename, url: `/api/v2/bod/jobs/${historyJob.id}/download-pdf` } : null,
                  historyJob.cover_filename ? { label: 'Cover Image', tag: 'Inputs', name: historyJob.cover_filename, url: `/api/v2/bod/jobs/${historyJob.id}/download-cover` } : null,
                ].filter(Boolean) as { label: string; tag: string; name: string; url: string }[]

                const outputFiles = [
                  historyJob.epub_filename ? { label: 'EPUB', tag: 'Output', name: historyJob.epub_filename, url: `/api/v2/bod/jobs/${historyJob.id}/download-epub` } : null,
                  historyJob.ace_report_filename ? { label: 'ACE Report', tag: 'Output', name: historyJob.ace_report_filename, url: `/api/v2/bod/jobs/${historyJob.id}/download-ace` } : null,
                  historyJob.css_report_filename ? { label: 'CSS Report', tag: 'Output', name: historyJob.css_report_filename, url: `/api/v2/bod/jobs/${historyJob.id}/download-css-report` } : null,
                  historyJob.epubcheck_report_filename ? { label: 'EPUBCheck / Log', tag: 'Output', name: historyJob.epubcheck_report_filename, url: `/api/v2/bod/jobs/${historyJob.id}/download-epubcheck` } : null,
                  { label: 'History CSV', tag: 'Output', name: 'history.csv', url: `/api/v2/bod/jobs/${historyJob.id}/download-history-csv` },
                  { label: 'Package ZIP', tag: 'Output', name: `${historyJob.project_name || historyJob.id}.zip`, url: `/api/v2/bod/jobs/${historyJob.id}/download-source-zip` },
                ].filter(Boolean) as { label: string; tag: string; name: string; url: string }[]

                return (
                  <div className="space-y-4">
                    <div className="space-y-2">
                      <div className="flex items-center gap-2">
                        <span className="px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-blue-500/10 text-blue-600 border border-blue-500/20">
                          Inputs
                        </span>
                      </div>
                      {inputFiles.length === 0 ? (
                        <p className="text-xs text-muted italic m-0">No input files available.</p>
                      ) : (
                        <div className="space-y-1.5">
                          {inputFiles.map((f, idx) => (
                            <a
                              key={idx}
                              href={f.url}
                              download={f.name}
                              className="flex items-center justify-between gap-2 p-2.5 rounded-lg bg-background border border-border hover:border-primary/50 text-xs text-text no-underline transition-colors"
                            >
                              <div className="min-w-0">
                                <span className="text-[10px] font-bold uppercase text-blue-600 block">{f.label}</span>
                                <span className="font-medium truncate block max-w-[260px]">{f.name}</span>
                              </div>
                              <Download size={14} className="text-muted shrink-0" />
                            </a>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="space-y-2 pt-2 border-t border-border/50">
                      <div className="flex items-center gap-2">
                        <span className="px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-emerald-500/10 text-emerald-600 border border-emerald-500/20">
                          Output
                        </span>
                      </div>
                      <div className="space-y-1.5">
                        {outputFiles.map((f, idx) => (
                          <a
                            key={idx}
                            href={f.url}
                            download={f.name}
                            className="flex items-center justify-between gap-2 p-2.5 rounded-lg bg-background border border-border hover:border-primary/50 text-xs text-text no-underline transition-colors"
                          >
                            <div className="min-w-0">
                              <span className="text-[10px] font-bold uppercase text-emerald-600 block">{f.label}</span>
                              <span className="font-medium truncate block max-w-[260px]">{f.name}</span>
                            </div>
                            <Download size={14} className="text-muted shrink-0" />
                          </a>
                        ))}
                      </div>
                    </div>
                  </div>
                )
              })()}

              {historyActiveTab === 'reopen' && (
                <div className="space-y-3">
                  {historyJob.reopen_history && Array.isArray(historyJob.reopen_history) && historyJob.reopen_history.length > 0 ? (
                    <div className="space-y-3">
                      <div className="flex items-center justify-between gap-2 mb-2 pb-1 border-b border-border/40">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-muted flex items-center gap-1.5">
                          <RotateCcw size={12} className="text-rose-500" />
                          Reopen ({historyJob.reopen_history.length})
                        </span>
                        <span className="text-[10px] text-muted font-medium">
                          Current Revision: <strong className="text-rose-600 font-mono">{historyJob.revision || 'R0'}</strong>
                        </span>
                      </div>

                      {[...historyJob.reopen_history].reverse().map((record: any, idx: number) => (
                        <div
                          key={idx}
                          className="bg-background border border-rose-500/30 rounded-xl p-3.5 space-y-3 ring-1 ring-rose-500/10 shadow-xs"
                        >
                          <div className="flex items-center justify-between gap-2 border-b border-border/50 pb-2">
                            <div className="flex items-center gap-2">
                              <span className="text-[11px] font-bold font-mono px-2 py-0.5 rounded bg-rose-500/15 border border-rose-500/40 text-rose-600">
                                {record.revision}
                              </span>
                              <span className="text-[10px] font-semibold text-muted">
                                Current Stage: <strong className="text-text">{historyJob.current_stage_name || 'QC'} {historyJob.status === 'Hold' ? '(Hold)' : historyJob.status === 'Support' ? '(Support)' : historyJob.current_assignee ? '(In Progress)' : '(Yet to Start)'}</strong>
                              </span>
                            </div>
                            <span className="text-[10px] text-muted">
                              {formatDateTime(record.reopened_at)}
                            </span>
                          </div>

                          {record.points && Array.isArray(record.points) && record.points.length > 0 ? (
                            <div className="space-y-2">
                              <div className="flex items-center justify-between">
                                <p className="text-[10px] font-bold uppercase tracking-wider text-muted m-0">
                                  Revise Points ({record.points.filter((p: any) => p.status === 'fixed').length} / {record.points.length} Fixed)
                                </p>
                                <p className="text-[10px] text-muted m-0">
                                  Reopened by <strong className="text-text/90">{record.reopened_by || 'Unknown'}</strong>
                                  {record.previous_stage ? ` from stage "${record.previous_stage}"` : ''}
                                </p>
                              </div>
                              <div className="space-y-1.5">
                                {record.points.map((pt: any, ptIdx: number) => (
                                  <div key={pt.id || ptIdx} className="p-2.5 rounded-lg border border-border/50 bg-card text-xs space-y-1.5">
                                    <div className="flex items-center gap-1.5">
                                      <span className="font-bold text-text">#{ptIdx + 1}</span>
                                      <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${pt.status === 'fixed' ? 'bg-emerald-500/15 text-emerald-600' : 'bg-amber-500/15 text-amber-600'}`}>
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
                                        Fixed by {pt.fixed_by} {pt.fixed_at ? `on ${formatDateTime(pt.fixed_at)}` : ''}
                                      </p>
                                    )}
                                    {Array.isArray(pt.attachments) && pt.attachments.length > 0 && (
                                      <div className="flex flex-wrap gap-1.5 pt-1 border-t border-border/30">
                                        {pt.attachments.map((att: any, aIdx: number) => (
                                          <a
                                            key={aIdx}
                                            href={`/api/v2/bod/jobs/${historyJob.id}/reopen-attachments/${record.revision}/${encodeURIComponent(att.saved_filename || att.filename)}`}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="inline-flex items-center gap-1 px-2 py-1 rounded bg-background border border-border/60 hover:border-primary/50 text-[11px] text-text no-underline"
                                          >
                                            <Paperclip size={10} className="text-rose-500 shrink-0" />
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
                              <p className="text-[11px] font-bold uppercase tracking-wider text-muted m-0">Correction / Reason</p>
                              <p className="text-xs text-text leading-relaxed bg-accent/40 p-2.5 rounded border border-border/40 m-0 break-words font-sans">
                                {record.reason}
                              </p>
                              <p className="text-[10px] text-muted m-0 pt-0.5">
                                Reopened by <strong className="text-text/90">{record.reopened_by || 'Unknown'}</strong>
                                {record.previous_stage ? ` from stage "${record.previous_stage}"` : ''}
                              </p>
                            </div>
                          )}

                          {/* Attached Files (only when no structured points) */}
                          {(!record.points || record.points.length === 0) && record.attachments && Array.isArray(record.attachments) && record.attachments.length > 0 && (
                            <div className="space-y-1.5 pt-1 border-t border-border/40">
                              <p className="text-[10px] font-bold uppercase tracking-wider text-muted m-0 flex items-center gap-1">
                                <Paperclip size={11} className="text-rose-500" />
                                Attached Files ({record.attachments.length})
                              </p>
                              <div className="space-y-1.5">
                                {record.attachments.map((att: any, aIdx: number) => {
                                  const rev = record.revision
                                  const downloadUrl = `/api/v2/bod/jobs/${historyJob.id}/reopen-attachments/${rev}/${encodeURIComponent(att.saved_filename || att.filename)}`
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
                                      className="flex items-center justify-between gap-2 p-2 rounded-lg bg-background border border-border hover:border-rose-500/40 hover:bg-rose-500/5 transition-all group/att"
                                    >
                                      <div className="flex items-center gap-2 min-w-0">
                                        <div className="p-1 rounded bg-muted/20 text-muted group-hover/att:text-rose-600 group-hover/att:bg-rose-500/10 shrink-0">
                                          {isImg ? <ImageIcon size={13} /> : isSheet ? <FileSpreadsheet size={13} /> : <FileText size={13} />}
                                        </div>
                                        <div className="min-w-0">
                                          <p className="text-xs font-medium text-text group-hover/att:text-rose-600 truncate m-0">
                                            {att.filename}
                                          </p>
                                          {att.size ? (
                                            <p className="text-[10px] text-muted m-0">
                                              {(att.size / 1024).toFixed(1)} KB
                                            </p>
                                          ) : null}
                                        </div>
                                      </div>
                                      <Download size={13} className="text-muted group-hover/att:text-rose-600 shrink-0 mr-1" />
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
                      No reopen history recorded yet for this job.
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
      {showIgnoreAnalysisModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <div className="bg-card border border-border rounded-xl shadow-xl w-full max-w-5xl max-h-[85vh] flex flex-col overflow-hidden">
            <div className="px-5 py-3.5 border-b border-border flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-text m-0">Ignore Analysis — Consolidated Report</h3>
                <p className="text-xs text-muted m-0 mt-0.5">Ignored epub_validator messages for dispatched jobs by dispatch date</p>
              </div>
              <button
                onClick={() => setShowIgnoreAnalysisModal(false)}
                className="text-muted hover:text-text p-1 rounded"
              >
                <XCircle size={18} />
              </button>
            </div>
            <div className="px-5 py-3 border-b border-border bg-background/50 flex flex-wrap items-end gap-3">
              <div>
                <label className="block text-[11px] font-semibold text-muted mb-1">Dispatch Start Date</label>
                <input
                  type="date"
                  value={ignoreStartDate}
                  onChange={(e) => setIgnoreStartDate(e.target.value)}
                  className="px-2.5 py-1.5 text-xs rounded border border-border bg-card text-text"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-muted mb-1">Dispatch End Date</label>
                <input
                  type="date"
                  value={ignoreEndDate}
                  onChange={(e) => setIgnoreEndDate(e.target.value)}
                  className="px-2.5 py-1.5 text-xs rounded border border-border bg-card text-text"
                />
              </div>
              <Button
                size="sm"
                onClick={() => fetchIgnoreAnalysisReport(ignoreStartDate, ignoreEndDate)}
                disabled={loadingIgnoreReport}
              >
                {loadingIgnoreReport ? 'Loading...' : 'Load Report'}
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  setIgnoreStartDate('')
                  setIgnoreEndDate('')
                  fetchIgnoreAnalysisReport('', '')
                }}
                disabled={loadingIgnoreReport}
              >
                Show All
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => downloadIgnoreAnalysisCsv(ignoreStartDate, ignoreEndDate)}
                leftIcon={<Download size={13} />}
              >
                Download CSV
              </Button>
            </div>
            <div className="p-4 overflow-auto flex-1">
              {loadingIgnoreReport ? (
                <div className="text-xs text-muted py-8 text-center">Loading ignored issues...</div>
              ) : ignoreReportItems.length === 0 ? (
                <div className="text-xs text-muted py-8 text-center">No ignored issues found for the selected dispatch date range.</div>
              ) : (
                <table className="w-full text-xs border-collapse border border-border">
                  <thead>
                    <tr className="bg-muted/30">
                      <th className="px-2.5 py-2 text-left border border-border">ISBN</th>
                      <th className="px-2.5 py-2 text-left border border-border">Title</th>
                      <th className="px-2.5 py-2 text-left border border-border">Stage</th>
                      <th className="px-2.5 py-2 text-left border border-border">Rule ID</th>
                      <th className="px-2.5 py-2 text-left border border-border">File</th>
                      <th className="px-2.5 py-2 text-center border border-border">Line</th>
                      <th className="px-2.5 py-2 text-left border border-border">Snippet</th>
                      <th className="px-2.5 py-2 text-left border border-border">Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ignoreReportItems.map((item, idx) => (
                      <tr key={idx} className="border-b border-border/60">
                        <td className="px-2.5 py-1.5 border border-border whitespace-nowrap">{item.isbn || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border max-w-[180px] truncate" title={item.title || ''}>{item.title || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border whitespace-nowrap">{item.stage || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border font-mono whitespace-nowrap">{item.rule_id || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border max-w-[160px] truncate" title={item.file_name || ''}>{item.file_name || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border text-center">{item.line_number ?? '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border max-w-[160px] truncate font-mono" title={item.snippet || ''}>{item.snippet || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border">{item.reason || '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}
      {showDownloadPdfsModal && (() => {
        const jobAnalysisList = jobs.filter(
          j =>
            j.current_stage_name === 'Job Analysis' &&
            !isJobCompleted(j) &&
            j.status !== 'Suspended' &&
            j.status !== 'Hold' &&
            Boolean(j.current_assignee) &&
            Boolean(viewer) &&
            (String(j.current_assignee) === String(viewer?.username || '') ||
              String(j.current_assignee) === String(viewer?.id || ''))
        )
        const allSelected = jobAnalysisList.length > 0 && jobAnalysisList.every(j => modalPdfJobIds.includes(j.id))
        return (
          <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="bg-card border border-border rounded-xl shadow-xl w-full max-w-2xl max-h-[80vh] flex flex-col">
              <div className="px-4 py-3 border-b border-border flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-bold text-text">Download Job Analysis PDFs</h3>
                  <p className="text-xs text-muted">Select jobs to package their source PDFs into a ZIP archive</p>
                </div>
                <button
                  onClick={() => setShowDownloadPdfsModal(false)}
                  className="text-muted hover:text-text p-1 rounded-md"
                >
                  <X size={16} />
                </button>
              </div>
              <div className="px-4 py-2 border-b border-border/60 flex items-center justify-between bg-muted/20">
                <label className="flex items-center gap-2 text-xs font-semibold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={() => {
                      if (allSelected) setModalPdfJobIds([])
                      else setModalPdfJobIds(jobAnalysisList.map(j => j.id))
                    }}
                    className="w-3.5 h-3.5 rounded border-border"
                  />
                  Select All ({jobAnalysisList.length})
                </label>
                <span className="text-xs text-muted">{modalPdfJobIds.length} selected</span>
              </div>
              <div className="flex-1 overflow-y-auto divide-y divide-border/60">
                {jobAnalysisList.map(j => (
                  <label key={j.id} className="px-4 py-2.5 flex items-center gap-3 hover:bg-accent/30 cursor-pointer text-xs">
                    <input
                      type="checkbox"
                      checked={modalPdfJobIds.includes(j.id)}
                      onChange={() =>
                        setModalPdfJobIds(prev =>
                          prev.includes(j.id) ? prev.filter(id => id !== j.id) : [...prev, j.id]
                        )
                      }
                      className="w-3.5 h-3.5 rounded border-border shrink-0"
                    />
                    <span className="font-mono font-semibold text-text w-28 shrink-0">{j.isbn || j.project_name}</span>
                    <span className="truncate flex-1 text-text/90">{j.title || '-'}</span>
                    <span className="text-muted w-28 truncate shrink-0">
                      {j.current_assignee ? getUserDisplayName(j.current_assignee) : 'Unassigned'}
                    </span>
                    <span className="text-muted shrink-0">{j.pdf_page_count ? `${j.pdf_page_count} pp` : '-'}</span>
                  </label>
                ))}
              </div>
              <div className="px-4 py-3 border-t border-border flex items-center justify-end gap-2">
                <Button variant="outline" size="sm" onClick={() => setShowDownloadPdfsModal(false)}>
                  Cancel
                </Button>
                <Button
                  size="sm"
                  disabled={modalPdfJobIds.length === 0 || isDownloadingPdfs}
                  onClick={async () => {
                    setIsDownloadingPdfs(true)
                    try {
                      const res = await api.post(
                        '/bod/jobs/bulk-download-pdfs',
                        { job_ids: modalPdfJobIds },
                        { responseType: 'blob' }
                      )
                      const url = window.URL.createObjectURL(new Blob([res.data], { type: 'application/zip' }))
                      const link = document.createElement('a')
                      link.href = url
                      link.setAttribute('download', 'bod_selected_pdfs.zip')
                      document.body.appendChild(link)
                      link.click()
                      link.remove()
                      setTimeout(() => window.URL.revokeObjectURL(url), 1000)
                      toast.success(`Downloaded PDFs for ${modalPdfJobIds.length} job(s)`)
                      setShowDownloadPdfsModal(false)
                    } catch (err: any) {
                      toast.error(getApiErrorMessage(err, 'Failed to download PDFs'))
                    } finally {
                      setIsDownloadingPdfs(false)
                    }
                  }}
                  leftIcon={isDownloadingPdfs ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
                >
                  {isDownloadingPdfs ? 'Downloading...' : `Download PDFs (${modalPdfJobIds.length})`}
                </Button>
              </div>
            </div>
          </div>
        )
      })()}
    </div >
  )
}
