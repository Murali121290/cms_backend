import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderRoute } from "@/test/testUtils";

import { addDays, toDayKey } from "../utils/dates";
import { leadDashboard, makeItem, stage } from "./fixtures";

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
vi.mock("../api", () => ({ workspaceApi: api }));
const exporter = vi.hoisted(() => ({ exportQueueToExcel: vi.fn() }));
vi.mock("../utils/exportQueue", () => exporter);
vi.mock("@/api/users", () => ({ usersApi: { list: vi.fn().mockResolvedValue([]) } }));
const chaptersMock = vi.hoisted(() => ({ getBulkTransitionConfig: vi.fn() }));
vi.mock("@/api/chapters", () => ({ chaptersApi: chaptersMock }));

import { WorkspacePage } from "../WorkspacePage";

const renderAt = (entry = "/workspace") => renderRoute({ path: "/workspace", initialEntry: entry, element: <WorkspacePage /> });
/** Local noon n days from today. */
const day = (n: number) => `${toDayKey(addDays(new Date(), n))}T12:00:00`;

const direct = { stage_name: "Job Initiation", custody_status: "in_progress" as const, direct_move: true, next_stage: "Manuscript Analysis", assignee_name: "priya.nair" };

function setup() {
  const a = makeItem({ ...direct, chapter_id: 801, project_id: 80, chapters: "Ch A", project: "JOB1", client_name: "Springer Publishing", planned_end_date: day(10) });
  const b = makeItem({ ...direct, chapter_id: 802, project_id: 80, chapters: "Ch B", project: "JOB2", client_name: "Wolters Kluwer", planned_end_date: day(-2), delayed: true, delay_days: 2 });
  const c = makeItem({ ...direct, chapter_id: 803, project_id: 80, chapters: "Ch C", project: "JOB3", client_name: "Springer Publishing", planned_end_date: day(1) });
  api.getDashboard.mockResolvedValue(leadDashboard([a, b, c], { stages: [stage("Job Initiation", { direct_move: true })] }));
  return { a, b, c };
}

const bodyRows = (table: HTMLElement) => within(table).getAllByRole("row").slice(1);
const chaptersShown = (table: HTMLElement) => bodyRows(table).map((r) => within(r).getAllByRole("cell")[1].textContent);

async function filterClient(value: string) {
  await userEvent.click(screen.getByRole("button", { name: "Filter Client" }));
  const panel = await screen.findByRole("dialog", { name: "Filter Client" });
  for (const box of within(panel).getAllByRole("checkbox")) {
    const label = box.closest("label")?.textContent ?? "";
    if (!label.includes(value)) await userEvent.click(box);
  }
  await userEvent.click(within(panel).getByRole("button", { name: "Apply" }));
}

describe("DirectStageTable (direct-move stage board)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.removeItem("workspace.overview");
    api.schedule.mockResolvedValue({ stage_name: "Job Initiation", date_from: "", date_to: "", items: [], truncated: false });
  });

  it("renders a table (not cards) sorted by due, with Due / Status buckets", async () => {
    setup();
    renderAt();
    const table = await screen.findByRole("table");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    const headers = within(table).getAllByRole("columnheader").map((h) => h.textContent?.replace(/[↑↓]/g, "").trim()).filter(Boolean);
    expect(headers).toEqual(["Chapter", "Job id", "Title", "Client", "PM", "With", "Pages", "Due", "Status", "Actions"]);
    expect(chaptersShown(table)).toEqual(["Ch B", "Ch C", "Ch A"]);
    const late = bodyRows(table)[0];
    expect(late).toHaveAttribute("data-sla", "Late");
    expect(bodyRows(table)[1]).toHaveAttribute("data-sla", "Due soon");
    expect(screen.getByText("3 of 3 chapters")).toBeInTheDocument();
  });

  it("filters by Client from the header, shows a chip, and Clear filters resets", async () => {
    setup();
    renderAt();
    const table = await screen.findByRole("table");
    await filterClient("Springer");
    await waitFor(() => expect(chaptersShown(table)).toEqual(["Ch C", "Ch A"]));
    expect(screen.getByLabelText("Active column filters")).toHaveTextContent("Client: Springer Publishing");
    expect(screen.getByText("2 of 3 chapters")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(chaptersShown(table)).toHaveLength(3));
    expect(screen.queryByLabelText("Active column filters")).not.toBeInTheDocument();
  });

  it("keeps filters and sort in the URL (dm_*)", async () => {
    setup();
    renderAt("/workspace?dm_client=Wolters%20Kluwer&dm_sort=chapter&dm_dir=desc");
    const table = await screen.findByRole("table");
    expect(chaptersShown(table)).toEqual(["Ch B"]);
    expect(screen.getByLabelText("Active column filters")).toHaveTextContent("Client: Wolters Kluwer");
  });

  it("sorts by Due (toggle to descending)", async () => {
    setup();
    renderAt();
    const table = await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Sort by Due" }));
    expect(chaptersShown(table)).toEqual(["Ch A", "Ch C", "Ch B"]);
    await userEvent.click(screen.getByRole("button", { name: "Sort by Chapter" }));
    expect(chaptersShown(table)).toEqual(["Ch A", "Ch B", "Ch C"]);
  });

  it("Select all picks only the filtered rows and the bar Move opens the group move for them", async () => {
    const { a, c } = setup();
    api.bulk.mockResolvedValue({ results: [a, c].map((x) => ({ task_id: x.id, status: "ok", message: null, item: { ...x, custody_status: "transitioned" } })) });
    chaptersMock.getBulkTransitionConfig.mockResolvedValue({ has_config: true, to: ["ma@example.com"], cc: [], subject: "s", body: "b", chapters: [] });
    renderAt();
    await screen.findByRole("table");
    await filterClient("Springer");
    await userEvent.click(await screen.findByRole("button", { name: "Select all (2 filtered)" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Bulk actions" })).getByRole("button", { name: /Move to next stage \(2\)/ }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByLabelText("To")).toHaveValue("ma@example.com"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Move 2 chapters" }));
    await waitFor(() => expect(api.bulk).toHaveBeenCalledWith(expect.objectContaining({ action: "move_next" })));
    expect([...api.bulk.mock.calls[0][0].task_ids].sort()).toEqual([a.id, c.id].sort());
  });

  it("exports exactly the filtered rows", async () => {
    setup();
    renderAt();
    await screen.findByRole("table");
    await filterClient("Springer");
    await userEvent.click(await screen.findByRole("button", { name: /Export to Excel \(2 rows\)/ }));
    expect(exporter.exportQueueToExcel).toHaveBeenCalledTimes(1);
    const [rows, , filtered] = exporter.exportQueueToExcel.mock.calls[0];
    expect((rows as { chapters: string }[]).map((r) => r.chapters)).toEqual(["Ch C", "Ch A"]);
    expect(filtered).toBe(true);
  });

  it("read-only viewers get no checkboxes or Move buttons", async () => {
    const x = makeItem({ ...direct, chapters: "Ch Z", stage_name: "Job Initiation", assignee_name: "someone.else" });
    api.getDashboard.mockResolvedValue(leadDashboard([x], { stages: [stage("Job Initiation", { direct_move: true, can_manage: false })] }));
    renderAt();
    const table = await screen.findByRole("table");
    expect(within(table).queryByRole("checkbox", { name: "Select Ch Z" })).not.toBeInTheDocument();
    expect(within(table).queryByRole("button", { name: /Move to/ })).not.toBeInTheDocument();
  });
});

