"""Reading MolSpin ``.dat`` output and converting it to ``.npz`` column files.

A MolSpin ``.dat`` file is whitespace separated text whose first line holds the
column names. The first column (``Step`` for time evolutions) labels the group a
row belongs to. It is stored as ``_group_map``; every other column is stored under
its own name, as ``float`` when it parses as numbers and as strings otherwise.
"""

import io
import mmap
import os
import shutil
import sys
import time
import uuid

import numpy as np

GROUP_MAP_KEY = "_group_map"


def resolve_path(path):
    return os.path.abspath(os.path.expanduser(os.fspath(path)))


def _dat_path(name):
    """Accept ``run-TE-0`` as well as ``run-TE-0.dat``."""
    path = resolve_path(name)
    if os.path.exists(path) or path.endswith(".dat"):
        return path
    return path + ".dat"


class _Progress:
    def __init__(self, label, total, silent):
        self.label = label
        self.total = max(total, 1)
        self.silent = silent
        self._last_bytes = 0
        self._last_time = time.time()
        self._speed = 0.0

    def update(self, current):
        if self.silent:
            return
        now = time.time()
        elapsed = now - self._last_time
        if elapsed < 0.5:
            return
        self._speed = ((current - self._last_bytes) / 1024**2) / elapsed
        self._last_bytes = current
        self._last_time = now
        percent = current / self.total * 100
        sys.stdout.write(f"\r{self.label}: {percent:5.1f}% | Speed: {self._speed:6.2f} MB/s")
        sys.stdout.flush()


def read_dat(source, silent=False):
    """Parse a ``.dat`` file or an in-memory ``io.BytesIO`` buffer.

    Returns ``(header, rows)``: the column names and a list of rows of strings.
    Blank lines are skipped.
    """
    if isinstance(source, io.BytesIO):
        lines = [raw.decode("utf-8").split() for raw in source]
    else:
        path = resolve_path(source)
        lines = []
        if os.path.getsize(path) == 0:
            return [], []
        with open(path, "rb") as handle:
            with mmap.mmap(handle.fileno(), length=0, access=mmap.ACCESS_READ) as mm:
                progress = _Progress("Parsing Data", mm.size(), silent)
                for raw in iter(mm.readline, b""):
                    lines.append(raw.decode("utf-8").split())
                    if len(lines) % 1000 == 0:
                        progress.update(mm.tell())
        if not silent:
            print()
    lines = [line for line in lines if line]
    if not lines:
        return [], []
    return lines[0], lines[1:]


def write_npz(header, rows, destination, silent=False):
    """Write parsed ``.dat`` content as ``.npz``; returns the path actually written."""
    if len(rows) == 0:
        raise ValueError("No data rows to write.")
    table = np.array(rows)
    columns = {GROUP_MAP_KEY: table[:, 0]}
    for i, name in enumerate(header):
        if not silent:
            filled = 20 * (i + 1) // len(header)
            bar = "█" * filled + "-" * (20 - filled)
            sys.stdout.write(f"\rSaving Data: |{bar}| {int((i + 1) / len(header) * 100)}% ({name[:15]})")
            sys.stdout.flush()
        if i == 0:
            continue
        column = table[:, i]
        try:
            columns[name] = column.astype(float)
        except ValueError:
            columns[name] = column
    destination = os.fspath(destination)
    np.savez(destination, **columns)
    written = destination if destination.endswith(".npz") else destination + ".npz"
    if not silent:
        print(f"\nSaved {written} to .npz file")
    return written


def convert_dat_to_npz(source, destination=None, silent=False):
    """Convert one ``.dat`` file to ``.npz``.

    ``destination`` may be a ``.npz`` path, a directory (the file name is kept and
    ``.npz`` appended, matching what ``Project`` produces) or ``None`` (written next
    to the source). Returns the written path, or ``None`` if the file is empty.
    """
    source = _dat_path(source)
    if destination is None:
        destination = source
    destination = resolve_path(destination)
    if os.path.isdir(destination):
        destination = os.path.join(destination, os.path.basename(source))
    if not silent:
        print(f"Processing file: {source}")
    header, rows = read_dat(source, silent=silent)
    if not rows:
        print(f"Warning: File {source} is empty or could not be read.")
        return None
    return write_npz(header, rows, destination, silent=silent)


