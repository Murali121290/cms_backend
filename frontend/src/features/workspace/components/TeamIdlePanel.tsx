import { cn } from "@/utils/cn";

import { STAGE_GROUPS, stageGroup } from "../constants";
import { useWorkspaceUi } from "../WorkspaceContext";
import type { WorkspaceItem, WorkspacePerson, WorkspaceStageInfo } from "../types";
import { dueInfo, isOpen } from "../utils/dates";
import { chapterOf, clientOf, resolveStageOwner } from "../utils/items";
import { DueLabel } from "./Primitives";

interface Props {
  team: string;
  teamStages: string[];
  stages: WorkspaceStageInfo[];
  /** View only: open chapters one step before the team's stages. */
  incoming: WorkspaceItem[];
  people: WorkspacePerson[];
  /** Completed rows in the team's stages (inside the completed window). */
  done: number;
  windowDays: number;
  onTeamTab: () => void;
}

/** A team whose stages have no open chapters: what is coming next, the stages, and the people. */
export function TeamIdlePanel({ team, teamStages, stages, incoming, people, done, windowDays, onTeamTab }: Props) {
  const ui = useWorkspaceUi();
  const info = new Map(stages.map((s) => [s.stage_name, s]));
  return (
    <section aria-label="Team has no open chapters" className="space-y-5 rounded-2xl border border-border bg-card p-5 shadow-sm">
      <div>
        <h2 className="font-serif text-xl font-bold text-text">No open chapters in {team} stages</h2>
        <p className="mt-1 text-sm text-muted">Your team&apos;s {teamStages.length} stages are clear. Chapters appear here as soon as they reach one of them.</p>
      </div>

      <div>
        <h3 className="mb-2 font-serif text-base font-bold text-text">Coming to your team next ({incoming.length})</h3>
        {incoming.length ? (
          <>
            <div className="overflow-x-auto rounded-xl border border-border">
              <table className="w-full border-collapse text-sm">
                <thead className="bg-background text-xs text-muted">
                  <tr>
                    <th className="px-3 py-2 text-left font-semibold">Chapter</th>
                    <th className="px-3 py-2 text-left font-semibold">Project</th>
                    <th className="px-3 py-2 text-left font-semibold">Now in</th>
                    <th className="px-3 py-2 text-left font-semibold">Comes to</th>
                    <th className="px-3 py-2 text-left font-semibold">Now with</th>
                    <th className="px-3 py-2 text-left font-semibold">Due in current stage</th>
                  </tr>
                </thead>
                <tbody>
                  {incoming.filter(isOpen).map((i) => (
                    <tr key={i.id} className="border-t border-border">
                      <td className="px-3 py-2 font-medium text-text">{chapterOf(i)}</td>
                      <td className="px-3 py-2">{i.project}<div className="text-xs text-muted">{clientOf(i)}</div></td>
                      <td className="px-3 py-2">{i.stage_name}</td>
                      <td className="px-3 py-2 font-semibold text-text">{i.next_stage ?? "—"}</td>
                      <td className="px-3 py-2">{ui.nameOf(i.assignee_name)}</td>
                      <td className="px-3 py-2"><DueLabel info={dueInfo(i, ui.todayKey)} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-1 text-xs text-muted">View only: these chapters belong to the stage before yours.</p>
          </>
        ) : (
          <p className="text-sm text-muted">Nothing is one step away from your stages right now.</p>
        )}
      </div>

      <div className="grid gap-5 md:grid-cols-3">
        <div>
          <h3 className="mb-2 font-serif text-base font-bold text-text">Your team&apos;s stages</h3>
          <ul className="m-0 list-none space-y-1.5 p-0 text-sm">
            {teamStages.map((s) => (
              <li key={s} className="flex items-center justify-between gap-2 border-b border-border pb-1.5">
                <span className="inline-flex items-center gap-1.5 font-medium text-text">
                  <span className={cn("size-2 rounded-full", STAGE_GROUPS[stageGroup(s)].dot)} aria-hidden="true" />{s}
                </span>
                <span className="text-xs text-muted">owner {resolveStageOwner(info.get(s))}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="mb-2 font-serif text-base font-bold text-text">Team ({people.length})</h3>
          <ul className="m-0 list-none space-y-1 p-0 text-sm">
            {people.map((p) => (
              <li key={p.username} className="flex items-center justify-between gap-2">
                <span className="text-text">{p.display_name}</span>
                <span className="rounded-full bg-background px-2 text-xs font-semibold text-muted tabular-nums">{p.open_count} open</span>
              </li>
            ))}
          </ul>
          <button type="button" onClick={onTeamTab} className="mt-2 text-sm font-semibold text-primary hover:underline">Open Team tab</button>
        </div>
        <div>
          <h3 className="mb-2 font-serif text-base font-bold text-text">Completed in your stages</h3>
          <p className="text-sm text-muted">{done ? `${done} chapter${done === 1 ? "" : "s"} in the last ${windowDays} days` : `None in the last ${windowDays} days.`}</p>
        </div>
      </div>
    </section>
  );
}
