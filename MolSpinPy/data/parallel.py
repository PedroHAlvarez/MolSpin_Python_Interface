"""Bounded process-pool helpers for large file collections."""

from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

from .collection import DataCollection
from .memory import MemoryPolicy


def _process_file(payload):
    filename, processor, processor_args, processor_kwargs, policy, worker_count = payload
    with DataCollection(
        filename,
        memory_policy=policy,
        worker_count=worker_count,
    ) as collection:
        return processor(collection, *processor_args, **processor_kwargs)


def map_files_bounded(
    filenames,
    processor,
    *processor_args,
    workers=None,
    memory_policy=None,
    **processor_kwargs
):
    """Yield compact worker results while keeping only a bounded batch in flight.

    Each worker reconstructs a collection from one filename. Collections,
    handles, and caches are never serialized between processes. ``processor``
    must be pickleable because the standard process pool is used.
    """
    filenames = list(filenames)
    if workers is None:
        import os

        workers = os.cpu_count() or 1
    if not isinstance(workers, int) or workers < 1:
        raise ValueError("workers must be a positive integer.")
    if workers > len(filenames):
        workers = max(1, len(filenames))
    if not filenames:
        return
    policy = memory_policy or MemoryPolicy()
    pending_limit = max(1, workers * policy.max_pending_batches)
    iterator = iter(filenames)
    executor = ProcessPoolExecutor(max_workers=workers)
    futures = set()
    try:
        for _ in range(pending_limit):
            try:
                filename = next(iterator)
            except StopIteration:
                break
            futures.add(
                executor.submit(
                    _process_file,
                    (filename, processor, processor_args, processor_kwargs, policy, workers),
                )
            )
        while futures:
            completed, futures = wait(futures, return_when=FIRST_COMPLETED)
            for future in completed:
                yield future.result()
                try:
                    filename = next(iterator)
                except StopIteration:
                    continue
                futures.add(
                    executor.submit(
                        _process_file,
                        (filename, processor, processor_args, processor_kwargs, policy, workers),
                    )
                )
    finally:
        for future in futures:
            future.cancel()
        executor.shutdown(wait=True)
