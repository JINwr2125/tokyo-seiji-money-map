"use client";

import { COLOR_STOPS } from "@/lib/map-style";

export function ColorLegend() {
  return (
    <div className="pointer-events-none absolute bottom-8 left-1/2 z-10 hidden -translate-x-1/2 rounded-2xl border border-white/10 bg-ink-900/88 px-4 py-2 shadow-panel backdrop-blur-md md:left-auto md:right-16 md:block md:translate-x-0">
      <p className="mb-1 text-[10px] tracking-wide text-slate-400">
        高さ＝支出額 / 太さ＝一定 / 色＝利用回数
      </p>
      <div className="flex h-2.5 overflow-hidden rounded-full">
        {COLOR_STOPS.map((color) => (
          <span key={color} className="h-full flex-1" style={{ background: color }} />
        ))}
      </div>
      <div className="mt-1 flex justify-between font-mono text-[10px] text-slate-500">
        <span>少</span>
        <span>中</span>
        <span>多</span>
      </div>
    </div>
  );
}
