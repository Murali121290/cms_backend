import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  ChevronLeft, Copy, Download, FileSpreadsheet, Pencil, Plus, Search, Trash2, Upload, X,
} from 'lucide-react'
import {
  fileNamingApi,
  type FileNamingFormat,
  type FileNamingImportDiff,
  type FileNamingRule,
} from '@/api/fileNaming'
import { getApiErrorMessage } from '@/api/client'
import { Button } from '@/components/ui/Button'
import { Spinner } from '@/components/ui/Spinner'
import { toast } from '@/store/useToastStore'

const TOKEN_HELP: Array<[string, string]> = [
  ['{isbn}', '{isbn} → full 13-digit ISBN'],
  ['{isbn:last5}', '{isbn:last5} → last 5 digits of the ISBN'],
  ['{author_last}', '{author_last} → author surname'],
  ['{author_last:first3}', '{author_last:first3} → first 3 chars of author surname'],
  ['{author_last:nospace}', '{author_last:nospace} → author surname without spaces'],
  ['{nn}', '{nn} → 2-digit chapter number (01)'],
  ['{nn:3}', '{nn:3} → 3-digit chapter number (001)'],
  ['{letter}', '{letter} → appendix letter (A)'],
  ['{job_no}', '{job_no} → 6-digit job number'],
  ['{job_id}', '{job_id} → full job ID'],
  ['{job_id:prefix}', '{job_id:prefix} → job ID prefix (without trailing e)'],
  ['{client_id}', '{client_id} → client ID (e.g. P6347)'],
  ['{article_author}', '{article_author} → article first author (typed per file)'],
  ['{article_type}', '{article_type} → article type code (typed per file)'],
  ['{doi:last8}', '{doi:last8} → last 8 characters of DOI'],
  ['{fig}', '{fig} → figure number (1.1)'],
  ['{base}', "{base} → manuscript chapter's new name (for Art)"],
]

const VALID_TOKENS = new Set(TOKEN_HELP.map(([tok]) => tok.slice(1, -1)))

const DEFAULT_SAMPLE: Record<string, string> = {
  isbn: '9781284338119',
  author: 'Hashemi',
  job_no: '124590',
  job_id: 'dclp7e',
  client_id: 'P6347',
  article_author: 'Began',
  article_type: 'DPC',
  doi: '10.1000/PICD9625',
}

function emptyRule(): FileNamingRule {
  return {
    job_folder: '{author_last}_{job_no}',
    chapter: '{isbn}_CH{nn}',
    part: '',
    parts: {
      FM: '{isbn}_FM',
      BM: '{isbn}_BM',
      Index: '{isbn}_Index',
      Reference: '{isbn}_Reference',
      Appendix: '{isbn}_App{letter}',
      TOC: '{isbn}_TOC',
    },
    art: '{base}_F{fig}',
    manual: false,
    case: 'keep',
  }
}

function clientKey(code: string): string {
  return code.replace(/\s+/g, '').toLowerCase()
}

function validateRuleLocal(
  name: string,
  rule: FileNamingRule,
  clientCodes: string[],
  isGeneral: boolean,
  allFormats: FileNamingFormat[],
  editingId: number | null,
): string[] {
  const errs: string[] = []
  if (!name.trim()) errs.push('Format name is required.')
  if (!rule.manual) {
    if (!rule.chapter.trim() || (!rule.chapter.includes('{nn}') && !rule.chapter.includes('{nn:3}'))) {
      errs.push('Chapter template must contain {nn} unless manual mode is enabled.')
    }
  }
  const fields: Array<[string, string]> = [
    ['Job folder', rule.job_folder || ''],
    ['Chapter', rule.chapter || ''],
    ['Part', rule.part || ''],
    ['Art', rule.art || ''],
    ...Object.entries(rule.parts || {}).map(([k, v]): [string, string] => [`Part ${k}`, v || '']),
  ]
  for (const [label, tpl] of fields) {
    const matches = tpl.match(/\{[^{}]+\}/g) || []
    const unknown = matches.filter(m => !VALID_TOKENS.has(m.slice(1, -1).trim()))
    if (unknown.length > 0) {
      errs.push(`Unknown token in ${label}: ${unknown.join(', ')}`)
    }
  }
  if (!isGeneral) {
    for (const code of clientCodes) {
      const k = clientKey(code)
      const conflict = allFormats.find(
        f => f.id !== editingId && !f.is_general && f.client_codes.some(c => clientKey(c) === k),
      )
      if (conflict) {
        errs.push(`Client ${code} already belongs to ${conflict.name}.`)
      }
    }
  }
  return errs
}

