"""Writes, or deletes, the test files the mock is told to."""

from __future__ import annotations

from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 1024 * 1024


def safe_path(root: Path, value: Any) -> Path | None:
    """Obtains a path inside the application, or None."""

    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value)
    try:
        resolved = path.resolve() if path.is_absolute() else (root / path).resolve()
        resolved.relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    return resolved


def write_files(root: Path, writes: list[Any]) -> list[dict[str, Any]]:
    """Writes files into the application folder, deleting those with no content."""

    results: list[dict[str, Any]] = []
    for write in writes:
        path = safe_path(root, getattr(write, "path", None))
        content = getattr(write, "content", None)
        if path is None:
            results.append({"path": getattr(write, "path", None), "error": "That path is outside the application."})
            continue
        if content is None:
            # Deleted, as the AI removes a file
            try:
                if path.is_file():
                    path.unlink()
                results.append({"path": path.relative_to(root.resolve()).as_posix(), "deleted": True})
            except OSError:
                results.append({"path": getattr(write, "path", None), "error": "The file could not be deleted."})
            continue
        if not isinstance(content, str):
            results.append({"path": getattr(write, "path", None), "error": "The content must be text."})
            continue
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES:
            results.append({"path": getattr(write, "path", None), "error": "That file is too large."})
            continue
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            results.append({"path": path.relative_to(root.resolve()).as_posix(), "written": True})
        except OSError:
            results.append({"path": getattr(write, "path", None), "error": "The file could not be written."})
    return results
