/**
 * ChapterFilePage
 * Self-loading enterprise file manager for a chapter.
 * Reads projectId / chapterId / clientId from URL params.
 * Fetches FileRecord[] from GET /projects/{id}/chapters/{id}/files.
 * All 17 action buttons are enabled when db_id is populated from the API.
 */
import { useState, useMemo, useEffect, useRef, cloneElement, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  getFilteredRowModel,
  useReactTable,
  type SortingState,
} from '@tanstack/react-table'
import { useQueryClient } from '@tanstack/react-query'
import * as Tooltip from '@radix-ui/react-tooltip'
import {
  ArrowDownToLine, ArrowLeft, BookCheck, ChevronRight, ChevronUp, ChevronDown,
  Code2, Download, ExternalLink, Eye, File, FileCode, FileOutput, FilePen, FileText,
  Copy, FolderOpen, History, Image, Languages, Layers, Loader2, Lock, LogIn, LogOut,
  ScanLine, Search, ShieldCheck, Sparkles, Trash2,
  Upload, Wrench, X, CheckCircle2, Archive, ClipboardCheck, Type, FolderArchive, Layout, Printer, BookOpen, RotateCcw,
  Package,
} from 'lucide-react'
import { FOLDER_CONFIG, COLUMN_DEFINITIONS, fileTypeIcon, isProcessingActionVisibleForStage, getFolderConfigForChapter } from '@/config/fileManagerConfig'
import type { FolderKey, ColumnKey, ProcessingActionKey } from '@/config/fileManagerConfig'
import { BulkUploadModal } from '@/components/BulkUploadModal'
import { formatDateTime } from '@/utils/dateUtils'
import { FileDetailPanel } from '@/features/projects/components/FileDetailPanel'
import { ReferenceCheckModal } from '@/features/projects/components/ReferenceCheckModal'
import { XmlToIndesignModal } from '@/components/XmlToIndesignModal'
import { ArtValidationModal } from '@/components/ArtValidationModal'
import { AssessmentPreview } from '@/features/artAssessment/AssessmentPreview'
import { Modal } from '@/components/ui/Modal'
import { chaptersApi } from '@/api/chapters'
import { useStageActionsStore } from '@/store/useStageActionsStore'

import {
  startProcessingJob,
  startStructuring,
  startLanguageEdit,
  startPpdGeneration, startManuscriptAnalysisQa, startPreEditingQa, startPermissionsCheck, startCreditExtraction,
  startBiasScan, startWordToXml, startWordToIndesign, getProcessingStatus, startIndesignToXml, startExtractDesignCss, startExtractDesignStyle, startStyleValidation, startStyleMatchDesign, startViewProof, startInddToProof,
  startIndesignToXhtml, startXhtmlToIndesign,
} from '@/api/processing'
import { cancelFileLock, deleteFile, downloadFile, downloadIndesignPackage, downloadWithLock, copyArtInputToArt, generateFigureAssessment, generateFigurePdf } from '@/api/files'
import { saveBlob } from '@/utils/download'
import {
  CheckinModal, ChapterTimeReportModal, FileLockHistoryModal, ForceReleaseModal, LockElapsed,
  formatDuration, isEditorLock, lockKindLabel,
} from '@/features/fileLocks'
import { getApiErrorMessage } from '@/api/client'
import { useChapterFilesQuery } from '@/features/projects/useChapterFilesQuery'
import { useChapterFoldersQuery } from '@/features/projects/chapterFolders/useChapterFoldersQuery'
import {
  FolderBreadcrumb, FolderRows, FolderTree, useChapterFolderActions,
} from '@/features/projects/chapterFolders/ChapterFolders'
import {
  FILE_DRAG_TYPE, childrenOf, folderCategoryForKey, folderPathLabel, sameCategory,
} from '@/features/projects/chapterFolders/folderUtils'
import { ArrowLeftRight, FolderPlus, PencilLine } from 'lucide-react'
import { RenameFileDialog } from '@/components/files/RenameFileDialog'
import { uiPaths } from '@/utils/appPaths'
import { openInWordWithFallback } from '@/utils/openInWord'
import apiClient from '@/api/client'
import { toast } from '@/store/useToastStore'
import type { FileRecord } from '@/types/api'
import { useRBAC } from '@/hooks/useRBAC'
import { useUsersStore } from '@/stores/usersStore'

// ── Types ──────────────────────────────────────────────────────────────────

export interface FileRow {
  id: string    // unique key: "{subfolder}::{file_name}"
  db_id?: number    // numeric DB file ID — required for all processing/edit actions
  // Grouping: rows whose source_file_id points at another row's db_id render
  // nested (indented) under that parent. Populated for derived artefacts like
  // Figure PDFs generated from a specific source file.
  source_file_id?: number
  child_count?: number   // populated on parent rows for the toggle affordance
  is_child?: boolean     // true when this row is nested under a parent
  subfolder: string
  file_name: string
  file_size: string
  size_bytes: number
  uploaded_by: string
  uploaded_on: string
  path: string
  // Lock / processing status — sourced from FileRecord.lock
  isLocked?: boolean
  lockedBy?: string | null
  lockedAt?: string | null
  webdavLocked?: boolean
  webdavLockedBy?: string | null
  webdavLockedAt?: string | null
  // File lock sessions (download with lock / editor open)
  lockKind?: string | null
  lockStartedAt?: string | null
  lockStageName?: string | null
  lockedByMe?: boolean
  canForceRelease?: boolean
  version?: number
  pageCount?: number
  dpi?: number
  width?: number
  height?: number
  validationStatus?: string
  colorProfile?: string
  xmlType?: string
  packageStatus?: string
  reviewer?: string
  reviewStatus?: string
  /** Chapter sub-folder the file is shown in (null = category top level). */
  folder_id?: number | null
  /** "Figures › Chapter 1" — shown next to search hits from other folders. */
  folderPath?: string
  /** Server says this viewer may rename the file (stage owner / project PM / Admin). */
  canRename?: boolean
}

interface LegacyFileEntry {
  file_name: string
  path: string
  file_size: string
  size_bytes: number
  uploaded_by: string
  uploaded_on: string
}

interface ChapterFilePageProps {
  // All props are optional — component self-loads from URL params when absent
  chapterFolderData?: {
    chapter_name: string
    folder: string
    files: Record<string, LegacyFileEntry[]>
  } | null
  projectId?: number
  chapterId?: number
  chapterName?: string
  chapterTitle?: string | null
  clientId?: string
  clientName?: string
  projectName?: string
  stageName?: string
  isAssigned?: boolean
  onRefresh?: () => void
  onProceed?: () => void
  onRevert?: () => void
  prevStageName?: string | null
  isReverting?: boolean
  /** Rendered as a slim strip directly under the header (the chapter's workflow: assign → hand back → review → move). */
  workflowStrip?: ReactNode
  /** Why the viewer can't change files (tooltip on the "View only" chip and disabled buttons). */
  readOnlyReason?: string
}

// ── Helpers ────────────────────────────────────────────────────────────────

// Builds the ChapterEditorPage ".../view/{subfolder}/{filename}" URL for a row.
// Shared by openEditor() (double-click) and the filename-cell single-click
// handler, so the two never drift apart again.
function buildFileViewPath(row: FileRow, pid: number, cid: number, cliId?: string) {
  const base = cliId
    ? `/clients/${cliId}/projects/${pid}/chapters/${cid}`
    : `/projects/${pid}/chapters/${cid}`
  return `${base}/view/${encodeURIComponent(row.subfolder)}/${encodeURIComponent(row.file_name)}`
}

// Image extensions the Image Editor convert action can produce (or is fed
// with). A non-original file with one of these extensions lives in the
// dedicated "Converted" folder rather than its source's category folder.
// EPS is deliberately excluded from the "convertible-outputs" set because
// user-uploaded EPS files are the primary source format — keeping them in
// their category folder as originals is the whole point of this split.
const CONVERTED_IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'tif', 'tiff', 'gif', 'bmp', 'webp'])

function fileExt(filename: string): string {
  const i = filename.lastIndexOf('.')
  return i >= 0 ? filename.slice(i + 1).toLowerCase() : ''
}

function isConvertedImage(file: { filename: string; is_original?: boolean }): boolean {
  return file.is_original === false && CONVERTED_IMAGE_EXTS.has(fileExt(file.filename))
}

function categoryToFolderKey(category: string, chapterName: string): FolderKey {
  const c = category.toLowerCase()
  const chName = chapterName.toLowerCase()
  if (chName === 'design') {
    if (c === 'indesign') return 'indesign'
    if (c === 'pdf') return 'pdf'
    if (c === 'template/indesign') return 'template_indesign'
    if (c === 'template/common art') return 'template_common_art'
    if (c === 'template/font') return 'template_font'
    if (c === 'template/library') return 'template_library'
    if (c === 'template') return 'template'
    if (c === 'print preset') return 'print_preset'
  }
  if (chName === 'cover') {   // Cover track folders (config COVER_FOLDER_CONFIG)
    if (c === 'input') return 'cover_input'
    if (c === 'images') return 'images'
    if (c === 'font') return 'font'
    if (c === 'pdf') return 'pdf'
  }
  if (chName === 'ce support') {
    if (c === 'style sheet template') return 'stylesheet_template'
  }
  if (c === 'manuscript') return 'manuscript'
  if (c === 'art') return 'art'
  // Art track Input folder; other chapters have no Input folder, so show it under Art.
  if (c === 'art input') return chName.includes('art') && !chName.startsWith('inputs') ? 'art_input' : 'art'
  if (c === 'indesign') return 'indesign'
  if (c === 'proof') return 'proof'
  if (c === 'xml') return 'xml'
  if (c === 'backup') return 'backup'
  return 'misc'
}

// Folder resolution used by the chapter file list. Splits converted image
// outputs into their own folder so the source category (Art / InDesign /
// etc.) shows only originals; everything else falls back to the plain
// category → folder mapping.
function fileToFolderKey(
  file: { category: string; filename: string; is_original?: boolean },
  chapterName: string,
): FolderKey {
  if (isConvertedImage(file)) return 'converted'
  if (chapterName.toLowerCase().startsWith('inputs') && file.category.toLowerCase() === 'input') {
    const ext = file.filename.split('.').pop()?.toLowerCase() || ''
    if (['doc', 'docx', 'rtf', 'txt'].includes(ext)) return 'manuscript'
    if (['eps', 'tif', 'tiff', 'png', 'jpg', 'jpeg', 'svg', 'gif', 'bmp', 'webp', 'psd', 'ai'].includes(ext)) return 'art'
    if (['indd', 'idml', 'indt'].includes(ext)) return 'indesign'
    return 'misc'
  }
  return categoryToFolderKey(file.category, chapterName)
}

function fmtDate(iso: string) {
  if (!iso) return '—'
  return formatDateTime(iso, 'en-GB', {
    day: '2-digit', month: 'short', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
    second: undefined,
  })
}

function FolderIcon({ name, size = 14, color }: { name: string; size?: number; color?: string }) {
  const s = color ? { color } : {}
  switch (name) {
    case 'FileText': return <FileText size={size} style={s} className="flex-shrink-0" />
    case 'Image': return <Image size={size} style={s} className="flex-shrink-0" />
    case 'Layers': return <Layers size={size} style={s} className="flex-shrink-0" />
    case 'Code2': return <Code2 size={size} style={s} className="flex-shrink-0" />
    case 'FolderOpen': return <FolderOpen size={size} style={s} className="flex-shrink-0" />
    case 'ClipboardCheck': return <ClipboardCheck size={size} style={s} className="flex-shrink-0" />
    case 'Archive': return <Archive size={size} style={s} className="flex-shrink-0" />
    case 'Type': return <Type size={size} style={s} className="flex-shrink-0" />
    case 'FolderArchive': return <FolderArchive size={size} style={s} className="flex-shrink-0" />
    case 'Layout': return <Layout size={size} style={s} className="flex-shrink-0" />
    case 'Printer': return <Printer size={size} style={s} className="flex-shrink-0" />
    case 'FileCode': return <FileCode size={size} style={s} className="flex-shrink-0" />
    case 'BookOpen': return <BookOpen size={size} style={s} className="flex-shrink-0" />
    default: return <File size={size} style={s} className="flex-shrink-0" />
  }
}

function IndeterminateCheckbox({ checked, indeterminate, onChange, onClick }: {
  checked: boolean; indeterminate?: boolean
  onChange?: React.ChangeEventHandler<HTMLInputElement>
  onClick?: React.MouseEventHandler<HTMLInputElement>
}) {
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = !checked && (indeterminate ?? false)
  }, [checked, indeterminate])
  return (
    <input ref={ref} type="checkbox" checked={checked}
      onChange={onChange ?? (() => { })} onClick={onClick}
      className="w-3.5 h-3.5 rounded border-border accent-primary cursor-pointer flex-shrink-0" />
  )
}

// ── Column helper ──────────────────────────────────────────────────────────

const col = createColumnHelper<FileRow>()

// ── Actions dropdown ───────────────────────────────────────────────────────

type ConfirmStep = {
  actionName: string
  jobFn: () => Promise<unknown>
  // When set, fire() polls /processing-status after the job starts so a
  // background failure (e.g. an unreachable PPH server) surfaces as a toast
  // instead of silently leaving the user with only the "started" message.
  pollFileId?: number
  pollProcessType?: string
  // Shown in the confirm box / toasts when the step runs on several files at once.
  fileLabel?: string
}

const POLL_INTERVAL_MS = 5_000
const POLL_TIMEOUT_MS = 600_000 // 10 minutes, matches structuring's poll timeout

