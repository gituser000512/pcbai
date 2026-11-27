import React, { useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type {
  BoardMetadata,
  BoardAnalysis,
  BoardSetupConfig,
  GeometryData,
  JobStatus,
  Solution,
  BoardVisibilityState,
  SelectedBoardObject,
} from "../types";
import { PCBViewer } from "./PCBViewer";
import { DocsAndRulesPanel } from "./DocsAndRulesPanel";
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
  AlertTriangle,
  Layers,
  Eye,
  EyeOff,
  Cpu,
  MousePointer2,
  Ruler,
  Search,
  SlidersHorizontal,
  Send,
  Paperclip,
  RotateCcw,
  Pencil,
  GitBranch,
  Bot,
  Square,
  Minus,
  Circle,
  Grid3X3,
  Zap,
} from "lucide-react";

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
}) => {
  const [activeTab, setActiveTab] = useState<"setup" | "pcb" | "docs">("pcb");
  const [leftOpen, setLeftOpen] = useState<boolean>(true);
  const [rightOpen, setRightOpen] = useState<boolean>(true);
  const [viewportMode, setViewportMode] = useState<"original" | "routed">(
    solutionGeometry ? "routed" : "original"
  );
  const [selectedRevIdx, setSelectedRevIdx] = useState<number>(0);

  // Left panel collapsible sections
  const [revisionsOpen, setRevisionsOpen] = useState<boolean>(false);
  const [anomaliesOpen, setAnomaliesOpen] = useState<boolean>(false);
  const [statsOpen, setStatsOpen] = useState<boolean>(false);
  const [cooperOpen, setCooperOpen] = useState<boolean>(true);

  // Right panel collapsible sections
  const [layersOpen, setLayersOpen] = useState<boolean>(true);
  const [objectsOpen, setObjectsOpen] = useState<boolean>(true);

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
      airwires: true,
    },
  }));

  const activeGeometry =
    viewportMode === "routed" && solutionGeometry ? solutionGeometry : geometry;
  const activeSolution = solutions[selectedRevIdx] || solutions[0] || null;
  const anomalies = activeGeometry.drc_violations || [];
  const hasRoutingActivity = isRouting || solutions.length > 0;

  const toggleLayer = (layer: string) => {
    setVisibility((prev) => ({
      ...prev,
      layers: { ...prev.layers, [layer]: !(prev.layers[layer] ?? true) },
    }));
  };

  const toggleObject = (key: keyof BoardVisibilityState["objects"]) => {
    setVisibility((prev) => ({
      ...prev,
      objects: { ...prev.objects, [key]: !prev.objects[key] },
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
        airwires: true,
      },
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
                      {activeBoard.dimensions.width_mm.toFixed(1)} × {activeBoard.dimensions.height_mm.toFixed(1)} mm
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
          {/* LEFT PANEL (~25%) */}
          {leftOpen && (
            <aside className="w-[25%] min-w-[280px] max-w-[380px] shrink-0 bg-[var(--bg-panel)] border-r border-[var(--border-default)] flex flex-col min-h-0">
              {/* Collapsible Top Sections */}
              <div className="overflow-y-auto divide-y divide-[#E2E5E9] shrink-0 max-h-[45%]">
                {/* Net Inspector */}
                {selectedNet && (
                  <div className="px-4 py-3 bg-[#FFF7ED]/60 space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[12px] font-semibold text-[var(--text-primary)]">
                        Net Inspector: <span className="font-mono text-[var(--accent-primary)]">{selectedNet}</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => setSelectedNet(null)}
                        className="text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                      >
                        Clear
                      </button>
                    </div>
                    {(() => {
                      const netPads = activeGeometry.footprints.flatMap((fp) =>
                        fp.pads.filter((p) => p.net_name === selectedNet).map((p) => ({ ref: fp.ref, id: p.id, net_id: p.net_id }))
                      );
                      const netId = netPads[0]?.net_id;
                      const netTracks = netId ? activeGeometry.tracks.filter((t) => t.net_id === netId) : [];
                      const netVias = netId ? activeGeometry.vias.filter((v) => v.net_id === netId) : [];
                      const totalLen = netTracks.reduce((acc, t) => acc + Math.hypot(t.x2 - t.x1, t.y2 - t.y1), 0);
                      const layersUsed = Array.from(new Set(netTracks.map((t) => t.layer)));
                      return (
                        <div className="text-[11px] text-[#475467] grid grid-cols-2 gap-x-2 gap-y-0.5">
                          <span>Class: {(setupConfig?.net_assignments || {})[selectedNet] || "Default"}</span>
                          <span>Type: {(setupConfig?.net_types || {})[selectedNet] || "Signal"}</span>
                          <span>Pads: {netPads.length}</span>
                          <span>Tracks: {netTracks.length}</span>
                          <span>Vias: {netVias.length}</span>
                          <span>Length: {totalLen.toFixed(2)} mm</span>
                          <span className="col-span-2 truncate">
                            Layers: {layersUsed.length > 0 ? layersUsed.join(", ") : "None"}
                          </span>
                        </div>
                      );
                    })()}
                  </div>
                )}
                {/* Revisions */}
                <div>
                  <button
                    onClick={() => setRevisionsOpen((v) => !v)}
                    className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-[var(--bg-app)] transition-colors"
                  >
                    <span className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-primary)]">
                      {revisionsOpen ? <ChevronDown className="w-4 h-4 text-[var(--text-secondary)]" /> : <ChevronRight className="w-4 h-4 text-[var(--text-secondary)]" />}
                      <GitBranch className="w-4 h-4 text-[var(--text-secondary)]" />
                      Revisions
                    </span>
                    <span className="px-2 py-0.5 text-[11px] font-medium bg-[var(--bg-app)] border border-[var(--border-default)] rounded-full text-[var(--text-secondary)]">
                      {solutions.length}
                    </span>
                  </button>
                  {revisionsOpen && (
                    <div className="px-4 pb-3 space-y-1.5">
                      {solutions.length === 0 ? (
                        <div className="text-[12px] text-[var(--text-secondary)]">No routing revisions yet.</div>
                      ) : (
                        solutions.map((s, idx) => (
                          <button
                            key={s.id}
                            onClick={() => {
                              setSelectedRevIdx(idx);
                              setViewportMode("routed");
                            }}
                            className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-md text-[12px] border transition-colors ${
                              selectedRevIdx === idx && viewportMode === "routed"
                                ? "bg-[#FFF7ED] border-[var(--accent-primary)] text-[var(--text-primary)]"
                                : "bg-[var(--bg-app)] border-[var(--border-default)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                            }`}
                          >
                            <span className="font-medium">Rev {solutions.length - idx}</span>
                            <span>{Math.round(s.metrics.completion_percentage)}% · {s.metrics.via_count}v</span>
                          </button>
                        ))
                      )}
                    </div>
                  )}
                </div>

                {/* Anomalies */}
                <div>
                  <button
                    onClick={() => setAnomaliesOpen((v) => !v)}
                    className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-[var(--bg-app)] transition-colors"
                  >
                    <span className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-primary)]">
                      {anomaliesOpen ? <ChevronDown className="w-4 h-4 text-[var(--text-secondary)]" /> : <ChevronRight className="w-4 h-4 text-[var(--text-secondary)]" />}
                      <AlertTriangle className="w-4 h-4 text-[var(--accent-primary)]" />
                      Anomalies
                    </span>
                    <span className="px-2 py-0.5 text-[11px] font-medium bg-[var(--bg-app)] border border-[var(--border-default)] rounded-full text-[var(--text-secondary)]">
                      {anomalies.length}
                    </span>
                  </button>
                  {anomaliesOpen && (
                    <div className="px-4 pb-3 space-y-1.5 max-h-40 overflow-y-auto">
                      {anomalies.length === 0 ? (
                        <div className="text-[12px] text-[var(--text-secondary)]">No anomalies detected.</div>
                      ) : (
                        anomalies.slice(0, 20).map((m: any, i: number) => (
                          <button
                            key={i}
                            onClick={() =>
                              setSelectedObject({
                                type: "pad",
                                ref: m.rule_type || "DRC",
                                padId: String(i + 1),
                                x: m.x_mm || 0,
                                y: m.y_mm || 0,
                                net_id: 0,
                                net_name: m.description || "",
                                layers: ["F.Cu"],
                                padType: "smd",
                              })
                            }
                            className="w-full text-left px-2.5 py-1.5 rounded-md bg-[var(--bg-app)] hover:bg-[#FFF7ED] border border-[var(--border-default)] text-[12px] text-[var(--text-primary)] transition-colors"
                          >
                            <div className="font-medium truncate">{m.rule_type}</div>
                            <div className="text-[11px] text-[var(--text-secondary)] truncate">{m.description}</div>
                          </button>
                        ))
                      )}
                    </div>
                  )}
                </div>

                {/* Collapsed Board Statistics */}
                <div>
                  <button
                    onClick={() => setStatsOpen((v) => !v)}
                    className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-[var(--bg-app)] transition-colors"
                  >
                    <span className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-primary)]">
                      {statsOpen ? <ChevronDown className="w-4 h-4 text-[var(--text-secondary)]" /> : <ChevronRight className="w-4 h-4 text-[var(--text-secondary)]" />}
                      Board Statistics
                    </span>
                  </button>
                  {statsOpen && (
                    <div className="px-4 pb-3 grid grid-cols-2 gap-2 text-[12px]">
                      <div className="bg-[var(--bg-app)] p-2 rounded-md border border-[var(--border-default)]">
                        <div className="text-[var(--text-secondary)]">Size</div>
                        <div className="font-medium text-[var(--text-primary)]">
                          {activeBoard.dimensions.width_mm.toFixed(1)}×{activeBoard.dimensions.height_mm.toFixed(1)}mm
                        </div>
                      </div>
                      <div className="bg-[var(--bg-app)] p-2 rounded-md border border-[var(--border-default)]">
                        <div className="text-[var(--text-secondary)]">Nets</div>
                        <div className="font-medium text-[var(--text-primary)]">
                          {analysis?.analysis.nets.total_count ?? activeBoard.net_count}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {/* Cooper AI Assistant (Expanded by Default, fills remaining left panel) */}
              <div className="flex-1 flex flex-col min-h-0 border-t border-[var(--border-default)]">
                <button
                  onClick={() => setCooperOpen((v) => !v)}
                  className="px-4 py-3 flex items-center justify-between text-left border-b border-[var(--border-default)] shrink-0"
                >
                  <span className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-primary)]">
                    <Bot className="w-4 h-4 text-[var(--accent-primary)]" />
                    NEXUS AI Assistant
                  </span>
                  {cooperOpen ? <ChevronDown className="w-4 h-4 text-[var(--text-secondary)]" /> : <ChevronRight className="w-4 h-4 text-[var(--text-secondary)]" />}
                </button>

                {cooperOpen && (
                  <>
                    <div className="flex-1 overflow-y-auto p-3 space-y-3 bg-[var(--bg-app)]">
                      {chatMessages.length === 0 ? (
                        <div className="text-[12px] text-[var(--text-secondary)] bg-[var(--bg-panel)] border border-[var(--border-default)] rounded-lg p-3">
                          Ask NEXUS to summarize the board, inspect incomplete nets, or route connections.
                        </div>
                      ) : (
                        chatMessages.map((m, idx) => (
                          <div
                            key={idx}
                            className={`flex flex-col ${
                              m.sender === "user" ? "items-end" : "items-start"
                            }`}
                          >
                            <div
                              className={`max-w-[90%] rounded-lg px-3 py-2 text-[13px] leading-relaxed ${
                                m.sender === "user"
                                  ? "bg-[var(--accent-primary)] text-white"
                                  : "bg-[var(--bg-panel)] border border-[var(--border-default)] text-[var(--text-primary)]"
                              }`}
                            >
                              {m.sender === "cooper" ? (
                                <ReactMarkdown
                                  remarkPlugins={[remarkGfm]}
                                  components={{
                                    h1: ({ children }) => <h1 className="text-[14px] font-bold mt-1 mb-1">{children}</h1>,
                                    h2: ({ children }) => <h2 className="text-[13px] font-bold mt-1 mb-1">{children}</h2>,
                                    h3: ({ children }) => <h3 className="text-[13px] font-semibold text-[var(--accent-primary)] mt-1 mb-1">{children}</h3>,
                                    p: ({ children }) => <p className="mb-1.5 last:mb-0">{children}</p>,
                                    ul: ({ children }) => <ul className="list-disc pl-4 mb-1.5 space-y-0.5">{children}</ul>,
                                    ol: ({ children }) => <ol className="list-decimal pl-4 mb-1.5 space-y-0.5">{children}</ol>,
                                    code: ({ className, children }) =>
                                      className ? (
                                        <pre className="bg-[var(--bg-app)] border border-[var(--border-default)] rounded p-2 my-1 overflow-x-auto text-[11px]">
                                          <code>{children}</code>
                                        </pre>
                                      ) : (
                                        <code className="bg-[var(--bg-app)] px-1 py-0.5 rounded text-[11px] border border-[var(--border-default)]">
                                          {children}
                                        </code>
                                      ),
                                  }}
                                >
                                  {m.text}
                                </ReactMarkdown>
                              ) : (
                                <span className="whitespace-pre-wrap">{m.text}</span>
                              )}

                              {m.pending_approval && !m.approvalHandled && onApprovalDecision && (
                                <div className="mt-2 flex items-center gap-2">
                                  <button
                                    onClick={() => onApprovalDecision(idx, m.pending_approval!.action_id, true)}
                                    disabled={isChatLoading}
                                    className="px-2.5 py-1 bg-[var(--accent-primary)] text-white text-[11px] font-semibold rounded-md hover:bg-[var(--accent-hover)] disabled:opacity-50"
                                  >
                                    Approve
                                  </button>
                                  <button
                                    onClick={() => onApprovalDecision(idx, m.pending_approval!.action_id, false)}
                                    disabled={isChatLoading}
                                    className="px-2.5 py-1 bg-[var(--bg-app)] text-[var(--text-primary)] border border-[var(--border-default)] text-[11px] font-semibold rounded-md hover:bg-[#E2E5E9] disabled:opacity-50"
                                  >
                                    Reject
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                        ))
                      )}
                      {isChatLoading && (
                        <div className="text-[12px] text-[var(--text-secondary)] italic">NEXUS is thinking...</div>
                      )}
                    </div>

                    {/* Fixed Bottom Chat Input */}
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        onSendChatMessage?.();
                      }}
                      className="p-3 bg-[var(--bg-panel)] border-t border-[var(--border-default)] flex items-center gap-2 shrink-0"
                    >
                      <button
                        type="button"
                        title="Attach"
                        className="p-1.5 text-[var(--text-secondary)] hover:text-[var(--text-primary)] rounded-md"
                      >
                        <Paperclip className="w-4 h-4" />
                      </button>
                      <input
                        type="text"
                        value={chatInput}
                        onChange={(e) => onChatInputChange?.(e.target.value)}
                        placeholder="Ask NEXUS about your board"
                        className="flex-1 bg-[var(--bg-app)] border border-[var(--border-default)] rounded-lg px-3 py-1.5 text-[13px] text-[var(--text-primary)] placeholder-[#667085] focus:outline-none focus:border-[var(--accent-primary)]"
                      />
                      <button
                        type="submit"
                        disabled={isChatLoading || !chatInput.trim()}
                        title="Send"
                        className="p-2 bg-[var(--accent-primary)] text-white rounded-lg hover:bg-[var(--accent-hover)] disabled:opacity-40 transition-colors"
                      >
                        <Send className="w-3.5 h-3.5" />
                      </button>
                    </form>
                  </>
                )}
              </div>
            </aside>
          )}

          {/* CENTRAL PCB CANVAS (~50% or expanded) */}
          <main className="flex-1 relative min-w-0 min-h-0 bg-[#E9EBEE] flex flex-col">
            {/* Upper-Left Floating Toolbar */}
            <div className="absolute top-3 left-3 z-10 flex items-center gap-1 bg-[var(--bg-panel)]/95 backdrop-blur-sm border border-[var(--border-default)] rounded-lg p-1 shadow-sm">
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
                        : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-app)]"
                    }`}
                  >
                    <Icon className="w-4 h-4" />
                  </button>
                );
              })}
            </div>

            {/* Unobtrusive Routing Stats Overlay (only when routing starts or completes) */}
            {hasRoutingActivity && (
              <div className="absolute top-3 left-1/2 -translate-x-1/2 z-10 flex items-center gap-4 bg-[var(--bg-panel)]/95 backdrop-blur-sm border border-[var(--border-default)] rounded-lg px-3.5 py-1.5 text-[12px] shadow-sm">
                {activeSolution ? (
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
                ) : (
                  <span className="text-[var(--accent-primary)] font-medium">
                    Routing in progress ({jobStatus?.progress_percentage ?? 0}%)...
                  </span>
                )}
              </div>
            )}

            {/* PCBViewer Canvas */}
            <div className="flex-1 min-h-0">
              <PCBViewer
                geometry={activeGeometry}
                visibility={visibility}
                selectedObject={selectedObject}
                highlightedNet={selectedNet}
                onSelectNet={setSelectedNet}
                onSelectObject={setSelectedObject}
                onToggleLayer={toggleLayer}
                theme="light"
                hideHeader={true}
              />
            </div>

            {/* Floating Bottom Toolbar (only when revisions are available) */}
            {solutions.length > 0 && activeSolution && (
              <div className="absolute bottom-4 left-1/2 -translate-x-1/2 z-10 flex items-center gap-3 bg-[var(--bg-panel)]/95 backdrop-blur-sm border border-[var(--border-default)] rounded-lg px-3 py-2 shadow-md">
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
                    onClick={() => setSelectedRevIdx((i) => Math.min(solutions.length - 1, i + 1))}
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
                      setSelectedRevIdx(Number(e.target.value));
                      setViewportMode("routed");
                    }}
                    className="w-20 accent-[#F97316]"
                  />
                  <button
                    onClick={() => setSelectedRevIdx((i) => Math.max(0, i - 1))}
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
                  Export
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

                {/* Objects */}
                <div>
                  <button
                    onClick={() => setObjectsOpen((v) => !v)}
                    className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-[var(--bg-app)] transition-colors"
                  >
                    <span className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-primary)]">
                      {objectsOpen ? <ChevronDown className="w-4 h-4 text-[var(--text-secondary)]" /> : <ChevronRight className="w-4 h-4 text-[var(--text-secondary)]" />}
                      Objects
                    </span>
                  </button>
                  {objectsOpen && (
                    <div className="px-4 pb-3 space-y-1">
                      {[
                        { key: "planes" as const, label: "Planes", icon: Square },
                        { key: "wires" as const, label: "Wires", icon: Minus },
                        { key: "vias" as const, label: "Vias", icon: Circle },
                        { key: "pins" as const, label: "Pins", icon: Grid3X3 },
                        { key: "airwires" as const, label: "Ratsnest", icon: Zap },
                      ].map((obj) => {
                        const visible = visibility.objects[obj.key];
                        const Icon = obj.icon;
                        return (
                          <button
                            key={obj.key}
                            onClick={() => toggleObject(obj.key)}
                            className="w-full flex items-center justify-between px-2.5 py-2 rounded-md hover:bg-[var(--bg-app)] transition-colors"
                          >
                            <span className="flex items-center gap-2.5 text-[13px] text-[var(--text-primary)]">
                              <Icon className="w-4 h-4 text-[var(--text-secondary)]" />
                              {obj.label}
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
              </div>

              {/* Reset View */}
              <div className="p-4 border-t border-[var(--border-default)] shrink-0">
                <button
                  onClick={handleResetView}
                  className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-[var(--bg-app)] hover:bg-[#E9EBEE] border border-[var(--border-default)] rounded-lg text-[13px] font-medium text-[var(--text-primary)] transition-colors"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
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
