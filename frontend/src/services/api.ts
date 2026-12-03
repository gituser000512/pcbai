/**
 * PCB AI API client — normalises all backend response shapes
 * to match the TypeScript interfaces defined in types.ts.
 *
 * Key normalisations applied here (backend → frontend):
 *   GET /api/pcb/samples  → {"samples":[...]}   becomes SampleBoard[]
 *   POST /api/pcb/{id}/route → {job_id,status,…} becomes {job: JobStatus}
 *   GET  /api/jobs/{id}   → {job_id,…}           becomes JobStatus (id field)
 *   GET  /api/pcb/{id}/solutions → {solutions:[…]} becomes Solution[]
 *   POST /api/assistant/chat   (not /api/agent/chat)
 *   GET  /api/pcb/{id}/geometry → pads[] used as footprints proxy
 */
import type {
  BoardMetadata,
  BoardAnalysis,
  JobStatus,
  Solution,
  GeometryData,
  SampleBoard,
  AgentResponse,
  ConnectivityReport,
  BoardSetupConfig,
} from "../types";

const API_BASE = "/api";

// ─── helpers ────────────────────────────────────────────────────────────────

function normJobStatus(raw: Record<string, any>): JobStatus {
  return {
    id: raw.id ?? raw.job_id ?? "",
    board_id: raw.board_id ?? "",
    status: raw.status ?? "QUEUED",
    progress_percentage: raw.progress ?? raw.progress_percentage ?? 0,
    phase: raw.phase ?? raw.status ?? "QUEUED",
    phase_message: raw.phase_message ?? "",
    created_at: raw.created_at ?? Date.now() / 1000,
    updated_at: raw.updated_at ?? Date.now() / 1000,
    logs: raw.logs ?? [],
    metrics: {
      total_wire_length_mm: raw.metrics?.total_wire_length_mm,
      via_count: raw.metrics?.via_count,
      completion_percentage: raw.metrics?.completion_percentage,
      total_connections: raw.metrics?.total_connections,
      unconnected_count: raw.metrics?.unconnected_count,
      drc_violation_count: raw.metrics?.drc_violation_count,
      execution_time_seconds: raw.metrics?.execution_time_seconds,
      engine: raw.metrics?.engine,
    },
    solution_id: raw.solution_id ?? undefined,
    error_message: raw.error_message ?? undefined,
    result: raw.result ?? undefined,
  };
}

function normSolution(raw: Record<string, any>): Solution {
  return {
    id: raw.id ?? raw.solution_id ?? "",
    job_id: raw.job_id ?? "",
    board_id: raw.board_id ?? "",
    created_at: raw.created_at ?? Date.now() / 1000,
    engine: raw.engine ?? "Python A*",
    metrics: {
      total_wire_length_mm: raw.metrics?.total_wire_length_mm ?? raw.total_track_length_mm ?? raw.wire_length_mm ?? 0,
      via_count: raw.metrics?.via_count ?? raw.via_count ?? 0,
      completion_percentage: raw.metrics?.completion_percentage ?? raw.completion_percentage ?? 0,
      total_connections: raw.metrics?.total_connections ?? 0,
      unconnected_count: raw.metrics?.unconnected_count ?? raw.unconnected_count ?? 0,
      drc_violation_count: raw.metrics?.drc_violation_count ?? raw.drc_violations ?? 0,
      execution_time_seconds: raw.metrics?.execution_time_seconds ?? raw.duration_seconds ?? 0,
    },
    improvements: {
      wire_length_delta_mm: raw.improvements?.wire_length_delta_mm ?? 0,
      unconnected_resolved: raw.improvements?.unconnected_resolved ?? 0,
      drc_delta: raw.improvements?.drc_delta ?? 0,
    },
    filename: raw.filename ?? raw.routed_pcb_path?.split(/[/\\]/).pop() ?? "routed.kicad_pcb",
    strategy_name: raw.strategy_name ?? undefined,
    strategy_description: raw.strategy_description ?? undefined,
    seed: raw.seed ?? undefined,
    config_snapshot: raw.config_snapshot ?? undefined,
    selection_reason: raw.selection_reason ?? undefined,
    is_safe: raw.is_safe ?? true,
    safety_reasons: raw.safety_reasons ?? [],
    layer_transition_count: raw.layer_transition_count ?? 0,
    is_winner: raw.is_winner ?? false,
    recommendations: raw.recommendations ?? raw.comparison?.recommendations ?? [],
    failed_attempts: raw.failed_attempts ?? [],
    comparison: raw.comparison ?? undefined,
  };
}

