import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useNavigate } from "react-router";
import { DEMO, api, setCsrf } from "../api/client";
import type { Me } from "../api/types";
import { Button, Field, Notice } from "../components/ui";
import { setMe } from "./session";

const ACCOUNTS = [
  ["pendaftaran@contoh.id", "Pendaftaran", "Daftarkan pasien dan buat antrean"],
  ["perawat@contoh.id", "Perawat", "Triase di Poli Umum dan Poli Anak"],
  ["dokter@contoh.id", "Dokter Poli Umum", "Konsultasi dengan bantuan AI"],
  ["dokter.anak@contoh.id", "Dokter Poli Anak", "Poli tanpa fitur AI, isian manual saja"],
  ["admin@contoh.id", "Admin RS", "Pengguna, paket, dan dashboard RS"],
  ["developer@contoh.id", "Developer", "Buka fitur per poli, pantau semua RS"],
];

/** Bingkai layar yang dibuka sebelum aplikasi: masuk, MFA, dan ganti password. */
export const AuthFrame = ({ children }: { children: ReactNode }) => (
  <main className="grid min-h-dvh lg:grid-cols-[2fr_3fr]">
    <section className="flex flex-col justify-between gap-8 bg-brand-deep p-6 text-white sm:p-10">
      <div className="flex items-center gap-3 text-xl font-bold"><Logo />Medasst</div>
      <p className="max-w-sm text-3xl font-bold leading-tight tracking-tight">Dokter bicara dengan pasien, catatannya disiapkan.</p>
      <p className="max-w-sm text-white/80">AI menyusun draf. Dokter yang memeriksa dan menyetujui.</p>
    </section>
    <section className="flex items-center p-5 sm:p-10"><div className="mx-auto w-full max-w-xl">{children}</div></section>
  </main>
);

export function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient(), go = useNavigate();

  async function enter(mail: string, pass: string) {
    setBusy(true); setError("");
    try {
      const me = await api.post<Me>("/auth/login", { email: mail, password: pass });
      setCsrf(me.csrf_token); setMe(qc, me); go("/", { replace: true });
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <AuthFrame>
      <h1>Masuk</h1>
      <form className="mt-5 space-y-4" onSubmit={(e: FormEvent) => { e.preventDefault(); void enter(email, password); }}>
        <Field label="Email"><input className="field" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        <Field label="Password"><input className="field" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        {error && <Notice tone="bad">{error}</Notice>}
        <Button type="submit" variant="primary" className="w-full" disabled={busy}>Masuk</Button>
        {!DEMO && <p className="text-center"><Link className="inline-flex min-h-11 items-center font-semibold text-brand underline underline-offset-4" to="/lupa-password">Lupa password</Link></p>}
      </form>
      {DEMO && (
        <div className="mt-8 border-t border-line pt-5">
          <h2>Coba sebagai</h2>
          <p className="text-sm text-soft">Mode demo. Semua pasien di sini fiktif, jangan isi data pasien asli.</p>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {ACCOUNTS.map(([mail, name, note]) => (
              <button key={mail} type="button" disabled={busy} onClick={() => enter(mail, "demo1234")}
                className="rounded-lg border border-line bg-white px-4 py-3 text-left hover:border-brand hover:bg-brand-tint">
                <span className="block font-semibold">{name}</span><span className="text-sm text-soft">{note}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </AuthFrame>
  );
}

export const Logo = () => (
  <svg viewBox="0 0 32 32" className="size-9" aria-hidden="true"><rect width="32" height="32" rx="9" fill="#fff" opacity=".18" /><path d="M13 7h6v6h6v6h-6v6h-6v-6H7v-6h6z" fill="#fff" /></svg>
);
