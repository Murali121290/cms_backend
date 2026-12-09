import { afterEach, describe, expect, it, vi } from "vitest";

import { getDownloadFilename as getDownloadFilenameFromApi } from "@/api/files";
import { getDownloadFilename, saveBlob } from "@/utils/download";

describe("getDownloadFilename", () => {
  it("is the same function as the one exported from api/files", () => {
    expect(getDownloadFilenameFromApi).toBe(getDownloadFilename);
  });

  it("prefers filename* (UTF-8) over the ASCII fallback", () => {
    const cd = "attachment; filename=\"Resume 2.pdf\"; filename*=UTF-8''R%C3%A9sum%C3%A9%20%E2%80%93%202.pdf";
    expect(getDownloadFilename(cd, "x.pdf")).toBe("Résumé – 2.pdf");
  });

  it("reads quoted names with spaces and commas", () => {
    expect(getDownloadFilename('attachment; filename="My Chapter 1, final.docx"', "x")).toBe(
      "My Chapter 1, final.docx",
    );
  });

  it("reads unquoted names without swallowing later parameters", () => {
    expect(getDownloadFilename("attachment; filename=book.zip; size=10", "x")).toBe("book.zip");
  });

  it("uses the meaningful fallback when the header is missing or has no name", () => {
    expect(getDownloadFilename(undefined, "Test_123456_Ch01_InDesign.zip")).toBe("Test_123456_Ch01_InDesign.zip");
    expect(getDownloadFilename("inline", "proof.pdf")).toBe("proof.pdf");
    expect(getDownloadFilename('attachment; filename=""', "proof.pdf")).toBe("proof.pdf");
  });

  it("falls back to the plain filename when filename* is malformed", () => {
    expect(getDownloadFilename("attachment; filename=\"a.txt\"; filename*=UTF-8''%E0%A4%A", "x")).toBe("a.txt");
  });

  it("never returns an empty name or a path", () => {
    expect(getDownloadFilename(undefined, "")).toBe("file");
    expect(getDownloadFilename('attachment; filename="../../etc/passwd"', "x")).toBe("passwd");
  });
});

describe("saveBlob", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  function captureAnchor() {
    const created: HTMLAnchorElement[] = [];
    const realCreate = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation(((tag: string) => {
      const el = realCreate(tag);
      if (tag === "a") {
        vi.spyOn(el as HTMLAnchorElement, "click").mockImplementation(() => {});
        created.push(el as HTMLAnchorElement);
      }
      return el;
    }) as typeof document.createElement);
    (window.URL as unknown as { createObjectURL: unknown }).createObjectURL = vi.fn(() => "blob:x");
    (window.URL as unknown as { revokeObjectURL: unknown }).revokeObjectURL = vi.fn();
    return created;
  }

  it("saves under the given filename", () => {
    const anchors = captureAnchor();
    const name = saveBlob(new Blob(["x"]), "chapter 01.docx");
    expect(name).toBe("chapter 01.docx");
    expect(anchors[0].download).toBe("chapter 01.docx");
    expect(anchors[0].click).toHaveBeenCalled();
  });

  it("lets the Content-Disposition name win and never uses 'download'", () => {
    const anchors = captureAnchor();
    saveBlob(new Blob(["x"]), "fallback.zip", "attachment; filename=\"T_Ch01_InDesign_20261207.zip\"");
    expect(anchors[0].download).toBe("T_Ch01_InDesign_20261207.zip");
    saveBlob(new Blob(["x"]), "");
    expect(anchors[1].download).toBe("file");
  });
});
