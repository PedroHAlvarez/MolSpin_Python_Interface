from ..BulkAction import BulkAction
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence
import numpy as np
from scipy.spatial.transform import Rotation
from scipy.stats import qmc
import re
from enum import Enum
from fnmatch import fnmatch

from MolSpinPy.maths.tensor import Tensor, Isotropic, Anisotropic, Matrix
from MolSpinPy.maths.vector import Vector as MathVector
from MolSpinPy.maths.list import List as MathList 

class PowderAverageMode(str, Enum):
    MOLECULE = "molecule"
    FIELD = "field"

def sample_s03_halton_xyz(
        n_steps: int,
        start_index: int = 0,
        seed: Optional[int] = 42,
        include_minus_one_baseline: bool = True
) -> List[Optional[np.ndarray]]:
    if n_steps < 0:
        raise ValueError("n_steps must be >= 0")
    indices = [start_index + step for step in range(n_steps)]
    if any(idx < -1 or (idx == -1 and not include_minus_one_baseline) for idx in indices):
        raise ValueError("Orientation index out of range")
    positive_indices = [idx for idx in indices if idx >= 0]
    sampled_map: Dict[int, np.ndarray] = {}

    if positive_indices:
        min_offset = min(positive_indices)
        max_offset = max(positive_indices)
        batch_size = max_offset - min_offset + 1
        sampler = qmc.Halton(d=3, scramble=True, seed=seed)
        if min_offset > 0:
            sampler.fast_forward(min_offset)
        u = sampler.random(n=batch_size)
        alphas = 2.0 * np.pi * u[:, 0]
        betas = np.arccos(1.0 - 2.0 * u[:, 1])
        gammas = 2.0 * np.pi * u[:, 2]
        eulers = np.column_stack((alphas, betas, gammas))
        for offset in positive_indices:
            sampled_map[offset] = eulers[offset - min_offset]
    return [None if idx == -1 else sampled_map[idx] for idx in indices]

def _tensor6_to_mat3(vals6: np.ndarray) -> np.ndarray:
    """Unpack 6 independent symmetric tensor components [xx, yy, zz, xy, xz, yz] into 3x3."""
    xx, yy, zz, xy, xz, yz = np.asarray(vals6, dtype=float).reshape(6)
    return np.array(
        [
            [xx, xy, xz],
            [xy, yy, yz],
            [xz, yz, zz],
        ],
        dtype=float,
    )

def _mat3_to_tensor6(mat: np.ndarray) -> np.ndarray:
    """Pack a 3x3 matrix into symmetric [xx, yy, zz, xy, xz, yz] components."""
    arr = np.asarray(mat, dtype=float).reshape(3, 3)
    sym = 0.5 * (arr + arr.T)
    return np.array(
        [
            sym[0, 0],
            sym[1, 1],
            sym[2, 2],
            sym[0, 1],
            sym[0, 2],
            sym[1, 2],
        ],
        dtype=float,
    )

def _to_vec3(val: Any) -> Optional[np.ndarray]:
    if isinstance(val, MathVector):
        arr = np.asarray(val.value, dtype=float).reshape(-1)
    elif isinstance(val, MathList):
        arr = np.asarray(val.value, dtype=float).reshape(-1)
    elif isinstance(val, str):
        parts = [float(x) for x in re.split(r"[\s,;]+", val.strip().strip('"')) if x]
        arr = np.asarray(parts, dtype=float)
    elif isinstance(val, (np.ndarray, list, tuple)):
        arr = np.asarray(val, dtype=float).reshape(-1)
    else:
        return None
    return arr if arr.size == 3 else None

def _from_vec3_like(vec: np.ndarray, template: Any) -> Any:
    if isinstance(template, MathVector):
        out = MathVector("")
        out._values = np.asarray(vec, dtype=float)
        return out
    if isinstance(template, MathList):
        return MathList.from_numpy(vec)
    if isinstance(template, str):
        return f"{vec[0]:.12g} {vec[1]:.12g} {vec[2]:.12g}"
    if isinstance(template, list):
        return [float(x) for x in vec]
    if isinstance(template, tuple):
        return tuple(float(x) for x in vec)
    return np.asarray(vec, dtype=float)


