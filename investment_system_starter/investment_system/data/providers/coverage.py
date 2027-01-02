from investment_system.data.providers.yahoo_finance import YahooFinanceProvider


PROVIDERS = {
    "yahoo_finance": YahooFinanceProvider,
}

# This catalog describes what the application can currently acquire, not every
# dataset a provider may advertise. Unconnected services are never marked active.
DATA_COVERAGE = [
    {
        "dataset_type": "market",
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
        "dataset_type": "sector_membership",
        "label": "セクター構成銘柄・業種分類",
        "status": "unavailable",
        "provider": None,
        "access": "official_or_manual_import",
        "api_key_required": None,
        "license_note": "指数・業種分類の提供元と再配布条件を確認する。",
        "limitations": ["基準日、分類体系、構成変更履歴、銘柄コード体系を保持する必要がある。"],
    },
    {
        "dataset_type": "fundamental",
        "label": "企業財務・バリュエーション",
        "status": "partial",
        "provider": "yahoo_finance",
        "access": "public_best_effort",
        "api_key_required": False,
        "license_note": "Yahoo Financeの非公式公開データ。商用・再配布条件は別途確認が必要。",
        "limitations": [
            "yfinanceの企業情報から取得できる財務・バリュエーション項目のみを登録する。",
            "銘柄により項目欠損があり、決算期・会計基準・通貨・更新時点を独立確認する必要がある。",
            "公式開示・契約データの代替や、投資判断の唯一の根拠にはしない。",
        ],
    },
    {
        "dataset_type": "earnings",
        "label": "決算・業績予想・会社ガイダンス",
        "status": "unavailable",
        "provider": None,
        "access": "manual_import_or_future_adapter",
        "api_key_required": None,
        "license_note": "専用提供元未接続。",
        "limitations": ["発表日時、対象期間、修正履歴を保持する必要がある。"],
    },
    {
        "dataset_type": "macro",
        "label": "経済指標・金利・為替",
        "status": "partial",
        "provider": "bank_of_japan",
        "access": "official_public_api",
        "api_key_required": False,
        "license_note": "日本銀行の時系列統計API。系列コードの選定と統計ごとの利用条件・定義確認が必要。",
        "limitations": [
            "現在の自動取得は利用者が指定した日本銀行の系列コードに限定する。",
            "金利・為替・物価・マネー等で系列ごとに頻度・単位・公表時点が異なる。",
            "日本銀行以外の統計やGDP・雇用統計等は別の提供元接続が必要。",
            "公表日時と対象期間を分け、改定値を履歴保存する必要がある。",
        ],
    },
    {
        "dataset_type": "flow",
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
        "dataset_type": "guidance",
        "label": "会社ガイダンス・業績予想修正",
        "status": "unavailable",
        "provider": None,
        "access": "manual_import_or_future_adapter",
        "api_key_required": None,
        "license_note": "専用提供元未接続。",
        "limitations": ["発表日時、対象期間、修正前後の値を保持する必要がある。"],
    },
    {
        "dataset_type": "options_surface",
        "label": "オプションIV・ボラティリティ曲面",
        "status": "unavailable",
        "provider": None,
        "access": "paid_or_official_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "取引所・データベンダー契約と利用範囲確認が必要。",
        "limitations": ["限月・権利行使価格・観測時刻・IV算出方式を統一する必要がある。"],
    },
    {
        "dataset_type": "futures",
        "label": "先物価格・限月・出来高",
        "status": "unavailable",
        "provider": None,
        "access": "paid_or_official_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "取引所・データベンダー契約と利用範囲確認が必要。",
        "limitations": ["限月交代・ロール処理・現物とのベーシスを保持する必要がある。"],
    },
    {
        "dataset_type": "positioning",
        "label": "建玉・ポジショニング",
        "status": "unavailable",
        "provider": None,
        "access": "paid_or_official_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "公式統計または契約済みデータが必要。",
        "limitations": ["公表日とポジション基準日を区別する必要がある。"],
    },
    {
        "dataset_type": "etf_flows",
        "label": "ETF資金流出入",
        "status": "unavailable",
        "provider": None,
        "access": "provider_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "ETF運用会社等のデータ利用条件確認が必要。",
        "limitations": ["純資産変化と実際の資金流出入を混同しない。"],
    },
    {
        "dataset_type": "margin_credit",
        "label": "信用・証拠金データ",
        "status": "unavailable",
        "provider": None,
        "access": "official_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "取引所・証券取引所等の公表データを確認する。",
        "limitations": ["週次・日次など公表頻度と集計対象を明示する。"],
    },
    {
        "dataset_type": "corporate_actions",
        "label": "企業アクション・配当・分割",
        "status": "unavailable",
        "provider": None,
        "access": "provider_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "権利落ち・調整済み価格との整合性確認が必要。",
        "limitations": ["発表日・権利日・効力発生日を区別する。"],
    },
    {
        "dataset_type": "liquidity",
        "label": "流動性・売買コスト",
        "status": "unavailable",
        "provider": None,
        "access": "paid_or_official_feed_or_manual_import",
        "api_key_required": None,
        "license_note": "板・約定・コストデータの利用契約確認が必要。",
        "limitations": ["OHLCVのみから板の厚さや実際のスリッページを断定しない。"],
    },
    {
        "dataset_type": "portfolio_input",
        "label": "ポートフォリオ保有明細・評価額入力",
        "status": "unavailable",
        "provider": None,
        "access": "user_input_or_derived_dataset",
        "api_key_required": False,
        "license_note": "利用者の保有情報を明示的に登録する入力データ。外部提供元から自動取得するデータではない。",
        "limitations": [
            "保有銘柄・数量・評価額または構成比を登録する。",
            "評価時点・通貨・現金・評価額の算出方法を明示する。",
        ],
    },
    {
        "dataset_type": "trade_planning_input",
        "label": "売買シナリオ・資金制約入力",
        "status": "unavailable",
        "provider": None,
        "access": "user_input_or_manual_import",
        "api_key_required": False,
        "license_note": "利用者が設定するシナリオ入力。外部提供元から自動取得するデータではない。",
        "limitations": [
            "エントリー・損切り・目標価格、資金、許容損失率、最大投資比率、売買単位を利用者が指定する。",
            "シナリオ価格の妥当性や実際の約定可能性は保証しない。",
        ],
    },
    {
        "dataset_type": "technical_inputs",
        "label": "テクニカル分析用派生データ",
        "status": "unavailable",
        "provider": None,
        "access": "derived_from_market_dataset",
        "api_key_required": False,
        "license_note": "市場データの調整方式と期間を継承する。",
        "limitations": ["入力市場データのIDと計算条件を記録する。"],
    },
    {
        "dataset_type": "news",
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
            "description": "Yahoo Financeの日足株価・財務/バリュエーションデータ（yfinance経由）",
            "requires_api_key": False,
            "supported_dataset_types": ["market_ohlcv", "fundamental"],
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
