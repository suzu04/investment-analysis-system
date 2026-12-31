from investment_system.data.providers.yahoo_finance import YahooFinanceProvider


PROVIDERS = {
    "yahoo_finance": YahooFinanceProvider,
}

# This catalog describes what the application can currently acquire, not every
# dataset a provider may advertise. Unconnected services are never marked active.
DATA_COVERAGE = [
    {
        "dataset_type": "market_ohlcv",
        "label": "株価・指数の日足OHLCV",
        "status": "available",
        "provider": "yahoo_finance",
        "access": "public_best_effort",
        "api_key_required": False,
        "license_note": "非公式公開データ。商用・再配布条件は別途確認が必要。",
        "limitations": [
            "日足のみ。リアルタイム・板・約定データではない。",
            "完全性、継続性、遅延、調整方法を保証しない。",
            "投資判断の唯一の根拠にしない。",
        ],
    },
    {
        "dataset_type": "fundamentals",
        "label": "企業財務・バリュエーション",
        "status": "partial",
        "provider": None,
        "access": "manual_import_or_future_adapter",
        "api_key_required": None,
        "license_note": "現在、専用の安定した取得アダプターは未接続。",
        "limitations": [
            "Yahoo Financeの一部項目を取得できる場合があるが、現行の取得APIとして保証しない。",
            "決算期・会計基準・通貨・更新日を明示したデータ投入が必要。",
        ],
    },
    {
        "dataset_type": "earnings_guidance",
        "label": "決算・業績予想・会社ガイダンス",
        "status": "unavailable",
        "provider": None,
        "access": "manual_import_or_future_adapter",
        "api_key_required": None,
        "license_note": "専用提供元未接続。",
        "limitations": ["発表日時、対象期間、修正履歴を保持する必要がある。"],
    },
    {
        "dataset_type": "macro_rates_fx",
        "label": "経済指標・金利・為替",
        "status": "unavailable",
        "provider": None,
        "access": "manual_import_or_future_adapter",
        "api_key_required": None,
        "license_note": "専用提供元未接続。",
        "limitations": ["公表日時と対象期間を分け、改定値を履歴保存する必要がある。"],
    },
    {
        "dataset_type": "investor_flows",
        "label": "投資主体別売買・ETF資金流出入",
        "status": "unavailable",
        "provider": None,
        "access": "manual_import_or_future_adapter",
        "api_key_required": None,
        "license_note": "公式統計・商品提供元データ等の接続が必要。",
        "limitations": ["公表頻度・集計範囲・推計値の有無を保持する必要がある。"],
    },
    {
        "dataset_type": "derivatives",
        "label": "先物・オプション・IV・建玉",
        "status": "unavailable",
        "provider": None,
        "access": "paid_or_official_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "取引所・データベンダーの契約、利用範囲確認が必要。",
        "limitations": [
            "限月、権利行使価格、コール/プット、建玉、出来高、IVの定義を統一する必要がある。",
            "無料株価データで代替できない。",
        ],
    },
    {
        "dataset_type": "news_events",
        "label": "ニュース・企業イベント・経済イベント",
        "status": "unavailable",
        "provider": None,
        "access": "licensed_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "ニュース本文・見出しの保存と再配布には利用条件確認が必要。",
        "limitations": ["発生時刻、報道時刻、対象企業、出典URLを区別する必要がある。"],
    },
]


def get_provider(name: str):
    provider_class = PROVIDERS.get(name)
    if provider_class is None:
        supported = ", ".join(sorted(PROVIDERS))
        raise ValueError(f"未対応のデータ提供元です: {name} (対応: {supported})")
    return provider_class()


def list_providers():
    return [
        {
            "name": name,
            "description": "Yahoo Financeの日足株価データ（yfinance経由）",
            "requires_api_key": False,
            "supported_dataset_types": ["market_ohlcv"],
            "limitations": [
                "非公式の公開APIを利用",
                "個人の調査・検証用途向け",
                "データの完全性・継続性・遅延を保証しない",
            ],
        }
        for name in sorted(PROVIDERS)
    ]


def list_data_coverage():
    return {
        "coverage": DATA_COVERAGE,
        "summary": {
            "available": sum(x["status"] == "available" for x in DATA_COVERAGE),
            "partial": sum(x["status"] == "partial" for x in DATA_COVERAGE),
            "unavailable": sum(x["status"] == "unavailable" for x in DATA_COVERAGE),
        },
        "notice": "未接続のデータ種別は取得可能と表示しません。手動取込または契約済み提供元の接続が必要です。",
    }
