import { matchesAttentionTag } from "./attention-tags";
import type {
  CategoryFilter,
  DisplayPayee,
  Filters,
  PayeeCollection,
  PayeeFeature,
  PoliticianBreakdown,
} from "./types";

const DINING = new Set(["会食代"]);
const LODGING = new Set(["宿泊費"]);

export function payeeId(name: string, address: string): string {
  return `${name}::${address}`;
}

export function normalizePayeeCollection(raw: PayeeCollection): PayeeFeature[] {
  return raw.features
    .filter((feature) => feature.geometry?.type === "Point")
    .map((feature) => {
      const id = payeeId(feature.properties.payee_name, feature.properties.payee_address);
      return {
        ...feature,
        id,
        properties: {
          ...feature.properties,
          id,
          viz_value: feature.properties.total_amount,
        },
      };
    });
}

export function matchesCategory(category: string, filter: CategoryFilter): boolean {
  if (filter === "all") return true;
  if (filter === "dining") return DINING.has(category);
  if (filter === "lodging") return LODGING.has(category);
  return !DINING.has(category) && !LODGING.has(category);
}

function normalizeName(value: string): string {
  return value.replace(/\s+/g, "").toLowerCase();
}

export function applyFilters(features: PayeeFeature[], filters: Filters): DisplayPayee[] {
  const query = normalizeName(filters.politicianQuery);

  return features.flatMap((feature) => {
    const politicians: PoliticianBreakdown[] = [];

    for (const person of feature.properties.politicians) {
      if (query && !normalizeName(person.name).includes(query)) continue;
      const items = person.items.filter((item) =>
        matchesCategory(item.category, filters.category),
      );
      if (items.length === 0) continue;
      politicians.push({
        ...person,
        items,
        visit_count: items.length,
        total_amount: items.reduce((sum, item) => sum + item.amount, 0),
        categories: [...new Set(items.map((item) => item.category))],
      });
    }

    if (politicians.length === 0) return [];
    if (filters.attentionTag && !matchesAttentionTag(feature, filters.attentionTag)) return [];

    politicians.sort((a, b) => b.total_amount - a.total_amount || a.name.localeCompare(b.name, "ja"));
    const total_amount = politicians.reduce((sum, person) => sum + person.total_amount, 0);
    const visit_count = politicians.reduce((sum, person) => sum + person.visit_count, 0);
    if (total_amount < filters.minAmount) return [];

    return [{ feature, total_amount, visit_count, politicians }];
  });
}

export function uniquePoliticians(features: PayeeFeature[]): string[] {
  const names = new Set<string>();
  for (const feature of features) {
    for (const person of feature.properties.politicians) {
      names.add(person.name);
    }
  }
  return [...names].sort((a, b) => a.localeCompare(b, "ja"));
}

export function maxAmount(features: PayeeFeature[]): number {
  const amounts = features.map((feature) => feature.properties.total_amount).sort((a, b) => a - b);
  if (amounts.length === 0) return 0;
  const index = Math.min(amounts.length - 1, Math.floor((amounts.length - 1) * 0.98));
  return Math.max(amounts[index], 1);
}

export function formatYen(amount: number): string {
  return `${amount.toLocaleString("ja-JP")}円`;
}

export function toDisplayPayees(features: PayeeFeature[]): DisplayPayee[] {
  return features.map((feature) => ({
    feature,
    total_amount: feature.properties.total_amount,
    visit_count: feature.properties.visit_count,
    politicians: feature.properties.politicians,
  }));
}

export function isFilterActive(filters: Filters): boolean {
  return (
    filters.category !== "all" ||
    filters.politicianQuery.trim() !== "" ||
    filters.minAmount > 0 ||
    filters.attentionTag !== null
  );
}
