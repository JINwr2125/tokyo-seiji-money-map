"use client";

import type { Map as MapLibreMap, MapMouseEvent } from "maplibre-gl";
import { useEffect, useMemo, useRef } from "react";
import {
  colorForValue,
  CYLINDER_WIDTH_PX,
  cylinderHeight,
  metersToPixels,
  shadeCss,
  toCssColor,
} from "@/lib/cylinders";
import type { DisplayPayee } from "@/lib/types";

type Props = {
  map: MapLibreMap;
  items: DisplayPayee[];
  matchedIds: Set<string>;
  fadeUnmatched: boolean;
  topPayeeIds: string[];
  selectedId: string | null;
  hoveredId: string | null;
  onSelect: (id: string | null) => void;
  onHover: (id: string | null) => void;
};

type PackedPayee = {
  id: string;
  lng: number;
  lat: number;
  amount: number;
  name: string;
  color: string;
  body: string;
  cap: string;
  edge: string;
};

type Hit = {
  id: string;
  left: number;
  right: number;
  top: number;
  bottom: number;
};

const RANK_BADGE: Record<number, (name: string) => string> = {
  1: (name) => `🏆 1位 ${name}`,
  2: () => "🥈 2位",
  3: () => "🥉 3位",
};

function maxCylindersForZoom(zoom: number): number {
  return Math.min(420, Math.round(90 + Math.max(0, zoom - 9) * 40));
}

