import { describe, expect, it } from "vitest";
import { formatReportChapter, formatReportChapterHeading, formatReportChapterLabel } from "@/Reports/chapterDisplay";

describe("chapterDisplay", () => {
  it('formats "00" as "Book" and "Ch 00 - Art" / "Book 00 - Art" as "Book-Art"', () => {
    expect(formatReportChapter("00")).toBe("Book");
    expect(formatReportChapter("0")).toBe("Book");
    expect(formatReportChapter("Ch 00 - Art")).toBe("Book-Art");
    expect(formatReportChapter("Book 00 - Art")).toBe("Book-Art");
    expect(formatReportChapter("01")).toBe("01");
    expect(formatReportChapter("Ch 01 - Art")).toBe("Ch 01 - Art");
    expect(formatReportChapter("Design")).toBe("Design");
  });

  it("formats headings with Chapter prefix only for regular chapters", () => {
    expect(formatReportChapterHeading("00")).toBe("Book");
    expect(formatReportChapterHeading("Ch 00 - Art")).toBe("Book-Art");
    expect(formatReportChapterHeading("01")).toBe("Chapter 01");
    expect(formatReportChapterHeading("Ch 01 - Art")).toBe("Ch 01 - Art");
    expect(formatReportChapterHeading("Design")).toBe("Design");
  });

  it('spells out numbered chapters only ("01" -> "Chapter 01")', () => {
    expect(formatReportChapterLabel("01")).toBe("Chapter 01");
    expect(formatReportChapterLabel("12a")).toBe("Chapter 12a");
    expect(formatReportChapterLabel("00")).toBe("Book");
    expect(formatReportChapterLabel("Ch 00 - Art")).toBe("Book-Art");
    for (const keep of ["Design", "Ch 01 - Art", "Inputs", "CE support", "Book-Art"]) {
      expect(formatReportChapterLabel(keep)).toBe(keep);
    }
  });
});
