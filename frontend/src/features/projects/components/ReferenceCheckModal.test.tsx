import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { startProcessingJob } from "@/api/processing";
import type { FileRecord } from "@/types/api";
import { ReferenceCheckModal } from "./ReferenceCheckModal";

vi.mock("@/api/processing", () => ({ startProcessingJob: vi.fn().mockResolvedValue({}) }));
vi.mock("@/components/ui/useToast", () => ({ useToast: () => ({ addToast: vi.fn() }) }));

const boxes = () => screen.getAllByRole("checkbox"); // Steps 1–4, then Report Only
const checked = () => boxes().slice(0, 4).map((b) => b.getAttribute("aria-checked") === "true");

describe("ReferenceCheckModal", () => {
  beforeEach(() => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ReferenceCheckModal file={{ id: 9, filename: "ch1.docx" } as FileRecord} isOpen onClose={vi.fn()} />
      </QueryClientProvider>,
    );
  });
  afterEach(() => vi.clearAllMocks());

  it("starts with Step 4 off and treats Steps 3 and 4 as alternatives", () => {
    expect(checked()).toEqual([true, false, false, false]);
    fireEvent.mouseDown(boxes()[2]);
    expect(checked()).toEqual([true, false, true, false]);
    fireEvent.mouseDown(boxes()[3]);
    expect(checked()).toEqual([true, false, false, true]);
    fireEvent.mouseDown(boxes()[2]);
    expect(checked()).toEqual([true, false, true, false]);
  });

  it("submits Step 4 on its own", async () => {
    fireEvent.mouseDown(boxes()[0]);
    fireEvent.mouseDown(boxes()[3]);
    expect(screen.getAllByText(/④ Reference Colour Tagging Only/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: /Start Processing/ }));
    await waitFor(() => expect(startProcessingJob).toHaveBeenCalledTimes(1));
    expect(startProcessingJob).toHaveBeenCalledWith(9, "reference_validation", "style", expect.objectContaining({
      run_validation: false, run_name_year_validation: false, run_conversion: false, run_color_only: true,
    }));
  });
});
