import { describe, expect, it, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { Castoff, castoffSummary, type CastoffData } from './Castoff'
import { emptyBook, type Book } from './BookDetails'

const data = (over: Partial<CastoffData> = {}): CastoffData => ({
  spec: {},
  logged: 1,
  rows: [{ n: 1, title: 'One', msp: 30, refs: 0, tables: 0, item1: 0, item2: 0, figs: 2, images: 3, typed: 2, R: 11, R_all: 11.5 }],
  totals: { msp: 30, refs: 0, tables: 0, item1: 0, item2: 0, figs: 2, images: 3, typed: 2 },
  pages: { I5: 11, I6: 11, I8: 11, I11: 1 },
  pages_all_images: { I5: 11.5, I6: 11.5, I8: 11.5, I11: 1.5 },
  untyped: 1,
  status: 'over',
  under_share: 0.1,
  estimate: null,
  calc: { 'MS LOG': { I8: 11 } },
  ...over,
})
const EST = { '7 X 10': { msp_pp: 2, refs_pp: 35, tables_pp: 2, figs_pp: 2, text: '2 MSP · 35 refs' } }

function Harness({ onShow = () => {}, setBookSpy = (_: Book) => {} }: { onShow?: (c: string) => void; setBookSpy?: (b: Book) => void }) {
  const [book, setBook] = useState<Book>({ ...emptyBook(), trim: '7 X 10', budget: '10', chapters: '1' })
  const [d, setD] = useState(data())
  return (
    <Castoff
      chapters={[{ n: 1 }]}
      book={book}
      setBook={(b) => {
        setBook(b)
        setBookSpy(b)
      }}
      data={d}
      setData={setD}
      estimates={EST}
      onShow={onShow}
    />
  )
}

afterEach(() => vi.restoreAllMocks())

describe('Castoff', () => {
  it('shows status, untyped-art warning and jumps to MS LOG', () => {
    const onShow = vi.fn()
    render(<Harness onShow={onShow} />)
    expect(screen.getByTestId('castoff-status').textContent).toMatch(/Over budget by 1\.00/)
    expect(screen.getByTestId('castoff-untyped').textContent).toMatch(/1 figure image\(s\) have no art type/)
    fireEvent.click(screen.getByText('Show in MS LOG'))
    expect(onShow).toHaveBeenCalledWith('I8')
  })

  it('applies the Instructions tab estimates and recalculates through /castoff', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify(data({ status: 'within', pages: { I5: 9, I6: 9, I8: 9.5, I11: -0.5 } })), { status: 200 }),
    )
    const spy = vi.fn()
    render(<Harness setBookSpy={spy} />)
    fireEvent.click(screen.getByText(/Use the Instructions tab estimates/))
    expect(spy).toHaveBeenLastCalledWith(expect.objectContaining({ msp_pp: '2', refs_pp: '35', tables_pp: '2', figs_pp: '2' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/v2/ec-tool/castoff', expect.objectContaining({ method: 'POST' })))
    const body = JSON.parse((fetchMock.mock.calls[0][1] as RequestInit).body as string)
    expect(body.book.msp_pp).toBe('2')
    await waitFor(() => expect(screen.getByTestId('castoff-status').textContent).toBe('Within budget'))
  })

  it('summary line for step 4', () => {
    expect(castoffSummary(data(), '10')).toBe('Cast-off: estimated 11 pages vs 10 budgeted (difference +1.00) — over budget — alert your team')
    expect(castoffSummary(data({ status: 'error', pages: { I5: '#DIV/0!', I6: '#DIV/0!', I8: '#DIV/0!', I11: '#DIV/0!' } }), '')).toMatch(/#DIV\/0!/)
  })
})