function quickExample(fmt: FileNamingFormat): string {
  if (fmt.rule.manual) return '(manual — typed by MA)'
  let s = fmt.rule.chapter || ''
  s = s
    .replace(/\{isbn:last5\}/g, '38119')
    .replace(/\{isbn\}/g, '9781284338119')
    .replace(/\{author_last:first3\}/g, 'Has')
    .replace(/\{author_last:nospace\}/g, 'Hashemi')
    .replace(/\{author_last\}/g, 'Hashemi')
    .replace(/\{nn:3\}/g, '001')
    .replace(/\{nn\}/g, '01')
    .replace(/\{job_no\}/g, '124590')
    .replace(/\{job_id:prefix\}/g, 'dclp7')
    .replace(/\{job_id\}/g, 'dclp7e')
    .replace(/\{client_id\}/g, 'P6347')
    .replace(/\{article_author\}/g, 'Began')
    .replace(/\{article_type\}/g, 'DPC')
    .replace(/\{doi:last8\}/g, 'PICD9625')
  if (fmt.rule.case === 'upper') s = s.toUpperCase()
  if (fmt.rule.case === 'lower') s = s.toLowerCase()
  return s ? `${s}.docx` : '—'
}

type FilterMode = 'all' | 'linked' | 'unlinked' | 'journals'

