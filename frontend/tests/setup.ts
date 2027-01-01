import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(cleanup);

// jsdom lacks these. Radix needs them.
Element.prototype.scrollIntoView = () => {};
Element.prototype.hasPointerCapture = () => false;
globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };

export const router = { replace: vi.fn(), push: vi.fn() };
export const address = { search: "" };
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/test",
  useSearchParams: () => new URLSearchParams(address.search),
}));
