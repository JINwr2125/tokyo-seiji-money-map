import type { Map as MapLibreMap } from "maplibre-gl";
import { COLOR_STOPS } from "./map-style";

/** 画面上で円柱として見えるよう、実スケールより強調する。高さは支出額に比例。 */
export const HEIGHT_BASE_METERS = 1800;
export const HEIGHT_RANGE_METERS = 5200;
export const CYLINDER_WIDTH_PX = 18;

export const INITIAL_PITCH = 62;
export const INITIAL_BEARING = -28;

export function cylinderHeight(amount: number, minAmount: number, maxAmount: number): number {
  if (!(maxAmount > minAmount)) return HEIGHT_BASE_METERS + HEIGHT_RANGE_METERS / 2;
  const t = Math.max(0, Math.min(1, (amount - minAmount) / (maxAmount - minAmount)));
  return HEIGHT_BASE_METERS + t * HEIGHT_RANGE_METERS;
}

export function metersToPixels(map: MapLibreMap, lat: number): number {
  const metersPerPixel =
    (156543.03392 * Math.cos((lat * Math.PI) / 180)) / 2 ** map.getZoom();
  return 1 / Math.max(metersPerPixel, 0.001);
}

export function toCssColor(value: number): string {
  return `#${value.toString(16).padStart(6, "0")}`;
}

function hexToRgb(hex: string): [number, number, number] {
  const value = hex.replace("#", "");
  return [
    parseInt(value.slice(0, 2), 16),
    parseInt(value.slice(2, 4), 16),
    parseInt(value.slice(4, 6), 16),
  ];
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

export function colorForValue(value: number, min: number, max: number): number {
  if (!(max > min)) {
    const [r, g, b] = hexToRgb(COLOR_STOPS[Math.floor(COLOR_STOPS.length / 2)]);
    return (r << 16) + (g << 8) + b;
  }
  const t = Math.max(0, Math.min(1, (value - min) / (max - min)));
  const scaled = t * (COLOR_STOPS.length - 1);
  const index = Math.min(COLOR_STOPS.length - 2, Math.floor(scaled));
  const local = scaled - index;
  const [r1, g1, b1] = hexToRgb(COLOR_STOPS[index]);
  const [r2, g2, b2] = hexToRgb(COLOR_STOPS[index + 1]);
  const r = Math.round(lerp(r1, r2, local));
  const g = Math.round(lerp(g1, g2, local));
  const b = Math.round(lerp(b1, b2, local));
  return (r << 16) + (g << 8) + b;
}

export function shadeCss(hex: string, amount: number): string {
  const [r, g, b] = hexToRgb(hex);
  const mix = (channel: number) =>
    Math.max(
      0,
      Math.min(255, Math.round(channel + (amount > 0 ? (255 - channel) * amount : channel * amount))),
    );
  return `rgb(${mix(r)}, ${mix(g)}, ${mix(b)})`;
}
