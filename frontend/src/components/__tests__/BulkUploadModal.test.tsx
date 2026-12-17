import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { postMock, checksumMock, toastMock } = vi.hoisted(() => ({
  postMock: vi.fn(),
  checksumMock: vi.fn(),
  toastMock: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));

vi.mock("@/api/client", () => ({
  default: { post: postMock },
  getApiErrorMessage: (_err: unknown, fb: string) => fb,
}));
vi.mock("@/api/files", () => ({ getFileChecksum: checksumMock }));
vi.mock("@/store/useToastStore", () => ({ toast: toastMock }));
vi.mock("@/features/projects/usePlanEmailApproval", () => ({ showPlanEmailDrafts: vi.fn() }));

import { BulkUploadModal } from "../BulkUploadModal";

describe("BulkUploadModal", () => {
  beforeEach(() => {
    postMock.mockReset();
    checksumMock.mockReset();
    toastMock.warning.mockReset();
  });

  it("alerts immediately and blocks upload when selected file matches existing checksum", async () => {
    const bytes = new TextEncoder().encode("same-docx");
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    const sha256 = Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
    checksumMock.mockResolvedValueOnce({ file_id: 21, size: bytes.byteLength, sha256 });

    const { container } = render(
      <BulkUploadModal
        open
        onClose={vi.fn()}
        projectId={1}
        chapterId={2}
        chapterName="Chapter 20"
        subfolder="Manuscript"
        existingFileNames={["Ch 20 - Sample.docx"]}
        existingFiles={[{ id: 21, filename: "Ch 20 - Sample.docx", version: 2 }]}
        onComplete={vi.fn()}
      />,
    );

    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    const sameFile = new File(["same-docx"], "Ch 20 - Sample.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    fireEvent.change(fileInput, { target: { files: [sameFile] } });

    await waitFor(() => expect(checksumMock).toHaveBeenCalledWith(21));
    await waitFor(() => expect(screen.getAllByRole("alert").length).toBeGreaterThanOrEqual(1));
    expect(screen.getByText(/No changes detected — identical to current version \(v2\)/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Upload$/i })).toBeDisabled();
    expect(postMock).not.toHaveBeenCalled();
  });
});
