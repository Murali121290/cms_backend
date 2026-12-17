import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderRoute } from "@/test/testUtils";

import type { WorkspaceDashboardResponse, WorkspaceItem } from "../types";
import { reportFileName } from "../utils/exportQueue";
import { resolveStageOwner } from "../utils/items";
import { employeeDashboard, leadDashboard, makeItem, person, stage } from "./fixtures";

/** The interactive dashboard: portfolio, pulse, lens, stage columns, team scope, idle team, reports, operator desk. */

const api = vi.hoisted(() => ({
  getDashboard: vi.fn(),
  assign: vi.fn(),
  handback: vi.fn(),
  review: vi.fn(),
  moveNextPreview: vi.fn(),
  moveNext: vi.fn(),
  activity: vi.fn(),
  bulk: vi.fn(),
  schedule: vi.fn(),
}));
const exporter = vi.hoisted(() => ({ exportQueueToExcel: vi.fn() }));
vi.mock("../api", () => ({ workspaceApi: api }));
vi.mock("../utils/exportQueue", async (orig) => ({ ...(await orig<typeof import("../utils/exportQueue")>()), exportQueueToExcel: exporter.exportQueueToExcel }));
vi.mock("@/api/users", () => ({ usersApi: { list: vi.fn().mockResolvedValue([]) } }));
vi.mock("@/api/chapters", () => ({ chaptersApi: { getBulkTransitionConfig: vi.fn() } }));

import { WorkspacePage } from "../WorkspacePage";

const items: WorkspaceItem[] = [
  makeItem({ chapters: "A-1", project: "JOB-A", stage_name: "Copyediting", custody_status: "unassigned" }),
  makeItem({ chapters: "A-2", project: "JOB-A", stage_name: "Copyediting", custody_status: "in_progress", assignee_name: "priya.nair" }),
  makeItem({ chapters: "A-3", project: "JOB-A", stage_name: "Typesetting", custody_status: "in_progress", assignee_name: "david.miller" }),
  makeItem({ chapters: "B-1", project: "JOB-B", stage_name: "Typesetting", custody_status: "unassigned" }),
];
const twoStages = [stage("Copyediting"), stage("Typesetting")];

function withPipeline(d: WorkspaceDashboardResponse, extra: Partial<NonNullable<WorkspaceDashboardResponse["pipeline"]>>): WorkspaceDashboardResponse {
  return { ...d, pipeline: { ...d.pipeline!, ...extra } };
}

