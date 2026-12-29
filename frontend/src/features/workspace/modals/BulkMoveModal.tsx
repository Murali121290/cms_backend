import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { chaptersApi } from "@/api/chapters";
import { getApiErrorMessage } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { MoveCheckModal } from "@/components/projectForms/MoveCheckModal";
import { WsModal as Modal } from "../components/WsModal";
import { cn } from "@/utils/cn";

import { workspaceApi } from "../api";
import type { BulkAction, BulkRequest, WorkspaceItem } from "../types";
import { chapterOf, type NameOf } from "../utils/items";

const field = "flex flex-col gap-1.5 text-[13px] font-semibold text-text";
const input = "rounded-lg border border-border bg-card px-2.5 py-2 text-sm font-normal";
const splitEmails = (s: string) => s.split(/[,;\s]+/).map((x) => x.trim()).filter(Boolean);
const validEmail = (e: string) => e.includes("@") && !e.includes("{") && !e.includes("}");

interface Props {
  items: WorkspaceItem[];
  nameOf: NameOf;
  isEligible?: (action: BulkAction, item: WorkspaceItem) => boolean;
  onConfirm: (extra: Partial<BulkRequest>) => void;
  onClose: () => void;
}

/**
 * Move to next stage, step ① Instructions & queries for the chapters (skipped when there is nothing to read
 * or answer), then step ② the hand-off mail draft. Chapters still blocked can be left out ("Continue with N ready").
 */
export function BulkMoveModal(props: Props) {
  const { items, isEligible, onClose } = props;
  const [cleared, setCleared] = useState<number[] | null>(null);
  const movable = items.filter((i) => (isEligible ? isEligible("move_next", i) : i.custody_status === "qa_approved"));
  if (cleared === null && movable.length) {
    return (
      <MoveCheckModal
        items={movable.map((i) => ({ id: i.id, project: i.project, chapter: i.chapters, stageName: i.stage_name, title: chapterOf(i), requireAck: Boolean(i.direct_move), nextStage: i.next_stage }))}
        onClose={onClose}
        onContinue={setCleared}
      />
    );
  }
  const shown = cleared ? items.filter((i) => cleared.includes(i.id) || !movable.includes(i)) : items;
  return <MoveMailModal {...props} items={shown} />;
}

/**
 * Group "Move to next stage" with the hand-off email the user can edit before sending
 * (To / Cc / Subject / Body + shipment notes; defaults from the client's stage-transition settings).
 * Without a valid To address it warns and offers to move without an email.
 */
