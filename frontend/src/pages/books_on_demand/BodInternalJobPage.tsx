import React, { useState, useEffect } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { ArrowLeft, Download, Upload, ArrowRight, User, CheckCircle2, Clock, Layers, Calendar, XCircle, CheckCircle, Loader2, FileText, Edit3, Check, Send, ExternalLink, Zap, Eye, FileSpreadsheet, X, Image as ImageIcon, PauseCircle, HelpCircle, AlertTriangle, RotateCcw, Paperclip, File, Info } from 'lucide-react'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useRBAC } from '@/hooks/useRBAC'
import { usersApi } from '@/api/users'
import { Button } from '@/components/ui/Button'
import { Dropdown } from '@/components/ui/Dropdown'
import { toast } from '@/store/useToastStore'
import api, { getApiErrorMessage } from '@/api/client'
import { formatDateTime as fmtUtcDateTime, formatDate, formatLocalYmd, parseUtcDate } from '@/utils/dateUtils'
import {
  calculateDefaultBodDueDate,
  getChronologicalStageTimeline as buildChronologicalStageTimeline,
  resolveBodJobEisbn,
} from './bodTimelineUtils'
import { useUsersStore } from '@/stores/usersStore'
import { useSessionStore } from '@/stores/sessionStore'

// Hold & support record type for default queries raised when a job leaves Job Analysis (matches backend config)
const BOD_AUTO_QUERY_TYPE = 'Query'

// Query number from a default query key (Q15 -> 15); null for other tickets.
// Keyed on query_key, so a query that was sent to the customer (now type Hold) keeps its place.
const bodQueryNumber = (record: any): number | null => {
  if (!record?.query_key) return null
  const n = parseInt(String(record.query_key).replace(/\D/g, ''), 10)
  return Number.isNaN(n) ? null : n
}

export const BOD_LANGUAGES = [
  'English',
  'German',
  'French',
  'Danish',
  'Swedish',
  'Finnish',
  'Italian',
  'Spanish',
  'Portuguese',
  'Norwegian',
  'Dutch',
  'Catalan',
  'Valencian',
]

