/* Medasst frontend — vanilla JS. Semua data pasien hanya ada di memori halaman ini.
   Catatan keamanan: teks dari server/AI selalu dipasang lewat textContent/value, tidak lewat innerHTML. */
"use strict";

const S = {               // state sesi
  triase: null,           // hasil triase yang sudah dikonfirmasi perawat
  segments: [],           // transkrip konsultasi (asli)
  segmentsDeid: [],       // transkrip tersamar (yang ditampilkan di review)
  roles: {},
  rolesConfirmed: false,  // SOAP baru boleh dibuat setelah peran pembicara dikonfirmasi
  calls: [],              // metadata panggilan AI (model, token, biaya), tanpa isi klinis
  soap: null,             // draf SOAP (tersamar) yang sedang diedit dokter
  mapping: {},            // token -> identitas asli (untuk dipasang kembali saat disetujui)
  checks: [],
  sentToLLM: "",
  edited: new Set(),      // path field yang sudah diubah dokter
  log: [],                // riwayat perubahan
  tab: "soap",
  approved: false,
};
const UNKNOWN = "SPEAKER_UNKNOWN";
const roleName = (sp) => (S.roles[sp] && S.roles[sp] !== UNKNOWN ? S.roles[sp] : `Pembicara ${sp}`);
const RECS = {};          // rekaman audio per jenis (triase/konsultasi)

// ---------- util ----------
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}
const $ = (sel) => document.querySelector(sel);
function toast(msg, err = false) {
  const t = $("#toast"); t.textContent = msg; t.className = "toast" + (err ? " err" : "");
  clearTimeout(t._t); t._t = setTimeout(() => t.classList.add("hidden"), err ? 7000 : 3000);
}
function identity() {
  const o = {}; document.querySelectorAll("[data-id]").forEach((i) => { if (i.value.trim()) o[i.dataset.id] = i.value.trim(); });
  return o;
}
async function api(path, opts) {
  const r = await fetch(path, opts);
  const ct = r.headers.get("content-type") || "";
  const body = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((body && body.detail) || body || r.statusText);
  return body;
}
function getPath(obj, path) { return path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj); }
function setPath(obj, path, val) {
  const ks = path.split("."); const last = ks.pop();
  const parent = ks.reduce((o, k) => o[k], obj); parent[last] = val;
}
function download(name, content, type) {
  const a = h("a", { href: URL.createObjectURL(new Blob([content], { type })), download: name });
  document.body.append(a); a.click(); a.remove();
}
function mmss(ms) { if (ms == null) return ""; const sec = Math.floor(ms / 1000); return String(Math.floor(sec / 60)).padStart(2, "0") + ":" + String(sec % 60).padStart(2, "0"); }

// ---------- status ----------
api("/api/status").then((s) => {
  const el = $("#status");
  if (s.demo) {
    el.textContent = "MODE DEMO · hanya data contoh";
    el.className = "badge warn";
  } else if (!s.stt_ready || !s.llm_ready) {
    el.textContent = "API key belum diisi: " + [!s.stt_ready && s.stt_provider, !s.llm_ready && "Claude"].filter(Boolean).join(", ");
    el.className = "badge warn";
  } else {
    el.textContent = `STT: ${s.stt_provider} · LLM: ${s.llm.main} / ${s.llm.fast}`;
    el.className = "badge ok";
  }
}).catch(() => { $("#status").textContent = "server tidak terhubung"; });

// ---------- navigasi ----------
function goStep(n) {
  document.querySelectorAll(".steps button").forEach((b) => {
    b.classList.toggle("active", b.dataset.step == n);
    b.classList.toggle("done", Number(b.dataset.step) < Number(n));
  });
  if (Number(n) >= 2) $("#identitas").open = false;   // beri ruang untuk kerja dokter
  window.scrollTo({ top: 0, behavior: "smooth" });
  document.querySelectorAll("section.step").forEach((s) => s.classList.toggle("hidden", s.dataset.step != n));
}
document.querySelectorAll(".steps button").forEach((b) => b.addEventListener("click", () => goStep(b.dataset.step)));
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  S.tab = b.dataset.tab;
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
  renderForm();
}));

