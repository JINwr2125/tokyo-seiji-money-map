"use client";

import { useEffect } from "react";
import { formatYen } from "@/lib/filters";
import type { PoliticianProfile } from "@/lib/politicians";

type Props = {
  profile: PoliticianProfile;
  onClose: () => void;
  onSelectPayee: (id: string) => void;
};

const RANK_EMOJI = ["🏆", "🥈", "🥉"];

export function PoliticianModal({ profile, onClose, onSelectPayee }: Props) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const initial = profile.name.replace(/\s+/g, "").slice(-1);

  return (
    <div
      className="absolute inset-0 z-40 flex items-center justify-center bg-ink-950/70 p-4 backdrop-blur-[2px]"
      onClick={onClose}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="politician-modal-title"
        className="max-h-[min(640px,88dvh)] w-full max-w-md overflow-y-auto rounded-3xl border border-white/10 bg-ink-900 p-5 shadow-[0_30px_80px_rgba(0,0,0,0.55)]"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start gap-3">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-cyan-300 to-fuchsia-500 text-lg font-bold text-ink-950">
            {initial}
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-[10px] tracking-[0.18em] text-cyan-300">POLITICIAN FILE</p>
            <h2 id="politician-modal-title" className="text-lg font-bold leading-tight">
              {profile.name}
            </h2>
            <p className="text-xs text-slate-400">政治資金の使途カルテ（サンプル）</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full px-2 py-1 text-sm text-slate-400 hover:bg-ink-800 hover:text-white"
            aria-label="閉じる"
          >
            ✕
          </button>
        </div>

        <div className="mt-4 rounded-2xl border border-fuchsia-400/25 bg-gradient-to-r from-cyan-500/10 to-fuchsia-500/10 px-4 py-3">
          <p className="text-[11px] text-slate-400">総支出額</p>
          <p className="font-mono text-2xl font-bold tracking-tight text-white">
            {formatYen(profile.total_amount)}
          </p>
          <p className="mt-1 text-[11px] text-slate-400">
            {profile.visit_count}回 · {profile.payee_count}店舗
          </p>
        </div>

        <h3 className="mb-2 mt-5 text-xs font-semibold text-slate-300">よく行く店 TOP3</h3>
        <ol className="space-y-1.5">
          {profile.topPayees.map((payee, index) => (
            <li key={payee.id}>
              <button
                type="button"
                onClick={() => onSelectPayee(payee.id)}
                className="flex w-full items-center gap-2 rounded-xl border border-white/5 bg-ink-800/80 px-3 py-2 text-left transition hover:border-cyan-300/40 hover:bg-ink-700"
              >
                <span className="w-7 text-base">{RANK_EMOJI[index] ?? `${index + 1}`}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{payee.name}</span>
                  <span className="block text-[11px] text-slate-400">
                    {payee.visits}回 · {formatYen(payee.amount)}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ol>

        <h3 className="mb-2 mt-5 text-xs font-semibold text-slate-300">使途比率</h3>
        <ul className="space-y-2">
          {profile.categories.map((entry) => (
            <li key={entry.category}>
              <div className="mb-1 flex items-center justify-between text-[11px]">
                <span className="text-slate-300">{entry.category}</span>
                <span className="font-mono text-slate-400">
                  {Math.round(entry.ratio * 100)}% · {formatYen(entry.amount)}
                </span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-ink-800">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-cyan-300 via-yellow-300 to-fuchsia-500"
                  style={{ width: `${Math.max(6, Math.round(entry.ratio * 100))}%` }}
                />
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
