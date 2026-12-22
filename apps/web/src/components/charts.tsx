import { useState } from "react";
import type { Count } from "../api/types";
import { date } from "../lib/labels";

/** "<5" digambar setinggi batasnya dengan warna muda, karena angka sebenarnya tidak dikirim. */
const size = (v: Count) => (v === "<5" ? 4 : v);
const masked = "border border-brand bg-brand-tint";

/** Batang mendatar satu seri. Angkanya tertulis di ujung, jadi tidak perlu sumbu. */
export function Bars({ rows }: { rows: { key: string; label: string; value: Count }[] }) {
  const max = Math.max(1, ...rows.map((r) => size(r.value)));
  return (
    <ul className="space-y-1.5">{rows.map((r) => (
      <li key={r.key} className="grid grid-cols-[minmax(8rem,12rem)_1fr] items-center gap-3 rounded hover:bg-ground">
        <span className="text-sm">{r.label}</span>
        <span className="flex items-center gap-2"><span className={`h-4 rounded-r ${r.value === "<5" ? masked : "bg-brand"}`} style={{ width: `calc((100% - 3rem) * ${size(r.value) / max})` }} /><b className="text-sm tabular-nums">{r.value}</b></span>
      </li>))}</ul>
  );
}

/** Kolom per hari. Nilai tiap hari terbaca saat disentuh, difokus, atau lewat tabel. */
export function Daily({ rows, unit }: { rows: { date: string; count: Count }[]; unit: string }) {
  const [at, setAt] = useState<number | null>(null);
  const max = Math.max(1, ...rows.map((r) => size(r.count)));
  const shown = at == null ? null : rows[at];
  return (<>
    <p className="h-6 text-sm text-soft" aria-live="polite">{shown ? <><b className="text-ink">{shown.count} {unit}</b>, {date(shown.date)}</> : `Tertinggi ${rows.some((r) => r.count === max) ? max : rows.some((r) => r.count === "<5") ? "<5" : 0} ${unit} per hari`}</p>
    <div className="mt-2 flex h-40 items-stretch border-b border-[#b9c6cf]" onMouseLeave={() => setAt(null)}>
      {rows.map((r, i) => <button key={r.date} type="button" aria-label={`${date(r.date)}: ${r.count} ${unit}`} onMouseEnter={() => setAt(i)} onFocus={() => setAt(i)} onBlur={() => setAt(null)}
        className="flex flex-1 items-end justify-center px-px"><span className={`w-full max-w-6 rounded-t ${at === i ? "bg-brand-deep" : r.count === "<5" ? masked : "bg-brand"}`} style={{ height: `${(size(r.count) / max) * 100}%` }} /></button>)}
    </div>
    <div className="mt-1 flex justify-between text-sm text-soft"><span>{date(rows[0].date)}</span><span>{date(rows.at(-1)!.date)}</span></div>
    <details className="mt-3 text-sm"><summary className="py-2 font-semibold text-brand">Lihat sebagai tabel</summary>
      <table className="w-full max-w-xs"><tbody>{rows.map((r) => <tr key={r.date} className="border-b border-line"><td className="py-1">{date(r.date)}</td><td className="text-right tabular-nums">{r.count}</td></tr>)}</tbody></table></details>
  </>);
}
