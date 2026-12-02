import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { PostProdEocBuilder } from "@/pages/PostProdEocBuilder";

const response = {
  keys: [{ file: "ch01_answerkey_final.docx", sections: [
    { name: "Review Your Knowledge", workbook: false, answers: 10 },
    { name: "Apply Your Knowledge", workbook: false, answers: 3 },
    { name: "Workbook: Vocabulary", workbook: true, answers: 8 },
  ] }],
  builds: [
    { source: "ch01.rtf", key: "ch01_answerkey_final.docx", output: "cdev2028_tx_ch01.docx", chapter: 1, built: true,
      answers_included: true, heading_errors: [], mapped_headings: ["Recall and Application → Review Your Knowledge"],
      source_count: 13, key_count: 13, error_report: null, questions: 13, answered: 12,
      missing_answers: [7], missing_lo: [], skipped_open: 15, skipped_sections: ["Expand Your Learning"], section_pairs: [], problems: [] },
    { source: "ch02.rtf", key: "ch02_answerkey_final.docx", output: "cdev2028_tx_ch02.docx", chapter: 2, built: true,
      answers_included: false, heading_errors: [], mapped_headings: [],
      source_count: 10, key_count: 9, error_report: "cdev2028_tx_ch02_COUNT_ERROR.docx",
      questions: 10, answered: 0, missing_answers: [], missing_lo: [], skipped_open: 0, skipped_sections: [], section_pairs: [],
      problems: ["10 question(s) in the source but 9 answer(s) in the key — built without * answers"] },
  ],
  unused_keys: ["ch09_answerkey_final.docx"],
  report: { totals: { errors: 2, warnings: 0 }, files: [{ file: "cdev2028_tx_ch01.docx", errors: 0, warnings: 0, status: "pass" }] },
  artifacts: { zip_base64: btoa("PK"), zip_name: "cdev2028_eoc_built.zip", xlsx_base64: btoa("PK") },
};

function pick(testId: string, names: string[]) {
  const input = screen.getByTestId(testId) as HTMLInputElement;
  fireEvent.change(input, { target: { files: names.map((n) => new File(["x"], n)) } });
}

