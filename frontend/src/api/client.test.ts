/**
 * Regression tests for the ``apiClient`` 401 → session-refresh → retry
 * interceptor.
 *
 * The previous behaviour was ``window.location.replace('/login')`` on
 * every 401 — manifesting to users as "page exits unexpectedly" when
 * their JWT expired in the middle of a long-running flow (154 s save
 * on Jensen, then a Review-Findings navigation). The fix: on the first
 * 401 for a non-session endpoint, try POST ``/session/refresh``, and
 * if the refresh succeeds, replay the original request transparently.
 *
 * These tests mock axios' adapter so we exercise the interceptor
 * without any network / DOM. ``window.location`` is replaced with a
 * spy so we can assert "no redirect on successful refresh" vs
 * "redirect on hopeless refresh".
 */
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import type { AxiosRequestConfig } from "axios";
import axios from "axios";

// Module under test — must be imported dynamically per test so a fresh
// interceptor chain is re-registered. (The interceptor module is
// stateful: it holds a module-level ``_refreshInFlight`` promise.)
async function freshClient() {
  vi.resetModules();
  const mod = await import("./client");
  return mod.default;
}

function mockLocationReplace() {
  const calls: string[] = [];
  const orig = window.location;
  // jsdom marks ``location`` non-configurable; replace via defineProperty.
  Object.defineProperty(window, "location", {
    value: {
      ...orig,
      pathname: "/",
      replace: (url: string) => {
        calls.push(url);
      },
    },
    writable: true,
  });
  return calls;
}

describe("apiClient 401 → refresh → retry interceptor", () => {
  let refreshSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("refreshes the session and retries the original request on 401", async () => {
    const api = await freshClient();

    let apiCallCount = 0;
    let refreshCallCount = 0;

    // Mock axios.post for the explicit refresh call. The refresh path
    // uses the raw ``axios`` module (not the ``api`` instance) to
    // avoid re-entering the interceptor.
    refreshSpy = vi.spyOn(axios, "post").mockImplementation(async (url: string) => {
      refreshCallCount += 1;
      if (url.includes("/session/refresh")) {
        return { data: { user: { id: 1, username: "admin" } }, status: 200 } as any;
      }
      throw new Error(`unexpected axios.post for ${url}`);
    });

    // Replace the ``api`` adapter: first call to /some-endpoint returns
    // 401; second call (the retry) returns 200.
    api.defaults.adapter = async (config: AxiosRequestConfig) => {
      apiCallCount += 1;
      if (apiCallCount === 1) {
        const err: any = new Error("Request failed with status code 401");
        err.response = { status: 401, data: {} };
        err.config = config;
        throw err;
      }
      return {
        data: { ok: true },
        status: 200,
        statusText: "OK",
        headers: {},
        config,
      } as any;
    };

    const res = await api.get("/some-endpoint");
    expect(res.data).toEqual({ ok: true });
    expect(apiCallCount).toBe(2); // original + retry
    expect(refreshCallCount).toBe(1); // exactly one refresh
  });

  it("falls through to login redirect when refresh fails", async () => {
    const api = await freshClient();
    const locationCalls = mockLocationReplace();

    refreshSpy = vi.spyOn(axios, "post").mockImplementation(async () => {
      const err: any = new Error("refresh failed");
      err.response = { status: 401, data: {} };
      throw err;
    });

    api.defaults.adapter = async (config: AxiosRequestConfig) => {
      const err: any = new Error("Request failed with status code 401");
      err.response = { status: 401, data: {} };
      err.config = config;
      throw err;
    };

    await expect(api.get("/some-endpoint")).rejects.toMatchObject({
      response: { status: 401 },
    });
    expect(locationCalls).toEqual(["/login"]);
  });

  it("does NOT attempt refresh when the failing request is already the refresh endpoint", async () => {
    const api = await freshClient();
    let refreshCallCount = 0;
    refreshSpy = vi.spyOn(axios, "post").mockImplementation(async () => {
      refreshCallCount += 1;
      const err: any = new Error("401");
      err.response = { status: 401, data: {} };
      throw err;
    });

    api.defaults.adapter = async (config: AxiosRequestConfig) => {
      const err: any = new Error("Request failed with status code 401");
      err.response = { status: 401, data: {} };
      err.config = config;
      throw err;
    };

    await expect(
      api.post("/session/refresh", {}).catch((e) => Promise.reject(e)),
    ).rejects.toMatchObject({ response: { status: 401 } });
    // We must NOT loop: no ``axios.post`` to /session/refresh should
    // be attempted by the interceptor because the failing request IS
    // /session/refresh.
    expect(refreshCallCount).toBe(0);
  });

  it("does NOT retry /session/login failures as a refresh loop", async () => {
    const api = await freshClient();
    let refreshCallCount = 0;
    refreshSpy = vi.spyOn(axios, "post").mockImplementation(async () => {
      refreshCallCount += 1;
      return { data: {}, status: 200 } as any;
    });

    api.defaults.adapter = async (config: AxiosRequestConfig) => {
      const err: any = new Error("Request failed with status code 401");
      err.response = { status: 401, data: {} };
      err.config = config;
      throw err;
    };

    await expect(
      api.post("/session/login", { username: "x", password: "y" }),
    ).rejects.toMatchObject({ response: { status: 401 } });
    expect(refreshCallCount).toBe(0);
  });

  it("only one refresh fires when many parallel 401s hit the interceptor at once", async () => {
    const api = await freshClient();

    let apiCallCount = 0;
    let refreshCallCount = 0;

    // Slow refresh so the burst of 401s all find ``_refreshInFlight`` set.
    refreshSpy = vi.spyOn(axios, "post").mockImplementation(async (url: string) => {
      if (url.includes("/session/refresh")) {
        refreshCallCount += 1;
        await new Promise((r) => setTimeout(r, 20));
        return { data: {}, status: 200 } as any;
      }
      throw new Error("unexpected");
    });

    api.defaults.adapter = async (config: AxiosRequestConfig) => {
      apiCallCount += 1;
      // First 3 calls (the originals) each return 401; retries return 200.
      if (apiCallCount <= 3) {
        const err: any = new Error("401");
        err.response = { status: 401, data: {} };
        err.config = config;
        throw err;
      }
      return {
        data: { ok: true },
        status: 200,
        statusText: "OK",
        headers: {},
        config,
      } as any;
    };

    const results = await Promise.all([
      api.get("/a"),
      api.get("/b"),
      api.get("/c"),
    ]);
    expect(results.map((r) => r.status)).toEqual([200, 200, 200]);
    // Three originals fail with 401, three retries succeed = 6 adapter calls.
    expect(apiCallCount).toBe(6);
    // The three parallel 401s share a single refresh promise, so only
    // ONE refresh call is made.
    expect(refreshCallCount).toBe(1);
  });
});
