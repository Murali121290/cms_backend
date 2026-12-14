import { describe, expect, it } from "vitest";
import { buildStyledXlsxBytes } from "@/utils/styledExcelExport";

describe("buildStyledXlsxBytes", () => {
  it("produces a valid OOXML xlsx archive containing red delay and blue hold styles", () => {
    const bytes = buildStyledXlsxBytes(
      ["Client", "Project", "Status"],
      [
        { tone: "delay", values: ["Springer & Co", "PRJ-01", "Delay (2d)"] },
        { tone: "hold", values: ["Wolters Kluwer", "PRJ-02", "Hold"] },
        { tone: "default", values: ["FA Davis", "PRJ-03", "In-Progress"] },
      ],
      "Schedules Report"
    );

    // ZIP local file header magic: PK\x03\x04
    expect(bytes[0]).toBe(0x50);
    expect(bytes[1]).toBe(0x4b);
    expect(bytes[2]).toBe(0x03);
    expect(bytes[3]).toBe(0x04);

    const text = new TextDecoder().decode(bytes);
    // Delay red fill & font, Hold blue fill & font
    expect(text).toContain("FFFECACA");
    expect(text).toContain("FF991B1B");
    expect(text).toContain("FFBFDBFE");
    expect(text).toContain("FF1E40AF");
    // Escaped ampersand in inlineStr
    expect(text).toContain("Springer &amp; Co");
    expect(text).toContain('s="2"');
    expect(text).toContain('s="3"');
    expect(text).toContain("<cellStyles");
    expect(text).toContain('dimension ref="A1:C4"');
    expect(text).toContain("<sheetFormatPr");
    expect(text).toContain("<selection");
    // .rels parts use the OPC package type; the spreadsheetml variant makes Excel "repair" the file
    expect(text).toContain('Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"');
    expect(text).not.toContain("spreadsheetml.relationships+xml");
  });

  it("colours only the toneColumns cells when given", () => {
    const text = new TextDecoder().decode(
      buildStyledXlsxBytes(["Client", "Planned End", "Status"], [{ tone: "delay", toneColumns: [1], values: ["A", "01-01-2026", "Delay (2d)"] }])
    );
    expect(text).toContain('<c r="A2" s="0"');
    expect(text).toContain('<c r="B2" s="2"');
    expect(text).toContain('<c r="C2" s="0"');
  });
});
