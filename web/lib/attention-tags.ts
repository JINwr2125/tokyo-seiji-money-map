import type { AttentionTag, PayeeFeature } from "./types";

export const ATTENTION_TAGS: {
  id: AttentionTag;
  emoji: string;
  label: string;
  keywords: string[];
}[] = [
  {
    id: "sushi",
    emoji: "🍣",
    label: "高級寿司・割烹",
    keywords: ["寿司", "鮨", "久兵衛", "なだ万", "吉兆", "菊乃井", "割烹", "會舘", "会舘"],
  },
  {
    id: "hotel",
    emoji: "🏨",
    label: "高級ホテル",
    keywords: ["ホテル", "ヒルトン", "リッツ", "帝国", "椿山荘", "オータニ"],
  },
  {
    id: "yakiniku",
    emoji: "🥩",
    label: "焼肉・ステーキ",
    keywords: ["焼肉", "焼き肉", "ステーキ", "叙々苑"],
  },
  {
    id: "taxi",
    emoji: "🚕",
    label: "タクシー・交通",
    keywords: ["タクシー", "交通", "ハイヤー", "国際自動車"],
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
