from pathlib import Path

from backend.app.pcb.routing.models import RouteResult
from scripts import run_benchmarks


def test_benchmark_reports_electrical_and_physical_metric_schema(monkeypatch):
    board_path = Path(__file__).resolve().parents[2] / "data" / "samples" / "simple_routing_board.kicad_pcb"
    raw = board_path.read_text(encoding="utf-8")

    def fake_route(board, config, original_text=None):
        assert config.max_time_seconds == 20.0
        return RouteResult(
            routes_attempted=2,
            routes_succeeded=1,
            routes_failed=1,
            tracks_generated=0,
            vias_generated=0,
            nets_completed=0,
            nets_still_incomplete=1,
            connectivity_before={"total_nets": 1, "fully_connected_nets": 0, "incomplete_nets": 1},
            connectivity_after={"total_nets": 1, "fully_connected_nets": 0, "incomplete_nets": 1},
            duration_seconds=0.25,
            termination_reason="completed",
            output_kicad_pcb=raw,
        )

    monkeypatch.setattr(run_benchmarks, "route_board", fake_route)
    result = run_benchmarks.run_one("simple", board_path, "Quick", {}, run_independent_drc=False)

    assert result["fully_connected_nets_before"] == 0
    assert result["fully_connected_nets_after"] == 0
    assert result["electrical_net_completion_pct"] == 0.0
    assert result["routes_attempted"] == 2
    assert result["routes_failed"] == 1
    assert result["termination_reason"] == "completed"
    assert result["exported_geometry_valid"] is True
    assert "total_track_length_mm" in result
