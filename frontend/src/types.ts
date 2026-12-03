export interface Point {
  x: number;
  y: number;
}

export interface BoardMetadata {
  id: string;
  filename: string;
  size_bytes: number;
  uploaded_at: number;
  layers: string[];
  dimensions: {
    width_mm: number;
    height_mm: number;
  };
  component_count: number;
  net_count: number;
}

export interface DRCViolation {
  id: string;
  severity: "ERROR" | "WARNING" | "INFO";
  error_type: string;
  description: string;
  location?: Point;
  net_id?: number;
  net_name?: string;
  items: string[];
}

export interface BoardAnalysis {
  board_id: string;
  analyzed_at: number;
  analysis: {
    dimensions: {
      min_x: number;
      min_y: number;
      max_x: number;
      max_y: number;
      width_mm: number;
      height_mm: number;
      area_mm2: number;
    };
    layers: {
      copper_layers: string[];
      copper_layer_count: number;
      total_layers: number;
    };
    components: {
      total_count: number;
      smd_count: number;
      tht_count: number;
      items: Array<{
        reference: string;
        value: string;
        library_id: string;
        layer: string;
        position: Point;
        rotation: number;
        pad_count: number;
        is_locked: boolean;
        is_smd: boolean;
      }>;
    };
    nets: {
      total_count: number;
      routable_net_count: number;
      total_connections_needed: number;
      ratsnest_length_mm: number;
      items: Array<{
        id: number;
        name: string;
        pin_count: number;
        routed_length_mm: number;
        ratsnest_length_mm: number;
        status: string;
      }>;
    };
    unconnected_connections: Array<{
      net_id: number;
      net_name: string;
      from: { ref: string; pad: string; x: number; y: number };
      to: { ref: string; pad: string; x: number; y: number };
      distance_mm: number;
    }>;
    existing_routing: {
      track_count: number;
      total_length_mm: number;
      via_count: number;
    };
  };
  placement: {
    hpwl_mm: number;
    component_overlaps: number;
    density_ratio: number;
    center_of_mass: Point;
  };
  drc_violations: DRCViolation[];
  drc_summary: {
    total: number;
    errors: number;
    warnings: number;
    unconnected: number;
    clearance: number;
    shorts: number;
  };
  design_rules?: {
    clearance_mm: number;
    trace_width_mm: number;
    via_dia_mm: number;
    via_drill_mm: number;
  };
}

export type SetupValueSource = "imported" | "default" | "user_override";

export interface BoardSetupConfig {
  board_id: string;
  version: number;
  updated_at: number;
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
  imported_defaults: Record<string, number | string>;
  sources: Record<string, SetupValueSource>;
  unsupported_constraints?: Array<{ field: string; reason: string }>;
}

export interface JobStatus {
  id: string;
  board_id: string;
  status: "QUEUED" | "ANALYZING" | "ROUTING" | "VALIDATING" | "COMPLETED" | "FAILED" | "CANCELLED";
  progress_percentage: number;
  phase: string;
  phase_message?: string;
  created_at: number;
  updated_at: number;
  logs: string[];
  metrics: {
    total_wire_length_mm?: number;
    via_count?: number;
    completion_percentage?: number;
    total_connections?: number;
    unconnected_count?: number;
    drc_violation_count?: number;
    execution_time_seconds?: number;
    engine?: string;
  };
  solution_id?: string;
  error_message?: string;
  result?: Record<string, any>;
}

export interface Solution {
  id: string;
  job_id: string;
  board_id: string;
  created_at: number;
  engine: string;
  metrics: {
    total_wire_length_mm: number;
    via_count: number;
    completion_percentage: number;
    total_connections: number;
    unconnected_count: number;
    drc_violation_count: number;
    execution_time_seconds: number;
  };
  improvements: {
    wire_length_delta_mm: number;
    unconnected_resolved: number;
    drc_delta: number;
  };
  filename: string;
  strategy_name?: string;
  strategy_description?: string;
  seed?: number;
  config_snapshot?: Record<string, any>;
  selection_reason?: string;
  is_safe?: boolean;
  safety_reasons?: string[];
  layer_transition_count?: number;
  is_winner?: boolean;
  recommendations?: string[];
  failed_attempts?: Array<{
    net_id: number;
    net_name: string;
    from_ref: string;
    from_pad: string;
    to_ref: string;
    to_pad: string;
    reason: string;
  }>;
  comparison?: any;
}

export interface AutoFixProposal {
  action_type: string;
  title: string;
  affected_count: number;
  measured_min_mm?: number;
  required_min_mm?: number;
  expected_effect: string;
  validation: string;
  locations?: Array<Record<string, any>>;
}

export interface PCBFixSuggestion {
  issue_id: string;
  rule_type: string;
  severity: "error" | "warning" | "info";
  category: "auto_fixable" | "manual_required";
  can_auto_fix: boolean;
  title: string;
  description: string;
  fix_strategy: string;
  manual_steps: string[];
  net_name?: string | null;
  component_ref?: string | null;
  x_mm: number;
  y_mm: number;
  source: string;
}

export interface BoardIssuesReport {
  board_id: string;
  solution_id?: string | null;
  summary: {
    total_issues: number;
    auto_fixable_count: number;
    manual_required_count: number;
    completion_percentage: number;
    unconnected_count: number;
    drc_violation_count: number;
    kicad_cli_available: boolean;
    kicad_cli_version?: string | null;
  };
  issues: PCBFixSuggestion[];
}

