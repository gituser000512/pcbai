import React, { useRef, useEffect, useState, useCallback, useMemo } from "react";
import * as PIXI from "pixi.js";
import type {
  GeometryData,
  BoardVisibilityState,
  SelectedBoardObject,
} from "../types";
import { ZoomIn, ZoomOut, Maximize2, Crosshair } from "lucide-react";
import { useTheme } from "../context/ThemeContext";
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
    const drcVisible = visibility?.guides?.clearance ?? true;
    const gridVisible = visibility?.guides?.grid ?? true;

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

    // 2. Filled Copper Zones
    if (planesVisible && geometry.zones && geometry.zones.length > 0) {
      const zonesGfx = new PIXI.Graphics();
      for (const z of geometry.zones) {
        for (const poly of z.polygons || []) {
          if (!isLayerVisible(poly.layer)) continue;
          const pts = poly.points;
          if (!pts || pts.length < 3) continue;
          const col = getLayerColorNum(poly.layer, isLight);
          zonesGfx.moveTo(pts[0][0], pts[0][1]);
          for (let i = 1; i < pts.length; i++) {
            zonesGfx.lineTo(pts[i][0], pts[i][1]);
          }
          zonesGfx.closePath();
          zonesGfx.fill({ color: col, alpha: activeHighlightNet ? 0.08 : 0.14 });
          zonesGfx.stroke({ color: col, width: 0.08, alpha: 0.25 });
        }
      }
      world.addChild(zonesGfx);
    }

    // 3. Tracks grouped by copper layer (bottom to top, dynamic)
    if (tracesVisible && geometry.tracks && geometry.tracks.length > 0) {
      const tracksGfx = new PIXI.Graphics();
      const orderedTracks = [...geometry.tracks].sort(
        (a, b) => getLayerDrawOrder(a.layer) - getLayerDrawOrder(b.layer)
      );

      for (const t of orderedTracks) {
        if (!isLayerVisible(t.layer)) continue;
        const netName = t.net_id > 0 ? netIdToName.get(t.net_id) : undefined;
        const isMatch = Boolean(activeHighlightNet && netName === activeHighlightNet);
        const alpha = activeHighlightNet ? (isMatch ? 1.0 : 0.18) : 0.92;
        const col = isMatch ? 0xfacc15 : getLayerColorNum(t.layer, isLight);
        const w = Math.max(0.08, t.width || 0.2);

        tracksGfx.moveTo(t.x1, t.y1);
        tracksGfx.lineTo(t.x2, t.y2);
        tracksGfx.stroke({ color: col, width: w, cap: "round", alpha });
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
          const col = isSilk ? (isLight ? 0x1e293b : 0xe5e7eb) : isCrtYd ? 0x94a3b8 : 0xd4af37;
          const alpha = (activeHighlightNet ? 0.3 : 0.8) * (isCrtYd ? 0.45 : 1.0);
          const w = Math.max(0.06, g.width || 0.12);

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
          const alpha = activeHighlightNet ? (isNetMatch ? 1.0 : 0.2) : 0.95;
          const isSmd = p.type !== "thru_hole" && p.type !== "np_thru_hole";
          const padLayer = p.layers?.[0] || (fp as any).layer || "F.Cu";
          const fillCol =
            p.net_id > 0
              ? isSmd
                ? getLayerColorNum(padLayer, isLight)
                : 0xd4af37
              : 0x6e6d64;
          const strokeCol = isNetMatch ? 0xfacc15 : isSelected ? 0xc7e66b : 0x111210;
          const strokeW = isNetMatch || isSelected ? 0.1 : 0.02;

          if (p.type === "np_thru_hole") {
            padsGfx.circle(p.x, p.y, Math.max(0.2, p.width / 2));
            padsGfx.fill({ color: 0x0b0c0a, alpha });
            padsGfx.stroke({ color: 0x64748b, width: 0.05, alpha });
            continue;
          }

          if (p.shape === "circle" || p.shape === "round") {
            padsGfx.circle(p.x, p.y, p.width / 2);
            padsGfx.fill({ color: fillCol, alpha });
            if (isNetMatch || isSelected) padsGfx.stroke({ color: strokeCol, width: strokeW, alpha });
          } else if (p.shape === "oval") {
            padsGfx.ellipse(p.x, p.y, p.width / 2, p.height / 2);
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
            padsGfx.stroke({ color: strokeCol, width: isNetMatch || isSelected ? 0.15 : 0.05, alpha });
          }

          if (p.type === "thru_hole") {
            padsGfx.circle(p.x, p.y, Math.max(0.15, p.width / 4));
            padsGfx.fill({ color: 0x111210, alpha });
          }
        }
      }
      world.addChild(padsGfx);
    }

    // 6. Vias
    if (viasVisible && geometry.vias && geometry.vias.length > 0) {
      const viasGfx = new PIXI.Graphics();
      for (const v of geometry.vias) {
        const netName = v.net_id > 0 ? netIdToName.get(v.net_id) : undefined;
        const isMatch = Boolean(activeHighlightNet && netName === activeHighlightNet);
        const alpha = activeHighlightNet ? (isMatch ? 1.0 : 0.25) : 1.0;
        const r = (v.size || 0.8) / 2;
        const dr = (v.drill || 0.4) / 2;

        viasGfx.circle(v.x, v.y, r);
        viasGfx.fill({ color: isMatch ? 0xfacc15 : 0x94a3b8, alpha: alpha * 0.85 });
        viasGfx.circle(v.x, v.y, dr);
        viasGfx.fill({ color: 0x111210, alpha });
      }
      world.addChild(viasGfx);
    }

    // 7. Ratsnest
    if (ratsnestVisible && geometry.ratsnest && geometry.ratsnest.length > 0) {
      const ratsGfx = new PIXI.Graphics();
      for (const r of geometry.ratsnest) {
        const isMatch = Boolean(activeHighlightNet && r.net_name === activeHighlightNet);
        const alpha = activeHighlightNet ? (isMatch ? 0.95 : 0.12) : 0.55;
        ratsGfx.moveTo(r.from.x, r.from.y);
        ratsGfx.lineTo(r.to.x, r.to.y);
        ratsGfx.stroke({ color: isMatch ? 0xfacc15 : 0x38bdf8, width: 0.08, alpha });
      }
      world.addChild(ratsGfx);
    }

    // 8. DRC Violations
    if (drcVisible && geometry.drc_violations && geometry.drc_violations.length > 0) {
      const drcGfx = new PIXI.Graphics();
      for (const v of geometry.drc_violations) {
        const vx = (v as any).x_mm ?? (v as any).x;
        const vy = (v as any).y_mm ?? (v as any).y;
        if (vx == null || vy == null) continue;
        drcGfx.circle(vx, vy, 0.8);
        drcGfx.stroke({ color: 0xef4444, width: 0.18, alpha: 0.9 });
      }
      world.addChild(drcGfx);
    }

    // 9. Component Reference Labels (zoom-dependent + de-duplicated)
    const labelsContainer = new PIXI.Container();
    labelsContainerRef.current = labelsContainer;
    labelsContainer.visible = titlesVisible && scaleRef.current > 3;
    if (geometry.footprints) {
      const seenLabels = new Set<string>();
      const placedCoords: Array<{ x: number; y: number }> = [];
      for (const fp of geometry.footprints) {
        if (!fp.ref || fp.ref === "G***" || seenLabels.has(fp.ref)) continue;
        const tooClose = placedCoords.some((c) => Math.hypot(c.x - fp.x, c.y - fp.y) < 1.8);
        if (tooClose) continue;
        seenLabels.add(fp.ref);
        placedCoords.push({ x: fp.x, y: fp.y });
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
    world.addChild(labelsContainer);
  }, [appReady, geometry, visibility, selectedObject, activeHighlightNet, isLight, netIdToName]);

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
          <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
            WebGL
          </span>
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
