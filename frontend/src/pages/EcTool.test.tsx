import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { EcTool } from "@/pages/EcTool";

const chapter = {
  file: "Giusti_Ch 1.docx", n: 1, sheet: "Ch 1", title: "Philosophy of Osteopathic Medicine",
  author: "Michael A. Seffinger and Raymond J. Hruby", msp: 51, words: 12601, refs: 51, tables: 2, boxes: 3,
  item1_label: "Boxes", figs: ["1.1"], errors: [],
  art: [{ label: "1.1 A-B", type: "", note: "" }],
  perms: [
    { type: "Figure", num: "1.1", cap: "A. Still.", credit: "(Courtesy of the Museum.)", cls: "Courtesy of", likely: "Yes", src: "Legend section", include: true },
    { type: "Table", num: "1.1", cap: "Tenets", credit: "Adapted from Smith.", cls: "Adapted", likely: "Yes", src: "Below table / box", include: true, ai: "different", ai_credit: "Adapted from Smith J, 2020." },
  ],
  flags: [{ area: "Art", msg: "Art type for 1 figure(s) to confirm", done: false }],
  ev: { H2: { p: 3, text: "<CT>Philosophy of Osteopathic Medicine", rule: "<CT> tag" }, B6: { p: 200, text: "<H1>References", rule: "12,601 body words ÷ 250 = 50.40 → rounded up = 51" } },
};

const extractResponse = { chapters: [chapter], item_types: ["Figure", "Table", "Box", "Photo"], art_types: ["1/c", "2/c", "4/c", "BW", "CP"] };
const buildResponse = {
  filename: "EC_Log_15-Dec-26.xlsx", xlsx_base64: btoa("PK"),
  writes: [{ sheet: "Ch 1", cell: "H2", value: "Edited title" }, { sheet: "Permissions Log", cell: "B7", value: 1 }],
  warnings: [],
  sanity: { dropdowns_kept: true, external_links: 2, custom_xml: 9, recalc_on_open: true, opens: true },
  comparison: null,
  grids: {
    total: 3,
    other: [{ sheet: "Look Up", cell: "A11", value: "Photo" }],
    sheets: [
      { name: "Ch 1", rows: [1, 2, 3], cols: 8, widths: [92, 65, 65, 65, 65, 65, 65, 200], merged: [], writes: 2,
        cells: { A1: { v: "Chapter #:", b: 1 }, H1: { v: "1", w: 1 }, A2: { v: "Chpt. Title:", b: 1 }, H2: { v: "Edited title", w: 1 }, A3: { v: "Chpt. Author:", b: 1 } } },
      { name: "MS LOG", rows: [1, 2, 3, 15], cols: 4, widths: [74, 221, 65, 124], merged: ["B3:C3"], writes: 1,
        cells: { A3: { v: "Title", b: 1 }, B3: { v: "My Book, 2e", w: 1 }, A15: { f: "='Ch 1'!H1", v: "0" } } },
    ],
  },
};
const headerResponse = {
  sheets: {
    "MS LOG": { name: "MS LOG", rows: [1, 2, 3], cols: 3, widths: [74, 221, 65], merged: ["B3:C3"], writes: 0, cells: { A3: { v: "Title", b: 1 } } },
    "Permissions Log": { name: "Permissions Log", rows: [1, 2, 3, 4], cols: 6, widths: [65, 65, 65, 65, 65, 65], merged: [], writes: 0, cells: { A4: { v: "Title, Edition:", b: 1 } } },
  },
};
const byId = (id: string) => document.getElementById(id) as HTMLInputElement;

function pick(testId: string, names: string[]) {
  fireEvent.change(screen.getByTestId(testId), { target: { files: names.map((n) => new File(["x"], n)) } });
}

