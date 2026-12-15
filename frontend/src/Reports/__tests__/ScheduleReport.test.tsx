import { fireEvent, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ScheduleReport from "@/Reports/ScheduleReport";
import { rolesApi } from "@/api/workflow";
import { useSessionStore } from "@/stores/sessionStore";
import { renderRoute } from "@/test/testUtils";

const downloadStyledXlsx = vi.fn();

vi.mock("@/utils/styledExcelExport", () => ({
  downloadStyledXlsx: (...args: unknown[]) => downloadStyledXlsx(...args),
}));

vi.mock("@/api/workflow", async () => {
  const actual = await vi.importActual<typeof import("@/api/workflow")>("@/api/workflow");
  return {
    ...actual,
    rolesApi: {
      ...actual.rolesApi,
      listActive: vi.fn(),
    },
  };
});

vi.mock("@/api/client", () => ({
  default: {
    get: vi.fn(),
  },
}));

import api from "@/api/client";

const stageDetailsData = [
  {
    id: 1,
    client: "SPRNY00",
    project: "Giardino_4e_189565",
    chapters: "00",
    project_manager_name: "pm_user",
    assignee_name: "ed_user",
    planned_start_date: "2020-01-01",
    planned_end_date: "2020-01-05",
    actual_start_date: "2020-01-02",
    actual_end_date: null,
    stage_name: "Copyediting",
    workflow: "Standard XML",
    complexity_level: null,
    stage_level: 1,
    sla: 3,
    stage_status: "In-progress",
    delayed: true,
    delay_days: 5,
    remarks: null,
  },
  {
    id: 2,
    client: "SPRNY00",
    project: "Giardino_4e_189565",
    chapters: "02",
    project_manager_name: "pm_user",
    assignee_name: "ed_user",
    planned_start_date: "2026-12-01",
    planned_end_date: "2026-12-30",
    actual_start_date: "2026-12-02",
    actual_end_date: null,
    stage_name: "Copyediting",
    workflow: "Standard XML",
    complexity_level: null,
    stage_level: 1,
    sla: 3,
    stage_status: "In-progress",
    delayed: false,
    delay_days: 0,
    remarks: null,
  },
  {
    id: 3,
    client: "SPRNY00",
    project: "Giardino_4e_189565",
    chapters: "03",
    project_manager_name: "pm_user",
    assignee_name: "ed_user",
    planned_start_date: "2026-11-01",
    planned_end_date: "2026-11-05",
    actual_start_date: "2026-11-01",
    actual_end_date: "2026-11-04",
    stage_name: "Pre-editing",
    workflow: "Standard XML",
    complexity_level: null,
    stage_level: 1,
    sla: 3,
    stage_status: "Completed",
    delayed: false,
    delay_days: 0,
    remarks: null,
  },
  {
    id: 4,
    client: "WKH001",
    project: "Nursing_2e_999",
    chapters: "Ch 00 - Art",
    project_manager_name: "pm_user",
    assignee_name: "comp_user",
    planned_start_date: "2026-12-10",
    planned_end_date: "2026-12-28",
    actual_start_date: "2026-12-11",
    actual_end_date: null,
    stage_name: "Typesetting",
    workflow: "Hybrid Non-XML",
    complexity_level: null,
    stage_level: 1,
    sla: 4,
    stage_status: "In-progress",
    delayed: false,
    delay_days: 0,
    remarks: null,
  },
];

const chapterInfosData = [
  {
    id: 11,
    client: "SPRNY00",
    project: "Giardino_4e_189565",
    chapters: "00",
    chapter_title: "Book",
    project_manager_name: "pm_user",
    due_date: "2026-12-30",
    stage_name: "Copyediting",
    current_assignee_name: "ed_user",
    status: "In-progress",
    manuscript_pages: 42,
    created_at: "2026-09-03T00:00:00Z",
  },
  {
    id: 12,
    client: "SPRNY00",
    project: "Giardino_4e_189565",
    chapters: "02",
    chapter_title: "Ch 2",
    project_manager_name: "pm_user",
    due_date: "2026-12-30",
    stage_name: "Copyediting",
    current_assignee_name: "ed_user",
    status: "Hold",
    manuscript_pages: 38,
    created_at: "2026-09-03T00:00:00Z",
  },
  {
    id: 13,
    client: "SPRNY00",
    project: "Giardino_4e_189565",
    chapters: "03",
    chapter_title: "Ch 3",
    project_manager_name: "pm_user",
    due_date: "2026-12-30",
    stage_name: "Pre-editing",
    current_assignee_name: "ed_user",
    status: "complete",
    manuscript_pages: 50,
    created_at: "2026-09-03T00:00:00Z",
  },
  {
    id: 14,
    client: "WKH001",
    project: "Nursing_2e_999",
    chapters: "Ch 00 - Art",
    chapter_title: "Book Art",
    project_manager_name: "pm_user",
    due_date: "2026-12-30",
    stage_name: "Typesetting",
    current_assignee_name: "comp_user",
    status: "In-progress",
    manuscript_pages: 65,
    created_at: "2026-09-05T00:00:00Z",
  },
];

const projectsData = {
  projects: [
    {
      id: 100,
      code: "Giardino_4e_189565",
      title: "Hidden Quality Title",
      client_id: 5,
      client_name: "Springer Publishing Company",
      division_code: "SPRNY00",
      status: "Active",
    },
    {
      id: 101,
      code: "Nursing_2e_999",
      title: "Hidden Nursing Title",
      client_id: 6,
      client_name: "Wolters Kluwer Health",
      division_code: "WKH001",
      status: "Active",
    },
  ],
};

const clientsData = [
  { id: 5, company: "Springer Publishing Company", division: "SPRNY00" },
  { id: 6, company: "Wolters Kluwer Health", division: "WKH001" },
];

const stagesMasterData = [
  { id: 1, stage_name: "Copyediting", roles: ["Copyeditor"] },
  { id: 2, stage_name: "Pre-editing", roles: ["Pre Editor"] },
  { id: 3, stage_name: "Typesetting", roles: ["Compositor"] },
];

const rolesMasterData = [
  { id: 1, role_name: "Copyeditor", team: "Editorial Team", active_status: true },
  { id: 2, role_name: "Pre Editor", team: "Editorial Team", active_status: true },
  { id: 3, role_name: "Compositor", team: "Production Team", active_status: true },
];

describe("ScheduleReport", () => {
  beforeEach(() => {
    downloadStyledXlsx.mockReset();
    useSessionStore.setState({
      authenticated: true,
      loading: false,
      viewer: {
        id: 1,
        username: "admin",
        first_name: "Admin",
        last_name: "User",
        roles: ["Admin"],
        access_level: "Admin",
        team: "Administration",
        permissions: [],
        customer_access: [],
      } as any,
    });

    vi.mocked(rolesApi.listActive).mockResolvedValue(rolesMasterData as any);
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url.startsWith("/api/v1/stage-details")) return Promise.resolve({ data: stageDetailsData } as any);
      if (url.startsWith("/api/v1/stages")) return Promise.resolve({ data: stagesMasterData } as any);
      if (url.startsWith("/api/v1/chapter-infos")) return Promise.resolve({ data: chapterInfosData } as any);
      if (url.startsWith("/projects")) return Promise.resolve({ data: projectsData } as any);
      if (url.startsWith("/clients")) return Promise.resolve({ data: clientsData } as any);
      if (url.startsWith("/api/v1/users-lookup")) return Promise.resolve({ data: [] } as any);
      return Promise.resolve({ data: [] } as any);
    });
  });

  it("displays client name instead of code, hides project title, and supports Hold + styled Excel export", async () => {
    renderRoute({
      path: "/reports/schedule",
      initialEntry: "/reports/schedule",
      element: <ScheduleReport />,
    });

    const table = await screen.findByRole("table");
    expect(within(table).getAllByText("Springer Publishing Company").length).toBeGreaterThan(0);
    expect(within(table).queryByText("SPRNY00")).not.toBeInTheDocument();
    expect(within(table).getAllByText("Giardino_4e_189565").length).toBeGreaterThan(0);
    expect(within(table).queryByText("Hidden Quality Title")).not.toBeInTheDocument();
    expect(within(table).getAllByText("03-09-2026").length).toBeGreaterThan(0);
    expect(within(table).getAllByText("05-01-2020").length).toBeGreaterThan(0);
    expect(within(table).getByText("Book")).toBeInTheDocument();
    expect(within(table).getByText("Book-Art")).toBeInTheDocument();
    expect(within(table).queryByText("00")).not.toBeInTheDocument();
    expect(within(table).queryByText("Ch 00 - Art")).not.toBeInTheDocument();

    // Default Excel export excludes Completed (row id 3) and colors Delay=delay (red) and Hold=hold (blue)
    fireEvent.click(screen.getByRole("button", { name: /^excel$/i }));
    expect(downloadStyledXlsx).toHaveBeenCalledTimes(1);

    const [filename, headers, rows] = downloadStyledXlsx.mock.calls[0];
    expect(filename).toMatch(/^Schedules_Report_\d{2}-\d{2}-\d{4}\.xlsx$/);
    expect(headers).not.toContain("Project Title");
    expect(rows).toHaveLength(3);
    expect(rows[0].tone).toBe("delay");
    expect(rows[0].toneColumns).toEqual([headers.indexOf("Planned End Date")]); // only the date cell is coloured
    expect(rows[0].values[2]).toBe("Book");
    expect(rows[0].values[3]).toBe("03-09-2026");
    expect(rows[0].values[10]).toBe("05-01-2020");
    expect(rows[1].tone).toBe("hold");
    expect(rows[2].tone).toBe("default");
    expect(rows[2].values[2]).toBe("Book-Art");
    expect(rows.some((r: any) => String(r.values[r.values.length - 1]) === "Completed")).toBe(false);

    // Filter Status to Completed -> Excel exports ONLY Completed rows
    fireEvent.click(screen.getByRole("button", { name: /all statuses/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^completed$/i }));

    fireEvent.click(screen.getByRole("button", { name: /^excel$/i }));
    expect(downloadStyledXlsx).toHaveBeenCalledTimes(2);
    const [, , completedRows] = downloadStyledXlsx.mock.calls[1];
    expect(completedRows).toHaveLength(1);
    expect(completedRows[0].values[2]).toBe("Chapter 03");
    expect(completedRows[0].values[completedRows[0].values.length - 1]).toBe("Completed");
  });

  it("shows never-started later stages as Completed once the chapter's current stage is completed", async () => {
    const sd = (id: number, chapters: string, stage_name: string, stage_status: string, extra: Record<string, unknown> = {}) => ({
      id, client: "SPRNY00", project: "Giardino_4e_189565", chapters, project_manager_name: "pm_user", assignee_name: null,
      planned_start_date: "2020-01-10", planned_end_date: "2020-01-20", actual_start_date: null, actual_end_date: null,
      stage_name, workflow: "WF", complexity_level: null, stage_level: 1, sla: 1, stage_status, delayed: false, delay_days: 0, remarks: null,
      ...extra,
    });
    const ci = (id: number, chapters: string, stage_name: string) => ({
      id, client: "SPRNY00", project: "Giardino_4e_189565", chapters, chapter_title: chapters, project_manager_name: "pm_user",
      due_date: "2020-02-01", stage_name, current_assignee_name: null, status: "In-progress", manuscript_pages: 0, created_at: "2020-01-01T00:00:00Z",
    });
    const details = [
      // Design: parked at a completed Job Initiation (finished late) -> later stages count as Completed
      sd(21, "Design", "Job Initiation", "Completed", { actual_end_date: "2020-03-01", delayed: true, delay_days: 40 }),
      sd(22, "Design", "Design clean-up", "In-progress"),
      // Ch 07: current stage still running -> its later, unstarted stage stays Delay YTS
      sd(23, "07", "Copyediting", "In-progress", { actual_start_date: "2020-01-11" }),
      sd(24, "07", "Typesetting", "In-progress"),
    ];
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url.startsWith("/api/v1/stage-details")) return Promise.resolve({ data: details } as any);
      if (url.startsWith("/api/v1/stages")) return Promise.resolve({ data: stagesMasterData } as any);
      if (url.startsWith("/api/v1/chapter-infos")) return Promise.resolve({ data: [ci(31, "Design", "Job Initiation"), ci(32, "07", "Copyediting")] } as any);
      if (url.startsWith("/projects")) return Promise.resolve({ data: projectsData } as any);
      if (url.startsWith("/clients")) return Promise.resolve({ data: clientsData } as any);
      return Promise.resolve({ data: [] } as any);
    });

    renderRoute({ path: "/reports/schedule", initialEntry: "/reports/schedule", element: <ScheduleReport /> });
    await screen.findByRole("table");

    fireEvent.click(screen.getByRole("button", { name: /all statuses/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^completed$/i }));
    fireEvent.click(screen.getByRole("button", { name: /^excel$/i }));
    const [, headers, rows] = downloadStyledXlsx.mock.calls[0];
    const stageCol = headers.indexOf("Stage");
    const done = rows.map((r: any) => `${r.values[2]}|${r.values[stageCol]}`).sort();
    expect(done).toEqual(["Design|Design clean-up", "Design|Job Initiation"]);
    expect(rows.every((r: any) => r.values[r.values.length - 1] === "Completed")).toBe(true);
  });

  it("cascades Client -> Project Code -> Workflow -> Stage -> Team filters accurately", async () => {
    renderRoute({
      path: "/reports/schedule",
      initialEntry: "/reports/schedule",
      element: <ScheduleReport />,
    });

    const table = await screen.findByRole("table");
    expect(within(table).getAllByText("Nursing_2e_999").length).toBe(1);

    // Select Client: Springer Publishing Company -> Project, Workflow, Stage, Team narrow down
    fireEvent.click(screen.getByRole("button", { name: /all clients/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^springer publishing company$/i }));

    expect(within(table).queryByText("Nursing_2e_999")).not.toBeInTheDocument();

    // Workflow dropdown should only show Standard XML (not Hybrid Non-XML)
    fireEvent.click(screen.getByRole("button", { name: /all workflows/i }));
    expect(screen.getByRole("button", { name: /^standard xml$/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^hybrid non-xml$/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^standard xml$/i }));

    // Stage dropdown should only show Copyediting and Pre-editing (not Typesetting)
    fireEvent.click(screen.getByRole("button", { name: /all stages/i }));
    expect(screen.getByRole("button", { name: /^copyediting$/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^typesetting$/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^copyediting$/i }));

    // Team dropdown should only show Editorial Team (not Production Team)
    fireEvent.click(screen.getByRole("button", { name: /all teams/i }));
    expect(screen.getByRole("button", { name: /^editorial team$/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^production team$/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^editorial team$/i }));

    // Reset and verify Project Code filter narrows Workflow, Stage, and Team directly
    fireEvent.click(screen.getByTitle("Reset Filters"));
    fireEvent.click(screen.getByRole("button", { name: /all projects/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^nursing_2e_999$/i }));

    fireEvent.click(screen.getByRole("button", { name: /all workflows/i }));
    expect(screen.getByRole("button", { name: /^hybrid non-xml$/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^standard xml$/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^hybrid non-xml$/i }));

    fireEvent.click(screen.getByRole("button", { name: /all teams/i }));
    expect(screen.getByRole("button", { name: /^production team$/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^editorial team$/i })).not.toBeInTheDocument();
  });
});
