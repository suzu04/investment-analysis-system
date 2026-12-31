"""Safe SQLite backup, verification and restore helpers."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def _integrity_check(path: Path) -> None:
    with closing(sqlite3.connect(str(path))) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
    if not result or result[0] != "ok":
        raise RuntimeError(f"SQLite integrity check failed for {path}: {result}")


def backup_database(source: str | Path, destination: str | Path) -> Path:
    """Create a consistent backup using SQLite's online backup API."""
    source_path = Path(source).expanduser().resolve()
    destination_path = Path(destination).expanduser().resolve()
    if not source_path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {source_path}")
    if source_path == destination_path:
        raise ValueError("Backup destination must differ from source database.")
    if destination_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing backup: {destination_path}")

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{destination_path.name}.", suffix=".tmp",
        dir=str(destination_path.parent),
    )
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        with closing(sqlite3.connect(str(source_path))) as source_connection:
            with closing(sqlite3.connect(str(temporary_path))) as backup_connection:
                source_connection.backup(backup_connection)
        _integrity_check(temporary_path)
        os.replace(temporary_path, destination_path)
        return destination_path
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def verify_database(path: str | Path) -> dict:
    """Check SQLite integrity and return basic inventory information."""
    database_path = Path(path).expanduser().resolve()
    if not database_path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {database_path}")
    _integrity_check(database_path)
    with closing(sqlite3.connect(str(database_path))) as connection:
        tables = [
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        page_count = connection.execute("PRAGMA page_count").fetchone()[0]
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
    return {
        "path": str(database_path),
        "integrity": "ok",
        "table_count": len(tables),
        "tables": tables,
        "size_bytes": database_path.stat().st_size,
        "page_count": page_count,
        "page_size": page_size,
    }


def restore_database(
    source_backup: str | Path,
    target_database: str | Path,
    backup_directory: str | Path,
    *,
    confirm: bool = False,
) -> dict:
    """Restore a verified backup, first preserving the current target DB."""
    if not confirm:
        raise ValueError("Restore is destructive; pass confirm=True after stopping the application.")

    source_path = Path(source_backup).expanduser().resolve()
    target_path = Path(target_database).expanduser().resolve()
    backup_dir = Path(backup_directory).expanduser().resolve()
    verify_database(source_path)
    if source_path == target_path:
        raise ValueError("Restore source and target must differ.")

    safety_backup = None
    if target_path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safety_backup = backup_database(
            target_path, backup_dir / f"pre-restore-{stamp}.sqlite3"
        )

    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.", suffix=".restore",
        dir=str(target_path.parent),
    )
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        with closing(sqlite3.connect(str(source_path))) as source_connection:
            with closing(sqlite3.connect(str(temporary_path))) as target_connection:
                source_connection.backup(target_connection)
        _integrity_check(temporary_path)
        # Stop the application before restore; no process may retain WAL/SHM handles.
        Path(str(target_path) + "-wal").unlink(missing_ok=True)
        Path(str(target_path) + "-shm").unlink(missing_ok=True)
        os.replace(temporary_path, target_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    return {
        "restored_from": str(source_path),
        "target": str(target_path),
        "pre_restore_backup": str(safety_backup) if safety_backup else None,
        "integrity": "ok",
    }
