"use client";

import maplibregl, { type Map as MapLibreMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef, useState } from "react";
import { CylinderMarkers } from "@/components/CylinderMarkers";
import { PayeePopup } from "@/components/PayeePopup";
import { INITIAL_BEARING, INITIAL_PITCH } from "@/lib/cylinders";
import { DARK_MAP_STYLE, INITIAL_ZOOM, TOKYO_CENTER } from "@/lib/map-style";
import type { DisplayPayee } from "@/lib/types";

type Props = {
  items: DisplayPayee[];
  matchedIds: Set<string>;
  fadeUnmatched: boolean;
  topPayeeIds: string[];
  selectedId: string | null;
  selectedItem: DisplayPayee | null;
  hoveredId: string | null;
  focusToken: number;
  shareText: string;
  shareUrl: string;
  onSelect: (id: string | null) => void;
  onHover: (id: string | null) => void;
  onSelectPolitician: (name: string) => void;
};

export function MapView({
  items,
  matchedIds,
  fadeUnmatched,
  topPayeeIds,
  selectedId,
  selectedItem,
  hoveredId,
  focusToken,
  shareText,
  shareUrl,
  onSelect,
  onHover,
  onSelectPolitician,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const [mapReady, setMapReady] = useState(false);

  useEffect(() => {
    const node = containerRef.current;
    if (!node || mapRef.current) return;

    const map = new maplibregl.Map({
      container: node,
      style: DARK_MAP_STYLE,
      center: TOKYO_CENTER,
      zoom: INITIAL_ZOOM,
      pitch: INITIAL_PITCH,
      bearing: INITIAL_BEARING,
      minZoom: 9,
      maxZoom: 17,
      minPitch: 38,
      maxPitch: 80,
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "bottom-right");
    mapRef.current = map;

    const resize = () => map.resize();
    const observer = new ResizeObserver(resize);
    observer.observe(node);
    requestAnimationFrame(resize);

    map.on("load", () => {
      map.resize();
      setMapReady(true);
    });

    return () => {
      observer.disconnect();
      setMapReady(false);
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !selectedId || focusToken === 0) return;
    const item = items.find((entry) => entry.feature.properties.id === selectedId);
    if (!item) return;
    const [lng, lat] = item.feature.geometry.coordinates;
    map.flyTo({
      center: [lng, lat],
      zoom: 14.35,
      pitch: 64,
      duration: 1400,
      curve: 1.42,
      speed: 0.85,
      essential: true,
    });
  }, [focusToken, selectedId, items, mapReady]);

  return (
    <div className="map-shell pointer-events-auto absolute inset-0 z-0">
      <div ref={containerRef} className="h-full w-full" />
      {mapReady && mapRef.current ? (
        <>
          <CylinderMarkers
            map={mapRef.current}
            items={items}
            matchedIds={matchedIds}
            fadeUnmatched={fadeUnmatched}
            topPayeeIds={topPayeeIds}
            selectedId={selectedId}
            hoveredId={hoveredId}
            onSelect={onSelect}
            onHover={onHover}
          />
          {selectedItem ? (
            <PayeePopup
              map={mapRef.current}
              item={selectedItem}
              shareText={shareText}
              shareUrl={shareUrl}
              onSelectPolitician={onSelectPolitician}
            />
          ) : null}
        </>
      ) : null}
    </div>
  );
}