def convert_files(filenames, new_filenames=None, silent=False):
    """Convert several ``.dat`` files; returns the list of written paths."""
    if isinstance(filenames, (str, os.PathLike)):
        filenames = [filenames]
    if new_filenames is None:
        new_filenames = [None] * len(filenames)
    elif isinstance(new_filenames, (str, os.PathLike)):
        new_filenames = [new_filenames]
    if len(new_filenames) != len(filenames):
        raise ValueError("filenames and new_filenames must have the same length.")
    written = []
    for name, new_name in zip(filenames, new_filenames):
        path = convert_dat_to_npz(name, new_name or None, silent=silent)
        if path:
            written.append(path)
    return written


def convert_series(base_file, start, stop, new_base_filename="", base_path="", silent=False):
    """Convert ``<base_file>-<i>.dat`` for ``i`` in ``start..stop`` (inclusive).

    Outputs go to ``<new_base>/<new_base>-<i>.npz`` (``new_base`` defaults to
    ``base_file``); the directory is created.
    """
    target = new_base_filename or base_file
    os.makedirs(target, exist_ok=True)
    source_base = os.path.join(base_path, base_file) if base_path else base_file
    filenames = [f"{source_base}-{i}" for i in range(start, stop + 1)]
    new_filenames = [f"{target}/{target}-{i}" for i in range(start, stop + 1)]
    return convert_files(filenames, new_filenames, silent=silent)


def _column_store_destination(source, destination):
    if destination is None:
        source_path = resolve_path(source)
        if source_path.endswith(".dat"):
            source_path = source_path[:-4]
        elif source_path.endswith(".npz"):
            source_path = source_path[:-4]
        return source_path + ".mspcols"
    destination = resolve_path(destination)
    if os.path.isdir(destination):
        basename = os.path.basename(resolve_path(source))
        for suffix in (".dat", ".npz"):
            if basename.endswith(suffix):
                basename = basename[: -len(suffix)]
                break
        destination = os.path.join(destination, basename + ".mspcols")
    return destination