describe("Interactive dashboard (leads, managers, PMs)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    api.schedule.mockResolvedValue({ stage_name: "Copyediting", date_from: "", date_to: "", items: [], truncated: false });
  });

  it("opens on one column per stage when several stages have work; Open stage drills into its custody columns", async () => {
    api.getDashboard.mockResolvedValue(leadDashboard(items, { stages: twoStages }));
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    const board = await screen.findByLabelText("Board by stage");
    expect(within(board).getByLabelText("Copyediting, 2 open")).toBeInTheDocument();
    expect(within(board).getByLabelText("Typesetting, 2 open")).toBeInTheDocument();
    await userEvent.click(within(within(board).getByLabelText("Typesetting, 2 open")).getByRole("button", { name: /Open stage/ }));
    await waitFor(() => expect(screen.queryByLabelText("Board by stage")).not.toBeInTheDocument());
    expect(screen.getByLabelText("Stage")).toHaveTextContent("Typesetting");
  });

  it("a project card filters every count; Show all clears it", async () => {
    api.getDashboard.mockResolvedValue(leadDashboard(items, { stages: twoStages }));
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    const bento = await screen.findByRole("region", { name: "Portfolio and custody pulse" });
    expect(within(bento).getByText(/Active projects/)).toHaveTextContent("(2)");
    await userEvent.click(within(bento).getByRole("button", { name: /JOB-B/, pressed: false }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Download Excel \(1\)/ })).toBeInTheDocument());
    await userEvent.click(within(bento).getByRole("button", { name: "Show all" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Download Excel \(4\)/ })).toBeInTheDocument());
  });

  it("Download Excel shows the report dialog and writes the rows on screen with the Summary sheet", async () => {
    api.getDashboard.mockResolvedValue(leadDashboard(items, { stages: twoStages }));
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    await userEvent.click(await screen.findByRole("button", { name: /Download Excel \(4\)/ }));
    expect(screen.getByTestId("report-file").textContent).toMatch(/^workspace_board_\d{4}-\d{2}-\d{2}\.xlsx$/);
    await userEvent.click(screen.getByRole("button", { name: "Download .xlsx" }));
    expect(exporter.exportQueueToExcel).toHaveBeenCalledTimes(1);
    const [rows, , filtered, , report] = exporter.exportQueueToExcel.mock.calls[0];
    expect(rows).toHaveLength(4);
    expect(filtered).toBe(false);
    expect(report).toMatchObject({ view: "board", summary: true });
  });

  it("Admin picks a team: only that team's stages are counted", async () => {
    const d = withPipeline(leadDashboard(items, { role: "manager", stages: twoStages }), {
      teams: [{ team: "Editorial Team", stage_names: ["Copyediting"] }, { team: "Production Team", stage_names: ["Typesetting"] }],
    });
    api.getDashboard.mockResolvedValue(d);
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    await userEvent.selectOptions(await screen.findByLabelText("Team"), "Production Team");
    await waitFor(() => expect(screen.getByRole("button", { name: /Download Excel \(2\)/ })).toBeInTheDocument());
    expect(screen.getByText(/^Production Team · 1 stage with open chapters · 2 active projects$/)).toBeInTheDocument();
  });

  it("the overview's Client filter drives the whole page, and the tabs follow the all-stage board", async () => {
    const mixed = items.map((i, n) => ({ ...i, client: n === 3 ? "Beta Press" : "Acme Books" }));
    api.getDashboard.mockResolvedValue(leadDashboard(mixed, { role: "manager", stages: [stage("Aardvark"), ...twoStages] }));
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    expect(await screen.findByRole("tab", { name: /All chapters/ })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: /Aardvark/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Open chapters by stage" })).not.toBeInTheDocument();
    const overview = screen.getByRole("region", { name: "Stage overview" });
    await userEvent.selectOptions(within(overview).getByLabelText("Client"), "Beta Press");
    await waitFor(() => expect(screen.getByRole("button", { name: /Download Excel \(1\)/ })).toBeInTheDocument());
    const pulse = screen.getByRole("region", { name: "Portfolio and custody pulse" });
    expect(within(pulse).getByRole("button", { name: /Open\s*1/ })).toBeInTheDocument();
  });

  it("a team manager sees the team line, co-managers, and Stages I own disabled when they own none", async () => {
    const d = withPipeline(leadDashboard(items, { role: "manager", stages: twoStages }), {
      team_name: "Editorial Team",
      team_stage_names: ["Copyediting", "Typesetting"],
      team_managers: [
        { username: "emily.clark", display_name: "Emily Clark", role: "Editorial Manager", stage_names: [] },
        { username: "sam.lee", display_name: "Sam Lee", role: "Editorial Manager", stage_names: ["Typesetting"] },
      ],
    });
    api.getDashboard.mockResolvedValue(d);
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    expect(await screen.findByText(/Editorial Team \(shared with Sam Lee\) · 2 stages mapped to your team, 2 with work/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stages I own (0)" })).toBeDisabled();
    expect(screen.getByText(/Sam Lee \(Typesetting\)/)).toBeInTheDocument();
  });

  it("a team with nothing open shows what is coming next instead of empty columns", async () => {
    const coming = makeItem({ chapters: "C-9", project: "JOB-C", stage_name: "Pre-editing", custody_status: "in_progress", next_stage: "Indexing", can_manage: false });
    const d = withPipeline(leadDashboard(items, { role: "manager", stages: [...twoStages, stage("Indexing")] }), {
      team_name: "Index Team",
      team_stage_names: ["Indexing"],
      team_managers: [{ username: "emily.clark", display_name: "Emily Clark", role: "Manager", stage_names: ["Indexing"] }],
      incoming: [coming],
      people: [person("priya.nair", "Priya Nair", ["Indexing"])],
    });
    api.getDashboard.mockResolvedValue(d);
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    const idle = await screen.findByRole("region", { name: "Team has no open chapters" });
    expect(within(idle).getByText(/Coming to your team next \(1\)/)).toBeInTheDocument();
    expect(within(idle).getByText("C-9")).toBeInTheDocument();
  });
});

describe("Operator desk", () => {
  const mine = [
    makeItem({ chapters: "W-1", custody_status: "in_progress", assignee_name: "priya.nair" }),
    makeItem({ chapters: "Q-1", custody_status: "returned_for_review", assignee_name: "priya.nair", qa_assignee: "david.miller" }),
    makeItem({ chapters: "D-1", custody_status: "transitioned", assignee_name: "priya.nair", actual_end_date: "2026-12-01" }),
  ];
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    api.getDashboard.mockResolvedValue(employeeDashboard(mine));
  });

  it("buckets filter the sections; All keeps every section", async () => {
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    expect(await screen.findByRole("heading", { name: /In progress/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /With QA/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Completed/ }));
    expect(screen.queryByRole("heading", { name: /In progress/ })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Completed recently/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Download Excel \(1\)/ })).toBeInTheDocument();
  });

  it("Table layout shows the same chapters in rows and is remembered", async () => {
    const { unmount } = renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    await userEvent.click(await screen.findByRole("button", { name: "Table" }));
    expect(screen.getAllByRole("table").length).toBeGreaterThan(0);
    expect(screen.getByRole("cell", { name: "W-1" })).toBeInTheDocument();
    expect(localStorage.getItem("workspace.desk.layout")).toBe("table");
    unmount();
    renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    expect(await screen.findByRole("button", { name: "Table", pressed: true })).toBeInTheDocument();
  });
});

describe("helpers", () => {
  it("report file names", () => {
    expect(reportFileName("board", false, "2026-12-17")).toBe("workspace_board_2026-12-17.xlsx");
    expect(reportFileName("my_chapters_done", true, "2026-12-17")).toBe("workspace_my_chapters_done_filtered_2026-12-17.xlsx");
  });

  it("resolveStageOwner: client owner, then the project's PM, then the stage owner", () => {
    const s = stage("Copyediting", { client_owners: { CX: "Priya" } });
    expect(resolveStageOwner(s, makeItem({ client_code: "CX" }))).toBe("Priya");
    expect(resolveStageOwner(s, makeItem({ client_code: "ZZ" }))).toBe("Emily Clark");
    expect(resolveStageOwner(stage("X", { owner_name: null, owner_username: null }))).toBe("Not set");
  });
});
