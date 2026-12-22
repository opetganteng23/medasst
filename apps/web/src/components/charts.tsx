import { useState } from "react";
import type { Count } from "../api/types";
import { countText, date } from "../lib/labels";

/** Angka yang disamarkan digambar setinggi batasnya dengan warna muda, karena nilai sebenarnya tidak dikirim. */
const size = (v: Count) => (v === "<5" ? 4 : v === "*" ? 5 : v);
const fill = (v: Count) => (typeof v === "number" ? "bg-brand" : "border border-brand bg-brand-tint");

/** Nilai yang disamarkan tidak pernah memenuhi grafik, supaya tidak terbaca sebagai angka besar. */
const scale = (all: Count[]) => Math.max(all.some((v) => typeof v !== "number") ? 10 : 1, ...all.map(size));

/** Batang mendatar satu seri. Angkanya tertulis di ujung, jadi tidak perlu sumbu. */
export function Bars({ rows }: { rows: { key: string; label: string; value: Count }[] }) {
  const max = scale(rows.map((r) => r.value));
  return (
    <ul className="space-y-1.5">{rows.map((r) => (
      <li key={r.key} className="grid grid-cols-[minmax(8rem,12rem)_1fr] items-center gap-3 rounded hover:bg-ground">
        <span className="text-sm">{r.label}</span>
        <span className="flex items-center gap-2">{r.value !== 0 && <span className={`h-4 rounded-r ${fill(r.value)}`} style={{ width: `calc((100% - 3rem) * ${size(r.value) / max})` }} />}<b className="text-sm tabular-nums">{countText(r.value)}</b></span>
      </li>))}</ul>
  );
}

/** Kolom berurutan. Nilainya terbaca saat disentuh, difokus, atau lewat tabel. */
export function Columns({ rows, unit, per }: { rows: { key: string; label: string; count: Count }[]; unit: string; per: string }) {
  const [at, setAt] = useState<number | null>(null);
  const max = scale(rows.map((r) => r.count));
  const top = rows.reduce<Count>((a, r) => (size(r.count) > size(a) ? r.count : a), 0);
  const shown = at == null ? null : rows[at];
  return (<>
    <p className="h-6 text-sm text-soft" aria-live="polite">{shown ? <><b className="text-ink">{countText(shown.count)} {unit}</b>, {shown.label}</> : `Tertinggi ${countText(top)} ${unit} per ${per}`}</p>
    <div className="mt-2 flex h-40 items-stretch border-b border-[#b9c6cf]" onMouseLeave={() => setAt(null)}>
      {rows.map((r, i) => <button key={r.key} type="button" aria-label={`${r.label}: ${countText(r.count)} ${unit}`} onMouseEnter={() => setAt(i)} onFocus={() => setAt(i)} onBlur={() => setAt(null)}
        className="flex flex-1 items-end justify-center px-px">{r.count !== 0 && <span className={`w-full max-w-6 rounded-t ${at === i ? "bg-brand-deep" : fill(r.count)}`} style={{ height: `${(size(r.count) / max) * 100}%` }} />}</button>)}
    </div>
    <div className="mt-1 flex justify-between text-sm text-soft"><span>{rows[0].label}</span><span>{rows.at(-1)!.label}</span></div>
    <details className="mt-3 text-sm"><summary className="py-2 font-semibold text-brand">Lihat sebagai tabel</summary>
      <table className="w-full max-w-xs"><tbody>{rows.map((r) => <tr key={r.key} className="border-b border-line"><td className="py-1">{r.label}</td><td className="text-right tabular-nums">{countText(r.count)}</td></tr>)}</tbody></table></details>
  </>);
}

export const Daily = ({ rows, unit }: { rows: { date: string; count: Count }[]; unit: string }) =>
  <Columns rows={rows.map((r) => ({ key: r.date, label: date(r.date), count: r.count }))} unit={unit} per="hari" />;
