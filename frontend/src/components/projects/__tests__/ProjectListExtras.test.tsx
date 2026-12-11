import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import {
  ChapterStatusBlock,
  EXTRA_TABLE_HEADERS,
  ExtraTableCells,
  JobIdChip,
  PageChips,
  RowLink,
} from "../ProjectListExtras";

const project = {
  id: 7,
  project_code: "Freitas_190845",
  chapter_status_counts: { not_started: 2, in_progress: 1, with_qa: 1, ready_to_move: 1, completed: 3 },
  current_stages: [
    { stage: "Language Editing", count: 8 },
    { stage: "Manuscript Analysis", count: 3 },
  ],
  ms_pages: 230,
  proof_pages: 212,
  wms_chapter_total: 8,
};

const wrap = (ui: React.ReactNode) => render(<MemoryRouter>{ui}</MemoryRouter>);

describe("ProjectListExtras", () => {
  it("renders the job id chip as a link to the project", () => {
    wrap(<JobIdChip code="Freitas_190845" href="/clients/1/projects/7" />);
    const link = screen.getByTestId("job-id-chip");
    expect(link.tagName).toBe("A");
    expect(link).toHaveAttribute("href", "/clients/1/projects/7");
    expect(link).toHaveTextContent("Freitas_190845");
  });

  it("renders nothing for a missing job id", () => {
    const { container } = wrap(<JobIdChip code={null} href="/x" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows status counts, total and stage links", () => {
    wrap(<ChapterStatusBlock project={project} />);
    const block = screen.getByTestId("chapter-status-block");
    expect(block).toHaveTextContent("8 chapters");
    for (const label of ["Not started", "In progress", "With QA", "Ready to move", "Completed"]) {
      expect(block).toHaveTextContent(label);
    }
    const le = within(block).getByRole("link", { name: "8 in Language Editing" });
    expect(le).toHaveAttribute("href", "/workspace?stage=Language%20Editing");
    expect(within(block).getByRole("link", { name: "3 in Manuscript Analysis" })).toBeInTheDocument();
  });

  it("hides the status block when there are no chapters", () => {
    const { container } = wrap(<ChapterStatusBlock project={{ ...project, wms_chapter_total: 0 }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows MS and Proof chips, Proof only once proofs exist", () => {
    const { rerender } = wrap(<PageChips project={project} />);
    expect(screen.getByText("MS 230")).toBeInTheDocument();
    expect(screen.getByText("Proof 212")).toBeInTheDocument();
    rerender(<MemoryRouter><PageChips project={{ ...project, proof_pages: null }} /></MemoryRouter>);
    expect(screen.getByText("MS 230")).toBeInTheDocument();
    expect(screen.queryByText(/^Proof/)).toBeNull();
  });

  it("renders the appended table cells in header order", () => {
    expect(EXTRA_TABLE_HEADERS).toEqual(["Chapter status", "Current stage(s)"]);
    wrap(<table><tbody><tr><ExtraTableCells project={project} /></tr></tbody></table>);
    const cells = screen.getAllByRole("cell");
    expect(cells).toHaveLength(2);
    expect(cells[1]).toHaveTextContent("8 in Language Editing, 3 in Manuscript Analysis");
  });

  it("RowLink leaves a plain click to the row handler but lets ctrl-click open natively", () => {
    const onRow = vi.fn();
    wrap(<div onClick={onRow}><RowLink to="/clients/1/projects/7">Book</RowLink></div>);
    const link = screen.getByRole("link", { name: "Book" });
    expect(link).toHaveAttribute("href", "/clients/1/projects/7");
    fireEvent.click(link);
    expect(onRow).toHaveBeenCalledTimes(1);
    fireEvent.click(link, { ctrlKey: true });
    expect(onRow).toHaveBeenCalledTimes(1);
  });
});
