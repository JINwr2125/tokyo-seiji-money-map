import type { AttentionTag, PayeeFeature } from "./types";

export const ATTENTION_TAGS: {
  id: AttentionTag;
  emoji: string;
  label: string;
  keywords: string[];
}[] = [
  {
    id: "print",
    emoji: "🖨️",
    label: "印刷・広報物",
    keywords: ["印刷", "プリント", "オフセット"],
  },
  {
    id: "party",
    emoji: "🎉",
    label: "政治資金パーティー",
    keywords: ["パーティー", "パーティ"],
  },
  {
    id: "newspaper",
    emoji: "📰",
    label: "新聞広告",
    keywords: ["新聞", "読売", "朝日新聞", "毎日新聞", "産経", "東京新聞"],
  },
  {
    id: "parking",
    emoji: "🅿️",
    label: "駐車場",
    keywords: ["駐車場", "パーキング"],
  },
];

export function attentionTagLabel(tag: AttentionTag): string {
  const found = ATTENTION_TAGS.find((item) => item.id === tag);
  return found ? `${found.emoji} ${found.label}` : tag;
}

export function matchesAttentionTag(feature: PayeeFeature, tag: AttentionTag): boolean {
  const spec = ATTENTION_TAGS.find((item) => item.id === tag);
  if (!spec) return true;
  const haystack = [
    feature.properties.payee_name,
    feature.properties.payee_address,
    ...Object.keys(feature.properties.category_totals ?? {}),
    ...feature.properties.politicians.flatMap((person) =>
      person.items.map((item) => `${item.category} ${item.purpose}`),
    ),
  ].join(" ");
  return spec.keywords.some((keyword) => haystack.includes(keyword));
}
