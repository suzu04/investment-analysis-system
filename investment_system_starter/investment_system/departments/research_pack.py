"""部門レポートを横断整理し、相違点と未確認事項を明示する。"""
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import math


_DATE_FIELDS = ("date", "period_end", "as_of", "observed_at", "published_at", "timestamp")

DATASET_FRESHNESS_DAYS = {
    "market": 3, "technical_inputs": 3, "news": 3,
    "derivatives": 1, "options_surface": 1, "futures": 1, "liquidity": 1,
    "flow": 10, "flows": 10, "etf_flows": 10, "margin_credit": 10, "positioning": 10,
    "macro": 14, "fundamental": 120, "earnings": 120, "guidance": 120,
    "sector_membership": 365, "corporate_actions": 365,
}

DATASET_TYPE_ALIASES = {
    "market_ohlcv": "market",
    "indices": "market",
    "flow": "flows",
    "flows": "flows",
    "investor_flows": "flows",
    "fundamentals": "fundamental",
}


def canonical_dataset_type(dataset_type):
    """部門実行APIと同じ別名を、研究パックの検査にも適用する。"""
    return DATASET_TYPE_ALIASES.get(dataset_type, dataset_type)


def dataset_freshness(dataset: dict, now: datetime | None = None) -> dict:
    """データ種別ごとの初期目安で、観測日を優先して鮮度を判定する。"""
    from datetime import timezone

    now = now or datetime.now(timezone.utc)
    observation_timestamp = dataset.get("data_as_of")
    raw_timestamp = observation_timestamp or dataset.get("fetched_at")
    timestamp = None
    if isinstance(raw_timestamp, datetime):
        timestamp = raw_timestamp
    elif isinstance(raw_timestamp, date):
        timestamp = datetime.combine(raw_timestamp, datetime.min.time())
    elif raw_timestamp is not None:
        raw_text = str(raw_timestamp).strip()
        try:
            timestamp = datetime.fromisoformat(raw_text.replace("Z", "+00:00"))
        except ValueError:
            parsed_date = _date_value(raw_text)
            if parsed_date is not None:
                timestamp = datetime.combine(parsed_date, datetime.min.time())
    if timestamp is not None and timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    dataset_type = canonical_dataset_type(dataset.get("dataset_type") or "unknown")
    threshold = DATASET_FRESHNESS_DAYS.get(dataset_type)
    age_days = max(0, (now - timestamp).total_seconds() / 86400) if timestamp else None
    if dataset.get("status") in ("unavailable", "failed"):
        state = "unavailable"
    elif observation_timestamp is None or age_days is None or threshold is None:
        # 取得日時だけでは元データの観測時点を保証できない。
        state = "unknown"
    elif age_days > threshold:
        state = "stale"
    else:
        state = "fresh"
    return {
        "state": state,
        "age_days": round(age_days, 2) if age_days is not None else None,
        "threshold_days": threshold,
        "reference_timestamp": timestamp.isoformat() if timestamp else None,
        "reference_field": "data_as_of" if observation_timestamp is not None else "fetched_at_only" if timestamp is not None else None,
        "observation_date_verified": observation_timestamp is not None,
    }


def _date_value(value):
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.date() if isinstance(value, datetime) else value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def _dataset_period(dataset):
    payload = dataset.get("payload") or {}
    records = payload.get("records", payload.get("holdings", [])) if isinstance(payload, dict) else []
    if not isinstance(records, list):
        return None
    dates = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for field in _DATE_FIELDS:
            parsed = _date_value(record.get(field))
            if parsed is not None:
                dates.append(parsed)
                break
    if not dates:
        return None
    return {"start": min(dates).isoformat(), "end": max(dates).isoformat(), "record_count": len(records)}


