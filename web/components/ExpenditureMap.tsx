"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  applyFilters,
  isFilterActive,
  maxAmount,
  normalizePayeeCollection,
  toDisplayPayees,
  uniquePoliticians,
} from "@/lib/filters";
import { buildPoliticianProfile } from "@/lib/politicians";
import { buildShareText, sharePageUrl, sortByAmount } from "@/lib/share";
import type { AttentionTag, CategoryFilter, Filters, PayeeCollection, RankingMode } from "@/lib/types";
import { ColorLegend } from "./ColorLegend";
import { MapView } from "./MapView";
import { PoliticianModal } from "./PoliticianModal";
import { ShareButton } from "./ShareButton";
import { Sidebar } from "./Sidebar";

const DEFAULT_FILTERS: Filters = {
  category: "all",
  politicianQuery: "",
  minAmount: 0,
  attentionTag: null,
};

function parseFiltersFromUrl(): { filters: Filters; payeeName: string | null } {
  if (typeof window === "undefined") return { filters: DEFAULT_FILTERS, payeeName: null };
  const params = new URLSearchParams(window.location.search);
  const cat = params.get("cat");
  const tag = params.get("tag");
  const category: CategoryFilter =
    cat === "dining" || cat === "lodging" || cat === "other" || cat === "all" ? cat : "all";
  const attentionTag: AttentionTag | null =
    tag === "print" || tag === "party" || tag === "newspaper" || tag === "parking" ? tag : null;
  return {
    filters: {
      category,
      politicianQuery: params.get("q") ?? "",
      minAmount: Number(params.get("min") ?? 0) || 0,
      attentionTag,
    },
    payeeName: params.get("payee"),
  };
}

