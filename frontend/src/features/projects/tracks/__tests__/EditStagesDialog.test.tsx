import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { EditStagesDialog } from '../EditStagesDialog'

function open(allStageNames: string[]) {
  render(<EditStagesDialog
    open onClose={() => {}} projectId={1} track="manuscript"
    stages={['Job Initiation', 'Copyediting', 'Indexing']}
    allStageNames={allStageNames}
    stageScopeLabel="Springer's workflows"
    chapters={['01']}
    onDone={() => {}}
  />)
}

describe('EditStagesDialog · add stage picker', () => {
  it('lists only the given (client) stages, minus those already in the track, and filters as you type', () => {
    open(['Job Initiation', 'SPC-Fact Check', 'SPC-Design Sample', 'SPC-Alt Text'])
    const list = screen.getByRole('listbox', { name: 'New stage' })
    expect(within(list).getAllByRole('option').map(o => o.textContent)).toEqual(['SPC-Alt Text', 'SPC-Design Sample', 'SPC-Fact Check'])
    expect(screen.getByText(/3 of 3 stages from Springer's workflows/)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Find a stage'), { target: { value: 'fact' } })
    expect(within(list).getAllByRole('option').map(o => o.textContent)).toEqual(['SPC-Fact Check'])
    fireEvent.click(within(list).getByRole('option', { name: 'SPC-Fact Check' }))
    expect(within(list).getByRole('option', { name: 'SPC-Fact Check' })).toHaveAttribute('aria-selected', 'true')

    fireEvent.change(screen.getByLabelText('Find a stage'), { target: { value: 'zzz' } })
    expect(screen.getByText('No stage matches.')).toBeInTheDocument()
  })
})

describe('EditStagesDialog · reopen completed chapters', () => {
  it('offers to reopen completed chapters only when adding after the last stage', () => {
    open(['SPC-Fact Check'])
    expect(screen.queryByText(/Reopen completed chapters/)).not.toBeInTheDocument()   // opens after Copyediting
    fireEvent.click(screen.getByRole('button', { name: 'Add a stage after Indexing' }))
    expect(screen.getByText(/Reopen completed chapters/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Add a stage after Copyediting' }))
    expect(screen.queryByText(/Reopen completed chapters/)).not.toBeInTheDocument()
  })
})

describe('EditStagesDialog · repeat a stage', () => {
  it('↻ adds the next round of the stage, with a note', () => {
    open(['SPC-Fact Check', 'Copyediting · Round 2'])
    // rounds are not offered in the list
    expect(screen.queryByRole('option', { name: 'Copyediting · Round 2' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Repeat Copyediting' }))
    const note = screen.getByTestId('repeat-note')
    expect(note).toHaveTextContent('adds Copyediting · Round 2 after Copyediting')
  })
})
