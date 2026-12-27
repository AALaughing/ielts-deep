"""Resolve database-relative Speaking media paths inside the data directory."""
from pathlib import Path


def resolve_data_asset(data_dir: str | Path, relative_path: str) -> Path | None:
    root = Path(data_dir).resolve()
    target = (root / relative_path).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    return target if target.is_file() else None
