import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Download, Loader2 } from 'lucide-react'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { toast } from '@/store/useToastStore'
import { API, EcHeader, btn, card, fmtDur, fmtWhen, getJSON, inputCls, pillCls, statusTone, type RunInfo } from '@/features/ecTool/projects'

interface Dash {
  from: string
  to: string
  kpis: { projects: number; runs: number; chapters: number; avg_s_per_chapter: number | null; running: number; failed: number }
  per_day: { date: string; runs: number; chapters: number; failed: number }[]
  running: RunInfo[]
  runs: RunInfo[]
  total: number
  options: { users: { id: number; name: string }[]; clients: string[]; projects: { id: number; title: string }[] }
}

const RANGES = [[1, 'Today'], [7, '7 days'], [30, '30 days'], [90, '90 days']] as const
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const dayLabel = (iso: string) => `${iso.slice(8, 10)}-${MON[Number(iso.slice(5, 7)) - 1]}`
const PAGE = 50

/** EC Tool dashboard: every run (batch read / output build) with start, finish and duration. One filter row drives every panel. */
export function EcDashboard() {
  useDocumentTitle('WKH EC Tool — Dashboard — S4Carlisle CMS')
  const navigate = useNavigate()
  const [f, setF] = useState({ days: 30, user_id: '', client: '', project_id: '', status: '' })
  const [page, setPage] = useState(0)
  const [d, setD] = useState<Dash | null>(null)
  const [loading, setLoading] = useState(false)

  const qs = useMemo(() => {
    const p = new URLSearchParams({ days: String(f.days) })
    for (const k of ['user_id', 'client', 'project_id', 'status'] as const) if (f[k]) p.set(k, f[k])
    return p
  }, [f])

  useEffect(() => {
    let live = true
    const load = () => {
      setLoading(true)
      const p = new URLSearchParams(qs)
      p.set('limit', String(PAGE))
      p.set('offset', String(page * PAGE))
      getJSON<Dash>(`${API}/dashboard?${p}`)
        .then((x) => live && setD(x))
        .catch((e) => live && toast.error(e.message))
        .finally(() => live && setLoading(false))
    }
    load()
    const t = setInterval(load, 20000) // running runs move on
    return () => {
      live = false
      clearInterval(t)
    }
  }, [qs, page])

  const set = (k: keyof typeof f, v: string | number) => {
    setPage(0)
    setF({ ...f, [k]: v })
  }
  const k = d?.kpis

  return (
    <div className="space-y-4 max-w-[1400px] mx-auto p-6 text-text">
      <EcHeader sub="Every run of the EC Tool: who ran it, when it started and finished, how long it took." />
      <div className={`${card} flex items-center gap-2 flex-wrap !py-3`} data-testid="dash-filters">
        <div className="inline-flex rounded-lg border border-border overflow-hidden" role="radiogroup" aria-label="Date range">
          {RANGES.map(([n, l]) => (
            <button key={n} type="button" role="radio" aria-checked={f.days === n} onClick={() => set('days', n)}
              className={`px-3 py-1.5 text-sm font-semibold ${f.days === n ? 'bg-primary text-white' : 'bg-card hover:text-primary'}`}>{l}</button>
          ))}
        </div>
        <select className={inputCls} aria-label="User" value={f.user_id} onChange={(e) => set('user_id', e.target.value)}>
          <option value="">Everyone</option>{d?.options.users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
        <select className={inputCls} aria-label="Client" value={f.client} onChange={(e) => set('client', e.target.value)}>
          <option value="">All clients</option>{d?.options.clients.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select className={`${inputCls} max-w-[260px]`} aria-label="Project" value={f.project_id} onChange={(e) => set('project_id', e.target.value)}>
          <option value="">All projects</option>{d?.options.projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
        </select>
        <select className={inputCls} aria-label="Status" value={f.status} onChange={(e) => set('status', e.target.value)}>
          <option value="">Any status</option><option value="done">Done</option><option value="running">Running</option><option value="failed">Failed</option>
        </select>
        <button type="button" className={btn} onClick={() => { setPage(0); setF({ days: 30, user_id: '', client: '', project_id: '', status: '' }) }}>Reset</button>
        <span className="flex-1" />
        {loading && <Loader2 size={15} className="animate-spin text-muted" />}
        {d && <span className="text-xs text-muted">{fmtDay(d.from)} – {fmtDay(d.to)}</span>}
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        {([
          ['Projects worked on', k?.projects], ['Runs', k?.runs], ['Chapters read', k?.chapters],
          ['Avg time per chapter', k ? (k.avg_s_per_chapter != null ? `${k.avg_s_per_chapter} s` : '—') : undefined],
          ['Running now', k?.running], ['Failed', k?.failed],
        ] as const).map(([l, v]) => (
          <div key={l} className={card} data-testid={`kpi-${l}`}>
            <div className="text-2xl font-bold tabular-nums">{v ?? '…'}</div>
            <div className="text-xs text-muted">{l}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[2fr_1fr] gap-4">
        <div className={card}>
          <div className="font-semibold mb-2">Runs per day</div>
          {d ? <DayChart days={d.per_day} /> : <div className="h-[220px]" />}
        </div>
        <div className={card}>
          <div className="font-semibold mb-2">Running now</div>
          {d && !d.running.length && <div className="text-sm text-muted">Nothing running.</div>}
          {d?.running.map((r) => (
            <div key={r.id} className="py-2 border-t border-border first:border-0 cursor-pointer" onClick={() => navigate(`/ec-tool/projects/${r.project_id}`)}>
              <div className="flex items-center gap-2"><Loader2 size={13} className="animate-spin text-primary" /><b className="text-sm">{r.project_title}</b></div>
              <div className="text-xs text-muted">{r.user_name} · {r.kind === 'build' ? 'building output' : `reading ${r.files} file(s)`} · started {fmtWhen(r.started_at)} · {fmtDur(r.duration_s)}</div>
              <div className="h-1.5 rounded-full bg-surface border border-border overflow-hidden mt-1"><div className="h-full bg-primary" style={{ width: `${Math.round((r.progress || 0) * 100)}%` }} /></div>
              {r.message && <div className="text-[11px] text-muted mt-0.5">{r.message}</div>}
            </div>
          ))}
        </div>
      </div>

      <div className={card}>
        <div className="flex items-center gap-2 mb-2">
          <div className="font-semibold">Runs</div>
          {d && <span className="text-xs text-muted">{d.total} run(s)</span>}
          <span className="flex-1" />
          <a className={btn} href={`${API}/dashboard.xlsx?${qs}`}><Download size={14} /> Export to Excel</a>
        </div>
        <div className="overflow-auto">
          <table className="w-full text-sm" data-testid="runs-table">
            <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted">
              <tr><th className="px-2 py-2 text-left">Project</th><th className="px-2 py-2 text-left">Run</th><th className="px-2 py-2 text-left">User</th><th className="px-2 py-2 text-left">Started</th>
                <th className="px-2 py-2 text-left">Finished</th><th className="px-2 py-2 text-right">Duration</th><th className="px-2 py-2 text-right">Files</th><th className="px-2 py-2 text-right">Chapters</th>
                <th className="px-2 py-2 text-left">Status</th><th className="px-2 py-2 text-left">Output</th></tr>
            </thead>
            <tbody>
              {d?.runs.map((r) => (
                <tr key={r.id} className="border-t border-border cursor-pointer hover:bg-primary/5 align-top" onClick={() => navigate(`/ec-tool/projects/${r.project_id}`)}>
                  <td className="px-2 py-1.5"><b>{r.project_title}</b>{r.project_edition && <span className="text-muted"> {r.project_edition}e</span>}<div className="text-xs text-muted">{r.client}</div></td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{r.kind === 'build' ? 'Build output' : 'Read batch'}</td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{r.user_name || '—'}</td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{fmtWhen(r.started_at, true)}</td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{r.status === 'running' ? <span className="text-muted">—</span> : fmtWhen(r.finished_at, true)}</td>
                  <td className="px-2 py-1.5 text-right whitespace-nowrap">{r.status === 'running' ? <span className="text-muted">{fmtDur(r.duration_s)}…</span> : fmtDur(r.duration_s)}</td>
                  <td className="px-2 py-1.5 text-right">{r.kind === 'read' ? r.files : '—'}</td>
                  <td className="px-2 py-1.5 text-right">{r.chapters || '—'}</td>
                  <td className="px-2 py-1.5">
                    <span className={pillCls(statusTone(r.status))}>{r.status === 'running' ? <Loader2 size={11} className="animate-spin" /> : r.status === 'failed' ? '✕' : '✓'} {{ running: 'Running', done: 'Done', failed: 'Failed' }[r.status]}</span>
                    {r.error && <div className="text-xs text-red-600 max-w-[320px]">{r.error}</div>}
                  </td>
                  <td className="px-2 py-1.5">{r.output_version ? `v${r.output_version}` : '—'}</td>
                </tr>
              ))}
              {d && !d.runs.length && <tr><td colSpan={10} className="px-2 py-6 text-center text-muted">No runs match these filters.</td></tr>}
            </tbody>
          </table>
        </div>
        {d && d.total > PAGE && (
          <div className="flex items-center gap-2 justify-end mt-2 text-sm">
            <button type="button" className={btn} disabled={page === 0} onClick={() => setPage(page - 1)}>← Newer</button>
            <span className="text-muted">{page * PAGE + 1}–{Math.min(d.total, (page + 1) * PAGE)} of {d.total}</span>
            <button type="button" className={btn} disabled={(page + 1) * PAGE >= d.total} onClick={() => setPage(page + 1)}>Older →</button>
          </div>
        )}
      </div>
    </div>
  )
}

function fmtDay(iso: string) {
  return `${dayLabel(iso)}-${iso.slice(2, 4)}`
}

/** One series (runs per day): blue bars from the baseline, hover for the day's numbers. */
function DayChart({ days }: { days: Dash['per_day'] }) {
  const [hover, setHover] = useState<number | null>(null)
  const W = 720
  const H = 220
  const L = 30
  const B = 22
  const T = 10
  const max = Math.max(4, ...days.map((x) => x.runs))
  const step = Math.ceil(max / 4)
  const bw = (W - L) / Math.max(1, days.length)
  const gap = Math.min(2, bw * 0.2)
  const y = (v: number) => H - B - ((H - B - T) * v) / max
  const every = Math.ceil(days.length / 10)
  const h = hover != null ? days[hover] : null
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-[220px]" role="img" aria-label={`Runs per day: ${days.reduce((a, x) => a + x.runs, 0)} runs over ${days.length} days`}>
        {Array.from({ length: Math.floor(max / step) + 1 }, (_, i) => i * step).map((g) => (
          <g key={g}>
            <line x1={L} x2={W} y1={y(g)} y2={y(g)} stroke="currentColor" className="text-border" strokeWidth={1} />
            <text x={L - 6} y={y(g) + 4} textAnchor="end" className="fill-current text-muted" fontSize={11}>{g}</text>
          </g>
        ))}
        {days.map((x, i) => {
          const x0 = L + i * bw + gap / 2
          const w = Math.max(1, bw - gap)
          const bh = H - B - y(x.runs)
          const r = Math.min(4, w / 2, bh)
          return (
            <g key={x.date} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={L + i * bw} y={T} width={bw} height={H - B - T} fill="transparent" />
              {x.runs > 0 && (
                <path d={`M${x0},${H - B}V${H - B - bh + r}q0,-${r} ${r},-${r}H${x0 + w - r}q${r},0 ${r},${r}V${H - B}Z`} fill={hover === i ? '#1b62b3' : '#257de0'} />
              )}
              {(i % every === 0 || i === days.length - 1) && (
                <text x={L + i * bw + bw / 2} y={H - 6} textAnchor="middle" className="fill-current text-muted" fontSize={11}>{dayLabel(x.date)}</text>
              )}
            </g>
          )
        })}
      </svg>
      {h && hover != null && (
        <div className="absolute pointer-events-none bg-slate-900 text-white text-xs rounded-lg px-2.5 py-1.5 whitespace-nowrap -translate-x-1/2 -translate-y-full"
          style={{ left: `${((L + hover * bw + bw / 2) / W) * 100}%`, top: `${(Math.max(30, y(h.runs)) / H) * 100}%` }}>
          <b>{fmtDay(h.date)}</b><br />{h.runs} run(s) · {h.chapters} chapter(s){h.failed ? ` · ${h.failed} failed` : ''}
        </div>
      )}
    </div>
  )
}

export default EcDashboard
