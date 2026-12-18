import { useMemo, useState } from "react";
import { Download } from "lucide-react";

import { cn } from "@/utils/cn";

import { CompletedStrip } from "../components/CompletedStrip";
import { Hero, StageBanner, Tabs } from "../components/Header";
import { PipelineBoard } from "../components/PipelineBoard";
import { ProjectBento, StageGroupLegend, type PulseCounts } from "../components/ProjectBento";
import { QueueTable } from "../components/QueueTable";
import { ReportDialog, type ReportChip } from "../components/ReportDialog";
import { ScheduleView } from "../components/ScheduleView";
import { StageColumnsBoard } from "../components/StageColumnsBoard";
import { StageOverview } from "../components/StageOverview";
import { stagePeople, TeamTable } from "../components/TeamTable";
import { TeamIdlePanel } from "../components/TeamIdlePanel";
import { CUSTODY, STAGE_GROUPS, stageGroup, type StatusFilter, type WorkspaceTab } from "../constants";
import type { BoardMode, WorkspaceLens, WorkspaceUrlPatch } from "../hooks/useWorkspaceUrlState";
import { useWorkspaceUi } from "../WorkspaceContext";
import type { BulkAction, WorkspaceDashboardResponse, WorkspaceItem, WorkspacePipeline, WorkspaceProjectSummary, WorkspaceStageInfo } from "../types";
import { addDays, dayStart, isLate, isOpen, toDayKey } from "../utils/dates";
import type { ReportOptions, TeamRow } from "../utils/exportQueue";
import { applyFilters, baseMatch, clientOf, EMPTY_FILTERS, pmOf, resolveStageOwner, type QueueFilters } from "../utils/items";

interface Props {
  data: WorkspaceDashboardResponse;
  pipeline: WorkspacePipeline;
  stage: WorkspaceStageInfo;
  tab: WorkspaceTab;
  filters: QueueFilters;
  viewerName: string;
  selected: ReadonlySet<number>;
  /** View state kept in the URL (lens, board columns, workflow, Admin's team filter, "Stages I own"). */
  lens?: WorkspaceLens | null;
  board?: BoardMode | null;
  wf?: string;
  team?: string;
  mine?: boolean;
  /** A stage was picked (URL ?stage=): the board opens that stage's custody columns. */
  stagePicked?: boolean;
  onUrl?: (patch: WorkspaceUrlPatch) => void;
  onTab: (t: WorkspaceTab) => void;
  onStage: (s: string) => void;
  onFilters: (patch: Partial<QueueFilters>) => void;
  onClearFilters: () => void;
  /** Open the chapter list with a status (and optional extra filters, e.g. all stages). */
  onJump: (status: StatusFilter, stage: string, patch?: Partial<QueueFilters>) => void;
  onSelected: (next: Set<number>) => void;
  /** Open the group dialog for the current selection (board drag of a selected card). */
  onGroupAction: (action: BulkAction) => void;
  onExport: (rows: WorkspaceItem[], filtered: boolean) => void;
  /** "Download report": the rows on screen plus the Summary (and Team) sheets. */
  onReport?: (rows: WorkspaceItem[], filtered: boolean, report: ReportOptions) => void;
}

/** "A, B" for a few stages; for many, the count and only the ones with open chapters (busiest first). */
export function ownerScope(managed: string[], openCounts: ReadonlyMap<string, number>): string {
  if (!managed.length) return "no managed stages";
  if (managed.length <= 4) return managed.join(", ");
  const busy = managed.filter((s) => (openCounts.get(s) ?? 0) > 0).sort((a, b) => (openCounts.get(b) ?? 0) - (openCounts.get(a) ?? 0));
  const shown = busy.slice(0, 4).join(", ") + (busy.length > 4 ? ` +${busy.length - 4} more` : "");
  return `${managed.length} stages · ${busy.length ? `${busy.length} with work: ${shown}` : "none with open chapters"}`;
}

