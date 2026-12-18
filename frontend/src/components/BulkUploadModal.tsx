import { useState, useCallback, useRef, useEffect } from 'react'
import type { DragEvent, ChangeEvent } from 'react'
import {
  X, Upload, File, CheckCircle2, AlertCircle,
  Loader2, AlertTriangle,
} from 'lucide-react'
import apiClient, { getApiErrorMessage } from '@/api/client'
import { getFileChecksum, type FileChecksumCandidate } from '@/api/files'
import { toast } from '@/store/useToastStore'
import { fileTypeIcon } from '@/config/fileManagerConfig'
import { showPlanEmailDrafts } from '@/features/projects/usePlanEmailApproval'
import { extractChecksumCandidates, fileMatchesChecksums } from '@/utils/fileChecksum'

// ── Types ──────────────────────────────────────────────────────────────────

type FileStatus = 'pending' | 'uploading' | 'success' | 'unchanged' | 'error'
type Step       = 'select' | 'confirm' | 'uploading' | 'done'

interface UploadFile {
  id:            string
  file:          File
  status:        FileStatus
  progress:      number
  error?:        string
  noChangesMsg?: string
  checking?:     boolean
}

export interface ExistingBulkFile {
  id:       number
  filename: string
  version?: number
}

export interface BulkUploadModalProps {
  open:              boolean
  onClose:           () => void
  projectId:         number
  chapterId:         number
  chapterName:       string
  subfolder:         string
  stageName?:        string
  existingFileNames: string[]
  existingFiles?:    ExistingBulkFile[]
  onComplete:        () => void
  /** Upload into this chapter sub-folder (chapter_folders.id); null/undefined = category top level. */
  folderId?:         number | null
  /** Shown as "Uploading to {folderLabel}", e.g. "Manuscript › Figures". */
  folderLabel?:      string
}

// ── Helpers ────────────────────────────────────────────────────────────────

