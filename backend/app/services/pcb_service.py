"""
PCB Business Logic and Orchestration Service.
Handles board storage, analysis caching, routing worker execution, solutions, and 2D geometry export.
"""
from __future__ import annotations
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

try:
    from app.pcb.parser import KiCadPCB
except ImportError:
    from backend.app.pcb.parser import KiCadPCB
try:
    from app.pcb.writer import write_kicad_pcb_with_routes
except ImportError:
    from backend.app.pcb.writer import write_kicad_pcb_with_routes
try:
    from app.analysis.board_analyzer import analyze_board
    from app.placement.placement_analyzer import analyze_placement
    from app.evaluation.drc_engine import run_design_rule_check
    from app.jobs.job_manager import job_manager
except ImportError:
    from backend.app.analysis.board_analyzer import analyze_board
    from backend.app.placement.placement_analyzer import analyze_placement
    from backend.app.evaluation.drc_engine import run_design_rule_check
    from backend.app.jobs.job_manager import job_manager


class PCBService:
    def __init__(self, data_root: str = "data"):
        self.data_root = Path(data_root)
        self.uploads_dir = self.data_root / "uploads"
        self.samples_dir = self.data_root / "samples"
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.samples_dir.mkdir(parents=True, exist_ok=True)

    def register_uploaded_board(self, original_filename: str, file_bytes: bytes) -> Dict[str, Any]:
        """Save an uploaded .kicad_pcb file and return board metadata."""
        board_id = f"pcb_{uuid.uuid4().hex[:8]}"
        board_folder = self.uploads_dir / board_id
        board_folder.mkdir(parents=True, exist_ok=True)

        original_path = board_folder / "original.kicad_pcb"
        with open(original_path, "wb") as f:
            f.write(file_bytes)

        # Parse board to extract initial metadata
        board = KiCadPCB.load(str(original_path))
        meta = {
            "id": board_id,
            "filename": original_filename,
            "size_bytes": len(file_bytes),
            "uploaded_at": time.time(),
            "layers": board.copper_layers,
            "dimensions": {
                "width_mm": board.outline.width,
                "height_mm": board.outline.height
            },
            "component_count": len(board.footprints),
            "net_count": len(board.nets)
        }

        meta_path = board_folder / "metadata.json"
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)

        return meta

    def list_boards(self) -> List[Dict[str, Any]]:
        """List all boards in uploads directory."""
        boards = []
        if not self.uploads_dir.exists():
            return boards

        for folder in self.uploads_dir.iterdir():
            if folder.is_dir():
                meta_file = folder / "metadata.json"
                if meta_file.exists():
                    try:
                        with open(meta_file, "r", encoding="utf-8") as f:
                            boards.append(json.load(f))
                    except Exception:
                        pass
        return sorted(boards, key=lambda b: b.get("uploaded_at", 0), reverse=True)

    def get_board_metadata(self, board_id: str) -> Optional[Dict[str, Any]]:
        meta_file = self.uploads_dir / board_id / "metadata.json"
        if not meta_file.exists():
            return None
        with open(meta_file, "r", encoding="utf-8") as f:
            return json.load(f)

    def get_board_path(self, board_id: str, filename: str = "original.kicad_pcb") -> Optional[Path]:
        path = self.uploads_dir / board_id / filename
        return path if path.exists() else None

    def analyze_board(self, board_id: str) -> Dict[str, Any]:
        """Perform analysis and DRC on the board, saving results."""
        board_folder = self.uploads_dir / board_id
        orig_file = board_folder / "original.kicad_pcb"
        if not orig_file.exists():
            raise FileNotFoundError(f"Board {board_id} not found.")

        board = KiCadPCB.load(str(orig_file))
        analysis = analyze_board(board)
        placement = analyze_placement(board)
        drc_violations = run_design_rule_check(board)

        result = {
            "board_id": board_id,
            "analyzed_at": time.time(),
            "analysis": analysis,
            "placement": placement,
            "drc_violations": [v.model_dump() for v in drc_violations],
            "drc_summary": {
                "total": len(drc_violations),
                "errors": len([v for v in drc_violations if v.severity == "ERROR"]),
                "warnings": len([v for v in drc_violations if v.severity == "WARNING"]),
                "unconnected": len([v for v in drc_violations if v.error_type == "unconnected"]),
                "clearance": len([v for v in drc_violations if v.error_type == "clearance"]),
                "shorts": len([v for v in drc_violations if v.error_type == "short"])
            }
        }

        # Cache analysis JSON
        with open(board_folder / "analysis.json", "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)

        return result

    def get_board_analysis(self, board_id: str) -> Dict[str, Any]:
        analysis_file = self.uploads_dir / board_id / "analysis.json"
        if analysis_file.exists():
            with open(analysis_file, "r", encoding="utf-8") as f:
                return json.load(f)
        return self.analyze_board(board_id)

    def start_routing_job(self, board_id: str, strategy: str = "default") -> Dict[str, Any]:
        """Start asynchronous routing job."""
        job = job_manager.create_job(board_id)

        # Launch background thread
        thread = threading.Thread(
            target=self._run_routing_worker,
            args=(job.id, board_id, strategy),
            daemon=True
        )
        thread.start()

        return job.model_dump()

    def _run_routing_worker(self, job_id: str, board_id: str, strategy: str):
        """Asynchronous worker executing: ANALYZING -> ROUTING -> VALIDATING -> COMPLETED."""
        board_folder = self.uploads_dir / board_id
        orig_file = board_folder / "original.kicad_pcb"

        try:
            # 1. ANALYZING Phase
            job_manager.update_job(
                job_id,
                status="ANALYZING",
                progress=15,
                phase="Analyzing board geometry and net constraints",
                log_message=f"Loading board {board_id}..."
            )
            time.sleep(0.3)
            board = KiCadPCB.load(str(orig_file))
            initial_analysis = analyze_board(board)
            initial_drc = run_design_rule_check(board)

            job_manager.update_job(
                job_id,
                log_message=f"Board dimensions: {board.outline.width}x{board.outline.height} mm, {len(board.footprints)} components, {len(board.nets)} nets."
            )
            job_manager.update_job(
                job_id,
                log_message=f"Initial DRC: {len(initial_drc)} violations ({len([v for v in initial_drc if v.error_type == 'unconnected'])} unconnected)."
            )

            # 2. ROUTING Phase
            job_manager.update_job(
                job_id,
                status="ROUTING",
                progress=40,
                phase="Executing multi-layer A* maze routing",
                log_message="Initializing router grid and net priority queue..."
            )

            tracks, vias, metrics, route_logs = execute_pcb_routing(
                board,
                grid_resolution_mm=0.5,
                trace_width_mm=0.25,
                clearance_mm=0.2
            )

            for log in route_logs:
                job_manager.update_job(job_id, log_message=log)

            job_manager.update_job(
                job_id,
                progress=75,
                phase="Generating output KiCad PCB",
                log_message=f"Generated {len(tracks)} track segments and {len(vias)} vias."
            )

            # 3. VALIDATING Phase
            job_manager.update_job(
                job_id,
                status="VALIDATING",
                progress=85,
                phase="Validating generated board against KiCad DRC rules",
                log_message="Writing immutable output .kicad_pcb..."
            )

            solutions_dir = board_folder / "solutions"
            solutions_dir.mkdir(parents=True, exist_ok=True)

            sol_id = f"sol_{uuid.uuid4().hex[:6]}"
            sol_pcb_path = solutions_dir / f"{sol_id}.kicad_pcb"

            write_kicad_pcb_with_routes(
                str(orig_file),
                str(sol_pcb_path),
                tracks,
                vias,
                keep_existing_tracks=False
            )

            # Reload and validate newly generated board
            routed_board = KiCadPCB.load(str(sol_pcb_path))
            post_drc = run_design_rule_check(routed_board)
            post_analysis = analyze_board(routed_board)

            unconnected_post = len([v for v in post_drc if v.error_type == "unconnected"])
            shorts_post = len([v for v in post_drc if v.error_type == "short"])
            clearance_post = len([v for v in post_drc if v.error_type == "clearance"])

            job_manager.update_job(
                job_id,
                log_message=f"Validation complete: {len(post_drc)} total DRC violations ({unconnected_post} unconnected, {shorts_post} shorts)."
            )

            solution_meta = {
                "id": sol_id,
                "job_id": job_id,
                "board_id": board_id,
                "created_at": time.time(),
                "engine": metrics.engine,
                "metrics": {
                    "total_wire_length_mm": metrics.total_wire_length_mm,
                    "via_count": metrics.via_count,
                    "completion_percentage": metrics.completion_percentage,
                    "total_connections": metrics.total_connections,
                    "unconnected_count": metrics.unconnected_count,
                    "drc_violation_count": len(post_drc),
                    "execution_time_seconds": metrics.execution_time_seconds
                },
                "improvements": {
                    "wire_length_delta_mm": round(metrics.total_wire_length_mm - initial_analysis["existing_routing"]["total_length_mm"], 2),
                    "unconnected_resolved": initial_analysis["nets"]["total_connections_needed"] - metrics.unconnected_count,
                    "drc_delta": len(post_drc) - len(initial_drc)
                },
                "filename": f"{sol_id}.kicad_pcb"
            }

            # Save solution metadata
            with open(solutions_dir / f"{sol_id}.json", "w", encoding="utf-8") as f:
                json.dump(solution_meta, f, indent=2)

            # 4. COMPLETED Phase
            job_manager.update_job(
                job_id,
                status="COMPLETED",
                progress=100,
                phase="Completed",
                log_message="Routing and validation finished successfully! Ready for download.",
                metrics=solution_meta["metrics"],
                solution_id=sol_id
            )

        except Exception as e:
            job_manager.update_job(
                job_id,
                status="FAILED",
                progress=100,
                phase="Failed",
                log_message=f"ERROR during execution: {str(e)}",
                error_message=str(e)
            )

    def get_solutions(self, board_id: str) -> List[Dict[str, Any]]:
        """List all solutions generated for a board."""
        solutions_dir = self.uploads_dir / board_id / "solutions"
        sols = []
        if not solutions_dir.exists():
            return sols

        for f in solutions_dir.glob("*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    sols.append(json.load(fp))
            except Exception:
                pass
        return sorted(sols, key=lambda s: s.get("created_at", 0), reverse=True)

    def get_solution_download_path(self, solution_id: str) -> Optional[Path]:
        """Find the solution .kicad_pcb file across boards."""
        for board_folder in self.uploads_dir.iterdir():
            sol_pcb = board_folder / "solutions" / f"{solution_id}.kicad_pcb"
            if sol_pcb.exists():
                return sol_pcb
        return None

    def get_board_geometry(self, board_id: str, solution_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Exports rich 2D vector geometry for canvas/SVG rendering in frontend.
        If solution_id is provided, loads the optimized board; otherwise loads the original.
        """
        board_folder = self.uploads_dir / board_id
        if solution_id:
            pcb_file = board_folder / "solutions" / f"{solution_id}.kicad_pcb"
        else:
            pcb_file = board_folder / "original.kicad_pcb"

        if not pcb_file.exists():
            raise FileNotFoundError(f"File {pcb_file} not found.")

        board = KiCadPCB.load(str(pcb_file))
        analysis = analyze_board(board)
        drc = run_design_rule_check(board)

        # Footprints geometry
        fps_data = []
        for fp in board.footprints:
            pads_data = []
            for p in fp.pads:
                pads_data.append({
                    "id": p.number,
                    "x": p.at.x,
                    "y": p.at.y,
                    "width": p.size.x,
                    "height": p.size.y,
                    "shape": p.shape,
                    "type": p.pad_type,
                    "net_id": p.net_id,
                    "net_name": p.net_name,
                    "layers": p.layers
                })
            fps_data.append({
                "ref": fp.reference,
                "value": fp.value,
                "x": fp.at.x,
                "y": fp.at.y,
                "rotation": fp.rotation,
                "pads": pads_data
            })

        # Tracks geometry
        tracks_data = [
            {
                "x1": t.start.x, "y1": t.start.y,
                "x2": t.end.x, "y2": t.end.y,
                "width": t.width,
                "layer": t.layer,
                "net_id": t.net_id
            }
            for t in board.tracks
        ]

        # Vias geometry
        vias_data = [
            {
                "x": v.at.x, "y": v.at.y,
                "size": v.size,
                "drill": v.drill,
                "layers": v.layers,
                "net_id": v.net_id
            }
            for v in board.vias
        ]

        # Rat's nest (unconnected lines)
        ratsnest = analysis.get("unconnected_connections", [])

        return {
            "boundary": {
                "min_x": board.outline.min_x,
                "min_y": board.outline.min_y,
                "max_x": board.outline.max_x,
                "max_y": board.outline.max_y,
                "width": board.outline.width,
                "height": board.outline.height,
                "segments": board.outline.segments
            },
            "layers": board.copper_layers,
            "footprints": fps_data,
            "tracks": tracks_data,
            "vias": vias_data,
            "ratsnest": ratsnest,
            "drc_violations": [v.model_dump() for v in drc]
        }

    def list_sample_boards(self) -> List[Dict[str, Any]]:
        """List pre-loaded sample boards available for demonstration."""
        samples = []
        if self.samples_dir.exists():
            for f in self.samples_dir.glob("*.kicad_pcb"):
                try:
                    b = KiCadPCB.load(str(f))
                    samples.append({
                        "name": f.name,
                        "title": f.stem.replace("_", " ").title(),
                        "components": len(b.footprints),
                        "nets": len(b.nets),
                        "width_mm": b.outline.width,
                        "height_mm": b.outline.height,
                        "description": (
                            "Clean 2-layer test board with 3 unconnected nets, ideal for routing demo."
                            if "simple" in f.name else
                            "Multi-layer board with crossing traces and DRC constraint violations."
                            if "drc" in f.name else
                            "High-density crossover routing challenge."
                        )
                    })
                except Exception:
                    pass
        return samples

    def load_sample_board(self, sample_filename: str) -> Dict[str, Any]:
        """Copies a sample board to uploads and initializes it."""
        sample_path = self.samples_dir / sample_filename
        if not sample_path.exists():
            from .storage import StorageService
            if (StorageService.SAMPLES_DIR / sample_filename).is_file():
                sample_path = StorageService.SAMPLES_DIR / sample_filename
            elif (StorageService.CORPUS_SAMPLES_DIR / sample_filename).is_file():
                sample_path = StorageService.CORPUS_SAMPLES_DIR / sample_filename
            elif (StorageService.CORPUS_SAMPLES_DIR / sample_filename / "board.kicad_pcb").is_file():
                sample_path = StorageService.CORPUS_SAMPLES_DIR / sample_filename / "board.kicad_pcb"
            else:
                raise FileNotFoundError(f"Sample board {sample_filename} not found.")

        with open(sample_path, "rb") as f:
            content = f.read()

        return self.register_uploaded_board(Path(sample_filename).name, content)


pcb_service = PCBService()
