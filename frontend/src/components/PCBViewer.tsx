import React, { useRef, useEffect, useState, useCallback } from "react";
import type {
  GeometryData,
  BoardVisibilityState,
  SelectedBoardObject,
} from "../types";
import { ZoomIn, ZoomOut, Maximize2, Crosshair } from "lucide-react";
import { useTheme } from "../context/ThemeContext";

interface PCBViewerProps {
  geometry: GeometryData;
  title?: string;
  badge?: string;
  badgeTone?: "champagne" | "lime" | "danger" | "neutral";
  compact?: boolean;
  visibility?: BoardVisibilityState;
  selectedObject?: SelectedBoardObject | null;
  onSelectObject?: (obj: SelectedBoardObject | null) => void;
  theme?: "dark" | "light";
  hideHeader?: boolean;
  highlightedNet?: string | null;
  onSelectNet?: (netName: string | null) => void;
  onToggleLayer?: (layer: string) => void;
}

const LAYER_COLORS_DARK: Record<string, string> = {
  "F.Cu": "#D97742",
  "B.Cu": "#4E8A7E",
  "In1.Cu": "#B7A477",
  "In2.Cu": "#7C6FA6",
};

const LAYER_COLORS_LIGHT: Record<string, string> = {
  "F.Cu": "#DC2626",
  "B.Cu": "#2563EB",
  "In1.Cu": "#16A34A",
  "In2.Cu": "#F97316",
};