function MoveMailModal({ items, nameOf, isEligible, onConfirm, onClose }: Props) {
  const movable = items.filter((i) => (isEligible ? isEligible("move_next", i) : i.custody_status === "qa_approved"));
  // One stage at a time: each stage has its own next stage and its own hand-off email template.
  const stageCounts = useMemo(() => {
    const m = new Map<string, number>();
    movable.forEach((i) => m.set(i.stage_name, (m.get(i.stage_name) ?? 0) + 1));
    return [...m.entries()];
  }, [movable]);
  const [stagePick, setStagePick] = useState<string | null>(stageCounts.length === 1 ? stageCounts[0][0] : null);
  const go = movable.filter((i) => i.stage_name === stagePick);
  const skip = items.filter((i) => !movable.includes(i));
  const chapterIds = useMemo(() => go.map((i) => i.chapter_id).filter((x): x is number => typeof x === "number"), [go]);
  const stage = go[0]?.stage_name ?? "";
  const config = useQuery({
    queryKey: ["workspace-move-config", stage, chapterIds],
    queryFn: () => chaptersApi.getBulkTransitionConfig({ stage_name: stage, chapter_ids: chapterIds }),
    enabled: chapterIds.length > 0,
    staleTime: 0,
  });

  // Next stage a Corrections stage? One count per chapter (saved; the PM applies the new TAT in Planning).
  const firstId = go[0]?.id;
  const corrInfo = useQuery({
    queryKey: ["workspace-move-preview", firstId],
    queryFn: () => workspaceApi.moveNextPreview(firstId as number),
    enabled: firstId != null,
    staleTime: 0,
  });
  const needsCount = Boolean(corrInfo.data?.corrections_required);
  const defaultCount = String(corrInfo.data?.corrections_estimate ?? 250);
  const [counts, setCounts] = useState<Record<number, string>>({});
  const countOf = (id: number) => counts[id] ?? defaultCount;
  const countsOk = !needsCount || go.every((i) => /^\d+$/.test(countOf(i.id).trim()));
  const corrections = needsCount ? Object.fromEntries(go.map((i) => [i.id, Number(countOf(i.id))])) : undefined;

  const [sendEmail, setSendEmail] = useState(true);
  const [to, setTo] = useState("");
  const [cc, setCc] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [notes, setNotes] = useState("");
  const [warnNoOwner, setWarnNoOwner] = useState(false);

  // Fill the editable fields once the defaults arrive.
  useEffect(() => {
    const c = config.data;
    if (!c) return;
    setTo((c.to ?? []).join(", "));
    setCc((c.cc ?? []).join(", "));
    setSubject(c.subject ?? "");
    setBody(c.body ?? "");
  }, [config.data]);

  const previews = config.data?.chapters ?? config.data?.preview_items ?? [];
  const nextById = new Map(previews.map((p) => [p.chapter_id, p]));
  const validTo = splitEmails(to).filter(validEmail);
  const n = go.length;
  // One chapter (chapter page / task card): show what the single hand-off dialog showed — late warning, final stage.
  const one = n === 1 ? corrInfo.data : undefined;
  const final = n === 1 && (corrInfo.data ? !corrInfo.data.next_stage : !go[0]?.next_stage);
  const lateDays = one?.late_days ?? 0;

  const confirm = (withEmail: boolean) => {
    const task_ids = go.map((i) => i.id); // only this stage's chapters
    if (!withEmail) {
      onConfirm({ notify: false, task_ids, ...(corrections ? { corrections } : {}) });
      return;
    }
    onConfirm({
      task_ids,
      notify: true,
      ...(corrections ? { corrections } : {}),
      email: { to: splitEmails(to), cc: splitEmails(cc), subject: subject.trim(), body, shipment_notes: notes.trim() || null },
    });
  };

  const submit = () => {
    if (sendEmail && validTo.length === 0) {
      setWarnNoOwner(true);
      return;
    }
    confirm(sendEmail);
  };

  if (!stagePick) {
    return (
      <Modal
        isOpen
        onClose={onClose}
        size="md"
        title="Move one stage at a time"
        description={`The selected chapters are in ${stageCounts.length} stages`}
        footer={<div className="flex w-full justify-end"><Button variant="ghost" onClick={onClose}>Cancel</Button></div>}
      >
        <div className="flex flex-col gap-2">
          <p className="text-sm text-text">Each stage moves to its own next stage with its own hand-off email. Pick the stage to move now:</p>
          {stageCounts.map(([s, n]) => (
            <button
              key={s}
              type="button"
              onClick={() => setStagePick(s)}
              className="flex items-center justify-between rounded-lg border border-border px-3 py-2 text-left text-sm hover:border-primary hover:bg-primary/5"
            >
              <b className="text-text">{s}</b>
              <span className="text-muted">{n} chapter{n === 1 ? "" : "s"} →</span>
            </button>
          ))}
        </div>
      </Modal>
    );
  }

  if (warnNoOwner) {
    return (
      <Modal
        isOpen
        onClose={() => setWarnNoOwner(false)}
        size="md"
        title="No next stage owner configured"
        description="Group move · hand-off email"
        footer={
          <div className="flex w-full justify-end gap-2">
            <Button variant="ghost" onClick={() => setWarnNoOwner(false)}>Back to edit</Button>
            <Button onClick={() => confirm(false)}>Move without email</Button>
          </div>
        }
      >
        <p className="text-sm text-text">
          There is no valid “To” address for the hand-off email — the next stage has no owner email set up. You can add an address,
          or move the {n === 1 ? "chapter" : `${n} chapters`} now without sending an email.
        </p>
      </Modal>
    );
  }

  return (
    <Modal
      isOpen
      onClose={onClose}
      size="2xl"
      title={final ? `Complete “${chapterOf(go[0])}” in ${stagePick}?` : `Move ${n} chapter${n === 1 ? "" : "s"} from ${stagePick} to the next stage`}
      description={stageCounts.length > 1
        ? `${stageCounts.length - 1} other stage${stageCounts.length > 2 ? "s" : ""} in your selection stay selected — move them next`
        : "They arrive in the next stage as Unassigned · stage owner only"}
      footer={
        <div className="flex w-full items-center justify-end gap-2">
          {sendEmail && config.isSuccess && validTo.length === 0 && <span className="mr-auto text-xs text-amber-700">No “To” address yet</span>}
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button disabled={!n || (sendEmail && config.isLoading) || corrInfo.isLoading || !countsOk} onClick={submit}>
            {final ? "Mark complete" : `Move ${n} chapter${n === 1 ? "" : "s"}`}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3.5">
        <div className="overflow-hidden rounded-lg border border-border">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border bg-surface text-muted">
              <tr><th className="px-3 py-2">Chapter</th><th className="px-3 py-2">Worker / QA</th><th className="px-3 py-2">Next stage</th><th className="px-3 py-2">Next due</th>{needsCount && <th className="px-3 py-2">Corrections</th>}</tr>
            </thead>
            <tbody className="divide-y divide-border">
              {go.map((i) => {
                const p = i.chapter_id != null ? nextById.get(i.chapter_id) : undefined;
                return (
                  <tr key={i.id}>
                    <td className="px-3 py-1.5 font-semibold text-text">{chapterOf(i)}</td>
                    <td className="px-3 py-1.5 text-muted">{nameOf(i.assignee_name)}{i.qa_assignee ? ` / ${nameOf(i.qa_assignee)}` : ""}</td>
                    <td className="px-3 py-1.5">{p ? p.next_stage ?? "Final stage (complete)" : i.next_stage ?? "—"}</td>
                    <td className="px-3 py-1.5 text-muted">{p?.next_stage_due_date ?? "—"}</td>
                    {needsCount && (
                      <td className="px-3 py-1">
                        <input
                          aria-label={`Corrections for ${chapterOf(i)}`}
                          inputMode="numeric"
                          value={countOf(i.id)}
                          onChange={(e) => setCounts((c) => ({ ...c, [i.id]: e.target.value.replace(/[^0-9]/g, "") }))}
                          className={cn(input, "w-20 py-1", !/^\d+$/.test(countOf(i.id)) && "border-red-400")}
                        />
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {lateDays > 0 && (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200" data-testid="move-late-note">
            This stage finished <b>{lateDays} day{lateDays > 1 ? "s" : ""} late</b>. Later due dates for this chapter will shift by {lateDays} day{lateDays > 1 ? "s" : ""}.
          </p>
        )}
        {needsCount && (
          <p className="rounded-lg bg-orange-50 px-3 py-2 text-xs text-orange-900 dark:bg-orange-950/30 dark:text-orange-200" data-testid="bulk-corrections-note">
            {corrInfo.data?.next_stage} is planned on the number of corrections. Enter each chapter&apos;s count — the planned dates stay as approved;
            the PM sees the new TAT on the Planning page and applies it with Adjust Planning.
          </p>
        )}
        {skip.length > 0 && (
          <p className="text-xs text-muted">{skip.length} selected chapter{skip.length > 1 ? "s" : ""} skipped — not QA-approved yet: {skip.map((i) => chapterOf(i)).join(", ")}.</p>
        )}

        <label className="flex items-center gap-2 text-sm font-semibold text-text">
          <input type="checkbox" checked={sendEmail} onChange={(e) => setSendEmail(e.target.checked)} className="size-4 accent-primary" />
          Send the hand-off email
          {config.data?.has_config && <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 text-[10px] text-emerald-700">Configured via Database</span>}
        </label>

        {sendEmail && (
          <div className="flex flex-col gap-3 rounded-xl border border-border bg-surface/40 p-3">
            {config.isLoading && <p className="text-xs text-muted">Loading the email template…</p>}
            {config.isError && <p className="text-xs text-red-600">{getApiErrorMessage(config.error, "Couldn't load the email template — fill it in below.")}</p>}
            {config.isSuccess && !config.data?.has_config && (
              <p className="text-xs text-muted">No email template is set up for this client and stage — write the email below, or untick “Send”.</p>
            )}
            <label className={field}>
              To
              <input value={to} onChange={(e) => setTo(e.target.value)} placeholder="name@example.com, …" className={cn(input, validTo.length === 0 && config.isSuccess && "border-amber-400")} />
            </label>
            <label className={field}>
              Cc
              <input value={cc} onChange={(e) => setCc(e.target.value)} placeholder="optional" className={input} />
            </label>
            <label className={field}>
              Subject
              <input value={subject} maxLength={500} onChange={(e) => setSubject(e.target.value)} className={input} />
            </label>
            <label className={field}>
              <span>Body <span className="font-normal text-muted">— the chapter table is added where {"{chapter_table}"} is</span></span>
              <textarea rows={7} value={body} maxLength={20000} onChange={(e) => setBody(e.target.value)} className={cn(input, "font-mono text-[12.5px]")} />
            </label>
            <label className={field}>
              <span>Shipment notes <span className="font-normal text-muted">— optional</span></span>
              <input value={notes} maxLength={500} onChange={(e) => setNotes(e.target.value)} placeholder="e.g. Batch 01, dispatched via FTP" className={input} />
            </label>
          </div>
        )}
      </div>
    </Modal>
  );
}
