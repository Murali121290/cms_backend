import React from 'react'
import { ArrowLeft, Highlighter, Trash2, Loader2 } from 'lucide-react'

import { displayCategoryFor } from './findingLabel'

/**
 * Minimal shape the Highlighted Terms panel reads. Matches the
 * ``IgnoredFinding`` structure in ``IgnoredTermsPanel`` so the two
 * section architectures stay interchangeable — a Finding row is a
 * structural subset of both, and the parent page can hand either
 * panel the same records without transformation.
 */
export interface HighlightedFinding {
  id: number
  original_text: string
  suggestion: string
  edited_text?: string
  category: string
  rule_id: string
  message: string
  para_index: number
  start_offset: number
  end_offset: number
  status: string
  reviewer?: string
  decided_at?: string
  subcategory?: string | null
}

export interface HighlightedTermsPanelProps {
  /** Every highlighted finding for the current job, after category +
   *  search filtering by the parent. The panel never re-filters —
   *  the parent owns the search / category-filter state so it
   *  survives a tab switch. */
  findings: HighlightedFinding[]
  totalCount: number
  categoryOptions: string[]
  searchQuery: string
  onSearchChange: (q: string) => void
  categoryFilter: string
  onCategoryFilterChange: (cat: string) => void
  /** Called when the reviewer clicks a row. The parent scrolls the
   *  editor to the exact (para, start, end) span and paints the
   *  reference outline — same primitive used by every other review
   *  list. */
  onNavigate: (f: HighlightedFinding) => void
  /** Called when the reviewer clicks Remove. Reverts the finding to
   *  pending via the shared restore endpoint; the parent owns the
   *  HTTP round-trip and optimistic update. */
  onRemove: (f: HighlightedFinding) => void
  /** Predicate: true while a given finding's revert POST is in flight.
   *  Disables the Remove button + shows a spinner on the row. */
  isRemoving?: (id: number) => boolean
  /** Dismisses the panel and returns to the previous tab. */
  onBack?: () => void
}

function formatDecidedAt(iso?: string): string {
  if (!iso) return ''
  try {
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return ''
    return d.toLocaleString([], {
      year: 'numeric', month: 'short', day: 'numeric',
      hour: '2-digit', minute: '2-digit',
    })
  } catch {
    return ''
  }
}

/**
 * Right-panel view that lists every finding the reviewer has marked
 * via the per-row Highlight action (``status === 'highlighted'``).
 * Mirrors ``IgnoredTermsPanel`` for layout, search, filter, and
 * per-row actions — purely presentational, all state lives in the
 * parent. The per-finding Highlight button stays the ONLY entry
 * point into this list, so the panel never shows the same term
 * twice and never duplicates an automatic finding.
 */
