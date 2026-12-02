import type { CERule, CERuleSetting, CERuleSettings, CESeverity, IARow } from "@/types/api";

export const CE_SEVERITIES: CESeverity[] = ["Critical", "Major", "Minor", "Informational"];

/** An IA row that carries the checklist rule and option it implies. */
export interface CELinkedRow extends IARow {
  ce_rule_no?: number | null;
  ce_option?: number | null;
}

export interface DerivedOption {
  option: number | string;
  from: string;
}

/**
 * Options implied by ticked IA rows (mirrors ce_rules.derive_from_ia_rows on the
 * backend): the first ticked row wins, and a rule with two different options
 * ticked is reported as a conflict.
 */
export function deriveFromRows(rows: CELinkedRow[]): {
  derived: Record<number, DerivedOption>;
  conflicts: number[];
} {
  const derived: Record<number, DerivedOption> = {};
  const conflicts: number[] = [];
  for (const row of rows) {
    if (!row.ce_rule_no || !row.ce_option) continue;
    const existing = derived[row.ce_rule_no];
    if (existing) {
      if (existing.option !== row.ce_option && !conflicts.includes(row.ce_rule_no)) {
        conflicts.push(row.ce_rule_no);
      }
      continue;
    }
    derived[row.ce_rule_no] = {
      option: row.ce_option,
      from: `${row.element}: ${row.pattern}`,
    };
  }
  return { derived, conflicts };
}

export interface ResolvedRule {
  enabled: boolean;
  option: number | string;
  severity: CESeverity;
  fromIaRow: string | null;
  custom_template?: string;
}

/** Catalog default, then IA-row option (if any), then the stylesheet's explicit setting. */
export function resolveRule(
  rule: CERule,
  derived?: Record<number, DerivedOption>,
  settings?: CERuleSettings,
): ResolvedRule {
  const explicit = settings?.[String(rule.sno)] ?? {};
  const fromRow = derived?.[rule.sno];
  return {
    enabled: explicit.enabled ?? rule.default_enabled ?? true,
    option: explicit.option ?? fromRow?.option ?? 1,
    severity: explicit.severity ?? rule.severity,
    fromIaRow: explicit.option === undefined && fromRow ? fromRow.from : null,
    custom_template: explicit.custom_template,
  };
}

/** Store only what differs from the inherited value, so the stylesheet stays small. */
export function updateSetting(
  settings: CERuleSettings,
  rule: CERule,
  derived: Record<number, DerivedOption> | undefined,
  field: keyof CERuleSetting,
  value: boolean | number | string,
): CERuleSettings {
  const inherited: Record<string, unknown> = {
    enabled: rule.default_enabled ?? true,
    option: derived?.[rule.sno]?.option ?? 1,
    severity: rule.severity,
  };
  const key = String(rule.sno);
  const next: CERuleSetting = { ...(settings[key] ?? {}) };
  if (inherited[field] === value) {
    delete (next as Record<string, unknown>)[field];
  } else {
    (next as Record<string, unknown>)[field] = value;
  }
  // Choosing an option on a house-style rule that is off by default switches it on.
  if (field === "option" && rule.default_enabled === false && next.enabled === undefined) {
    next.enabled = true;
  }
  const out = { ...settings };
  if (Object.keys(next).length === 0) delete out[key];
  else out[key] = next;
  return out;
}

export interface HouseStylePreset {
  id: string;
  name: string;
  badge: string;
  description: string;
  rules: Record<number, { option?: number | string; severity?: CESeverity; enabled?: boolean }>;
}

