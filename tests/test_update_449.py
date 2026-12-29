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


def test_intent_negation_never_routes():
    assert update_intent("don't update yourself") is None
    assert update_intent("do not update leo") is None
    assert update_intent("please don't ever upgrade LEO") is None
    assert update_intent("never check for updates") is None
    assert update_intent("don’t update yourself") is None
    # A plain request still routes.
    assert routed_command("update yourself") == "/update apply"


def test_snapshot_auto_covers_every_schema_file():
    from leo.update.manager import SCHEMA_FILES

    # Every module carrying CREATE/ALTER TABLE DDL must trigger a snapshot.
    for name in (
        "leo/db.py", "leo/events_outbox.py", "leo/background_work.py",
        "leo/agents/activity.py", "leo/integrations/gateway.py",
        "leo/models/compaction.py", "leo/tui/checkpoints.py",
    ):
        assert name in SCHEMA_FILES, name
        assert snapshot_needed("auto", (name,), False) is True, name
    # Known diff with no schema/deps change skips; unknown diff snapshots.
    assert snapshot_needed("auto", (), False, diff_known=True) is False
    assert snapshot_needed("auto", (), False) is True


def _archive_with(version: str, files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        entries = {
            f"leo-agent-{version}/pyproject.toml":
                f'[project]\nname = "leo-agent-os"\nversion = "{version}"\n',
            f"leo-agent-{version}/leo/__init__.py": f'__version__ = "{version}"\n',
            **{f"leo-agent-{version}/{name}": body for name, body in files.items()},
        }
        for name, body in entries.items():
            info = tarfile.TarInfo(name)
            data = body.encode()
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _apply(tmp_path, *, archive: bytes, **overrides):
    root = overrides.pop("root", None) or _tree(tmp_path / "install", "0.1.3")
    kwargs = dict(
        root=root, home=tmp_path / "home", current_version="0.1.3", db_path=None,
        restart=lambda: True, install_deps=lambda r: (True, "deps ok"),
        fetch_json=lambda url: {"tag_name": "v0.1.4"},
        fetch_bytes=lambda url: archive,
    )
    kwargs.update(overrides)
    return root, apply_standalone(**kwargs)


def test_standalone_offline_refuses_without_downloading(tmp_path):
    calls = []
    root, report = _apply(
        tmp_path, archive=_archive("0.1.4"), offline=True,
        fetch_json=lambda url: calls.append(url) or {"tag_name": "v0.1.4"},
        fetch_bytes=lambda url: calls.append(url) or _archive("0.1.4"),
    )
    assert not report.ok and not report.updated
    assert "--offline" in report.message
    assert calls == []
    assert 'version = "0.1.3"' in (root / "pyproject.toml").read_text()
    check = check_standalone(current_version="0.1.3", offline=True,
                             fetch_json=lambda url: calls.append(url) or {})
    assert not check.ok and calls == []


def test_standalone_snapshot_policy_auto_and_never(tmp_path):
    # auto + no schema/deps change: no snapshot attempted (db_path None
    # would fail the update if one were).
    _, report = _apply(tmp_path / "auto", archive=_archive("0.1.4"))
    assert report.ok, report.message
    assert report.data["snapshot"] is None

    # auto + schema file change: snapshot is taken.
    root = _tree(tmp_path / "schema" / "install", "0.1.3")
    (root / "leo" / "agents").mkdir(parents=True)
    (root / "leo" / "agents" / "activity.py").write_text("CREATE TABLE a (v TEXT)\n")
    db = tmp_path / "schema" / "leo.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE t (v TEXT)")
    archive = _archive_with("0.1.4", {
        "leo/agents/activity.py": "CREATE TABLE a (v TEXT, w TEXT)\n"})
    _, report = _apply(tmp_path / "schema", root=root, archive=archive, db_path=db)
    assert report.ok, report.message
    assert report.data["snapshot"] and Path(report.data["snapshot"]).exists()

    # never + schema change: no snapshot, update still proceeds.
    root = _tree(tmp_path / "never" / "install", "0.1.3")
    (root / "leo" / "agents").mkdir(parents=True)
    (root / "leo" / "agents" / "activity.py").write_text("old\n")
    _, report = _apply(tmp_path / "never", root=root, archive=archive,
                       snapshot_policy="never")
    assert report.ok, report.message
    assert report.data["snapshot"] is None

    # always + no schema change: snapshot is taken.
    db = tmp_path / "always" / "leo.db"
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE t (v TEXT)")
    _, report = _apply(tmp_path / "always", archive=_archive("0.1.4"),
                       db_path=db, snapshot_policy="always")
    assert report.ok, report.message
    assert report.data["snapshot"] and Path(report.data["snapshot"]).exists()


