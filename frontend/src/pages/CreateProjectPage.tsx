import { pmCandidates } from '@/utils/pmRoles'
import { useState, useEffect, useMemo, useRef, useCallback } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Upload, X, FileArchive, FileText, CheckCircle2, AlertTriangle, ExternalLink, Layers, BookOpen, ChevronRight, ChevronDown, ArrowLeft, Sparkles, Calendar } from 'lucide-react'
import { clientsApi, type Client } from '@/api/clients'
import { projectsApi, type ProjectCreate, type POExtractionResponse } from '@/api/projects'
import { uploadsApi } from '@/api/uploads'
import { usersApi, type User } from '@/api/users'
import { workflowsApi } from '@/api/workflows'
import type { WorkflowStage } from '@/api/workflows'
import { stagesApi, type Stage, PROJECT_PM_OWNER } from '@/api/stages'
import { fileNamingApi, type FileNamingFormat } from '@/api/fileNaming'
import { WorkflowTrackConfigurator } from '@/components/projects/WorkflowTrackConfigurator'
import { toast } from '@/store/useToastStore'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { Button } from '@/components/ui/Button'
import { Spinner } from '@/components/ui/Spinner'
import { useRBAC } from '@/hooks/useRBAC'
import { PROJECT_TYPE_OPTIONS } from '@/utils/projectTypes'

// ── Helpers ───────────────────────────────────────────────────────────────────

function clientLabel(c: Client): string {
  if (c.name_company) return c.name_company
  if (c.company) return c.company
  if (c.first_name || c.surname) return [c.first_name, c.surname].filter(Boolean).join(' ')
  return `Client #${c.id}`
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

// Mirrors app/domains/projects/po_intake/detect.py TEMPLATE_LABELS
const PO_TEMPLATE_LABELS: Record<string, string> = {
  wk_lww: 'WK / LWW launch form',
  wk_blf: 'Wolters Kluwer Book Launch Form (BLF)',
  kendall_hunt: 'Kendall Hunt RFQ',
  artech_house: 'Artech House',
  springer: 'Springer Publishing Assignment Memo',
  bep: 'Business Expert Press',
}

const PO_VENDOR_HINTS: Record<string, string> = {
  wk_lww: 'Wolters Kluwer',
  wk_blf: 'Wolters Kluwer',
  kendall_hunt: 'Kendall Hunt',
  artech_house: 'Artech House',
  springer: 'Springer Publishing',
}


const KLUPA02_CLIENT_PM_OPTIONS = [
  'Alicia Jackson',
  'Bridgett Dougherty',
  'Catherine Ott',
  'Frances Gunning',
  'Jennifer Harper',
  'Kirstin Johnson',
  'Matthew West',
  'Nancy Devaux',
].map(name => ({ value: name, label: name }))

function humanizeKey(key: string): string {
  return key.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())
}

function formatExtraValue(value: unknown): string | null {
  if (value === null || value === undefined) return null
  if (Array.isArray(value)) {
    if (!value.length) return null
    return value.map(v => (typeof v === 'object' ? JSON.stringify(v) : String(v))).join(', ')
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>).filter(([, v]) => formatExtraValue(v) !== null)
    if (!entries.length) return null
    return entries.map(([k, v]) => `${humanizeKey(k)}: ${formatExtraValue(v)}`).join(' · ')
  }
  const text = String(value).trim()
  return text ? text : null
}

// ── Validation ────────────────────────────────────────────────────────────────

function validate(f: Partial<ProjectCreate>, isWeeklyMode = false, maFirst = false): Record<string, string> {
  const e: Record<string, string> = {}
  if (!f.client_id) e.client_id = 'Client is required'
  if (!f.project_code?.trim()) e.project_code = 'Project Code is required'
  if (!maFirst && !f.workflow_name?.trim()) e.workflow_name = 'Workflow is required'
  if (!isWeeklyMode) {
    if (!f.project_title?.trim()) e.project_title = 'Project Title is required'
    if (!f.xml_standard?.trim()) e.xml_standard = 'XML Standard is required'
    if (!f.copyright_year) e.copyright_year = 'Copyright Year is required'
    if (!f.due_date?.trim()) e.due_date = 'Due Date is required'
  }
  return e
}


function extractAuthorLast(raw: string): string {
  const primary = raw.split(/[;&]/)[0]?.split(',')[0]?.trim() ?? ''
  const clean = primary.replace(/\b(jr|sr|ii|iii|iv|phd|md|rn|dnp|ed\.?)\b\.?/gi, '').trim()
  const parts = clean.split(/\s+/).filter(Boolean)
  return parts[parts.length - 1] ?? ''
}

function renderRulePreview(
  tpl: string | undefined,
  caseMode: string | undefined,
  author: string,
  isbn: string,
  code: string,
): string {
  if (!tpl) return ''
  const last = extractAuthorLast(author) || 'Author'
  const cleanIsbn = isbn.replace(/[^0-9Xx]/g, '') || '9780000000000'
  const digits = code.replace(/\D/g, '').slice(-6) || '000000'
  let out = tpl
    .replace(/\{author_last:first3\}/g, last.slice(0, 3))
    .replace(/\{author_last:nospace\}/g, last.replace(/\s+/g, ''))
    .replace(/\{author_last\}/g, last)
    .replace(/\{isbn:last5\}/g, cleanIsbn.slice(-5))
    .replace(/\{isbn\}/g, cleanIsbn)
    .replace(/\{nn:3\}/g, '001')
    .replace(/\{nn\}/g, '01')
    .replace(/\{letter\}/g, 'A')
    .replace(/\{job_no\}/g, digits)
    .replace(/\{job_id:prefix\}/g, code.replace(/[-_].*$/, '') || digits)
    .replace(/\{job_id\}/g, code || digits)
  if (caseMode === 'upper') out = out.toUpperCase()
  else if (caseMode === 'lower') out = out.toLowerCase()
  return out
}

// ── Section Divider ───────────────────────────────────────────────────────────

function Section({ title, icon: Icon, required }: { title: string; icon?: React.ElementType; required?: boolean }) {
  return (
    <div className="col-span-2 flex items-center gap-2 pt-3 pb-1">
      {Icon && <Icon size={14} className="text-primary flex-shrink-0" />}
      <h3 className="text-xs font-semibold text-primary uppercase tracking-wider whitespace-nowrap">
        {title}
        {required && <span className="text-danger ml-0.5 font-bold">*</span>}
      </h3>
      <div className="flex-1 h-px bg-border" />
    </div>
  )
}

// ── PO Import ─────────────────────────────────────────────────────────────────

type PoState = 'idle' | 'extracting' | 'done'

interface PoUploadProps {
  onExtracted: (file: File, result: POExtractionResponse | null) => void
  onRemove: () => void
}

