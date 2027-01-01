import hashlib
import json
from pathlib import Path

import pytest

from investment_system.data.services.jpx_workbook_archive import archive_jpx_workbook


def _workbook(content=b"PK\x03\x04sample workbook"):
    return {
        "filename": "stock_1_w_20261214_20261218.xlsx",
        "content": content,
        "source_url": "https://www.jpx.co.jp/attach/stock_1_w_20261214_20261218.xlsx",
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def test_archive_jpx_workbook_writes_original_and_manifest(tmp_path):
    result = archive_jpx_workbook(_workbook(), tmp_path)
    path = Path(result["path"])
    manifest_path = Path(result["manifest_path"])

    assert path.read_bytes() == _workbook()["content"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert manifest["period_start"] == "2026-12-14"
    assert manifest["period_end"] == "2026-12-18"
    assert manifest["source_url"].startswith("https://www.jpx.co.jp/")
    assert result["duplicate"] is False


def test_archive_jpx_workbook_is_idempotent(tmp_path):
    first = archive_jpx_workbook(_workbook(), tmp_path)
    second = archive_jpx_workbook(_workbook(), tmp_path)
    assert first["path"] == second["path"]
    assert first["sha256"] == second["sha256"]
    assert second["duplicate"] is True
    assert len(list(tmp_path.glob("*.xlsx"))) == 1
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_archive_jpx_workbook_preserves_changed_revision(tmp_path):
    first = archive_jpx_workbook(_workbook(b"PK\x03\x04revision one"), tmp_path)
    second = archive_jpx_workbook(_workbook(b"PK\x03\x04revision two"), tmp_path)
    assert first["path"] != second["path"]
    assert len(list(tmp_path.glob("*.xlsx"))) == 2


@pytest.mark.parametrize("filename", [
    "../stock_1_w_20261214_20261218.xlsx",
    "stock_1_w_20261314_20261318.xlsx",
    "other.xlsx",
])
def test_archive_jpx_workbook_rejects_invalid_filename(tmp_path, filename):
    workbook = _workbook()
    workbook["filename"] = filename
    with pytest.raises(ValueError):
        archive_jpx_workbook(workbook, tmp_path)


def test_archive_jpx_workbook_rejects_reversed_period(tmp_path):
    workbook = _workbook()
    workbook["filename"] = "stock_1_w_20261218_20261214.xlsx"
    with pytest.raises(ValueError, match="期間開始日"):
        archive_jpx_workbook(workbook, tmp_path)


def test_archive_jpx_workbook_rejects_hash_mismatch(tmp_path):
    workbook = _workbook()
    workbook["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="SHA-256"):
        archive_jpx_workbook(workbook, tmp_path)


@pytest.mark.parametrize("source_url", [
    "https://example.com/workbook.xlsx",
    "https://jpx.co.jp.example.com/workbook.xlsx",
    "https://user@www.jpx.co.jp/workbook.xlsx",
])
def test_archive_jpx_workbook_rejects_non_jpx_source(tmp_path, source_url):
    workbook = _workbook()
    workbook["source_url"] = source_url
    with pytest.raises(ValueError, match="JPX公式"):
        archive_jpx_workbook(workbook, tmp_path)


def test_archive_jpx_workbook_rejects_non_xlsx_bytes(tmp_path):
    workbook = _workbook(b"not xlsx")
    with pytest.raises(ValueError, match="ZIPヘッダー"):
        archive_jpx_workbook(workbook, tmp_path)
