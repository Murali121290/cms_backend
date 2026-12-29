/**
 * Instruction Sheet / Query Form stages: the old fixed list (app/domains/project_forms/stages.py). A project with
 * workflow stages uses its own stage groups instead (components/projectForms/groups.tsx, GET /form-groups); these
 * names stay for older projects and as the keys of the email Suggest / checklist, mapped via legacy_map.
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

/** What goes in each stage's box (Paste client email). */
export const STAGE_HINTS: Record<string, string> = {
  [ALL_STAGES]: 'Applies to every team: style, schedule, general notes',
  'Manuscript Analysis': 'Files, chapter count, MS checks',
  Art: 'Figures, sizing, redraws',
  Design: 'Trim, colour, template, cover',
  Preediting: 'References, numbering, styles',
  'Language editing': 'CE level, spelling, house style',
  'First Proof': 'Proof routing, pages',
  Revise1: 'Corrections round 1',
  Revise2: 'Corrections round 2',
  Index: 'Index type, who prepares it',
  Digital: 'ePub, alt text, accessibility',
  PM: 'Dates, contacts, billing',
}

/** "- References: AMA" / "• x" / "1. x" / "2) x" → the text without the list marker. */
export function stripMarker(line: string): string {
  return (line || '').replace(/^\s*(?:[-*•–]+|\d+[.)])\s*/, '').trim()
}

/** Selected email text → clean lines for a stage box (markers stripped, blank lines dropped). */
export function cleanLines(text: string): string[] {
  return (text || '').split(/\n+/).map(stripMarker).filter(Boolean)
}

/**
 * Optional "Suggest stages" for a pasted email: only the instruction lines (bullets / numbered; if the email has
 * none, lines that name a stage) go into the box of the stage they mention. Greetings, names, signatures and
 * automated footers stay in the email. Never adds a line a box already has.
 */
export function suggestFromEmail(text: string, boxes: Record<string, string>, toKey: (stage: string) => string = s => s): { boxes: Record<string, string>; added: number } {
  const raw = (text || '').split(/\n/)
  const bullets = raw.filter(l => /^\s*(?:[-*•–]|\d+[.)])\s+\S/.test(l))
  const pool = bullets.length ? bullets : raw.filter(l => GUESS.some(([re]) => re.test(l)))
  const out = { ...boxes }
  let added = 0
  for (const l of pool) {
    const t = stripMarker(l)
    if (!t) continue
    const stage = toKey(guessStage(t))   // old fixed name → the project's stage group
    const cur = (out[stage] ?? '').split('\n').map(x => x.trim())
    if (cur.includes(t)) continue
    out[stage] = out[stage] ? `${out[stage]}\n${t}` : t
    added += 1
  }
  return { boxes: out, added }
}

/** Stage boxes → draft rows: one per filled box, or one per line when perLine. */
export function boxRows(boxes: Record<string, string>, perLine: boolean, keys: string[] = SHEET_STAGES): { form_stage: string; text: string }[] {
  const out: { form_stage: string; text: string }[] = []
  for (const s of keys) {
    const v = (boxes[s] ?? '').trim()
    if (!v) continue
    if (perLine) cleanLines(v).forEach(t => out.push({ form_stage: s, text: t }))
    else out.push({ form_stage: s, text: v })
  }
  return out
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
