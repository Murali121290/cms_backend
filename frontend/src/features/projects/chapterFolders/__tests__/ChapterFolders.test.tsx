import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi, beforeEach } from "vitest";

import type { ChapterFolder } from "@/api/chapterFolders";

vi.mock("@/api/chapterFolders", () => ({
  createChapterFolder: vi.fn().mockResolvedValue({}),
  updateChapterFolder: vi.fn().mockResolvedValue({}),
  deleteChapterFolder: vi.fn().mockResolvedValue(undefined),
  moveChapterFiles: vi.fn().mockResolvedValue({ folder_id: 2, moved: 2, refused: 0, results: [] }),
}));

const apiPost = vi.fn().mockResolvedValue({ data: {} });
vi.mock("@/api/client", async (orig) => {
  const actual = await orig<typeof import("@/api/client")>();
  return { ...actual, default: { post: (...a: unknown[]) => apiPost(...a) } };
});

import * as api from "@/api/chapterFolders";
import {
  DeleteFolderDialog, FolderRows, FolderTree, useChapterFolderActions,
} from "../ChapterFolders";
import { folderCategoryForKey, folderPathLabel, validateFolderName } from "../folderUtils";
import { BulkUploadModal } from "@/components/BulkUploadModal";

const f = (id: number, name: string, parent_id: number | null, extra: Partial<ChapterFolder> = {}): ChapterFolder => ({
  id, chapter_id: 7, category: "Manuscript", parent_id, name, file_count: 0, folder_count: 0, ...extra,
});

const folders: ChapterFolder[] = [
  f(1, "Figures", null, { file_count: 3, folder_count: 1 }),
  f(2, "Chapter 1", 1, { file_count: 2 }),
  f(3, "Tables", null),
  f(9, "Logos", null, { category: "template/Common Art" }),
];

const noop = () => {};
const treeProps = {
  folders, category: "Manuscript", canWrite: true,
  onOpen: noop, onNewSub: noop, onRename: noop, onDelete: noop, onDropFiles: noop,
};

beforeEach(() => vi.clearAllMocks());

