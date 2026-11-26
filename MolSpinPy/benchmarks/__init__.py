"""Tools for preparing benchmarks over MolSpin system variants."""

from .benchmark import (
    Benchmark,
    BenchmarkBase,
    BenchmarkCase,
    BenchmarkDeployment,
    BenchmarkSystem,
    SystemVariant,
)
from .cryptochrome4 import Cryptochrome4Benchmark
from .stochastic_schrodinger import (
    StochasticSchrodingerBenchmark,
    StochasticSchrodingerParameters,
)

__all__ = [
    "Benchmark",
    "BenchmarkBase",
    "BenchmarkCase",
    "BenchmarkDeployment",
    "BenchmarkSystem",
    "Cryptochrome4Benchmark",
    "DataMemoryBenchmark",
    "DataMemoryParameters",
    "SystemVariant",
    "StochasticSchrodingerBenchmark",
    "StochasticSchrodingerParameters",
]


def __getattr__(name):
    if name in ("DataMemoryBenchmark", "DataMemoryParameters"):
        from .data_memory import DataMemoryBenchmark, DataMemoryParameters

        return {
            "DataMemoryBenchmark": DataMemoryBenchmark,
            "DataMemoryParameters": DataMemoryParameters,
        }[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
