"""On-disk, one-array-per-column storage used by :class:`DataCollection`."""

import json
import os

import numpy as np

from .reader import GROUP_MAP_KEY, resolve_path

COLUMN_STORE_VERSION = 1
MANIFEST_NAME = "manifest.json"
FORMAT_NAME = "molspin-column-store"


class ColumnStore:
    """Validated metadata and column handles for one completed store."""

    def __init__(self, path):
        self.path = resolve_path(path)
        with open(os.path.join(self.path, MANIFEST_NAME), encoding="utf-8") as handle:
            manifest = json.load(handle)
        if manifest.get("format") != FORMAT_NAME:
            raise ValueError(f"{self.path} is not a MolSpin column store.")
        if manifest.get("version") != COLUMN_STORE_VERSION:
            raise ValueError(
                f"Unsupported column-store version {manifest.get('version')!r} in {self.path}."
            )
        if manifest.get("complete") is not True:
            raise ValueError(f"Column store is incomplete: {self.path}")
        columns = manifest.get("columns")
        if not isinstance(columns, list):
            raise ValueError(f"Invalid column metadata in {self.path}.")
        self.columns = []
        self._files = {}
        expected_rows = None
        for entry in columns:
            name = entry.get("name")
            filename = entry.get("file")
            if not isinstance(name, str) or not isinstance(filename, str):
                raise ValueError(f"Invalid column entry in {self.path}.")
            if os.path.basename(filename) != filename:
                raise ValueError(f"Invalid column filename in {self.path}: {filename!r}")
            full_path = os.path.join(self.path, filename)
            if not os.path.isfile(full_path):
                raise ValueError(f"Missing column file in {self.path}: {filename}")
            array = np.load(full_path, mmap_mode="r", allow_pickle=False)
            try:
                rows = int(array.shape[0])
                if expected_rows is None:
                    expected_rows = rows
                elif rows != expected_rows:
                    raise ValueError(f"Column {name!r} has inconsistent row count.")
            finally:
                array._mmap.close()
            self.columns.append(name)
            self._files[name] = full_path
        if GROUP_MAP_KEY not in self._files:
            raise ValueError(f"Column store {self.path} has no {GROUP_MAP_KEY!r} column.")
        self.row_count = expected_rows or 0
        self.manifest = manifest

    @property
    def keys(self):
        return [name for name in self.columns if name != GROUP_MAP_KEY]

    def open_column(self, name):
        try:
            path = self._files[name]
        except KeyError:
            raise KeyError(f"Column '{name}' not found in {self.path}") from None
        return np.load(path, mmap_mode="r", allow_pickle=False)


def is_column_store(path):
    """Return ``True`` only for a path with a completed column-store manifest."""
    return os.path.isdir(os.fspath(path)) and os.path.isfile(
        os.path.join(os.fspath(path), MANIFEST_NAME)
    )


def completed_manifest(columns, source=None, source_type=None):
    """Build the stable, human-readable store manifest."""
    manifest = {
        "format": FORMAT_NAME,
        "version": COLUMN_STORE_VERSION,
        "complete": True,
        "columns": columns,
    }
    if source is not None:
        manifest["source"] = os.path.basename(os.fspath(source))
    if source_type is not None:
        manifest["source_type"] = source_type
    return manifest


def write_manifest(path, columns, source=None, source_type=None):
    manifest = completed_manifest(columns, source, source_type)
    destination = os.path.join(path, MANIFEST_NAME)
    with open(destination, "x", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")