export interface GeometryData {
  boundary: {
    min_x: number;
    min_y: number;
    max_x: number;
    max_y: number;
    width: number;
    height: number;
    segments: any[];
  };
  layers: string[];
  footprints: Array<{
    ref: string;
    value: string;
    x: number;
    y: number;
    rotation: number;
    pads: Array<{
      id: string;
      x: number;
      y: number;
      width: number;
      height: number;
      shape: string;
      rotation?: number;
      type: string;
      net_id: number;
      net_name: string;
      layers: string[];
      custom_polygons?: Point[][];
    }>;
  }>;
  tracks: Array<{
    x1: number;
    y1: number;
    x2: number;
    y2: number;
    width: number;
    layer: string;
    net_id: number;
    net_name?: string;
    locked?: boolean;
  }>;
  vias: Array<{
    x: number;
    y: number;
    size: number;
    drill: number;
    layers: string[];
    net_id: number;
    net_name?: string;
    locked?: boolean;
  }>;
  ratsnest: Array<{
    net_id: number;
    net_name: string;
    from: { ref: string; pad: string; x: number; y: number };
    to: { ref: string; pad: string; x: number; y: number };
    distance_mm: number;
  }>;
  drc_violations: DRCViolation[];
  zones?: Array<{
    net_code: number;
    net_name: string;
    layers: string[];
    layer?: string;
    is_keepout?: boolean;
    is_filled?: boolean;
    outline?: Point[];
    filled_polygons?: Array<{
      layer: string;
      points: Point[];
      holes?: Point[][];
    }>;
    polygons?: Array<{
      layer: string;
      points: Array<[number, number]>;
      holes?: Array<Array<[number, number]>>;
    }>;
  }>;
  keepouts?: Array<{
    layers: string[];
    outline: Array<[number, number]>;
    keepout_rules?: Record<string, any>;
  }>;
  decoupling_pairs?: DecouplingPair[];
  differential_pairs?: Array<{
    name: string;
    pos_net: string;
    neg_net: string;
    pin_count?: number;
    source?: string;
  }>;
}

export interface DecouplingPair {
  cap_ref: string;
  cap_pad_id: string;
  cap_gnd_pad_id?: string;
  cap_pos: Point;
  ic_ref: string;
  ic_pad_id: string;
  ic_pos: Point;
  power_net: string;
  gnd_net?: string;
  net_id?: number | null;
  distance_mm?: number;
  source: "configured" | "inferred";
}

export interface SampleBoard {
  name: string;
  title: string;
  components: number;
  nets: number;
  width_mm: number;
  height_mm: number;
  description: string;
}

export interface AgentResponse {
  message: string;
  phase: string;
  tool_calls: Array<{
    tool_name: string;
    arguments: Record<string, any>;
    result: any;
  }>;
  recommended_action?: string;
  engine_mode: string;
}

export interface BoardVisibilityState {
  layers: Record<string, boolean>;
  objects: {
    planes: boolean;
    wires: boolean;
    vias: boolean;
    pins: boolean;
    outlines: boolean;
    titles: boolean;
    keepouts: boolean;
    wire_keepouts: boolean;
    via_keepouts: boolean;
    placement_keepouts: boolean;
    airwires: boolean;
    net_names?: boolean;
    pin_numbers?: boolean;
    protected_indicators?: boolean;
    silkscreen?: boolean;
    fabrication?: boolean;
    courtyard?: boolean;
  };
  guides: {
    clearance: boolean;
    decoupling: boolean;
    diff_pairs: boolean;
    ratlines: boolean;
    rulers: boolean;
    grid: boolean;
  };
  planes_opacity: number;
}

export type SelectedBoardObject =
  | {
      type: "track";
      index: number;
      layer: string;
      net_id: number;
      width: number;
      x1: number;
      y1: number;
      x2: number;
      y2: number;
    }
  | {
      type: "via";
      index: number;
      x: number;
      y: number;
      size: number;
      drill: number;
      layers: string[];
      net_id: number;
    }
  | {
      type: "pad";
      ref: string;
      padId: string;
      x: number;
      y: number;
      net_id: number;
      net_name: string;
      layers: string[];
      padType: string;
    };

export interface ConnectivityReport {
  board_id: string;
  solution_id?: string | null;
  total_nets: number;
  fully_connected_nets: number;
  incomplete_nets: number;
  total_pads: number;
  nets: Array<{
    net_id: number;
    net_name: string;
    pad_count: number;
    track_count: number;
    via_count: number;
    connected_components: number;
    is_complete: boolean;
  }>;
  missing_connection_candidates: Array<{
    net_id: number;
    net_name: string;
    from_ref: string;
    from_pad: string;
    to_ref: string;
    to_pad: string;
    from_pos: Point;
    to_pos: Point;
    distance_mm: number;
  }>;
  warnings: string[];
  unsupported_geometry: string[];
}

export interface EngineeringDocumentItem {
  doc_id: string;
  board_id: string;
  filename: string;
  doc_type: string;
  revision: string;
  size_bytes: number;
  page_count: number;
  ocr_needed_pages: number[];
}

export interface EngineeringRuleItem {
  rule_id: string;
  category: string;
  description: string;
  source_type: string;
  threshold?: number | null;
  unit?: string | null;
  source_document?: string | null;
  page_number?: number | null;
  supporting_evidence?: string | null;
  approval_status: "PROPOSED" | "APPROVED" | "REJECTED" | "MODIFIED";
  enforcement_status: "MANDATORY" | "ADVISORY";
}

export interface DeviceFindingItem {
  rule_id: string;
  level: number;
  severity: string;
  status: "PASS" | "FAIL" | "WARNING" | "NOT_EVALUATED" | "NOT_APPLICABLE";
  manufacturer: string;
  device_family: string;
  target: string;
  expected?: string | null;
  measured?: string | null;
  source_document?: string | null;
  message: string;
}
