import type { PayeeFeature } from "./types";

export type PoliticianPayee = {
  id: string;
  name: string;
  address: string;
  amount: number;
  visits: number;
};

export type CategoryShare = {
  category: string;
  amount: number;
  ratio: number;
};

export type PoliticianProfile = {
  name: string;
  total_amount: number;
  visit_count: number;
  payee_count: number;
  topPayees: PoliticianPayee[];
  categories: CategoryShare[];
};

function normalizeName(value: string): string {
  return value.replace(/\s+/g, "").toLowerCase();
}

export function resolvePoliticianName(features: PayeeFeature[], query: string): string | null {
  const needle = normalizeName(query);
  if (!needle) return null;
  const names = new Set<string>();
  for (const feature of features) {
    for (const person of feature.properties.politicians) {
      names.add(person.name);
    }
  }
  const list = [...names];
  const exact = list.find((name) => normalizeName(name) === needle);
  if (exact) return exact;
  const partial = list.filter((name) => normalizeName(name).includes(needle));
  return partial.length === 1 ? partial[0] : partial[0] ?? null;
}

export function buildPoliticianProfile(
  features: PayeeFeature[],
  name: string,
): PoliticianProfile | null {
  const resolved = resolvePoliticianName(features, name);
  if (!resolved) return null;
  const key = normalizeName(resolved);
  const payees: PoliticianPayee[] = [];
  const categoryMap = new Map<string, number>();
  let total = 0;
  let visits = 0;

  for (const feature of features) {
    const person = feature.properties.politicians.find((entry) => normalizeName(entry.name) === key);
    if (!person) continue;
    payees.push({
      id: feature.properties.id,
      name: feature.properties.payee_name,
      address: feature.properties.payee_address,
      amount: person.total_amount,
      visits: person.visit_count,
    });
    for (const item of person.items) {
      categoryMap.set(item.category, (categoryMap.get(item.category) ?? 0) + item.amount);
      total += item.amount;
      visits += 1;
    }
  }

  if (payees.length === 0) return null;

  payees.sort((a, b) => b.amount - a.amount || a.name.localeCompare(b.name, "ja"));
  const categories = [...categoryMap.entries()]
    .map(([category, amount]) => ({
      category,
      amount,
      ratio: total > 0 ? amount / total : 0,
    }))
    .sort((a, b) => b.amount - a.amount);

  return {
    name: resolved,
    total_amount: total,
    visit_count: visits,
    payee_count: payees.length,
    topPayees: payees.slice(0, 3),
    categories,
  };
}
