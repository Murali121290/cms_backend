import React, { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, Download, AlertCircle } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { Dropdown } from '@/components/ui/Dropdown'
import { toast } from '@/store/useToastStore'
import api, { getApiErrorMessage } from '@/api/client'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'

export function BodIgnoreAnalysisReportPage() {
  useDocumentTitle('BOD Ignore Analysis Report')
  const navigate = useNavigate()

  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [receivedStartDate, setReceivedStartDate] = useState('')
  const [receivedEndDate, setReceivedEndDate] = useState('')
  const [isbnFilter, setIsbnFilter] = useState('')
  const [stageFilter, setStageFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [ruleIdFilter, setRuleIdFilter] = useState('')
  const [items, setItems] = useState<any[]>([])
  const [loading, setLoading] = useState(false)

  const filteredItems = items.filter((item) => {
    if (isbnFilter && !(item.isbn || '').toLowerCase().includes(isbnFilter.trim().toLowerCase())) {
      return false
    }
    if (stageFilter && (item.stage || '') !== stageFilter) {
      return false
    }
    if (statusFilter && (item.status || '') !== statusFilter) {
      return false
    }
    if (ruleIdFilter && !(item.rule_id || '').toLowerCase().includes(ruleIdFilter.trim().toLowerCase())) {
      return false
    }
    return true
  })

  const fetchReport = async (
    start = startDate,
    end = endDate,
    recStart = receivedStartDate,
    recEnd = receivedEndDate
  ) => {
    setLoading(true)
    try {
      const { data } = await api.get('/bod/ignored-issues-report', {
        params: {
          start_date: start || undefined,
          end_date: end || undefined,
          received_start_date: recStart || undefined,
          received_end_date: recEnd || undefined,
        },
      })
      setItems(data?.items || [])
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to load ignore analysis report'))
    } finally {
      setLoading(false)
    }
  }

  const downloadExcel = async () => {
    try {
      const response = await api.get('/bod/ignored-issues-report', {
        params: {
          format: 'xlsx',
          start_date: startDate || undefined,
          end_date: endDate || undefined,
          received_start_date: receivedStartDate || undefined,
          received_end_date: receivedEndDate || undefined,
        },
        responseType: 'blob',
      })
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', `bod_ignored_issues_${startDate || 'all'}_to_${endDate || 'all'}.xlsx`)
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to download ignore analysis Excel'))
    }
  }

  useEffect(() => {
    fetchReport('', '')
  }, [])

  const ruleSummary = Object.entries(
    items.reduce<Record<string, number>>((acc, item) => {
      const rule = item.rule_id || 'Unknown'
      acc[rule] = (acc[rule] || 0) + 1
      return acc
    }, {})
  ).sort((a, b) => b[1] - a[1])

  return (
    <div className="p-6 w-full h-[calc(100vh-4rem)] flex flex-col gap-4 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => navigate('/bod/internal')}
            title="Back to BOD"
            className="p-1.5 text-muted hover:text-text hover:bg-muted/30 rounded-md transition-colors"
          >
            <ArrowLeft size={18} />
          </button>
          <div>
            <h1 className="text-lg font-bold text-text m-0 flex items-center gap-2">
              <AlertCircle size={18} className="text-primary" />
              Ignore Analysis — Consolidated Report
            </h1>
            <p className="text-xs text-muted m-0 mt-0.5">
              Ignored epub_validator messages across BOD jobs (optionally filtered by dispatch date)
            </p>
          </div>
        </div>
      </div>

      <div className="bg-card border border-border rounded-xl p-4 space-y-3">
        <div className="flex flex-wrap items-end gap-3">
        <div>
          <label className="block text-[11px] font-semibold text-muted mb-1">Dispatch From</label>
          <input
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="px-2.5 py-1.5 text-xs rounded border border-border bg-background text-text"
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-muted mb-1">Dispatch To</label>
          <input
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="px-2.5 py-1.5 text-xs rounded border border-border bg-background text-text"
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-muted mb-1">Received From</label>
          <input
            type="date"
            value={receivedStartDate}
            onChange={(e) => setReceivedStartDate(e.target.value)}
            className="px-2.5 py-1.5 text-xs rounded border border-border bg-background text-text"
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-muted mb-1">Received To</label>
          <input
            type="date"
            value={receivedEndDate}
            onChange={(e) => setReceivedEndDate(e.target.value)}
            className="px-2.5 py-1.5 text-xs rounded border border-border bg-background text-text"
          />
        </div>
        <Button size="sm" onClick={() => fetchReport(startDate, endDate, receivedStartDate, receivedEndDate)} disabled={loading}>
          {loading ? 'Loading...' : 'Load Report'}
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            setStartDate('')
            setEndDate('')
            setReceivedStartDate('')
            setReceivedEndDate('')
            fetchReport('', '', '', '')
          }}
          disabled={loading}
        >
          Show All
        </Button>
        <Button size="sm" variant="secondary" onClick={downloadExcel} leftIcon={<Download size={13} />}>
          Download Excel
        </Button>
        </div>
        <div className="flex flex-wrap items-end gap-3 pt-2 border-t border-border/50">
        <div>
          <label className="block text-[11px] font-semibold text-muted mb-1">ISBN</label>
          <input
            type="text"
            value={isbnFilter}
            onChange={(e) => setIsbnFilter(e.target.value)}
            placeholder="Filter ISBN..."
            className="px-2.5 py-1.5 text-xs rounded border border-border bg-background text-text w-36"
          />
        </div>
        <div className="min-w-[130px]">
          <label className="block text-[11px] font-semibold text-muted mb-1">Stage</label>
          <Dropdown
            value={stageFilter}
            onChange={(val) => setStageFilter(val)}
            options={[
              { value: '', label: 'All Stages' },
              { value: 'Production', label: 'Production' },
              { value: 'QC', label: 'QC' },
            ]}
            size="sm"
          />
        </div>
        <div className="min-w-[130px]">
          <label className="block text-[11px] font-semibold text-muted mb-1">Status</label>
          <Dropdown
            value={statusFilter}
            onChange={(val) => setStatusFilter(val)}
            options={[
              { value: '', label: 'All Status' },
              { value: 'Active', label: 'Active' },
              { value: 'Completed', label: 'Completed' },
            ]}
            size="sm"
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-muted mb-1">Rule ID</label>
          <input
            type="text"
            value={ruleIdFilter}
            onChange={(e) => setRuleIdFilter(e.target.value)}
            placeholder="Filter Rule ID..."
            className="px-2.5 py-1.5 text-xs rounded border border-border bg-background text-text w-36"
          />
        </div>
        </div>
      </div>

      {ruleSummary.length > 0 && (
        <div className="bg-card border border-border rounded-xl p-4 space-y-2">
          <div className="text-xs font-bold text-text">Rule ID Count Summary (Most Ignored First)</div>
          <div className="flex flex-wrap gap-2">
            {ruleSummary.map(([rule, count]) => {
              const active = ruleIdFilter.trim().toLowerCase() === rule.toLowerCase()
              return (
                <button
                  key={rule}
                  type="button"
                  onClick={() => setRuleIdFilter(active ? '' : rule)}
                  className={`px-2.5 py-1 rounded-lg border text-xs font-mono flex items-center gap-2 transition-colors ${active
                    ? 'bg-primary text-white border-primary'
                    : 'bg-background border-border text-text hover:bg-muted/30'
                    }`}
                >
                  <span>{rule}</span>
                  <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${active ? 'bg-white/20 text-white' : 'bg-muted/40 text-muted'}`}>
                    {count}
                  </span>
                </button>
              )
            })}
          </div>
        </div>
      )}

      <div className="bg-card border border-border rounded-xl overflow-hidden flex-1 min-h-0 flex flex-col">
        <div className="overflow-auto flex-1">
          {loading ? (
            <div className="text-xs text-muted py-12 text-center">Loading ignored issues...</div>
          ) : filteredItems.length === 0 ? (
            <div className="text-xs text-muted py-12 text-center">
              No ignored issues found for the selected filters.
            </div>
          ) : (
            <table className="w-full text-xs border-collapse">
              <thead className="sticky top-0 z-10 bg-card">
                <tr className="bg-muted/30 border-b border-border">
                  <th className="px-3 py-2.5 text-left font-semibold text-text">ISBN</th>
                  <th className="px-3 py-2.5 text-left font-semibold text-text">Title</th>
                  <th className="px-3 py-2.5 text-left font-semibold text-text">Stage</th>
                  <th className="px-3 py-2.5 text-left font-semibold text-text">Status</th>
                  <th className="px-3 py-2.5 text-left font-semibold text-text">Rule ID</th>
                  <th className="px-3 py-2.5 text-left font-semibold text-text">File</th>
                  <th className="px-3 py-2.5 text-center font-semibold text-text">Line</th>
                  <th className="px-3 py-2.5 text-left font-semibold text-text">Snippet</th>
                  <th className="px-3 py-2.5 text-left font-semibold text-text">Reason</th>
                </tr>
              </thead>
              <tbody>
                {filteredItems.map((item, idx) => (
                  <tr key={idx} className="border-b border-border/60 hover:bg-muted/10">
                    <td className="px-3 py-2 whitespace-nowrap">{item.isbn || '-'}</td>
                    <td className="px-3 py-2 max-w-[220px] truncate" title={item.title || ''}>
                      {item.title || '-'}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">{item.stage || '-'}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{item.status || '-'}</td>
                    <td className="px-3 py-2 font-mono whitespace-nowrap">{item.rule_id || '-'}</td>
                    <td className="px-3 py-2 max-w-[200px] truncate" title={item.file_name || ''}>
                      {item.file_name || '-'}
                    </td>
                    <td className="px-3 py-2 text-center">{item.line_number ?? '-'}</td>
                    <td className="px-3 py-2 max-w-[200px] truncate font-mono" title={item.snippet || ''}>
                      {item.snippet || '-'}
                    </td>
                    <td className="px-3 py-2">{item.reason || '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}