function normSampleBoard(raw: Record<string, any>): SampleBoard {
  return {
    name: raw.name ?? raw.filename ?? raw.sample_id ?? "",
    title: raw.title ?? raw.name ?? raw.filename ?? "",
    components: raw.components ?? raw.component_count ?? 0,
    nets: raw.nets ?? raw.net_count ?? 0,
    width_mm: raw.width_mm ?? raw.dimensions?.width_mm ?? 0,
    height_mm: raw.height_mm ?? raw.dimensions?.height_mm ?? 0,
    description: raw.description ?? "",
  };
}

function normBoardAnalysis(raw: Record<string, any>): BoardAnalysis {
  // The backend returns a flat structure; we map it to the nested TypeScript type.
  const dim = raw.dimensions ?? {};
  const analysis = raw.analysis ?? {};
  const aDim = analysis.dimensions ?? {};
  const aLayers = analysis.layers ?? {};
  const aComps = analysis.components ?? {};
  const aNets = analysis.nets ?? {};
  const aRouting = analysis.existing_routing ?? {};

  return {
    board_id: raw.board_id ?? "",
    analyzed_at: raw.analyzed_at ?? Date.now() / 1000,
    analysis: {
      dimensions: {
        min_x: dim.min_x ?? aDim.min_x ?? 0,
        min_y: dim.min_y ?? aDim.min_y ?? 0,
        max_x: dim.max_x ?? aDim.max_x ?? 0,
        max_y: dim.max_y ?? aDim.max_y ?? 0,
        width_mm: dim.width_mm ?? aDim.width_mm ?? 0,
        height_mm: dim.height_mm ?? aDim.height_mm ?? 0,
        area_mm2: (dim.width_mm ?? 0) * (dim.height_mm ?? 0),
      },
      layers: {
        copper_layers: raw.copper_layers ?? aLayers.copper_layers ?? [],
        copper_layer_count: (raw.copper_layers ?? aLayers.copper_layers ?? []).length,
        total_layers: (raw.copper_layers ?? aLayers.copper_layers ?? []).length,
      },
      components: {
        total_count: raw.component_count ?? aComps.total_count ?? 0,
        smd_count: aComps.smd_count ?? 0,
        tht_count: aComps.tht_count ?? 0,
        items: aComps.items ?? [],
      },
      nets: {
        total_count: raw.net_count ?? aNets.total_count ?? 0,
        routable_net_count: raw.net_count ?? aNets.routable_net_count ?? 0,
        total_connections_needed: raw.unconnected_count ?? aNets.total_connections_needed ?? 0,
        ratsnest_length_mm: aNets.ratsnest_length_mm ?? 0,
        items: aNets.items ?? [],
      },
      unconnected_connections: raw.unrouted_airwires ?? analysis.unconnected_connections ?? [],
      existing_routing: {
        track_count: raw.track_count ?? aRouting.track_count ?? 0,
        total_length_mm: raw.total_track_length_mm ?? aRouting.total_length_mm ?? 0,
        via_count: raw.via_count ?? aRouting.via_count ?? 0,
      },
    },
    placement: raw.placement ?? { hpwl_mm: 0, component_overlaps: 0, density_ratio: 0, center_of_mass: { x: 0, y: 0 } },
    drc_violations: raw.drc_violations ?? [],
    drc_summary: raw.drc_summary ?? {
      total: raw.drc_violations?.length ?? 0,
      errors: 0,
      warnings: 0,
      unconnected: raw.unconnected_count ?? 0,
      clearance: 0,
      shorts: 0,
    },
    design_rules: raw.design_rules ?? undefined,
  };
}

