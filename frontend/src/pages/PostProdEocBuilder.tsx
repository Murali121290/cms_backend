import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, FilePlus2, Upload, X, FileText, Hammer, RefreshCw, Download, ChevronRight } from 'lucide-react'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { toast } from '@/store/useToastStore'
import { PrefixCombobox, useRecentPrefixes } from '@/components/postProd/PrefixCombobox'

interface BuildLogRow {
  source: string
  key: string | null
  output: string
  chapter: number | null
  built: boolean
  answers_included: boolean
  heading_errors: string[]
  mapped_headings: string[]
  source_count: number
  key_count: number
  error_report: string | null
  questions: number
  answered: number
  missing_answers: number[]
  missing_lo: number[]
  skipped_open: number
  skipped_sections: string[]
  section_pairs: string[]
  problems: string[]
}

interface ReportFile {
  file: string
  errors: number
  warnings: number
  status: 'pass' | 'review' | 'fail'
}

interface KeyInfo {
  file: string
  sections?: { name: string; workbook: boolean; answers: number }[]
}

interface HeadingPair {
  source: string
  key: string
}

const HEADING_MAP_KEY = 'eocBuilder.headingMap'

function readHeadingMap(): HeadingPair[] {
  try {
    const arr = JSON.parse(localStorage.getItem(HEADING_MAP_KEY) || '[]')
    return Array.isArray(arr)
      ? arr.filter((p) => p && typeof p.source === 'string' && typeof p.key === 'string').map((p) => ({ source: p.source, key: p.key }))
      : []
  } catch {
    return []
  }
}

function writeHeadingMap(pairs: HeadingPair[]) {
  try {
    localStorage.setItem(HEADING_MAP_KEY, JSON.stringify(pairs.filter((p) => p.source.trim() && p.key.trim())))
  } catch {
    /* storage unavailable — mapping just won't be remembered */
  }
}

