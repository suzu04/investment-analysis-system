from investment_system.data.providers.yahoo_finance import YahooFinanceProvider
from investment_system.data.providers.yahoo_fundamentals import YahooFinanceFundamentalProvider
from investment_system.data.providers.coverage import list_data_coverage


PROVIDERS = {
    "yahoo_finance": YahooFinanceProvider,
}

FUNDAMENTAL_PROVIDERS = {
    "yahoo_finance": YahooFinanceFundamentalProvider,
}


def get_provider(name: str):
    provider_class = PROVIDERS.get(name)
    if provider_class is None:
        supported = ", ".join(sorted(PROVIDERS))
        raise ValueError(f"未対応のデータ提供元です: {name} (対応: {supported})")
    return provider_class()


def get_fundamental_provider(name: str):
    provider_class = FUNDAMENTAL_PROVIDERS.get(name)
    if provider_class is None:
        supported = ", ".join(sorted(FUNDAMENTAL_PROVIDERS))
        raise ValueError(f"財務データに未対応の提供元です: {name} (対応: {supported})")
    return provider_class()


def list_providers():
    names = sorted(set(PROVIDERS) | set(FUNDAMENTAL_PROVIDERS))
    return [
        {
            "name": name,
            "description": "Yahoo Financeの日足株価・財務/バリュエーションデータ（yfinance経由）",
            "requires_api_key": False,
            "supported_dataset_types": sorted(
                (["market"] if name in PROVIDERS else [])
                + (["fundamental"] if name in FUNDAMENTAL_PROVIDERS else [])
            ),
            "limitations": [
                "非公式の公開APIを利用",
                "財務項目は銘柄により欠損し、更新時点・定義が異なる場合がある",
                "データの完全性・継続性・遅延を保証しない",
            ],
        }
        for name in names
    ]


def get_data_coverage():
    return list_data_coverage()
