import React from 'react'
import { Select } from '@/components/ui/Select'

export type TrackKey = 'design' | 'manuscript' | 'art'

export interface WorkflowTrackConfiguratorProps {
  selectedDivisionCode: string
  workflowNames: string[]
  isWeeklyMode?: boolean
  designWfEnabled: boolean
  onDesignEnabledChange: (enabled: boolean) => void
  designWfName: string
  onDesignWfNameChange: (name: string) => void
  msWfEnabled: boolean
  onMsEnabledChange: (enabled: boolean) => void
  msWfName: string
  onMsWfNameChange: (name: string) => void
  artWfEnabled: boolean
  onArtEnabledChange: (enabled: boolean) => void
  artWfName: string
  onArtWfNameChange: (name: string) => void
  errorMessage?: string
  renderTrackExtras?: (track: TrackKey, workflowName: string) => React.ReactNode
  /** Sample track (Planning › Step A when the project has samples): only this client's Track = Sample workflows.
   *  Nothing is pre-selected — the PM must choose. Omit to hide the row. */
  sampleWorkflowNames?: string[]
  sampleWfName?: string
  onSampleWfNameChange?: (name: string) => void
  renderSampleExtras?: (workflowName: string) => React.ReactNode
}

/** Workflows whose name says the track (e.g. "SPC-Art" for Art) first; every workflow stays available. */
export function trackWorkflowOptions(names: string[], track: 'design' | 'art') {
  const word = track === 'art' ? /\bart\b/i : /\bdesign\b/i
  const first = names.filter(n => word.test(n))
  return [...first, ...names.filter(n => !word.test(n))].map(n => ({ value: n, label: n }))
}

