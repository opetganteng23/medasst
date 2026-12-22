import { beforeEach, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { ApiError } from "../api/errors";
import { type Take, Upload, sha256 } from "./audio";

const take = (): Take => ({ id: "r1", encounter_id: "e1", purpose: "consultation", user_id: "u1", started_at: 0, seconds: 0 });
const server = { chunks: new Map<number, Blob>(), offline: 0 };

beforeEach(() => {
  vi.useFakeTimers();
  server.chunks.clear(); server.offline = 0;
  vi.spyOn(api, "putBytes").mockImplementation(async (url, b) => {
    if (server.offline-- > 0) throw new ApiError(0, "OFFLINE", "putus");
    server.chunks.set(Number(url.split("/").at(-1)), b);
  });
  vi.spyOn(api, "get").mockImplementation(async () => ({ received: [...server.chunks.keys()] }) as never);
  vi.spyOn(api, "post").mockImplementation(async (_url, body) => {
    const { chunks, sha256: sha } = body as { chunks: number; sha256: string };
    const missing = Array.from({ length: chunks }, (_, i) => i).filter((i) => !server.chunks.has(i));
    if (missing.length) throw new ApiError(409, "CHUNKS_MISSING", "kurang", { missing });
    const whole = new Blob(Array.from({ length: chunks }, (_, i) => server.chunks.get(i)!));
    if ((await sha256(whole)) !== sha) throw new ApiError(409, "CHECKSUM_MISMATCH", "beda");
    return { id: "j1", recording_id: "r1" } as never;
  });
});

const record = (u: Upload) => ["satu", "dua", "tiga"].forEach((t, i) => u.add(new Blob([t]), i + 1));

it("mengirim semua potongan berurutan walau jaringan sempat putus", async () => {
  const states: boolean[] = [];
  const u = new Upload(take(), (s) => states.push(s.offline));
  server.offline = 2;
  record(u);
  await vi.advanceTimersByTimeAsync(10_000);
  expect((await u.complete()).id).toBe("j1");
  expect([...server.chunks.keys()]).toEqual([0, 1, 2]);
  expect(states).toContain(true);
  expect(states.at(-1)).toBe(false);
});

it("mengirim ulang potongan yang hilang atau rusak di server", async () => {
  const u = new Upload(take(), () => {});
  record(u);
  await u.flush();
  server.chunks.delete(1);
  expect((await u.complete()).id).toBe("j1");

  server.chunks.set(2, new Blob(["rusak"]));
  expect((await u.complete()).id).toBe("j1");
  expect(await server.chunks.get(2)!.text()).toBe("tiga");
});

it("berhenti dan memberi tahu bila server menolak rekaman", async () => {
  vi.mocked(api.putBytes).mockRejectedValue(new ApiError(403, "FEATURE_NOT_ENTITLED", "tidak aktif"));
  const u = new Upload(take(), () => {});
  record(u);
  await expect(u.complete()).rejects.toMatchObject({ code: "FEATURE_NOT_ENTITLED" });
});
