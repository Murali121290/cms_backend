import type { BulkAction, CustodyStatus, WorkspaceItem } from "../types";

export type BoardMove = "assign" | "handback" | "approve" | "rework";

/** Drag-and-drop moves the custody state machine allows on the board. */
export const BOARD_MOVES: Partial<Record<`${CustodyStatus}>${CustodyStatus}`, BoardMove>> = {
  "unassigned>in_progress": "assign",
  "in_progress>returned_for_review": "handback",
  "returned_for_review>qa_approved": "approve",
  "returned_for_review>in_progress": "rework",
};

export function boardMove(from: CustodyStatus, to: CustodyStatus): BoardMove | null {
  return BOARD_MOVES[`${from}>${to}`] ?? null;
}

export interface ActionContext {
  viewer: string;
  canManage: boolean;
}

export type CardAction = "assign" | "reassign" | "handback" | "review" | "move_next" | "change_qa";

/** Direct-move stage: the stage owner, or the person the chapter is assigned to, moves it on (mirrors can_move). */
export function canMoveDirect(item: WorkspaceItem, ctx: ActionContext): boolean {
  if (!item.direct_move || item.custody_status === "transitioned") return false;
  return ctx.canManage || (Boolean(item.assignee_name) && item.assignee_name === ctx.viewer);
}

/** The chapter's QA person reviews it (the stage owner can too). */
export const isQaOf = (item: WorkspaceItem, viewer: string) => Boolean(item.qa_assignee) && item.qa_assignee === viewer;

/** Buttons a card/row shows for the current viewer. Mirrors the backend permission rules. */
export function availableActions(item: WorkspaceItem, ctx: ActionContext): CardAction[] {
  // Direct-move (single-person) stage: no hand back / QA. The stage owner assigns or reassigns a team member
  // (no QA person); the stage owner or the person it's with moves it on.
  if (item.direct_move) {
    if (item.custody_status === "transitioned") return [];
    const out: CardAction[] = [];
    if (ctx.canManage && (item.custody_status === "unassigned" || item.custody_status === "in_progress")) {
      out.push(item.custody_status === "unassigned" ? "assign" : "reassign");
    }
    if (canMoveDirect(item, ctx)) out.push("move_next");
    return out;
  }
  const out: CardAction[] = [];
  switch (item.custody_status) {
    case "unassigned":
      if (ctx.canManage) out.push("assign");
      break;
    case "in_progress":
      // Only the person doing the work hands it back; leads reassign instead.
      if (item.assignee_name && item.assignee_name === ctx.viewer) out.push("handback");
      if (ctx.canManage) out.push("reassign", "change_qa");
      break;
    case "returned_for_review":
      if (ctx.canManage || isQaOf(item, ctx.viewer)) out.push("review");
      if (ctx.canManage) out.push("change_qa");
      break;
    case "qa_approved":
      if (ctx.canManage) out.push("move_next");
      break;
    default:
      break;
  }
  return out;
}

/** Group moves, in the order the action bar shows them. */
export const GROUP_ACTIONS: BulkAction[] = ["assign", "handback", "approve", "rework", "move_next"];

/**
 * Group moves the viewer may run on one chapter. Mirrors workspace_tasks.bulk on the server:
 * the stage owner moves any chapter of their stage; the assignee may only hand back their own work.
 */
export function bulkActionsFor(item: WorkspaceItem, ctx: ActionContext): BulkAction[] {
  if (item.live === false) return [];
  if (item.direct_move) {
    // Single-person stage: the stage owner may (re)assign a team member — no QA — and move chapters on.
    if (!canMoveDirect(item, ctx)) return [];
    const assignable = item.custody_status === "unassigned" || item.custody_status === "in_progress";
    return ctx.canManage && assignable ? ["assign", "move_next"] : ["move_next"];
  }
  const mine = Boolean(item.assignee_name) && item.assignee_name === ctx.viewer;
  switch (item.custody_status) {
    case "unassigned":
      return ctx.canManage ? ["assign"] : [];
    case "in_progress":
      return ctx.canManage ? ["assign", "handback"] : mine ? ["handback"] : [];
    case "returned_for_review":
      return ctx.canManage || isQaOf(item, ctx.viewer) ? ["approve", "rework"] : [];
    case "qa_approved":
      return ctx.canManage ? ["move_next"] : [];
    default:
      return [];
  }
}
