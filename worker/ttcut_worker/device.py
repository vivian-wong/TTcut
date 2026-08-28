from __future__ import annotations

from typing import Any

from .errors import DeviceError, WeightError


def import_torch() -> Any:
    try:
        import torch
    except ImportError as exc:
        raise WeightError("PyTorch is not installed.") from exc
    return torch


def _mps_smoke_test(torch: Any) -> bool:
    try:
        x = torch.ones((1, 3, 4, 4), device="mps")
        weight = torch.ones((1, 3, 3, 3), device="mps")
        torch.nn.functional.conv2d(x, weight)
        synchronize = getattr(getattr(torch, "mps", None), "synchronize", None)
        if synchronize:
            synchronize()
        return True
    except Exception:
        empty_cache = getattr(getattr(torch, "mps", None), "empty_cache", None)
        if empty_cache:
            empty_cache()
        return False


def resolve_device(requested: str) -> Any:
    torch = import_torch()
    mps = getattr(getattr(torch, "backends", None), "mps", None)
    mps_available = bool(mps and mps.is_built() and mps.is_available())
    if requested not in {"auto", "cuda", "mps", "cpu"}:
        raise DeviceError("Device must be auto, cuda, mps, or cpu.")
    if requested == "cuda" and not torch.cuda.is_available():
        raise DeviceError("CUDA was requested but is unavailable.")
    if requested == "mps":
        if not mps_available:
            raise DeviceError("Apple MPS was requested but is unavailable.")
        if not _mps_smoke_test(torch):
            raise DeviceError("Apple MPS was requested but failed its device self-test.")
        return torch.device("mps")
    if requested == "auto":
        if torch.cuda.is_available():
            requested = "cuda"
        elif mps_available and _mps_smoke_test(torch):
            requested = "mps"
        else:
            requested = "cpu"
    return torch.device(requested)
