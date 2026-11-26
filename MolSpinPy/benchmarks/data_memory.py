"""Benchmark bounded MolSpin result access across legacy NPZ and column stores."""

import argparse
import hashlib
import json
import os
import resource
import time
import zipfile
from dataclasses import dataclass
from typing import Iterable, Iterator, Mapping, Tuple

import numpy as np

from MolSpinPy.data import DataCollection, MemoryPolicy, map_files_bounded
from MolSpinPy.data.column_store import is_column_store

from .benchmark import BenchmarkBase, BenchmarkDeployment, SystemVariant


@dataclass(frozen=True)
class DataMemoryParameters:
    """One worker-count point in a data-memory benchmark sweep."""

    workers: int
    access: str
    chunk_size: int


def _peak_rss_bytes():
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(rss if os.uname().sysname == "Darwin" else rss * 1024)


def _hash_array(array, digest):
    digest.update(np.ascontiguousarray(array).view(np.uint8))


def _process_result(collection, columns, access, chunk_size):
    digest = hashlib.sha256()
    if access == "full":
        for name in columns:
            _hash_array(collection.column(name), digest)
    elif access == "chunked":
        for group in collection:
            for block in group.iter_chunks(columns, chunk_size=chunk_size):
                for name in columns:
                    _hash_array(block[name], digest)
    else:
        group = collection[0]
        for name in columns:
            _hash_array(np.asarray([group[name][0]]), digest)
    stats = collection.stats()
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return {
        "pid": os.getpid(),
        "sha256": digest.hexdigest(),
        "peak_rss_bytes": _peak_rss_bytes(),
        "cache_bytes": stats["cache_bytes"],
        "peak_cache_bytes": stats["peak_cached_bytes"],
        "peak_column_bytes": stats["peak_materialized_column_bytes"],
        "cache_misses": stats["cache_misses"],
        "cache_evictions": stats["cache_evictions"],
        "mapped_column_opens": stats["mapped_column_opens"],
        "minor_page_faults": usage.ru_minflt,
        "major_page_faults": usage.ru_majflt,
    }


def benchmark(paths, workers, columns, access, chunk_size, policy):
    payload_bytes = sum(_payload_bytes(path) for path in paths)
    started = time.perf_counter()
    results = list(
        map_files_bounded(
            paths,
            _process_result,
            columns,
            access,
            chunk_size,
            workers=workers,
            memory_policy=policy,
        )
    )
    elapsed = time.perf_counter() - started
    hashes = [item["sha256"] for item in results]
    by_pid = {}
    for item in results:
        by_pid.setdefault(item["pid"], []).append(item)
    worker_peak_rss = [
        max(item["peak_rss_bytes"] for item in tasks) for tasks in by_pid.values()
    ]
    worker_peak_cache = [
        max(item["peak_cache_bytes"] for item in tasks) for tasks in by_pid.values()
    ]
    worker_peak_column = [
        max(item["peak_column_bytes"] for item in tasks) for tasks in by_pid.values()
    ]
    worker_minor_faults = [
        max(item["minor_page_faults"] for item in tasks) for tasks in by_pid.values()
    ]
    worker_major_faults = [
        max(item["major_page_faults"] for item in tasks) for tasks in by_pid.values()
    ]
    digest = hashlib.sha256()
    for item_hash in sorted(hashes):
        digest.update(item_hash.encode("ascii"))
    return {
        "workers": workers,
        "wall_seconds": elapsed,
        "sha256": digest.hexdigest(),
        "worker_peak_rss_bytes": worker_peak_rss,
        "worker_peak_cache_bytes": worker_peak_cache,
        "worker_peak_column_bytes": worker_peak_column,
        "aggregate_peak_rss_bytes": sum(worker_peak_rss),
        "cache_misses": sum(item["cache_misses"] for item in results),
        "cache_evictions": sum(item["cache_evictions"] for item in results),
        "mapped_column_opens": sum(item["mapped_column_opens"] for item in results),
        "minor_page_faults": sum(worker_minor_faults),
        "major_page_faults": sum(worker_major_faults),
        "throughput_bytes_per_second": payload_bytes / elapsed if elapsed else 0.0,
    }


def _npz_payload_bytes(path):
    total = 0
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.endswith(".npy"):
                continue
            with archive.open(name) as member:
                version = np.lib.format.read_magic(member)
                read_header = (
                    np.lib.format.read_array_header_1_0
                    if version == (1, 0)
                    else np.lib.format.read_array_header_2_0
                )
                shape, _fortran, dtype = read_header(member)
                total += int(np.prod(shape)) * np.dtype(dtype).itemsize
    return total


