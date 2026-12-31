import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { EcProjects } from "@/pages/EcProjects";
import { EcBatch } from "@/pages/EcBatch";
import { EcDashboard } from "@/pages/EcDashboard";
import { EcTool } from "@/pages/EcTool";

const project = (over: Record<string, unknown> = {}) => ({
  id: 7, client: "Wolters Kluwer Health", client_code: "KLUPA02", title: "Sports Rehab", edition: "4", isbn: "978123",
  author: "Demo Author", expected_chapters: 33, assignee: null, setup: {}, chapters: 16, latest_version: 2, output_stale: true,
  status: "in_progress", owner_id: 1, owner_name: "Pat M", created_at: "2026-12-17T09:00:00Z", updated_at: "2026-12-18T09:00:00Z",
  mine: true, can_edit: true, files_purged: false, last_run: null, batches: 2, ...over,
});

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("EC Tool projects", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("lists my projects, switches to Team, and marks others' projects view only", async () => {
    const urls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url: any) => {
      const u = String(url);
      urls.push(u);
      if (u.includes("scope=team")) return json([project(), project({ id: 8, title: "Urology Guide", mine: false, can_edit: false, owner_name: "Priya S" })]);
      return json([project()]);
    });
    render(<MemoryRouter><EcProjects /></MemoryRouter>);
    expect(await screen.findByText("Sports Rehab")).toBeInTheDocument();
    expect(screen.getByText("16 / 33")).toBeInTheDocument();
    expect(screen.getByText("out of date")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Team" }));
    expect(await screen.findByText("Urology Guide")).toBeInTheDocument();
    expect(urls.some((u) => u.endsWith("/projects?scope=team"))).toBe(true);
    const row = screen.getByText("Urology Guide").closest("tr")!;
    expect(within(row).getByText("view only")).toBeInTheDocument();
    expect(within(row).queryByText("+ Batch")).toBeNull();
    fireEvent.change(screen.getByLabelText("Search projects"), { target: { value: "urology" } });
    expect(screen.queryByText("Sports Rehab")).toBeNull();
  });

  it("merges a batch with the user's replace / keep choices", async () => {
    const batch = {
      id: 31, n: 3, label: null, status: "review", user_name: "Pat M", files: 3, n_new: 0, n_replaced: 0, n_updated: 0, n_kept: 0,
      output_version: null, created_at: "2026-12-18T09:00:00Z", merged_at: null,
      summary: { plan: {
        conflicts: [
          { key: "ch:0009", sheet: "Ch 9", old: [{ rel: "Chapter 9.docx", batch: 2, figs: 18, refs: 42 }], new: [{ rel: "Chapter 9 rev.docx", figs: 18, refs: 44 }] },
          { key: "ch:0012", sheet: "Ch 12", old: [{ rel: "Chapter 12.docx", batch: 2, figs: 11, refs: 20 }], new: [{ rel: "Chapter 12 v2.docx", figs: 10, refs: 20 }] },
        ],
        new_keys: ["ch:0017"], updated_keys: [], sheets: { "ch:0017": "Ch 17" },
      } },
    };
    let posted: any = null;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url: any, init?: any) => {
      const u = String(url);
      if (u.endsWith("/projects/7")) return json({ project: project(), batches: [batch], runs: [{ id: 5, batch_id: 31, kind: "read", status: "done", progress: 1, files: 3, chapters: 3, started_at: "2026-12-18T09:00:00Z", finished_at: "2026-12-18T09:00:40Z", duration_s: 40 }] });
      if (u.endsWith("/batches/31/merge")) {
        posted = JSON.parse(init.body);
        return json({ batch: { ...batch, status: "merged" }, summary: { new: ["Ch 17"], replaced: ["Ch 9"], updated: [], kept: ["Ch 1"], lost: [], dropped_old: [], not_used: [] } });
      }
      return json({});
    });
    render(<MemoryRouter initialEntries={["/ec-tool/projects/7/batch?b=31"]}><Routes><Route path="/ec-tool/projects/:id/batch" element={<EcBatch />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("2 sheet(s) are already in the project")).toBeInTheDocument();
    const ch12 = screen.getByTestId("conflict-Ch 12");
    fireEvent.click(within(ch12).getByRole("radio", { name: "Keep old" }));
    fireEvent.click(screen.getByText(/Merge into the project/));
    await waitFor(() => expect(posted).not.toBeNull());
    expect(posted.decisions).toEqual({ "ch:0009": "replace", "ch:0012": "keep" });
    expect(await screen.findByText("Batch 3 merged")).toBeInTheDocument();
    expect(screen.getByText("Ch 17 new")).toBeInTheDocument();
  });

  it("dashboard: one filter row drives the key figures, the chart and the runs table", async () => {
    const calls: string[] = [];
    const run = (id: number, status: string) => ({ id, project_id: 7, batch_id: 1, kind: "read", status, progress: status === "running" ? 0.4 : 1, message: null,
      user_id: 1, user_name: "Pat M", files: 4, chapters: 4, started_at: "2026-12-18T09:00:00Z", finished_at: status === "running" ? null : "2026-12-18T09:01:00Z",
      duration_s: 60, error: status === "failed" ? "No readable Word files" : null, output_version: null, project_title: "Sports Rehab", project_edition: "4", client: "Wolters Kluwer Health" });
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url: any) => {
      const u = String(url);
      calls.push(u);
      const failedOnly = u.includes("status=failed");
      const runs = failedOnly ? [run(2, "failed")] : [run(1, "done"), run(2, "failed"), run(3, "running")];
      return json({
        from: "2026-11-19", to: "2026-12-18",
        kpis: { projects: 1, runs: runs.length, chapters: failedOnly ? 0 : 4, avg_s_per_chapter: failedOnly ? null : 15, running: failedOnly ? 0 : 1, failed: 1 },
        per_day: [{ date: "2026-12-17", runs: 0, chapters: 0, failed: 0 }, { date: "2026-12-18", runs: runs.length, chapters: 4, failed: 1 }],
        running: runs.filter((r) => r.status === "running"), runs, total: runs.length,
        options: { users: [{ id: 1, name: "Pat M" }], clients: ["Wolters Kluwer Health"], projects: [{ id: 7, title: "Sports Rehab 4e" }] },
      });
    });
    render(<MemoryRouter><EcDashboard /></MemoryRouter>);
    expect(await screen.findByText("No readable Word files")).toBeInTheDocument();
    expect(within(screen.getByTestId("kpi-Runs")).getByText("3")).toBeInTheDocument();
    expect(within(screen.getByTestId("kpi-Avg time per chapter")).getByText("15 s")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "failed" } });
    await waitFor(() => expect(within(screen.getByTestId("kpi-Runs")).getByText("1")).toBeInTheDocument());
    expect(calls[calls.length - 1]).toContain("status=failed");
    expect(screen.getByText("Nothing running.")).toBeInTheDocument();
    expect(within(screen.getByTestId("runs-table")).getAllByText("Sports Rehab")).toHaveLength(1);
    fireEvent.click(screen.getByRole("radio", { name: "7 days" }));
    await waitFor(() => expect(calls[calls.length - 1]).toContain("days=7"));
    expect(screen.getByText("Export to Excel").closest("a")!.getAttribute("href")).toContain("status=failed");
  });

  it("workbench in project mode: loads the project's chapters, saves edits, builds the next version", async () => {
    const ch = { file: "Chapter 1.docx", n: 1, sheet: "Ch 1", title: "Intro", author: "A", msp: 10, words: 2500, refs: 5, tables: 0, boxes: 0, item1_label: "Boxes",
      figs: ["1.1"], errors: [], art: [{ label: "1.1", type: "", note: "" }], perms: [], flags: [], ev: {}, pkey: "ch:0001",
      reviewed: { by: "PM1", at: "2026-12-31T10:00:00" } };  // Fill template opens only when every chapter is reviewed (step 3)
    const puts: any[] = [];
    let built = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url: any, init?: any) => {
      const u = String(url);
      if (u.endsWith("/projects/7/state") && (!init || init.method === undefined)) {
        return json({ project: project(), chapters: [ch], files: [ch], grouping: null, overrides: {}, art_meta: [], pickups: null, book: { title: "Sports Rehab, 4e" } });
      }
      if (u.endsWith("/projects/7/state")) {
        puts.push(JSON.parse(init.body));
        return json({ ok: true });
      }
      if (u.endsWith("/projects/7/build")) {
        built = true;
        return json({ filename: "EC_Log_Sports-Rehab_v3.xlsx", version: 3, xlsx_base64: btoa("PK"), writes: [], warnings: [], comparison: null, grids: null, castoff: null,
          sanity: { dropdowns_kept: true, external_links: 0, custom_xml: 0, recalc_on_open: true, opens: true } });
      }
      return json({});
    });
    render(<MemoryRouter><EcTool projectId={7} /></MemoryRouter>);
    expect(await screen.findByText("Sports Rehab, 4e")).toBeInTheDocument();
    expect(screen.queryByTestId("docs-input")).toBeNull(); // files come in batches, not here
    expect(screen.getByText("latest output v2")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Fill template" }));
    await waitFor(() => expect(built).toBe(true));
    expect(puts.length).toBeGreaterThan(0);
    expect(puts[0].chapters[0].pkey).toBe("ch:0001");
    expect(await screen.findByText("latest output v3")).toBeInTheDocument();
  });
});
