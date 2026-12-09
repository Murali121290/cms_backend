import { fireEvent, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderRoute } from "@/test/testUtils";

import { makeItem } from "./fixtures";

const schedule = vi.hoisted(() => ({ data: { items: [] as unknown[], truncated: false } }));
vi.mock("../hooks/useSchedule", () => ({
  useSchedule: () => ({ data: schedule.data, isLoading: false, isError: false, error: null, refetch: vi.fn() }),
}));

const ui = vi.hoisted(() => ({
  todayKey: "2026-11-20",
  nowMs: new Date("2026-11-20T10:00:00Z").getTime(),
  items: [],
  canManage: () => false,
  nameOf: (u: string | null | undefined) => u ?? "",
  open: { activity: vi.fn(), assign: vi.fn(), assignWork: vi.fn() },
}));
vi.mock("../WorkspaceContext", () => ({ useWorkspaceUi: () => ui }));

import { ScheduleView } from "../components/ScheduleView";

const renderView = () =>
  renderRoute({ path: "/workspace", initialEntry: "/workspace", element: <ScheduleView stage="Copyediting" people={[]} /> });

describe("ScheduleView name links", () => {
  beforeEach(() => ui.open.activity.mockReset());

  it("links the chapter to its folder page and the project to the project page without opening activity", () => {
    const item = makeItem({ chapters: "Ch07 Graphs", project: "CUP-MATH-26", project_id: 12, chapter_id: 345 });
    schedule.data = { items: [item], truncated: false };
    renderView();

    const chapter = screen.getByRole("link", { name: "Ch07 Graphs" });
    expect(chapter).toHaveAttribute("href", "/projects/12/chapters/345");
    expect(chapter).toHaveClass("hover:underline");
    expect(screen.getByRole("link", { name: "CUP-MATH-26" })).toHaveAttribute("href", "/projects/12");

    fireEvent.click(chapter);
    expect(ui.open.activity).not.toHaveBeenCalled();
  });

  it("keeps the row click / keyboard behaviour that opens activity", () => {
    const item = makeItem({ chapters: "Ch08 Trees", project_id: 12, chapter_id: 346 });
    schedule.data = { items: [item], truncated: false };
    renderView();

    const row = screen.getByTitle("Open activity");
    fireEvent.click(row);
    expect(ui.open.activity).toHaveBeenCalledWith(item);
    fireEvent.keyDown(row, { key: "Enter" });
    expect(ui.open.activity).toHaveBeenCalledTimes(2);
  });

  it("shows plain text when ids are missing", () => {
    schedule.data = { items: [makeItem({ chapters: "Ch09 Plain", project_id: null, chapter_id: null })], truncated: false };
    renderView();
    expect(screen.getByText("Ch09 Plain").closest("a")).toBeNull();
  });
});
