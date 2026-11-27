"""
Job Management and State Transition Engine.
Tracks asynchronous PCB processing jobs through QUEUED -> ANALYZING -> ROUTING -> VALIDATING -> COMPLETED / FAILED.
"""
from __future__ import annotations
import json
import os
import time
import uuid
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field


class JobStatus(BaseModel):
    id: str
    board_id: str
    status: str = "QUEUED"  # QUEUED, ANALYZING, ROUTING, VALIDATING, COMPLETED, FAILED
    progress_percentage: int = 0
    phase: str = "Initializing"
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    logs: List[str] = Field(default_factory=list)
    metrics: Dict[str, Any] = Field(default_factory=dict)
    solution_id: Optional[str] = None
    error_message: Optional[str] = None


class JobManager:
    def __init__(self, storage_dir: str = "data/jobs"):
        self.storage_dir = storage_dir
        os.makedirs(self.storage_dir, exist_ok=True)
        self._jobs: Dict[str, JobStatus] = {}
        self._load_all_jobs()

    def _load_all_jobs(self):
        for f in os.listdir(self.storage_dir):
            if f.endswith(".json"):
                try:
                    p = os.path.join(self.storage_dir, f)
                    with open(p, "r", encoding="utf-8") as fp:
                        data = json.load(fp)
                        job = JobStatus(**data)
                        self._jobs[job.id] = job
                except Exception:
                    pass

    def create_job(self, board_id: str) -> JobStatus:
        job_id = f"job_{uuid.uuid4().hex[:8]}"
        job = JobStatus(
            id=job_id,
            board_id=board_id,
            status="QUEUED",
            progress_percentage=0,
            phase="Queued for routing",
            logs=[f"[{time.strftime('%X')}] Job {job_id} created and queued for board {board_id}."]
        )
        self._jobs[job_id] = job
        self.save_job(job)
        return job

    def get_job(self, job_id: str) -> Optional[JobStatus]:
        return self._jobs.get(job_id)

    def update_job(
        self,
        job_id: str,
        status: Optional[str] = None,
        progress: Optional[int] = None,
        phase: Optional[str] = None,
        log_message: Optional[str] = None,
        metrics: Optional[Dict[str, Any]] = None,
        solution_id: Optional[str] = None,
        error_message: Optional[str] = None
    ) -> Optional[JobStatus]:
        job = self._jobs.get(job_id)
        if not job:
            return None

        if status:
            job.status = status
        if progress is not None:
            job.progress_percentage = progress
        if phase:
            job.phase = phase
        if log_message:
            job.logs.append(f"[{time.strftime('%X')}] {log_message}")
        if metrics is not None:
            job.metrics = metrics
        if solution_id:
            job.solution_id = solution_id
        if error_message:
            job.error_message = error_message

        job.updated_at = time.time()
        self.save_job(job)
        return job

    def save_job(self, job: JobStatus):
        file_path = os.path.join(self.storage_dir, f"{job.id}.json")
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(job.model_dump(), f, indent=2)


# Global singleton instance
job_manager = JobManager()