export function ExpenditureMap() {
  const [collection, setCollection] = useState<PayeeCollection | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>(DEFAULT_FILTERS);
  const [rankingMode, setRankingMode] = useState<RankingMode>("total_amount");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [focusToken, setFocusToken] = useState(0);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [politicianName, setPoliticianName] = useState<string | null>(null);
  const skipUrlWrite = useRef(true);
  const pendingPayee = useRef<string | null>(null);

  useEffect(() => {
    const parsed = parseFiltersFromUrl();
    setFilters(parsed.filters);
    pendingPayee.current = parsed.payeeName;
  }, []);

  useEffect(() => {
    fetch("/data/payees.geojson")
      .then(async (response) => {
        if (!response.ok) throw new Error(`GeoJSON の読み込みに失敗しました (${response.status})`);
        return response.json() as Promise<PayeeCollection>;
      })
      .then(setCollection)
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "データの読み込みに失敗しました");
      });
  }, []);

  const features = useMemo(
    () => (collection ? normalizePayeeCollection(collection) : []),
    [collection],
  );
  const allItems = useMemo(() => toDisplayPayees(features), [features]);
  const politicianNames = useMemo(() => uniquePoliticians(features), [features]);
  const amountCeiling = useMemo(() => maxAmount(features), [features]);
  const filtered = useMemo(() => applyFilters(features, filters), [features, filters]);
  const matchedIds = useMemo(
    () => new Set(filtered.map((item) => item.feature.properties.id)),
    [filtered],
  );
  const topPayeeIds = useMemo(
    () => sortByAmount(filtered).slice(0, 3).map((item) => item.feature.properties.id),
    [filtered],
  );

  useEffect(() => {
    if (!pendingPayee.current || allItems.length === 0) return;
    const match = allItems.find(
      (item) => item.feature.properties.payee_name === pendingPayee.current,
    );
    pendingPayee.current = null;
    if (!match) return;
    setSelectedId(match.feature.properties.id);
    setFocusToken((token) => token + 1);
  }, [allItems]);

  const selected =
    filtered.find((item) => item.feature.properties.id === selectedId) ??
    allItems.find((item) => item.feature.properties.id === selectedId) ??
    null;
  const shareText = useMemo(
    () => buildShareText({ allItems, filtered, filters, selected }),
    [allItems, filtered, filters, selected],
  );
  const shareUrl = sharePageUrl(filters, selected?.feature.properties.payee_name ?? null);
  const politicianProfile = politicianName ? buildPoliticianProfile(features, politicianName) : null;

  useEffect(() => {
    if (skipUrlWrite.current) {
      skipUrlWrite.current = false;
      return;
    }
    const next = sharePageUrl(filters, selected?.feature.properties.payee_name ?? null);
    const relative = next.replace(window.location.origin, "") || "/";
    window.history.replaceState(null, "", relative);
  }, [filters, selected]);

  const focusPayee = (id: string) => {
    setSelectedId(id);
    setFocusToken((token) => token + 1);
  };

  return (
    <main className="relative h-dvh w-full overflow-hidden bg-ink-950">
      <MapView
        items={allItems}
        matchedIds={matchedIds}
        fadeUnmatched={isFilterActive(filters)}
        topPayeeIds={topPayeeIds}
        selectedId={selectedId}
        selectedItem={selected}
        hoveredId={hoveredId}
        focusToken={focusToken}
        shareText={shareText}
        shareUrl={shareUrl}
        onSelect={setSelectedId}
        onHover={setHoveredId}
        onSelectPolitician={setPoliticianName}
      />
      <ColorLegend />

      <header className="pointer-events-none absolute left-0 right-0 top-0 z-20 flex items-start justify-between gap-3 p-3 md:p-4">
        <div className="pointer-events-auto max-w-xl rounded-2xl border border-white/10 bg-ink-900/90 px-4 py-3 shadow-panel backdrop-blur-md">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-[11px] font-medium tracking-[0.18em] text-cyan-300">TOKYO ASSEMBLY</p>
              <h1 className="text-base font-semibold leading-snug md:text-lg">
                東京都議会議員の政治資金 使途マップ
              </h1>
              <p className="mt-1 text-xs text-slate-400">
                高さは支出額、色は利用回数。抽出途中の {collection?.metadata?.located_count ?? "—"}{" "}
                件を表示しています。
              </p>
            </div>
            <ShareButton text={shareText} url={shareUrl} className="shrink-0" />
          </div>
        </div>
        <button
          type="button"
          className="pointer-events-auto rounded-xl border border-white/10 bg-ink-900/90 px-3 py-2 text-sm text-slate-200 shadow-panel backdrop-blur-md md:hidden"
          onClick={() => setSidebarOpen((open) => !open)}
        >
          {sidebarOpen ? "パネルを閉じる" : "パネルを開く"}
        </button>
      </header>

      <Sidebar
        open={sidebarOpen}
        filters={filters}
        onFiltersChange={setFilters}
        rankingMode={rankingMode}
        onRankingModeChange={setRankingMode}
        politicianNames={politicianNames}
        amountCeiling={amountCeiling}
        items={filtered}
        selectedId={selectedId}
        hoveredId={hoveredId}
        onSelect={focusPayee}
        onHover={setHoveredId}
        onSelectPolitician={setPoliticianName}
        disclaimer={
          collection?.metadata?.disclaimer ??
          "サンプルデータです。実在の議員・実際の政治資金支出とは無関係です。"
        }
      />

      {politicianProfile ? (
        <PoliticianModal
          profile={politicianProfile}
          onClose={() => setPoliticianName(null)}
          onSelectPayee={(id) => {
            setPoliticianName(null);
            focusPayee(id);
          }}
        />
      ) : null}

      {collection === null && !error ? (
        <div className="absolute inset-0 z-10 flex items-center justify-center bg-ink-950/40 text-sm text-slate-300">
          地図データを読み込み中…
        </div>
      ) : null}

      {error ? (
        <div className="absolute bottom-4 left-1/2 z-30 -translate-x-1/2 rounded-xl border border-rose-400/40 bg-rose-950/90 px-4 py-2 text-sm text-rose-100">
          {error}
        </div>
      ) : null}
    </main>
  );
}