def _commit_column_store(destination, builder, source, source_type):
    """Build in a sibling directory and publish only after the manifest is complete."""
    if os.path.exists(destination):
        raise FileExistsError(f"Column-store destination already exists: {destination}")
    parent = os.path.dirname(destination) or "."
    os.makedirs(parent, exist_ok=True)
    temporary = os.path.join(parent, f".{os.path.basename(destination)}.tmp-{uuid.uuid4().hex}")
    os.makedirs(temporary)
    try:
        columns = builder(temporary)
        from .column_store import write_manifest

        write_manifest(temporary, columns, source=source, source_type=source_type)
        os.rename(temporary, destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return destination


def convert_npz_to_column_store(source, destination=None):
    """Convert one legacy NPZ into an atomic memory-mappable column store."""
    source = resolve_path(source)
    destination = _column_store_destination(source, destination)

    def build(path):
        columns = []
        with np.load(source, allow_pickle=True) as archive:
            if GROUP_MAP_KEY not in archive.files:
                raise ValueError(f"NPZ file has no {GROUP_MAP_KEY!r} column: {source}")
            for index, name in enumerate(archive.files):
                filename = f"column-{index:04d}.npy"
                np.save(os.path.join(path, filename), archive[name], allow_pickle=False)
                columns.append({"name": name, "file": filename})
        return columns

    return _commit_column_store(destination, build, source, "npz")


def _dat_layout(source):
    header = None
    rows = 0
    numeric = None
    widths = None
    with open(source, "rb") as handle:
        for line_number, raw in enumerate(handle, 1):
            tokens = raw.decode("utf-8").split()
            if not tokens:
                continue
            if header is None:
                header = tokens
                numeric = [False] + [True] * (len(header) - 1)
                widths = [0] * len(header)
                continue
            if len(tokens) != len(header):
                raise ValueError(
                    f"{source}:{line_number} has {len(tokens)} columns, expected {len(header)}."
                )
            rows += 1
            for index, token in enumerate(tokens):
                widths[index] = max(widths[index], len(token))
                if index and numeric[index]:
                    try:
                        float(token)
                    except ValueError:
                        numeric[index] = False
    if header is None:
        return [], 0, [], []
    return header, rows, numeric, widths


def convert_dat_to_column_store(source, destination=None, chunk_size=8192):
    """Stream a DAT file into a completed column store without a full string table."""
    source = _dat_path(source)
    destination = _column_store_destination(source, destination)
    if not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer.")

    def build(path):
        header, row_count, numeric, widths = _dat_layout(source)
        if not row_count:
            raise ValueError("No data rows to write.")
        dtypes = [
            np.dtype("U{}".format(max(width, 1))) if index == 0 or not numeric[index] else np.dtype(float)
            for index, width in enumerate(widths)
        ]
        names = [GROUP_MAP_KEY] + header[1:]
        if len(set(names)) != len(names):
            raise ValueError("DAT column names must be unique.")
        columns = []
        mappings = []
        for index, name in enumerate(names):
            filename = f"column-{index:04d}.npy"
            columns.append({"name": name, "file": filename})
            mappings.append(
                np.lib.format.open_memmap(
                    os.path.join(path, filename), mode="w+", dtype=dtypes[index], shape=(row_count,)
                )
            )
        row_index = 0
        try:
            with open(source, "rb") as handle:
                saw_header = False
                block = []
                for line_number, raw in enumerate(handle, 1):
                    tokens = raw.decode("utf-8").split()
                    if not tokens:
                        continue
                    if not saw_header:
                        saw_header = True
                        continue
                    if len(tokens) != len(header):
                        raise ValueError(
                            f"{source}:{line_number} changed column count during conversion."
                        )
                    block.append(tokens)
                    if len(block) == chunk_size:
                        stop = row_index + len(block)
                        table = np.asarray(block)
                        for index, mapping in enumerate(mappings):
                            mapping[row_index:stop] = table[:, index]
                        row_index = stop
                        block.clear()
                if block:
                    stop = row_index + len(block)
                    table = np.asarray(block)
                    for index, mapping in enumerate(mappings):
                        mapping[row_index:stop] = table[:, index]
                    row_index = stop
            if row_index != row_count:
                raise ValueError(f"{source} changed while it was being converted.")
        finally:
            for mapping in mappings:
                mapping.flush()
                mapping._mmap.close()
            mappings.clear()
        return columns

    return _commit_column_store(destination, build, source, "dat")


def combine_files(filenames, destination, silent=False):
    """Merge several ``.dat`` files into one ``.npz``.

    Group labels get an ``_f<file number>`` suffix so groups from different files
    stay distinct. The files must share the same columns as the first one.
    Returns the written path, or ``None`` if nothing could be read.
    """
    if isinstance(filenames, (str, os.PathLike)):
        filenames = [filenames]
    header = None
    blocks = []
    labels = []
    for i, name in enumerate(filenames):
        path = _dat_path(name)
        file_header, rows = read_dat(path, silent=silent)
        if not rows:
            print(f"Warning: File {path} is empty or could not be read.")
            continue
        if header is None:
            header = file_header
        elif len(file_header) != len(header):
            raise ValueError(f"{path} has {len(file_header)} columns, expected {len(header)}.")
        block = np.array(rows)
        labels.extend(f"{label}_f{i}" for label in block[:, 0])
        blocks.append(block)
    if header is None:
        print("Error: No valid data rows were found in the files.")
        return None
    combined = np.vstack([block.astype(object) for block in blocks])
    combined[:, 0] = labels
    return write_npz(header, combined.astype(str), destination, silent=silent)


def tail_line(path, block_size=4096):
    """Last non-empty line of a text file, or ``None`` if it cannot be read."""
    try:
        with open(resolve_path(path), "rb") as handle:
            handle.seek(0, os.SEEK_END)
            position = handle.tell()
            data = b""
            while position > 0:
                step = min(block_size, position)
                position -= step
                handle.seek(position)
                data = handle.read(step) + data
                stripped = data.rstrip()
                if b"\n" in stripped:
                    return stripped.rsplit(b"\n", 1)[1].decode("utf-8").strip()
            return data.decode("utf-8").strip()
    except OSError:
        return None
