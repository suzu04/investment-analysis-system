"""JPX公式の投資部門別売買状況（株式）取得・正規化。

市場全体の週次統計であり、個別銘柄フローではない。
Excelのレイアウト変更時は曖昧な値を推測せず失敗させる。
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from io import BytesIO
from urllib.parse import urljoin, urlparse
import re

import requests
from openpyxl import load_workbook


JPX_WEEKLY_URL = "https://www.jpx.co.jp/markets/statistics-equities/investor-type/index.html"
FILE_RE = re.compile(r"stock_1_w_(\d{8})_(\d{8})\.xlsx$", re.IGNORECASE)
INVESTOR_ALIASES = {
    "foreign_investors": ("海外投資家", "外国人", "海外"),
    "individuals": ("個人",),
    "investment_trusts": ("投資信託",),
    "trust_banks": ("信託銀行",),
    "business_corporations": ("事業法人",),
    "other_corporations": ("その他法人",),
    "banks": ("都銀・地銀等", "銀行"),
    "insurance": ("生保・損保", "保険"),
    "securities_companies": ("証券会社",),
    "other_financial": ("その他金融機関",),
}
MARKET_ALIASES = {
    "prime": ("プライム", "Prime"),
    "standard": ("スタンダード", "Standard"),
    "growth": ("グロース", "Growth"),
    "two_markets": ("二市場", "全市場"),
}


class JPXDataError(ValueError):
    """JPX資料の取得・形式検証エラー。"""


def discover_latest_weekly_excel(html: str, page_url: str = JPX_WEEKLY_URL) -> tuple[str, date, date]:
    """公式ページ内の実在する週次Excelリンクから最新ファイルを選ぶ。"""
    hrefs = re.findall(r"""href\s*=\s*["']([^"']+\.xlsx(?:\?[^"']*)?)["']""", html, re.IGNORECASE)
    candidates = []
    for href in hrefs:
        absolute = urljoin(page_url, href)
        parsed = urlparse(absolute)
        if parsed.hostname not in ("www.jpx.co.jp", "jpx.co.jp"):
            continue
        match = FILE_RE.search(parsed.path)
        if not match:
            continue
        start = datetime.strptime(match.group(1), "%Y%m%d").date()
        end = datetime.strptime(match.group(2), "%Y%m%d").date()
        if start > end:
            continue
        candidates.append((end, absolute, start))
    if not candidates:
        raise JPXDataError("JPX公式ページから対応する週次Excelリンクを検出できません。ページ形式または公開状況を確認してください。")
    end, url, start = max(candidates, key=lambda item: item[0])
    return url, start, end


def _text(value) -> str:
    if value is None:
        return ""
    return str(value).strip().replace("\n", " ")


