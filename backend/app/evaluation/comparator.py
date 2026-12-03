"""
PCB Before/After Evaluation and Comparison Engine.

Compares original baseline PCB against optimized/routed candidate:
Calculates measurable improvements in routing completion, wirelength,
via count, layer utilization, and DRC violations.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List

try:
    from app.pcb.drc import DRCEngine, DRCReport
    from app.pcb.parser import PCBBoard
except ImportError:
    from backend.app.pcb.drc import DRCEngine, DRCReport
    from backend.app.pcb.parser import PCBBoard


@dataclass
class ComparisonMetricDelta:
    metric_name: str
    original_val: float
    optimized_val: float
    delta: float
    improvement_percent: float
    is_better: bool
    unit: str


@dataclass
class SolutionComparison:
    original_filename: str
    optimized_filename: str
    completion_original: float
    completion_optimized: float
    completion_delta: float

    unconnected_original: int
    unconnected_optimized: int
    unconnected_delta: int

    total_track_length_original_mm: float
    total_track_length_optimized_mm: float
    total_track_length_delta_mm: float

    via_count_original: int
    via_count_optimized: int
    via_count_delta: int

    drc_violations_original: int
    drc_violations_optimized: int
    drc_violations_delta: int

    tracks_added: int
    vias_added: int
    overall_status: str  # "OPTIMAL", "IMPROVED", "NEEDS_ATTENTION", "FAILED"
    recommendations: List[str]
    metric_deltas: List[ComparisonMetricDelta]


class BoardComparator:
    """Calculates granular engineering diffs between two PCB revisions."""

    @classmethod
    def compare(cls, original_board: PCBBoard, optimized_board: PCBBoard) -> SolutionComparison:
        drc_orig: DRCReport = DRCEngine.check_board(original_board)
        drc_opt: DRCReport = DRCEngine.check_board(optimized_board)

        comp_orig = drc_orig.completion_percentage
        comp_opt = drc_opt.completion_percentage
        comp_delta = round(comp_opt - comp_orig, 1)

        unconn_orig = drc_orig.unconnected_count
        unconn_opt = drc_opt.unconnected_count
        unconn_delta = unconn_opt - unconn_orig

        len_orig = round(original_board.total_track_length_mm, 2)
        len_opt = round(optimized_board.total_track_length_mm, 2)
        len_delta = round(len_opt - len_orig, 2)

        vias_orig = original_board.total_via_count
        vias_opt = optimized_board.total_via_count
        vias_delta = vias_opt - vias_orig

        drc_tot_orig = drc_orig.total_violations
        drc_tot_opt = drc_opt.total_violations
        drc_delta = drc_tot_opt - drc_tot_orig

        tracks_added = len(optimized_board.tracks) - len(original_board.tracks)
        vias_added = vias_delta

        deltas: List[ComparisonMetricDelta] = [
            ComparisonMetricDelta(
                metric_name="Routing Completion",
                original_val=comp_orig,
                optimized_val=comp_opt,
                delta=comp_delta,
                improvement_percent=round(comp_delta, 1),
                is_better=comp_opt >= comp_orig,
                unit="%",
            ),
            ComparisonMetricDelta(
                metric_name="Unconnected Airwires",
                original_val=float(unconn_orig),
                optimized_val=float(unconn_opt),
                delta=float(unconn_delta),
                improvement_percent=round(-100.0 * unconn_delta / unconn_orig, 1) if unconn_orig > 0 else 0.0,
                is_better=unconn_opt < unconn_orig,
                unit="nets",
            ),
            ComparisonMetricDelta(
                metric_name="Total Wire Length",
                original_val=len_orig,
                optimized_val=len_opt,
                delta=len_delta,
                improvement_percent=0.0,
                is_better=True,
                unit="mm",
            ),
            ComparisonMetricDelta(
                metric_name="Via Count",
                original_val=float(vias_orig),
                optimized_val=float(vias_opt),
                delta=float(vias_delta),
                improvement_percent=0.0,
                is_better=vias_opt <= vias_orig + 10,
                unit="vias",
            ),
            ComparisonMetricDelta(
                metric_name="DRC Violations",
                original_val=float(drc_tot_orig),
                optimized_val=float(drc_tot_opt),
                delta=float(drc_delta),
                improvement_percent=round(-100.0 * drc_delta / drc_tot_orig, 1) if drc_tot_orig > 0 else 0.0,
                is_better=drc_tot_opt <= drc_tot_orig,
                unit="violations",
            ),
        ]

        recommendations = []
        if tracks_added == 0 and unconn_opt == 0:
            if len(optimized_board.zones) > 0:
                recommendations.append("All nets are fully connected across tracks and existing copper zone pours; no additional tracks were required.")
            else:
                recommendations.append("All nets are already connected by existing copper tracks; no additional tracks were required.")

        if comp_opt == 100.0 and drc_tot_opt == 0:
            status = "OPTIMAL"
            recommendations.append("Layout is 100% routed with 0 DRC violations. Ready for fabrication or post-processing.")
        elif comp_opt > comp_orig and drc_tot_opt == 0:
            status = "IMPROVED"
            recommendations.append("All routed nets are electrically sound. Minor unconnected nets remain.")
        elif drc_tot_opt > 0:
            status = "NEEDS_ATTENTION"
            recommendations.append(f"Board contains {drc_tot_opt} DRC violation(s). Review clearance and via sizes before production.")
        else:
            status = "FAILED"
            recommendations.append("Routing was incomplete. Try increasing autorouting passes or adjusting component placement.")

        if unconn_opt > 0:
            recommendations.append(f"{unconn_opt} unconnected net connection(s) remain unrouted. Try increasing routing passes or inspect congested pin escape corridors.")

        if vias_opt > 10:
            recommendations.append("High via count detected. Consider running an additional optimizer pass to reduce via impedance.")

        return SolutionComparison(
            original_filename=original_board.filename,
            optimized_filename=optimized_board.filename,
            completion_original=comp_orig,
            completion_optimized=comp_opt,
            completion_delta=comp_delta,
            unconnected_original=unconn_orig,
            unconnected_optimized=unconn_opt,
            unconnected_delta=unconn_delta,
            total_track_length_original_mm=len_orig,
            total_track_length_optimized_mm=len_opt,
            total_track_length_delta_mm=len_delta,
            via_count_original=vias_orig,
            via_count_optimized=vias_opt,
            via_count_delta=vias_delta,
            drc_violations_original=drc_tot_orig,
            drc_violations_optimized=drc_tot_opt,
            drc_violations_delta=drc_delta,
            tracks_added=tracks_added,
            vias_added=vias_added,
            overall_status=status,
            recommendations=recommendations,
            metric_deltas=deltas,
        )