// ---------- perekam ----------
function setupRecorder(box) {
  const kind = box.dataset.kind;
  const rec = (RECS[kind] = { blob: null, file: null });
  const btn = h("button", { class: "rec-btn", type: "button" }, h("span", { class: "dot" }), h("span", { class: "rec-label" }, "Rekam"));
  const setLabel = (txt) => (btn.querySelector(".rec-label").textContent = txt);
  const timer = h("span", { class: "timer" }, "00:00");
  const player = h("audio", { controls: true, class: "hidden" });
  const file = h("input", { type: "file", accept: "audio/*", class: "visually-hidden" });
  const fileName = h("span", { class: "file-name" }, "MP3, WAV, M4A, WEBM");
  const fileBox = h("label", { class: "file-drop" }, file, h("span", { class: "file-title" }, "⬆ Unggah file audio"), fileName);
  const text = h("textarea", { placeholder: "…atau tempel transkrip di sini (opsional). Jika diisi, teks ini yang dipakai.\nContoh: [00:07] S1: Saya demam sudah tiga hari, Dok." });
  let mr = null, chunks = [], t0 = 0, iv = null;

  btn.addEventListener("click", async () => {
    if (mr && mr.state === "recording") { mr.stop(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      chunks = []; mr = new MediaRecorder(stream);
      mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop()); clearInterval(iv);
        rec.blob = new Blob(chunks, { type: mr.mimeType || "audio/webm" }); rec.file = null; file.value = "";
        player.src = URL.createObjectURL(rec.blob); player.classList.remove("hidden");
        setLabel("Rekam ulang"); btn.classList.remove("rec");
      };
      mr.start(1000); t0 = Date.now();
      iv = setInterval(() => (timer.textContent = mmss(Date.now() - t0)), 500);
      setLabel("Stop"); btn.classList.add("rec");
    } catch (e) { toast("Mikrofon tidak bisa diakses: " + e.message, true); }
  });
  file.addEventListener("change", () => {
    rec.file = file.files[0] || null; rec.blob = null;
    fileName.textContent = rec.file ? rec.file.name : "MP3, WAV, M4A, WEBM";
    if (rec.file) { player.src = URL.createObjectURL(rec.file); player.classList.remove("hidden"); }
  });
  rec.text = () => text.value;
  box.append(h("div", { class: "rec-panel" }, btn, timer, h("span", { class: "muted small-txt" }, "Rekam langsung dari mikrofon")),
    fileBox, player, h("details", { class: "paste" }, h("summary", {}, "Tempel transkrip teks"), text));
}
document.querySelectorAll(".recorder").forEach(setupRecorder);

function formFor(kind) {
  const rec = RECS[kind]; const fd = new FormData();
  fd.append("text", rec.text()); fd.append("identity", JSON.stringify(identity()));
  if (!rec.text().trim()) {
    if (rec.blob) fd.append("audio", rec.blob, "rekaman.webm");
    else if (rec.file) fd.append("audio", rec.file, rec.file.name);
  }
  return fd;
}
async function busy(btn, label, fn) {
  const old = btn.textContent; btn.disabled = true; btn.textContent = label;
  try { await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; btn.textContent = old; }
}

// ---------- STEP 1: triase ----------
const VITAL_KEYS = [["tekanan_darah", "Tekanan darah"], ["nadi", "Nadi"], ["suhu", "Suhu"], ["laju_napas", "Laju napas"],
  ["saturasi_o2", "SpO2"], ["berat_badan", "Berat badan"], ["tinggi_badan", "Tinggi badan"], ["gula_darah", "Gula darah"],
  ["skala_nyeri", "Skala nyeri"], ["keluhan_utama", "Keluhan utama"]];

$("#btn-triase").addEventListener("click", (e) => busy(e.target, "Memproses…", async () => {
  const res = await api("/api/triase", { method: "POST", body: formFor("triase") });
  S.calls = [...res.panggilan_ai];
  renderTriase(res);
}));

