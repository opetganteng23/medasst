import { afterEach, expect, it, vi } from "vitest";
import { httpRequest, setCsrf } from "./client";

afterEach(() => vi.unstubAllGlobals());
const stub = (fn: () => Promise<Response>) => { const m = vi.fn(fn); vi.stubGlobal("fetch", m); return m; };

it("mengirim token CSRF dan kunci idempotensi saat membuat data", async () => {
  const f = stub(async () => Response.json({ id: 1 }));
  setCsrf("abc");
  expect(await httpRequest("POST", "/patients", { a: 1 })).toEqual({ id: 1 });
  const [url, init] = f.mock.calls[0] as unknown as [string, { headers: Record<string, string> }];
  expect(url).toBe("/api/v1/patients");
  expect(init.headers).toMatchObject({ "X-CSRF-Token": "abc", "Idempotency-Key": expect.any(String) });
});
it("membaca amplop galat server", async () => {
  stub(async () => Response.json({ error: { code: "NOTE_BLOCKED", message: "Belum bisa." } }, { status: 409 }));
  await expect(httpRequest("GET", "/x")).rejects.toMatchObject({ status: 409, code: "NOTE_BLOCKED", message: "Belum bisa." });
});
it("membedakan jaringan putus dari galat server", async () => {
  stub(async () => { throw new TypeError("fetch failed"); });
  await expect(httpRequest("GET", "/x")).rejects.toMatchObject({ code: "OFFLINE" });
});
