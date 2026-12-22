"""Angka pemakaian (MTS 10.5 dan 10.6). Dashboard, Excel, dan PPT semuanya memakai `build()`, jadi angkanya sama.

Sumbernya hanya catatan pemakaian, paket, dan metadata panggilan AI; tidak ada isi klinis. Jumlah kunjungan 1 sampai
4 disamarkan menjadi "<5" di sini, sekali untuk semua tampilan.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import Date, Integer, cast, func, select
from sqlalchemy.orm import Session

from . import features
from .config import settings
from .db.models import AiCall, AiJob, Entitlement, Facility, Unit, UsageEvent

KECIL = "<5"         # 1 sampai 4
DITUTUP = "*"        # 5 atau lebih, tidak ditampilkan supaya sel "<5" di dekatnya tidak bisa dihitung
MAX_HARI = 366
HARI = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
BULAN = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
AI = ("scribe.soap", "scribe.triage")
GALAT = {
    "TIMEOUT": "Layanan AI terlalu lama menjawab", "CONNECTION": "Koneksi ke layanan AI terputus",
    "RATE_LIMIT": "Batas pemakaian layanan AI tercapai", "API_ERROR": "Layanan AI bermasalah",
    "AUTH": "Kunci layanan AI ditolak", "NO_API_KEY": "Kunci layanan AI belum diisi",
    "EMPTY_TRANSCRIPT": "Tidak ada ucapan yang terdengar", "INVALID_OUTPUT": "Hasil AI tidak lengkap",
    "TRUNCATED": "Rekaman terlalu panjang untuk diproses", "REFUSAL": "Layanan AI menolak memproses",
    "AUDIO_DELETED": "Rekaman sudah dihapus", "WORKER_LOST": "Proses berulang kali terputus",
    "UNEXPECTED": "Galat yang belum dikenal", "DEMO_NOT_ALLOWED": "Mode demo menyala di server"}


# ---------- penyamaran ----------
def mask(n: int) -> int | str:
    return KECIL if 0 < n < 5 else n


def mask_all(nilai: list[int]) -> list[int | str]:
    """Untuk bagian-bagian yang jumlahnya juga ditampilkan. Bila hanya satu yang tersamar, isinya bisa dihitung dari
    jumlahnya, jadi yang terkecil berikutnya ditutup dengan "*"."""
    tersamar = [i for i, n in enumerate(nilai) if 0 < n < 5]
    if len(tersamar) == 1:
        sisa = [i for i, n in enumerate(nilai) if n >= 5]
        if sisa:
            tersamar.append(min(sisa, key=lambda i: nilai[i]))
    return [mask(n) if n < 5 or i not in tersamar else DITUTUP for i, n in enumerate(nilai)]


def change(kini, lalu) -> float | None:
    """Perubahan sebagai pecahan. None bila salah satunya tersamar atau periode lalu kosong."""
    if not isinstance(kini, int | float) or not isinstance(lalu, int | float) or not lalu:
        return None
    return (kini - lalu) / lalu


def tanggal(d: date) -> str:
    return f"{d.day} {BULAN[d.month - 1]} {d.year}"


# ---------- pengambilan data ----------
def _lokal(kolom=UsageEvent.created_at):
    return func.timezone(Facility.timezone, kolom)


def _hitung(s: Session, syarat: list) -> list:
    t = _lokal()
    hari, jam = cast(t, Date), cast(func.extract("hour", t), Integer)
    return s.execute(select(UsageEvent.facility_id, UsageEvent.unit_id, UsageEvent.feature, UsageEvent.stage,
                            hari.label("hari"), jam.label("jam"), func.count().label("n"))
                     .join(Facility, Facility.id == UsageEvent.facility_id).where(*syarat)
                     .group_by(UsageEvent.facility_id, UsageEvent.unit_id, UsageEvent.feature, UsageEvent.stage,
                               hari, jam)).all()


def _median(s: Session, syarat: list, stage: str, kelompok=None) -> dict:
    """{kelompok: (jumlah, menit)} untuk SOAP otomatis."""
    k = kelompok if kelompok is not None else func.coalesce(None, "semua")
    rows = s.execute(select(k, func.count(UsageEvent.duration_ms),
                            func.percentile_cont(0.5).within_group(UsageEvent.duration_ms))
                     .join(Facility, Facility.id == UsageEvent.facility_id)
                     .where(*syarat, UsageEvent.feature == "scribe.soap", UsageEvent.stage == stage,
                            UsageEvent.duration_ms.is_not(None)).group_by(k)).all()
    return {a: (n, ms / 60000) for a, n, ms in rows}


def _aman(pasangan: tuple[int, float] | None, digit: int = 1) -> float | None:
    """Median dan rata-rata dari kurang dari lima kunjungan tidak ditampilkan."""
    return round(pasangan[1], digit) if pasangan and pasangan[0] >= 5 else None


def _pakai(rows) -> int:
    """Pemakaian fitur: tahap pertama tiap fitur berbayar, tanpa persetujuan rekam."""
    return sum(r.n for r in rows if (r.feature, r.stage) in _AWAL)


_AWAL = {("scribe.soap", "recording"), ("scribe.triage", "recording"), ("docs.letters", "created")}


def _kpi(s: Session, rows: list, syarat: list) -> dict:
    n = Counter()
    for r in rows:
        n[r.feature, r.stage] += r.n
    ubah = s.execute(select(func.count(UsageEvent.value), func.avg(UsageEvent.value))
                     .join(Facility, Facility.id == UsageEvent.facility_id)
                     .where(*syarat, UsageEvent.feature == "scribe.soap", UsageEvent.stage == "approved")).one()
    return {
        "registered": mask(n["core.records", "registered"]), "completed": mask(n["core.records", "completed"]),
        "recordings": mask(n["scribe.soap", "recording"]), "ai_notes": mask(n["scribe.soap", "approved"]),
        "active_users": s.scalar(select(func.count(func.distinct(UsageEvent.user_id)))
                                 .join(Facility, Facility.id == UsageEvent.facility_id).where(*syarat)),
        "review_minutes": _aman(_median(s, syarat, "approved").get("semua")),
        "edited_percent": _aman((ubah[0], float(ubah[1] or 0) * 100)),
        "failed_jobs": sum(v for (_, stage), v in n.items() if stage == "failed"),
    }


def _bins(mulai: date, sampai: date, satuan: str = "") -> tuple[str, list[tuple[str, date, date]]]:
    hari = (sampai - mulai).days + 1
    satuan = satuan or ("hari" if hari <= 45 else "minggu" if hari <= 200 else "bulan")
    out, d = [], mulai
    while d <= sampai:
        if satuan == "hari":
            akhir, label = d, f"{d.day} {BULAN[d.month - 1]}"
        elif satuan == "minggu":
            akhir, label = d + timedelta(days=6 - d.weekday()), f"{d.day} {BULAN[d.month - 1]}"
        else:
            depan = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
            akhir, label = depan - timedelta(days=1), f"{BULAN[d.month - 1]} {d.year}"
        akhir = min(akhir, sampai)
        out.append((label, d, akhir))
        d = akhir + timedelta(days=1)
    return satuan, out


def _deret(rows: list, bins: list, pilih) -> list[int | str]:
    per_hari = Counter()
    for r in rows:
        if pilih(r):
            per_hari[r.hari] += r.n
    return mask_all([sum(n for h, n in per_hari.items() if a <= h <= b) for _, a, b in bins])


def _terdaftar(r) -> bool:
    return (r.feature, r.stage) == ("core.records", "registered")


def _disetujui(r) -> bool:
    return (r.feature, r.stage) == ("scribe.soap", "approved")


def build(s: Session, fasilitas: list[Facility], mulai: date, sampai: date, *, unit: Unit | None = None,
          developer: bool = False) -> dict:
    """Semua angka untuk satu saringan. Pemanggil sudah memastikan pengguna boleh melihat `fasilitas`."""
    panjang = (sampai - mulai).days + 1
    lalu = (mulai - timedelta(days=panjang), mulai - timedelta(days=1))
    ids = [f.id for f in fasilitas]
    dasar = [UsageEvent.facility_id.in_(ids), *([UsageEvent.unit_id == unit.id] if unit else [])]

    def rentang(a, b):
        # Batas UTC yang longgar supaya indeks waktu terpakai; tanggal setempat yang menentukan.
        awal = datetime(a.year, a.month, a.day, tzinfo=UTC)
        return [*dasar, UsageEvent.created_at >= awal - timedelta(days=1),
                UsageEvent.created_at < awal + timedelta(days=(b - a).days + 2), cast(_lokal(), Date).between(a, b)]
    kini, dulu = rentang(mulai, sampai), rentang(*lalu)
    rows, rows_lalu = _hitung(s, kini), _hitung(s, dulu)
    nama_fas = {f.id: f.name for f in fasilitas}
    units = {u.id: u for u in s.scalars(select(Unit).where(Unit.facility_id.in_(ids)).order_by(Unit.name))
             if not unit or u.id == unit.id}
    satuan, bins = _bins(mulai, sampai)
    harian = [(d.isoformat(), d, d) for d in (mulai + timedelta(days=i) for i in range(panjang))]
    minggu = _bins(mulai, sampai, "minggu")[1]
    kpi = _kpi(s, rows, kini)
    ramai = _traffic(rows, _terdaftar)
    out = {
        "scope": {"facility": fasilitas[0].name if len(fasilitas) == 1 else f"{len(fasilitas)} rumah sakit",
                  "unit": unit.name if unit else None, "developer": developer},
        "from": mulai, "to": sampai, "previous": {"from": lalu[0], "to": lalu[1]}, "days": panjang,
        "updated_at": datetime.now(UTC), "empty": not rows, "previous_empty": not rows_lalu,
        "kpi": kpi, "kpi_previous": _kpi(s, rows_lalu, dulu),
        "daily": [{"date": x[0], "count": n} for x, n in zip(harian, _deret(rows, harian, _terdaftar), strict=True)],
        "trend": {"unit": satuan, "labels": [b[0] for b in bins], "registered": _deret(rows, bins, _terdaftar),
                  "used": _deret(rows, bins, lambda r: (r.feature, r.stage) in _AWAL),
                  "approved": _deret(rows, bins, _disetujui)},
        "weekly": {"labels": [tanggal(b[1]) for b in minggu], "registered": _deret(rows, minggu, _terdaftar),
                   "approved": _deret(rows, minggu, _disetujui)},
        "features": _fitur(s, rows, kini, fasilitas, unit, developer),
        "traffic": {"registered": ramai["grid"], "by_hour": ramai["by_hour"], "by_weekday": ramai["by_weekday"],
                    "used": _traffic(rows, lambda r: (r.feature, r.stage) in _AWAL)["grid"]},
        "by_unit": _per_poli(s, rows, kini, units, nama_fas),
        "errors": _galat(s, kini),
        "processing_minutes": _aman(_median(s, kini, "draft").get("semua"), 2),
        "packages": _paket(s, fasilitas, unit),
    }
    if developer:
        out |= _biaya(s, ids, unit, mulai, sampai, units, nama_fas)
        out["job_errors"] = _galat_rinci(s, ids, unit, mulai, sampai)
        out["by_facility"] = _per_rs(rows, fasilitas, out["cost_by_facility"])
    out["highlights"], out["recommendations"] = highlights(out), recommendations(out)
    return out


def _fitur(s: Session, rows: list, syarat: list, fasilitas: list[Facility], unit: Unit | None,
           developer: bool) -> list[dict]:
    n, orang = Counter(), {}
    for r in rows:
        n[r.feature, r.stage] += r.n
    for f, jumlah in s.execute(select(UsageEvent.feature, func.count(func.distinct(UsageEvent.user_id)))
                               .join(Facility, Facility.id == UsageEvent.facility_id).where(*syarat)
                               .group_by(UsageEvent.feature)):
        orang[f] = jumlah
    hak = _hak(s, fasilitas, unit)
    out = []
    for kode, f in features.CATALOG.items():
        if not f.stages or not (kode in features.ALWAYS_ON or kode in hak or developer
                                or any(k == kode for k, _ in n)):
            continue        # fitur di luar paket tidak disebut kepada admin RS
        out.append({"feature": kode, "name": f.name, "users": orang.get(kode, 0),
                    "count": mask(n[kode, "recording" if kode == "scribe.soap" else f.stages[0][0]]),
                    "ends_on": hak[kode].ends_on if kode in hak else None,
                    "failed": n[kode, "failed"],
                    "stages": [{"key": k, "label": label, "count": mask(n[kode, k])} for k, label in f.stages]})
    return out


def _hak(s: Session, fasilitas: list[Facility], unit: Unit | None) -> dict[str, Entitlement]:
    """Hak yang masih berlaku; bila ada beberapa, yang paling dekat habis."""
    org, ids = {f.organization_id for f in fasilitas}, {f.id for f in fasilitas}
    out: dict[str, Entitlement] = {}
    for e in s.scalars(select(Entitlement).where(Entitlement.organization_id.in_(org))):
        if (e.facility_id is None or e.facility_id in ids) and (not unit or e.unit_id in (None, unit.id)) \
                and features.state(e, features.today("Asia/Jakarta")) in ("active", "expiring", "grace") \
                and (e.feature not in out or e.ends_on < out[e.feature].ends_on):
            out[e.feature] = e
    return out


def _paket(s: Session, fasilitas: list[Facility], unit: Unit | None) -> list[dict]:
    hari_ini = features.today("Asia/Jakarta")
    return [{"feature": k, "name": features.CATALOG[k].name, "ends_on": e.ends_on,
             "days_left": (e.ends_on - hari_ini).days, "quota": e.quota if k == features.QUOTA_FEATURE else None,
             "quota_used": features.quota_used(s, e) if e.quota and k == features.QUOTA_FEATURE else None}
            for k, e in sorted(_hak(s, fasilitas, unit).items())]


def mask_grid(tabel: list[list[int]]) -> list[list[int | str]]:
    """Seperti `mask_all` untuk tabel yang jumlah tiap baris dan kolomnya juga ditampilkan: tidak ada baris atau kolom
    yang hanya punya satu sel tersamar bila sel lain bisa ikut disamarkan."""
    garis = [[(b, k) for k in range(len(tabel[0]))] for b in range(len(tabel))]
    garis += [list(x) for x in zip(*garis, strict=True)]
    tersamar = {(b, k) for baris in garis[:len(tabel)] for b, k in baris if 0 < tabel[b][k] < 5}
    berubah = True
    while berubah:
        berubah = False
        for sel in garis:
            sisa = [x for x in sel if x not in tersamar and tabel[x[0]][x[1]]]
            if sisa and sum(x in tersamar for x in sel) == 1:
                tersamar.add(min(sisa, key=lambda x: tabel[x[0]][x[1]]))
                berubah = True
    return [[mask(n) if n < 5 or (b, k) not in tersamar else DITUTUP for k, n in enumerate(baris)]
            for b, baris in enumerate(tabel)]


def _traffic(rows: list, pilih) -> dict:
    """Tujuh hari x 24 jam, beserta jumlah per jam dan per hari."""
    sel = Counter()
    for r in rows:
        if pilih(r):
            sel[r.hari.weekday() * 24 + r.jam] += r.n
    tabel = [[sel[h * 24 + j] for j in range(24)] for h in range(7)]
    return {"grid": mask_grid(tabel), "by_hour": mask_all([sum(x) for x in zip(*tabel, strict=True)]),
            "by_weekday": mask_all([sum(x) for x in tabel])}


def _per_poli(s: Session, rows: list, syarat: list, units: dict[UUID, Unit], nama_fas: dict) -> list[dict]:
    n = defaultdict(Counter)
    for r in rows:
        n[r.unit_id][r.feature, r.stage] += r.n
    orang = dict(s.execute(select(UsageEvent.unit_id, func.count(func.distinct(UsageEvent.user_id)))
                           .join(Facility, Facility.id == UsageEvent.facility_id).where(*syarat)
                           .group_by(UsageEvent.unit_id)).all())
    review = _median(s, syarat, "approved", UsageEvent.unit_id)
    urut = list(units.values())

    def kolom(*kunci):
        return mask_all([sum(n[u.id][k] for k in kunci) for u in urut])
    kunjungan, pakai = kolom(("core.records", "registered")), kolom(*_AWAL)
    catatan = kolom(("scribe.soap", "approved"))
    return [{"unit": {"id": u.id, "name": u.name}, "facility": {"id": u.facility_id, "name": nama_fas[u.facility_id]},
             "encounters": kunjungan[i], "used": pakai[i], "ai_notes": catatan[i], "active_users": orang.get(u.id, 0),
             "review_minutes": _aman(review.get(u.id)),
             "failed": sum(v for (_, st), v in n[u.id].items() if st == "failed")} for i, u in enumerate(urut)]


def _galat(s: Session, syarat: list) -> list[dict]:
    rows = s.execute(select(UsageEvent.error_code, func.count()).join(Facility, Facility.id == UsageEvent.facility_id)
                     .where(*syarat, UsageEvent.stage == "failed").group_by(UsageEvent.error_code)
                     .order_by(func.count().desc(), UsageEvent.error_code)).all()
    return [{"code": k, "reason": GALAT.get(k, "Galat lain"), "count": n} for k, n in rows]


# ---------- hanya admin aplikasi ----------
def _waktu_ai(model, ids: list, unit: Unit | None, mulai: date, sampai: date) -> list:
    return [model.facility_id.in_(ids), *([model.unit_id == unit.id] if unit else []),
            cast(_lokal(model.created_at), Date).between(mulai, sampai)]


def _galat_rinci(s: Session, ids: list, unit: Unit | None, mulai: date, sampai: date) -> list[dict]:
    rows = s.execute(select(AiJob.error_code, AiJob.failed_stage, func.count())
                     .join(Facility, Facility.id == AiJob.facility_id)
                     .where(*_waktu_ai(AiJob, ids, unit, mulai, sampai), AiJob.status == "FAILED")
                     .group_by(AiJob.error_code, AiJob.failed_stage).order_by(func.count().desc())).all()
    return [{"code": c, "stage": st or "QUEUED", "count": n} for c, st, n in rows]


def rupiah(usd: float) -> int | None:
    return round(usd * settings.usd_idr) if settings.usd_idr else None


def _biaya(s: Session, ids: list, unit: Unit | None, mulai: date, sampai: date, units: dict, nama_fas: dict) -> dict:
    rows = s.execute(select(
        AiCall.facility_id, AiCall.unit_id, AiCall.task, AiCall.provider, AiCall.model, func.count(),
        func.coalesce(func.sum(AiCall.cost_usd), 0), func.count().filter(AiCall.cost_usd.is_(None)),
        func.coalesce(func.sum(AiCall.audio_seconds), 0),
        func.coalesce(func.sum(AiCall.input_tokens), 0), func.coalesce(func.sum(AiCall.output_tokens), 0))
        .join(Facility, Facility.id == AiCall.facility_id).where(*_waktu_ai(AiCall, ids, unit, mulai, sampai))
        .group_by(AiCall.facility_id, AiCall.unit_id, AiCall.task, AiCall.provider, AiCall.model)
        .order_by(AiCall.task, AiCall.model)).all()
    poli, rs = defaultdict(float), defaultdict(float)
    for r in rows:
        poli[r[1]] += float(r[6])
        rs[r[0]] += float(r[6])
    selesai = s.scalar(select(func.count(func.distinct(AiJob.encounter_id))).join(
        Facility, Facility.id == AiJob.facility_id).where(*_waktu_ai(AiJob, ids, unit, mulai, sampai),
                                                          AiJob.status == "READY_FOR_REVIEW"))
    total = sum(rs.values())
    return {"cost_usd": total, "cost_idr": rupiah(total), "cost_by_unit": dict(poli), "cost_by_facility": dict(rs),
            "cost_per_encounter_usd": total / selesai if selesai >= 5 else None,
            "calls": [{"facility": nama_fas[r[0]], "unit": units[r[1]].name if r[1] in units else "", "task": r[2],
                       "provider": r[3], "model": r[4], "calls": r[5], "cost_usd": float(r[6]), "unpriced": r[7],
                       "audio_minutes": round(float(r[8]) / 60, 1), "input_tokens": int(r[9]),
                       "output_tokens": int(r[10])} for r in rows]}


def _per_rs(rows: list, fasilitas: list[Facility], biaya: dict) -> list[dict]:
    n = defaultdict(Counter)
    for r in rows:
        n[r.facility_id][r.feature, r.stage] += r.n

    def kolom(*kunci):
        return mask_all([sum(n[f.id][k] for k in kunci) for f in fasilitas])
    a, b, c = (kolom(("core.records", "registered")), kolom(*_AWAL), kolom(("scribe.soap", "approved")))
    return [{"facility": f.name, "encounters": a[i], "used": b[i], "ai_notes": c[i],
             "failed": sum(v for (_, st), v in n[f.id].items() if st == "failed"),
             "cost_usd": biaya.get(f.id, 0.0)} for i, f in enumerate(fasilitas)]


# ---------- poin utama dan rekomendasi: aturan tetap, bukan AI ----------
def angka(n) -> str:
    if n is None:
        return "belum cukup data"
    if isinstance(n, float):
        return f"{n:,.1f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{n:,}".replace(",", ".") if isinstance(n, int) else str(n)


def persen(x: float) -> str:
    return f"{abs(x) * 100:.0f}%"


def busiest(d: dict) -> tuple[str, int, int] | None:
    sel = [(n, h, j) for h, baris in enumerate(d["traffic"]["registered"]) for j, n in enumerate(baris)
           if isinstance(n, int) and n]
    if not sel:
        return None
    n, h, j = max(sel, key=lambda x: (x[0], -x[1], -x[2]))
    return HARI[h], j, n


def _bandingkan(d: dict, kunci: str) -> str:
    beda = change(d["kpi"][kunci], d["kpi_previous"][kunci])
    if d["previous_empty"]:
        return "tidak ada data periode lalu"
    if beda is None:
        return f"periode lalu {angka(d['kpi_previous'][kunci])}"
    if round(beda * 100) == 0:
        return f"sama dengan periode lalu ({angka(d['kpi_previous'][kunci])})"
    return f"{'naik' if beda > 0 else 'turun'} {persen(beda)} dari periode lalu ({angka(d['kpi_previous'][kunci])})"


def highlights(d: dict) -> list[str]:
    if d["empty"]:
        return ["Belum ada data pada periode ini."]
    k = d["kpi"]
    out = [f"{angka(k['registered'])} kunjungan terdaftar, {_bandingkan(d, 'registered')}.",
           f"{angka(k['recordings'])} konsultasi direkam dan {angka(k['ai_notes'])} draf SOAP disetujui dokter."]
    if k["review_minutes"] is not None:
        out.append(f"Dokter menyetujui draf dalam {angka(k['review_minutes'])} menit (nilai tengah).")
    if k["edited_percent"] is not None:
        out.append(f"Dokter mengubah atau menghapus {angka(k['edited_percent'])}% isian AI.")
    if ramai := busiest(d):
        out.append(f"Jam tersibuk: {ramai[0]} pukul {ramai[1]:02d}.00, {angka(ramai[2])} kunjungan.")
    if k["failed_jobs"]:
        out.append(f"{angka(k['failed_jobs'])} proses AI gagal. Penyebab terbanyak: {d['errors'][0]['reason']}.")
    return out[:6]


def recommendations(d: dict) -> list[dict]:
    """Tindakan operasional beserta angka dasarnya. Tidak pernah tindakan klinis."""
    k, out = d["kpi"], []

    def saran(judul, dasar):
        out.append({"action": judul, "basis": dasar})
    for x in d["packages"]:
        if x["days_left"] <= features.EXPIRING_DAYS:
            kapan = f"berakhir {tanggal(x['ends_on'])}" if x["days_left"] >= 0 else \
                f"sudah berakhir {tanggal(x['ends_on'])}"
            saran(f"Perpanjang paket {x['name']}", f"Paket {kapan}.")
        if x["quota"] and x["quota_used"] >= 0.8 * x["quota"]:
            saran("Tambah kuota SOAP otomatis atau atur pemakaiannya",
                  f"Terpakai {angka(x['quota_used'])} dari {angka(x['quota'])} bulan ini.")
    direkam = k["recordings"]
    if k["failed_jobs"] >= 3 and (not isinstance(direkam, int) or k["failed_jobs"] >= 0.1 * direkam):
        saran("Periksa penyebab proses AI yang gagal",
              f"{angka(k['failed_jobs'])} proses gagal. Terbanyak: {d['errors'][0]['reason']}.")
    if k["edited_percent"] is not None and k["edited_percent"] >= 40:
        saran("Tinjau mutu draf bersama dokter, mulai dari kualitas rekaman dan daftar istilah",
              f"{angka(k['edited_percent'])}% isian AI diubah atau dihapus.")
    if k["review_minutes"] is not None and k["review_minutes"] >= 10:
        saran("Cari tahu mengapa persetujuan draf lama", f"Nilai tengahnya {angka(k['review_minutes'])} menit.")
    if isinstance(direkam, int) and isinstance(k["registered"], int) and k["registered"] >= 20 \
            and any(x["feature"] == "scribe.soap" for x in d["packages"]) and direkam < 0.3 * k["registered"]:
        saran("Ajak dokter memakai SOAP otomatis, misalnya lewat pelatihan singkat",
              f"{angka(direkam)} dari {angka(k['registered'])} kunjungan direkam "
              f"({persen(direkam / k['registered'])}).")
    dipakai = {f["feature"]: f["count"] for f in d["features"]}
    for x in d["packages"]:
        if dipakai.get(x["feature"]) == 0 and not d["empty"]:
            saran(f"Kenalkan fitur {x['name']} atau keluarkan dari paket",
                  "Belum dipakai sama sekali pada periode ini.")
    return out[:6]
