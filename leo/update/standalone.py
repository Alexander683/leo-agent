"""Self-update for standalone (archive) installs: download, swap, restart.

A standalone install is the tree install.sh/install.ps1 lays down when git is
absent: source files plus ``.venv`` in one directory, no ``.git``. It cannot
fast-forward, but it can do the same job the installer re-run does, with the
updater's guard semantics: check the latest release, download its source
archive, verify it really is LEO at the promised version, snapshot the
database, swap code while preserving operator state (``.venv``, ``.leo``,
``leo.yaml``), reinstall dependencies when they moved, then restart with a
receipt. A failed swap restores the previous tree from a sibling backup.

Network and process effects are injectable so tests never touch GitHub.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .lock import LockHeld, UpdateLock, lock_path
from .progress import stage
from .receipt import ReceiptStore, utcnow
from .snapshot import KEEP_DEFAULT, snapshot_database

RELEASES_API = "https://api.github.com/repos/shoaibyazdani/leo-agent/releases/latest"
ARCHIVE_URL = "https://github.com/shoaibyazdani/leo-agent/archive/refs/tags/{tag}.tar.gz"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
# Operator state that a code swap must never overwrite or delete.
PRESERVE = frozenset({".venv", ".leo", ".git", "leo.yaml", ".env"})
_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


@dataclass
class StandaloneReport:
    ok: bool
    updated: bool
    message: str
    data: dict[str, Any] = field(default_factory=dict)


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = _VERSION_RE.match(str(text or "").strip())
    return tuple(int(part) for part in match.groups()) if match else None  # type: ignore[return-value]


def is_standalone_source(root: Path) -> bool:
    """True for an archive install tree (not a frozen desktop bundle)."""
    root = Path(root)
    return (
        not (root / ".git").exists()
        and (root / "pyproject.toml").is_file()
        and (root / "leo" / "__init__.py").is_file()
    )


def _fetch_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                                    "User-Agent": "leo-agent-updater"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed URL
        return json.loads(response.read(1024 * 1024).decode("utf-8"))


def _fetch_bytes(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "leo-agent-updater"})
    with urllib.request.urlopen(request, timeout=180) as response:  # noqa: S310 - fixed host
        data = response.read(MAX_ARCHIVE_BYTES + 1)
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ValueError("release archive is larger than the updater accepts")
    return data


def latest_release(fetch_json: Callable[[str], dict[str, Any]] = _fetch_json) -> tuple[str, str]:
    """(tag, version) of the newest published release."""
    payload = fetch_json(RELEASES_API)
    tag = str(payload.get("tag_name") or "").strip()
    if parse_version(tag) is None:
        raise ValueError(f"latest release has no usable version tag ({tag!r})")
    return tag, tag.lstrip("v")


def check_standalone(
    *, current_version: str,
    fetch_json: Callable[[str], dict[str, Any]] = _fetch_json,
) -> StandaloneReport:
    try:
        tag, version = latest_release(fetch_json)
    except Exception as exc:  # noqa: BLE001 - report, never raise into chat
        return StandaloneReport(False, False, f"Update check failed: {exc}",
                                {"updated": False, "install_kind": "standalone"})
    current, latest = parse_version(current_version), parse_version(version)
    data = {"updated": False, "install_kind": "standalone", "current_version": current_version,
            "latest_version": version, "tag": tag}
    if current is not None and latest is not None and latest <= current:
        return StandaloneReport(True, False,
                                f"Already up to date (LEO {current_version}, latest release {version}).",
                                data)
    return StandaloneReport(
        True, False,
        f"LEO {version} is available (you run {current_version}). "
        "Send /update apply to install and restart.",
        {**data, "behind": 1},
    )


def _archive_root(archive: bytes, dest: Path) -> Path:
    """Extract a GitHub source tarball safely; return its single root dir."""
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        members = tar.getmembers()
        for member in members:
            parts = Path(member.name).parts
            if member.name.startswith(("/", "\\")) or ".." in parts:
                raise ValueError(f"unsafe path in release archive: {member.name!r}")
            if member.issym() or member.islnk():
                raise ValueError(f"link in release archive: {member.name!r}")
        tar.extractall(dest, filter="data")
    roots = [child for child in dest.iterdir() if child.is_dir()]
    if len(roots) != 1:
        raise ValueError("release archive does not contain a single source tree")
    return roots[0]


def _tree_version(root: Path) -> str | None:
    try:
        text = (root / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return None
    if 'name = "leo-agent-os"' not in text:
        return None
    match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else None


def _swap(root: Path, new_tree: Path, backup: Path) -> None:
    """Replace code in ``root`` with ``new_tree``, preserving operator state.

    The previous code (minus preserved state) is moved to ``backup`` first, so
    any failure mid-swap can put it back exactly.
    """
    backup.mkdir(parents=True)
    moved: list[str] = []
    try:
        for child in sorted(root.iterdir()):
            if child.name in PRESERVE:
                continue
            shutil.move(str(child), str(backup / child.name))
            moved.append(child.name)
        for child in sorted(new_tree.iterdir()):
            if child.name in PRESERVE:
                continue
            target = root / child.name
            if child.is_dir():
                shutil.copytree(child, target)
            else:
                shutil.copy2(child, target)
    except Exception:
        # Roll back: drop partial new code, restore every moved entry.
        for child in list(root.iterdir()):
            if child.name in PRESERVE:
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()
        for name in moved:
            shutil.move(str(backup / name), str(root / name))
        raise


def apply_standalone(
    *,
    root: Path,
    home: Path,
    current_version: str,
    db_path: Path | None,
    restart: Callable[[], bool],
    install_deps: Callable[[Path], tuple[bool, str]],
    no_snapshot: bool = False,
    snapshot_keep: int = KEEP_DEFAULT,
    snapshot_compress: bool = False,
    fetch_json: Callable[[str], dict[str, Any]] = _fetch_json,
    fetch_bytes: Callable[[str], bytes] = _fetch_bytes,
) -> StandaloneReport:
    """Download the latest release archive and swap it into ``root``."""
    root, home = Path(root), Path(home)
    if not is_standalone_source(root):
        return StandaloneReport(
            False, False,
            f"Update refused: {root} is not a standalone LEO source install. "
            "Install the new release from "
            "https://github.com/shoaibyazdani/leo-agent/releases/latest",
            {"updated": False, "install_kind": "standalone"},
        )
    lock = UpdateLock(lock_path(root, home))
    try:
        lock.acquire()
    except LockHeld as exc:
        return StandaloneReport(False, False, f"Update refused: {exc}.",
                                {"updated": False, "locked": True})
    try:
        return _apply_locked(
            root=root, home=home, current_version=current_version, db_path=db_path,
            restart=restart, install_deps=install_deps, no_snapshot=no_snapshot,
            snapshot_keep=snapshot_keep, snapshot_compress=snapshot_compress,
            fetch_json=fetch_json, fetch_bytes=fetch_bytes,
        )
    finally:
        lock.release()


def _apply_locked(**kw: Any) -> StandaloneReport:
    root, home = kw["root"], kw["home"]
    now = utcnow()
    stage("check")
    try:
        tag, version = latest_release(kw["fetch_json"])
    except Exception as exc:  # noqa: BLE001
        return StandaloneReport(False, False, f"Update check failed: {exc}. Nothing was changed.",
                                {"updated": False, "install_kind": "standalone"})
    current, latest = parse_version(kw["current_version"]), parse_version(version)
    if current is not None and latest is not None and latest <= current:
        return StandaloneReport(
            True, False,
            f"Already up to date (LEO {kw['current_version']}, latest release {version}).",
            {"updated": False, "install_kind": "standalone", "latest_version": version},
        )

    store = ReceiptStore(home)
    receipt = store.create(branch="standalone", from_commit=kw["current_version"],
                           to_commit=tag, now=now)
    receipt.update(install_kind="standalone", from_version=kw["current_version"],
                   to_version=version, tag=tag)
    base: dict[str, Any] = {"updated": False, "install_kind": "standalone",
                            "receipt_id": receipt.id, "receipt": str(receipt.path),
                            "from_version": kw["current_version"], "to_version": version}

    stage("fetch")
    try:
        archive = kw["fetch_bytes"](ARCHIVE_URL.format(tag=tag))
        with tempfile.TemporaryDirectory(prefix="leo-update-") as tmp:
            new_tree = _archive_root(archive, Path(tmp))
            tree_version = _tree_version(new_tree)
            if tree_version != version:
                raise ValueError(
                    f"archive is LEO {tree_version!r}, not the promised {version}")
            receipt.step("guard", "ok", f"verified release archive {tag}", now=now)

            deps_moved = any(
                not (root / name).exists()
                or (root / name).read_bytes() != (new_tree / name).read_bytes()
                for name in ("pyproject.toml", "uv.lock")
                if (new_tree / name).exists()
            )

            snapshot_path: Path | None = None
            if kw["no_snapshot"]:
                receipt.step("snapshot", "skipped", "explicit --no-snapshot", now=now)
            else:
                stage("snapshot")
                result = snapshot_database(
                    kw["db_path"], home, kw["current_version"], now=now,
                    keep=kw["snapshot_keep"], compress=kw["snapshot_compress"],
                )
                if not result.ok:
                    receipt.step("snapshot", "failed", result.reason, now=now)
                    receipt.finish("failed", now=now)
                    return StandaloneReport(
                        False, False,
                        f"Update stopped: could not snapshot the database ({result.reason}). "
                        "Nothing was changed.",
                        {**base, "snapshot_error": result.reason},
                    )
                snapshot_path = result.path
                receipt.step("snapshot", "ok", f"{result.path.name} ({result.size} bytes)", now=now)
            base["snapshot"] = str(snapshot_path) if snapshot_path else None

            stage("merge")
            backup = home / "update-backups" / f"{receipt.id}-pre-{version}"
            backup.parent.mkdir(parents=True, exist_ok=True)
            try:
                _swap(root, new_tree, backup)
            except Exception as exc:  # noqa: BLE001 - swap already rolled back
                receipt.step("merge", "failed", str(exc)[:300], now=now)
                receipt.finish("failed", now=now)
                return StandaloneReport(
                    False, False,
                    f"Update stopped while swapping code ({exc}). "
                    "The previous install was restored; nothing was restarted.",
                    base,
                )
            receipt.update(backup_dir=str(backup))
            receipt.step("merge", "ok", f"swapped in LEO {version}; previous code at {backup}",
                         now=now)
    except Exception as exc:  # noqa: BLE001
        receipt.step("guard", "failed", str(exc)[:300], now=now)
        receipt.finish("failed", now=now)
        return StandaloneReport(
            False, False,
            f"Update stopped: {exc}. Nothing was changed.",
            base,
        )

    if deps_moved:
        stage("deps")
        deps_ok, detail = kw["install_deps"](root)
        receipt.update(deps_ok=deps_ok)
        receipt.step("deps", "ok" if deps_ok else "failed", detail, now=now)
        if not deps_ok:
            receipt.finish("failed", now=now)
            return StandaloneReport(
                False, True,
                f"LEO {version} code is in place, but dependency install FAILED ({detail}). "
                "LEO was NOT restarted. Previous code is kept at "
                f"{base.get('backup_dir') or 'the update backup directory'}.",
                {**base, "updated": True, "deps_ok": False, "restarted": False},
            )
    else:
        receipt.step("deps", "skipped", "dependencies unchanged", now=now)

    stage("restart")
    restarted = bool(kw["restart"]())
    receipt.update(restarted=restarted, verified=False)
    receipt.step("restart", "scheduled" if restarted else "failed",
                 "standalone restart" if restarted else "could not schedule restart", now=now)
    receipt.finish("success", now=now, verified=False)
    if restarted:
        message = (f"Updated LEO {kw['current_version']} → {version}. "
                   "♻️ Restarting LEO to load the new version.")
    else:
        message = (f"Updated LEO {kw['current_version']} → {version}. "
                   "New code is on disk; send /restart to load it.")
    return StandaloneReport(True, True, message,
                            {**base, "updated": True, "restarted": restarted,
                             "verified": False, "backup_dir": str(backup)})
