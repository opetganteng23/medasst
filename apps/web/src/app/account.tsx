import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, setCsrf } from "../api/client";
import type { AuthSession, Me, MfaSetup, Page } from "../api/types";
import { Badge, Button, Field, Load, Notice, PageHead, useToast } from "../components/ui";
import { ROLE, dateTime } from "../lib/labels";
import { AuthFrame } from "./Login";
import { clearLinkToken, linkToken } from "./link";
import { setMe, useAction, useSession } from "./session";

const Back = () => <p className="mt-4 text-center"><Link className="inline-flex min-h-11 items-center font-semibold text-brand underline underline-offset-4" to="/masuk">Kembali ke halaman masuk</Link></p>;

/** Formulir yang menampilkan galatnya di tempat, bukan di pesan melayang. */
function useSubmit(run: () => Promise<void>) {
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const submit = async (e?: FormEvent) => {
    e?.preventDefault(); setBusy(true); setError("");
    try { await run(); } catch (x) { setError((x as Error).message); } finally { setBusy(false); }
  };
  return { busy, submit, problem: error ? <Notice tone="bad">{error}</Notice> : null };
}

// ---------- verifikasi dua langkah ----------
export function Mfa({ enroll }: { enroll: boolean }) {
  const qc = useQueryClient();
  const [setup, setSetup] = useState<MfaSetup | null>(null);
  const [code, setCode] = useState("");
  const [done, setDone] = useState<{ me: Me; codes: string[] } | null>(null);
  const begin = useSubmit(async () => setSetup(await api.post<MfaSetup>("/auth/mfa/enroll")));
  const verify = useSubmit(async () => {
    const { recovery_codes: codes, ...me } = await api.post<Me & { recovery_codes?: string[] }>("/auth/mfa/verify", { code });
    setCsrf(me.csrf_token);
    if (codes) setDone({ me, codes }); else qc.setQueryData(["me"], me);
  });
  // Pendaftaran dimulai sekali saja: memintanya lagi membuat kode QR yang sudah dipindai tidak berlaku.
  const asked = useRef(false);
  const { submit } = begin;
  useEffect(() => { if (enroll && !asked.current) { asked.current = true; void submit(); } }, [enroll, submit]);
  const logout = async () => { await api.post("/auth/logout").catch(() => null); setMe(qc, null); };

  if (done) return <AuthFrame><RecoveryCodes codes={done.codes} onDone={() => qc.setQueryData(["me"], done.me)} /></AuthFrame>;
  return (
    <AuthFrame>
      <h1>{enroll ? "Pasang verifikasi dua langkah" : "Verifikasi dua langkah"}</h1>
      {enroll ? <p className="mt-2 text-soft">Akun admin dan auditor wajib memakainya. Pasang aplikasi autentikator di ponsel, misalnya Google Authenticator, lalu pindai kode ini.</p>
        : <p className="mt-2 text-soft">Buka aplikasi autentikator di ponsel, lalu ketik 6 angka untuk Medasst.</p>}
      {begin.problem && <div className="mt-4">{begin.problem}</div>}
      {setup && <div className="mt-5 flex flex-wrap items-center gap-5">
        <img src={`data:image/svg+xml,${encodeURIComponent(setup.qr_svg)}`} alt="Kode QR untuk aplikasi autentikator" className="size-48 rounded-lg border border-line bg-white p-2" />
        <div className="min-w-0 flex-1 basis-52 text-sm"><span className="text-soft">Tidak bisa memindai? Ketik kunci ini di aplikasi:</span><code className="mt-1 block break-all text-base">{setup.secret}</code></div></div>}
      <form className="mt-5 space-y-4" onSubmit={verify.submit}>
        <Field label="Kode dari aplikasi" hint={enroll ? undefined : "Ponsel tidak ada? Ketik salah satu kode cadangan."}>
          <input className="field text-xl tracking-widest" required minLength={6} maxLength={20} inputMode={enroll ? "numeric" : "text"} autoComplete="one-time-code" autoFocus value={code} onChange={(e) => setCode(e.target.value)} /></Field>
        {verify.problem}
        <Button type="submit" variant="primary" className="w-full" disabled={verify.busy || (enroll && !setup)}>{enroll ? "Aktifkan" : "Lanjutkan"}</Button>
      </form>
      <p className="mt-4 text-center"><Button variant="quiet" onClick={logout}>Keluar</Button></p>
    </AuthFrame>
  );
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const [saved, setSaved] = useState(false);
  return (<>
    <h1>Simpan kode cadangan</h1>
    <p className="mt-2 text-soft">Pakai kode ini bila ponsel hilang. Tiap kode berlaku sekali, dan daftar ini tidak ditampilkan lagi. Simpan di tempat yang hanya bisa Anda buka.</p>
    <ul className="my-5 grid grid-cols-2 gap-2 rounded-lg border border-line bg-white p-4 font-mono text-lg">{codes.map((c) => <li key={c}>{c}</li>)}</ul>
    <label className="flex min-h-11 items-center gap-3"><input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} />Saya sudah menyimpan kode ini</label>
    <Button variant="primary" className="mt-3 w-full" disabled={!saved} onClick={onDone}>Masuk ke Medasst</Button>
  </>);
}

