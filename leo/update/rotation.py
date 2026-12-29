"""Standalone rotation logic, also bundled into the detached update verifier."""

import logging
import re
from datetime import datetime
from pathlib import Path

_log = logging.getLogger("leo.update.snapshot")


def _sidecars(path: Path) -> bool:
    return any(Path(str(path) + ext).exists() for ext in ("-wal", "-shm", "-journal"))


_AUTO = re.compile(r"(\d{8}T\d{6}Z)_[a-fA-F0-9]{7,12}(?:-\d+)?\.db(?:\.gz)?")


def _marker(path: Path) -> Path:
    return path.with_name(path.name + ".leo-owner")


def _identity(path: Path) -> str:
    stat = path.stat()
    return f"{path.name}:{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}"


def _managed(path: Path) -> bool:
    marker = _marker(path)
    try:
        return (not path.is_symlink() and path.is_file() and not marker.is_symlink()
                and marker.is_file() and marker.stat().st_size < 512
                and marker.read_bytes() == _identity(path).encode("ascii"))
    except OSError:
        return False


def _prune(directory: Path, keep: int, current: Path | None = None) -> list[str]:
    """Only rotate updater-owned names. Never remove the newest or protected rollback."""
    if type(keep) is not int or keep < 1:
        return []
    if current is not None and (
        current.parent != directory or not _AUTO.fullmatch(current.name)
        or not _managed(current) or _sidecars(current)
    ):
        return []
    removed = []
    try:
        candidates = []
        for path in directory.iterdir():
            match = _AUTO.fullmatch(path.name)
            if match and not path.is_symlink() and path.is_file():
                try:
                    datetime.strptime(match[1], "%Y%m%dT%H%M%SZ")
                except ValueError:
                    continue
                if not _sidecars(path) and _managed(path):
                    suffix = path.name.split(".")[0].partition("-")[2]
                    candidates.append((match[1], path.stat().st_mtime_ns, int(suffix or 0), path))
    except OSError:
        return []
    ranked = sorted(candidates, reverse=True)
    if not ranked:
        return []
    newest = ranked[0][3]
    if current is None:
        protected = newest
        stale_items = ranked[keep:]
    else:
        protected = current
        others = [item for item in ranked if item[3] != current]
        stale_items = [item for item in others[keep - 1:] if item[3] != newest]
    for _, _, _, stale in stale_items:
        try:
            if not _managed(protected) or _sidecars(protected):
                break
            if stale == newest:
                continue
            if not _sidecars(stale) and _managed(stale):
                stale.unlink()
                _log.info("Pruned updater snapshot %s", stale.name)
                removed.append(stale.name)
                _marker(stale).unlink(missing_ok=True)
        except OSError as exc:
            _log.warning("Could not prune %s: %s", stale, exc)
    return removed
