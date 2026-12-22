import { api } from "../api/client";
import { ApiError } from "../api/errors";
import type { Job, Recording } from "../api/types";

/** Rekaman yang potongannya disimpan di perangkat ini sampai server memastikan semuanya utuh, lalu dihapus. */
export interface Take { id: string; encounter_id: string; purpose: Recording["purpose"]; user_id: string; started_at: number; seconds: number }

const open = () => new Promise<IDBDatabase>((ok, bad) => {
  const r = indexedDB.open("medasst-audio", 1);
  r.onupgradeneeded = () => { r.result.createObjectStore("takes", { keyPath: "id" }); r.result.createObjectStore("chunks"); };
  r.onsuccess = () => ok(r.result);
  r.onerror = () => bad(r.error);
});
async function store<T>(name: "takes" | "chunks", mode: IDBTransactionMode, run: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  try {
    return await new Promise<T>((ok, bad) => {
      const tx = db.transaction(name, mode), req = run(tx.objectStore(name));
      tx.oncomplete = () => ok(req.result);
      tx.onerror = tx.onabort = () => bad(tx.error);
    });
  } finally { db.close(); }
}
const range = (id: string) => IDBKeyRange.bound([id, 0], [id, Infinity]);

export const saveTake = (t: Take) => store("takes", "readwrite", (s) => s.put(t));
export async function dropTake(id: string) {
  await store("chunks", "readwrite", (s) => s.delete(range(id)));
  await store("takes", "readwrite", (s) => s.delete(id));
}
/** Rekaman milik pengguna ini yang belum selesai terkirim, misalnya karena halaman tertutup. */
export async function pendingTakes(userId: string, encounterId: string, purpose: Take["purpose"]): Promise<Take[]> {
  const all = await store<Take[]>("takes", "readonly", (s) => s.getAll()).catch(() => []);
  return all.filter((t) => t.user_id === userId && t.encounter_id === encounterId && t.purpose === purpose && t.seconds > 0);
}

export async function sha256(blob: Blob): Promise<string> {
  const h = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return Array.from(new Uint8Array(h), (b) => b.toString(16).padStart(2, "0")).join("");
}

const temporary = (e: unknown) => e instanceof ApiError && (e.status === 0 || e.status === 429 || e.status >= 500);
const RETRY_MS = 3000;

/** Mengirim potongan berurutan di latar belakang. Jaringan putus tidak menghentikan rekaman: potongan dikirim ulang sampai masuk. */
export class Upload {
  private chunks: Blob[] = [];
  private sent = new Set<number>();
  private busy: Promise<void> | null = null;
  private stopped = false;
  private stored: Promise<unknown> = Promise.resolve();
  constructor(readonly take: Take, private onState: (s: { offline: boolean; left: number }) => void) {}

  static async restore(take: Take, onState: Upload["onState"]): Promise<Upload> {
    const u = new Upload(take, onState);
    u.chunks = await store<Blob[]>("chunks", "readonly", (s) => s.getAll(range(take.id)));
    const r = await api.get<Recording>(`/recordings/${take.id}`);
    u.sent = new Set(r.received ?? []);
    return u;
  }

  add(blob: Blob, seconds: number) {
    if (!blob.size) return;
    const n = this.chunks.push(blob) - 1;
    this.take.seconds = seconds;
    // Penyimpanan perangkat bisa penuh atau dimatikan. Rekaman tetap jalan karena potongannya juga ada di memori.
    this.stored = this.stored.then(() => store("chunks", "readwrite", (s) => s.put(blob, [this.take.id, n]))).then(() => saveTake({ ...this.take })).catch(() => null);
    void this.flush().catch(() => null);
  }

  /** Selesai saat semua potongan masuk. Galat yang tidak bisa diatasi dengan mengulang akan dilempar. */
  flush(): Promise<void> {
    return (this.busy ??= this.run().finally(() => { this.busy = null; }));
  }
  private async run() {
    for (;;) {
      const n = this.chunks.findIndex((_, i) => !this.sent.has(i));
      const left = this.chunks.length - this.sent.size;
      if (n < 0) return this.onState({ offline: false, left: 0 });
      if (this.stopped) throw new ApiError(0, "STOPPED", "Unggahan dihentikan.");
      try {
        await api.putBytes(`/recordings/${this.take.id}/chunks/${n}`, this.chunks[n]);
        this.sent.add(n);
        this.onState({ offline: false, left: left - 1 });
      } catch (e) {
        // Server sudah menerima seluruh rekaman, tetapi jawabannya dulu tidak sampai ke sini.
        if (e instanceof ApiError && e.code === "UPLOAD_CLOSED") { this.chunks.forEach((_, i) => this.sent.add(i)); continue; }
        if (!temporary(e)) throw e;
        this.onState({ offline: true, left });
        await new Promise((ok) => setTimeout(ok, RETRY_MS));
      }
    }
  }

  async complete(): Promise<Job> {
    const sha = await sha256(new Blob(this.chunks));
    for (let attempt = 0; ; attempt++) {
      await this.flush();
      try {
        const job = await api.post<Job>(`/recordings/${this.take.id}/complete`, { chunks: this.chunks.length, sha256: sha });
        await this.stored;
        await dropTake(this.take.id).catch(() => null);
        return job;
      } catch (e) {
        const missing = e instanceof ApiError && e.code === "CHUNKS_MISSING", broken = e instanceof ApiError && e.code === "CHECKSUM_MISMATCH";
        if (attempt >= 2 || !(missing || broken || temporary(e))) throw e;
        if (broken) this.sent.clear();
        if (missing) this.sent = new Set((await api.get<Recording>(`/recordings/${this.take.id}`)).received ?? []);
        if (temporary(e)) await new Promise((ok) => setTimeout(ok, RETRY_MS));
      }
    }
  }
  stop() { this.stopped = true; }
}

const TYPES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
export const recordingType = () => TYPES.find((t) => MediaRecorder.isTypeSupported(t)) ?? "";

export async function openMicrophone(): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) throw new ApiError(0, "INSECURE", "Browser hanya mengizinkan mikrofon di alamat https atau di komputer server ini.");
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: false, noiseSuppression: true, autoGainControl: true } });
  } catch (e) {
    const denied = (e as Error).name === "NotAllowedError", none = (e as Error).name === "NotFoundError";
    throw new ApiError(0, "MICROPHONE", denied ? "Mikrofon belum diizinkan. Klik ikon gembok di samping alamat, izinkan mikrofon, lalu coba lagi."
      : none ? "Mikrofon tidak ditemukan. Pasang mikrofon, lalu coba lagi." : "Mikrofon tidak bisa dipakai. Tutup aplikasi lain yang memakai mikrofon, lalu coba lagi.");
  }
}

/** Kekuatan suara 0 sampai 1, untuk memastikan mikrofon benar menangkap suara. */
export function listenLevel(stream: MediaStream, onLevel: (v: number) => void): () => void {
  const ctx = new AudioContext(), a = ctx.createAnalyser(), data = new Uint8Array(a.fftSize);
  ctx.createMediaStreamSource(stream).connect(a);
  const t = setInterval(() => {
    a.getByteTimeDomainData(data);
    onLevel(Math.min(1, Math.max(...data.map((v) => Math.abs(v - 128))) / 64));
  }, 150);
  return () => { clearInterval(t); void ctx.close(); };
}