export function CylinderMarkers({
  map,
  items,
  matchedIds,
  fadeUnmatched,
  topPayeeIds,
  selectedId,
  hoveredId,
  onSelect,
  onHover,
}: Props) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hitsRef = useRef<Hit[]>([]);
  const rafRef = useRef(0);
  const drawRef = useRef<() => void>(() => undefined);
  const hoverRef = useRef(hoveredId);
  const selectedRef = useRef(selectedId);
  const onSelectRef = useRef(onSelect);
  const onHoverRef = useRef(onHover);
  const badgeRefs = useRef<Array<HTMLDivElement | null>>([null, null, null]);

  hoverRef.current = hoveredId;
  selectedRef.current = selectedId;
  onSelectRef.current = onSelect;
  onHoverRef.current = onHover;

  const amounts = useMemo(() => items.map((item) => item.total_amount), [items]);
  const visits = useMemo(() => items.map((item) => item.visit_count), [items]);
  const minAmount = amounts.length ? Math.min(...amounts) : 0;
  const maxAmount = useMemo(() => {
    if (!amounts.length) return 1;
    const sorted = [...amounts].sort((a, b) => a - b);
    return sorted[Math.min(sorted.length - 1, Math.floor((sorted.length - 1) * 0.98))];
  }, [amounts]);
  const minVisits = visits.length ? Math.min(...visits) : 0;
  const maxVisits = visits.length ? Math.max(...visits) : 1;

  const packed = useMemo<PackedPayee[]>(() => {
    return items.map((item) => {
      const color = toCssColor(colorForValue(item.visit_count, minVisits, maxVisits));
      return {
        id: item.feature.properties.id,
        lng: item.feature.geometry.coordinates[0],
        lat: item.feature.geometry.coordinates[1],
        amount: item.total_amount,
        name: item.feature.properties.payee_name,
        color,
        body: shadeCss(color, -0.08),
        cap: shadeCss(color, 0.22),
        edge: shadeCss(color, -0.38),
      };
    });
  }, [items, minVisits, maxVisits]);

  const packedById = useMemo(() => {
    const mapById = new Map<string, PackedPayee>();
    for (const item of packed) mapById.set(item.id, item);
    return mapById;
  }, [packed]);

  const rankById = useMemo(() => {
    const ranks = new Map<string, number>();
    topPayeeIds.slice(0, 3).forEach((id, index) => ranks.set(id, index + 1));
    return ranks;
  }, [topPayeeIds]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return;

    const hitTest = (x: number, y: number): string | null => {
      const hits = hitsRef.current;
      for (let index = hits.length - 1; index >= 0; index -= 1) {
        const hit = hits[index];
        if (x >= hit.left && x <= hit.right && y >= hit.top && y <= hit.bottom) {
          return hit.id;
        }
      }
      return null;
    };

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      const nextW = Math.max(1, Math.round(width * dpr));
      const nextH = Math.max(1, Math.round(height * dpr));
      if (canvas.width !== nextW || canvas.height !== nextH) {
        canvas.width = nextW;
        canvas.height = nextH;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const draw = () => {
      resize();
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      ctx.clearRect(0, 0, width, height);

      const bounds = map.getBounds();
      const west = bounds.getWest() - 0.01;
      const east = bounds.getEast() + 0.01;
      const south = bounds.getSouth() - 0.01;
      const north = bounds.getNorth() + 0.01;
      const zoom = map.getZoom();
      const budget = maxCylindersForZoom(zoom);
      const ppm = metersToPixels(map, (south + north) / 2);
      const selected = selectedRef.current;
      const hovered = hoverRef.current;
      const keep = new Set(topPayeeIds.slice(0, 3));
      if (selected) keep.add(selected);
      if (hovered) keep.add(hovered);

      const inView: PackedPayee[] = [];
      for (const item of packed) {
        if (fadeUnmatched && !matchedIds.has(item.id) && !keep.has(item.id)) continue;
        if (item.lng < west || item.lng > east || item.lat < south || item.lat > north) {
          if (!keep.has(item.id)) continue;
        }
        inView.push(item);
      }

      inView.sort((a, b) => {
        const aKeep = keep.has(a.id) ? 1 : 0;
        const bKeep = keep.has(b.id) ? 1 : 0;
        if (aKeep !== bKeep) return bKeep - aKeep;
        return b.amount - a.amount;
      });
      const chosen = inView.slice(0, Math.max(budget, keep.size));

      const projected = chosen
        .map((item) => {
          const point = map.project([item.lng, item.lat]);
          const h = Math.min(220, Math.max(36, cylinderHeight(item.amount, minAmount, maxAmount) * ppm));
          return { item, point, h };
        })
        .sort((a, b) => a.point.y - b.point.y);

      const hits: Hit[] = [];
      const widthPx = CYLINDER_WIDTH_PX;
      const cap = Math.max(6, widthPx * 0.32);

      for (const { item, point, h } of projected) {
        const unmatched = fadeUnmatched && !matchedIds.has(item.id);
        const emphasized = item.id === selected || item.id === hovered;
        const scale = emphasized ? 1.18 : 1;
        const w = widthPx * scale;
        const bodyH = h * scale;
        const cx = point.x;
        const baseY = point.y;
        const left = cx - w / 2;
        const top = baseY - bodyH;
        const alpha = unmatched ? 0.16 : 1;

        ctx.save();
        ctx.globalAlpha = alpha;
        if (emphasized) {
          ctx.shadowColor = item.color;
          ctx.shadowBlur = 18;
        }
        const gradient = ctx.createLinearGradient(left, 0, left + w, 0);
        gradient.addColorStop(0, item.edge);
        gradient.addColorStop(0.45, item.body);
        gradient.addColorStop(1, item.edge);
        ctx.fillStyle = gradient;
        ctx.beginPath();
        ctx.moveTo(left, top);
        ctx.lineTo(left + w, top);
        ctx.lineTo(left + w, baseY - w / 2);
        ctx.quadraticCurveTo(left + w, baseY, left + w / 2, baseY);
        ctx.quadraticCurveTo(left, baseY, left, baseY - w / 2);
        ctx.closePath();
        ctx.fill();
        ctx.shadowBlur = 0;
        ctx.fillStyle = item.cap;
        ctx.beginPath();
        ctx.ellipse(cx, top, w / 2, cap / 2, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        hits.push({
          id: item.id,
          left,
          right: left + w,
          top: top - cap / 2,
          bottom: baseY,
        });
      }

      hitsRef.current = hits;

      topPayeeIds.slice(0, 3).forEach((id, index) => {
        const node = badgeRefs.current[index];
        const packedItem = packedById.get(id);
        if (!node || !packedItem) {
          if (node) node.style.display = "none";
          return;
        }
        if (fadeUnmatched && !matchedIds.has(id)) {
          node.style.display = "none";
          return;
        }
        const point = map.project([packedItem.lng, packedItem.lat]);
        const h = Math.min(220, Math.max(36, cylinderHeight(packedItem.amount, minAmount, maxAmount) * ppm));
        node.textContent = RANK_BADGE[index + 1](packedItem.name);
        node.style.display = "block";
        node.style.left = `${point.x}px`;
        node.style.top = `${point.y - h - 18}px`;
      });
    };

    const schedule = () => {
      if (rafRef.current) return;
      rafRef.current = requestAnimationFrame(() => {
        rafRef.current = 0;
        draw();
      });
    };

    drawRef.current = draw;

    const onMove = (event: MapMouseEvent) => {
      const id = hitTest(event.point.x, event.point.y);
      map.getCanvas().style.cursor = id ? "pointer" : "";
      if (id !== hoverRef.current) {
        hoverRef.current = id;
        onHoverRef.current(id);
      }
    };

    const onClick = (event: MapMouseEvent) => {
      const id = hitTest(event.point.x, event.point.y);
      onSelectRef.current(id);
    };

    const onMouseOut = () => {
      map.getCanvas().style.cursor = "";
      if (hoverRef.current) {
        hoverRef.current = null;
        onHoverRef.current(null);
      }
    };

    draw();
    map.on("move", schedule);
    map.on("zoom", schedule);
    map.on("pitch", schedule);
    map.on("rotate", schedule);
    map.on("resize", schedule);
    map.on("mousemove", onMove);
    map.on("mouseout", onMouseOut);
    map.on("click", onClick);
    window.addEventListener("resize", schedule);

    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      map.off("move", schedule);
      map.off("zoom", schedule);
      map.off("pitch", schedule);
      map.off("rotate", schedule);
      map.off("resize", schedule);
      map.off("mousemove", onMove);
      map.off("mouseout", onMouseOut);
      map.off("click", onClick);
      window.removeEventListener("resize", schedule);
      map.getCanvas().style.cursor = "";
    };
  }, [
    map,
    packed,
    packedById,
    matchedIds,
    fadeUnmatched,
    topPayeeIds,
    minAmount,
    maxAmount,
  ]);

  useEffect(() => {
    drawRef.current();
  }, [selectedId, hoveredId]);

  return (
    <div className="pointer-events-none absolute inset-0 z-10 overflow-hidden">
      <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
      {[0, 1, 2].map((index) => (
        <div
          key={index}
          ref={(node) => {
            badgeRefs.current[index] = node;
          }}
          className="rank-badge absolute z-10 whitespace-nowrap rounded-full border border-white/20 bg-ink-950/92 px-2 py-0.5 text-[10px] font-semibold text-white shadow-lg"
          style={{ display: "none", transform: "translate(-50%, -100%)" }}
        />
      ))}
    </div>
  );
}
