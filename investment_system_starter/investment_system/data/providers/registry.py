from investment_system.data.providers.yahoo_finance import YahooFinanceProvider
from investment_system.data.providers.coverage import list_data_coverage


PROVIDERS = {
    "yahoo_finance": YahooFinanceProvider,
}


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


def get_data_coverage():
    return list_data_coverage()
