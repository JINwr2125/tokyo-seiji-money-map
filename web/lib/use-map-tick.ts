import type { Map as MapLibreMap } from "maplibre-gl";
import { useEffect, useState } from "react";

export function useMapTick(map: MapLibreMap): number {
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let frame = 0;
    const redraw = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        setTick((value) => value + 1);
      });
    };
    map.on("move", redraw);
    map.on("zoom", redraw);
    map.on("pitch", redraw);
    map.on("rotate", redraw);
    map.on("resize", redraw);
    return () => {
      if (frame) cancelAnimationFrame(frame);
      map.off("move", redraw);
      map.off("zoom", redraw);
      map.off("pitch", redraw);
      map.off("rotate", redraw);
      map.off("resize", redraw);
    };
  }, [map]);

  return tick;
}
