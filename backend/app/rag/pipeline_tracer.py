import logging
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Deque, Dict, List, Optional

logger = logging.getLogger("researchlens.rag")


class RAGPipelineTrace:
    """Tracks per-layer latency, routing decisions, evidence stats, and verification outcomes."""

    def __init__(self, project_id: str, query: str) -> None:
        self.trace_id: str = str(uuid.uuid4())
        self.project_id: str = project_id
        self.query_preview: str = (query or "")[:160]
        self.started_at: str = datetime.now(timezone.utc).isoformat()
        self._t0: float = time.perf_counter()
        self._stage_starts: Dict[str, float] = {}
        self.stage_latencies_ms: Dict[str, float] = {}
        self.metadata: Dict[str, Any] = {
            "intent": None,
            "temporal_intent": None,
            "version_ids": [],
            "complexity": None,
            "strategy": None,
            "sub_queries": [],
            "use_graph": False,
            "use_hierarchical_parents": False,
            "retrieved_count": 0,
            "deduped_count": 0,
            "selected_count": 0,
            "estimated_tokens": 0,
            "token_budget": 0,
            "papers_represented": 0,
            "faithfulness_score": None,
            "verification_passed": None,
            "retried": False,
            "timed_out": False,
            "errors": [],
        }

    def start_stage(self, stage: str) -> None:
        self._stage_starts[stage] = time.perf_counter()

    def end_stage(self, stage: str) -> float:
        start = self._stage_starts.pop(stage, None)
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2) if start is not None else 0.0
        self.stage_latencies_ms[stage] = elapsed_ms
        return elapsed_ms

    def record_error(self, message: str, timed_out: bool = False) -> None:
        self.metadata["errors"].append(str(message)[:200])
        if timed_out:
            self.metadata["timed_out"] = True

    def finalize(self) -> Dict[str, Any]:
        total_ms = round((time.perf_counter() - self._t0) * 1000.0, 2)
        return {
            "trace_id": self.trace_id,
            "project_id": self.project_id,
            "query_preview": self.query_preview,
            "started_at": self.started_at,
            "total_ms": total_ms,
            "stage_latencies_ms": dict(self.stage_latencies_ms),
            **self.metadata,
        }


class PipelineTracerRegistry:
    """Thread-safe bounded trace store strictly partitioned/filtered by project_id."""

    def __init__(self, maxlen: int = 200) -> None:
        self._lock = Lock()
        self._traces: Deque[Dict[str, Any]] = deque(maxlen=maxlen)

    def record(self, trace_payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self._traces.append(trace_payload)
        logger.info(
            "rag_pipeline_trace trace_id=%s project_id=%s intent=%s strategy=%s total_ms=%s passed=%s",
            trace_payload.get("trace_id"),
            trace_payload.get("project_id"),
            trace_payload.get("intent"),
            trace_payload.get("strategy"),
            trace_payload.get("total_ms"),
            trace_payload.get("verification_passed"),
        )
        return trace_payload

    def get_project_traces(self, project_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        bounded = max(1, min(100, int(limit)))
        with self._lock:
            matched = [t for t in reversed(self._traces) if t.get("project_id") == project_id]
        return matched[:bounded]

    def clear(self) -> None:
        with self._lock:
            self._traces.clear()


pipeline_tracer = PipelineTracerRegistry()