export function WorkflowTrackConfigurator({
  selectedDivisionCode,
  workflowNames,
  isWeeklyMode = false,
  designWfEnabled,
  onDesignEnabledChange,
  designWfName,
  onDesignWfNameChange,
  msWfEnabled,
  onMsEnabledChange,
  msWfName,
  onMsWfNameChange,
  artWfEnabled,
  onArtEnabledChange,
  artWfName,
  onArtWfNameChange,
  errorMessage,
  renderTrackExtras,
  sampleWorkflowNames,
  sampleWfName = '',
  onSampleWfNameChange,
  renderSampleExtras,
}: WorkflowTrackConfiguratorProps) {
  return (
    <div className="space-y-4">
      <p className="text-xs text-muted">
        Configure separate workflows and due dates for each file track (Design, Manuscript, Art). Toggle tracks as needed.
      </p>

      {!selectedDivisionCode ? (
        <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
          Select a client above to view workflows mapped to that client.
        </p>
      ) : workflowNames.length === 0 ? (
        <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
          No workflows are mapped to client division <span className="font-semibold">{selectedDivisionCode}</span>. Map workflows in Settings &rarr; Workflow Management.
        </p>
      ) : null}

      {/* Design Track */}
      {!isWeeklyMode && (
        <div className={`p-4 rounded-xl border transition-all ${designWfEnabled ? 'bg-accent/10 border-primary/20' : 'bg-surface border-border opacity-70'}`}>
          <div className="flex items-center justify-between mb-3">
            <label className="flex items-center gap-2 font-semibold text-sm text-text cursor-pointer">
              <input
                type="checkbox"
                checked={designWfEnabled}
                onChange={() => onDesignEnabledChange(!designWfEnabled)}
                className="rounded border-border bg-surface text-primary focus:ring-primary/20"
              />
              🎨 Design Track Workflow
            </label>
            {designWfEnabled && (
              <span className="text-[10px] px-2 py-0.5 rounded-full bg-primary/10 text-primary font-bold uppercase">Design</span>
            )}
          </div>

          {designWfEnabled && (
            <div className="space-y-3">
              <Select
                label="Design Workflow"
                value={designWfName}
                onChange={e => onDesignWfNameChange(e.target.value)}
                options={trackWorkflowOptions(workflowNames, 'design')}
                placeholder="Select Design Workflow"
              />
              {designWfName && renderTrackExtras?.('design', designWfName)}
            </div>
          )}
        </div>
      )}

      {/* Manuscript Track */}
      <div className={`p-4 rounded-xl border transition-all ${msWfEnabled ? 'bg-accent/10 border-primary/20' : 'bg-surface border-border opacity-70'}`}>
        <div className="flex items-center justify-between mb-3">
          <label className="flex items-center gap-2 font-semibold text-sm text-text cursor-pointer">
            <input
              type="checkbox"
              checked={msWfEnabled}
              onChange={() => onMsEnabledChange(!msWfEnabled)}
              className="rounded border-border bg-surface text-primary focus:ring-primary/20"
            />
            📚 Manuscript Track Workflow
          </label>
          {msWfEnabled && (
            <span className="text-[10px] px-2 py-0.5 rounded-full bg-primary/10 text-primary font-bold uppercase">Manuscript</span>
          )}
        </div>

        {msWfEnabled && (
          <div className="space-y-3">
            <Select
              label="Manuscript Workflow"
              value={msWfName}
              onChange={e => onMsWfNameChange(e.target.value)}
              options={workflowNames.map(n => ({ value: n, label: n }))}
              placeholder="Select Manuscript Workflow"
            />
            {msWfName && renderTrackExtras?.('manuscript', msWfName)}
          </div>
        )}
      </div>

      {/* Art Track */}
      {!isWeeklyMode && (
        <div className={`p-4 rounded-xl border transition-all ${artWfEnabled ? 'bg-accent/10 border-primary/20' : 'bg-surface border-border opacity-70'}`}>
          <div className="flex items-center justify-between mb-3">
            <label className="flex items-center gap-2 font-semibold text-sm text-text cursor-pointer">
              <input
                type="checkbox"
                checked={artWfEnabled}
                onChange={() => onArtEnabledChange(!artWfEnabled)}
                className="rounded border-border bg-surface text-primary focus:ring-primary/20"
              />
              📐 Art Track Workflow
            </label>
            {artWfEnabled && (
              <span className="text-[10px] px-2 py-0.5 rounded-full bg-primary/10 text-primary font-bold uppercase">Art</span>
            )}
          </div>

          {artWfEnabled && (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-4">
                <Select
                  label="Art Workflow"
                  value={artWfName}
                  onChange={e => onArtWfNameChange(e.target.value)}
                  options={trackWorkflowOptions(workflowNames, 'art')}
                  placeholder="Select Art Workflow"
                />
              </div>
              {artWfName && renderTrackExtras?.('art', artWfName)}
            </div>
          )}
        </div>
      )}

      {/* Sample Track */}
      {sampleWorkflowNames && (
        <div className="p-4 rounded-xl border transition-all bg-violet-50/40 border-violet-200" data-testid="sample-track">
          <div className="flex items-center justify-between mb-3">
            <span className="font-semibold text-sm text-text">🧪 Sample Track Workflow</span>
            <span className="text-[10px] px-2 py-0.5 rounded-full bg-violet-100 text-violet-700 font-bold uppercase">Sample</span>
          </div>
          {sampleWorkflowNames.length === 0 ? (
            <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
              This client has no sample workflow yet. Create one in Settings &rarr; Workflow Management with Track = Sample.
            </p>
          ) : (
            <div className="space-y-3">
              <Select
                label="Sample Workflow"
                value={sampleWfName}
                onChange={e => onSampleWfNameChange?.(e.target.value)}
                options={sampleWorkflowNames.map(n => ({ value: n, label: n }))}
                placeholder="Choose sample workflow"
              />
              {!sampleWfName && (
                <p className="text-xs text-red-600">Choose the Sample workflow — Apply and Approve stay blocked until then.</p>
              )}
              {sampleWfName && renderSampleExtras?.(sampleWfName)}
            </div>
          )}
        </div>
      )}

      {errorMessage && <p className="text-xs text-danger">{errorMessage}</p>}
    </div>
  )
}
