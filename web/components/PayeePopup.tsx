"use client";

import type { Map as MapLibreMap } from "maplibre-gl";
import { ShareButton } from "@/components/ShareButton";
import { CYLINDER_WIDTH_PX } from "@/lib/cylinders";
import { formatYen } from "@/lib/filters";
import { useMapTick } from "@/lib/use-map-tick";
import type { DisplayPayee } from "@/lib/types";

type Props = {
  map: MapLibreMap;
  item: DisplayPayee;
  shareText: string;
  shareUrl: string;
  onSelectPolitician: (name: string) => void;
};

export function PayeePopup({ map, item, shareText, shareUrl, onSelectPolitician }: Props) {
  useMapTick(map);

  const [lng, lat] = item.feature.geometry.coordinates;
  const point = map.project([lng, lat]);
  const maxLeft = typeof window !== "undefined" ? window.innerWidth - 312 : point.x;
  const maxTop = typeof window !== "undefined" ? window.innerHeight - 280 : point.y;
  const left = Math.min(maxLeft, Math.max(12, point.x + CYLINDER_WIDTH_PX + 8));
  const top = Math.min(maxTop, Math.max(96, point.y - 220));

  return (
    <div
      className="pointer-events-none absolute z-30"
      style={{ left, top, width: 300 }}
    >
      <article
        className="pointer-events-auto overflow-hidden rounded-2xl border border-fuchsia-400/35 bg-ink-900/96 shadow-panel backdrop-blur-md"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="px-4 pb-3 pt-3">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="text-[10px] font-medium tracking-[0.16em] text-cyan-300">支出先</p>
              <h2 className="mt-0.5 text-[15px] font-bold leading-snug">
                {item.feature.properties.payee_name}
              </h2>
            </div>
            <ShareButton size="sm" text={shareText} url={shareUrl} />
          </div>
          <p className="mt-1 text-[11px] text-slate-400">{item.feature.properties.payee_address}</p>

          <div className="mt-3 grid grid-cols-3 gap-1.5">
            <Metric label="総利用回数" value={`${item.visit_count}回`} />
            <Metric label="総支出額" value={formatYen(item.total_amount)} />
            <Metric label="利用人数" value={`${item.politicians.length}名`} />
          </div>

          <p className="mb-1.5 mt-3 text-[11px] text-slate-300">訪れた議員（タップでカルテ）</p>
          <ul className="grid gap-1.5">
            {item.politicians.map((person) => (
              <li key={person.name}>
                <button
                  type="button"
                  onClick={() => onSelectPolitician(person.name)}
                  className="flex w-full items-center justify-between gap-2 rounded-lg border border-white/5 bg-ink-800/80 px-2.5 py-1.5 text-left text-xs text-slate-100 transition hover:border-cyan-300/40 hover:bg-ink-700"
                >
                  <span className="font-medium text-cyan-100 underline decoration-cyan-400/40 underline-offset-2">
                    {person.name}
                  </span>
                  <span className="font-mono text-[11px] text-rose-300">
                    {formatYen(person.total_amount)} / {person.visit_count}回
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </article>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-white/10 bg-ink-800/90 px-2 py-1.5">
      <small className="block text-[10px] text-slate-400">{label}</small>
      <strong className="text-[13px] font-semibold text-slate-50">{value}</strong>
    </div>
  );
}