def _to_mat3(val: Any) -> Optional[np.ndarray]:
    if isinstance(val, Isotropic):
        return np.eye(3, dtype=float) * float(val.values)
    if isinstance(val, Anisotropic):
        return np.diag(np.asarray(val.values, dtype=float))
    if isinstance(val, Matrix):
        return np.asarray(val.values, dtype=float)
    if isinstance(val, MathList):
        arr = np.asarray(val.value, dtype=float).reshape(-1)
        return _tensor6_to_mat3(arr) if arr.size == 6 else None
    if isinstance(val, (np.ndarray, list, tuple)):
        arr = np.asarray(val, dtype=float)
        if arr.ndim == 1 and arr.size == 6:
            return _tensor6_to_mat3(arr)
        if arr.shape == (3, 3):
            return arr
        if arr.ndim == 1 and arr.size == 3:
            return np.diag(arr)
        return None
    if isinstance(val, str):
        s = val.strip().strip('"').strip("'")
        named = re.fullmatch(
            r"(isotropic|anisotropic|matrix)\(\s*(.*?)\s*\)",
            s,
            re.I,
        )
        tensor_type = named.group(1).lower() if named else None
        body = named.group(2).strip().strip('"').strip("'") if named else s
        nums = [float(x) for x in re.split(r"[\s,;]+", body) if x]
        if tensor_type == "isotropic" and len(nums) == 1:
            return np.eye(3, dtype=float) * nums[0]
        if tensor_type == "anisotropic" and len(nums) == 3:
            return np.diag(nums)
        if ";" in body:
            rows = [
                [float(x) for x in re.split(r"[\s,]+", r.strip()) if x]
                for r in body.split(";")
                if r.strip()
            ]
            if len(rows) == 3 and all(len(r) == 3 for r in rows):
                return np.asarray(rows, dtype=float)
        if len(nums) == 6:
            return _tensor6_to_mat3(np.asarray(nums, dtype=float))
    return None


def _from_mat3_like(mat: np.ndarray, template: Any) -> Any:
    arr = np.asarray(mat, dtype=float).reshape(3, 3)
    if isinstance(template, MathList):
        return MathList.from_numpy(_mat3_to_tensor6(arr))
    if isinstance(template, list):
        if len(template) == 6:
            return [float(x) for x in _mat3_to_tensor6(arr)]
        return [[float(x) for x in row] for row in arr]
    if isinstance(template, tuple):
        if len(template) == 6:
            return tuple(float(x) for x in _mat3_to_tensor6(arr))
        return tuple(tuple(float(x) for x in row) for row in arr)
    if isinstance(template, np.ndarray) and template.shape == (6,):
        return _mat3_to_tensor6(arr)
    body = "; ".join(", ".join(f"{x:.12g}" for x in row) for row in arr)
    if isinstance(template, Tensor):
        return Matrix(body)
    if isinstance(template, str):
        return Matrix(body)
    return arr


def _rotate_vector(val: Any, euler_zyz: Optional[np.ndarray], frame: str = "active") -> Any:
    if euler_zyz is None:
        return val
    rot = Rotation.from_euler("ZYZ", euler_zyz, degrees=False).as_matrix()
    mat = rot if frame == "active" else rot.T
    vec = _to_vec3(val)
    if vec is None:
        raise ValueError(f"Cannot parse 3D vector from {val!r}")
    return _from_vec3_like(mat @ vec, val)


def _rotate_tensor(val: Any, euler_zyz: Optional[np.ndarray], frame: str = "active") -> Any:
    if euler_zyz is None:
        return val
    rot = Rotation.from_euler("ZYZ", euler_zyz, degrees=False).as_matrix()
    mat = rot if frame == "active" else rot.T
    tens = _to_mat3(val)
    if tens is None:
        raise ValueError(f"Cannot parse 3x3 tensor from {val!r}")
    return _from_mat3_like(mat @ tens @ mat.T, val)