/** Portfolio cards from the rows in scope, named from the server's project list when it has them. */
export function projectSummaries(items: WorkspaceItem[], known: WorkspaceProjectSummary[] = []): WorkspaceProjectSummary[] {
  const meta = new Map(known.map((p) => [p.code, p]));
  const by = new Map<string, WorkspaceProjectSummary>();
  for (const i of items) {
    if (!i.project) continue;
    let s = by.get(i.project);
    if (!s) {
      const m = meta.get(i.project);
      s = {
        code: i.project,
        title: m?.title ?? i.project_title ?? null,
        client: m?.client ?? clientOf(i),
        division_code: m?.division_code ?? i.client_code ?? null,
        pm_username: m?.pm_username ?? i.project_manager_name ?? null,
        pm_name: m?.pm_name ?? (pmOf(i) === "-" ? null : pmOf(i)),
        hpm_username: m?.hpm_username ?? i.hybrid_pm_username ?? null,
        hpm_name: m?.hpm_name ?? i.hybrid_pm_name ?? null,
        workflow_name: m?.workflow_name ?? i.workflow,
        open_count: 0,
        done_count: 0,
        delayed_count: 0,
      };
      by.set(i.project, s);
    }
    if (isOpen(i)) {
      s.open_count += 1;
      if (isLate(i)) s.delayed_count += 1;
    } else s.done_count += 1;
  }
  return [...by.values()].sort((a, b) => b.open_count - a.open_count || a.code.localeCompare(b.code));
}

