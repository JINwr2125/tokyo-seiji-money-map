import type { StyleSpecification } from "maplibre-gl";

export const TOKYO_CENTER: [number, number] = [139.74, 35.675];
export const INITIAL_ZOOM = 12.05;

export const COLOR_STOPS = ["#5ce1ff", "#ffe14a", "#ff2d6b"];

export const DARK_MAP_STYLE: StyleSpecification = {
  version: 8,
  name: "carto-dark",
  light: {
    anchor: "viewport",
    color: "#f8fafc",
    intensity: 0.55,
    position: [1.15, 210, 25],
  },
  sources: {
    "carto-dark": {
      type: "raster" as const,
      tiles: [
        "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
        "https://b.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
        "https://c.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
      ],
      tileSize: 256,
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
    },
  },
  layers: [
    {
      id: "carto-dark",
      type: "raster" as const,
      source: "carto-dark",
    },
  ],
};
