import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// The default of one second is too short on a busy machine.
configure({ asyncUtilTimeout: 5000 });

// jsdom has no layout, so it lacks these browser features that Ant Design uses.
window.matchMedia ??= (query: string) =>
  ({
    matches: false,
    media: query,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }) as unknown as MediaQueryList;
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
