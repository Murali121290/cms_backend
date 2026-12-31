/**
 * One rule for a chapter's track, the same as the backend (stage_service.chapter_track):
 *   "Ch 01 - Sample" / "Book - Sample" / "Sample 01" → sample (checked first)
 *   "Design" → design · "Cover" → cover · a name with the word "art" → art · "CE support" → support · Inputs → intake
 *   everything else → manuscript
 */
export type ChapterTrack = 'manuscript' | 'art' | 'design' | 'cover' | 'sample' | 'support' | 'intake'

const SAMPLE_RE = /(^sample\b|-\s*sample$)/i

export function isSampleChapter(name: string | null | undefined): boolean {
  return SAMPLE_RE.test((name || '').trim())
}

export function chapterTrack(name: string | null | undefined): ChapterTrack {
  const low = (name || '').trim().toLowerCase()
  if (low === 'inputs' || /^inputs(?:\s+b\d+|\s*·\s*batch\s*\d+)$/.test(low)) return 'intake'
  if (isSampleChapter(low)) return 'sample'
  if (low === 'design') return 'design'
  if (low === 'cover') return 'cover'
  if (low === 'ce support') return 'support'
  if (/\bart\b/.test(low)) return 'art'
  return 'manuscript'
}

/** The manuscript chapter an Art / Sample item belongs to: "Ch 1 - Sample" → "01", "Book - Sample" → "Book". */
export function linkedChapter(name: string | null | undefined): string | null {
  const s = (name || '').trim()
  const m = /^ch\s*0*(\d+)\b/i.exec(s)
  if (m) return m[1].padStart(2, '0')
  const fb = /^(fm|bm)\b/i.exec(s)
  if (fb) return fb[1].toUpperCase()
  return /^book\b/i.test(s) ? 'Book' : null
}

/** "01" / "1" → "Ch 01 - Sample"; "FM" / "BM" → "FM - Sample" / "BM - Sample"; "Book" / "" → "Book - Sample". */
export function sampleLabel(chapter: string | null | undefined): string {
  const s = (chapter || '').trim()
  if (!s || /^book$/i.test(s)) return 'Book - Sample'
  if (/^(fm|bm)$/i.test(s)) return `${s.toUpperCase()} - Sample`
  const digits = s.replace(/\D/g, '')
  return digits ? `Ch ${digits.padStart(2, '0')} - Sample` : 'Book - Sample'
}

/** "WF-M · BK1 · v1" → true: a project's private copy made when stages were added / removed after approval. */
export function isProjectCopyWorkflow(name: string | null | undefined): boolean {
  return /\s·\s.+\s·\sv\d+$/.test((name || '').trim())
}

/** Display name of a workflow: a project copy shows as "<base> (edited)". */
export function workflowDisplayName(name: string | null | undefined): string {
  const s = (name || '').trim()
  if (!isProjectCopyWorkflow(s)) return s
  return `${s.split(' · ')[0]} (edited)`
}