function PoUpload({ onExtracted, onRemove }: PoUploadProps) {
  const [poFile, setPoFile] = useState<File | null>(null)
  const [isDragging, setIsDragging] = useState(false)
  const [poState, setPoState] = useState<PoState>('idle')
  const [result, setResult] = useState<POExtractionResponse | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  async function processFile(file: File) {
    const isSupported = /\.(pdf|xlsx|docx)$/i.test(file.name)
    if (!isSupported) {
      toast.error('Only .pdf, .xlsx, or .docx files are allowed')
      return
    }
    setPoFile(file)
    setPoState('extracting')
    setResult(null)
    try {
      const extracted = await projectsApi.extractPO(file)
      setResult(extracted)
      setPoState('done')
      onExtracted(file, extracted)
    } catch (err) {
      setPoState('done')
      onExtracted(file, null)
      toast.error('Could not read that PO file — fill in the form manually.')
    }
  }

  function removeFile() {
    setPoFile(null)
    setResult(null)
    setPoState('idle')
    onRemove()
    if (inputRef.current) inputRef.current.value = ''
  }

  const onDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    setIsDragging(false)
    const file = e.dataTransfer.files[0]
    if (file) processFile(file)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  if (poFile) {
    const filledCount = result ? Object.values(result.fields).filter(v => v !== null && v !== undefined && v !== '').length : 0
    const extraCount = result ? Object.keys(result.extras).filter(k => formatExtraValue(result.extras[k]) !== null).length : 0
    const recognized = result && result.template_detected !== 'unknown'

    return (
      <div className="col-span-2 rounded-xl border border-border bg-surface p-4 flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-accent rounded-lg">
              <FileText size={18} className="text-primary" />
            </div>
            <div>
              <p className="text-sm font-medium text-text">{poFile.name}</p>
              <p className="text-xs text-muted">{formatBytes(poFile.size)}</p>
            </div>
          </div>
          <button onClick={removeFile} className="p-1.5 rounded-lg hover:bg-border text-muted hover:text-text transition-colors">
            <X size={14} />
          </button>
        </div>

        {poState === 'extracting' && (
          <div className="flex items-center gap-2 text-xs text-muted">
            <Spinner size="sm" /> Detecting template &amp; extracting fields…
          </div>
        )}

        {poState === 'done' && result && recognized && (
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center gap-2 text-xs text-success font-medium">
              <CheckCircle2 size={13} />
              <span>Fields extracted</span>
              <span className="inline-flex items-center text-[10px] font-bold bg-accent text-primary rounded-full px-2 py-0.5">
                {PO_TEMPLATE_LABELS[result.template_detected] ?? result.template_detected}
              </span>
            </div>
            <p className="text-xs text-muted">
              <strong className="text-text">{filledCount}</strong> field(s) auto-filled
              {extraCount > 0 && <> · <strong className="text-text">{extraCount}</strong> extra detail(s) captured below</>}
            </p>
          </div>
        )}

        {poState === 'done' && result && !recognized && (
          <div className="flex items-center gap-2 text-xs text-warning font-medium">
            <AlertTriangle size={13} />
            <span>Template not recognized — please fill in the form manually.</span>
          </div>
        )}

        {poState === 'done' && result && result.warnings.length > 0 && (
          <ul className="text-xs text-warning flex flex-col gap-0.5 pl-4 list-disc">
            {result.warnings.map((w, i) => <li key={i}>{w}</li>)}
          </ul>
        )}
      </div>
    )
  }

  return (
    <div
      className={`col-span-2 rounded-xl border-2 border-dashed transition-colors cursor-pointer ${isDragging ? 'border-primary bg-accent/40' : 'border-border hover:border-primary/50 bg-surface'
        }`}
      onDragOver={e => { e.preventDefault(); setIsDragging(true) }}
      onDragLeave={() => setIsDragging(false)}
      onDrop={onDrop}
      onClick={() => inputRef.current?.click()}
    >
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,.xlsx,.docx"
        className="hidden"
        onChange={e => { const f = e.target.files?.[0]; if (f) processFile(f) }}
      />
      <div className="flex flex-col items-center gap-2 py-6 px-4 text-center select-none">
        <div className={`p-3 rounded-full transition-colors ${isDragging ? 'bg-primary/20' : 'bg-surface'}`}>
          <Upload size={20} className={isDragging ? 'text-primary' : 'text-muted'} />
        </div>
        <p className="text-sm font-medium text-text">Drag &amp; drop a customer PO here</p>
        <p className="text-xs text-muted">or click to browse — <strong>.pdf, .xlsx or .docx</strong></p>
        <p className="text-[11px] text-muted mt-1">We'll try to pre-fill the form below from it</p>
      </div>
    </div>
  )
}

// ── ZIP Upload ────────────────────────────────────────────────────────────────

type ZipState = 'idle' | 'processing' | 'done'

interface ZipUploadProps {
  onFileReady: (file: File | null) => void
}

function ZipUpload({ onFileReady }: ZipUploadProps) {
  const [zipFile, setZipFile] = useState<File | null>(null)
  const [isDragging, setIsDragging] = useState(false)
  const [zipState, setZipState] = useState<ZipState>('idle')
  const [progress, setProgress] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)

  function processFile(file: File) {
    if (!file.name.toLowerCase().endsWith('.zip')) {
      toast.error('Only .zip files are allowed')
      return
    }
    setZipFile(file)
    setZipState('processing')
    setProgress(0)
    onFileReady(file)

    intervalRef.current = setInterval(() => {
      setProgress(p => {
        if (p >= 100) {
          if (intervalRef.current) clearInterval(intervalRef.current)
          setZipState('done')
          return 100
        }
        return p + 25
      })
    }, 200)
  }

  useEffect(() => () => {
    if (intervalRef.current) clearInterval(intervalRef.current)
  }, [])

  function removeFile() {
    setZipFile(null)
    setZipState('idle')
    setProgress(0)
    onFileReady(null)
    if (inputRef.current) inputRef.current.value = ''
  }

  const onDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    setIsDragging(false)
    const file = e.dataTransfer.files[0]
    if (file) processFile(file)
  }, [])

  if (zipFile) {
    return (
      <div className="col-span-2 rounded-xl border border-border bg-surface p-4 flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-accent rounded-lg">
              <FileArchive size={18} className="text-primary" />
            </div>
            <div>
              <p className="text-sm font-medium text-text">{zipFile.name}</p>
              <p className="text-xs text-muted">{formatBytes(zipFile.size)}</p>
            </div>
          </div>
          <button onClick={removeFile} className="p-1.5 rounded-lg hover:bg-border text-muted hover:text-text transition-colors">
            <X size={14} />
          </button>
        </div>

        {/* Progress bar */}
        {zipState === 'processing' && (
          <div>
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs text-muted">Validating ZIP…</span>
              <span className="text-xs text-muted">{progress}%</span>
            </div>
            <div className="h-1.5 rounded-full bg-border overflow-hidden">
              <div
                className="h-full bg-primary rounded-full transition-all duration-200"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>
        )}

        {/* Done */}
        {zipState === 'done' && (
          <div className="flex items-center gap-2 text-xs text-success">
            <CheckCircle2 size={13} />
            <span>ZIP validated — chapters will be extracted after the project is saved.</span>
          </div>
        )}
      </div>
    )
  }

  return (
    <div
      className={`col-span-2 rounded-xl border-2 border-dashed transition-colors cursor-pointer ${isDragging ? 'border-primary bg-accent/40' : 'border-border hover:border-primary/50 bg-surface'
        }`}
      onDragOver={e => { e.preventDefault(); setIsDragging(true) }}
      onDragLeave={() => setIsDragging(false)}
      onDrop={onDrop}
      onClick={() => inputRef.current?.click()}
    >
      <input
        ref={inputRef}
        type="file"
        accept=".zip"
        className="hidden"
        onChange={e => { const f = e.target.files?.[0]; if (f) processFile(f) }}
      />
      <div className="flex flex-col items-center gap-2 py-8 px-4 text-center select-none">
        <div className={`p-3 rounded-full transition-colors ${isDragging ? 'bg-primary/20' : 'bg-surface'}`}>
          <Upload size={22} className={isDragging ? 'text-primary' : 'text-muted'} />
        </div>
        <p className="text-sm font-medium text-text">Drag & drop ZIP file here</p>
        <p className="text-xs text-muted">or click to browse — <strong>.zip only</strong></p>
        <p className="text-[11px] text-muted mt-1">May contain chapters, XML files, images, manuscript files</p>
      </div>
    </div>
  )
}

