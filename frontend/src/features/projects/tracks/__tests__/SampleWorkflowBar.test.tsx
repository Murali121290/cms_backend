import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { SampleWorkflowBar } from '../SampleWorkflowBar'
import { WorkflowTrackConfigurator } from '@/components/projects/WorkflowTrackConfigurator'
import type { Chapter } from '@/api/chapters'

const ch = (id: number, chapters: string, workflow: string) => ({ id, chapters, workflow }) as unknown as Chapter
const OPTIONS = [{ name: 'SPC-SAMPLE', stages: ['A', 'B'] }, { name: 'SPC-Design Sample', stages: ['C'] }]

describe('SampleWorkflowBar', () => {
  it('switches between sample workflows and moves an unplanned sample to another one', () => {
    const onSelect = vi.fn()
    const onChange = vi.fn()
    render(<SampleWorkflowBar
      groups={['SPC-Design Sample', 'SPC-SAMPLE']}
      active="SPC-SAMPLE"
      onSelect={onSelect}
      samples={[ch(1, 'Ch 03 - Sample', 'SPC-SAMPLE'), ch(2, 'FM - Sample', 'SPC-Design Sample')]}
      planned={new Set(['Ch 03 - Sample'])}
      options={OPTIONS}
      saving={false}
      onChangeWorkflow={onChange}
    />)
    fireEvent.click(screen.getByRole('button', { name: /SPC-Design Sample/ }))
    expect(onSelect).toHaveBeenCalledWith('SPC-Design Sample')
    // planned samples can't be moved here; unplanned ones can
    expect(screen.queryByLabelText('Workflow for Ch 03 - Sample')).toBeNull()
    fireEvent.change(screen.getByLabelText('Workflow for FM - Sample'), { target: { value: 'SPC-SAMPLE' } })
    expect(onChange).toHaveBeenCalledWith('SPC-SAMPLE', ['FM - Sample'])
    expect(screen.getByText('Front matter')).toBeInTheDocument()
  })

  it('warns while a sample has no workflow', () => {
    render(<SampleWorkflowBar groups={['']} active="" onSelect={() => {}} samples={[ch(1, 'Ch 01 - Sample', '')]}
      planned={new Set()} options={OPTIONS} saving={false} onChangeWorkflow={() => {}} />)
    expect(screen.getByText(/Choose the Sample workflow for Ch 01 - Sample/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /No workflow yet/ })).toBeInTheDocument()
  })
})

describe('Step A · Sample row', () => {
  const base = {
    selectedDivisionCode: 'SPC', workflowNames: ['WF-M'],
    designWfEnabled: false, onDesignEnabledChange: () => {}, designWfName: '', onDesignWfNameChange: () => {},
    msWfEnabled: true, onMsEnabledChange: () => {}, msWfName: 'WF-M', onMsWfNameChange: () => {},
    artWfEnabled: false, onArtEnabledChange: () => {}, artWfName: '', onArtWfNameChange: () => {},
  }

  it('is hidden without samples', () => {
    render(<WorkflowTrackConfigurator {...base} />)
    expect(screen.queryByTestId('sample-track')).toBeNull()
  })

  it('lists only the sample workflows, nothing pre-selected, and says to choose', () => {
    const onPick = vi.fn()
    render(<WorkflowTrackConfigurator {...base} sampleWorkflowNames={['SPC-SAMPLE', 'SPC-Design Sample']}
      sampleWfName="" onSampleWfNameChange={onPick} />)
    expect(screen.getByTestId('sample-track')).toBeInTheDocument()
    expect(screen.getByText(/Optional — samples without a workflow stay unplanned/)).toBeInTheDocument()
    const select = screen.getByLabelText('Sample Workflow') as HTMLSelectElement
    expect(Array.from(select.options).map(o => o.value)).toEqual(expect.arrayContaining(['SPC-SAMPLE', 'SPC-Design Sample']))
    expect(Array.from(select.options).map(o => o.value)).not.toContain('WF-M')
    fireEvent.change(select, { target: { value: 'SPC-SAMPLE' } })
    expect(onPick).toHaveBeenCalledWith('SPC-SAMPLE')
  })
})