describe("folderUtils", () => {
  it("maps categories incl. Design/Art and builds paths", () => {
    expect(folderCategoryForKey("misc", "Final delivery")).toBe("Misc");
    expect(folderCategoryForKey("template_common_art", "template/Common Art")).toBe("template/Common Art");
    expect(folderCategoryForKey("art", "Art")).toBe("Art");
    expect(folderCategoryForKey("backup", "Backup")).toBeNull();
    expect(folderCategoryForKey("converted", "Converted")).toBeNull();
    expect(folderPathLabel(folders, 2)).toBe("Figures › Chapter 1");
    expect(validateFolderName("a/b")).toMatch(/can't contain/);
    expect(validateFolderName("  ok ")).toBeNull();
  });
});

describe("FolderTree", () => {
  it("renders nested folders with counts and only this category's folders", async () => {
    render(<FolderTree {...treeProps} activeFolderId={2} />);
    const tree = screen.getByRole("tree", { name: "Manuscript sub-folders" });
    expect(within(tree).getByText("Figures")).toBeInTheDocument();
    expect(within(tree).getByText("Chapter 1")).toBeInTheDocument(); // trail of the open folder is expanded
    expect(within(tree).getByText("Tables")).toBeInTheDocument();
    expect(within(tree).queryByText("Logos")).not.toBeInTheDocument();
    expect(within(tree).getByText("3")).toBeInTheDocument();
    expect(within(tree).getByRole("button", { name: "New sub-folder in Figures" })).toBeInTheDocument();
    await userEvent.click(within(tree).getByRole("button", { name: "Collapse Figures" }));
    expect(within(tree).queryByText("Chapter 1")).not.toBeInTheDocument();
  });

  it("shows Design template folders under their category", () => {
    render(<FolderTree {...treeProps} category="template/Common Art" />);
    expect(screen.getByText("Logos")).toBeInTheDocument();
  });

  it("hides write actions for read-only users", () => {
    render(<FolderTree {...treeProps} canWrite={false} />);
    expect(screen.queryByRole("button", { name: /Rename|Delete|New sub-folder/ })).not.toBeInTheDocument();
  });
});

describe("FolderRows", () => {
  it("shows visible Rename / Move / Delete on every folder and opens on click", async () => {
    const onOpen = vi.fn();
    const onDelete = vi.fn();
    render(<FolderRows folders={folders.slice(0, 1).concat(folders[2])} canWrite onOpen={onOpen}
      onRename={noop} onMove={noop} onDelete={onDelete} onDropFiles={noop} />);
    for (const name of ["Figures", "Tables"]) {
      expect(screen.getByRole("button", { name: `Rename ${name}` })).toBeVisible();
      expect(screen.getByRole("button", { name: `Move ${name}` })).toBeVisible();
      expect(screen.getByRole("button", { name: `Delete ${name}` })).toBeVisible();
    }
    expect(screen.getByText("3 files · 1 folder")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Figures" }));
    expect(onOpen).toHaveBeenCalledWith(1);
    await userEvent.click(screen.getByRole("button", { name: "Delete Tables" }));
    expect(onDelete).toHaveBeenCalledWith(folders[2]);
  });

  it("read-only: folders listed and openable but no actions", () => {
    render(<FolderRows folders={[folders[0]]} canWrite={false} onOpen={noop}
      onRename={noop} onMove={noop} onDelete={noop} onDropFiles={noop} />);
    expect(screen.getByRole("button", { name: "Open Figures" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Rename|Move|Delete/ })).not.toBeInTheDocument();
  });
});

describe("DeleteFolderDialog", () => {
  it("blocks a non-empty folder and offers Open folder", async () => {
    const onOpen = vi.fn();
    const onConfirm = vi.fn();
    render(<DeleteFolderDialog folder={folders[0]} onConfirm={onConfirm} onOpenFolder={onOpen} onClose={noop} />);
    expect(screen.getByText("Can't delete 'Figures' — it has 3 files and 1 folder. Move or delete them first.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Delete$/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Open folder/ }));
    expect(onOpen).toHaveBeenCalledWith(1);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("confirms deletion of an empty folder", async () => {
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    render(<DeleteFolderDialog folder={folders[2]} onConfirm={onConfirm} onOpenFolder={noop} onClose={noop} />);
    await userEvent.click(screen.getByRole("button", { name: /Delete/ }));
    expect(onConfirm).toHaveBeenCalled();
  });
});

function ActionsHarness({ fileIds }: { fileIds: number[] }) {
  const a = useChapterFolderActions({
    projectId: 5, chapterId: 7, folders, category: "Manuscript", categoryLabel: "Manuscript", onOpenFolder: noop,
  });
  return (
    <div>
      <button onClick={() => a.openMoveFiles(fileIds, null)}>Move to…</button>
      <button onClick={() => a.openNew(1)}>New folder</button>
      {a.dialogs}
    </div>
  );
}

const withQuery = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

describe("useChapterFolderActions", () => {
  it("Move to… sends file_ids and the chosen folder_id", async () => {
    withQuery(<ActionsHarness fileIds={[11, 12]} />);
    await userEvent.click(screen.getByRole("button", { name: "Move to…" }));
    const dialog = screen.getByRole("dialog", { name: "Move 2 files to…" });
    expect(within(dialog).getByText("Manuscript (top level)")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("radio", { name: /Chapter 1/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Move here" }));
    await waitFor(() => expect(api.moveChapterFiles).toHaveBeenCalledWith(5, 7, [11, 12], 2));
  });

  it("New folder creates inside the open folder and validates the name", async () => {
    withQuery(<ActionsHarness fileIds={[]} />);
    await userEvent.click(screen.getByRole("button", { name: "New folder" }));
    const dialog = screen.getByRole("dialog", { name: "New folder" });
    expect(within(dialog).getByText("In Manuscript › Figures")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText("Folder name"), "bad/name");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent(/can't contain/);
    expect(api.createChapterFolder).not.toHaveBeenCalled();
    await userEvent.clear(within(dialog).getByLabelText("Folder name"));
    await userEvent.type(within(dialog).getByLabelText("Folder name"), "Scans");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createChapterFolder).toHaveBeenCalledWith(5, 7, { category: "Manuscript", name: "Scans", parent_id: 1 }));
  });
});

describe("BulkUploadModal", () => {
  it("uploads into the current folder and says where", async () => {
    render(<BulkUploadModal open onClose={noop} projectId={5} chapterId={7} chapterName="01" subfolder="Manuscript"
      existingFileNames={[]} onComplete={noop} folderId={2} folderLabel="Manuscript › Figures › Chapter 1" />);
    expect(screen.getByText(/Uploading to Manuscript › Figures › Chapter 1/)).toBeInTheDocument();
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await userEvent.upload(input, new File(["x"], "a.docx"));
    await userEvent.click(screen.getByRole("button", { name: /Upload/ }));
    await waitFor(() => expect(apiPost).toHaveBeenCalled());
    const fd = apiPost.mock.calls[0][1] as FormData;
    expect(fd.get("folder_id")).toBe("2");
    expect(fd.get("category")).toBe("Manuscript");
  });
});
