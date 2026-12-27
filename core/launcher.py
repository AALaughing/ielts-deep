"""Project/data-directory identity helpers and instance health probing."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def normalize_path(path: str | Path) -> str:
    """Resolve and normalize a path consistently per platform."""
    resolved = str(Path(path).resolve())
    return resolved.lower() if os.name == "nt" else resolved


def path_id(path: str | Path) -> str:
    """Return a short opaque SHA-256 identifier for a normalized filesystem path."""
    return hashlib.sha256(normalize_path(path).encode("utf-8")).hexdigest()[:16]


def connect_host_for(host: str) -> str:
    if host == "0.0.0.0":
        return "127.0.0.1"
    if host == "::":
        return "::1"
    return host


def health_url_for(host: str, port: int) -> str:
    connect_host = connect_host_for(host)
    if ":" in connect_host and not connect_host.startswith("["):
        connect_host = f"[{connect_host}]"
    return f"http://{connect_host}:{port}/api/health"


def _ensure_writable_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=path, prefix=".ielts-probe-", delete=True
    ) as probe:
        probe.write(b"ok")
        probe.flush()


def resolve_data_dir(
    data_dir_arg: str | None,
    default_fn: Callable[[], Path],
    *,
    project_root: Path | None = None,
) -> tuple[Path, str | None]:
    """Resolve and verify writability of the target data directory.

    Explicitly supplied --data-dir failures are never silently redirected to the
    personal default directory.
    """
    if data_dir_arg is not None and str(data_dir_arg).strip():
        explicit = Path(str(data_dir_arg).strip()).resolve()
        _ensure_writable_dir(explicit)
        return explicit, None

    preferred = Path(default_fn()).resolve()
    try:
        _ensure_writable_dir(preferred)
        return preferred, None
    except OSError as exc:
        fallback = ((project_root or PROJECT_ROOT) / "user-data").resolve()
        _ensure_writable_dir(fallback)
        note = f"无法写入默认数据目录：{preferred}（{exc}）\n改用项目内数据目录：{fallback}"
        return fallback, note


def probe_health(
    host: str,
    port: int,
    *,
    expected_version: str,
    expected_project_id: str,
    expected_data_id: str,
    timeout: float = 0.35,
) -> tuple[str, dict[str, Any] | None]:
    """Inspect a candidate local HTTP port for IELTS Local identity compatibility.

    Returns one of:
    - ("match", data): healthy, same version, same projectId and same dataId
    - ("legacy_ielts", data): healthy IELTS instance lacking projectId/dataId
    - ("same_data_incompatible", data): same dataId, mismatched version or projectId
    - ("other_ielts", data): valid IELTS instance for another data directory
    - ("none", None): dead port or non-IELTS service
    """
    url = health_url_for(host, port)
    try:
        with build_opener(ProxyHandler({})).open(url, timeout=timeout) as response:
            payload = json.load(response)
        if not isinstance(payload, dict) or not payload.get("ok"):
            return "none", None
        data = payload.get("data")
        if not isinstance(data, dict):
            return "none", None
        if data.get("status") != "ok" or not data.get("instanceId"):
            return "none", None

        proj = data.get("projectId")
        did = data.get("dataId")
        ver = data.get("version")
        if not proj or not did:
            return "legacy_ielts", data
        if did == expected_data_id:
            if ver == expected_version and proj == expected_project_id:
                return "match", data
            return "same_data_incompatible", data
        return "other_ielts", data
    except (OSError, URLError, ValueError, TypeError):
        return "none", None