function Seg<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { key: T; label: string; disabled?: boolean; title?: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap gap-0.5 rounded-xl border border-border bg-background p-1">
      {options.map((o) => (
        <button
          key={o.key}
          type="button"
          aria-pressed={value === o.key}
          disabled={o.disabled}
          title={o.title}
          onClick={() => onChange(o.key)}
          className={cn("rounded-lg px-3 py-1 text-sm font-semibold disabled:opacity-40", value === o.key ? "bg-primary text-white" : "text-muted hover:text-text")}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

const STATUS_LABEL: Partial<Record<StatusFilter, string>> = { delayed: "Delayed", done: "Done", unassigned: "Unassigned", in_progress: "In progress", returned_for_review: "With QA", qa_approved: "Ready" };

export function LeadView(p: Props) {
  const ui = useWorkspaceUi();
  const { data, pipeline, stage } = p;
  const onUrl = p.onUrl ?? (() => undefined);
  const isManager = data.role === "manager";
  const legacy = isManager ? data.manager_workspace : data.teamlead_workspace;
  const stats = legacy?.stats;
  const [report, setReport] = useState(false);
  const [showIdle, setShowIdle] = useState(false);

  // ── Who is looking: Admin (every team), a team manager (their team), a PM, or a stage owner ──────────────
  const teamName = pipeline.team_name ?? null;
  const teamStageNames = useMemo(() => pipeline.team_stage_names ?? [], [pipeline.team_stage_names]);
  const teams = useMemo(() => pipeline.teams ?? [], [pipeline.teams]);
  const isAdminView = teams.length > 0;
  const managers = pipeline.team_managers ?? [];
  const coManagers = managers.filter((m) => m.username !== ui.viewer);
  const myStages = managers.find((m) => m.username === ui.viewer)?.stage_names ?? [];
  const isPm = (pipeline.projects ?? []).some((x) => x.pm_username === ui.viewer || x.hpm_username === ui.viewer);
  const lens: WorkspaceLens = p.lens ?? (teamName ? "stage" : isAdminView || isPm ? "project" : "stage");
  const team = p.team ?? "all";
  const wf = p.wf ?? "all";
  const mine = Boolean(p.mine && teamName);

  // Stages in scope: Admin's team filter, or a team manager's "Stages I own".
  // A process (workflow) narrows the page to its stages — the same rule the stage overview always used.
  const wfStages = useMemo(
    () => (wf === "all" ? null : new Set(pipeline.workflows?.find((w) => w.workflow_name === wf)?.stages ?? [])),
    [wf, pipeline.workflows],
  );
  // Admin's team pick or a team manager's "Stages I own"; then the process narrows it further.
  const baseScope = useMemo(() => {
    if (mine) return new Set(myStages);
    if (isAdminView && team !== "all") return new Set(teams.find((t) => t.team === team)?.stage_names ?? []);
    return null;
  }, [mine, myStages, isAdminView, team, teams]);
  const stageScope = useMemo(
    () => (wfStages ? (baseScope ? new Set([...baseScope].filter((x) => wfStages.has(x))) : wfStages) : baseScope),
    [baseScope, wfStages],
  );
  const scopeItems = useMemo(
    () => pipeline.items.filter((i) => !stageScope || stageScope.has(i.stage_name)),
    [pipeline.items, stageScope],
  );

  // Project and client = the queue's Project / Client column filters, so every tab, the pulse and the report agree.
  const pickedProjects = p.filters.projects;
  const pickedClients = p.filters.clients;
  const picked = (i: WorkspaceItem) => (!pickedProjects.length || pickedProjects.includes(i.project)) && (!pickedClients.length || pickedClients.includes(clientOf(i)));
  const boardFilters: QueueFilters = { ...EMPTY_FILTERS, q: p.filters.q, priority: p.filters.priority, projects: pickedProjects, clients: pickedClients };
  const viewItems = scopeItems.filter((i) => baseMatch(i, boardFilters, ui.nameOf));
  const viewOpen = viewItems.filter(isOpen);

  const stageItems = useMemo(() => scopeItems.filter((i) => i.stage_name === stage.stage_name), [scopeItems, stage.stage_name]);
  const open = scopeItems.filter(isOpen);
  const stageOpen = stageItems.filter(isOpen);
  const stageDone = stageItems.filter((i) => !isOpen(i));
  const boardItems = stageItems.filter((i) => baseMatch(i, boardFilters, ui.nameOf));
  const boardFiltered = Boolean(p.filters.q || p.filters.priority !== "all" || pickedProjects.length || pickedClients.length);
  const nextStage =
    stage.next_stage ?? stageOpen.find((i) => i.next_stage)?.next_stage ?? stageDone.find((i) => i.next_stage)?.next_stage ?? null;
  const stageNames = pipeline.stages.map((s) => s.stage_name).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base", numeric: true }));
  const openCounts = useMemo(() => {
    const m = new Map<string, number>();
    for (const i of scopeItems) if (isOpen(i) && picked(i)) m.set(i.stage_name, (m.get(i.stage_name) ?? 0) + 1);
    return m;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scopeItems, pickedProjects, pickedClients]);
  const people = pipeline.people.filter((x) => x.stage_names.includes(stage.stage_name)).map((x) => x.username);

  // Board: one column per stage while several stages have work and none is picked; a picked stage opens its own board.
  // Decided on the whole pipeline, so narrowing by project or team doesn't flip the board under the user.
  const stagesWithWork = new Set(pipeline.items.filter(isOpen).map((i) => i.stage_name)).size;
  const boardMode: BoardMode = p.board ?? (!p.stagePicked && stagesWithWork > 1 ? "stage" : "custody");
  const stageColumns = p.tab === "board" && boardMode === "stage";

  // The chapter list follows the picked stage; while the board shows every stage, it shows every stage too.
  const currentStage = boardMode === "stage" ? "all" : stage.stage_name;
  const queueFilters = useMemo(
    () => (p.filters.stage === "current" ? { ...p.filters, stage: currentStage } : p.filters),
    [p.filters, currentStage],
  );
  const queueStage = queueFilters.stage;
  const queueOpen = open.filter((i) => picked(i) && (queueStage === "all" || i.stage_name === queueStage)).length;
  const teamPeople = useMemo(() => stagePeople(pipeline.people, pipeline.items, stage.stage_name), [pipeline.people, pipeline.items, stage.stage_name]);
  const day = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
  const managed = pipeline.stages.filter((s) => s.can_manage).map((s) => s.stage_name);

  // Team manager whose stages have nothing open: show what's coming instead of an empty board.
  const teamSet = new Set(teamStageNames);
  const teamIdle = Boolean(teamName) && !mine && !pipeline.items.some((i) => isOpen(i) && teamSet.has(i.stage_name));
  const teamMembers = pipeline.people.filter((x) => x.stage_names.some((s) => teamSet.has(s)));

  const tabs: { key: WorkspaceTab; label: string; count?: number }[] = [
    { key: "board", label: stageColumns ? "Pipeline board · all stages" : isManager ? `Pipeline · ${stage.stage_name}` : "Pipeline board" },
    { key: "queue", label: queueStage === "all" ? "All chapters" : `Chapters · ${queueStage}`, count: queueOpen },
    { key: "schedule", label: isManager ? `Schedule · ${stage.stage_name}` : "Schedule" },
    { key: "team", label: `Team · ${stage.stage_name}`, count: teamPeople.length },
  ];

  const pulse: PulseCounts = {
    open: viewOpen.length,
    unassigned: viewOpen.filter((i) => i.custody_status === "unassigned").length,
    delayed: viewOpen.filter(isLate).length,
    done: viewItems.filter((i) => !isOpen(i)).length,
  };
  // Project cards follow the client pick (not the project pick, so the other cards stay visible to switch to).
  const projects = useMemo(
    () => projectSummaries(pickedClients.length ? scopeItems.filter((i) => pickedClients.includes(clientOf(i))) : scopeItems, pipeline.projects),
    [scopeItems, pipeline.projects, pickedClients],
  );
  // Workflows (processes) with open work in the viewer's scope first, each with its open count.
  const workflows = useMemo(() => {
    const openByStage = new Map<string, number>();
    for (const i of pipeline.items) if (isOpen(i) && (!baseScope || baseScope.has(i.stage_name))) openByStage.set(i.stage_name, (openByStage.get(i.stage_name) ?? 0) + 1);
    return (pipeline.workflows ?? [])
      .map((w) => ({ name: w.workflow_name, open: w.stages.reduce((n, s) => n + (openByStage.get(s) ?? 0), 0) }))
      .sort((a, b) => b.open - a.open || a.name.localeCompare(b.name));
  }, [pipeline.items, pipeline.workflows, baseScope]);
  const busyWorkflows = workflows.filter((w) => w.open > 0);
  const stepWf = wf !== "all" ? wf : busyWorkflows.length === 1 ? busyWorkflows[0].name : null;
  const stepOrder = stepWf ? pipeline.workflows?.find((w) => w.workflow_name === stepWf)?.stages ?? [] : [];
  const steps = stepOrder.map((name, idx) => ({ name, idx, count: openCounts.get(name) ?? 0 }));
  const activeSteps = steps.filter((s) => s.count > 0);
  const idleSteps = steps.length - activeSteps.length;
  const stageInfo = useMemo(() => new Map(pipeline.stages.map((s) => [s.stage_name, s])), [pipeline.stages]);

  const pickStage = (s: string) => {
    onUrl({ board: null });
    p.onStage(s);
  };

  // ── Hero ─────────────────────────────────────────────────────────────────────────────────────────────────
  const withWork = teamStageNames.filter((s) => (openCounts.get(s) ?? 0) > 0).length;
  const subtitle = teamName
    ? `${data.viewer.role ?? "Manager"} · ${teamName}${coManagers.length ? ` (shared with ${coManagers.map((m) => m.display_name).join(", ")})` : ""} · ${teamStageNames.length} stages mapped to your team, ${withWork ? `${withWork} with work` : "none with open chapters"} · ${teamMembers.length} people`
    : isManager
      // Counts live in the custody pulse; the subtitle says what is in view, not the same numbers again.
      ? `${isAdminView && team !== "all" ? team : isAdminView ? "All teams" : "All stages"}${wf !== "all" ? ` · ${wf}` : ""} · ${openCounts.size} stage${openCounts.size === 1 ? "" : "s"} with open chapters · ${projects.filter((x) => x.open_count > 0).length} active project${projects.filter((x) => x.open_count > 0).length === 1 ? "" : "s"}`
      : `Stage owner · ${ownerScope(managed, openCounts)} · ${day}`;

  // One client filter for the whole page (also used by the stage overview).
  const clientOptions = [...new Set(scopeItems.map(clientOf))].filter((c) => c && c !== "-").sort((a, b) => a.localeCompare(b));
  const clientPick = pickedClients.length === 1 ? pickedClients[0] : "all";
  const onClient = (c: string) => p.onFilters({ clients: c === "all" ? [] : [c] });
  const clientSelect = (
    <label className="flex items-center gap-2 text-sm text-muted">
      Client
      <select aria-label="Client" value={clientPick} onChange={(e) => onClient(e.target.value)} className="max-w-[260px] rounded-lg border border-border bg-card px-2 py-1.5 text-sm font-semibold text-text">
        <option value="all">All clients ({clientOptions.length})</option>
        {clientOptions.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    </label>
  );

  // ── Report: exactly what the current tab shows ───────────────────────────────────────────────────────────
  const reportView = p.tab === "queue" ? "queue" : p.tab;
  const reportRows = p.tab === "queue"
    ? applyFilters(scopeItems, queueFilters, ui.nameOf)
    : p.tab === "board"
      ? (stageColumns ? viewOpen : boardItems.filter(isOpen))
      : boardItems;
  const teamRows: TeamRow[] | undefined = p.tab === "team"
    ? teamPeople.map((x) => ({ Person: x.display_name, Role: x.role ?? "", Open: x.open_count, Done: x.completed_count }))
    : undefined;
  const chips: ReportChip[] = [
    ...(teamName ? [{ label: "Team", value: mine ? `${teamName} · stages I own` : teamName }] : []),
    ...(isAdminView && team !== "all" ? [{ label: "Team", value: team }] : []),
    ...(wf !== "all" ? [{ label: "Workflow", value: wf }] : []),
    ...(pickedProjects.length ? [{ label: "Project", value: pickedProjects.join(", ") }] : []),
    ...(pickedClients.length ? [{ label: "Client", value: pickedClients.join(", ") }] : []),
    ...(!stageColumns ? [{ label: "Stage", value: p.tab === "queue" ? (queueStage === "all" ? "All stages" : queueStage) : stage.stage_name }] : []),
    ...(p.tab === "queue" && p.filters.status !== "all" ? [{ label: "Status", value: STATUS_LABEL[p.filters.status] ?? CUSTODY[p.filters.status as keyof typeof CUSTODY]?.label ?? p.filters.status }] : []),
    ...(p.filters.priority !== "all" ? [{ label: "Priority", value: p.filters.priority }] : []),
    ...(p.filters.q ? [{ label: "Search", value: p.filters.q }] : []),
  ];
  const reportFiltered = chips.some((c) => c.label !== "Team" || isAdminView || mine);

  return (
    <>
      <Hero
        title={isManager ? "Production overview" : `Good morning, ${p.viewerName.split(" ")[0]}`}
        subtitle={subtitle}
        rate={stats?.kra_meet_rate ?? 100}
        delayed={open.filter(isLate).length}
        total={open.length}
        ring={false}
      >
        {isAdminView && (
          <label className="flex items-center gap-2 text-sm text-muted">
            Team
            <select aria-label="Team" value={team} onChange={(e) => onUrl({ team: e.target.value, wf: "all" })} className="rounded-lg border border-border bg-card px-2 py-1.5 text-sm font-semibold text-text">
              <option value="all">All teams</option>
              {teams.map((t) => <option key={t.team} value={t.team}>{t.team}</option>)}
            </select>
          </label>
        )}
      </Hero>

      <ProjectBento
        projects={projects}
        selected={pickedProjects}
        onProject={(code) => p.onFilters({ projects: code ? [code] : [] })}
        pulse={pulse}
        status={p.tab === "queue" ? p.filters.status : "none" as StatusFilter}
        onStatus={(s) => p.onJump(s, stage.stage_name, { stage: "all", projects: pickedProjects })}
        rate={stats?.kra_meet_rate ?? 100}
        windowDays={pipeline.completed_window_days}
        emptyNote={teamIdle ? "No project has open chapters in your team's stages. See \"Coming to your team next\" below." : undefined}
      />

      <section aria-label="View controls" className="mb-3.5 space-y-3 rounded-2xl border border-border bg-card px-4 py-3 shadow-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Seg label="Lens" value={lens} onChange={(v) => onUrl({ lens: v })} options={[{ key: "project", label: "By project & workflow" }, { key: "stage", label: "By stage & owner" }]} />
          {p.tab === "board" && (
            <Seg label="Board columns" value={boardMode} onChange={(v) => onUrl({ board: v })} options={[{ key: "stage", label: "Stage columns" }, { key: "custody", label: "Custody columns" }]} />
          )}
          {stageColumns && <StageGroupLegend />}
          <button
            type="button"
            onClick={() => setReport(true)}
            className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-semibold text-white hover:bg-primary/90"
          >
            <Download className="size-4" aria-hidden="true" /> Download Excel ({reportRows.length})
          </button>
        </div>
        {(lens === "project" || teamName) && <div className="border-t border-border pt-3">
          {lens === "project" ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex flex-wrap items-center gap-2 text-sm text-muted">
                  Workflow
                  <select aria-label="Workflow" value={wf} onChange={(e) => onUrl({ wf: e.target.value })} className="max-w-md rounded-lg border border-border bg-card px-2 py-1.5 text-sm font-semibold text-text">
                    <option value="all">All workflows</option>
                    {workflows.map((w) => <option key={w.name} value={w.name}>{w.name}{w.open ? ` (${w.open} open)` : ""}</option>)}
                  </select>
                </label>
                {clientSelect}
              </div>
              {stepWf ? (
                <>
                  <ol aria-label={`${stepWf} stages`} className="m-0 flex list-none gap-2 overflow-x-auto p-0 pb-1">
                    {(showIdle ? steps : activeSteps).map((s) => {
                      const g = STAGE_GROUPS[stageGroup(s.name)];
                      const on = !stageColumns && stage.stage_name === s.name;
                      return (
                        <li key={s.name}>
                          <button type="button" aria-pressed={on} onClick={() => pickStage(s.name)} className={cn("w-44 rounded-xl border border-t-[3px] border-border bg-card px-2.5 py-2 text-left", g.top, !s.count && "opacity-60", on && "ring-2 ring-primary")}>
                            <small className="block text-xs text-muted">Step {s.idx + 1}</small>
                            <b className="block truncate text-sm text-text">{s.name}</b>
                            <small className="block truncate text-xs text-muted">{s.count} open · {resolveStageOwner(stageInfo.get(s.name))}</small>
                          </button>
                        </li>
                      );
                    })}
                    {!activeSteps.length && !showIdle && <li className="text-sm text-muted">No open chapters in this workflow.</li>}
                  </ol>
                  {idleSteps > 0 && (
                    <button type="button" onClick={() => setShowIdle((v) => !v)} className="text-sm font-semibold text-primary hover:underline">
                      {showIdle ? "Show stages with work first" : `Show all ${steps.length} workflow stages (+${idleSteps})`}
                    </button>
                  )}
                </>
              ) : (
                <p className="text-sm text-muted">Pick a workflow to see its stages in order ({busyWorkflows.length} workflow{busyWorkflows.length === 1 ? " has" : "s have"} open chapters).</p>
              )}
            </div>
          ) : (
            <div className="space-y-2">
              {teamName && (
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <Seg
                    label="Team scope"
                    value={mine ? "mine" : "team"}
                    onChange={(v) => onUrl({ mine: v === "mine" })}
                    options={[
                      { key: "team", label: "Whole team" },
                      { key: "mine", label: `Stages I own (${myStages.length})`, disabled: !myStages.length, title: myStages.length ? undefined : "You own no stage in this team" },
                    ]}
                  />
                  <span className="text-muted">
                    {myStages.length ? `You own ${myStages.join(", ")}.` : "You own no stage; you manage the whole team's stages."}
                    {coManagers.length > 0 && ` Other managers: ${coManagers.map((m) => (m.stage_names.length ? `${m.display_name} (${m.stage_names.join(", ")})` : m.display_name)).join("; ")}.`}
                  </span>
                </div>
              )}
            </div>
          )}
        </div>}
      </section>

      {isManager && lens === "stage" && (
        <StageOverview
          stages={baseScope ? pipeline.stages.filter((s) => baseScope.has(s.stage_name)) : pipeline.stages}
          items={pickedProjects.length ? scopeItems.filter((i) => pickedProjects.includes(i.project)) : scopeItems}
          workflows={pipeline.workflows ?? []}
          metrics={data.manager_workspace?.stages ?? []}
          current={stageColumns ? "" : stage.stage_name}
          onStage={pickStage}
          process={wf}
          onProcess={(v) => onUrl({ wf: v })}
          client={clientPick}
          onClient={onClient}
          hideChips={["active", "late"]}
          onSummary={(kind, client) => {
            const all = { stage: "all", dues: [] as string[], clients: client ? [client] : [], projects: pickedProjects };
            if (kind === "week") {
              const start = dayStart(ui.todayKey);
              p.onJump("all", stage.stage_name, { ...all, dues: Array.from({ length: 7 }, (_, n) => toDayKey(addDays(start, n))) });
            } else {
              const status: StatusFilter = kind === "late" ? "delayed" : kind === "qa" ? "returned_for_review" : kind === "ready" ? "qa_approved" : "all";
              p.onJump(status, stage.stage_name, all);
            }
          }}
        />
      )}

      {!stageColumns && <StageBanner stages={pipeline.stages} stage={stage} onStage={pickStage} nextStageHint={nextStage} counts={openCounts} />}

      {!stageColumns && !teamIdle && stageOpen.length === 0 && openCounts.size > 0 && (
        <nav aria-label="Stages with chapters" className="-mt-1.5 mb-3.5 flex flex-wrap items-center gap-1.5 rounded-xl border border-primary/25 bg-primary/5 px-3.5 py-2 text-sm">
          <span className="text-muted">No open chapters in {stage.stage_name}. Stages with chapters:</span>
          {[...openCounts].sort((a, b) => b[1] - a[1]).map(([name, n]) => (
            <button key={name} type="button" onClick={() => pickStage(name)} className="rounded-full border border-border bg-card px-2.5 py-0.5 font-semibold text-primary hover:border-primary/60">
              {name} <span className="font-normal text-muted tabular-nums">{n}</span>
            </button>
          ))}
        </nav>
      )}

      <Tabs tabs={tabs} current={p.tab} onChange={p.onTab} />

      <div id="workspace-tabpanel" role="tabpanel" aria-labelledby={`workspace-tab-${p.tab}`}>
        {p.tab === "board" && teamIdle && teamName ? (
          <TeamIdlePanel
            team={teamName}
            teamStages={teamStageNames}
            stages={pipeline.stages}
            incoming={pipeline.incoming ?? []}
            people={teamMembers}
            done={pipeline.items.filter((i) => !isOpen(i) && teamSet.has(i.stage_name)).length}
            windowDays={pipeline.completed_window_days}
            onTeamTab={() => p.onTab("team")}
          />
        ) : p.tab === "board" && (
          <>
            {/* Direct-move stages show a table with its own search and column filters. */}
            {(stageColumns || !stage.direct_move) && <div className="mb-3 flex flex-wrap items-center gap-2">
              <input
                id="workspace-search"
                type="search"
                aria-label="Filter cards"
                value={p.filters.q}
                onChange={(e) => p.onFilters({ q: e.target.value })}
                placeholder="Filter cards by chapter, project or person"
                className="max-w-sm min-w-60 flex-1 rounded-lg border border-border bg-card px-3 py-1.5 text-sm"
              />
              <select aria-label="Priority" value={p.filters.priority} onChange={(e) => p.onFilters({ priority: e.target.value })} className="rounded-lg border border-border bg-card px-2 py-1.5 text-sm">
                <option value="all">Any priority</option>
                <option>Urgent</option><option>High</option><option>Normal</option>
              </select>
            </div>}
            {stageColumns ? (
              <StageColumnsBoard
                items={viewOpen}
                stages={pipeline.stages}
                filtered={boardFiltered}
                selected={p.selected}
                onSelected={p.onSelected}
                onOpenStage={(s) => { onUrl({ board: "custody" }); p.onStage(s); }}
              />
            ) : (
              <>
                <PipelineBoard
                  items={stage.direct_move ? stageItems.filter((i) => !pickedProjects.length || pickedProjects.includes(i.project)) : boardItems}
                  filtered={stage.direct_move ? false : boardFiltered}
                  onExport={p.onExport}
                  readOnly={!stage.can_manage}
                  direct={Boolean(stage.direct_move)}
                  nextStage={nextStage}
                  selected={p.selected}
                  onSelected={p.onSelected}
                  onGroupAction={p.onGroupAction}
                />
                <CompletedStrip stage={stage.stage_name} items={boardItems.filter((i) => !isOpen(i))} windowDays={pipeline.completed_window_days} />
              </>
            )}
          </>
        )}
        {p.tab === "queue" && (
          <QueueTable
            items={scopeItems}
            stageOptions={stageNames}
            filters={queueFilters}
            currentStage={stage.stage_name}
            onFilters={(f) => p.onFilters(f.stage !== undefined && f.stage === stage.stage_name ? { ...f, stage: "current" } : f)}
            onClear={p.onClearFilters}
            selected={p.selected}
            onSelected={p.onSelected}
            onExport={p.onExport}
          />
        )}
        {p.tab === "schedule" && <ScheduleView stage={stage.stage_name} people={people} />}
        {p.tab === "team" && <TeamTable key={stage.stage_name} stage={stage.stage_name} people={pipeline.people} legacyMembers={legacy?.members ?? []} />}
      </div>

      {report && (
        <ReportDialog
          items={reportRows}
          nameOf={ui.nameOf}
          view={reportView}
          filtered={reportFiltered}
          chips={chips}
          team={teamRows}
          onClose={() => setReport(false)}
          onDownload={() => {
            setReport(false);
            p.onReport?.(reportRows, reportFiltered, { view: reportView, summary: true, team: teamRows });
          }}
        />
      )}
    </>
  );
}
