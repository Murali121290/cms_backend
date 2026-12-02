import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, waitFor, within } from "@testing-library/react";
import { createRef } from "react";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { renderWithQueryClient } from "@/test/testUtils";
import type { CommentRecord } from "@/api/comments";
import { TrackChanges } from "./TrackChanges";
import { Comment } from "./Comment";
import { trackedReplace } from "./trackedReplace";
import { ReviewStageProvider, stageAuthor, stageOfAuthor } from "./reviewStage";

const api = vi.hoisted(() => ({
  listComments: vi.fn(),
  createComment: vi.fn(),
  replyToComment: vi.fn(),
  updateComment: vi.fn(),
  deleteComment: vi.fn(),
  restoreComment: vi.fn(),
  getReviewHistory: vi.fn(),
}));
vi.mock("@/api/comments", () => api);

import { CommentsPanel } from "./CommentsPanel";

const base = { author_id: null, created_at: "2026-11-20T00:00:00Z", updated_at: "2026-11-20T00:00:00Z", resolved: false };
const ROWS: CommentRecord[] = [
  { ...base, comment_uuid: "c1", text: "Please check this dose.", author_name: "Dr. Smith", origin: "word" },
  { ...base, comment_uuid: "r1", text: "Dose matches ref 12.", author_name: "S4c_Reference", parent_uuid: "c1", stage: "reference" },
  { ...base, comment_uuid: "c2", text: "Old note", author_name: "S4c_tagging", deleted: true, deleted_by_name: "Asha" },
];

function makeEditor() {
  return new Editor({
    extensions: [TrackChanges, StarterKit.configure({ underline: false } as any), Comment],
    content: '<p>Give <span data-comment-id="c1">15 mg/kg</span> daily</p>',
  });
}

describe("CommentsPanel (shared by the four review pages)", () => {
  beforeEach(() => {
    Object.values(api).forEach((f) => f.mockReset());
    api.listComments.mockResolvedValue(ROWS);
    api.getReviewHistory.mockResolvedValue([]);
  });

  it("shows threads with replies and keeps deleted comments restorable", async () => {
    const ref = createRef<any>();
    renderWithQueryClient(
      <ReviewStageProvider stage="te"><CommentsPanel fileId={7} editorRef={ref} /></ReviewStageProvider>,
    );
    const thread = await screen.findByTestId("comment-thread");
    expect(within(thread).getByText("Please check this dose.")).toBeTruthy();
    expect(within(thread).getByTestId("comment-reply").textContent).toContain("Dose matches ref 12.");
    expect(screen.getByText(/as S4c_TE/)).toBeTruthy();
    fireEvent.click(screen.getByText(/Deleted \(1\)/));
    expect(screen.getByTestId("comment-deleted").textContent).toContain("Old note");
    api.restoreComment.mockResolvedValue({ ...ROWS[2], deleted: false });
    fireEvent.click(screen.getByText("Restore"));
    await waitFor(() => expect(api.restoreComment).toHaveBeenCalledWith(7, "c2", "te"));
  });

  it("replies and deletes with the page's stage; delete asks first and removes the highlight", async () => {
    const editor = makeEditor();
    const ref = { current: { editor } } as any;
    renderWithQueryClient(
      <ReviewStageProvider stage="le"><CommentsPanel fileId={7} editorRef={ref} /></ReviewStageProvider>,
    );
    await screen.findByTestId("comment-thread");
    fireEvent.click(screen.getByText("Reply"));
    fireEvent.change(screen.getByPlaceholderText("Reply as S4c_LE"), { target: { value: "Agreed." } });
    api.replyToComment.mockResolvedValue({ ...base, comment_uuid: "r2", text: "Agreed.", author_name: "S4c_LE", parent_uuid: "c1" });
    fireEvent.click(screen.getAllByText("Reply").find((b) => b.tagName === "BUTTON" && b.className.includes("bg-sky-600"))!);
    await waitFor(() => expect(api.replyToComment).toHaveBeenCalled());
    expect(api.replyToComment.mock.calls[0][1]).toBe("c1");
    expect(api.replyToComment.mock.calls[0][4]).toBe("le");

    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    fireEvent.click(screen.getByText("Delete"));
    expect(confirm).toHaveBeenCalled();
    expect(confirm.mock.calls[0][0]).toContain("Dr. Smith");
    expect(api.deleteComment).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    api.deleteComment.mockResolvedValue(undefined);
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(api.deleteComment).toHaveBeenCalledWith(7, "c1", "le"));
    expect(editor.getHTML()).not.toContain('data-comment-id="c1"');
    confirm.mockRestore();
    editor.destroy();
  });
});

describe("stage names", () => {
  it("maps every page to its Word author", () => {
    expect(stageAuthor("tagging")).toBe("S4c_tagging");
    expect(stageAuthor("reference")).toBe("S4c_Reference");
    expect(stageAuthor("te")).toBe("S4c_TE");
    expect(stageAuthor("le")).toBe("S4c_LE");
    expect(stageOfAuthor("S4c_TE")).toBe("te");
    expect(stageOfAuthor("Dr. Smith")).toBeNull();
  });

  it("a tracked fix carries the stage author, original changes keep theirs", () => {
    const editor = new Editor({
      extensions: [TrackChanges, StarterKit.configure({ underline: false } as any)],
      content: '<p>Rates <ins data-author="Dr. Smith" data-change-id="w902">about</ins> 25% here</p>',
    });
    let from = 0;
    editor.state.doc.descendants((n, pos) => {
      const i = (n.text ?? "").indexOf("25%");
      if (n.isText && i >= 0) from = pos + i;
    });
    const tr = editor.state.tr;
    trackedReplace(tr, editor.schema, from, from + 3, "25 percent", { track: true, changeId: "x1", author: stageAuthor("te")! });
    editor.view.dispatch(tr);
    const html = editor.getHTML();
    expect(html).toContain('data-author="Dr. Smith"');
    expect(html).toContain('data-change-id="w902"');
    expect(html).toMatch(/<ins[^>]*data-author="S4c_TE"[^>]*>25 percent<\/ins>/);
    editor.destroy();
  });

  it("keeps Word moves and formatting changes through the editor", () => {
    const editor = new Editor({
      extensions: [TrackChanges, StarterKit.configure({ underline: false } as any)],
      content: '<p><del data-author="A" data-move="from">old place</del> <ins data-author="A" data-move="to">new place</ins> '
        + '<span class="tc-format" data-author="A" data-old-rpr="b2xk">bold</span></p>',
    });
    const html = editor.getHTML();
    expect(html).toContain('data-move="from"');
    expect(html).toContain('data-move="to"');
    expect(html).toContain('class="tc-format"');
    expect(html).toContain('data-old-rpr="b2xk"');
    editor.destroy();
  });
});