def _path_bytes(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(
        os.path.getsize(os.path.join(root, name))
        for root, _directories, files in os.walk(path)
        for name in files
    )


def _payload_bytes(path):
    if not is_column_store(path):
        return _npz_payload_bytes(path)
    return _path_bytes(path) - os.path.getsize(os.path.join(path, "manifest.json"))


def _dataset_details(paths):
    details = []
    for path in paths:
        with DataCollection(path) as collection:
            details.append(
                {
                    "path": os.path.abspath(path),
                    "rows": collection.n_rows,
                    "columns": len(collection.keys) + 1,
                    "groups": collection.n_groups,
                    "compressed_bytes": _path_bytes(path),
                    "uncompressed_payload_bytes": _payload_bytes(path),
                }
            )
    if details:
        ordered = sorted(details, key=lambda item: item["rows"])
        for label, index in (
            ("smallest", 0),
            ("median", len(details) // 2),
            ("largest", len(details) - 1),
        ):
            details.append({"representative": label, **ordered[index]})
    return details


class DataMemoryBenchmark(BenchmarkBase[DataMemoryParameters]):
    """Post-processing benchmark using the standard MolSpin benchmark API."""

    def __init__(
        self,
        paths: Iterable[str],
        columns: Iterable[str],
        workers: Iterable[int] = (1, 2, 4, 20),
        access: str = "chunked",
        chunk_size: int = 100_000,
        memory_policy: MemoryPolicy = None,
        name: str = "DataMemory",
    ):
        self.paths = tuple(os.path.abspath(os.fspath(path)) for path in paths)
        if not self.paths:
            raise ValueError("At least one result path is required.")
        self.columns = tuple(columns)
        if not self.columns:
            raise ValueError("At least one column is required.")
        self.workers = tuple(workers)
        if not self.workers or any(
            isinstance(value, bool) or not isinstance(value, int) or value < 1
            for value in self.workers
        ):
            raise ValueError("workers must contain positive integers.")
        if access not in ("full", "chunked", "scalar"):
            raise ValueError("access must be 'full', 'chunked', or 'scalar'.")
        if not isinstance(chunk_size, int) or chunk_size < 1:
            raise ValueError("chunk_size must be a positive integer.")
        self.access = access
        self.chunk_size = chunk_size
        self.memory_policy = memory_policy or MemoryPolicy()
        variant = SystemVariant(
            "result-set",
            {
                "paths": list(self.paths),
                "columns": list(self.columns),
                "access": access,
            },
        )
        super().__init__(name, (variant,))

    def iter_parameters(self) -> Iterator[DataMemoryParameters]:
        for workers in self.workers:
            yield DataMemoryParameters(workers, self.access, self.chunk_size)

    def prepare_model(self, variant: SystemVariant) -> dict:
        return variant.copy_model()

    def parameter_bindings(
        self, variant: SystemVariant
    ) -> Mapping[str, Iterable]:
        return {}

    def dataset(self):
        return {
            "paths": list(self.paths),
            "compressed_bytes": sum(_path_bytes(path) for path in self.paths),
            "files": _dataset_details(self.paths),
            "columns": list(self.columns),
            "access": self.access,
            "chunk_size": self.chunk_size,
            "policy": {
                "global_cache_bytes": self.memory_policy.global_cache_bytes,
                "cache_bytes_per_worker": self.memory_policy.cache_bytes_per_worker,
                "max_open_files_per_worker": self.memory_policy.max_open_files_per_worker,
                "max_pending_batches": self.memory_policy.max_pending_batches,
            },
        }

    def deploy_local(self, **kwargs) -> Tuple[BenchmarkDeployment, ...]:
        if kwargs:
            raise TypeError(f"Unsupported memory benchmark options: {sorted(kwargs)}")
        variant = self.variants[0]
        return tuple(
            BenchmarkDeployment(
                variant,
                None,
                benchmark(
                    self.paths,
                    parameters.workers,
                    self.columns,
                    parameters.access,
                    parameters.chunk_size,
                    self.memory_policy,
                ),
            )
            for parameters in self.iter_parameters()
        )

    def deploy_hpc(self, **kwargs):
        raise ValueError(
            "DataMemoryBenchmark measures the process where it runs; invoke "
            "deploy_local() from the target HPC job."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="NPZ files or completed .mspcols stores")
    parser.add_argument("--columns", nargs="+", required=True)
    parser.add_argument("--workers", nargs="+", type=int, default=[1, 2, 4, 20])
    parser.add_argument(
        "--access", choices=("full", "chunked", "scalar"), default="chunked"
    )
    parser.add_argument("--chunk-size", type=int, default=100_000)
    parser.add_argument("--global-cache-bytes", type=int)
    parser.add_argument("--cache-per-worker-bytes", type=int, default=256 * 1024**2)
    parser.add_argument("--max-open-files-per-worker", type=int, default=4)
    parser.add_argument("--max-pending-batches", type=int, default=1)
    args = parser.parse_args()
    policy = MemoryPolicy(
        global_cache_bytes=args.global_cache_bytes,
        cache_bytes_per_worker=args.cache_per_worker_bytes,
        max_open_files_per_worker=args.max_open_files_per_worker,
        max_pending_batches=args.max_pending_batches,
    )
    runner = DataMemoryBenchmark(
        args.paths,
        args.columns,
        workers=args.workers,
        access=args.access,
        chunk_size=args.chunk_size,
        memory_policy=policy,
    )
    dataset = runner.dataset()
    dataset["runs"] = [deployment.result for deployment in runner.deploy_local()]
    print(json.dumps(dataset, indent=2))


if __name__ == "__main__":
    main()