function renderTriase(res) {
  const t = res.triase; const out = $("#triase-out"); out.replaceChildren();
  const rows = [];
  const addRow = (key, label, item, listKey) => {
    const val = h("input", { value: item ? item.nilai : "", placeholder: "—" });
    const conf = h("input", { type: "checkbox", checked: item && item.perlu_konfirmasi });
    val.addEventListener("input", () => { if (!item) { item = { label, nilai: "", bukti: "", waktu: "", perlu_konfirmasi: false }; t[key] = item; } item.nilai = val.value; });
    conf.addEventListener("change", () => item && (item.perlu_konfirmasi = conf.checked));
    rows.push(h("tr", {}, h("th", {}, item ? item.label || label : label), h("td", { "data-label": "Nilai" }, val),
      h("td", { class: "muted", "data-label": "Bukti" }, item && item.bukti ? `“${item.bukti}” ${item.waktu || ""}` : "—"),
      h("td", {}, h("label", { class: "check" }, conf, "perlu konfirmasi"))));
  };
  VITAL_KEYS.forEach(([k, l]) => addRow(k, l, t[k]));
  for (const [lk, title] of [["keluhan_lain", "Keluhan lain"], ["alergi", "Alergi"], ["catatan_perawat", "Catatan"]]) {
    (t[lk] || []).forEach((it, i) => {
      const val = h("input", { value: it.nilai }); val.addEventListener("input", () => (it.nilai = val.value));
      rows.push(h("tr", {}, h("th", {}, `${title}: ${it.label}`), h("td", {}, val),
        h("td", { class: "muted" }, it.bukti ? `“${it.bukti}” ${it.waktu || ""}` : ""), h("td", {}, it.perlu_konfirmasi ? "⚠" : "")));
    });
  }
  out.append(h("table", { class: "resp" }, h("thead", {}, h("tr", {}, h("th", {}, "Isian"), h("th", {}, "Nilai (bisa diedit)"), h("th", {}, "Bukti"), h("th", {}, ""))), h("tbody", {}, rows)));
  if ((t.bagian_tidak_jelas || []).length) out.append(h("div", { class: "check-item peringatan" }, "Tidak jelas: " + t.bagian_tidak_jelas.join(" · ")));
  out.append(h("details", {}, h("summary", {}, "Teks yang dikirim ke AI (sudah disamarkan)"), h("pre", { class: "md" }, res.sent_to_llm)));
  out.append(h("p", {}, h("button", { class: "primary", onclick: () => {
    S.triase = t; toast("Data triase disimpan untuk konsultasi."); goStep(2);
  } }, "✓ Konfirmasi triase & lanjut ke konsultasi")));
}

// ---------- STEP 2: transkripsi ----------
$("#btn-transcribe").addEventListener("click", (e) => busy(e.target, "Mentranskripsi…", async () => {
  const res = await api("/api/transcribe", { method: "POST", body: formFor("konsultasi") });
  S.segments = res.segments; S.roles = {}; S.rolesConfirmed = false; S.calls.push(...res.panggilan_ai);
  renderTranscript(res);
}));

function renderTranscript(res) {
  const out = $("#transcript-out"); out.replaceChildren();
  const roleBox = h("div", { class: "grid4" });
  const state = h("div", { class: "check-item peringatan", role: "status" });
  const make = h("button", { class: "primary", onclick: (e) => busy(e.target, "Menyusun draf SOAP…", makeSoap) }, "Buat draf SOAP →");
  const lines = h("div", { class: "transcript" });
  const selects = {};
  const refresh = () => {
    lines.replaceChildren(...S.segments.map((s) => h("div", { class: "seg " + (S.roles[s.speaker] || "") },
      h("div", { class: "who" }, `${roleName(s.speaker)} · ${mmss(s.start_ms)}`), s.text)));
    state.className = "check-item " + (S.rolesConfirmed ? "ok" : "peringatan");
    state.textContent = S.rolesConfirmed ? "✓ Peran pembicara sudah dikonfirmasi." : "Peran pembicara belum dikonfirmasi. Periksa pilihan di atas, lalu tekan Konfirmasi peran.";
    make.disabled = !S.rolesConfirmed;
  };
  for (const sp of res.speakers) {
    const saran = res.usulan_peran[sp] || UNKNOWN;
    const sel = h("select", {}, ["dokter", "pasien", "pendamping", "perawat", "lainnya", UNKNOWN].map((r) => h("option", { value: r }, r === UNKNOWN ? "tidak diketahui" : r)));
    sel.value = saran; selects[sp] = sel;
    sel.addEventListener("change", () => { S.rolesConfirmed = false; S.roles = {}; refresh(); });
    roleBox.append(h("label", {}, `Pembicara ${sp}` + (saran === UNKNOWN ? "" : ` (usulan AI: ${saran})`), sel));
  }
  const confirm = h("button", { onclick: () => {
    const roles = Object.fromEntries(Object.entries(selects).map(([sp, sel]) => [sp, sel.value]));
    if (!Object.values(roles).includes("dokter")) return toast("Tandai pembicara yang menjadi dokter.", true);
    S.roles = roles; S.rolesConfirmed = true; refresh();
  } }, "Konfirmasi peran");
  refresh();
  out.append(h("h3", {}, `Transkrip (sumber: ${res.source})`), roleBox, h("p", {}, confirm), state, lines, h("p", {}, make));
}