export function BodInternalJobPage() {
  const { jobId } = useParams()
  const navigate = useNavigate()
  const { isAdmin } = useRBAC()
  const [editingQueryIdx, setEditingQueryIdx] = useState<number | null>(null)
  const [editingQueryText, setEditingQueryText] = useState('')
  const [editingQueryFiles, setEditingQueryFiles] = useState<File[]>([])
  const [removedAttachments, setRemovedAttachments] = useState<string[]>([])
  const [savingQueryEdit, setSavingQueryEdit] = useState(false)

  const handleSaveOpenQuery = async (record: any) => {
    if (!job || !editingQueryText.trim()) return
    const rawHistory = Array.isArray(job.hold_support_history) ? job.hold_support_history : []
    const realIndex = rawHistory.findIndex((r: any) => {
      if (record?.id && r?.id) return r.id === record.id
      return r?.created_at === record?.created_at && r?.notes === record?.notes
    })
    if (realIndex < 0) {
      toast.error('Query record not found')
      return
    }
    setSavingQueryEdit(true)
    try {
      const formData = new FormData()
      formData.append('notes', editingQueryText.trim())
      if (removedAttachments.length > 0) {
        formData.append('removed_attachments', JSON.stringify(removedAttachments))
      }
      editingQueryFiles.forEach((f) => formData.append('files', f))
      await api.patch(`/bod/jobs/${job.id}/hold-support/${realIndex}`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      toast.success('Open query updated')
      setEditingQueryIdx(null)
      setEditingQueryText('')
      setEditingQueryFiles([])
      setRemovedAttachments([])
      fetchJob()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to update query')
    } finally {
      setSavingQueryEdit(false)
    }
  }
  const viewer = useSessionStore(s => s.viewer)

  const [job, setJob] = useState<any>(null)
  const [reviseFixNotes, setReviseFixNotes] = useState<Record<string, string>>({})
  const [reviseFixCategories, setReviseFixCategories] = useState<Record<string, string>>({})

  useDocumentTitle("Inkflow - Books on Demand")
  const [users, setUsers] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [isAdvancing, setIsAdvancing] = useState(false)
  const [isEmailingCustomer, setIsEmailingCustomer] = useState(false)
  // Team's finding per query (typed before Ask Customer), keyed by query id
  const [findingDrafts, setFindingDrafts] = useState<Record<string, string>>({})
  const [isSavingFinding, setIsSavingFinding] = useState(false)
  const [isUploading, setIsUploading] = useState(false)
  const [isUploadingCover, setIsUploadingCover] = useState(false)
  const [isOpeningValidator, setIsOpeningValidator] = useState(false)
  const [activeTab, setActiveTab] = useState<'stage' | 'assignment' | 'duedate' | 'priority' | 'files' | 'status' | 'reopen' | 'delivery_notes'>('stage')
  const [holdSupportFilter, setHoldSupportFilter] = useState<'all' | 'Hold' | 'Support' | 'Query'>('all')
  const [holdStatusFilter, setHoldStatusFilter] = useState<'all' | 'Open' | 'Resolved'>('all')
  // Auto-raised BOD queries: which one is being resolved and its resolution notes
  const [resolvingQueryId, setResolvingQueryId] = useState<string | null>(null)
  const [queryResolutionText, setQueryResolutionText] = useState('')
  const [isResolvingQuery, setIsResolvingQuery] = useState(false)
  // Open-queries popup: visibility, the row in Ask Customer mode, and its message to the customer
  const [showQueriesModal, setShowQueriesModal] = useState(false)
  // Popup summary filter: which group of queries the table shows
  // Summary card filter: one group at a time
  const [queryPopupFilter, setQueryPopupFilter] = useState<'all' | 'notSent' | 'waiting' | 'resolved'>('all')
  const [askCustomerQueryId, setAskCustomerQueryId] = useState<string | null>(null)
  const [askCustomerMessage, setAskCustomerMessage] = useState('')
  // Popup rows: which sent query shows its message, and which query is being resolved with the customer's reply
  const [expandedSentQueryId, setExpandedSentQueryId] = useState<string | null>(null)
  const [expandedResolvedQueryId, setExpandedResolvedQueryId] = useState<string | null>(null)
  // Popup: show the notes of every resolved query at once
  const [showAllResolvedNotes, setShowAllResolvedNotes] = useState(false)
  // Popup: show the message sent to the customer for every sent query at once
  const [showAllSentMessages, setShowAllSentMessages] = useState(false)
  const [resolveReplyQueryId, setResolveReplyQueryId] = useState<string | null>(null)
  const [resolveReplyText, setResolveReplyText] = useState('')
  const [isSubmittingAskCustomer, setIsSubmittingAskCustomer] = useState(false)
  const [aceFile, setAceFile] = useState<File | null>(null)
  const [epubcheckFile, setEpubcheckFile] = useState<File | null>(null)
  const [isUploadingReports, setIsUploadingReports] = useState(false)
  const [isDownloadingSourceZip, setIsDownloadingSourceZip] = useState(false)
  const [showMissingCoverModal, setShowMissingCoverModal] = useState(false)

  // Reopen Modal State
  const [showReopenModal, setShowReopenModal] = useState(false)
  const [reopenPoints, setReopenPoints] = useState<{ description: string; files: File[]; draftAttachments?: { filename: string; saved_filename: string }[] }[]>([
    { description: '', files: [], draftAttachments: [] },
  ])
  const [isSubmittingReopen, setIsSubmittingReopen] = useState(false)

  // Suspend Modal State
  const [showSuspendModal, setShowSuspendModal] = useState(false)
  const [suspendReason, setSuspendReason] = useState('')
  const [isSuspending, setIsSuspending] = useState(false)

  const handleRevokeSuspend = async () => {
    setIsSuspending(true)
    try {
      await api.post(`/bod/jobs/${job.id}/revoke-suspend`)
      toast.success('Suspension revoked — job is back to Job Analysis')
      navigate('/bod/internal')
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to revoke suspension'))
    } finally {
      setIsSuspending(false)
    }
  }

  const handleConfirmSuspend = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!suspendReason.trim()) {
      toast.error('Please enter a reason for suspending this job')
      return
    }
    setIsSuspending(true)
    try {
      await api.post(`/bod/jobs/${job.id}/suspend`, { reason: suspendReason.trim() })
      toast.success('Job marked as Suspended')
      setShowSuspendModal(false)
      setSuspendReason('')
      navigate('/bod/internal')
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to suspend job'))
    } finally {
      setIsSuspending(false)
    }
  }

  // Hold / Support Modal State
  const [showHoldSupportModal, setShowHoldSupportModal] = useState(false)
  const [holdSupportType, setHoldSupportType] = useState<'Hold' | 'Support' | 'Active'>('Hold')
  const [holdSupportDescription, setHoldSupportDescription] = useState('')
  const [holdSupportFiles, setHoldSupportFiles] = useState<File[]>([])
  const [isSubmittingHoldSupport, setIsSubmittingHoldSupport] = useState(false)

  const [showQCModal, setShowQCModal] = useState(false)
  const [qcChecks, setQcChecks] = useState({
    ace: false,
    epubCheck: false,
    manualQC: false
  })

  // Build chronological sequence of stage events (without artificial grouping, preserving full cycle progression)
  const getChronologicalStageTimeline = (jobObj: any) => {
    if (!jobObj) return []
    const isJobDone = jobObj.status === 'Completed' || jobObj.current_stage_name === 'Archive'
    return buildChronologicalStageTimeline(jobObj, isJobDone)
  }

  const formatDateTime = (dateStr: string | null) => {
    return fmtUtcDateTime(dateStr)
  }

  const fetchJob = async () => {
    try {
      const { data } = await api.get(`/bod/jobs/${jobId}`)
      setJob(data)
    } catch (err) {
      console.error('Failed to fetch job', err)
      toast.error('Failed to load job details')
      navigate('/bod/internal')
    } finally {
      setLoading(false)
    }
  }

  const fetchUsers = async () => {
    try {
      const uList = await usersApi.list()
      setUsers(uList)
    } catch (err) {
      console.error('Failed to fetch users', err)
    }
  }

  useEffect(() => {
    fetchJob()
    fetchUsers()
    const timer = setInterval(() => {
      fetchJob()
    }, 5000)
    return () => clearInterval(timer)
  }, [jobId])

  const advanceStage = async () => {
    if (!job) return
    setIsAdvancing(true)

    // If in QC stage, we must upload the reports first
    if (job.current_stage_name === 'QC') {
      try {
        setIsUploadingReports(true)
        const formData = new FormData()
        if (aceFile) formData.append('ace_report', aceFile)
        if (epubcheckFile) formData.append('epubcheck_report', epubcheckFile)

        await api.post(`/bod/jobs/${job.id}/upload-qc-reports`, formData, {
          headers: { 'Content-Type': 'multipart/form-data' }
        })
      } catch (err: any) {
        console.error("Failed to upload reports", err)
        toast.error(getApiErrorMessage(err, "Failed to upload QC reports."))
        setIsAdvancing(false)
        return // Stop execution if validation or upload fails
      } finally {
        setIsUploadingReports(false)
      }
    }

    try {
      await api.post(`/bod/jobs/${jobId}/advance`)
      toast.success("QC completed. Job moved to Ready to Dispatch.")
      setShowQCModal(false)
      navigate('/bod/internal')
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to advance stage"))
    } finally {
      setIsAdvancing(false)
    }
  }

  const [isDispatching, setIsDispatching] = useState(false)
  const [isManualDispatching, setIsManualDispatching] = useState(false)
  const [showCsvInfoModal, setShowCsvInfoModal] = useState(false)
  const [showIgnoredErrorsModal, setShowIgnoredErrorsModal] = useState(false)
  const [ignoredErrorsItems, setIgnoredErrorsItems] = useState<any[]>([])
  const [loadingIgnoredErrors, setLoadingIgnoredErrors] = useState(false)

  const openIgnoredErrorsModal = async () => {
    setShowIgnoredErrorsModal(true)
    setLoadingIgnoredErrors(true)
    try {
      const { data } = await api.get(`/bod/jobs/${jobId}/ignored-issues`)
      setIgnoredErrorsItems(data?.items || [])
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to load ignored errors"))
    } finally {
      setLoadingIgnoredErrors(false)
    }
  }

  const downloadSourceCsv = async () => {
    if (!job) return
    try {
      const response = await api.get(`/bod/jobs/${jobId}/download-source-csv`, { responseType: 'blob' })
      const disposition = response.headers?.['content-disposition'] as string | undefined
      const match = disposition?.match(/filename[^;=\n]*=((['"]).*?\2|[^;\n]*)/)
      const filename = match?.[1]?.replace(/['"]/g, '') || job.source_csv_filename || `${job.isbn || job.project_name || `job_${jobId}`}.csv`
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', filename)
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to download source CSV"))
    }
  }

  const dispatchJob = async () => {
    if (!job) return
    setIsDispatching(true)
    try {
      await api.post(`/bod/jobs/${jobId}/dispatch`, {
        dispatched_by: viewer?.username || undefined
      })
      toast.success("Job dispatched successfully and uploaded to FTP!")
      fetchJob()
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to dispatch job to FTP"))
    } finally {
      setIsDispatching(false)
    }
  }

  const manualDispatchJob = async () => {
    if (!job) return
    setIsManualDispatching(true)
    try {
      const response = await api.post(
        `/bod/jobs/${jobId}/manual-dispatch`,
        { dispatched_by: viewer?.username || undefined },
        { responseType: 'blob' }
      )
      const disposition = response.headers?.['content-disposition'] as string | undefined
      const match = disposition?.match(/filename[^;=\n]*=((['"]).*?\2|[^;\n]*)/)
      const filename = match?.[1]?.replace(/['"]/g, '') || `${job.isbn || job.project_name || `job_${jobId}`}_dispatch.zip`

      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', filename)
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)

      toast.success("Manual dispatch completed! Dispatch package downloaded.")
      fetchJob()
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to complete manual dispatch"))
    } finally {
      setIsManualDispatching(false)
    }
  }

  const openInEpubValidator = async () => {
    if (!job) return
    if (!job.epub_filename) {
      toast.error("No processed EPUB found. Please upload or produce an EPUB first.")
      return
    }

    setIsOpeningValidator(true)
    try {
      const { data } = await api.post(`/bod/jobs/${job.id}/sync-validator`)
      toast.success("Opening in EPUB Validator...")
      const projectId = data.project_id || data.project?.id || data.folder_name
      navigate(`/post-production/epub-validator/${projectId}?from=bod&bodJobId=${job.id}`)
    } catch (err: any) {
      console.error("Failed to sync to EPUB Validator", err)
      toast.error(getApiErrorMessage(err, "Failed to open in EPUB Validator"))
    } finally {
      setIsOpeningValidator(false)
    }
  }

  const proceedToJobAnalysis = async () => {
    if (!job) return
    setIsAdvancing(true)
    try {
      await api.post(`/bod/jobs/${jobId}/advance`)
      toast.success("Job moved to Job Analysis stage")
      fetchJob()
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to proceed to Job Analysis"))
    } finally {
      setIsAdvancing(false)
    }
  }

  const proceedToProduction = async () => {
    if (!job) return
    setIsAdvancing(true)
    try {
      await api.post(`/bod/jobs/${jobId}/advance`)
      toast.success("Job moved to Production stage")
      navigate('/bod/internal')
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to proceed to Production"))
      setIsAdvancing(false)
    }
  }

  const assignUser = async (username: string) => {
    if (!job) return
    try {
      await api.post(`/bod/jobs/${job.id}/assign`, { user_id: username || null })
      toast.success(username ? "User assigned" : "User unassigned")
      fetchJob()
    } catch (err) {
      toast.error("Failed to assign user")
    }
  }

  // Job Analysis Step State & Handlers
  const [isEditingAnalysis, setIsEditingAnalysis] = useState(false)
  const [isSavingAnalysis, setIsSavingAnalysis] = useState(false)
  const [analysisPages, setAnalysisPages] = useState<number | string>('')
  const [analysisEisbn, setAnalysisEisbn] = useState<string>('')
  const [analysisTitle, setAnalysisTitle] = useState<string>('')
  const [analysisType, setAnalysisType] = useState<string>('Text PDF')
  const [analysisLanguage, setAnalysisLanguage] = useState<string>('English')
  const [analysisComplexity, setAnalysisComplexity] = useState<string>('')
  const [analysisDueDate, setAnalysisDueDate] = useState<string>('')
  const [analysisReason, setAnalysisReason] = useState<string>('')

  const calculateDefaultDueDate = (type: string, baseDate?: string | Date) => {
    return calculateDefaultBodDueDate(type, baseDate)
  }

  const startEditingAnalysis = () => {
    if (!job) return
    setAnalysisPages(job.pdf_page_count ?? '')
    setAnalysisEisbn(job.eisbn || '')
    setAnalysisTitle(job.title || '')
    setAnalysisType(job.pdf_type || 'Text PDF')
    setAnalysisLanguage(job.pdf_language || 'English')
    setAnalysisComplexity(job.complexity || '')
    const dStr = job.due_date ? formatLocalYmd(job.due_date) : ''
    setAnalysisDueDate(dStr)
    setAnalysisReason('')
    setIsEditingAnalysis(true)
  }

  const saveAnalysis = async () => {
    if (!job) return
    const complexityChanged = (analysisComplexity || '') !== (job.complexity || '')
    if (!complexityChanged && !analysisReason.trim()) {
      toast.error("Update reason is mandatory")
      return
    }
    setIsSavingAnalysis(true)
    try {
      const pageCountNum = analysisPages !== '' ? parseInt(String(analysisPages), 10) : null
      const formattedDueDate = analysisDueDate ? new Date(`${analysisDueDate}T23:59:59`).toISOString() : ''

      await api.put(`/bod/jobs/${job.id}/analysis`, {
        pdf_page_count: isNaN(pageCountNum as any) ? null : pageCountNum,
        complexity: analysisComplexity || null,
        eisbn: analysisEisbn.trim() || null,
        title: analysisTitle.trim() || null,
        pdf_type: analysisType,
        pdf_language: analysisLanguage,
        due_date: formattedDueDate,
        due_date_reason: analysisReason.trim()
      })
      toast.success("Job analysis updated successfully")
      setIsEditingAnalysis(false)
      fetchJob()
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to update job analysis"))
    } finally {
      setIsSavingAnalysis(false)
    }
  }

  const uploadCover = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (!e.target.files || e.target.files.length === 0) return
    const file = e.target.files[0]

    const formData = new FormData()
    formData.append('file', file)

    setIsUploadingCover(true)
    try {
      await api.post(`/bod/jobs/${jobId}/upload-cover`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      toast.success("Cover image uploaded successfully")
      fetchJob()
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to upload cover image"))
    } finally {
      setIsUploadingCover(false)
      if (e.target) e.target.value = ''
    }
  }

  const uploadEpub = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (!e.target.files || e.target.files.length === 0) return
    const file = e.target.files[0]

    const expectedIsbn = resolveBodJobEisbn(job)
    const expectedVersion = job.epub_version || '1'
    const expectedFilename = `${expectedIsbn}_${expectedVersion}_epub_all.epub`

    if (!expectedIsbn || file.name !== expectedFilename) {
      toast.error(`File name incorrect. Expected "${expectedFilename}"`)
      if (e.target) e.target.value = ''
      return
    }

    const MAX_EPUB_SIZE_BYTES = 100 * 1024 * 1024 // 100 MB
    if (file.size > MAX_EPUB_SIZE_BYTES) {
      const sizeMb = (file.size / (1024 * 1024)).toFixed(2)
      toast.error(`EPUB file size (${sizeMb} MB) exceeds the maximum allowed limit of 100 MB.`)
      if (e.target) e.target.value = ''
      return
    }

    const formData = new FormData()
    formData.append('file', file)

    setIsUploading(true)
    try {
      await api.post(`/bod/jobs/${jobId}/upload-epub`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      toast.success("EPUB uploaded successfully!")
      navigate('/bod/internal')
      fetchJob()
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, "Failed to upload EPUB"))
    } finally {
      setIsUploading(false)
      if (e.target) e.target.value = ''
    }
  }

  const executeDownloadSourceZip = async () => {
    if (!job) return
    setIsDownloadingSourceZip(true)
    try {
      const eisbn = resolveBodJobEisbn(job) || `job_${job.id}`
      const response = await api.get(`/bod/jobs/${jobId}/download-source-zip`, { responseType: 'blob' })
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
      setShowMissingCoverModal(false)
      fetchJob()
    } catch (err: any) {
      let errMsg = "Failed to download ZIP"
      if (err?.response?.data instanceof Blob) {
        try {
          const text = await err.response.data.text()
          const parsed = JSON.parse(text)
          if (parsed?.detail) errMsg = typeof parsed.detail === "string" ? parsed.detail : errMsg
        } catch {
          // keep default
        }
      } else if (err?.response?.data?.detail) {
        errMsg = getApiErrorMessage(err, errMsg)
      }
      toast.error(errMsg)
    } finally {
      setIsDownloadingSourceZip(false)
    }
  }

  const handleDownloadSourceZip = () => {
    if (!job) return
    const hasCover = Boolean(job.cover_filename || job.cover_filepath)
    if (!hasCover) {
      setShowMissingCoverModal(true)
      return
    }
    executeDownloadSourceZip()
  }

  const downloadEpub = async () => {
    try {
      const response = await api.get(`/bod/jobs/${jobId}/download-epub`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', job.epub_filename)
      document.body.appendChild(link)
      link.click()
      link.parentNode?.removeChild(link)
    } catch (err) {
      toast.error("Failed to download EPUB")
    }
  }

  const downloadAce = async () => {
    try {
      const response = await api.get(`/bod/jobs/${jobId}/download-ace`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', job.ace_report_filename || `${job.pdf_filename.replace('.pdf', '')}_ace_report.zip`)
      document.body.appendChild(link)
      link.click()
      link.parentNode?.removeChild(link)
    } catch (err) {
      toast.error("Failed to download ACE report")
    }
  }

  const downloadEpubcheck = async () => {
    try {
      const response = await api.get(`/bod/jobs/${jobId}/download-epubcheck`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', job.epubcheck_report_filename || `${job.pdf_filename.replace('.pdf', '')}_log.txt`)
      document.body.appendChild(link)
      link.click()
      link.parentNode?.removeChild(link)
    } catch (err) {
      toast.error("Failed to download Epubcheck report")
    }
  }

  const downloadCssReport = async () => {
    try {
      const response = await api.get(`/bod/jobs/${jobId}/download-css-report`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([response.data], { type: 'text/html' }))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', job.css_report_filename || `${job.pdf_filename.replace('.pdf', '')}_css_report.html`)
      document.body.appendChild(link)
      link.click()
      link.parentNode?.removeChild(link)
    } catch (err) {
      toast.error("Failed to download CSS report")
    }
  }

  const openInlineReport = (path: string) => {
    const base = (api.defaults.baseURL || '/api/v2').replace(/\/$/, '')
    window.open(`${base}${path}?inline=true`, '_blank', 'noopener,noreferrer')
  }

  const [historyCsvContent, setHistoryCsvContent] = useState<string | null>(null)
  const [showHistoryModal, setShowHistoryModal] = useState(false)
  const [loadingHistory, setLoadingHistory] = useState(false)

  const downloadHistoryCsv = async () => {
    try {
      const response = await api.get(`/bod/jobs/${jobId}/download-history-csv`, { responseType: 'blob' })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', 'history.csv')
      document.body.appendChild(link)
      link.click()
      link.parentNode?.removeChild(link)
    } catch (err) {
      toast.error("Failed to download history.csv")
    }
  }

  const viewHistoryCsv = async () => {
    setLoadingHistory(true)
    try {
      const response = await api.get(`/bod/jobs/${jobId}/view-history-csv`)
      setHistoryCsvContent(response.data?.content || '')
      setShowHistoryModal(true)
    } catch (err) {
      toast.error("Failed to load history.csv content")
    } finally {
      setLoadingHistory(false)
    }
  }

  const handleHoldSupportSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!holdSupportDescription.trim()) {
      toast.error('Please enter a description or reason.')
      return
    }

    try {
      setIsSubmittingHoldSupport(true)
      const formData = new FormData()
      formData.append('status', holdSupportType)
      formData.append('description', holdSupportDescription.trim())
      for (const file of holdSupportFiles) {
        formData.append('files', file)
      }

      const res = await api.put(`/bod/jobs/${job.id}/hold-support`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      toast.success(holdSupportType === 'Active' ? 'Query resolved & job resumed (Unassigned)' : `Job status updated to ${holdSupportType}`)
      setShowHoldSupportModal(false)
      setHoldSupportDescription('')
      setHoldSupportFiles([])
      navigate('/bod/internal')
    } catch (err: any) {
      console.error('Failed to update job status:', err)
      toast.error(getApiErrorMessage(err, 'Failed to update job status'))
    } finally {
      setIsSubmittingHoldSupport(false)
    }
  }

  const saveQueryFinding = async (record: any) => {
    const text = (findingDrafts[record.id] ?? '').trim()
    if (!text) return
    try {
      setIsSavingFinding(true)
      const formData = new FormData()
      formData.append('finding', text)
      await api.put(`/bod/jobs/${job.id}/queries/${record.id}/finding`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      toast.success('Finding saved')
      setFindingDrafts(prev => {
        const next = { ...prev }
        delete next[record.id]
        return next
      })
      await fetchJob()
    } catch (err: any) {
      console.error('Failed to save finding:', err)
      toast.error(getApiErrorMessage(err, 'Failed to save finding'))
    } finally {
      setIsSavingFinding(false)
    }
  }

  const emailCustomerQueries = async () => {
    try {
      setIsEmailingCustomer(true)
      const { data } = await api.post(`/bod/jobs/${job.id}/email-customer-queries`)
      toast.success(`Emailed ${data.query_count} query(ies) to ${data.emailed_to}`)
    } catch (err: any) {
      console.error('Failed to email customer queries:', err)
      toast.error(getApiErrorMessage(err, 'Failed to email customer queries'))
    } finally {
      setIsEmailingCustomer(false)
    }
  }

  const handleResolveQuery = async (recordId: string) => {
    if (!queryResolutionText.trim()) {
      toast.error('Please enter resolution notes.')
      return
    }
    try {
      setIsResolvingQuery(true)
      const formData = new FormData()
      formData.append('description', queryResolutionText.trim())
      await api.put(`/bod/jobs/${job.id}/queries/${recordId}/resolve`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      toast.success('Query resolved')
      setResolvingQueryId(null)
      setQueryResolutionText('')
      await fetchJob()
    } catch (err: any) {
      console.error('Failed to resolve query:', err)
      toast.error(getApiErrorMessage(err, 'Failed to resolve query'))
    } finally {
      setIsResolvingQuery(false)
    }
  }

  const handleAskCustomerQuery = async (record: any) => {
    try {
      setIsResolvingQuery(true)
      await api.put(`/bod/jobs/${job.id}/queries/${record.id}/ask-customer`)
      // toast.success('Query sent to customer. Job is on Hold.')
      await fetchJob()
    } catch (err: any) {
      console.error('Failed to send query to customer:', err)
      toast.error(getApiErrorMessage(err, 'Failed to send query to customer'))
    } finally {
      setIsResolvingQuery(false)
    }
  }

  // Resolve from the popup: no reason needed
  const quickResolveQuery = async (record: any) => {
    try {
      setIsResolvingQuery(true)
      await api.put(`/bod/jobs/${job.id}/queries/${record.id}/resolve`, new FormData())
      // toast.success(`${record.query_key} closed`)
      await fetchJob()
    } catch (err: any) {
      console.error('Failed to resolve query:', err)
      toast.error(getApiErrorMessage(err, 'Failed to resolve query'))
    } finally {
      setIsResolvingQuery(false)
    }
  }

  // Ask Customer from the popup: save the message as the finding, then send it to the customer
  const submitAskCustomer = async (record: any) => {
    const text = askCustomerMessage.trim()
    if (!text) {
      toast.error('Please enter the message for the customer.')
      return
    }
    try {
      setIsSubmittingAskCustomer(true)
      const formData = new FormData()
      formData.append('finding', text)
      await api.put(`/bod/jobs/${job.id}/queries/${record.id}/finding`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      await api.put(`/bod/jobs/${job.id}/queries/${record.id}/ask-customer`)
      toast.success('Query sent to customer. Job is on Hold.')
      setAskCustomerQueryId(null)
      setAskCustomerMessage('')
      await fetchJob()
    } catch (err: any) {
      console.error('Failed to send query to customer:', err)
      toast.error(getApiErrorMessage(err, 'Failed to send query to customer'))
    } finally {
      setIsSubmittingAskCustomer(false)
    }
  }

  // Sent-to-customer query resolved with the customer's reply (stored as the resolution notes)
  const submitResolveReply = async (record: any) => {
    const text = resolveReplyText.trim()
    if (!text) {
      toast.error("Enter the customer's reply before closing.")
      return
    }
    try {
      setIsResolvingQuery(true)
      const formData = new FormData()
      formData.append('description', text)
      await api.put(`/bod/jobs/${job.id}/queries/${record.id}/resolve`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      // toast.success(`${record.query_key} closed`)
      setResolveReplyQueryId(null)
      setResolveReplyText('')
      await fetchJob()
    } catch (err: any) {
      console.error('Failed to resolve query:', err)
      toast.error(getApiErrorMessage(err, 'Failed to resolve query'))
    } finally {
      setIsResolvingQuery(false)
    }
  }

  // Set a resolved query back to unresolved (it stays sent to the customer if it was sent)
  const unresolveQuery = async (record: any) => {
    try {
      setIsResolvingQuery(true)
      await api.put(`/bod/jobs/${job.id}/queries/${record.id}/unresolve`, new FormData())
      // toast.success(`${record.query_key} reopened`)
      await fetchJob()
    } catch (err: any) {
      console.error('Failed to unresolve query:', err)
      toast.error(getApiErrorMessage(err, 'Failed to unresolve query'))
    } finally {
      setIsResolvingQuery(false)
    }
  }

  const handleReopenSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    const validPoints = reopenPoints.filter(p => p.description.trim())
    if (validPoints.length === 0) {
      toast.error('Please enter at least one issue/correction for reopening.')
      return
    }

    try {
      setIsSubmittingReopen(true)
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

      const res = await api.post(`/bod/jobs/${job.id}/reopen`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      toast.success(res.data?.message || 'Job reopened successfully')
      setShowReopenModal(false)
      setReopenPoints([{ description: '', files: [], draftAttachments: [] }])
      navigate('/bod/internal')
    } catch (err: any) {
      console.error('Failed to reopen job:', err)
      toast.error(getApiErrorMessage(err, 'Failed to reopen job'))
    } finally {
      setIsSubmittingReopen(false)
    }
  }

  const openHoldSupportModal = () => {
    if (job.status === 'Hold' || job.status === 'Support') {
      setHoldSupportType('Active')
    } else {
      setHoldSupportType('Hold')
    }
    setHoldSupportDescription('')
    setHoldSupportFiles([])
    setShowHoldSupportModal(true)
  }

  if (loading) {
    return <div className="p-6 text-muted">Loading...</div>
  }

  if (!job) {
    return null
  }

  const isCompleted = job.status === 'Completed'
  // Default BOD queries must all be resolved before the job can leave Job Analysis
  const openAutoQueryCount = (job.hold_support_history || []).filter(
    (r: any) => r.query_key && r.status === 'Open'
  ).length
  // Open queries that were moved to the customer (these are emailed to BOD_CUSTOMER_EMAIL)
  const sentToCustomerCount = (job.hold_support_history || []).filter(
    (r: any) => r.sent_to_customer && r.status === 'Open'
  ).length
  // Summary counts, same meaning as the Hold & Support tab chips (shown under the query button and in the popup)
  const bodHistory: any[] = job.hold_support_history || []
  const summaryCounts = {
    unresolved: bodHistory.filter((h: any) => h.status === 'Open').length,
    resolved: bodHistory.filter((h: any) => h.status === 'Resolved').length,
    // Open queries only: a resolved query is not counted
    query: bodHistory.filter((h: any) => h.type === BOD_AUTO_QUERY_TYPE && h.status === 'Open').length,
    // Unresolved queries that were sent to the customer (resolved ones are not counted)
    hold: bodHistory.filter((h: any) => h.type === 'Hold' && h.status === 'Open').length,
  }
  const canUploadEpub = !isCompleted && (job.current_stage_name === 'Production' || job.current_stage_name === 'QC')

  const getUserDisplayName = (username: string | null | undefined) => {
    if (!username) return ''
    return useUsersStore.getState().getUserDisplayNameByUsername(username)
  }

  const assigneeOptions = [
    { value: '', label: '— Unassigned —' },
    ...users.filter((u: any) => u.active_status !== false).map((u: any) => ({
      value: u.user_name || u.username,
      label: getUserDisplayName(u.user_name || u.username) || (u.user_name || u.username)
    }))
  ]
  if (job?.current_assignee && !assigneeOptions.some(o => o.value === job.current_assignee)) {
    assigneeOptions.push({ value: job.current_assignee, label: getUserDisplayName(job.current_assignee) })
  }

  return (
    <div className="space-y-6 w-full max-w-[1400px] mx-auto p-6 text-text animate-in fade-in">
      {/* Header / Breadcrumb */}
      <div className="flex items-center gap-3 text-muted">
        <button
          onClick={() => {
            const from = new URLSearchParams(window.location.search).get('from')
            if (from === 'suspended') navigate('/bod/suspended')
            else if (from === 'dispatched') navigate('/bod/dispatched')
            else navigate('/bod/internal')
          }}
          className="hover:text-primary transition-colors flex items-center gap-1 text-sm font-semibold"
        >
          <ArrowLeft size={16} />{' '}
          {new URLSearchParams(window.location.search).get('from') === 'suspended'
            ? 'Back to Suspended'
            : new URLSearchParams(window.location.search).get('from') === 'dispatched'
              ? 'Back to Dispatched'
              : 'Back to Jobs'}
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
        <div className="min-w-0 flex-1">
          <h1 className="text-2xl font-bold font-serif text-text m-0 flex flex-wrap items-center gap-3">
            <span className="truncate">{job.pdf_filename}</span>
            {job.revision && (
              <span
                className="font-bold font-mono px-2 py-0.5 rounded-md text-[10px] bg-[#FCE4D6] border border-[#F8B88B] text-[#9A3412] tracking-wider shrink-0"
                title={`Revision: ${job.revision}`}
              >
                {job.revision}
              </span>
            )}
            <span className={`capitalize font-bold px-2.5 py-0.5 rounded-md text-[10px] border tracking-wider shrink-0 ${job.status === 'Completed'
              ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600'
              : job.status === 'Hold'
                ? 'bg-[#E0F2FE] border-sky-300 text-sky-900'
                : job.status === 'Support'
                  ? 'bg-[#BFDBFE] border-blue-300 text-blue-900'
                  : 'bg-primary/10 border-primary/20 text-primary'
              }`}>
              {job.status}
            </span>
            {job.is_fastrack && (
              <span
                className="inline-flex items-center gap-1 font-bold px-2.5 py-0.5 rounded-md text-[10px] bg-amber-500/15 border border-amber-500/40 text-amber-600 tracking-wider shadow-xs shrink-0"
                title={job.fastrack_requested_date ? `Fastrack expected by customer: ${formatDateTime(job.fastrack_requested_date)}` : 'Fastrack enabled'}
              >
                <Zap size={11} className="fill-amber-500 text-amber-500" />
                Fastrack
              </span>
            )}
          </h1>
          <div className="flex items-center gap-4 mt-1.5 flex-wrap">
            <p className="text-sm text-muted m-0">{job.client_name} • Stage: <strong className="text-text">{job.current_stage_name}</strong></p>

            <div className="flex items-center gap-1.5 text-muted text-xs">
              <User size={13} className="text-muted/70" />
              <span className="font-semibold text-text">
                {getUserDisplayName(job.current_assignee) || job.current_assignee || 'Unassigned'}
              </span>
            </div>
          </div>
        </div>

        {/* Action Buttons */}
        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          {isCompleted && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setReopenPoints([{ description: '', files: [], draftAttachments: [] }])
                setShowReopenModal(true)
              }}
              className="border-rose-500/50 text-rose-600 hover:bg-rose-500/10 font-semibold h-9 px-3.5"
              leftIcon={<RotateCcw size={14} className="text-rose-500" />}
            >
              Reopen Job
            </Button>
          )}

          {(job.csv_extra_data || job.source_csv_filename) && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setShowCsvInfoModal(true)}
              title="View CSV Metadata & Download Source CSV"
              className="border-border text-text hover:bg-accent h-9 px-3"
              leftIcon={<Info size={14} />}
            >
              Metadata
            </Button>
          )}

          {(['Production', 'QC', 'Ready to Dispatch', 'Archive'].includes(job.current_stage_name) || isCompleted) && (
            <Button
              variant="outline"
              size="sm"
              onClick={openIgnoredErrorsModal}
              title="View Ignored Errors"
              className="border-border text-text hover:bg-accent h-9 px-3"
              leftIcon={<Eye size={14} />}
            >
              Ignored Errors
            </Button>
          )}

          {!isCompleted && (
            <Button
              variant="outline"
              size="sm"
              onClick={openHoldSupportModal}
              disabled={job.status === 'Suspended'}
              className={`h-9 px-3.5 font-semibold ${job.status === 'Hold' || job.status === 'Support'
                ? "border-emerald-500/50 text-emerald-600 hover:bg-emerald-500/10"
                : "border-border text-text hover:bg-accent"
                }`}
              leftIcon={
                job.status === 'Hold' || job.status === 'Support'
                  ? <CheckCircle size={14} className="text-emerald-500" />
                  : <AlertTriangle size={14} className="text-amber-500" />
              }
            >
              {job.status === 'Hold' || job.status === 'Support' ? 'Resolve' : 'Report'}
            </Button>
          )}

          {!isCompleted && job.current_stage_name === 'Add job' && (
            <Button
              variant="primary"
              size="sm"
              onClick={proceedToJobAnalysis}
              disabled={isAdvancing}
              className="h-9 px-3.5 font-semibold"
              rightIcon={!isAdvancing ? <ArrowRight size={14} /> : undefined}
            >
              {isAdvancing ? 'Proceeding...' : 'Proceed to Job Analysis'}
            </Button>
          )}

          {!isCompleted && job.current_stage_name === 'Job Analysis' && openAutoQueryCount > 0 && (
            <button
              type="button"
              onClick={() => setShowQueriesModal(true)}
              disabled={job.status === 'Suspended'}
              title={job.status === 'Suspended' ? 'Revoke suspension first' : 'View and resolve the auto queries'}
              className="h-9 px-3.5 text-xs font-semibold rounded-md border border-amber-400 text-amber-700 bg-amber-50 hover:bg-amber-100 whitespace-nowrap disabled:opacity-50 disabled:cursor-not-allowed"
            >
              Preflight · {summaryCounts.hold} on Hold
            </button>
          )}

          {!isCompleted && job.status === 'Suspended' && (
            <Button
              variant="outline"
              size="sm"
              onClick={handleRevokeSuspend}
              disabled={isSuspending}
              className="h-9 px-3.5 font-semibold border-emerald-500/50 text-emerald-600 hover:bg-emerald-500/10"
            >
              <RotateCcw size={14} className="mr-1.5" />
              {isSuspending ? 'Revoking...' : 'Revoke Suspension'}
            </Button>
          )}

          {!isCompleted && job.current_stage_name === 'Job Analysis' && (
            <>
              {job.status !== 'Suspended' && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setSuspendReason('')
                    setShowSuspendModal(true)
                  }}
                  className="h-9 px-3.5 font-semibold border-rose-500/40 text-rose-600 hover:bg-rose-500/10"
                >
                  <XCircle size={14} className="mr-1.5" />
                  Suspended
                </Button>
              )}
              <Button
                variant="primary"
                size="sm"
                onClick={proceedToProduction}
                disabled={
                  isAdvancing ||
                  openAutoQueryCount > 0 ||
                  job.status === 'Suspended' ||
                  !job.eisbn?.trim() ||
                  !job.title?.trim() ||
                  !job.pdf_page_count ||
                  !job.pdf_type?.trim() ||
                  !job.pdf_language?.trim() ||
                  job.pdf_language === 'None' ||
                  !job.due_date
                }
                title={
                  job.status === 'Suspended'
                    ? 'Job is Suspended and cannot proceed further'
                    : (!job.eisbn?.trim() || !job.title?.trim() || !job.pdf_page_count || !job.pdf_type?.trim() || !job.pdf_language?.trim() || job.pdf_language === 'None' || !job.due_date)
                      ? 'All Job Analysis fields (eISBN, Title, Pages, PDF Type, Language, Complexity, Due Date) are mandatory before proceeding'
                      : openAutoQueryCount > 0
                        ? `Resolve ${openAutoQueryCount} open query(ies) in Hold & Support first`
                        : undefined
                }
                className="h-9 px-3.5 font-semibold"
                rightIcon={!isAdvancing ? <ArrowRight size={14} /> : undefined}
              >
                {isAdvancing ? 'Proceeding...' : 'Proceed to Production'}
              </Button>
            </>
          )}


          {!isCompleted && job.current_stage_name === 'Job Analysis' && sentToCustomerCount > 0 && (
            <Button
              variant="outline"
              size="sm"
              onClick={emailCustomerQueries}
              disabled={isEmailingCustomer}
              className="h-9 px-3.5 font-semibold"
            >
              {isEmailingCustomer ? 'Emailing...' : `Email Customer (${sentToCustomerCount})`}
            </Button>
          )}

          {!isCompleted && job.epub_filename && (
            job.current_stage_name === 'Production' && !job.stage_history?.Production?.inform_qc_completed ? (
              <Button
                variant="primary"
                size="sm"
                onClick={async () => {
                  try {
                    await api.post(`/bod/jobs/${job.id}/complete-inform-qc`)
                    toast.success('In-Form QC completed — moved to Accessibility')
                    navigate('/bod/internal')
                  } catch (err: any) {
                    toast.error(getApiErrorMessage(err, 'Failed to complete In-Form QC'))
                  }
                }}
                className="h-9 px-3.5 font-semibold"
                leftIcon={<CheckCircle2 size={14} />}
              >
                Accessibility
              </Button>
            ) : (
              <Button
                variant="outline"
                size="sm"
                onClick={openInEpubValidator}
                disabled={isOpeningValidator}
                className="text-primary hover:text-primary-hover border-primary/30 hover:border-primary h-9 px-3.5 font-semibold"
                leftIcon={isOpeningValidator ? <Loader2 size={14} className="animate-spin" /> : <ExternalLink size={14} />}
              >
                {isOpeningValidator ? 'Opening Validator...' : 'Open in EPUB Validator'}
              </Button>
            )
          )}

          {!isCompleted && job.current_stage_name === 'Ready to Dispatch' && (
            <>
              <Button
                variant="primary"
                size="sm"
                onClick={dispatchJob}
                disabled={isDispatching || isManualDispatching}
                className="bg-emerald-600 hover:bg-emerald-700 text-white font-semibold h-9 px-3.5"
                leftIcon={isDispatching ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />}
              >
                {isDispatching ? 'Dispatching to FTP...' : 'Dispatch to FTP'}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={manualDispatchJob}
                disabled={isDispatching || isManualDispatching}
                className="font-semibold h-9 px-3.5"
                leftIcon={isManualDispatching ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              >
                {isManualDispatching ? 'Downloading Package...' : 'Dispatch'}
              </Button>
            </>
          )}

          {canUploadEpub && (
            <div className="relative inline-block">
              <input
                type="file"
                accept=".epub"
                onChange={uploadEpub}
                disabled={isUploading}
                className="absolute inset-0 opacity-0 cursor-pointer w-full h-full z-10 disabled:cursor-not-allowed"
                title="Upload EPUB"
              />
              <Button
                variant="primary"
                size="sm"
                disabled={isUploading}
                className="h-9 px-3.5 font-semibold"
                leftIcon={!isUploading ? <Upload size={14} /> : undefined}
              >
                {isUploading ? 'Uploading...' : 'Upload EPUB'}
              </Button>
            </div>
          )}
        </div>
      </div>

      {/* Ready to Dispatch Stage Card */}
      {job.current_stage_name === 'Ready to Dispatch' && !isCompleted && (
        <div className="bg-card border rounded-xl p-5 shadow-sm transition-all border-emerald-500/40 ring-1 ring-emerald-500/20">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-border/60">
            <div className="flex items-center gap-2.5">
              <div className="p-2 bg-emerald-500/10 text-emerald-600 rounded-lg">
                <Send size={18} />
              </div>
              <div>
                <h3 className="text-sm font-bold text-text m-0 flex items-center gap-2">
                  Ready to Dispatch
                  <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 border border-emerald-500/30">
                    Awaiting FTP Delivery
                  </span>
                </h3>
                <p className="text-xs text-muted m-0">QC reports verified. Click Dispatch to package deliverables into a ZIP and upload to FTP delivery server.</p>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-4">
            <div className="p-3 bg-background/70 border border-border/60 rounded-lg flex items-center justify-between">
              <div className="min-w-0 pr-2">
                <span className="text-[10px] font-bold uppercase tracking-wider text-muted block mb-0.5">Processed EPUB</span>
                <p className="text-xs font-semibold text-text truncate m-0">{job.epub_filename || 'Not available'}</p>
              </div>
              {job.epub_filename && (
                <Button size="sm" variant="ghost" onClick={downloadEpub} className="h-7 px-2 text-xs text-primary" title="Download EPUB">
                  <Download size={13} />
                </Button>
              )}
            </div>

            <div className="p-3 bg-background/70 border border-border/60 rounded-lg flex items-center justify-between">
              <div className="min-w-0 pr-2">
                <span className="text-[10px] font-bold uppercase tracking-wider text-muted block mb-0.5">ACE Report</span>
                <p className="text-xs font-semibold text-text truncate m-0">
                  {job.ace_report_filename || (job.ace_report_filepath ? 'Uploaded' : 'Pending')}
                </p>
              </div>
              {job.ace_report_filepath && (
                <Button size="sm" variant="ghost" onClick={downloadAce} className="h-7 px-2 text-xs text-emerald-600" title="Download ACE Report">
                  <Download size={13} />
                </Button>
              )}
            </div>

            <div className="p-3 bg-background/70 border border-border/60 rounded-lg flex items-center justify-between">
              <div className="min-w-0 pr-2">
                <span className="text-[10px] font-bold uppercase tracking-wider text-muted block mb-0.5">Epubcheck Log</span>
                <p className="text-xs font-semibold text-text truncate m-0">
                  {job.epubcheck_report_filename || (job.epubcheck_report_filepath ? 'Uploaded' : 'Pending')}
                </p>
              </div>
              {job.epubcheck_report_filepath && (
                <div className="flex items-center gap-1 shrink-0">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => openInlineReport(`/bod/jobs/${jobId}/download-epubcheck`)}
                    className="h-7 px-2 text-xs text-primary"
                    title="View Epubcheck Log in New Tab"
                  >
                    <Eye size={13} />
                  </Button>
                  <Button size="sm" variant="ghost" onClick={downloadEpubcheck} className="h-7 px-2 text-xs text-emerald-600" title="Download Epubcheck Log">
                    <Download size={13} />
                  </Button>
                </div>
              )}
            </div>

            <div className="p-3 bg-background/70 border border-border/60 rounded-lg flex items-center justify-between">
              <div className="min-w-0 pr-2">
                <span className="text-[10px] font-bold uppercase tracking-wider text-muted block mb-0.5">CSS Report</span>
                <p className="text-xs font-semibold text-text truncate m-0">
                  {job.css_report_filename || (job.css_report_filepath ? 'Synced' : 'Pending')}
                </p>
              </div>
              {job.css_report_filepath && (
                <div className="flex items-center gap-1 shrink-0">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => openInlineReport(`/bod/jobs/${jobId}/download-css-report`)}
                    className="h-7 px-2 text-xs text-primary"
                    title="View CSS HTML Report in New Tab"
                  >
                    <Eye size={13} />
                  </Button>
                  <Button size="sm" variant="ghost" onClick={downloadCssReport} className="h-7 px-2 text-xs text-emerald-600" title="Download CSS HTML Report">
                    <Download size={13} />
                  </Button>
                </div>
              )}
            </div>

            <div className="p-3 bg-background/70 border border-border/60 rounded-lg flex items-center justify-between">
              <div className="min-w-0 pr-2">
                <span className="text-[10px] font-bold uppercase tracking-wider text-muted block mb-0.5">History CSV</span>
                <p className="text-xs font-semibold text-text truncate m-0">
                  {job.has_history_csv || job.history_csv_filename ? 'history.csv' : 'Generated on QC'}
                </p>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={viewHistoryCsv}
                  disabled={loadingHistory}
                  className="h-7 px-2 text-xs text-primary"
                  title="View history.csv"
                >
                  {loadingHistory ? <Loader2 size={13} className="animate-spin" /> : <Eye size={13} />}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={downloadHistoryCsv}
                  className="h-7 px-2 text-xs text-emerald-600"
                  title="Download history.csv"
                >
                  <Download size={13} />
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Add Job Stage Card (Waiting for CSV on FTP or manual move) */}
      {job.current_stage_name === 'Add job' && (
        <div className="bg-card border rounded-xl p-5 shadow-sm transition-all border-blue-500/40 ring-1 ring-blue-500/20">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-border/60">
            <div className="flex items-center gap-2.5">
              <div className="p-2 bg-blue-500/10 text-blue-600 rounded-lg">
                <FileText size={18} />
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-sm font-bold text-text m-0">Add Job Stage</h3>
                  <span className="text-[10px] bg-blue-500/10 border border-blue-500/30 text-blue-600 font-bold px-2 py-0.5 rounded-full">
                    Awaiting CSV Match
                  </span>
                </div>
                <p className="text-xs text-muted m-0 mt-0.5">
                  PDF fetched from FTP. Once matching CSV with ISBN is found on FTP, it moves to Job Analysis. Or click Proceed to advance manually.
                </p>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Job Analysis Step Card (Shown in Job Analysis stage) */}
      {job.current_stage_name === 'Job Analysis' && (
        <div className="bg-card border rounded-xl p-5 shadow-sm transition-all border-cyan-500/40 ring-1 ring-cyan-500/20">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-border/60">
            <div className="flex items-center gap-2.5">
              <div className="p-2 bg-cyan-500/10 text-cyan-600 rounded-lg">
                <FileText size={18} />
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-sm font-bold text-text m-0">Job Analysis Step</h3>
                  <span className="text-[10px] bg-cyan-500/10 border border-cyan-500/30 text-cyan-600 font-bold px-2 py-0.5 rounded-full">
                    Review & Verify
                  </span>
                </div>
                <p className="text-xs text-muted m-0 mt-0.5">
                  Review and update document specifications (eISBN, Title, Pages, Type, Language, Complexity, Due Date). Due date is computed from the date moved to Job Analysis{job.stage_history?.['Job Analysis']?.start_time ? ` (${formatDate(job.stage_history['Job Analysis'].start_time)})` : ''}, excluding weekends.
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              {!isEditingAnalysis ? (
                <Button size="sm" variant="outline" onClick={startEditingAnalysis} disabled={job.status === 'Suspended'} leftIcon={<Edit3 size={13} />}>
                  Edit Analysis
                </Button>
              ) : (
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="outline" onClick={() => setIsEditingAnalysis(false)} disabled={isSavingAnalysis}>
                    Cancel
                  </Button>
                  <Button size="sm" variant="primary" onClick={saveAnalysis} disabled={isSavingAnalysis} leftIcon={<Check size={13} />}>
                    {isSavingAnalysis ? 'Saving...' : 'Save Changes'}
                  </Button>
                </div>
              )}
            </div>
          </div>

          {!isEditingAnalysis ? (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-3 pt-4">
                <div className="bg-background/70 border border-border/60 rounded-lg p-3">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-muted">eISBN</span>
                  <p className="text-base font-bold text-text mt-1 m-0 truncate" title={job.eisbn || ''}>
                    {job.eisbn || <span className="text-muted font-normal italic">Not set</span>}
                  </p>
                </div>

                <div className="bg-background/70 border border-border/60 rounded-lg p-3 col-span-2 sm:col-span-1">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-muted">Title</span>
                  <p className="text-base font-bold text-text mt-1 m-0 line-clamp-2" title={job.title || ''}>
                    {job.title || <span className="text-muted font-normal italic">Not set</span>}
                  </p>
                </div>

                <div className="bg-background/70 border border-border/60 rounded-lg p-3">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-muted">Pages</span>
                  <p className="text-base font-bold text-text mt-1 m-0">
                    {job.pdf_page_count ? `${job.pdf_page_count} pages` : <span className="text-muted font-normal italic">Not analyzed</span>}
                  </p>
                </div>

                <div className="bg-background/70 border border-border/60 rounded-lg p-3">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-muted">PDF Type</span>
                  <p className="text-base font-bold text-text mt-1 m-0">
                    {job.pdf_type || <span className="text-muted font-normal italic">Not analyzed</span>}
                  </p>
                </div>

                <div className="bg-background/70 border border-border/60 rounded-lg p-3">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-muted">Language</span>
                  <p className="text-base font-bold text-text mt-1 m-0">
                    {job.pdf_language || <span className="text-muted font-normal italic">Not analyzed</span>}
                  </p>
                </div>

                <div className="bg-background/70 border border-border/60 rounded-lg p-3">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-muted">Complexity</span>
                  <p className="text-base font-bold text-text mt-1 m-0">
                    {job.complexity || <span className="text-muted font-normal italic">Not set</span>}
                  </p>
                </div>

                <div className="bg-background/70 border border-border/60 rounded-lg p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-muted">Due Date</span>
                    {job.is_fastrack && (
                      <span className="text-[9px] font-bold text-amber-600 bg-amber-500/10 border border-amber-500/20 px-1.5 py-0.2 rounded flex items-center gap-0.5">
                        <Zap size={9} className="fill-amber-500" />
                        Fastrack
                      </span>
                    )}
                  </div>
                  <p className="text-base font-bold text-text mt-1 m-0">
                    {job.due_date ? formatDate(job.due_date) : <span className="text-muted font-normal italic">No date set</span>}
                  </p>
                  {job.is_fastrack && job.fastrack_requested_date && (
                    <p className="text-[11px] font-semibold text-amber-600 mt-1 m-0 flex items-center gap-1">
                      <Clock size={11} className="shrink-0" />
                      Target: {formatDate(job.fastrack_requested_date)}
                    </p>
                  )}
                </div>
              </div>
              {(() => {
                const missing: string[] = []
                if (!job.eisbn?.trim()) missing.push('eISBN')
                if (!job.title?.trim()) missing.push('Title')
                if (!job.pdf_page_count) missing.push('Pages')
                if (!job.pdf_type?.trim()) missing.push('PDF Type')
                if (!job.pdf_language?.trim() || job.pdf_language === 'None') missing.push('Language')
                if (!job.due_date) missing.push('Due Date')
                if (missing.length === 0) return null
                return (
                  <div className="mt-3 flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700">
                    <AlertTriangle size={14} className="shrink-0" />
                    <span>
                      Complete required field{missing.length > 1 ? 's' : ''} via <strong>Edit Analysis</strong> before proceeding to Production:{' '}
                      <strong>{missing.join(', ')}</strong>
                    </span>
                  </div>
                )
              })()}
            </>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-7 gap-3 pt-4">
              <div className="space-y-1">
                <label className="text-[10px] font-bold uppercase tracking-wider text-muted">eISBN</label>
                <input
                  type="text"
                  value={analysisEisbn}
                  onChange={(e) => setAnalysisEisbn(e.target.value)}
                  placeholder="e.g. 9783696305819"
                  className="w-full bg-background border border-border rounded-lg px-3 py-1.5 text-xs text-text focus:outline-none focus:border-primary transition-colors"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold uppercase tracking-wider text-muted">Title</label>
                <input
                  type="text"
                  value={analysisTitle}
                  onChange={(e) => setAnalysisTitle(e.target.value)}
                  placeholder="Book title"
                  className="w-full bg-background border border-border rounded-lg px-3 py-1.5 text-xs text-text focus:outline-none focus:border-primary transition-colors"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold uppercase tracking-wider text-muted">Pages</label>
                <input
                  type="number"
                  min="1"
                  value={analysisPages}
                  onChange={(e) => setAnalysisPages(e.target.value)}
                  placeholder="Page count"
                  className="w-full bg-background border border-border rounded-lg px-3 py-1.5 text-xs text-text focus:outline-none focus:border-primary transition-colors"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold uppercase tracking-wider text-muted">PDF Type</label>
                <Dropdown
                  options={[
                    { value: 'Text PDF', label: 'Text PDF' },
                    { value: 'Image PDF', label: 'Image PDF' },
                  ]}
                  value={analysisType}
                  onChange={(newType) => {
                    setAnalysisType(newType)
                    const autoDate = calculateDefaultDueDate(newType, job?.created_at)
                    setAnalysisDueDate(autoDate)
                  }}
                  className="w-full h-[34px] px-3 py-1.5 text-xs bg-background border border-border rounded-lg shadow-none"
                  dropdownClassName="text-xs"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold uppercase tracking-wider text-muted">Language</label>
                <Dropdown
                  searchable
                  searchPlaceholder="Search language..."
                  options={[
                    ...BOD_LANGUAGES.map((lang) => ({ value: lang, label: lang })),
                    ...(analysisLanguage && !BOD_LANGUAGES.includes(analysisLanguage)
                      ? [{ value: analysisLanguage, label: analysisLanguage }]
                      : [])
                  ]}
                  value={analysisLanguage}
                  onChange={(val) => setAnalysisLanguage(val)}
                  className="w-full h-[34px] px-3 py-1.5 text-xs bg-background border border-border rounded-lg shadow-none"
                  dropdownClassName="text-xs"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold uppercase tracking-wider text-muted">Complexity</label>
                <Dropdown
                  options={[
                    { value: '', label: 'Select...' },
                    { value: 'Simple', label: 'Simple' },
                    { value: 'Medium', label: 'Medium' },
                    { value: 'Complex', label: 'Complex' },
                    { value: 'Very Complex', label: 'Very Complex' },
                  ]}
                  value={analysisComplexity}
                  onChange={(val) => setAnalysisComplexity(val)}
                  className="w-full h-[34px] px-3 py-1.5 text-xs bg-background border border-border rounded-lg shadow-none"
                  dropdownClassName="text-xs"
                />
              </div>

              <div className="space-y-1">
                <div className="flex items-center justify-between">
                  <label className="text-[10px] font-bold uppercase tracking-wider text-muted">Due Date</label>
                  <button
                    type="button"
                    onClick={() => {
                      const autoDate = calculateDefaultDueDate(analysisType, job?.created_at)
                      setAnalysisDueDate(autoDate)
                    }}
                    className="text-[10px] text-primary hover:underline font-semibold"
                    title="Calculate based on: Text (3 days) | Image (6 days)"
                  >
                  </button>
                </div>
                <input
                  type="date"
                  value={analysisDueDate}
                  onChange={(e) => setAnalysisDueDate(e.target.value)}
                  className="w-full bg-background border border-border rounded-lg px-3 py-1.5 text-xs text-text focus:outline-none focus:border-primary transition-colors"
                />
              </div>

              <div className="col-span-1 sm:col-span-2 lg:col-span-5 space-y-1">
                <label className="text-[10px] font-bold uppercase tracking-wider text-muted flex items-center gap-1">
                  Update Reason <span className="text-rose-500 font-bold">*</span>
                </label>
                <input
                  type="text"
                  required
                  value={analysisReason}
                  onChange={(e) => setAnalysisReason(e.target.value)}
                  placeholder="Reason for change (Mandatory)"
                  className="w-full bg-background border border-border rounded-lg px-3 py-1.5 text-xs text-text focus:outline-none focus:border-primary transition-colors"
                />
              </div>
            </div>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* Files Panel */}
        <div className="bg-card border border-border rounded-xl p-5 shadow-sm flex flex-col h-[500px]">
          <div className="flex items-center justify-between border-b border-border pb-2 shrink-0 gap-2">
            <h3 className="text-sm font-bold m-0">Files</h3>
            <Button
              size="sm"
              variant="outline"
              onClick={handleDownloadSourceZip}
              disabled={isDownloadingSourceZip || job.status === 'Suspended'}
              leftIcon={isDownloadingSourceZip ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              title={`Download PDF & Cover as ${resolveBodJobEisbn(job) || `job_${job.id}`}.zip`}
            >
              {isDownloadingSourceZip ? 'Downloading...' : `Download (${resolveBodJobEisbn(job) || `job_${job.id}`}.zip)`}
            </Button>
          </div>

          <div className="space-y-4 flex-1 overflow-y-auto pt-4 pr-1">

            <div className="bg-background border border-border rounded-lg p-3 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="text-[10px] font-bold text-muted uppercase tracking-wider mb-0.5">Source PDF</p>
                <p className="text-sm font-semibold truncate">{job.pdf_filename}</p>
              </div>
              {job.current_stage_name === 'Job Analysis' && (
                <label className="shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-semibold border border-border bg-card hover:bg-accent cursor-pointer transition-colors">
                  <Upload size={12} />
                  Replace PDF
                  <input
                    type="file"
                    accept=".pdf"
                    className="hidden"
                    onChange={async (e) => {
                      const file = e.target.files?.[0]
                      e.target.value = ''
                      if (!file) return
                      const fd = new FormData()
                      fd.append('file', file)
                      try {
                        await api.post(`/bod/jobs/${job.id}/replace-pdf`, fd, {
                          headers: { 'Content-Type': 'multipart/form-data' },
                        })
                        toast.success(`${file.name} uploaded successfully`)
                        fetchJob()
                      } catch (err: any) {
                        toast.error(getApiErrorMessage(err, 'Failed to replace PDF'))
                      }
                    }}
                  />
                </label>
              )}
            </div>

            {job.cover_filename ? (
              <div className="bg-background border border-border rounded-lg p-3 flex items-center justify-between">
                <div className="min-w-0">
                  <p className="text-[10px] font-bold text-muted uppercase tracking-wider mb-0.5">Cover Image</p>
                  <p className="text-sm font-semibold truncate text-emerald-600">{job.cover_filename}</p>
                </div>
                <div className="flex items-center gap-2">
                  {!isCompleted && (
                    <div className="relative">
                      <input
                        type="file"
                        accept=".jpg,.jpeg"
                        onChange={uploadCover}
                        disabled={isUploadingCover}
                        className="absolute inset-0 opacity-0 cursor-pointer w-full h-full z-10 disabled:cursor-not-allowed"
                        title="Replace Cover Image"
                      />
                      <Button size="sm" variant="outline" disabled={isUploadingCover} leftIcon={<Upload size={14} />}>
                        {isUploadingCover ? '...' : 'Replace'}
                      </Button>
                    </div>
                  )}
                </div>
              </div>
            ) : !isCompleted ? (
              <div className="bg-background/60 border border-dashed border-border hover:border-primary/50 rounded-lg p-3 flex items-center justify-between transition-colors">
                <div className="min-w-0">
                  <p className="text-[10px] font-bold text-muted uppercase tracking-wider mb-0.5">Cover Image</p>
                  <p className="text-xs text-muted">No cover image uploaded yet</p>
                </div>
                <div className="relative">
                  <input
                    type="file"
                    accept=".jpg,.jpeg"
                    onChange={uploadCover}
                    disabled={isUploadingCover}
                    className="absolute inset-0 opacity-0 cursor-pointer w-full h-full z-10 disabled:cursor-not-allowed"
                    title="Upload Cover Image"
                  />
                  <Button size="sm" variant="outline" disabled={isUploadingCover} leftIcon={<Upload size={14} />}>
                    {isUploadingCover ? 'Uploading...' : 'Upload Cover'}
                  </Button>
                </div>
              </div>
            ) : null}

            {job.epub_filename && (
              <div className="bg-background border border-border rounded-lg p-3 flex items-center justify-between">
                <div className="min-w-0">
                  <p className="text-[10px] font-bold text-muted uppercase tracking-wider mb-0.5">Processed EPUB</p>
                  <p className="text-sm font-semibold truncate">{job.epub_filename}</p>
                </div>
                <Button size="sm" variant="outline" onClick={downloadEpub} leftIcon={<Download size={14} />}>
                  Download
                </Button>
              </div>
            )}

            {job.ace_report_filepath && (
              <div className="bg-background border border-border rounded-lg p-3 flex items-center justify-between">
                <div className="min-w-0">
                  <p className="text-[10px] font-bold text-muted uppercase tracking-wider mb-0.5">ACE Validation Report</p>
                  <p className="text-sm font-semibold truncate">{job.ace_report_filename || 'ACE Report'}</p>
                </div>
                <Button size="sm" variant="outline" onClick={downloadAce} leftIcon={<Download size={14} />}>
                  Download
                </Button>
              </div>
            )}

            {job.epubcheck_report_filepath && (
              <div className="bg-background border border-border rounded-lg p-3 flex items-center justify-between">
                <div className="min-w-0">
                  <p className="text-[10px] font-bold text-muted uppercase tracking-wider mb-0.5">Epubcheck Validation Report</p>
                  <p className="text-sm font-semibold truncate">{job.epubcheck_report_filename || 'Epubcheck Log'}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => openInlineReport(`/bod/jobs/${jobId}/download-epubcheck`)}
                    leftIcon={<Eye size={14} />}
                  >
                    View
                  </Button>
                  <Button size="sm" variant="outline" onClick={downloadEpubcheck} leftIcon={<Download size={14} />}>
                    Download
                  </Button>
                </div>
              </div>
            )}

            {job.css_report_filepath && (
              <div className="bg-background border border-border rounded-lg p-3 flex items-center justify-between">
                <div className="min-w-0">
                  <p className="text-[10px] font-bold text-muted uppercase tracking-wider mb-0.5">CSS Match HTML Report</p>
                  <p className="text-sm font-semibold truncate">{job.css_report_filename || 'CSS Report'}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => openInlineReport(`/bod/jobs/${jobId}/download-css-report`)}
                    leftIcon={<Eye size={14} />}
                  >
                    View
                  </Button>
                  <Button size="sm" variant="outline" onClick={downloadCssReport} leftIcon={<Download size={14} />}>
                    Download
                  </Button>
                </div>
              </div>
            )}

            {(job.has_history_csv || job.history_csv_filename) && (
              <div className="bg-background border border-border rounded-lg p-3 flex items-center justify-between">
                <div className="min-w-0">
                  <p className="text-[10px] font-bold text-muted uppercase tracking-wider mb-0.5">BOD History CSV</p>
                  <p className="text-sm font-semibold truncate">{job.history_csv_filename || 'history.csv'}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="outline" onClick={viewHistoryCsv} leftIcon={<Eye size={14} />}>
                    View
                  </Button>
                  <Button size="sm" variant="outline" onClick={downloadHistoryCsv} leftIcon={<Download size={14} />}>
                    Download
                  </Button>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Combined History Panel */}
        <div className="bg-card border border-border rounded-xl p-5 shadow-sm lg:col-span-1 flex flex-col h-[500px]">
          <div className="flex items-center gap-4 border-b border-border mb-4 shrink-0 overflow-x-auto hide-scrollbar">
            <button
              onClick={() => setActiveTab('stage')}
              className={`pb-2 text-sm font-bold transition-colors border-b-2 ${activeTab === 'stage' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                }`}
            >
              Stage History
            </button>
            {job.assigned_users && Array.isArray(job.assigned_users) && job.assigned_users.length > 0 && (
              <button
                onClick={() => setActiveTab('assignment')}
                className={`pb-2 text-sm font-bold transition-colors border-b-2 ${activeTab === 'assignment' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                  }`}
              >
                Assignment History
              </button>
            )}
            {job.due_date_history && Array.isArray(job.due_date_history) && job.due_date_history.some((h: any) =>
              (!h.changes || h.changes.length === 0) || h.changes.some((c: any) => c.field === 'Due Date')
            ) && (
                <button
                  onClick={() => setActiveTab('duedate')}
                  className={`pb-2 text-sm font-bold transition-colors border-b-2 ${activeTab === 'duedate' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                    }`}
                >
                  Due Date History
                </button>
              )}
            {job.due_date_history && Array.isArray(job.due_date_history) && job.due_date_history.some((h: any) =>
              h.changes && h.changes.some((c: any) => c.field === 'Priority' || c.field === 'Fastrack Date')
            ) && (
                <button
                  onClick={() => setActiveTab('priority')}
                  className={`pb-2 text-sm font-bold transition-colors border-b-2 ${activeTab === 'priority' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                    }`}
                >
                  Priority History
                </button>
              )}
            {job.file_history && Array.isArray(job.file_history) && job.file_history.length > 0 && (
              <button
                onClick={() => setActiveTab('files')}
                className={`pb-2 text-sm font-bold transition-colors border-b-2 ${activeTab === 'files' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                  }`}
              >
                File History
              </button>
            )}
            {((job.hold_support_history && job.hold_support_history.length > 0) || (job.due_date_history && Array.isArray(job.due_date_history) && job.due_date_history.some((h: any) =>
              h.field === 'Status' || (h.changes && h.changes.some((c: any) => c.field === 'Status'))
            ))) && (
                <button
                  onClick={() => setActiveTab('status')}
                  className={`pb-2 text-sm font-bold transition-colors border-b-2 flex items-center gap-1.5 ${activeTab === 'status' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                    }`}
                >
                  Hold & Support History
                  {job.hold_support_history && job.hold_support_history.length > 0 && (
                    <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-accent border border-border text-text font-mono font-normal">
                      {job.hold_support_history.length}
                    </span>
                  )}
                </button>
              )}
            {((job.reopen_history && job.reopen_history.length > 0) || (job.due_date_history && Array.isArray(job.due_date_history) && job.due_date_history.some((h: any) =>
              h.field === 'Reopen' || (h.changes && h.changes.some((c: any) => c.field === 'Reopen'))
            ))) && (
                <button
                  onClick={() => setActiveTab('reopen')}
                  className={`pb-2 text-sm font-bold transition-colors border-b-2 flex items-center gap-1.5 ${activeTab === 'reopen' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'
                    }`}
                >
                  Reopen History
                  {job.reopen_history && job.reopen_history.length > 0 && (
                    <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-rose-500/10 border border-rose-500/30 text-rose-600 font-mono font-bold">
                      {job.reopen_history.length}
                    </span>
                  )}
                </button>
              )}
            <button
              onClick={() => setActiveTab('delivery_notes')}
              className={`pb-2 text-sm font-bold transition-colors border-b-2 flex items-center gap-1.5 ${activeTab === 'delivery_notes' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'}`}
            >
              Delivery Notes
              {(() => {
                const currentCount = Array.isArray(job.stage_history?.delivery_notes) ? job.stage_history.delivery_notes.length : 0
                const historyCount = Array.isArray(job.stage_history?.delivery_notes_history) ? job.stage_history.delivery_notes_history.length : 0
                const total = currentCount + historyCount
                return total > 0 ? (
                  <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-primary/10 border border-primary/30 text-primary font-mono font-bold">
                    {total}
                  </span>
                ) : null
              })()}
            </button>
          </div>

          <div className="flex-1 overflow-y-auto pr-2 custom-scrollbar">
            {activeTab === 'stage' && (
              <div className="space-y-4">
                {getChronologicalStageTimeline(job).map((event: any, idx: number, arr: any[]) => {
                  const isCurrent = event.isCurrent

                  return (
                    <div key={idx} className="flex gap-3">
                      <div className="flex flex-col items-center">
                        <div className={`w-6 h-6 rounded-full flex items-center justify-center shrink-0 ${event.endTime ? 'bg-emerald-500/20 text-emerald-600' :
                          isCurrent ? 'bg-primary/20 text-primary border-2 border-primary/30' :
                            'bg-accent text-muted'
                          }`}>
                          {event.endTime ? <CheckCircle2 size={12} /> : <div className="w-1.5 h-1.5 rounded-full bg-current" />}
                        </div>
                        {idx !== arr.length - 1 && (
                          <div className="w-px h-full bg-border my-1" />
                        )}
                      </div>

                      <div className="pb-4 flex-1">
                        <div className="flex items-center gap-2">
                          <h4 className={`text-sm font-bold m-0 ${isCurrent ? 'text-text' : 'text-text/70'}`}>
                            {event.stageName}
                          </h4>
                          {event.cycleVersion && (
                            <span className="text-[10px] font-mono font-bold px-1.5 py-0.2 rounded bg-rose-500/10 border border-rose-500/30 text-rose-600">
                              {event.cycleVersion}
                            </span>
                          )}
                          {isCurrent && (
                            <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-primary/10 text-primary animate-pulse">
                              In Progress
                            </span>
                          )}
                        </div>

                        <div className="mt-1.5 space-y-1">
                          {event.dispatchedBy && (
                            <div className="flex items-center gap-1.5 text-xs text-muted">
                              <Send size={12} className="text-emerald-600" /> Dispatched by: <strong className="text-text">{getUserDisplayName(event.dispatchedBy)}</strong>
                            </div>
                          )}

                          {event.assignee && !event.dispatchedBy && (
                            <div className="flex items-center gap-1.5 text-xs text-muted">
                              <User size={12} /> Assigned to: <strong className="text-text">{getUserDisplayName(event.assignee)}</strong>
                            </div>
                          )}

                          {event.startTime && (
                            <div className="flex items-center gap-1.5 text-xs text-muted">
                              <Clock size={12} /> Started: {formatDateTime(event.startTime)}
                            </div>
                          )}

                          {event.endTime && (
                            <div className="flex items-center gap-1.5 text-xs text-muted">
                              <CheckCircle2 size={12} /> Completed: {formatDateTime(event.endTime)}
                            </div>
                          )}

                          {event.stageName === 'Production' && job.stage_history?.Production?.pdf_downloaded_at && (() => {
                            const prod = job.stage_history.Production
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

                          {Array.isArray(job.stage_history?.[event.stageName]?.suspensions) &&
                            job.stage_history[event.stageName].suspensions.map((s: any, sIdx: number) => (
                              <div
                                key={sIdx}
                                className="mt-1.5 rounded border border-rose-500/30 bg-rose-500/5 px-2.5 py-1.5 text-[11px] space-y-0.5"
                              >
                                <div className="font-semibold text-rose-600 flex items-center gap-1">
                                  <XCircle size={11} />
                                  Suspended: {s.reason}
                                </div>
                                <div className="text-[10px] text-muted">
                                  Suspended by <strong className="text-text/90">{s.suspended_by || 'Unknown'}</strong>
                                  {s.suspended_at ? ` • ${formatDateTime(s.suspended_at)}` : ''}
                                </div>
                                {s.revoked_at && (
                                  <div className="text-[10px] text-emerald-600">
                                    Revoked by <strong>{s.revoked_by || 'Unknown'}</strong> • {formatDateTime(s.revoked_at)}
                                  </div>
                                )}
                              </div>
                            ))}
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}

            {activeTab === 'assignment' && job.assigned_users && Array.isArray(job.assigned_users) && job.assigned_users.length > 0 && (
              <div className="space-y-3">
                {job.assigned_users.map((assignment: any, idx: number) => (
                  <div key={idx} className="flex items-center justify-between bg-background border border-border rounded-lg p-3">
                    <div className="flex items-center gap-3">
                      <div className="p-2 bg-primary/10 text-primary rounded-lg shrink-0">
                        {assignment.action && assignment.action.toLowerCase().includes('dispatch') ? (
                          <Send size={14} className="text-emerald-600" />
                        ) : (
                          <User size={14} />
                        )}
                      </div>
                      <div>
                        <p className="text-sm font-semibold text-text m-0">
                          {assignment.action && assignment.user_id
                            ? assignment.action.replace(new RegExp(`\\b${assignment.user_id}\\b`, 'g'), getUserDisplayName(assignment.user_id))
                            : (assignment.action || `Assigned to: ${getUserDisplayName(assignment.user_id)}`)}
                        </p>
                        <p className="text-[10px] text-muted m-0 mt-0.5">
                          Stage: {assignment.stage} {assignment.assigned_by ? `• By: ${getUserDisplayName(assignment.assigned_by)}` : ''}
                        </p>
                      </div>
                    </div>
                    <div className="text-xs text-muted font-medium">
                      {formatDateTime(assignment.time)}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {activeTab === 'duedate' && job.due_date_history && Array.isArray(job.due_date_history) && (
              <div className="space-y-3">
                {[...job.due_date_history]
                  .filter((historyItem: any) =>
                    (!historyItem.changes || historyItem.changes.length === 0) ||
                    historyItem.changes.some((c: any) => c.field === 'Due Date')
                  )
                  .reverse().map((historyItem: any, idx: number) => {
                    const hasChanges = Array.isArray(historyItem.changes) && historyItem.changes.length > 0;
                    return (
                      <div key={idx} className="flex items-start justify-between bg-background border border-border rounded-lg p-3 gap-3">
                        <div className="flex items-start gap-3 flex-1 min-w-0">
                          <div className="p-2 bg-primary/10 text-primary rounded-lg shrink-0 mt-0.5">
                            <Calendar size={14} />
                          </div>
                          <div className="flex-1 min-w-0">
                            {hasChanges ? (
                              <div className="space-y-1.5">
                                {historyItem.changes.filter((c: any) => c.field === 'Due Date').map((change: any, cIdx: number) => (
                                  <div key={cIdx} className="flex flex-wrap items-center gap-1.5 text-xs">
                                    <span className="font-semibold text-text bg-accent px-1.5 py-0.5 rounded border border-border text-[10px] uppercase tracking-wider">
                                      {change.field}
                                    </span>
                                    {change.old !== undefined && change.old !== null && change.old !== '' && change.old !== 'None' ? (
                                      <>
                                        <span className="text-muted line-through">{String(change.old)}</span>
                                        <span className="text-muted text-[10px]">→</span>
                                        <span className="font-semibold text-emerald-600">{String(change.new)}</span>
                                      </>
                                    ) : (
                                      <span className="font-semibold text-emerald-600">set to {String(change.new)}</span>
                                    )}
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <p className="text-sm font-semibold text-text m-0">
                                Changed Due Date to: {historyItem.date ? new Date(historyItem.date).toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium' }) : 'None'}
                              </p>
                            )}

                            {historyItem.reason && (
                              <p className="text-xs text-text/80 mt-1.5 mb-0 break-words">
                                <span className="text-muted">Reason:</span> {historyItem.reason}
                              </p>
                            )}
                            <p className="text-[10px] text-muted m-0 mt-1">
                              Changed By: <span className="font-medium text-text/90">{historyItem.changed_by || 'Unknown'}</span>
                            </p>
                          </div>
                        </div>
                        <div className="text-xs text-muted font-medium shrink-0 pt-0.5 text-right whitespace-nowrap">
                          {formatDateTime(historyItem.timestamp)}
                        </div>
                      </div>
                    );
                  })}
              </div>
            )}

            {activeTab === 'priority' && job.due_date_history && Array.isArray(job.due_date_history) && (
              <div className="space-y-3">
                {[...job.due_date_history]
                  .filter((historyItem: any) =>
                    historyItem.changes && historyItem.changes.some((c: any) => c.field === 'Priority' || c.field === 'Fastrack Date')
                  )
                  .reverse().map((historyItem: any, idx: number) => (
                    <div key={idx} className="flex items-start justify-between bg-background border border-border rounded-lg p-3 gap-3">
                      <div className="flex items-start gap-3 flex-1 min-w-0">
                        <div className="p-2 bg-amber-500/10 text-amber-600 rounded-lg shrink-0 mt-0.5">
                          <Zap size={14} className="fill-amber-500 text-amber-500" />
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="space-y-1.5">
                            {historyItem.changes.filter((c: any) => c.field === 'Priority' || c.field === 'Fastrack Date').map((change: any, cIdx: number) => (
                              <div key={cIdx} className="flex flex-wrap items-center gap-1.5 text-xs">
                                <span className="font-semibold text-text bg-accent px-1.5 py-0.5 rounded border border-border text-[10px] uppercase tracking-wider">
                                  {change.field}
                                </span>
                                {change.old !== undefined && change.old !== null && change.old !== '' && change.old !== 'None' ? (
                                  <>
                                    <span className="text-muted line-through">{String(change.old)}</span>
                                    <span className="text-muted text-[10px]">→</span>
                                    <span className="font-semibold text-amber-600">{String(change.new)}</span>
                                  </>
                                ) : (
                                  <span className="font-semibold text-amber-600">set to {String(change.new)}</span>
                                )}
                              </div>
                            ))}
                          </div>

                          {historyItem.reason && (
                            <p className="text-xs text-text/80 mt-1.5 mb-0 break-words">
                              <span className="text-muted">Reason / Note:</span> {historyItem.reason}
                            </p>
                          )}
                          <p className="text-[10px] text-muted m-0 mt-1">
                            Changed By: <span className="font-medium text-text/90">{historyItem.changed_by || 'Unknown'}</span>
                          </p>
                        </div>
                      </div>
                      <div className="text-xs text-muted font-medium shrink-0 pt-0.5 text-right whitespace-nowrap">
                        {formatDateTime(historyItem.timestamp)}
                      </div>
                    </div>
                  ))}
              </div>
            )}

            {activeTab === 'files' && job.file_history && Array.isArray(job.file_history) && job.file_history.length > 0 && (
              <div className="space-y-3">
                {[...job.file_history].reverse().map((fItem: any, idx: number) => (
                  <div key={idx} className="flex items-start justify-between bg-background border border-border rounded-lg p-3 gap-3">
                    <div className="flex items-start gap-3 flex-1 min-w-0">
                      <div className="p-2 bg-primary/10 text-primary rounded-lg shrink-0 mt-0.5">
                        <FileText size={14} />
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-xs font-bold text-text m-0 truncate">
                          {fItem.new_filename || fItem.original_filename || fItem.cover_filename || fItem.uploaded_filename || fItem.filename || 'File'}
                        </p>
                        {fItem.backup_filename && (
                          <p className="text-[10px] text-muted font-mono mt-1 mb-0 break-all">
                            Backed up as: <span className="text-amber-600 font-medium">{fItem.backup_filename}</span>
                          </p>
                        )}
                        <p className="text-[10px] text-muted m-0 mt-1">
                          Stage: <span className="font-semibold text-text/90">{fItem.stage || 'QC'}</span> • Uploaded By: <span className="font-medium text-text/90">{fItem.user ? useUsersStore.getState().firstNameOf(fItem.user) : 'Unknown'}</span>
                        </p>
                      </div>
                    </div>
                    <div className="text-[11px] text-muted font-medium shrink-0 pt-0.5 text-right whitespace-nowrap">
                      {formatDateTime(fItem.timestamp)}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {activeTab === 'status' && (
              <div className="space-y-4">
                {/* 1. Structured Hold & Support Resolution History */}
                {job.hold_support_history && Array.isArray(job.hold_support_history) && job.hold_support_history.length > 0 ? (
                  <div className="space-y-3">
                    <div className="flex items-center justify-between gap-2 mb-2 pb-1 border-b border-border/40">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-muted">
                        Hold & Support Tickets ({job.hold_support_history.length})
                      </span>
                      {/* Filter Buttons: Hold and Support */}
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => setHoldStatusFilter(holdStatusFilter === 'Open' ? 'all' : 'Open')}
                          className={`text-[10px] font-bold px-2 py-0.5 rounded transition-all border ${holdStatusFilter === 'Open'
                            ? 'bg-amber-600 text-white border-amber-600 shadow-xs ring-1 ring-amber-400'
                            : 'bg-background border-amber-400 text-amber-700 hover:bg-amber-50'
                            }`}
                          title={holdStatusFilter === 'Open' ? 'Click to show all statuses' : 'Click to show only unresolved'}
                        >
                          Unresolved {job.hold_support_history.filter((h: any) => h.status === 'Open').length > 0 && `(${job.hold_support_history.filter((h: any) => h.status === 'Open').length})`}
                        </button>
                        <button
                          type="button"
                          onClick={() => setHoldStatusFilter(holdStatusFilter === 'Resolved' ? 'all' : 'Resolved')}
                          className={`text-[10px] font-bold px-2 py-0.5 rounded transition-all border ${holdStatusFilter === 'Resolved'
                            ? 'bg-emerald-600 text-white border-emerald-600 shadow-xs ring-1 ring-emerald-400'
                            : 'bg-background border-emerald-400 text-emerald-700 hover:bg-emerald-50'
                            }`}
                          title={holdStatusFilter === 'Resolved' ? 'Click to show all statuses' : 'Click to show only resolved'}
                        >
                          Resolved {job.hold_support_history.filter((h: any) => h.status === 'Resolved').length > 0 && `(${job.hold_support_history.filter((h: any) => h.status === 'Resolved').length})`}
                        </button>
                        <button
                          type="button"
                          onClick={() => setHoldSupportFilter(holdSupportFilter === 'Query' ? 'all' : 'Query')}
                          className={`text-[10px] font-bold px-2 py-0.5 rounded transition-all border ${holdSupportFilter === 'Query'
                            ? 'bg-amber-600 text-white border-amber-600 shadow-xs ring-1 ring-amber-400'
                            : 'bg-amber-100 border-amber-400 text-amber-900 hover:bg-amber-200'
                            }`}
                          title={holdSupportFilter === 'Query' ? 'Click to show all tickets' : 'Click to filter default queries only'}
                        >
                          Query {job.hold_support_history.filter((h: any) => h.type === BOD_AUTO_QUERY_TYPE && h.status === 'Open').length > 0 && `(${job.hold_support_history.filter((h: any) => h.type === BOD_AUTO_QUERY_TYPE && h.status === 'Open').length})`}
                        </button>
                        <button
                          type="button"
                          onClick={() => setHoldSupportFilter(holdSupportFilter === 'Hold' ? 'all' : 'Hold')}
                          className={`text-[10px] font-bold px-2 py-0.5 rounded transition-all border ${holdSupportFilter === 'Hold'
                            ? 'bg-sky-600 text-white border-sky-600 shadow-xs ring-1 ring-sky-400'
                            : 'bg-[#E0F2FE] border-sky-300 text-sky-900 hover:bg-sky-100'
                            }`}
                          title={holdSupportFilter === 'Hold' ? 'Click to show both Hold and Support' : 'Click to filter Hold only'}
                        >
                          Hold {job.hold_support_history.filter((h: any) => h.type === 'Hold' && h.status === 'Open').length > 0 && `(${job.hold_support_history.filter((h: any) => h.type === 'Hold' && h.status === 'Open').length})`}
                        </button>
                        <button
                          type="button"
                          onClick={() => setHoldSupportFilter(holdSupportFilter === 'Support' ? 'all' : 'Support')}
                          className={`text-[10px] font-bold px-2 py-0.5 rounded transition-all border ${holdSupportFilter === 'Support'
                            ? 'bg-blue-600 text-white border-blue-600 shadow-xs ring-1 ring-blue-400'
                            : 'bg-[#BFDBFE] border-blue-300 text-blue-900 hover:bg-blue-200'
                            }`}
                          title={holdSupportFilter === 'Support' ? 'Click to show both Hold and Support' : 'Click to filter Support only'}
                        >
                          Support {job.hold_support_history.filter((h: any) => h.type === 'Support').length > 0 && `(${job.hold_support_history.filter((h: any) => h.type === 'Support').length})`}
                        </button>
                      </div>
                    </div>
                    {[...job.hold_support_history]
                      .filter((record: any) => holdSupportFilter === 'all' || record.type === holdSupportFilter)
                      .filter((record: any) => holdStatusFilter === 'all' || record.status === holdStatusFilter)
                      .reverse()
                      // Default queries first, in query order (Q8, Q9 … Q15); other tickets keep newest-first
                      .sort((a: any, b: any) => {
                        const qa = bodQueryNumber(a)
                        const qb = bodQueryNumber(b)
                        if (qa !== null && qb !== null) return qa - qb
                        if (qa !== null) return -1
                        if (qb !== null) return 1
                        return 0
                      })
                      .map((record: any, idx: number) => {
                        const isOpen = record.status === 'Open'
                        const isHold = record.type === 'Hold'
                        const isSupport = record.type === 'Support'
                        const isQuery = record.type === BOD_AUTO_QUERY_TYPE

                        return (
                          <div
                            key={record.id || idx}
                            className={`bg-background border rounded-lg p-3.5 space-y-3 ${isOpen
                              ? isQuery
                                ? 'border-amber-400 ring-1 ring-amber-300/40'
                                : isHold
                                  ? 'border-sky-400 ring-1 ring-sky-300/40'
                                  : 'border-blue-400 ring-1 ring-blue-300/40'
                              : 'border-border'
                              }`}
                          >
                            {/* Header */}
                            <div className="flex items-center justify-between gap-2 border-b border-border/50 pb-2">
                              <div className="flex items-center gap-2">
                                <span className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded border ${isQuery
                                  ? 'bg-amber-100 border-amber-400 text-amber-900'
                                  : isHold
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
                              {Array.isArray(record.conversation) && record.conversation.length > 0 ? (
                                <div className="space-y-1.5">
                                  {record.conversation.map((entry: any, cIdx: number) => (
                                    <div
                                      key={cIdx}
                                      className={`text-xs text-text leading-relaxed p-2.5 rounded border m-0 break-words font-sans ${entry.role === 'customer'
                                        ? 'bg-emerald-500/10 border-emerald-400/40'
                                        : 'bg-sky-500/10 border-sky-400/40'
                                        }`}
                                    >
                                      <div>
                                        <strong className={entry.role === 'customer' ? 'text-emerald-700' : 'text-sky-800'}>
                                          {entry.role === 'customer' ? 'Customer Reply:' : 'Query:'}
                                        </strong>{' '}
                                        {entry.message}
                                      </div>
                                      <div className="text-[10px] text-muted mt-1">
                                        {entry.by || 'Unknown'}{entry.at ? ` • ${formatDateTime(entry.at)}` : ''}
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              ) : record.customer_question ? (
                                <p className="text-xs text-text leading-relaxed bg-sky-500/10 p-2.5 rounded border border-sky-400/40 m-0 break-words font-sans">
                                  <strong className="text-sky-800">Query:</strong> {record.customer_question}
                                </p>
                              ) : null}
                              <p className="text-[10px] text-muted m-0 pt-0.5">
                                Reported by <strong className="text-text/90">{record.created_by || 'Unknown'}</strong> at stage "{record.stage_at_hold || job.current_stage_name}" • {formatDateTime(record.created_at)}
                              </p>
                              {isAdmin && !record.resolved_at && (
                                <div className="pt-1.5">
                                  {editingQueryIdx === idx ? (
                                    <div className="space-y-1.5">
                                      <textarea
                                        value={editingQueryText}
                                        onChange={(e) => setEditingQueryText(e.target.value)}
                                        rows={2}
                                        className="w-full text-xs p-2 rounded border border-border bg-background text-text"
                                      />
                                      {Array.isArray(record.attachments) && record.attachments.length > 0 && (
                                        <div className="space-y-1">
                                          <span className="block text-[10px] font-bold uppercase tracking-wider text-muted">
                                            Existing Attachments
                                          </span>
                                          <div className="flex flex-wrap gap-1.5">
                                            {record.attachments
                                              .filter((att: any) => !removedAttachments.includes(att.saved_filename || att.filename))
                                              .map((att: any, aIdx: number) => {
                                                const key = att.saved_filename || att.filename
                                                return (
                                                  <span key={aIdx} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-muted/40 text-[10px] text-text">
                                                    {att.filename || att.saved_filename}
                                                    <button
                                                      type="button"
                                                      onClick={() => setRemovedAttachments((prev) => [...prev, key])}
                                                      className="text-muted hover:text-rose-500 font-bold"
                                                      title="Remove attachment"
                                                    >
                                                      ×
                                                    </button>
                                                  </span>
                                                )
                                              })}
                                          </div>
                                        </div>
                                      )}
                                      <div>
                                        <label className="block text-[10px] font-bold uppercase tracking-wider text-muted mb-1">
                                          Attach Screenshots / Reference Files <span className="font-normal normal-case">(optional)</span>
                                        </label>
                                        <label
                                          onDragOver={(e) => e.preventDefault()}
                                          onDrop={(e) => {
                                            e.preventDefault()
                                            const dropped = Array.from(e.dataTransfer.files || [])
                                            if (dropped.length) setEditingQueryFiles((prev) => [...prev, ...dropped])
                                          }}
                                          className="flex flex-col items-center justify-center p-2.5 border border-dashed border-border rounded-lg bg-background/70 hover:bg-accent/40 cursor-pointer transition-colors text-center"
                                        >
                                          <span className="text-[11px] font-medium text-text">Click to attach screenshot/file or drag and drop</span>
                                          <span className="text-[10px] text-muted">Supports screenshot images (.png, .jpg, .jpeg), PDF, Excel, Word</span>
                                          <input
                                            type="file"
                                            multiple
                                            accept=".png,.jpg,.jpeg,.pdf,.xls,.xlsx,.doc,.docx"
                                            onChange={(e) => {
                                              const picked = Array.from(e.target.files || [])
                                              if (picked.length) setEditingQueryFiles((prev) => [...prev, ...picked])
                                            }}
                                            className="hidden"
                                          />
                                        </label>
                                        {editingQueryFiles.length > 0 && (
                                          <div className="mt-1 flex flex-wrap gap-1.5">
                                            {editingQueryFiles.map((f, fIdx) => (
                                              <span key={fIdx} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-muted/40 text-[10px] text-text">
                                                {f.name}
                                                <button
                                                  type="button"
                                                  onClick={() => setEditingQueryFiles((prev) => prev.filter((_, i) => i !== fIdx))}
                                                  className="text-muted hover:text-rose-500 font-bold"
                                                >
                                                  ×
                                                </button>
                                              </span>
                                            ))}
                                          </div>
                                        )}
                                      </div>
                                      <div className="flex items-center gap-1.5">
                                        <Button
                                          size="sm"
                                          disabled={savingQueryEdit}
                                          onClick={() => handleSaveOpenQuery(record)}
                                          className="h-7 px-2.5 text-[11px]"
                                        >
                                          {savingQueryEdit ? 'Saving...' : 'Save'}
                                        </Button>
                                        <Button
                                          size="sm"
                                          variant="outline"
                                          onClick={() => {
                                            setEditingQueryIdx(null)
                                            setEditingQueryFiles([])
                                            setRemovedAttachments([])
                                          }}
                                          className="h-7 px-2.5 text-[11px]"
                                        >
                                          Cancel
                                        </Button>
                                      </div>
                                    </div>
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setEditingQueryIdx(idx)
                                        setEditingQueryText(record.query_reason || record.notes || record.reason || '')
                                        setEditingQueryFiles([])
                                        setRemovedAttachments([])
                                      }}
                                      className="text-[11px] font-semibold text-primary hover:underline"
                                    >
                                      Edit Query
                                    </button>
                                  )}
                                </div>
                              )}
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
                                    const downloadUrl = `/api/v2/bod/jobs/${job.id}/hold-attachments/${record.id}/${encodeURIComponent(att.saved_filename || att.filename)}`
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

                            {record.sent_to_customer && (
                              <p className="text-[11px] font-semibold text-sky-700 m-0 flex items-center gap-1">
                                <HelpCircle size={12} /> Sent to customer{record.customer_ticket_id ? ` (ticket ${record.customer_ticket_id})` : ''}{record.sent_to_customer_at ? ` • ${formatDateTime(record.sent_to_customer_at)}` : ''}
                              </p>
                            )}

                            {/* Team finding for this query: this is what the customer sees on Ask Customer */}
                            {isQuery && isOpen && !record.sent_to_customer && (
                              <div className="space-y-1.5 pt-1 border-t border-border/40">
                                <label className="text-[11px] font-bold uppercase tracking-wider text-muted block">
                                  Your finding {record.finding ? <span className="normal-case font-semibold text-emerald-600">(saved)</span> : null}
                                </label>
                                <textarea
                                  rows={2}
                                  value={findingDrafts[record.id] ?? record.finding ?? ''}
                                  onChange={(e) => setFindingDrafts(prev => ({ ...prev, [record.id]: e.target.value }))}
                                  placeholder="Type what you found for this query..."
                                  disabled={isSavingFinding}
                                  className="w-full p-2.5 bg-card border border-border rounded-lg text-xs text-text placeholder:text-muted/60 focus:outline-none focus:ring-2 focus:ring-sky-500/20 focus:border-sky-500 resize-y"
                                />
                                <div className="flex justify-end">
                                  <button
                                    type="button"
                                    onClick={() => saveQueryFinding(record)}
                                    disabled={isSavingFinding || !(findingDrafts[record.id] ?? '').trim()}
                                    className="text-xs font-semibold px-3 py-1.5 rounded-md border border-border text-text hover:bg-accent disabled:opacity-50"
                                  >
                                    {isSavingFinding ? 'Saving...' : 'Save finding'}
                                  </button>
                                </div>
                              </div>
                            )}

                            {/* Per-query resolve (auto-raised BOD queries) */}
                            {isQuery && isOpen && (
                              resolvingQueryId === record.id ? (
                                <div className="space-y-2 pt-1 border-t border-border/40">
                                  <textarea
                                    value={queryResolutionText}
                                    onChange={(e) => setQueryResolutionText(e.target.value)}
                                    placeholder="How was this checked / resolved? (Mandatory)"
                                    rows={3}
                                    className="w-full p-2.5 bg-background border border-border rounded-lg text-xs text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary resize-y"
                                  />
                                  <div className="flex justify-end gap-2">
                                    <button
                                      type="button"
                                      onClick={() => { setResolvingQueryId(null); setQueryResolutionText('') }}
                                      disabled={isResolvingQuery}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md border border-border text-muted hover:bg-accent"
                                    >
                                      Cancel
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => handleResolveQuery(record.id)}
                                      disabled={isResolvingQuery || !queryResolutionText.trim()}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50"
                                    >
                                      {isResolvingQuery ? 'Saving...' : 'Confirm Resolve'}
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <div className="flex justify-end items-center gap-2 pt-1 border-t border-border/40">
                                  {!record.sent_to_customer && (
                                    <button
                                      type="button"
                                      onClick={() => handleAskCustomerQuery(record)}
                                      disabled={isResolvingQuery || !record.finding}
                                      title={record.finding ? 'Send this finding to the customer' : 'Save your finding first'}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md border border-sky-400 text-sky-800 bg-[#E0F2FE] hover:bg-sky-100 inline-flex items-center gap-1 disabled:opacity-50"
                                    >
                                      <HelpCircle size={13} /> Query Customer
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => { setResolvingQueryId(record.id); setQueryResolutionText('') }}
                                    className="text-xs font-semibold px-3 py-1.5 rounded-md bg-emerald-600 text-white hover:bg-emerald-700 inline-flex items-center gap-1"
                                  >
                                    <CheckCircle size={13} /> Resolve
                                  </button>
                                </div>
                              )
                            )}

                            {/* Resolution Details */}
                            {record.status === 'Resolved' && (
                              <div className="space-y-1 bg-emerald-500/5 p-2.5 rounded border border-emerald-500/20">
                                <div className="flex items-center justify-between gap-2">
                                  <p className="text-[11px] font-bold uppercase tracking-wider text-emerald-600 m-0 flex items-center gap-1">
                                    <CheckCircle size={12} /> Resolution Notes
                                  </p>
                                  {record.query_key && (
                                    <button
                                      type="button"
                                      onClick={() => unresolveQuery(record)}
                                      disabled={isResolvingQuery}
                                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-amber-500/10 text-amber-700 border border-amber-500/30 hover:bg-amber-500/20 transition-colors cursor-pointer disabled:opacity-50"
                                      title="Reopen this query"
                                    >
                                      <RotateCcw size={10} /> Reopen
                                    </button>
                                  )}
                                </div>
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
                                        const downloadUrl = `/api/v2/bod/jobs/${job.id}/hold-attachments/${record.id}/${encodeURIComponent(att.saved_filename || att.filename)}`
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
                {/* {job.due_date_history && Array.isArray(job.due_date_history) && job.due_date_history.some((h: any) => h.field === 'Status' || (h.changes && h.changes.some((c: any) => c.field === 'Status'))) && (
                  <div className="space-y-2 pt-2">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-muted block">
                      Status Change Activity Log
                    </span>
                    {[...job.due_date_history]
                      .filter((h: any) => h.field === 'Status' || (h.changes && h.changes.some((c: any) => c.field === 'Status')))
                      .reverse()
                      .map((historyItem: any, idx: number) => {
                        const statusChange = historyItem.changes?.find((c: any) => c.field === 'Status')
                        const newSt = statusChange?.new || historyItem.new_status
                        const oldSt = statusChange?.old || historyItem.old_status

                        const isHold = newSt === 'Hold'
                        const isSupport = newSt === 'Support'

                        return (
                          <div key={idx} className="flex items-start justify-between bg-background border border-border rounded-lg p-2.5 gap-3">
                            <div className="flex items-start gap-2.5 flex-1 min-w-0">
                              <div className={`p-1.5 rounded-lg shrink-0 mt-0.5 ${isHold ? 'bg-amber-500/15 text-amber-600'
                                : isSupport ? 'bg-indigo-500/15 text-indigo-600'
                                  : 'bg-emerald-500/15 text-emerald-600'
                                }`}>
                                {isHold ? <PauseCircle size={13} /> : isSupport ? <HelpCircle size={13} /> : <CheckCircle size={13} />}
                              </div>
                              <div className="flex-1 min-w-0">
                                <div className="flex flex-wrap items-center gap-1.5 text-xs mb-0.5">
                                  {oldSt ? (
                                    <>
                                      <span className="text-muted line-through text-[11px]">{oldSt}</span>
                                      <span className="text-muted text-[9px]">→</span>
                                    </>
                                  ) : null}
                                  <span className={`font-bold text-xs ${isHold ? 'text-amber-600'
                                    : isSupport ? 'text-indigo-600'
                                      : 'text-emerald-600'
                                    }`}>
                                    {newSt}
                                  </span>
                                  {historyItem.action && (
                                    <span className="text-[10px] text-muted">({historyItem.action})</span>
                                  )}
                                </div>

                                {historyItem.reason && (
                                  <p className="text-[11px] text-text/80 m-0 break-words">
                                    <span className="text-muted font-medium">Notes:</span> {historyItem.reason}
                                  </p>
                                )}

                                <p className="text-[10px] text-muted m-0 mt-1">
                                  User: <span className="font-medium text-text/90">{historyItem.changed_by || 'Unknown'}</span>
                                </p>
                              </div>
                            </div>
                            <div className="text-[10px] text-muted font-medium shrink-0 pt-0.5 text-right whitespace-nowrap">
                              {formatDateTime(historyItem.timestamp)}
                            </div>
                          </div>
                        )
                      })}
                  </div>
                )} */}
              </div>
            )}

            {activeTab === 'delivery_notes' && (
              <div className="space-y-4">
                {(() => {
                  const currentNotes: any[] = Array.isArray(job.stage_history?.delivery_notes) ? job.stage_history.delivery_notes : []
                  const archivedBatches: any[] = Array.isArray(job.stage_history?.delivery_notes_history) ? job.stage_history.delivery_notes_history : []
                  const auditEntries: any[] = Array.isArray(job.stage_history?.delivery_notes_audit) ? job.stage_history.delivery_notes_audit : []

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
                                      href={`/api/v2/bod/jobs/${job.id}/delivery-notes/images/${encodeURIComponent(dn.saved_filename)}`}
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
                                          href={`/api/v2/bod/jobs/${job.id}/delivery-notes/images/${encodeURIComponent(dn.saved_filename)}`}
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

            {activeTab === 'reopen' && (
              <div className="space-y-4">
                {/* Reopen Cycle History */}
                {job.reopen_history && Array.isArray(job.reopen_history) && job.reopen_history.length > 0 ? (
                  <div className="space-y-3">
                    <div className="flex items-center justify-between gap-2 mb-2 pb-1 border-b border-border/40">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-muted flex items-center gap-1.5">
                        <RotateCcw size={12} className="text-rose-500" />
                        Reopen ({job.reopen_history.length})
                      </span>
                      <span className="text-[10px] text-muted font-medium">
                        Current Revision: <strong className="text-rose-600 font-mono">{job.revision || 'R0'}</strong>
                      </span>
                    </div>

                    {[...job.reopen_history].reverse().map((record: any, idx: number) => (
                      <div
                        key={idx}
                        className="bg-background border border-rose-500/30 rounded-lg p-3.5 space-y-3 ring-1 ring-rose-500/10 shadow-xs"
                      >
                        {/* Header */}
                        <div className="flex items-center justify-between gap-2 border-b border-border/50 pb-2">
                          <div className="flex items-center gap-2">
                            <span className="text-[11px] font-bold font-mono px-2 py-0.5 rounded bg-rose-500/15 border border-rose-500/40 text-rose-600">
                              {record.revision}
                            </span>
                            <span className="text-[10px] font-semibold text-muted">
                              Moved back to: <strong className="text-text">QC (Yet to Start)</strong>
                            </span>
                          </div>
                          <span className="text-[10px] text-muted">
                            {formatDateTime(record.reopened_at)}
                          </span>
                        </div>

                        {/* Correction / Reason */}
                        <div className="space-y-1">
                          <p className="text-[11px] font-bold uppercase tracking-wider text-muted m-0">Correction / Reason</p>
                          {/* <p className="text-xs text-text leading-relaxed bg-accent/40 p-2.5 rounded border border-border/40 m-0 break-words font-sans">
                            {record.reason}
                          </p> */}
                          <p className="text-[10px] text-muted m-0 pt-0.5">
                            Reopened by <strong className="text-text/90">{record.reopened_by || 'Unknown'}</strong>
                            {record.previous_stage ? ` from stage "${record.previous_stage}"` : ''}
                          </p>
                        </div>

                        {/* Revise Points Checklist */}
                        {record.points && Array.isArray(record.points) && record.points.length > 0 && (
                          <div className="space-y-2 pt-2 border-t border-border/40">
                            <div className="flex items-center justify-between gap-2">
                              <p className="text-[10px] font-bold uppercase tracking-wider text-muted m-0">
                                Revise Points ({record.points.filter((p: any) => p.status === 'fixed').length} / {record.points.length} Fixed)
                              </p>
                              <button
                                type="button"
                                onClick={() => window.open(`/bod/internal/${job.id}/reopen`, '_blank')}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-accent hover:bg-accent/80 text-text border border-border/60 cursor-pointer"
                              >
                                <ExternalLink size={10} />
                                <span>Open in New Tab</span>
                              </button>
                            </div>
                            <div className="space-y-1.5">
                              {record.points.map((pt: any, ptIdx: number) => (
                                <div key={pt.id || ptIdx} className="p-2.5 rounded border border-border/50 bg-card text-xs space-y-2">
                                  <div className="flex items-start justify-between gap-2">
                                    <div className="space-y-1 min-w-0 flex-1">
                                      <div className="flex items-center gap-1.5">
                                        <span className="font-bold text-text">#{ptIdx + 1}</span>
                                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${pt.status === 'fixed' ? 'bg-emerald-500/15 text-emerald-600' : 'bg-amber-500/15 text-amber-600'}`}>
                                          {pt.status === 'fixed' ? 'Fixed' : 'Open'}
                                        </span>
                                      </div>
                                      <p className="m-0 text-text break-words">{pt.description}</p>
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
                                    </div>
                                    {pt.status !== 'fixed' && (
                                      <div className="flex items-center gap-1.5 shrink-0">
                                        <input
                                          type="text"
                                          placeholder="Note (optional)"
                                          value={reviseFixNotes[pt.id] || ''}
                                          onChange={(e) => setReviseFixNotes(prev => ({ ...prev, [pt.id]: e.target.value }))}
                                          className="px-2 py-1 text-[11px] bg-background border border-border rounded w-32 focus:outline-none"
                                        />
                                        <select
                                          value={reviseFixCategories[pt.id] || ''}
                                          onChange={(e) => setReviseFixCategories(prev => ({ ...prev, [pt.id]: e.target.value }))}
                                          className="px-2 py-1 text-[11px] bg-background border border-border rounded w-36 focus:outline-none"
                                        >
                                          <option value="">Select category...</option>
                                          {[
                                            'File Name Error', 'Metadata Error', 'EISBN No Error', 'Image Error', 'Entity Error',
                                            'Tagging Error', 'Formatting Error', 'Text Error', 'Para Merge / Split Error', 'Listing Error',
                                            'Alignment / Indent Error', 'Internal Linking Error', 'External Linking Error', 'Text Spacing Error',
                                            'CSS Error', 'Rule Set Error', 'Top / Bottom Spacing Error', 'Epub Validator Error',
                                            'Correction Error', 'Navigation Error', 'Hyphenation Error', 'Table Error',
                                          ].map(c => (
                                            <option key={c} value={c}>{c}</option>
                                          ))}
                                        </select>
                                        <button
                                          type="button"
                                          disabled={!reviseFixCategories[pt.id]}
                                          onClick={async () => {
                                            try {
                                              const { data } = await api.put(`/bod/jobs/${job.id}/revise-points/${pt.id}`, {
                                                status: 'fixed',
                                                error_category: reviseFixCategories[pt.id],
                                                fix_note: (reviseFixNotes[pt.id] || '').trim() || undefined,
                                              })
                                              setJob((prev: any) => prev ? { ...prev, reopen_history: data.reopen_history } : prev)
                                              toast.success(`Point #${ptIdx + 1} marked as fixed`)
                                            } catch (err: any) {
                                              toast.error(err?.response?.data?.detail || 'Failed to mark fixed')
                                            }
                                          }}
                                          className="px-2 py-1 rounded text-[10px] font-bold bg-emerald-600 text-white hover:bg-emerald-700 shrink-0 cursor-pointer"
                                        >
                                          Mark Fixed
                                        </button>
                                      </div>
                                    )}
                                  </div>
                                  {Array.isArray(pt.attachments) && pt.attachments.length > 0 && (
                                    <div className="flex flex-wrap gap-1.5 pt-1 border-t border-border/30">
                                      {pt.attachments.map((att: any, aIdx: number) => (
                                        <a
                                          key={aIdx}
                                          href={`/api/v2/bod/jobs/${job.id}/reopen-attachments/${record.revision}/${encodeURIComponent(att.saved_filename || att.filename)}`}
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
                        )}

                        {/* Attached Files (if any, only when no structured points) */}
                        {(!record.points || record.points.length === 0) && record.attachments && Array.isArray(record.attachments) && record.attachments.length > 0 && (
                          <div className="space-y-1.5 pt-1 border-t border-border/40">
                            <p className="text-[10px] font-bold uppercase tracking-wider text-muted m-0 flex items-center gap-1">
                              <Paperclip size={11} className="text-rose-500" />
                              Attached Files ({record.attachments.length})
                            </p>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                              {record.attachments.map((att: any, aIdx: number) => {
                                const rev = record.revision
                                const downloadUrl = `/api/v2/bod/jobs/${job.id}/reopen-attachments/${rev}/${encodeURIComponent(att.saved_filename || att.filename)}`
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
                                      <div className="p-1.5 rounded bg-muted/20 text-muted group-hover/att:text-rose-600 group-hover/att:bg-rose-500/10 shrink-0">
                                        {isImg ? <ImageIcon size={14} /> : isSheet ? <FileSpreadsheet size={14} /> : <FileText size={14} />}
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
                                    <Download size={14} className="text-muted group-hover/att:text-rose-600 shrink-0 mr-1" />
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

      {/* QC Completion Modal */}
      {showQCModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setShowQCModal(false)} />
          <div className="relative bg-card rounded-xl shadow-2xl w-full max-w-xl flex flex-col max-h-[85vh] border border-border">
            <div className="px-6 py-4 border-b border-border flex justify-between items-center bg-muted/5 rounded-t-xl">
              <h2 className="text-lg font-bold flex items-center gap-2">
                <CheckCircle className="text-emerald-500" size={20} />
                Quality Control (Books on Demand)
              </h2>
              <button onClick={() => setShowQCModal(false)} className="text-muted hover:text-text transition-colors">
                &times;
              </button>
            </div>

            <div className="p-6 flex-1 overflow-y-auto space-y-6">
              {/* Stage 1 */}
              <div className="p-4 rounded-lg border bg-emerald-500/10 border-emerald-500/20">
                <div className="flex items-center gap-3">
                  <div className="w-8 h-8 rounded-full flex items-center justify-center bg-emerald-500/20 text-emerald-500">
                    <CheckCircle size={16} />
                  </div>
                  <div className="w-full">
                    <h4 className="font-semibold text-sm">Stage 1: ACE Validation</h4>
                    <p className="text-xs text-muted mb-2">
                      Upload the ACE validation report (.zip)
                    </p>
                    <input
                      type="file"
                      accept=".zip"
                      onChange={(e) => setAceFile(e.target.files?.[0] || null)}
                      className="block w-full text-xs text-slate-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:font-semibold file:bg-emerald-50 file:text-emerald-700 hover:file:bg-emerald-100 border border-border rounded-md"
                    />
                  </div>
                </div>
              </div>

              {/* Stage 2 */}
              <div className="p-4 rounded-lg border bg-emerald-500/10 border-emerald-500/20">
                <div className="flex items-center gap-3">
                  <div className="w-8 h-8 rounded-full flex items-center justify-center bg-emerald-500/20 text-emerald-500">
                    <CheckCircle size={16} />
                  </div>
                  <div className="w-full">
                    <h4 className="font-semibold text-sm">Stage 2: Epub Check Validation</h4>
                    <p className="text-xs text-muted mb-2">
                      Upload the Epubcheck report (.txt)
                    </p>
                    <input
                      type="file"
                      accept=".txt"
                      onChange={(e) => setEpubcheckFile(e.target.files?.[0] || null)}
                      className="block w-full text-xs text-slate-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:font-semibold file:bg-emerald-50 file:text-emerald-700 hover:file:bg-emerald-100 border border-border rounded-md"
                    />
                  </div>
                </div>
              </div>

              {/* Stage 3 */}
              <div className="p-4 rounded-lg border bg-blue-500/10 border-blue-500/20">
                <div className="flex gap-3">
                  <div className="mt-0.5 w-8 h-8 rounded-full flex shrink-0 items-center justify-center bg-blue-500/20 text-blue-500">
                    3
                  </div>
                  <div>
                    <h4 className="font-semibold text-sm">Stage 3: Manual Verification</h4>
                    <p className="text-xs text-muted mt-1 mb-3">
                      Please verify the contents match the original PDF structure and text before marking as complete.
                    </p>
                    <label className="flex items-center gap-2 text-sm cursor-pointer">
                      <input
                        type="checkbox"
                        className="w-4 h-4 rounded border-gray-300 text-primary focus:ring-primary"
                        checked={qcChecks.manualQC}
                        onChange={(e) => setQcChecks(prev => ({ ...prev, manualQC: e.target.checked }))}
                      />
                      <span className="select-none font-medium text-text">I have manually verified the EPUB output.</span>
                    </label>
                  </div>
                </div>
              </div>
            </div>

            <div className="px-6 py-4 border-t border-border flex justify-end gap-3 bg-muted/5 rounded-b-xl">
              <Button variant="outline" onClick={() => setShowQCModal(false)}>
                Cancel
              </Button>
              <Button
                onClick={() => advanceStage()}
                disabled={!qcChecks.manualQC || isAdvancing || isUploadingReports || !aceFile || !epubcheckFile}
                className="bg-emerald-600 hover:bg-emerald-700 text-white min-w-[140px]"
              >
                {(isAdvancing || isUploadingReports) ? (
                  <span className="flex items-center gap-2"><Loader2 size={16} className="animate-spin" /> {isUploadingReports ? 'Uploading...' : 'Completing...'}</span>
                ) : (
                  <span className="flex items-center gap-2"><CheckCircle size={16} /> Complete & Move to Dispatch</span>
                )}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* History CSV Preview Modal */}
      {showHistoryModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <div className="bg-card border border-border rounded-xl shadow-2xl max-w-3xl w-full max-h-[85vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150">
            <div className="px-6 py-4 border-b border-border flex items-center justify-between bg-muted/10">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-emerald-500/10 text-emerald-600 rounded-lg">
                  <FileSpreadsheet size={18} />
                </div>
                <div>
                  <h3 className="font-bold text-base text-text m-0">history.csv Preview</h3>
                  <p className="text-xs text-muted m-0">Generated deliverable metadata record for BOD dispatch</p>
                </div>
              </div>
              <button
                onClick={() => setShowHistoryModal(false)}
                className="p-1 rounded-lg hover:bg-accent text-muted hover:text-text transition-colors"
              >
                <X size={18} />
              </button>
            </div>

            <div className="p-6 overflow-y-auto space-y-4">
              {historyCsvContent ? (
                (() => {
                  const lines = historyCsvContent.trim().split('\n')
                  const headers = lines[0] ? lines[0].split(',') : []
                  const values = lines[1] ? lines[1].split(',') : []

                  return (
                    <div className="space-y-4">
                      <div className="border border-border/80 rounded-xl overflow-hidden shadow-xs">
                        <div className="overflow-x-auto">
                          <table className="w-full text-xs text-left">
                            <thead className="bg-muted/40 text-[10px] uppercase font-bold tracking-wider text-muted border-b border-border/70">
                              <tr>
                                {headers.map((h, idx) => (
                                  <th key={idx} className="px-3 py-2.5 whitespace-nowrap">
                                    {h.trim()}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-border/60 bg-background/50 font-mono text-xs">
                              <tr>
                                {values.map((v, idx) => (
                                  <td key={idx} className="px-3 py-2.5 whitespace-nowrap text-text font-medium">
                                    {v.trim() || <span className="text-muted/50 italic">—</span>}
                                  </td>
                                ))}
                              </tr>
                            </tbody>
                          </table>
                        </div>
                      </div>

                      <div>
                        <span className="text-[10px] font-bold uppercase tracking-wider text-muted block mb-1">
                          Raw CSV Content
                        </span>
                        <pre className="p-3 bg-muted/20 border border-border/60 rounded-lg text-xs font-mono text-text whitespace-pre-wrap break-all">
                          {historyCsvContent}
                        </pre>
                      </div>
                    </div>
                  )
                })()
              ) : (
                <div className="p-8 text-center text-muted text-sm">
                  No content found in history.csv
                </div>
              )}
            </div>

            <div className="px-6 py-3 border-t border-border flex items-center justify-between bg-muted/5">
              <span className="text-xs text-muted">Ready for delivery verification</span>
              <div className="flex items-center gap-2">
                <Button variant="outline" size="sm" onClick={() => setShowHistoryModal(false)}>
                  Close
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={downloadHistoryCsv}
                  className="bg-emerald-600 hover:bg-emerald-700 text-white font-semibold"
                  leftIcon={<Download size={14} />}
                >
                  Download CSV
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Hold / Support Status Modal */}
      {showHoldSupportModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setShowHoldSupportModal(false)} />
          <div className="relative bg-card rounded-xl shadow-2xl w-full max-w-2xl flex flex-col border border-border animate-in fade-in zoom-in-95 duration-150">
            <div className="px-6 py-4 border-b border-border flex justify-between items-center bg-muted/5 rounded-t-xl">
              <h2 className="text-lg font-bold flex items-center gap-2 text-text m-0">
                {holdSupportType === 'Active' ? (
                  <>
                    <CheckCircle className="text-emerald-500" size={20} />
                    Resolve Query / Resume Job
                  </>
                ) : (
                  <>
                    <AlertTriangle className="text-amber-500" size={20} />
                    Report Query / Hold Job
                  </>
                )}
              </h2>
              <button
                onClick={() => setShowHoldSupportModal(false)}
                className="text-muted hover:text-text transition-colors p-1 rounded-md"
              >
                <X size={18} />
              </button>
            </div>

            <form onSubmit={handleHoldSupportSubmit}>
              <div className="p-6 space-y-4">
                <div>
                  <label className="block text-xs font-bold uppercase tracking-wider text-muted mb-1.5">
                    Action / Target Status <span className="text-rose-500">*</span>
                  </label>
                  <Dropdown
                    value={holdSupportType}
                    onChange={(val) => setHoldSupportType(val as any)}
                    options={
                      job.status === 'Hold'
                        ? [
                          { value: 'Active', label: 'Active (Resolve Query & Resume Work)' },
                          { value: 'Support', label: 'Support (Internal Help / Technical Support)' }
                        ]
                        : job.status === 'Support'
                          ? [
                            { value: 'Active', label: 'Active (Resolve Query & Resume Work)' },
                            { value: 'Hold', label: 'Hold (Customer Support Query / External Hold)' }
                          ]
                          : [
                            { value: 'Support', label: 'Support (Internal Help / Technical Support)' },
                            { value: 'Hold', label: 'Hold (Customer Support Query / External Hold)' }
                          ]
                    }
                    className="w-full"
                  />
                  <p className="text-[11px] text-muted mt-1.5 leading-relaxed">
                    {holdSupportType === 'Support' && 'Marks job as needing internal technical assistance or team support.'}
                    {holdSupportType === 'Hold' && 'Puts job on Hold due to query with customer support or waiting for customer clarification.'}
                    {holdSupportType === 'Active' && 'Resolves any pending query and returns job to normal active workflow.'}
                  </p>
                </div>

                <div>
                  <label className="block text-xs font-bold uppercase tracking-wider text-muted mb-1.5">
                    {holdSupportType === 'Active' ? 'Resolution Notes / Reason' : 'Description / Query Reason'} <span className="text-rose-500">*</span>
                  </label>
                  <textarea
                    rows={4}
                    required
                    placeholder={
                      holdSupportType === 'Active'
                        ? 'Explain how the query was resolved or why the job is resuming...'
                        : 'Describe the query, customer issue, or internal assistance required...'
                    }
                    value={holdSupportDescription}
                    onChange={(e) => setHoldSupportDescription(e.target.value)}
                    className="w-full p-3 bg-background border border-border rounded-lg text-sm text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary resize-y"
                  />
                </div>

                {/* Screenshot & File Attachments */}
                <div>
                  <label className="block text-xs font-bold uppercase tracking-wider text-muted mb-1.5 flex items-center gap-1.5">
                    <Paperclip size={13} className="text-amber-500" />
                    Attach Screenshots / Reference Files <span className="text-[10px] text-muted font-normal lowercase">(optional)</span>
                  </label>
                  <div className="border border-dashed border-border hover:border-amber-500/50 rounded-lg p-3.5 text-center bg-muted/5 transition-colors">
                    <input
                      type="file"
                      id="hold-support-file-input"
                      multiple
                      accept="image/*,.pdf,.xlsx,.xls,.csv,.doc,.docx"
                      onChange={(e) => {
                        if (e.target.files) {
                          const newFiles = Array.from(e.target.files)
                          setHoldSupportFiles(prev => [...prev, ...newFiles])
                          e.target.value = ''
                        }
                      }}
                      className="hidden"
                    />
                    <label
                      htmlFor="hold-support-file-input"
                      className="cursor-pointer flex flex-col items-center justify-center gap-1.5 text-xs text-muted hover:text-text"
                    >
                      <Paperclip size={18} className="text-amber-500" />
                      <span>
                        <span className="font-semibold text-amber-600">Click to attach screenshot/file</span> or drag and drop
                      </span>
                      <span className="text-[10px] text-muted">
                        Supports screenshot images (.png, .jpg, .jpeg), PDF, Excel, Word
                      </span>
                    </label>
                  </div>

                  {holdSupportFiles.length > 0 && (
                    <div className="mt-2.5 space-y-1.5 max-h-36 overflow-y-auto pr-1">
                      {holdSupportFiles.map((file, fIdx) => (
                        <div
                          key={fIdx}
                          className="flex items-center justify-between gap-2 p-2 rounded-md bg-background border border-border text-xs"
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <File size={14} className="text-amber-500 shrink-0" />
                            <span className="font-medium text-text truncate max-w-[260px]">{file.name}</span>
                            <span className="text-[10px] text-muted shrink-0">({(file.size / 1024).toFixed(1)} KB)</span>
                          </div>
                          <button
                            type="button"
                            onClick={() => setHoldSupportFiles(prev => prev.filter((_, i) => i !== fIdx))}
                            className="text-muted hover:text-rose-600 p-1 rounded transition-colors"
                            title="Remove file"
                          >
                            <X size={14} />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              <div className="px-6 py-4 border-t border-border flex justify-end gap-3 bg-muted/5 rounded-b-xl">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setShowHoldSupportModal(false)}
                  disabled={isSubmittingHoldSupport}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  disabled={isSubmittingHoldSupport || !holdSupportDescription.trim()}
                  className={
                    holdSupportType === 'Hold'
                      ? 'bg-amber-600 hover:bg-amber-700 text-white min-w-[120px]'
                      : holdSupportType === 'Support'
                        ? 'bg-indigo-600 hover:bg-indigo-700 text-white min-w-[120px]'
                        : 'bg-emerald-600 hover:bg-emerald-700 text-white min-w-[120px]'
                  }
                >
                  {isSubmittingHoldSupport ? (
                    <span className="flex items-center gap-2"><Loader2 size={16} className="animate-spin" /> Submitting...</span>
                  ) : (
                    <span>{holdSupportType === 'Active' ? 'Resolve & Resume' : 'Submit'}</span>
                  )}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Auto Queries popup: every default query for this job, with Ask Customer / Resolve per open query */}
      {showQueriesModal && (() => {
        const queryRows = (job.hold_support_history || [])
          .filter((r: any) => r.query_key)
          .sort((a: any, b: any) => (bodQueryNumber(a) ?? 0) - (bodQueryNumber(b) ?? 0))
        const closeQueriesModal = () => {
          setShowQueriesModal(false)
          setAskCustomerQueryId(null)
          setAskCustomerMessage('')
          setQueryPopupFilter('all')
          setExpandedSentQueryId(null)
          setExpandedResolvedQueryId(null)
          setShowAllResolvedNotes(false)
          setShowAllSentMessages(false)
          setResolveReplyQueryId(null)
          setResolveReplyText('')
        }
        // Three groups that add up to the total: not sent, waiting on the customer, resolved
        const popupCounts = {
          notSent: queryRows.filter((r: any) => r.type === BOD_AUTO_QUERY_TYPE && r.status === 'Open').length,
          waiting: queryRows.filter((r: any) => r.type === 'Hold' && r.status === 'Open').length,
          resolved: queryRows.filter((r: any) => r.status === 'Resolved').length,
        }
        // A resolved query only has notes to show if the team or customer wrote something
        const hasResolutionNotes = (r: any) => !!r.resolution_notes && r.resolution_notes !== 'Resolved (no notes)'
        const matchesFilter = (r: any, f: 'all' | 'notSent' | 'waiting' | 'resolved') => {
          if (f === 'notSent') return r.type === BOD_AUTO_QUERY_TYPE && r.status === 'Open'
          if (f === 'waiting') return r.type === 'Hold' && r.status === 'Open'
          if (f === 'resolved') return r.status === 'Resolved'
          return true
        }
        const visibleRows = queryRows.filter((r: any) => matchesFilter(r, queryPopupFilter))
        const summaryCards: Array<{ key: 'all' | 'notSent' | 'waiting' | 'resolved'; label: string; hint: string; count: number; idle: string; active: string }> = [
          { key: 'all', label: 'All queries', hint: 'Everything on this job', count: queryRows.length, idle: 'bg-background border-border text-text hover:bg-accent', active: 'bg-slate-700 text-white border-slate-700' },
          { key: 'notSent', label: 'Open', hint: 'Open, not yet sent to the customer', count: popupCounts.notSent, idle: 'bg-background border-amber-400 text-amber-700 hover:bg-amber-50', active: 'bg-amber-600 text-white border-amber-600' },
          { key: 'waiting', label: 'Waiting on customer', hint: 'Sent and still open. Blocks the job', count: popupCounts.waiting, idle: 'bg-background border-sky-400 text-sky-800 hover:bg-sky-50', active: 'bg-sky-600 text-white border-sky-600' },
          { key: 'resolved', label: 'Not Present', hint: 'Closed, with notes', count: popupCounts.resolved, idle: 'bg-background border-emerald-400 text-emerald-700 hover:bg-emerald-50', active: 'bg-emerald-600 text-white border-emerald-600' },
        ]
        const busy = isResolvingQuery || isSubmittingAskCustomer
        // Titles and default customer messages come from the backend query catalog (config.BOD_QUERY_CATALOG)
        const catalog: Record<string, { title: string; customer_message: string }> = job.query_catalog || {}
        return (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
            <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={closeQueriesModal} />
            <div className="relative bg-card rounded-xl shadow-2xl w-full max-w-5xl h-[85vh] flex flex-col border border-border">
              <div className="px-6 py-4 border-b border-border flex justify-between items-center rounded-t-xl">
                <h2 className="text-lg font-bold flex items-center gap-2 text-amber-700 m-0">
                  <HelpCircle size={20} />
                  Preflight Queries
                  <span className="text-xs font-semibold text-muted">({openAutoQueryCount} open)</span>
                </h2>
                <button
                  onClick={closeQueriesModal}
                  className="text-muted hover:text-text transition-colors p-1 rounded-md"
                >
                  <X size={18} />
                </button>
              </div>

              {/* Summary filters: the groups add up to the total. Click one to filter; click again to clear */}
              <div className="px-6 py-3 border-b border-border flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  {summaryCards.map((card) => {
                    const active = queryPopupFilter === card.key
                    return (
                      <button
                        key={card.key}
                        type="button"
                        onClick={() => setQueryPopupFilter(active ? 'all' : card.key)}
                        aria-pressed={active}
                        title={card.hint}
                        className={`text-[11px] font-semibold px-3 py-1.5 rounded-md border whitespace-nowrap transition-all ${active ? card.active : card.idle}`}
                      >
                        {card.label} <span className="ml-1 font-bold">{card.count}</span>
                      </button>
                    )
                  })}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setShowAllSentMessages(!showAllSentMessages)}
                    aria-pressed={showAllSentMessages}
                    disabled={!queryRows.some((r: any) => r.sent_to_customer)}
                    title="Show or hide the message sent to the customer for every sent query"
                    className={`text-[11px] font-semibold px-3 py-1.5 rounded-md border transition-all disabled:opacity-40 ${showAllSentMessages
                      ? 'bg-sky-600 text-white border-sky-600'
                      : 'bg-background border-sky-400 text-sky-800 hover:bg-sky-50'
                      }`}
                  >
                    {showAllSentMessages ? 'Hide sent messages' : 'Show sent messages'}
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowAllResolvedNotes(!showAllResolvedNotes)}
                    aria-pressed={showAllResolvedNotes}
                    disabled={popupCounts.resolved === 0}
                    title="Show or hide the closing notes of every closed query"
                    className={`text-[11px] font-semibold px-3 py-1.5 rounded-md border transition-all disabled:opacity-40 ${showAllResolvedNotes
                      ? 'bg-emerald-600 text-white border-emerald-600'
                      : 'bg-background border-emerald-400 text-emerald-700 hover:bg-emerald-50'
                      }`}
                  >
                    {showAllResolvedNotes ? 'Hide closed notes' : 'Show closed notes'}
                  </button>
                </div>
              </div>

              <div className="flex-1 min-h-0 overflow-auto px-6 pb-6">
                <table className="w-full text-xs text-left border-collapse">
                  <thead>
                    <tr className="border-b border-border text-[11px] uppercase tracking-wider text-muted">
                      <th className="sticky top-0 z-10 bg-card border-b border-border py-2 pr-3 font-bold">Query ID</th>
                      <th className="sticky top-0 z-10 bg-card border-b border-border py-2 pr-3 font-bold">Query Title</th>
                      <th className="sticky top-0 z-10 bg-card border-b border-border py-2 pr-3 font-bold">Auto Query Check Statement</th>
                      <th className="sticky top-0 z-10 bg-card border-b border-border py-2 font-bold">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleRows.length === 0 && (
                      <tr>
                        <td colSpan={4} className="py-6 text-center text-muted">No queries in this group.</td>
                      </tr>
                    )}
                    {visibleRows.map((record: any) => {
                      const isOpen = record.status === 'Open'
                      const isSent = !!record.sent_to_customer
                      const isAsking = askCustomerQueryId === record.id
                      return (
                        <React.Fragment key={record.id}>
                          <tr className="border-b border-border/50 align-top">
                            <td className="py-3 pr-3 font-mono font-bold text-text whitespace-nowrap">{record.query_key}</td>
                            <td className="py-3 pr-3 text-text font-semibold">{catalog[record.query_key]?.title || record.query_key}</td>
                            <td className="py-3 pr-3 text-muted leading-relaxed">{record.query_reason}</td>
                            <td className="py-3 min-w-[260px]">
                              {!isOpen ? (
                                <div className="flex items-center gap-2 whitespace-nowrap">
                                  <button
                                    type="button"
                                    onClick={() => setExpandedResolvedQueryId(expandedResolvedQueryId === record.id ? null : record.id)}
                                    disabled={!hasResolutionNotes(record)}
                                    title={hasResolutionNotes(record) ? 'Show the resolution notes' : 'No resolution notes'}
                                    className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-700 hover:bg-emerald-500/25 inline-flex items-center gap-1"
                                  >
                                    ✓ Not Present {expandedResolvedQueryId === record.id ? '▴' : '▾'}
                                  </button>
                                  <div>
                                    <button
                                      type="button"
                                      disabled={busy}
                                      onClick={() => unresolveQuery(record)}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md border border-border text-text hover:bg-accent inline-flex items-center gap-1 disabled:opacity-50"
                                    >
                                      <RotateCcw size={13} /> Reopen
                                    </button>
                                  </div>
                                </div>
                              ) : isSent ? (
                                <div className="flex items-center gap-2 whitespace-nowrap">
                                  <button
                                    type="button"
                                    onClick={() => setExpandedSentQueryId(expandedSentQueryId === record.id ? null : record.id)}
                                    title="Show the message sent to the customer"
                                    className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-sky-100 text-sky-900 hover:bg-sky-200 inline-flex items-center gap-1"
                                  >
                                    Sent to customer {expandedSentQueryId === record.id ? '▴' : '▾'}
                                  </button>
                                  <div>
                                    <button
                                      type="button"
                                      disabled={busy}
                                      onClick={() => { setResolveReplyQueryId(record.id); setResolveReplyText('') }}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md bg-emerald-600 text-white hover:bg-emerald-700 inline-flex items-center gap-1 disabled:opacity-50"
                                    >
                                      <CheckCircle size={13} /> Close
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <div className="flex items-center gap-2 whitespace-nowrap">
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => { setAskCustomerQueryId(record.id); setAskCustomerMessage(record.finding || catalog[record.query_key]?.customer_message || '') }}
                                    className="text-xs font-semibold px-3 py-1.5 rounded-md border border-sky-400 text-sky-800 bg-[#E0F2FE] hover:bg-sky-100 inline-flex items-center gap-1 disabled:opacity-50"
                                  >
                                    <HelpCircle size={13} /> Query Customer
                                  </button>
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => quickResolveQuery(record)}
                                    className="text-xs font-semibold px-3 py-1.5 rounded-md bg-emerald-600 text-white hover:bg-emerald-700 inline-flex items-center gap-1 disabled:opacity-50"
                                  >
                                    <CheckCircle size={13} /> Not Present
                                  </button>
                                </div>
                              )}
                            </td>
                          </tr>

                          {isSent && (showAllSentMessages || expandedSentQueryId === record.id) && (
                            <tr className="border-b border-border/50">
                              <td colSpan={4} className="py-3">
                                <div className="bg-sky-50 border border-sky-200 rounded-lg p-3 space-y-1">
                                  <p className="text-[11px] font-bold uppercase tracking-wider text-muted m-0">Message sent to customer</p>
                                  <p className="text-xs text-text m-0 leading-relaxed break-words">
                                    {record.customer_question || record.finding || catalog[record.query_key]?.customer_message || ''}
                                  </p>
                                  {record.sent_to_customer_at && (
                                    <p className="text-[11px] text-muted m-0">Sent {formatDateTime(record.sent_to_customer_at)}</p>
                                  )}
                                </div>
                              </td>
                            </tr>
                          )}

                          {!isOpen && hasResolutionNotes(record) && (showAllResolvedNotes || expandedResolvedQueryId === record.id) && (
                            <tr className="border-b border-border/50">
                              <td colSpan={4} className="py-3">
                                <div className="bg-emerald-50 border border-emerald-200 rounded-lg p-3 space-y-1">
                                  <p className="text-[11px] font-bold uppercase tracking-wider text-muted m-0">
                                    {record.sent_to_customer ? 'Customer reply' : 'Closing notes'}
                                  </p>
                                  <p className="text-xs text-text m-0 leading-relaxed break-words whitespace-pre-wrap">
                                    {record.resolution_notes}
                                  </p>
                                  <p className="text-[11px] text-muted m-0">
                                    Closed by {record.resolved_by || 'Unknown'}{record.resolved_at ? ` · ${formatDateTime(record.resolved_at)}` : ''}
                                  </p>
                                </div>
                              </td>
                            </tr>
                          )}

                          {resolveReplyQueryId === record.id && (
                            <tr className="border-b border-border/50">
                              <td colSpan={4} className="py-3">
                                <div className="space-y-2 bg-accent/30 rounded-lg p-3">
                                  <label className="text-[11px] font-bold uppercase tracking-wider text-muted block">
                                    Customer reply (reason for closing)
                                  </label>
                                  <textarea
                                    rows={3}
                                    value={resolveReplyText}
                                    onChange={(e) => setResolveReplyText(e.target.value)}
                                    disabled={isResolvingQuery}
                                    placeholder="Type the reason the customer gave..."
                                    className="w-full p-2.5 bg-card border border-border rounded-lg text-xs text-text placeholder:text-muted/60 focus:outline-none focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 resize-y"
                                  />
                                  <div className="flex justify-end gap-2">
                                    <button
                                      type="button"
                                      disabled={isResolvingQuery}
                                      onClick={() => { setResolveReplyQueryId(null); setResolveReplyText('') }}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md border border-border text-muted hover:bg-accent"
                                    >
                                      Cancel
                                    </button>
                                    <button
                                      type="button"
                                      disabled={isResolvingQuery || !resolveReplyText.trim()}
                                      onClick={() => submitResolveReply(record)}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50"
                                    >
                                      {isResolvingQuery ? 'Saving...' : 'Save and close'}
                                    </button>
                                  </div>
                                </div>
                              </td>
                            </tr>
                          )}

                          {isAsking && (
                            <tr className="border-b border-border/50">
                              <td colSpan={4} className="py-3">
                                <div className="space-y-2 bg-accent/30 rounded-lg p-3">
                                  <label className="text-[11px] font-bold uppercase tracking-wider text-muted block">
                                    Customer message (default query message, edit if needed)
                                  </label>
                                  <textarea
                                    rows={3}
                                    value={askCustomerMessage}
                                    onChange={(e) => setAskCustomerMessage(e.target.value)}
                                    disabled={isSubmittingAskCustomer}
                                    className="w-full p-2.5 bg-card border border-border rounded-lg text-xs text-text focus:outline-none focus:ring-2 focus:ring-sky-500/20 focus:border-sky-500 resize-y"
                                  />
                                  <div className="flex justify-end gap-2">
                                    <button
                                      type="button"
                                      disabled={isSubmittingAskCustomer}
                                      onClick={() => { setAskCustomerQueryId(null); setAskCustomerMessage('') }}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md border border-border text-muted hover:bg-accent"
                                    >
                                      Cancel
                                    </button>
                                    <button
                                      type="button"
                                      disabled={isSubmittingAskCustomer || !askCustomerMessage.trim()}
                                      onClick={() => submitAskCustomer(record)}
                                      className="text-xs font-semibold px-3 py-1.5 rounded-md bg-sky-600 text-white hover:bg-sky-700 disabled:opacity-50"
                                    >
                                      {isSubmittingAskCustomer ? 'Saving...' : 'Save'}
                                    </button>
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
            </div>
          </div>
        )
      })()}

      {/* Reopen Job Modal */}
      {showReopenModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setShowReopenModal(false)} />
          <div className="relative bg-card rounded-xl shadow-2xl w-full max-w-2xl flex flex-col border border-border animate-in fade-in zoom-in-95 duration-150">
            <div className="px-6 py-4 border-b border-border flex justify-between items-center bg-[#FCE4D6]/50 rounded-t-xl">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-[#FCE4D6] text-[#C2410C]">
                  <RotateCcw size={18} className="text-[#EA580C]" />
                </div>
                <div>
                  <h2 className="text-base font-bold text-[#7C2D12] m-0">
                    Reopen Job for Revision
                  </h2>
                  <p className="text-[10px] text-muted m-0 truncate max-w-[260px]" title={job.isbn || job.pdf_filename}>
                    {job.isbn || job.pdf_filename}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowReopenModal(false)}
                className="text-muted hover:text-text transition-colors p-1 rounded-md"
              >
                <X size={18} />
              </button>
            </div>

            <form onSubmit={handleReopenSubmit}>
              <div className="p-6 space-y-4 max-h-[65vh] overflow-y-auto">
                <label className="block text-xs font-bold uppercase tracking-wider text-muted">
                  Revise Points / Issues <span className="text-rose-500">*</span>
                </label>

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
                          id={`internal-reopen-pt-file-${pIdx}`}
                          multiple
                          accept="image/*,.pdf,.txt,.xlsx,.xls,.csv,.doc,.docx"
                          onChange={async (e) => {
                            if (e.target.files && job?.id) {
                              const newFiles = Array.from(e.target.files)
                              e.target.value = ''
                              for (const f of newFiles) {
                                try {
                                  const fd = new FormData()
                                  fd.append('file', f)
                                  const { data } = await api.post(`/bod/jobs/${job.id}/reopen-draft/upload`, fd, {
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
                          htmlFor={`internal-reopen-pt-file-${pIdx}`}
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
                  onClick={() => setReopenPoints(prev => [...prev, { description: '', files: [], draftAttachments: [] }])}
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
                  onClick={() => setShowReopenModal(false)}
                  disabled={isSubmittingReopen}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  disabled={isSubmittingReopen || reopenPoints.every(p => !p.description.trim())}
                  className="bg-[#EA580C] hover:bg-[#C2410C] text-white min-w-[130px]"
                >
                  {isSubmittingReopen ? (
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

      {/* Missing Cover Confirmation Modal */}
      {showMissingCoverModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4">
          <div className="bg-card w-full max-w-md rounded-xl shadow-2xl border border-border overflow-hidden animate-in fade-in zoom-in-95 duration-200">
            <div className="px-6 py-4 border-b border-border flex items-center justify-between bg-amber-500/5">
              <div className="flex items-center gap-2.5 text-amber-600">
                <AlertTriangle size={20} />
                <h3 className="text-base font-bold m-0 text-text">Cover Missing</h3>
              </div>
              <button
                onClick={() => setShowMissingCoverModal(false)}
                className="text-muted hover:text-text p-1 rounded-lg transition-colors"
                disabled={isDownloadingSourceZip}
              >
                <X size={18} />
              </button>
            </div>
            <div className="p-6 space-y-2 text-sm text-text/90">
              <p className="m-0">
                Cover image is missing for <span className="font-semibold text-text">{job.pdf_filename}</span>.
              </p>
              <p className="m-0 text-xs text-muted">
                Only the PDF will be included in <span className="font-mono font-semibold text-text">{resolveBodJobEisbn(job) || `job_${job.id}`}.zip</span>. Do you want to download anyway or cancel?
              </p>
            </div>
            <div className="px-6 py-4 border-t border-border flex justify-end gap-3 bg-muted/5">
              <Button
                type="button"
                variant="outline"
                onClick={() => setShowMissingCoverModal(false)}
                disabled={isDownloadingSourceZip}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="primary"
                onClick={executeDownloadSourceZip}
                disabled={isDownloadingSourceZip}
                leftIcon={isDownloadingSourceZip ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              >
                {isDownloadingSourceZip ? 'Downloading...' : 'Download Anyway'}
              </Button>
            </div>
          </div>
        </div>
      )}
      {showSuspendModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => !isSuspending && setShowSuspendModal(false)} />
          <div className="relative bg-card rounded-xl shadow-2xl w-full max-w-md border border-border overflow-hidden">
            <div className="px-5 py-4 border-b border-border flex justify-between items-center">
              <h3 className="text-base font-bold text-rose-600 flex items-center gap-2 m-0">
                <XCircle size={18} />
                Suspend Job
              </h3>
              <button
                type="button"
                onClick={() => !isSuspending && setShowSuspendModal(false)}
                className="text-muted hover:text-text p-1 rounded-md"
              >
                <X size={16} />
              </button>
            </div>
            <form onSubmit={handleConfirmSuspend} className="p-5 space-y-4">
              <p className="text-xs text-muted m-0">
                Suspending this job will stop it from proceeding further. Please provide a reason:
              </p>
              <textarea
                value={suspendReason}
                onChange={(e) => setSuspendReason(e.target.value)}
                rows={3}
                required
                placeholder="Enter reason for suspending..."
                className="w-full rounded-lg border border-border bg-background px-3 py-2 text-xs text-text placeholder:text-muted focus:outline-none focus:ring-1 focus:ring-rose-500 focus:border-rose-500"
              />
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setShowSuspendModal(false)}
                  disabled={isSuspending}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  disabled={isSuspending || !suspendReason.trim()}
                  className="bg-rose-600 hover:bg-rose-700 text-white"
                >
                  {isSuspending ? 'Suspending...' : 'Confirm Suspend'}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
      {showIgnoredErrorsModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <div className="bg-card border border-border rounded-xl shadow-xl w-full max-w-4xl max-h-[85vh] flex flex-col overflow-hidden">
            <div className="px-5 py-3.5 border-b border-border flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-text m-0">Ignored Errors</h3>
                <p className="text-xs text-muted m-0 mt-0.5">{job?.title || job?.project_name || job?.isbn}</p>
              </div>
              <button
                onClick={() => setShowIgnoredErrorsModal(false)}
                className="text-muted hover:text-text p-1 rounded"
              >
                <X size={18} />
              </button>
            </div>
            <div className="p-4 overflow-auto">
              {loadingIgnoredErrors ? (
                <div className="text-xs text-muted py-8 text-center">Loading ignored errors...</div>
              ) : ignoredErrorsItems.length === 0 ? (
                <div className="text-xs text-muted py-8 text-center">No ignored errors recorded for this job.</div>
              ) : (
                <table className="w-full text-xs border-collapse border border-border">
                  <thead>
                    <tr className="bg-muted/30">
                      <th className="px-2.5 py-2 text-left border border-border">Stage</th>
                      <th className="px-2.5 py-2 text-left border border-border">Rule ID</th>
                      <th className="px-2.5 py-2 text-left border border-border">File</th>
                      <th className="px-2.5 py-2 text-center border border-border">Line</th>
                      <th className="px-2.5 py-2 text-left border border-border">Snippet</th>
                      <th className="px-2.5 py-2 text-left border border-border">Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ignoredErrorsItems.map((item, idx) => (
                      <tr key={idx} className="border-b border-border/60">
                        <td className="px-2.5 py-1.5 border border-border whitespace-nowrap">{item.stage || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border font-mono whitespace-nowrap">{item.rule_id || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border max-w-[180px] truncate" title={item.file_name || ''}>{item.file_name || '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border text-center">{item.line_number ?? '-'}</td>
                        <td className="px-2.5 py-1.5 border border-border max-w-[180px] truncate font-mono" title={item.snippet || ''}>{item.snippet || '-'}</td>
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

      {showCsvInfoModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <div className="bg-card border border-border rounded-xl shadow-xl w-full max-w-2xl max-h-[85vh] flex flex-col overflow-hidden">
            <div className="px-5 py-3.5 border-b border-border flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-text m-0">CSV Metadata</h3>
                {job?.source_csv_filename && (
                  <p className="text-xs text-muted m-0 mt-0.5">Source: {job.source_csv_filename}</p>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={downloadSourceCsv}
                  leftIcon={<Download size={13} />}
                >
                  Download CSV
                </Button>
                <button
                  onClick={() => setShowCsvInfoModal(false)}
                  className="text-muted hover:text-text p-1 rounded"
                >
                  <X size={18} />
                </button>
              </div>
            </div>
            <div className="p-4 overflow-y-auto">
              {job?.csv_extra_data && Object.keys(job.csv_extra_data).length > 0 ? (
                <table className="w-full text-xs border-collapse border border-border">
                  <thead>
                    <tr className="bg-muted/30">
                      <th className="px-3 py-2 text-left border border-border font-semibold text-text">Field</th>
                      <th className="px-3 py-2 text-left border border-border font-semibold text-text">Value</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(job.csv_extra_data).map(([k, v]) => (
                      <tr key={k} className="border-b border-border/60">
                        <td className="px-3 py-1.5 border border-border font-medium text-muted">{k}</td>
                        <td className="px-3 py-1.5 border border-border text-text break-all">{v !== null && v !== undefined && String(v) !== '' ? String(v) : '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="text-xs text-muted m-0">No extra CSV metadata recorded.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
