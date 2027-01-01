from io import BytesIO

import pytest
from openpyxl import Workbook

from investment_system.data.services.jpx_workbook_inspector import inspect_jpx_workbook


def _xlsx_bytes():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "市場別"
    sheet["A1"] = "市場"
    sheet["B1"] = "海外投資家"
    sheet["A2"] = "プライム"
    sheet["B2"] = 12345
    sheet.merge_cells("A4:B4")
    sheet["A4"] = "単位：千円"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_inspector_reports_sheet_cells_and_merged_ranges():
    result = inspect_jpx_workbook(_xlsx_bytes())
    assert result["sheet_count"] == 1
    sheet = result["sheets"][0]
    assert sheet["title"] == "市場別"
    assert sheet["max_row"] == 4
    assert "A4:B4" in sheet["merged_ranges"]
    assert {cell["cell"] for cell in sheet["non_empty_cells"]} >= {"A1", "B1", "A2", "B2", "A4"}


def test_inspector_rejects_non_xlsx_bytes():
    with pytest.raises(ValueError, match="ZIPヘッダー"):
        inspect_jpx_workbook(b"not an xlsx")


def test_inspector_rejects_invalid_limits():
    with pytest.raises(ValueError, match="1以上"):
        inspect_jpx_workbook(_xlsx_bytes(), max_rows=0)


def test_inspector_rejects_zip_that_is_not_an_xlsx_workbook():
    from zipfile import ZipFile

    archive_bytes = BytesIO()
    with ZipFile(archive_bytes, "w") as archive:
        archive.writestr("not-a-workbook.txt", "not an xlsx workbook")

    with pytest.raises(ValueError, match="構造が不正"):
        inspect_jpx_workbook(archive_bytes.getvalue())


def test_inspector_rejects_corrupt_zip_payload():
    with pytest.raises(ValueError, match="ZIP構造"):
        inspect_jpx_workbook(b"PK\\x03\\x04broken-payload")


def _zip_bytes(files):
    from zipfile import ZIP_DEFLATED, ZipFile

    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, value in files.items():
            archive.writestr(name, value)
    return output.getvalue()


def test_inspector_rejects_malformed_zip():
    with pytest.raises(ValueError, match="ZIP構造"):
        inspect_jpx_workbook(b"PK\\x03\\x04not a valid zip archive")


def test_inspector_rejects_zip_without_workbook_parts():
    content = _zip_bytes({"[Content_Types].xml": "<Types/>"})
    with pytest.raises(ValueError, match="構造が不正"):
        inspect_jpx_workbook(content)


def test_inspector_enforces_compressed_size_limit(monkeypatch):
    import investment_system.data.services.jpx_workbook_inspector as inspector

    monkeypatch.setattr(inspector, "MAX_WORKBOOK_BYTES", 4)
    with pytest.raises(ValueError, match="許容サイズ"):
        inspect_jpx_workbook(_xlsx_bytes())


def test_inspector_enforces_zip_member_limit(monkeypatch):
    import investment_system.data.services.jpx_workbook_inspector as inspector

    monkeypatch.setattr(inspector, "MAX_ZIP_MEMBERS", 1)
    content = _zip_bytes({
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": "<workbook/>",
    })
    with pytest.raises(ValueError, match="ファイル数"):
        inspect_jpx_workbook(content)


def test_inspector_enforces_uncompressed_size_limit(monkeypatch):
    import investment_system.data.services.jpx_workbook_inspector as inspector

    monkeypatch.setattr(inspector, "MAX_UNCOMPRESSED_BYTES", 5)
    content = _zip_bytes({
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": "<workbook/>",
    })
    with pytest.raises(ValueError, match="展開後サイズ"):
        inspect_jpx_workbook(content)
