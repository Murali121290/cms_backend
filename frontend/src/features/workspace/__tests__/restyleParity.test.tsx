import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderRoute } from "@/test/testUtils";

import type { BulkAction } from "../types";
import { bulkActionsFor } from "../utils/moves";
import { leadDashboard, makeItem, stage } from "./fixtures";

/**
 * Parity guard for the look-and-feel work: the buttons a lead sees on each chapter and the group moves the bar
 * offers must be exactly what the move rules (utils/moves) allow — the restyle may not add or drop an action.
 */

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
vi.mock("../utils/exportQueue", () => ({ exportQueueToExcel: vi.fn() }));
vi.mock("@/api/users", () => ({ usersApi: { list: vi.fn().mockResolvedValue([]) } }));
vi.mock("@/api/chapters", () => ({ chaptersApi: { getBulkTransitionConfig: vi.fn() } }));

import { WorkspacePage } from "../WorkspacePage";

const LEAD = "emily.clark";
const items = [
  makeItem({ chapters: "P-Unassigned", custody_status: "unassigned" }),
  makeItem({ chapters: "P-Working", custody_status: "in_progress", assignee_name: "priya.nair", qa_assignee: "david.miller" }),
  makeItem({ chapters: "P-WithQA", custody_status: "returned_for_review", assignee_name: "priya.nair", qa_assignee: LEAD }),
  makeItem({ chapters: "P-Ready", custody_status: "qa_approved", assignee_name: "priya.nair", qa_assignee: "david.miller" }),
  makeItem({ chapters: "P-Mine", custody_status: "in_progress", assignee_name: LEAD, qa_assignee: "david.miller" }),
];

const ROW_ACTION = /^(Assign|Reassign|Review|Move →|Move to .*|Mark complete.*)$/;

describe("Restyle parity: same actions as the move rules", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.removeItem("workspace.overview");
    localStorage.removeItem("workspace.groupBy");
    api.getDashboard.mockResolvedValue(leadDashboard(items, { stages: [stage("Copyediting")] }));
    api.schedule.mockResolvedValue({ stage_name: "Copyediting", date_from: "", date_to: "", items: [], truncated: false });
  });

  it("each chapter row keeps exactly today's buttons", async () => {
    renderRoute({ path: "/workspace", initialEntry: "/workspace?tab=queue", element: <WorkspacePage /> });
    await screen.findByRole("checkbox", { name: "Select P-Unassigned" });
    const rowButtons = (chapter: string) => {
      const row = screen.getByRole("checkbox", { name: `Select ${chapter}` }).closest("tr") as HTMLElement;
      return within(row).getAllByRole("button").map((b) => b.textContent?.trim() ?? "").filter((t) => ROW_ACTION.test(t));
    };
    expect(rowButtons("P-Unassigned")).toEqual(["Assign"]);
    expect(rowButtons("P-Working")).toEqual([]);
    expect(rowButtons("P-WithQA")).toEqual(["Review"]);
    expect(rowButtons("P-Ready")).toEqual(["Move →"]);
    for (const it of items) {
      const row = screen.getByRole("checkbox", { name: `Select ${it.chapters}` }).closest("tr") as HTMLElement;
      expect(within(row).getByRole("button", { name: `Activity for ${it.chapters}` })).toBeInTheDocument();
    }
  });

  it("the bulk bar offers each group move for exactly the chapters the rules allow", async () => {
    renderRoute({ path: "/workspace", initialEntry: "/workspace?tab=queue", element: <WorkspacePage /> });
    await screen.findByRole("checkbox", { name: "Select P-Unassigned" });
    await userEvent.click(screen.getByRole("checkbox", { name: "Select all visible" }));
    const bar = await screen.findByRole("region", { name: "Bulk actions" });
    expect(within(bar).getByText(`${items.length} selected`)).toBeInTheDocument();

    const allowed = (a: BulkAction) => items.filter((i) => bulkActionsFor(i, { viewer: LEAD, canManage: true }).includes(a)).length;
    const LABEL: Record<Exclude<BulkAction, "assign">, string> = { handback: "Hand back", approve: "Approve", rework: "Send back", move_next: "Move to next stage" };
    for (const a of ["handback", "approve", "rework", "move_next"] as const) {
      const n = allowed(a);
      const btn = within(bar).getByRole("button", { name: new RegExp(`^${LABEL[a]}`) });
      expect(btn).toHaveTextContent(n ? `${LABEL[a]} (${n})` : LABEL[a]);
      if (n) expect(btn).toBeEnabled();
      else expect(btn).toBeDisabled();
    }
    const assignN = allowed("assign");
    const assign = within(bar).getByRole("button", { name: /^Assign to…/ });
    if (assignN) expect(assign).toBeEnabled();
    else expect(assign).toBeDisabled();
  });

  it("Select all N in the bar ticks every selectable chapter in view", async () => {
    renderRoute({ path: "/workspace", initialEntry: "/workspace?tab=queue", element: <WorkspacePage /> });
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select P-Ready" }));
    const bar = await screen.findByRole("region", { name: "Bulk actions" });
    await userEvent.click(within(bar).getByRole("button", { name: `Select all ${items.length}` }));
    await waitFor(() => expect(within(bar).getByText(`${items.length} selected`)).toBeInTheDocument());
    expect(within(bar).queryByRole("button", { name: /^Select all/ })).not.toBeInTheDocument();
  });

  it("an owner of many stages gets a short subtitle and opens on a stage with work (URL stage still wins)", async () => {
    const many = ["Job Initiation", "Pre-editing", "Reprint", "Collation", "Archive", "Copyediting"].map((n) => stage(n));
    api.getDashboard.mockResolvedValue(leadDashboard(items, { stages: many }));
    const { unmount } = renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <WorkspacePage /> });
    expect(await screen.findByText(/Stage owner · 6 stages · 1 with work: Copyediting ·/)).toBeInTheDocument();
    expect(screen.queryByText(/Pre-editing, Reprint/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Stage")).toHaveTextContent("Copyediting");
    unmount();
    renderRoute({ path: "/workspace", initialEntry: "/workspace?stage=Reprint", element: <WorkspacePage /> });
    await waitFor(() => expect(screen.getByLabelText("Stage")).toHaveTextContent("Reprint"));
  });

  it("an empty stage links to the stages that have chapters", async () => {
    api.getDashboard.mockResolvedValue(leadDashboard(items, { stages: [stage("Indexing"), stage("Copyediting")] }));
    renderRoute({ path: "/workspace", initialEntry: "/workspace?stage=Indexing", element: <WorkspacePage /> });
    const nav = await screen.findByRole("navigation", { name: "Stages with chapters" });
    expect(nav).toHaveTextContent("No open chapters in Indexing");
    await userEvent.click(within(nav).getByRole("button", { name: /Copyediting/ }));
    await waitFor(() => expect(screen.queryByRole("navigation", { name: "Stages with chapters" })).not.toBeInTheDocument());
  });
});