def _market_integrity(dataset):
    """価格レコードの明白な重複・OHLC異常のみを検出する。"""
    payload = dataset.get("payload") or {}
    records = payload.get("records", []) if isinstance(payload, dict) else []
    if not isinstance(records, list) or not records:
        return []
    issues = []
    date_keys = []
    symbol_fields = ("symbol", "ticker", "instrument", "instrument_id", "code")
    for record in records:
        if not isinstance(record, dict):
            continue
        raw_date = next((record.get(key) for key in _DATE_FIELDS if record.get(key) not in (None, "")), None)
        parsed = _date_value(raw_date)
        if parsed is not None:
            instrument = next(
                (str(record.get(key)).strip() for key in symbol_fields
                 if record.get(key) not in (None, "") and str(record.get(key)).strip()),
                None,
            )
            date_keys.append((instrument, parsed.isoformat()))
    duplicate_counts = {key: count for key, count in Counter(date_keys).items() if count > 1}
    duplicates = sorted({item[1] for item in duplicate_counts})
    if duplicates:
        issues.append({
            "type": "duplicate_observation_dates",
            "dates": duplicates,
            "observations": [
                {"symbol": symbol, "date": observation_date, "count": count}
                for (symbol, observation_date), count in sorted(duplicate_counts.items(), key=lambda item: (item[0][0] or "", item[0][1]))
            ],
            "count": sum(duplicate_counts.values()),
        })
    aliases = {
        "open": ("open", "Open"), "high": ("high", "High"),
        "low": ("low", "Low"), "close": ("close", "Close"),
    }
    invalid_rows = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            continue
        values = {}
        for field, keys in aliases.items():
            raw = next((record.get(key) for key in keys if record.get(key) is not None), None)
            if raw is None:
                continue
            try:
                number = float(raw)
            except (TypeError, ValueError):
                invalid_rows.append(index)
                break
            if not math.isfinite(number) or number <= 0:
                invalid_rows.append(index)
                break
            values[field] = number
        else:
            if all(key in values for key in ("open", "high", "low", "close")):
                if values["high"] < max(values["open"], values["close"], values["low"]) or values["low"] > min(values["open"], values["close"], values["high"]):
                    invalid_rows.append(index)
    if invalid_rows:
        issues.append({"type": "invalid_ohlc_values", "record_indexes": sorted(set(invalid_rows)),
                       "count": len(set(invalid_rows))})
    return issues