def test_standalone_deps_failure_restores_previous_tree(tmp_path):
    root = _tree(tmp_path / "install", "0.1.3")
    (root / "old.py").write_text("old\n")
    (root / "leo.yaml").write_text("mine: true\n")
    # Make dependencies move: extra line in the archive pyproject.
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, body in (
            ("leo-agent-0.1.4/pyproject.toml",
             '[project]\nname = "leo-agent-os"\nversion = "0.1.4"\n'
             'dependencies = ["newpkg"]\n'),
            ("leo-agent-0.1.4/leo/__init__.py", '__version__ = "0.1.4"\n'),
            ("leo-agent-0.1.4/leo/new.py", "VALUE = 2\n"),
        ):
            info = tarfile.TarInfo(name)
            data = body.encode()
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    archive = buf.getvalue()

    restarted = []
    installs = []

    def install_deps(_root):
        installs.append(True)
        # First install (new deps) fails; restored-tree reinstall succeeds.
        return (False, "no network") if len(installs) == 1 else (True, "deps ok")

    _, report = _apply(
        tmp_path, root=root, archive=archive, install_deps=install_deps,
        restart=lambda: restarted.append(True) or True, no_snapshot=True,
    )
    assert not report.ok and not report.updated, report.message
    assert restarted == []
    assert report.data["rolled_back"] is True
    assert report.data["backup_dir"] in report.message
    # On-disk tree is the old code again; operator state preserved.
    assert 'version = "0.1.3"' in (root / "pyproject.toml").read_text()
    assert (root / "old.py").exists()
    assert not (root / "leo" / "new.py").exists()
    assert (root / "leo.yaml").read_text() == "mine: true\n"
    assert len(installs) == 2  # restored tree's deps reinstalled


def test_standalone_spawns_verification_supervisor(tmp_path):
    from leo.update.receipt import ReceiptStore

    spawned = []

    class _Process:
        pid = 4242

    def popen(argv, **kwargs):
        spawned.append(list(argv))
        return _Process()

    _, report = _apply(
        tmp_path, archive=_archive("0.1.4"), units=["leo.service"],
        popen=popen, restart_delay=3,
    )
    assert report.ok and report.updated, report.message
    assert report.data["supervisor_pid"] == 4242
    assert report.data["verified"] is False
    assert "verifying" in report.message.lower()
    assert "healthy" not in report.message.lower()
    argv = spawned[0]
    assert "--backup-dir" in argv
    assert argv[argv.index("--backup-dir") + 1] == report.data["backup_dir"]
    assert "--unit" in argv and "leo.service" in argv
    # Receipt stays running until the supervisor judges the new process.
    receipt = ReceiptStore(tmp_path / "home").latest()
    assert receipt.outcome == "running"
    assert receipt.data["supervisor_pid"] == 4242


def test_standalone_records_baseline_pid_fallback_when_health_probe_returns_none(tmp_path):
    import os
    from leo.update.receipt import ReceiptStore

    class _Process:
        pid = 4242

    _, report = _apply(
        tmp_path, archive=_archive("0.1.4"), units=["leo.service"],
        popen=lambda *a, **kw: _Process(), restart_delay=3,
        health_probe=lambda: None,
    )
    assert report.ok and report.updated, report.message
    receipt = ReceiptStore(tmp_path / "home").latest()
    assert receipt is not None
    assert receipt.data["baseline_pid"] == receipt.data["pid"] == os.getpid()


def test_supervisor_standalone_rollback_restores_backup(tmp_path):
    import subprocess
    import sys

    from leo.update import verify
    from leo.update.receipt import ReceiptStore

    home = tmp_path / "home"
    root = _tree(tmp_path / "install", "0.1.4")  # broken new tree on disk
    (root / "leo" / "new.py").write_text("broken\n")
    (root / "leo.yaml").write_text("mine: true\n")
    backup = tmp_path / "backup"
    _tree(backup, "0.1.3")
    (backup / "old.py").write_text("old\n")

    store = ReceiptStore(home)
    receipt = store.create(branch="standalone", from_commit="0.1.3",
                           to_commit="v0.1.4")
    script = verify.write_supervisor_script(home / "update-receipts", receipt.id)
    done = subprocess.run(
        [sys.executable, str(script),
         "--install-root", str(root), "--pre-commit", "0.1.3",
         "--receipt", str(receipt.path), "--latest", str(store.latest_path),
         "--receipt-id", receipt.id,
         "--health-url", "http://127.0.0.1:9/health",
         "--timeout", "1", "--restart-delay", "0",
         "--backup-dir", str(backup)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    # No units to restart and health stays down, so the supervisor reports
    # a problem exit even though the tree rollback itself succeeded.
    assert done.returncode == 1, done.stderr
    assert 'version = "0.1.3"' in (root / "pyproject.toml").read_text()
    assert (root / "old.py").exists()
    assert not (root / "leo" / "new.py").exists()
    assert (root / "leo.yaml").read_text() == "mine: true\n"
    latest = store.latest()
    assert latest.outcome == "failed"
    assert latest.data["rolled_back"] is True


def test_standalone_no_restart_auto_skip_prunes_snapshots(tmp_path):
    from datetime import datetime, timezone
    from leo.update.receipt import ReceiptStore

    home = tmp_path / "home"
    db = tmp_path / "leo.db"
    conn = sqlite3.connect(db)
    try:
        conn.execute("CREATE TABLE sample (v TEXT)")
        conn.execute("INSERT INTO sample VALUES ('ok')")
        conn.commit()
    finally:
        conn.close()
    copies = [
        snapshot_database(
            db, home, f"{i:012x}", keep=None,
            now=datetime(2026, 12, 25, 0, 0, i, tzinfo=timezone.utc),
        ).path
        for i in range(5)
    ]

    _, report = _apply(
        tmp_path, archive=_archive("0.1.4"), db_path=db,
        no_snapshot=False, snapshot_policy="auto", snapshot_keep=2, units=[],
    )
    assert report.ok and report.updated, report.message
    assert report.data["snapshot"] is None
    latest = ReceiptStore(home).latest()
    assert latest.outcome == "success"
    assert latest.data["snapshots_pruned"] == 3
    assert sorted(latest.data["pruned_snapshot_names"]) == sorted(p.name for p in copies[:3])
    assert [p for p in copies if p.exists()] == copies[-2:]
