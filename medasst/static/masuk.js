"use strict";
const $ = (id) => document.getElementById(id);
const layar = ["f-masuk", "f-lupa", "f-baru", "akun"];
let csrf = "";
let tokenTautan = "";

function buka(id) {
  layar.forEach((x) => { $(x).hidden = x !== id; });
  $(id).querySelector("input")?.focus();
}

function pesan(teks, galat = false) {
  $("pesan").hidden = !teks;
  $("pesan").textContent = teks;
  $("pesan").classList.toggle("galat", galat);
}

async function api(method, path, body) {
  let r;
  try {
    r = await fetch(`/api/v1/auth/${path}`, {
      method, headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: body && JSON.stringify(body),
    });
  } catch { throw new Error("Server tidak bisa dihubungi. Pastikan aplikasinya menyala."); }
  const data = r.status === 204 ? null : await r.json().catch(() => null);
  if (!r.ok) {
    const e = new Error(data?.error?.message || "Terjadi gangguan. Coba lagi.");
    e.status = r.status;
    throw e;
  }
  return data;
}

function perangkat(ua) {
  const browser = [["Edg/", "Edge"], ["Firefox/", "Firefox"], ["Chrome/", "Chrome"], ["Safari/", "Safari"]].find(([k]) => ua.includes(k));
  const os = ["Windows", "Android", "iPhone", "iPad", "Mac OS", "Linux"].find((k) => ua.includes(k));
  return [browser?.[1] || "Browser lain", os].filter(Boolean).join(" di ");
}

async function muatSesi() {
  const isi = (await api("GET", "sessions")).items.map((s) => {
    const li = document.createElement("li");
    const teks = document.createElement("span");
    teks.textContent = `${perangkat(s.user_agent)}, terakhir aktif ${new Date(s.last_seen_at).toLocaleString("id-ID")}`;
    li.append(teks);
    if (s.current) {
      li.append("Perangkat ini");
    } else {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = "Keluarkan";
      b.onclick = () => jalankan(b, async () => { await api("DELETE", `sessions/${s.id}`); await muatSesi(); });
      li.append(b);
    }
    return li;
  });
  $("sesi").replaceChildren(...isi);
}

async function tampilkanAkun(me) {
  csrf = me.csrf_token;
  $("nama").textContent = me.user.full_name;
  $("organisasi").textContent = `${me.user.email} · ${me.organization.name}`;
  buka("akun");
  await muatSesi();
}

async function jalankan(tombol, kerja) {
  tombol.disabled = true;
  pesan("");
  try { await kerja(); } catch (e) {
    if (e.status === 401 && !$("akun").hidden) buka("f-masuk");
    pesan(e.message, true);
  } finally { tombol.disabled = false; }
}

function saatKirim(id, kerja) {
  $(id).addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = ev.target;
    jalankan(f.querySelector("button"), async () => {
      const d = Object.fromEntries(new FormData(f));
      if ("ulang" in d && d.ulang !== d.password) throw new Error("Kedua password tidak sama.");
      await kerja(d);
      f.reset();
    });
  });
}

saatKirim("f-masuk", async (d) => tampilkanAkun(await api("POST", "login", d)));
saatKirim("f-lupa", async (d) => { const r = await api("POST", "password/forgot", d); buka("f-masuk"); pesan(r.message); });
saatKirim("f-baru", async (d) => {
  await api("POST", "password/reset", { token: tokenTautan, password: d.password });
  tokenTautan = "";
  buka("f-masuk");
  pesan("Password tersimpan. Silakan masuk.");
});
saatKirim("f-ganti", async (d) => {
  await api("POST", "password/change", { current_password: d.lama, new_password: d.password });
  await muatSesi();
  pesan("Password sudah diganti.");
});
$("keluar").onclick = (ev) => jalankan(ev.target, async () => { await api("POST", "logout"); csrf = ""; buka("f-masuk"); });
document.querySelectorAll("[data-buka]").forEach((b) => { b.onclick = () => { pesan(""); buka(b.dataset.buka); }; });

function mulai() {
  tokenTautan = new URLSearchParams(location.hash.slice(1)).get("token") || "";
  if (tokenTautan) {
    history.replaceState(null, "", location.pathname);   // jangan tinggalkan token di riwayat browser
    buka("f-baru");
    return;
  }
  api("GET", "me").then(tampilkanAkun, (e) => { buka("f-masuk"); if (e.status !== 401) pesan(e.message, true); });
}
addEventListener("hashchange", () => { if (location.hash.includes("token=")) mulai(); });
mulai();
