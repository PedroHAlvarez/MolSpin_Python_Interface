"""Memory-policy helpers for large result collections."""

from dataclasses import dataclass
from typing import Optional


DEFAULT_MAX_OPEN_FILES = 64
DEFAULT_MAX_CACHE_BYTES = 2 * 1024**3


@dataclass(frozen=True)
class MemoryPolicy:
    """Per-process collection limits, optionally derived from a shared budget.

    ``global_cache_bytes`` limits only materialized collection-cache payloads.
    It is deliberately not documented as a process RSS limit: numerical
    analysis arrays and temporary decompression buffers are outside the cache.
    """

    global_cache_bytes: Optional[int] = None
    cache_bytes_per_worker: int = DEFAULT_MAX_CACHE_BYTES
    max_open_files_per_worker: int = DEFAULT_MAX_OPEN_FILES
    max_pending_batches: int = 2

    def __post_init__(self):
        if self.global_cache_bytes is not None and self.global_cache_bytes < 0:
            raise ValueError("global_cache_bytes must be non-negative or None.")
        if self.cache_bytes_per_worker < 0:
            raise ValueError("cache_bytes_per_worker must be non-negative.")
        if self.max_open_files_per_worker < 1:
            raise ValueError("max_open_files_per_worker must be at least 1.")
        if self.max_pending_batches < 1:
            raise ValueError("max_pending_batches must be at least 1.")

    def for_workers(self, worker_count):
        """Return the validated cache configuration for one of ``worker_count``."""
        if not isinstance(worker_count, int) or worker_count < 1:
            raise ValueError("worker_count must be a positive integer.")
        if self.global_cache_bytes is None:
            cache_bytes = self.cache_bytes_per_worker
        else:
            global_share = self.global_cache_bytes // worker_count
            cache_bytes = min(self.cache_bytes_per_worker, global_share)
        open_files = max(1, self.max_open_files_per_worker)
        return {
            "max_cache_bytes": int(cache_bytes),
            "max_open_files": int(open_files),
            "max_pending_batches": int(self.max_pending_batches),
        }

    def aggregate_cache_limit(self, worker_count):
        """Maximum configured cache payload across all workers."""
        return self.for_workers(worker_count)["max_cache_bytes"] * worker_count