// ---------- password ----------
export function Forgot() {
  const [email, setEmail] = useState(""), [sent, setSent] = useState("");
  const f = useSubmit(async () => setSent((await api.post<{ message: string }>("/auth/password/forgot", { email })).message));
  return (
    <AuthFrame>
      <h1>Lupa password</h1>
      {sent ? <div className="mt-5"><Notice tone="ok">{sent}</Notice></div> : <form className="mt-5 space-y-4" onSubmit={f.submit}>
        <Field label="Email" hint="Tautan untuk membuat password baru dikirim ke alamat ini."><input className="field" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        {f.problem}
        <Button type="submit" variant="primary" className="w-full" disabled={f.busy}>Kirim tautan</Button>
      </form>}
      <Back />
    </AuthFrame>
  );
}

const MIN = 12;
const NewPasswordFields = ({ value, onChange }: { value: [string, string]; onChange: (v: [string, string]) => void }) => (<>
  <Field label="Password baru" hint={`Minimal ${MIN} karakter. Boleh berupa beberapa kata.`}><input className="field" type="password" autoComplete="new-password" required minLength={MIN} maxLength={128} value={value[0]} onChange={(e) => onChange([e.target.value, value[1]])} /></Field>
  <Field label="Ulangi password baru" error={value[1] && value[0] !== value[1] ? "Kedua password belum sama." : undefined}><input className="field" type="password" autoComplete="new-password" required value={value[1]} onChange={(e) => onChange([value[0], e.target.value])} /></Field>
</>);

/** Dibuka dari tautan undangan atau reset. */
export function NewPassword() {
  const go = useNavigate(), toast = useToast();
  const [pass, setPass] = useState<[string, string]>(["", ""]);
  const f = useSubmit(async () => {
    await api.post("/auth/password/reset", { token: linkToken(), password: pass[0] });
    clearLinkToken(); toast("Password tersimpan. Silakan masuk."); go("/masuk", { replace: true });
  });
  let body: ReactNode = <div className="mt-5"><Notice tone="bad">Tautan ini tidak lengkap. Buka lagi tautan dari email atau admin Anda.</Notice></div>;
  if (linkToken()) body = <form className="mt-5 space-y-4" onSubmit={f.submit}>
    <NewPasswordFields value={pass} onChange={setPass} />{f.problem}
    <Button type="submit" variant="primary" className="w-full" disabled={f.busy || pass[0] !== pass[1]}>Simpan password</Button></form>;
  return <AuthFrame><h1>Buat password baru</h1>{body}<Back /></AuthFrame>;
}

// ---------- profil dan sesi (S-03) ----------
export function Profile() {
  const { me } = useSession(), toast = useToast();
  const q = useQuery({ queryKey: ["sessions"], queryFn: () => api.get<Page<AuthSession>>("/auth/sessions") });
  const revoke = useAction((id: string) => api.del(`/auth/sessions/${id}`), () => toast("Perangkat itu sudah dikeluarkan."));
  const [old, setOld] = useState(""), [pass, setPass] = useState<[string, string]>(["", ""]);
  const change = useAction(() => api.post("/auth/password/change", { current_password: old, new_password: pass[0] }), () => { setOld(""); setPass(["", ""]); toast("Password diganti. Perangkat lain sudah dikeluarkan."); });
  return (<>
    <PageHead title="Akun saya" sub={me.user.email} />
    <div className="max-w-3xl space-y-5">
      <section className="card"><h2>{me.user.full_name}</h2><ul className="mt-1 text-soft">
        {me.platform_admin && <li>{ROLE.platform_admin}</li>}
        {me.memberships.map((m, i) => <li key={i}>{[ROLE[m.role], m.unit?.name, m.facility?.name ?? me.organization?.name].filter(Boolean).join(", ")}</li>)}</ul></section>
      <section className="card"><h2>Perangkat yang sedang masuk</h2>
        <Load q={q}>{(d) => <ul className="mt-2 divide-y divide-line">{d.items.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-3 py-3"><div className="min-w-0 flex-1 basis-56"><div className="font-medium">{device(s.user_agent)}</div><div className="text-sm text-soft">Terakhir dipakai {dateTime(s.last_seen_at)}{s.ip && `, dari ${s.ip}`}</div></div>
            {s.current ? <Badge tone="ok">Perangkat ini</Badge> : <Button variant="quiet" disabled={revoke.isPending} onClick={() => revoke.mutate(s.id)}>Keluarkan</Button>}</li>))}</ul>}</Load></section>
      <form className="card space-y-4" onSubmit={(e) => { e.preventDefault(); change.mutate(undefined); }}><h2>Ganti password</h2>
        <Field label="Password sekarang"><input className="field" type="password" autoComplete="current-password" required value={old} onChange={(e) => setOld(e.target.value)} /></Field>
        <NewPasswordFields value={pass} onChange={setPass} />
        <div className="flex justify-end"><Button type="submit" variant="primary" disabled={change.isPending || pass[0] !== pass[1]}>Ganti password</Button></div></form>
    </div>
  </>);
}
const device = (ua: string) => {
  const browser = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "Browser lain";
  const os = /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iPhone atau iPad" : /Windows/.test(ua) ? "Windows" : /Mac OS/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "perangkat lain";
  return `${browser} di ${os}`;
};
