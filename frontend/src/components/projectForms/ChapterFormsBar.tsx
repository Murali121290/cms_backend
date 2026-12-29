import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'

import { projectFormsApi } from '@/api/projectForms'
import { Button } from '@/components/ui/Button'

import { WorkPanelModal } from './WorkPanelModal'

interface Props {
  /** Project code (or id). */
  project: string | number
  projectId: number
  clientId?: string
  chapter: string
  stageName: string
  /** The viewer works this chapter: open the form by itself while something waits for them. */
  autoOpen?: boolean
}

/** Chapter page strip: this chapter's instructions + queries at its stage, one click to the form. */
export function ChapterFormsBar({ project, projectId, clientId, chapter, stageName, autoOpen }: Props) {
  const [open, setOpen] = useState(false)
  const { data } = useQuery({
    queryKey: ['work-panel', String(project), chapter, stageName, ''],
    queryFn: () => projectFormsApi.workPanel(project, chapter, stageName),
    retry: false,
  })
  const shown = useRef(false)
  useEffect(() => {
    if (autoOpen && data?.gate.blocked && !shown.current) {
      shown.current = true
      setOpen(true)
    }
  }, [autoOpen, data])
  if (!data?.form_stage) return null

  const base = clientId ? `/clients/${clientId}/projects/${projectId}/forms` : `/projects/${projectId}/forms`
  const acks = data.gate.pending_acks
  const openQs = data.gate.open_queries
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-xs">
        <b className="text-sm">{data.label} · {data.form_stage_label ?? data.form_stage}</b>
        <span className="rounded-full bg-accent px-2 py-0.5 font-semibold">
          📋 {data.instructions.length} instruction{data.instructions.length === 1 ? '' : 's'}
          {acks ? <span className="ml-1 text-red-600">· {acks} to acknowledge</span> : data.instructions.length ? ' ✓' : ''}
        </span>
        <span className="rounded-full bg-accent px-2 py-0.5 font-semibold">
          ❓ {data.incoming.length} quer{data.incoming.length === 1 ? 'y' : 'ies'} to this stage
          {openQs ? <span className="ml-1 text-amber-700">· {openQs} open</span> : ''}
        </span>
        {data.raised.length > 0 && <span className="text-muted">{data.raised.length} raised by this stage</span>}
        <span className="ml-auto flex flex-wrap items-center gap-2">
          <Button size="sm" variant={data.gate.blocked ? 'primary' : 'outline'} onClick={() => setOpen(true)}>
            Instructions &amp; queries{data.gate.blocked ? ' ⚠' : ''}
          </Button>
          <Link className="text-primary underline" to={`${base}?tab=instructions`}>Instruction Sheet</Link>
          <Link className="text-primary underline" to={`${base}?tab=queries`}>Query Form</Link>
        </span>
      </div>
      {open && <WorkPanelModal open onClose={() => setOpen(false)} project={project} chapter={chapter} stageName={stageName} />}
    </>
  )
}
