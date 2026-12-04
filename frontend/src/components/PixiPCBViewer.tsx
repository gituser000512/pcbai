import React, { useRef, useEffect, useState, useCallback, useMemo } from "react";
import * as PIXI from "pixi.js";
import type {
  GeometryData,
  BoardVisibilityState,
  SelectedBoardObject,
} from "../types";
import { ZoomIn, ZoomOut, Maximize2, Crosshair } from "lucide-react";
import { useTheme } from "../context/ThemeContext";
import { resolveDifferentialPairs } from "../utils/diffPairs";
import { PCBViewer as Canvas2DFallback } from "./PCBViewer";

export interface PCBViewerProps {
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
  selectedDiffPair?: string | null;
  onClearDiffPair?: () => void;
}

const INTERNAL_PALETTE_DARK = [0xb7a477, 0x7c6fa6, 0x5ea3d0, 0xc97b9b, 0x84b86b, 0xd49a56];
const INTERNAL_PALETTE_LIGHT = [0x16a34a, 0xf97316, 0x0284c7, 0x9333ea, 0x0d9488, 0xca8a04];

function getLayerColorNum(layer: string, isLight: boolean): number {
  if (layer === "F.Cu") return isLight ? 0xdc2626 : 0xd97742;
  if (layer === "B.Cu") return isLight ? 0x2563eb : 0x4e8a7e;
  const m = /^In(\d+)\.Cu$/i.exec(layer);
  if (m) {
    const idx = (parseInt(m[1], 10) - 1) % INTERNAL_PALETTE_DARK.length;
    return isLight ? INTERNAL_PALETTE_LIGHT[idx] : INTERNAL_PALETTE_DARK[idx];
  }
  return isLight ? 0x64748b : 0x9ca3af;
}

function getLayerColorCss(layer: string, isLight: boolean): string {
  const num = getLayerColorNum(layer, isLight);
  return `#${num.toString(16).padStart(6, "0")}`;
}

function getLayerDrawOrder(layer: string): number {
  if (layer === "B.Cu") return 0;
  if (layer === "F.Cu") return 1000;
  const m = /^In(\d+)\.Cu$/i.exec(layer);
  if (m) return 500 - parseInt(m[1], 10);
  return 100;
}

function drawArcPoints(
  start: { x: number; y: number },
  mid: { x: number; y: number },
  end: { x: number; y: number },
  segments = 24
): Array<{ x: number; y: number }> {
  const ax = start.x, ay = start.y;
  const bx = mid.x, by = mid.y;
  const cx = end.x, cy = end.y;
  const d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by));
  if (Math.abs(d) < 1e-6) return [start, end];

  const ux =
    ((ax * ax + ay * ay) * (by - cy) +
      (bx * bx + by * by) * (cy - ay) +
      (cx * cx + cy * cy) * (ay - by)) /
    d;
  const uy =
    ((ax * ax + ay * ay) * (cx - bx) +
      (bx * bx + by * by) * (ax - cx) +
      (cx * cx + cy * cy) * (bx - ax)) /
    d;

  const r = Math.hypot(ax - ux, ay - uy);
  let a1 = Math.atan2(ay - uy, ax - ux);
  let a2 = Math.atan2(by - uy, bx - ux);
  let a3 = Math.atan2(cy - uy, cx - ux);

  const norm = (a: number) => (a < 0 ? a + Math.PI * 2 : a);
  a1 = norm(a1);
  a2 = norm(a2);
  a3 = norm(a3);

  const ccw =
    (a1 < a2 && a2 < a3) ||
    (a2 < a3 && a3 < a1) ||
    (a3 < a1 && a1 < a2);

  let sweep = ccw ? a3 - a1 : a1 - a3;
  if (sweep < 0) sweep += Math.PI * 2;
  const dir = ccw ? 1 : -1;

  const pts: Array<{ x: number; y: number }> = [];
  for (let i = 0; i <= segments; i++) {
    const t = i / segments;
    const ang = a1 + dir * sweep * t;
    pts.push({ x: ux + r * Math.cos(ang), y: uy + r * Math.sin(ang) });
  }
  return pts;
}