export function HighlightedTermsPanel(
  props: HighlightedTermsPanelProps,
): React.ReactElement {
  const {
    findings, totalCount, categoryOptions,
    searchQuery, onSearchChange,
    categoryFilter, onCategoryFilterChange,
    onNavigate, onRemove, isRemoving, onBack,
  } = props
  return (
    <div className="space-y-3" data-testid="highlighted-terms-panel">
      {onBack && (
        <button
          type="button"
          onClick={onBack}
          data-testid="highlighted-back"
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-white border border-slate-200 hover:bg-slate-50 hover:border-slate-300 text-[12px] font-semibold text-slate-700 shadow-sm transition-colors"
        >
          <ArrowLeft size={13} />
          Back to suggestions
        </button>
      )}
      <div className="bg-white p-3 rounded-2xl border border-slate-100 shadow-sm space-y-2">
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={searchQuery}
            onChange={e => onSearchChange(e.target.value)}
            placeholder="Search highlighted…"
            data-testid="highlighted-search"
            className="flex-1 bg-slate-50 border border-slate-200 rounded-full px-3 py-1.5 text-xs text-slate-700 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-slate-200"
          />
          <select
            value={categoryFilter}
            onChange={e => onCategoryFilterChange(e.target.value)}
            data-testid="highlighted-category-filter"
            className="bg-slate-50 border border-slate-200 rounded-full px-3 py-1.5 text-xs text-slate-700 focus:outline-none focus:ring-2 focus:ring-slate-200"
          >
            <option value="all">All categories</option>
            {categoryOptions.map(c => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
        </div>
        <div className="text-[11px] text-slate-400">
          Showing <strong className="text-slate-700">{findings.length}</strong>
          {' '}of <strong className="text-slate-700">{totalCount}</strong> highlighted term{totalCount === 1 ? '' : 's'}
        </div>
      </div>

      {totalCount === 0 ? (
        <div className="py-12 text-center text-slate-400 text-xs bg-white rounded-2xl border border-slate-100 p-6 shadow-sm">
          <Highlighter size={24} className="mx-auto mb-2 text-slate-300" />
          No highlighted terms yet. Click <strong className="text-slate-600">Highlight</strong> on any finding to move it here.
        </div>
      ) : findings.length === 0 ? (
        <div className="py-8 text-center text-slate-400 text-xs bg-white rounded-2xl border border-slate-100 p-6 shadow-sm">
          No highlighted terms match the current search or category filter.
        </div>
      ) : (
        <ul className="space-y-2" data-testid="highlighted-terms-list">
          {findings.map(f => {
            const displayCategory = displayCategoryFor({
              category: f.category,
              subcategory: f.subcategory ?? null,
            })
            const timestamp = formatDecidedAt(f.decided_at)
            const removing = isRemoving ? isRemoving(f.id) : false
            return (
              <li
                key={f.id}
                data-testid="highlighted-term-row"
                data-finding-id={f.id}
                className="rounded-2xl border border-amber-100 bg-amber-50/40 shadow-sm p-3 space-y-2 cursor-pointer hover:border-amber-200 hover:bg-amber-50 transition-colors"
                onClick={() => onNavigate(f)}
              >
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="flex items-center gap-2 text-[11px] text-slate-500">
                    <span
                      className="px-2 py-0.5 rounded-full border border-amber-200 bg-amber-100 text-amber-800 text-[10px] font-semibold uppercase tracking-wide inline-flex items-center gap-1"
                      data-testid="highlighted-category-chip"
                    >
                      <Highlighter size={10} />
                      {displayCategory}
                    </span>
                    {f.rule_id && (
                      <span className="font-mono text-slate-400">{f.rule_id}</span>
                    )}
                    <span className="text-slate-400">Para {f.para_index}</span>
                  </div>
                  <button
                    type="button"
                    data-testid="action-remove-highlight"
                    data-finding-id={f.id}
                    onClick={(e) => { e.stopPropagation(); onRemove(f) }}
                    disabled={removing}
                    aria-busy={removing}
                    className="px-2.5 py-1 rounded-full border border-slate-200 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed text-[11px] font-semibold text-slate-700 transition-colors flex items-center gap-1"
                  >
                    {removing
                      ? <Loader2 size={11} className="animate-spin" />
                      : <Trash2 size={11} />}
                    {removing ? 'Removing…' : 'Remove'}
                  </button>
                </div>
                <div className="text-sm text-slate-700">
                  <div>
                    <span className="text-slate-400 text-[11px] uppercase tracking-wide mr-1">Original:</span>
                    <span data-testid="highlighted-original">{f.original_text}</span>
                  </div>
                  {f.suggestion && f.suggestion !== f.original_text && (
                    <div>
                      <span className="text-slate-400 text-[11px] uppercase tracking-wide mr-1">Suggestion:</span>
                      <span data-testid="highlighted-suggestion">{f.suggestion}</span>
                    </div>
                  )}
                </div>
                {timestamp && (
                  <div className="text-[10px] text-slate-400">
                    Highlighted {timestamp}{f.reviewer ? ` by ${f.reviewer}` : ''}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
