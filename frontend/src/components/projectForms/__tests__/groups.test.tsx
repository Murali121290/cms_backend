/** @vitest-environment jsdom */
/** The forms list each project's own stage groups ("Track › Group"); without them, the old fixed list. */
import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { GroupOptions, buildGroups } from '../groups'
import type { FormGroups } from '@/api/projectForms'

const DATA: FormGroups = {
  project_code: 'BEP1', legacy: false, all: 'All stages', workflows: ['MS', 'ART', 'DES'],
  groups: [
    { key: 'Language Editing', label: 'Manuscript › Language Editing', track: 'manuscript', stages: ['CE-Cleanup'], workflows: ['MS'] },
    { key: 'Index', label: 'Manuscript › Index', track: 'manuscript', stages: ['Indexing'], workflows: ['MS'] },
    { key: 'Art', label: 'Art › Art', track: 'art', stages: ['Art Assessment'], workflows: ['ART'] },
    { key: 'Cover', label: 'Design › Cover', track: 'design', stages: ['Cover design'], workflows: ['DES'] },
    { key: 'PM', label: 'PM', track: 'pm', stages: ['AU Review'], workflows: [] },
  ],
  legacy_map: { 'Language editing': ['Language Editing'], Digital: ['All stages'], Design: ['Cover'] },
}

describe('project stage groups', () => {
  it('labels, hints and old names', () => {
    const pg = buildGroups(DATA)
    expect(pg.legacy).toBe(false)
    expect(pg.sheet).toEqual(['All stages', 'Language Editing', 'Index', 'Art', 'Cover', 'PM'])
    expect(pg.label('Cover')).toBe('Design › Cover')
    expect(pg.hint('Language Editing')).toBe('CE-Cleanup')
    expect(pg.fromLegacy('Language editing')).toBe('Language Editing')
    expect(pg.fromLegacy('Digital')).toBe('All stages')
    expect(pg.fromLegacy('Revise2')).toBe('All stages')          // not in this project
  })

  it('no data → the old fixed list', () => {
    const pg = buildGroups(null)
    expect(pg.legacy).toBe(true)
    expect(pg.forms[0]).toBe('Manuscript Analysis')
    expect(pg.fromLegacy('Revise2')).toBe('Revise2')
  })

  it('dropdown groups options under Manuscript / Art / Design / PM', () => {
    const { container } = render(<select><GroupOptions pg={buildGroups(DATA)} withAll current="Old stage" /></select>)
    expect([...container.querySelectorAll('optgroup')].map(o => o.label)).toEqual(['Manuscript', 'Art', 'Design', 'PM'])
    const opts = [...container.querySelectorAll('option')].map(o => o.textContent)
    expect(opts.slice(0, 2)).toEqual(['All stages', 'Old stage'])            // an unconverted value still shows
    expect(opts).toContain('Manuscript › Language Editing')
    expect(container.querySelector('option[value="Art"]')?.getAttribute('title')).toBe('Art Assessment')
  })
})
