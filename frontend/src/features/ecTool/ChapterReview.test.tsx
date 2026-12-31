import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ChapterReview, guessKind, splitLegend, unwrap } from "./ChapterReview";

vi.mock("@/features/editor/useOnlyOfficeScript", () => ({ useOnlyOfficeScript: () => ({ loaded: false, error: false }) }));

const chapter = {
  pkey: "ch:0013", sheet: "Ch 13", title: "Skin", author: "", msp: 42, refs: 10, tables: 8, boxes: 0, item1_label: "", item2: 0, item2_label: "",
  art: [{ kind: "Figure", num: "13.1", label: "13.1 A-H", note: "" }], perms: [], ev: { B6: { rule: "laid out = 42 pages" } },
  flags: [{ area: "Chapter list", msg: "No author — check H3", done: false }],
};
const files = { can_edit: true, reviewed: null, files: [{ rel: "Ch 13.docx", name: "Ch 13.docx", latest: 7,
  versions: [{ id: 7, version: 1, name: "Ch 13.docx", by: "", at: null, size: 10, received: true }] }] };

function setup(ch: any = chapter) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url: any, init?: any) => {
    const u = String(url);
    calls.push({ url: u, init });
    const body = u.endsWith("/projects/5") ? { project: { title: "Hall" }, chapters: [{ sheet: "Ch 13", title: "Skin", pkey: "ch:0013" }], batches: [], runs: [], files: [] }
      : u.endsWith("/state") ? { chapters: [ch] }
      : u.includes("/files") && u.includes("/review/") ? files
      : u.endsWith("/edited-files") ? { files: [] }
      : u.includes("onlyoffice-config") ? { config: {}, onlyoffice_public_url: "http://oo", can_edit: false, key: "ec7-x-v", version: 1, latest: 7 }
      : init?.method === "PATCH" ? { chapter: { ...ch, author: "Justine Galambus and Clay J. Cockerell", review_fields: { author: "x" } } }
      : {};
    return new Response(JSON.stringify(body), { status: 200 });
  });
  render(
    <MemoryRouter initialEntries={["/ec-tool/projects/5/review/ch%3A0013"]}>
      <Routes><Route path="/ec-tool/projects/:id/review/:pkey" element={<ChapterReview />} /></Routes>
    </MemoryRouter>,
  );
  return calls;
}

