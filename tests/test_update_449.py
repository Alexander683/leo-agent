"""Issue #449: standalone self-update, NL routing, cheaper snapshots."""
from __future__ import annotations

import io
import sqlite3
import tarfile
from pathlib import Path

from leo.update.intent import routed_command, update_intent
from leo.update.manager import snapshot_needed
from leo.update.snapshot import snapshot_database
from leo.update.standalone import apply_standalone, check_standalone, is_standalone_source


def _tree(root: Path, version: str, extra: str = "") -> Path:
    (root / "leo").mkdir(parents=True, exist_ok=True)
    (root / "leo" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "leo-agent-os"\nversion = "{version}"\n{extra}')
    return root


def _archive(version: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, body in (
            (f"leo-agent-{version}/pyproject.toml",
             f'[project]\nname = "leo-agent-os"\nversion = "{version}"\n'),
            (f"leo-agent-{version}/leo/__init__.py", f'__version__ = "{version}"\n'),
            (f"leo-agent-{version}/leo/new.py", "VALUE = 2\n"),
        ):
            info = tarfile.TarInfo(name)
            data = body.encode()
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_intent_routes_clear_requests_only():
    assert routed_command("update yourself") == "/update apply"
    assert routed_command("please upgrade LEO") == "/update apply"
    assert routed_command("check for updates") == "/update check"
    assert update_intent("update the document") is None
    assert update_intent("how do I update yourself?") is None
    assert update_intent("/update apply") is None


def test_snapshot_policy_auto():
    assert snapshot_needed("auto", ("leo/core/app.py",), False) is False
    assert snapshot_needed("auto", ("leo/db.py",), False) is True
    assert snapshot_needed("auto", ("leo/core/app.py",), True) is True
    assert snapshot_needed("always", (), False) is True
    assert snapshot_needed("never", ("leo/db.py",), True) is False


def test_snapshot_vacuum_into_copy_is_readable(tmp_path):
    db = tmp_path / "leo.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE t (v TEXT)")
        conn.execute("INSERT INTO t VALUES ('kept')")
    result = snapshot_database(db, tmp_path / "home", "abc123")
    assert result.ok, result.reason
    with sqlite3.connect(result.path) as conn:
        assert conn.execute("SELECT v FROM t").fetchone() == ("kept",)


def test_standalone_check_and_apply_swaps_preserving_state(tmp_path):
    root = _tree(tmp_path / "install", "0.1.3")
    (root / ".venv").mkdir()
    (root / "leo.yaml").write_text("mine: true\n")
    (root / "old.py").write_text("old\n")
    db = tmp_path / "leo.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE t (v TEXT)")
    fetch_json = lambda url: {"tag_name": "v0.1.4"}  # noqa: E731
    check = check_standalone(current_version="0.1.3", fetch_json=fetch_json)
    assert check.ok and "0.1.4" in check.message
    assert is_standalone_source(root)

    restarted = []
    report = apply_standalone(
        root=root, home=tmp_path / "home", current_version="0.1.3", db_path=db,
        restart=lambda: restarted.append(True) or True,
        install_deps=lambda r: (True, "deps ok"),
        fetch_json=fetch_json, fetch_bytes=lambda url: _archive("0.1.4"),
    )
    assert report.ok and report.updated, report.message
    assert restarted == [True]
    assert (root / "leo" / "new.py").exists()
    assert not (root / "old.py").exists()
    assert (root / "leo.yaml").read_text() == "mine: true\n"
    assert (root / ".venv").is_dir()
    assert Path(report.data["backup_dir"], "old.py").exists()
    assert "0.1.4" in report.message


def test_standalone_apply_refuses_wrong_archive(tmp_path):
    root = _tree(tmp_path / "install", "0.1.3")
    report = apply_standalone(
        root=root, home=tmp_path / "home", current_version="0.1.3", db_path=None,
        restart=lambda: True, install_deps=lambda r: (True, "ok"), no_snapshot=True,
        fetch_json=lambda url: {"tag_name": "v0.1.4"},
        fetch_bytes=lambda url: _archive("9.9.9"),
    )
    assert not report.ok and not report.updated
    assert 'version = "0.1.3"' in (root / "pyproject.toml").read_text()