// ── Main Component ────────────────────────────────────────────────────────────

export function CreateProjectPage() {
  const navigate = useNavigate()
  const { clientId } = useParams<{ clientId: string }>()
  const parsedClientId = clientId ? Number(clientId) : undefined

  const INIT: Partial<ProjectCreate> = {
    status: 'Planning',
    priority: 'Normal',
    actual_pages: 0,
    client_id: parsedClientId ?? undefined,
    xml_standard: 'BITS',
  }

  const [form, setForm] = useState<Partial<ProjectCreate>>(INIT)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [zipFile, setZipFile] = useState<File | null>(null)
  const [isWeeklyMode, setIsWeeklyMode] = useState(false)

  // PO import — poFilledValues tracks exactly which values we auto-filled, so removing
  // the PO reverts only those (a manual edit made afterwards is never clobbered).
  const [poResult, setPoResult] = useState<POExtractionResponse | null>(null)
  const [poFilledValues, setPoFilledValues] = useState<Record<string, unknown>>({})
  const [poFile, setPoFile] = useState<File | null>(null)

  // Author has no column on the Project model — kept as a standalone field and saved into
  // file_details (via extracted_po_data) alongside the rest of the PO extras.
  const [authorName, setAuthorName] = useState('')

  // Tracks configuration
  const [designWfEnabled, setDesignWfEnabled] = useState(false)
  const [designWfName, setDesignWfName] = useState('')
  const [designDueDate, setDesignDueDate] = useState('')
  const [msWfEnabled, setMsWfEnabled] = useState(true)
  const [msWfName, setMsWfName] = useState('')
  const [msDueDate, setMsDueDate] = useState('')
  const [artWfEnabled, setArtWfEnabled] = useState(false)
  const [artWfName, setArtWfName] = useState('')
  const [artDueDate, setArtDueDate] = useState('')

  // Reference data
  const [clients, setClients] = useState<Client[]>([])
  const [users, setUsers] = useState<User[]>([])
  const [allWorkflowStages, setAllWorkflowStages] = useState<WorkflowStage[]>([])
  const [maStage, setMaStage] = useState<Stage | null>(null)
  const [maFirst, setMaFirst] = useState(false)
  // Inputs: "Upload now (ZIP)" or "PM adds later" (no inputs, no workflows; the PM sends to MA from the project).
  // The Estimation Team always creates "PM adds later".
  const { isEstimation } = useRBAC()
  const [inputsLaterChoice, setInputsLaterChoice] = useState(false)
  const [namingFormats, setNamingFormats] = useState<FileNamingFormat[]>([])
  const [initLoad, setInitLoad] = useState(true)

  useEffect(() => {
    const clientsPromise = clientsApi.list().catch((err) => {
      console.error('Failed to load clients:', err)
      return []
    })
    const usersPromise = usersApi.list().catch((err) => {
      console.error('Failed to load users:', err)
      return []
    })
    const workflowsPromise = workflowsApi.getAllStages().catch((err) => {
      console.error('Failed to load workflows:', err)
      return []
    })
    const stagesPromise = stagesApi.list().catch(() => [])
    const namingPromise = fileNamingApi.list().catch(() => null)

    Promise.all([clientsPromise, usersPromise, workflowsPromise, stagesPromise, namingPromise])
      .then(([c, u, ws, stagesList, namingRes]) => {
        setClients(c)
        setUsers(u)
        setAllWorkflowStages(ws)
        const activeMa = (stagesList || []).find(
          s => s.stage_name.toLowerCase() === 'manuscript analysis' && s.active_status !== false,
        ) ?? null
        setMaStage(activeMa)
        if (activeMa) {
          setMaFirst(true)
        }
        if (namingRes?.formats) {
          setNamingFormats(namingRes.formats)
        }
        // Auto-fill client fields once clients are loaded
        if (parsedClientId) {
          const client = c.find(x => x.id === parsedClientId)
          if (client) {
            setForm(f => ({
              ...f,
              client_name: client.name_company ?? client.company ?? [client.first_name, client.surname].filter(Boolean).join(' ') ?? '',
              division_code: client.division ?? '',
              customer_contact: client.email ?? client.phone_main ?? '',
            }))
          }
        }
      })
      .catch(() => toast.error('Failed to load form data'))
      .finally(() => setInitLoad(false))
  }, [parsedClientId])

  function set<K extends keyof ProjectCreate>(key: K, value: ProjectCreate[K]) {
    setForm(f => ({ ...f, [key]: value }))
    setErrors(e => { const n = { ...e }; delete n[key as string]; return n })
  }

  // Auto-fill from selected client
  function handleClientChange(clientIdStr: string) {
    const id = Number(clientIdStr)
    set('client_id', id || null)
    const c = clients.find(x => x.id === id)
    if (c) {
      set('client_name', c.name_company ?? c.company ?? [c.first_name, c.surname].filter(Boolean).join(' ') ?? '')
      set('division_code', c.division ?? '')
      set('customer_contact', c.email ?? c.phone_main ?? '')
    } else {
      set('client_name', '')
      set('division_code', '')
      set('customer_contact', '')
    }
  }

  // PO import — only fills fields that are currently blank, and remembers exactly what it
  // set (poFilledValues) so removing the PO later never reverts a manual edit made after import.
  function handlePoExtracted(file: File, result: POExtractionResponse | null) {
    setPoFile(file)

    if (result) {
      // author_names actually populates the form's Author field, so visually move it
      // from extras to fields so the UI displays it under "Auto-filled Fields"
      if (result.extras['author_names'] !== undefined && result.extras['author_names'] !== null) {
        result.fields['author_names'] = result.extras['author_names']
        delete result.extras['author_names']
      }
      // The PO's e-book ISBN fills the E-ISBN field (the server also keeps it as ebook_isbn)
      if (result.extras['ebook_isbn'] && !result.fields.eisbn_no) {
        result.fields.eisbn_no = String(result.extras['ebook_isbn'])
      }
    }

    setPoResult(result)
    if (!result) return

    const filled: Record<string, unknown> = {}
    setForm(f => {
      const next: Record<string, unknown> = { ...f }
      for (const [key, value] of Object.entries(result.fields)) {
        if (value === null || value === undefined || value === '') continue
        const current = next[key]
        if (current === undefined || current === null || current === '') {
          next[key] = value
          filled[key] = value
        }
      }
      return next as Partial<ProjectCreate>
    })
    const authorsRaw = result.fields['author_names'] ?? result.extras['author_names']
    if (authorsRaw) {
      const joined = Array.isArray(authorsRaw) ? authorsRaw.map(String).join('; ') : String(authorsRaw)
      setAuthorName(current => {
        if (current.trim()) return current
        filled.__author_name = joined
        return joined
      })
    }
    setPoFilledValues(filled)

    result.warnings.forEach(w => toast.error(w))

    if (result.template_detected === 'wk_blf') {
      setForm(f => ({
        ...f,
        billing_type: f.billing_type || 'full',
        billing_location: f.billing_location || 'S4Carlisle Publishing Services-Singapore',
        accessibility: f.accessibility || 'yes',
        sales_person: f.sales_person || '550',
      }))
    }

    const vendorHint = PO_VENDOR_HINTS[result.template_detected]
    if (vendorHint) {
      setForm(f => {
        if (f.client_id) return f
        const match = clients.filter(c => c.active_status && clientLabel(c).toLowerCase().includes(vendorHint.toLowerCase()))
        if (match.length !== 1) return f
        const c = match[0]
        return {
          ...f,
          client_id: c.id,
          client_name: c.name_company ?? c.company ?? [c.first_name, c.surname].filter(Boolean).join(' ') ?? '',
          division_code: c.division ?? '',
          customer_contact: c.email ?? c.phone_main ?? '',
        }
      })
    }
  }

  function handlePoRemove() {
    setPoFile(null)
    setPoResult(null)
    const { __author_name, ...formValues } = poFilledValues
    setForm(f => {
      const next: Record<string, unknown> = { ...f }
      for (const [key, value] of Object.entries(formValues)) {
        if (next[key] === value) delete next[key]
      }
      return next as Partial<ProjectCreate>
    })
    if (__author_name !== undefined) {
      setAuthorName(current => (current === __author_name ? '' : current))
    }
    setPoFilledValues({})
  }

  const pmUsers = useMemo(() => pmCandidates(users), [users])

  const salesUsers = useMemo(() => users.filter(u => {
    if (!u.active_status) return false
    if (u.user_name === '550' || `${u.first_name || ''} ${u.last_name || ''}`.toLowerCase().includes('nandakumar')) return true
    if (!u.role) return false
    const r = u.role.toLowerCase().replace(/[\s-]/g, '')
    return r.includes('sales')
  }), [users])

  // Build workflow map + ordered stage lists
  const workflowMap = useMemo(() => {
    const map = new Map<string, WorkflowStage[]>()
    for (const s of allWorkflowStages) {
      const list = map.get(s.workflow_name) ?? []
      list.push(s)
      map.set(s.workflow_name, list)
    }
    return map
  }, [allWorkflowStages])

  const selectedDivisionCode = useMemo(() => {
    const fromForm = form.division_code?.trim()
    if (fromForm) return fromForm
    if (form.client_id) {
      const c = clients.find(x => x.id === form.client_id)
      return c?.division?.trim() ?? ''
    }
    return ''
  }, [form.division_code, form.client_id, clients])

  const isKlupa02Customer = selectedDivisionCode.trim().toUpperCase() === 'KLUPA02'
  const isCgrnClient = useMemo(() => {
    const div = selectedDivisionCode.trim().toUpperCase()
    const name = (form.client_name ?? '').trim().toLowerCase()
    return div.includes('CGRN') || name.includes('common ground') || name === 'cgrn'
  }, [selectedDivisionCode, form.client_name])

  useEffect(() => {
    if (!isCgrnClient && isWeeklyMode) {
      setIsWeeklyMode(false)
    }
  }, [isCgrnClient, isWeeklyMode])
  const currentClientPm = (form.client_project_manager ?? '').trim()
  const showKlupa02ClientPmSelect =
    isKlupa02Customer &&
    (!currentClientPm || KLUPA02_CLIENT_PM_OPTIONS.some(o => o.value === currentClientPm))

  // Filter strictly to active workflows mapped to the selected client's division code
  // (in Weekly/No-Schedule mode, also include unmapped or single-stage Language Editing workflows)
  const workflowNames = useMemo(() => {
    const divCode = selectedDivisionCode.toLowerCase()
    if (!divCode) return []

    return Array.from(workflowMap.entries())
      .filter(([name, stages]) => {
        if (stages[0]?.active_status === false) return false
        const divs = stages.flatMap(s => s.division_codes ?? [])
        const mappedToClient = divs.some(d => d.trim().toLowerCase() === divCode)
        if (mappedToClient) return true
        if (isWeeklyMode && (divs.length === 0 || name.toLowerCase().includes('language editing'))) {
          return true
        }
        return false
      })
      .map(([name]) => name)
      .sort((a, b) => a.localeCompare(b))
  }, [workflowMap, selectedDivisionCode, isWeeklyMode])

  useEffect(() => {
    if (!isWeeklyMode) return
    if (!msWfName && workflowNames.length > 0) {
      const preferred = workflowNames.find(n => n.toLowerCase().includes('language editing only'))
        || workflowNames.find(n => n.toLowerCase().includes('language editing'))
        || workflowNames[0]
      if (preferred) {
        setMsWfEnabled(true)
        setMsWfName(preferred)
      }
    }
  }, [isWeeklyMode, workflowNames, msWfName])

  // Clear selected track workflows if they are not mapped to the current client
  useEffect(() => {
    const allowed = new Set(workflowNames)
    if (designWfName && !allowed.has(designWfName)) setDesignWfName('')
    if (msWfName && !allowed.has(msWfName)) setMsWfName('')
    if (artWfName && !allowed.has(artWfName)) setArtWfName('')
  }, [workflowNames, designWfName, msWfName, artWfName])

  function orderStages(stages: WorkflowStage[]): WorkflowStage[] {
    const hasLinks = stages.some(s => s.previous_stage || s.next_stage)
    if (!hasLinks) return stages

    const byName = new Map(stages.map(s => [s.stage_name, s]))
    const first = stages.find(s => !s.previous_stage)
    if (!first) return stages
    const result: WorkflowStage[] = []
    const visited = new Set<string>()
    let cur: WorkflowStage | undefined = first
    while (cur && !visited.has(cur.stage_name)) {
      visited.add(cur.stage_name)
      result.push(cur)
      cur = cur.next_stage ? byName.get(cur.next_stage) : undefined
    }
    if (result.length < stages.length) {
      return stages
    }
    return result
  }

  const selectedFlow = useMemo(() => {
    if (!form.workflow_name) return []
    return orderStages(workflowMap.get(form.workflow_name) ?? [])
  }, [form.workflow_name, workflowMap])

  const clientOptions = useMemo(() =>
    clients
      .filter(c => c.active_status)
      .sort((a, b) => clientLabel(a).localeCompare(clientLabel(b)))
      .map(c => ({ value: String(c.id), label: clientLabel(c) }))
    , [clients])

  const handleCancel = () => {
    if (parsedClientId) {
      navigate(`/clients/${parsedClientId}/projects`)
    } else {
      navigate('/clients')
    }
  }

  const effectiveInputsLater = !isWeeklyMode && (isEstimation || inputsLaterChoice)
  const effectiveMaFirst = !isWeeklyMode && !effectiveInputsLater && maFirst && Boolean(maStage)

  const matchedNamingFormat = useMemo(() => {
    if (!namingFormats.length) return null
    const div = selectedDivisionCode.trim().toLowerCase()
    if (div) {
      const hit = namingFormats.find(f =>
        (f.client_codes || []).some(c => c.trim().toLowerCase() === div),
      )
      if (hit) return hit
    }
    return namingFormats.find(f => f.is_general) ?? null
  }, [namingFormats, selectedDivisionCode])

  /** A person (or the project's PM) is set as the MA stage owner for this client → the MA task is assigned on create. */
  const maHasOwner = useMemo(() => {
    if (!maStage) return false
    const div = selectedDivisionCode.trim().toLowerCase()
    const clientMatch = div
      ? Object.entries(maStage.client_owners || {}).find(([k]) => k.toLowerCase() === div)?.[1]
      : undefined
    return Boolean(clientMatch || maStage.owner_username)
  }, [maStage, selectedDivisionCode])

  const maOwnerDisplay = useMemo(() => {
    if (!maStage) return 'MA Team Lead'
    const div = selectedDivisionCode.trim()
    const clientOwners = maStage.client_owners || {}
    const clientMatch = div
      ? Object.entries(clientOwners).find(([k]) => k.toLowerCase() === div.toLowerCase())?.[1]
      : undefined
    const uname = clientMatch || maStage.owner_username
    if (!uname) return maStage.owner_designation || 'MA Team Lead'
    if (uname === PROJECT_PM_OWNER) return form.project_manager || "Project's PM"
    const u = users.find(x => x.user_name === uname)
    if (u) {
      const full = `${u.first_name || ''} ${u.last_name || ''}`.trim()
      return full ? `${full} (${u.user_name})` : u.user_name
    }
    return uname
  }, [maStage, selectedDivisionCode, form.project_manager, users])

  const liveChapterExample = useMemo(() => {
    if (!matchedNamingFormat || matchedNamingFormat.rule?.manual) return ''
    return renderRulePreview(
      matchedNamingFormat.rule?.chapter,
      matchedNamingFormat.rule?.case,
      authorName,
      form.isbn_no ?? '',
      form.project_code ?? '',
    )
  }, [matchedNamingFormat, authorName, form.isbn_no, form.project_code])

  async function handleSubmit() {
    const primaryWf = effectiveMaFirst ? '' : (msWfName || designWfName || artWfName || '')
    const formWithWf = { ...form, workflow_name: primaryWf }
    const errs = validate(formWithWf, isWeeklyMode, effectiveMaFirst || effectiveInputsLater)
    if (effectiveInputsLater) {
      if (!form.project_manager) errs.project_manager = 'Choose the PM to send the project to'
    } else if (!isWeeklyMode && !zipFile) {
      errs.zip_file = 'ZIP file is required'
    }
    if (Object.keys(errs).length) {
      setErrors(errs)
      toast.error('Please fill in all required fields.')
      const firstErrorKey = Object.keys(errs)[0]
      setTimeout(() => {
        const element = document.getElementById(firstErrorKey)
        if (element) {
          element.scrollIntoView({ behavior: 'smooth', block: 'center' })
          element.focus()
        }
      }, 50)
      return
    }
    setSaving(true)
    try {
      const formData = new FormData()
      const projectCode = (form.project_code ?? '').trim()
      const projectTitle = (form.project_title ?? '').trim() || projectCode
      formData.append('code', projectCode)
      formData.append('title', projectTitle)
      formData.append('xml_standard', isWeeklyMode ? 'N/A' : (form.xml_standard ?? 'BITS'))
      if (isWeeklyMode) formData.append('skip_planning', 'true')
      if (form.client_id) formData.append('client_id', String(form.client_id))
      if (form.client_name) formData.append('client_name', form.client_name)

      if (effectiveInputsLater) {
        formData.append('inputs_later', 'true')
      } else if (effectiveMaFirst) {
        formData.append('ma_first', 'true')
        if (zipFile) formData.append('zip_file', zipFile)
      } else {
        // Set default workflow_name
        formData.append('workflow_name', primaryWf)

        // Track configurations
        if (designWfEnabled && designWfName) {
          formData.append('design_workflow_name', designWfName)
        }
        if (msWfEnabled && msWfName) {
          formData.append('manuscript_workflow_name', msWfName)
        }
        if (artWfEnabled && artWfName) {
          formData.append('art_workflow_name', artWfName)
        }
      }

      if (form.division_code) formData.append('division_code', form.division_code)
      if (form.customer_contact) formData.append('customer_contact', form.customer_contact)
      if (form.category) formData.append('category', form.category)
      if (form.composition) formData.append('composition', form.composition)
      if (form.copyediting_level) formData.append('copyediting_level', form.copyediting_level)
      if (form.project_manager) formData.append('project_manager', form.project_manager)
      if (form.hybrid_project_manager) formData.append('hybrid_project_manager', form.hybrid_project_manager)
      if (form.client_project_manager) formData.append('client_project_manager', form.client_project_manager)
      if (form.sales_person) formData.append('sales_person', form.sales_person)
      if (form.priority) formData.append('priority', form.priority)
      if (form.status) formData.append('status', form.status)
      if (form.edition) formData.append('edition', form.edition)
      if (form.color) formData.append('color', form.color)
      if (form.trim_size) formData.append('trim_size', form.trim_size)
      if (form.copyright_year != null) formData.append('copyright_year', String(form.copyright_year))
      if (form.manuscript_pages != null) formData.append('manuscript_pages', String(form.manuscript_pages))
      if (form.estimated_pages != null) formData.append('estimated_pages', String(form.estimated_pages))
      if (form.actual_pages != null) formData.append('actual_pages', String(form.actual_pages))
      if (form.isbn_no) formData.append('isbn_no', form.isbn_no)
      if (form.eisbn_no) formData.append('eisbn_no', form.eisbn_no)
      if (form.billing_location) formData.append('billing_location', form.billing_location)
      if (form.billing_type) formData.append('billing_type', form.billing_type)
      if (form.project_type) formData.append('project_type', form.project_type)
      if (form.alt_text) formData.append('alt_text', form.alt_text)
      if (form.accessibility) formData.append('accessibility', form.accessibility)
      if (form.due_date) formData.append('due_date', form.due_date)
      if (poResult || authorName.trim() || form.sample_chapter?.trim()) {
        const fileDetails = {
          ...(poResult?.extras ?? {}),
          author_name: authorName.trim() || undefined,
          sample_chapter: form.sample_chapter?.trim() || undefined,
        }
        formData.append('extracted_po_data', JSON.stringify(fileDetails))
      }
      if (poFile) formData.append('po_file', poFile)

      const response = await projectsApi.create(formData)

      if (effectiveInputsLater) {
        toast.success(`Project "${response.project.title ?? response.project.code}" created — sent to the PM for inputs`)
        navigate(form.client_id ? `/clients/${form.client_id}/projects/${response.project.id}` : `/projects/${response.project.id}`)
        return
      }

      if (effectiveMaFirst || response.next === 'project') {
        toast.success(`Project "${response.project.title ?? response.project.code}" created — sent to Manuscript Analysis`)
        navigate(form.client_id ? `/clients/${form.client_id}/projects/${response.project.id}` : `/projects/${response.project.id}`)
        return
      }

      toast.success(`Project "${response.project.title ?? response.project.code}" created`)

      if (!isWeeklyMode && zipFile && response.project.id) {
        try {
          const previewData = await projectsApi.previewZip(response.project.id, zipFile)
          toast.success(`ZIP extracted — please map the files`)
          navigate(`/projects/${response.project.id}/mapping`, { state: { previewData } })
          return // stop further navigation
        } catch {
          toast.error('Project created but ZIP preview failed')
        }
      }

      if (response.redirect_to) {
        navigate(response.redirect_to)
      } else if (form.client_id) {
        navigate(`/clients/${form.client_id}/projects`)
      } else {
        navigate('/clients')
      }
    } catch (err: unknown) {
      let msg = 'Failed to create project'
      try {
        const errData = (err as any)?.response?.data
        if (typeof errData?.detail === 'string') {
          msg = errData.detail
        } else if (typeof errData?.message === 'string') {
          msg = errData.message
        } else if (Array.isArray(errData?.detail)) {
          const details = errData.detail
            .filter((e: any) => e && typeof e === 'object')
            .map((e: any) => {
              const field = Array.isArray(e.loc) ? e.loc.join('.') : String(e.loc || 'unknown')
              const error = typeof e.msg === 'string' ? e.msg : 'validation error'
              return `${field}: ${error}`
            })
          if (details.length > 0) {
            msg = details.join('; ')
          }
        }
      } catch {
        // use default
      }
      toast.error(String(msg))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="flex flex-col gap-6 p-6 min-h-full max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex items-center gap-3">
        <button
          onClick={handleCancel}
          className="p-2 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors"
        >
          <ArrowLeft size={18} />
        </button>
        <div>
          <h1 className="text-2xl font-bold text-text">Create New Project</h1>
          <p className="text-sm text-muted">Fill out the details below to initialize a new project workspace.</p>
        </div>
      </div>

      {initLoad ? (
        <div className="flex items-center justify-center py-20 bg-card rounded-2xl border border-border shadow-sm">
          <Spinner size="lg" />
        </div>
      ) : (
        <div className="bg-card rounded-2xl border border-border p-6 shadow-sm flex flex-col gap-6">
          <div className="grid grid-cols-2 gap-x-4 gap-y-3">
            {!isWeeklyMode && (
              <>
                {/* ── PO Import ───────────────────────────── */}
                <Section title="Import from Purchase Order" icon={FileText} />
                <p className="col-span-2 -mt-2 text-xs text-muted">
                  Optional — upload the customer's PO/RFQ to pre-fill the fields below. Nothing here is required; you can fill everything in by hand instead.
                </p>
                <PoUpload onExtracted={handlePoExtracted} onRemove={handlePoRemove} />

                {poResult && (
                  Object.keys(poResult.fields).some(k => formatExtraValue(poResult.fields[k]) !== null) ||
                  Object.keys(poResult.extras).some(k => formatExtraValue(poResult.extras[k]) !== null)
                ) && (
                    <details className="col-span-2 rounded-xl border border-border overflow-hidden">
                      <summary className="list-none cursor-pointer px-4 py-3 bg-surface flex items-center justify-between text-sm font-semibold text-text">
                        <span>Extracted PO Details</span>
                        <ChevronDown size={14} className="text-muted" />
                      </summary>
                      <div className="px-4 py-3 flex flex-col gap-2">
                        {Object.keys(poResult.fields).some(k => formatExtraValue(poResult.fields[k]) !== null) && (
                          <>
                            <div className="text-[10px] font-bold uppercase tracking-widest text-primary/80 mt-1 mb-1">Auto-filled Fields</div>
                            {Object.entries(poResult.fields).map(([key, value]) => {
                              const formatted = formatExtraValue(value)
                              if (formatted === null) return null
                              return (
                                <div key={key} className="flex gap-3 text-xs py-1.5 border-b border-border/50 last:border-b-0">
                                  <span className="w-44 flex-shrink-0 font-medium text-muted">{humanizeKey(key)}</span>
                                  <span className="text-text font-semibold">{formatted}</span>
                                </div>
                              )
                            })}
                          </>
                        )}
                        {Object.keys(poResult.extras).some(k => formatExtraValue(poResult.extras[k]) !== null) && (
                          <>
                            <div className="text-[10px] font-bold uppercase tracking-widest text-muted mt-3 mb-1 pt-3 border-t border-border/50">Extra Details</div>
                            {Object.entries(poResult.extras).map(([key, value]) => {
                              const formatted = formatExtraValue(value)
                              if (formatted === null) return null
                              return (
                                <div key={`extra-${key}`} className="flex gap-3 text-xs py-1.5 border-b border-border/50 last:border-b-0">
                                  <span className="w-44 flex-shrink-0 font-medium text-muted">{humanizeKey(key)}</span>
                                  <span className="text-text font-semibold">{formatted}</span>
                                </div>
                              )
                            })}
                          </>
                        )}
                      </div>
                    </details>
                  )}
              </>
            )}

            {/* ── Project Information ─────────────────── */}
            <Section title="Project Information" icon={BookOpen} />

            <Select
              id="client_id"
              label="Client"
              required
              value={form.client_id ? String(form.client_id) : ''}
              onChange={e => handleClientChange(e.target.value)}
              options={clientOptions}
              placeholder="Select client"
              error={errors.client_id}
            />
            <Input
              id="project_code"
              label="Project Code"
              required
              value={form.project_code ?? ''}
              onChange={e => set('project_code', e.target.value)}
              placeholder="e.g. PRJ-2024-001"
              error={errors.project_code}
            />

            <Input
              label="Customer Name"
              value={form.client_name ?? ''}
              readOnly
              onChange={() => { }}
              placeholder="Auto-filled from client"
              className="bg-surface cursor-default text-muted"
            />
            <Input
              label="Division Code"
              value={form.division_code ?? ''}
              readOnly
              onChange={() => { }}
              placeholder="Auto-filled from client"
              className="bg-surface cursor-default text-muted"
            />

            <Input
              label="Customer Contact"
              value={form.customer_contact ?? ''}
              readOnly
              onChange={() => { }}
              placeholder="Auto-filled from client"
              className="bg-surface cursor-default text-muted"
            />
            {isCgrnClient && (
              <div className="col-span-2 flex flex-wrap items-center justify-between gap-3 p-3.5 rounded-xl bg-surface border border-border">
                <div>
                  <p className="text-xs font-semibold text-text">Project Mode (CGRN)</p>
                  <p className="text-[11px] text-muted">
                    {isWeeklyMode
                      ? 'Monthly / Weekly Batch — starts Active immediately (no Project Planning or initial ZIP required).'
                      : 'Standard Book Project — includes PO import, ZIP mapping, and Project Planning schedule.'}
                  </p>
                </div>
                <div className="inline-flex rounded-lg border border-border bg-background p-0.5">
                  <button
                    type="button"
                    onClick={() => { setIsWeeklyMode(false); setErrors({}) }}
                    className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${!isWeeklyMode ? 'bg-primary text-white' : 'text-muted hover:text-text'}`}
                  >
                    Standard (With Schedule)
                  </button>
                  <button
                    type="button"
                    onClick={() => { setIsWeeklyMode(true); setDesignWfEnabled(false); setArtWfEnabled(false); setMsWfEnabled(true); setErrors({}) }}
                    className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${isWeeklyMode ? 'bg-primary text-white' : 'text-muted hover:text-text'}`}
                  >
                    Monthly / Weekly (No Schedule)
                  </button>
                </div>
              </div>
            )}
            <Input
              label="Category"
              value={form.category ?? ''}
              onChange={e => set('category', e.target.value)}
              placeholder="e.g. Book, Journal, Report"
            />
            <Select
              label="Project Type"
              value={form.project_type ?? ''}
              onChange={e => set('project_type', e.target.value || null)}
              options={PROJECT_TYPE_OPTIONS}
              placeholder="Select project type"
            />
            <Select
              label="Composition"
              value={form.composition ?? ''}
              onChange={e => set('composition', e.target.value || null)}
              options={[
                { value: 'Low', label: 'Low (Level 1)' },
                { value: 'Medium', label: 'Medium (Level 2)' },
                { value: 'High', label: 'High (Level 3)' },
              ]}
              placeholder="Select composition level"
            />
            <Select
              label="Copyediting Level"
              value={form.copyediting_level ?? ''}
              onChange={e => set('copyediting_level', e.target.value || null)}
              options={[
                { value: 'Level 1', label: 'Level 1' },
                { value: 'Level 2', label: 'Level 2' },
                { value: 'Level 3', label: 'Level 3' },
              ]}
              placeholder="Select copyediting level"
            />

            <Select
              label="Priority"
              value={form.priority ?? 'Normal'}
              onChange={e => set('priority', e.target.value)}
              options={[
                { value: 'Normal', label: 'Normal' },
                { value: 'Fast Track', label: 'Fast Track' },
              ]}
              placeholder="Select priority"
            />

            <Select
              id="project_manager"
              label="Project Manager"
              required={effectiveInputsLater}
              error={errors.project_manager}
              value={form.project_manager ?? ''}
              onChange={e => set('project_manager', e.target.value || null)}
              options={pmUsers.map(u => ({ value: u.user_name, label: u.first_name || u.last_name ? `${u.first_name || ''} ${u.last_name || ''}`.trim() : u.user_name }))}
              placeholder="Select project manager"
            />
            <Select
              label="Hybrid Project Manager"
              value={form.hybrid_project_manager ?? ''}
              onChange={e => set('hybrid_project_manager', e.target.value || null)}
              options={pmUsers.map(u => ({ value: u.user_name, label: u.first_name || u.last_name ? `${u.first_name || ''} ${u.last_name || ''}`.trim() : u.user_name }))}
              placeholder="Select hybrid project manager"
            />
            <Select
              label="Sales Person"
              value={form.sales_person ?? ''}
              onChange={e => set('sales_person', e.target.value || null)}
              options={salesUsers.map(u => ({ value: u.user_name, label: u.first_name || u.last_name ? `${u.first_name || ''} ${u.last_name || ''}`.trim() : u.user_name }))}
              placeholder="Select sales person"
            />

            {/* Project Title — full width */}
            <div className="col-span-2">
              <Input
                id="project_title"
                label="Project Title"
                required={!isWeeklyMode}
                value={form.project_title ?? ''}
                onChange={e => set('project_title', e.target.value)}
                placeholder={isWeeklyMode ? 'Optional — defaults to Project Code (e.g. CGRN_Nov_190615)' : 'Full project title'}
                error={errors.project_title}
              />
            </div>

            {!isWeeklyMode && (
              <>
                {/* Project Manager (Client) and Author row */}
            {showKlupa02ClientPmSelect ? (
              <Select
                label="Project Manager (Client)"
                value={currentClientPm}
                onChange={e => set('client_project_manager', e.target.value)}
                options={KLUPA02_CLIENT_PM_OPTIONS}
                placeholder="Select client's project manager"
              />
            ) : (
              <Input
                label="Project Manager (Client)"
                value={form.client_project_manager ?? ''}
                onChange={e => set('client_project_manager', e.target.value)}
                placeholder="Client's project manager"
              />
            )}
            <Input
              label="Author"
              value={authorName}
              onChange={e => setAuthorName(e.target.value)}
              placeholder="e.g. Sharon Jensen, DNP, MD, RN"
              hint={
                matchedNamingFormat && !matchedNamingFormat.rule?.manual
                  ? `Used in ${matchedNamingFormat.name} naming rule${liveChapterExample ? ` (e.g. ${liveChapterExample}.docx)` : ''}`
                  : 'Not a core project field — saved alongside the other extracted PO details'
              }
            />

            {/* Sample Chapter (for CE & Design) */}
            <div className="col-span-2">
              <Input
                label="Sample Chapter"
                value={form.sample_chapter ?? ''}
                onChange={e => set('sample_chapter', e.target.value)}
                placeholder="e.g. Chapter 18"
                hint="Sample chapter for CE and Design — auto-filled from PO when available"
              />
            </div>

            {/* ── Publication Details ─────────────────── */}
            <Section title="Publication Details" icon={Layers} />

            <Input label="Edition" value={form.edition ?? ''} onChange={e => set('edition', e.target.value)} placeholder="e.g. 3rd Edition" />
            <Input label="Color" value={form.color ?? ''} onChange={e => set('color', e.target.value)} placeholder="e.g. 4-color, B&W" />
            <Input label="Trim Size" value={form.trim_size ?? ''} onChange={e => set('trim_size', e.target.value)} placeholder="e.g. 8.5 x 11" />
            <Input
              id="xml_standard"
              label="XML Standard"
              value="BITS (Book)"
              readOnly
              disabled
            />
            <Input
              id="copyright_year"
              label="Copyright Year"
              required
              type="number"
              value={form.copyright_year != null ? String(form.copyright_year) : ''}
              onChange={e => set('copyright_year', e.target.value ? Number(e.target.value) : null)}
              placeholder={String(new Date().getFullYear())}
              error={errors.copyright_year}
            />
            <Input
              label="Manuscript Pages"
              type="number"
              value={form.manuscript_pages != null ? String(form.manuscript_pages) : ''}
              onChange={e => set('manuscript_pages', e.target.value ? Number(e.target.value) : null)}
              placeholder="0"
            />
            <Input
              label="Estimated Pages"
              type="number"
              value={form.estimated_pages != null ? String(form.estimated_pages) : ''}
              onChange={e => set('estimated_pages', e.target.value ? Number(e.target.value) : null)}
              placeholder="0"
            />
            <Input
              label="Actual Pages"
              type="number"
              value={form.actual_pages != null ? String(form.actual_pages) : ''}
              onChange={e => set('actual_pages', e.target.value ? Number(e.target.value) : 0)}
              placeholder="0"
            />
            <Input
              id="isbn_no"
              label="ISBN No"
              value={form.isbn_no ?? ''}
              onChange={e => set('isbn_no', e.target.value)}
              error={errors.isbn_no}
              hint={
                matchedNamingFormat
                  ? matchedNamingFormat.rule?.manual
                    ? `${matchedNamingFormat.name}: filenames are entered manually by MA`
                    : `${matchedNamingFormat.name} pattern: ${matchedNamingFormat.rule?.chapter || '—'}`
                  : undefined
              }
            />
            <Input
              id="eisbn_no"
              label="E-ISBN"
              value={form.eisbn_no ?? ''}
              onChange={e => set('eisbn_no', e.target.value)}
              placeholder="e.g. 978-3-16-148411-7"
            />
            <Select
              label="Billing Location"
              value={form.billing_location ?? ''}
              onChange={e => set('billing_location', e.target.value)}
              options={[
                { value: 'S4Carlisle Publishing Services-Chennai', label: 'S4Carlisle Publishing Services-Chennai' },
                { value: 'S4Carlisle Publishing Services-Singapore', label: 'S4Carlisle Publishing Services-Singapore' },
                { value: 'S4Carlisle Transmedia Services Inc', label: 'S4Carlisle Transmedia Services Inc' },
                { value: 'S4Carlisle Publishing Services Pte Ltd-Singapore 2', label: 'S4Carlisle Publishing Services Pte Ltd-Singapore 2' },
              ]}
              placeholder="Select billing location"
            />
            <Select
              label="Billing Type"
              value={form.billing_type ?? ''}
              onChange={e => set('billing_type', e.target.value || null)}
              options={[
                { value: 'partial', label: 'Partial' },
                { value: 'full', label: 'Full' },
              ]}
              placeholder="Select billing type"
            />
            <Select
              label="Alt Text"
              value={form.alt_text ?? ''}
              onChange={e => set('alt_text', e.target.value || null)}
              options={[
                { value: 'yes', label: 'Yes' },
                { value: 'no', label: 'No' },
                { value: 'other', label: 'Other' },
              ]}
              placeholder="Select alt text"
            />
            <Select
              label="Accessibility"
              value={form.accessibility ?? ''}
              onChange={e => set('accessibility', e.target.value || null)}
              options={[
                { value: 'yes', label: 'Yes' },
                { value: 'no', label: 'No' },
              ]}
              placeholder="Select accessibility"
            />
            <Input
              label="Due Date"
              type="date"
              required
              error={errors.due_date}
              value={form.due_date ?? ''}
              onChange={e => set('due_date', e.target.value || null)}
            />
              </>
            )}

            {/* ── Inputs: upload now or the PM adds them later ─────────── */}
            {!isWeeklyMode && (
              <>
                <Section title="Inputs" icon={Upload} />
                <div className="col-span-2 grid grid-cols-1 sm:grid-cols-2 gap-3" data-testid="inputs-choice">
                  {([
                    { later: false, title: 'Upload now (ZIP)', desc: 'Upload the inputs and choose the workflows now.' },
                    { later: true, title: 'PM adds later', desc: 'No inputs or workflows now. The PM sends the manuscript to the MA team (files or a path) and plans after MA.' },
                  ] as const).map(opt => {
                    const active = effectiveInputsLater === opt.later
                    const locked = isEstimation && !opt.later
                    return (
                      <label
                        key={opt.title}
                        className={`p-3 rounded-xl border text-xs flex items-start gap-2.5 ${locked ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'} ${active ? 'bg-accent/10 border-primary/30' : 'bg-surface border-border'}`}
                      >
                        <input
                          type="radio"
                          name="inputs_choice"
                          checked={active}
                          disabled={locked}
                          onChange={() => setInputsLaterChoice(opt.later)}
                          className="mt-0.5"
                        />
                        <span className="space-y-0.5">
                          <span className="block text-sm font-semibold text-text">{opt.title}</span>
                          <span className="block text-muted">{opt.desc}</span>
                        </span>
                      </label>
                    )
                  })}
                  {isEstimation && (
                    <p className="sm:col-span-2 text-xs text-muted">The Estimation Team creates projects for the PM; the PM adds the inputs.</p>
                  )}
                </div>
              </>
            )}

            {/* ── Manuscript Analysis first ─────────── */}
            {!isWeeklyMode && !effectiveInputsLater && (
              <>
                <Section title="Manuscript Analysis first" icon={Sparkles} />
                <div className="col-span-2">
                  {maStage ? (
                    <div className={`p-4 rounded-xl border transition-all ${maFirst ? 'bg-accent/10 border-primary/30' : 'bg-surface border-border'}`}>
                      <label className="flex items-start gap-2.5 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={maFirst}
                          onChange={e => {
                            setMaFirst(e.target.checked)
                            setErrors(prev => {
                              const next = { ...prev }
                              delete next.workflow_name
                              return next
                            })
                          }}
                          className="mt-0.5 rounded border-border bg-surface text-primary focus:ring-primary/20"
                        />
                        <div className="space-y-1">
                          <div className="text-sm font-semibold text-text">
                            Send uploaded inputs to Manuscript Analysis first
                          </div>
                          <p className="text-xs text-muted">
                            Files land in <strong>Project Input</strong> (Project launch) instead of File Mapping. Once the <strong>Manuscript Analysis team</strong> analyses, renames and creates chapters, you will choose workflows and plan the schedule.
                          </p>
                        </div>
                      </label>

                      {maFirst && (
                        <div className="mt-3 pt-3 border-t border-border/60 grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
                          <div className="text-xs text-muted bg-card/70 border border-border rounded-lg px-3 py-2" data-testid="ma-due-fixed">
                            <span className="flex items-center gap-1"><Calendar size={12} /> Manuscript Analysis due:</span>{' '}
                            <span className="font-semibold text-text">2 working days</span>
                            <span className="ml-1 text-[11px]">(fixed — set when the project is created)</span>
                          </div>
                          <div className={`text-xs rounded-lg px-3 py-2 border ${maHasOwner ? 'text-muted bg-card/70 border-border' : 'text-amber-800 bg-amber-50 border-amber-200'}`}>
                            <span>Manuscript Analysis task owner (assigned automatically):</span>{' '}
                            <span className="font-semibold text-text">{maOwnerDisplay}</span>
                            {!maHasOwner && (
                              <span className="block mt-0.5" data-testid="ma-owner-missing">
                                No owner is set on the Manuscript Analysis stage{selectedDivisionCode ? ' for this client' : ''} — set one in Stage Management so the task is assigned.
                              </span>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  ) : (
                    <p className="text-xs text-muted bg-surface border border-border rounded-lg px-3 py-2">
                      No active <strong>Manuscript Analysis</strong> stage in Stage Management — project will use direct workflow &amp; File Mapping.
                    </p>
                  )}
                </div>
              </>
            )}

            {/* ── Workflow Track Configurator ─────────── */}
            {!effectiveMaFirst && !effectiveInputsLater && (
              <>
                <Section title={isWeeklyMode ? 'Workflow Selection' : 'Workflow Track Configurator'} icon={Layers} />

                <div className="col-span-2">
                  <WorkflowTrackConfigurator
                    selectedDivisionCode={selectedDivisionCode}
                    workflowNames={workflowNames}
                    isWeeklyMode={isWeeklyMode}
                    designWfEnabled={designWfEnabled}
                    onDesignEnabledChange={setDesignWfEnabled}
                    designWfName={designWfName}
                    onDesignWfNameChange={setDesignWfName}
                    msWfEnabled={msWfEnabled}
                    onMsEnabledChange={setMsWfEnabled}
                    msWfName={msWfName}
                    onMsWfNameChange={setMsWfName}
                    artWfEnabled={artWfEnabled}
                    onArtEnabledChange={setArtWfEnabled}
                    artWfName={artWfName}
                    onArtWfNameChange={setArtWfName}
                    errorMessage={errors.workflow_name}
                  />
                </div>
              </>
            )}

            {!isWeeklyMode && !effectiveInputsLater && (
              <>
                {/* ── ZIP Upload ──────────────────────────── */}
                <Section title="ZIP File Upload" icon={Upload} required />

                <div id="zip_file" className="col-span-2 flex flex-col gap-1 outline-none" tabIndex={-1}>
                  <ZipUpload onFileReady={setZipFile} />
                  {errors.zip_file && <p className="text-xs text-danger mt-1">{errors.zip_file}</p>}
                </div>
              </>
            )}
          </div>

          {/* Form Actions */}
          <div className="flex justify-end gap-3 pt-4 border-t border-border">
            <Button variant="outline" onClick={handleCancel} disabled={saving}>Cancel</Button>
            <Button onClick={handleSubmit} disabled={saving}>
              {saving ? <><Spinner size="sm" /> Saving…</> : effectiveInputsLater ? 'Create project & send to PM' : 'Save Project'}
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
