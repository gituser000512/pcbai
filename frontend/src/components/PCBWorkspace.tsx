import React, { useEffect, useMemo, useState } from "react";
import type {
  BoardMetadata,
  BoardAnalysis,
  BoardIssuesReport,
  BoardSetupConfig,
  GeometryData,
  JobStatus,
  Solution,
  BoardVisibilityState,
  SelectedBoardObject,
  AutoFixProposal,
} from "../types";
import { PixiPCBViewer as PCBViewer } from "./PixiPCBViewer";
import { resolveDifferentialPairs } from "../utils/diffPairs";
import { DocsAndRulesPanel } from "./DocsAndRulesPanel";
import { LeftPanel } from "./LeftPanel";
import { ThemeToggle } from "../context/ThemeContext";
import * as api from "../services/api";
import {
  Play,
  BookOpen,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  FileDown,
  ChevronDown,
  ChevronRight,
  ChevronLeft,
  Layers,
  Eye,
  EyeOff,
  Cpu,
  MousePointer2,
  Ruler,
  Search,
  SlidersHorizontal,
  Pencil,
} from "lucide-react";
import {
  PlanesIcon,
  WiresIcon,
  ViasIcon,
  PinsIcon,
  OutlinesIcon,
  TitlesIcon,
  KeepoutsIcon,
  WireKeepoutsIcon,
  ViaKeepoutsIcon,
  PlacementKeepoutsIcon,
  ClearanceIcon,
  DecouplingIcon,
  DiffPairsIcon,
  RatlinesIcon,
  RulersIcon,
  BackgroundGridIcon,
} from "./CadIcons";

export interface CooperChatMessage {
  sender: "user" | "cooper";
  text: string;
  phase?: string;
  pending_approval?: { action_id: string; tool_name: string; arguments?: Record<string, unknown>; summary?: string } | null;
  approvalHandled?: boolean;
}

interface PCBWorkspaceProps {
  boards: BoardMetadata[];
  activeBoard: BoardMetadata;
  analysis: BoardAnalysis | null;
  geometry: GeometryData;
  solutionGeometry: GeometryData | null;
  solutions: Solution[];
  boardIssues?: BoardIssuesReport | null;
  isAutoFixing?: boolean;
  onAutoFix?: (solutionId?: string) => void;
  autoFixPreview?: { solutionId?: string; proposed_modifications: AutoFixProposal[] } | null;
  onPreviewAutoFix?: (solutionId?: string) => void;
  onCancelAutoFixPreview?: () => void;
  jobStatus: JobStatus | null;
  jobLogs: string[];
  isRouting: boolean;
  routeStrategy: string;
  maxPasses: number;
  threads: number;
  onChangeRouteStrategy?: (v: string) => void;
  onChangeMaxPasses?: (v: number) => void;
  onChangeThreads?: (v: number) => void;
  onSelectBoard: (boardId: string) => void;
  onStartRouting: () => void;
  onStartTutorial: () => void;
  onOpenCooper: () => void;
  onNavigateHome?: () => void;
  chatMessages?: CooperChatMessage[];
  chatInput?: string;
  isChatLoading?: boolean;
  onChatInputChange?: (val: string) => void;
  onSendChatMessage?: (customText?: string) => void;
  onApprovalDecision?: (msgIdx: number, actionId: string, approve: boolean) => void;
  onSelectSolution?: (solutionId: string) => void;
}

const LAYER_META: Record<string, { color: string; label: string }> = {
  "F.Cu": { color: "#DC2626", label: "Front Copper" },
  "B.Cu": { color: "#2563EB", label: "Back Copper" },
  "In1.Cu": { color: "#16A34A", label: "Inner Layer 1" },
  "In2.Cu": { color: "#F97316", label: "Inner Layer 2" },
};