export const PCBViewer: React.FC<PCBViewerProps> = ({
  geometry,
  title = "PCB LAYOUT",
  badge,
  badgeTone = "neutral",
  compact = false,
  visibility,
  selectedObject,
  onSelectObject,
  theme: themeProp,
  hideHeader: _hideHeader = false,
  highlightedNet = null,
  onSelectNet,
  onToggleLayer,
}) => {
  const { theme: globalTheme } = useTheme();
  const activeTheme = themeProp ?? globalTheme;
  const isLight = activeTheme === "light";
  const LAYER_COLORS = isLight ? LAYER_COLORS_LIGHT : LAYER_COLORS_DARK;
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const [canvasSize, setCanvasSize] = useState<{ width: number; height: number }>({
    width: 900,
    height: compact ? 380 : 560,
  });

  // Transform state: pan offset and zoom scale (px per mm)
  const [scale, setScale] = useState<number>(10);
  const [offset, setOffset] = useState<{ x: number; y: number }>({ x: 60, y: 60 });
  const [hoveredNet, setHoveredNet] = useState<string | null>(null);
  const [hoveredTooltip, setHoveredTooltip] = useState<{
    netName: string;
    objType: string;
    ref?: string;
    pad?: string;
    layer?: string;
    x: number;
    y: number;
  } | null>(null);

  const netIdToName = React.useMemo(() => {
    const m = new Map<number, string>();
    for (const fp of geometry.footprints || []) {
      for (const p of fp.pads || []) {
        if (p.net_id > 0 && p.net_name) {
          m.set(p.net_id, p.net_name);
        }
      }
    }
    return m;
  }, [geometry.footprints]);

  const activeHighlightNet = highlightedNet || hoveredNet;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onSelectNet?.(null);
        onSelectObject?.(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onSelectNet, onSelectObject]);
  const [isDragging, setIsDragging] = useState<boolean>(false);
  const [dragStart, setDragStart] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [cursorMm, setCursorMm] = useState<{ x: number; y: number } | null>(null);

  // Layer visibility toggles (dynamic map for any copper layer + object toggles)
  const [hiddenLayers, setHiddenLayers] = useState<Record<string, boolean>>({});
  const [showRatsnest, setShowRatsnest] = useState<boolean>(true);
  const [showPads, setShowPads] = useState<boolean>(true);
  const [showLabels, setShowLabels] = useState<boolean>(true);
  const [showDRC, setShowDRC] = useState<boolean>(true);

  // Observe container size for crisp responsive rendering
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.max(320, Math.floor(entry.contentRect.width));
        const h = Math.max(compact ? 300 : 420, Math.floor(entry.contentRect.height));
        setCanvasSize({ width: w, height: h });
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [compact]);

  const fitToBoard = useCallback(() => {
    if (!geometry) return;
    const b = geometry.boundary;
    const bw = Math.max(10, b.width || 50);
    const bh = Math.max(10, b.height || 30);
    const pad = 80;
    const fitScale = Math.min(
      (canvasSize.width - pad) / bw,
      (canvasSize.height - pad) / bh
    );
    const clampedScale = Math.max(3, Math.min(40, fitScale));
    setScale(clampedScale);
    setOffset({
      x: (canvasSize.width - bw * clampedScale) / 2 - (b.min_x || 0) * clampedScale,
      y: (canvasSize.height - bh * clampedScale) / 2 - (b.min_y || 0) * clampedScale,
    });
  }, [geometry, canvasSize.width, canvasSize.height]);

  const hasAutoFitRef = useRef<string | null>(null);
  useEffect(() => {
    if (!geometry) return;
    const key = `${geometry.boundary?.min_x}_${geometry.boundary?.min_y}_${geometry.boundary?.width}_${geometry.boundary?.height}`;
    if (hasAutoFitRef.current !== key) {
      hasAutoFitRef.current = key;
      fitToBoard();
    }
  }, [geometry, fitToBoard]);

  // Main Canvas Render Loop
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !geometry) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    canvas.width = canvasSize.width * dpr;
    canvas.height = canvasSize.height * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const w = canvasSize.width;
    const h = canvasSize.height;

    // 0. Canvas background
    ctx.fillStyle = isLight ? "#E8EDF2" : "#101820";
    ctx.fillRect(0, 0, w, h);

    // Subtle technical millimeter grid
    const gridVisible = visibility?.guides?.grid !== undefined ? visibility.guides.grid : true;
    if (gridVisible) {
      ctx.save();
      const minorStep = Math.max(12, 5 * scale);
      ctx.strokeStyle = isLight ? "rgba(20, 45, 78, 0.08)" : "rgba(148, 163, 184, 0.08)";
      ctx.lineWidth = 1;
      for (let x = ((offset.x % minorStep) + minorStep) % minorStep; x < w; x += minorStep) {
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, h);
        ctx.stroke();
      }
      for (let y = ((offset.y % minorStep) + minorStep) % minorStep; y < h; y += minorStep) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }

      const majorStep = minorStep * 5;
      ctx.strokeStyle = "#21231E";
      for (let x = ((offset.x % majorStep) + majorStep) % majorStep; x < w; x += majorStep) {
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, h);
        ctx.stroke();
      }
      for (let y = ((offset.y % majorStep) + majorStep) % majorStep; y < h; y += majorStep) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }
      ctx.restore();
    }

    const toX = (mmX: number) => offset.x + mmX * scale;
    const toY = (mmY: number) => offset.y + mmY * scale;

    // 1. Board Substrate (FR4 Green Solder Mask) & Edge.Cuts
    const b = geometry.boundary;
    const outlinesVisible = visibility?.objects?.outlines !== undefined ? visibility.objects.outlines : true;
    const rulersVisible = visibility?.guides?.rulers !== undefined ? visibility.guides.rulers : true;
    if (b.width > 0 && b.height > 0) {
      ctx.save();
      const bx = toX(b.min_x);
      const by = toY(b.min_y);
      const bw = b.width * scale;
      const bh = b.height * scale;

      // Subtle substrate shadow
      ctx.fillStyle = "rgba(0, 0, 0, 0.45)";
      ctx.fillRect(bx + 4, by + 6, bw, bh);

      // Realistic deep green solder mask
      ctx.fillStyle = "#14261C";
      ctx.fillRect(bx, by, bw, bh);

      // Edge.Cuts brushed champagne outline
      if (outlinesVisible) {
        ctx.strokeStyle = "#B7A477";
        ctx.lineWidth = 1.5;
        ctx.strokeRect(bx, by, bw, bh);
      }

      // Technical dimension callouts (Rulers guide)
      if (rulersVisible) {
        ctx.fillStyle = "#A6A69A";
        ctx.font = '500 10px "JetBrains Mono", monospace';
        ctx.textAlign = "center";
        ctx.fillText(`${b.width.toFixed(1)} mm`, bx + bw / 2, by - 8);
        ctx.save();
        ctx.translate(bx - 10, by + bh / 2);
        ctx.rotate(-Math.PI / 2);
        ctx.fillText(`${b.height.toFixed(1)} mm`, 0, 0);
        ctx.restore();
      }
      ctx.restore();
    }

    // 1.5. Copper Zones / Planes (Planes toggle + Opacity slider)
    const planesVisible = visibility ? visibility.objects.planes : true;
    const planesOpacity = visibility?.planes_opacity ?? 0.8;
    if (planesVisible && geometry.zones && geometry.zones.length > 0) {
      ctx.save();
      geometry.zones.forEach((z) => {
        (z.polygons ?? []).forEach((poly) => {
          const layerVisible = visibility
            ? visibility.layers[poly.layer] !== false
            : !hiddenLayers[poly.layer];
          if (!layerVisible || poly.points.length < 3) return;
          ctx.save();
          const zonePalette = ["#DC2626", "#2563EB", "#16A34A", "#F97316", "#A855F7", "#0EA5E9"];
          const lyrIdx = (geometry.layers || []).indexOf(poly.layer);
          ctx.globalAlpha = (poly.layer === (geometry.layers?.[0] || "F.Cu") ? 0.35 : 0.25) * planesOpacity;
          ctx.fillStyle = LAYER_COLORS[poly.layer] || zonePalette[(lyrIdx >= 0 ? lyrIdx : 0) % zonePalette.length];
          ctx.beginPath();
          ctx.moveTo(toX(poly.points[0][0]), toY(poly.points[0][1]));
          for (let pi = 1; pi < poly.points.length; pi++) {
            ctx.lineTo(toX(poly.points[pi][0]), toY(poly.points[pi][1]));
          }
          ctx.closePath();
          ctx.fill();
          ctx.restore();
        });
      });
      ctx.restore();
    }

    // 1.5. Draw Filled Copper Zones
    const zones = (geometry as any).zones as Array<any> | undefined;
    if (zones && zones.length > 0) {
      ctx.save();
      for (const z of zones) {
        if (z.is_keepout) continue;
        const zLayer = z.layer || "F.Cu";
        const layerVisible = visibility ? visibility.layers[zLayer] !== false : true;
        if (!layerVisible) continue;
        const isNetMatch = Boolean(activeHighlightNet && z.net_name === activeHighlightNet);
        ctx.globalAlpha = activeHighlightNet ? (isNetMatch ? 0.35 : 0.06) : 0.18;
        ctx.fillStyle = zLayer === "B.Cu" ? "#3B82F6" : "#D4AF37";
        ctx.strokeStyle = zLayer === "B.Cu" ? "rgba(59, 130, 246, 0.45)" : "rgba(212, 175, 55, 0.45)";
        ctx.lineWidth = 0.8;
        for (const poly of z.filled_polygons || []) {
          const pts = poly.points || [];
          if (pts.length < 3) continue;
          ctx.beginPath();
          ctx.moveTo(toX(pts[0].x), toY(pts[0].y));
          for (let i = 1; i < pts.length; i++) {
            ctx.lineTo(toX(pts[i].x), toY(pts[i].y));
          }
          ctx.closePath();
          for (const hole of poly.holes || []) {
            if (hole.length < 3) continue;
            ctx.moveTo(toX(hole[0].x), toY(hole[0].y));
            for (let i = 1; i < hole.length; i++) {
              ctx.lineTo(toX(hole[i].x), toY(hole[i].y));
            }
            ctx.closePath();
          }
          ctx.fill("evenodd");
          ctx.stroke();
        }
      }
      ctx.restore();
    }

    // 2. Draw Copper Tracks across all visible layers
    const wiresVisible = visibility ? visibility.objects.wires : true;
    if (wiresVisible && geometry.tracks) {
      ctx.save();
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      geometry.tracks.forEach((t, idx) => {
        const layerVisible = visibility
          ? visibility.layers[t.layer] !== false
          : !hiddenLayers[t.layer];
        if (!layerVisible) return;

        const isSelected =
          selectedObject?.type === "track" && selectedObject.index === idx;
        const tNetName = netIdToName.get(t.net_id) || null;
        const isNetMatch = Boolean(activeHighlightNet && tNetName === activeHighlightNet);
        ctx.globalAlpha = activeHighlightNet ? (isNetMatch ? 1.0 : 0.22) : 1.0;
        ctx.strokeStyle = isNetMatch
          ? "#FACC15"
          : isSelected
          ? "#C7E66B"
          : LAYER_COLORS[t.layer] || "#B7A477";
        ctx.lineWidth = Math.max(1.5, t.width * scale) + (isNetMatch || isSelected ? 2 : 0);
        ctx.beginPath();
        ctx.moveTo(toX(t.x1), toY(t.y1));
        ctx.lineTo(toX(t.x2), toY(t.y2));
        ctx.stroke();
      });
      ctx.restore();
    }

    // 3. Vias (Champagne annular ring + obsidian drill)
    const viasVisible = visibility ? visibility.objects.vias : true;
    if (viasVisible && geometry.vias) {
      ctx.save();
      geometry.vias.forEach((v, idx) => {
        const vx = toX(v.x);
        const vy = toY(v.y);
        const vr = Math.max(2.5, (v.size / 2) * scale);
        const dr = Math.max(1.2, (v.drill / 2) * scale);
        const isSelected =
          selectedObject?.type === "via" && selectedObject.index === idx;
        const vNetName = netIdToName.get(v.net_id) || null;
        const isNetMatch = Boolean(activeHighlightNet && vNetName === activeHighlightNet);
        ctx.globalAlpha = activeHighlightNet ? (isNetMatch ? 1.0 : 0.22) : 1.0;

        ctx.fillStyle = isNetMatch ? "#FACC15" : isSelected ? "#C7E66B" : isLight ? "#D97706" : "#B7A477";
        ctx.beginPath();
        ctx.arc(vx, vy, vr + (isNetMatch || isSelected ? 2 : 0), 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#111210";
        ctx.beginPath();
        ctx.arc(vx, vy, dr, 0, Math.PI * 2);
        ctx.fill();
      });
      ctx.restore();
    }

    // 3.5. Keepouts (Keepout Zones & Specific Keepout Filters)
    const keepoutsMaster = visibility?.objects?.keepouts !== undefined ? visibility.objects.keepouts : true;
    const wireKeepouts = visibility?.objects?.wire_keepouts !== undefined ? visibility.objects.wire_keepouts : true;
    const viaKeepouts = visibility?.objects?.via_keepouts !== undefined ? visibility.objects.via_keepouts : true;
    const placementKeepouts = visibility?.objects?.placement_keepouts !== undefined ? visibility.objects.placement_keepouts : true;

    if (keepoutsMaster && geometry.keepouts && geometry.keepouts.length > 0) {
      ctx.save();
      geometry.keepouts.forEach((ko) => {
        const rules = ko.keepout_rules || {};
        const isWireKo = rules.tracks_allowed === false;
        const isViaKo = rules.vias_allowed === false;
        const isPlacementKo = rules.footprints_allowed === false;

        // If specific rule matches and that filter is disabled, skip
        if (isWireKo && !wireKeepouts) return;
        if (isViaKo && !viaKeepouts) return;
        if (isPlacementKo && !placementKeepouts) return;

        if (ko.outline && ko.outline.length >= 3) {
          ctx.save();
          ctx.strokeStyle = "rgba(239, 68, 68, 0.85)";
          ctx.fillStyle = "rgba(239, 68, 68, 0.12)";
          ctx.lineWidth = 1.5;
          ctx.setLineDash([5, 3]);

          ctx.beginPath();
          ctx.moveTo(toX(ko.outline[0][0]), toY(ko.outline[0][1]));
          for (let oi = 1; oi < ko.outline.length; oi++) {
            ctx.lineTo(toX(ko.outline[oi][0]), toY(ko.outline[oi][1]));
          }
          ctx.closePath();
          ctx.fill();
          ctx.stroke();

          // Draw diagonal hazard stripes
          ctx.clip();
          ctx.strokeStyle = "rgba(239, 68, 68, 0.25)";
          ctx.setLineDash([]);
          ctx.lineWidth = 1;
          const minPtX = Math.min(...ko.outline.map((p) => p[0]));
          const maxPtX = Math.max(...ko.outline.map((p) => p[0]));
          const minPtY = Math.min(...ko.outline.map((p) => p[1]));
          const maxPtY = Math.max(...ko.outline.map((p) => p[1]));
          for (let sx = toX(minPtX) - 100; sx < toX(maxPtX) + 100; sx += 12) {
            ctx.beginPath();
            ctx.moveTo(sx, toY(minPtY));
            ctx.lineTo(sx + 100, toY(maxPtY));
            ctx.stroke();
          }
          ctx.restore();
        }
      });
      ctx.restore();
    }

    // 4. Unrouted Ratsnest / Ratlines
    const airwiresVisible =
      visibility?.guides?.ratlines !== undefined
        ? visibility.guides.ratlines
        : visibility
        ? visibility.objects.airwires
        : showRatsnest;
    if (airwiresVisible && geometry.ratsnest) {
      ctx.save();
      ctx.strokeStyle = "rgba(199, 230, 107, 0.55)";
      ctx.lineWidth = 1.1;
      ctx.setLineDash([4, 4]);
      for (const r of geometry.ratsnest) {
        ctx.beginPath();
        ctx.moveTo(toX(r.from.x), toY(r.from.y));
        ctx.lineTo(toX(r.to.x), toY(r.to.y));
        ctx.stroke();
      }
      ctx.restore();
    }

    // 5. Footprints & ENIG Gold Pads
    const pinsVisible = visibility ? visibility.objects.pins : showPads;
    const titlesVisible = visibility?.objects?.titles !== undefined ? visibility.objects.titles : showLabels;
    if (geometry.footprints) {
      ctx.save();
      for (const fp of geometry.footprints) {
        const graphics = (fp as any).graphics as Array<any> | undefined;
        if (graphics && graphics.length > 0) {
          ctx.save();
          ctx.globalAlpha = activeHighlightNet ? 0.35 : 0.85;
          for (const g of graphics) {
            const gLayer = g.layer || "";
            const isSilk = gLayer.includes("Silk");
            const isCrtYd = gLayer.includes("CrtYd");
            ctx.strokeStyle = isSilk ? "#E5E7EB" : isCrtYd ? "rgba(148, 163, 184, 0.45)" : "rgba(212, 175, 55, 0.4)";
            ctx.lineWidth = Math.max(0.75, (g.width || 0.12) * scale * 0.6);
            if (g.type === "fp_line" && g.start && g.end) {
              ctx.beginPath();
              ctx.moveTo(toX(g.start.x), toY(g.start.y));
              ctx.lineTo(toX(g.end.x), toY(g.end.y));
              ctx.stroke();
            } else if (g.type === "fp_rect" && g.start && g.end) {
              const x1 = toX(g.start.x);
              const y1 = toY(g.start.y);
              const x2 = toX(g.end.x);
              const y2 = toY(g.end.y);
              ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1));
            } else if (g.type === "fp_circle" && g.center && g.end) {
              const cx = toX(g.center.x);
              const cy = toY(g.center.y);
              const r = Math.hypot(toX(g.end.x) - cx, toY(g.end.y) - cy);
              ctx.beginPath();
              ctx.arc(cx, cy, r, 0, Math.PI * 2);
              ctx.stroke();
            }
          }
          ctx.restore();
        }

        if (titlesVisible && fp.ref) {
          ctx.fillStyle = "#F1EFE7";
          ctx.font = '500 10px "JetBrains Mono", monospace';
          ctx.fillText(fp.ref, toX(fp.x) - 10, toY(fp.y) - 12);
        }

        if (pinsVisible && fp.pads) {
          for (const p of fp.pads) {
            const px = toX(p.x);
            const py = toY(p.y);
            const pw = Math.max(4, p.width * scale);
            const ph = Math.max(4, p.height * scale);
            const isSelected =
              selectedObject?.type === "pad" &&
              selectedObject.ref === fp.ref &&
              selectedObject.padId === p.id;

            const isNetMatch = Boolean(activeHighlightNet && p.net_name === activeHighlightNet);
            ctx.globalAlpha = activeHighlightNet ? (isNetMatch ? 1.0 : 0.22) : 1.0;
            ctx.fillStyle = p.net_id > 0 ? "#D4AF37" : "#6E6D64";
            ctx.strokeStyle = isNetMatch ? "#FACC15" : isSelected ? "#C7E66B" : "#111210";
            ctx.lineWidth = isNetMatch ? 2.5 : isSelected ? 2 : 0.75;

            if (p.shape === "circle" || p.shape === "round") {
              const r = pw / 2;
              ctx.beginPath();
              ctx.arc(px, py, r, 0, Math.PI * 2);
              ctx.fill();
              ctx.stroke();
            } else {
              const rotDeg = (p as any).rotation ?? fp.rotation ?? 0;
              if (rotDeg) {
                ctx.save();
                ctx.translate(px, py);
                ctx.rotate((-rotDeg * Math.PI) / 180);
                ctx.fillRect(-pw / 2, -ph / 2, pw, ph);
                ctx.strokeRect(-pw / 2, -ph / 2, pw, ph);
                ctx.restore();
              } else {
                ctx.fillRect(px - pw / 2, py - ph / 2, pw, ph);
                ctx.strokeRect(px - pw / 2, py - ph / 2, pw, ph);
              }
            }

            if (p.type === "thru_hole") {
              ctx.fillStyle = "#111210";
              ctx.beginPath();
              ctx.arc(px, py, Math.max(1.5, pw / 4), 0, Math.PI * 2);
              ctx.fill();
            }

            if (showLabels && scale > 9 && Math.min(pw, ph) >= 12) {
              ctx.fillStyle = "#111210";
              ctx.font = '600 8px "JetBrains Mono", monospace';
              ctx.textAlign = "center";
              ctx.textBaseline = "middle";
              ctx.fillText(p.id, px, py);
              ctx.textAlign = "start";
              ctx.textBaseline = "alphabetic";
            }
          }
        }
      }
      ctx.restore();
    }

    // 7. DRC Violation Markers
    if (showDRC && geometry.drc_violations) {
      ctx.save();
      for (const v of geometry.drc_violations) {
        if (v.location) {
          const vx = toX(v.location.x);
          const vy = toY(v.location.y);
          ctx.strokeStyle = "#E05252";
          ctx.lineWidth = 1.5;
          ctx.setLineDash([2, 2]);
          ctx.beginPath();
          ctx.arc(vx, vy, 11, 0, Math.PI * 2);
          ctx.stroke();

          ctx.setLineDash([]);
          ctx.beginPath();
          ctx.moveTo(vx - 5, vy);
          ctx.lineTo(vx + 5, vy);
          ctx.moveTo(vx, vy - 5);
          ctx.lineTo(vx, vy + 5);
          ctx.stroke();
        }
      }
      ctx.restore();
    }
  }, [
    geometry,
    canvasSize,
    scale,
    offset,
    hiddenLayers,
    showRatsnest,
    showPads,
    showLabels,
    showDRC,
    visibility,
    selectedObject,
  ]);

  const downPosRef = useRef<{ x: number; y: number } | null>(null);

  // Mouse handlers
  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    setIsDragging(true);
    downPosRef.current = { x: e.clientX, y: e.clientY };
    setDragStart({ x: e.clientX - offset.x, y: e.clientY - offset.y });
  };

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    setCursorMm({
      x: (mx - offset.x) / scale,
      y: (my - offset.y) / scale,
    });
    if (!isDragging) {
      const wx = (mx - offset.x) / scale;
      const wy = (my - offset.y) / scale;
      const hitTol = Math.max(0.8, 8 / scale);
      let foundNet: string | null = null;
      let tip: typeof hoveredTooltip = null;
      for (const fp of geometry.footprints || []) {
        for (const p of fp.pads || []) {
          if (Math.hypot(wx - p.x, wy - p.y) <= Math.max(hitTol, p.width / 2)) {
            foundNet = p.net_name || null;
            if (foundNet) tip = { netName: foundNet, objType: "Pad", ref: fp.ref, pad: p.id, layer: p.layers?.[0], x: mx, y: my };
            break;
          }
        }
        if (foundNet) break;
      }
      if (!foundNet) {
        for (const v of geometry.vias || []) {
          if (Math.hypot(wx - v.x, wy - v.y) <= Math.max(hitTol, v.size / 2)) {
            foundNet = netIdToName.get(v.net_id) || null;
            if (foundNet) tip = { netName: foundNet, objType: "Via", layer: v.layers?.join(", "), x: mx, y: my };
            break;
          }
        }
      }
      if (!foundNet) {
        for (const t of geometry.tracks || []) {
          const l2 = (t.x2 - t.x1) ** 2 + (t.y2 - t.y1) ** 2;
          const dist =
            l2 === 0
              ? Math.hypot(wx - t.x1, wy - t.y1)
              : (() => {
                  const proj = Math.max(0, Math.min(1, ((wx - t.x1) * (t.x2 - t.x1) + (wy - t.y1) * (t.y2 - t.y1)) / l2));
                  return Math.hypot(wx - (t.x1 + proj * (t.x2 - t.x1)), wy - (t.y1 + proj * (t.y2 - t.y1)));
                })();
          if (dist <= Math.max(hitTol, t.width / 2)) {
            foundNet = netIdToName.get(t.net_id) || null;
            if (foundNet) tip = { netName: foundNet, objType: "Track", layer: t.layer, x: mx, y: my };
            break;
          }
        }
      }
      if (foundNet !== hoveredNet) setHoveredNet(foundNet);
      setHoveredTooltip(tip);
      return;
    }
    setOffset({
      x: e.clientX - dragStart.x,
      y: e.clientY - dragStart.y,
    });
  };

  const handleMouseUp = (e?: React.MouseEvent<HTMLCanvasElement>) => {
    setIsDragging(false);
    if (!e || !onSelectObject || !downPosRef.current) return;
    const dx = e.clientX - downPosRef.current.x;
    const dy = e.clientY - downPosRef.current.y;
    downPosRef.current = null;
    if (Math.hypot(dx, dy) > 4) return; // Was a pan drag, not a click

    const rect = e.currentTarget.getBoundingClientRect();
    const mx = (e.clientX - rect.left - offset.x) / scale;
    const my = (e.clientY - rect.top - offset.y) / scale;
    const hitTol = Math.max(0.8, 8 / scale);

    // 1. Hit-test pads
    for (const fp of geometry.footprints || []) {
      for (const p of fp.pads || []) {
        if (Math.hypot(mx - p.x, my - p.y) <= Math.max(hitTol, p.width / 2)) {
          onSelectObject({
            type: "pad",
            ref: fp.ref,
            padId: p.id,
            x: p.x,
            y: p.y,
            net_id: p.net_id,
            net_name: p.net_name,
            layers: p.layers,
            padType: p.type,
          });
          return;
        }
      }
    }

    // 2. Hit-test vias
    for (let i = 0; i < (geometry.vias || []).length; i++) {
      const v = geometry.vias[i];
      if (Math.hypot(mx - v.x, my - v.y) <= Math.max(hitTol, v.size / 2)) {
        onSelectObject({
          type: "via",
          index: i,
          x: v.x,
          y: v.y,
          size: v.size,
          drill: v.drill,
          layers: v.layers,
          net_id: v.net_id,
        });
        return;
      }
    }

    // 3. Hit-test tracks (point-to-segment distance)
    for (let i = 0; i < (geometry.tracks || []).length; i++) {
      const t = geometry.tracks[i];
      const l2 = (t.x2 - t.x1) ** 2 + (t.y2 - t.y1) ** 2;
      let dist = Infinity;
      if (l2 === 0) {
        dist = Math.hypot(mx - t.x1, my - t.y1);
      } else {
        const proj = Math.max(
          0,
          Math.min(1, ((mx - t.x1) * (t.x2 - t.x1) + (my - t.y1) * (t.y2 - t.y1)) / l2)
        );
        dist = Math.hypot(
          mx - (t.x1 + proj * (t.x2 - t.x1)),
          my - (t.y1 + proj * (t.y2 - t.y1))
        );
      }
      if (dist <= Math.max(hitTol, t.width / 2)) {
        onSelectObject({
          type: "track",
          index: i,
          layer: t.layer,
          net_id: t.net_id,
          width: t.width,
          x1: t.x1,
          y1: t.y1,
          x2: t.x2,
          y2: t.y2,
        });
        return;
      }
    }

    onSelectObject(null);
  };

  // Native non-passive wheel listener for smooth cursor-centered zoom without page scroll
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      e.stopPropagation();
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      // Normalize deltaY across mouse wheels (100px/notch) and trackpads
      let dy = e.deltaY;
      if (e.deltaMode === 1) dy *= 16;
      else if (e.deltaMode === 2) dy *= 100;
      const clampedDy = Math.max(-120, Math.min(120, dy));
      const zoomFactor = Math.exp(-clampedDy * 0.0018);

      setScale((prevScale) => {
        const nextScale = Math.max(1.5, Math.min(80, prevScale * zoomFactor));
        const ratio = nextScale / prevScale;
        setOffset((prevOffset) => ({
          x: mx - (mx - prevOffset.x) * ratio,
          y: my - (my - prevOffset.y) * ratio,
        }));
        return nextScale;
      });
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, []);

  const badgeStyles: Record<string, string> = {
    champagne: "text-[#B7A477] border-[#B7A477]/40 bg-[#B7A477]/10",
    lime: "text-[#C7E66B] border-[#C7E66B]/40 bg-[#C7E66B]/10",
    danger: "text-[#E05252] border-[#E05252]/40 bg-[#E05252]/10",
    neutral: "text-[#A6A69A] border-[#34352F] bg-[#22231F]",
  };

  return (
    <div className="flex flex-col h-full w-full bg-[#111210] border border-[#34352F] overflow-hidden">
      {/* Top Inspection Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 bg-[#191A17] border-b border-[#34352F]">
        <div className="flex items-center gap-3">
          <span className="text-[11px] font-semibold tracking-[0.12em] uppercase text-[#F1EFE7]">
            {title}
          </span>
          {highlightedNet && (
            <span className="px-2 py-0.5 text-[10px] font-mono-tech uppercase tracking-wider border text-[#C7E66B] border-[#C7E66B]/40 bg-[#C7E66B]/10">
              NET: {highlightedNet}
            </span>
          )}
          {badge && (
            <span
              className={`px-2 py-0.5 text-[10px] font-mono-tech uppercase tracking-wider border ${badgeStyles[badgeTone]}`}
            >
              {badge}
            </span>
          )}
        </div>

        {/* Layer Toggles */}
        <div className="flex items-center gap-1 flex-wrap">
          {[
            ...(geometry.layers && geometry.layers.length > 0 ? geometry.layers : ["F.Cu", "B.Cu"]).map((lyr, idx) => {
              const fallbackColors = ["#D97742", "#4E8A7E", "#16A34A", "#F97316", "#A855F7", "#0EA5E9"];
              const dot = LAYER_COLORS[lyr] || fallbackColors[idx % fallbackColors.length];
              return {
                label: lyr,
                active: visibility
                  ? (visibility.layers[lyr] ?? true)
                  : !hiddenLayers[lyr],
                toggle: () => {
                  if (visibility && onToggleLayer) {
                    onToggleLayer(lyr);
                  } else {
                    setHiddenLayers((prev) => ({ ...prev, [lyr]: !prev[lyr] }));
                  }
                },
                dot,
              };
            }),
            { label: "Pads", active: showPads, toggle: () => setShowPads(!showPads), dot: "#D4AF37" },
            { label: "Ratsnest", active: showRatsnest, toggle: () => setShowRatsnest(!showRatsnest), dot: "#C7E66B" },
            { label: "Labels", active: showLabels, toggle: () => setShowLabels(!showLabels), dot: "#F1EFE7" },
            { label: "DRC", active: showDRC, toggle: () => setShowDRC(!showDRC), dot: "#E05252" },
          ].map((l) => (
            <button
              key={l.label}
              onClick={l.toggle}
              className={`flex items-center gap-1.5 px-2 py-1 text-[11px] font-mono-tech border transition-colors ${
                l.active
                  ? "bg-[#22231F] text-[#F1EFE7] border-[#4A4B43]"
                  : "bg-transparent text-[#A6A69A]/60 border-transparent hover:border-[#34352F]"
              }`}
            >
              <span
                className="w-1.5 h-1.5 rounded-full"
                style={{ backgroundColor: l.active ? l.dot : "#4A4B43" }}
              />
              {l.label}
            </button>
          ))}
        </div>

        {/* Zoom & Fit Controls */}
        <div className="flex items-center gap-1">
          <button
            onClick={() => {
              const cx = canvasSize.width / 2;
              const cy = canvasSize.height / 2;
              setScale((prev) => {
                const next = Math.min(80, prev * 1.2);
                const r = next / prev;
                setOffset((o) => ({ x: cx - (cx - o.x) * r, y: cy - (cy - o.y) * r }));
                return next;
              });
            }}
            title="Zoom In"
            className="p-1.5 text-[#A6A69A] hover:text-[#F1EFE7] hover:bg-[#22231F] border border-transparent hover:border-[#34352F] transition-colors"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => {
              const cx = canvasSize.width / 2;
              const cy = canvasSize.height / 2;
              setScale((prev) => {
                const next = Math.max(1.5, prev * 0.8);
                const r = next / prev;
                setOffset((o) => ({ x: cx - (cx - o.x) * r, y: cy - (cy - o.y) * r }));
                return next;
              });
            }}
            title="Zoom Out"
            className="p-1.5 text-[#A6A69A] hover:text-[#F1EFE7] hover:bg-[#22231F] border border-transparent hover:border-[#34352F] transition-colors"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={fitToBoard}
            title="Fit to Board"
            className="flex items-center gap-1 px-2 py-1 text-[11px] font-mono-tech text-[#A6A69A] hover:text-[#F1EFE7] hover:bg-[#22231F] border border-[#34352F] transition-colors"
          >
            <Maximize2 className="w-3 h-3" />
            FIT
          </button>
        </div>
      </div>

      {/* Canvas Viewport */}
      <div
        ref={containerRef}
        className={`relative flex-1 w-full overflow-hidden ${
          compact ? "min-h-[340px]" : "min-h-[460px]"
        }`}
      >
        <canvas
          ref={canvasRef}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={() => {
            setIsDragging(false);
            downPosRef.current = null;
            setCursorMm(null);
          }}
          className="block w-full h-full cursor-grab active:cursor-grabbing touch-none"
        />

        {/* Bottom-left coordinate & scale readout */}
        <div className="pointer-events-none absolute bottom-2.5 left-3 flex items-center gap-3 px-2.5 py-1 bg-[#191A17]/90 border border-[#34352F] text-[10px] font-mono-tech text-[#A6A69A]">
          <span className="flex items-center gap-1 text-[#F1EFE7]">
            <Crosshair className="w-3 h-3 text-[#B7A477]" />
            {cursorMm
              ? `X ${cursorMm.x.toFixed(2)}  Y ${cursorMm.y.toFixed(2)} mm`
              : "X —  Y — mm"}
          </span>
          <span className="text-[#34352F]">|</span>
          <span>{Math.round(scale * 10)}%</span>
        </div>
      </div>
    </div>
  );
};