async function makeSoap() {
  const res = await api("/api/soap", { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ segments: S.segments, roles: S.roles, peran_dikonfirmasi: S.rolesConfirmed, triase: S.triase, identity: identity() }) });
  S.calls.push(...res.panggilan_ai);
  Object.assign(S, { soap: res.soap, mapping: res.mapping, checks: res.checks, sentToLLM: res.sent_to_llm,
    segmentsDeid: res.segments_deid, edited: new Set(), log: [], approved: false, tab: "soap" });
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x.dataset.tab === "soap"));
  $("#final-out").replaceChildren(); $("#approve-msg").replaceChildren(); $("#setuju").checked = false;
  goStep(3); renderReview();
}

// ---------- STEP 3: review ----------
const SPEC = {
  isian: [["label", "Label"], ["nilai", "Isi", "area"]],
  diag: [["nama", "Diagnosis"], ["jenis", "Jenis", ["kerja", "banding"]], ["icd10_kode", "ICD-10"], ["icd10_nama", "Nama ICD-10"]],
  rx: [["nama_obat", "Obat"], ["kekuatan", "Kekuatan"], ["dosis", "Dosis"], ["frekuensi", "Frekuensi"], ["rute", "Rute"],
    ["durasi", "Durasi"], ["jumlah", "Jumlah"], ["instruksi", "Instruksi"]],
  order: [["pemeriksaan", "Pemeriksaan"], ["alasan", "Alasan"]],
};
const MANUAL = () => ({ source_type: "MANUAL", source_id: "", bukti: "", bukti_valid: null, waktu: "" });
const BLANK = {
  isian: () => ({ label: "", nilai: "", ...MANUAL(), perlu_konfirmasi: false }),
  diag: () => ({ nama: "", jenis: "kerja", diucapkan_dokter: true, icd10_kode: "", icd10_nama: "", ...MANUAL(), perlu_konfirmasi: false }),
  rx: () => ({ nama_obat: "", kekuatan: "", dosis: "", frekuensi: "", rute: "", durasi: "", jumlah: "", instruksi: "", ...MANUAL(), perlu_konfirmasi: false }),
  order: () => ({ pemeriksaan: "", alasan: "", ...MANUAL(), perlu_konfirmasi: false }),
};
const LAYOUT = {
  soap: [
    ["S · Keluhan & anamnesis", [["subjective.keluhan_utama", "Keluhan utama", "isian", "one"],
      ["subjective.riwayat_penyakit_sekarang", "Riwayat penyakit sekarang", "isian"], ["subjective.riwayat_penyakit_dahulu", "Riwayat penyakit dahulu", "isian"],
      ["subjective.riwayat_obat", "Riwayat obat", "isian"], ["subjective.alergi", "Alergi", "isian"],
      ["subjective.riwayat_keluarga_sosial", "Riwayat keluarga / sosial", "isian"]]],
    ["O · Tanda vital & pemeriksaan", [["objective.tanda_vital", "Tanda vital", "isian"], ["objective.pemeriksaan_fisik", "Pemeriksaan fisik", "isian"]]],
    ["A · Diagnosis (kode ICD-10 = saran)", [["assessment.diagnosis", "Diagnosis", "diag"]]],
    ["P · Rencana", [["plan.tindakan", "Tindakan", "isian"], ["plan.edukasi", "Edukasi", "isian"], ["plan.tindak_lanjut", "Tindak lanjut", "isian"]]],
  ],
  resep: [["Resep", [["plan.resep", "Resep", "rx"]]], ["Order lab / penunjang", [["plan.order_lab_penunjang", "Order", "order"]]]],
  rujukan: [["Surat rujukan", [["plan.rujukan", "Rujukan", "isian", "one"]]]],
};