export const HOUSE_STYLE_PRESETS: HouseStylePreset[] = [
  {
    id: "springer",
    name: "Springer July 2026",
    badge: "Springer Publishing Company",
    description: "Closed %, closed °C, nonpossessive eponyms (R124), editorial red flags (R125), person-first (R96), generic terms (R46)",
    rules: {
      6: { option: 1, enabled: true }, // 25% closed
      5: { option: 2, enabled: true }, // 25°C closed
      14: { option: 1, enabled: true }, // 10–15 closed en-dash
      13: { option: 3, enabled: true }, // numerals throughout
      17: { option: 2, enabled: true }, // October 10, 2026
      19: { option: 1, enabled: true }, // 3:30 p.m.
      35: { option: 1, enabled: true }, // e.g., & vs.
      46: { option: 2, enabled: true }, // generic terms over brands
      96: { option: 1, enabled: true }, // person-first / words to avoid
      112: { option: 1, enabled: true }, // future to present tense
      124: { option: 1, enabled: true }, // nonpossessive medical eponyms
      125: { option: 1, enabled: true }, // editorial red flags & permissions
      128: { option: 1, enabled: true }, // 21st century
      133: { option: 1, enabled: true }, // 6 mg/hr
    },
  },
  {
    id: "chicago",
    name: "Chicago (CMOS)",
    badge: "Chicago Manual of Style (US)",
    description: "Words 0–99, US dates, closed range en dashes, 'percent' in prose, dotted a.m./p.m.",
    rules: {
      6: { option: 3 }, // 25 percent
      5: { option: 1 }, // 25 °C
      14: { option: 1 }, // 10–15 closed en-dash
      13: { option: 1 }, // spell out small numbers (CMOS: zero to one hundred)
      17: { option: 2 }, // October 10, 2026
      19: { option: 1 }, // 3:30 p.m.
      35: { option: 1 }, // e.g., & vs.
    },
  },
  {
    id: "ama",
    name: "AMA 11th Edition",
    badge: "AMA 11th Edition (Medical)",
    description: "Numerals for all quantities, metric SI units, closed 25%, closed 25°C, undotted pm",
    rules: {
      6: { option: 1 }, // 25% closed
      5: { option: 2 }, // 25°C closed
      14: { option: 2 }, // 10 to 15
      13: { option: 2 }, // Numerals for all
      17: { option: 2 }, // October 10, 2026
      19: { option: 3 }, // 3:30 PM / 3:30 pm
      35: { option: 1 }, // e.g.,
      117: { option: 1 }, // run-in lists (a), (b)
      142: { option: 1 }, // P value: italic capital P
      143: { option: 1 }, // mm Hg spaced
    },
  },
  {
    id: "oxford",
    name: "Oxford / Cambridge (UK)",
    badge: "Oxford University Press (UK)",
    description: "Two-word 'per cent', UK dates (10 October 2026), spaced en dashes, undotted 'vs'",
    rules: {
      6: { option: 4 }, // 25 per cent
      5: { option: 1 }, // 25 °C
      14: { option: 4 }, // 10 – 15 spaced
      13: { option: 1 }, // 0–9 spelled
      17: { option: 1 }, // 10 October 2026
      19: { option: 3 }, // 3:30 pm
      35: { option: 2 }, // e.g. & vs
    },
  },
  {
    id: "apa",
    name: "APA 7th Edition",
    badge: "APA 7th Edition",
    description: "Closed %, words 0–9, numerals 10+, US dates, dotted a.m./p.m., e.g., with comma",
    rules: {
      6: { option: 1 }, // 25%
      5: { option: 1 }, // 25 °C
      14: { option: 1 }, // 10–15
      13: { option: 1 }, // 0–9 spelled
      17: { option: 2 }, // October 10, 2026
      19: { option: 1 }, // 3:30 p.m.
      35: { option: 1 }, // e.g.,
      117: { option: 1 }, // run-in lists (a), (b)
      142: { option: 2 }, // p value: italic lower case p
    },
  },
  {
    id: "nature",
    name: "Nature / Springer",
    badge: "Nature Publishing Group",
    description: "Closed %, spaced °C, closed en-dashes, numerals throughout, UK dates, 24-hour time",
    rules: {
      6: { option: 1 }, // 25%
      5: { option: 1 }, // 25 °C
      14: { option: 1 }, // 10–15
      13: { option: 2 }, // numerals throughout
      17: { option: 1 }, // 10 October 2026
      19: { option: 2 }, // 15:30 24h
      35: { option: 1 }, // e.g.,
    },
  },
];