def parse_weekly_workbook(content: bytes, period_start: date, period_end: date) -> list[dict]:
    """新形式の市場×投資部門マトリクスから純売買を抽出する。

    列見出しに投資部門名と「差引」があり、市場行に市場区分がある構造を検証。
    株数・金額の両方がある場合は金額（千円）を円へ換算して主指標にする。
    """
    try:
        workbook = load_workbook(BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:
        raise JPXDataError(f"JPX Excelを読み込めません: {exc}") from exc

    output = []
    try:
        for sheet in workbook.worksheets:
            grid = [[cell.value for cell in row] for row in sheet.iter_rows()]
            if not grid:
                continue
            candidate_data_rows = []
            for index, row in enumerate(grid):
                row_text = " ".join(_text(value) for value in row if _text(value))
                has_market = any(
                    any(alias in row_text for alias in aliases)
                    for aliases in MARKET_ALIASES.values()
                )
                has_numbers = any(
                    isinstance(value, (int, float)) and not isinstance(value, bool)
                    for value in row
                )
                if has_market and has_numbers:
                    candidate_data_rows.append(index)
            if not candidate_data_rows:
                continue
            # 実データ行を先に特定し、その直前までを見出し領域とする。
            max_header = min(candidate_data_rows[0], 20)
            # 結合セルの見出しを右方向へ補完し、列ごとの意味を復元する。
            expanded = []
            for row in grid[:max_header]:
                values, previous = [], ""
                for value in row:
                    current = _text(value)
                    if current:
                        previous = current
                    values.append(current or previous)
                expanded.append(values)

            column_headers = []
            width = max((len(row) for row in grid), default=0)
            for col in range(width):
                parts = []
                for row in expanded:
                    if col < len(row) and row[col] and row[col] not in parts:
                        parts.append(row[col])
                column_headers.append(" ".join(parts))

            net_columns = []
            for col, header in enumerate(column_headers):
                if not any(token in header for token in ("差引", "売買差引", "Balance")):
                    continue
                investor = next(
                    (key for key, aliases in INVESTOR_ALIASES.items()
                     if any(alias in header for alias in aliases)),
                    None,
                )
                if investor is None:
                    continue
                has_value = any(token in header for token in ("金額", "千円", "Value"))
                has_shares = any(token in header for token in ("株数", "千株", "Shares"))
                # 見出しに両方が混在する場合は行ごとの区分見出しで判定する。
                metric = "value" if has_value and not has_shares else (
                    "shares" if has_shares and not has_value else None
                )
                net_columns.append((col, investor, metric))

            if not net_columns:
                continue

            active_metric = None
            for header_row in grid[:max_header]:
                header_text = " ".join(_text(value) for value in header_row if _text(value))
                header_has_value = any(token in header_text for token in ("金額", "Value"))
                header_has_shares = any(token in header_text for token in ("株数", "Shares"))
                if header_has_value != header_has_shares:
                    active_metric = "value" if header_has_value else "shares"
            for row_index, row in enumerate(grid[max_header:], start=max_header):
                row_text = " ".join(_text(v) for v in row if _text(v))
                has_value_label = any(token in row_text for token in ("金額", "Value"))
                has_shares_label = any(token in row_text for token in ("株数", "Shares"))
                if has_value_label != has_shares_label:
                    active_metric = "value" if has_value_label else "shares"
                market = next(
                    (key for key, aliases in MARKET_ALIASES.items()
                     if any(alias in row_text for alias in aliases)),
                    None,
                )
                if market is None:
                    continue
                values_by_metric = {}
                for col, investor, column_metric in net_columns:
                    if col >= len(row):
                        continue
                    metric = column_metric or active_metric
                    if metric is None:
                        continue
                    raw = row[col]
                    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                        continue
                    values_by_metric.setdefault(metric, {})[investor] = float(raw)

                # 売買代金は千円単位の掲載値を円へ換算。単位が明記されない場合は採用しない。
                value_map = values_by_metric.get("value", {})
                share_map = values_by_metric.get("shares", {})
                if value_map:
                    normalized = {f"{name}_net_yen": round(value * 1000, 2)
                                  for name, value in value_map.items()}
                    unit = "JPY"
                elif share_map:
                    normalized = {f"{name}_net_shares": round(value * 1000, 2)
                                  for name, value in share_map.items()}
                    unit = "shares"
                else:
                    continue
                if not normalized:
                    continue
                output.append({
                    "period_start": period_start.isoformat(),
                    "period_end": period_end.isoformat(),
                    "market_segment": market,
                    "unit": unit,
                    "source_sheet": sheet.title,
                    "source_row": row_index + 1,
                    **normalized,
                })
        if not output:
            raise JPXDataError(
                "Excel内に市場区分・投資部門・差引列を同時に確認できません。"
                "JPXのレイアウト変更の可能性があるため、誤った値の登録を停止しました。"
            )
        # 市場区分ごとに最低1つ、金額または株数の純売買値があることを要求。
        return output
    finally:
        workbook.close()


def fetch_latest_weekly(session: requests.Session | None = None) -> dict:
    client = session or requests.Session()
    page = client.get(JPX_WEEKLY_URL, timeout=30)
    page.raise_for_status()
    page.encoding = page.apparent_encoding or "utf-8"
    url, start, end = discover_latest_weekly_excel(page.text)
    response = client.get(url, timeout=60)
    response.raise_for_status()
    records = parse_weekly_workbook(response.content, start, end)
    return {
        "source": "jpx_official_investor_type_weekly",
        "url": url,
        "period_start": start,
        "period_end": end,
        "records": records,
        "warnings": [
            "JPXの投資部門別売買状況は市場全体の統計であり、個別銘柄の売買データではありません。",
            "週次公表の確定統計です。公表遅延・訂正の可能性があります。",
            "JPXの利用条件に従い、取得データの外部再配信は行わないでください。",
        ],
    }