class PowderAverage(BulkAction):
    def __init__(
        self,
        model: Dict[str, Any],
        n_steps: int,
        mode: PowderAverageMode = PowderAverageMode.MOLECULE,
        start_index: int = 0,
        seed: Optional[int] = 42,
        include_minus_one_baseline: bool = True,
        frame: str = "active",
        include_isotropic_tensors: bool = True,
        interaction_types: Optional[Iterable[str]] = None,
        include_paths: Optional[Sequence[str]] = None,
        exclude_paths: Optional[Sequence[str]] = None,
    ):
        self.mode = PowderAverageMode(mode.lower()) if isinstance(mode, str) else mode
        if frame not in {"active", "passive"}:
            raise ValueError("frame must be either 'active' or 'passive'")
        self.frame = frame
        self.include_isotropic_tensors = include_isotropic_tensors
        self.interaction_types = {t.lower() for t in interaction_types} if interaction_types else None
        self.include_paths = list(include_paths) if include_paths else None
        self.exclude_paths = list(exclude_paths) if exclude_paths else None

        orientations = sample_s03_halton_xyz(
            n_steps=n_steps,
            start_index=start_index,
            seed=seed,
            include_minus_one_baseline=include_minus_one_baseline
        )

        transforms = self._discover_transforms(model)
        super().__init__(model=model, path_transforms=transforms, step_values=orientations)

    def _allowed(self, path: str) -> bool:
        if self.include_paths and not any(path == p or fnmatch(path, p) for p in self.include_paths):
            return False
        if self.exclude_paths and any(path == p or fnmatch(path, p) for p in self.exclude_paths):
            return False
        return True

    @staticmethod
    def _is_isotropic(val: Any) -> bool:
        if isinstance(val, Isotropic):
            return True
        if isinstance(val, str):
            return bool(re.fullmatch(r"\s*isotropic\([^)]+\)\s*", val, re.I))
        if isinstance(val, Matrix):
            arr = np.asarray(val.values, dtype=float)
            return np.allclose(arr, np.eye(3) * np.trace(arr) / 3)
        return False

    @staticmethod
    def _is_ac_or_pulse_interaction(inter_name: str, inter_cfg: Dict[str, Any]) -> bool:
        """Return True if the interaction looks like an AC field, MW/RF pulse, or time-dependent drive."""
        name_l = inter_name.lower()
        itype_l = str(inter_cfg.get("type", "")).lower()

        named_drives = ("pulse", "drive", "pump", "acfield")
        if (
            any(k in name_l or k in itype_l for k in named_drives)
            or name_l in {"mw", "rf", "ac"}
            or itype_l in {"mw", "rf", "ac"}
            or name_l.startswith(("mw_", "rf_", "ac_"))
            or name_l.endswith(("_mw", "_rf", "_ac"))
        ):
            return True

        if inter_cfg.get("time_dependent") is True or inter_cfg.get("ac") is True:
            return True
        if str(inter_cfg.get("tensortype", "")).lower() in {
            "ac", "pulse", "monochromatic", "broadband",
        }:
            return True
        if "frequency" in inter_cfg and inter_cfg["frequency"] not in (None, 0, 0.0):
            try:
                return float(inter_cfg["frequency"]) != 0.0
            except (TypeError, ValueError):
                return True

        return False

    def _should_rotate(
        self,
        path: str,
        inter_name: str,
        inter_cfg: Dict[str, Any],
        val: Any,
        check_isotropic: bool = False,
    ) -> bool:
        if inter_cfg.get("enabled") is False:
            return False
        if self.interaction_types and str(inter_cfg.get("type", "")).lower() not in self.interaction_types:
            return False
        if self._is_ac_or_pulse_interaction(inter_name, inter_cfg):
            return False
        if not self._allowed(path):
            return False
        if check_isotropic and not self.include_isotropic_tensors and self._is_isotropic(val):
            return False
        return True


    def _discover_transforms(self, model: Dict[str, Any]) -> Dict[str, Callable[[Any, Any], Any]]:
        transforms: Dict[str, Callable[[Any, Any], Any]] = {}
        systems = model.get("spinsystems", {})
        if not isinstance(systems, dict):
            return transforms
        for sys_name, sys_cfg in systems.items():
            if not isinstance(sys_cfg, dict):
                continue

            if self.mode == PowderAverageMode.MOLECULE:
                spins = sys_cfg.get("spins", {})
                if isinstance(spins, dict):
                    for spin_group, spin_entries in spins.items():
                        if not isinstance(spin_entries, dict):
                            continue
                        for spin_name, spin_cfg in spin_entries.items():
                            if not isinstance(spin_cfg, dict) or "tensor" not in spin_cfg:
                                continue
                            path = f"spinsystems.{sys_name}.spins.{spin_group}.{spin_name}.tensor"
                            if (
                                self._should_rotate(
                                    path, spin_name, spin_cfg, spin_cfg["tensor"],
                                    check_isotropic=True,
                                )
                                and _to_mat3(spin_cfg["tensor"]) is not None
                            ):
                                transforms[path] = (
                                    lambda v, ang, fr=self.frame:
                                    _rotate_tensor(v, ang, frame=fr)
                                )

            interactions = sys_cfg.get("interactions", {})
            if not isinstance(interactions, dict):
                continue

            for inter_name, inter_cfg in interactions.items():
                if not isinstance(inter_cfg, dict):
                    continue
                itype = str(inter_cfg.get("type", "")).lower()

                if self.mode == PowderAverageMode.FIELD and "field" in inter_cfg:
                    path = f"spinsystems.{sys_name}.interactions.{inter_name}.field"
                    if (
                        self._should_rotate(path, inter_name, inter_cfg, inter_cfg["field"])
                        and _to_vec3(inter_cfg["field"]) is not None
                    ):
                        transforms[path] = lambda v, ang, fr=self.frame: _rotate_vector(v, ang, frame=fr)

                elif self.mode == PowderAverageMode.MOLECULE:
                    if "tensor" in inter_cfg:
                        path = f"spinsystems.{sys_name}.interactions.{inter_name}.tensor"
                        if (
                            self._should_rotate(path, inter_name, inter_cfg, inter_cfg["tensor"], check_isotropic=True)
                            and _to_mat3(inter_cfg["tensor"]) is not None
                        ):
                            transforms[path] = lambda v, ang, fr=self.frame: _rotate_tensor(v, ang, frame=fr)

                    if itype == "strain":
                        for strain_key in ("E", "D", "e", "d"):
                            if strain_key in inter_cfg and _to_mat3(inter_cfg[strain_key]) is not None:
                                path = f"spinsystems.{sys_name}.interactions.{inter_name}.{strain_key}"
                                if self._should_rotate(
                                    path, inter_name, inter_cfg, inter_cfg[strain_key],
                                    check_isotropic=True,
                                ):
                                    transforms[path] = lambda v, ang, fr=self.frame: _rotate_tensor(v, ang, frame=fr)

        return transforms
            
