"""Schema-first inspection of official JPX weekly XLSX workbooks."""
from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import load_workbook


def inspect_jpx_workbook(content: bytes, *, max_rows: int = 120, max_columns: int = 40) -> dict[str, Any]:
    """Return workbook structure and non-empty cells without guessing field positions."""
    if not isinstance(content, bytes) or not content.startswith(b"PK"):
        raise ValueError("XLSXファイルのZIPヘッダーが不正です")
    if max_rows < 1 or max_columns < 1:
        raise ValueError("max_rowsとmax_columnsは1以上で指定してください")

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