export function FileNamingFormats() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const [formats, setFormats] = useState<FileNamingFormat[]>([])
  const [unlinkedClients, setUnlinkedClients] = useState<Array<{ id: number; code: string; company: string }>>([])
  const [allClients, setAllClients] = useState<Array<{ id: number; code: string; company: string }>>([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<FilterMode>('all')

  // Editor drawer state
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [isGeneralEdit, setIsGeneralEdit] = useState(false)
  const [name, setName] = useState('')
  const [kind, setKind] = useState<'book' | 'journal'>('book')
  const [clientCodes, setClientCodes] = useState<string[]>([])
  const [rule, setRule] = useState<FileNamingRule>(emptyRule())
  const [notes, setNotes] = useState('')
  const [sample, setSample] = useState<Record<string, string>>(DEFAULT_SAMPLE)
  const [previewExamples, setPreviewExamples] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [serverError, setServerError] = useState<string | null>(null)

  const lastFocusedInputRef = useRef<HTMLInputElement | null>(null)
  const lastFocusedFieldRef = useRef<{ kind: 'job_folder' | 'chapter' | 'part' | 'art' | 'special'; key?: string }>({
    kind: 'chapter',
  })
  const clientsSectionRef = useRef<HTMLDivElement | null>(null)

  // Import Excel dry-run state
  const importInputRef = useRef<HTMLInputElement | null>(null)
  const [importFile, setImportFile] = useState<File | null>(null)
  const [importDiff, setImportDiff] = useState<FileNamingImportDiff | null>(null)
  const [importing, setImporting] = useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const data = await fileNamingApi.list()
      setFormats(data.formats)
      setUnlinkedClients(data.unlinked_clients)
      setAllClients(data.all_clients)
      return data.formats
    } catch {
      toast.error('Failed to load file naming formats')
      return []
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load().then(list => {
      const editParam = searchParams.get('edit')
      if (editParam && list.length > 0) {
        const hit = list.find(f => String(f.id) === editParam)
        if (hit) openEdit(hit)
      }
    })
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Live preview from backend preview API
  useEffect(() => {
    if (!drawerOpen) return
    const timer = setTimeout(() => {
      void fileNamingApi.preview(rule, sample).then(res => {
        setPreviewExamples(res.examples)
      }).catch(() => {})
    }, 150)
    return () => clearTimeout(timer)
  }, [drawerOpen, rule, sample])

  const openNew = (prefillClientCode?: string) => {
    setEditingId(null)
    setIsGeneralEdit(false)
    setName('')
    setKind('book')
    setClientCodes(prefillClientCode ? [prefillClientCode] : [])
    setRule(emptyRule())
    setNotes('')
    setServerError(null)
    setDrawerOpen(true)
  }

  const openEdit = (fmt: FileNamingFormat, focusClients = false) => {
    setEditingId(fmt.id)
    setIsGeneralEdit(fmt.is_general)
    setName(fmt.name)
    setKind(fmt.kind)
    setClientCodes([...fmt.client_codes])
    setRule({
      job_folder: fmt.rule?.job_folder ?? '{author_last}_{job_no}',
      chapter: fmt.rule?.chapter ?? '',
      part: fmt.rule?.part ?? '',
      parts: { ...(fmt.rule?.parts || {}) },
      art: fmt.rule?.art ?? '{base}_F{fig}',
      manual: Boolean(fmt.rule?.manual),
      case: fmt.rule?.case ?? 'keep',
    })
    setNotes(fmt.notes || '')
    setServerError(null)
    setDrawerOpen(true)
    if (focusClients) {
      setTimeout(() => clientsSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 80)
    }
  }

  const closeDrawer = () => {
    setDrawerOpen(false)
    if (searchParams.has('edit')) {
      const next = new URLSearchParams(searchParams)
      next.delete('edit')
      setSearchParams(next, { replace: true })
    }
  }

  const localErrors = useMemo(
    () => validateRuleLocal(name, rule, clientCodes, isGeneralEdit, formats, editingId),
    [name, rule, clientCodes, isGeneralEdit, formats, editingId],
  )

  const handleSave = async () => {
    if (localErrors.length > 0) return
    setSaving(true)
    setServerError(null)
    try {
      const payload = {
        name: name.trim(),
        client_codes: isGeneralEdit ? [] : clientCodes,
        kind,
        rule,
        notes,
        source: 'manual',
      }
      if (editingId != null) {
        await fileNamingApi.update(editingId, payload)
        toast.success(`Updated ${name}`)
      } else {
        await fileNamingApi.create(payload)
        toast.success(`Created ${name}`)
      }
      closeDrawer()
      await load()
    } catch (err) {
      const msg = getApiErrorMessage(err, 'Failed to save format')
      setServerError(msg)
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async (fmt: FileNamingFormat) => {
    if (fmt.is_general) return
    if (!window.confirm(`Delete format "${fmt.name}"? Its clients will fall back to General.`)) return
    try {
      await fileNamingApi.remove(fmt.id)
      toast.success(`Deleted ${fmt.name} — clients now fall back to General`)
      await load()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to delete format'))
    }
  }

  const handleDuplicate = async (fmt: FileNamingFormat) => {
    try {
      const copy = await fileNamingApi.duplicate(fmt.id)
      toast.success(`Duplicated as ${copy.name}`)
      await load()
      openEdit(copy)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to duplicate format'))
    }
  }

  const handleExport = async () => {
    try {
      const blob = await fileNamingApi.exportExcel()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'Client-wise Details.xlsx'
      a.click()
      URL.revokeObjectURL(url)
      toast.success('Exported Client-wise Details.xlsx')
    } catch {
      toast.error('Failed to export Excel')
    }
  }

  const handleImportSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setImporting(true)
    try {
      const diff = await fileNamingApi.importExcel(file, false)
      setImportFile(file)
      setImportDiff(diff)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not parse Excel file'))
    } finally {
      setImporting(false)
    }
  }

  const handleApplyImport = async () => {
    if (!importFile) return
    setImporting(true)
    try {
      await fileNamingApi.importExcel(importFile, true)
      toast.success('Imported file naming formats from Excel')
      setImportDiff(null)
      setImportFile(null)
      await load()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to apply Excel import'))
    } finally {
      setImporting(false)
    }
  }

  const insertToken = (tok: string) => {
    const inp = lastFocusedInputRef.current
    const target = lastFocusedFieldRef.current
    if (target.kind === 'chapter' && rule.manual) return
    const curVal =
      target.kind === 'job_folder'
        ? rule.job_folder
        : target.kind === 'chapter'
          ? rule.chapter
          : target.kind === 'part'
            ? rule.part
            : target.kind === 'art'
              ? rule.art
              : (target.key ? rule.parts[target.key] ?? '' : '')

    const start = inp?.selectionStart ?? curVal.length
    const end = inp?.selectionEnd ?? start
    const nextVal = curVal.slice(0, start) + tok + curVal.slice(end)

    if (target.kind === 'job_folder') setRule(r => ({ ...r, job_folder: nextVal }))
    else if (target.kind === 'chapter') setRule(r => ({ ...r, chapter: nextVal }))
    else if (target.kind === 'part') setRule(r => ({ ...r, part: nextVal }))
    else if (target.kind === 'art') setRule(r => ({ ...r, art: nextVal }))
    else if (target.kind === 'special' && target.key) {
      const k = target.key
      setRule(r => ({ ...r, parts: { ...r.parts, [k]: nextVal } }))
    }
  }

  const filteredFormats = useMemo(() => {
    const q = search.trim().toLowerCase()
    return formats
      .filter(f => {
        if (filter === 'linked' && !f.is_general && f.client_codes.length === 0) return false
        if (filter === 'unlinked' && (f.is_general || f.client_codes.length > 0)) return false
        if (filter === 'journals' && f.kind !== 'journal') return false
        if (!q) return true
        return (
          f.name.toLowerCase().includes(q) ||
          f.client_codes.some(c => c.toLowerCase().includes(q)) ||
          f.clients.some(c => c.company.toLowerCase().includes(q)) ||
          (f.notes || '').toLowerCase().includes(q)
        )
      })
      .sort((a, b) => (a.is_general === b.is_general ? a.name.localeCompare(b.name) : a.is_general ? -1 : 1))
  }, [formats, filter, search])

  const clientOwnerMap = useMemo(() => {
    const map = new Map<string, string>()
    for (const f of formats) {
      if (f.is_general) continue
      for (const c of f.client_codes) {
        map.set(clientKey(c), f.name)
      }
    }
    return map
  }, [formats])

  return (
    <div className="max-w-7xl space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <button
            type="button"
            onClick={() => navigate('/settings')}
            aria-label="Back to settings"
            className="mt-1 p-1.5 rounded-lg border border-border text-muted hover:text-text"
          >
            <ChevronLeft size={16} />
          </button>
          <div>
            <h2 className="text-xl font-bold text-text">File Naming Formats</h2>
            <p className="text-sm text-muted mt-0.5">
              Client-wise file and job-folder naming rules used by Manuscript Analysis.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <input
            ref={importInputRef}
            type="file"
            accept=".xlsx"
            className="hidden"
            onChange={handleImportSelect}
          />
          <Button
            variant="outline"
            size="sm"
            onClick={() => importInputRef.current?.click()}
            disabled={importing}
          >
            <Upload size={14} /> Import Excel
          </Button>
          <Button variant="outline" size="sm" onClick={handleExport}>
            <Download size={14} /> Export Excel
          </Button>
          <Button size="sm" onClick={() => openNew()}>
            <Plus size={14} /> New client format
          </Button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3 bg-card p-3 rounded-xl border border-border">
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <input
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Search format or client code..."
            className="w-full pl-8 pr-3 py-1.5 text-sm rounded-lg border border-border bg-surface text-text focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-1.5 flex-wrap">
          {([
            ['all', 'All'],
            ['linked', 'Linked'],
            ['unlinked', 'Not linked'],
            ['journals', 'Journals'],
          ] as Array<[FilterMode, string]>).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setFilter(key)}
              className={`px-3 py-1 rounded-full text-xs font-medium border transition-colors ${
                filter === key
                  ? 'bg-primary text-white border-primary'
                  : 'bg-surface text-muted border-border hover:text-text'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Formats Table */}
      <div className="bg-card rounded-xl border border-border overflow-x-auto shadow-sm">
        {loading ? (
          <div className="p-10 flex justify-center"><Spinner /></div>
        ) : (
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="bg-surface text-left text-[11px] uppercase tracking-wider text-muted border-b border-border">
                <th className="py-2.5 px-3">Format</th>
                <th className="py-2.5 px-3">Clients</th>
                <th className="py-2.5 px-3">Type</th>
                <th className="py-2.5 px-3">Chapter pattern</th>
                <th className="py-2.5 px-3">Special parts</th>
                <th className="py-2.5 px-3">Example</th>
                <th className="py-2.5 px-3">Source</th>
                <th className="py-2.5 px-3">Updated</th>
                <th className="py-2.5 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredFormats.map(fmt => {
                const partKeys = Object.keys(fmt.rule?.parts || {})
                return (
                  <tr
                    key={fmt.id}
                    className={`border-b border-border/60 hover:bg-surface/60 ${fmt.is_general ? 'bg-primary/5' : ''}`}
                  >
                    <td className="py-2.5 px-3 font-semibold text-text">
                      <div>{fmt.name}</div>
                      {fmt.is_general && (
                        <span className="inline-block mt-0.5 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-primary/15 text-primary">
                          Fallback for clients without a format
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 px-3">
                      {fmt.is_general ? (
                        <span className="text-xs text-muted">All unlinked clients</span>
                      ) : fmt.client_codes.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {fmt.client_codes.map(code => (
                            <span key={code} className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-surface border border-border">
                              {code}
                            </span>
                          ))}
                        </div>
                      ) : (
                        <span className="inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200">
                          ⚠ Not linked
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 px-3">
                      <span className="text-[11px] px-2 py-0.5 rounded-full bg-surface border border-border capitalize">
                        {fmt.kind}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-xs text-text">
                      {fmt.rule?.manual ? <span className="italic text-muted">manual</span> : fmt.rule?.chapter || '—'}
                    </td>
                    <td className="py-2.5 px-3 text-xs text-muted">
                      {partKeys.length > 0 ? partKeys.slice(0, 4).join(', ') + (partKeys.length > 4 ? ` +${partKeys.length - 4}` : '') : '—'}
                    </td>
                    <td className="py-2.5 px-3 font-mono text-xs text-text">
                      {quickExample(fmt)}
                    </td>
                    <td className="py-2.5 px-3 text-xs text-muted">{fmt.source}</td>
                    <td className="py-2.5 px-3 text-xs text-muted">
                      {fmt.updated_by || '—'}
                    </td>
                    <td className="py-2.5 px-3 text-right whitespace-nowrap">
                      {!fmt.is_general && fmt.client_codes.length === 0 && (
                        <button
                          type="button"
                          onClick={() => openEdit(fmt, true)}
                          className="mr-1.5 px-2 py-0.5 text-xs rounded border border-primary/40 text-primary hover:bg-primary/10"
                        >
                          Link
                        </button>
                      )}
                      <button
                        type="button"
                        title="Edit"
                        onClick={() => openEdit(fmt)}
                        className="p-1 text-muted hover:text-text"
                      >
                        <Pencil size={14} />
                      </button>
                      <button
                        type="button"
                        title="Duplicate"
                        onClick={() => void handleDuplicate(fmt)}
                        className="p-1 text-muted hover:text-text"
                      >
                        <Copy size={14} />
                      </button>
                      {!fmt.is_general && (
                        <button
                          type="button"
                          title="Delete"
                          onClick={() => void handleDelete(fmt)}
                          className="p-1 text-muted hover:text-danger"
                        >
                          <Trash2 size={14} />
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Unlinked Clients Summary */}
      {unlinkedClients.length > 0 && (
        <div className="bg-card rounded-xl border border-border p-4 space-y-2">
          <p className="text-xs font-semibold text-text">
            {unlinkedClients.length} client{unlinkedClients.length === 1 ? '' : 's'} use General · Add format
          </p>
          <div className="flex flex-wrap gap-2">
            {unlinkedClients.map(c => (
              <div
                key={c.code}
                className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-surface border border-border text-xs"
              >
                <span className="font-semibold">{c.code}</span>
                <span className="text-muted">{c.company}</span>
                <button
                  type="button"
                  onClick={() => openNew(c.code)}
                  className="text-primary font-semibold hover:underline"
                >
                  ＋ Add
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Editor Drawer */}
      {drawerOpen && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/45">
          <div className="w-full max-w-2xl bg-card h-full overflow-y-auto p-6 shadow-2xl border-l border-border space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-border">
              <h3 className="text-lg font-bold text-text">
                {editingId != null ? `Edit · ${name}` : 'New client format'}
              </h3>
              <button type="button" onClick={closeDrawer} className="p-1 text-muted hover:text-text">
                <X size={18} />
              </button>
            </div>

            {(localErrors.length > 0 || serverError) && (
              <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs space-y-1">
                {localErrors.map((e, i) => <div key={i}>{e}</div>)}
                {serverError && <div className="font-semibold text-red-700">{serverError}</div>}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-text mb-1">Format Name</label>
                <input
                  aria-label="Format Name"
                  value={name}
                  disabled={isGeneralEdit}
                  onChange={e => setName(e.target.value)}
                  placeholder="e.g. LWW"
                  className="w-full px-3 py-1.5 text-sm rounded-lg border border-border bg-surface text-text"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-text mb-1">Type</label>
                <select
                  aria-label="Format Type"
                  value={kind}
                  disabled={isGeneralEdit}
                  onChange={e => setKind(e.target.value as 'book' | 'journal')}
                  className="w-full px-3 py-1.5 text-sm rounded-lg border border-border bg-surface text-text"
                >
                  <option value="book">Book</option>
                  <option value="journal">Journal</option>
                </select>
              </div>
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-text mb-1">Start from</label>
                <select
                  aria-label="Start from"
                  defaultValue=""
                  onChange={e => {
                    const val = e.target.value
                    if (!val) return
                    if (val === 'blank') {
                      setRule(emptyRule())
                    } else {
                      const src = formats.find(f => String(f.id) === val)
                      if (src) setRule({ ...src.rule, parts: { ...(src.rule.parts || {}) } })
                    }
                  }}
                  className="w-full px-3 py-1.5 text-sm rounded-lg border border-border bg-surface text-text"
                >
                  <option value="">— keep current —</option>
                  <option value="blank">Blank</option>
                  {formats.map(f => (
                    <option key={f.id} value={String(f.id)}>{f.name}</option>
                  ))}
                </select>
              </div>
            </div>

            {!isGeneralEdit && (
              <div ref={clientsSectionRef} className="space-y-1.5">
                <label className="block text-xs font-semibold text-text">Client(s) from Customer Management</label>
                <div className="max-h-36 overflow-y-auto border border-border rounded-lg p-2 bg-surface grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                  {allClients.map(c => {
                    const checked = clientCodes.some(code => clientKey(code) === clientKey(c.code))
                    const owner = clientOwnerMap.get(clientKey(c.code))
                    const otherOwner = owner && formats.find(f => f.name === owner)?.id !== editingId ? owner : null
                    return (
                      <label key={c.code} className="flex items-start gap-2 text-xs cursor-pointer">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={e => {
                            if (e.target.checked) {
                              setClientCodes(prev => [...prev, c.code])
                            } else {
                              setClientCodes(prev => prev.filter(x => clientKey(x) !== clientKey(c.code)))
                            }
                          }}
                        />
                        <span>
                          <span className="font-semibold">{c.code}</span> {c.company}
                          {otherOwner && <span className="text-amber-700 font-medium"> (in {otherOwner})</span>}
                        </span>
                      </label>
                    )
                  })}
                  {allClients.length === 0 && (
                    <span className="text-xs text-muted">No active clients in Customer Management.</span>
                  )}
                </div>
              </div>
            )}

            <label className="flex items-center gap-2 text-xs font-semibold text-text cursor-pointer">
              <input
                type="checkbox"
                checked={rule.manual}
                onChange={e => setRule(r => ({ ...r, manual: e.target.checked }))}
              />
              Names given by client (manual)
            </label>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-text mb-1">Job folder</label>
                <input
                  aria-label="Job folder"
                  value={rule.job_folder}
                  onFocus={e => {
                    lastFocusedInputRef.current = e.currentTarget
                    lastFocusedFieldRef.current = { kind: 'job_folder' }
                  }}
                  onChange={e => setRule(r => ({ ...r, job_folder: e.target.value }))}
                  className="w-full px-3 py-1.5 text-sm font-mono rounded-lg border border-border bg-surface text-text"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-text mb-1">Case</label>
                <select
                  aria-label="Case"
                  value={rule.case}
                  onChange={e => setRule(r => ({ ...r, case: e.target.value as 'keep' | 'upper' | 'lower' }))}
                  className="w-full px-3 py-1.5 text-sm rounded-lg border border-border bg-surface text-text"
                >
                  <option value="keep">Keep</option>
                  <option value="upper">UPPER</option>
                  <option value="lower">lower</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-text mb-1">Chapter</label>
                <input
                  aria-label="Chapter"
                  value={rule.chapter}
                  disabled={rule.manual}
                  onFocus={e => {
                    lastFocusedInputRef.current = e.currentTarget
                    lastFocusedFieldRef.current = { kind: 'chapter' }
                  }}
                  onChange={e => setRule(r => ({ ...r, chapter: e.target.value }))}
                  className="w-full px-3 py-1.5 text-sm font-mono rounded-lg border border-border bg-surface text-text disabled:opacity-50"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-text mb-1">Part</label>
                <input
                  aria-label="Part"
                  value={rule.part}
                  disabled={rule.manual}
                  onFocus={e => {
                    lastFocusedInputRef.current = e.currentTarget
                    lastFocusedFieldRef.current = { kind: 'part' }
                  }}
                  onChange={e => setRule(r => ({ ...r, part: e.target.value }))}
                  className="w-full px-3 py-1.5 text-sm font-mono rounded-lg border border-border bg-surface text-text disabled:opacity-50"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-text mb-1">Art</label>
                <input
                  aria-label="Art"
                  value={rule.art}
                  disabled={rule.manual}
                  onFocus={e => {
                    lastFocusedInputRef.current = e.currentTarget
                    lastFocusedFieldRef.current = { kind: 'art' }
                  }}
                  onChange={e => setRule(r => ({ ...r, art: e.target.value }))}
                  className="w-full px-3 py-1.5 text-sm font-mono rounded-lg border border-border bg-surface text-text disabled:opacity-50"
                />
              </div>
            </div>

            {/* Special Parts */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-text">Special parts</label>
                <button
                  type="button"
                  onClick={() =>
                    setRule(r => ({
                      ...r,
                      parts: { ...r.parts, [`Part_${Object.keys(r.parts).length + 1}`]: '' },
                    }))
                  }
                  className="text-xs text-primary font-semibold hover:underline"
                >
                  ＋ add
                </button>
              </div>
              {Object.entries(rule.parts || {}).map(([partKey, partVal]) => (
                <div key={partKey} className="flex items-center gap-2">
                  <input
                    value={partKey}
                    onChange={e => {
                      const nextKey = e.target.value
                      setRule(r => {
                        const entries = Object.entries(r.parts)
                        const rebuilt: Record<string, string> = {}
                        for (const [k, v] of entries) {
                          rebuilt[k === partKey ? nextKey : k] = v
                        }
                        return { ...r, parts: rebuilt }
                      })
                    }}
                    className="w-36 px-2.5 py-1 text-xs rounded-lg border border-border bg-surface text-text"
                  />
                  <input
                    value={partVal}
                    onFocus={e => {
                      lastFocusedInputRef.current = e.currentTarget
                      lastFocusedFieldRef.current = { kind: 'special', key: partKey }
                    }}
                    onChange={e =>
                      setRule(r => ({ ...r, parts: { ...r.parts, [partKey]: e.target.value } }))
                    }
                    className="flex-1 px-2.5 py-1 text-xs font-mono rounded-lg border border-border bg-surface text-text"
                  />
                  <button
                    type="button"
                    aria-label={`Remove ${partKey}`}
                    onClick={() =>
                      setRule(r => {
                        const next = { ...r.parts }
                        delete next[partKey]
                        return { ...r, parts: next }
                      })
                    }
                    className="p-1 text-muted hover:text-danger"
                  >
                    ✕
                  </button>
                </div>
              ))}
            </div>

            {/* Token Chips */}
            <div className="space-y-1.5">
              <label className="block text-xs font-semibold text-text">Tokens (click to insert at cursor)</label>
              <div className="flex flex-wrap gap-1.5">
                {TOKEN_HELP.map(([tok, tip]) => (
                  <button
                    key={tok}
                    type="button"
                    title={tip}
                    onClick={() => insertToken(tok)}
                    className="px-2 py-0.5 rounded border border-dashed border-border bg-surface font-mono text-[11px] hover:border-primary hover:text-primary"
                  >
                    {tok}
                  </button>
                ))}
              </div>
            </div>

            {/* Live Preview */}
            <div className="rounded-xl border border-border bg-surface p-3 space-y-2">
              <p className="text-xs font-semibold text-text">Live Preview</p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                {([
                  ['isbn', 'ISBN'],
                  ['author', 'Author'],
                  ['job_no', 'Job no'],
                  ['job_id', 'Job ID'],
                  ['client_id', 'Client ID'],
                  ['article_author', 'Article author'],
                  ['article_type', 'Article type'],
                  ['doi', 'DOI'],
                ] as Array<[string, string]>).map(([k, lbl]) => (
                  <div key={k}>
                    <label className="block text-[10px] text-muted">{lbl}</label>
                    <input
                      value={sample[k] || ''}
                      onChange={e => setSample(s => ({ ...s, [k]: e.target.value }))}
                      className="w-full px-2 py-1 text-xs rounded border border-border bg-card text-text"
                    />
                  </div>
                ))}
              </div>
              <div className="divide-y divide-border/50 text-xs">
                {Object.entries(previewExamples).map(([k, val]) => (
                  <div key={k} className="py-1 flex justify-between gap-3">
                    <span className="font-medium text-muted">{k}</span>
                    <span className="font-mono text-text">{val || '(manual / empty)'}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Notes */}
            <div>
              <label className="block text-xs font-semibold text-text mb-1">Notes</label>
              <textarea
                rows={2}
                value={notes}
                onChange={e => setNotes(e.target.value)}
                placeholder="Original wording from Client-wise Details.xlsx or internal notes"
                className="w-full px-3 py-1.5 text-sm rounded-lg border border-border bg-surface text-text"
              />
            </div>

            <div className="flex justify-end gap-2 pt-3 border-t border-border">
              <Button variant="outline" size="sm" onClick={closeDrawer}>Cancel</Button>
              <Button size="sm" disabled={saving || localErrors.length > 0} onClick={() => void handleSave()}>
                {saving ? 'Saving…' : 'Save format'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Excel Import Dry-Run Diff Modal */}
      {importDiff && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/45">
          <div className="bg-card border border-border rounded-xl shadow-2xl max-w-2xl w-full p-5 space-y-4 max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-border pb-2">
              <div className="flex items-center gap-2">
                <FileSpreadsheet size={18} className="text-primary" />
                <h3 className="text-base font-bold text-text">Import Preview (Dry Run)</h3>
              </div>
              <button type="button" onClick={() => setImportDiff(null)} className="text-muted hover:text-text">
                <X size={18} />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <p className="font-semibold text-emerald-700 mb-1">New ({importDiff.new.length})</p>
                {importDiff.new.length === 0 ? (
                  <p className="text-muted">None</p>
                ) : (
                  importDiff.new.map(n => (
                    <div key={n.name} className="py-1 flex justify-between border-b border-border/50">
                      <span className="font-semibold">{n.name}</span>
                      <span className="font-mono">{n.rule.manual ? 'manual' : n.rule.chapter}</span>
                    </div>
                  ))
                )}
              </div>
              <div>
                <p className="font-semibold text-amber-700 mb-1">Changed ({importDiff.changed.length})</p>
                {importDiff.changed.length === 0 ? (
                  <p className="text-muted">None</p>
                ) : (
                  importDiff.changed.map(c => (
                    <div key={c.name} className="py-1 flex justify-between border-b border-border/50">
                      <span className="font-semibold">{c.name}</span>
                      <span className="font-mono">
                        {c.before.chapter || '—'} → {c.after.chapter || '—'}
                      </span>
                    </div>
                  ))
                )}
              </div>
              <div>
                <p className="font-semibold text-muted">Unchanged ({importDiff.unchanged.length})</p>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-border">
              <Button variant="outline" size="sm" onClick={() => setImportDiff(null)}>Cancel</Button>
              <Button size="sm" disabled={importing} onClick={() => void handleApplyImport()}>
                {importing ? 'Applying…' : 'Apply import'}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
