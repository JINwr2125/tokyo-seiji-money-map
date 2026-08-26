"use client";

import { useMemo, useState } from "react";
import { ATTENTION_TAGS } from "@/lib/attention-tags";
import { formatYen } from "@/lib/filters";
import type { CategoryFilter, DisplayPayee, Filters, RankingMode } from "@/lib/types";

type Props = {
  open: boolean;
  filters: Filters;
  onFiltersChange: (next: Filters) => void;
  rankingMode: RankingMode;
  onRankingModeChange: (next: RankingMode) => void;
  politicianNames: string[];
  amountCeiling: number;
  items: DisplayPayee[];
  selectedId: string | null;
  hoveredId: string | null;
  onSelect: (id: string) => void;
  onHover: (id: string | null) => void;
  onSelectPolitician: (name: string) => void;
  disclaimer: string;
};

const CATEGORIES: { id: CategoryFilter; label: string }[] = [
  { id: "all", label: "すべて" },
  { id: "dining", label: "会食" },
  { id: "lodging", label: "宿泊" },
  { id: "other", label: "その他" },
];

export function Sidebar({
  open,
  filters,
  onFiltersChange,
  rankingMode,
  onRankingModeChange,
  politicianNames,
  amountCeiling,
  items,
  selectedId,
  hoveredId,
  onSelect,
  onHover,
  onSelectPolitician,
  disclaimer,
}: Props) {
  const ranked = [...items].sort((a, b) => {
    const delta =
      rankingMode === "visit_count"
        ? b.visit_count - a.visit_count || b.total_amount - a.total_amount
        : b.total_amount - a.total_amount || b.visit_count - a.visit_count;
    return delta;
  });

  const sliderMax = Math.max(amountCeiling, 1);
  const [nameMenuOpen, setNameMenuOpen] = useState(false);
  const nameSuggestions = useMemo(() => {
    const query = filters.politicianQuery.replace(/\s+/g, "").toLowerCase();
    if (!query) return politicianNames;
    return politicianNames.filter((name) => name.replace(/\s+/g, "").toLowerCase().includes(query));
  }, [filters.politicianQuery, politicianNames]);

  return (
    <aside
      className={`absolute bottom-0 left-0 top-0 z-20 w-full max-w-[380px] transform transition-transform duration-200 md:top-[118px] md:w-[360px] ${
        open ? "translate-x-0" : "-translate-x-full"
      }`}
    >
      <div className="flex h-full flex-col gap-3 overflow-hidden p-3 pt-[7.5rem] md:p-4 md:pt-0">
        <section className="relative z-10 rounded-2xl border border-white/10 bg-ink-900/92 p-4 shadow-panel backdrop-blur-md">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold">絞り込み</h2>
          </div>

          <p className="mb-1.5 text-[11px] text-slate-400">注目タグ</p>
          <div className="mb-3 grid grid-cols-2 gap-1.5">
            {ATTENTION_TAGS.map((tag) => {
              const active = filters.attentionTag === tag.id;
              return (
                <button
                  key={tag.id}
                  type="button"
                  onClick={() =>
                    onFiltersChange({
                      ...filters,
                      attentionTag: active ? null : tag.id,
                    })
                  }
                  className={`rounded-xl border px-2 py-1.5 text-left text-[11px] leading-tight transition ${
                    active
                      ? "border-fuchsia-400/70 bg-fuchsia-500/20 text-white shadow-[0_0_16px_rgba(255,45,107,0.25)]"
                      : "border-white/10 bg-ink-800 text-slate-200 hover:border-cyan-300/40"
                  }`}
                >
                  <span className="mr-1">{tag.emoji}</span>
                  {tag.label}
                </button>
              );
            })}
          </div>

          <div className="mb-3 flex flex-wrap gap-1.5">
            {CATEGORIES.map((category) => (
              <button
                key={category.id}
                type="button"
                onClick={() => onFiltersChange({ ...filters, category: category.id })}
                className={`rounded-full px-3 py-1 text-xs ${
                  filters.category === category.id
                    ? "bg-fuchsia-500/90 text-white"
                    : "bg-ink-800 text-slate-300 hover:bg-ink-700"
                }`}
              >
                {category.label}
              </button>
            ))}
          </div>

          <label className="relative mb-2 block text-xs text-slate-400">
            議員名検索
            <input
              value={filters.politicianQuery}
              onChange={(event) => {
                onFiltersChange({ ...filters, politicianQuery: event.target.value });
                setNameMenuOpen(true);
              }}
              onFocus={() => setNameMenuOpen(true)}
              onBlur={() => {
                window.setTimeout(() => setNameMenuOpen(false), 120);
              }}
              onKeyDown={(event) => {
                if (event.key === "Escape") setNameMenuOpen(false);
              }}
              placeholder="例: 青木"
              autoComplete="off"
              className="mt-1 w-full rounded-xl border border-white/10 bg-ink-800 px-3 py-2 text-sm text-slate-100 outline-none ring-cyan-400/40 placeholder:text-slate-500 focus:ring-2"
            />
            {nameMenuOpen && nameSuggestions.length > 0 ? (
              <ul className="absolute left-0 right-0 top-full z-30 mt-1 max-h-40 overflow-y-auto rounded-xl border border-white/10 bg-ink-900 py-1 shadow-panel">
                {nameSuggestions.map((name) => (
                  <li key={name}>
                    <button
                      type="button"
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => {
                        onFiltersChange({ ...filters, politicianQuery: name });
                        setNameMenuOpen(false);
                      }}
                      className="w-full px-3 py-1.5 text-left text-sm text-slate-100 hover:bg-cyan-400/15"
                    >
                      {name}
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
          </label>

          <div className="mb-3 flex flex-wrap gap-1">
            {politicianNames.map((name) => (
              <button
                key={name}
                type="button"
                onClick={() => onSelectPolitician(name)}
                className="rounded-full border border-white/10 bg-ink-800 px-2 py-0.5 text-[10px] text-cyan-100 hover:border-cyan-300/50"
              >
                {name}
              </button>
            ))}
          </div>

          <label className="block text-xs text-slate-400">
            <span className="flex items-center justify-between">
              最低金額
              <span className="font-mono text-slate-200">{formatYen(filters.minAmount)}</span>
            </span>
            <input
              type="range"
              min={0}
              max={sliderMax}
              step={Math.max(100, Math.round(sliderMax / 100))}
              value={filters.minAmount}
              onChange={(event) =>
                onFiltersChange({ ...filters, minAmount: Number(event.target.value) })
              }
              className="mt-2 w-full"
            />
          </label>
        </section>

        <section className="flex min-h-0 flex-1 flex-col rounded-2xl border border-white/10 bg-ink-900/92 p-4 shadow-panel backdrop-blur-md">
          <div className="mb-3 flex rounded-lg bg-ink-800 p-0.5 text-xs">
            <Toggle
              active={rankingMode === "total_amount"}
              onClick={() => onRankingModeChange("total_amount")}
            >
              高額支出ランキング
            </Toggle>
            <Toggle
              active={rankingMode === "visit_count"}
              onClick={() => onRankingModeChange("visit_count")}
            >
              利用回数ランキング
            </Toggle>
          </div>

          <ul className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1">
            {ranked.length === 0 ? (
              <li className="rounded-xl bg-ink-800 px-3 py-4 text-center text-xs text-slate-400">
                条件に一致する支出先がありません
              </li>
            ) : (
              ranked.slice(0, 250).map((item, index) => {
                const id = item.feature.properties.id;
                const active = id === selectedId;
                const hovered = id === hoveredId;
                return (
                  <li key={id}>
                    <div
                      data-payee-id={id}
                      onMouseEnter={() => onHover(id)}
                      onMouseLeave={() => onHover(null)}
                      className={`rounded-xl border transition ${
                        active
                          ? "border-fuchsia-400/70 bg-fuchsia-500/15"
                          : hovered
                            ? "border-cyan-300/60 bg-cyan-400/10 shadow-[0_0_18px_rgba(92,225,255,0.2)]"
                            : "border-white/5 bg-ink-800/80 hover:border-cyan-400/30 hover:bg-ink-700/80"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => onSelect(id)}
                        className="w-full px-3 py-2.5 text-left"
                      >
                        <div className="flex items-start gap-2">
                          <span className="font-mono text-xs text-cyan-300">{String(index + 1).padStart(2, "0")}</span>
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-sm font-medium">
                              {item.feature.properties.payee_name}
                            </span>
                            <span className="mt-0.5 block text-[11px] text-slate-400">
                              {item.visit_count}回 · {formatYen(item.total_amount)}
                            </span>
                          </span>
                        </div>
                      </button>
                      <div className="flex flex-wrap gap-1 px-3 pb-2 pl-[2.4rem]">
                        {item.politicians.map((person) => (
                          <button
                            key={person.name}
                            type="button"
                            onClick={() => onSelectPolitician(person.name)}
                            className="rounded-full bg-ink-700 px-1.5 py-0.5 text-[10px] text-cyan-200 underline decoration-cyan-400/30 underline-offset-2 hover:text-white"
                          >
                            {person.name}
                          </button>
                        ))}
                      </div>
                    </div>
                  </li>
                );
              })
            )}
          </ul>
          {ranked.length > 250 ? (
            <p className="mt-2 text-[11px] text-slate-500">
              リストは上位 250 件です。ほか {ranked.length - 250} 件は地図上に表示しています。
            </p>
          ) : null}
          <p className="mt-3 text-[10px] leading-relaxed text-slate-500">{disclaimer}</p>
        </section>
      </div>
    </aside>
  );
}

function Toggle({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex-1 rounded-md px-2 py-1 ${
        active ? "bg-slate-100 text-ink-950" : "text-slate-400 hover:text-slate-200"
      }`}
    >
      {children}
    </button>
  );
}
