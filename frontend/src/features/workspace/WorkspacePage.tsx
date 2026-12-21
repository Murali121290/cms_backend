import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { Toaster, toast } from "sonner";
import { useQuery } from "@tanstack/react-query";

import { getApiErrorMessage } from "@/api/client";
import { projectFormsApi } from "@/api/projectForms";
import { WorkPanelModal } from "@/components/projectForms/WorkPanelModal";
import { useUsersStore } from "@/stores/usersStore";
import { getUserDisplayName } from "@/utils/userUtils";

import { BulkActionBar } from "./components/BulkActionBar";
import { VisibleSelectableContext } from "./components/SelectionTools";
import { Freshness } from "./components/Header";
import { rankPeople } from "./components/AssigneePicker";
import { ErrorPanel, StatePanel, WorkspaceSkeleton } from "./components/Primitives";
import { COMPLETED_WINDOW_DAYS, TABS, type StatusFilter } from "./constants";
import { useNow } from "./hooks/useNow";
import { useShortcuts } from "./hooks/useShortcuts";
import { useTaskActions } from "./hooks/useTaskActions";
import { dashboardQueryKey, useWorkspaceDashboard } from "./hooks/useWorkspaceDashboard";
import { useWorkspaceUrlState } from "./hooks/useWorkspaceUrlState";
import { ActivityDrawer } from "./modals/ActivityDrawer";
import { BulkConfirmModal, BulkHandbackModal, BulkResultsModal, BulkReworkModal } from "./modals/BulkModals";
import { BulkMoveModal } from "./modals/BulkMoveModal";
import { AssignTaskModal, AssignWorkModal, ChangeQaModal, ConflictModal, HandbackModal, ReviewModal, ShortcutsModal } from "./modals/TaskModals";
import type { BulkAction, BulkRequest, BulkResultItem, CustodyConflict, WorkspaceItem } from "./types";
import { bulkActionsFor } from "./utils/moves";
import { itemsOf } from "./utils/cache";
import { isOpen, toDayKey } from "./utils/dates";
import { exportQueueToExcel } from "./utils/exportQueue";
import { chapterOf, workloadOf, type QueueFilters } from "./utils/items";
import { EmployeeView } from "./views/EmployeeView";
import { LeadView } from "./views/LeadView";
import { WorkspaceUiContext, type WorkspaceUi } from "./WorkspaceContext";

type Dialog =
  | { kind: "assign"; item: WorkspaceItem; worker?: string | null }
  | { kind: "changeQa"; item: WorkspaceItem }
  | { kind: "assignWork"; username: string }
  | { kind: "handback"; item: WorkspaceItem }
  | { kind: "review"; item: WorkspaceItem; preset?: "approve" | "rework" }
  | { kind: "moveNext"; item: WorkspaceItem }
  | { kind: "activity"; item: WorkspaceItem }
  | { kind: "forms"; project: string; chapter: string; stage: string }
  | { kind: "bulkConfirm"; action: BulkAction; ids: number[]; assignee: string | null }
  | { kind: "bulkHandback"; ids: number[] }
  | { kind: "bulkRework"; ids: number[] }
  | { kind: "bulkResults"; results: BulkResultItem[] }
  | { kind: "conflict"; seen: WorkspaceItem; conflict: CustodyConflict }
  | { kind: "help" }
  | null;

