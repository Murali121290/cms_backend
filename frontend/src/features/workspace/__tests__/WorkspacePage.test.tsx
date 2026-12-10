import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosError, type AxiosResponse } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderRoute } from "@/test/testUtils";

import { employeeDashboard, leadDashboard, makeItem, stage } from "./fixtures";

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

describe("WorkspacePage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.removeItem("workspace.overview");
    api.schedule.mockResolvedValue({ stage_name: "Copyediting", date_from: "", date_to: "", items: [], truncated: false });
  });

  it("shows an error with Retry, then recovers", async () => {
    api.getDashboard.mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce(employeeDashboard([]));
    renderAt();
    expect(await screen.findByText("We couldn't load your workspace")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByText(/Nothing on your desk/)).toBeInTheDocument();
  });

  it("renders the employee view with sections and validates hand-back", async () => {
    const wip = makeItem({ chapters: "Ch03 Vector Spaces", custody_status: "in_progress", assignee_name: "priya.nair" });
    const rework = makeItem({ chapters: "Ch04 Pharmacology", custody_status: "in_progress", assignee_name: "priya.nair", rework_count: 1, rework_notes: "Fix refs" });
    api.getDashboard.mockResolvedValue(employeeDashboard([wip, rework]));
    api.handback.mockResolvedValue({ ...wip, custody_status: "returned_for_review" });
    renderAt();

    expect(await screen.findByRole("heading", { name: /Needs rework/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /With QA/ })).toBeInTheDocument();
    expect(screen.getByText("Fix refs")).toBeInTheDocument();

    const card = screen.getByRole("article", { name: "Ch03 Vector Spaces" });
    await userEvent.click(within(card).getByRole("button", { name: "Hand back" }));
    const dialog = await screen.findByRole("dialog");
    const submit = within(dialog).getByRole("button", { name: "Hand back for review" });
    expect(submit).toBeDisabled();
    for (const box of within(dialog).getAllByRole("checkbox")) await userEvent.click(box);
    await userEvent.type(within(dialog).getByRole("textbox"), "too short");
    expect(submit).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox"), " — 2 queries added");
    expect(submit).toBeEnabled();
    await userEvent.click(submit);
    await waitFor(() =>
      expect(api.handback).toHaveBeenCalledWith(wip.id, expect.objectContaining({ checklist_confirmed: true, expected_custody_status: "in_progress" })),
    );
  });

  it("renders the team lead board with the four custody columns", async () => {
    api.getDashboard.mockResolvedValue(
      leadDashboard([
        makeItem({ chapters: "Ch01 Introduction" }),
        makeItem({ chapters: "Ch05 Eigenvalues", custody_status: "returned_for_review", assignee_name: "priya.nair", handback_notes: "2 AQs" }),
      ]),
    );
    renderAt();
    expect(await screen.findByRole("region", { name: /Unassigned, 1 items/ })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /Assigned to QA, 1 items/ })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /Ready to move, 0 items/ })).toBeInTheDocument();
    expect(screen.getByText("2 AQs")).toBeInTheDocument();
  });

  it("renders manager stage cards and switches stage on click", async () => {
    api.getDashboard.mockResolvedValue(
      leadDashboard([makeItem({ stage_name: "Copyediting" }), makeItem({ stage_name: "Typesetting", chapters: "Ch09 Layout" })], {
        role: "manager",
        stages: [stage("Copyediting"), stage("Typesetting", { owner_name: "Li Wei" })],
      }),
    );
    renderAt();
    expect(await screen.findByText("Production overview")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Typesetting.*active/ }));
    expect(await screen.findByRole("article", { name: "Ch09 Layout" })).toBeInTheDocument();
  });

  it("lets admins/managers pick a process and hide idle stages", async () => {
    const dash = leadDashboard([makeItem({ stage_name: "Typesetting", chapters: "Ch09 Layout" })], {
      role: "manager",
      stages: [stage("Copyediting"), stage("Typesetting"), stage("Quality Control")],
    });
    api.getDashboard.mockResolvedValue({
      ...dash,
      pipeline: dash.pipeline ? { ...dash.pipeline, workflows: [{ workflow_name: "Books", stages: ["Quality Control", "Typesetting"] }] } : null,
    });
    renderAt();
    const overview = await screen.findByRole("region", { name: "Stage overview" });
    const cards = () => within(overview).getAllByRole("button").filter((b) => b.hasAttribute("aria-current")).map((b) => b.textContent ?? "");
    // "With work" is the default: idle stages fold into one line
    expect(cards()).toHaveLength(1);
    await userEvent.click(within(overview).getByRole("button", { name: /All stages \(3\)/ }));
    expect(cards()).toHaveLength(3);
    await userEvent.selectOptions(within(overview).getByLabelText(/Process/), "Books");
    expect(cards()[0]).toMatch(/^1\.Quality Control/);
    expect(cards()[1]).toMatch(/^2\.Typesetting/);
    await userEvent.click(within(overview).getByRole("button", { name: /With work \(1\)/ }));
    expect(cards()).toHaveLength(1);
    localStorage.removeItem("workspace.overview");
  });

  it("explains when a lead has no mapped stages", async () => {
    api.getDashboard.mockResolvedValue(leadDashboard([], { stages: [] }));
    renderAt();
    expect(await screen.findByText("No stages to show")).toBeInTheDocument();
  });

  it("filters the queue by search and the Completed chip (URL-synced)", async () => {
    api.getDashboard.mockResolvedValue(
      leadDashboard([
        makeItem({ chapters: "Ch01 Introduction" }),
        makeItem({ chapters: "Ch02 Linear Maps", custody_status: "in_progress", assignee_name: "priya.nair" }),
        makeItem({ chapters: "Ch00 Preface", custody_status: "transitioned", actual_end_date: "2026-11-10T10:00:00Z", completion_delay_days: 0 }),
      ]),
    );
    renderAt("/workspace?tab=queue");
    expect(await screen.findByText("Ch01 Introduction")).toBeInTheDocument();
    expect(screen.queryByText("Ch00 Preface")).not.toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox", { name: /search the queue/i }), { target: { value: "linear" } });
    await waitFor(() => expect(screen.queryByText("Ch01 Introduction")).not.toBeInTheDocument());
    expect(screen.getByText("Ch02 Linear Maps")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Clear filters/ }));
    await userEvent.click(screen.getByRole("button", { name: /^Completed/ }));
    expect(await screen.findByText("Ch00 Preface")).toBeInTheDocument();
    expect(screen.queryByText("Ch01 Introduction")).not.toBeInTheDocument();
  });

  it("shows columns in order, filters any column from its header and exports only the filtered rows", async () => {
    api.getDashboard.mockResolvedValue(
      leadDashboard([
        makeItem({ chapters: "01", project: "P1", client: "KLUPA02", client_name: "Wolters Kluwer Health" }),
        makeItem({ chapters: "02", project: "P2", client: "SPRNY00", client_name: "Springer Publishing" }),
        makeItem({ chapters: "03", project: "P2", client: "SPRNY00", client_name: "Springer Publishing" }),
      ]),
    );
    renderAt("/workspace?tab=queue");
    expect(await screen.findByText("Chapter 01")).toBeInTheDocument();

    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent ?? "").filter(Boolean);
    expect(headers.slice(0, 6).map((h) => h.replace(/[↑↓]/g, "").trim())).toEqual(["Client", "Project code", "PM", "Chapter", "Stage", "Due date"]);

    await userEvent.click(screen.getByRole("button", { name: "Filter Client" }));
    const panel = await screen.findByRole("dialog", { name: "Filter Client" });
    expect(within(panel).getByText("Springer Publishing").nextSibling?.textContent).toBe("2");
    await userEvent.click(within(panel).getByRole("checkbox", { name: /Wolters Kluwer Health/ }));
    await userEvent.click(within(panel).getByRole("button", { name: "Apply" }));

    await waitFor(() => expect(screen.queryByText("Chapter 01")).not.toBeInTheDocument());
    expect(screen.getByText("Chapter 02")).toBeInTheDocument();
    expect(screen.getByLabelText("Active column filters")).toHaveTextContent("Client: Springer Publishing");
    expect(screen.getByRole("button", { name: "Filter Client (1 selected)" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Export 2 rows \(filtered\)/ }));
    expect(exporter.exportQueueToExcel).toHaveBeenCalledTimes(1);
    const [rows, , filtered] = exporter.exportQueueToExcel.mock.calls[0];
    expect((rows as { chapters: string }[]).map((r) => r.chapters)).toEqual(["02", "03"]);
    expect(filtered).toBe(true);

    await userEvent.click(screen.getByRole("button", { name: "Remove Client filter" }));
    expect(await screen.findByText("Chapter 01")).toBeInTheDocument();
  });

  it("lists stages A-Z in a searchable picker", async () => {
    api.getDashboard.mockResolvedValue(
      leadDashboard([makeItem({ stage_name: "Typesetting", chapters: "Ch09 Layout" })], {
        role: "manager",
        stages: [stage("Typesetting"), stage("Copyediting"), stage("AQ Resolution")],
      }),
    );
    renderAt();
    await screen.findByText("Production overview");
    const trigger = document.getElementById("workspace-stage");
    expect(trigger).toHaveAttribute("aria-haspopup", "listbox");
    await userEvent.click(trigger as HTMLElement);
    const list = await screen.findByRole("listbox", { name: "Stages" });
    expect(within(list).getAllByRole("option").map((o) => o.textContent?.replace(/\d+$/, ""))).toEqual(["AQ Resolution", "Copyediting", "Typesetting"]);
    await userEvent.type(screen.getByRole("combobox", { name: "Search stages" }), "type");
    expect(within(list).getAllByRole("option")).toHaveLength(1);
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByRole("article", { name: "Ch09 Layout" })).toBeInTheDocument();
  });

  it("chapter list follows the selected stage; All stages shows everything", async () => {
    api.getDashboard.mockResolvedValue(
      leadDashboard(
        [makeItem({ stage_name: "Typesetting", chapters: "05" }), makeItem({ stage_name: "Copyediting", chapters: "06" })],
        { role: "manager", stages: [stage("Copyediting"), stage("Typesetting")] },
      ),
    );
    renderAt("/workspace?tab=queue&stage=Typesetting");
    expect(await screen.findByText("Chapter 05")).toBeInTheDocument();
    expect(screen.queryByText("Chapter 06")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Chapters · Typesetting/ })).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Stage" }), "all");
    expect(await screen.findByText("Chapter 06")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /All chapters/ })).toBeInTheDocument();
  });

  it("asks for confirmation before a bulk approve and shows per-item results", async () => {
    const a = makeItem({ chapters: "Ch05 Eigenvalues", custody_status: "returned_for_review", assignee_name: "priya.nair" });
    const b = makeItem({ chapters: "Ch01 Introduction" });
    api.getDashboard.mockResolvedValue(leadDashboard([a, b]));
    api.bulk.mockResolvedValue({ results: [{ task_id: a.id, status: "ok", message: null, item: { ...a, custody_status: "qa_approved" } }] });
    renderAt("/workspace?tab=queue");

    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Ch05 Eigenvalues" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Ch01 Introduction" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Bulk actions" })).getByRole("button", { name: /Approve \(1\)/ }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Approve 1 chapter")).toBeInTheDocument();
    expect(within(dialog).getByText(/will be skipped/)).toBeInTheDocument();
    expect(api.bulk).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm" }));

    await waitFor(() => expect(api.bulk).toHaveBeenCalledWith({ action: "approve", task_ids: [a.id, b.id], assignee: null, notify: true }));
    expect(await screen.findByText("1 done")).toBeInTheDocument();
  });

  it("hands back several In-progress cards from the board as a group", async () => {
    const a = makeItem({ chapters: "Ch01 Introduction", custody_status: "in_progress", assignee_name: "priya.nair" });
    const b = makeItem({ chapters: "Ch02 Linear Maps", custody_status: "in_progress", assignee_name: "priya.nair" });
    api.getDashboard.mockResolvedValue(leadDashboard([a, b]));
    api.bulk.mockResolvedValue({
      results: [a, b].map((x) => ({ task_id: x.id, status: "ok", message: null, item: { ...x, custody_status: "returned_for_review" } })),
    });
    renderAt();

    const column = await screen.findByRole("region", { name: /In progress, 2 items/ });
    await userEvent.click(within(column).getByRole("button", { name: "Select all (2)" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Bulk actions" })).getByRole("button", { name: /Hand back \(2\)/ }));

    const dialog = await screen.findByRole("dialog");
    const submit = within(dialog).getByRole("button", { name: "Hand back for review" });
    expect(submit).toBeDisabled();
    for (const box of within(dialog).getAllByRole("checkbox")) await userEvent.click(box);
    await userEvent.type(within(dialog).getByRole("textbox"), "Pre-edit done, AQs in file");
    await userEvent.click(within(dialog).getByRole("button", { name: /\+ Note for Ch01/ }));
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Extra note for Ch01/ }), "Fig 3 missing");
    expect(submit).toBeEnabled();
    await userEvent.click(submit);

    await waitFor(() =>
      expect(api.bulk).toHaveBeenCalledWith(
        expect.objectContaining({
          action: "handback",
          task_ids: expect.arrayContaining([a.id, b.id]),
          notes: "Pre-edit done, AQs in file",
          checklist_by_stage: { Copyediting: expect.arrayContaining([expect.objectContaining({ key: "track_changes", answer: true })]) },
          item_notes: { [a.id]: "Fig 3 missing" },
        }),
      ),
    );
    expect(await screen.findByText("2 done")).toBeInTheDocument();
  });

  it("uses the stage's own checklist: tick boxes plus Yes/No questions that need a detail", async () => {
    const preEdit = [
      { key: "qa_ran", label: "Pre-editing QA ran", kind: "confirm" as const },
      { key: "figures", label: "Figures tagged", kind: "confirm" as const },
      { key: "missing_item", label: "Any missing item?", kind: "question" as const },
    ];
    const wip = makeItem({ chapters: "Ch03 Vector Spaces", stage_name: "Pre-editing", custody_status: "in_progress", assignee_name: "priya.nair", handback_checklist: preEdit });
    api.getDashboard.mockResolvedValue(employeeDashboard([wip]));
    api.handback.mockResolvedValue({ ...wip, custody_status: "returned_for_review" });
    renderAt();

    await userEvent.click(within(await screen.findByRole("article", { name: "Ch03 Vector Spaces" })).getByRole("button", { name: "Hand back" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Pre-editing QA ran")).toBeInTheDocument();
    expect(within(dialog).queryByText("Track changes reviewed and clean")).not.toBeInTheDocument();
    const submit = within(dialog).getByRole("button", { name: "Hand back for review" });

    for (const box of within(dialog).getAllByRole("checkbox")) await userEvent.click(box);
    await userEvent.type(within(dialog).getByPlaceholderText(/What you did/), "Pre-edit done, see the notes");
    expect(within(dialog).getByText("1 checklist item to complete")).toBeInTheDocument();
    await userEvent.click(within(within(dialog).getByRole("group", { name: "Any missing item?" })).getByRole("button", { name: "Yes" }));
    expect(submit).toBeDisabled(); // Yes needs a detail
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Any missing item\? — details/ }), "Fig 3 missing");
    expect(submit).toBeEnabled();
    await userEvent.click(submit);

    await waitFor(() =>
      expect(api.handback).toHaveBeenCalledWith(wip.id, expect.objectContaining({
        checklist: [
          { key: "qa_ran", answer: true },
          { key: "figures", answer: true },
          { key: "missing_item", answer: "yes", detail: "Fig 3 missing" },
        ],
      })),
    );
  });

  it("shows the stage owner every checklist answer when reviewing", async () => {
    const item = makeItem({
      chapters: "Ch03 Vector Spaces",
      custody_status: "returned_for_review",
      assignee_name: "priya.nair",
      handback_notes: "Testing process",
      handback_checklist_answers: [
        { key: "qa_ran", label: "Pre-editing QA ran", kind: "confirm", answer: true, detail: null },
        { key: "missing_item", label: "Any missing item?", kind: "question", answer: "yes", detail: "Fig 3 missing" },
        { key: "query", label: "Any query?", kind: "question", answer: "no", detail: null },
      ],
    });
    api.getDashboard.mockResolvedValue(leadDashboard([item]));
    renderAt();
    await userEvent.click(within(await screen.findByRole("article", { name: "Ch03 Vector Spaces" })).getByRole("button", { name: "Review" }));
    const list = within(await screen.findByRole("dialog")).getByRole("region", { name: "Hand-back checklist" });
    expect(within(list).getByText("Pre-editing QA ran")).toBeInTheDocument();
    expect(within(list).getByText("Fig 3 missing")).toBeInTheDocument();
    expect(within(list).getByText("Any query?")).toBeInTheDocument();
  });

  it("group approve flags chapters whose hand-back checklist has a Yes", async () => {
    const flagged = makeItem({
      chapters: "Ch05 Eigenvalues",
      custody_status: "returned_for_review",
      assignee_name: "priya.nair",
      handback_checklist_answers: [{ key: "missing_item", label: "Any missing item?", kind: "question", answer: "yes", detail: "Fig 3 missing" }],
    });
    api.getDashboard.mockResolvedValue(leadDashboard([flagged]));
    renderAt("/workspace?tab=queue");
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Ch05 Eigenvalues" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Bulk actions" })).getByRole("button", { name: /Approve \(1\)/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/1 chapter has a “Yes” on the hand-back checklist/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Fig 3 missing/)).toBeInTheDocument();
  });

  it("assigning asks for a worker and a different QA person", async () => {
    const a = makeItem({ chapters: "Ch01 Introduction" });
    api.getDashboard.mockResolvedValue(leadDashboard([a]));
    api.assign.mockResolvedValue({ ...a, custody_status: "in_progress", assignee_name: "priya.nair", qa_assignee: "david.miller" });
    renderAt();
    await userEvent.click(within(await screen.findByRole("article", { name: "Ch01 Introduction" })).getByRole("button", { name: "Assign" }));
    const dialog = await screen.findByRole("dialog");
    const assign = within(dialog).getByRole("button", { name: "Assign" });
    await userEvent.click(within(within(dialog).getByRole("group", { name: /^Worker/ })).getByRole("radio", { name: /Priya Nair/ }));
    expect(assign).toBeDisabled();
    expect(within(dialog).getByText("Pick a QA person")).toBeInTheDocument();
    // the worker isn't offered as QA
    const qaGroup = within(dialog).getByRole("group", { name: /QA person/ });
    expect(within(qaGroup).queryByText("Priya Nair")).not.toBeInTheDocument();
    await userEvent.click(within(qaGroup).getByRole("radio", { name: /David Miller/ }));
    await userEvent.click(assign);
    await waitFor(() =>
      expect(api.assign).toHaveBeenCalledWith(a.id, expect.objectContaining({ assignee: "priya.nair", qa_assignee: "david.miller" })),
    );
  });

  it("a direct-move stage owner assigns a team member without a QA person", async () => {
    const a = makeItem({ chapters: "Ch01 Intro", custody_status: "unassigned", direct_move: true, next_stage: "Manuscript Analysis" });
    api.getDashboard.mockResolvedValue(leadDashboard([a], { stages: [stage("Copyediting", { direct_move: true })] }));
    api.assign.mockResolvedValue({ ...a, custody_status: "in_progress", assignee_name: "priya.nair" });
    renderAt();
    const table = await screen.findByRole("table");
    const row = within(table).getByText("Ch01 Intro").closest("tr") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Assign" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByRole("group", { name: /QA person/ })).not.toBeInTheDocument();
    expect(within(dialog).getByText(/no QA step/)).toBeInTheDocument();
    await userEvent.click(within(within(dialog).getByRole("group", { name: /^Worker/ })).getByRole("radio", { name: /Priya Nair/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Assign" }));
    await waitFor(() =>
      expect(api.assign).toHaveBeenCalledWith(a.id, expect.objectContaining({ assignee: "priya.nair", qa_assignee: null })),
    );
  });

  it("the QA person sees handed-back chapters under To QA and can review them", async () => {
    const qaItem = makeItem({
      chapters: "Ch04 Matrices", custody_status: "returned_for_review", assignee_name: "priya.nair", qa_assignee: "david.miller",
      handback_notes: "LE done, 2 AQs added.",
    });
    api.getDashboard.mockResolvedValue(employeeDashboard([qaItem], "david.miller"));
    renderAt();
    const section = (await screen.findByRole("heading", { name: /To QA/ })).closest("section") as HTMLElement;
    const card = within(section).getByRole("article", { name: "Ch04 Matrices" });
    expect(within(card).getByText("QA:")).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "QA review" }));
    expect(await screen.findByText(/QA review “Ch04 Matrices”/)).toBeInTheDocument();
  });

  it("the worker sees their hand-back as With QA and can't review it", async () => {
    const mine = makeItem({ chapters: "Ch04 Matrices", custody_status: "returned_for_review", assignee_name: "priya.nair", qa_assignee: "david.miller" });
    api.getDashboard.mockResolvedValue(employeeDashboard([mine]));
    renderAt();
    const card = await screen.findByRole("article", { name: "Ch04 Matrices" });
    expect(within(card).getByText(/With QA · David Miller|With QA · david\.miller/)).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: /review/i })).not.toBeInTheDocument();
  });

  it("group move lets the owner edit the hand-off email", async () => {
    const a = makeItem({ chapters: "Ch06 Tables", custody_status: "qa_approved", chapter_id: 601, assignee_name: "priya.nair" });
    api.getDashboard.mockResolvedValue(leadDashboard([a]));
    api.bulk.mockResolvedValue({ results: [{ task_id: a.id, status: "ok", message: null, item: { ...a, custody_status: "transitioned" } }] });
    chaptersMock.getBulkTransitionConfig.mockResolvedValue({
      has_config: true, to: ["ts-owner@example.com"], cc: ["pm@example.com"], subject: "Ch06 ready for Typesetting", body: "Hi,\n{chapter_table}",
      chapters: [{ chapter_id: 601, workflow_name: "WF", current_stage: "Copyediting", next_stage: "Typesetting", next_stage_due_date: "2026-12-09" }],
    });
    renderAt("/workspace?tab=queue");
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Ch06 Tables" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Bulk actions" })).getByRole("button", { name: /Move to next stage \(1\)/ }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByLabelText("To")).toHaveValue("ts-owner@example.com"));
    expect(within(dialog).getByText("Typesetting")).toBeInTheDocument();
    const subject = within(dialog).getByLabelText("Subject");
    await userEvent.clear(subject);
    await userEvent.type(subject, "Edited subject");
    await userEvent.type(within(dialog).getByLabelText(/Shipment notes/), "Batch 1");
    await userEvent.click(within(dialog).getByRole("button", { name: "Move 1 chapter" }));
    await waitFor(() =>
      expect(api.bulk).toHaveBeenCalledWith(expect.objectContaining({
        action: "move_next",
        notify: true,
        email: expect.objectContaining({ to: ["ts-owner@example.com"], cc: ["pm@example.com"], subject: "Edited subject", shipment_notes: "Batch 1" }),
      })),
    );
  });

  it("group move warns when the next stage has no owner email and can move without email", async () => {
    const a = makeItem({ chapters: "Ch07 Graphs", custody_status: "qa_approved", chapter_id: 701 });
    api.getDashboard.mockResolvedValue(leadDashboard([a]));
    api.bulk.mockResolvedValue({ results: [{ task_id: a.id, status: "ok", message: null, item: { ...a, custody_status: "transitioned" } }] });
    chaptersMock.getBulkTransitionConfig.mockResolvedValue({ has_config: true, to: ["{next_stage_owner_emails}"], cc: [], subject: "s", body: "b", chapters: [] });
    renderAt("/workspace?tab=queue");
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Ch07 Graphs" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Bulk actions" })).getByRole("button", { name: /Move to next stage \(1\)/ }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByLabelText("To")).toHaveValue("{next_stage_owner_emails}"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Move 1 chapter" }));
    expect(await screen.findByText("No next stage owner configured")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Move without email" }));
    await waitFor(() => expect(api.bulk).toHaveBeenCalledWith(expect.objectContaining({ action: "move_next", notify: false })));
  });

  it("a direct-move stage shows a chapter table with Move to next stage", async () => {
    const a = makeItem({ chapters: "Ch01 Intro", custody_status: "unassigned", direct_move: true, next_stage: "Manuscript Analysis" });
    const b = makeItem({ chapters: "Ch02 Body", custody_status: "unassigned", direct_move: true, next_stage: "Manuscript Analysis" });
    api.getDashboard.mockResolvedValue(leadDashboard([a, b], { stages: [stage("Copyediting", { direct_move: true })] }));
    renderAt();
    const table = await screen.findByRole("table");
    expect(screen.queryByRole("region", { name: /Assigned to QA/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    const row = within(table).getByText("Ch01 Intro").closest("tr") as HTMLElement;
    expect(within(row).getByRole("button", { name: /Move to Manuscript Analysis/ })).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Assign" })).toBeInTheDocument();   // stage owner assigns a team member
    await userEvent.click(screen.getByRole("button", { name: "Select all (2)" }));
    const bar = screen.getByRole("region", { name: "Bulk actions" });
    expect(within(bar).getByRole("button", { name: /Move to next stage \(2\)/ })).toBeEnabled();
    expect(within(bar).getByRole("button", { name: /Assign to/ })).toBeEnabled();   // owner assigns a team member, no QA
  });

  it("group move across two stages asks which stage to move and moves only that one", async () => {
    const le = [1, 2].map((n) => makeItem({ chapters: `LE ${n}`, stage_name: "Copyediting", custody_status: "qa_approved", chapter_id: 900 + n }));
    const ts = [3].map((n) => makeItem({ chapters: `TS ${n}`, stage_name: "Typesetting", custody_status: "qa_approved", chapter_id: 900 + n }));
    api.getDashboard.mockResolvedValue(leadDashboard([...le, ...ts], { role: "manager", stages: [stage("Copyediting"), stage("Typesetting")] }));
    api.bulk.mockResolvedValue({ results: le.map((x) => ({ task_id: x.id, status: "ok", message: null, item: { ...x, custody_status: "transitioned" } })) });
    chaptersMock.getBulkTransitionConfig.mockResolvedValue({ has_config: true, to: ["next@example.com"], cc: [], subject: "s", body: "b", chapters: [] });
    renderAt("/workspace?tab=queue&stage=Copyediting");
    await screen.findByRole("checkbox", { name: "Select LE 1" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Stage" }), "all");
    for (const x of [...le, ...ts]) await userEvent.click(await screen.findByRole("checkbox", { name: `Select ${x.chapters}` }));
    await userEvent.click(within(screen.getByRole("region", { name: "Bulk actions" })).getByRole("button", { name: /Move to next stage \(3\)/ }));
    const chooser = await screen.findByRole("dialog", { name: /Move one stage at a time/ });
    await userEvent.click(within(chooser).getByRole("button", { name: /Copyediting.*2 chapters/ }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByLabelText("To")).toHaveValue("next@example.com"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Move 2 chapters" }));
    await waitFor(() => expect(api.bulk).toHaveBeenCalledWith(expect.objectContaining({ action: "move_next", task_ids: le.map((x) => x.id) })));
  });

  it("an employee moves their own direct-move chapters from My workspace", async () => {
    const mine = [1, 2].map((n) => makeItem({ chapters: `MA ${n}`, stage_name: "Manuscript Analysis", custody_status: "in_progress",
      assignee_name: "priya.nair", direct_move: true, chapter_id: 950 + n, next_stage: "Language Editing" }));
    api.getDashboard.mockResolvedValue(employeeDashboard(mine));
    api.bulk.mockResolvedValue({ results: mine.map((x) => ({ task_id: x.id, status: "ok", message: null, item: { ...x, custody_status: "transitioned" } })) });
    chaptersMock.getBulkTransitionConfig.mockResolvedValue({ has_config: true, to: ["le@example.com"], cc: [], subject: "s", body: "b", chapters: [] });
    renderAt();
    const section = (await screen.findByRole("heading", { name: /In stage — yours to move on/ })).closest("section") as HTMLElement;
    expect(within(section).getAllByRole("button", { name: /Move to Language Editing/ })).toHaveLength(2);
    expect(screen.queryByRole("heading", { name: /^In progress/ })).toBeInTheDocument();
    await userEvent.click(within(section).getByRole("button", { name: "Select all (2)" }));
    await userEvent.click(within(section).getByRole("button", { name: "Move to next stage (2)" }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByLabelText("To")).toHaveValue("le@example.com"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Move 2 chapters" }));
    await waitFor(() => expect(api.bulk).toHaveBeenCalledWith(expect.objectContaining({ action: "move_next", task_ids: mine.map((x) => x.id) })));
  });

  it("caps the group assign due date at the stage due", async () => {
    const a = makeItem({ chapters: "Ch01 Introduction", stage_due_date: "2099-01-02" });
    api.getDashboard.mockResolvedValue(leadDashboard([a]));
    api.bulk.mockResolvedValue({ results: [{ task_id: a.id, status: "ok", message: null, item: { ...a, custody_status: "in_progress" } }] });
    renderAt("/workspace?tab=queue");

    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Ch01 Introduction" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Bulk actions" })).getByRole("button", { name: /Assign to/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Priya Nair|priya\.nair/ }));

    const dialog = await screen.findByRole("dialog");
    const due = within(dialog).getByLabelText("Due date") as HTMLInputElement;
    expect(due).toHaveAttribute("max", "2099-01-02");
    fireEvent.change(due, { target: { value: "2099-01-09" } });
    expect(within(dialog).getByRole("button", { name: "Confirm" })).toBeDisabled();
    fireEvent.change(due, { target: { value: "2099-01-01" } });
    // a QA person is required (and the worker isn't offered as QA)
    expect(within(dialog).getByRole("button", { name: "Confirm" })).toBeDisabled();
    expect(within(dialog).queryByRole("radio", { name: /Priya Nair/ })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("radio", { name: /David Miller/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm" }));
    await waitFor(() =>
      expect(api.bulk).toHaveBeenCalledWith(expect.objectContaining({ action: "assign", planned_end_date: "2099-01-01T23:59:59", qa_assignee: "david.miller" })),
    );
  });

  it("shows the conflict dialog when the task changed on the server (409)", async () => {
    const item = makeItem({ chapters: "Ch05 Eigenvalues", custody_status: "returned_for_review", assignee_name: "priya.nair" });
    api.getDashboard.mockResolvedValue(leadDashboard([item]));
    api.review.mockRejectedValue(
      new AxiosError("conflict", "ERR_BAD_REQUEST", undefined, undefined, {
        status: 409,
        data: { detail: { code: "CUSTODY_CONFLICT", message: "Already approved by Hannah", current: { ...item, custody_status: "qa_approved" } } },
      } as AxiosResponse),
    );
    renderAt();
    const card = await screen.findByRole("article", { name: "Ch05 Eigenvalues" });
    await userEvent.click(within(card).getByRole("button", { name: "Review" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Approve" }));

    expect(await screen.findByText("This task changed while you were looking at it")).toBeInTheDocument();
    expect(screen.getByText("Already approved by Hannah")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh to see latest" })).toBeInTheDocument();
  });

  it("requires notes before sending work back for rework", async () => {
    const item = makeItem({ custody_status: "returned_for_review", assignee_name: "priya.nair" });
    api.getDashboard.mockResolvedValue(leadDashboard([item]));
    renderAt();
    const card = await screen.findByRole("article", { name: item.chapters });
    await userEvent.click(within(card).getByRole("button", { name: "Review" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByText("Send back for rework", { selector: "b" }));
    expect(within(dialog).getByRole("button", { name: "Send back for rework" })).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox"), "Fix the tables");
    expect(within(dialog).getByRole("button", { name: "Send back for rework" })).toBeEnabled();
  });
});