function normGeometry(raw: Record<string, any>): GeometryData {
  // Backend returns: boundary, layers, pads, tracks, vias, airwires
  const rawBoundary = raw.boundary ?? {};
  return {
    boundary: {
      min_x: rawBoundary.min_x ?? 0,
      min_y: rawBoundary.min_y ?? 0,
      max_x: rawBoundary.max_x ?? 0,
      max_y: rawBoundary.max_y ?? 0,
      width: rawBoundary.width_mm ?? rawBoundary.width ?? 0,
      height: rawBoundary.height_mm ?? rawBoundary.height ?? 0,
      segments: rawBoundary.shapes ?? rawBoundary.segments ?? [],
    },
    layers: raw.layers ?? [],
    zones: raw.zones ?? [],
    footprints: Array.isArray(raw.footprints) && raw.footprints.length > 0
      ? raw.footprints.map((fp: Record<string, any>) => ({
          ref: fp.ref ?? "",
          value: fp.value ?? "",
          layer: fp.layer ?? "F.Cu",
          x: fp.x ?? 0,
          y: fp.y ?? 0,
          rotation: fp.rotation ?? 0,
          graphics: fp.graphics ?? [],
          pads: (fp.pads ?? []).map((p: Record<string, any>) => ({
            id: p.id ?? p.pin ?? "",
            x: p.x ?? 0,
            y: p.y ?? 0,
            width: p.width ?? 1,
            height: p.height ?? 1,
            shape: p.shape ?? "rect",
            type: p.type ?? (p.drill != null && p.drill > 0 ? "thru_hole" : "smd"),
            rotation: p.rotation ?? 0,
            net_id: p.net_id ?? p.net_code ?? 0,
            net_name: p.net_name ?? "",
            layers: p.layers ?? [],
          })),
        }))
      : (() => {
          const byRef = new Map<string, any>();
          for (const p of raw.pads ?? []) {
            const ref = p.ref ?? "";
            if (!byRef.has(ref)) {
              byRef.set(ref, { ref, value: "", x: p.x ?? 0, y: p.y ?? 0, rotation: 0, graphics: [], pads: [] });
            }
            byRef.get(ref).pads.push({
              id: p.pin ?? p.id ?? "",
              x: p.x ?? 0,
              y: p.y ?? 0,
              width: p.width ?? 1,
              height: p.height ?? 1,
              shape: p.shape ?? "rect",
              type: p.drill != null && p.drill > 0 ? "thru_hole" : "smd",
              rotation: p.rotation ?? 0,
              net_id: p.net_code ?? 0,
              net_name: p.net_name ?? "",
              layers: p.layers ?? [],
            });
          }
          return Array.from(byRef.values());
        })(),
    tracks: (raw.tracks ?? []).map((t: Record<string, any>) => ({
      x1: t.x1 ?? 0, y1: t.y1 ?? 0,
      x2: t.x2 ?? 0, y2: t.y2 ?? 0,
      width: t.width ?? 0.25,
      layer: t.layer ?? "F.Cu",
      net_id: t.net_code ?? t.net_id ?? 0,
      net_name: t.net_name ?? "",
      locked: Boolean(t.locked),
    })),
    vias: (raw.vias ?? []).map((v: Record<string, any>) => ({
      x: v.x ?? 0, y: v.y ?? 0,
      size: v.size ?? 0.8,
      drill: v.drill ?? 0.4,
      layers: v.layers ?? [],
      net_id: v.net_code ?? v.net_id ?? 0,
      net_name: v.net_name ?? "",
      locked: Boolean(v.locked),
    })),
    ratsnest: (raw.airwires ?? []).map((a: Record<string, any>) => ({
      net_id: a.net_code ?? a.net_id ?? 0,
      net_name: a.net_name ?? "",
      from: { ref: a.from_ref ?? "", pad: a.from_pad ?? "", x: a.from_x ?? 0, y: a.from_y ?? 0 },
      to: { ref: a.to_ref ?? "", pad: a.to_pad ?? "", x: a.to_x ?? 0, y: a.to_y ?? 0 },
      distance_mm: a.distance_mm ?? 0,
    })),
    drc_violations: raw.drc_violations ?? [],
    keepouts: raw.keepouts ?? [],
    decoupling_pairs: Array.isArray(raw.decoupling_pairs) ? raw.decoupling_pairs : [],
    differential_pairs: Array.isArray(raw.differential_pairs) ? raw.differential_pairs : [],
  };
}

