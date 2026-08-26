import type { Feature, FeatureCollection, Point } from "geojson";

export type ExpenditureItem = {
  date: string;
  amount: number;
  category: string;
  purpose: string;
};

export type PoliticianBreakdown = {
  name: string;
  visit_count: number;
  total_amount: number;
  categories: string[];
  last_date: string;
  items: ExpenditureItem[];
};

export type PayeeProperties = {
  payee_name: string;
  payee_address: string;
  lat: number | null;
  lng: number | null;
  total_amount: number;
  visit_count: number;
  unique_politicians_count: number;
  politicians: PoliticianBreakdown[];
  politicians_label: string;
  category_totals: Record<string, number>;
  first_date: string;
  last_date: string;
  geocode_status: string;
  id: string;
  viz_value: number;
};

export type PayeeFeature = Feature<Point, PayeeProperties>;

export type RawPayeeProperties = Omit<PayeeProperties, "id" | "viz_value">;
export type PayeeCollection = FeatureCollection<Point, RawPayeeProperties> & {
  metadata?: {
    disclaimer?: string;
    generated_at?: string;
    source?: string;
    feature_count?: number;
    located_count?: number;
  };
};

export type CategoryFilter = "all" | "dining" | "lodging" | "other";
export type SizeBy = "total_amount" | "visit_count";
export type RankingMode = "visit_count" | "total_amount";
export type AttentionTag = "print" | "party" | "newspaper" | "parking";

export type Filters = {
  category: CategoryFilter;
  politicianQuery: string;
  minAmount: number;
  attentionTag: AttentionTag | null;
};

export type DisplayPayee = {
  feature: PayeeFeature;
  total_amount: number;
  visit_count: number;
  politicians: PoliticianBreakdown[];
};
