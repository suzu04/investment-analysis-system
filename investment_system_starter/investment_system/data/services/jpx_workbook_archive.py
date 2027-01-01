"""Immutable local archive for original JPX weekly investor-flow workbooks."""
from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit


_WORKBOOK_NAME = re.compile(r"^stock_1_w_(\d{8})_(\d{8})\.xlsx$")


def archive_jpx_workbook(workbook: dict, archive_root: str | Path) -> dict:
    """Persist an official workbook and provenance manifest without overwriting history."""
    if not isinstance(workbook, dict):
        raise TypeError("workbook は辞書で指定してください")
    filename = str(workbook.get("filename") or "")
    match = _WORKBOOK_NAME.fullmatch(filename)
    if not match:
        raise ValueError("JPX週次Excelのファイル名ではありません")
    start = date(int(match.group(1)[:4]), int(match.group(1)[4:6]), int(match.group(1)[6:8]))
    end = date(int(match.group(2)[:4]), int(match.group(2)[4:6]), int(match.group(2)[6:8]))
    if start > end:
        raise ValueError("ファイル名の期間開始日が終了日より後です")

    content = workbook.get("content")
    if not isinstance(content, (bytes, bytearray)) or not bytes(content).startswith(b"PK\x03\x04"):
        raise ValueError("Excel原本のZIPヘッダーが不正です")
    content = bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    supplied_digest = workbook.get("sha256")
    if supplied_digest is not None and str(supplied_digest).lower() != digest:
        raise ValueError("ダウンロード時のSHA-256とファイル内容が一致しません")

    source_url = str(workbook.get("source_url") or "")
    parsed_url = urlsplit(source_url)
    host = (parsed_url.hostname or "").lower()
    if (parsed_url.scheme != "https" or not (host == "jpx.co.jp" or host.endswith(".jpx.co.jp"))\n            or parsed_url.username is not None or parsed_url.password is not None):
        raise ValueError("JPX公式HTTPS URLが必要です")

    root = Path(archive_root).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{filename[:-5]}_{digest[:12]}.xlsx"
    manifest_path = target.with_suffix(".json")
    already_archived = target.exists() and manifest_path.exists()

    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise FileExistsError("同名アーカイブの内容が一致しません")
    else:
        _atomic_write(target, content)

    manifest = {
        "provider": "jpx",
        "dataset": "weekly_investor_type",
        "filename": filename,
        "archived_filename": target.name,
        "source_url": source_url,
        "sha256": digest,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    if manifest_path.exists():
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        if existing.get("sha256") != digest:
            raise FileExistsError("同名マニフェストのSHA-256が一致しません")
        manifest = existing
    else:
        _atomic_write(
            manifest_path,
            (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )

    return {
        "path": str(target),
        "manifest_path": str(manifest_path),
        "sha256": digest,
        "duplicate": already_archived,
    }


def _atomic_write(target: Path, content: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, target)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