// ─── public API functions ────────────────────────────────────────────────────

export async function fetchBoards(): Promise<BoardMetadata[]> {
  const res = await fetch(`${API_BASE}/pcb`);
  if (!res.ok) throw new Error("Failed to fetch boards");
  const data = await res.json();
  if (!data) return [];
  // Returns a list of board metadata dicts
  return (Array.isArray(data) ? data : data.boards ?? []).map((b: Record<string, any>) => ({
    id: b.id ?? b.board_id ?? "",
    filename: b.filename ?? "",
    size_bytes: b.size_bytes ?? 0,
    uploaded_at: b.uploaded_at ?? b.created_at ?? 0,
    layers: b.layers ?? [],
    dimensions: b.dimensions ?? {
      width_mm: b.boundary?.width_mm ?? b.width_mm ?? 0,
      height_mm: b.boundary?.height_mm ?? b.height_mm ?? 0,
    },
    component_count: b.component_count ?? 0,
    net_count: b.net_count ?? 0,
  }));
}

export async function uploadBoard(file: File): Promise<{ status: string; board: BoardMetadata }> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${API_BASE}/pcb/upload`, { method: "POST", body: formData });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Upload failed" }));
    throw new Error(err.detail || "Upload failed");
  }
  const data = await res.json();
  // Both old-style (board_id) and new-style (board.id) handled
  const boardRaw = data.board ?? data;
  const dims = boardRaw.dimensions ?? data.dimensions ?? { width_mm: 0, height_mm: 0 };
  return {
    status: data.status ?? "success",
    board: {
      id: boardRaw.id ?? boardRaw.board_id ?? "",
      filename: boardRaw.filename ?? file.name,
      size_bytes: boardRaw.size_bytes ?? file.size ?? 0,
      uploaded_at: boardRaw.uploaded_at ?? boardRaw.created_at ?? Date.now() / 1000,
      layers: boardRaw.layers ?? data.layers ?? [],
      dimensions: dims,
      component_count: boardRaw.component_count ?? data.component_count ?? 0,
      net_count: boardRaw.net_count ?? data.net_count ?? 0,
    },
  };
}

export async function fetchSamples(): Promise<SampleBoard[]> {
  const res = await fetch(`${API_BASE}/pcb/samples`);
  if (!res.ok) throw new Error("Failed to fetch samples");
  const data = await res.json();
  // Backend may return {"samples":[...]} or [...] directly
  const items: Record<string, any>[] = Array.isArray(data) ? data : (data.samples ?? []);
  return items.map(normSampleBoard);
}

export async function loadSample(sampleName: string): Promise<{ status: string; board: BoardMetadata }> {
  const res = await fetch(`${API_BASE}/pcb/samples/${sampleName}/load`, { method: "POST" });
  if (!res.ok) throw new Error("Failed to load sample board");
  const data = await res.json();
  const boardRaw = data.board ?? data;
  return {
    status: data.status ?? "success",
    board: {
      id: boardRaw.id ?? boardRaw.board_id ?? "",
      filename: boardRaw.filename ?? sampleName,
      size_bytes: boardRaw.size_bytes ?? 0,
      uploaded_at: boardRaw.uploaded_at ?? Date.now() / 1000,
      layers: boardRaw.layers ?? [],
      dimensions: boardRaw.dimensions ?? {
        width_mm: boardRaw.boundary?.width_mm ?? boardRaw.width_mm ?? 0,
        height_mm: boardRaw.boundary?.height_mm ?? boardRaw.height_mm ?? 0,
      },
      component_count: boardRaw.component_count ?? 0,
      net_count: boardRaw.net_count ?? 0,
    },
  };
}

export async function analyzeBoard(boardId: string): Promise<BoardAnalysis> {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/analyze`, { method: "POST" });
  if (!res.ok) throw new Error("Failed to analyze board");
  return normBoardAnalysis(await res.json());
}