describe("PostProdEocBuilder", () => {
  beforeEach(() => {
    localStorage.clear();
    (window.URL as any).createObjectURL = vi.fn(() => "blob:x");
    (window.URL as any).revokeObjectURL = vi.fn();
  });
  afterEach(() => vi.restoreAllMocks());

  it("sends all sources, keys and the prefix, downloads the ZIP and clears the inputs", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }));
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<MemoryRouter><PostProdEocBuilder /></MemoryRouter>);

    pick("source-input", ["ch01.rtf", "ch02.rtf", "notes.pdf"]); // pdf is not a source type
    pick("key-input", ["ch01_answerkey_final.docx", "ch09_answerkey_final.docx"]);
    expect(screen.getAllByText(/file\(s\) selected/).map((e) => e.textContent)).toEqual(["2 file(s) selected", "2 file(s) selected"]);
    const prefix = screen.getByRole("combobox") as HTMLInputElement;
    fireEvent.change(prefix, { target: { value: "cdev2028_eoc" } });
    expect(screen.getByText("cdev2028_tx_ch01.docx")).toBeTruthy(); // output-name hint

    const btn = screen.getByRole("button", { name: /build & download zip/i });
    fireEvent.mouseDown(btn);
    fireEvent.click(btn);

    await waitFor(() => expect(clickSpy).toHaveBeenCalled()); // ZIP download triggered
    const body = fetchSpy.mock.calls[0][1]!.body as FormData;
    expect(body.getAll("source_files").map((f: any) => f.name)).toEqual(["ch01.rtf", "ch02.rtf"]);
    expect(body.getAll("answer_keys").map((f: any) => f.name)).toEqual(["ch01_answerkey_final.docx", "ch09_answerkey_final.docx"]);
    expect(body.get("reference_prefix")).toBe("cdev2028_eoc");

    expect(prefix.value).toBe("");
    expect(screen.queryByText(/file\(s\) selected/)).toBeNull();
    expect(screen.getByText("ch09_answerkey_final.docx")).toBeTruthy(); // unused key listed
    expect(screen.getByText(/Q7 — add \* by hand/)).toBeTruthy();
    // ch02: 10 questions vs 9 answers → Word file without answers + Word error report
    expect(screen.getByText("cdev2028_tx_ch02.docx")).toBeTruthy();
    expect(screen.getByText("errors/cdev2028_tx_ch02_COUNT_ERROR.docx")).toBeTruthy();
    expect(screen.getByText("count mismatch")).toBeTruthy();
    expect(screen.getByText("no answers")).toBeTruthy();
    expect(screen.getByText(/1 without answers/)).toBeTruthy();
    expect(JSON.parse(localStorage.getItem("eocValidator.recentPrefixes") || "[]")).toEqual(["cdev2028_eoc"]);
    expect(body.get("heading_map")).toBeNull(); // no mapping entered → not sent
    // fixed EOC style: no output options on the page or in the request
    expect(screen.queryByTestId("output-options")).toBeNull();
    expect(body.get("matching")).toBeNull();
    expect(body.get("solution_prefix")).toBeNull();
    expect(body.get("short_answers")).toBeNull();
  });

  it("heading mapping: add/remove pairs, sent as JSON, kept after the build, key headings as chips, clear", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify(response), { status: 200 }));
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<MemoryRouter><PostProdEocBuilder /></MemoryRouter>);

    fireEvent.click(screen.getByRole("button", { name: /heading mapping \(optional\)/i }));
    fireEvent.change(screen.getByLabelText("Heading in question file 1"), { target: { value: "Recall and Application" } });
    fireEvent.change(screen.getByLabelText("Heading in answer key 1"), { target: { value: "Review Your Knowledge" } });
    fireEvent.click(screen.getByRole("button", { name: "+ Add pair" }));
    fireEvent.change(screen.getByLabelText("Heading in question file 2"), { target: { value: "Check It" } });
    fireEvent.change(screen.getByLabelText("Heading in answer key 2"), { target: { value: "Apply Your Knowledge" } });
    fireEvent.click(screen.getByRole("button", { name: "+ Add pair" })); // empty 3rd row is ignored
    expect(screen.getByText("2 pairs")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove pair 3" }));

    pick("source-input", ["ch01.rtf"]);
    pick("key-input", ["ch01_answerkey_final.docx"]);
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "cdev2028_eoc" } });
    const btn = screen.getByRole("button", { name: /build & download zip/i });
    fireEvent.mouseDown(btn);
    fireEvent.click(btn);
    await waitFor(() => expect(fetchSpy).toHaveBeenCalled());
    const body = fetchSpy.mock.calls[0][1]!.body as FormData;
    expect(JSON.parse(body.get("heading_map") as string)).toEqual([
      { source: "Recall and Application", key: "Review Your Knowledge" },
      { source: "Check It", key: "Apply Your Knowledge" },
    ]);
    await waitFor(() => expect(screen.getByText(/Recall and Application → Review Your Knowledge \(mapping\)/)).toBeTruthy());

    // mapping kept after the build (and remembered), key headings offered as chips (workbook excluded)
    expect((screen.getByLabelText("Heading in question file 1") as HTMLInputElement).value).toBe("Recall and Application");
    expect(JSON.parse(localStorage.getItem("eocBuilder.headingMap") || "[]")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Apply Your Knowledge" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Workbook: Vocabulary" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Clear mapping" }));
    expect(JSON.parse(localStorage.getItem("eocBuilder.headingMap") || "[]")).toEqual([]);
    expect((screen.getByLabelText("Heading in question file 1") as HTMLInputElement).value).toBe("");
  });
});
