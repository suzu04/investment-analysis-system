# Investment Analysis System

Colabで開発・検証するためのモジュール型投資分析システムです。各専門部門は共通スキーマを使い、データは共通DB/APIを介して受け渡します。

> **現在の完成範囲:** 分析基盤・6部門のルールベース分析・統合判断・基本リスク評価・均等配分・基本バックテスト指標・API・テストを実装しています。実データプロバイダー接続、十分な過去検証、実運用向け注文管理、監視・アラートは別途設定・拡張が必要です。投資判断や売買を保証するものではなく、自動発注は行いません。

## 構成

- `app/`: FastAPIアプリとAPIルート
- `investment_system/common/`: 共通スキーマ
- `investment_system/data/`: SQLAlchemy DB・Repository・Service
- `investment_system/departments/`: market / macro / flows / technical / fundamental / quant
- `investment_system/engines/`: 統合判断・リスク評価
- `investment_system/portfolio/`: 資金配分
- `investment_system/backtesting/`: リターン・リスク指標
- `tests/`: 自動テスト
- `.github/workflows/tests.yml`: GitHub Actions CI

## Colabでセットアップ

GitHubの開発ブランチから取得する場合:

```python
!git clone -b feature/analysis-engine-v1 https://github.com/suzu04/investment-analysis-system.git
%cd /content/investment-analysis-system/investment_system_starter
!pip install -r requirements.txt
!pip install -e .
!pytest -q
```

FastAPI起動:

```python
!uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Colab上で外部からAPIへアクセスするには、別途Colabのポート公開方法が必要です。

## API

アプリのOpenAPI仕様は `/docs`、稼働確認は `/health` です。APIは `/api/v1` 配下です。

| Method | Endpoint | 用途 |
|---|---|---|
| GET | `/api/v1/system/modules` | モジュール一覧 |
| POST / GET | `/api/v1/data/sources` | データソース登録・一覧 |
| POST / GET | `/api/v1/data/{dataset}` | データセット保存・検索 |
| POST | `/api/v1/analysis/demo` | リクエスト内データで分析（履歴保存なし） |
| POST | `/api/v1/analysis/run` | リクエスト内データで分析・履歴保存 |
| POST | `/api/v1/analysis/run-from-db` | DBの最新データを読み込み分析・履歴保存 |
| POST | `/api/v1/risk/assess` | リスク評価 |
| POST | `/api/v1/portfolio/allocate` | 上限付き均等配分 |
| POST | `/api/v1/backtesting/metrics` | リターン・ボラティリティ・Sharpe・最大DD |
| GET | `/api/v1/dashboard/overview` | DB蓄積件数・稼働概要 |

### DBから分析する基本手順

1. `POST /api/v1/data/market` などでデータを保存します。
2. payloadには、分析部門が利用する行データを `{"records": [...]}` の形式で格納します。
3. `POST /api/v1/analysis/run-from-db` に銘柄コードと対象datasetを渡します。

例:

```json
{
  "symbol": "7203",
  "market": "JP",
  "timeframe": "1d",
  "datasets": ["market", "fundamental", "macro", "flows"]
}
```

対応datasetは `market`, `fundamental`, `macro`, `flow`, `flows` です。`flow` と `flows` は同じDBテーブルを参照します。データが未登録のdatasetは読み飛ばされ、各部門は利用可能なデータに基づいて結果を返します。

## データ項目の目安

- market: `close`, 任意で `date`, `volume`
- fundamental: `revenue_growth`, `earnings_growth`, `roe`, `pe`, `pb`, `debt_to_equity`
- macro: `gdp_growth`, `inflation`, `policy_rate_change`, `unemployment_change`, `fx_change_pct`
- flows: `net_flow`, `flow_pct`, `positioning_change`, `institutional_net`, `etf_flow`

単位・符号・期間はデータ提供元に合わせて統一してください。分析部門の初期スコアはルールベースであり、業種差や各市場固有の会計・制度を完全には補正しません。

## テスト

```bash
pytest -q
```

GitHub Actionsは開発ブランチへのpushとmain向けpull requestでテストを実行します。

## 運用上の注意

- 実データAPIのキーや契約データは利用者側で設定してください。
- データの鮮度・欠損・単位・出所を必ず確認してください。
- 過去データによる検証では、先読みバイアス、 survivorship bias、取引コスト、スリッページ、税金を考慮してください。
- 統合判断は複数部門の簡易スコア集約であり、将来予測や投資推奨ではありません。
- 注文API・証券口座への自動発注は実装していません。
