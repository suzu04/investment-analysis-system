# Investment Analysis System

Colabで開発・検証するためのモジュール型投資分析システムです。各専門部門は共通スキーマを使い、データは共通DB/APIを介して受け渡します。

> **現在の完成範囲:** 分析基盤・6部門のルールベース分析・相関する分析部門の重複抑制・統合判断・リスク評価・履歴共分散によるポートフォリオリスク・レビュー用配分計画・複数snapshot統合バックテスト・ダッシュボード・API・自動テストに加え、Yahoo Finance経由の日足株価取得アダプターを実装しています。十分な過去検証、実運用向け注文管理、監視・アラートは別途設定・拡張が必要です。投資判断や売買を保証するものではなく、自動発注は行いません。

## 構成

- `app/`: FastAPIアプリとAPIルート
- `investment_system/common/`: 共通スキーマ
- `investment_system/data/`: SQLAlchemy DB・Repository・Service・外部データプロバイダー
- `investment_system/departments/`: market / macro / flows / technical / fundamental / quant
- `investment_system/engines/`: 統合判断・リスク評価
- `investment_system/portfolio/`: 資金配分・レビュー用実行計画・共分散ベースのポートフォリオリスク
- `investment_system/backtesting/`: リターン・リスク指標
- `tests/`: 自動テスト
- `../colab/Investment_System_Validation.ipynb`: Colab一括検証Notebook
- `.github/workflows/python-tests.yml`: GitHub Actions CI

## Colabでセットアップ

