import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";

if (!window.matchMedia) {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (q: string) => ({ matches: false, media: q, onchange: null, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false }),
  });
}
class RO { observe() {} unobserve() {} disconnect() {} }
const g = globalThis as unknown as Record<string, unknown>;
g.ResizeObserver = g.ResizeObserver ?? RO;
g.IntersectionObserver = g.IntersectionObserver ?? RO;
Element.prototype.scrollTo = Element.prototype.scrollTo ?? function () {};
if (typeof g.DOMMatrixReadOnly !== "function") {
  g.DOMMatrixReadOnly = class { m11 = 1; m22 = 1; m41 = 0; m42 = 0; constructor(_t?: string) { void _t; } };
}
beforeEach(() => { try { localStorage.clear(); } catch { /* ignore */ } });
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
