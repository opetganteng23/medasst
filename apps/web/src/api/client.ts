import { randomKey } from "../lib/id";
import { ApiError } from "./errors";
import type { ApiErrorBody, Page } from "./types";

/** klinik.html memakai server sebenarnya, index.html memakai server tiruan di browser. Pilihannya tetap per halaman:
    server yang mati tidak pernah diam-diam diganti data demo. */
const live = import.meta.env.VITE_API === "http" || (typeof document !== "undefined" && document.documentElement.dataset.api === "http");
export const DEMO = !live;
/** Bagian yang belum punya endpoint di server. Hapus satu per satu setelah tersambung. */
export const READY = { ai: DEMO, usage: DEMO, security: DEMO };
/** Dibangun sebagai satu halaman pratinjau di dalam bingkai: alamat dan cetak tidak tersedia di sana. */
export const PREVIEW = import.meta.env.VITE_PREVIEW === "1";

let csrf = "";
export const setCsrf = (token: string) => { csrf = token; };

/** Transport ke server sebenarnya. */
export async function httpRequest(method: string, url: string, body?: unknown | Blob): Promise<unknown> {
  const write = method !== "GET", bytes = body instanceof Blob;
  let res: Response;
  try {
    res = await fetch(`/api/v1${url}`, {
      method, credentials: "same-origin",
      headers: { ...(write && { "Content-Type": bytes ? "application/octet-stream" : "application/json", "X-CSRF-Token": csrf }), ...(method === "POST" && { "Idempotency-Key": randomKey() }) },
      body: bytes ? body : write ? JSON.stringify(body ?? {}) : undefined,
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
  putBytes: (url: string, bytes: Blob) => request<unknown>("PUT", url, bytes),
  del: <T,>(url: string) => request<T>("DELETE", url),
  /** Semua halaman daftar. Dibatasi supaya daftar yang sangat panjang tidak membebani browser. */
  all: async <T,>(url: string): Promise<Page<T>> => {
    const items: T[] = [];
    let cursor: string | null = null;
    for (let i = 0; i < 20; i++) {
      const p: Page<T> = await request("GET", cursor ? `${url}${url.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(cursor)}` : url);
      items.push(...p.items);
      if (!(cursor = p.next_cursor)) break;
    }
    return { items, next_cursor: cursor };
  },
};
