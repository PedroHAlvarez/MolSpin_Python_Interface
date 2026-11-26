"""Reading, converting and lazily accessing MolSpin result data."""

from .collection import (
    DataCollection,
    DataPoint,
    DataPointCollection,
    DataView,
    GroupView,
    LazyColumnMap,
    Row,
)
from .reader import (
    combine_files,
    convert_dat_to_column_store,
    convert_dat_to_npz,
    convert_files,
    convert_npz_to_column_store,
    convert_series,
    read_dat,
    tail_line,
    write_npz,
)
from .column_store import COLUMN_STORE_VERSION, ColumnStore
from .memory import DEFAULT_MAX_CACHE_BYTES, DEFAULT_MAX_OPEN_FILES, MemoryPolicy
from .parallel import map_files_bounded
from .remote import enroll_ssh_key, fetch_dat_as_npz
from .stats import ExponentiallyWeightedMovingAverage

__all__ = [
    "DataCollection",
    "DEFAULT_MAX_CACHE_BYTES",
    "DEFAULT_MAX_OPEN_FILES",
    "DataPoint",
    "DataPointCollection",
    "DataView",
    "GroupView",
    "LazyColumnMap",
    "Row",
    "COLUMN_STORE_VERSION",
    "ColumnStore",
    "MemoryPolicy",
    "convert_dat_to_column_store",
    "combine_files",
    "convert_dat_to_npz",
    "convert_files",
    "convert_npz_to_column_store",
    "convert_series",
    "read_dat",
    "tail_line",
    "write_npz",
    "map_files_bounded",
    "enroll_ssh_key",
    "fetch_dat_as_npz",
    "ExponentiallyWeightedMovingAverage",
]
