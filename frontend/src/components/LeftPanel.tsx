import React, { useState, useMemo, useRef, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ChevronDown,
  ChevronRight,
  MoreVertical,
  SlidersHorizontal,
  Sparkles,
  Paperclip,
  ArrowRight,
  Minus,
  AlertTriangle,
  Info,
  Maximize2,
  Minimize2,
} from "lucide-react";
import type {
  BoardMetadata,
  BoardAnalysis,
  BoardIssuesReport,
  BoardSetupConfig,
  GeometryData,
  Solution,
  SelectedBoardObject,
  AutoFixProposal,
} from "../types";
import type { CooperChatMessage } from "./PCBWorkspace";

export interface LeftPanelProps {
  activeBoard: BoardMetadata;
  analysis: BoardAnalysis | null;
  geometry: GeometryData;
  activeGeometry: GeometryData;
  setupConfig: BoardSetupConfig | null;
  solutions: Solution[];
  boardIssues?: BoardIssuesReport | null;
  isAutoFixing?: boolean;
  onAutoFix?: (solutionId?: string) => void;
  autoFixPreview?: { solutionId?: string; proposed_modifications: AutoFixProposal[] } | null;
  onPreviewAutoFix?: (solutionId?: string) => void;
  onCancelAutoFixPreview?: () => void;
  selectedRevIdx: number;
  onSelectRevIdx: (idx: number) => void;
  selectedNet: string | null;
  onSelectNet: (net: string | null) => void;
  selectedObject: SelectedBoardObject | null;
  onSelectObject: (obj: SelectedBoardObject | null) => void;
  chatMessages: CooperChatMessage[];
  chatInput: string;
  isChatLoading: boolean;
  onChatInputChange: (val: string) => void;
  onSendChatMessage: (customMsg?: string) => void;
  onApprovalDecision?: (messageIdx: number, actionId: string, approve: boolean) => void;
  revisionsOpen: boolean;
  setRevisionsOpen: React.Dispatch<React.SetStateAction<boolean>>;
  anomaliesOpen: boolean;
  setAnomaliesOpen: React.Dispatch<React.SetStateAction<boolean>>;
  nexusOpen: boolean;
  setNexusOpen: React.Dispatch<React.SetStateAction<boolean>>;
}

/** SVG icons for EDA timeline */
const RoutingIcon = ({ className = "w-4 h-4" }: { className?: string }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none">
    <path d="M4 6H9C10.6569 6 12 7.34315 12 9V15C12 16.6569 13.3431 18 15 18H20" stroke="#F59E0B" strokeWidth="2.2" strokeLinecap="round" />
    <circle cx="4" cy="6" r="2.2" fill="#F59E0B" />
    <circle cx="20" cy="18" r="2.2" fill="#F59E0B" />
  </svg>
);

const ViaMetricIcon = ({ className = "w-3.5 h-3.5 text-amber-500" }: { className?: string }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none">
    <circle cx="12" cy="12" r="5.5" stroke="#F59E0B" strokeWidth="2.2" />
    <circle cx="12" cy="12" r="1.8" fill="#F59E0B" />
  </svg>
);

const TraceIcon = ({ className = "w-3.5 h-3.5 text-amber-500" }: { className?: string }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" stroke="#F59E0B" strokeWidth="2.2" strokeLinecap="round">
    <line x1="5" y1="19" x2="19" y2="5" />
  </svg>
);

function formatDuration(sec?: number): string {
  if (!sec || sec <= 0) return "< 1 min";
  if (sec < 60) return `${Math.round(sec)}s`;
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return s > 0 ? `${m}m ${s}s` : `${m} min`;
}

