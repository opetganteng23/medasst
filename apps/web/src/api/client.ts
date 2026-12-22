import { randomKey } from "../lib/id";
import { ApiError } from "./errors";
import type { ApiErrorBody } from "./types";

export const DEMO = import.meta.env.VITE_API !== "http";
/** Dibangun sebagai satu halaman pratinjau di dalam bingkai: alamat dan cetak tidak tersedia di sana. */
export const PREVIEW = import.meta.env.VITE_PREVIEW === "1";

let csrf = "";
export const setCsrf = (token: string) => { csrf = token; };

/** Transport ke server sebenarnya. Dipakai bila aplikasi dibangun dengan VITE_API=http. */
export async function httpRequest(method: string, url: string, body?: unknown): Promise<unknown> {
  const write = method !== "GET";
  let res: Response;
  try {
    res = await fetch(`/api/v1${url}`, {
      method, credentials: "same-origin",
      headers: { ...(write && { "Content-Type": "application/json", "X-CSRF-Token": csrf }), ...(method === "POST" && { "Idempotency-Key": randomKey() }) },
      body: write ? JSON.stringify(body ?? {}) : undefined,
    });
  } catch {
    throw new ApiError(0, "OFFLINE", "Server tidak terhubung. Periksa jaringan, lalu coba lagi.");
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (res.ok) return data;
  const e = (data as ApiErrorBody | null)?.error;
  throw new ApiError(res.status, e?.code ?? "UNKNOWN", e?.message ?? "Terjadi kesalahan di server.", e?.fields);
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  if (DEMO) return (await (await import("./demo/server")).handle(method, url, body)) as T;
  return (await httpRequest(method, url, body)) as T;
}

export const api = {
  get: <T,>(url: string) => request<T>("GET", url),
  post: <T,>(url: string, body?: unknown) => request<T>("POST", url, body),
  put: <T,>(url: string, body?: unknown) => request<T>("PUT", url, body),
  patch: <T,>(url: string, body?: unknown) => request<T>("PATCH", url, body),
};
