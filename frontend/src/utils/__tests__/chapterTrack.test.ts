import { describe, expect, it } from 'vitest'
import {
  chapterTrack, isProjectCopyWorkflow, isSampleChapter, linkedChapter, sampleLabel, workflowDisplayName,
} from '../chapterTrack'

describe('chapterTrack', () => {
  it('classifies samples first, then design / art / manuscript', () => {
    expect(chapterTrack('Ch 01 - Sample')).toBe('sample')
    expect(chapterTrack('Book - Sample')).toBe('sample')
    expect(chapterTrack('Sample 01')).toBe('sample')
    expect(chapterTrack('Ch 01 - Art')).toBe('art')
    expect(chapterTrack('Design')).toBe('design')
    expect(chapterTrack('CE support')).toBe('support')
    expect(chapterTrack('Inputs')).toBe('intake')
    expect(chapterTrack('01')).toBe('manuscript')
    // "Sampled" or a title with "sample" in the middle is not a sample
    expect(isSampleChapter('Sampled data')).toBe(false)
    expect(isSampleChapter('Ch 01 - Sample text 2')).toBe(false)
  })

  it('links art and samples to their chapter', () => {
    expect(linkedChapter('Ch 1 - Sample')).toBe('01')
    expect(linkedChapter('Ch 12 - Art')).toBe('12')
    expect(linkedChapter('Book - Sample')).toBe('Book')
    expect(linkedChapter('Design')).toBeNull()
    expect(linkedChapter('FM - Sample')).toBe('FM')
    expect(linkedChapter('BM - Sample')).toBe('BM')
  })

  it('builds the sample name', () => {
    expect(sampleLabel('1')).toBe('Ch 01 - Sample')
    expect(sampleLabel('12')).toBe('Ch 12 - Sample')
    expect(sampleLabel('Book')).toBe('Book - Sample')
    expect(sampleLabel('')).toBe('Book - Sample')
    expect(sampleLabel('FM')).toBe('FM - Sample')
    expect(sampleLabel('bm')).toBe('BM - Sample')
    expect(chapterTrack('FM - Sample')).toBe('sample')
  })

  it('shows a project copy of a workflow as "(edited)"', () => {
    expect(isProjectCopyWorkflow('SPC-Full-Book · Blakey_190874 · v2')).toBe(true)
    expect(isProjectCopyWorkflow('SPC-Full-Book')).toBe(false)
    expect(workflowDisplayName('SPC-Full-Book · Blakey_190874 · v2')).toBe('SPC-Full-Book (edited)')
    expect(workflowDisplayName('SPC-Full-Book')).toBe('SPC-Full-Book')
  })
})
