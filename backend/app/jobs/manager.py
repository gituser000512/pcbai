"""
PCB Background Job and Lifecycle Manager.

Reliable status transitions:
QUEUED -> ANALYZING -> ROUTING -> VALIDATING -> COMPLETED / FAILED.
Thread-safe execution with live log capturing and solution generation.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from app.evaluation.comparator import BoardComparator
    from app.pcb.drc import DRCEngine
    from app.pcb.parser import PCBBoard, PCBParser
    from app.routing.engine import RoutingEngine
    from app.services.storage import StorageService
except ImportError:
    from backend.app.evaluation.comparator import BoardComparator
    from backend.app.pcb.drc import DRCEngine
    from backend.app.pcb.parser import PCBBoard, PCBParser
    from backend.app.routing.engine import RoutingEngine
    from backend.app.services.storage import StorageService


@dataclass
class JobRecord:
    job_id: str
    board_id: str
    status: str  # QUEUED, ANALYZING, ROUTING, VALIDATING, COMPLETED, FAILED
    progress: int  # 0 to 100
    created_at: float
    updated_at: float
    parameters: Dict[str, Any]
    error_message: Optional[str] = None
    solution_id: Optional[str] = None
    metrics: Dict[str, Any] = field(default_factory=dict)
    logs: List[str] = field(default_factory=list)


class JobManager:
    """Manages background routing and validation jobs."""

    _jobs: Dict[str, JobRecord] = {}
    _lock = threading.Lock()

    @classmethod
    def create_job(cls, board_id: str, parameters: Optional[Dict[str, Any]] = None) -> JobRecord:
        with cls._lock:
            job_id = f"job_{uuid.uuid4().hex[:8]}"
            now = time.time()
            record = JobRecord(
                job_id=job_id,
                board_id=board_id,
                status="QUEUED",
                progress=0,
                created_at=now,
                updated_at=now,
                parameters=parameters or {"max_passes": 10, "threads": 4, "strategy": "Greedy"},
                logs=[f"[{time.strftime('%H:%M:%S')}] Job created in queue."],
            )
            cls._jobs[job_id] = record

            # Persist initial record
            j_dir = StorageService.create_job_dir(job_id)
            cls._save_meta(record, j_dir)
            return record

    @classmethod
    def get_job(cls, job_id: str) -> Optional[JobRecord]:
        with cls._lock:
            if job_id in cls._jobs:
                return cls._jobs[job_id]

            # Try loading from disk
            j_dir = StorageService.get_job_dir(job_id)
            if j_dir and (j_dir / "meta.json").is_file():
                try:
                    data = json.loads((j_dir / "meta.json").read_text(encoding="utf-8"))
                    rec = JobRecord(**data)
                    cls._jobs[job_id] = rec
                    return rec
                except Exception:
                    pass
            return None

    @classmethod
    def list_jobs(cls) -> List[JobRecord]:
        with cls._lock:
            # Sync from disk
            for j_dir in StorageService.JOBS_DIR.iterdir():
                if j_dir.is_dir() and (j_dir / "meta.json").is_file() and j_dir.name not in cls._jobs:
                    try:
                        data = json.loads((j_dir / "meta.json").read_text(encoding="utf-8"))
                        cls._jobs[j_dir.name] = JobRecord(**data)
                    except Exception:
                        pass
            return sorted(cls._jobs.values(), key=lambda j: j.created_at, reverse=True)

    @classmethod
    def get_job_logs(cls, job_id: str) -> List[str]:
        job = cls.get_job(job_id)
        if not job:
            return []
        j_dir = StorageService.get_job_dir(job_id)
        if j_dir and (j_dir / "routing.log").is_file():
            return (j_dir / "routing.log").read_text(encoding="utf-8", errors="replace").splitlines()
        return job.logs

    @classmethod
    def start_job_async(cls, job_id: str) -> None:
        thread = threading.Thread(target=cls._run_worker, args=(job_id,), daemon=True)
        thread.start()

    @classmethod
    def _run_worker(cls, job_id: str) -> None:
        job = cls.get_job(job_id)
        if not job:
            return

        j_dir = StorageService.get_job_dir(job_id)
        if not j_dir:
            j_dir = StorageService.create_job_dir(job_id)

        board_path = StorageService.get_board_path(job.board_id)
        if not board_path or not board_path.is_file():
            cls._fail_job(job, f"Board file not found for board_id: {job.board_id}")
            return

        def status_cb(status: str, prog: int):
            with cls._lock:
                job.status = status
                job.progress = prog
                job.updated_at = time.time()
                cls._save_meta(job, j_dir)

        def log_cb(msg: str):
            with cls._lock:
                job.logs.append(msg)

        try:
            status_cb("ANALYZING", 10)
            log_cb(f"Parsing baseline PCB from {board_path.name}...")
            orig_board = PCBParser.from_file(board_path)

            setup_snapshot = job.parameters.get("setup_snapshot")
            effective_setup = None
            if setup_snapshot:
                try:
                    from app.pcb.setup_config import BoardSetupConfig
                except ImportError:
                    from backend.app.pcb.setup_config import BoardSetupConfig
                effective_setup = BoardSetupConfig(**setup_snapshot)
                effective_setup.apply_to_board(orig_board)
                log_cb(
                    f"Applied setup snapshot v{effective_setup.version}: "
                    f"width={effective_setup.track_width_mm}mm, "
                    f"clearance={effective_setup.clearance_mm}mm, "
                    f"via={effective_setup.via_diameter_mm}/{effective_setup.via_drill_mm}mm"
                )

            status_cb("ROUTING", 30)
            max_passes = job.parameters.get("max_passes", 10)
            threads = job.parameters.get("threads", 4)
            strategy = job.parameters.get("strategy", "Greedy")

            res = RoutingEngine.run_routing(
                board=orig_board,
                board_file_path=board_path,
                job_dir=j_dir,
                max_passes=max_passes,
                threads=threads,
                strategy=strategy,
                log_callback=log_cb,
                job_status_callback=status_cb,
            )

            status_cb("VALIDATING", 80)
            log_cb("Validating generated PCB using DRC engine...")
            routed_pcb_path = Path(res["output_pcb_path"])
            routed_board = PCBParser.from_file(routed_pcb_path)
            if effective_setup:
                effective_setup.apply_to_board(routed_board)

            drc_report = DRCEngine.check_board(routed_board)
            comparison = BoardComparator.compare(orig_board, routed_board)

            solution_id = f"sol_{job_id}"
            solution_data = {
                "solution_id": solution_id,
                "job_id": job_id,
                "board_id": job.board_id,
                "created_at": time.time(),
                "routed_pcb_path": str(routed_pcb_path),
                "ses_path": res["ses_path"],
                "dsn_path": res["dsn_path"],
                "completion_percentage": drc_report.completion_percentage,
                "total_track_length_mm": routed_board.total_track_length_mm,
                "via_count": routed_board.total_via_count,
                "drc_violations": drc_report.total_violations,
                "unconnected_count": drc_report.unconnected_count,
                "comparison": asdict(comparison),
            }
            (j_dir / "solution.json").write_text(json.dumps(solution_data, indent=2), encoding="utf-8")

            with cls._lock:
                job.status = "COMPLETED"
                job.progress = 100
                job.solution_id = solution_id
                job.updated_at = time.time()
                job.metrics = {
                    "completion_percentage": drc_report.completion_percentage,
                    "total_track_length_mm": routed_board.total_track_length_mm,
                    "via_count": routed_board.total_via_count,
                    "drc_violations": drc_report.total_violations,
                    "unconnected_count": drc_report.unconnected_count,
                    "elapsed_seconds": res["elapsed_seconds"],
                }
                cls._save_meta(job, j_dir)
            log_cb("Job finished successfully. Solution ready.")

        except Exception as e:
            cls._fail_job(job, str(e))

    @classmethod
    def _fail_job(cls, job: JobRecord, err_msg: str) -> None:
        with cls._lock:
            job.status = "FAILED"
            job.error_message = err_msg
            job.updated_at = time.time()
            job.logs.append(f"ERROR: {err_msg}")
            j_dir = StorageService.get_job_dir(job.job_id)
            if j_dir:
                cls._save_meta(job, j_dir)

    @classmethod
    def _save_meta(cls, job: JobRecord, j_dir: Path) -> None:
        try:
            (j_dir / "meta.json").write_text(json.dumps(asdict(job), indent=2), encoding="utf-8")
        except Exception:
            pass