function countFields() {
  let ai = 0, flagged = 0;
  const walk = (o) => {
    if (Array.isArray(o)) return o.forEach(walk);
    if (o && typeof o === "object") {
      if ("perlu_konfirmasi" in o) { ai++; if (o.perlu_konfirmasi) flagged++; }
      Object.values(o).forEach(walk);
    }
  };
  walk(S.soap); return { ai, flagged };
}

// Letak bukti ditentukan server (source_id), bukan dicari ulang di browser.
const evidenceIndex = (item) => (item.bukti_valid ? S.segmentsDeid.findIndex((s) => s.id === item.source_id) : -1);

function renderTranscriptPane() {
  const segs = S.segmentsDeid;
  const used = new Set();
  const collect = (o) => { if (Array.isArray(o)) return o.forEach(collect);
    if (o && typeof o === "object") { if (o.bukti) used.add(evidenceIndex(o)); Object.values(o).forEach(collect); } };
  collect(S.soap);
  $("#rv-transcript").replaceChildren(...segs.map((s, i) => h("div", { class: `seg ${S.roles[s.speaker] || ""} ${used.has(i) ? "evidence" : ""}`, id: "seg-" + i },
    h("div", { class: "who" }, `${roleName(s.speaker)} · ${mmss(s.start_ms)}`), s.text)));
}

function flashEvidence(item) {
  const i = evidenceIndex(item); const el = document.getElementById("seg-" + i);
  if (!el) return toast("Kutipan tidak ditemukan di transkrip — periksa manual.", true);
  el.scrollIntoView({ behavior: "smooth", block: "center" }); el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 1800);
}

function markEdited(path, field, from, to) {
  S.edited.add(path);
  S.log.push({ waktu: new Date().toISOString(), lokasi: `${path}.${field}`, dari: from, ke: to });
  $("#rv-status").textContent = "draf · diubah dokter";
}

function fieldCard(path, item, type, onDelete) {
  const card = h("div", { class: "field" + (S.edited.has(path) ? " edited" : "") + (item.perlu_konfirmasi ? " flagged" : "") });
  const conf = h("input", { type: "checkbox", checked: !item.perlu_konfirmasi });
  conf.addEventListener("change", () => {
    const from = item.perlu_konfirmasi; item.perlu_konfirmasi = !conf.checked;
    markEdited(path, "perlu_konfirmasi", from, item.perlu_konfirmasi); renderForm(); updateSummary();
  });
  const asal = item.source_type === "MANUAL" ? "isian manual" : item.source_type === "TRIAGE" ? "diisi AI · dari triase" : "diisi AI" + (item.waktu ? " · " + item.waktu : "");
  const src = asal + (S.edited.has(path) && item.source_type !== "MANUAL" ? " · ✎ diubah dokter" : "");
  card.append(h("div", { class: "meta" }, h("span", {}, src),
    h("span", {}, item.perlu_konfirmasi ? h("span", { class: "flag" }, "⚠ perlu konfirmasi  ") : "",
      h("label", { class: "check" }, conf, "sudah dicek"),
      onDelete ? h("button", { class: "small link", onclick: onDelete, title: "Hapus isian" }, "hapus") : "")));
  const row = h("div", { class: "row" + (type === "isian" ? " isian" : "") });
  for (const [k, label, kind] of SPEC[type]) {
    let inp;
    if (Array.isArray(kind)) { inp = h("select", {}, kind.map((o) => h("option", { value: o }, o))); inp.value = item[k] || kind[0]; }
    else if (kind === "area") inp = h("textarea", { rows: 1, value: item[k] || "" });
    else inp = h("input", { value: item[k] || "" });
    inp.addEventListener("change", () => {
      const from = item[k]; item[k] = inp.value || (type === "isian" ? "" : null);
      if (type === "diag" && k === "nama") item.diucapkan_dokter = true;   // diagnosis yang diketik dokter = keputusan dokter
      markEdited(path, k, from, item[k]); card.classList.add("edited"); card.querySelector(".meta span").textContent = item.source_type === "MANUAL" ? asal : `${asal} · ✎ diubah dokter`;
      updateSummary(); scheduleCheck();
    });
    row.append(h("label", {}, label, inp));
  }
  card.append(row);
  if (item.bukti) card.append(h("div", { class: "bukti", title: "Klik untuk melihat di transkrip", onclick: () => flashEvidence(item) }, `bukti: “${item.bukti}” ${item.waktu ? "· " + item.waktu : ""}`));
  if (item.bukti_valid === false) card.append(h("div", { class: "check-item bahaya" }, "⛔ Bukti tidak ditemukan. Hapus isian ini, atau ",
    h("button", { class: "small", onclick: () => {
      const from = item.source_type; Object.assign(item, MANUAL(), { perlu_konfirmasi: false });
      markEdited(path, "source_type", from, "MANUAL"); renderForm(); updateSummary(); scheduleCheck();
    } }, "tandai sebagai isian manual")));
  return card;
}