export async function uploadProject(params: {
  pcbFile: File;
  proFile?: File | null;
  schFile?: File | null;
  druFile?: File | null;
  boardName?: string;
  mode?: "quick" | "project";
}) {
  const fd = new FormData();
  fd.append("pcb_file", params.pcbFile);
  if (params.proFile) fd.append("pro_file", params.proFile);
  if (params.schFile) fd.append("sch_file", params.schFile);
  if (params.druFile) fd.append("dru_file", params.druFile);
  fd.append("board_name", params.boardName ?? "");
  fd.append("mode", params.mode ?? "project");
  const res = await fetch(`${API_BASE}/pcb/upload-project`, { method: "POST", body: fd });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Project upload failed");
  }
  return res.json();
}

export async function routeBoard(
  boardId: string,
  params?: { strategy?: string; max_passes?: number; threads?: number; multi_seed?: boolean; async_mode?: boolean }
): Promise<{
  status: string;
  safety_status?: string;
  no_safe_revision_reason?: string | null;
  job: JobStatus;
  message?: string;
  revisions?: any[];
  winner_strategy?: string;
}> {
  const strategy = params?.strategy ?? "multi_seed";
  const isMultiSeed =
    params?.multi_seed ??
    ["multi_seed", "optimal", "deeppcb", "tournament", "default"].includes(strategy.toLowerCase());
  const res = await fetch(`${API_BASE}/pcb/${boardId}/route`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      strategy: isMultiSeed ? "multi_seed" : strategy,
      multi_seed: isMultiSeed,
      max_passes: params?.max_passes ?? 20,
      threads: params?.threads ?? 1,
      async_mode: params?.async_mode ?? false,
    }),
  });
  if (!res.ok) throw new Error("Failed to start routing");
  const data = await res.json();
  // Backend returns {job_id, board_id, status, progress, message} — no "job" wrapper
  const jobRaw = data.job ?? data;
  return {
    status: data.status ?? "QUEUED",
    safety_status: data.safety_status,
    no_safe_revision_reason: data.no_safe_revision_reason,
    job: normJobStatus(jobRaw),
    message: data.message,
    revisions: data.revisions ?? [],
    winner_strategy: data.winner_strategy,
  };
}

export function subscribeJobProgress(
  jobId: string,
  handlers: {
    onProgress: (job: JobStatus) => void;
    onComplete: (job: JobStatus, result?: Record<string, any>) => void;
    onError: (errMsg: string) => void;
  }
): () => void {
  let closed = false;
  let fallbackTimer: ReturnType<typeof setInterval> | null = null;
  const es = new EventSource(`${API_BASE}/jobs/${encodeURIComponent(jobId)}/stream`);

  const cleanup = () => {
    closed = true;
    es.close();
    if (fallbackTimer) {
      clearInterval(fallbackTimer);
      fallbackTimer = null;
    }
  };

  const handlePayload = (raw: Record<string, any>) => {
    if (closed) return;
    const job = normJobStatus(raw);
    const terminal = job.status === "COMPLETED" || job.status === "FAILED" || job.status === "CANCELLED";
    if (terminal) {
      cleanup();
      handlers.onComplete(job, raw.result);
    } else {
      handlers.onProgress(job);
    }
  };

  es.onmessage = (evt) => {
    try {
      const parsed = JSON.parse(evt.data);
      handlePayload(parsed);
    } catch {
      // Ignore malformed heartbeat frame
    }
  };

  es.onerror = () => {
    if (closed) return;
    es.close();
    // Fallback to fast polling if SSE connection drops transiently
    if (!fallbackTimer) {
      fallbackTimer = setInterval(async () => {
        if (closed) return;
        try {
          const j = await fetchJob(jobId);
          const terminal = j.status === "COMPLETED" || j.status === "FAILED" || j.status === "CANCELLED";
          if (terminal) {
            cleanup();
            handlers.onComplete(j, j.result);
          } else {
            handlers.onProgress(j);
          }
        } catch (err: any) {
          cleanup();
          handlers.onError(err?.message || "Lost connection to routing job");
        }
      }, 300);
    }
  };

  return cleanup;
}