function IconTooltipButton({
  title, onClick, className, children, asChild, disabled,
}: {
  title: string
  onClick?: () => void
  className: string
  children: React.ReactElement
  asChild?: boolean
  disabled?: boolean
}) {
  return (
    <Tooltip.Provider>
      <Tooltip.Root>
        <Tooltip.Trigger asChild>
          {asChild
            ? cloneElement(children, {
              className: `inline-flex p-1 rounded transition-colors ${className}`,
            })
            : (
              <button
                type="button"
                aria-disabled={disabled || undefined}
                onClick={e => { e.stopPropagation(); if (!disabled) onClick?.() }}
                className={`p-1 rounded transition-colors ${className} ${disabled ? 'opacity-40 cursor-not-allowed' : ''}`}
              >
                {children}
              </button>
            )}
        </Tooltip.Trigger>
        <Tooltip.Content side="top" className="bg-text text-card text-[11px] px-2 py-1 rounded">{title}</Tooltip.Content>
      </Tooltip.Root>
    </Tooltip.Provider>
  )
}

function ProcessingActionsMenu({
  row, activeFolder, folderFiles, docxTargets = [], onOpenReferenceCheck, onOpenXmlToIndesign, onOpenWordToIndesign, onOpenArtValidation, stageName, isAssigned, projectId, chapterId, clientName,
}: {
  row: FileRow | null
  activeFolder?: string
  folderFiles?: FileRow[]
  /** .docx files a whole-manuscript tool (Manuscript Analysis / QA) runs on when one file isn't picked:
   *  the ticked .docx files, or — nothing ticked — every .docx in the open folder and its sub-folders. */
  docxTargets?: { id: number; name: string }[]
  onOpenReferenceCheck: (file: FileRecord) => void
  onOpenXmlToIndesign: (fileId: number, fileName: string) => void
  onOpenWordToIndesign?: (fileId: number, fileName: string) => void
  onOpenArtValidation: (fileId: number, fileName: string) => void
  stageName: string
  isAssigned: boolean
  projectId: number
  chapterId: number
  clientName?: string
}) {

  const navigate = useNavigate()
  const [confirmStep, setConfirmStep] = useState<ConfirmStep | null>(null)
  const queryClient = useQueryClient()
  const invalidateFiles = () =>
    queryClient.invalidateQueries({ queryKey: ['chapter-files', projectId, chapterId] })

  const fid = row?.db_id
  const fname = row?.file_name.toLowerCase() ?? ''

  const isIndesignFolder = activeFolder === 'indesign' || activeFolder === 'template_indesign' || row?.subfolder?.toLowerCase() === 'indesign'

  // If a specific .indd file is selected, target it. Otherwise, target the first .indd file in the folder.
  const selectedIsIndd = Boolean(fid && fname.endsWith('.indd'))
  const folderInddFile = !selectedIsIndd && folderFiles
    ? folderFiles.find(f => f.file_name.toLowerCase().endsWith('.indd'))
    : null

  const targetInddFid = selectedIsIndd ? fid : folderInddFile?.db_id
  const targetInddName = selectedIsIndd ? (row?.file_name || '') : (folderInddFile?.file_name || '')

  const isSpringer = Boolean(
    clientName && (clientName.toLowerCase().includes('springer') || clientName.toLowerCase() === 'spr')
  )
  const tagSet = isSpringer ? 'springer' : 'lww'

  // Gate stage-specific processing actions to the stage they actually belong to.
  // The stage-to-action mapping lives in fileManagerConfig.ts (PROCESSING_ACTION_STAGE_MAP) —
  // edit that config to add/reassign a processing action, no changes needed here.
  const showAction = (action: ProcessingActionKey) => isProcessingActionVisibleForStage(action, stageName)

  const btnCls = 'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium border border-primary/30 text-primary hover:bg-accent disabled:opacity-40 disabled:cursor-not-allowed whitespace-nowrap transition-colors'

  // Manuscript Analysis / QA: the one picked .docx, else the ticked .docx files, else every .docx in this folder.
  const maTargets = fid && fname.endsWith('.docx') ? [{ id: fid, name: row!.file_name }] : docxTargets
  const maStep = (actionName: string, start: (id: number) => Promise<unknown>, processType: string): ConfirmStep =>
    maTargets.length === 1
      ? { actionName, jobFn: () => start(maTargets[0].id), pollFileId: maTargets[0].id, pollProcessType: processType, fileLabel: maTargets[0].name }
      : {
          actionName,
          jobFn: async () => { for (const t of maTargets) await start(t.id) },
          fileLabel: `${maTargets.length} .docx files`,
        }
  const maDisabledTitle = maTargets.length === 0 ? 'No .docx files in this folder' : undefined

  async function fire(label: string, fn: () => Promise<unknown>, pollFileId?: number, pollProcessType?: string, fileLabel?: string) {
    const fileName = fileLabel || row?.file_name || 'file'
    try {
      await fn()
      toast.success(`${label} started for ${fileName}`)
      // Refetch immediately so the row flips to "Processing…" without a manual refresh.
      void invalidateFiles()
    } catch {
      toast.error(`Failed: ${label}`)
      return
    }

    if (!pollFileId || !pollProcessType) return

    const startedAt = Date.now()
    const interval = setInterval(async () => {
      if (Date.now() - startedAt >= POLL_TIMEOUT_MS) {
        clearInterval(interval)
        toast.error(`${label} timed out for ${fileName}`)
        void invalidateFiles()
        return
      }
      try {
        const result = await getProcessingStatus(pollFileId, pollProcessType)
        if (result.status === 'failed') {
          clearInterval(interval)
          toast.error(`${label} failed for ${fileName}: ${result.error ?? 'Unknown error'}`)
          void invalidateFiles()
        } else if (result.status === 'completed') {
          clearInterval(interval)
          toast.success(`${label} completed for ${fileName}`)
          void invalidateFiles()
        }
      } catch {
        // Transient poll error — let the timeout handle a genuinely stuck job.
      }
    }, POLL_INTERVAL_MS)
  }

  async function handleConvert(kind: 'indesign-to-word' | 'pdf-to-word', label: string) {
    if (!fid) return
    if (!window.confirm(`Are you sure you want to convert this ${label} to Word?`)) return
    try {
      const res = await fetch(`/api/v1/conversion/${kind}/${fid}`, { method: 'POST' })
      const data = await res.json()
      if (res.ok) {
        toast.success(data.message || `Successfully converted ${label} to Word!`)
        void invalidateFiles()
      } else {
        toast.error(data.detail || 'Failed to convert file')
      }
    } catch (e: any) {
      toast.error(`Error connecting to server: ${e.message}`)
    }
  }

  if (!isAssigned) return null

  return (
    <>
      <div className="flex items-center gap-1.5 flex-wrap">
        {showAction('structuring') && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => {
              if (!fid) return
              void fire('Structuring', () => startStructuring(fid, tagSet), fid, 'structuring')
            }}
          >
            <Layers size={12} className="text-amber-500" /> Structuring
          </button>
        )}

        {(showAction('structuring') || showAction('structuringQa') || showAction('preEditingQa')) && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && setConfirmStep({
              actionName: 'Pre-Editing QA',
              jobFn: () => startPreEditingQa(fid),
              pollFileId: fid,
              pollProcessType: 'preediting_qa'
            })}
          >
            <ShieldCheck size={12} className="text-emerald-600" /> Run Pre-Editing QA
          </button>
        )}

        {showAction('referenceReview') && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && navigate(uiPaths.referenceReview(projectId, chapterId, fid))}
          >
            <BookCheck size={12} /> Reference Review
          </button>
        )}

        {showAction('languageEdit') && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && navigate(uiPaths.languageReview(projectId, chapterId, fid))}
          >
            <Languages size={12} /> Language Edit
          </button>
        )}

        {showAction('technicalEdit') && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && navigate(uiPaths.technicalReview(projectId, chapterId, fid))}
          >
            <Wrench size={12} /> Technical Edit
          </button>
        )}

        {showAction('unifiedReview') && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && navigate(uiPaths.unifiedReview(projectId, chapterId, fid))}
          >
            <Layout size={12} /> Open in Review Studio
          </button>
        )}

        {showAction('referenceValidation') && (
          <button
            disabled={!fid || !fname.endsWith('.docx') || !row}
            className={btnCls}
            onClick={() => row && fid && onOpenReferenceCheck({
              id: fid,
              filename: row.file_name,
              project_id: projectId,
              chapter_id: chapterId,
              file_type: '',
              category: row.subfolder,
              uploaded_at: row.uploaded_on,
              version: 1,
              lock: { is_locked: false, locked_by: null, locked_at: null },
              available_actions: [],
            } as unknown as FileRecord)}
          >
            <BookCheck size={12} /> Reference Validation
          </button>
        )}

        {showAction('manuscriptAnalysis') && (
          <button
            disabled={maTargets.length === 0}
            title={maDisabledTitle}
            className={btnCls}
            onClick={() => maTargets.length && setConfirmStep(maStep('Manuscript Analysis', startPpdGeneration, 'ppd'))}
          >
            <FileOutput size={12} /> Manuscript Analysis
          </button>
        )}

        {showAction('manuscriptAnalysisQa') && (
          <button
            disabled={maTargets.length === 0}
            title={maDisabledTitle}
            className={btnCls}
            onClick={() => maTargets.length && setConfirmStep(maStep('Manuscript Analysis QA', startManuscriptAnalysisQa, 'manuscript_analysis_qa'))}
          >
            <ShieldCheck size={12} className="text-sky-600" /> Manuscript Analysis QA
          </button>
        )}

        {showAction('permissionsCheck') && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && setConfirmStep({ actionName: 'Permissions Check', jobFn: () => startPermissionsCheck(fid) })}
          >
            <ShieldCheck size={12} /> Permissions Check
          </button>
        )}

        {showAction('aiCreditExtraction') && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && setConfirmStep({ actionName: 'AI Credit Extraction', jobFn: () => startCreditExtraction(fid), pollFileId: fid, pollProcessType: 'credit_extractor_ai' })}
          >
            <Sparkles size={12} /> AI Credit Extraction
          </button>
        )}

        {showAction('biasScan') && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && setConfirmStep({ actionName: 'Bias Scan', jobFn: () => startBiasScan(fid), pollFileId: fid, pollProcessType: 'bias_scan' })}
          >
            <ScanLine size={12} /> Bias Scan
          </button>
        )}

        {showAction('styleValidation') && row?.subfolder?.toLowerCase() === 'manuscript' && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            type="button"
            className={btnCls}
            onClick={() => fid && setConfirmStep({
              actionName: 'Style Match Design',
              jobFn: () => startStyleMatchDesign(fid),
              pollFileId: fid,
              pollProcessType: 'style_match_design'
            })}
          >
            <ShieldCheck size={12} /> Style Match Design
          </button>
        )}

        {showAction('artValidation') && row?.subfolder?.toLowerCase() === 'manuscript' && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            type="button"
            className={btnCls}
            onClick={() => fid && onOpenArtValidation(fid, row?.file_name || '')}
          >
            <Image size={12} /> Art Validation
          </button>
        )}

        {showAction('styleValidation') && row?.subfolder?.toLowerCase() === 'manuscript' && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            type="button"
            className={btnCls}
            onClick={() => fid && setConfirmStep({
              actionName: 'Style Validation',
              jobFn: () => startStyleValidation(fid),
              pollFileId: fid,
              pollProcessType: 'style_validation'
            })}
          >
            <ShieldCheck size={12} /> Style Validation
          </button>
        )}

        {showAction('wordToIndesign') && row?.subfolder?.toLowerCase() === 'manuscript' && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => {
              if (fid) {
                onOpenWordToIndesign?.(fid, row?.file_name || '')
              }
            }}
          >
            <Layers size={12} /> Word to InDesign
          </button>
        )}

        {showAction('wordToXml') && row?.subfolder?.toLowerCase() === 'manuscript' && (
          <button
            disabled={!fid || !fname.endsWith('.docx')}
            className={btnCls}
            onClick={() => fid && setConfirmStep({ actionName: 'Word to XML', jobFn: () => startWordToXml(fid), pollFileId: fid, pollProcessType: 'word_to_xml' })}
          >
            <FileCode size={12} /> Word to XML
          </button>
        )}

        {showAction('xmlToIndesign') && row?.subfolder?.toLowerCase() === 'xml' && (
          <button
            disabled={!fid}
            className={btnCls}
            onClick={() => {
              if (fid) {
                onOpenXmlToIndesign(fid, row?.file_name || '')
              }
            }}
          >
            <Layers size={12} /> Generate InDesign
          </button>
        )}

        {showAction('indesignToXml') && row?.subfolder?.toLowerCase() === 'indesign' && (
          <button
            disabled={!fid}
            className={btnCls}
            onClick={() => fid && setConfirmStep({ actionName: 'InDesign to Final', jobFn: () => startIndesignToXml(fid), pollFileId: fid, pollProcessType: 'indesign_to_xml' })}
          >
            <FileCode size={12} /> InDesign to Final
          </button>
        )}

        {showAction('indesignToXhtml') && row?.subfolder?.toLowerCase() === 'indesign' && (
          <button
            disabled={!fid || !fname.endsWith('.indd')}
            className={btnCls}
            onClick={() => fid && setConfirmStep({
              actionName: 'InDesign to XHTML (Stage R1)',
              jobFn: () => startIndesignToXhtml(fid),
              pollFileId: fid,
              pollProcessType: 'indesign_to_xhtml'
            })}
          >
            <FileCode size={12} className="text-emerald-500" /> Export to XHTML (R1)
          </button>
        )}

        {showAction('inddToProof') && isIndesignFolder && (
          <button
            disabled={!targetInddFid}
            title={targetInddFid ? `Run InDesign to Proof (generates PDF, XHTML, CSS) on ${targetInddName}` : "Requires an InDesign (.indd) file in the InDesign folder"}
            className={btnCls}
            onClick={() => targetInddFid && setConfirmStep({
              actionName: 'InDesign to Proof',
              jobFn: () => startInddToProof(targetInddFid),
              pollFileId: targetInddFid,
              pollProcessType: 'indd_to_proof'
            })}
          >
            <FileCode size={12} className="text-pink-500" /> InDesign to Proof
          </button>
        )}

        {(fname.endsWith('.indd') || fname.endsWith('.indt')) && (row?.subfolder?.toLowerCase() === 'indesign' || row?.subfolder?.toLowerCase() === 'design' || row?.subfolder?.toLowerCase() === 'template') && (
          <>
            <button
              disabled={!fid}
              type="button"
              className={btnCls}
              onClick={() => fid && setConfirmStep({
                actionName: 'Extract Style',
                jobFn: () => startExtractDesignStyle(fid),
                pollFileId: fid,
                pollProcessType: 'extract_design_style'
              })}
            >
              <Wrench size={12} /> Extract Style
            </button>
            <button
              disabled={!fid}
              type="button"
              className={btnCls}
              onClick={() => fid && setConfirmStep({
                actionName: 'Extract Layout CSS',
                jobFn: () => startExtractDesignCss(fid),
                pollFileId: fid,
                pollProcessType: 'extract_design_css'
              })}
            >
              <Wrench size={12} /> Extract Layout CSS
            </button>
          </>
        )}

        {showAction('viewProof') && row?.subfolder?.toLowerCase() === 'proof' && (
          <button
            disabled={!fid}
            type="button"
            className={btnCls}
            onClick={() => fid && setConfirmStep({
              actionName: 'View Proof',
              jobFn: () => startViewProof(fid),
              pollFileId: fid,
              pollProcessType: 'view_proof'
            })}
          >
            <FileCode size={12} /> View Proof
          </button>
        )}

        {showAction('xhtmlToIndesign') && (row?.subfolder?.toLowerCase() === 'proof' || row?.subfolder?.toLowerCase() === 'xml') && (
          <button
            disabled={!fid || (!fname.endsWith('.xhtml') && !fname.endsWith('.html'))}
            className={btnCls}
            onClick={() => fid && setConfirmStep({
              actionName: 'Apply XHTML to InDesign (Stage R2)',
              jobFn: () => startXhtmlToIndesign(fid),
              pollFileId: fid,
              pollProcessType: 'xhtml_to_indesign'
            })}
          >
            <Layers size={12} className="text-indigo-500" /> Apply to InDesign (R2)
          </button>
        )}
      </div>

      {confirmStep && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30" onClick={() => setConfirmStep(null)}>
          <div className="bg-card rounded-xl shadow-xl border border-border p-4 w-72" onClick={e => e.stopPropagation()}>
            <p className="text-[11px] text-muted mb-1">{confirmStep.actionName} on:</p>
            <p className="text-[11px] font-mono text-text truncate mb-3" title={confirmStep.fileLabel ?? row?.file_name}>{confirmStep.fileLabel ?? row?.file_name}</p>
            <div className="flex gap-2">
              <button
                className="flex-1 py-1.5 rounded-lg bg-surface border border-border text-[11px] text-muted hover:bg-accent"
                onClick={() => setConfirmStep(null)}
              >Cancel</button>
              <button
                className="flex-1 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-600 text-white text-[11px] font-semibold flex items-center justify-center gap-1"
                onClick={() => {
                  const s = confirmStep
                  setConfirmStep(null)
                  void fire(s.actionName, s.jobFn, s.pollFileId, s.pollProcessType, s.fileLabel)
                }}
              >
                Confirm <ChevronRight size={11} />
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}

