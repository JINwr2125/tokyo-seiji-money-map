import { attentionTagLabel } from "./attention-tags";
import type { DisplayPayee, Filters } from "./types";

export const SHARE_HASHTAGS = "#政治資金マップ #東京都議会";

export function formatManYen(amount: number): string {
  if (amount >= 10000) {
    const man = Math.round((amount / 10000) * 10) / 10;
    return Number.isInteger(man) ? `${man}万円` : `${man.toFixed(1)}万円`;
  }
  return `${amount.toLocaleString("ja-JP")}円`;
}

export function sortByAmount(items: DisplayPayee[]): DisplayPayee[] {
  return [...items].sort(
    (a, b) => b.total_amount - a.total_amount || b.visit_count - a.visit_count,
  );
}

export function buildShareText(options: {
  allItems: DisplayPayee[];
  filtered: DisplayPayee[];
  filters: Filters;
  selected: DisplayPayee | null;
}): string {
  const { allItems, filtered, filters, selected } = options;
  const rankedAll = sortByAmount(allItems);
  const rankedFiltered = sortByAmount(filtered);
  const top = rankedFiltered[0] ?? rankedAll[0];

  let body: string;

  if (selected) {
    const name = selected.feature.properties.payee_name;
    const amount = formatManYen(selected.total_amount);
    const isOverallTop = rankedAll[0]?.feature.properties.id === selected.feature.properties.id;
    body = isOverallTop
      ? `都議会議員が一番お金を使っている場所は『${name}（総額${amount}）』でした！`
      : `都議の政治資金、『${name}』に総額${amount}（${selected.visit_count}回）使われていました！`;
  } else if (filters.politicianQuery.trim() && rankedFiltered[0]) {
    const politician = rankedFiltered[0].politicians[0]?.name ?? filters.politicianQuery.trim();
    const name = rankedFiltered[0].feature.properties.payee_name;
    body = `${politician}議員の政治資金、一番使っている場所は『${name}（総額${formatManYen(rankedFiltered[0].total_amount)}）』でした！`;
  } else if (filters.attentionTag && top) {
    const label = attentionTagLabel(filters.attentionTag);
    body = `都議の政治資金「${label}」をチェック。一番多いのは『${top.feature.properties.payee_name}（総額${formatManYen(top.total_amount)}）』でした！`;
  } else if (top) {
    body = `都議会議員が一番お金を使っている場所は『${top.feature.properties.payee_name}（総額${formatManYen(top.total_amount)}）』でした！`;
  } else {
    body = "東京都議会議員の政治資金の使途を、地図で見てみよう。";
  }

  return `${body}\n${SHARE_HASHTAGS}`;
}

export function sharePageUrl(filters: Filters, payeeName: string | null): string {
  const origin = typeof window !== "undefined" ? window.location.origin : "";
  const path = typeof window !== "undefined" ? window.location.pathname : "/";
  const params = new URLSearchParams();
  if (filters.politicianQuery.trim()) params.set("q", filters.politicianQuery.trim());
  if (filters.attentionTag) params.set("tag", filters.attentionTag);
  if (filters.category !== "all") params.set("cat", filters.category);
  if (filters.minAmount > 0) params.set("min", String(filters.minAmount));
  if (payeeName) params.set("payee", payeeName);
  const query = params.toString();
  return query ? `${origin}${path}?${query}` : `${origin}${path}`;
}

export function twitterIntentUrl(text: string, url: string): string {
  const intent = new URL("https://twitter.com/intent/tweet");
  intent.searchParams.set("text", text);
  intent.searchParams.set("url", url);
  return intent.toString();
}

export function openXShare(text: string, url: string): void {
  window.open(twitterIntentUrl(text, url), "_blank", "noopener,noreferrer");
}
