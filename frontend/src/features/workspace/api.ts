import api from "@/api/client";

import type {
  ActivityResponse,
  AssignRequest,
  ChapterTask,
  BulkRequest,
  BulkResponse,
  HandbackRequest,
  MoveNextPreview,
  MoveNextRequest,
  ProjectTasks,
  ReplanPreview,
  ReviewRequest,
  ScheduleResponse,
  WorkspaceDashboardResponse,
  WorkspaceItem,
} from "./types";

const task = (id: number) => `/workspace/tasks/${encodeURIComponent(String(id))}`;

export const workspaceApi = {
  getDashboard: (completedDays: number) =>
    api
      .get<WorkspaceDashboardResponse>("/dashboard/workspaces", { params: { completed_days: completedDays } })
      .then((r) => r.data),

  assign: (id: number, body: AssignRequest) =>
    api.post<WorkspaceItem>(`${task(id)}/assign`, body).then((r) => r.data),

  setQa: (id: number, qa_assignee: string, notify = true) =>
    api.post<WorkspaceItem>(`${task(id)}/qa`, { qa_assignee, notify }).then((r) => r.data),

  handback: (id: number, body: HandbackRequest) =>
    api.post<WorkspaceItem>(`${task(id)}/handback`, body).then((r) => r.data),

  review: (id: number, body: ReviewRequest) =>
    api.post<WorkspaceItem>(`${task(id)}/review`, body).then((r) => r.data),

  moveNextPreview: (id: number) =>
    api.get<MoveNextPreview>(`${task(id)}/move-next/preview`).then((r) => r.data),

  /** current=true: changing the count of the Corrections stage the chapter is in now. */
  replanPreview: (id: number, corrections: number, current = false) =>
    api.get<ReplanPreview>(`${task(id)}/move-next/replan`, { params: { corrections, ...(current ? { current } : {}) } }).then((r) => r.data),

  changeCorrections: (id: number, corrections: number) =>
    api.post<ReplanPreview>(`${task(id)}/corrections`, { corrections }).then((r) => r.data),

  moveNext: (id: number, body: MoveNextRequest) =>
    api.post<WorkspaceItem>(`${task(id)}/move-next`, body).then((r) => r.data),

  projectTasks: (projectId: number) =>
    api.get<ProjectTasks>(`/workspace/projects/${encodeURIComponent(String(projectId))}/tasks`).then((r) => r.data),

  chapterTask: (chapterId: number) =>
    api.get<ChapterTask>(`/workspace/chapters/${encodeURIComponent(String(chapterId))}/task`).then((r) => r.data),

  activity: (id: number) => api.get<ActivityResponse>(`${task(id)}/activity`).then((r) => r.data),

  bulk: (body: BulkRequest) => api.post<BulkResponse>("/workspace/tasks/bulk", body).then((r) => r.data),

  /**
   * Move one chapter through the group-move path, so it sends the same hand-off email as the project chapter list
   * (client template, chapter table, shipment notes). Throws with the server's reason if the chapter didn't move.
   */
  moveOne: async (id: number, extra: Partial<BulkRequest>): Promise<WorkspaceItem> => {
    const res = await api
      .post<BulkResponse>("/workspace/tasks/bulk", { action: "move_next", notify: true, ...extra, task_ids: [id] })
      .then((r) => r.data);
    const row = res.results.find((r) => r.task_id === id);
    if (!row || row.status !== "ok" || !row.item) throw new Error(row?.message || "The chapter could not be moved.");
    return row.item;
  },

  schedule: (stageName: string, dateFrom: string, dateTo: string, includeCompleted: boolean) =>
    api
      .get<ScheduleResponse>(`/workspace/stages/${encodeURIComponent(stageName)}/schedule`, {
        params: { date_from: dateFrom, date_to: dateTo, include_completed: includeCompleted },
      })
      .then((r) => r.data),
};

export type WorkspaceApi = typeof workspaceApi;
