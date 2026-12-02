import { DELETE_REPLACEMENT, isDeleteReplacement } from "@/features/technicalReview/deleteToken";
import React, { useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  CheckCircle2,
  Eye,
  Zap,
  Sparkles,
} from "lucide-react";

// Inspector sections: "IA Rule / Suggestion" box,
// Style Tip + "Checklist R… options" list, and Live Diff Preview.
// Hidden on request to keep the inspector compact and uncluttered.
const SHOW_IA_RULE_GUIDANCE = false;
const SHOW_CHECKLIST_OPTIONS = false;
const SHOW_LIVE_DIFF_PREVIEW = false;

export interface FindReplaceMasterCardProps {
  activeOccurrence: any | null;
  totalFindings: number;
  selectedIndex: number;
  onSelectIndex: (idx: number) => void;
  actionType: "fix" | "highlight";
  onActionTypeChange: (action: "fix" | "highlight") => void;
  customReplacement: string;
  onCustomReplacementChange: (val: string) => void;
  onReplaceAndNext: (rep: string, asTrackChanges: boolean) => void;
  onHighlightAndNext: () => void;
  onSkipNext: () => void;
  onBatchFixRule?: (ruleId: string, replacement: string) => void;
  onFilterByRule?: (ruleKey: string) => void;
  isFilteredByRule?: boolean;
  onOpenInlinePopover?: (idx: number) => void;
}