export function WorkspacePage() {
  const completedDays = COMPLETED_WINDOW_DAYS;
  const queryKey = useMemo(() => dashboardQueryKey(completedDays), [completedDays]);
  const query = useWorkspaceDashboard(completedDays);
  const url = useWorkspaceUrlState();
  const nowMs = useNow(5000);
  const todayKey = toDayKey(new Date(nowMs));
  const [dialog, setDialog] = useState<Dialog>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  // Chapters the shown table/board lets you tick (for the bar's "Select all N"); display only. Kept in a ref so
  // reporting them never re-renders the page on its own — only while a selection (and so the bar) is showing.
  const visibleRef = useRef<number[]>([]);
  const selectedSize = useRef(0);
  selectedSize.current = selected.size;
  const [, refreshBar] = useReducer((n: number) => n + 1, 0);
  const reportVisible = useCallback((ids: number[]) => {
    const prev = visibleRef.current;
    if (prev.length === ids.length && prev.every((x, i) => x === ids[i])) return;
    visibleRef.current = ids;
    if (selectedSize.current > 0) refreshBar();
  }, []);
  const visibleIds = visibleRef.current;

  const usersByUsername = useUsersStore((s) => s.usersByUsername);
  const fetchUsers = useUsersStore((s) => s.fetchUsers);
  useEffect(() => {
    void fetchUsers();
  }, [fetchUsers]);

  const data = query.data;
  const items = useMemo(() => (data ? itemsOf(data) : []), [data]);
  const viewer = data?.viewer.username ?? "";

  const names = useMemo(() => {
    const m = new Map<string, string>();
    Object.entries(usersByUsername).forEach(([u, rec]) => m.set(u, getUserDisplayName(rec)));
    [data?.teamlead_workspace?.members, data?.manager_workspace?.members].forEach((ms) =>
      ms?.forEach((x) => x.display_name && m.set(x.username, x.display_name)),
    );
    data?.pipeline?.people.forEach((p) => m.set(p.username, p.display_name));
    data?.pipeline?.stages.forEach((s) => s.owner_username && s.owner_name && m.set(s.owner_username, s.owner_name));
    if (data) {
      const v = data.viewer;
      const full = [v.first_name, v.last_name].filter(Boolean).join(" ");
      if (full) m.set(v.username, full);
    }
    return m;
  }, [usersByUsername, data]);
  const nameOf = useCallback((u: string | null | undefined) => (u ? names.get(u) ?? u : "Unassigned"), [names]);

  const stages = useMemo(() => data?.pipeline?.stages ?? [], [data]);
  const manageable = useMemo(() => new Set(stages.filter((s) => s.can_manage).map((s) => s.stage_name)), [stages]);
  const canManage = useCallback(
    (stage: string, item?: { can_manage?: boolean | null }) =>
      typeof item?.can_manage === "boolean" ? item.can_manage : manageable.has(stage),
    [manageable],
  );
  const peopleFor = useCallback(
    (stageNames: string[]) => (data?.pipeline?.people ?? []).filter((p) => p.stage_names.some((s) => stageNames.includes(s))).map((p) => p.username),
    [data],
  );

  // Chapters you're working on whose project instructions / incoming queries still need you: open the
  // Instructions & queries popup for the first one once per visit (a move is refused until they're done).
  const gates = useQuery({ queryKey: ["work-gate-mine"], queryFn: () => projectFormsApi.myGates(), staleTime: 60_000, retry: false });
  const gateShown = useRef(false);
  useEffect(() => {
    const first = gates.data?.items?.find((g) => g.blocked);
    if (!first || gateShown.current || dialog) return;
    gateShown.current = true;
    setDialog({ kind: "forms", project: first.project_code, chapter: first.chapter, stage: first.stage_name });
  }, [gates.data, dialog]);

  const onConflict = useCallback((conflict: CustodyConflict, seen: WorkspaceItem) => setDialog({ kind: "conflict", seen, conflict }), []);
  const actions = useTaskActions({ queryKey, onConflict });

  // Drop selections that are no longer open/manageable after a refetch.
  useEffect(() => {
    setSelected((prev) => {
      if (!prev.size) return prev;
      const ok = new Set(items.filter((i) => isOpen(i) && manageable.has(i.stage_name)).map((i) => i.id));
      const next = new Set([...prev].filter((id) => ok.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [items, manageable]);

  const quickAssign = useCallback(
    async (item: WorkspaceItem, username: string | null) => {
      if ((item.assignee_name ?? null) === username) return;
      // A first assignment needs a QA person too (and the QA can't become the worker): use the full dialog.
      // (Direct-move stages have no QA, so the pick is saved straight away.)
      if (username && !item.direct_move && (item.custody_status === "unassigned" || !item.qa_assignee || item.qa_assignee === username)) {
        setDialog({ kind: "assign", item, worker: username });
        return;
      }
      const prev = item.assignee_name;
      const updated = await actions.assign(item, { assignee: username, notify: true });
      if (!updated) return;
      toast.success(`${chapterOf(item)} ${username ? `assigned to ${nameOf(username)}` : "unassigned"}.`, {
        action: {
          label: "Undo",
          onClick: () => {
            void actions.assign(updated, { assignee: prev, notify: false }).then((r) => r && toast.info("Change undone."));
          },
        },
      });
    },
    [actions, nameOf],
  );

  const ui: WorkspaceUi | null = data
    ? {
        viewer,
        role: data.role,
        todayKey,
        nowMs,
        nameOf,
        items,
        stages,
        canManage,
        peopleFor,
        pending: actions.pending,
        quickAssign: (i, u) => void quickAssign(i, u),
        open: {
          assign: (item) => setDialog({ kind: "assign", item }),
          changeQa: (item) => setDialog({ kind: "changeQa", item }),
          handback: (item) => setDialog({ kind: "handback", item }),
          review: (item, preset) => setDialog({ kind: "review", item, preset }),
          moveNext: (item) => setDialog({ kind: "moveNext", item }),
          activity: (item) => setDialog({ kind: "activity", item }),
          assignWork: (username) => setDialog({ kind: "assignWork", username }),
          forms: (item) => setDialog({ kind: "forms", project: item.project, chapter: item.chapters, stage: item.stage_name }),
        },
      }
    : null;

  const isLead = Boolean(data?.pipeline && (data.role === "teamlead" || data.role === "manager"));
  const stageInfo = useMemo(() => {
    if (!stages.length) return null;
    // Opens on the first stage you manage that has open chapters (owners of many "Project's PM" stages would
    // otherwise land on an empty one); a stage in the URL always wins.
    // Busiest first, so the Schedule / Team tabs name a stage that has work rather than the first one alphabetically.
    const openBy = new Map<string, number>();
    for (const i of data?.pipeline?.items ?? []) if (isOpen(i)) openBy.set(i.stage_name, (openBy.get(i.stage_name) ?? 0) + 1);
    const busiest = [...stages].filter((s) => openBy.has(s.stage_name)).sort((a, b) => (openBy.get(b.stage_name) ?? 0) - (openBy.get(a.stage_name) ?? 0));
    return stages.find((s) => s.stage_name === url.stage)
      ?? busiest.find((s) => s.can_manage)
      ?? busiest[0]
      ?? stages.find((s) => s.can_manage)
      ?? stages[0];
  }, [stages, url.stage, data]);

  useShortcuts(
    {
      "/": (e) => {
        const el = document.getElementById("workspace-search");
        if (el) {
          e.preventDefault();
          el.focus();
        }
      },
      "?": () => setDialog({ kind: "help" }),
      r: () => void query.refetch(),
      Escape: () => setSelected((s) => (s.size ? new Set() : s)),
      ...(isLead
        ? Object.fromEntries(TABS.map((t, i) => [String(i + 1), () => url.update({ tab: t })]))
        : {}),
    },
    Boolean(data),
  );

  const close = () => setDialog(null);
  const selectedItems = items.filter((i) => selected.has(i.id));
  const byId = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);

  const runBulk = async (action: BulkAction, ids: number[], assignee: string | null, extra?: Partial<BulkRequest>) => {
    close();
    const sent = extra?.task_ids ?? ids; // a dialog may narrow the chapters (Move: one stage at a time)
    const res = await actions.bulk({ action, assignee, notify: true, ...extra, task_ids: sent });
    if (!res) return;
    setSelected((prev) => new Set([...prev].filter((id) => !sent.includes(id))));
    setDialog({ kind: "bulkResults", results: res.results });
  };

  const isEligible = (action: BulkAction, item: WorkspaceItem) =>
    bulkActionsFor(item, { viewer, canManage: canManage(item.stage_name, item) }).includes(action);
  const itemsOfIds = (ids: number[]) => ids.map((id) => byId.get(id)).filter((i): i is WorkspaceItem => Boolean(i));
  const onBulkAction = (action: BulkAction, assignee?: string | null) => {
    const ids = [...selected];
    if (action === "handback") setDialog({ kind: "bulkHandback", ids });
    else if (action === "rework") setDialog({ kind: "bulkRework", ids });
    else setDialog({ kind: "bulkConfirm", action, ids, assignee: assignee ?? null });
  };

  const onJump = (status: StatusFilter, _stage: string, patch?: Partial<QueueFilters>) =>
    url.update({ tab: "queue", filters: { status, stage: "current", q: "", ...patch } });

  const renderDialog = () => {
    if (!dialog || !ui) return null;
    switch (dialog.kind) {
      case "assign":
        return (
          <AssignTaskModal
            item={dialog.item}
            initialWorker={dialog.worker}
            people={rankPeople(peopleFor([dialog.item.stage_name]), items)}
            nameOf={nameOf}
            todayKey={todayKey}
            onClose={close}
            onSubmit={async (body) => {
              const item = dialog.item;
              const prev = item.assignee_name;
              close();
              const updated = await actions.assign(item, body);
              if (updated) {
                toast.success(`${chapterOf(item)}: worker ${nameOf(body.assignee)}, QA ${nameOf(body.qa_assignee)}${body.notify ? " · emails sent" : ""}.`, {
                  action: { label: "Undo", onClick: () => void actions.assign(updated, { assignee: prev, notify: false }).then((r) => r && toast.info("Change undone.")) },
                });
              }
            }}
          />
        );
      case "changeQa":
        return (
          <ChangeQaModal
            item={dialog.item}
            people={rankPeople(peopleFor([dialog.item.stage_name]), items)}
            nameOf={nameOf}
            onClose={close}
            onSubmit={async (qa) => {
              const item = dialog.item;
              close();
              const r = await actions.setQa(item, qa);
              if (r) toast.success(`${chapterOf(item)}: QA is now ${nameOf(qa)} · email sent.`);
            }}
          />
        );
      case "assignWork": {
        const person = data?.pipeline?.people.find((p) => p.username === dialog.username);
        const stageNames = person?.stage_names ?? [];
        const inbound = items.filter((i) => i.custody_status === "unassigned" && stageNames.includes(i.stage_name) && canManage(i.stage_name, i));
        return (
          <AssignWorkModal
            username={dialog.username}
            nameOf={nameOf}
            stageNames={stageNames}
            inbound={inbound}
            load={workloadOf(items, dialog.username)}
            todayKey={todayKey}
            qaPeople={rankPeople(peopleFor(stageNames), items)}
            onClose={close}
            onSubmit={async (ids, notify, qa) => {
              const who = dialog.username;
              close();
              const res = await actions.bulk({ action: "assign", task_ids: ids, assignee: who, qa_assignee: qa, notify });
              if (!res) return;
              const ok = res.results.filter((r) => r.status === "ok").length;
              const failed = res.results.length - ok;
              if (failed) toast.warning(`${ok} assigned to ${nameOf(who)}. ${failed} failed — someone else changed them; refresh and retry.`);
              else toast.success(`${ok} chapter${ok === 1 ? "" : "s"} assigned to ${nameOf(who)}${notify ? " · email sent" : ""}.`);
            }}
          />
        );
      }
      case "handback": {
        const owner = stages.find((s) => s.stage_name === dialog.item.stage_name);
        const reviewer = dialog.item.qa_assignee ? nameOf(dialog.item.qa_assignee) : owner?.owner_name ?? owner?.owner_username ?? "the stage owner";
        return (
          <HandbackModal
            item={dialog.item}
            ownerName={reviewer}
            onClose={close}
            onSubmit={async (body) => {
              const item = dialog.item;
              close();
              const r = await actions.handback(item, body);
              if (r) toast.success(`${chapterOf(item)} assigned to QA ${reviewer}.`);
            }}
          />
        );
      }
      case "review":
        return (
          <ReviewModal
            item={dialog.item}
            preset={dialog.preset}
            nameOf={nameOf}
            onClose={close}
            onSubmit={async (body) => {
              const item = dialog.item;
              close();
              const r = await actions.review(item, body);
              if (!r) return;
              if (body.decision === "rework") toast.warning(`${chapterOf(item)} sent back to ${nameOf(item.assignee_name)} with your notes.`);
              else toast.success(`${chapterOf(item)} approved — ready to move to ${item.next_stage ?? "completion"}.`);
            }}
          />
        );
      case "moveNext":
        return (
          // Same dialog + hand-off email (template, chapter table) as a group move.
          <BulkMoveModal
            items={[dialog.item]}
            nameOf={nameOf}
            isEligible={(a, i) => a === "move_next" && i.id === dialog.item.id}
            onClose={close}
            onConfirm={async (extra) => {
              const item = dialog.item;
              close();
              const res = await actions.bulk({ action: "move_next", notify: true, ...extra, task_ids: [item.id] });
              const row = res?.results.find((x) => x.task_id === item.id);
              if (!res) return;
              if (row?.status !== "ok") {
                toast.error(row?.message || `${chapterOf(item)} could not be moved.`);
                return;
              }
              const mailed = extra.notify !== false;
              toast.success(item.next_stage ? `${chapterOf(item)} moved to ${item.next_stage}.${mailed ? " The next stage was emailed." : ""}` : `${chapterOf(item)} marked complete.`);
            }}
          />
        );
      case "forms":
        return <WorkPanelModal open onClose={close} project={dialog.project} chapter={dialog.chapter} stageName={dialog.stage} />;
      case "activity":
        return <ActivityDrawer item={dialog.item} nameOf={nameOf} todayKey={todayKey} onClose={close} />;
      case "bulkConfirm":
        if (dialog.action === "move_next") {
          return (
            <BulkMoveModal
              items={itemsOfIds(dialog.ids)}
              nameOf={nameOf}
              isEligible={isEligible}
              onClose={close}
              onConfirm={(extra) => void runBulk("move_next", dialog.ids, null, extra)}
            />
          );
        }
        return (
          <BulkConfirmModal
            action={dialog.action}
            items={itemsOfIds(dialog.ids)}
            assignee={dialog.assignee}
            assigneeLoad={dialog.assignee ? workloadOf(items, dialog.assignee) : undefined}
            nameOf={nameOf}
            todayKey={todayKey}
            isEligible={isEligible}
            qaPeople={dialog.action === "assign" ? rankPeople(peopleFor([...new Set(itemsOfIds(dialog.ids).map((i) => i.stage_name))]), items) : undefined}
            onClose={close}
            onConfirm={(extra) => void runBulk(dialog.action, dialog.ids, dialog.assignee, extra)}
          />
        );
      case "bulkHandback": {
        const chosen = itemsOfIds(dialog.ids);
        const owners = [...new Set(chosen.map((i) => stages.find((s) => s.stage_name === i.stage_name)?.owner_name).filter(Boolean))];
        return (
          <BulkHandbackModal
            items={chosen}
            ownerName={owners.length === 1 ? String(owners[0]) : "the stage owner"}
            nameOf={nameOf}
            isEligible={isEligible}
            onClose={close}
            onSubmit={(body) => void runBulk("handback", dialog.ids, null, { notes: body.notes, item_notes: body.item_notes, checklist_by_stage: body.checklist_by_stage })}
          />
        );
      }
      case "bulkRework":
        return (
          <BulkReworkModal
            items={itemsOfIds(dialog.ids)}
            nameOf={nameOf}
            isEligible={isEligible}
            onClose={close}
            onSubmit={(notes) => void runBulk("rework", dialog.ids, null, { notes })}
          />
        );
      case "bulkResults":
        return <BulkResultsModal results={dialog.results} byId={byId} onClose={close} onRefresh={() => { close(); void query.refetch(); }} />;
      case "conflict":
        return <ConflictModal seen={dialog.seen} conflict={dialog.conflict} nameOf={nameOf} onClose={close} onRefresh={() => { close(); void query.refetch(); }} />;
      case "help":
        return <ShortcutsModal onClose={close} showTabs={isLead} />;
    }
  };

  let body: JSX.Element;
  if (query.isLoading) body = <WorkspaceSkeleton />;
  else if (query.isError || !data || !ui) {
    body = <ErrorPanel message={getApiErrorMessage(query.error, "The server didn't respond.")} onRetry={() => void query.refetch()} />;
  } else if (isLead && data.pipeline && stageInfo) {
    body = (
      <LeadView
        data={data}
        pipeline={data.pipeline}
        stage={stageInfo}
        tab={url.tab}
        filters={url.filters}
        viewerName={nameOf(viewer)}
        selected={selected}
        lens={url.lens}
        board={url.board}
        wf={url.wf}
        team={url.team}
        mine={url.mine}
        stagePicked={Boolean(url.stage)}
        onUrl={(patch) => {
          if (patch.team !== undefined || patch.mine !== undefined || patch.lens !== undefined || patch.wf !== undefined) setSelected(new Set());
          url.update(patch);
        }}
        onReport={(rows, filtered, report) => {
          try {
            exportQueueToExcel(rows, nameOf, filtered, undefined, report);
            toast.info(`Downloaded a report of ${rows.length} row${rows.length === 1 ? "" : "s"}${filtered ? " matching your filters" : ""}.`);
          } catch (err) {
            toast.error(getApiErrorMessage(err, "Download failed."));
          }
        }}
        onTab={(t) => { setSelected(new Set()); url.update({ tab: t }); }}
        onStage={(s) => { setSelected(new Set()); url.update({ stage: s }); }}
        onFilters={(f) => url.update({ filters: f })}
        onClearFilters={url.clearFilters}
        onJump={onJump}
        onSelected={setSelected}
        onGroupAction={(a) => onBulkAction(a)}
        onExport={(rows, filtered) => {
          try {
            exportQueueToExcel(rows, nameOf, filtered);
            toast.info(`Exported ${rows.length} row${rows.length === 1 ? "" : "s"}${filtered ? " matching your filters" : ""}.`);
          } catch (err) {
            toast.error(getApiErrorMessage(err, "Export failed."));
          }
        }}
      />
    );
  } else if (isLead) {
    body = <StatePanel title="No stages to show" body="None of your roles is mapped to a stage in Stage Master yet. Ask an admin to map your role to the stages you manage." />;
  } else if (data.role === "user" && data.user_workspace) {
    const v = data.viewer;
    const view = <EmployeeView data={data.user_workspace} viewerName={nameOf(viewer)} subtitle={[v.role || v.designation, v.team].filter(Boolean).join(" · ") || "My work"} />;
    body = data.no_mapped_stages ? (
      <>
        <p className="mb-2 mt-3 text-xs text-muted" data-testid="no-mapped-stages">
          No stage is mapped to you in Stage Management — showing your own tasks.
        </p>
        {view}
      </>
    ) : view;
  } else {
    body = <StatePanel title="No workspace for your role" body="Your account doesn't have a workspace view yet. Contact an administrator if you think this is wrong." />;
  }

  return (
    <div className="mx-auto w-full max-w-[1320px] px-4 pb-28">
      <Toaster position="bottom-right" richColors closeButton />
      <div className="flex flex-wrap items-center justify-between gap-2 pt-4">
        <span className="text-sm font-semibold text-text">My Workspace</span>
        {data && <Freshness updatedAt={query.dataUpdatedAt} nowMs={nowMs} fetching={query.isFetching} onRefresh={() => void query.refetch()} onHelp={() => setDialog({ kind: "help" })} />}
      </div>
      {ui ? <WorkspaceUiContext.Provider value={ui}><VisibleSelectableContext.Provider value={reportVisible}>{body}</VisibleSelectableContext.Provider>{renderDialog()}
        {isLead && (url.tab === "queue" || url.tab === "board") && (
          <BulkActionBar
            selected={selectedItems}
            onClear={() => setSelected(new Set())}
            onAction={onBulkAction}
            selectAll={visibleIds.some((id) => !selected.has(id))
              ? { count: visibleIds.length, run: () => setSelected((prev) => new Set([...prev, ...visibleIds])) }
              : undefined}
            onExport={() => {
              try {
                exportQueueToExcel(selectedItems, nameOf, false, "selected");
                toast.info(`Exported ${selectedItems.length} selected chapter${selectedItems.length === 1 ? "" : "s"}.`);
              } catch (err) {
                toast.error(getApiErrorMessage(err, "Export failed."));
              }
            }}
          />
        )}
      </WorkspaceUiContext.Provider> : body}
    </div>
  );
}

export default WorkspacePage;
