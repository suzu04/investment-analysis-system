"""Schema-first inspection of official JPX weekly XLSX workbooks."""
from __future__ import annotations

from io import BytesIO
from typing import Any
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook


MAX_WORKBOOK_BYTES = 25 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ZIP_MEMBERS = 200


def inspect_jpx_workbook(content: bytes, *, max_rows: int = 120, max_columns: int = 40) -> dict[str, Any]:
    """Return workbook structure and non-empty cells without guessing field positions."""
    if not isinstance(content, bytes) or not content.startswith(b"PK"):
        raise ValueError("XLSXファイルのZIPヘッダーが不正です")
    if len(content) > MAX_WORKBOOK_BYTES:
        raise ValueError("XLSXファイルが許容サイズを超えています")
    if max_rows < 1 or max_columns < 1:
        raise ValueError("max_rowsとmax_columnsは1以上で指定してください")

    try:
        with ZipFile(BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > MAX_ZIP_MEMBERS:
                raise ValueError("XLSXファイルのZIP内ファイル数が上限を超えています")
            if sum(item.file_size for item in members) > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("XLSXファイルの展開後サイズが上限を超えています")
            names = {item.filename for item in members}
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise ValueError("XLSXファイルの構造が不正です")
            if archive.testzip() is not None:
                raise ValueError("XLSXファイル内に破損したZIPデータがあります")
    except BadZipFile as exc:
        raise ValueError("XLSXファイルのZIP構造が不正です") from exc

    workbook = load_workbook(BytesIO(content), read_only=False, data_only=False)
    result = {"sheet_count": len(workbook.sheetnames), "sheets": []}
    try:
        for worksheet in workbook.worksheets:
            cells = []
            for row in worksheet.iter_rows(
                min_row=1,
                max_row=min(worksheet.max_row or 1, max_rows),
                min_col=1,
                max_col=min(worksheet.max_column or 1, max_columns),
            ):
                for cell in row:
                    if cell.value is not None:
                        cells.append({
                            "cell": cell.coordinate,
                            "row": cell.row,
                            "column": cell.column,
                            "value": cell.value.isoformat() if hasattr(cell.value, "isoformat") else cell.value,
                            "data_type": cell.data_type,
                        })
            result["sheets"].append({
                "title": worksheet.title,
                "max_row": worksheet.max_row,
                "max_column": worksheet.max_column,
                "merged_ranges": [str(item) for item in worksheet.merged_cells.ranges],
                "inspected_row_limit": max_rows,
                "inspected_column_limit": max_columns,
                "truncated": (worksheet.max_row or 0) > max_rows or (worksheet.max_column or 0) > max_columns,
                "non_empty_cells": cells,
            })
    finally:
        workbook.close()
    return result
