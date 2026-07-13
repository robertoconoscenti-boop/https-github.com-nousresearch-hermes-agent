import { afterEach, describe, expect, it, vi } from "vitest";

import { ptyAttachToken } from "./pty-attach-token";

function storage() {
  const values = new Map<string, string>();
  return {
    getItem: vi.fn((key: string) => values.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => void values.set(key, value)),
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ptyAttachToken", () => {
  it("reuses the tab-local token across reloads without touching shared localStorage", () => {
    const sessionStorage = storage();
    const localStorage = storage();
    vi.stubGlobal("window", { sessionStorage, localStorage });
    vi.stubGlobal("crypto", {
      getRandomValues: (bytes: Uint8Array) => bytes.fill(7),
    });

    expect(ptyAttachToken()).toBe("07".repeat(16));
    expect(ptyAttachToken()).toBe("07".repeat(16));
    expect(sessionStorage.setItem).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem).not.toHaveBeenCalled();
    expect(localStorage.setItem).not.toHaveBeenCalled();
  });

  it("rotates the attachment after an explicitly fresh session", () => {
    const sessionStorage = storage();
    let nextByte = 1;
    vi.stubGlobal("window", { sessionStorage });
    vi.stubGlobal("crypto", {
      getRandomValues: (bytes: Uint8Array) => bytes.fill(nextByte++),
    });

    expect(ptyAttachToken()).toBe("01".repeat(16));
    expect(ptyAttachToken(true)).toBe("02".repeat(16));
  });
});