function renderForm() {
  const box = $("#rv-form"); box.replaceChildren();
  if (!S.soap) return box.append(h("p", { class: "muted" }, "Belum ada draf. Buat draf dari langkah 2."));
  if (S.tab === "cek") return renderChecks(box);
  if (S.tab === "kirim") return box.append(h("p", { class: "hint" }, "Persis teks yang dikirim ke Claude (identitas sudah diganti label):"), h("pre", { class: "md" }, S.sentToLLM));
  if (S.tab === "soap" && S.soap.ringkasan_singkat) box.append(h("div", { class: "check-item info" }, "Ringkasan: " + S.soap.ringkasan_singkat));
  for (const [title, groups] of LAYOUT[S.tab]) {
    box.append(h("h4", {}, title));
    for (const [path, label, type, one] of groups) {
      const val = getPath(S.soap, path);
      if (one) {
        if (val) box.append(h("div", { class: "muted" }, label), fieldCard(path, val, type, () => { markEdited(path, "*", "isi", "dihapus"); setPath(S.soap, path, null); renderForm(); updateSummary(); }));
        else box.append(h("div", { class: "empty" }, `${label}: dikosongkan, tidak dibahas dalam percakapan. `,
          h("button", { class: "small", onclick: () => { setPath(S.soap, path, { ...BLANK[type](), label }); markEdited(path, "*", null, "ditambah"); renderForm(); } }, "+ Isi")));
        continue;
      }
      const list = val || []; if (!val) setPath(S.soap, path, list);
      if (groups.length > 1 || type === "isian") box.append(h("div", { class: "muted" }, label));
      if (!list.length) box.append(h("div", { class: "empty" }, "Tidak dibahas."));
      list.forEach((item, i) => box.append(fieldCard(`${path}.${i}`, item, type, () => {
        markEdited(`${path}.${i}`, "*", JSON.stringify(item), "dihapus"); list.splice(i, 1); renderForm(); updateSummary(); scheduleCheck();
      })));
      box.append(h("button", { class: "small add", onclick: () => { list.push(BLANK[type]()); markEdited(`${path}.${list.length - 1}`, "*", null, "ditambah"); renderForm(); } }, "+ tambah"));
    }
  }
}

function renderChecks(box) {
  box.append(h("p", { class: "hint" }, "Tahap 5 — cek otomatis oleh sistem (aturan program, bukan AI). Diperbarui setiap kali isian diubah."));
  if (!S.checks.length) box.append(h("div", { class: "check-item ok" }, "✓ Tidak ada temuan: bukti ditemukan, format dosis wajar, kode ICD-10 dikenali, tidak ada konflik alergi."));
  S.checks.forEach((c) => box.append(h("div", { class: "check-item " + c.tingkat }, `${c.tingkat === "bahaya" ? "⛔" : c.tingkat === "peringatan" ? "⚠" : "ℹ"} ${c.pesan}`)));
  const unclear = S.soap.bagian_tidak_jelas || [];
  if (unclear.length) { box.append(h("h4", {}, "Bagian yang ditandai AI tidak jelas")); unclear.forEach((u) => box.append(h("div", { class: "check-item peringatan" }, u))); }
}

let checkTimer = null;
function scheduleCheck() {
  clearTimeout(checkTimer);
  checkTimer = setTimeout(async () => {
    try { S.checks = (await api("/api/check", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ soap: S.soap, triase: S.triase, segments: S.segmentsDeid }) })).checks; updateSummary(); if (S.tab === "cek") renderForm(); } catch (e) { /* abaikan */ }
  }, 600);
}

