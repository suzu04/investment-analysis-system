import sqlite3
from pathlib import Path

import pytest

from investment_system.data.maintenance import backup_database, restore_database, verify_database


def _make_database(path, value):
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE sample (value TEXT)")
        connection.execute("INSERT INTO sample (value) VALUES (?)", (value,))


def test_backup_creates_verified_consistent_sqlite_copy(tmp_path):
    source = tmp_path / "source.db"
    destination = tmp_path / "backups" / "copy.sqlite3"
    _make_database(source, "original")

    result = backup_database(source, destination)

    assert result == destination.resolve()
    inventory = verify_database(result)
    assert inventory["integrity"] == "ok"
    assert "sample" in inventory["tables"]
    with sqlite3.connect(result) as connection:
        assert connection.execute("SELECT value FROM sample").fetchone()[0] == "original"


def test_backup_refuses_to_overwrite_existing_file(tmp_path):
    source = tmp_path / "source.db"
    destination = tmp_path / "backup.db"
    _make_database(source, "original")
    destination.write_text("do not overwrite", encoding="utf-8")

    with pytest.raises(FileExistsError):
        backup_database(source, destination)

    assert destination.read_text(encoding="utf-8") == "do not overwrite"


def test_restore_requires_explicit_confirmation_and_preserves_current_database(tmp_path):
    source = tmp_path / "backup.db"
    target = tmp_path / "live.db"
    backup_dir = tmp_path / "safety"
    _make_database(source, "backup value")
    _make_database(target, "current value")

    with pytest.raises(ValueError, match="confirm=True"):
        restore_database(source, target, backup_dir)

    result = restore_database(source, target, backup_dir, confirm=True)

    assert result["integrity"] == "ok"
    assert Path(result["pre_restore_backup"]).is_file()
    with sqlite3.connect(target) as connection:
        assert connection.execute("SELECT value FROM sample").fetchone()[0] == "backup value"
    with sqlite3.connect(result["pre_restore_backup"]) as connection:
        assert connection.execute("SELECT value FROM sample").fetchone()[0] == "current value"


def test_verify_rejects_missing_database(tmp_path):
    with pytest.raises(FileNotFoundError):
        verify_database(tmp_path / "missing.db")
