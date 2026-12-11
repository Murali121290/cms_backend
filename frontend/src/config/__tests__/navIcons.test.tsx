import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { BOOK_PRODUCTION_LABEL, NAV_ICONS } from "../navIcons";

vi.mock("@/hooks/useRBAC", () => ({
  useRBAC: () => ({ canAccess: () => true, hasPermission: () => true, viewer: { username: "u", roles: [] } }),
}));
vi.mock("@/api/auth", () => ({ authApi: { logout: vi.fn() } }));
vi.mock("@tanstack/react-query", () => ({ useQueryClient: () => ({ clear: vi.fn() }) }));
vi.mock("@/components/ThemeSwitcher", () => ({ ThemeSwitcher: () => null }));

import { Sidebar } from "@/components/Sidebar";

describe("navIcons", () => {
  it("draws the book icon used by the landing page", () => {
    const { container } = render(<NAV_ICONS.bookProduction size={20} strokeWidth={1.6} />);
    const svg = container.querySelector("svg")!;
    expect(svg).toHaveAttribute("data-icon", "book-production");
    expect(svg).toHaveAttribute("width", "20");
    expect(svg.querySelectorAll("path")).toHaveLength(3);
  });

  it("sidebar shows 'Book Production' with the shared book icon and journal icon", () => {
    render(<MemoryRouter><Sidebar /></MemoryRouter>);
    const book = screen.getByRole("link", { name: BOOK_PRODUCTION_LABEL });
    expect(book.querySelector('svg[data-icon="book-production"]')).not.toBeNull();
    const journal = screen.getByRole("link", { name: "Journal Production" });
    expect(journal.querySelector('svg[data-icon="journal-production"]')).not.toBeNull();
    expect(screen.queryByText("Books Production")).toBeNull();
  });
});