export async function previewBoardAutoFix(
  boardId: string,
  solutionId?: string
): Promise<{
  status: string;
  proposed_modifications: import("../types").AutoFixProposal[];
  before_metrics: Record<string, any>;
}> {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/autofix/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ solution_id: solutionId || null, preview: true }),
  });
  if (!res.ok) throw new Error("Failed to preview auto-fix");
  return res.json();
}

export async function fetchBoardIssues(
  boardId: string,
  solutionId?: string
): Promise<import("../types").BoardIssuesReport> {
  const url = solutionId
    ? `${API_BASE}/pcb/${boardId}/issues?solution_id=${encodeURIComponent(solutionId)}`
    : `${API_BASE}/pcb/${boardId}/issues`;
  const res = await fetch(url);
  if (!res.ok) throw new Error("Failed to fetch board issues");
  return res.json();
}

export async function applyBoardAutoFix(
  boardId: string,
  solutionId?: string
): Promise<{
  status: string;
  board_id: string;
  solution_id: string;
  download_url: string;
  fixed: boolean;
  actions_taken: string[];
  before_metrics: Record<string, any>;
  after_metrics: Record<string, any>;
  remaining_issues: import("../types").PCBFixSuggestion[];
  winner_strategy: string;
  failed_attempts?: any[];
}> {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/autofix`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ solution_id: solutionId || null, approved: true }),
  });
  if (!res.ok) throw new Error("Failed to apply auto-fix");
  return res.json();
}

export async function fetchJob(jobId: string): Promise<JobStatus> {
  const res = await fetch(`${API_BASE}/jobs/${jobId}`);
  if (!res.ok) throw new Error("Failed to fetch job status");
  return normJobStatus(await res.json());
}

export async function fetchJobLogs(jobId: string): Promise<{ job_id: string; logs: string[] }> {
  const res = await fetch(`${API_BASE}/jobs/${jobId}/logs`);
  if (!res.ok) throw new Error("Failed to fetch job logs");
  const data = await res.json();
  return { job_id: jobId, logs: data.logs ?? data.entries ?? [] };
}

export async function fetchSolutions(boardId: string): Promise<Solution[]> {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/solutions`);
  if (!res.ok) throw new Error("Failed to fetch solutions");
  const data = await res.json();
  // Backend returns {"board_id":…, "solutions":[…]} or a list directly
  const items: Record<string, any>[] = Array.isArray(data) ? data : (data.solutions ?? []);
  return items.map(normSolution);
}

export async function fetchBoardGeometry(boardId: string, solutionId?: string): Promise<GeometryData> {
  const url = solutionId
    ? `${API_BASE}/pcb/${boardId}/geometry?solution_id=${solutionId}`
    : `${API_BASE}/pcb/${boardId}/geometry`;
  const res = await fetch(url);
  if (!res.ok) throw new Error("Failed to fetch board geometry");
  return normGeometry(await res.json());
}