最短手順はリポジトリの `colab/Investment_System_Validation.ipynb` をColabで開き、検証セルを実行する方法です。このNotebookは専用フォルダ・専用SQLite DBを使用し、既存の作業フォルダとDBを変更しません。 [ソースコード一式（ZIP）](https://github.com/suzu04/investment-analysis-system/archive/refs/heads/build/risk-backtesting-v1.zip) からも取得できます。

手動でセットアップする場合、GitHubの検証ブランチから取得します:

```python
!git clone -b build/risk-backtesting-v1 https://github.com/suzu04/investment-analysis-system.git
%cd /content/investment-analysis-system/investment_system_starter
!pip install -r requirements.txt
!pip install -e .
!pytest -q
```

FastAPI起動後、ブラウザで `http://localhost:8000/dashboard` を開くとWebダッシュボードを表示します。トップページ `/` からも移動できます。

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
| GET | `/api/v1/data/providers` | 利用可能な外部データ提供元 |
| POST | `/api/v1/data/fetch/market` | 外部から日足株価を取得して共通DBへ保存 |
| POST / GET | `/api/v1/data/sources` | データソース登録・一覧 |
| POST / GET | `/api/v1/data/{dataset}` | データセット保存・検索 |
| POST | `/api/v1/analysis/demo` | リクエスト内データで分析（履歴保存なし） |
| POST | `/api/v1/analysis/run` | リクエスト内データで分析・履歴保存 |
| POST | `/api/v1/analysis/run-from-db` | DBの最新データを読み込み分析・履歴保存 |
| POST | `/api/v1/risk/assess` | リスク評価 |
| POST | `/api/v1/portfolio/allocate` | 上限付き均等配分 |
| POST | `/api/v1/portfolio/execution-plan` | 最新統合分析と市場価格に基づくレビュー用売買計画 |
| POST | `/api/v1/portfolio/risk` | 保有銘柄の共通取引日リターンによる実現ポートフォリオリスク |
| POST | `/api/v1/backtesting/metrics` | リターン・ボラティリティ・Sharpe・最大DD |
| POST | `/api/v1/backtesting/run` | 共通DBの複数snapshotを統合した市場データによる売買シミュレーション |
| GET | `/dashboard` | ブラウザで開くWebダッシュボード |
| GET | `/api/v1/dashboard/overview` | データ品質・最新統合判断・接続状態を含む概要 |

### 日足株価の取得

`POST /api/v1/data/fetch/market` に次の形式で送信します。

```json
{
  "symbol": "7203.T",
  "market": "JP",
  "start": "2025-01-01",
  "end": "2026-01-01",
  "provider": "yahoo_finance",
  "interval": "1d"
}
```

- `start` は含み、`end` は含まない期間指定です。
- 日本株はYahoo Finance形式の例として `7203.T`、米国株は `AAPL`、日経平均は `^N225`、ドル円は `JPY=X` などを指定します。実際に利用できるシンボルは提供元側で確認してください。
- 現バージョンは日足のみです。
- OHLCは未調整価格、`adjusted_close` は調整後終値として別々に保存します。
- 取得データは既存の `market` データセットに保存されるため、別DBは作りません。
- 取得後は `POST /api/v1/analysis/run-from-db` で同じ銘柄のデータを分析できます。

### DBから分析する基本手順

1. `POST /api/v1/data/fetch/market` または `POST /api/v1/data/market` でデータを保存します。
2. payloadには、分析部門が利用する行データを `{"records": [...]}` の形式で格納します。
3. `POST /api/v1/analysis/run-from-db` に銘柄コードと対象datasetを渡します。

例:

```json
{
  "symbol": "7203.T",
  "market": "JP",
  "timeframe": "1d",
  "datasets": ["market"]
}
```

対応datasetは `market`, `fundamental`, `macro`, `flow`, `flows` です。データが未登録のdatasetは読み飛ばされ、各部門は利用可能なデータに基づいて結果を返します。

## データ項目の目安

- market: `close`, 任意で `date`, `volume`
- fundamental: `revenue_growth`, `earnings_growth`, `roe`, `pe`, `pb`, `debt_to_equity`
- macro: `gdp_growth`, `inflation`, `policy_rate_change`, `unemployment_change`, `fx_change_pct`
- flows: `net_flow`, `flow_pct`, `positioning_change`, `institutional_net`, `etf_flow`

単位・符号・期間はデータ提供元に合わせて統一してください。分析部門の初期スコアはルールベースであり、業種差や各市場固有の会計・制度を完全には補正しません。

## データ提供元の注意

初期プロバイダーはyfinance経由のYahoo Financeです。yfinanceはYahoo公式・提携サービスではなく、Yahooの公開APIを利用する非公式ライブラリで、Yahoo側はAPIを個人利用向けと説明しています。利用条件、データの正確性・完全性・遅延、取得制限を確認し、投資判断や商用配信の唯一の根拠にしないでください。将来は公式API・契約データへ差し替えられるよう、プロバイダーを独立したアダプターとして実装しています。

## データ鮮度の初期基準

市場7日、資金フロー14日、マクロ45日、ファンダメンタル180日を初期上限とし、基準日がないデータは鮮度不明として利用不可扱いにします。基準は `investment_system/data/freshness.py` で管理し、データ提供元の更新頻度や休場日に合わせて見直してください。

## テスト

```bash
pytest -q
```

GitHub Actionsは `build/risk-backtesting-v1` へのpushと `feature/analysis-engine-v1` 向けpull requestでテストを実行します。

## 操作マニュアル

詳しいColabセットアップ、画面の見方、データ取得、分析・リスク評価・ポートフォリオ計画・バックテストの実行手順は [`docs/操作マニュアル.md`](../docs/操作マニュアル.md) を参照してください。

## 運用上の注意

- 実データAPIのキーや契約データは利用者側で設定してください。
- データの鮮度・欠損・単位・出所を必ず確認してください。
- 過去データによる検証では、先読みバイアス、survivorship bias、取引コスト、スリッページ、税金を考慮してください。
- 統合判断は4つの独立データ領域（市場価格・マクロ・資金フロー・財務）を基準にし、同じ市場価格系列を使う部門の重複加算を抑制します。不足領域はpartialとrisk_flagsで示します。confidenceはルールベースの相対指標であり、正解確率ではありません。
- 統合判断は複数部門の簡易スコア集約であり、将来予測や投資推奨ではありません。
- 注文API・証券口座への自動発注は実装していません。
