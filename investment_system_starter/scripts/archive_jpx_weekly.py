"""Download and archive the latest official JPX weekly workbook.

Run from investment_system_starter:
    python scripts/archive_jpx_weekly.py
"""
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from investment_system.data.services.jpx_flow_data_service import JpxFlowDataService
from investment_system.data.services.jpx_workbook_archive import archive_jpx_workbook
from investment_system.data.services.jpx_workbook_inspector import inspect_jpx_workbook


def main() -> int:
    workbook = JpxFlowDataService.download_latest_workbook()
    result = archive_jpx_workbook(
        workbook,
        PROJECT_ROOT / "data" / "raw" / "jpx" / "weekly",
    )
    result["workbook_structure"] = inspect_jpx_workbook(workbook["content"])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
