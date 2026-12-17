import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { checkinMock, cancelMock, checksumMock, toastMock } = vi.hoisted(() => ({
  checkinMock: vi.fn(),
  cancelMock: vi.fn(),
  checksumMock: vi.fn(),
  toastMock: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));
vi.mock("@/api/files", () => ({ checkinFile: checkinMock, cancelFileLock: cancelMock, getFileChecksum: checksumMock }));
vi.mock("@/store/useToastStore", () => ({ toast: toastMock }));

import { CheckinModal } from "../CheckinModal";

describe("CheckinModal", () => {
  beforeEach(() => {
    checkinMock.mockReset();
    cancelMock.mockReset();
    checksumMock.mockReset();
    checksumMock.mockResolvedValue({ file_id: 10, size: 9999, sha256: "deadbeef" });
    toastMock.warning.mockReset();
    toastMock.info.mockReset();
  });

  it("rejects different filenames with same extension and allows exact filename match", async () => {
    checkinMock.mockResolvedValueOnce({ version: 2, session: { duration_seconds: 12 } });
    const onDone = vi.fn();
    const onClose = vi.fn();

    const { baseElement } = render(
      <CheckinModal
        open
        onClose={onClose}
        fileId={10}
        filename="Ch 20 - Sample.docx"
        version={1}
        onDone={onDone}
      />,
    );

    const fileInput = baseElement.querySelector('input[type="file"]') as HTMLInputElement;
    const submitBtn = screen.getByRole("button", { name: /Upload v2 & release/i });
    expect(submitBtn).toBeDisabled();

    // Selecting a different .docx filename shows error and keeps submit disabled.
    const wrongFile = new File(["abc"], "Jensen9781975176822-ch005.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    fireEvent.change(fileInput, { target: { files: [wrongFile] } });
    expect(screen.getByRole("alert")).toHaveTextContent(/File name mismatch/i);
    expect(submitBtn).toBeDisabled();
    expect(checkinMock).not.toHaveBeenCalled();

    // Selecting the exact matching filename enables submit and calls checkinFile.
    const exactFile = new File(["abc"], "Ch 20 - Sample.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    fireEvent.change(fileInput, { target: { files: [exactFile] } });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(submitBtn).not.toBeDisabled();

    fireEvent.click(submitBtn);
    await waitFor(() => expect(checkinMock).toHaveBeenCalledWith(10, exactFile, undefined));
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("alerts the user on NO_CHANGES and lets them release the lock without bumping version", async () => {
    checkinMock.mockRejectedValueOnce({
      response: {
        status: 400,
        data: { detail: { code: "NO_CHANGES", message: 'No changes detected: "Ch 20 - Sample.docx" is identical to the current version (v1).' } },
      },
    });
    cancelMock.mockResolvedValueOnce({ version: 1, session: { duration_seconds: 15 } });
    const onDone = vi.fn();
    const onClose = vi.fn();

    const { baseElement } = render(
      <CheckinModal
        open
        onClose={onClose}
        fileId={10}
        filename="Ch 20 - Sample.docx"
        version={1}
        onDone={onDone}
      />,
    );

    const fileInput = baseElement.querySelector('input[type="file"]') as HTMLInputElement;
    const sameFile = new File(["same"], "Ch 20 - Sample.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    fireEvent.change(fileInput, { target: { files: [sameFile] } });

    fireEvent.click(screen.getByRole("button", { name: /Upload v2 & release/i }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/No changes detected/i));
    expect(toastMock.warning).toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /Release lock \(no changes\)/i }));
    await waitFor(() => expect(cancelMock).toHaveBeenCalledWith(10));
    expect(toastMock.info).toHaveBeenCalled();
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("alerts immediately upon selecting an identical file matching server checksum", async () => {
    // SHA-256 of "same" is 25c05841d52f611fa0e1599f1f72fd6c278f3a1eb3d589588c5ba560bbcf1648
    const bytes = new TextEncoder().encode("same");
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    const sha256 = Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
    checksumMock.mockResolvedValueOnce({ file_id: 10, size: bytes.byteLength, sha256 });

    const { baseElement } = render(
      <CheckinModal
        open
        onClose={vi.fn()}
        fileId={10}
        filename="Ch 20 - Sample.docx"
        version={2}
        onDone={vi.fn()}
      />,
    );

    await waitFor(() => expect(checksumMock).toHaveBeenCalledWith(10));
    const fileInput = baseElement.querySelector('input[type="file"]') as HTMLInputElement;
    const sameFile = new File(["same"], "Ch 20 - Sample.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    fireEvent.change(fileInput, { target: { files: [sameFile] } });

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/No changes detected/i));
    expect(screen.getByRole("button", { name: /Upload v3 & release/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Release lock \(no changes\)/i })).toBeEnabled();
    expect(checkinMock).not.toHaveBeenCalled();
  });
});