// ── Main component ─────────────────────────────────────────────────────────

export function ChapterFilePage({
  chapterFolderData,
  projectId: propProjectId,
  chapterId: propChapterId,
  chapterName: propChapterName,
  chapterTitle: propChapterTitle,
  clientId: propClientId,
  clientName: propClientName,
  projectName: propProjectName,
  stageName: propStageName,
  isAssigned: propIsAssigned,
  onRefresh,
  onProceed,
  onRevert,
  prevStageName,
  isReverting,
  workflowStrip,
  readOnlyReason,
}: ChapterFilePageProps) {
  const navigate = useNavigate()
  const { isAdmin: isAdminUser } = useRBAC()

  // ── Resolve IDs from URL params (preferred) or props (fallback) ──────────
  const {
    projectId: routeProjectId,
    chapterId: routeChapterId,
    clientId: routeClientId,
  } = useParams<{ projectId?: string; chapterId?: string; clientId?: string }>()

  const pid = routeProjectId ? Number(routeProjectId) : (propProjectId ?? 0)
  const cid = routeChapterId ? Number(routeChapterId) : (propChapterId ?? 0)
  const cliId = routeClientId ?? propClientId

  const fetchStageActions = useStageActionsStore(s => s.fetchMapping)
  useEffect(() => {
    void fetchStageActions()
  }, [fetchStageActions])

  // ── Fetch chapter files from API ─────────────────────────────────────────
  const filesQuery = useChapterFilesQuery(pid || null, cid || null)

  // Derive metadata from API response when not passed as props
  const chapterMeta = filesQuery.data?.chapter
  const resolvedChapterName = propChapterName ?? chapterMeta?.number ?? `Chapter ${cid}`
  const resolvedChapterTitle = propChapterTitle ?? chapterMeta?.title ?? null
  const resolvedStageName = propStageName ?? ''
  const resolvedIsAssigned = propIsAssigned ?? true
  const resolvedClientName = propClientName || filesQuery.data?.project?.client_name || ''
  // Breadcrumb client link: route/prop client id, else the project's own client (URLs without /clients/:id).
  const linkClientId = cliId ?? filesQuery.data?.project?.client_id ?? undefined
  const resolvedProjectName = propProjectName ?? filesQuery.data?.project?.title ?? ''
  const resolvedChapterLabel = filesQuery.data?.chapter?.number ?? String(cid)

  const activeFolderConfig = useMemo(() => {
    return getFolderConfigForChapter(resolvedChapterName)
  }, [resolvedChapterName])

  const FOLDER_KEYS = useMemo(() => {
    return Object.keys(activeFolderConfig) as FolderKey[]
  }, [activeFolderConfig])

  const [searchParams, setSearchParams] = useSearchParams()
  const [deleteChapterModalOpen, setDeleteChapterModalOpen] = useState(false)
  const [deletingChapter, setDeletingChapter] = useState(false)

  const handleDeleteChapter = async () => {
    if (!pid || !cid) return
    setDeletingChapter(true)
    try {
      await chaptersApi.delete(pid, cid)
      toast.success(`Chapter ${resolvedChapterName} deleted successfully`)
      if (cliId) {
        navigate(`/clients/${cliId}/projects/${pid}`)
      } else {
        navigate(`/projects/${pid}`)
      }
    } catch (err: any) {
      toast.error(err.response?.data?.detail || err.message || 'Failed to delete chapter')
      setDeletingChapter(false)
    }
  }
  const activeFolderParam = searchParams.get('folder') as FolderKey | null
  const canWriteArtInput = filesQuery.data?.can_write_art_input ?? false
  // Art track with no ?folder=: the PM lands on Input; the art team on Art once it has files.
  const defaultFolder: FolderKey = useMemo(() => {
    const first = FOLDER_KEYS[0] || 'manuscript'
    if (first !== 'art_input' || canWriteArtInput) return first
    const hasArt = (filesQuery.data?.files ?? []).some(f => fileToFolderKey(f, resolvedChapterName) === 'art')
    return hasArt ? 'art' : first
  }, [FOLDER_KEYS, canWriteArtInput, filesQuery.data, resolvedChapterName])
  const activeFolder: FolderKey = useMemo(() => {
    return activeFolderParam && activeFolderParam in activeFolderConfig
      ? activeFolderParam
      : defaultFolder
  }, [activeFolderParam, activeFolderConfig, defaultFolder])
  // Input is read-only for everyone but the PM, a Manager or an Admin.
  const inputLocked = activeFolder === 'art_input' && !canWriteArtInput
  // In Input the PM / Manager / Admin may change files even when someone else holds the chapter's stage.
  const canChangeHere = activeFolder === 'art_input' ? canWriteArtInput : resolvedIsAssigned
  const canCopyToArt = resolvedIsAssigned || canWriteArtInput

  const setActiveFolder = (key: FolderKey) => {
    setSearchParams(prev => { prev.set('folder', key); prev.delete('sub'); return prev }, { replace: true })
  }

  // ── Sub-folders inside the active category (virtual, DB only) ────────────
  const foldersQuery = useChapterFoldersQuery(pid || null, cid || null)
  const allSubFolders = useMemo(() => foldersQuery.data?.folders ?? [], [foldersQuery.data])
  // What the page sends as `category` on upload ("Manuscript", "template/Common Art", …); folders use the same.
  const uploadCategory = activeFolderConfig[activeFolder]?.parent
    ? `${activeFolderConfig[activeFolder].parent}/${activeFolderConfig[activeFolder].label}`
    : (activeFolderConfig[activeFolder]?.category || activeFolderConfig[activeFolder]?.label || activeFolder)
  const folderCategory = filesQuery.data
    ? folderCategoryForKey(activeFolder, uploadCategory, activeFolderConfig[activeFolder]?.allowUpload)
    : null
  const categoryLabel = activeFolderConfig[activeFolder]?.label || activeFolder
  const subParam = Number(searchParams.get('sub')) || null
  const currentSubFolderId = folderCategory && subParam != null
    && allSubFolders.some(f => f.id === subParam && sameCategory(f.category, folderCategory)) ? subParam : null
  const openSubFolder = (folderId: number | null, key: FolderKey = activeFolder) => {
    setSearchParams(prev => {
      prev.set('folder', key)
      if (folderId == null) prev.delete('sub'); else prev.set('sub', String(folderId))
      return prev
    }, { replace: true })
  }
  const currentSubFolders = folderCategory ? childrenOf(allSubFolders, folderCategory, currentSubFolderId) : []
  const currentFolderLabel = [categoryLabel, folderPathLabel(allSubFolders, currentSubFolderId)].filter(Boolean).join(' › ')

  const [sorting, setSorting] = useState<SortingState>([])
  const [rowSelection, setRowSelection] = useState<Record<string, boolean>>({})
  const [downloadBusy, setDownloadBusy] = useState(false)
  const [selectedFile, setSelectedFile] = useState<FileRow | null>(null)
  const [refCheckFile, setRefCheckFile] = useState<FileRecord | null>(null)
  const [globalFilter, setGlobalFilter] = useState('')
  const [showBulkUpload, setShowBulkUpload] = useState(false)
  const [deleteConfirmRow, setDeleteConfirmRow] = useState<FileRow | null>(null)
  const [renameRow, setRenameRow] = useState<FileRow | null>(null)
  const [bulkDeleteConfirmOpen, setBulkDeleteConfirmOpen] = useState(false)
  const [deleteLoading, setDeleteLoading] = useState(false)
  const [generatingFigurePdf, setGeneratingFigurePdf] = useState(false)
  const [generatingAssessment, setGeneratingAssessment] = useState(false)
  // Art Assessment preview — populated when Generate Assessment opens the
  // Excel-review step (see ``handleGenerateAssessment``). The modal itself is
  // read-only; confirming it calls the same generateFigureAssessment() flow
  // the button used to call directly.
  const [assessmentPreview, setAssessmentPreview] = useState<{ fileId: number; filename: string } | null>(null)
  const [batchBusy, setBatchBusy] = useState<string | null>(null)
  const [expandedSources, setExpandedSources] = useState<Record<number, boolean>>({})
  const queryClient = useQueryClient()
  const [xmlToIndesignFile, setXmlToIndesignFile] = useState<{ id: number; name: string; processType?: 'xml_to_indesign' | 'word_to_indesign' } | null>(null)
  const [artValidationFile, setArtValidationFile] = useState<{ id: number; name: string } | null>(null)
  // File locks
  const [checkinRow, setCheckinRow] = useState<FileRow | null>(null)
  const [forceReleaseRow, setForceReleaseRow] = useState<FileRow | null>(null)
  const [lockHistoryRow, setLockHistoryRow] = useState<FileRow | null>(null)
  const [timeReportOpen, setTimeReportOpen] = useState(false)
  const [lockBusyId, setLockBusyId] = useState<number | null>(null)
  const [packageBusyId, setPackageBusyId] = useState<number | null>(null)

  async function handleDownloadWithLinks(r: FileRow) {
    if (!r.db_id || packageBusyId) return
    setPackageBusyId(r.db_id)
    try {
      const { blob, filename } = await downloadIndesignPackage(r.db_id, r.file_name)
      saveBlob(blob, filename)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not download the InDesign package'))
    } finally {
      setPackageBusyId(null)
    }
  }

  async function handleDownloadWithLock(r: FileRow) {
    if (!r.db_id || lockBusyId) return
    setLockBusyId(r.db_id)
    try {
      const { blob, filename } = await downloadWithLock(r.db_id, r.file_name)
      saveBlob(blob, filename)
      toast.success(`${r.file_name} v${r.version ?? ''} downloaded and locked to you. Upload the new version to release the lock.`)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not lock the file'))
    } finally {
      setLockBusyId(null)
      invalidateFiles()
    }
  }

  async function handleCancelLock(r: FileRow) {
    if (!r.db_id || lockBusyId) return
    setLockBusyId(r.db_id)
    try {
      const res = await cancelFileLock(r.db_id)
      const took = res.session?.duration_seconds != null ? ` ${formatDuration(res.session.duration_seconds)} recorded.` : ''
      toast.success(`Lock released, version unchanged.${took}`)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not release the lock'))
    } finally {
      setLockBusyId(null)
      invalidateFiles()
    }
  }

  const [expandedFolders, setExpandedFolders] = useState<Record<string, boolean>>({
    template: true,
  })

  const toggleFolder = (key: string) => {
    setExpandedFolders(prev => ({ ...prev, [key]: !prev[key] }))
  }

  const invalidateFiles = () => {
    void queryClient.invalidateQueries({ queryKey: ['chapter-files', pid, cid] })
    void queryClient.invalidateQueries({ queryKey: ['chapter-folders', pid, cid] })
  }

  useEffect(() => { setRowSelection({}) }, [activeFolder, currentSubFolderId])

  const canWriteFolders = resolvedIsAssigned && (foldersQuery.data?.can_write ?? true)
  const folderActions = useChapterFolderActions({
    projectId: pid,
    chapterId: cid,
    folders: allSubFolders,
    category: folderCategory,
    categoryLabel,
    onOpenFolder: id => openSubFolder(id),
    onFilesMoved: () => setRowSelection({}),
  })
  // Same-name uploads replace the existing file anywhere in the chapter, so warn about every name in it.
  const chapterFileNames = useMemo(
    () => (filesQuery.data?.files ?? []).map(f => f.filename),
    [filesQuery.data],
  )

  // ── Build FileRow[] — prefer API data (has db_id) over legacy prop ───────
  const rows = useMemo<FileRow[]>(() => {
    const sfLabel = activeFolderConfig[activeFolder]?.label || activeFolder

    if (filesQuery.data?.files?.length) {
      // Sub-folders: show the files of the open folder (top level = no folder). A search looks across all
      // folders of the category and shows each hit's folder path.
      const knownFolderIds = new Set(allSubFolders.map(sf => sf.id))
      const fileFolder = (f: FileRecord) => (f.folder_id != null && knownFolderIds.has(f.folder_id) ? f.folder_id : null)
      const searching = globalFilter.trim() !== ''
      const inFolder = filesQuery.data.files
        .filter(f => !f.filename.toLowerCase().endsWith('_processed.html'))
        .filter(f => fileToFolderKey(f, resolvedChapterName) === activeFolder)
        .filter(f => !folderCategory || searching || fileFolder(f) === currentSubFolderId)

      // Nesting: group derived files under their source. A row whose
      // source_file_id points at another row in the same folder renders as a
      // child of that parent; expand state controls visibility.
      const idsInFolder = new Set(inFolder.map(f => f.id))
      const childrenBySource = new Map<number, typeof inFolder>()
      const topLevel: typeof inFolder = []
      for (const f of inFolder) {
        const sfid = f.source_file_id as number | null | undefined
        if (sfid != null && idsInFolder.has(sfid)) {
          if (!childrenBySource.has(sfid)) childrenBySource.set(sfid, [])
          childrenBySource.get(sfid)!.push(f)
        } else {
          topLevel.push(f)
        }
      }

      const toRow = (f: (typeof inFolder)[number], is_child: boolean): FileRow => ({
        id: `${sfLabel}::${f.filename}`,
        db_id: f.id,
        source_file_id: f.source_file_id ?? undefined,
        child_count: childrenBySource.get(f.id)?.length,
        is_child,
        subfolder: sfLabel,
        file_name: f.filename,
        file_size: f.file_size || '—',
        size_bytes: f.size_bytes || 0,
        uploaded_by: f.uploaded_by || '—',
        uploaded_on: f.uploaded_at,
        path: '',
        isLocked: f.lock?.is_checked_out ?? false,
        lockedBy: f.lock?.checked_out_by_username ?? null,
        lockedAt: f.lock?.checked_out_at ?? null,
        webdavLocked: f.lock?.webdav_locked ?? false,
        webdavLockedBy: f.lock?.webdav_locked_by ?? null,
        webdavLockedAt: f.lock?.webdav_locked_at ?? null,
        lockKind: f.lock?.lock_kind ?? (f.lock?.is_checked_out ? 'processing' : null),
        lockStartedAt: f.lock?.lock_started_at ?? f.lock?.checked_out_at ?? null,
        lockStageName: f.lock?.lock_stage_name ?? null,
        lockedByMe: f.lock?.locked_by_me ?? false,
        canForceRelease: f.lock?.can_force_release ?? false,
        version: f.version,
        pageCount: f.page_count ?? undefined,
        width: f.width ?? undefined,
        height: f.height ?? undefined,
        dpi: f.dpi ?? undefined,
        colorProfile: f.color_profile ?? undefined,
        folder_id: fileFolder(f),
        folderPath: folderCategory ? folderPathLabel(allSubFolders, fileFolder(f)) : undefined,
        canRename: (f.available_actions ?? []).includes('rename'),
      })

      const out: FileRow[] = []
      for (const parent of topLevel) {
        out.push(toRow(parent, false))
        const kids = childrenBySource.get(parent.id) || []
        if (kids.length && expandedSources[parent.id]) {
          for (const child of kids) out.push(toRow(child, true))
        }
      }
      return out
    }

    if (!chapterFolderData) return []
    return (chapterFolderData.files[sfLabel] ?? [])
      .filter(f => !f.file_name.toLowerCase().endsWith('_processed.html'))
      .map(f => ({
        id: `${sfLabel}::${f.file_name}`,
        subfolder: sfLabel,
        file_name: f.file_name,
        file_size: f.file_size,
        size_bytes: f.size_bytes,
        uploaded_by: f.uploaded_by,
        uploaded_on: f.uploaded_on,
        path: f.path,
      }))
  }, [filesQuery.data, chapterFolderData, activeFolder, activeFolderConfig, resolvedChapterName, expandedSources,
    allSubFolders, folderCategory, currentSubFolderId, globalFilter])

  // ── File counts per folder tab ───────────────────────────────────────────
  const fileCounts = useMemo(() => {
    const m: Record<string, number> = {}
    FOLDER_KEYS.forEach(k => {
      if (filesQuery.data?.files)
        m[k] = filesQuery.data.files
          .filter(f => !f.filename.toLowerCase().endsWith('_processed.html'))
          .filter(f => fileToFolderKey(f, resolvedChapterName) === k).length
      else if (chapterFolderData)
        m[k] = (chapterFolderData.files[activeFolderConfig[k]?.label || k] ?? [])
          .filter(f => !f.file_name.toLowerCase().endsWith('_processed.html')).length
      else
        m[k] = 0
    })
    return m
  }, [filesQuery.data, chapterFolderData, FOLDER_KEYS, activeFolderConfig, resolvedChapterName])

  // Open docx viewer (full-screen viewer page)
  function openEditor(row: FileRow) {
    if (!resolvedIsAssigned && activeFolder !== 'backup') return
    if (row.db_id && /\.(jpe?g|png|gif|webp|tiff?|bmp|eps)$/i.test(row.file_name)) {
      // Pass the current folder so the editor rail is scoped to the same
      // Originals-vs-Converted split the user is viewing here.
      navigate(`/projects/${pid}/image-review?fileId=${row.db_id}&chapterId=${cid}&folder=${activeFolder}`)
      return
    }
    navigate(buildFileViewPath(row, pid, cid, cliId))
  }

  function handleDelete(row: FileRow) {
    setDeleteConfirmRow(row)
  }

  async function confirmDelete() {
    if (!deleteConfirmRow?.db_id) return
    setDeleteLoading(true)
    try {
      await deleteFile(deleteConfirmRow.db_id)
      toast.success(`'${deleteConfirmRow.file_name}' deleted`)
      setDeleteConfirmRow(null)
      void filesQuery.refetch()
    } catch {
      toast.error(`Failed to delete '${deleteConfirmRow.file_name}'`)
    } finally {
      setDeleteLoading(false)
    }
  }

  async function confirmBulkDelete() {
    const targets = selectedRows.filter(r => r.db_id)
    if (targets.length === 0) return
    setDeleteLoading(true)
    let successCount = 0
    let failCount = 0
    try {
      await Promise.all(
        targets.map(async r => {
          try {
            await deleteFile(r.db_id!)
            successCount++
          } catch {
            failCount++
          }
        })
      )
      if (successCount > 0) {
        toast.success(`${successCount} file${successCount > 1 ? 's' : ''} deleted successfully`)
      }
      if (failCount > 0) {
        toast.error(`Failed to delete ${failCount} file${failCount > 1 ? 's' : ''}`)
      }
      setBulkDeleteConfirmOpen(false)
      setRowSelection({})
      void filesQuery.refetch()
    } finally {
      setDeleteLoading(false)
    }
  }

  // ── Dynamic columns (folder-specific metadata) ───────────────────────────
  const dynamicCols = useMemo(() => {
    const BASE: Set<ColumnKey> = new Set(['fileName', 'size', 'uploadedBy', 'uploadedOn'])

    const RENDERERS: Partial<Record<ColumnKey, ReturnType<typeof col.display>>> = {
      pageCount: col.display({
        id: 'pageCount', header: COLUMN_DEFINITIONS.pageCount.header, size: COLUMN_DEFINITIONS.pageCount.width,
        cell: ({ row }) => {
          const v = row.original.pageCount
          return v != null ? <span className="text-muted tabular-nums">{v}</span> : <span className="text-muted opacity-50">—</span>
        },
      }),
      fileType: col.display({
        id: 'fileType', header: COLUMN_DEFINITIONS.fileType.header, size: COLUMN_DEFINITIONS.fileType.width,
        cell: ({ row }) => {
          const ext = row.original.file_name.split('.').pop()?.toUpperCase() ?? ''
          return ext ? <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-border text-muted">{ext}</span> : <span className="text-muted opacity-50">—</span>
        },
      }),
      dimensions: col.display({
        id: 'dimensions', header: COLUMN_DEFINITIONS.dimensions.header, size: COLUMN_DEFINITIONS.dimensions.width,
        cell: ({ row }) => {
          const { width, height } = row.original
          return <span className="text-muted">{width && height ? `${width} × ${height}` : '—'}</span>
        },
      }),
      dpi: col.display({
        id: 'dpi', header: COLUMN_DEFINITIONS.dpi.header, size: COLUMN_DEFINITIONS.dpi.width,
        cell: ({ row }) => <span className="text-muted">{row.original.dpi ?? '—'}</span>,
      }),
      colorProfile: col.display({
        id: 'colorProfile', header: COLUMN_DEFINITIONS.colorProfile.header, size: COLUMN_DEFINITIONS.colorProfile.width,
        cell: ({ row }) => <span className="text-muted">{row.original.colorProfile ?? '—'}</span>,
      }),
      packageStatus: col.display({
        id: 'packageStatus', header: COLUMN_DEFINITIONS.packageStatus.header, size: COLUMN_DEFINITIONS.packageStatus.width,
        cell: ({ row }) => {
          const v = row.original.packageStatus
          return v
            ? <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-surface border border-border text-muted">{v}</span>
            : <span className="text-muted opacity-50">—</span>
        },
      }),
      reviewer: col.display({
        id: 'reviewer', header: COLUMN_DEFINITIONS.reviewer.header, size: COLUMN_DEFINITIONS.reviewer.width,
        cell: ({ row }) => <span className="text-muted">{row.original.reviewer ?? '—'}</span>,
      }),
      reviewStatus: col.display({
        id: 'reviewStatus', header: COLUMN_DEFINITIONS.reviewStatus.header, size: COLUMN_DEFINITIONS.reviewStatus.width,
        cell: ({ row }) => {
          const v = row.original.reviewStatus
          if (!v) return <span className="text-muted opacity-50">—</span>
          const cls = v === 'approved' ? 'bg-emerald-100 text-emerald-700' : v === 'rejected' ? 'bg-red-100 text-red-700' : 'bg-amber-100 text-amber-700'
          return <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${cls}`}>{v}</span>
        },
      }),
      xmlType: col.display({
        id: 'xmlType', header: COLUMN_DEFINITIONS.xmlType.header, size: COLUMN_DEFINITIONS.xmlType.width,
        cell: ({ row }) => <span className="text-muted">{row.original.xmlType ?? '—'}</span>,
      }),
      validationStatus: col.display({
        id: 'validationStatus', header: COLUMN_DEFINITIONS.validationStatus.header, size: COLUMN_DEFINITIONS.validationStatus.width,
        cell: ({ row }) => {
          const v = row.original.validationStatus
          if (!v) return <span className="text-muted opacity-50">—</span>
          const cls = v === 'valid' ? 'bg-emerald-100 text-emerald-700' : v === 'invalid' ? 'bg-red-100 text-red-700' : 'bg-amber-100 text-amber-700'
          return <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${cls}`}>{v}</span>
        },
      }),
    }

    return (activeFolderConfig[activeFolder]?.columns || [])
      .filter(key => !BASE.has(key) && key in RENDERERS)
      .map(key => RENDERERS[key]!)
  }, [activeFolder, activeFolderConfig])

  const columns = useMemo(() => [
    col.display({
      id: 'select', size: 40,
      header: ({ table }) => (
        <IndeterminateCheckbox
          checked={table.getIsAllRowsSelected()}
          indeterminate={table.getIsSomeRowsSelected()}
          onChange={table.getToggleAllRowsSelectedHandler()}
          onClick={e => e.stopPropagation()}
        />
      ),
      cell: ({ row }) => (
        <IndeterminateCheckbox
          checked={row.getIsSelected()}
          onChange={row.getToggleSelectedHandler()}
          onClick={e => e.stopPropagation()}
        />
      ),
    }),
    col.accessor('file_name', {
      header: 'File Name',
      cell: ({ row, getValue }) => {
        const name = getValue()
        const ext = name.split('.').pop() ?? ''
        const { icon, color } = fileTypeIcon(ext)
        const fid = row.original.db_id
        const childCount = row.original.child_count ?? 0
        const isChild = !!row.original.is_child
        const isExpanded = fid != null && !!expandedSources[fid]
        const isImageRow = /\.(jpe?g|png|gif|webp|tiff?|bmp|eps)$/i.test(name)
        const isDocxRow = /\.docx?$/i.test(name)
        const isHtmlRow = /\.html?$/i.test(name)
        const openTarget = isImageRow
          ? `/projects/${pid}/image-review?fileId=${fid}&chapterId=${cid}&folder=${activeFolder}`
          : isDocxRow
            ? `${uiPaths.structuringReview(pid, cid, fid)}?tab=editor`
            : buildFileViewPath(row.original, pid, cid, cliId)
        return (
          <div className="flex items-center gap-2" style={isChild ? { paddingLeft: 22 } : undefined}>
            {childCount > 0 && fid != null ? (
              <button
                type="button"
                onClick={e => {
                  e.stopPropagation()
                  setExpandedSources(s => ({ ...s, [fid]: !s[fid] }))
                }}
                title={isExpanded ? 'Collapse generated files' : `Expand ${childCount} generated file${childCount === 1 ? '' : 's'}`}
                className="flex items-center justify-center w-4 h-4 rounded hover:bg-accent text-muted"
              >
                <span className={`inline-block transition-transform ${isExpanded ? 'rotate-90' : ''}`}>▶</span>
              </button>
            ) : (
              <span className="w-4" />
            )}
            <FolderIcon name={icon} size={14} color={color} />
            {fid && activeFolder !== 'backup' ? (
              <div className="flex items-center gap-1.5 min-w-0">
                <button
                  type="button"
                  disabled={!resolvedIsAssigned}
                  onClick={e => {
                    e.stopPropagation()
                    navigate(openTarget)
                  }}
                  title={name}
                  className={resolvedIsAssigned
                    ? "font-medium text-text truncate max-w-[2000px] text-left hover:text-primary hover:underline cursor-pointer"
                    : "font-medium text-text opacity-50 truncate max-w-[2000px] text-left cursor-not-allowed"}
                >
                  {name}
                </button>
                {isHtmlRow && (
                  <button
                    type="button"
                    onClick={e => {
                      e.stopPropagation()
                      window.open(`/api/v2/files/${fid}/download?inline=true`, '_blank')
                    }}
                    title="Open in new browser tab"
                    className="p-0.5 text-muted hover:text-primary hover:bg-accent rounded shrink-0"
                  >
                    <ExternalLink size={12} />
                  </button>
                )}
              </div>
            ) : (
              <span className="font-medium text-text truncate max-w-[2000px]" title={name}>{name}</span>
            )}
            {globalFilter.trim() !== '' && row.original.folderPath && (
              <span className="text-[10px] text-muted whitespace-nowrap truncate max-w-[200px]" title={`In ${row.original.folderPath}`}>
                in {row.original.folderPath}
              </span>
            )}
            {childCount > 0 && (
              <span className="text-[10px] text-muted px-1.5 py-0.5 rounded-full bg-accent/60" title={`${childCount} generated file${childCount === 1 ? '' : 's'}`}>
                +{childCount}
              </span>
            )}
          </div>
        )
      },
    }),
    col.accessor('file_size', {
      header: 'Size',
      cell: i => <span className="text-muted text-[11px]">{i.getValue() || '—'}</span>,
    }),
    col.accessor('uploaded_by', {
      header: 'Uploaded By',
      cell: i => <span className="text-muted text-[11px] truncate block max-w-[120px]">{useUsersStore.getState().getUserDisplayNameByUsername(i.getValue()) || '—'}</span>,
    }),
    col.accessor('uploaded_on', {
      header: 'Uploaded On',
      cell: i => <span className="text-muted text-[11px] whitespace-nowrap">{i.getValue() ? fmtDate(i.getValue()) : '—'}</span>,
    }),
    // ── Status column (includes lock info) ────────────────────────────────
    col.display({
      id: 'status',
      header: 'Status',
      size: 160,
      cell: ({ row }) => {
        const { isLocked, lockedBy, webdavLocked, webdavLockedBy, webdavLockedAt, lockKind, lockStartedAt, lockedByMe } = row.original
        const isProcessing = isLocked && (!lockKind || lockKind === 'processing')
        const isUserLock = isLocked && !isProcessing
        const holderName = useUsersStore.getState().getUserDisplayNameByUsername(lockedBy) || lockedBy || 'Unknown'
        const userLockCls = lockedByMe
          ? 'bg-sky-50 text-sky-800 border-sky-200'
          : isEditorLock(lockKind)
            ? 'bg-violet-50 text-violet-700 border-violet-200'
            : 'bg-amber-50 text-amber-700 border-amber-200'
        return (
          <div className="flex flex-col gap-1">
            {isProcessing ? (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-50 text-amber-700 border border-amber-200 whitespace-nowrap w-fit">
                <Loader2 size={9} className="animate-spin flex-shrink-0" />
                Processing…
              </span>
            ) : isUserLock ? (
              <span
                title={`${lockKindLabel(lockKind)}${row.original.lockStageName ? ` · ${row.original.lockStageName}` : ''}`}
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border whitespace-nowrap w-fit ${userLockCls}`}
              >
                {isEditorLock(lockKind) ? <FilePen size={9} className="flex-shrink-0" /> : <Lock size={9} className="flex-shrink-0" />}
                {lockedByMe ? 'Locked by you' : holderName}
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 whitespace-nowrap w-fit">
                <CheckCircle2 size={9} className="flex-shrink-0" />
                Ready
              </span>
            )}
            {isUserLock && (
              <span className="text-[10px] text-muted whitespace-nowrap">
                {lockKindLabel(lockKind)} · <LockElapsed since={lockStartedAt} />
              </span>
            )}
            {isProcessing && (
              <span className="inline-flex items-center gap-1 text-[10px] text-muted whitespace-nowrap">
                <LogOut size={9} className="flex-shrink-0" /> {holderName}
              </span>
            )}
            {webdavLocked && !(isUserLock && lockKind === 'editor_word') && (
              <div className="flex flex-col gap-0.5">
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 whitespace-nowrap">
                  <ExternalLink size={9} className="flex-shrink-0" />
                  {useUsersStore.getState().getUserDisplayNameByUsername(webdavLockedBy) || webdavLockedBy || 'Unknown'} (Word)
                </span>
                {webdavLockedAt && (
                  <span className="text-[10px] text-muted whitespace-nowrap">{fmtDate(webdavLockedAt)}</span>
                )}
              </div>
            )}
          </div>
        )
      },
    }),
    ...dynamicCols,
    col.display({
      id: 'actions', header: () => <div className="text-center">Actions</div>, size: 130,
      cell: i => {
        const r = i.row.original
        const fid = r.db_id
        const isBackup = activeFolder === 'backup'
        const hideEdit = /\.(xlsx?|indd)$/i.test(r.file_name)
        const isProcessing = !!r.isLocked && (!r.lockKind || r.lockKind === 'processing')
        const lockedByOther = !!r.isLocked && !r.lockedByMe
        const holder = useUsersStore.getState().getUserDisplayNameByUsername(r.lockedBy) || r.lockedBy || 'another user'
        const myDownloadLock = !!r.isLocked && !!r.lockedByMe && r.lockKind === 'download'
        const busy = lockBusyId != null && lockBusyId === fid
        return (
          <div className="flex items-center justify-center gap-1">
            {resolvedIsAssigned && !hideEdit && !isBackup && (
              <IconTooltipButton
                title={lockedByOther ? `Locked by ${holder} — opens read-only` : myDownloadLock ? 'You hold a download lock — upload or cancel it first' : 'Edit'}
                disabled={myDownloadLock}
                onClick={() => {
                  const isDocx = /\.docx?$/i.test(r.file_name)
                  if (isDocx && fid) {
                    void openInWordWithFallback(fid, r.file_name)
                  } else {
                    openEditor(r)
                  }
                }}
                className="text-muted hover:text-text hover:bg-surface"
              >
                <FilePen size={13} />
              </IconTooltipButton>
            )}
            {fid && (
              <IconTooltipButton
                title="Download"
                asChild
                className="text-muted hover:text-text hover:bg-surface"
              >
                <a href={`/api/v2/files/${fid}/download`} download onClick={e => e.stopPropagation()}>
                  <ArrowDownToLine size={13} />
                </a>
              </IconTooltipButton>
            )}
            {fid && /\.indd$/i.test(r.file_name) && (
              <IconTooltipButton
                title="Download with links — .indd + Links folder from the Art folder (zip)"
                disabled={packageBusyId === fid}
                onClick={() => void handleDownloadWithLinks(r)}
                className="text-muted hover:text-text hover:bg-surface"
              >
                {packageBusyId === fid ? <Loader2 size={13} className="animate-spin" /> : <Package size={13} />}
              </IconTooltipButton>
            )}
            {fid && resolvedIsAssigned && !isBackup && !r.isLocked && (
              <IconTooltipButton
                title="Download with lock — no one else can replace this file until you upload the new version"
                disabled={busy}
                onClick={() => void handleDownloadWithLock(r)}
                className="text-amber-600 hover:text-amber-700 hover:bg-amber-50"
              >
                {busy ? <Loader2 size={13} className="animate-spin" /> : <Lock size={13} />}
              </IconTooltipButton>
            )}
            {fid && myDownloadLock && (
              <>
                <IconTooltipButton
                  title="Upload new version & release lock"
                  onClick={() => setCheckinRow(r)}
                  className="text-emerald-600 hover:text-emerald-700 hover:bg-emerald-50"
                >
                  <Upload size={13} />
                </IconTooltipButton>
                <IconTooltipButton
                  title="Cancel lock (no new version)"
                  disabled={busy}
                  onClick={() => void handleCancelLock(r)}
                  className="text-amber-600 hover:text-amber-700 hover:bg-amber-50"
                >
                  {busy ? <Loader2 size={13} className="animate-spin" /> : <LogIn size={13} />}
                </IconTooltipButton>
              </>
            )}
            {fid && lockedByOther && !isProcessing && r.canForceRelease && (
              <IconTooltipButton
                title={`Force release ${holder}'s lock (Admin)`}
                onClick={() => setForceReleaseRow(r)}
                className="text-red-600 hover:text-red-700 hover:bg-red-50"
              >
                <ShieldCheck size={13} />
              </IconTooltipButton>
            )}
            {fid && r.canRename && !isBackup && !inputLocked && (
              <IconTooltipButton
                title={lockedByOther ? `Locked by ${holder}` : 'Rename (keeps version history)'}
                disabled={lockedByOther}
                onClick={() => setRenameRow(r)}
                className="text-muted hover:text-text hover:bg-surface"
              >
                <PencilLine size={13} />
              </IconTooltipButton>
            )}
            {isAdminUser && !isBackup && (
              <IconTooltipButton
                title={lockedByOther ? `Locked by ${holder}` : 'Delete'}
                disabled={lockedByOther}
                onClick={() => handleDelete(r)}
                className="text-muted hover:text-text hover:bg-surface"
              >
                <Trash2 size={13} />
              </IconTooltipButton>
            )}
          </div>
        )
      },
    }),
    col.display({
      id: 'history', header: 'History', size: 70,
      cell: ({ row }) => (
        <div className="flex items-center justify-center gap-0.5">
          <Tooltip.Provider>
            <Tooltip.Root>
              <Tooltip.Trigger asChild>
                <button
                  type="button"
                  className="p-1 rounded text-muted hover:text-text hover:bg-surface transition-colors"
                  onClick={() => setSelectedFile(row.original)}
                >
                  <History size={14} />
                </button>
              </Tooltip.Trigger>
              <Tooltip.Content side="left" className="bg-text text-card text-[11px] px-2 py-1 rounded">View Meta &amp; Version Details</Tooltip.Content>
            </Tooltip.Root>
          </Tooltip.Provider>
          {row.original.db_id && (
            <IconTooltipButton
              title="Lock & time log"
              onClick={() => setLockHistoryRow(row.original)}
              className="text-muted hover:text-text hover:bg-surface"
            >
              <Lock size={13} />
            </IconTooltipButton>
          )}
        </div>
      ),
    }),
  ], [dynamicCols, pid, cid, resolvedStageName, resolvedIsAssigned, activeFolder, isAdminUser, lockBusyId, packageBusyId, globalFilter]) // eslint-disable-line

  const table = useReactTable({
    data: rows,
    columns,
    getRowId: row => row.id,
    state: { sorting, globalFilter, rowSelection },
    onSortingChange: setSorting,
    onGlobalFilterChange: setGlobalFilter,
    onRowSelectionChange: setRowSelection,
    enableRowSelection: true,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
  })

  const selectedRows = table.getSelectedRowModel().rows.map(r => r.original)
  const selectedCount = selectedRows.length

  const [copyingToArt, setCopyingToArt] = useState(false)
  async function handleCopyToArt() {
    if (copyingToArt) return
    const ids = selectedRows.map(r => r.db_id).filter((x): x is number => typeof x === 'number')
    setCopyingToArt(true)
    try {
      const res = await copyArtInputToArt(pid, cid, ids)
      const n = res.copied.length
      const skipped = res.skipped.length ? ` · ${res.skipped.length} skipped (${res.skipped.map(s => `${s.filename}: ${s.reason}`).slice(0, 3).join('; ')}${res.skipped.length > 3 ? '…' : ''})` : ''
      if (n) toast.success(`Copied ${n} file${n === 1 ? '' : 's'} to Art${skipped}`)
      else toast.error(`Nothing copied${skipped}`)
      setRowSelection({})
      void filesQuery.refetch()
    } catch (e) {
      toast.error(getApiErrorMessage(e, 'Failed to copy to Art'))
    } finally {
      setCopyingToArt(false)
    }
  }

  async function handleGenerateFigurePdf() {
    if (generatingFigurePdf) return
    // If a single supported source (DOCX or image) is selected, scope the
    // generation to that file so the output PDF is named after its source
    // and nests under it in the file list. Otherwise bundle the whole chapter.
    const only = selectedRows.length === 1 ? selectedRows[0] : null
    const canScope = !!only && /\.(docx|docm|jpe?g|png|gif|webp|tiff?|bmp|eps)$/i.test(only.file_name)
    const sourceId = canScope ? only?.db_id : undefined
    setGeneratingFigurePdf(true)
    try {
      const res = await generateFigurePdf(pid, cid, sourceId)
      const label = sourceId ? ` from ${only?.file_name}` : ''
      toast.success(
        `Proof generated${label} (${res.figures_included} figure${res.figures_included === 1 ? '' : 's'})`,
      )
      if (sourceId) setExpandedSources(s => ({ ...s, [sourceId]: true }))
      void filesQuery.refetch()
    } catch (e: any) {
      const msg = e?.response?.data?.message
        || e?.response?.data?.error?.message
        || e?.response?.data?.detail
        || 'Failed to generate Proof'
      toast.error(msg)
    } finally {
      setGeneratingFigurePdf(false)
    }
  }

  // True for an uploaded client Art Assessment xlsx — excludes files generated
  // by this feature. Keep the suffix check in sync with
  // ``_is_excel_assessment_source`` on the backend.
  function isUploadedAssessmentXlsx(r: FileRow): boolean {
    const name = (r.file_name || '').toLowerCase()
    if (!name.endsWith('.xlsx')) return false
    if (name.endsWith('_artassessment.xlsx')) return false
    if (name.endsWith('_artassessment_generated.xlsx')) return false
    // Nested children are derived artefacts (by convention in this page); the
    // original upload is always a top-level row.
    if (r.is_child) return false
    return true
  }

  async function runGenerateAssessment(sourceId: number | undefined, label: string | undefined) {
    setGeneratingAssessment(true)
    try {
      const res = await generateFigureAssessment(pid, cid, sourceId)
      const source = res.source ?? 'images'
      const detail = label ? ` from ${label}` : ''
      const bits: string[] = []
      if (source === 'excel') {
        bits.push(`from Excel (${res.parsed_row_count} rows)`)
        const unmapped = res.unmapped_columns?.length ?? 0
        if (unmapped) bits.push(`${unmapped} unmapped column${unmapped === 1 ? '' : 's'} preserved`)
        const warns = res.warnings?.length ?? 0
        if (warns) bits.push(`${warns} warning${warns === 1 ? '' : 's'}`)
      } else {
        bits.push(`${res.figures_included} figure${res.figures_included === 1 ? '' : 's'}`)
      }
      toast.success(`Assessment generated${detail} — ${bits.join(' · ')}`)
      if (sourceId) setExpandedSources(s => ({ ...s, [sourceId]: true }))
      void filesQuery.refetch()
      try {
        const { blob, filename } = await downloadFile(res.file.id, res.file.filename)
        saveBlob(blob, filename)
      } catch {
        toast.error('Assessment generated but auto-download failed — use the file list to download it.')
      }
      setAssessmentPreview(null)
    } catch (e: any) {
      const msg = e?.response?.data?.message
        || e?.response?.data?.error?.message
        || e?.response?.data?.detail
        || 'Failed to generate Assessment'
      toast.error(msg)
    } finally {
      setGeneratingAssessment(false)
    }
  }

  async function handleGenerateAssessment() {
    if (generatingAssessment) return
    const only = selectedRows.length === 1 ? selectedRows[0] : null

    // F3 (per docs/art-assessment/ART_ASSESSMENT_FINALIZATION.md §4 G3):
    // The assessment xlsx is always the source of truth. If the Art folder
    // contains exactly one uploaded xlsx — OR the user explicitly selected
    // one — open the preview, regardless of whether an image row happens
    // to be selected.
    let previewRow: FileRow | null = null
    if (only && isUploadedAssessmentXlsx(only)) {
      previewRow = only
    } else if (activeFolder === 'art') {
      const candidates = rows.filter(isUploadedAssessmentXlsx)
      if (candidates.length === 1) previewRow = candidates[0]
    }

    if (previewRow && previewRow.db_id != null) {
      setAssessmentPreview({ fileId: previewRow.db_id, filename: previewRow.file_name })
      return
    }

    // No Excel source in the folder — fall through to the legacy
    // images-only behavior (scope-to-selected-DOCX/image if applicable).
    const canScope = !!only && /\.(docx|docm|jpe?g|png|gif|webp|tiff?|bmp|eps)$/i.test(only.file_name)
    const sourceId = canScope ? only?.db_id : undefined
    await runGenerateAssessment(sourceId, canScope ? only?.file_name : undefined)
  }

  async function handleBulkDownload() {
    const targets = selectedCount > 0 ? selectedRows : rows
    if (targets.length === 0 || downloadBusy) return
    const chapterLabel = chapterFolderData?.chapter_name ?? resolvedChapterLabel

    if (targets.length === 1) {
      const row = targets[0]
      if (row.db_id) {
        const a = document.createElement('a')
        a.href = `/api/v2/files/${row.db_id}/download`
        a.download = row.file_name
        document.body.appendChild(a); a.click(); document.body.removeChild(a)
      } else if (chapterFolderData) {
        const a = document.createElement('a')
        a.href = `/api/uploads/${pid}/chapter/${chapterFolderData.chapter_name}/${row.subfolder}/${encodeURIComponent(row.file_name)}/download?chapter_id=${cid}`
        a.download = row.file_name
        document.body.appendChild(a); a.click(); document.body.removeChild(a)
      }
      return
    }

    setDownloadBusy(true)
    try {
      const res = await apiClient.post(
        `/uploads/${pid}/chapter/${chapterLabel}/bulk-download`,
        { files: targets.map(r => ({ subfolder: r.subfolder, file_name: r.file_name })) },
        { responseType: 'blob' },
      )
      // Server names it {JobCode}_{Ch01}_{Folder}_{YYYYMMDD}.zip; the fallback is only used without a header.
      saveBlob(
        new Blob([res.data as BlobPart], { type: 'application/zip' }),
        `${chapterLabel}_${activeFolderConfig[activeFolder]?.label || activeFolder}.zip`,
        (res.headers as Record<string, string | undefined>)?.['content-disposition'],
      )
    } catch {
      toast.error('Bulk download failed')
    } finally {
      setDownloadBusy(false)
    }
  }

  async function handleBatchProcess(processType: 'word_to_xml' | 'style_validation' | 'word_to_indesign' | 'indesign_to_xhtml' | 'xhtml_to_indesign') {
    if (selectedCount === 0 || batchBusy) return
    setBatchBusy(processType)
    try {
      const apiFn = processType === 'word_to_xml'
        ? startWordToXml
        : processType === 'word_to_indesign'
          ? startWordToIndesign
          : processType === 'indesign_to_xhtml'
            ? startIndesignToXhtml
            : processType === 'xhtml_to_indesign'
              ? startXhtmlToIndesign
              : startStyleValidation
      await Promise.all(
        selectedRows
          .filter(r => r.db_id)
          .map(r => apiFn(r.db_id!))
      )
      const label = processType === 'word_to_xml'
        ? 'Word to XML'
        : processType === 'word_to_indesign'
          ? 'Word to InDesign'
          : processType === 'indesign_to_xhtml'
            ? 'InDesign to XHTML'
            : processType === 'xhtml_to_indesign'
              ? 'XHTML to InDesign'
              : 'Style Validation'
      toast.success(
        `Successfully started ${label} for ${selectedCount} file(s)`
      )
      void filesQuery.refetch()
    } catch (e: any) {
      const msg = e?.response?.data?.message
        || e?.response?.data?.error?.message
        || e?.response?.data?.detail
        || 'Failed to run batch processing'
      toast.error(msg)
    } finally {
      setBatchBusy(null)
    }
  }

  // ── Loading / error states ───────────────────────────────────────────────
  if (filesQuery.isLoading && !chapterFolderData) {
    return (
      <div className="flex items-center justify-center flex-1 h-full gap-2 text-muted text-sm">
        <Loader2 className="animate-spin w-5 h-5 text-primary" />
        Loading chapter files…
      </div>
    )
  }
  if (filesQuery.isError && !chapterFolderData) {
    return (
      <div className="flex flex-col items-center justify-center flex-1 h-full gap-3">
        <p className="text-sm text-red-500">Failed to load chapter files.</p>
        <button className="px-3 py-1.5 text-xs border border-border rounded-lg text-muted hover:bg-surface" onClick={() => void filesQuery.refetch()}>
          Retry
        </button>
      </div>
    )
  }

  // ── Render ───────────────────────────────────────────────────────────────
  return (
    <div className="flex flex-col h-full bg-background select-none">

      {/* ══ HEADER ═══════════════════════════════════════════════════════════ */}
      <header className="flex items-center gap-3 px-4 py-3 bg-card border-b border-border flex-shrink-0 shadow-sm">
        <button
          onClick={() => {
            if (cliId) {
              navigate(`/clients/${cliId}/projects/${pid}`)
            } else {
              navigate(`/projects/${pid}`)
            }
          }}
          className="p-1.5 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors"
        >
          <ArrowLeft size={16} />
        </button>

        {/* Breadcrumb */}
        <div className="flex items-center gap-1.5 flex-1 min-w-0">
          {resolvedClientName && (
            <>
              {linkClientId
                ? <Link to={uiPaths.clientProjects(linkClientId)}className="text-xs text-muted truncate max-w-[120px] hover:underline" title={resolvedClientName}>{resolvedClientName}</Link>
                : <span className="text-xs text-muted truncate max-w-[120px]" title={resolvedClientName}>{resolvedClientName}</span>}
              <ChevronRight size={11} className="text-muted flex-shrink-0 opacity-50" />
            </>
          )}
          {resolvedProjectName && (
            <>
              <Link to={uiPaths.clientProject(linkClientId, pid)} className="text-xs text-muted truncate max-w-[140px] hover:underline" title={resolvedProjectName}>{resolvedProjectName}</Link>
              <ChevronRight size={11} className="text-muted flex-shrink-0 opacity-50" />
            </>
          )}
          <Link to={uiPaths.clientChapter(linkClientId, pid, cid)} className="text-sm font-bold text-text truncate hover:underline" title={resolvedChapterTitle || resolvedChapterName}>{resolvedChapterTitle || resolvedChapterName}</Link>
          <span className="text-[10px] text-muted flex-shrink-0">({resolvedChapterName})</span>
          {resolvedStageName && (
            <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-accent text-primary border border-primary/20 flex-shrink-0">{resolvedStageName}</span>
          )}
          {!resolvedIsAssigned && (
            <span
              title={readOnlyReason ?? 'Only the assignee, the stage owner or Admin can change files. You can view and download them.'}
              className="inline-flex items-center gap-1 text-[10px] font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-300 flex-shrink-0 cursor-help dark:bg-slate-800 dark:text-slate-300 dark:border-slate-600"
            >
              <Lock size={10} aria-hidden="true" /> View only
            </span>
          )}
        </div>

        {/* Search */}
        <div className="relative w-48 flex-shrink-0">
          <Search size={11} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
          <input value={globalFilter} onChange={e => setGlobalFilter(e.target.value)}
            placeholder="Search files…"
            className="w-full pl-7 pr-7 py-1.5 text-xs bg-surface border border-border rounded-lg text-text placeholder:text-muted focus:outline-none focus:ring-1 focus:ring-primary/30" />
          {globalFilter && <button onClick={() => setGlobalFilter('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-text"><X size={11} /></button>}
        </div>

        {/* Time taken per stage (file lock sessions) */}
        {pid > 0 && cid > 0 && (
          <button
            onClick={() => setTimeReportOpen(true)}
            title="Time taken on this chapter by stage and person"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-border text-muted hover:text-text hover:bg-surface transition-colors shadow-sm"
          >
            <History size={12} /> Time log
          </button>
        )}
        {isAdminUser && (
          <button
            onClick={() => navigate('/file-locks')}
            title="All open file locks (Admin)"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-border text-muted hover:text-text hover:bg-surface transition-colors shadow-sm"
          >
            <Lock size={12} /> Active locks
          </button>
        )}

        {/* Bulk Download */}
        {activeFolderConfig[activeFolder]?.allowDownload && (
          <button
            onClick={() => void handleBulkDownload()}
            disabled={rows.length === 0 || downloadBusy}
            title={rows.length === 0 ? 'No files to download' : selectedCount === 0 ? 'Download all files in this folder' : undefined}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors shadow-sm relative
              ${rows.length > 0 && !downloadBusy
                ? 'border-primary text-primary hover:bg-accent cursor-pointer'
                : 'border-border text-muted opacity-50 cursor-not-allowed'}`}
          >
            {downloadBusy ? <Loader2 size={12} className="animate-spin" /> : <Download size={12} />}
            {downloadBusy ? 'Downloading…' : selectedCount > 1 ? 'Download ZIP' : selectedCount === 1 ? 'Download File' : 'Bulk Download'}
            {rows.length > 0 && !downloadBusy && (
              <span className="absolute -top-1.5 -right-1.5 text-[9px] font-bold px-1 py-0.5 rounded-full bg-primary text-white leading-none min-w-[16px] text-center">
                {selectedCount > 0 ? selectedCount : rows.length}
              </span>
            )}
          </button>
        )}

        {/* Batch Word to XML - Manuscript folder only */}
        {selectedCount > 0 && activeFolder.toLowerCase() === 'manuscript' && isProcessingActionVisibleForStage('wordToXml', resolvedStageName) && (
          <button
            onClick={() => void handleBatchProcess('word_to_xml')}
            disabled={!!batchBusy}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors shadow-sm
              ${!batchBusy
                ? 'border-primary text-primary hover:bg-accent'
                : 'border-border text-muted opacity-50 cursor-not-allowed'}`}
          >
            {batchBusy === 'word_to_xml' ? <Loader2 size={12} className="animate-spin" /> : <FileCode size={12} />}
            {batchBusy === 'word_to_xml' ? 'Processing…' : 'Batch Word to XML'}
          </button>
        )}

        {/* Batch Word to InDesign - Manuscript folder only */}
        {selectedCount > 0 && activeFolder.toLowerCase() === 'manuscript' && isProcessingActionVisibleForStage('wordToIndesign', resolvedStageName) && (
          <button
            onClick={() => void handleBatchProcess('word_to_indesign')}
            disabled={!!batchBusy}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors shadow-sm
              ${!batchBusy
                ? 'border-primary text-primary hover:bg-accent'
                : 'border-border text-muted opacity-50 cursor-not-allowed'}`}
          >
            {batchBusy === 'word_to_indesign' ? <Loader2 size={12} className="animate-spin" /> : <Layers size={12} />}
            {batchBusy === 'word_to_indesign' ? 'Processing…' : 'Batch Word to InDesign'}
          </button>
        )}

        {/* Batch InDesign to XHTML - InDesign folder only */}
        {selectedCount > 0 && activeFolder.toLowerCase() === 'indesign' && isProcessingActionVisibleForStage('indesignToXhtml', resolvedStageName) && (
          <button
            onClick={() => void handleBatchProcess('indesign_to_xhtml')}
            disabled={!!batchBusy}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors shadow-sm
              ${!batchBusy
                ? 'border-primary text-primary hover:bg-accent'
                : 'border-border text-muted opacity-50 cursor-not-allowed'}`}
          >
            {batchBusy === 'indesign_to_xhtml' ? <Loader2 size={12} className="animate-spin" /> : <FileCode size={12} />}
            {batchBusy === 'indesign_to_xhtml' ? 'Processing…' : 'Batch Export to XHTML'}
          </button>
        )}

        {/* Batch Apply XHTML to InDesign - Proof folder only */}
        {selectedCount > 0 && activeFolder.toLowerCase() === 'proof' && isProcessingActionVisibleForStage('xhtmlToIndesign', resolvedStageName) && (
          <button
            onClick={() => void handleBatchProcess('xhtml_to_indesign')}
            disabled={!!batchBusy}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors shadow-sm
              ${!batchBusy
                ? 'border-primary text-primary hover:bg-accent'
                : 'border-border text-muted opacity-50 cursor-not-allowed'}`}
          >
            {batchBusy === 'xhtml_to_indesign' ? <Loader2 size={12} className="animate-spin" /> : <Layers size={12} />}
            {batchBusy === 'xhtml_to_indesign' ? 'Processing…' : 'Batch Apply to InDesign'}
          </button>
        )}

        {/* Generate Proof + Generate Assessment — Art track only */}
        {(activeFolder === 'art' || activeFolder === 'art_input') && (() => {
          const only = selectedRows.length === 1 ? selectedRows[0] : null
          const scopedSource = only && /\.(docx?|jpe?g|png|gif|webp|tiff?|bmp)$/i.test(only.file_name)
            ? only.file_name
            : null
          const proofTooltip = scopedSource
            ? `Generate Proof from ${scopedSource}`
            : 'Bundle every figure in this Art track into a single PDF (select a single DOCX row to generate from just that file)'
          const assessmentTooltip = scopedSource
            ? `Generate Assessment from ${scopedSource}`
            : 'Generate an assessment report for this Art track (select a single DOCX row to scope to that file)'
          return (
            <>
              <button
                onClick={() => void handleGenerateFigurePdf()}
                disabled={!resolvedIsAssigned || generatingFigurePdf}
                title={proofTooltip}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors shadow-sm
                  ${resolvedIsAssigned && !generatingFigurePdf
                    ? 'border-primary text-primary hover:bg-accent'
                    : 'border-border text-muted opacity-50 cursor-not-allowed'}`}
              >
                {generatingFigurePdf ? <Loader2 size={12} className="animate-spin" /> : <FileOutput size={12} />}
                {generatingFigurePdf ? 'Generating…' : (scopedSource ? 'Generate Proof (selected)' : 'Generate Proof')}
              </button>
              <button
                onClick={() => void handleGenerateAssessment()}
                disabled={!resolvedIsAssigned || generatingAssessment}
                title={assessmentTooltip}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors shadow-sm
                  ${resolvedIsAssigned && !generatingAssessment
                    ? 'border-primary text-primary hover:bg-accent'
                    : 'border-border text-muted opacity-50 cursor-not-allowed'}`}
              >
                {generatingAssessment ? <Loader2 size={12} className="animate-spin" /> : <FileOutput size={12} />}
                {generatingAssessment ? 'Generating…' : (scopedSource ? 'Generate Assessment (selected)' : 'Generate Assessment')}
              </button>
            </>
          )
        })()}

        {/* Copy to Art — Art track Input folder (Input keeps the originals) */}
        {activeFolder === 'art_input' && (
          <button
            onClick={() => void handleCopyToArt()}
            disabled={!canCopyToArt || copyingToArt || rows.length === 0}
            title={selectedRows.length
              ? `Copy the ${selectedRows.length} selected file(s) into Art; Input keeps the originals`
              : 'Copy every Input file into Art; Input keeps the originals (files already in Art are skipped)'}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors shadow-sm
              ${canCopyToArt && !copyingToArt && rows.length > 0
                ? 'border-primary text-primary hover:bg-accent'
                : 'border-border text-muted opacity-50 cursor-not-allowed'}`}
          >
            {copyingToArt ? <Loader2 size={12} className="animate-spin" /> : <Copy size={12} />}
            {selectedRows.length ? `Copy to Art (${selectedRows.length})` : 'Copy to Art'}
          </button>
        )}
        {inputLocked && (
          <span className="inline-flex items-center gap-1 px-2 py-1 text-[11px] text-muted border border-border rounded-lg" title="Only the project's PM, a Manager or an Admin can change Input">
            <Lock size={11} aria-hidden="true" /> Input is read-only
          </span>
        )}

        {/* Bulk Upload */}
        {activeFolderConfig[activeFolder]?.allowUpload && !inputLocked && (
          <button
            onClick={() => setShowBulkUpload(true)}
            disabled={!canChangeHere}
            title={canChangeHere ? undefined : readOnlyReason ?? 'View only'}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors shadow-sm
              ${canChangeHere ? 'text-white bg-primary hover:bg-primary/90' : 'bg-slate-100 text-slate-500 border border-slate-300 shadow-none cursor-not-allowed dark:bg-slate-800 dark:text-slate-400 dark:border-slate-600'}`}
          >
            {canChangeHere ? <Upload size={12} /> : <Lock size={12} aria-hidden="true" />} Bulk Upload
          </button>
        )}

        {/* Bulk Delete */}
        {isAdminUser && activeFolder !== 'backup' && selectedCount > 0 && (
          <button
            onClick={() => setBulkDeleteConfirmOpen(true)}
            disabled={deleteLoading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-white bg-red-600 hover:bg-red-700 disabled:opacity-50 rounded-lg transition-colors shadow-sm"
          >
            {deleteLoading ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />}
            Bulk Delete ({selectedCount})
          </button>
        )}

        {/* Refresh */}
        {filesQuery.data && (
          <button
            onClick={() => void filesQuery.refetch()}
            className="p-1.5 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors"
            title="Refresh files"
          >
            <Loader2 size={14} className={filesQuery.isFetching ? 'animate-spin text-primary' : ''} />
          </button>
        )}



        {/* Revert Stage - Admin only */}
        {isAdminUser && onRevert && prevStageName && (
          <button
            onClick={onRevert}
            disabled={isReverting}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-amber-700 bg-amber-50 hover:bg-amber-100 border border-amber-300 rounded-lg transition-colors shadow-sm cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
            title={`Revert to ${prevStageName} (Admin only)`}
          >
            {isReverting ? <Loader2 size={12} className="animate-spin" /> : <RotateCcw size={12} />}
            Revert to {prevStageName}
          </button>
        )}

        {/* Proceed */}
        {onProceed && (
          <button
            onClick={resolvedIsAssigned ? onProceed : undefined}
            disabled={!resolvedIsAssigned}
            title={resolvedIsAssigned ? undefined : readOnlyReason ?? 'View only'}
            className={`inline-flex items-center gap-1.5 px-4 py-1.5 text-xs font-semibold rounded-lg transition-colors shadow-sm
              ${resolvedIsAssigned ? 'text-white bg-primary hover:bg-primary/90 cursor-pointer' : 'bg-slate-100 text-slate-500 border border-slate-300 shadow-none cursor-not-allowed dark:bg-slate-800 dark:text-slate-400 dark:border-slate-600'}`}
          >
            Proceed <ChevronRight size={12} />
          </button>
        )}
      </header>

      {workflowStrip}

      {/* ══ BODY ═════════════════════════════════════════════════════════════ */}
      <div className="flex flex-1 overflow-hidden">

        {/* ── LEFT SIDEBAR ─────────────────────────────────────────────────── */}
        <nav className="w-52 flex-shrink-0 border-r border-border bg-surface overflow-y-auto">
          <div className="px-4 pt-4 pb-2">
            <p className="text-[10px] font-bold text-muted uppercase tracking-widest">Folders</p>
          </div>
          {(() => {
            const roots = FOLDER_KEYS.filter(k => !activeFolderConfig[k]?.parent)
            const childrenMap: Record<string, FolderKey[]> = {}
            FOLDER_KEYS.forEach(k => {
              const p = activeFolderConfig[k]?.parent
              if (p) {
                if (!childrenMap[p]) childrenMap[p] = []
                childrenMap[p].push(k)
              }
            })

            const renderItem = (k: FolderKey, isChild = false) => {
              const cfg = activeFolderConfig[k]
              if (!cfg) return null
              const count = fileCounts[k] ?? 0
              const active = k === activeFolder
              const hasChildren = childrenMap[k] && childrenMap[k].length > 0
              const isExpanded = !!expandedFolders[k]

              return (
                <div key={k} className="flex flex-col">
                  <button
                    onClick={() => {
                      if (hasChildren) {
                        toggleFolder(k)
                      }
                      setActiveFolder(k)
                      setSorting([])
                      setGlobalFilter('')
                    }}
                    className={`w-full flex items-center gap-2.5 px-4 py-2.5 text-left border-l-2 transition-colors
                      ${isChild ? 'pl-8' : ''}
                      ${active ? 'bg-accent text-primary border-primary font-semibold' : 'text-muted hover:bg-card border-transparent'}`}
                  >
                    {hasChildren && (
                      <span className="mr-0.5 text-[9px] text-muted flex-shrink-0">
                        {isExpanded ? '▼' : '▶'}
                      </span>
                    )}
                    <FolderIcon name={cfg.icon} size={14} color={active ? 'var(--color-primary)' : 'var(--color-muted)'} />
                    <span className="text-xs flex-1 truncate">{cfg.label}</span>
                    {count > 0 && (
                      <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-full leading-none
                        ${active ? 'bg-primary/10 text-primary' : 'bg-border text-muted'}`}>{count}</span>
                    )}
                  </button>
                  {(() => {
                    // User-created sub-folders of this category (any depth).
                    const treeCategory = folderCategoryForKey(
                      k, cfg.parent ? `${cfg.parent}/${cfg.label}` : (cfg.category || cfg.label), cfg.allowUpload)
                    if (!treeCategory || !filesQuery.data) return null
                    return (
                      <FolderTree
                        folders={allSubFolders}
                        category={treeCategory}
                        activeFolderId={active ? currentSubFolderId : undefined}
                        canWrite={canWriteFolders && !(k === 'art_input' && !canWriteArtInput)}
                        onOpen={id => { openSubFolder(id, k); setSorting([]); setGlobalFilter('') }}
                        onNewSub={parentId => { openSubFolder(parentId, k); folderActions.openNew(parentId) }}
                        onRename={f => { if (!active) openSubFolder(f.parent_id, k); folderActions.openRename(f) }}
                        onDelete={f => { if (!active) openSubFolder(f.parent_id, k); folderActions.openDelete(f) }}
                        onDropFiles={(ids, folderId) => folderActions.dropFiles(ids, folderId)}
                      />
                    )
                  })()}
                  {hasChildren && isExpanded && (
                    <div className="flex flex-col bg-surface/50 border-b border-border/10">
                      {childrenMap[k].map(childKey => renderItem(childKey, true))}
                    </div>
                  )}
                </div>
              )
            }

            return roots.map(rootKey => renderItem(rootKey))
          })()}
        </nav>

        {/* ── FILE TABLE ───────────────────────────────────────────────────── */}
        <div className="flex-1 flex overflow-hidden">
          <div className="flex-1 flex flex-col overflow-hidden">

            {/* Folder breadcrumb bar */}
            <div className="flex items-center gap-2 px-4 py-2 border-b border-border bg-card flex-shrink-0">
              {folderCategory ? (
                <FolderBreadcrumb
                  folders={allSubFolders}
                  categoryLabel={categoryLabel}
                  folderId={currentSubFolderId}
                  onOpen={id => openSubFolder(id)}
                  canWrite={canWriteFolders && !inputLocked}
                  onDropFiles={(ids, folderId) => folderActions.dropFiles(ids, folderId)}
                  icon={<FolderIcon name={activeFolderConfig[activeFolder]?.icon || 'FolderOpen'} size={13} color="var(--color-muted)" />}
                />
              ) : (
                <>
                  <FolderIcon name={activeFolderConfig[activeFolder]?.icon || 'FolderOpen'} size={13} color="var(--color-muted)" />
                  <span className="text-xs font-semibold text-text">{activeFolderConfig[activeFolder]?.label || activeFolder}</span>
                </>
              )}
              <span className="text-xs text-muted">({table.getFilteredRowModel().rows.length} files)</span>
              {filesQuery.isFetching && <Loader2 size={11} className="animate-spin text-muted ml-1" />}
              {folderCategory && canWriteFolders && (
                <>
                  <button
                    type="button"
                    onClick={() => folderActions.openNew(currentSubFolderId)}
                    className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium rounded-md border border-border text-muted hover:text-text hover:bg-surface transition-colors"
                  >
                    <FolderPlus size={12} /> New folder
                  </button>
                  <button
                    type="button"
                    disabled={selectedRows.filter(r => r.db_id).length === 0}
                    title={selectedCount === 0 ? 'Tick files to move them into a folder' : undefined}
                    onClick={() => folderActions.openMoveFiles(
                      selectedRows.filter(r => r.db_id).map(r => r.db_id!), currentSubFolderId)}
                    className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium rounded-md border border-border text-muted hover:text-text hover:bg-surface transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    <ArrowLeftRight size={12} /> Move to…
                  </button>
                </>
              )}
              <div className="flex-1" />
              {resolvedIsAssigned && (
                <ProcessingActionsMenu
                  row={selectedCount === 1 ? selectedRows[0] : null}
                  docxTargets={(selectedCount > 0
                    ? selectedRows.filter(r => r.db_id).map(r => ({ id: r.db_id!, name: r.file_name }))
                    : (filesQuery.data?.files ?? [])
                        // Source files only — skip outputs a tool derived from another file.
                        .filter(f => fileToFolderKey(f, resolvedChapterName) === activeFolder && f.source_file_id == null)
                        .map(f => ({ id: f.id, name: f.filename })))
                    .filter(t => t.name.toLowerCase().endsWith('.docx'))}
                  activeFolder={activeFolder}
                  folderFiles={table.getFilteredRowModel().rows.map(r => r.original)}
                  onOpenReferenceCheck={setRefCheckFile}
                  onOpenXmlToIndesign={(fileId, fileName) => setXmlToIndesignFile({ id: fileId, name: fileName, processType: 'xml_to_indesign' })}
                  onOpenWordToIndesign={(fileId, fileName) => setXmlToIndesignFile({ id: fileId, name: fileName, processType: 'word_to_indesign' })}
                  onOpenArtValidation={(fileId, fileName) => setArtValidationFile({ id: fileId, name: fileName })}
                  stageName={resolvedStageName}
                  isAssigned={resolvedIsAssigned}
                  projectId={pid}
                  chapterId={cid}
                  clientName={resolvedClientName}
                />

              )}
            </div>

            {/* Selection strip */}
            {selectedCount > 0 && (
              <div className="sticky top-0 z-20 flex items-center gap-2 px-4 py-1.5 bg-primary/5 border-b border-primary/20 flex-shrink-0">
                <span className="text-[11px] font-semibold text-primary flex-1">
                  {selectedCount} file{selectedCount > 1 ? 's' : ''} selected
                </span>
                <button onClick={() => setRowSelection({})} className="inline-flex items-center gap-1 px-2 py-1 text-[11px] text-muted hover:text-text">
                  <X size={11} /> Clear
                </button>
              </div>
            )}

            {/* Table */}
            <div className="flex-1 overflow-auto">
              {/* Sub-folders of the current location (hidden while searching: hits show their folder path) */}
              {folderCategory && !globalFilter.trim() && (
                <FolderRows
                  folders={currentSubFolders}
                  canWrite={canWriteFolders && !inputLocked}
                  onOpen={id => { openSubFolder(id); setSorting([]) }}
                  onRename={folderActions.openRename}
                  onMove={folderActions.openMove}
                  onDelete={folderActions.openDelete}
                  onDropFiles={(ids, folderId) => folderActions.dropFiles(ids, folderId)}
                />
              )}
              {table.getFilteredRowModel().rows.length === 0 && folderCategory && !globalFilter.trim() && currentSubFolders.length > 0 ? null
              : table.getFilteredRowModel().rows.length === 0 ? (
                <div className="flex flex-col items-center justify-center h-full text-center p-8">
                  <FolderOpen size={40} className="text-muted opacity-40 mb-3" />
                  <p className="text-sm font-medium text-muted">
                    {globalFilter
                      ? `No files match "${globalFilter}"`
                      : `No files in ${folderCategory ? currentFolderLabel : (activeFolderConfig[activeFolder]?.label || activeFolder)}`}
                  </p>
                  {!globalFilter && activeFolderConfig[activeFolder]?.allowUpload && canChangeHere && (
                    <button
                      onClick={() => setShowBulkUpload(true)}
                      className="mt-3 inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-primary border border-primary/30 rounded-lg hover:bg-accent"
                    >
                      <Upload size={11} /> Upload first file
                    </button>
                  )}
                </div>
              ) : (
                <table className="w-full border-collapse">
                  <thead className="sticky top-0 z-10 bg-surface border-b border-border">
                    {table.getHeaderGroups().map(hg => (
                      <tr key={hg.id}>
                        {hg.headers.map(h => (
                          <th
                            key={h.id}
                            style={{ width: h.getSize() === 150 ? undefined : h.getSize() }}
                            className="px-3 py-2.5 text-left text-[10px] font-semibold text-muted uppercase tracking-wider whitespace-nowrap select-none"
                            onClick={h.column.getToggleSortingHandler()}
                          >
                            <div className="flex items-center gap-1">
                              {flexRender(h.column.columnDef.header, h.getContext())}
                              {h.column.getCanSort() && (
                                <span className="text-muted opacity-50">
                                  {h.column.getIsSorted() === 'asc' ? <ChevronUp size={11} /> :
                                    h.column.getIsSorted() === 'desc' ? <ChevronDown size={11} /> :
                                      <ChevronUp size={11} className="opacity-20" />}
                                </span>
                              )}
                            </div>
                          </th>
                        ))}
                      </tr>
                    ))}
                  </thead>
                  <tbody>
                    {table.getRowModel().rows.map((row, idx) => {
                      // Only draw a divider between parent groups. A row where
                      // is_child is false starts a new group; the very first
                      // row obviously doesn't need a top border.
                      const startsNewGroup = idx > 0 && !row.original.is_child
                      // Drag a file row (or the ticked rows it belongs to) onto a folder to move it.
                      const canDrag = !!folderCategory && canWriteFolders && row.original.db_id != null
                      return (
                        <tr
                          key={row.id}
                          draggable={canDrag || undefined}
                          onDragStart={canDrag ? e => {
                            const ids = row.getIsSelected()
                              ? selectedRows.filter(r => r.db_id != null).map(r => r.db_id!)
                              : [row.original.db_id!]
                            e.dataTransfer.setData(FILE_DRAG_TYPE, JSON.stringify(ids))
                            e.dataTransfer.effectAllowed = 'move'
                          } : undefined}
                          className={`hover:bg-accent/30 transition-colors cursor-default ${startsNewGroup ? 'border-t border-border' : ''
                            }`}
                        >
                          {row.getVisibleCells().map(cell => (
                            <td key={cell.id} className="px-3 py-2.5 text-xs overflow-hidden">
                              {flexRender(cell.column.columnDef.cell, cell.getContext())}
                            </td>
                          ))}
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>

          {/* ── Detail Panel ─────────────────────────────────────────────── */}
          {selectedFile && (
            <FileDetailPanel
              file={selectedFile}
              onClose={() => setSelectedFile(null)}
            />
          )}
        </div>
      </div>

      {/* ── Bulk Upload Modal ────────────────────────────────────────────── */}
      <BulkUploadModal
        open={showBulkUpload}
        onClose={() => setShowBulkUpload(false)}
        projectId={pid}
        chapterId={cid}
        chapterName={chapterFolderData?.chapter_name ?? resolvedChapterLabel}
        subfolder={uploadCategory}
        stageName={resolvedStageName}
        existingFileNames={folderCategory ? chapterFileNames : rows.map(r => r.file_name)}
        existingFiles={(filesQuery.data?.files ?? []).map(f => ({
          id: f.id,
          filename: f.filename,
          version: f.version ?? 1,
        }))}
        folderId={folderCategory ? currentSubFolderId : null}
        folderLabel={folderCategory ? currentFolderLabel : undefined}
        onComplete={() => {
          setShowBulkUpload(false); onRefresh?.(); void filesQuery.refetch(); void foldersQuery.refetch()
        }}
      />

      {/* ── Sub-folder dialogs (new / rename / move / delete / move files) ── */}
      {folderActions.dialogs}

      {/* ── Reference Check Modal ────────────────────────────────────────── */}
      {refCheckFile && (
        <ReferenceCheckModal
          key={refCheckFile.id}
          file={refCheckFile}
          isOpen={refCheckFile !== null}
          onClose={() => setRefCheckFile(null)}
        />
      )}

      {renameRow?.db_id && (
        <RenameFileDialog
          fileId={renameRow.db_id}
          fileName={renameRow.file_name}
          version={renameRow.version}
          onClose={() => setRenameRow(null)}
          onRenamed={res => {
            toast.success(`Renamed to '${res.filename}' (v${res.version})`)
            setRenameRow(null)
            void filesQuery.refetch()
          }}
        />
      )}

      {/* Delete confirmation dialog */}
      {deleteConfirmRow && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={() => !deleteLoading && setDeleteConfirmRow(null)}>
          <div className="bg-card border border-border rounded-xl shadow-xl p-6 w-full max-w-sm mx-4" onClick={e => e.stopPropagation()}>
            <div className="flex items-center gap-3 mb-4">
              <div className="w-9 h-9 rounded-lg bg-red-50 flex items-center justify-center flex-shrink-0">
                <Trash2 size={16} className="text-red-600" />
              </div>
              <div>
                <p className="font-semibold text-text text-sm">Delete file?</p>
                <p className="text-xs text-muted mt-0.5">This action cannot be undone.</p>
              </div>
            </div>
            <p className="text-sm text-muted mb-5 break-all bg-surface rounded-lg px-3 py-2 font-mono text-xs">
              {deleteConfirmRow.file_name}
            </p>
            <div className="flex gap-2 justify-end">
              <button
                onClick={() => setDeleteConfirmRow(null)}
                disabled={deleteLoading}
                className="px-4 py-1.5 text-sm rounded-lg border border-border text-muted hover:text-text hover:border-text/20 transition-colors disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                onClick={() => void confirmDelete()}
                disabled={deleteLoading}
                className="px-4 py-1.5 text-sm rounded-lg bg-red-600 text-white hover:bg-red-700 transition-colors disabled:opacity-50 flex items-center gap-1.5"
              >
                {deleteLoading ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Bulk Delete confirmation dialog */}
      {bulkDeleteConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={() => !deleteLoading && setBulkDeleteConfirmOpen(false)}>
          <div className="bg-card border border-border rounded-xl shadow-xl p-6 w-full max-w-md mx-4" onClick={e => e.stopPropagation()}>
            <div className="flex items-center gap-3 mb-4">
              <div className="w-9 h-9 rounded-lg bg-red-50 flex items-center justify-center flex-shrink-0">
                <Trash2 size={16} className="text-red-600" />
              </div>
              <div>
                <p className="font-semibold text-text text-sm">Delete {selectedRows.length} files?</p>
                <p className="text-xs text-muted mt-0.5">This action cannot be undone.</p>
              </div>
            </div>
            <div className="max-h-48 overflow-y-auto mb-5 bg-surface rounded-lg p-2.5 space-y-1 divide-y divide-border/40 text-xs">
              {selectedRows.map(r => (
                <div key={r.db_id || r.id || r.file_name} className="py-1 px-1 font-mono text-text truncate">
                  {r.file_name}
                </div>
              ))}
            </div>
            <div className="flex gap-2 justify-end">
              <button
                onClick={() => setBulkDeleteConfirmOpen(false)}
                disabled={deleteLoading}
                className="px-4 py-1.5 text-sm rounded-lg border border-border text-muted hover:text-text hover:border-text/20 transition-colors disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                onClick={() => void confirmBulkDelete()}
                disabled={deleteLoading}
                className="px-4 py-1.5 text-sm rounded-lg bg-red-600 text-white hover:bg-red-700 transition-colors disabled:opacity-50 flex items-center gap-1.5"
              >
                {deleteLoading ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
                Delete {selectedRows.length} files
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── XML / Word to InDesign Conversion Modal ────────────────────────────── */}
      {xmlToIndesignFile && (
        <XmlToIndesignModal
          isOpen={xmlToIndesignFile !== null}
          onClose={() => setXmlToIndesignFile(null)}
          fileId={xmlToIndesignFile.id}
          fileName={xmlToIndesignFile.name}
          processType={xmlToIndesignFile.processType || 'xml_to_indesign'}
          projectId={pid}
          onComplete={invalidateFiles}
        />
      )}

      {/* ── File locks: check-in, admin release, lock log, chapter time log ── */}
      {checkinRow?.db_id && (
        <CheckinModal
          open
          onClose={() => setCheckinRow(null)}
          fileId={checkinRow.db_id}
          filename={checkinRow.file_name}
          version={checkinRow.version ?? 1}
          lockedAt={checkinRow.lockStartedAt}
          stageName={checkinRow.lockStageName}
          onDone={invalidateFiles}
        />
      )}
      {forceReleaseRow?.db_id && (
        <ForceReleaseModal
          open
          onClose={() => setForceReleaseRow(null)}
          fileId={forceReleaseRow.db_id}
          filename={forceReleaseRow.file_name}
          holder={useUsersStore.getState().getUserDisplayNameByUsername(forceReleaseRow.lockedBy) || forceReleaseRow.lockedBy}
          lockKind={forceReleaseRow.lockKind}
          lockedAt={forceReleaseRow.lockStartedAt}
          onDone={invalidateFiles}
        />
      )}
      <FileLockHistoryModal
        fileId={lockHistoryRow?.db_id ?? null}
        filename={lockHistoryRow?.file_name}
        onClose={() => setLockHistoryRow(null)}
      />
      <ChapterTimeReportModal
        open={timeReportOpen}
        onClose={() => setTimeReportOpen(false)}
        projectId={pid}
        chapterId={cid}
        chapterLabel={resolvedChapterLabel}
        currentStage={resolvedStageName}
      />

      {/* ── Art Validation Modal ────────────────────────────────────────── */}
      {artValidationFile && (
        <ArtValidationModal
          isOpen={artValidationFile !== null}
          onClose={() => setArtValidationFile(null)}
          fileId={artValidationFile.id}
          fileName={artValidationFile.name}
        />
      )}

      {/* ── Art Assessment Preview ───────────────────────────────────────── */}
      {assessmentPreview && (
        <AssessmentPreview
          projectId={pid}
          chapterId={cid}
          fileId={assessmentPreview.fileId}
          filename={assessmentPreview.filename}
          isOpen={true}
          onClose={() => { if (!generatingAssessment) setAssessmentPreview(null) }}
          onConfirm={() => runGenerateAssessment(assessmentPreview.fileId, assessmentPreview.filename)}
          confirmBusy={generatingAssessment}
        />
      )}

      {/* ── Delete Chapter Confirmation Modal ──────────────────────────── */}
      <Modal
        isOpen={deleteChapterModalOpen}
        onClose={() => { if (!deletingChapter) setDeleteChapterModalOpen(false) }}
        onConfirm={handleDeleteChapter}
        title="Delete Chapter"
        description={`Are you sure you want to delete chapter "${resolvedChapterName}"? All associated files, pipeline artifacts, and workflow records will be permanently removed.`}
        confirmLabel={deletingChapter ? "Deleting..." : "Delete"}
        loading={deletingChapter}
      />
    </div>
  )
}