describe("EcTool", () => {
  beforeEach(() => {
    (window.URL as any).createObjectURL = vi.fn(() => "blob:x");
    (window.URL as any).revokeObjectURL = vi.fn();
    localStorage.clear();
  });
  afterEach(() => vi.restoreAllMocks());

  it("extracts, sends edited values to build, and downloads the workbook", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (url: any) => {
      const u = String(url);
      const body = u.endsWith("/options") ? { ai_available: true, ai_model: "gemini-2.5-flash" } : u.endsWith("/header-preview") ? headerResponse : u.endsWith("/extract") ? extractResponse : buildResponse;
      return new Response(JSON.stringify(body), { status: 200 });
    });
    const posts = () => fetchSpy.mock.calls.filter((c) => c[1]?.method === "POST");
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<MemoryRouter><EcTool /></MemoryRouter>);

    pick("docs-input", ["Giusti_Ch 1.docx", "Giusti_Ch 4.docx"]);

    // book details: defaults, live preview, copied fields
    expect(byId("ec-book-msp_pp").value).toBe("3");
    expect(byId("ec-book-refs_pp").value).toBe("50");
    fireEvent.change(byId("ec-book-title"), { target: { value: "My Book, 2e" } });
    fireEvent.change(byId("ec-book-editor"), { target: { value: "A. Editor" } });
    fireEvent.change(byId("ec-book-isbn"), { target: { value: "978-1" } });
    fireEvent.change(byId("ec-book-chapters"), { target: { value: "40" } });
    await waitFor(() => expect(document.querySelector('td[data-r="B3"]')?.textContent).toBe("My Book, 2e"));
    expect(document.querySelector('td[data-r="B3"]')?.className).toContain("w");
    expect(byId("ec-book-perm_title").placeholder).toBe("My Book, 2e");
    expect(JSON.parse(localStorage.getItem("ecTool.bookDetails.v1")!).last.title).toBe("My Book, 2e");
    expect(screen.getByRole("radio", { name: "Manual" }).getAttribute("aria-checked")).toBe("true"); // default
    await waitFor(() => expect(screen.getByRole("radio", { name: "AI" }).hasAttribute("disabled")).toBe(false)); // server has a Gemini key
    fireEvent.click(screen.getByRole("radio", { name: "AI" }));
    expect(screen.getByRole("radio", { name: "AI" }).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: /run extraction/i }));
    await waitFor(() => expect(screen.getByLabelText("Chapter title")).toBeTruthy());
    expect(posts()[0][0]).toBe("/api/v2/ec-tool/extract");
    expect((posts()[0][1]!.body as FormData).getAll("files").map((f: any) => f.name)).toEqual(["Giusti_Ch 1.docx", "Giusti_Ch 4.docx"]);
    expect((posts()[0][1]!.body as FormData).get("ai")).toBe("true");

    // evidence is shown, values are editable
    expect(screen.getByText(/rounded up = 51/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Chapter title"), { target: { value: "Edited title" } });

    // exclude the table row, set an art type
    fireEvent.click(screen.getByRole("button", { name: /Permissions \(2\)/ }));
    fireEvent.click(screen.getByRole("button", { name: "use this" })); // take the AI reading of the table credit
    fireEvent.click(screen.getByLabelText("Log Table 1.1"));
    fireEvent.click(screen.getByRole("button", { name: /Art log \(1\)/ }));
    const fourC = screen.getAllByRole("button", { name: "4/c" });
    fireEvent.click(fourC[fourC.length - 1]);
    fireEvent.click(screen.getByRole("button", { name: /Review \(1\)/ }));
    fireEvent.click(screen.getByRole("checkbox"));
    expect(screen.getByRole("button", { name: /Review \(0\)/ })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /^fill template$/i }));
    await waitFor(() => expect(screen.getByText("Filled template")).toBeTruthy());
    expect(posts()[1][0]).toBe("/api/v2/ec-tool/build");
    const sent = JSON.parse((posts()[1][1]!.body as FormData).get("chapters") as string);
    expect(sent[0].title).toBe("Edited title");
    expect(sent[0].perms.map((p: any) => p.include)).toEqual([true, false]);
    expect(sent[0].perms[1].credit).toBe("Adapted from Smith J, 2020.");
    expect(sent[0].art[0].type).toBe("4/c");
    expect((posts()[1][1]!.body as FormData).get("template")).toBeNull(); // bundled template
    const book = JSON.parse((posts()[1][1]!.body as FormData).get("book") as string);
    expect(book).toMatchObject({ title: "My Book, 2e", editor: "A. Editor", perm_title: "My Book, 2e", perm_author: "A. Editor", isbn: "978-1", chapters: "40", msp_pp: "3" });

    // step 3 Excel view: chapter sheet note, missing author flagged, linked formula preview, other writes
    expect(screen.getByTestId("ch-note").textContent).toContain("Not in the Word file: H3 author");
    expect(document.querySelector('td[data-r="H3"]')?.className).toContain("miss");
    expect(screen.getByText(/Also written: Look Up!A11/)).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: /MS LOG/ }));
    expect(document.querySelector('td[data-r="A15"]')?.textContent).toBe("1");
    fireEvent.click(document.querySelector('td[data-r="A15"]')!);
    expect(screen.getByTestId("xl-formula").textContent).toContain("='Ch 1'!H1");
    fireEvent.click(screen.getByRole("tab", { name: "List" }));
    expect(screen.getByText("My Book, 2e")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /^output$/i }));
    expect(screen.getByText("Dropdowns kept (Status, Item type)")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /download workbook/i }));
    expect(clickSpy).toHaveBeenCalled();
  });

  it("shows the server error", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify({ detail: "No .docx chapter files were uploaded." }), { status: 400 }));
    render(<MemoryRouter><EcTool /></MemoryRouter>);
    expect(screen.getByRole("radio", { name: "AI" }).hasAttribute("disabled")).toBe(true); // no Gemini key → Manual only
    pick("docs-input", ["notes.zip"]);
    fireEvent.click(screen.getByRole("button", { name: /run extraction/i }));
    await waitFor(() => expect(screen.getAllByText("No .docx chapter files were uploaded.").length).toBeGreaterThan(0));
  });
});
