"""Command-line database maintenance for the research workspace."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import DATA_DIR, DATABASE_URL
from investment_system.data.maintenance import backup_database, restore_database, verify_database


def default_database_path() -> Path:
    if not DATABASE_URL.startswith("sqlite:///"):
        raise SystemExit("このメンテナンススクリプトはSQLite専用です。DATABASE_URLを確認してください。")
    return Path(DATABASE_URL.removeprefix("sqlite:///")).expanduser().resolve()


def main() -> None:
    parser = argparse.ArgumentParser(description="SQLite database backup and maintenance")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup_parser = subparsers.add_parser("backup", help="Create and verify a consistent backup")
    backup_parser.add_argument("--output", type=Path)

    verify_parser = subparsers.add_parser("verify", help="Verify database integrity")
    verify_parser.add_argument("--path", type=Path, default=default_database_path())

    restore_parser = subparsers.add_parser("restore", help="Restore a verified backup")
    restore_parser.add_argument("--source", type=Path, required=True)
    restore_parser.add_argument("--confirm-restore", action="store_true")

    args = parser.parse_args()
    database_path = default_database_path()

    if args.command == "backup":
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = args.output or (DATA_DIR.parent / "backups" / f"investment-{stamp}.sqlite3")
        path = backup_database(database_path, destination)
        print(verify_database(path))
        print(f"Backup created: {path}")
    elif args.command == "verify":
        print(verify_database(args.path))
    elif args.command == "restore":
        result = restore_database(
            args.source, database_path, DATA_DIR.parent / "backups",
            confirm=args.confirm_restore,
        )
        print(result)


if __name__ == "__main__":
    main()
