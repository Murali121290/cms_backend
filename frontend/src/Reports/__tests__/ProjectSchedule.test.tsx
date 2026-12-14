import { fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import ProjectSchedule from "@/Reports/ProjectSchedule";
import { renderRoute } from "@/test/testUtils";

const mockProjects = [
  {
    id: 1,
    code: "PROJ-ACT",
    title: "Hidden Title Active",
    client_name: "Springer Publishing Company",
    client_id: 10,
    project_manager: "alice",
    status: "Active",
    chapter_count: 2,
    manuscript_pages: 100,
    created_at: "2026-11-01T00:00:00Z",
    due_date: "2026-12-20",
  },
  {
    id: 2,
    code: "PROJ-HOLD",
    title: "Hidden Title On Hold",
    client_name: "Wolters Kluwer Health",
    client_id: 11,
    project_manager: "bob",
    status: "On Hold",
    chapter_count: 1,
    manuscript_pages: 50,
    created_at: "2026-11-05T00:00:00Z",
    due_date: "2026-12-25",
  },
];

vi.mock("@/api/projects", async () => {
  const actual = await vi.importActual<typeof import("@/api/projects")>("@/api/projects");
  return {
    ...actual,
    projectsApi: {
      ...actual.projectsApi,
      list: vi.fn(),
    },
  };
});

vi.mock("@/api/client", () => ({
  default: {
    get: vi.fn(),
  },
}));

import api from "@/api/client";
import { projectsApi } from "@/api/projects";

describe("ProjectSchedule", () => {
  it("hides Project Title and Chapters Status table columns and includes Hold in the Status filter", async () => {
    vi.mocked(projectsApi.list).mockResolvedValueOnce({
      projects: [mockProjects[0]],
      pagination: { offset: 0, limit: 1000, total: 1 },
    } as any);
    vi.mocked(api.get).mockResolvedValue({ data: [] } as any);

    renderRoute({
      path: "/reports/project-schedule",
      initialEntry: "/reports/project-schedule",
      element: <ProjectSchedule />,
    });

    expect(await screen.findByText("PROJ-ACT")).toBeInTheDocument();

    const table = screen.getByRole("table");
    expect(within(table).queryByText(/project title/i)).not.toBeInTheDocument();
    expect(within(table).queryByText(/chapters status/i)).not.toBeInTheDocument();
    expect(within(table).queryByText("Hidden Title Active")).not.toBeInTheDocument();
    // dates shown as DD-MM-YYYY
    expect(within(table).getByText("01-11-2026")).toBeInTheDocument();
    expect(within(table).getByText("20-12-2026")).toBeInTheDocument();
    expect(within(table).queryByText("2026-12-20")).not.toBeInTheDocument();
    // company-wide data for every user
    expect(projectsApi.list).toHaveBeenCalledWith(0, 5000, { allData: true });

    const statusSelect = within(table)
      .getAllByRole("combobox")
      .find((sel) => within(sel).queryByRole("option", { name: "All Statuses" }));
    expect(statusSelect).toBeDefined();
    expect(within(statusSelect!).getByRole("option", { name: "Hold" })).toBeInTheDocument();
  });

  it("filters On Hold projects when Hold or On Hold is selected in Status filter", async () => {
    vi.mocked(projectsApi.list).mockResolvedValueOnce({
      projects: mockProjects,
      pagination: { offset: 0, limit: 1000, total: 2 },
    } as any);
    vi.mocked(api.get).mockResolvedValue({ data: [] } as any);

    renderRoute({
      path: "/reports/project-schedule",
      initialEntry: "/reports/project-schedule",
      element: <ProjectSchedule />,
    });

    expect(await screen.findByText("PROJ-ACT")).toBeInTheDocument();
    expect(screen.getByText("PROJ-HOLD")).toBeInTheDocument();

    const table = screen.getByRole("table");
    const statusSelect = within(table)
      .getAllByRole("combobox")
      .find((sel) => within(sel).queryByRole("option", { name: "All Statuses" }));
    expect(statusSelect).toBeDefined();

    fireEvent.change(statusSelect!, { target: { value: "On Hold" } });

    expect(screen.queryByText("PROJ-ACT")).not.toBeInTheDocument();
    expect(screen.getByText("PROJ-HOLD")).toBeInTheDocument();
  });
});
