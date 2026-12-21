/**
 * Instruction Sheet / Query Form stages. Same list and order as app/domains/project_forms/stages.py.
 */
export const ALL_STAGES = 'All stages'
export const FORM_STAGES = [
  'Manuscript Analysis', 'Art', 'Design', 'Preediting', 'Language editing', 'First Proof',
  'Revise1', 'Revise2', 'Index', 'Digital', 'PM',
] as const
export const SHEET_STAGES: string[] = [ALL_STAGES, ...FORM_STAGES]

const SHORT: Record<string, string> = { [ALL_STAGES]: 'All', 'Manuscript Analysis': 'MA', 'Language editing': 'LE', 'First Proof': '1st Proof' }
export const shortStage = (s: string) => SHORT[s] ?? s

export const QUERY_STATUS_LABEL: Record<string, string> = {
  Open: 'Open', Answered: 'Answered', WithPM: 'With PM', Sent: 'Sent to customer', Resolved: 'Resolved',
}

/** PRJ123 - CH 01 / PRJ123 - CH 01 - Art / PRJ123 - Design (same as the backend's chapter_label). */
export function chapterLabel(code: string, chapter: string): string {
  const c = (chapter || '').trim()
  const art = /^ch\s*(\d+)\s*-\s*art$/i.exec(c)
  if (art) return `${code} - CH ${art[1].padStart(2, '0')} - Art`
  if (/^\d+$/.test(c)) return `${code} - CH ${c.padStart(2, '0')}`
  return `${code} - ${c}`
}

/** "All", "" → null; "1, 02 3" → ["01", "02", "03"]. */
export function parseChapters(v: string): string[] | null {
  const t = (v || '').trim()
  if (!t || /^all$/i.test(t)) return null
  const out = t.split(/[,\s]+/).filter(Boolean).map(x => (/^\d+$/.test(x) ? x.padStart(2, '0') : x))
  return out.length ? out : null
}

const GUESS: [RegExp, string][] = [
  [/\b(epub|alt.?text|vst|accessib|wcag)/i, 'Digital'],
  [/\bindex/i, 'Index'],
  [/\b(art|figure|photo|redraw|image|illustration)/i, 'Art'],
  [/\bproof/i, 'First Proof'],
  [/\b(reference|citation|numbering)/i, 'Preediting'],
  [/\b(spelling|copyedit|style|grammar|hyphen)/i, 'Language editing'],
  [/\b(design|trim|cover|colou?r)/i, 'Design'],
  [/\b(schedule|due|status report|invoice|deadline)/i, 'PM'],
]

/** Stage a line of a client email most likely concerns; anything general → All stages. */
export function guessStage(line: string): string {
  for (const [re, s] of GUESS) if (re.test(line)) return s
  return ALL_STAGES
}

/** Client email → instruction lines (greetings and sign-offs dropped). */
export function splitEmail(text: string): string[] {
  return (text || '')
    .split(/\n+/)
    .map(t => t.trim().replace(/^[-*•\d.)\s]+/, '').trim())
    .filter(t => t && !/^(hi|hello|dear|thanks|thank you|regards|best|cheers)\b/i.test(t))
}

/** Stage checklist for a PO that says nothing: short questions with quick picks per stage. */
export const STAGE_CHECKLIST: Record<string, [string, string[] | null][]> = {
  [ALL_STAGES]: [['Who should all queries go to?', ['PM only, never the author directly', 'PM, cc the client PM']], ['Notes for every stage', null]],
  PM: [['Schedule / key dates', null], ['Status report: to whom, how often', ['Weekly to client PM', 'Biweekly']], ['Client approvals needed', ['Sample pages', 'Design', 'Castoff']]],
  'Manuscript Analysis': [['Files expected (chapters, FM/BM, to come)', null], ['Check for', ['Missing figure call-outs', 'Missing references', 'Permissions']]],
  Art: [['Figure count / source', null], ['Treatment', ['Redraw all line art', 'Size & crop only', 'Art is final, no changes']], ['Colour', ['4c', '2c', '1c']]],
  Design: [['Design', ['Pickup previous edition', 'New design', 'Use client template']], ['Trim', ['8.5 x 11', '8.375 x 10.875', '6 x 9']], ['Cover by', ['Client', 'S4C']]],
  Preediting: [['Reference style', ['APA 7', 'AMA 11', 'Chicago 17', 'Vancouver']], ['Numbering', ['Double-number figures, tables, boxes', 'Single numbering']]],
  'Language editing': [['Copyedit level', ['Light', 'Medium', 'Heavy']], ['Style guide / spelling', ['US spelling', 'UK spelling', 'Client style sheet attached']], ['Special terms', null]],
  'First Proof': [['Proof format / delivery', ['PDF by email', 'Via client portal', 'PDF with line numbers']], ['Who reviews proofs', ['Author', 'Client PM', 'Author + client PM']]],
  Revise1: [['Corrections come from', ['Author', 'Client', 'Author + client']]],
  Revise2: [['Final checks', ['Check all corrections carried', 'Confirm page count']]],
  Index: [['Index by / type', ['Compositor, standard', 'Author supplies', 'Follow previous edition index']], ['Length / density', null]],
  Digital: [['Formats', ['ePub3', 'ePub3 + VST', 'PDF only']], ['Accessibility', ['WCAG 2.1 AA + alt text', 'Alt text by client', 'No alt text']]],
}

/** Checklist answers → instruction rows ("Reference style: AMA 11"); unanswered questions are skipped. */
export function checklistRows(answers: Record<string, string>): { form_stage: string; text: string }[] {
  const rows: { form_stage: string; text: string }[] = []
  for (const [stage, qs] of Object.entries(STAGE_CHECKLIST)) {
    qs.forEach(([q], i) => {
      const a = (answers[`${stage}|${i}`] || '').trim()
      if (a) rows.push({ form_stage: stage, text: `${q.replace(/\?$/, '')}: ${a}` })
    })
  }
  return rows
}