export async function sendAgentMessage(
  boardId: string | null,
  message: string,
  options?: {
    conversation_id?: string;
    solution_id?: string;
    approve_action_id?: string;
    reject_action_id?: string;
  }
): Promise<AgentResponse & { conversation_id?: string; solution_id?: string; status?: string; pending_approval?: { action_id: string; tool_name: string; arguments: Record<string, unknown> } | null }> {
  // Backend agent route is /api/assistant/chat (not /api/agent/chat)
  const res = await fetch(`${API_BASE}/assistant/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      board_id: boardId || null,
      message,
      ...(options || {}),
    }),
  });
  if (!res.ok) throw new Error("Failed to communicate with NEXUS");
  const data = await res.json();
  return {
    message: data.content ?? data.reply ?? data.message ?? data.response ?? "",
    phase: data.phase ?? (data.status === "approval_required" ? "APPROVAL" : "ANALYZE"),
    tool_calls: data.tool_call
      ? [{ tool_name: data.tool_call.name, arguments: {}, result: data.tool_call.result }]
      : (data.tool_calls ?? data.tool_results ?? []),
    recommended_action: data.recommended_action,
    engine_mode:
      data.actual_capability || data.provider === "deterministic" || Boolean(data.provider)
        ? "deterministic"
        : "fallback",
    conversation_id: data.conversation_id,
    solution_id: data.solution_id,
    status: data.status,
    pending_approval: data.pending_approval ?? null,
  };
}

export function getDownloadSolutionUrl(solutionId: string): string {
  return `${API_BASE}/solutions/${solutionId}/download`;
}

export function getDownloadProjectZipUrl(solutionId: string, boardId?: string): string {
  const qs = boardId ? `?board_id=${encodeURIComponent(boardId)}` : "";
  return `${API_BASE}/solutions/${solutionId}/download-project${qs}`;
}

export async function fetchBoardConnectivity(
  boardId: string,
  solutionId?: string
): Promise<ConnectivityReport> {
  const url = solutionId
    ? `${API_BASE}/pcb/${boardId}/connectivity?solution_id=${encodeURIComponent(solutionId)}`
    : `${API_BASE}/pcb/${boardId}/connectivity`;
  const res = await fetch(url);
  if (!res.ok) throw new Error("Failed to fetch board connectivity");
  return res.json();
}

export async function fetchBoardSetup(boardId: string): Promise<BoardSetupConfig> {
  const res = await fetch(`${API_BASE}/pcb/${encodeURIComponent(boardId)}/setup`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Failed to load board setup");
  }
  return res.json();
}

export async function updateBoardSetup(
  boardId: string,
  payload: {
    expected_version?: number;
    track_width_mm: number;
    clearance_mm: number;
    via_diameter_mm: number;
    via_drill_mm: number;
    edge_clearance_mm: number;
    routing_strategy: string;
    max_passes: number;
    threads: number;
    allowed_layers?: string[];
    net_classes?: Record<string, any>;
    net_assignments?: Record<string, string>;
    net_types?: Record<string, string>;
    reference_planes?: Array<Record<string, any>>;
  }
): Promise<BoardSetupConfig> {
  const res = await fetch(`${API_BASE}/pcb/${encodeURIComponent(boardId)}/setup`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const detail = Array.isArray(err.detail)
      ? err.detail.map((d: any) => d.msg || String(d)).join("; ")
      : err.detail;
    throw new Error(detail || "Failed to save board setup");
  }
  return res.json();
}

export async function resetBoardSetup(boardId: string): Promise<BoardSetupConfig> {
  const res = await fetch(`${API_BASE}/pcb/${encodeURIComponent(boardId)}/setup/reset`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Failed to reset board setup");
  }
  return res.json();
}

export async function cancelJob(jobId: string): Promise<{ status: string }> {
  const res = await fetch(`${API_BASE}/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Failed to cancel job");
  }
  return res.json();
}

export async function uploadDocument(boardId: string, file: File) {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${API_BASE}/pcb/${boardId}/documents`, { method: "POST", body: formData });
  if (!res.ok) throw new Error("Failed to upload document");
  return res.json();
}

export async function fetchDocuments(boardId: string) {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/documents`);
  if (!res.ok) throw new Error("Failed to fetch documents");
  return res.json();
}

export async function fetchUPEM(boardId: string) {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/upem`);
  if (!res.ok) throw new Error("Failed to fetch UPEM");
  return res.json();
}

export async function fetchRules(boardId: string) {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/rules`);
  if (!res.ok) throw new Error("Failed to fetch rules");
  return res.json();
}

export async function approveRule(boardId: string, ruleId: string, mandatory = true) {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/rules/${ruleId}/approve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mandatory }),
  });
  if (!res.ok) throw new Error("Failed to approve rule");
  return res.json();
}

export async function rejectRule(boardId: string, ruleId: string) {
  const res = await fetch(`${API_BASE}/pcb/${boardId}/rules/${ruleId}/reject`, {
    method: "POST",
  });
  if (!res.ok) throw new Error("Failed to reject rule");
  return res.json();
}

export async function deleteBoard(boardId: string): Promise<{ status: string; board_id: string }> {
  const res = await fetch(`${API_BASE}/pcb/${encodeURIComponent(boardId)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to delete project" }));
    throw new Error(err.detail || "Failed to delete project");
  }
  return res.json();
}
