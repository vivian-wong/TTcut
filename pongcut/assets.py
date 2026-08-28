from __future__ import annotations

import hashlib
import os
from pathlib import Path


EXPECTED_MODELS = {
    "blurball_best.pt": {
        "size": 6_156_034,
        "sha256": "3545206c7155194ea654899d33579c88c9fd8e82c632cbdbae3b0c0ec3f2985f",
    },
}


def _candidate_directories() -> tuple[Path, ...]:
    package_root = Path(__file__).resolve().parents[1]
    configured = os.environ.get("TTCUT_BLURBALL_WEIGHTS")
    configured_directory = Path(configured).expanduser().parent if configured else None
    candidates = (
        configured_directory,
        Path.cwd() / "models",
        package_root / "models",
        Path.home() / ".ttcut" / "models",
    )
    return tuple(dict.fromkeys(
        candidate.resolve() for candidate in candidates if candidate is not None
    ))


def locate_models() -> Path:
    configured = os.environ.get("TTCUT_BLURBALL_WEIGHTS")
    if configured:
        configured_path = Path(configured).expanduser()
        if configured_path.is_file():
            return configured_path.parent.resolve()
    for directory in _candidate_directories():
        if all((directory / name).is_file() for name in EXPECTED_MODELS):
            return directory
    searched = ", ".join(str(path) for path in _candidate_directories())
    raise FileNotFoundError(
        "PongCut model file is missing. Put blurball_best.pt in a models "
        f"directory. Searched: {searched}",
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_models(directory: Path | None = None) -> dict[str, Path]:
    directory = (directory or locate_models()).resolve()
    paths: dict[str, Path] = {}
    for filename, expected in EXPECTED_MODELS.items():
        path = directory / filename
        if not path.is_file():
            raise FileNotFoundError(f"Missing model file: {path}")
        if path.stat().st_size != expected["size"]:
            raise ValueError(
                f"Model size does not match for {path.name}: "
                f"expected {expected['size']} bytes.",
            )
        if _sha256(path) != expected["sha256"]:
            raise ValueError(f"Model SHA-256 does not match for {path.name}.")
        paths[filename] = path
    return paths