/** 4 · Heading mapping (optional): question-file heading = answer-key heading. */
function HeadingMapping({
  pairs,
  setPairs,
  keyHeadings,
}: {
  pairs: HeadingPair[]
  setPairs: (p: HeadingPair[]) => void
  keyHeadings: string[]
}) {
  const filled = pairs.filter((p) => p.source.trim() && p.key.trim()).length
  const [open, setOpen] = useState(filled > 0)
  const [activeRow, setActiveRow] = useState(0)
  const rows = pairs.length ? pairs : [{ source: '', key: '' }]
  const update = (i: number, field: keyof HeadingPair, value: string) => {
    const next = rows.map((p, j) => (j === i ? { ...p, [field]: value } : p))
    setPairs(next)
  }

  return (
    <div className="border border-border rounded-xl">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="w-full flex items-center gap-2 px-4 py-3 text-xs font-semibold text-muted uppercase tracking-wider"
      >
        <ChevronRight size={14} className={`transition-transform ${open ? 'rotate-90' : ''}`} />
        4 · Heading mapping (optional)
        {filled > 0 && (
          <span className="ml-auto normal-case tracking-normal text-[11px] font-semibold text-primary bg-primary/10 px-2 py-0.5 rounded-full">
            {filled} {filled === 1 ? 'pair' : 'pairs'}
          </span>
        )}
      </button>
      {open && (
        <div className="px-4 pb-4 space-y-3">
          <p className="text-xs text-muted leading-relaxed m-0">
            Headings in the question files must match the answer key (same words — case, punctuation and a
            “Textbook:” label are ignored). Add a pair only when this book uses <b>different</b> names on purpose.
            The mapping is used for every chapter in the run and is remembered for next time.
          </p>
          <div className="grid grid-cols-[1fr_auto_1fr_auto] gap-2 items-center">
            <span className="text-[11px] font-semibold text-muted uppercase tracking-wider">Heading in question file</span>
            <span />
            <span className="text-[11px] font-semibold text-muted uppercase tracking-wider">Heading in answer key</span>
            <span />
            {rows.map((p, i) => (
              <div key={i} className="contents">
                <input
                  aria-label={`Heading in question file ${i + 1}`}
                  value={p.source}
                  onChange={(e) => update(i, 'source', e.target.value)}
                  onFocus={() => setActiveRow(i)}
                  placeholder="e.g. Recall and Application"
                  className="w-full px-3 py-1.5 text-sm rounded-lg bg-surface border border-border focus:outline-none focus:border-primary"
                />
                <span className="text-muted font-bold">=</span>
                <input
                  aria-label={`Heading in answer key ${i + 1}`}
                  value={p.key}
                  onChange={(e) => update(i, 'key', e.target.value)}
                  onFocus={() => setActiveRow(i)}
                  placeholder="e.g. Review Your Knowledge"
                  className="w-full px-3 py-1.5 text-sm rounded-lg bg-surface border border-border focus:outline-none focus:border-primary"
                />
                <button
                  type="button"
                  onClick={() => setPairs(rows.filter((_, j) => j !== i))}
                  className="p-1 text-muted hover:text-red-500"
                  aria-label={`Remove pair ${i + 1}`}
                >
                  <X size={15} />
                </button>
              </div>
            ))}
          </div>
          {keyHeadings.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
              Headings found in the keys (click to use in the selected row):
              {keyHeadings.map((h) => (
                <button
                  key={h}
                  type="button"
                  onClick={() => update(Math.min(activeRow, rows.length - 1), 'key', h)}
                  className="px-2 py-0.5 rounded-full border border-border bg-surface text-text hover:border-primary hover:text-primary"
                >
                  {h}
                </button>
              ))}
            </div>
          )}
          <div className="flex justify-between">
            <button type="button" onClick={() => { setPairs([...rows, { source: '', key: '' }]); setActiveRow(rows.length) }} className="text-sm font-semibold text-primary">
              + Add pair
            </button>
            <button type="button" onClick={() => setPairs([])} className="text-sm text-muted hover:text-red-500">
              Clear mapping
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

interface BuildResponse {
  keys: KeyInfo[]
  builds: BuildLogRow[]
  unused_keys: string[]
  report: { totals: { errors: number; warnings: number }; files: ReportFile[] }
  artifacts: { zip_base64: string; zip_name: string; xlsx_base64: string }
}

const SOURCE_RE = /\.(rtf|docx|zip)$/i
const KEY_RE = /\.(docx|pdf|rtf|txt|zip)$/i

function base64ToBlob(b64: string, type: string): Blob {
  const bin = atob(b64)
  const bytes = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
  return new Blob([bytes], { type })
}

function downloadBlob(name: string, blob: Blob) {
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.URL.revokeObjectURL(url)
}

/** One drag-and-drop box that collects several files. */
function DropBox({
  label,
  hint,
  accept,
  pattern,
  files,
  setFiles,
  testId,
}: {
  label: string
  hint: string
  accept: string
  pattern: RegExp
  files: File[]
  setFiles: (fn: (prev: File[]) => File[]) => void
  testId: string
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)

  const add = (list: FileList | null) => {
    if (!list) return
    const picked = Array.from(list).filter((f) => pattern.test(f.name) && !f.name.startsWith('~$'))
    const skipped = list.length - picked.length
    if (skipped > 0) toast.error(`${skipped} file(s) skipped — accepted: ${accept.replace(/,/g, ', ')}`)
    setFiles((prev) => {
      const names = new Set(prev.map((f) => f.name))
      return [...prev, ...picked.filter((f) => !names.has(f.name))].sort((a, b) => a.name.localeCompare(b.name))
    })
  }

  return (
    <div>
      <label className="block text-xs font-semibold text-muted mb-2 uppercase tracking-wider">
        {label} <span className="text-red-500">*</span>
      </label>
      <div
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files) }}
        className={`cursor-pointer border-2 border-dashed rounded-xl px-4 py-6 text-center transition-all flex flex-col items-center justify-center min-h-[120px] ${over ? 'border-primary bg-accent/20' : 'border-border/80 hover:border-primary/60 bg-surface/50 hover:bg-accent/10'}`}
      >
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple
          className="hidden"
          data-testid={testId}
          onChange={(e) => { add(e.target.files); e.target.value = '' }}
        />
        <Upload size={22} className="text-muted mb-2" />
        <p className="text-sm text-text m-0">Drop files here or click to choose</p>
        <p className="text-xs text-muted mt-1">{hint}</p>
      </div>
      {files.length > 0 && (
        <div className="mt-3">
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-xs text-muted">{files.length} file(s) selected</span>
            <button type="button" onClick={() => setFiles(() => [])} className="text-xs text-muted hover:text-red-500">
              Clear all
            </button>
          </div>
          <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
            {files.map((f) => (
              <span key={f.name} className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded-md bg-surface border border-border">
                <FileText size={12} className="text-muted" />
                {f.name}
                <button
                  type="button"
                  onClick={() => setFiles((prev) => prev.filter((x) => x.name !== f.name))}
                  className="text-muted hover:text-red-500"
                  aria-label={`Remove ${f.name}`}
                >
                  <X size={12} />
                </button>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export function PostProdEocBuilder() {
  useDocumentTitle('EOC Builder — S4Carlisle CMS')
  const navigate = useNavigate()
  const [sources, setSources] = useState<File[]>([])
  const [keys, setKeys] = useState<File[]>([])
  const [prefix, setPrefix] = useState('')
  const { recent, remember, forget } = useRecentPrefixes()
  const [headingPairs, setHeadingPairsState] = useState<HeadingPair[]>(readHeadingMap)
  const setHeadingPairs = (p: HeadingPair[]) => {
    setHeadingPairsState(p)
    writeHeadingMap(p)
  }
  const [keyHeadings, setKeyHeadings] = useState<string[]>([])
  const [running, setRunning] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [result, setResult] = useState<BuildResponse | null>(null)

  const p = prefix.trim()
  const outStem = (p || 'prefix').replace(/_(eoc|eol)$/i, '')

  const downloadZip = (r: BuildResponse) =>
    downloadBlob(r.artifacts.zip_name, base64ToBlob(r.artifacts.zip_base64, 'application/zip'))

  const handleBuild = async (e: React.FormEvent) => {
    e.preventDefault()
    if (sources.length === 0) return void toast.error('Add the previous-edition files (.rtf / .docx).')
    if (keys.length === 0) return void toast.error('Add the answer key files.')
    if (!p) return void toast.error('Enter the reference prefix (e.g. cdev2028_eoc).')
    setRunning(true)
    setErrorMsg(null)
    setResult(null)
    const fd = new FormData()
    fd.append('reference_prefix', p)
    const mapping = headingPairs.map((x) => ({ source: x.source.trim(), key: x.key.trim() })).filter((x) => x.source && x.key)
    if (mapping.length) fd.append('heading_map', JSON.stringify(mapping))
    sources.forEach((f) => fd.append('source_files', f))
    keys.forEach((f) => fd.append('answer_keys', f))
    try {
      const res = await fetch('/api/v2/eoc-builder/build', { method: 'POST', body: fd })
      if (!res.ok) {
        let msg = 'Build failed'
        try {
          const data = await res.json()
          msg = data.detail || msg
        } catch {
          /* ignore */
        }
        throw new Error(msg)
      }
      const data: BuildResponse = await res.json()
      setResult(data)
      const heads = new Set<string>()
      for (const k of data.keys ?? []) for (const s of k.sections ?? []) if (!s.workbook && s.answers > 0 && s.name) heads.add(s.name)
      setKeyHeadings([...heads])
      downloadZip(data)
      remember(p)
      setSources([])
      setKeys([])
      setPrefix('')
      const withAnswers = data.builds.filter((b) => b.built && b.answers_included).length
      const noAnswers = data.builds.filter((b) => b.built && !b.answers_included).length
      const msg = `Built ${withAnswers + noAnswers} Word file(s) — ZIP downloaded.` +
        (noAnswers ? ` ${noAnswers} built WITHOUT answers (headings or question count don't match the answer key) — see the Word error report(s) in the ZIP's errors folder.` : '')
      if (noAnswers) toast.error(msg)
      else toast.success(msg)
    } catch (err: any) {
      setErrorMsg(err.message || 'Build failed.')
      toast.error(err.message || 'Build failed.')
    } finally {
      setRunning(false)
    }
  }

  const reportFor = (output: string) => result?.report.files.find((f) => f.file === output)
  const totalQ = result?.builds.filter((b) => b.built).reduce((n, b) => n + b.questions, 0) ?? 0
  const builtCount = result?.builds.filter((b) => b.built).length ?? 0
  const notBuiltCount = result?.builds.filter((b) => !b.built || !b.answers_included).length ?? 0

  return (
    <div className="space-y-6 max-w-7xl mx-auto p-6 text-text">
      <div className="flex items-center gap-3 border-b border-border/60 pb-4">
        <button
          onClick={() => navigate('/post-production')}
          className="p-2 rounded-lg hover:bg-surface text-muted hover:text-text transition-colors"
          aria-label="Back to Backlist Hub"
        >
          <ArrowLeft size={18} />
        </button>
        <div className="p-2 bg-accent rounded-lg">
          <FilePlus2 size={20} className="text-primary" />
        </div>
        <div>
          <h1 className="text-xl font-bold font-serif text-text m-0">EOC Builder</h1>
          <p className="text-sm text-muted">
            Create EOC Word files from previous-edition chapters (.rtf / .docx) and answer keys. Each file is checked by the EOC Validator.
          </p>
        </div>
      </div>

      <form onSubmit={handleBuild} className="bg-card border border-border rounded-xl p-5 shadow-sm space-y-5">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          <DropBox
            label="1 · Previous-edition files (.rtf / .docx)"
            hint="Multiple files · e.g. ch01.rtf, ch02.rtf, ch03.docx"
            accept=".rtf,.docx,.zip"
            pattern={SOURCE_RE}
            files={sources}
            setFiles={setSources}
            testId="source-input"
          />
          <DropBox
            label="2 · Answer keys"
            hint="Multiple files · matched by chapter number · e.g. ch01_answerkey_final.docx"
            accept=".docx,.pdf,.rtf,.txt,.zip"
            pattern={KEY_RE}
            files={keys}
            setFiles={setKeys}
            testId="key-input"
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-5 items-end">
          <div>
            <label htmlFor="eoc-builder-prefix" className="block text-xs font-semibold text-muted mb-2 uppercase tracking-wider">
              3 · Reference prefix <span className="text-red-500">*</span>
            </label>
            <PrefixCombobox
              id="eoc-builder-prefix"
              value={prefix}
              onChange={setPrefix}
              recent={recent}
              onRemove={forget}
              placeholder="cdev2028_eoc"
            />
            <p className="text-[11px] text-muted mt-1.5 leading-relaxed">
              References: <code>{(p || 'prefix') + '01_001'}</code> … · Output files: <code>{outStem}_tx_ch01.docx</code>
            </p>
          </div>
          <div className="flex items-center gap-3">
            {errorMsg && <span className="text-sm text-red-500">{errorMsg}</span>}
            <button
              type="submit"
              disabled={running}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-primary text-white text-sm font-semibold hover:opacity-90 disabled:opacity-50 whitespace-nowrap"
            >
              {running ? <RefreshCw size={15} className="animate-spin" /> : <Hammer size={15} />}
              {running ? 'Building…' : 'Build & download ZIP'}
            </button>
          </div>
        </div>


        <HeadingMapping pairs={headingPairs} setPairs={setHeadingPairs} keyHeadings={keyHeadings} />
      </form>

      {result && (
        <div className="space-y-4">
          <div className={`flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl px-4 py-3 border ${notBuiltCount ? 'bg-amber-500/5 border-amber-500/30' : 'bg-emerald-500/5 border-emerald-500/25'}`}>
            <span className="text-sm">
              <b className="text-emerald-700 dark:text-emerald-400">{builtCount} Word file(s) built</b>
              {' · '}{totalQ} questions
              {notBuiltCount > 0 && (
                <> · <b className="text-red-600">{notBuiltCount} without answers</b> (question count ≠ answer key — Word error report in the ZIP)</>
              )}
              {' · '}ZIP: <code>{result.artifacts.zip_name}</code>
            </span>
            <span className="text-xs text-muted">
              Validator on the built files: {result.report.totals.errors} error(s), {result.report.totals.warnings} warning(s)
            </span>
            <span className="ml-auto flex gap-2">
              <button
                type="button"
                onClick={() => downloadZip(result)}
                className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md border border-border hover:border-primary hover:text-primary"
              >
                <Download size={13} /> Download ZIP again
              </button>
              <button
                type="button"
                onClick={() => downloadBlob('EOC_Build_Report.xlsx', base64ToBlob(result.artifacts.xlsx_base64, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))}
                className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md border border-border hover:border-primary hover:text-primary"
              >
                <Download size={13} /> Excel report
              </button>
            </span>
          </div>

          <div className="bg-card border border-border rounded-xl overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted">
                <tr>
                  <th className="text-left px-4 py-2.5 font-semibold">Source file</th>
                  <th className="text-left px-3 py-2.5 font-semibold">Answer key</th>
                  <th className="text-left px-3 py-2.5 font-semibold">Output file</th>
                  <th className="text-right px-3 py-2.5 font-semibold">Questions / Answers</th>
                  <th className="text-right px-3 py-2.5 font-semibold">Answers missing</th>
                  <th className="text-right px-3 py-2.5 font-semibold">Skipped</th>
                  <th className="text-right px-3 py-2.5 font-semibold">Validator errors</th>
                  <th className="text-center px-3 py-2.5 font-semibold">Status</th>
                </tr>
              </thead>
              <tbody>
                {result.builds.map((b) => {
                  const rep = reportFor(b.output)
                  const errs = rep?.errors ?? 0
                  const status = !b.built || !b.answers_included ? 'fail' : (b.missing_answers.length || errs) ? 'review' : 'pass'
                  const cls = status === 'pass'
                    ? 'bg-emerald-500/10 text-emerald-600 border border-emerald-500/20'
                    : status === 'review' ? 'bg-amber-500/10 text-amber-600 border border-amber-500/20'
                    : 'bg-red-500/10 text-red-600 border border-red-500/20'
                  const headingErrs = b.heading_errors ?? []
                  const countOk = b.answers_included || headingErrs.length > 0 || (b.key != null && b.source_count === b.key_count)
                  return (
                    <tr key={b.source} className="border-t border-border/60 align-top">
                      <td className="px-4 py-2.5">
                        {b.source}
                        {headingErrs.map((he, i) => (
                          <div key={i} className="text-[11px] text-red-600 max-w-xs">{he}</div>
                        ))}
                        {(b.mapped_headings ?? []).map((m, i) => (
                          <div key={`m${i}`} className="text-[11px] text-emerald-600">{m} (mapping)</div>
                        ))}
                      </td>
                      <td className="px-3 py-2.5">{b.key ?? <span className="text-muted">— no key found —</span>}</td>
                      <td className="px-3 py-2.5 font-mono text-xs">
                        {b.built ? b.output : '—'}
                        {b.error_report && <div className="text-red-600">errors/{b.error_report}</div>}
                      </td>
                      <td className={`px-3 py-2.5 text-right ${countOk ? '' : 'text-red-600 font-semibold'}`}>
                        {b.source_count} / {b.key ? b.key_count : '—'}
                        {!countOk && b.key != null && <div className="text-[11px] font-normal">count mismatch</div>}
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        {!b.built ? '—' : !b.answers_included ? <span className="text-red-600">all</span> : b.missing_answers.length}
                        {b.built && b.answers_included && b.missing_answers.length > 0 && (
                          <div className="text-[11px] text-muted">Q{b.missing_answers.join(', Q')} — add * by hand</div>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        {b.skipped_open}
                        {b.skipped_sections.length > 0 && <div className="text-[11px] text-muted">{b.skipped_sections.join(', ')}</div>}
                      </td>
                      <td className="px-3 py-2.5 text-right">{b.built ? errs : '—'}</td>
                      <td className="px-3 py-2.5 text-center">
                        <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded-md ${cls}`}>
                          {status === 'pass' ? 'built' : status === 'review' ? 'review' : b.built ? 'no answers' : 'not built'}
                        </span>
                      </td>
                    </tr>
                  )
                })}
                {result.unused_keys.map((k) => (
                  <tr key={k} className="border-t border-border/60">
                    <td className="px-4 py-2.5 text-muted">—</td>
                    <td className="px-3 py-2.5">{k}</td>
                    <td className="px-3 py-2.5 text-muted" colSpan={5}>No matching source file — not built</td>
                    <td className="px-3 py-2.5 text-center">
                      <span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded-md bg-red-500/10 text-red-600 border border-red-500/20">no source</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {result.builds.some((b) => b.problems.length > 0) && (
            <div className="bg-card border border-border rounded-xl p-4 space-y-2">
              <div className="text-xs font-semibold text-muted uppercase tracking-wider">Needs attention</div>
              {result.builds.filter((b) => b.problems.length > 0).map((b) => (
                <div key={b.source} className="text-sm">
                  <b>{b.source}</b>
                  <ul className="list-disc ml-5 text-xs text-muted">
                    {b.problems.slice(0, 12).map((pr, i) => <li key={i}>{pr}</li>)}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