export const LeftPanel: React.FC<LeftPanelProps> = ({
  activeBoard,
  analysis,
  geometry,
  activeGeometry,
  setupConfig,
  solutions,
  boardIssues = null,
  isAutoFixing = false,
  onAutoFix,
  autoFixPreview = null,
  onPreviewAutoFix,
  onCancelAutoFixPreview,
  selectedRevIdx,
  onSelectRevIdx,
  selectedNet,
  onSelectNet,
  selectedObject: _selectedObject,
  onSelectObject,
  chatMessages,
  chatInput,
  isChatLoading,
  onChatInputChange,
  onSendChatMessage,
  onApprovalDecision,
  revisionsOpen,
  setRevisionsOpen,
  anomaliesOpen,
  setAnomaliesOpen,
  nexusOpen,
  setNexusOpen,
}) => {
  const [showSuggestionsDrawer, setShowSuggestionsDrawer] = useState(false);
  const chatScrollRef = useRef<HTMLDivElement>(null);

  // ─── Sidebar Width, Section Weights, Maximize/Restore & Persistence ───
  type SectionKey = "revisions" | "anomalies" | "nexus";
  const LAYOUT_STORAGE_KEY = "pcbai_left_sidebar_layout_v1";
  const MIN_SIDEBAR_WIDTH = 280;
  const MAX_SIDEBAR_WIDTH = 640;
  const MIN_SECTION_HEIGHT: Record<SectionKey, number> = {
    revisions: 110,
    anomalies: 120,
    nexus: 160,
  };

  const clampSidebarWidth = (w: number) => {
    const viewportMax = typeof window !== "undefined" ? Math.max(MIN_SIDEBAR_WIDTH, Math.floor(window.innerWidth * 0.55)) : MAX_SIDEBAR_WIDTH;
    return Math.max(MIN_SIDEBAR_WIDTH, Math.min(Math.min(MAX_SIDEBAR_WIDTH, viewportMax), w));
  };

  const [sidebarWidth, setSidebarWidth] = useState<number>(() => {
    try {
      const raw = localStorage.getItem(LAYOUT_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (typeof parsed.sidebarWidth === "number" && Number.isFinite(parsed.sidebarWidth)) {
          return clampSidebarWidth(parsed.sidebarWidth);
        }
      }
    } catch {
      // ignore storage errors
    }
    return 360;
  });

  const [sectionWeights, setSectionWeights] = useState<Record<SectionKey, number>>(() => {
    try {
      const raw = localStorage.getItem(LAYOUT_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        const w = parsed?.sectionWeights;
        if (
          w &&
          typeof w.revisions === "number" &&
          typeof w.anomalies === "number" &&
          typeof w.nexus === "number" &&
          w.revisions > 0 &&
          w.anomalies > 0 &&
          w.nexus > 0
        ) {
          return w;
        }
      }
    } catch {
      // ignore storage errors
    }
    return { revisions: 0.24, anomalies: 0.28, nexus: 0.48 };
  });

  const [maximizedSection, setMaximizedSection] = useState<SectionKey | null>(null);
  const preMaximizeOpenRef = useRef<{ revisions: boolean; anomalies: boolean; nexus: boolean } | null>(null);

  // Restore open/collapsed states once on mount if saved
  const didRestoreOpenRef = useRef(false);
  useEffect(() => {
    if (didRestoreOpenRef.current) return;
    didRestoreOpenRef.current = true;
    try {
      const raw = localStorage.getItem(LAYOUT_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (typeof parsed.revisionsOpen === "boolean") setRevisionsOpen(parsed.revisionsOpen);
        if (typeof parsed.anomaliesOpen === "boolean") setAnomaliesOpen(parsed.anomaliesOpen);
        if (typeof parsed.nexusOpen === "boolean") setNexusOpen(parsed.nexusOpen);
      }
    } catch {
      // ignore storage errors
    }
  }, [setRevisionsOpen, setAnomaliesOpen, setNexusOpen]);

  // Persist layout preferences
  useEffect(() => {
    try {
      localStorage.setItem(
        LAYOUT_STORAGE_KEY,
        JSON.stringify({
          sidebarWidth,
          sectionWeights,
          revisionsOpen,
          anomaliesOpen,
          nexusOpen,
        })
      );
    } catch {
      // ignore storage errors
    }
  }, [sidebarWidth, sectionWeights, revisionsOpen, anomaliesOpen, nexusOpen]);

  // Keep sidebarWidth valid on window resize
  useEffect(() => {
    const onResize = () => {
      setSidebarWidth((prev) => clampSidebarWidth(prev));
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const revisionsSectionRef = useRef<HTMLDivElement>(null);
  const anomaliesSectionRef = useRef<HTMLDivElement>(null);
  const nexusSectionRef = useRef<HTMLDivElement>(null);
  const sectionRefs: Record<SectionKey, React.RefObject<HTMLDivElement | null>> = {
    revisions: revisionsSectionRef,
    anomalies: anomaliesSectionRef,
    nexus: nexusSectionRef,
  };

  const toggleMaximizeSection = (key: SectionKey) => {
    if (maximizedSection === key) {
      // Restore previous open states
      setMaximizedSection(null);
      if (preMaximizeOpenRef.current) {
        setRevisionsOpen(preMaximizeOpenRef.current.revisions);
        setAnomaliesOpen(preMaximizeOpenRef.current.anomalies);
        setNexusOpen(preMaximizeOpenRef.current.nexus);
        preMaximizeOpenRef.current = null;
      }
    } else {
      if (!maximizedSection) {
        preMaximizeOpenRef.current = {
          revisions: revisionsOpen,
          anomalies: anomaliesOpen,
          nexus: nexusOpen,
        };
      }
      setMaximizedSection(key);
      if (key === "revisions") setRevisionsOpen(true);
      if (key === "anomalies") setAnomaliesOpen(true);
      if (key === "nexus") setNexusOpen(true);
    }
  };

  const startWidthResize = (e: React.PointerEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startWidth = sidebarWidth;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";

    const onMove = (ev: PointerEvent) => {
      const next = clampSidebarWidth(startWidth + (ev.clientX - startX));
      setSidebarWidth(next);
    };
    const onUp = () => {
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const startSectionResize = (topKey: SectionKey, bottomKey: SectionKey) => (e: React.PointerEvent) => {
    e.preventDefault();
    const topEl = sectionRefs[topKey].current;
    const bottomEl = sectionRefs[bottomKey].current;
    if (!topEl || !bottomEl) return;

    const startY = e.clientY;
    const startTopH = topEl.getBoundingClientRect().height;
    const startBottomH = bottomEl.getBoundingClientRect().height;
    const combinedH = startTopH + startBottomH;
    const minTop = MIN_SECTION_HEIGHT[topKey];
    const minBottom = MIN_SECTION_HEIGHT[bottomKey];
    if (combinedH <= minTop + minBottom) return;

    const startTopW = sectionWeights[topKey];
    const startBottomW = sectionWeights[bottomKey];
    const combinedW = startTopW + startBottomW;

    document.body.style.cursor = "row-resize";
    document.body.style.userSelect = "none";

    const onMove = (ev: PointerEvent) => {
      const dy = ev.clientY - startY;
      const newTopH = Math.max(minTop, Math.min(combinedH - minBottom, startTopH + dy));
      const ratio = newTopH / combinedH;
      setSectionWeights((prev) => ({
        ...prev,
        [topKey]: Math.max(0.05, combinedW * ratio),
        [bottomKey]: Math.max(0.05, combinedW * (1 - ratio)),
      }));
    };
    const onUp = () => {
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const getSectionFlexStyle = (key: SectionKey, isOpen: boolean): React.CSSProperties => {
    if (maximizedSection) {
      if (maximizedSection === key) {
        return { flex: "1 1 0px", minHeight: 0 };
      }
      return { display: "none" };
    }
    if (!isOpen) {
      return { flex: "0 0 auto" };
    }
    return {
      flex: `${sectionWeights[key]} 1 0px`,
      minHeight: `${MIN_SECTION_HEIGHT[key]}px`,
    };
  };

  // Auto-scroll chat to bottom on new messages
  useEffect(() => {
    if (chatScrollRef.current) {
      chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
    }
  }, [chatMessages, isChatLoading]);

  // 1. Dynamic Extraction of All Nets from Current PCB
  const allNetsList = useMemo(() => {
    const netSet = new Set<string>();
    geometry.footprints.forEach((fp) => {
      fp.pads.forEach((p) => {
        if (p.net_name && p.net_name.trim()) netSet.add(p.net_name);
      });
    });
    (geometry.ratsnest || []).forEach((r) => {
      if (r.net_name && r.net_name.trim()) netSet.add(r.net_name);
    });
    (geometry.zones || []).forEach((z) => {
      if (z.net_name && z.net_name.trim()) netSet.add(z.net_name);
    });
    return Array.from(netSet);
  }, [geometry]);

  // 2. Dynamic Net Classification from Actual Board Nets
  const netClassification = useMemo(() => {
    const highSpeed: string[] = [];
    const mediumSpeed: string[] = [];
    const lowSpeed: string[] = [];
    const power: string[] = [];
    const ground: string[] = [];
    const general: string[] = [];

    allNetsList.forEach((n) => {
      const upper = n.toUpperCase();
      if (upper === "GND" || upper === "VSS" || upper === "0V" || upper.includes("GROUND")) {
        ground.push(n);
      } else if (
        /(^|[^A-Z0-9])(\+?\d+V\d*|VCC|VDD|VDDP|VEXT|VBAT|VSYS|VIN|VBUS|AVDD|DVDD|IOVDD|PWR)/.test(upper) ||
        upper.startsWith("+")
      ) {
        power.push(n);
      } else if (
        upper.includes("USB") ||
        upper.includes("DIFF") ||
        upper.includes("ETH") ||
        upper.includes("PCIE") ||
        upper.includes("LVDS") ||
        upper.includes("DP") ||
        upper.includes("DM") ||
        upper.includes("D+") ||
        upper.includes("D-")
      ) {
        highSpeed.push(n);
      } else if (
        upper.includes("CAN") ||
        upper.includes("SPI") ||
        upper.includes("I2C") ||
        upper.includes("SCL") ||
        upper.includes("SDA") ||
        upper.includes("UART") ||
        upper.includes("TX") ||
        upper.includes("RX") ||
        upper.includes("SWD") ||
        upper.includes("CLK")
      ) {
        mediumSpeed.push(n);
      } else if (
        upper.includes("RESET") ||
        upper.includes("RST") ||
        upper.includes("LED") ||
        upper.includes("BTN") ||
        upper.includes("KEY") ||
        upper.includes("SW") ||
        upper.startsWith("NET-") ||
        upper.includes("EN")
      ) {
        lowSpeed.push(n);
      } else {
        general.push(n);
      }
    });

    const categories = [
      { type: "high_speed", nets: highSpeed },
      { type: "medium_speed", nets: mediumSpeed },
      { type: "low_speed", nets: lowSpeed },
      { type: "power", nets: power },
      { type: "ground", nets: ground },
    ];
    if (general.length > 0) {
      categories.push({ type: "general_signal", nets: general });
    }

    return categories
      .filter((c) => c.nets.length > 0)
      .map((c) => ({
        type: c.type,
        count: c.nets.length,
        examples: c.nets.slice(0, 4),
      }));
  }, [allNetsList]);

  // 3. Dynamic Copper Planes & Regions Analysis across ALL copper layers
  const zoneAnalysis = useMemo(() => {
    const zones = geometry.zones || [];
    const gndZones = zones.filter((z) => z.net_name.toUpperCase().includes("GND"));
    const layerCounts: Record<string, number> = {};
    (geometry.layers || []).forEach((lyr) => {
      layerCounts[lyr] = gndZones.reduce(
        (acc, z) => acc + (z.polygons ?? []).filter((p) => p.layer === lyr).length,
        0
      );
    });
    const layerSummaryParts = Object.entries(layerCounts)
      .filter(([, cnt]) => cnt > 0)
      .map(([lyr, cnt]) => `${cnt} region${cnt !== 1 ? "s" : ""} on ${lyr}`);
    const fCuCount = gndZones.reduce(
      (acc, z) => acc + (z.polygons ?? []).filter((p) => p.layer === "F.Cu").length,
      0
    );
    const bCuCount = gndZones.reduce(
      (acc, z) => acc + (z.polygons ?? []).filter((p) => p.layer === "B.Cu").length,
      0
    );
    return {
      totalZones: zones.length,
      gndZonesCount: gndZones.length,
      layerCounts,
      fCuCount,
      bCuCount,
      layerSummaryText: layerSummaryParts.join(", "),
      hasGndPlane: gndZones.length > 0,
      primaryPlaneNet: gndZones[0]?.net_name || "GND",
    };
  }, [geometry.zones, geometry.layers]);

  // 4. Dynamic Net Classes Analysis
  const netClassesAnalysis = useMemo(() => {
    const definedClasses = setupConfig?.net_classes ? Object.keys(setupConfig.net_classes) : [];
    const nonDefaultClasses = definedClasses.filter((c) => c !== "Default" && c !== "__default__");
    const assignments = setupConfig?.net_assignments || {};
    const zeroAssigned = nonDefaultClasses.filter(
      (c) => Object.values(assignments).filter((assigned) => assigned === c).length === 0
    );
    return {
      definedClasses,
      nonDefaultClasses,
      zeroAssigned,
      hasZeroAssigned: zeroAssigned.length > 0,
    };
  }, [setupConfig]);

  const hasRoutingRun = solutions.length > 0;

  // 5. Dynamic Anomalies Generated from Current Board State (only after routing has run)
  const anomaliesList = useMemo(() => {
    if (!hasRoutingRun) return [];

    const list: Array<{
      id: string;
      type: "warning" | "info";
      phase?: string;
      rule: string;
      title: string;
      text: string;
      netId?: string;
      pinIds?: string;
      componentRef?: string;
      canAutoFix?: boolean;
      fixCategory?: "auto_fixable" | "manual_required";
      manualSteps?: string[];
    }> = [];

    // A. DRC Violations on routed board
    const drcViolations = activeGeometry.drc_violations || [];
    drcViolations.forEach((v, i) => {
      const isWarn = v.severity === "ERROR" || v.severity === "WARNING";
      list.push({
        id: `drc-${i}`,
        type: isWarn ? "warning" : "info",
        phase: isWarn ? "DRC" : "Check",
        rule: v.error_type || "DESIGN_RULE_CHECK",
        title: (v.error_type || "DESIGN_RULE_CHECK").toUpperCase(),
        text: v.description,
        netId: v.net_name || (v.net_id ? `Net ${v.net_id}` : undefined),
        pinIds: v.items && v.items.length > 0 ? v.items.join(", ") : undefined,
        componentRef: v.items && v.items.length > 0 ? v.items[0].split(/[.-]/)[0] : undefined,
      });
    });

    // B. Remaining Unrouted Airwires after routing (with exact router failure reasons when available)
    const activeSol = solutions[selectedRevIdx] || solutions[0];
    const failedAttempts = activeSol?.failed_attempts || [];
    const airwires = activeGeometry.ratsnest || [];
    airwires.slice(0, 50).forEach((rw, i) => {
      const matchedFail = failedAttempts.find(
        (fa) =>
          fa.net_id === rw.net_id ||
          (fa.from_ref === rw.from.ref && fa.from_pad === rw.from.pad && fa.to_ref === rw.to.ref && fa.to_pad === rw.to.pad) ||
          (fa.from_ref === rw.to.ref && fa.from_pad === rw.to.pad && fa.to_ref === rw.from.ref && fa.to_pad === rw.from.pad)
      );
      const reasonSuffix = matchedFail?.reason ? ` Reason: ${matchedFail.reason}.` : "";
      list.push({
        id: `airwire-${i}`,
        type: "warning",
        phase: "Unrouted",
        rule: "ROUTING_UNCONNECTED_AIRWIRE",
        title: "ROUTING_UNCONNECTED_AIRWIRE",
        text: `Unconnected airwire on net '${rw.net_name || rw.net_id}' between ${rw.from.ref}.${rw.from.pad} and ${rw.to.ref}.${rw.to.pad} (${rw.distance_mm.toFixed(1)} mm).${reasonSuffix}`,
        netId: rw.net_name || String(rw.net_id),
        pinIds: `${rw.from.ref}-${rw.from.pad}, ${rw.to.ref}-${rw.to.pad}`,
        componentRef: rw.from.ref,
        canAutoFix: true,
        fixCategory: matchedFail?.reason ? "manual_required" : "auto_fixable",
        manualSteps: matchedFail?.reason
          ? [
              `Router blocker: ${matchedFail.reason}`,
              "Try Auto-Fix (adaptive fine-pitch escape) or nudge adjacent components by 0.3–0.5 mm.",
            ]
          : ["Click Auto-Fix to route this missing connection automatically."],
      });
    });
    if (airwires.length > 50) {
      list.push({
        id: "airwire-overflow",
        type: "warning",
        phase: "Unrouted",
        rule: "ROUTING_UNCONNECTED_AIRWIRE",
        title: `MORE_UNCONNECTED_AIRWIRES (+${airwires.length - 50})`,
        text: `${airwires.length - 50} additional unrouted airwires detected (${airwires.length} total). Use Multi-Seed or Auto-Fix to attempt remaining connections.`,
        canAutoFix: true,
        fixCategory: "auto_fixable",
      });
    }

    // C. Overlapping Pins on Same Net (e.g. Shielding / Dual-pad ground pins)
    const padMap = new Map<string, { ref: string; id: string; net_name: string }[]>();
    geometry.footprints.forEach((fp) => {
      for (let i = 0; i < fp.pads.length; i++) {
        for (let j = i + 1; j < fp.pads.length; j++) {
          const p1 = fp.pads[i];
          const p2 = fp.pads[j];
          if (
            p1.net_name &&
            p1.net_name === p2.net_name &&
            Math.hypot(p1.x - p2.x, p1.y - p2.y) < 0.2
          ) {
            const key = `${fp.ref}:${p1.net_name}`;
            const existing = padMap.get(key) || [];
            existing.push({ ref: fp.ref, id: p1.id, net_name: p1.net_name });
            existing.push({ ref: fp.ref, id: p2.id, net_name: p2.net_name });
            padMap.set(key, existing);
          }
        }
      }
    });

    let overlapIdx = 0;
    padMap.forEach((pads, key) => {
      overlapIdx++;
      const [fpRef, netName] = key.split(":");
      const uniquePinIds = Array.from(new Set(pads.map((p) => `${p.ref}-${p.id}`)));
      list.push({
        id: `overlap-${overlapIdx}`,
        type: "info",
        rule: "ROUTING_OVERLAPPING_PINS_SAME_NET",
        title: "ROUTING_OVERLAPPING_PINS_SAME_NET",
        text: `Pins [${uniquePinIds.join(", ")}] are overlapping but kept in their net '${netName}'. They will be considered as one single pin.`,
        pinIds: uniquePinIds.join(", "),
        componentRef: fpRef,
        netId: netName,
      });
    });

    // D. Copper Planes Protection
    (geometry.zones || []).forEach((z, i) => {
      if (z.net_name) {
        list.push({
          id: `zone-${i}`,
          type: "info",
          rule: "ROUTING_SIGNAL_PLANE_PROTECTED",
          title: "ROUTING_SIGNAL_PLANE_PROTECTED",
          text: `Signal plane of net ${z.net_name} on layer ${z.layers.join(", ")} will be protected during routing.`,
          netId: z.net_name,
        });
      }
    });

    // E. Router Job Specific Warnings from backend
    if (activeSol?.comparison?.warnings) {
      activeSol.comparison.warnings.forEach((w: string, i: number) => {
        list.push({
          id: `sol-warn-${i}`,
          type: "warning",
          phase: "Router",
          rule: "ROUTING_CONSTRAINT_WARNING",
          title: "ROUTING_CONSTRAINT_WARNING",
          text: w,
          canAutoFix: false,
          fixCategory: "manual_required",
        });
      });
    }

    // F. Unified Backend Issue Classifier (Auto-Fix vs Manual Fix + KiCad CLI items)
    if (boardIssues?.issues) {
      boardIssues.issues.forEach((bi) => {
        if (bi.rule_type === "ROUTING_UNCONNECTED_AIRWIRE") return; // Already merged in B with live ratsnest
        list.push({
          id: `bi-${bi.issue_id}`,
          type: bi.severity === "error" || bi.severity === "warning" ? "warning" : "info",
          phase: bi.source === "kicad-cli" ? "KiCad CLI" : bi.can_auto_fix ? "Auto-Fix" : "Manual",
          rule: bi.rule_type,
          title: bi.title,
          text: bi.description,
          netId: bi.net_name || undefined,
          componentRef: bi.component_ref || undefined,
          canAutoFix: bi.can_auto_fix,
          fixCategory: bi.category,
          manualSteps: bi.manual_steps,
        });
      });
    }

    return list;
  }, [hasRoutingRun, activeGeometry, geometry, solutions, selectedRevIdx, boardIssues]);

  const autoFixableCount = useMemo(
    () => (hasRoutingRun ? anomaliesList.filter((a) => a.canAutoFix).length : 0),
    [hasRoutingRun, anomaliesList]
  );

  const warningCount = useMemo(
    () => (hasRoutingRun ? anomaliesList.filter((a) => a.type === "warning").length : 0),
    [hasRoutingRun, anomaliesList]
  );
  const infoCount = useMemo(
    () => (hasRoutingRun ? anomaliesList.filter((a) => a.type === "info").length : 0),
    [hasRoutingRun, anomaliesList]
  );

  // 6. Dynamic Suggestions: ONLY from backend once routing has run
  const suggestions = useMemo(() => {
    if (!hasRoutingRun) return [];

    const list: string[] = [];
    const activeSol = solutions[selectedRevIdx] || solutions[0];
    if (activeSol?.recommendations && activeSol.recommendations.length > 0) {
      list.push(...activeSol.recommendations);
    }
    if (activeSol?.comparison?.recommendations && activeSol.comparison.recommendations.length > 0) {
      list.push(...activeSol.comparison.recommendations);
    }
    return list;
  }, [hasRoutingRun, solutions, selectedRevIdx]);

  // 7. Dynamic Revisions List strictly from loaded solutions
  const revisionsList = useMemo(() => {
    return solutions.map((s, idx) => {
      const totalConn = s.metrics?.total_connections;
      const unconn = s.metrics?.unconnected_count ?? 0;
      const netsCount = totalConn && totalConn > 0 ? Math.max(1, totalConn - unconn) : (activeBoard.net_count || 0);
      const vias = s.metrics?.via_count ?? 0;
      const lengthMm = s.metrics?.total_wire_length_mm
        ? s.metrics.total_wire_length_mm.toFixed(2)
        : "0.00";
      const durationStr = s.metrics?.execution_time_seconds
        ? formatDuration(s.metrics.execution_time_seconds)
        : (s as any).duration_seconds
        ? formatDuration((s as any).duration_seconds)
        : "< 1 min";

      return {
        id: s.id,
        index: idx,
        revNumber: solutions.length - idx,
        nets: netsCount,
        vias,
        length_mm: lengthMm,
        duration: durationStr,
        strategyName: s.strategy_name,
        seed: s.seed,
        completionPct: Math.round(s.metrics?.completion_percentage ?? 0),
        drcCount: s.metrics?.drc_violation_count ?? 0,
        selectionReason: s.selection_reason,
        isWinner: s.is_winner,
      };
    });
  }, [solutions, activeBoard.net_count]);

  const handleInspectAnomaly = (anomaly: (typeof anomaliesList)[0]) => {
    if (anomaly.netId) {
      onSelectNet(anomaly.netId);
    }
    if (anomaly.componentRef) {
      const fp = activeGeometry.footprints.find((f) => f.ref === anomaly.componentRef);
      if (fp && fp.pads && fp.pads.length > 0) {
        const p = fp.pads[0];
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
      }
    }
  };

  const handleAskNexusAboutAnomaly = (anomaly: (typeof anomaliesList)[0]) => {
    setNexusOpen(true);
    const prompt = `Explain and resolve anomaly: ${anomaly.text} (${anomaly.rule})`;
    onSendChatMessage(prompt);
  };

  const totalNetsCount = analysis?.analysis?.nets?.total_count || activeBoard.net_count || allNetsList.length;
  const effWidth =
    activeBoard.dimensions?.width_mm > 0
      ? activeBoard.dimensions.width_mm
      : (analysis?.analysis?.dimensions?.width_mm ?? geometry.boundary?.width ?? 0);
  const effHeight =
    activeBoard.dimensions?.height_mm > 0
      ? activeBoard.dimensions.height_mm
      : (analysis?.analysis?.dimensions?.height_mm ?? geometry.boundary?.height ?? 0);
  const boardDimStr = `${effWidth.toFixed(1)} x ${effHeight.toFixed(1)} mm`;
  const copperLayersStr = geometry.layers.join(", ");

  return (
    <aside
      style={{ width: `${sidebarWidth}px` }}
      className="relative shrink-0 bg-[#0B0F19] text-[#E2E8F0] border-r border-[#1B2233] flex flex-col h-full min-h-0 overflow-hidden select-none"
    >
      {/* Net Inspector Bar (if a net is selected) */}
      {selectedNet && (
        <div className="shrink-0 px-4 py-2 bg-[#1A1813] border-b border-[#3D3014] flex items-center justify-between text-xs">
          <div className="flex items-center gap-2">
            <span className="text-amber-400 font-semibold">Active Net:</span>
            <span className="font-mono text-amber-300 font-bold">{selectedNet}</span>
          </div>
          <button
            type="button"
            onClick={() => onSelectNet(null)}
            className="text-slate-400 hover:text-slate-200 text-[11px] underline"
          >
            Clear
          </button>
        </div>
      )}

      {/* ─── 1. REVISIONS ACCORDION ─── */}
      <div
        ref={revisionsSectionRef}
        style={getSectionFlexStyle("revisions", revisionsOpen)}
        className="border-b border-[#1B2233] flex flex-col min-h-0 overflow-hidden"
      >
        <div className="shrink-0 px-4 py-2.5 flex items-center justify-between hover:bg-[#131927] transition-colors cursor-pointer">
          <div
            onClick={() => setRevisionsOpen((v) => !v)}
            className="flex items-center gap-2.5 flex-1 min-w-0"
          >
            {revisionsOpen ? (
              <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />
            ) : (
              <ChevronRight className="w-4 h-4 text-slate-400 shrink-0" />
            )}
            <span className="text-[14px] font-bold text-slate-100 tracking-tight truncate">Revisions</span>
            <span className="px-2 py-0.5 text-[11px] font-semibold bg-[#182030] border border-[#222B3F] text-slate-400 rounded-full font-mono shrink-0">
              {revisionsList.length}
            </span>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                toggleMaximizeSection("revisions");
              }}
              className="p-1 text-slate-400 hover:text-slate-200 transition-colors"
              title={maximizedSection === "revisions" ? "Restore Revisions" : "Maximize Revisions"}
            >
              {maximizedSection === "revisions" ? (
                <Minimize2 className="w-3.5 h-3.5" />
              ) : (
                <Maximize2 className="w-3.5 h-3.5" />
              )}
            </button>
            <button
              type="button"
              className="p-1 text-slate-400 hover:text-slate-200 transition-colors"
              title="Revision Options"
            >
              <MoreVertical className="w-4 h-4" />
            </button>
          </div>
        </div>

        {revisionsOpen && (
          <div className="flex-1 min-h-0 overflow-y-auto px-4 pb-3 pt-1 space-y-2">
            {/* Subheader: Routing */}
            <div className="flex items-center justify-between px-1 py-1 text-slate-200">
              <div className="flex items-center gap-2 text-[13px] font-semibold">
                <RoutingIcon className="w-4 h-4" />
                <span>Routing</span>
              </div>
              <button
                type="button"
                className="text-slate-500 hover:text-slate-300 transition-colors text-xs"
              >
                <Minus className="w-3.5 h-3.5" />
              </button>
            </div>

            {/* Vertical timeline tree */}
            {revisionsList.length === 0 ? (
              <div className="text-[12px] text-slate-400 italic px-2 py-2">
                No routing revisions yet. Click "Start Routing" to generate solutions.
              </div>
            ) : (
              <div className="relative pl-6 space-y-1.5 max-h-56 overflow-y-auto pr-1">
                {/* Continuous vertical orange branch line */}
                <div className="absolute left-[11px] top-2 bottom-2 w-[1.5px] bg-[#EA580C]" />

                {revisionsList.map((rev) => {
                  const isSelected = selectedRevIdx === rev.index;
                  return (
                    <div
                      key={rev.id}
                      onClick={() => onSelectRevIdx(rev.index)}
                      className="relative flex flex-col gap-1 py-1.5 px-2 rounded cursor-pointer hover:bg-[#141C2B] transition-colors group"
                    >
                      {/* Bullseye on timeline line for active revision */}
                      {isSelected && (
                        <div className="absolute -left-[19px] top-3 w-3.5 h-3.5 rounded-full bg-[#0B0F19] border-2 border-[#EA580C] flex items-center justify-center">
                          <div className="w-1.5 h-1.5 rounded-full bg-[#EA580C]" />
                        </div>
                      )}

                      {/* Top row: Revision + Strategy + Best/Completion */}
                      <div className="flex items-center justify-between gap-1.5 min-w-0">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span
                            className={`text-[11px] font-mono font-bold px-1.5 py-0.5 rounded border transition-colors shrink-0 ${
                              isSelected
                                ? "bg-[#EA580C]/15 border-[#EA580C] text-[#EA580C]"
                                : "bg-[#182030] border-[#222B3F] text-slate-400 group-hover:text-slate-300"
                            }`}
                          >
                            # {rev.revNumber}
                          </span>
                          {rev.strategyName && (
                            <span
                              className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#141D2E] text-slate-300 border border-[#22304A] truncate"
                              title={`${rev.strategyName}${rev.seed ? ` (seed=${rev.seed})` : ""}${rev.selectionReason ? ` — ${rev.selectionReason}` : ""}`}
                            >
                              {rev.strategyName}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {rev.isWinner && (
                            <span className="text-[9px] font-bold uppercase tracking-wider px-1 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
                              Best
                            </span>
                          )}
                          <span className="text-[11px] font-semibold text-slate-200" title="Completion %">
                            {rev.completionPct}%
                          </span>
                        </div>
                      </div>

                      {/* Bottom row: DRC, Vias, Length */}
                      <div className="flex items-center flex-wrap gap-x-3 gap-y-0.5 text-[11px] font-medium text-slate-300 pl-0.5">
                        <span
                          className={`whitespace-nowrap ${rev.drcCount > 0 ? "text-amber-400" : "text-emerald-400"}`}
                          title="DRC Violations"
                        >
                          {rev.drcCount} DRC
                        </span>
                        <span className="flex items-center gap-1 whitespace-nowrap">
                          <ViaMetricIcon />
                          <span>{rev.vias}</span>
                        </span>
                        <span className="flex items-center gap-1 font-mono whitespace-nowrap">
                          <TraceIcon />
                          <span>
                            {rev.length_mm}
                            <sup className="text-[9px] text-slate-400 ml-0.5">mm</sup>
                          </span>
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Draggable Divider: Revisions <-> Anomalies (or Nexus if Anomalies collapsed) */}
      {!maximizedSection && revisionsOpen && (anomaliesOpen || nexusOpen) && (
        <div
          onPointerDown={startSectionResize("revisions", anomaliesOpen ? "anomalies" : "nexus")}
          className="shrink-0 h-1.5 cursor-row-resize bg-[#0B0F19] hover:bg-amber-500/40 active:bg-amber-500/60 transition-colors flex items-center justify-center group"
          title="Drag to resize section"
        >
          <div className="w-8 h-0.5 rounded-full bg-slate-700 group-hover:bg-amber-400 transition-colors" />
        </div>
      )}

      {/* ─── 2. ANOMALIES ACCORDION ─── */}
      <div
        ref={anomaliesSectionRef}
        style={getSectionFlexStyle("anomalies", anomaliesOpen)}
        className="border-b border-[#1B2233] flex flex-col min-h-0 overflow-hidden"
      >
        <div className="shrink-0 px-4 py-2.5 flex items-center justify-between hover:bg-[#131927] transition-colors cursor-pointer">
          <div
            onClick={() => setAnomaliesOpen((v) => !v)}
            className="flex items-center gap-2 flex-1 min-w-0"
          >
            {anomaliesOpen ? (
              <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />
            ) : (
              <ChevronRight className="w-4 h-4 text-slate-400 shrink-0" />
            )}
            <span className="text-[14px] font-bold text-slate-100 tracking-tight truncate">Anomalies</span>
            <div className="flex items-center gap-1.5 ml-1 shrink-0">
              <span className="px-1.5 py-0.5 text-[11px] font-bold bg-[#78350F]/40 text-[#F59E0B] border border-[#F59E0B]/30 rounded flex items-center gap-1">
                <AlertTriangle className="w-3 h-3" />
                {warningCount}
              </span>
              <span className="px-1.5 py-0.5 text-[11px] font-bold bg-[#1E3A8A]/40 text-[#60A5FA] border border-[#60A5FA]/30 rounded flex items-center gap-1">
                <Info className="w-3 h-3" />
                {infoCount}
              </span>
            </div>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                toggleMaximizeSection("anomalies");
              }}
              className="p-1 text-slate-400 hover:text-slate-200 transition-colors"
              title={maximizedSection === "anomalies" ? "Restore Anomalies" : "Maximize Anomalies"}
            >
              {maximizedSection === "anomalies" ? (
                <Minimize2 className="w-3.5 h-3.5" />
              ) : (
                <Maximize2 className="w-3.5 h-3.5" />
              )}
            </button>
            <button
              type="button"
              className="p-1 text-slate-400 hover:text-slate-200 transition-colors"
              title="Filter Anomalies"
            >
              <SlidersHorizontal className="w-4 h-4" />
            </button>
          </div>
        </div>

        {anomaliesOpen && (
          <div className="flex-1 min-h-0 overflow-y-auto px-3 pb-3 space-y-2.5">
            {hasRoutingRun && autoFixableCount > 0 && onAutoFix && (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg bg-[#0D1A26] border border-emerald-500/30">
                  <div className="text-[11px] text-emerald-300 font-medium">
                    {autoFixableCount} auto-fixable issue(s)
                  </div>
                  <button
                    type="button"
                    disabled={isAutoFixing}
                    onClick={() => {
                      const targetSolId = solutions[selectedRevIdx]?.id || solutions[0]?.id;
                      if (onPreviewAutoFix) {
                        onPreviewAutoFix(targetSolId);
                      } else {
                        onAutoFix(targetSolId);
                      }
                    }}
                    className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-[11px] font-semibold transition-colors cursor-pointer"
                  >
                    {isAutoFixing ? "Fixing..." : onPreviewAutoFix ? "Preview Auto-Fix" : "Auto-Fix All"}
                  </button>
                </div>
                {autoFixPreview && (
                  <div className="p-2.5 rounded-lg bg-[#11192B] border border-amber-500/40 space-y-2 text-[11px]">
                    <div className="font-semibold text-amber-300">
                      Proposed Modifications (Approval Required)
                    </div>
                    {autoFixPreview.proposed_modifications.length === 0 ? (
                      <div className="text-slate-400">No safe automated modifications pending.</div>
                    ) : (
                      <ul className="space-y-1 text-slate-200 list-disc pl-4">
                        {autoFixPreview.proposed_modifications.map((p, pi) => (
                          <li key={pi}>
                            <strong>{p.title}</strong> — {p.expected_effect}
                          </li>
                        ))}
                      </ul>
                    )}
                    <div className="flex items-center gap-2 pt-1">
                      <button
                        type="button"
                        disabled={isAutoFixing || autoFixPreview.proposed_modifications.length === 0}
                        onClick={() => onAutoFix(autoFixPreview.solutionId)}
                        className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-semibold"
                      >
                        {isAutoFixing ? "Applying..." : "Approve & Apply"}
                      </button>
                      <button
                        type="button"
                        onClick={() => onCancelAutoFixPreview?.()}
                        className="px-2.5 py-1 rounded bg-slate-700 hover:bg-slate-600 text-slate-200"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
            {!hasRoutingRun ? (
              <div className="text-[12px] text-slate-400 italic px-2 py-3 text-center">
                No routing anomalies yet. Click &quot;Start Routing&quot; to check constraints and inspect routing issues.
              </div>
            ) : anomaliesList.length === 0 ? (
              <div className="text-[12px] text-slate-400 italic px-2 py-3 text-center">
                Routing validation complete. 0 DRC violations or constraint issues detected.
              </div>
            ) : (
              anomaliesList.map((ano) => (
                <div
                  key={ano.id}
                  className="bg-[#101524] border border-[#1E273D] rounded-lg p-3 space-y-2 text-left"
                >
                  {/* Header Tag */}
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <RoutingIcon className="w-3.5 h-3.5 shrink-0" />
                    {ano.type === "warning" ? (
                      <span className="text-[11px] font-bold text-[#F59E0B] flex items-center gap-1">
                        <AlertTriangle className="w-3 h-3" />
                        WARNING:
                      </span>
                    ) : (
                      <span className="text-[11px] font-bold text-[#60A5FA] flex items-center gap-1">
                        <Info className="w-3 h-3" />
                        INFO:
                      </span>
                    )}
                    {ano.fixCategory && (
                      <span
                        className={`px-1.5 py-0.2 text-[9px] font-bold uppercase rounded border ${
                          ano.canAutoFix
                            ? "bg-emerald-500/15 text-emerald-400 border-emerald-500/30"
                            : "bg-slate-700/40 text-slate-300 border-slate-600/40"
                        }`}
                      >
                        {ano.canAutoFix ? "Auto-Fix" : "Manual Fix"}
                      </span>
                    )}
                    {ano.phase && (
                      <span className="px-1.5 py-0.2 text-[10px] font-medium bg-[#78350F]/40 text-[#F59E0B] border border-[#F59E0B]/30 rounded">
                        {ano.phase}
                      </span>
                    )}
                    <span className="text-[10px] font-mono text-slate-400 truncate max-w-[170px]">
                      {ano.title}
                    </span>
                  </div>

                  {/* Description Body */}
                  <p className="text-[12px] text-slate-300 leading-relaxed">{ano.text}</p>

                  {/* Manual Fix Guidance */}
                  {ano.manualSteps && ano.manualSteps.length > 0 && (
                    <div className="bg-[#0B101D] border border-[#1C253B] rounded px-2.5 py-1.5 space-y-1">
                      {ano.manualSteps.map((st, sIdx) => (
                        <div key={sIdx} className="text-[11px] text-slate-300 flex items-start gap-1.5">
                          <span className="text-amber-400 font-bold">•</span>
                          <span>{st}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Metadata */}
                  {ano.netId && (
                    <div className="text-[11px] text-slate-400 font-mono">
                      Net IDs: <span className="text-slate-200 font-semibold">{ano.netId}</span>
                    </div>
                  )}
                  {ano.pinIds && (
                    <div className="text-[11px] text-slate-400 font-mono">
                      Pin IDs: <span className="text-slate-200 font-semibold">{ano.pinIds}</span>
                    </div>
                  )}

                  {/* Action Buttons */}
                  <div className="flex items-center gap-2 pt-1 flex-wrap">
                    {ano.canAutoFix && onAutoFix && (
                      <button
                        type="button"
                        disabled={isAutoFixing}
                        onClick={() => onAutoFix(solutions[selectedRevIdx]?.id || solutions[0]?.id)}
                        className="px-2.5 py-1 bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 rounded text-[11px] font-medium text-emerald-300 transition-colors cursor-pointer disabled:opacity-50"
                      >
                        {isAutoFixing ? "Fixing..." : "Apply Auto-Fix"}
                      </button>
                    )}
                    {ano.componentRef && (
                      <button
                        type="button"
                        onClick={() => handleInspectAnomaly(ano)}
                        className="px-2.5 py-1 bg-[#182032] hover:bg-[#202B44] border border-[#263452] rounded text-[11px] font-medium text-slate-200 transition-colors shadow-2xs"
                      >
                        Inspect on board
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => handleAskNexusAboutAnomaly(ano)}
                      className="px-2.5 py-1 bg-[#182032] hover:bg-[#202B44] border border-[#263452] rounded text-[11px] font-medium text-slate-200 flex items-center gap-1.5 transition-colors shadow-2xs"
                    >
                      <Sparkles className="w-3 h-3 text-amber-400" />
                      Ask Nexus
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      {/* Draggable Divider: Anomalies <-> Nexus */}
      {!maximizedSection && anomaliesOpen && nexusOpen && (
        <div
          onPointerDown={startSectionResize("anomalies", "nexus")}
          className="shrink-0 h-1.5 cursor-row-resize bg-[#0B0F19] hover:bg-amber-500/40 active:bg-amber-500/60 transition-colors flex items-center justify-center group"
          title="Drag to resize section"
        >
          <div className="w-8 h-0.5 rounded-full bg-slate-700 group-hover:bg-amber-400 transition-colors" />
        </div>
      )}

      {/* ─── 3. NEXUS AI ASSISTANT ACCORDION (Fills remaining panel height) ─── */}
      <div
        ref={nexusSectionRef}
        style={getSectionFlexStyle("nexus", nexusOpen)}
        className="flex flex-col min-h-0 overflow-hidden relative"
      >
        <div
          onClick={() => setNexusOpen((v) => !v)}
          className="px-4 py-2.5 flex items-center justify-between hover:bg-[#131927] transition-colors cursor-pointer border-b border-[#1B2233] shrink-0"
        >
          <div className="flex items-center gap-2 min-w-0">
            {nexusOpen ? (
              <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />
            ) : (
              <ChevronRight className="w-4 h-4 text-slate-400 shrink-0" />
            )}
            <span className="text-[14px] font-bold text-slate-100 tracking-tight truncate">Nexus</span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                toggleMaximizeSection("nexus");
              }}
              className="p-1 text-slate-400 hover:text-slate-200 transition-colors"
              title={maximizedSection === "nexus" ? "Restore Nexus" : "Maximize Nexus"}
            >
              {maximizedSection === "nexus" ? (
                <Minimize2 className="w-3.5 h-3.5" />
              ) : (
                <Maximize2 className="w-3.5 h-3.5" />
              )}
            </button>
            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" title="Nexus Online" />
          </div>
        </div>

        {nexusOpen && (
          <div className="flex-1 flex flex-col min-h-0 relative bg-[#090D16]">
            {/* Scrollable Conversation / Overview Area */}
            <div ref={chatScrollRef} className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
              {/* Board Overview Card */}
              <div className="space-y-3 text-[13px] leading-relaxed text-slate-300">
                <h2 className="text-[15px] font-bold text-slate-100 tracking-tight">Board Overview</h2>

                <ul className="space-y-2 list-disc pl-4 text-slate-300">
                  <li>
                    <strong className="text-slate-100">Dimensions / layers:</strong> {boardDimStr},{" "}
                    {copperLayersStr} copper layers ({geometry.layers.length} layer{geometry.layers.length !== 1 ? "s" : ""})
                    {zoneAnalysis.hasGndPlane ? (
                      <>
                        , with{" "}
                        <button
                          type="button"
                          onClick={() => onSelectNet(zoneAnalysis.primaryPlaneNet)}
                          className="px-1.5 py-0.2 bg-[#1B2233] border border-[#2D3748] rounded text-emerald-400 font-mono text-[11px] underline underline-offset-2 hover:bg-[#252F46]"
                        >
                          {zoneAnalysis.primaryPlaneNet}
                        </button>{" "}
                        plane poured ({zoneAnalysis.layerSummaryText || `${zoneAnalysis.gndZonesCount} zone(s)`})
                      </>
                    ) : zoneAnalysis.totalZones > 0 ? (
                      `, with ${zoneAnalysis.totalZones} copper zone(s) poured across ${copperLayersStr}`
                    ) : (
                      ", signal routing layers without poured copper planes"
                    )}
                  </li>
                  <li>
                    <strong className="text-slate-100">Nets:</strong> {totalNetsCount} total
                    {netClassesAnalysis.hasZeroAssigned ? (
                      <>
                        , all currently sitting in{" "}
                        <code className="bg-[#182030] px-1 py-0.5 rounded text-amber-400 text-[11px]">__default__</code> even
                        though {netClassesAnalysis.zeroAssigned.length} other net class{netClassesAnalysis.zeroAssigned.length !== 1 ? "es" : ""} (
                        <span className="font-mono text-[11px] text-slate-400">
                          {" "}{netClassesAnalysis.zeroAssigned.join(" , ")}{" "}
                        </span>
                        ) exist with 0 nets assigned
                      </>
                    ) : netClassesAnalysis.definedClasses.length > 0 ? (
                      <>, assigned across net class(es) ({netClassesAnalysis.definedClasses.join(", ")})</>
                    ) : (
                      ", assigned to Default net class"
                    )}
                  </li>
                </ul>

                {/* Net Classification Table */}
                {netClassification.length > 0 && (
                  <div className="pt-2">
                    <table className="w-full text-left text-[12px] border-collapse">
                      <thead>
                        <tr className="border-b border-[#1E273D] text-slate-400 font-semibold">
                          <th className="py-2 pr-2">Net type</th>
                          <th className="py-2 pr-2 text-center">Count</th>
                          <th className="py-2">Examples</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#151D2D]">
                        {netClassification.map((row) => (
                          <tr key={row.type} className="hover:bg-[#101726] transition-colors">
                            <td className="py-2 pr-2 font-mono text-slate-300">{row.type}</td>
                            <td className="py-2 pr-2 text-center font-mono font-medium text-slate-400">
                              {row.count}
                            </td>
                            <td className="py-2 text-[11px] text-slate-400">
                              <div className="flex flex-wrap gap-1">
                                {row.examples.map((ex) => (
                                  <button
                                    key={ex}
                                    type="button"
                                    onClick={() => onSelectNet(ex)}
                                    className={`underline decoration-dotted underline-offset-2 transition-colors ${
                                      selectedNet === ex
                                        ? "text-amber-400 font-bold"
                                        : "text-sky-400 hover:text-sky-300"
                                    }`}
                                    title={`Highlight ${ex} on board`}
                                  >
                                    {ex}
                                  </button>
                                ))}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Chat Message History */}
              {chatMessages.map((msg, idx) => (
                <div
                  key={idx}
                  className={`flex flex-col ${msg.sender === "user" ? "items-end" : "items-start"}`}
                >
                  <div
                    className={`max-w-[92%] rounded-xl px-3.5 py-2.5 text-[13px] leading-relaxed shadow-sm ${
                      msg.sender === "user"
                        ? "bg-[#EA580C] text-white"
                        : "bg-[#101524] border border-[#1E273D] text-slate-200"
                    }`}
                  >
                    {msg.sender === "cooper" ? (
                      <ReactMarkdown
                        remarkPlugins={[remarkGfm]}
                        components={{
                          h1: ({ children }) => <h1 className="text-[14px] font-bold my-1 text-slate-100">{children}</h1>,
                          h2: ({ children }) => <h2 className="text-[13px] font-bold my-1 text-slate-100">{children}</h2>,
                          h3: ({ children }) => <h3 className="text-[13px] font-semibold text-amber-400 my-1">{children}</h3>,
                          p: ({ children }) => <p className="mb-1.5 last:mb-0">{children}</p>,
                          ul: ({ children }) => <ul className="list-disc pl-4 mb-1.5 space-y-0.5">{children}</ul>,
                          code: ({ className, children }) =>
                            className ? (
                              <pre className="bg-[#090D16] border border-[#1E273D] rounded p-2 my-1 overflow-x-auto text-[11px] font-mono">
                                <code>{children}</code>
                              </pre>
                            ) : (
                              <code className="bg-[#182030] px-1 py-0.5 rounded text-[11px] font-mono text-amber-400">
                                {children}
                              </code>
                            ),
                        }}
                      >
                        {msg.text}
                      </ReactMarkdown>
                    ) : (
                      <span className="whitespace-pre-wrap">{msg.text}</span>
                    )}

                    {msg.pending_approval && !msg.approvalHandled && onApprovalDecision && (
                      <div className="mt-2.5 flex items-center gap-2 pt-1 border-t border-slate-700/50">
                        <button
                          onClick={() => onApprovalDecision(idx, msg.pending_approval!.action_id, true)}
                          disabled={isChatLoading}
                          className="px-3 py-1 bg-[#EA580C] hover:bg-[#C2410C] text-white text-[11px] font-semibold rounded-md shadow-xs disabled:opacity-50"
                        >
                          Approve
                        </button>
                        <button
                          onClick={() => onApprovalDecision(idx, msg.pending_approval!.action_id, false)}
                          disabled={isChatLoading}
                          className="px-3 py-1 bg-[#182030] hover:bg-[#25324C] text-slate-300 border border-[#2B3956] text-[11px] font-semibold rounded-md disabled:opacity-50"
                        >
                          Reject
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {isChatLoading && (
                <div className="flex items-center gap-2 text-[12px] text-slate-400 italic bg-[#101524] border border-[#1E273D] p-2.5 rounded-lg">
                  <span className="w-2 h-2 rounded-full bg-[#EA580C] animate-ping" />
                  <span>Nexus is analyzing board and routing constraints...</span>
                </div>
              )}
            </div>

            {/* Floating Suggestions Button */}
            {suggestions.length > 0 && (
              <div className="px-4 pb-2 flex justify-end">
                <button
                  type="button"
                  onClick={() => setShowSuggestionsDrawer((v) => !v)}
                  className="px-3 py-1.5 rounded-full bg-[#131927] hover:bg-[#1A2336] border border-[#232F46] text-[#F97316] text-[12px] font-semibold flex items-center gap-1.5 shadow-lg transition-all"
                >
                  <span>↓</span>
                  <span>{suggestions.length} Suggestions</span>
                </button>
              </div>
            )}

            {/* Suggestions Drawer Popup */}
            {showSuggestionsDrawer && (
              <div className="mx-4 mb-2 p-3 bg-[#101524] border border-[#222E46] rounded-xl shadow-2xl space-y-2 max-h-52 overflow-y-auto animate-in fade-in slide-in-from-bottom-2">
                <div className="flex items-center justify-between text-slate-200">
                  <span className="text-[12px] font-bold text-amber-400 flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5" />
                    Board Optimization Suggestions ({suggestions.length})
                  </span>
                  <button
                    onClick={() => setShowSuggestionsDrawer(false)}
                    className="text-slate-400 hover:text-slate-200 text-xs"
                  >
                    ✕
                  </button>
                </div>
                <div className="space-y-1.5 text-[12px]">
                  {suggestions.map((sug: string, i: number) => (
                    <div
                      key={i}
                      className="p-2 bg-[#090D16] border border-[#182236] rounded-md text-slate-300 leading-snug flex items-start gap-2"
                    >
                      <span className="text-amber-500 font-bold">•</span>
                      <span>{sug}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Docked Prompt Input Bar */}
            <div className="p-3 border-t border-[#1B2233] bg-[#0B0F19] shrink-0 space-y-2">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (chatInput.trim() && !isChatLoading) {
                    onSendChatMessage();
                  }
                }}
                className="flex items-center gap-2 bg-[#121826] border border-[#1F2B44] rounded-lg px-2.5 py-1.5 focus-within:border-[#EA580C] transition-colors"
              >
                <button
                  type="button"
                  title="Attach File"
                  className="p-1 text-slate-400 hover:text-slate-200 transition-colors"
                >
                  <Paperclip className="w-4 h-4" />
                </button>
                <input
                  type="text"
                  value={chatInput}
                  onChange={(e) => onChatInputChange(e.target.value)}
                  placeholder="Ask Nexus about your board"
                  className="flex-1 min-w-0 bg-transparent text-[13px] text-slate-200 placeholder-slate-500 focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={isChatLoading || !chatInput.trim()}
                  title="Send message to Nexus"
                  className="p-1.5 bg-[#EA580C] hover:bg-[#C2410C] text-white rounded-md disabled:opacity-40 transition-colors"
                >
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </form>
              <div className="text-center text-[11px] text-slate-500">
                Nexus is an AI. Responses may be inaccurate.
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Right-Edge Resizable Width Handle */}
      <div
        onPointerDown={startWidthResize}
        className="absolute top-0 right-0 bottom-0 w-1.5 cursor-col-resize hover:bg-amber-500/40 active:bg-amber-500/60 transition-colors z-20"
        title="Drag to resize sidebar width"
      />
    </aside>
  );
};