function formatBytes(bytes: number): string {
  if (bytes < 1024)        return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function FileStatusIcon({ status }: { status: FileStatus }) {
  if (status === 'success')   return <CheckCircle2 size={14} className="text-emerald-500 flex-shrink-0"/>
  if (status === 'unchanged') return <AlertTriangle size={14} className="text-amber-500 flex-shrink-0"/>
  if (status === 'error')     return <AlertCircle  size={14} className="text-red-500 flex-shrink-0"/>
  if (status === 'uploading') return <Loader2     size={14} className="text-primary animate-spin flex-shrink-0"/>
  return null
}

// ── Component ──────────────────────────────────────────────────────────────

export function BulkUploadModal({
  open, onClose, projectId, chapterId, chapterName, subfolder, stageName = '', existingFileNames, existingFiles, onComplete,
  folderId, folderLabel,
}: BulkUploadModalProps) {
  const [files,      setFiles]      = useState<UploadFile[]>([])
  const [step,       setStep]       = useState<Step>('select')
  const [duplicates, setDuplicates] = useState<string[]>([])
  const [isDragging, setIsDragging] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const checksumCacheRef = useRef<Map<number, Array<{ size: number | null; sha256: string }>>>(new Map())
  const checkedIdsRef = useRef<Set<string>>(new Set())
  const activeRunRef = useRef(0)

  // Reset checksum caches when modal closes or target changes
  useEffect(() => {
    if (!open) {
      activeRunRef.current += 1
      checksumCacheRef.current.clear()
      checkedIdsRef.current.clear()
    }
  }, [open, projectId, chapterId])

  // Check incoming files matching existing chapter files for identical SHA-256 bytes
  useEffect(() => {
    if (!open || !existingFiles?.length || files.length === 0) return
    const toCheck = files.filter((uf) => {
      if (checkedIdsRef.current.has(uf.id) || uf.status !== 'pending') return false
      return existingFiles.some((ef) => ef.filename.toLowerCase() === uf.file.name.toLowerCase())
    })
    if (toCheck.length === 0) return

    const runToken = activeRunRef.current
    for (const uf of toCheck) {
      checkedIdsRef.current.add(uf.id)
      const match = existingFiles.find((ef) => ef.filename.toLowerCase() === uf.file.name.toLowerCase())
      if (!match) continue

      setFiles((prev) => prev.map((f) => (f.id === uf.id ? { ...f, checking: true } : f)))
      const loadCandidates = async (): Promise<Array<{ size: number | null; sha256: string }>> => {
        const cached = checksumCacheRef.current.get(match.id)
        if (cached) return cached
        const res = await getFileChecksum(match.id)
        const list = extractChecksumCandidates(res as { size: number | null; sha256: string | null; candidates?: FileChecksumCandidate[] })
        checksumCacheRef.current.set(match.id, list)
        return list
      }

      void loadCandidates()
        .then((candidates) => fileMatchesChecksums(uf.file, candidates))
        .then((matches) => {
          if (activeRunRef.current !== runToken) return
          const msg = matches
            ? `No changes detected — identical to current version (v${match.version ?? 1}).`
            : undefined
          setFiles((prev) => prev.map((f) => (
            f.id === uf.id ? { ...f, checking: false, noChangesMsg: msg } : f
          )))
        })
        .catch(() => {
          if (activeRunRef.current !== runToken) return
          setFiles((prev) => prev.map((f) => (
            f.id === uf.id ? { ...f, checking: false } : f
          )))
        })
    }
  }, [open, files, existingFiles])

  // ── File selection ───────────────────────────────────────────────────────

  const addFiles = useCallback((incoming: FileList | File[]) => {
    const arr = Array.from(incoming)
    setFiles(prev => {
      const existingIds = new Set(prev.map(f => f.id))
      const fresh = arr
        .filter(f => !existingIds.has(f.name + String(f.size)))
        .map(f => ({
          id:       f.name + String(f.size),
          file:     f,
          status:   'pending' as FileStatus,
          progress: 0,
        }))
      return [...prev, ...fresh]
    })
  }, [])

  const removeFile = (id: string) => {
    checkedIdsRef.current.delete(id)
    setFiles(prev => prev.filter(f => f.id !== id))
  }

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setIsDragging(false)
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files)
  }

  const onInputChange = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) addFiles(e.target.files)
    e.target.value = ''
  }

  // ── Upload flow ──────────────────────────────────────────────────────────

  const startUpload = () => {
    if (files.length === 0) return
    const dups = files
      .filter(uf =>
        existingFileNames.some(n => n.toLowerCase() === uf.file.name.toLowerCase())
      )
      .map(uf => uf.file.name)

    if (dups.length > 0) {
      setDuplicates(dups)
      setStep('confirm')
    } else {
      void doUpload()
    }
  }

  const doUpload = async () => {
    setStep('uploading')
    let errorCount = 0
    let unchangedCount = 0

    // Build a lowercase set of existing names for O(1) duplicate lookup
    const existingLower = new Set(existingFileNames.map(n => n.toLowerCase()))

    for (const uf of files) {
      if (uf.noChangesMsg) {
        unchangedCount++
        setFiles(prev => prev.map(f =>
          f.id === uf.id ? { ...f, status: 'unchanged', progress: 100, error: uf.noChangesMsg } : f
        ))
        continue
      }

      setFiles(prev => prev.map(f =>
        f.id === uf.id ? { ...f, status: 'uploading', progress: 0 } : f
      ))

      const isDuplicate = existingLower.has(uf.file.name.toLowerCase())
      const fd = new FormData()
      fd.append('category', subfolder)
      fd.append('files', uf.file)
      if (folderId != null) fd.append('folder_id', String(folderId))

      const url = `/projects/${projectId}/chapters/${chapterId}/files/upload`

      if (isDuplicate) {
        fd.append('replaced_by', 'user')
        fd.append('stage_name', stageName)
      } else {
        fd.append('uploaded_by', 'user')
      }

      try {
        const uploadRes = await apiClient.post(url, fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
          onUploadProgress: (ev) => {
            const pct = ev.total ? Math.round((ev.loaded / ev.total) * 100) : 0
            setFiles(prev => prev.map(f =>
              f.id === uf.id ? { ...f, progress: pct } : f
            ))
          },
        })
        const skippedList = Array.isArray(uploadRes?.data?.skipped) ? uploadRes.data.skipped : []
        if (skippedList.length > 0 && (!uploadRes?.data?.uploaded || uploadRes.data.uploaded.length === 0)) {
          const skip = skippedList[0]
          const isNoChanges = skip?.code === 'NO_CHANGES'
          const msg = skip?.message || (isNoChanges ? 'No changes detected.' : 'File skipped.')
          if (isNoChanges) {
            unchangedCount++
            setFiles(prev => prev.map(f =>
              f.id === uf.id ? { ...f, status: 'unchanged', progress: 100, error: msg, noChangesMsg: msg } : f
            ))
          } else {
            errorCount++
            setFiles(prev => prev.map(f =>
              f.id === uf.id ? { ...f, status: 'error', progress: 100, error: msg } : f
            ))
          }
          continue
        }
        showPlanEmailDrafts(uploadRes?.data)
        setFiles(prev => prev.map(f =>
          f.id === uf.id ? { ...f, status: 'success', progress: 100 } : f
        ))
      } catch (err: unknown) {
        const detail = getApiErrorMessage(err, isDuplicate ? 'Replace failed' : 'Upload failed')
        setFiles(prev => prev.map(f =>
          f.id === uf.id ? { ...f, status: 'error', error: detail } : f
        ))
        errorCount++
      }
    }

    setStep('done')
    if (errorCount === 0 && unchangedCount === 0) {
      toast.success(`${files.length} file${files.length > 1 ? 's' : ''} uploaded successfully`)
      onComplete()
    } else if (errorCount === 0 && unchangedCount > 0) {
      toast.warning(`${unchangedCount} unchanged file${unchangedCount > 1 ? 's' : ''} skipped (no changes detected)`)
    } else {
      toast.error(`${errorCount} file${errorCount > 1 ? 's' : ''} failed to upload`)
    }
  }

  // ── Reset & close ────────────────────────────────────────────────────────

  const handleClose = () => {
    if (step === 'uploading') return
    const hadSuccess = step === 'done' && files.some(f => f.status === 'success')
    setFiles([])
    setStep('select')
    setDuplicates([])
    setIsDragging(false)
    if (hadSuccess) {
      onComplete()
    } else {
      onClose()
    }
  }

  if (!open) return null

  const successCount   = files.filter(f => f.status === 'success').length
  const unchangedFiles = files.filter(f => Boolean(f.noChangesMsg) || f.status === 'unchanged')
  const errorFiles     = files.filter(f => f.status === 'error')
  const isCheckingAny  = files.some(f => Boolean(f.checking))
  const allUnchanged   = files.length > 0 && files.every(f => Boolean(f.noChangesMsg))
  const isUploading    = step === 'uploading'

  // ── Render ───────────────────────────────────────────────────────────────

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm"
        onClick={handleClose}
      />

      {/* Modal */}
      <div className="relative bg-card rounded-2xl shadow-2xl border border-border w-full max-w-lg overflow-hidden flex flex-col max-h-[90vh]">

        {/* ── Header ───────────────────────────────────────────────────── */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border flex-shrink-0">
          <div>
            <h2 className="text-sm font-bold text-text">Bulk Upload</h2>
            <p className="text-[11px] text-muted mt-0.5">
              {folderId != null && folderLabel
                ? <>Uploading to {folderLabel} · {chapterName}</>
                : <>{subfolder} folder · {chapterName}</>}
            </p>
          </div>
          <button
            onClick={handleClose}
            disabled={isUploading}
            className="p-1.5 rounded-lg text-muted hover:text-text hover:bg-surface transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
          >
            <X size={15}/>
          </button>
        </div>

        {/* ── Duplicate confirmation ────────────────────────────────────── */}
        {step === 'confirm' && (
          <div className="px-5 py-5 space-y-4 overflow-y-auto">
            <div className="flex items-start gap-3 p-3 bg-amber-50 border border-amber-200 rounded-xl">
              <AlertTriangle size={16} className="text-amber-600 flex-shrink-0 mt-0.5"/>
              <div>
                <p className="text-xs font-semibold text-amber-800">
                  Some files already exist
                </p>
                <p className="text-[11px] text-amber-700 mt-1">
                  Do you want to replace them?
                </p>
                {folderId != null && folderLabel && (
                  <p className="text-[11px] text-amber-700 mt-1">
                    File names are unique per chapter: the existing file gets a new version and is moved to {folderLabel}.
                  </p>
                )}
              </div>
            </div>

            <div className="space-y-1 max-h-44 overflow-y-auto">
              {duplicates.map(name => {
                const uf = files.find(f => f.file.name.toLowerCase() === name.toLowerCase())
                return (
                  <div key={name}
                    className={`flex items-center justify-between gap-2 px-3 py-2 rounded-lg border ${
                      uf?.noChangesMsg ? 'bg-amber-50/70 border-amber-300' : 'bg-surface border-border'
                    }`}>
                    <div className="flex items-center gap-2 min-w-0">
                      <AlertCircle size={12} className="text-amber-500 flex-shrink-0"/>
                      <span className="text-xs text-text truncate">{name}</span>
                    </div>
                    {uf?.noChangesMsg && (
                      <span role="alert" className="text-[10px] font-semibold text-amber-800 bg-amber-100 border border-amber-300 rounded px-1.5 py-0.5 flex-shrink-0">
                        No changes detected
                      </span>
                    )}
                  </div>
                )
              })}
            </div>

            {allUnchanged && (
              <div role="alert" className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                <AlertTriangle size={14} className="mt-0.5 flex-shrink-0 text-amber-600" />
                <span>No changes detected in any selected file. Edit the file or cancel.</span>
              </div>
            )}

            <div className="flex gap-2 pt-1">
              <button
                onClick={handleClose}
                className="flex-1 py-2 text-xs font-medium border border-border rounded-lg text-text hover:bg-surface transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={() => void doUpload()}
                disabled={allUnchanged || isCheckingAny}
                className="flex-1 py-2 text-xs font-semibold text-white bg-primary rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {unchangedFiles.length > 0 && !allUnchanged ? 'Skip Unchanged & Upload' : 'Replace & Upload'}
              </button>
            </div>
          </div>
        )}

        {/* ── Select / Uploading / Done ─────────────────────────────────── */}
        {step !== 'confirm' && (
          <>
            {/* Drop zone — only shown in select step */}
            {step === 'select' && (
              <div className="px-5 pt-5 flex-shrink-0">
                <div
                  onDragOver={e => { e.preventDefault(); setIsDragging(true) }}
                  onDragLeave={() => setIsDragging(false)}
                  onDrop={onDrop}
                  onClick={() => inputRef.current?.click()}
                  className={`border-2 border-dashed rounded-xl flex flex-col items-center justify-center gap-2 py-8 cursor-pointer transition-all select-none
                    ${isDragging
                      ? 'border-primary bg-accent scale-[0.99]'
                      : 'border-border hover:border-primary/50 hover:bg-surface'
                    }`}
                >
                  <div className={`p-3 rounded-full transition-colors ${isDragging ? 'bg-primary/10' : 'bg-surface'}`}>
                    <Upload size={20} className={isDragging ? 'text-primary' : 'text-muted'}/>
                  </div>
                  <p className="text-xs font-semibold text-text">
                    {isDragging ? 'Drop to add files' : 'Drop files here or click to browse'}
                  </p>
                  <p className="text-[11px] text-muted">Multiple files supported</p>
                  <input
                    ref={inputRef}
                    type="file"
                    multiple
                    className="hidden"
                    onChange={onInputChange}
                  />
                </div>
              </div>
            )}

            {/* Done summary banner */}
            {step === 'done' && (
              <div className="px-5 pt-5 flex-shrink-0">
                <div className={`flex items-center gap-3 p-3 rounded-xl border text-xs font-medium
                  ${errorFiles.length === 0 && unchangedFiles.length === 0
                    ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                    : 'bg-amber-50 border-amber-200 text-amber-800'
                  }`}>
                  {errorFiles.length === 0 && unchangedFiles.length === 0
                    ? <><CheckCircle2 size={14}/> {successCount} file{successCount > 1 ? 's' : ''} uploaded successfully</>
                    : <><AlertTriangle size={14}/> {successCount} uploaded · {unchangedFiles.length} unchanged skipped · {errorFiles.length} failed</>
                  }
                </div>
              </div>
            )}

            {/* File list */}
            {files.length > 0 && (
              <div className="px-5 pt-3 overflow-y-auto flex-1 min-h-0 space-y-1.5 pb-1">
                {files.map(uf => {
                  const ext = uf.file.name.split('.').pop() ?? ''
                  const { color } = fileTypeIcon(ext)
                  return (
                    <div key={uf.id}
                      className={`flex items-center gap-2.5 px-3 py-2.5 rounded-xl border ${
                        uf.noChangesMsg || uf.status === 'unchanged'
                          ? 'bg-amber-50/60 border-amber-300'
                          : 'bg-surface border-border'
                      }`}>
                      <File size={14} style={{ color }} className="flex-shrink-0"/>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center justify-between gap-2">
                          <p className="text-xs font-medium text-text truncate">{uf.file.name}</p>
                          <span className="text-[10px] text-muted flex-shrink-0">
                            {formatBytes(uf.file.size)}
                          </span>
                        </div>
                        {/* Progress bar — shown while uploading or done */}
                        {(isUploading || step === 'done') && (
                          <div className="flex items-center gap-2 mt-1.5">
                            <div className="flex-1 h-1.5 bg-border rounded-full overflow-hidden">
                              <div
                                className={`h-full rounded-full transition-all duration-300 ${
                                  uf.status === 'error'     ? 'bg-red-500' :
                                  uf.status === 'unchanged' ? 'bg-amber-500' :
                                  uf.status === 'success'   ? 'bg-emerald-500' : 'bg-primary'
                                }`}
                                style={{ width: `${uf.progress}%` }}
                              />
                            </div>
                            <span className="text-[10px] text-muted w-8 text-right tabular-nums">
                              {uf.progress}%
                            </span>
                          </div>
                        )}
                        {uf.checking && (
                          <p className="text-[10px] text-muted mt-0.5">Checking for changes…</p>
                        )}
                        {uf.noChangesMsg && uf.status !== 'error' && (
                          <p role="alert" className="text-[10px] font-medium text-amber-800 mt-0.5">
                            {uf.noChangesMsg}
                          </p>
                        )}
                        {uf.status === 'error' && uf.error && (
                          <p className="text-[10px] text-red-500 mt-0.5 truncate">{uf.error}</p>
                        )}
                      </div>
                      {/* Status icon */}
                      <FileStatusIcon status={uf.status}/>
                      {/* Remove button — only in select step */}
                      {step === 'select' && (
                        <button
                          onClick={() => removeFile(uf.id)}
                          className="p-0.5 rounded text-muted hover:text-red-500 transition-colors flex-shrink-0"
                        >
                          <X size={12}/>
                        </button>
                      )}
                    </div>
                  )
                })}
              </div>
            )}

            {/* Empty state */}
            {files.length === 0 && step === 'select' && (
              <div className="px-5 pt-3 pb-2">
                <p className="text-center text-[11px] text-muted py-2">
                  No files selected yet
                </p>
              </div>
            )}

            {step === 'select' && allUnchanged && (
              <div className="px-5 pt-2 flex-shrink-0">
                <div role="alert" className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                  <AlertTriangle size={14} className="mt-0.5 flex-shrink-0 text-amber-600" />
                  <span>No changes detected in any selected file. Modify the file or choose another file to upload.</span>
                </div>
              </div>
            )}

            {/* ── Footer ─────────────────────────────────────────────────── */}
            <div className="px-5 py-4 flex items-center justify-between gap-3 border-t border-border flex-shrink-0 mt-2">
              <span className="text-[11px] text-muted">
                {step === 'done'
                  ? `${successCount}/${files.length} uploaded`
                  : files.length === 0
                    ? 'No files selected'
                    : `${files.length} file${files.length > 1 ? 's' : ''} selected`
                }
              </span>
              <div className="flex gap-2">
                {step === 'done' ? (
                  <button
                    onClick={handleClose}
                    className="px-4 py-1.5 text-xs font-semibold text-white bg-primary rounded-lg hover:bg-primary/90 transition-colors"
                  >
                    Done
                  </button>
                ) : (
                  <>
                    <button
                      onClick={handleClose}
                      disabled={isUploading}
                      className="px-3 py-1.5 text-xs font-medium border border-border rounded-lg text-text hover:bg-surface transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={startUpload}
                      disabled={files.length === 0 || allUnchanged || isCheckingAny || isUploading}
                      className="inline-flex items-center gap-1.5 px-4 py-1.5 text-xs font-semibold text-white bg-primary rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                      {isUploading
                        ? <><Loader2 size={12} className="animate-spin"/> Uploading…</>
                        : isCheckingAny
                          ? <><Loader2 size={12} className="animate-spin"/> Checking…</>
                          : <><Upload size={12}/> Upload</>
                      }
                    </button>
                  </>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