describe("Production overview (manager)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.removeItem("workspace.overview");
  });

  const managerSetup = () => {
    const items = [
      makeItem({ stage_name: "Typesetting", chapters: "T1" }),
      makeItem({ stage_name: "Copyediting", chapters: "C1", delayed: true, delay_days: 3 }),
      makeItem({ stage_name: "Copyediting", chapters: "C2", custody_status: "returned_for_review", assignee_name: "priya.nair" }),
    ];
    api.getDashboard.mockResolvedValue(
      leadDashboard(items, { role: "manager", stages: [stage("Copyediting"), stage("Typesetting", { owner_name: "Li Wei" }), stage("Indexing"), stage("Proofing")] }),
    );
  };
  const cards = (overview: HTMLElement) => within(overview).getAllByRole("button").filter((b) => b.hasAttribute("aria-current"));

  it("defaults to With work, late stages first, idle stages folded", async () => {
    managerSetup();
    renderAt();
    const overview = await screen.findByRole("region", { name: "Stage overview" });
    expect(within(overview).getByRole("button", { name: "With work (2)" })).toHaveAttribute("aria-pressed", "true");
    const shown = cards(overview).map((b) => b.textContent ?? "");
    expect(shown).toHaveLength(2);
    expect(shown[0]).toMatch(/^Copyediting/);
    expect(shown[0]).toMatch(/1 with QA/);
    expect(shown[1]).toMatch(/Owner: Li Wei/);
    const idle = within(overview).getByRole("button", { name: /2 idle stages/ });
    await userEvent.click(idle);
    expect(cards(overview)).toHaveLength(4);
  });

  it("summary chips open the filtered chapter list", async () => {
    managerSetup();
    renderAt();
    const summary = await screen.findByRole("group", { name: "Production summary" });
    // Open and late counts live in the custody pulse; the overview doesn't repeat them.
    expect(summary).not.toHaveTextContent("active chapters");
    const pulse = screen.getByRole("region", { name: "Portfolio and custody pulse" });
    expect(within(pulse).getByRole("button", { name: /Open\s*3/ })).toBeInTheDocument();
    await userEvent.click(within(pulse).getByRole("button", { name: /Delayed\s*1/ }));
    expect(await screen.findByRole("tab", { name: /All chapters/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("C1")).toBeInTheDocument();
    expect(screen.queryByText("T1")).not.toBeInTheDocument();
  });

  it("switches to a sortable table", async () => {
    managerSetup();
    renderAt();
    const overview = await screen.findByRole("region", { name: "Stage overview" });
    await userEvent.click(within(overview).getByRole("button", { name: "Table" }));
    const table = within(overview).getByRole("table", { name: "Stages" });
    const headers = within(table).getAllByRole("columnheader").map((h) => h.textContent?.trim());
    expect(headers).toEqual(["Stage", "Owner", "Unassigned", "In progress", "With QA", "Ready", "Late", "On-time %"]);
    const names = () => within(table).getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell")[0].textContent);
    expect(names()).toEqual(["Copyediting", "Typesetting"]);
    await userEvent.click(within(table).getByRole("button", { name: "Sort by Stage" }));
    await userEvent.click(within(table).getByRole("button", { name: "Sort by Stage" }));
    expect(names()).toEqual(["Typesetting", "Copyediting"]);
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent("—");
  });
});