export function FindReplaceMasterCard({
  activeOccurrence,
  totalFindings,
  selectedIndex,
  onSelectIndex,
  actionType,
  onActionTypeChange,
  customReplacement,
  onCustomReplacementChange,
  onReplaceAndNext,
  onHighlightAndNext,
  onSkipNext,
  onBatchFixRule,
  onFilterByRule,
  isFilteredByRule = false,
  onOpenInlinePopover,
}: FindReplaceMasterCardProps) {
  const [replaceSuccess, setReplaceSuccess] = useState<string | null>(null);

  const surface = activeOccurrence?.surface || "";
  const suggestion = activeOccurrence?.suggestion || activeOccurrence?.replacement || "";
  // The selected option deletes the text (empty replacement, e.g. a removed ®)
  const optionDeletes =
    activeOccurrence?.ce_status === "error" && activeOccurrence?.suggestion === "" && !activeOccurrence?.replacement;
  const defaultReplacement = optionDeletes
    ? DELETE_REPLACEMENT
    : activeOccurrence?.replacement || activeOccurrence?.suggestion || "";
  const effectiveReplacement =
    customReplacement !== "" ? customReplacement : defaultReplacement;
  const ruleLabel = activeOccurrence?.rule_label || activeOccurrence?.rule_id || "Technical Rule";
  const ruleId = activeOccurrence?.rule_id || "";
  const category = (activeOccurrence?.category || "te_point").toLowerCase();
  const paraIndex = activeOccurrence?.para_index ?? null;
  const replacementOptions: string[] = activeOccurrence?.replacement_options || [];
  const iaElement = activeOccurrence?.ia_element || null;
  const iaSubtype = activeOccurrence?.ia_subtype || null;
  const iaPattern = activeOccurrence?.ia_pattern || null;
  // CE checklist link (CE_rules_tool_input.xlsx): rule number, severity, and the
  // workbook's three options with the literal text each would produce here.
  const ceRuleNo: number | null = activeOccurrence?.ce_rule_no ?? null;
  const ceSeverity: string = activeOccurrence?.ce_severity || "";
  const ceOptions: string[] = activeOccurrence?.ce_options || [];
  const ceOptionReplacements: Record<string, string | null> = activeOccurrence?.option_replacements || {};

  const handleApplyFix = () => {
    onReplaceAndNext(effectiveReplacement, true);
    setReplaceSuccess("Replaced with track changes!");
    setTimeout(() => setReplaceSuccess(null), 2000);
  };

  const handleApplyHighlight = () => {
    onHighlightAndNext();
    setReplaceSuccess("Highlighted in document!");
    setTimeout(() => setReplaceSuccess(null), 2000);
  };

  if (!activeOccurrence) {
    return (
      <div className="bg-white border border-slate-200 rounded-xl p-8 text-center text-xs text-slate-400 shadow-sm">
        No active occurrence selected.
      </div>
    );
  }

  return (
    <div className="bg-white border-1.5 border-slate-300 hover:border-slate-400 rounded-xl shadow-sm hover:shadow transition-all flex flex-col overflow-hidden">
      {/* 1. Header & Integrated Stepper */}
      <div className="px-3.5 py-2.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <button
            type="button"
            onClick={() => onFilterByRule?.(ruleLabel || ruleId)}
            className={`text-[10px] font-black uppercase tracking-wider px-2 py-0.5 rounded-sm truncate max-w-[150px] transition-all cursor-pointer border ${
              isFilteredByRule
                ? "bg-amber-100 text-amber-900 border-amber-400 ring-1 ring-amber-400 shadow-2xs"
                : "bg-slate-200 hover:bg-slate-300 text-slate-800 border-slate-300"
            }`}
            title={isFilteredByRule ? "Active filter — click to show all rules" : `Filter occurrences for "${ruleLabel}"`}
          >
            {ruleLabel}
          </button>
          <span
            className={`text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded-xs shrink-0 ${
              category === "te_point"
                ? "bg-sky-100 text-sky-800 border border-sky-200"
                : "bg-purple-100 text-purple-800 border border-purple-200"
            }`}
          >
            {category === "te_point" ? "TE Point" : "Mechanical"}
          </span>
          {ceRuleNo !== null && (
            <button
              type="button"
              onClick={() => onFilterByRule?.(`R${ceRuleNo}`)}
              className={`text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded-xs shrink-0 border transition-all cursor-pointer ${
                isFilteredByRule
                  ? "bg-amber-100 text-amber-900 border-amber-400 ring-1 ring-amber-400"
                  : "bg-slate-100 hover:bg-slate-200 text-slate-700 border-slate-200"
              }`}
              title={isFilteredByRule ? `Filtered by R${ceRuleNo} — click to clear` : `Filter by R${ceRuleNo}`}
            >
              R{ceRuleNo}
            </button>
          )}
          {ceSeverity && (
            <span
              className={`text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded-xs shrink-0 border ${
                ceSeverity === "Critical"
                  ? "bg-rose-50 text-rose-800 border-rose-200"
                  : ceSeverity === "Major"
                    ? "bg-amber-50 text-amber-800 border-amber-200"
                    : ceSeverity === "Minor"
                      ? "bg-sky-50 text-sky-800 border-sky-200"
                      : "bg-slate-50 text-slate-600 border-slate-200"
              }`}
            >
              {ceSeverity}
            </span>
          )}
          {paraIndex !== null && (
            <span className="text-[10px] font-medium text-slate-400 shrink-0">
              Para {paraIndex}
            </span>
          )}
        </div>

        {totalFindings > 0 && (
          <div className="flex items-center gap-1 shrink-0 bg-white border border-slate-200 px-1.5 py-0.5 rounded-md shadow-2xs">
            <button
              onClick={() => onSelectIndex(Math.max(0, selectedIndex - 1))}
              disabled={selectedIndex === 0}
              className="p-0.5 rounded hover:bg-slate-100 disabled:opacity-30 text-slate-600 transition-colors cursor-pointer"
              title="Previous occurrence (Key: K or ↑)"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
            </button>
            <span className="text-[11px] font-mono font-bold text-slate-700 px-1">
              {selectedIndex + 1} of {totalFindings}
            </span>
            <button
              onClick={() => onSelectIndex(Math.min(totalFindings - 1, selectedIndex + 1))}
              disabled={selectedIndex >= totalFindings - 1}
              className="p-0.5 rounded hover:bg-slate-100 disabled:opacity-30 text-slate-600 transition-colors cursor-pointer"
              title="Next occurrence (Key: J or ↓)"
            >
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* 2. Card Content Body */}
      <div className="p-3.5 space-y-3">
        {/* Section 1: FIND (Matched text + Sentence context) */}
        <div className="space-y-1">
          <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-slate-500">
            <span>1. Find (Surface)</span>
            <div className="flex items-center gap-1.5">
              <span className="font-mono text-rose-700 bg-rose-50 px-1.5 py-0.5 rounded border border-rose-200">
                "{surface}"
              </span>
              {onOpenInlinePopover && (
                <button
                  type="button"
                  onClick={() => onOpenInlinePopover(selectedIndex)}
                  className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-violet-50 text-violet-700 border border-violet-200 hover:bg-violet-100 flex items-center gap-1 cursor-pointer transition-colors"
                  title="Open inline suggestion popover on canvas"
                >
                  <Sparkles className="w-2.5 h-2.5 text-violet-600" />
                  <span>Inline Edit</span>
                </button>
              )}
            </div>
          </div>

          <div className="p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-xs leading-relaxed text-slate-700 font-medium">
            {(() => {
              const text = activeOccurrence.context || "";
              if (!surface) return text;
              try {
                const parts = text.split(new RegExp(`(${surface.replace(/[-/\\^$*+?.()|[\]{}]/g, "\\$&")})`, "i"));
                return parts.map((part: string, i: number) =>
                  part.toLowerCase() === surface.toLowerCase() ? (
                    <mark
                      key={i}
                      className="bg-amber-100 text-amber-900 font-bold px-1 py-0.5 rounded-xs border border-amber-200"
                    >
                      {part}
                    </mark>
                  ) : (
                    part
                  )
                );
              } catch {
                return text;
              }
            })()}
          </div>
        </div>

        {/* Section 2: REPLACE (Field + Live Dropdown Options) */}
        <div className="space-y-2">
          {/* IA Rule & Suggestion Guidance */}
          {SHOW_IA_RULE_GUIDANCE && (iaElement || suggestion) && (
            <div className="p-2.5 bg-sky-50/80 border border-sky-200 rounded-lg text-xs space-y-1.5 shadow-2xs">
              <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-sky-800">
                <span className="flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-sky-600" />
                  {iaElement ? `IA Rule: ${iaElement}${iaSubtype ? ` (${iaSubtype})` : ""}` : "House Style Rule Suggestion"}
                </span>
                {iaPattern && (
                  <span className="font-mono text-sky-900 bg-sky-100 px-1.5 py-0.2 rounded text-[9.5px]">
                    Pattern: {iaPattern}
                  </span>
                )}
              </div>
              {suggestion && (
                <div className="flex items-center gap-2 text-xs pt-0.5">
                  <span className="text-slate-600 font-medium">Suggestion:</span>
                  <span className="font-mono font-bold text-emerald-800 bg-emerald-50 px-2 py-0.5 rounded border border-emerald-200">
                    {suggestion}
                  </span>
                  {effectiveReplacement !== suggestion && (
                    <button
                      type="button"
                      onClick={() => {
                        onCustomReplacementChange(suggestion);
                        onActionTypeChange("fix");
                      }}
                      className="ml-auto text-[10.5px] font-bold text-sky-700 hover:text-sky-900 bg-white hover:bg-sky-50 px-2 py-0.5 rounded border border-sky-200 shadow-2xs transition-colors cursor-pointer"
                    >
                      Use Suggestion
                    </button>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-slate-500">
            <span>2. Replace With</span>
            {defaultReplacement && (
              <button
                type="button"
                onClick={() => {
                  onCustomReplacementChange(defaultReplacement);
                  onActionTypeChange("fix");
                }}
                className="text-[10px] font-bold text-emerald-700 hover:underline bg-emerald-50 px-1.5 py-0.5 rounded-xs cursor-pointer"
              >
                Reset Default: "{defaultReplacement}"
              </button>
            )}
          </div>

          <div className="relative">
            <input
              type="text"
              value={isDeleteReplacement(effectiveReplacement) ? "" : effectiveReplacement}
              onChange={(e) => {
                const val = e.target.value;
                onCustomReplacementChange(val);
                if (val.trim()) {
                  onActionTypeChange("fix");
                }
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  if (actionType === "highlight") {
                    handleApplyHighlight();
                  } else {
                    handleApplyFix();
                  }
                }
              }}
              placeholder={
                isDeleteReplacement(effectiveReplacement)
                  ? "(delete: the text is removed)"
                  : actionType === "highlight"
                  ? "Type replacement or use options below..."
                  : "Enter replacement text..."
              }
              className="w-full px-3 py-2 border border-slate-300 rounded-lg text-xs font-mono font-medium focus:ring-2 focus:ring-sky-500/20 focus:border-sky-500 outline-none bg-white transition-all"
            />
          </div>

          {/* Quick Dropdown / Options Chips (plus "Delete": replace with nothing) */}
          {activeOccurrence && (
            <div className="flex flex-wrap gap-1.5 pt-0.5">
              <span className="text-[10px] font-semibold text-slate-400 self-center">Options:</span>
              {replacementOptions.map((opt, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => {
                    onCustomReplacementChange(opt);
                    onActionTypeChange("fix");
                  }}
                  className={`px-2 py-0.5 rounded text-[10px] font-mono font-semibold transition-colors cursor-pointer border ${
                    effectiveReplacement === opt
                      ? "bg-emerald-100 text-emerald-900 border-emerald-300"
                      : "bg-slate-100 hover:bg-slate-200 text-slate-700 border-slate-200"
                  }`}
                >
                  {opt || "(empty)"}
                </button>
              ))}
              <button
                type="button"
                onClick={() => {
                  onCustomReplacementChange(DELETE_REPLACEMENT);
                  onActionTypeChange("fix");
                }}
                title="Replace with nothing: delete this text"
                className={`px-2 py-0.5 rounded text-[10px] font-semibold transition-colors cursor-pointer border ${
                  isDeleteReplacement(effectiveReplacement)
                    ? "bg-rose-100 text-rose-900 border-rose-300"
                    : "bg-white hover:bg-rose-50 text-rose-700 border-rose-200"
                }`}
              >
                Delete
              </button>
            </div>
          )}

          {SHOW_CHECKLIST_OPTIONS && ceOptions.length > 0 && (
            <div className="space-y-1.5 pt-1">
              {ceRuleNo === 6 && (
                <div className="text-[10px] bg-amber-50 border border-amber-200 text-amber-900 rounded p-1.5 flex items-center gap-1">
                  <span>💡</span>
                  <span><strong>Style Tip:</strong> Use "percent" with numbers (25 percent); use "percentage" for general proportions without numbers.</span>
                </div>
              )}
              {ceRuleNo === 14 && (
                <div className="text-[10px] bg-amber-50 border border-amber-200 text-amber-900 rounded p-1.5 flex items-center gap-1">
                  <span>💡</span>
                  <span><strong>Style Tip:</strong> En dashes (10–15) should not be used if preceded by "from" or "between".</span>
                </div>
              )}
              {ceRuleNo === 35 && (
                <div className="text-[10px] bg-amber-50 border border-amber-200 text-amber-900 rounded p-1.5 flex items-center gap-1">
                  <span>💡</span>
                  <span><strong>Style Tip:</strong> Chicago & APA style require a trailing comma after "e.g.," and "i.e.,".</span>
                </div>
              )}
              <span className="text-[10px] font-semibold text-slate-400 flex items-center gap-1.5">
                Checklist R{ceRuleNo} options{activeOccurrence?.ce_query ? " (author query)" : ""}:
                {activeOccurrence?.ce_status === "error" && !activeOccurrence?.replacement && (
                  <span className="text-[9px] font-bold uppercase text-sky-700 bg-sky-50 border border-sky-200 px-1 rounded">
                    Suggestion — confirm to apply
                  </span>
                )}
              </span>
              {ceOptions.map((text, i) => {
                // Option N of the stylesheet is option_replacements["N"]; null means "leave as is".
                const literal = ceOptionReplacements[String(i + 1)];
                const isQuery = literal === "QUERY";
                const isKeep = literal === null || literal === undefined || literal === surface;
                const usable = typeof literal === "string" && !isQuery && literal !== surface;
                const isDeleteOpt = literal === "";
                const isHouseStyle = Number(activeOccurrence?.ce_option) === i + 1;
                return (
                  <button
                    key={i}
                    type="button"
                    disabled={isQuery}
                    onClick={() => {
                      if (usable) {
                        onCustomReplacementChange(isDeleteOpt ? DELETE_REPLACEMENT : (literal as string));
                        onActionTypeChange("fix");
                      } else if (isKeep) {
                        onCustomReplacementChange(surface);
                        onActionTypeChange("highlight");
                      }
                    }}
                    title={
                      usable ? `Use "${literal}"` : isKeep ? "Leave this occurrence as it is" : "Adds an author query"
                    }
                    className={`block w-full text-left px-2 py-1 rounded text-[10px] border transition-colors ${
                      usable && effectiveReplacement === literal
                        ? "bg-emerald-50 text-emerald-900 border-emerald-300"
                        : !isQuery
                          ? "bg-white hover:bg-slate-50 text-slate-700 border-slate-200 cursor-pointer"
                          : "bg-slate-50 text-slate-400 border-slate-100 cursor-not-allowed"
                    } ${isHouseStyle ? "ring-1 ring-amber-400" : ""}`}
                  >
                    {i + 1}. {text}
                    {usable && !isDeleteOpt && <span className="font-mono font-semibold"> → "{literal}"</span>}
                    {isDeleteOpt && <span className="font-semibold text-rose-700"> → delete</span>}
                    {isKeep && !isQuery && <span className="italic text-slate-500"> (leave as is)</span>}
                    {isQuery && <span className="italic"> (adds an author query)</span>}
                    {isHouseStyle && (
                      <span className="ml-1 text-[9px] font-bold uppercase text-amber-800 bg-amber-50 border border-amber-300 px-1 rounded">
                        House style
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Section 3: Visual Diff Preview */}
        {SHOW_LIVE_DIFF_PREVIEW && (
          <div className="border border-slate-200 rounded-lg overflow-hidden text-xs">
            <div className="bg-slate-50 px-2.5 py-1 border-b border-slate-200 text-[10px] font-bold uppercase tracking-wider text-slate-500 flex justify-between">
              <span>3. Live Diff Preview</span>
              <span>{actionType === "fix" ? "Track Changes" : "Highlight Only"}</span>
            </div>
            <div className="p-2 bg-slate-50/50 font-mono text-[11px] leading-relaxed flex items-center gap-1.5 flex-wrap">
              <span className="bg-rose-100 text-rose-800 px-1.5 py-0.5 rounded line-through">
                {surface}
              </span>
              <span className="text-slate-400">→</span>
              {actionType === "fix" && isDeleteReplacement(effectiveReplacement) ? (
                <span className="bg-rose-100 text-rose-900 font-bold px-1.5 py-0.5 rounded">(deleted)</span>
              ) : actionType === "fix" && effectiveReplacement ? (
                <span className="bg-emerald-100 text-emerald-900 font-bold px-1.5 py-0.5 rounded">
                  {effectiveReplacement}
                </span>
              ) : (
                <span className="bg-amber-100 text-amber-900 font-medium px-1.5 py-0.5 rounded">
                  [Highlight Marker]
                </span>
              )}
            </div>
          </div>
        )}

        {/* Action Resolution Toggle */}
        <div className="space-y-1.5">
          <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
            {SHOW_LIVE_DIFF_PREVIEW ? "4. Action Resolution" : "3. Action Resolution"}
          </span>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => onActionTypeChange("fix")}
              className={`p-2 rounded-lg border text-left transition-all cursor-pointer ${
                actionType === "fix"
                  ? "border-emerald-600 bg-emerald-50/60 shadow-2xs ring-1 ring-emerald-500/20"
                  : "border-slate-200 hover:border-slate-300 bg-white"
              }`}
            >
              <div className="flex items-center gap-1.5 text-xs font-bold text-slate-900 mb-0.5">
                <CheckCircle2
                  className={`w-3.5 h-3.5 ${
                    actionType === "fix" ? "text-emerald-600" : "text-slate-400"
                  }`}
                />
                <span>Track Changes Fix</span>
              </div>
              <div className="text-[10px] text-slate-500">
                Replaces text with revision
              </div>
            </button>

            <button
              type="button"
              onClick={() => onActionTypeChange("highlight")}
              className={`p-2 rounded-lg border text-left transition-all cursor-pointer ${
                actionType === "highlight"
                  ? "border-amber-500 bg-amber-50/60 shadow-2xs ring-1 ring-amber-500/20"
                  : "border-slate-200 hover:border-slate-300 bg-white"
              }`}
            >
              <div className="flex items-center gap-1.5 text-xs font-bold text-slate-900 mb-0.5">
                <Eye
                  className={`w-3.5 h-3.5 ${
                    actionType === "highlight" ? "text-amber-600" : "text-slate-400"
                  }`}
                />
                <span>Highlight Only</span>
              </div>
              <div className="text-[10px] text-slate-500">
                Marks for manual review
              </div>
            </button>
          </div>
        </div>

        {/* Action Buttons */}
        <div className="pt-1 flex flex-col gap-2">
          <div className="flex items-center gap-2">
            {actionType === "fix" ? (
              <button
                type="button"
                onClick={handleApplyFix}
                className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-xs font-bold text-white bg-emerald-600 hover:bg-emerald-700 active:bg-emerald-800 shadow-sm transition-all cursor-pointer"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>Replace &amp; Next</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={handleApplyHighlight}
                className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-xs font-bold text-amber-900 bg-amber-100 hover:bg-amber-200 active:bg-amber-300 border border-amber-300 shadow-2xs transition-all cursor-pointer"
              >
                <Eye className="w-3.5 h-3.5 text-amber-700" />
                <span>Highlight &amp; Next</span>
              </button>
            )}

            <button
              type="button"
              onClick={onSkipNext}
              className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-xs font-bold text-slate-700 bg-slate-100 hover:bg-slate-200 active:bg-slate-300 border border-slate-200 shadow-2xs transition-all cursor-pointer"
            >
              <span>Skip / Next</span>
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Batch Fix Button (Optional) */}
          {onBatchFixRule && ruleId && (
            <button
              type="button"
              onClick={() => onBatchFixRule(ruleId, effectiveReplacement)}
              className="w-full flex items-center justify-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-slate-600 hover:text-slate-900 bg-slate-50 hover:bg-slate-100 border border-dashed border-slate-300 transition-colors cursor-pointer"
            >
              <Zap className="w-3 h-3 text-amber-500" />
              <span>Batch Fix All for "{ruleLabel}"</span>
            </button>
          )}

          {/* Flash Feedback */}
          {replaceSuccess && (
            <div className="flex items-center gap-1.5 text-[11px] font-semibold text-emerald-800 bg-emerald-50 border border-emerald-200 px-2 py-1 rounded-md">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
              <span>{replaceSuccess}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