export const PixiPCBViewer: React.FC<PCBViewerProps> = (props) => {
  const {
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
    selectedDiffPair = null,
    onClearDiffPair,
  } = props;
  const { theme: globalTheme } = useTheme();
  const activeTheme = themeProp ?? globalTheme;
  const isLight = activeTheme === "light";

  const hostRef = useRef<HTMLDivElement | null>(null);
  const appRef = useRef<PIXI.Application | null>(null);
  const worldRef = useRef<PIXI.Container | null>(null);
  const labelsContainerRef = useRef<PIXI.Container | null>(null);

  const [webglFailed, setWebglFailed] = useState(false);
  const [appReady, setAppReady] = useState(false);
  const [canvasSize, setCanvasSize] = useState<{ width: number; height: number }>({
    width: 900,
    height: compact ? 380 : 560,
  });
  const [scale, setScale] = useState<number>(10);
  const [offset, setOffset] = useState<{ x: number; y: number }>({ x: 60, y: 60 });
  const [cursorMm, setCursorMm] = useState<{ x: number; y: number } | null>(null);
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

  const isDraggingRef = useRef(false);
  const dragMovedRef = useRef(false);
  const dragStartRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const offsetRef = useRef(offset);
  const scaleRef = useRef(scale);
  offsetRef.current = offset;
  scaleRef.current = scale;

  const netIdToName = useMemo(() => {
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

  const activeHighlightNet = hoveredNet || highlightedNet || null;

  // Fit board to viewport
  const fitToView = useCallback(() => {
    const b = geometry.boundary;
    if (!b || b.width <= 0 || b.height <= 0) return;
    const padPx = 44;
    const availW = Math.max(100, canvasSize.width - padPx * 2);
    const availH = Math.max(100, canvasSize.height - padPx * 2);
    const nextScale = Math.min(availW / b.width, availH / b.height);
    const boardPxW = b.width * nextScale;
    const boardPxH = b.height * nextScale;
    const nextOx = (canvasSize.width - boardPxW) / 2 - b.min_x * nextScale;
    const nextOy = (canvasSize.height - boardPxH) / 2 - b.min_y * nextScale;
    setScale(nextScale);
    setOffset({ x: nextOx, y: nextOy });
  }, [geometry.boundary, canvasSize.width, canvasSize.height]);

  // Fit on initial load or board dimension change
  useEffect(() => {
    fitToView();
  }, [geometry.boundary?.min_x, geometry.boundary?.min_y, geometry.boundary?.width, geometry.boundary?.height, canvasSize.width, canvasSize.height]);

  // Initialize PixiJS Application once
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let destroyed = false;

    const app = new PIXI.Application();
    appRef.current = app;

    app
      .init({
        preference: "webgl",
        antialias: true,
        backgroundAlpha: 0,
        resolution: Math.min(window.devicePixelRatio || 1, 2),
        autoDensity: true,
        resizeTo: host,
      })
      .then(() => {
        if (destroyed) {
          app.destroy(true, { children: true, texture: true });
          return;
        }
        host.innerHTML = "";
        app.canvas.style.display = "block";
        app.canvas.style.width = "100%";
        app.canvas.style.height = "100%";
        host.appendChild(app.canvas);

        const world = new PIXI.Container();
        worldRef.current = world;
        app.stage.addChild(world);

        setCanvasSize({ width: host.clientWidth || 900, height: host.clientHeight || 560 });
        setAppReady(true);
      })
      .catch(() => {
        if (!destroyed) setWebglFailed(true);
      });

    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.max(200, Math.floor(entry.contentRect.width));
        const h = Math.max(200, Math.floor(entry.contentRect.height));
        setCanvasSize({ width: w, height: h });
      }
    });
    ro.observe(host);

    return () => {
      destroyed = true;
      ro.disconnect();
      if (appRef.current) {
        try {
          appRef.current.destroy(true, { children: true, texture: true });
        } catch {
          // ignore
        }
        appRef.current = null;
      }
      worldRef.current = null;
    };
  }, []);

  // Update world transform (pan + zoom) without rebuilding geometry
  useEffect(() => {
    const world = worldRef.current;
    if (!world) return;
    world.position.set(offset.x, offset.y);
    world.scale.set(scale, scale);

    if (labelsContainerRef.current) {
      const titlesVisible = visibility?.objects?.titles ?? true;
      labelsContainerRef.current.visible = titlesVisible && scale > 3;
    }
  }, [appReady, offset, scale, visibility?.objects?.titles]);

  // Build / rebuild board geometry in PixiJS containers
  useEffect(() => {
    const world = worldRef.current;
    if (!world) return;

    world.removeChildren().forEach((c) => c.destroy({ children: true }));

    const b = geometry.boundary;
    const boardCopperLayers: string[] =
      geometry.layers && geometry.layers.length > 0 ? geometry.layers : ["F.Cu", "B.Cu"];
    const expandCopperLayers = (layers?: string[], fallback?: string): string[] => {
      const raw = Array.isArray(layers) && layers.length > 0 ? layers : [fallback || "F.Cu"];
      return raw.flatMap((l) => (l === "*.Cu" ? boardCopperLayers : [l]));
    };

    const isLayerVisible = (layer: string) => {
      if (!visibility) return true;
      if (layer in visibility.layers) return visibility.layers[layer];
      return true;
    };

    const planesVisible = visibility?.objects?.planes ?? true;
    const tracesVisible = visibility?.objects?.wires ?? true;
    const pinsVisible = visibility?.objects?.pins ?? true;
    const viasVisible = visibility?.objects?.vias ?? true;
    const titlesVisible = visibility?.objects?.titles ?? true;
    const ratsnestVisible = visibility?.guides?.ratlines ?? true;
    const clearanceVisible = visibility?.guides?.clearance ?? false;
    const decouplingVisible = visibility?.guides?.decoupling ?? false;
    const diffPairsVisible = visibility?.guides?.diff_pairs ?? false;
    const keepoutsVisible = visibility?.objects?.keepouts ?? true;
    const wireKeepoutsVisible = visibility?.objects?.wire_keepouts ?? true;
    const viaKeepoutsVisible = visibility?.objects?.via_keepouts ?? true;
    const placementKeepoutsVisible = visibility?.objects?.placement_keepouts ?? true;
    const gridVisible = visibility?.guides?.grid ?? true;

    const detectedDiffPairs = resolveDifferentialPairs(geometry);
    const focusDiffNets = new Set<string>();
    if (diffPairsVisible) {
      if (selectedDiffPair) {
        const matched = detectedDiffPairs.find((p) => p.name === selectedDiffPair);
        if (matched) {
          focusDiffNets.add(matched.posNet);
          focusDiffNets.add(matched.negNet);
        }
      } else {
        for (const dp of detectedDiffPairs) {
          focusDiffNets.add(dp.posNet);
          focusDiffNets.add(dp.negNet);
        }
      }
    }
    const isDiffFocus = Boolean(diffPairsVisible && focusDiffNets.size > 0);

    const decouplingPairs = geometry?.decoupling_pairs ?? [];
    const focusDecouplingPadKeys = new Set<string>();
    if (decouplingVisible && decouplingPairs.length > 0) {
      for (const dp of decouplingPairs) {
        if (dp.cap_ref && dp.cap_pad_id) {
          focusDecouplingPadKeys.add(`${dp.cap_ref}:${dp.cap_pad_id}`);
        }
        if (dp.cap_ref && dp.cap_gnd_pad_id) {
          focusDecouplingPadKeys.add(`${dp.cap_ref}:${dp.cap_gnd_pad_id}`);
        }
        if (dp.ic_ref && dp.ic_pad_id) {
          focusDecouplingPadKeys.add(`${dp.ic_ref}:${dp.ic_pad_id}`);
        }
      }
    }
    const isDecouplingFocus = Boolean(decouplingVisible && focusDecouplingPadKeys.size > 0);
    const isFocusMode = isDiffFocus || isDecouplingFocus || clearanceVisible;

    // 0. Background Millimeter Grid
    if (gridVisible && b && b.width > 0 && b.height > 0) {
      const gridGfx = new PIXI.Graphics();
      const step = scale >= 8 ? 1 : scale >= 2 ? 5 : 10;
      const pad = step * 4;
      const x0 = Math.floor((b.min_x - pad) / step) * step;
      const x1 = Math.ceil((b.max_x + pad) / step) * step;
      const y0 = Math.floor((b.min_y - pad) / step) * step;
      const y1 = Math.ceil((b.max_y + pad) / step) * step;
      const gridCol = isLight ? 0xcbd5e1 : 0x262922;
      for (let gx = x0; gx <= x1; gx += step) {
        gridGfx.moveTo(gx, y0);
        gridGfx.lineTo(gx, y1);
      }
      for (let gy = y0; gy <= y1; gy += step) {
        gridGfx.moveTo(x0, gy);
        gridGfx.lineTo(x1, gy);
      }
      gridGfx.stroke({ color: gridCol, width: Math.max(0.03, 0.5 / Math.max(1, scale)), alpha: 0.55 });
      world.addChild(gridGfx);
    }

    // 1. Board substrate & Edge.Cuts
    const boardGfx = new PIXI.Graphics();
    const segs = b?.segments || [];
    if (segs.length === 0 && b && b.width > 0 && b.height > 0) {
      boardGfx.rect(b.min_x, b.min_y, b.width, b.height);
      boardGfx.fill({ color: isLight ? 0xeef2f6 : 0x161915, alpha: 0.92 });
    }
    if (segs.length > 0) {
      const edgeColor = isLight ? 0x334155 : 0xc7e66b;
      for (const s of segs) {
        if (s.type === "gr_line" || s.type === "fp_line") {
          if (s.start && s.end) {
            boardGfx.moveTo(s.start.x, s.start.y);
            boardGfx.lineTo(s.end.x, s.end.y);
            boardGfx.stroke({ color: edgeColor, width: 0.25, alpha: 0.9 });
          }
        } else if (s.type === "gr_rect" || s.type === "fp_rect") {
          if (s.start && s.end) {
            const x = Math.min(s.start.x, s.end.x);
            const y = Math.min(s.start.y, s.end.y);
            const w = Math.abs(s.end.x - s.start.x);
            const h = Math.abs(s.end.y - s.start.y);
            boardGfx.rect(x, y, w, h);
            boardGfx.stroke({ color: edgeColor, width: 0.25, alpha: 0.9 });
          }
        } else if (s.type === "gr_circle" || s.type === "fp_circle") {
          if (s.center && s.end) {
            const r = Math.hypot(s.end.x - s.center.x, s.end.y - s.center.y);
            boardGfx.circle(s.center.x, s.center.y, r);
            boardGfx.stroke({ color: edgeColor, width: 0.25, alpha: 0.9 });
          }
        } else if (s.type === "gr_arc" || s.type === "fp_arc") {
          if (s.start && s.mid && s.end) {
            const pts = drawArcPoints(s.start, s.mid, s.end, 24);
            if (pts.length > 1) {
              boardGfx.moveTo(pts[0].x, pts[0].y);
              for (let i = 1; i < pts.length; i++) {
                boardGfx.lineTo(pts[i].x, pts[i].y);
              }
              boardGfx.stroke({ color: edgeColor, width: 0.25, alpha: 0.9 });
            }
          } else if (s.start && s.end) {
            const cx = s.start.x;
            const cy = s.start.y;
            const r = Math.hypot(s.end.x - cx, s.end.y - cy);
            const a0 = Math.atan2(s.end.y - cy, s.end.x - cx);
            const sweep = (((s.angle ?? -90) as number) * Math.PI) / 180;
            const steps = 20;
            boardGfx.moveTo(s.end.x, s.end.y);
            for (let i = 1; i <= steps; i++) {
              const a = a0 + (sweep * i) / steps;
              boardGfx.lineTo(cx + r * Math.cos(a), cy + r * Math.sin(a));
            }
            boardGfx.stroke({ color: edgeColor, width: 0.12, alpha: 0.9 });
          }
        } else if ((s.type === "gr_poly" || s.type === "fp_poly") && Array.isArray(s.pts) && s.pts.length > 1) {
          boardGfx.moveTo(s.pts[0].x, s.pts[0].y);
          for (let i = 1; i < s.pts.length; i++) {
            boardGfx.lineTo(s.pts[i].x, s.pts[i].y);
          }
          boardGfx.closePath();
          boardGfx.stroke({ color: edgeColor, width: 0.25, alpha: 0.9 });
        }
      }
    } else if (b && b.width > 0 && b.height > 0) {
      boardGfx.rect(b.min_x, b.min_y, b.width, b.height);
      boardGfx.stroke({ color: isLight ? 0x475569 : 0x565a4e, width: 0.25 });
    }
    world.addChild(boardGfx);

    const netNamesVisible = visibility?.objects?.net_names ?? true;
    const pinNumbersVisible = visibility?.objects?.pin_numbers ?? true;
    const protectedVisible = visibility?.objects?.protected_indicators ?? true;
    const planesOpacity = visibility?.planes_opacity ?? 0.35;

    // 2. Copper Zones (Filled Polygons + Unfilled Zone Boundaries)
    if (planesVisible && geometry.zones && geometry.zones.length > 0) {
      const zonesGfx = new PIXI.Graphics();
      for (const z of geometry.zones) {
        const isNetMatch = Boolean(activeHighlightNet && z.net_name === activeHighlightNet);
        const fillAlpha = activeHighlightNet ? (isNetMatch ? Math.min(0.75, planesOpacity + 0.25) : 0.06) : planesOpacity;
        const filledPolys = z.filled_polygons || [];
        const legacyPolys = z.polygons || [];

        if (filledPolys.length > 0) {
          for (const poly of filledPolys) {
            if (!isLayerVisible(poly.layer)) continue;
            const pts = poly.points;
            if (!pts || pts.length < 3) continue;
            const col = isFocusMode ? 0x71717a : isNetMatch ? 0xfacc15 : getLayerColorNum(poly.layer, isLight);
            zonesGfx.moveTo(pts[0].x, pts[0].y);
            for (let i = 1; i < pts.length; i++) {
              zonesGfx.lineTo(pts[i].x, pts[i].y);
            }
            zonesGfx.closePath();
            zonesGfx.fill({ color: col, alpha: fillAlpha });
            if (Array.isArray((poly as any).holes)) {
              for (const hole of (poly as any).holes) {
                if (!hole || hole.length < 3) continue;
                zonesGfx.moveTo(hole[0].x, hole[0].y);
                for (let i = 1; i < hole.length; i++) {
                  zonesGfx.lineTo(hole[i].x, hole[i].y);
                }
                zonesGfx.closePath();
                zonesGfx.cut();
              }
            }
            zonesGfx.stroke({ color: col, width: 0.05, alpha: Math.min(0.8, fillAlpha + 0.2) });
            if (protectedVisible && (z as any).locked) {
              zonesGfx.stroke({ color: 0x38bdf8, width: 0.08, alpha: 0.75 });
            }
          }
        } else if (legacyPolys.length > 0) {
          for (const poly of legacyPolys) {
            if (!isLayerVisible(poly.layer)) continue;
            const pts = poly.points;
            if (!pts || pts.length < 3) continue;
            const col = isFocusMode ? 0x71717a : isNetMatch ? 0xfacc15 : getLayerColorNum(poly.layer, isLight);
            zonesGfx.moveTo(pts[0][0], pts[0][1]);
            for (let i = 1; i < pts.length; i++) {
              zonesGfx.lineTo(pts[i][0], pts[i][1]);
            }
            zonesGfx.closePath();
            zonesGfx.fill({ color: col, alpha: fillAlpha });
            zonesGfx.stroke({ color: col, width: 0.06, alpha: Math.min(0.8, fillAlpha + 0.2) });
          }
        } else if (z.outline && z.outline.length >= 3) {
          // Unfilled zone boundary preview (outline only, never filled)
          const zLayers = z.layers && z.layers.length > 0 ? z.layers : [z.layer || "F.Cu"];
          const visibleLayer = zLayers.find((l) => isLayerVisible(l));
          if (!visibleLayer) continue;
          const col = isNetMatch ? 0xfacc15 : getLayerColorNum(visibleLayer, isLight);
          const pts = z.outline;
          for (let i = 0; i < pts.length; i++) {
            const p1 = pts[i];
            const p2 = pts[(i + 1) % pts.length];
            const dx = p2.x - p1.x;
            const dy = p2.y - p1.y;
            const dist = Math.hypot(dx, dy);
            const dash = 0.6;
            const gap = 0.4;
            const steps = Math.max(1, Math.floor(dist / (dash + gap)));
            for (let s = 0; s < steps; s++) {
              const t1 = (s * (dash + gap)) / dist;
              const t2 = Math.min(1, (s * (dash + gap) + dash) / dist);
              zonesGfx.moveTo(p1.x + dx * t1, p1.y + dy * t1);
              zonesGfx.lineTo(p1.x + dx * t2, p1.y + dy * t2);
            }
          }
          zonesGfx.stroke({ color: col, width: 0.08, alpha: 0.75 });
          // Optional subtle translucent preview for unfilled zone boundaries
          zonesGfx.moveTo(pts[0].x, pts[0].y);
          for (let i = 1; i < pts.length; i++) {
            zonesGfx.lineTo(pts[i].x, pts[i].y);
          }
          zonesGfx.closePath();
          zonesGfx.fill({ color: col, alpha: 0.05 });
        }
      }
      world.addChild(zonesGfx);
    }

    // 2b. Clearance Envelopes (drawn underneath tracks & vias so copper stays intact and connected segments merge)
    if (clearanceVisible) {
      const clrGlowGfx = new PIXI.Graphics();
      const clrGfx = new PIXI.Graphics();
      const CLR_BOUNDARY_COLOR = 0xfacc15;
      const CLR_GLOW_COLOR = 0xf59e0b;

      const getNetClearanceMm = (netName?: string): number | null => {
        const gAny = geometry as any;
        const ncs = gAny.net_classes;
        const assignments = gAny.net_assignments as Record<string, string> | undefined;

        if (ncs && !Array.isArray(ncs) && typeof ncs === "object") {
          const clsName = (netName && assignments?.[netName]) || "Default";
          const clsObj = ncs[clsName] || ncs["Default"] || ncs["default"];
          const val = clsObj?.clearance_mm ?? clsObj?.clearance;
          if (typeof val === "number" && val > 0) return val;
        } else if (Array.isArray(ncs)) {
          if (netName) {
            const matched = ncs.find((nc) => Array.isArray(nc.nets) && nc.nets.includes(netName));
            const val = matched?.clearance_mm ?? matched?.clearance;
            if (typeof val === "number" && val > 0) return val;
          }
          const def = ncs.find((nc) => nc.name === "Default" || nc.name === "default");
          const val = def?.clearance_mm ?? def?.clearance;
          if (typeof val === "number" && val > 0) return val;
        }
        const setupClr = gAny.setup?.clearance_mm ?? gAny.clearance_mm;
        return typeof setupClr === "number" && setupClr > 0 ? setupClr : null;
      };

      const targetNet = activeHighlightNet || (selectedObject as any)?.net_name;

      for (const t of geometry.tracks || []) {
        if (!isLayerVisible(t.layer)) continue;
        const netName = t.net_name || (t.net_id > 0 ? netIdToName.get(t.net_id) : undefined);
        if (targetNet && netName !== targetNet) continue;
        const clrMm = getNetClearanceMm(netName);
        if (clrMm == null) continue;
        clrGlowGfx.moveTo(t.x1, t.y1);
        clrGlowGfx.lineTo(t.x2, t.y2);
        clrGlowGfx.stroke({
          color: CLR_GLOW_COLOR,
          width: (t.width || 0.2) + clrMm * 2 + 0.18,
          cap: "round",
          join: "round",
          alpha: 0.35,
        });
        clrGfx.moveTo(t.x1, t.y1);
        clrGfx.lineTo(t.x2, t.y2);
        clrGfx.stroke({
          color: CLR_BOUNDARY_COLOR,
          width: (t.width || 0.2) + clrMm * 2,
          cap: "round",
          join: "round",
          alpha: 1.0,
        });
      }

      for (const v of geometry.vias || []) {
        const netName = v.net_name || (v.net_id > 0 ? netIdToName.get(v.net_id) : undefined);
        if (targetNet && netName !== targetNet) continue;
        const clrMm = getNetClearanceMm(netName);
        if (clrMm == null) continue;
        const r = (v.size || 0.6) / 2 + clrMm;
        clrGlowGfx.circle(v.x, v.y, r + 0.09);
        clrGlowGfx.fill({ color: CLR_GLOW_COLOR, alpha: 0.35 });
        clrGfx.circle(v.x, v.y, r);
        clrGfx.fill({ color: CLR_BOUNDARY_COLOR, alpha: 1.0 });
      }

      world.addChild(clrGlowGfx);
      world.addChild(clrGfx);
    }

    // 3. Tracks grouped by copper layer (bottom to top, dynamic)
    if (tracesVisible && geometry.tracks && geometry.tracks.length > 0) {
      const tracksGfx = new PIXI.Graphics();
      const orderedTracks = [...geometry.tracks].sort(
        (a, b) => getLayerDrawOrder(a.layer) - getLayerDrawOrder(b.layer)
      );

      for (const t of orderedTracks) {
        if (!isLayerVisible(t.layer)) continue;
        const netName = t.net_name || (t.net_id > 0 ? netIdToName.get(t.net_id) : undefined);
        const isMatch = Boolean(activeHighlightNet && netName === activeHighlightNet);
        const isNetMatch = isMatch || (isDiffFocus && Boolean(netName && focusDiffNets.has(netName)));
        const alpha = isFocusMode ? (isNetMatch ? 1.0 : clearanceVisible ? 0.95 : 0.25) : activeHighlightNet ? (isMatch ? 1.0 : 0.18) : 0.92;
        const col = isFocusMode ? (isNetMatch ? 0xef4444 : clearanceVisible ? 0x52525b : 0x64748b) : isMatch ? 0xfacc15 : getLayerColorNum(t.layer, isLight);
        const w = Math.max(0.08, t.width || 0.2);

        tracksGfx.moveTo(t.x1, t.y1);
        tracksGfx.lineTo(t.x2, t.y2);
        tracksGfx.stroke({ color: col, width: w, cap: "round", alpha });

        if (protectedVisible && t.locked) {
          // Subtle lock indicator at midpoint without altering track layer color
          const mx = (t.x1 + t.x2) / 2;
          const my = (t.y1 + t.y2) / 2;
          tracksGfx.circle(mx, my, Math.max(0.06, w * 0.35));
          tracksGfx.stroke({ color: 0xe2e8f0, width: 0.03, alpha: alpha * 0.85 });
        }
      }
      world.addChild(tracksGfx);
    }

    // 4. Silkscreen / Footprint Graphics
    if (geometry.footprints && geometry.footprints.length > 0) {
      const silkGfx = new PIXI.Graphics();
      for (const fp of geometry.footprints) {
        const graphics = (fp as any).graphics as Array<any> | undefined;
        if (!graphics || graphics.length === 0) continue;
        for (const g of graphics) {
          const gLayer = g.layer || "";
          const isSilk = gLayer.includes("Silk");
          const isCrtYd = gLayer.includes("CrtYd");
          const col = isFocusMode ? 0x71717a : isSilk ? (isLight ? 0x1e293b : 0xe5e7eb) : isCrtYd ? 0x94a3b8 : 0xd4af37;
          const alpha = (isFocusMode ? 0.45 : activeHighlightNet ? 0.3 : 0.85) * (isCrtYd ? 0.4 : 1.0);
          const w = isCrtYd ? 0.04 : Math.max(0.04, Math.min(g.width || 0.1, 0.15));

          if (g.type === "fp_line" && g.start && g.end) {
            silkGfx.moveTo(g.start.x, g.start.y);
            silkGfx.lineTo(g.end.x, g.end.y);
            silkGfx.stroke({ color: col, width: w, alpha });
          } else if (g.type === "fp_rect" && g.start && g.end) {
            const x = Math.min(g.start.x, g.end.x);
            const y = Math.min(g.start.y, g.end.y);
            silkGfx.rect(x, y, Math.abs(g.end.x - g.start.x), Math.abs(g.end.y - g.start.y));
            silkGfx.stroke({ color: col, width: w, alpha });
          } else if (g.type === "fp_circle" && g.center && g.end) {
            const r = Math.hypot(g.end.x - g.center.x, g.end.y - g.center.y);
            silkGfx.circle(g.center.x, g.center.y, r);
            silkGfx.stroke({ color: col, width: w, alpha });
          } else if (g.type === "fp_arc" && g.start && g.mid && g.end) {
            const pts = drawArcPoints(g.start, g.mid, g.end, 16);
            if (pts.length > 1) {
              silkGfx.moveTo(pts[0].x, pts[0].y);
              for (let i = 1; i < pts.length; i++) silkGfx.lineTo(pts[i].x, pts[i].y);
              silkGfx.stroke({ color: col, width: w, alpha });
            }
          } else if (g.type === "fp_poly" && Array.isArray(g.pts) && g.pts.length >= 3) {
            silkGfx.moveTo(g.pts[0].x, g.pts[0].y);
            for (let i = 1; i < g.pts.length; i++) silkGfx.lineTo(g.pts[i].x, g.pts[i].y);
            silkGfx.closePath();
            silkGfx.stroke({ color: col, width: w, alpha });
          }
        }
      }
      world.addChild(silkGfx);
    }

    // 5. Pads (SMD & Through-hole)
    if (pinsVisible && geometry.footprints) {
      const padsGfx = new PIXI.Graphics();
      for (const fp of geometry.footprints) {
        for (const p of fp.pads || []) {
          const isSelected =
            selectedObject?.type === "pad" &&
            selectedObject.ref === fp.ref &&
            selectedObject.padId === p.id;
          const isNetMatch = Boolean(activeHighlightNet && p.net_name === activeHighlightNet);
          const isDiffMember = isDiffFocus && Boolean(p.net_name && focusDiffNets.has(p.net_name));
          const isDecouplingMember = isDecouplingFocus && focusDecouplingPadKeys.has(`${fp.ref}:${p.id}`);
          const isFocusMember = isDiffMember || isDecouplingMember;
          const alpha = isFocusMode ? (isFocusMember ? 1.0 : 0.3) : activeHighlightNet ? (isNetMatch ? 1.0 : 0.2) : 0.95;
          const expandedLayers = expandCopperLayers(p.layers, (fp as any).layer || "F.Cu");
          const visibleCopperLayers = expandedLayers
            .filter((l) => (l.endsWith(".Cu") || l === "F.Cu" || l === "B.Cu") && isLayerVisible(l))
            .sort((a, b) => getLayerDrawOrder(b) - getLayerDrawOrder(a));

          if (p.type !== "np_thru_hole" && visibleCopperLayers.length === 0) {
            continue;
          }

          const padLayer = visibleCopperLayers[0] || expandedLayers[0] || (fp as any).layer || "F.Cu";
          const fillCol = isFocusMode
            ? (isDiffMember ? 0xef4444 : isDecouplingMember ? 0xef4444 : 0x64748b)
            : p.net_id > 0
              ? getLayerColorNum(padLayer, isLight)
              : 0x6e6d64;
          const strokeCol = isDecouplingMember ? 0x3b82f6 : isNetMatch ? 0xfacc15 : isSelected ? 0xc7e66b : 0x111210;
          const strokeW = isDecouplingMember ? 0.06 : isNetMatch || isSelected ? 0.1 : 0.02;

          if (p.type === "np_thru_hole") {
            const npDrillR = Math.max(0.1, ((p as any).drill || p.width) / 2);
            padsGfx.circle(p.x, p.y, npDrillR);
            padsGfx.fill({ color: 0x0b0c0a, alpha });
            padsGfx.stroke({ color: 0x64748b, width: 0.04, alpha });
            continue;
          }

          if (p.shape === "custom" && p.custom_polygons && p.custom_polygons.length > 0) {
            for (const poly of p.custom_polygons) {
              if (!poly || poly.length < 3) continue;
              padsGfx.moveTo(poly[0].x, poly[0].y);
              for (let i = 1; i < poly.length; i++) {
                padsGfx.lineTo(poly[i].x, poly[i].y);
              }
              padsGfx.closePath();
              padsGfx.fill({ color: fillCol, alpha });
              if (isNetMatch || isSelected) {
                padsGfx.stroke({ color: strokeCol, width: 0.12, alpha });
              }
            }
          } else if (p.shape === "circle" || p.shape === "round") {
            padsGfx.circle(p.x, p.y, p.width / 2);
            padsGfx.fill({ color: fillCol, alpha });
            if (isNetMatch || isSelected) padsGfx.stroke({ color: strokeCol, width: strokeW, alpha });
          } else if (p.shape === "oval") {
            const rotRad = (-((p as any).rotation ?? fp.rotation ?? 0) * Math.PI) / 180;
            if (Math.abs(rotRad) < 1e-4) {
              padsGfx.ellipse(p.x, p.y, p.width / 2, p.height / 2);
            } else {
              const steps = 20;
              const cos = Math.cos(rotRad);
              const sin = Math.sin(rotRad);
              for (let i = 0; i <= steps; i++) {
                const a = (i / steps) * Math.PI * 2;
                const lx = (p.width / 2) * Math.cos(a);
                const ly = (p.height / 2) * Math.sin(a);
                const wx = p.x + lx * cos - ly * sin;
                const wy = p.y + lx * sin + ly * cos;
                if (i === 0) padsGfx.moveTo(wx, wy);
                else padsGfx.lineTo(wx, wy);
              }
              padsGfx.closePath();
            }
            padsGfx.fill({ color: fillCol, alpha });
            if (isNetMatch || isSelected) padsGfx.stroke({ color: strokeCol, width: strokeW, alpha });
          } else {
            const rotRad = (-((p as any).rotation ?? fp.rotation ?? 0) * Math.PI) / 180;
            const hw = p.width / 2;
            const hh = p.height / 2;
            const cos = Math.cos(rotRad);
            const sin = Math.sin(rotRad);
            const corners = [
              { x: -hw, y: -hh },
              { x: hw, y: -hh },
              { x: hw, y: hh },
              { x: -hw, y: hh },
            ].map((pt) => ({
              x: p.x + pt.x * cos - pt.y * sin,
              y: p.y + pt.x * sin + pt.y * cos,
            }));
            padsGfx.moveTo(corners[0].x, corners[0].y);
            for (let i = 1; i < corners.length; i++) padsGfx.lineTo(corners[i].x, corners[i].y);
            padsGfx.closePath();
            padsGfx.fill({ color: fillCol, alpha });
            if (isNetMatch || isSelected) {
              padsGfx.stroke({ color: strokeCol, width: 0.12, alpha });
            }
          }

          if (p.type === "thru_hole") {
            const rawDrill = (p as any).drill;
            const drillR = rawDrill && rawDrill > 0 ? rawDrill / 2 : 0;
            if (drillR > 0) {
              padsGfx.circle(p.x, p.y, drillR);
              padsGfx.cut();
              padsGfx.circle(p.x, p.y, drillR);
              padsGfx.fill({ color: 0x0b0c0a, alpha });
            }
          }
        }
      }
      world.addChild(padsGfx);
    }

    // 6. Vias
    if (viasVisible && geometry.vias && geometry.vias.length > 0) {
      const viasGfx = new PIXI.Graphics();
      for (const v of geometry.vias) {
        const vLayers = expandCopperLayers((v as any).layers, "F.Cu");
        const visibleVLayers = vLayers.filter((l) => isLayerVisible(l));
        if (visibleVLayers.length === 0) continue;

        const netName = v.net_name || (v.net_id > 0 ? netIdToName.get(v.net_id) : undefined);
        const isMatch = Boolean(activeHighlightNet && netName === activeHighlightNet);
        const isDiffVia = isDiffFocus && Boolean(netName && focusDiffNets.has(netName));
        const alpha = isFocusMode ? (isDiffVia ? 1.0 : 0.35) : activeHighlightNet ? (isMatch ? 1.0 : 0.25) : 1.0;
        const r = (v.size || 0.6) / 2;
        const dr = v.drill && v.drill > 0 ? v.drill / 2 : 0;

        // Annular copper ring (cut out drill hole)
        viasGfx.circle(v.x, v.y, r);
        viasGfx.fill({ color: isDiffVia ? 0xef4444 : isFocusMode ? 0x71717a : isMatch ? 0xfacc15 : 0xc0c8d2, alpha: alpha * 0.92 });
        if (dr > 0 && dr < r) {
          viasGfx.circle(v.x, v.y, dr);
          viasGfx.cut();
        }
        if (isMatch) {
          viasGfx.circle(v.x, v.y, r);
          viasGfx.stroke({ color: 0xfef08a, width: 0.04, alpha });
        }
        if (protectedVisible && v.locked) {
          viasGfx.circle(v.x, v.y, r + 0.07);
          viasGfx.stroke({ color: 0x38bdf8, width: 0.05, alpha: alpha * 0.85 });
        }
        if (dr > 0) {
          viasGfx.circle(v.x, v.y, dr);
          viasGfx.fill({ color: 0x0b0c0a, alpha });
        }
      }
      world.addChild(viasGfx);
    }

    // 7. Ratsnest (suppressed during focus mode)
    if (!isFocusMode && ratsnestVisible && geometry.ratsnest && geometry.ratsnest.length > 0) {
      const ratsGfx = new PIXI.Graphics();
      for (const r of geometry.ratsnest) {
        const isMatch = Boolean(activeHighlightNet && r.net_name === activeHighlightNet);
        const alpha = activeHighlightNet ? (isMatch ? 0.95 : 0.12) : 0.6;
        ratsGfx.moveTo(r.from.x, r.from.y);
        ratsGfx.lineTo(r.to.x, r.to.y);
        ratsGfx.stroke({ color: isMatch ? 0xfacc15 : 0x38bdf8, width: 0.06, alpha });
      }
      world.addChild(ratsGfx);
    }



    // 8b. Keepouts (Wire, Via, Placement)
    if (keepoutsVisible && (geometry as any).keepouts && (geometry as any).keepouts.length > 0) {
      const koGfx = new PIXI.Graphics();
      for (const ko of (geometry as any).keepouts) {
        const rules = ko.keepout_rules || {};
        if (rules.no_tracks && !wireKeepoutsVisible) continue;
        if (rules.no_vias && !viaKeepoutsVisible) continue;
        if (rules.no_footprints && !placementKeepoutsVisible) continue;
        const pts = ko.outline || ko.points;
        if (!pts || pts.length < 3) continue;
        koGfx.moveTo(pts[0].x, pts[0].y);
        for (let i = 1; i < pts.length; i++) koGfx.lineTo(pts[i].x, pts[i].y);
        koGfx.closePath();
        koGfx.fill({ color: 0xf43f5e, alpha: 0.12 });
        koGfx.stroke({ color: 0xf43f5e, width: 0.06, alpha: 0.6 });
      }
      world.addChild(koGfx);
    }

    // 8c. Decoupling Relationship Guides (thin dashed blue connection guides)
    if (decouplingVisible && decouplingPairs.length > 0) {
      const decGfx = new PIXI.Graphics();
      const dashLen = 0.35;
      const gapLen = 0.25;
      for (const dp of decouplingPairs) {
        if (dp.cap_pos && dp.ic_pos) {
          const dx = dp.ic_pos.x - dp.cap_pos.x;
          const dy = dp.ic_pos.y - dp.cap_pos.y;
          const dist = Math.hypot(dx, dy);
          if (dist <= 0.001) continue;
          const ux = dx / dist;
          const uy = dy / dist;
          for (let d = 0; d < dist; d += dashLen + gapLen) {
            const dEnd = Math.min(dist, d + dashLen);
            decGfx.moveTo(dp.cap_pos.x + ux * d, dp.cap_pos.y + uy * d);
            decGfx.lineTo(dp.cap_pos.x + ux * dEnd, dp.cap_pos.y + uy * dEnd);
          }
          decGfx.stroke({ color: 0x3b82f6, width: 0.06, alpha: 0.9 });
        }
      }
      world.addChild(decGfx);
    }

    // 8d. Differential Pair Guides (uses shared resolveDifferentialPairs)
    if (diffPairsVisible && detectedDiffPairs.length > 0) {
      const dpGfx = new PIXI.Graphics();
      const activePairs = selectedDiffPair
        ? detectedDiffPairs.filter((p) => p.name === selectedDiffPair)
        : detectedDiffPairs;
      const posNets = new Set(activePairs.map((p) => p.posNet));
      const negNets = new Set(activePairs.map((p) => p.negNet));

      // Highlight member pads using clean red copper highlighting (no circular cyan/pink markers)
      for (const fp of geometry.footprints || []) {
        for (const p of fp.pads || []) {
          const isMember = p.net_name && (posNets.has(p.net_name) || negNets.has(p.net_name));
          if (!isMember) continue;
          if (p.shape === "circle" || p.shape === "round") {
            dpGfx.circle(p.x, p.y, p.width / 2);
          } else {
            const rotRad = (-((p as any).rotation ?? fp.rotation ?? 0) * Math.PI) / 180;
            const hw = p.width / 2;
            const hh = p.height / 2;
            const cos = Math.cos(rotRad);
            const sin = Math.sin(rotRad);
            const corners = [
              { x: -hw, y: -hh },
              { x: hw, y: -hh },
              { x: hw, y: hh },
              { x: -hw, y: hh },
            ].map((pt) => ({
              x: p.x + pt.x * cos - pt.y * sin,
              y: p.y + pt.x * sin + pt.y * cos,
            }));
            dpGfx.moveTo(corners[0].x, corners[0].y);
            for (let i = 1; i < corners.length; i++) dpGfx.lineTo(corners[i].x, corners[i].y);
            dpGfx.closePath();
          }
          dpGfx.fill({ color: 0xef4444, alpha: 0.95 });
        }
      }

      // Highlight member tracks
      for (const t of geometry.tracks || []) {
        if (!isLayerVisible(t.layer)) continue;
        const netName = t.net_name || (t.net_id > 0 ? netIdToName.get(t.net_id) : undefined);
        const isMember = netName && (posNets.has(netName) || negNets.has(netName));
        if (!isMember) continue;
        dpGfx.moveTo(t.x1, t.y1);
        dpGfx.lineTo(t.x2, t.y2);
        dpGfx.stroke({ color: 0xef4444, width: Math.max(0.12, t.width || 0.2), cap: "round", alpha: 0.95 });
      }

      // Highlight member vias
      for (const v of geometry.vias || []) {
        const netName = v.net_name || (v.net_id > 0 ? netIdToName.get(v.net_id) : undefined);
        const isMember = netName && (posNets.has(netName) || negNets.has(netName));
        if (!isMember) continue;
        dpGfx.circle(v.x, v.y, (v.size || 0.6) / 2);
        dpGfx.fill({ color: 0xef4444, alpha: 0.95 });
      }

      // Green connection guides for unrouted connections
      const airwires = (geometry as any).airwires || geometry.ratsnest || [];
      for (const r of airwires) {
        const netName = r.net_name || (r.net_id > 0 ? netIdToName.get(r.net_id) : undefined);
        if (!netName || (!posNets.has(netName) && !negNets.has(netName))) continue;
        const fx = r.from?.x ?? r.x1;
        const fy = r.from?.y ?? r.y1;
        const tx = r.to?.x ?? r.x2;
        const ty = r.to?.y ?? r.y2;
        if (fx == null || fy == null || tx == null || ty == null) continue;
        dpGfx.moveTo(fx, fy);
        dpGfx.lineTo(tx, ty);
        dpGfx.stroke({ color: 0x22c55e, width: 0.08, alpha: 0.9 });
      }
      world.addChild(dpGfx);
    }

    // 9. Component Reference Labels (zoom-dependent + de-duplicated)
    const labelsContainer = new PIXI.Container();
    labelsContainerRef.current = labelsContainer;
    labelsContainer.visible = (titlesVisible || pinNumbersVisible || netNamesVisible) && scaleRef.current > 2.5;
    const placedCoords: Array<{ x: number; y: number }> = [];
    const canPlaceLabel = (x: number, y: number, minDist = 1.4) => {
      if (placedCoords.some((c) => Math.hypot(c.x - x, c.y - y) < minDist)) return false;
      placedCoords.push({ x, y });
      return true;
    };

    if (titlesVisible && geometry.footprints) {
      const seenLabels = new Set<string>();
      for (const fp of geometry.footprints) {
        if (!fp.ref || fp.ref === "G***" || seenLabels.has(fp.ref)) continue;
        if (!canPlaceLabel(fp.x, fp.y, 1.8)) continue;
        seenLabels.add(fp.ref);
        const txt = new PIXI.Text({
          text: fp.ref,
          style: {
            fontFamily: "JetBrains Mono, monospace",
            fontSize: 48,
            fill: isLight ? 0x0f172a : 0xf1efe7,
          },
        });
        txt.scale.set(0.013);
        txt.position.set(fp.x - 0.6, fp.y - 0.9);
        labelsContainer.addChild(txt);
      }
    }

    if ((pinNumbersVisible || netNamesVisible) && geometry.footprints) {
      for (const fp of geometry.footprints) {
        for (const p of fp.pads || []) {
          const padSize = Math.max(p.width || 0, p.height || 0);
          if (pinNumbersVisible && p.id && padSize >= 0.45 && canPlaceLabel(p.x, p.y, 0.75)) {
            const pinTxt = new PIXI.Text({
              text: String(p.id),
              style: {
                fontFamily: "JetBrains Mono, monospace",
                fontSize: 36,
                fill: isLight ? 0x0f172a : 0xffffff,
              },
            });
            pinTxt.anchor.set(0.5);
            pinTxt.scale.set(0.008);
            pinTxt.position.set(p.x, p.y);
            labelsContainer.addChild(pinTxt);
          }
          if (netNamesVisible && p.net_name && padSize >= 0.85 && canPlaceLabel(p.x, p.y + 0.45, 1.1)) {
            const netTxt = new PIXI.Text({
              text: p.net_name,
              style: {
                fontFamily: "JetBrains Mono, monospace",
                fontSize: 32,
                fill: 0xfacc15,
              },
            });
            netTxt.anchor.set(0.5);
            netTxt.scale.set(0.0075);
            netTxt.position.set(p.x, p.y + 0.45);
            labelsContainer.addChild(netTxt);
          }
        }
      }
    }

    if (netNamesVisible && geometry.tracks) {
      for (const t of geometry.tracks) {
        if (!isLayerVisible(t.layer)) continue;
        const netName = t.net_name || (t.net_id > 0 ? netIdToName.get(t.net_id) : undefined);
        if (!netName) continue;
        const dx = t.x2 - t.x1;
        const dy = t.y2 - t.y1;
        const len = Math.hypot(dx, dy);
        if (len < 3.0) continue;
        const mx = (t.x1 + t.x2) / 2;
        const my = (t.y1 + t.y2) / 2;
        if (!canPlaceLabel(mx, my, 2.2)) continue;
        let angle = Math.atan2(dy, dx);
        if (angle > Math.PI / 2 || angle < -Math.PI / 2) angle += Math.PI;
        const trTxt = new PIXI.Text({
          text: netName,
          style: {
            fontFamily: "JetBrains Mono, monospace",
            fontSize: 32,
            fill: 0xe2e8f0,
          },
        });
        trTxt.anchor.set(0.5);
        trTxt.scale.set(0.0075);
        trTxt.rotation = angle;
        trTxt.position.set(mx, my);
        labelsContainer.addChild(trTxt);
      }
    }
    world.addChild(labelsContainer);
  }, [appReady, geometry, visibility, selectedObject, activeHighlightNet, selectedDiffPair, isLight, netIdToName]);

  // Mouse handlers: wheel zoom (cursor-centered, non-passive), drag pan, hover hit-test, click select
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const onWheelNative = (e: WheelEvent) => {
      e.preventDefault();
      const rect = host.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const curScale = scaleRef.current;
      const curOffset = offsetRef.current;
      const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
      const nextScale = Math.max(0.5, Math.min(200, curScale * factor));
      const wx = (mx - curOffset.x) / curScale;
      const wy = (my - curOffset.y) / curScale;
      setScale(nextScale);
      setOffset({ x: mx - wx * nextScale, y: my - wy * nextScale });
    };
    host.addEventListener("wheel", onWheelNative, { passive: false });
    return () => host.removeEventListener("wheel", onWheelNative);
  }, []);

  const handleMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    isDraggingRef.current = true;
    dragMovedRef.current = false;
    dragStartRef.current = { x: e.clientX - offset.x, y: e.clientY - offset.y };
  };

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = hostRef.current?.getBoundingClientRect();
    if (!rect) return;
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const wx = (mx - offset.x) / scale;
    const wy = (my - offset.y) / scale;
    setCursorMm({ x: wx, y: wy });

    if (isDraggingRef.current) {
      dragMovedRef.current = true;
      setOffset({ x: e.clientX - dragStartRef.current.x, y: e.clientY - dragStartRef.current.y });
      return;
    }

    // Lightweight hit-test for pads
    let found: typeof hoveredTooltip = null;
    for (const fp of geometry.footprints || []) {
      for (const p of fp.pads || []) {
        const hw = Math.max(0.4, p.width / 2);
        const hh = Math.max(0.4, p.height / 2);
        if (Math.abs(wx - p.x) <= hw && Math.abs(wy - p.y) <= hh) {
          found = {
            netName: p.net_name || "(unconnected)",
            objType: "Pad",
            ref: fp.ref,
            pad: p.id,
            layer: p.layers?.[0],
            x: mx,
            y: my,
          };
          break;
        }
      }
      if (found) break;
    }
    setHoveredTooltip(found);
    setHoveredNet(found && found.netName !== "(unconnected)" ? found.netName : null);
  };

  const handleMouseUp = (e: React.MouseEvent<HTMLDivElement>) => {
    const wasMoved = dragMovedRef.current;
    isDraggingRef.current = false;
    if (wasMoved || !onSelectObject) return;

    const rect = hostRef.current?.getBoundingClientRect();
    if (!rect) return;
    const wx = (e.clientX - rect.left - offset.x) / scale;
    const wy = (e.clientY - rect.top - offset.y) / scale;

    for (const fp of geometry.footprints || []) {
      for (const p of fp.pads || []) {
        const hw = Math.max(0.4, p.width / 2);
        const hh = Math.max(0.4, p.height / 2);
        if (Math.abs(wx - p.x) <= hw && Math.abs(wy - p.y) <= hh) {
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
          if (onSelectNet && p.net_name) onSelectNet(p.net_name);
          return;
        }
      }
    }
    onSelectObject(null);
  };

  const badgeColors =
    badgeTone === "lime"
      ? "bg-lime-500/15 text-lime-400 border-lime-500/30"
      : badgeTone === "danger"
      ? "bg-red-500/15 text-red-400 border-red-500/30"
      : badgeTone === "champagne"
      ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
      : "bg-zinc-800 text-zinc-300 border-zinc-700";

  if (webglFailed) {
    return <Canvas2DFallback {...props} />;
  }

  return (
    <div
      className={`relative flex flex-col w-full h-full overflow-hidden rounded-lg border ${
        isLight ? "bg-slate-50 border-slate-200" : "bg-[#0d0e0c] border-[#262922]"
      }`}
    >
      {/* Top Toolbar */}
      <div
        className={`flex items-center justify-between px-3 py-1.5 border-b text-xs ${
          isLight ? "bg-white border-slate-200 text-slate-700" : "bg-[#141612] border-[#262922] text-zinc-300"
        }`}
      >
        <div className="flex items-center gap-2">
          <span className="font-mono font-semibold tracking-wider uppercase">{title}</span>
          {badge && <span className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${badgeColors}`}>{badge}</span>}
        </div>

        <div className="flex items-center gap-1.5">
          {(geometry.layers || ["F.Cu", "B.Cu"]).map((l) => {
            const vis = visibility?.layers?.[l] ?? true;
            const cssCol = getLayerColorCss(l, isLight);
            return (
              <button
                key={l}
                onClick={() => onToggleLayer?.(l)}
                className={`px-1.5 py-0.5 rounded text-[10px] font-mono border transition-opacity ${
                  vis ? "opacity-100" : "opacity-40"
                }`}
                style={{
                  borderColor: cssCol,
                  color: cssCol,
                }}
              >
                {l}
              </button>
            );
          })}
          <button
            onClick={() => {
              const nextScale = Math.min(200, scale * 1.25);
              const cx = canvasSize.width / 2;
              const cy = canvasSize.height / 2;
              const wx = (cx - offset.x) / scale;
              const wy = (cy - offset.y) / scale;
              setScale(nextScale);
              setOffset({ x: cx - wx * nextScale, y: cy - wy * nextScale });
            }}
            className="p-1 rounded hover:bg-white/10"
            title="Zoom In"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => {
              const nextScale = Math.max(0.5, scale / 1.25);
              const cx = canvasSize.width / 2;
              const cy = canvasSize.height / 2;
              const wx = (cx - offset.x) / scale;
              const wy = (cy - offset.y) / scale;
              setScale(nextScale);
              setOffset({ x: cx - wx * nextScale, y: cy - wy * nextScale });
            }}
            className="p-1 rounded hover:bg-white/10"
            title="Zoom Out"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={fitToView}
            className="px-1.5 py-0.5 rounded hover:bg-white/10 flex items-center gap-1 font-mono text-[10px]"
            title="Fit to Viewport"
          >
            <Maximize2 className="w-3 h-3" />
            FIT
          </button>
        </div>
      </div>

      {/* PixiJS WebGL Viewport */}
      <div className="relative flex-1 w-full h-full overflow-hidden">
        <div
          ref={hostRef}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={() => {
            isDraggingRef.current = false;
            setHoveredTooltip(null);
            setHoveredNet(null);
          }}
          className="w-full h-full cursor-grab active:cursor-grabbing select-none overflow-hidden"
        />

        {selectedDiffPair && onClearDiffPair && (
          <button
            type="button"
            onClick={onClearDiffPair}
            className="ml-2 rounded px-2 py-0.5 text-[11px] font-medium bg-red-500/20 text-red-400 hover:bg-red-500/30 ring-1 ring-red-500/40 transition-colors"
          >
            Clear highlights
          </button>
        )}
        {/* Millimeter Rulers */}
        {(visibility?.guides?.rulers ?? true) && (
          <>
            <div
              className={`pointer-events-none absolute top-0 left-5 right-0 h-4 border-b overflow-hidden text-[9px] font-mono ${
                isLight ? "bg-white/85 border-slate-200 text-slate-500" : "bg-[#141612]/85 border-[#262922] text-zinc-500"
              }`}
            >
              {(() => {
                const step = scale >= 8 ? 5 : scale >= 2 ? 10 : 25;
                const startMm = Math.floor(-offset.x / scale / step) * step;
                const endMm = Math.ceil((canvasSize.width - offset.x) / scale / step) * step;
                const ticks: React.ReactNode[] = [];
                for (let mm = startMm; mm <= endMm; mm += step) {
                  const px = mm * scale + offset.x - 20;
                  if (px < 0 || px > canvasSize.width) continue;
                  ticks.push(
                    <span
                      key={mm}
                      className="absolute top-0 border-l border-current pl-0.5 leading-4"
                      style={{ left: px }}
                    >
                      {mm}
                    </span>
                  );
                }
                return ticks;
              })()}
            </div>
            <div
              className={`pointer-events-none absolute top-4 left-0 bottom-0 w-5 border-r overflow-hidden text-[9px] font-mono ${
                isLight ? "bg-white/85 border-slate-200 text-slate-500" : "bg-[#141612]/85 border-[#262922] text-zinc-500"
              }`}
            >
              {(() => {
                const step = scale >= 8 ? 5 : scale >= 2 ? 10 : 25;
                const startMm = Math.floor(-offset.y / scale / step) * step;
                const endMm = Math.ceil((canvasSize.height - offset.y) / scale / step) * step;
                const ticks: React.ReactNode[] = [];
                for (let mm = startMm; mm <= endMm; mm += step) {
                  const py = mm * scale + offset.y - 16;
                  if (py < 0 || py > canvasSize.height) continue;
                  ticks.push(
                    <span
                      key={mm}
                      className="absolute left-0 border-t border-current pt-0.5 px-0.5 leading-none"
                      style={{ top: py }}
                    >
                      {mm}
                    </span>
                  );
                }
                return ticks;
              })()}
            </div>
          </>
        )}
      </div>

      {/* Hover Tooltip */}
      {hoveredTooltip && (
        <div
          className="pointer-events-none absolute z-20 px-2 py-1 rounded text-[11px] font-mono bg-black/85 text-zinc-100 border border-zinc-700 shadow-lg"
          style={{ left: hoveredTooltip.x + 12, top: hoveredTooltip.y + 12 }}
        >
          <div className="font-semibold text-amber-300">
            {hoveredTooltip.ref}.{hoveredTooltip.pad}
          </div>
          <div>Net: {hoveredTooltip.netName}</div>
        </div>
      )}

      {/* Bottom Status Bar */}
      <div
        className={`flex items-center justify-between px-3 py-1 border-t text-[10px] font-mono ${
          isLight ? "bg-white border-slate-200 text-slate-600" : "bg-[#141612] border-[#262922] text-zinc-400"
        }`}
      >
        <div className="flex items-center gap-2">
          <Crosshair className="w-3 h-3" />
          {cursorMm ? `X: ${cursorMm.x.toFixed(2)} mm  Y: ${cursorMm.y.toFixed(2)} mm` : "X: —  Y: —"}
        </div>
        <div>{Math.round(scale * 10)}%</div>
      </div>
    </div>
  );
};
