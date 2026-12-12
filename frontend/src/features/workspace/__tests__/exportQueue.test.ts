import { describe, expect, it, vi } from "vitest";

const xlsx = vi.hoisted(() => ({
  utils: { json_to_sheet: vi.fn(() => ({ "!ref": "A1:P2" })), book_new: vi.fn(() => ({})), book_append_sheet: vi.fn() },
  writeFile: vi.fn(),
}));
vi.mock("xlsx", () => xlsx);

import { exportQueueToExcel } from "../utils/exportQueue";
import { makeItem } from "./fixtures";

const HEADERS = ["Client", "Project Code", "PM", "Chapter", "Stage", "Due Date", "Status", "Assignee", "Priority", "MSS Pages", "CE Pages", "Start Date", "SLA Status", "Completed On", "Client Code", "Chapter No"];

describe("exportQueueToExcel", () => {
  it("keeps the Queue sheet and its 16 columns; only the file name changes for a selection", () => {
    const item = makeItem({ chapters: "Ch 1", project: "JOB1" });
    exportQueueToExcel([item], (u) => u ?? "Unassigned");
    exportQueueToExcel([item], (u) => u ?? "Unassigned", true);
    exportQueueToExcel([item], (u) => u ?? "Unassigned", false, "selected");
    const rows = xlsx.utils.json_to_sheet.mock.calls[0][0] as Record<string, unknown>[];
    expect(Object.keys(rows[0])).toEqual(HEADERS);
    expect(xlsx.utils.book_append_sheet.mock.calls.every((c) => c[2] === "Queue")).toBe(true);
    const names = xlsx.writeFile.mock.calls.map((c) => String(c[1]).replace(/_\d{4}-\d{2}-\d{2}\.xlsx$/, ""));
    expect(names).toEqual(["workspace_queue", "workspace_queue_filtered", "workspace_queue_selected"]);
  });
});
