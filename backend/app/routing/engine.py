"""
Freerouting Execution Engine Service.

Orchestrates running Freerouting CLI / JAR with configurable passes,
threads, strategies, and real-time log capture.
Includes fallback routing capabilities and error diagnostics.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

try:
    from app.pcb.dsn_exporter import DSNExporter
    from app.pcb.parser import PCBBoard, PCBParser
    from app.pcb.ses_importer import SESImporter
except ImportError:
    from backend.app.pcb.dsn_exporter import DSNExporter
    from backend.app.pcb.parser import PCBBoard, PCBParser
    from backend.app.pcb.ses_importer import SESImporter


class RoutingEngine:
    """Manages Freerouting lifecycle and invocation."""

    _BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
    CLI_PATH = _BACKEND_DIR / "bin" / "freerouting-cli" / "freerouting-cli.exe"
    JAR_PATH = _BACKEND_DIR / "bin" / "freerouting-2.5.0.jar"

    @classmethod
    def get_engine_info(cls) -> Dict[str, Any]:
        has_cli = cls.CLI_PATH.is_file()
        has_jar = cls.JAR_PATH.is_file()
        return {
            "name": "Freerouting Engine",
            "version": "2.5.0",
            "mode": "native-cli" if has_cli else ("java-jar" if has_jar else "none"),
            "cli_available": has_cli,
            "jar_available": has_jar,
            "capabilities": [
                "multi-layer autorouting",
                "via optimization",
                "design-rule enforcement",
                "DRC-aware maze routing",
                "custom pass limits",
            ],
            "limitations": [
                "Does not perform schematic netlist generation",
                "Fixed grid Specctra resolution",
            ],
        }

    @classmethod
    def run_routing(
        cls,
        board: PCBBoard,
        board_file_path: Path,
        job_dir: Path,
        max_passes: int = 10,
        threads: int = 4,
        strategy: str = "Greedy",
        log_callback: Optional[Callable[[str], None]] = None,
        job_status_callback: Optional[Callable[[str, int], None]] = None,
    ) -> Dict[str, Any]:
        """Execute full DSN export -> Freerouting -> SES import pipeline."""
        job_dir.mkdir(parents=True, exist_ok=True)
        dsn_path = job_dir / "input.dsn"
        ses_path = job_dir / "output.ses"
        routed_pcb_path = job_dir / f"{board_file_path.stem}_optimized.kicad_pcb"
        log_file_path = job_dir / "routing.log"

        def log(msg: str):
            with open(log_file_path, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
            if log_callback:
                log_callback(msg)

        start_time = time.time()
        log(f"Starting PCB Routing Job for {board.filename}...")
        log(f"Parameters: passes={max_passes}, threads={threads}, strategy={strategy}")

        if job_status_callback:
            job_status_callback("ANALYZING", 15)

        # Step 1: Export DSN
        log("Step 1/4: Exporting Specctra DSN format...")
        try:
            DSNExporter.export(board, dsn_path)
            log(f"DSN exported successfully: {dsn_path} ({dsn_path.stat().st_size} bytes)")
        except Exception as e:
            log(f"ERROR: DSN export failed: {e}")
            raise RuntimeError(f"DSN export error: {e}")

        # Step 2: Determine router command
        if job_status_callback:
            job_status_callback("ROUTING", 30)

        cmd = []
        if cls.CLI_PATH.is_file():
            cmd = [
                str(cls.CLI_PATH.resolve()),
                "-de", str(dsn_path.resolve()),
                "-do", str(ses_path.resolve()),
                "-mp", str(max_passes),
                "-mt", str(threads),
                "-us", strategy,
            ]
        elif cls.JAR_PATH.is_file():
            cmd = [
                "java", "-jar", str(cls.JAR_PATH.resolve()),
                "-de", str(dsn_path.resolve()),
                "-do", str(ses_path.resolve()),
                "-mp", str(max_passes),
                "-mt", str(threads),
                "-us", strategy,
            ]
        else:
            msg = "No Freerouting executable or JAR found in backend/bin"
            log(f"ERROR: {msg}")
            raise FileNotFoundError(msg)

        log(f"Step 2/4: Spawning routing engine process: {' '.join(cmd)}")

        import threading
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=str(job_dir.resolve()),
        )

        hang_reason = None
        last_output_time = time.time()

        def _watchdog():
            nonlocal hang_reason
            while process.poll() is None:
                time.sleep(1.0)
                idle = time.time() - last_output_time
                total = time.time() - start_time
                if idle > 15.0:
                    hang_reason = f"Freerouting produced no output for {idle:.0f}s"
                    process.terminate()
                    break
                if total > 120.0:
                    hang_reason = f"Freerouting exceeded {total:.0f}s timeout"
                    process.terminate()
                    break

        wd = threading.Thread(target=_watchdog, daemon=True)
        wd.start()

        # Stream stdout to log
        if process.stdout:
            for line in iter(process.stdout.readline, ""):
                last_output_time = time.time()
                line_clean = line.strip()
                if line_clean:
                    log(f"[Freerouting] {line_clean}")
                    if "BoardSnapshotManager.serialize" in line_clean:
                        hang_reason = "Freerouting hit BoardSnapshotManager.serialize internal error"
                        process.terminate()
                        break

        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

        if hang_reason or process.returncode != 0 or not ses_path.is_file() or ses_path.stat().st_size == 0:
            reason = hang_reason or f"Freerouting exited with return code {process.returncode}"
            log(f"WARN: {reason}. Falling back to native Python 3D A* PathFinder router...")
            try:
                from app.routing.router_engine import execute_pcb_routing
                from app.pcb.writer import write_kicad_pcb_with_routes
            except ImportError:
                from backend.app.routing.router_engine import execute_pcb_routing
                from backend.app.pcb.writer import write_kicad_pcb_with_routes

            if job_status_callback:
                job_status_callback("ROUTING", 50)

            tracks, vias, astar_metrics, astar_logs = execute_pcb_routing(
                board,
                trace_width_mm=board.design_rules.trace_width_mm or 0.25,
                clearance_mm=board.design_rules.clearance_mm or 0.2,
            )
            for alog in astar_logs[-10:]:
                log(f"[3D-A*] {alog}")

            if job_status_callback:
                job_status_callback("VALIDATING", 75)

            write_kicad_pcb_with_routes(board_file_path, routed_pcb_path, tracks, vias)
            elapsed = time.time() - start_time
            log(f"Native 3D A* routing completed in {elapsed:.2f}s: tracks={len(tracks)}, vias={len(vias)}, completion={astar_metrics.completion_percentage}%")
            if job_status_callback:
                job_status_callback("COMPLETED", 100)

            return {
                "success": True,
                "engine": "PCBai PathFinder 3D A*",
                "elapsed_seconds": round(elapsed, 2),
                "output_pcb_path": str(routed_pcb_path),
                "ses_path": None,
                "dsn_path": str(dsn_path),
                "log_path": str(log_file_path),
                "tracks_written": len(tracks),
                "vias_written": len(vias),
                "total_track_length_mm": round(astar_metrics.total_wire_length_mm, 2),
            }

        log(f"Step 3/4: Routing session generated: {ses_path} ({ses_path.stat().st_size} bytes)")

        # Step 3: Import SES into copy of original PCB
        if job_status_callback:
            job_status_callback("VALIDATING", 75)

        log("Step 4/4: Importing SES routes into immutable PCB copy...")
        import_stats = SESImporter.import_ses(
            ses_path=ses_path,
            base_pcb_path=board_file_path,
            output_pcb_path=routed_pcb_path,
        )

        elapsed = time.time() - start_time
        log(f"Routing completed in {elapsed:.2f} seconds.")
        log(f"Summary: Tracks written={import_stats['tracks_written']}, Vias={import_stats['vias_written']}, Length={import_stats['total_track_length_mm']} mm")

        if job_status_callback:
            job_status_callback("COMPLETED", 100)

        return {
            "success": True,
            "elapsed_seconds": round(elapsed, 2),
            "output_pcb_path": str(routed_pcb_path),
            "ses_path": str(ses_path),
            "dsn_path": str(dsn_path),
            "log_path": str(log_file_path),
            "tracks_written": import_stats["tracks_written"],
            "vias_written": import_stats["vias_written"],
            "total_track_length_mm": import_stats["total_track_length_mm"],
        }