def review_research_package(package: dict) -> dict:
    reports = package.get("reports") or []
    datasets = package.get("datasets") or []
    signal_counts, subject_counts = Counter(), Counter()
    department_counts, report_status_counts = Counter(), Counter()
    limitations, unverified = [], []
    department_confidence = []
    datasets_by_id = {item.get("dataset_id"): item for item in datasets if item.get("dataset_id")}
    period_coverage = []
    periods_by_type = defaultdict(list)
    metadata_by_type_subject = defaultdict(list)
    dataset_integrity_issues = []
    subject_mismatches = []
    report_subject_mismatches = []
    reports_by_id = {item.get("report_id"): item for item in reports if item.get("report_id")}
    missing_lineage_references = []

    for report in reports:
        department = report.get("department_id") or "unknown"
        department_counts[department] += 1
        report_status_counts[report.get("status") or "unknown"] += 1
        if report.get("subject"):
            subject_counts[report["subject"]] += 1
        body = report.get("body") or {}
        analysis = body.get("analysis") if isinstance(body, dict) else None
        if isinstance(analysis, dict):
            analysis_metrics = analysis.get("metrics") if isinstance(analysis.get("metrics"), dict) else {}
            department_confidence.append({
                "report_id": report.get("report_id"),
                "department_id": department,
                "subject": report.get("subject"),
                "method_confidence": analysis_metrics.get("method_confidence", analysis.get("confidence")),
                "input_data_reliability": analysis_metrics.get("input_data_reliability"),
                "input_data_reliability_aggregation": analysis_metrics.get("input_data_reliability_aggregation"),
                "input_data_reliability_by_dataset": analysis_metrics.get("input_data_reliability_by_dataset", {}),
            })
            signal = analysis.get("signal")
            if isinstance(signal, dict):
                signal = signal.get("value")
            if signal:
                signal_counts[str(signal)] += 1
        for limitation in report.get("limitations") or []:
            limitations.append({"report_id": report.get("report_id"), "text": str(limitation)})
        if report.get("status") != "available":
            unverified.append({"type": "report_status", "report_id": report.get("report_id"),
                               "status": report.get("status") or "unknown"})
        upstream_ids = report.get("upstream_report_ids") or []
        duplicate_upstream_ids = sorted(
            item_id for item_id, count in Counter(upstream_ids).items() if count > 1
        )
        if duplicate_upstream_ids:
            unverified.append({
                "type": "duplicate_upstream_report_reference",
                "report_id": report.get("report_id"),
                "report_ids": duplicate_upstream_ids,
            })
        input_dataset_ids = report.get("input_dataset_ids") or []
        duplicate_dataset_ids = sorted(
            item_id for item_id, count in Counter(input_dataset_ids).items() if count > 1
        )
        if duplicate_dataset_ids:
            unverified.append({
                "type": "duplicate_input_dataset_reference",
                "report_id": report.get("report_id"),
                "dataset_ids": duplicate_dataset_ids,
            })
        for upstream_id in upstream_ids:
            upstream = reports_by_id.get(upstream_id)
            if not upstream:
                missing_lineage_references.append({
                    "type": "missing_upstream_report",
                    "report_id": report.get("report_id"),
                    "missing_reference_id": upstream_id,
                })
                continue
            report_subject = report.get("subject")
            upstream_subject = upstream.get("subject")
            if report_subject and upstream_subject and report_subject != upstream_subject:
                report_subject_mismatches.append({
                    "report_id": report.get("report_id"),
                    "department_id": department,
                    "report_subject": report_subject,
                    "upstream_report_id": upstream_id,
                    "upstream_department_id": upstream.get("department_id"),
                    "upstream_subject": upstream_subject,
                })
        for dataset_id in report.get("input_dataset_ids") or []:
            dataset = datasets_by_id.get(dataset_id)
            if not dataset:
                missing_lineage_references.append({
                    "type": "missing_input_dataset",
                    "report_id": report.get("report_id"),
                    "missing_reference_id": dataset_id,
                })
                continue
            report_subject = report.get("subject")
            dataset_subject = dataset.get("subject")
            if report_subject and dataset_subject and report_subject != dataset_subject:
                subject_mismatches.append({
                    "report_id": report.get("report_id"),
                    "department_id": department,
                    "report_subject": report_subject,
                    "dataset_id": dataset_id,
                    "dataset_subject": dataset_subject,
                })
            period = _dataset_period(dataset)
            if period is None:
                continue
            dataset_type = canonical_dataset_type(dataset.get("dataset_type") or "unknown")
            item = {
                "report_id": report.get("report_id"),
                "department_id": department,
                "dataset_type": dataset_type,
                "dataset_id": dataset_id,
                **period,
            }
            period_coverage.append(item)
            periods_by_type[dataset_type].append(item)

    if not package.get("include_lineage", True):
        referenced_dataset_count = sum(
            len(report.get("input_dataset_ids") or []) for report in reports
        )
        referenced_report_count = sum(
            len(report.get("upstream_report_ids") or []) for report in reports
        )
        if referenced_dataset_count or referenced_report_count:
            unverified.append({
                "type": "lineage_intentionally_omitted",
                "dataset_reference_count": referenced_dataset_count,
                "report_reference_count": referenced_report_count,
                "message": "上流データ・上流レポートの収集が指定により省略されています。",
            })
            limitations.append({
                "report_id": None,
                "text": (
                    "上流データ・上流レポートの収集は指定により省略されています。"
                    f"レポート内の参照IDは残っていますが、収集対象に含まれていません"
                    f"（データセット参照 {referenced_dataset_count} 件、"
                    f"レポート参照 {referenced_report_count} 件）。"
                ),
            })

    for dataset in datasets:
        if canonical_dataset_type(dataset.get("dataset_type")) == "market":
            for integrity_issue in _market_integrity(dataset):
                dataset_integrity_issues.append({"dataset_id": dataset.get("dataset_id"), **integrity_issue})
        dataset_type = canonical_dataset_type(dataset.get("dataset_type") or "unknown")
        metadata = {
            key: dataset.get(key)
            for key in ("unit", "currency", "timezone", "market", "timeframe")
            if dataset.get(key) not in (None, "", "unknown")
        }
        metadata_by_type_subject[(dataset_type, dataset.get("subject"))].append({
            "dataset_id": dataset.get("dataset_id"),
            "subject": dataset.get("subject"),
            "metadata": metadata,
        })
        # Macro scoring assumes percentage-point inputs. Without a declared
        # unit, the numeric values cannot be safely interpreted or reproduced.
        if dataset_type == "macro" and not dataset.get("unit"):
            unverified.append({
                "type": "missing_dataset_metadata",
                "dataset_id": dataset.get("dataset_id"),
                "dataset_type": dataset_type,
                "subject": dataset.get("subject"),
                "missing_fields": ["unit"],
                "message": "マクロ指標の単位が未登録です。現在の簡易分析は成長率・インフレ率等をパーセントポイント（例: 1.5 = 1.5%）として扱うため、入力値の単位を確認してください。",
            })

    metadata_conflicts = []
    incomplete_metadata = []
    for (dataset_type, subject), items in metadata_by_type_subject.items():
        for field in ("unit", "currency", "timezone", "market", "timeframe"):
            values = sorted({item["metadata"].get(field) for item in items if item["metadata"].get(field)})
            populated_items = [item for item in items if item["metadata"].get(field)]
            if len(values) > 1:
                metadata_conflicts.append({
                    "dataset_type": dataset_type,
                    "subject": subject,
                    "field": field,
                    "values": values,
                    "dataset_ids": sorted(str(item["dataset_id"]) for item in populated_items),
                })
            if len(items) > 1 and populated_items and len(populated_items) != len(items):
                incomplete_metadata.append({
                    "dataset_type": dataset_type,
                    "subject": subject,
                    "field": field,
                    "known_values": values,
                    "known_dataset_ids": sorted(str(item["dataset_id"]) for item in populated_items),
                    "missing_dataset_ids": sorted(
                        str(item["dataset_id"]) for item in items if not item["metadata"].get(field)
                    ),
                })

    # Distinct observation vintages may be legitimate, but cross-department
    # comparisons must not silently treat them as the same point in time.
    reports_by_dataset_id = defaultdict(list)
    for report in reports:
        for dataset_id in report.get("input_dataset_ids") or []:
            reports_by_dataset_id[dataset_id].append({
                "report_id": report.get("report_id"),
                "department_id": report.get("department_id") or "unknown",
            })
    observation_vintages = defaultdict(list)
    for dataset in datasets:
        raw_as_of = dataset.get("data_as_of")
        if raw_as_of in (None, ""):
            continue
        parsed_as_of = None
        if isinstance(raw_as_of, datetime):
            parsed_as_of = raw_as_of
        else:
            try:
                parsed_as_of = datetime.fromisoformat(str(raw_as_of).replace("Z", "+00:00"))
            except ValueError:
                parsed_date = _date_value(raw_as_of)
                if parsed_date is not None:
                    parsed_as_of = datetime.combine(parsed_date, datetime.min.time())
        if parsed_as_of is not None and parsed_as_of.tzinfo is not None:
            parsed_as_of = parsed_as_of.astimezone(timezone.utc)
        vintage = parsed_as_of.isoformat() if parsed_as_of is not None else str(raw_as_of).strip()
        dataset_type = canonical_dataset_type(dataset.get("dataset_type") or "unknown")
        observation_vintages[(dataset_type, dataset.get("subject"))].append({
            "dataset_id": dataset.get("dataset_id"),
            "data_as_of": vintage,
            "reports": reports_by_dataset_id.get(dataset.get("dataset_id"), []),
        })
    inconsistent_observation_dates = []
    for (dataset_type, subject), items in observation_vintages.items():
        vintages = sorted({item["data_as_of"] for item in items})
        if len(vintages) > 1:
            inconsistent_observation_dates.append({
                "dataset_type": dataset_type,
                "subject": subject,
                "vintages": vintages,
                "datasets": items,
            })

    freshness_items = []
    for dataset in datasets:
        freshness = dataset_freshness(dataset)
        freshness_item = {
            "dataset_id": dataset.get("dataset_id"),
            "dataset_type": dataset.get("dataset_type"),
            "subject": dataset.get("subject"),
            **freshness,
        }
        freshness_items.append(freshness_item)
        if freshness["state"] in ("stale", "unknown", "unavailable"):
            unverified.append({
                "type": "dataset_freshness",
                **freshness_item,
                "message": (
                    "データの観測日が鮮度目安を超えています。"
                    if freshness["state"] == "stale"
                    else "データの鮮度を判定できません。"
                ),
            })
        if dataset.get("status") != "available" or dataset.get("quality") in ("low", "unavailable"):
            unverified.append({"type": "dataset_quality_or_status", "dataset_id": dataset.get("dataset_id"),
                               "dataset_type": dataset.get("dataset_type"), "quality": dataset.get("quality"),
                               "status": dataset.get("status")})
        for warning in dataset.get("warnings") or []:
            unverified.append({"type": "dataset_warning", "dataset_id": dataset.get("dataset_id"),
                               "text": str(warning)})

    issues = []
    # The package builder also records explicitly requested IDs that were not
    # found in storage; they are not attached to a report's own reference list.
    missing_lineage_references.extend(
        {"type": "missing_upstream_report", "report_id": None, "missing_reference_id": item_id}
        for item_id in package.get("missing_report_ids", [])
    )
    missing_lineage_references.extend(
        {"type": "missing_input_dataset", "report_id": None, "missing_reference_id": item_id}
        for item_id in package.get("missing_dataset_ids", [])
    )
    relevant_missing_references = [
        item for item in missing_lineage_references
        if package.get("include_lineage", True) or item.get("report_id") is None
    ]
    if relevant_missing_references:
        unverified.extend(relevant_missing_references)
        issues.append({
            "type": "missing_lineage_references",
            "details": relevant_missing_references,
            "message": "レポートが参照する上流レポートまたは入力データセットが資料内に存在しません。参照IDと収集範囲を確認してください。",
        })
    if len(subject_counts) > 1:
        issues.append({"type": "mixed_subjects", "subjects": sorted(subject_counts),
                       "message": "異なる対象のレポートが同じ資料に含まれています。比較可能性を確認してください。"})
    if signal_counts.get("bullish", 0) and signal_counts.get("bearish", 0):
        issues.append({"type": "directional_disagreement",
                       "message": "強気と弱気のシグナルが併存しています。自動で一方に統合せず、根拠と時間軸を確認してください。"})
    duplicates = sorted(name for name, count in department_counts.items() if count > 1)
    if duplicates:
        duplicate_report_details = []
        for department_id in duplicates:
            department_reports = [
                {
                    "report_id": report.get("report_id"),
                    "subject": report.get("subject"),
                    "period_start": report.get("period_start"),
                    "period_end": report.get("period_end"),
                    "generated_at": report.get("generated_at"),
                    "status": report.get("status") or "unknown",
                }
                for report in reports
                if (report.get("department_id") or "unknown") == department_id
            ]
            duplicate_report_details.append({
                "department_id": department_id,
                "reports": department_reports,
            })
        issues.append({
            "type": "multiple_reports_same_department",
            "departments": duplicates,
            "details": duplicate_report_details,
            "message": "同一部門の複数レポートが含まれています。各レポートの対象・期間・生成時刻・状態を確認してください。最新レポートだけを自動選択せず、必要な履歴を保持しています。",
        })
    report_periods_by_subject = defaultdict(list)
    for report in reports:
        period_start = _date_value(report.get("period_start"))
        period_end = _date_value(report.get("period_end"))
        if period_start is None or period_end is None:
            continue
        if period_start > period_end:
            unverified.append({
                "type": "invalid_report_period",
                "report_id": report.get("report_id"),
                "period_start": str(report.get("period_start")),
                "period_end": str(report.get("period_end")),
            })
            continue
        report_periods_by_subject[report.get("subject")].append({
            "report_id": report.get("report_id"),
            "department_id": report.get("department_id") or "unknown",
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "status": report.get("status") or "unknown",
        })
    inconsistent_report_periods = []
    for subject, items in report_periods_by_subject.items():
        ranges = {(item["period_start"], item["period_end"]) for item in items}
        if len(ranges) > 1:
            inconsistent_report_periods.append({
                "subject": subject,
                "reports": items,
            })
    if inconsistent_report_periods:
        issues.append({
            "type": "inconsistent_report_periods",
            "details": inconsistent_report_periods,
            "message": "同じ対象の部門レポートで分析期間が異なります。期間差を確認し、同一時点の分析として単純比較しないでください。",
        })
    inconsistent_periods = []
    for dataset_type, items in periods_by_type.items():
        ranges = {(item["start"], item["end"]) for item in items}
        if len(ranges) > 1:
            inconsistent_periods.append({
                "dataset_type": dataset_type,
                "ranges": [
                    {"start": start, "end": end}
                    for start, end in sorted(ranges)
                ],
                "report_ids": sorted({item["report_id"] for item in items if item.get("report_id")}),
            })
    if inconsistent_periods:
        issues.append({
            "type": "inconsistent_data_periods",
            "details": inconsistent_periods,
            "message": "同じ種類のデータでも部門レポートごとに参照期間が異なります。期間を揃えるか、差を考慮して比較してください。",
        })
    if dataset_integrity_issues:
        issues.append({
            "type": "dataset_integrity",
            "details": dataset_integrity_issues,
            "message": "市場データに同一観測日の重複、または不正なOHLC値が見つかりました。元データを確認してください。",
        })
    if subject_mismatches:
        issues.append({
            "type": "report_dataset_subject_mismatch",
            "details": subject_mismatches,
            "message": "部門レポートの対象銘柄と入力データセットの対象銘柄が一致しません。異なる対象のデータを根拠として混在させないでください。",
        })
    if report_subject_mismatches:
        issues.append({
            "type": "upstream_report_subject_mismatch",
            "details": report_subject_mismatches,
            "message": "レポートと上流レポートの対象銘柄が一致しません。異なる対象の分析を同一の根拠系列として扱わないでください。",
        })
    if metadata_conflicts:
        issues.append({
            "type": "inconsistent_data_metadata",
            "details": metadata_conflicts,
            "message": "同じ種類・同じ対象のデータで単位、通貨、タイムゾーン、市場、時間軸のメタデータが異なります。条件の統一が確認できるまで数値を直接比較しないでください。",
        })
    if incomplete_metadata:
        issues.append({
            "type": "incomplete_data_metadata",
            "details": incomplete_metadata,
            "message": "同じ種類・同じ対象の複数データセットで単位、通貨、タイムゾーン、市場、時間軸の情報が一部欠けています。欠損を同一条件とみなさず、比較前に元データを確認してください。",
        })
    if inconsistent_observation_dates:
        issues.append({
            "type": "inconsistent_dataset_observation_dates",
            "details": inconsistent_observation_dates,
            "message": "同じ種類・同じ対象の入力データで観測時点が異なります。部門間の比較では各データの観測時点を確認し、同一時点の分析として扱わないでください。",
        })
    for item_id in package.get("missing_dataset_ids") or []:
        unverified.append({"type": "missing_dataset_reference", "id": item_id})
    for item_id in package.get("missing_report_ids") or []:
        unverified.append({"type": "missing_report_reference", "id": item_id})
    return {
        "report_count": len(reports), "dataset_count": len(datasets),
        "subject_distribution": dict(subject_counts),
        "department_report_counts": dict(department_counts),
        "report_status_counts": dict(report_status_counts),
        "signal_distribution": dict(signal_counts), "department_confidence": department_confidence, "issues": issues,
        "period_coverage": period_coverage, "dataset_integrity_issues": dataset_integrity_issues,
        "dataset_freshness": freshness_items,
        "inconsistent_observation_dates": inconsistent_observation_dates,
        "limitations": limitations, "unverified_items": unverified,
        "notice": "この比較はレポート間の差異・不足を可視化するもので、シグナルの優劣判定や投資判断ではありません。",
    }