describe("ChapterReview", () => {
  afterEach(() => vi.restoreAllMocks());

  it("guesses what the selected text is", () => {
    expect(guessKind("Figure 13.4. A: Plaque. B: Scale.")).toBe("Figure");
    expect(guessKind("ALGORITHM 75.1 Approach")).toBe("Algorithm");
    expect(guessKind("(Modified from Thaler MS. 2019.)")).toBe("perm");
    expect(guessKind("Justine Galambus and Clay J. Cockerell")).toBe("author");
  });

  it("takes the selection from the plugin and adds it as the author", async () => {
    const calls = setup();
    await waitFor(() => expect(screen.getByLabelText("Author(s)")).toBeTruthy());
    expect(screen.getByText(/laid out = 42 pages/)).toBeTruthy();
    expect(screen.getByTestId("review-flags").textContent).toContain("No author");
    expect(screen.getByText("Selection link off")).toBeTruthy();

    act(() => {
      window.dispatchEvent(new MessageEvent("message", { data: { source: "ec-oo-plugin", type: "selection", text: "Justine Galambus and Clay J. Cockerell" } }));
    });
    await waitFor(() => expect(screen.getByText("Selection link ON")).toBeTruthy());
    expect((screen.getByLabelText("Selected text") as HTMLTextAreaElement).value).toBe("Justine Galambus and Clay J. Cockerell");
    expect((screen.getByLabelText("Add as") as HTMLSelectElement).value).toBe("author");

    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PATCH")).toBe(true));
    const patch = calls.find((c) => c.init?.method === "PATCH")!;
    expect(patch.url).toBe("/api/v2/ec-tool/projects/5/review/ch%3A0013");
    expect(JSON.parse(String(patch.init!.body))).toEqual({ set: { author: "Justine Galambus and Clay J. Cockerell" } });
    await waitFor(() => expect(screen.getByText("set in review")).toBeTruthy());
  });

  it("adds a figure with its number and parts from the selection", async () => {
    const calls = setup();
    await waitFor(() => expect(screen.getByLabelText("Selected text")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Selected text"), { target: { value: "Figure 13.18. A: Arm. B: Leg. C: Back." } });
    await waitFor(() => expect((screen.getByLabelText("Number") as HTMLInputElement).value).toBe("13.18"));
    expect((screen.getByLabelText("Parts") as HTMLInputElement).value).toBe("A-C");
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PATCH")).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.init?.method === "PATCH")!.init!.body));
    expect(body.add_art).toMatchObject({ kind: "Figure", num: "13.18", parts: "A-C" });
  });

  it("adds a permission credit for 'Figure 1.3' as Figure 1.3, even when the credit starts with T", async () => {
    const calls = setup();
    await waitFor(() => expect(screen.getByLabelText("Selected text")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Selected text"), { target: { value: "The second great osteopathic philosopher" } });
    fireEvent.change(screen.getByLabelText("Add as"), { target: { value: "perm" } });
    fireEvent.change(screen.getByLabelText("Number"), { target: { value: "Figure 1.3" } });
    expect((screen.getByLabelText("Credit line") as HTMLTextAreaElement).value).toBe("The second great osteopathic philosopher");
    fireEvent.click(screen.getByRole("button", { name: "Add permission row" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PATCH")).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.init?.method === "PATCH")!.init!.body));
    expect(body.add_perm).toMatchObject({ type: "Figure", num: "1.3", credit: "The second great osteopathic philosopher" });
  });

  it("splits a selected legend into type, number, caption and credit line", async () => {
    expect(splitLegend("<FN>Figure 1.3 Heart anatomy. From Smith J. Cardiology. 2020.")).toEqual(
      { type: "Figure", num: "1.3", cap: "Heart anatomy.", credit: "From Smith J. Cardiology. 2020." });
    expect(splitLegend("TABLE 4-2 Drug doses (Adapted from Lee K. 2019)")).toEqual(
      { type: "Table", num: "4-2", cap: "Drug doses", credit: "Adapted from Lee K. 2019" });
    expect(splitLegend("Courtesy of Dr. Ann Roe.")).toEqual({ type: "", num: "", cap: "", credit: "Courtesy of Dr. Ann Roe." });
    expect(splitLegend("Figure 2.1 Pain arising from the knee.").credit).toBe("");

    const calls = setup();
    await waitFor(() => expect(screen.getByLabelText("Selected text")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Selected text"), { target: { value: "Table 13.2 Doses. Reprinted with permission from X." } });
    fireEvent.change(screen.getByLabelText("Add as"), { target: { value: "perm" } });
    expect((screen.getByLabelText("Type") as HTMLSelectElement).value).toBe("Table");
    expect((screen.getByLabelText("Number") as HTMLInputElement).value).toBe("13.2");
    expect((screen.getByLabelText("Caption") as HTMLInputElement).value).toBe("Doses.");
    fireEvent.change(screen.getByLabelText("Caption"), { target: { value: "Drug doses" } });
    fireEvent.click(screen.getByRole("button", { name: "Add permission row" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PATCH")).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.init?.method === "PATCH")!.init!.body));
    expect(body.add_perm).toEqual({ type: "Table", num: "13.2", cap: "Drug doses", credit: "Reprinted with permission from X." });
  });

  it("asks before adding a permission row that already exists, and replaces it on yes", async () => {
    const calls = setup({ ...chapter, perms: [{ type: "Figure", num: "13.11", cap: "QRS terms. (From Selvester RH.)", credit: "", include: true }] });
    await waitFor(() => expect(screen.getByLabelText("Selected text")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Selected text"), { target: { value: "Figure 13.11 QRS terms. From Selvester RH. 1985." } });
    fireEvent.change(screen.getByLabelText("Add as"), { target: { value: "perm" } });
    fireEvent.click(screen.getByRole("button", { name: "Add permission row" }));
    expect(screen.getByRole("alertdialog", { name: "Row exists" }).textContent).toContain("Figure 13.11 already has a permission row");
    expect(calls.some((c) => c.init?.method === "PATCH")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Replace it" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PATCH")).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.init?.method === "PATCH")!.init!.body));
    expect(body.add_perm).toEqual({ type: "Figure", num: "13.11", cap: "QRS terms.", credit: "From Selvester RH. 1985.", replace: true });
  });

  it("edits a permission row: Split here moves the text after the cursor to the credit line", async () => {
    expect(unwrap("(From Selvester RH. 1985.)")).toBe("From Selvester RH. 1985.");
    expect(unwrap("From A (2019).")).toBe("From A (2019).");
    const calls = setup({ ...chapter, perms: [{ type: "Figure", num: "13.11", cap: "QRS terms. (From Selvester RH. 1985.)", credit: "", include: true }] });
    await waitFor(() => expect(screen.getByRole("button", { name: /Perms/ })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /Perms/ }));
    fireEvent.click(screen.getByRole("button", { name: "edit" }));
    const cap = screen.getByLabelText("Edit caption") as HTMLTextAreaElement;
    cap.setSelectionRange(11, 11);  // after 'QRS terms. '
    fireEvent.click(screen.getByRole("button", { name: /Split here/ }));
    expect(cap.value).toBe("QRS terms.");
    expect((screen.getByLabelText("Edit credit line") as HTMLTextAreaElement).value).toBe("From Selvester RH. 1985.");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PATCH")).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.init?.method === "PATCH")!.init!.body));
    expect(body.edit_perm).toMatchObject({ idx: 0, type: "Figure", num: "13.11", cap: "QRS terms.", credit: "From Selvester RH. 1985." });
  });
});
