import { fireEvent, screen, waitFor, within } from "@testing-library/react";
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
vi.mock("@/api/chapters", () => ({ chaptersApi: { getBulkTransitionConfig: vi.fn() } }));

import { WorkspacePage } from "../WorkspacePage";

const renderAt = () => renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
const day = (n: number) => `${toDayKey(addDays(new Date(), n))}T12:00:00`;
const direct = { stage_name: "Job Initiation", custody_status: "in_progress" as const, direct_move: true, next_stage: "Manuscript Analysis", assignee_name: "priya.nair" };

function setup() {
  const items = [
    makeItem({ ...direct, chapter_id: 801, project_id: 80, chapters: "Ch A", project: "JOB1", project_title: "Book One", client_name: "Springer Publishing", planned_end_date: day(10) }),
    makeItem({ ...direct, chapter_id: 802, project_id: 80, chapters: "Ch B", project: "JOB1", project_title: "Book One", client_name: "Springer Publishing", planned_end_date: day(-2), delayed: true, delay_days: 2 }),
    makeItem({ ...direct, chapter_id: 803, project_id: 81, chapters: "Ch C", project: "JOB2", project_title: "Book Two", client_name: "Wolters Kluwer", planned_end_date: day(1) }),
    makeItem({ ...direct, chapter_id: 804, project_id: 81, chapters: "Ch D", project: "JOB2", project_title: "Book Two", client_name: "Wolters Kluwer", planned_end_date: day(3) }),
  ];
  api.getDashboard.mockResolvedValue(leadDashboard(items, { stages: [stage("Job Initiation", { direct_move: true })] }));
  return items;
}

const rowBox = (chapter: string) => screen.getByRole("checkbox", { name: `Select ${chapter}` });
const groupHead = (key: string) => within(document.querySelector(`tr[data-group="${key}"]`) as HTMLElement).getByRole("button");
const groupHeads = () => [...document.querySelectorAll("tr[data-group]")].map((r) => within(r as HTMLElement).getByRole("button"));
const bar = () => screen.getByRole("region", { name: "Bulk actions" });

describe("Workspace selection and grouping (presentation only)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.removeItem("workspace.overview");
    localStorage.removeItem("workspace.groupBy");
    api.schedule.mockResolvedValue({ stage_name: "Job Initiation", date_from: "", date_to: "", items: [], truncated: false });
  });

  it("groups by project, closed by default; a click opens one; Expand all opens every group", async () => {
    setup();
    renderAt();
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Project" }));
    const heads = groupHeads();
    expect(heads.map((h) => h.textContent)).toEqual([
      expect.stringContaining("JOB1"),
      expect.stringContaining("JOB2"),
    ]);
    heads.forEach((h) => expect(h).toHaveAttribute("aria-expanded", "false"));
    expect(heads[0]).toHaveTextContent("Book One · Springer Publishing");
    expect(heads[0]).toHaveTextContent("2 chapters");
    expect(heads[0]).toHaveTextContent("1 late");
    expect(screen.queryByRole("checkbox", { name: "Select Ch A" })).not.toBeInTheDocument();
    await userEvent.click(heads[0]);
    expect(rowBox("Ch A")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Select Ch C" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Expand all" }));
    expect(rowBox("Ch C")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Collapse all" }));
    expect(screen.queryByRole("checkbox", { name: "Select Ch A" })).not.toBeInTheDocument();
    expect(localStorage.getItem("workspace.groupBy")).toBe("project");
  });

  it("a group's box selects its chapters without opening it, and shows 'some' when part is ticked", async () => {
    setup();
    renderAt();
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Project" }));
    const groupBox = screen.getByRole("checkbox", { name: "Select all in JOB2" });
    await userEvent.click(groupBox);
    expect(within(bar()).getByText("2 selected")).toBeInTheDocument();
    expect(groupHeads().map((h) => h.getAttribute("aria-expanded"))).toEqual(["false", "false"]);
    const header = screen.getByRole("checkbox", { name: "Select all visible" }) as HTMLInputElement;
    expect(header.indeterminate).toBe(true);
    await userEvent.click(groupHead("JOB2"));
    await userEvent.click(rowBox("Ch C"));
    expect((screen.getByRole("checkbox", { name: "Select all in JOB2" }) as HTMLInputElement).indeterminate).toBe(true);
  });

  it("Shift-click selects the range between two rows", async () => {
    setup();
    renderAt();
    await screen.findByRole("table");
    await userEvent.click(rowBox("Ch B"));
    const user = userEvent.setup();
    await user.keyboard("{Shift>}");
    await user.click(rowBox("Ch A"));
    await user.keyboard("{/Shift}");
    expect(within(bar()).getByText("4 selected")).toBeInTheDocument();
  });

  it("Ctrl+A selects all in view and Deselect all clears", async () => {
    setup();
    renderAt();
    await screen.findByRole("table");
    fireEvent.keyDown(document.body, { key: "a", ctrlKey: true });
    await waitFor(() => expect(within(bar()).getByText("4 selected")).toBeInTheDocument());
    await userEvent.click(within(bar()).getByRole("button", { name: "Deselect all" }));
    expect(screen.queryByRole("region", { name: "Bulk actions" })).not.toBeInTheDocument();
  });

  it("Export selected sends exactly the ticked chapters with the 'selected' file name", async () => {
    setup();
    renderAt();
    await screen.findByRole("table");
    await userEvent.click(rowBox("Ch C"));
    await userEvent.click(rowBox("Ch A"));
    await userEvent.click(within(bar()).getByRole("button", { name: "Export selected" }));
    expect(exporter.exportQueueToExcel).toHaveBeenCalledTimes(1);
    const [rows, , filtered, kind] = exporter.exportQueueToExcel.mock.calls[0];
    expect((rows as { chapters: string }[]).map((r) => r.chapters).sort()).toEqual(["Ch A", "Ch C"]);
    expect(filtered).toBe(false);
    expect(kind).toBe("selected");
  });
});