function updateSummary() {
  if (!S.soap) return;
  const { ai, flagged } = countFields();
  const danger = S.checks.filter((c) => c.tingkat === "bahaya").length;
  $("#cek-count").textContent = S.checks.length ? `(${S.checks.length})` : "";
  $("#rv-summary").textContent = `${ai} kolom diisi AI · ${S.edited.size} diubah dokter · ${flagged} masih perlu konfirmasi · ` +
    `${danger} temuan bahaya · Identitas pasien disamarkan selama pemrosesan.`;
  const blocked = S.checks.some((c) => c.memblokir);
  const ready = !S.approved && flagged === 0 && !blocked && $("#dokter").value.trim() && $("#setuju").checked;
  $("#btn-approve").disabled = !ready;
  $("#btn-approve").title = blocked ? "Isian tanpa bukti harus diselesaikan dulu" : flagged ? "Semua isian bertanda ⚠ harus dicek dulu" : "";
}
$("#dokter").addEventListener("input", updateSummary);
$("#setuju").addEventListener("change", updateSummary);

function renderReview() {
  const id = identity();
  $("#rv-pasien").textContent = `Pasien: ${id.no_rm ? "P-" + id.no_rm.replace(/\D/g, "").slice(-4) : "[PASIEN]"} (disamarkan)` +
    (id.jenis_kelamin ? ` · ${id.jenis_kelamin}` : "") + (id.umur ? `, ${id.umur}` : "");
  const st = $("#rv-status"); st.textContent = "draf · menunggu dokter"; st.className = "badge warn";
  renderTranscriptPane(); renderForm(); updateSummary();
}

$("#btn-draft").addEventListener("click", () => {
  if (!S.soap) return toast("Belum ada draf.", true);
  download("draf_soap_tersamar.json", JSON.stringify({ status: "draf", soap: S.soap, riwayat_perubahan: S.log }, null, 2), "application/json");
});

$("#btn-approve").addEventListener("click", (e) => {
  const danger = S.checks.filter((c) => c.tingkat === "bahaya");
  if (danger.length && !confirmDanger(danger)) return;
  busy(e.target, "Menyimpan…", async () => {
    const res = await api("/api/approve", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ soap: S.soap, mapping: S.mapping, identity: identity(), triase: S.triase, segments: S.segments,
        dokter: $("#dokter").value, disetujui: $("#setuju").checked, riwayat_perubahan: S.log, panggilan_ai: S.calls }) });
    S.approved = true; updateSummary();
    const st = $("#rv-status"); st.textContent = "disetujui · tersimpan"; st.className = "badge ok";
    $("#approve-msg").replaceChildren(h("div", { class: "check-item ok" }, `✓ Disetujui dan disimpan ke rekam_medis/${res.file}`));
    $("#final-out").replaceChildren(h("div", { class: "card" }, h("h3", {}, "Catatan final (identitas dipasang kembali)"),
      h("p", {}, h("button", { onclick: () => download("catatan_soap.md", res.markdown, "text/markdown") }, "Unduh Markdown"), " ",
        h("button", { onclick: () => download("catatan_soap.json", JSON.stringify(res.soap, null, 2), "application/json") }, "Unduh JSON"), " ",
        h("button", { onclick: () => window.print() }, "Cetak / PDF")),
      h("pre", { class: "md" }, res.markdown)));
  });
});

// Konfirmasi temuan "bahaya" tanpa dialog browser: tombol harus ditekan dua kali.
let dangerAck = false;
function confirmDanger(list) {
  if (dangerAck) { dangerAck = false; return true; }
  dangerAck = true;
  $("#approve-msg").replaceChildren(h("div", { class: "check-item bahaya" },
    `⛔ Ada ${list.length} temuan bahaya (${list.map((c) => c.pesan).join(" ")}). Periksa tab Cek otomatis. Tekan Setujui sekali lagi bila tetap ingin menyetujui.`));
  return false;
}

// Panel transkrip bisa dilipat di layar kecil.
$("#toggle-transcript").addEventListener("click", (e) => {
  const open = document.querySelector(".col-left").classList.toggle("open");
  e.target.textContent = open ? "Sembunyikan" : "Tampilkan";
});
// Di HP, identitas dilipat otomatis agar layar tidak penuh.
if (window.matchMedia("(max-width: 640px)").matches) $("#identitas").open = false;