export const PCBWorkspace: React.FC<PCBWorkspaceProps> = ({
  boards,
  activeBoard,
  analysis,
  geometry,
  solutionGeometry,
  solutions,
  boardIssues = null,
  isAutoFixing = false,
  onAutoFix,
  autoFixPreview = null,
  onPreviewAutoFix,
  onCancelAutoFixPreview,
  jobStatus,
  isRouting,
  routeStrategy,
  maxPasses,
  threads,
  onChangeRouteStrategy,
  onChangeMaxPasses,
  onChangeThreads,
  onSelectBoard,
  onStartRouting,
  onStartTutorial,
  onNavigateHome,
  chatMessages = [],
  chatInput = "",
  isChatLoading = false,
  onChatInputChange,
  onSendChatMessage,
  onApprovalDecision,
  onSelectSolution,
}) => {
  const [activeTab, setActiveTab] = useState<"setup" | "pcb" | "docs">("pcb");
  const [leftOpen, setLeftOpen] = useState<boolean>(true);
  const [rightOpen, setRightOpen] = useState<boolean>(true);
  const [viewportMode, setViewportMode] = useState<"original" | "routed">(
    solutionGeometry ? "routed" : "original"
  );
  const [selectedRevIdx, setSelectedRevIdx] = useState<number>(0);

  useEffect(() => {
    if (solutionGeometry) {
      setViewportMode("routed");
    }
  }, [solutionGeometry]);

  // Left panel collapsible sections
  const [revisionsOpen, setRevisionsOpen] = useState<boolean>(false);
  const [anomaliesOpen, setAnomaliesOpen] = useState<boolean>(false);
  const [cooperOpen, setCooperOpen] = useState<boolean>(true);

  // Right panel collapsible sections
  const [layersOpen, setLayersOpen] = useState<boolean>(true);
  const [objectsOpen, setObjectsOpen] = useState<boolean>(true);
  const [guidesOpen, setGuidesOpen] = useState<boolean>(true);
  const [diffPairsExpanded, setDiffPairsExpanded] = useState<boolean>(false);
  const [selectedDiffPair, setSelectedDiffPair] = useState<string | null>(null);

  // Canvas floating tool state
  const [activeTool, setActiveTool] = useState<"select" | "measure" | "inspect" | "display">("select");
  const [selectedObject, setSelectedObject] = useState<SelectedBoardObject | null>(null);
  const [selectedNet, setSelectedNet] = useState<string | null>(null);

  // Board Setup configuration state
  const [setupConfig, setSetupConfig] = useState<BoardSetupConfig | null>(null);
  const [setupDraft, setSetupDraft] = useState<{
    track_width_mm: string;
    clearance_mm: string;
    via_diameter_mm: string;
    via_drill_mm: string;
    edge_clearance_mm: string;
  }>({
    track_width_mm: "0.25",
    clearance_mm: "0.2",
    via_diameter_mm: "0.6",
    via_drill_mm: "0.3",
    edge_clearance_mm: "0.5",
  });
  const [setupLoading, setSetupLoading] = useState<boolean>(false);
  const [setupSaving, setSetupSaving] = useState<boolean>(false);
  const [setupError, setSetupError] = useState<string | null>(null);
  const [setupSavedMsg, setSetupSavedMsg] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setSetupLoading(true);
    setSetupError(null);
    setSetupSavedMsg(null);
    api
      .fetchBoardSetup(activeBoard.id)
      .then((cfg) => {
        if (cancelled) return;
        setSetupConfig(cfg);
        setSetupDraft({
          track_width_mm: String(cfg.track_width_mm),
          clearance_mm: String(cfg.clearance_mm),
          via_diameter_mm: String(cfg.via_diameter_mm),
          via_drill_mm: String(cfg.via_drill_mm),
          edge_clearance_mm: String(cfg.edge_clearance_mm),
        });
        onChangeRouteStrategy?.(cfg.routing_strategy);
        onChangeMaxPasses?.(cfg.max_passes);
        onChangeThreads?.(cfg.threads);
      })
      .catch((err) => {
        if (!cancelled) setSetupError(err instanceof Error ? err.message : "Failed to load setup");
      })
      .finally(() => {
        if (!cancelled) setSetupLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeBoard.id]);

  const setupValidationErrors = useMemo(() => {
    const errs: Record<string, string> = {};
    const tw = Number(setupDraft.track_width_mm);
    const cl = Number(setupDraft.clearance_mm);
    const vd = Number(setupDraft.via_diameter_mm);
    const vdr = Number(setupDraft.via_drill_mm);
    const ec = Number(setupDraft.edge_clearance_mm);

    if (!Number.isFinite(tw) || tw <= 0 || tw > 20) errs.track_width_mm = "Must be > 0 and <= 20 mm";
    if (!Number.isFinite(cl) || cl <= 0 || cl > 20) errs.clearance_mm = "Must be > 0 and <= 20 mm";
    if (!Number.isFinite(vd) || vd <= 0 || vd > 20) errs.via_diameter_mm = "Must be > 0 and <= 20 mm";
    if (!Number.isFinite(vdr) || vdr <= 0 || vdr > 20) errs.via_drill_mm = "Must be > 0 and <= 20 mm";
    if (Number.isFinite(vd) && Number.isFinite(vdr)) {
      if (vd <= vdr) {
        errs.via_diameter_mm = "Via diameter must be greater than drill diameter";
      } else if ((vd - vdr) / 2 < 0.05) {
        errs.via_diameter_mm = "Annular ring ((dia - drill)/2) must be >= 0.05 mm";
      }
    }
    if (!Number.isFinite(ec) || ec < 0 || ec > 20) errs.edge_clearance_mm = "Must be >= 0 and <= 20 mm";
    return errs;
  }, [setupDraft]);

  const hasUnsavedSetupChanges = useMemo(() => {
    if (!setupConfig) return false;
    return (
      Number(setupDraft.track_width_mm) !== setupConfig.track_width_mm ||
      Number(setupDraft.clearance_mm) !== setupConfig.clearance_mm ||
      Number(setupDraft.via_diameter_mm) !== setupConfig.via_diameter_mm ||
      Number(setupDraft.via_drill_mm) !== setupConfig.via_drill_mm ||
      Number(setupDraft.edge_clearance_mm) !== setupConfig.edge_clearance_mm ||
      routeStrategy !== setupConfig.routing_strategy ||
      maxPasses !== setupConfig.max_passes ||
      threads !== setupConfig.threads
    );
  }, [setupConfig, setupDraft, routeStrategy, maxPasses, threads]);

  const handleSaveSetup = async () => {
    if (Object.keys(setupValidationErrors).length > 0) return;
    setSetupSaving(true);
    setSetupError(null);
    setSetupSavedMsg(null);
    try {
      const updated = await api.updateBoardSetup(activeBoard.id, {
        expected_version: setupConfig?.version,
        track_width_mm: Number(setupDraft.track_width_mm),
        clearance_mm: Number(setupDraft.clearance_mm),
        via_diameter_mm: Number(setupDraft.via_diameter_mm),
        via_drill_mm: Number(setupDraft.via_drill_mm),
        edge_clearance_mm: Number(setupDraft.edge_clearance_mm),
        routing_strategy: routeStrategy,
        max_passes: maxPasses,
        threads: threads,
      });
      setSetupConfig(updated);
      setSetupDraft({
        track_width_mm: String(updated.track_width_mm),
        clearance_mm: String(updated.clearance_mm),
        via_diameter_mm: String(updated.via_diameter_mm),
        via_drill_mm: String(updated.via_drill_mm),
        edge_clearance_mm: String(updated.edge_clearance_mm),
      });
      setSetupSavedMsg("Setup saved");
    } catch (err) {
      setSetupError(err instanceof Error ? err.message : "Failed to save setup");
    } finally {
      setSetupSaving(false);
    }
  };

  const handleResetSetup = async () => {
    setSetupSaving(true);
    setSetupError(null);
    setSetupSavedMsg(null);
    try {
      const fresh = await api.resetBoardSetup(activeBoard.id);
      setSetupConfig(fresh);
      setSetupDraft({
        track_width_mm: String(fresh.track_width_mm),
        clearance_mm: String(fresh.clearance_mm),
        via_diameter_mm: String(fresh.via_diameter_mm),
        via_drill_mm: String(fresh.via_drill_mm),
        edge_clearance_mm: String(fresh.edge_clearance_mm),
      });
      onChangeRouteStrategy?.(fresh.routing_strategy);
      onChangeMaxPasses?.(fresh.max_passes);
      onChangeThreads?.(fresh.threads);
      setSetupSavedMsg("Reset to imported settings");
    } catch (err) {
      setSetupError(err instanceof Error ? err.message : "Failed to reset setup");
    } finally {
      setSetupSaving(false);
    }
  };

  const [visibility, setVisibility] = useState<BoardVisibilityState>(() => ({
    layers: Object.fromEntries(geometry.layers.map((l) => [l, true])),
    objects: {
      planes: true,
      wires: true,
      vias: true,
      pins: true,
      outlines: true,
      titles: true,
      keepouts: true,
      wire_keepouts: true,
      via_keepouts: true,
      placement_keepouts: true,
      airwires: true,
    },
    guides: {
      clearance: false,
      decoupling: false,
      diff_pairs: false,
      ratlines: true,
      rulers: true,
      grid: true,
    },
    planes_opacity: 0.8,
  }));

  const activeGeometry =
    viewportMode === "routed" && solutionGeometry ? solutionGeometry : geometry;
  const activeSolution = solutions[selectedRevIdx] || solutions[0] || null;
  const hasRoutingActivity = isRouting || solutions.length > 0;

  const toggleLayer = (layer: string) => {
    setVisibility((prev) => ({
      ...prev,
      layers: { ...prev.layers, [layer]: !(prev.layers[layer] ?? true) },
    }));
  };

  const toggleObject = (key: keyof BoardVisibilityState["objects"]) => {
    setVisibility((prev) => {
      const nextVal = !prev.objects[key];
      const nextObjects = { ...prev.objects, [key]: nextVal };
      const nextGuides = { ...prev.guides };
      if (key === "airwires") {
        nextGuides.ratlines = nextVal;
      }
      return {
        ...prev,
        objects: nextObjects,
        guides: nextGuides,
      };
    });
  };

  const toggleGuide = (key: keyof BoardVisibilityState["guides"]) => {
    setVisibility((prev) => {
      const currGuides = prev.guides;
      const nextVal = !currGuides[key];
      const nextGuides = { ...currGuides, [key]: nextVal };
      const nextObjects = { ...prev.objects };
      if (key === "ratlines") {
        nextObjects.airwires = nextVal;
      }
      return {
        ...prev,
        guides: nextGuides,
        objects: nextObjects,
      };
    });
  };

  const setPlanesOpacity = (opacity: number) => {
    setVisibility((prev) => ({
      ...prev,
      planes_opacity: opacity,
    }));
  };

  const handleResetView = () => {
    setVisibility({
      layers: Object.fromEntries(geometry.layers.map((l) => [l, true])),
      objects: {
        planes: true,
        wires: true,
        vias: true,
        pins: true,
        outlines: true,
        titles: true,
        keepouts: true,
        wire_keepouts: true,
        via_keepouts: true,
        placement_keepouts: true,
        airwires: true,
      },
      guides: {
        clearance: false,
        decoupling: false,
        diff_pairs: false,
        ratlines: true,
        rulers: true,
        grid: true,
      },
      planes_opacity: 0.8,
    });
    setSelectedObject(null);
  };

  return (
    <div
      className="h-screen w-screen flex flex-col bg-[var(--bg-app)] text-[var(--text-primary)] overflow-hidden"
      style={{ fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif" }}
    >
      {/* COMPACT 64PX TOP HEADER */}
      <header className="h-16 shrink-0 bg-[var(--bg-panel)] border-b border-[var(--border-default)] px-4 flex items-center justify-between gap-4">
        {/* Left: Logo, Project Dropdown, Edit, Start Tutorial */}
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={onNavigateHome}
            title="Back to Dashboard"
            className="flex items-center gap-2 text-left hover:opacity-80 transition-opacity"
          >
            <div className="w-8 h-8 rounded-lg bg-[var(--accent-primary)] flex items-center justify-center text-white shadow-sm">
              <Cpu className="w-4 h-4" />
            </div>
            <span className="font-semibold text-[15px] text-[var(--text-primary)] tracking-tight hidden sm:inline">
              PCB AI
            </span>
          </button>

          <div className="h-5 w-px bg-[#E2E5E9] mx-1" />

          <select
            value={activeBoard.id}
            onChange={(e) => onSelectBoard(e.target.value)}
            aria-label="Select PCB Project"
            className="bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg px-2.5 py-1.5 text-[13px] font-medium text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)] max-w-[220px] truncate"
          >
            {boards.map((b) => (
              <option key={b.id} value={b.id}>
                {b.filename}
              </option>
            ))}
          </select>

          <button
            onClick={() => setActiveTab("setup")}
            title="Edit Board Setup"
            className="hidden md:flex items-center gap-1.5 px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-app)] rounded-lg transition-colors"
          >
            <Pencil className="w-3.5 h-3.5" />
            Edit
          </button>

          <button
            onClick={onStartTutorial}
            title="Start Tutorial"
            className="hidden md:flex items-center gap-1.5 px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-app)] rounded-lg transition-colors"
          >
            <BookOpen className="w-3.5 h-3.5" />
            Start Tutorial
          </button>
        </div>

        {/* Center: Segmented Tabs (Setup | PCB) */}
        <div className="flex items-center bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg p-0.5">
          <button
            onClick={() => setActiveTab("setup")}
            className={`px-4 py-1.5 text-[13px] font-medium rounded-md transition-all ${
              activeTab === "setup"
                ? "bg-[var(--bg-panel)] text-[var(--text-primary)] shadow-sm"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            }`}
          >
            Setup
          </button>
          <button
            onClick={() => setActiveTab("pcb")}
            className={`px-4 py-1.5 text-[13px] font-medium rounded-md transition-all ${
              activeTab === "pcb"
                ? "bg-[var(--bg-panel)] text-[var(--text-primary)] shadow-sm"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            }`}
          >
            PCB
          </button>
          <button
            onClick={() => setActiveTab("docs")}
            className={`px-4 py-1.5 text-[13px] font-medium rounded-md transition-all ${
              activeTab === "docs"
                ? "bg-[var(--bg-panel)] text-[var(--text-primary)] shadow-sm"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            }`}
          >
            Docs &amp; Rules
          </button>
        </div>

        {/* Right: Panel Toggles & Start Routing */}
        <div className="flex items-center gap-2">
          <ThemeToggle />
          {activeTab === "pcb" && (
            <>
              <button
                onClick={() => setLeftOpen((v) => !v)}
                title={leftOpen ? "Collapse Left Panel" : "Expand Left Panel"}
                className="p-2 text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg transition-colors"
              >
                {leftOpen ? <PanelLeftClose className="w-4 h-4" /> : <PanelLeftOpen className="w-4 h-4" />}
              </button>
              <button
                onClick={() => setRightOpen((v) => !v)}
                title={rightOpen ? "Collapse Right Panel" : "Expand Right Panel"}
                className="p-2 text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg transition-colors"
              >
                {rightOpen ? <PanelRightClose className="w-4 h-4" /> : <PanelRightOpen className="w-4 h-4" />}
              </button>
            </>
          )}

          <button
            onClick={onStartRouting}
            disabled={isRouting}
            className={`flex items-center gap-1.5 px-4 py-2 rounded-lg text-[13px] font-semibold text-white transition-colors shadow-sm ${
              isRouting
                ? "bg-[#FB923C] cursor-wait"
                : "bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)]"
            }`}
          >
            <Play className="w-3.5 h-3.5 fill-current" />
            {isRouting ? `Routing ${jobStatus?.progress_percentage ?? 0}%` : "Start Routing"}
          </button>
          {isRouting && jobStatus?.id && (
            <button
              onClick={async () => {
                try {
                  await api.cancelJob(jobStatus.id);
                } catch (err) {
                  console.error("Failed to cancel job", err);
                }
              }}
              className="px-3 py-2 rounded-lg text-[13px] font-semibold text-[#DC2626] bg-[#FEF2F2] border border-[#FECACA] hover:bg-[#FEE2E2] transition-colors"
            >
              Cancel
            </button>
          )}
        </div>
      </header>

      {/* BODY */}
      {activeTab === "docs" ? (
        <DocsAndRulesPanel boardId={activeBoard.id} />
      ) : activeTab === "setup" ? (
        <div className="flex-1 overflow-y-auto p-6 bg-[var(--bg-app)]">
          <div className="max-w-4xl mx-auto space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h1 className="text-[18px] font-semibold text-[var(--text-primary)]">Routing & Constraint Setup</h1>
                <p className="text-[13px] text-[var(--text-secondary)] mt-1">
                  Configure design rules and autorouter preferences for {activeBoard.filename}.
                </p>
              </div>
              <div className="flex items-center gap-2">
                {hasUnsavedSetupChanges && (
                  <span className="px-2.5 py-1 text-[11px] font-medium bg-[#FEF3C7] text-[#92400E] rounded-full">
                    Unsaved changes
                  </span>
                )}
                {setupSavedMsg && !hasUnsavedSetupChanges && (
                  <span className="px-2.5 py-1 text-[11px] font-medium bg-[#ECFDF3] text-[#027A48] rounded-full">
                    {setupSavedMsg}
                  </span>
                )}
                <button
                  type="button"
                  onClick={handleResetSetup}
                  disabled={setupLoading || setupSaving}
                  className="px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] bg-[var(--bg-panel)] border border-[#D0D5DD] rounded-lg hover:bg-[#F9FAFB] disabled:opacity-50"
                >
                  Reset to Imported Settings
                </button>
                <button
                  type="button"
                  onClick={handleSaveSetup}
                  disabled={setupLoading || setupSaving || !hasUnsavedSetupChanges || Object.keys(setupValidationErrors).length > 0}
                  className="px-3.5 py-1.5 text-[12px] font-medium text-white bg-[var(--accent-primary)] rounded-lg hover:bg-[var(--accent-hover)] disabled:opacity-50"
                >
                  {setupSaving ? "Saving..." : "Save Changes"}
                </button>
              </div>
            </div>

            {setupError && (
              <div className="p-3 bg-[#FEF3F2] border border-[#FECDCA] rounded-lg text-[12px] text-[#B42318]">
                {setupError}
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="bg-[var(--bg-panel)] border border-[var(--border-default)] rounded-lg p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Routing Constraints (mm)</h2>
                  {setupLoading && <span className="text-[11px] text-[var(--text-secondary)]">Loading...</span>}
                </div>
                <div className="space-y-3 text-[13px]">
                  {[
                    { key: "track_width_mm" as const, label: "Track Width (mm)", step: "0.01" },
                    { key: "clearance_mm" as const, label: "Copper Clearance (mm)", step: "0.01" },
                    { key: "via_diameter_mm" as const, label: "Via Diameter (mm)", step: "0.05" },
                    { key: "via_drill_mm" as const, label: "Via Drill Diameter (mm)", step: "0.05" },
                    { key: "edge_clearance_mm" as const, label: "Board Edge Clearance (mm)", step: "0.05" },
                  ].map(({ key, label, step }) => {
                    const src = setupConfig?.sources?.[key];
                    const err = setupValidationErrors[key];
                    return (
                      <div key={key} className="space-y-1">
                        <div className="flex items-center justify-between gap-3">
                          <label className="text-[var(--text-secondary)] flex items-center gap-1.5">
                            <span>{label}</span>
                            {src && (
                              <span className="px-1.5 py-0.5 text-[10px] rounded bg-[#F2F4F7] text-[#475467]">
                                {src === "user_override" ? "Modified" : src === "imported" ? "Imported" : "Default"}
                              </span>
                            )}
                          </label>
                          <input
                            type="number"
                            step={step}
                            value={setupDraft[key]}
                            onChange={(e) => setSetupDraft((d) => ({ ...d, [key]: e.target.value }))}
                            disabled={setupLoading || setupSaving}
                            className={`w-28 text-right bg-[var(--bg-app)] border rounded-md px-2.5 py-1 text-[13px] font-medium text-[var(--text-primary)] ${
                              err ? "border-[#F04438]" : "border-[var(--border-default)]"
                            }`}
                          />
                        </div>
                        {err && <p className="text-[11px] text-[#D92D20] text-right">{err}</p>}
                        {key === "edge_clearance_mm" && (
                          <p className="text-[11px] text-[var(--text-secondary)]">
                            Checked by DRC; not enforced by autorouter.
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="bg-[var(--bg-panel)] border border-[var(--border-default)] rounded-lg p-5 space-y-4">
                <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Layer Assignments & Net Classes</h2>
                <div className="space-y-2.5 text-[13px]">
                  <div className="flex items-center justify-between">
                    <span className="text-[var(--text-secondary)]">Copper Layers</span>
                    <span className="font-medium text-[var(--text-primary)]">{geometry.layers.join(", ")}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[var(--text-secondary)]">Default Net Class</span>
                    <span className="font-medium text-[var(--text-primary)]">Default ({analysis?.analysis.nets.total_count ?? activeBoard.net_count} nets)</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[var(--text-secondary)]">Board Dimensions</span>
                    <span className="font-medium text-[var(--text-primary)]">
                      {((analysis as any)?.dimensions?.width_mm || activeBoard.dimensions.width_mm || 0).toFixed(1)} × {((analysis as any)?.dimensions?.height_mm || activeBoard.dimensions.height_mm || 0).toFixed(1)} mm
                    </span>
                  </div>
                </div>
              </div>

              <div className="bg-[var(--bg-panel)] border border-[var(--border-default)] rounded-lg p-5 space-y-4 md:col-span-2">
                <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Routing Preferences & Advanced Settings</h2>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  <div>
                    <label className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                      Routing Strategy
                    </label>
                    <select
                      value={routeStrategy}
                      onChange={(e) => onChangeRouteStrategy?.(e.target.value)}
                      className="w-full bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg px-3 py-2 text-[13px] text-[var(--text-primary)]"
                    >
                      <option value="default">Balanced (Default)</option>
                      <option value="fast">Fast</option>
                      <option value="high_effort">High Effort</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                      Max Rip-up Passes
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={100}
                      value={maxPasses}
                      onChange={(e) => onChangeMaxPasses?.(Number(e.target.value) || 10)}
                      className="w-full bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg px-3 py-2 text-[13px] text-[var(--text-primary)]"
                    />
                  </div>
                  <div>
                    <label className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                      Worker Threads
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={16}
                      value={threads}
                      onChange={(e) => onChangeThreads?.(Number(e.target.value) || 4)}
                      className="w-full bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg px-3 py-2 text-[13px] text-[var(--text-primary)]"
                    />
                  </div>
                </div>
              </div>
            </div>

            {/* Net Classes */}
            {setupConfig && (
              <div className="bg-[var(--bg-panel)] border border-[var(--border-default)] rounded-xl p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Net Classes</h2>
                    <p className="text-[12px] text-[var(--text-secondary)]">Create and edit per-class track width, clearance, and via rules. Default cannot be deleted.</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const base = "Class";
                      let idx = 1;
                      const existing = setupConfig.net_classes || { Default: { trace_width: setupConfig.track_width_mm, clearance: setupConfig.clearance_mm, via_dia: setupConfig.via_diameter_mm, via_drill: setupConfig.via_drill_mm } };
                      while (existing[`${base}_${idx}`]) idx++;
                      const name = `${base}_${idx}`;
                      setSetupConfig({
                        ...setupConfig,
                        net_classes: {
                          ...existing,
                          [name]: { trace_width: setupConfig.track_width_mm, clearance: setupConfig.clearance_mm, via_dia: setupConfig.via_diameter_mm, via_drill: setupConfig.via_drill_mm },
                        },
                      });
                    }}
                    className="px-3 py-1.5 text-[12px] font-medium bg-[#FFF7ED] text-[var(--accent-primary)] border border-[#FDBA74] rounded-lg hover:bg-[#FFEDD5]"
                  >
                    + Add Net Class
                  </button>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-[12px]">
                    <thead>
                      <tr className="border-b border-[var(--border-default)] text-[var(--text-secondary)]">
                        <th className="py-2 pr-3">Class</th>
                        <th className="py-2 pr-3">Width (mm)</th>
                        <th className="py-2 pr-3">Clearance (mm)</th>
                        <th className="py-2 pr-3">Via Dia (mm)</th>
                        <th className="py-2 pr-3">Via Drill (mm)</th>
                        <th className="py-2 pr-3">Nets</th>
                        <th className="py-2"></th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E5E9]">
                      {Object.entries(
                        setupConfig.net_classes && Object.keys(setupConfig.net_classes).length > 0
                          ? setupConfig.net_classes
                          : { Default: { trace_width: setupConfig.track_width_mm, clearance: setupConfig.clearance_mm, via_dia: setupConfig.via_diameter_mm, via_drill: setupConfig.via_drill_mm } }
                      ).map(([clsName, clsRules]: [string, any]) => {
                        const assignedCount = Object.values(setupConfig.net_assignments || {}).filter((c) => c === clsName).length;
                        return (
                          <tr key={clsName}>
                            <td className="py-2 pr-3 font-medium text-[var(--text-primary)]">{clsName}</td>
                            {(["trace_width", "clearance", "via_dia", "via_drill"] as const).map((k) => (
                              <td key={k} className="py-2 pr-3">
                                <input
                                  type="number"
                                  step={0.05}
                                  min={0.05}
                                  value={clsRules?.[k] ?? 0.2}
                                  onChange={(e) => {
                                    const val = parseFloat(e.target.value) || 0.2;
                                    const cur = setupConfig.net_classes || {};
                                    setSetupConfig({
                                      ...setupConfig,
                                      net_classes: { ...cur, [clsName]: { ...(cur[clsName] || {}), [k]: val } },
                                    });
                                  }}
                                  className="w-20 bg-[var(--bg-app)] border border-[var(--border-default)] rounded px-2 py-1 text-[12px]"
                                />
                              </td>
                            ))}
                            <td className="py-2 pr-3 text-[var(--text-secondary)]">{assignedCount}</td>
                            <td className="py-2 text-right">
                              {clsName !== "Default" && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    const nextClasses = { ...(setupConfig.net_classes || {}) };
                                    delete nextClasses[clsName];
                                    const nextAssign = { ...(setupConfig.net_assignments || {}) };
                                    for (const [n, c] of Object.entries(nextAssign)) {
                                      if (c === clsName) nextAssign[n] = "Default";
                                    }
                                    setSetupConfig({ ...setupConfig, net_classes: nextClasses, net_assignments: nextAssign });
                                  }}
                                  className="text-[#DC2626] hover:underline text-[11px]"
                                >
                                  Delete
                                </button>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Net Assignments & Net Types */}
            {setupConfig && (
              <div className="bg-[var(--bg-panel)] border border-[var(--border-default)] rounded-xl p-5 space-y-3">
                <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Net Assignments & Classification</h2>
                <p className="text-[12px] text-[var(--text-secondary)]">Assign board nets to Net Classes and classify Net Types (Signal, Power, Ground, Clock).</p>
                <div className="max-h-64 overflow-y-auto border border-[var(--border-default)] rounded-lg divide-y divide-[#E2E5E9]">
                  {Array.from(
                    new Set(
                      geometry.footprints.flatMap((fp) =>
                        fp.pads.map((p) => p.net_name).filter((n): n is string => Boolean(n))
                      )
                    )
                  )
                    .sort()
                    .map((netName) => {
                      const clsNames = Object.keys(
                        setupConfig.net_classes && Object.keys(setupConfig.net_classes).length > 0
                          ? setupConfig.net_classes
                          : { Default: {} }
                      );
                      return (
                        <div key={netName} className="px-3 py-2 flex items-center justify-between gap-2 text-[12px]">
                          <span className="font-mono font-medium text-[var(--text-primary)] truncate flex-1">{netName}</span>
                          <select
                            value={(setupConfig.net_assignments || {})[netName] || "Default"}
                            onChange={(e) =>
                              setSetupConfig({
                                ...setupConfig,
                                net_assignments: { ...(setupConfig.net_assignments || {}), [netName]: e.target.value },
                              })
                            }
                            className="bg-[var(--bg-app)] border border-[var(--border-default)] rounded px-2 py-1 text-[12px]"
                          >
                            {clsNames.map((c) => (
                              <option key={c} value={c}>{c}</option>
                            ))}
                          </select>
                          <select
                            value={(setupConfig.net_types || {})[netName] || "Signal"}
                            onChange={(e) =>
                              setSetupConfig({
                                ...setupConfig,
                                net_types: { ...(setupConfig.net_types || {}), [netName]: e.target.value },
                              })
                            }
                            className="bg-[var(--bg-app)] border border-[var(--border-default)] rounded px-2 py-1 text-[12px]"
                          >
                            {["Signal", "Power", "Ground", "Clock", "Unspecified"].map((t) => (
                              <option key={t} value={t}>{t}</option>
                            ))}
                          </select>
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedNet(netName);
                              setActiveTab("pcb");
                            }}
                            className="px-2 py-1 text-[11px] text-[var(--accent-primary)] hover:bg-[#FFF7ED] rounded"
                          >
                            View
                          </button>
                        </div>
                      );
                    })}
                </div>
              </div>
            )}
          </div>
        </div>
      ) : (
        /* THREE-PANEL PCB WORKSPACE */
        <div className="flex-1 flex min-h-0 overflow-hidden">
          {/* LEFT PANEL (~26%) */}
          {leftOpen && (
            <LeftPanel
              activeBoard={activeBoard}
              analysis={analysis}
              geometry={geometry}
              activeGeometry={activeGeometry}
              setupConfig={setupConfig}
              solutions={solutions}
              boardIssues={boardIssues}
              isAutoFixing={isAutoFixing}
              onAutoFix={onAutoFix}
              autoFixPreview={autoFixPreview}
              onPreviewAutoFix={onPreviewAutoFix}
              onCancelAutoFixPreview={onCancelAutoFixPreview}
              selectedRevIdx={selectedRevIdx}
              onSelectRevIdx={(idx) => {
                setSelectedRevIdx(idx);
                setViewportMode("routed");
                if (solutions[idx]) {
                  onSelectSolution?.(solutions[idx].id);
                }
              }}
              selectedNet={selectedNet}
              onSelectNet={setSelectedNet}
              selectedObject={selectedObject}
              onSelectObject={setSelectedObject}
              chatMessages={chatMessages}
              chatInput={chatInput}
              isChatLoading={isChatLoading}
              onChatInputChange={onChatInputChange ?? (() => {})}
              onSendChatMessage={(customMsg) => {
                if (customMsg) {
                  onChatInputChange?.(customMsg);
                  setTimeout(() => onSendChatMessage?.(), 60);
                } else {
                  onSendChatMessage?.();
                }
              }}
              onApprovalDecision={onApprovalDecision}
              revisionsOpen={revisionsOpen}
              setRevisionsOpen={setRevisionsOpen}
              anomaliesOpen={anomaliesOpen}
              setAnomaliesOpen={setAnomaliesOpen}
              nexusOpen={cooperOpen}
              setNexusOpen={setCooperOpen}
            />
          )}

          {/* CENTRAL PCB CANVAS (~50% or expanded) */}
          <main className="flex-1 relative min-w-0 min-h-0 overflow-hidden bg-[#E9EBEE] flex flex-col">
            {/* Dedicated Non-Overlapping Canvas Toolbar + Routing Stats Bar */}
            <div className="shrink-0 flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 bg-[var(--bg-panel)] border-b border-[var(--border-default)] z-10">
              <div className="flex items-center gap-1 bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg p-1">
                {[
                  { id: "select" as const, icon: MousePointer2, label: "Selection Tool" },
                  { id: "measure" as const, icon: Ruler, label: "Measurement Tool" },
                  { id: "inspect" as const, icon: Search, label: "Board Inspection Tool" },
                  { id: "display" as const, icon: SlidersHorizontal, label: "Display Options" },
                ].map((t) => {
                  const Icon = t.icon;
                  return (
                    <button
                      key={t.id}
                      onClick={() => setActiveTool(t.id)}
                      title={t.label}
                      className={`p-1.5 rounded-md transition-colors ${
                        activeTool === t.id
                          ? "bg-[#FFF7ED] text-[var(--accent-primary)]"
                          : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-panel)]"
                      }`}
                    >
                      <Icon className="w-4 h-4" />
                    </button>
                  );
                })}
              </div>

              {hasRoutingActivity && (
                <div className="flex flex-wrap items-center gap-3 bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg px-3 py-1 text-[12px] max-w-full">
                  {isRouting || !activeSolution ? (
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span className="w-2 h-2 rounded-full bg-[var(--accent-primary)] animate-pulse shrink-0" />
                      <span className="text-[var(--accent-primary)] font-semibold tabular-nums shrink-0">
                        Routing {jobStatus?.progress_percentage ?? 0}%
                      </span>
                      <div className="w-24 sm:w-36 h-2 rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden shrink-0">
                        <div
                          className="h-full bg-[var(--accent-primary)] rounded-full transition-all duration-150"
                          style={{ width: `${Math.max(2, Math.min(100, jobStatus?.progress_percentage ?? 0))}%` }}
                        />
                      </div>
                      {jobStatus?.phase_message && (
                        <span className="text-[11px] text-[var(--text-secondary)] font-mono truncate max-w-[260px]" title={jobStatus.phase_message}>
                          {jobStatus.phase_message}
                        </span>
                      )}
                    </div>
                  ) : (
                    <>
                      <span className="text-[var(--text-secondary)]">
                        Rev <strong className="text-[var(--text-primary)]">{solutions.length - selectedRevIdx}</strong>
                      </span>
                      <span className="text-[var(--text-secondary)]">
                        Vias <strong className="text-[var(--text-primary)]">{activeSolution.metrics.via_count}</strong>
                      </span>
                      <span className="text-[var(--text-secondary)]">
                        Length <strong className="text-[var(--text-primary)]">{activeSolution.metrics.total_wire_length_mm.toFixed(1)}mm</strong>
                      </span>
                      <span className="text-[var(--text-secondary)]">
                        Completion <strong className="text-[var(--text-primary)]">{Math.round(activeSolution.metrics.completion_percentage)}%</strong>
                      </span>
                    </>
                  )}
                </div>
              )}
            </div>

            {/* PCBViewer Canvas */}
            <div className="flex-1 min-h-0">
              <PCBViewer
                key={activeBoard.id}
                geometry={activeGeometry}
                visibility={visibility}
                selectedObject={selectedObject}
                highlightedNet={selectedNet}
                onSelectNet={setSelectedNet}
                onSelectObject={setSelectedObject}
                onToggleLayer={toggleLayer}
                selectedDiffPair={selectedDiffPair}
                onClearDiffPair={() => setSelectedDiffPair(null)}
                theme="light"
                hideHeader={true}
              />
            </div>

            {/* Floating Bottom Toolbar (only when revisions are available) */}
            {solutions.length > 0 && activeSolution && (
              <div className="absolute bottom-3 left-1/2 -translate-x-1/2 z-10 max-w-[calc(100%-24px)] flex flex-wrap items-center justify-center gap-2 bg-[var(--bg-panel)]/95 backdrop-blur-sm border border-[var(--border-default)] rounded-lg px-3 py-2 shadow-md">
                <div className="flex items-center bg-[var(--bg-app)] border border-[var(--border-default)] rounded-md p-0.5 text-[12px]">
                  <button
                    onClick={() => setViewportMode("original")}
                    className={`px-2.5 py-1 rounded transition-colors ${
                      viewportMode === "original"
                        ? "bg-[var(--bg-panel)] text-[var(--text-primary)] font-medium shadow-sm"
                        : "text-[var(--text-secondary)]"
                    }`}
                  >
                    Original
                  </button>
                  <button
                    onClick={() => setViewportMode("routed")}
                    className={`px-2.5 py-1 rounded transition-colors ${
                      viewportMode === "routed"
                        ? "bg-[var(--bg-panel)] text-[var(--accent-primary)] font-medium shadow-sm"
                        : "text-[var(--text-secondary)]"
                    }`}
                  >
                    Routed
                  </button>
                </div>

                <div className="flex items-center gap-1">
                  <button
                    onClick={() => {
                      const newIdx = Math.min(solutions.length - 1, selectedRevIdx + 1);
                      setSelectedRevIdx(newIdx);
                      if (solutions[newIdx]) onSelectSolution?.(solutions[newIdx].id);
                    }}
                    disabled={selectedRevIdx >= solutions.length - 1}
                    title="Previous Revision"
                    className="p-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)] disabled:opacity-30"
                  >
                    <ChevronLeft className="w-4 h-4" />
                  </button>
                  <input
                    type="range"
                    min={0}
                    max={Math.max(0, solutions.length - 1)}
                    value={selectedRevIdx}
                    onChange={(e) => {
                      const newIdx = Number(e.target.value);
                      setSelectedRevIdx(newIdx);
                      setViewportMode("routed");
                      if (solutions[newIdx]) onSelectSolution?.(solutions[newIdx].id);
                    }}
                    className="w-20 accent-[#F97316]"
                  />
                  <button
                    onClick={() => {
                      const newIdx = Math.max(0, selectedRevIdx - 1);
                      setSelectedRevIdx(newIdx);
                      if (solutions[newIdx]) onSelectSolution?.(solutions[newIdx].id);
                    }}
                    disabled={selectedRevIdx <= 0}
                    title="Next Revision"
                    className="p-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)] disabled:opacity-30"
                  >
                    <ChevronRight className="w-4 h-4" />
                  </button>
                </div>

                <a
                  href={api.getDownloadSolutionUrl(activeSolution.id)}
                  className="flex items-center gap-1.5 px-3 py-1 bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-[12px] font-medium rounded-md transition-colors"
                >
                  <FileDown className="w-3.5 h-3.5" />
                  Export PCB
                </a>
                <a
                  href={api.getDownloadProjectZipUrl(activeSolution.id, activeBoard.id)}
                  className="flex items-center gap-1.5 px-2.5 py-1 bg-[#1E293B] hover:bg-[#334155] text-slate-100 border border-[#334155] text-[12px] font-medium rounded-md transition-colors"
                  title="Download complete KiCad project ZIP (routed .kicad_pcb + companions + DRC & comparison reports)"
                >
                  <FileDown className="w-3.5 h-3.5" />
                  Project ZIP
                </a>
              </div>
            )}
          </main>

          {/* RIGHT PANEL — BOARD CONTENT (~25%) */}
          {rightOpen && (
            <aside className="w-[25%] min-w-[260px] max-w-[340px] shrink-0 bg-[var(--bg-panel)] border-l border-[var(--border-default)] flex flex-col min-h-0">
              <div className="px-4 py-3 border-b border-[var(--border-default)] shrink-0">
                <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Board Content</h2>
              </div>

              <div className="flex-1 overflow-y-auto divide-y divide-[#E2E5E9]">
                {/* Layers */}
                <div>
                  <button
                    onClick={() => setLayersOpen((v) => !v)}
                    className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-[var(--bg-app)] transition-colors"
                  >
                    <span className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-primary)]">
                      {layersOpen ? <ChevronDown className="w-4 h-4 text-[var(--text-secondary)]" /> : <ChevronRight className="w-4 h-4 text-[var(--text-secondary)]" />}
                      <Layers className="w-4 h-4 text-[var(--text-secondary)]" />
                      Layers
                    </span>
                  </button>
                  {layersOpen && (
                    <div className="px-4 pb-3 space-y-1">
                      {geometry.layers.map((layer) => {
                        const visible = visibility.layers[layer] ?? true;
                        const meta = LAYER_META[layer] || { color: "#667085", label: "Copper Layer" };
                        return (
                          <button
                            key={layer}
                            onClick={() => toggleLayer(layer)}
                            className="w-full flex items-center justify-between px-2.5 py-2 rounded-md hover:bg-[var(--bg-app)] transition-colors"
                          >
                            <span className="flex items-center gap-2.5">
                              <span
                                className="w-3 h-3 rounded-sm shrink-0"
                                style={{ backgroundColor: meta.color }}
                              />
                              <span className="text-[13px] font-medium text-[var(--text-primary)]">{layer}</span>
                              <span className="text-[11px] text-[var(--text-secondary)]">{meta.label}</span>
                            </span>
                            {visible ? (
                              <Eye className="w-4 h-4 text-[var(--text-secondary)]" />
                            ) : (
                              <EyeOff className="w-4 h-4 text-[#98A2B3]" />
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Objects Section */}
                <div className="border-t border-[var(--border-default)]">
                  <div className="px-3 pt-3 pb-1">
                    <button
                      onClick={() => setObjectsOpen((v) => !v)}
                      className="w-full flex items-center justify-between text-left group"
                    >
                      <div className="flex items-center gap-2 flex-1 mr-3">
                        <span className="text-[13px] font-semibold text-[var(--text-secondary)]">Objects</span>
                        <div className="h-[1px] flex-1 bg-[var(--border-default)]" />
                      </div>
                      {objectsOpen ? (
                        <ChevronDown className="w-4 h-4 text-[var(--text-secondary)] group-hover:text-[var(--text-primary)] transition-colors" />
                      ) : (
                        <ChevronRight className="w-4 h-4 text-[var(--text-secondary)] group-hover:text-[var(--text-primary)] transition-colors" />
                      )}
                    </button>
                  </div>
                  {objectsOpen && (
                    <div className="px-2 pb-2 space-y-0.5">
                      {[
                        { key: "planes" as const, label: "Planes", icon: PlanesIcon, hasSlider: true },
                        { key: "wires" as const, label: "Wires", icon: WiresIcon },
                        { key: "vias" as const, label: "Vias", icon: ViasIcon },
                        { key: "pins" as const, label: "Pins", icon: PinsIcon },
                        { key: "outlines" as const, label: "Outlines", icon: OutlinesIcon },
                        { key: "titles" as const, label: "Titles", icon: TitlesIcon },
                        { key: "keepouts" as const, label: "Keepouts", icon: KeepoutsIcon },
                        { key: "wire_keepouts" as const, label: "Wire Keepouts", icon: WireKeepoutsIcon },
                        { key: "via_keepouts" as const, label: "Via Keepouts", icon: ViaKeepoutsIcon },
                        { key: "placement_keepouts" as const, label: "Placement Keepouts", icon: PlacementKeepoutsIcon },
                      ].map((obj) => {
                        const visible = visibility.objects[obj.key];
                        const Icon = obj.icon;
                        return (
                          <div
                            key={obj.key}
                            className="w-full flex items-center justify-between px-2.5 py-1 rounded-md hover:bg-[var(--bg-app)] transition-colors"
                          >
                            <div
                              onClick={() => toggleObject(obj.key)}
                              className="flex items-center gap-2.5 min-w-0 flex-1 cursor-pointer select-none"
                            >
                              <Icon className="w-5 h-5 shrink-0" />
                              <span
                                className={`text-[13px] font-medium transition-colors truncate ${
                                  visible ? "text-[var(--text-primary)]" : "text-slate-400 opacity-60"
                                }`}
                              >
                                {obj.label}
                              </span>
                            </div>

                            <div className="flex items-center gap-2 shrink-0">
                              {obj.hasSlider && (
                                <input
                                  type="range"
                                  min={0}
                                  max={1}
                                  step={0.05}
                                  value={visibility.planes_opacity ?? 0.8}
                                  onChange={(e) => setPlanesOpacity(parseFloat(e.target.value))}
                                  className="w-16 h-1.5 accent-[#F97316] bg-slate-700/60 rounded cursor-pointer"
                                  title={`Planes Opacity: ${Math.round((visibility.planes_opacity ?? 0.8) * 100)}%`}
                                />
                              )}
                              <button
                                onClick={() => toggleObject(obj.key)}
                                className="p-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
                                title={visible ? `Hide ${obj.label}` : `Show ${obj.label}`}
                              >
                                {visible ? (
                                  <Eye className="w-4 h-4" />
                                ) : (
                                  <EyeOff className="w-4 h-4 text-slate-400" />
                                )}
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Guides Section */}
                <div className="border-t border-[var(--border-default)]">
                  <div className="px-3 pt-3 pb-1">
                    <button
                      onClick={() => setGuidesOpen((v) => !v)}
                      className="w-full flex items-center justify-between text-left group"
                    >
                      <div className="flex items-center gap-2 flex-1 mr-3">
                        <span className="text-[13px] font-semibold text-[var(--text-secondary)]">Guides</span>
                        <div className="h-[1px] flex-1 bg-[var(--border-default)]" />
                      </div>
                      {guidesOpen ? (
                        <ChevronDown className="w-4 h-4 text-[var(--text-secondary)] group-hover:text-[var(--text-primary)] transition-colors" />
                      ) : (
                        <ChevronRight className="w-4 h-4 text-[var(--text-secondary)] group-hover:text-[var(--text-primary)] transition-colors" />
                      )}
                    </button>
                  </div>
                  {guidesOpen && (
                    <div className="px-2 pb-2 space-y-0.5">
                      {[
                        { key: "clearance" as const, label: "Clearance", icon: ClearanceIcon },
                        { key: "decoupling" as const, label: "Decoupling", icon: DecouplingIcon },
                        { key: "diff_pairs" as const, label: "Differential Pairs", icon: DiffPairsIcon },
                        { key: "ratlines" as const, label: "Ratlines", icon: RatlinesIcon },
                        { key: "rulers" as const, label: "Rulers", icon: RulersIcon },
                        { key: "grid" as const, label: "Background Grid", icon: BackgroundGridIcon },
                      ].map((guide) => {
                        const visible = visibility.guides ? visibility.guides[guide.key] : true;
                        const Icon = guide.icon;
                        return (
                          <React.Fragment key={guide.key}>
                          <div
                            className="w-full flex items-center justify-between px-2.5 py-1 rounded-md hover:bg-[var(--bg-app)] transition-colors"
                          >
                            <div
                              onClick={() => {
                                if (guide.key === "diff_pairs") {
                                  setDiffPairsExpanded((v) => !v);
                                } else {
                                  toggleGuide(guide.key);
                                }
                              }}
                              className="flex items-center gap-2 min-w-0 flex-1 cursor-pointer select-none"
                            >
                              <Icon className="w-5 h-5 shrink-0" />
                              <span
                                className={`text-[13px] font-medium transition-colors truncate ${
                                  visible ? "text-[var(--text-primary)]" : "text-slate-400 opacity-60"
                                }`}
                              >
                                {guide.label}
                              </span>
                              {guide.key === "diff_pairs" && (
                                <span className="ml-auto text-[11px] font-mono text-[var(--text-secondary)]">
                                  {resolveDifferentialPairs(activeGeometry).length}
                                </span>
                              )}
                              {guide.key === "decoupling" && (
                                <span className="ml-auto text-[11px] font-mono text-[var(--text-secondary)]">
                                  {activeGeometry?.decoupling_pairs?.length ?? 0}
                                </span>
                              )}
                            </div>

                            <button
                              onClick={() => toggleGuide(guide.key)}
                              className="p-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors shrink-0"
                              title={visible ? `Hide ${guide.label}` : `Show ${guide.label}`}
                            >
                              {visible ? (
                                <Eye className="w-3.5 h-3.5 text-emerald-500" />
                              ) : (
                                <EyeOff className="w-3.5 h-3.5 opacity-40" />
                              )}
                            </button>
                          </div>
                          {guide.key === "diff_pairs" && diffPairsExpanded && (() => {
                            const pairs = resolveDifferentialPairs(activeGeometry);
                            return (
                              <div className="pl-7 pr-2 py-1 space-y-0.5">
                                {pairs.map((dp) => (
                                  <button
                                    key={dp.name}
                                    type="button"
                                    onClick={() => setSelectedDiffPair(selectedDiffPair === dp.name ? null : dp.name)}
                                    className={`w-full flex items-center justify-between px-2 py-1 rounded text-xs font-mono transition-colors ${
                                      selectedDiffPair === dp.name
                                        ? "bg-red-500/20 text-red-400 ring-1 ring-red-500/40"
                                        : "text-[var(--text-secondary)] hover:bg-[var(--bg-app)]"
                                    }`}
                                  >
                                    <span className="truncate">{dp.name}</span>
                                    <span className="text-[10px] opacity-75">{dp.pinCount} pins</span>
                                  </button>
                                ))}
                              </div>
                            );
                          })()}
                          </React.Fragment>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>

              {/* Reset View */}
              <div className="p-3 border-t border-[var(--border-default)] shrink-0">
                <button
                  onClick={handleResetView}
                  className="w-full flex items-center justify-center py-2 px-3 bg-[var(--bg-app)] hover:bg-[#E2E8F0] dark:hover:bg-slate-800 border border-[var(--border-default)] rounded-lg text-[13px] font-medium text-[var(--text-primary)] transition-colors shadow-sm"
                >
                  Reset View
                </button>
              </div>
            </aside>
          )}
        </div>
      )}
    </div>
  );
};
