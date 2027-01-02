# Investment Analysis System

専門部門ごとの分析と研究資料を共通データ基盤でつなぐ投資リサーチワークスペースです。データ取得・手動取込・分析レポート・根拠の参照関係を一元管理し、選択した資料を外部AIへ渡せます。

> **現在の実装範囲:** 14部門の定義、共通データセット・部門レポートの保存、部門別分析実行（市場・マクロ・市場構造・資金フロー・セクター・先行指標/銘柄発見・企業・テクニカル・クオンツ・リスク・ポートフォリオ・売買戦略の12部門）、統括・情報管理と統合分析資料の2ワークフロー、外部分析レポート登録、手動データ一括取込、レポートと根拠データの参照追跡、AI向けMarkdown資料出力、ダッシュボードを実装しています。外部データの自動取得はYahoo Financeの日足市場・企業財務データと、日本銀行時系列統計APIのマクロ系列（系列コード指定）に対応します。先物・オプション・投資主体別フロー等は公式・契約データまたは手動取込が必要です。自動投資判断・自動発注は行いません。

## 構成

- `app/`: FastAPIアプリとAPIルート
- `investment_system/common/`: 共通スキーマ
- `investment_system/data/`: SQLAlchemy DB・Repository・Service・外部データプロバイダー
- `investment_system/departments/`: 12 independent analyzers (market / macro / market_structure / flows / sector / discovery / company / technical / quant / risk / portfolio / trade_planning), plus the overall and research-pack management workflows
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
| GET | `/api/v1/data/providers` | 利用可能な外部データ提供元 |
| POST | `/api/v1/data/fetch/market` | 1銘柄の日足株価を取得して共通DBへ保存 |
| POST | `/api/v1/data/fetch/market/batch` | 最大50銘柄の日足株価を個別に取得・保存 |
| GET | `/api/v1/data/providers/bank-of-japan/series` | 日本銀行の系列コード・単位・頻度・収録期間を検索 |
| POST | `/api/v1/data/fetch/macro` | 日本銀行の指定系列を取得して共通DBへ保存 |
| POST | `/api/v1/data/import/jpx/weekly` | JPX投資部門別週次データ（正規化済み）を共通DBへ保存 |
| POST / GET | `/api/v1/data/sources` | データソース登録・一覧 |
| POST / GET | `/api/v1/data/{dataset}` | データセット保存・検索 |
| POST | `/api/v1/analysis/demo` | リクエスト内データで分析（履歴保存なし） |
| POST | `/api/v1/analysis/run` | リクエスト内データで分析・履歴保存 |
| POST | `/api/v1/analysis/run-from-db` | DBの最新データを読み込み分析・履歴保存 |
| POST | `/api/v1/risk/assess` | リスク評価 |
| POST | `/api/v1/portfolio/allocate` | 上限付き均等配分 |
| POST | `/api/v1/backtesting/metrics` | リターン・ボラティリティ・Sharpe・最大DD |
| POST | `/api/v1/backtesting/run` | 共通DBの日足データで移動平均戦略を検証し、損益曲線・売買履歴・買い持ち比較を返す |
| GET | `/api/v1/dashboard/overview` | DB蓄積件数・稼働概要 |
| POST | `/api/v1/system/overview-report` | データ鮮度・品質・提供元・14部門・レポート状況を集計してoverallレポートとして保存 |
| POST | `/api/v1/departments/analyze-all` | 12部門の独立分析を対象ごとに一括実行し、個別レポートとして保存 |


### DB保存データを使ったバックテスト

先に対象銘柄の日足OHLCVを共通DBへ保存し、`POST /api/v1/backtesting/run` を実行します。価格データが不足している場合はエラーにし、取得できた期間・品質・警告を結果に含めます。

```json
{
  "symbol": "7203.T",
  "start": "2025-01-06",
  "end": "2026-12-18",
  "short_window": 20,
  "long_window": 60,
  "initial_capital": 1000000,
  "commission_rate": 0.001,
  "slippage_rate": 0.0005,
  "risk_free_rate": 0.0,
  "lot_size": 100
}
```

- シグナルは当日の終値で計算し、約定は翌営業日の始値とします。
- 手数料・スリッページ・売買単位を反映し、ロングオンリーで検証します。
- Sharpe比は指定した年率リスクフリー金利（既定値0%）を考慮します。
- 戦略の最終評価額・年率リターン・年率ボラティリティ・Sharpe比・最大ドローダウンと、同期間の買い持ち比較を返します。
- 配当・税金・資金調達費用・市場インパクト・企業行動の独立補正は含みません。買い持ち比較は初日始値で買付し、最終日終値で評価します。
- これは研究用シミュレーションです。自動発注・証券口座接続・注文承認は行いません。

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

### 日本銀行マクロ統計の取得

日本銀行の時系列統計APIはAPIキー不要です。まず系列メタデータを検索し、実在する系列コード・頻度・単位を確認します。

`GET /api/v1/data/providers/bank-of-japan/series?db_name=FM01&q=コール`

取得対象の系列コードを確認した後、次の形式で保存します。

```json
{
  "db_name": "FM01",
  "series_codes": ["確認済みの系列コード"],
  "frequency": "M",
  "start_period": "202501",
  "end_period": "202612"
}
```

送信先: `POST /api/v1/data/fetch/macro`

- `db_name` は日本銀行APIの統計DB名、`series_codes` はメタデータAPIで確認した系列コードです。
- `frequency` は `M`（月次）、`Q`（四半期）、`CY` / `FY`（年次）、`CH` / `FH`（半期）、`W`（週次）、`D`（日次）です。
- 開始・終了期は系列頻度に合う形式を指定します。月次・週次・日次はYYYYMM、四半期はYYYYQQ、年次はYYYYです。
- 1回の取得は最大250系列、6万観測を超えないよう期間を指定してください。上限超過時は不完全なデータを保存せずエラーにします。
- 複数系列の単位・頻度・定義は自動換算しません。異なる系列を合算・比較する前に統計メタデータを確認してください。
- 同じDBの系列は1回の取得でまとめて指定してください。別DBを取得すると、既存DBの最新系列を保持したまま統合マクロスナップショットを更新します。同一DBを再取得した場合は、そのDBのデータだけを新しい取得結果に置き換えます。
- 現時点の自動取得範囲は日本銀行の指定系列です。GDP・雇用統計など日本銀行以外の統計は別途接続が必要です。

#### 実装済みの主要系列（コードはDBごとに指定）

| DB | 系列コード | 内容 | 頻度 |
|---|---|---|---|
| FM01 | `STRDCLUCON` / `STRDCLUCONH` / `STRDCLUCONL` / `STRDCLUCV` | 無担保コールO/N金利・高値・安値・取引量 | 日次 |
| FM08 | `FXERD05` | 東京市場ドル円スポット（17時時点） | 日次 |
| MD02 | `MAM1YAM2M2MO` | マネーストックM2前年比 | 月次 |
| PR01 | `PRCG20_2200000000%` | 国内企業物価指数・総平均前年比 | 月次 |
| CO | `TK99F1000601GCQ01000` / `TK99F2000601GCQ01000` | 短観・大企業製造業／非製造業の業況判断DI（実績） | 四半期 |
| IR01 | `MADR1Z@D` | 基準割引率および基準貸付利率 | 日次 |

系列コード・名称・頻度は日本銀行の「主要時系列統計データ表・掲載データ一覧」を基準にしています。取得前に必ずメタデータAPIでも単位と収録期間を確認してください。

#### マクロ指標の扱い

- 無担保コールO/N金利は政策金利そのものではなく、短期金融市場の代理指標です。64観測点の変化を約3か月の変化として扱います。
- ドル円は最新値と約3か月変化率を参考指標として保持しますが、輸出入構造等により影響方向が異なるため汎用スコアには含めません。
- M2前年比と企業物価指数前年比は別々の参考指標として保持します。企業物価指数を消費者物価指数や物価目標と同一視しません。
- 短観DIは企業の判断に関する調査値です。大企業製造業・非製造業を別々に保持し、簡易スコアに使用します。
- 基準割引率および基準貸付利率は政策金利変化として扱いません。

### JPX週次Excelの原本保存

JPX公式ページに週次Excelが掲載された後、原本と取得時点のSHA-256を保存できます。

プロジェクトのルート（`investment_system_starter`）で実行します。

```bash
python scripts/archive_jpx_weekly.py
```

- 保存先: `data/raw/jpx/weekly/`
- ファイル名に週次期間とSHA-256先頭12桁を付け、訂正・差替え前後の原本を上書きせず保持します。
- 同じ原本を再取得した場合は重複保存しません。
- 原本と同名のJSONマニフェストに公式URL、対象期間、取得時刻、SHA-256を記録します。
- JPX公式ページにファイルが未掲載の場合は取得処理がエラーになります。公開前のファイル名やURLを推測して取得することはありません。
- 保存後、シート名・行列数・結合セル・非空セルの座標と値をJSONで出力します（初期上限120行×40列）。これにより実ファイルの構造を確認してから安全にパーサーを実装できます。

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

対応datasetは `market`, `fundamental`, `macro`, `flow`, `flows`, `derivatives`, `futures`, `options_surface`, `positioning` です。市場構造系の汎用データは共通スナップショットから読み込みます。フローは対象銘柄のデータを優先し、見つからない場合は市場全体のデータも参照します。データが未登録のdatasetは読み飛ばされ、各部門は利用可能なデータに基づいて結果を返します。

### 12部門の独立分析を一括実行

対象銘柄の共通スナップショットを登録した後、次のAPIで12部門を個別に実行できます。部門ごとに別レポートが保存され、入力データが不足した部門は部分レポートになります。

```json
{
  "subject": "7203.T"
}
```

送信先: `POST /api/v1/departments/analyze-all`

特定部門だけを実行する場合は `department_ids` に `["market", "flows"]` のように指定します。1部門の失敗は他部門の実行を止めず、成功・失敗を個別に返します。部門間の投票や最終投資判断は行いません。

## データ項目の目安

- market: `close`, 任意で `date`, `volume`
- fundamental: `revenue_growth`, `earnings_growth`, `roe`, `pe`, `pb`, `debt_to_equity`
- macro: `gdp_growth`, `inflation`, `policy_rate_change`, `unemployment_change`, `fx_change_pct`
- flows: `net_flow`, `flow_pct`, `positioning_change`, `institutional_net`, `etf_flow`

単位・符号・期間はデータ提供元に合わせて統一してください。分析部門の初期スコアはルールベースであり、業種差や各市場固有の会計・制度を完全には補正しません。

### 分析手法の確信度と入力データの信頼性

分析レポートでは、分析手法側の `confidence` / `method_confidence` と、入力データ側の `input_data_reliability` を分けて記録します。複数データを使う部門はデータセット別の内訳も保持し、最も低い入力値を保守的な全体値として表示します。データ鮮度は `data_as_of` を使って別に評価します。これらは診断用の参考値であり、予測が当たる確率や投資推奨を示すものではありません。


## データ提供元の注意

初期プロバイダーはyfinance経由のYahoo Financeです。yfinanceはYahoo公式・提携サービスではなく、Yahooの公開APIを利用する非公式ライブラリで、Yahoo側はAPIを個人利用向けと説明しています。利用条件、データの正確性・完全性・遅延、取得制限を確認し、投資判断や商用配信の唯一の根拠にしないでください。将来は公式API・契約データへ差し替えられるよう、プロバイダーを独立したアダプターとして実装しています。

## Colabで利用する場合

Google Driveへのバックアップ・復元とワークスペース起動をまとめたノートブックを用意しています。

- notebooks/colab_workspace.ipynb

Colabで開き、上から順に実行してください。既存のランタイム内DBがある場合は自動で上書きしません。セッション終了前には最後のバックアップセルを実行してください。

## データ取込・更新ルール

データ種別ごとの共通列、subjectの付け方、品質・状態、更新時の履歴の扱いは docs/data_import_playbook.md にまとめています。新しいデータを登録する前に確認してください。

## DBバックアップ・復元

SQLite DBの整合性を保ったバックアップ、検証、復元用コマンドを用意しています。復元はアプリ停止後に実施し、既存DBを自動退避します。Colabではランタイム内だけでなくGoogle Drive等の永続ストレージにもバックアップを保管してください。

```bash
python scripts/database_ops.py backup
python scripts/database_ops.py verify --path backups/バックアップファイル.sqlite3
```

詳細は docs/operations_and_recovery.md を参照してください。復元には --confirm-restore が必須です。

## テスト

```bash
pytest -q
```

GitHub Actionsは開発ブランチへのpushとmain向けpull requestでテストを実行します。

## 運用上の注意

- 実データAPIのキーや契約データは利用者側で設定してください。
- データの鮮度・欠損・単位・出所を必ず確認してください。
- 過去データによる検証では、先読みバイアス、survivorship bias、取引コスト、スリッページ、税金を考慮してください。
- 統合判断は複数部門の簡易スコア集約であり、将来予測や投資推奨ではありません。
- 注文API・証券口座への自動発注は実装していません。

## ブラウザー画面（研究ワークスペース）

FastAPIを起動した後、ブラウザーで `http://localhost:8000/` を開くと研究ワークスペースを利用できます。

- 14部門の役割・分析実行対応・レポート蓄積状況
- 共通データセットの鮮度・品質・取得状態
- 現在接続されているデータ提供範囲
- Yahoo Financeの日足市場データ取得・保存
- 共通形式の外部データ・手動データ一括登録（JSON、最大500件）
- 外部分析・手動レポートの登録
- レポートが参照する入力データ・上流レポートの追跡
- 複数部門の保存済みレポート選択
- 上流レポートと入力データを含めたMarkdown研究資料の作成・コピー・保存
- 保存済み日足データを使った移動平均バックテスト（翌営業日始値約定、取引コスト、買い持ち比較）

画面は既存APIを利用し、別のデータベースや独立したデータ管理を作りません。データ取得範囲は接続済みプロバイダーの実装に従い、未接続の先物・オプション・資金フロー等を取得済みとは表示しません。

Colabで起動する場合は、起動セルの後にColab側のポート公開手順が別途必要です。ローカル環境では `uvicorn app.main:app --host 127.0.0.1 --port 8000` で起動できます。


## 共通データの手動取込

ダッシュボードの「外部データ・手動データを一括登録」から、共通形式に整えたJSONを登録できます。APIは `POST /api/v1/datasets/batch` です。

- `dataset_type`: `market`, `macro`, `flow`, `fundamental`, `derivatives` などのデータ種別
- `subject`: 銘柄コード、国・地域、指数などの対象
- `provider`: データ提供元または手動取込元
- `data_as_of`: データが示す観測日時・基準日時
- `quality` / `status`: 品質と利用可能状態
- `unit` / `currency` / `timezone_name`: 単位・通貨・タイムゾーン
- `coverage` / `warnings`: 収録範囲と注意事項
- `payload`: 元データを共通形式に整えた内容

一括登録は最大500件です。市場データの複数銘柄取得は `POST /api/v1/data/fetch/market/batch` で最大50銘柄まで指定できます。銘柄ごとに成功・失敗を分け、成功分は保存します。登録時にCSVの列名や単位を推測して変換することはありません。取込前に列・単位・通貨・基準日・出典を確認してください。元データの利用権限と再配布条件も利用者側で確認が必要です。

## セクター分析部門

`sector` は `sector_membership` で銘柄と業種を対応付け、`market` の複数銘柄OHLCVから20営業日モメンタム中央値・プラス銘柄比率・日次騰落・出来高比率を集計します。さらに銘柄別 `fundamental` / `flows` / `earnings` の最新値を業種別に集計し、相対強度ランキングとデータ充足数を出力します。シグナルは中立固定で、投資推奨はしません。

セクター分析用データは同じ `subject`（例: `JP_SECTORS`）で登録し、`market` / `fundamental` / `flows` / `earnings` の各 `payload.records` に `symbol` を含めて複数銘柄を格納してください。`sector_membership` は `symbol`, `sector`（任意で `weight`, `region`）を持つ対応表です。価格モメンタムは構成銘柄の単純中央値であり、時価総額加重指数ではありません。資金フローの通貨・単位・期間、財務データの会計期間を揃えてください。接続済み自動提供元はないため、公式/契約データまたは出典を明記した手動取込が必要です。

## 先行指標・銘柄発見部門

`discovery` は同一の `subject`（例: `JP_UNIVERSE`）に登録した複数銘柄の `market` レコードを横断し、銘柄別20/60営業日モメンタム、直近20本の高値更新、直近5本とその直前20本の出来高比率、20日実現変動率を算出します。結果は指標ごとの順位として出力し、総合買い順位や買い推奨は作りません。

`flow`（別名 `flows`）、`derivatives`、`news` は各レコードに `symbol` を含め、同じsubjectで登録してください。フロー・デリバティブは提供元が明示した数値のみを銘柄別に付加します。ニュースは見出し・日時・出典・URLと提供元センチメントを保持し、見出しから独自の感情判定はしません。OHLCVから先物・オプション・機関投資家フローを推定することもありません。

20営業日モメンタムには21本、60営業日モメンタムには61本の終値が必要です。出来高比率には25本の出来高が必要です。必要本数に満たない指標は未算出とし、ニュース・デリバティブ・資金フローの自動取得アダプターは未接続のため、公式/契約データまたは出典を明記した手動取込が必要です。

## JPX投資部門別フロー

JPXの投資部門別週次データは、公式統計を確認して正規化したレコードを `POST /api/v1/data/import/jpx/weekly` で共通DBへ登録できます。JPX公式ページから最新週のExcelリンクを検出し、公式ドメインを検証して原本をダウンロードし、SHA-256で原本の同一性を確認できるサービス層を実装済みです。一方、Excelの行・列構造を解析して正規化し、APIから自動登録する処理は未接続です。現在は既存APIへ正規化済みレコードを登録します。

- `observation_date`: 対象週の最終日
- `period_start`: 対象週の開始日
- `market_segment`: `TSE_PRIME`, `TSE_STANDARD`, `TSE_GROWTH`, `TOKYO_NAGOYA`
- `records`: `participant`, `net_flow` または `buy_value` と `sell_value`
- 金額単位: 千円（`thousand_jpy`）、純売買は買付額−売却額
- `source_url`: 参照したJPX公式資料URL（指定する場合はHTTPSの `jpx.co.jp` 公式ドメインのみ受け付けます）

JPXフローは市場全体の参加者別需給情報です。個別銘柄の機関投資家売買や、特定銘柄への資金流入を意味しません。市場構造部門では参考情報として保持し、個別銘柄の方向性スコアには加算しません。Prime等の市場区分が異なるデータは区分別に集計します。調査対象は資本金30億円以上の総合取引参加者であり、市場の全取引を完全に網羅するものではありません。元資料の定義・単位・対象期間を維持してください。

## 市場構造分析部門

`market_structure` は `derivatives` / `futures` / `options_surface` / `positioning` の共通データを参照し、先物限月・現物とのベーシス、オプションIV・コール/プット別建玉と出来高比率、同一限月かつ近い絶対デルタで比較できるIVスキュー、参加者ラベル別ネットポジションと前回比を集計します。データが揃わない指標は算出せず、方向性シグナルも出しません。

代表的な `payload.records` 項目:

- `futures`: `contract`, `expiry`, `close`（または `price`）, `open_interest`, `volume`
- `options_surface`: `expiry`, `call_put`（call/put）, `strike`, `delta`, `iv`, `open_interest`, `volume`
- `positioning`: `date`（または `report_date`）, `participant`, `net_position` または `long`・`short`
- `derivatives`: 提供元が算出した `vix`, `put_call_ratio`, `dealer_gamma`, `gamma_exposure` 等。値はそのまま記録し、推定しません。

`market` の比較可能な終値が同時に分析対象へ渡された場合のみ先物ベーシスを算出します。IVの単位・デルタ定義・建玉の契約単位・参加者分類は提供元定義と出典を維持してください。先物・オプション等の自動取得アダプターは未接続のため、公式/契約データまたは出典を明記した手動取込が必要です。

## 統合分析資料（research_pack）

複数部門の保存済みレポートと、その上流レポート・入力データを選択して横断点検し、`research_pack` のレポートとして保存できます。

- `POST /api/v1/research-packages/build`: 資料をプレビュー。対象混在、部門別レポート数、シグナル分布、部門間の方向性不一致、品質・状態・警告、未解決参照を返します。
- `POST /api/v1/research-packages/analyze-and-save`: 横断点検を実行し、`department_id: research_pack` の保存済みレポートを作成します。含まれる部門レポートを上流参照として記録します。
- `POST /api/v1/research-packages/export-markdown`: 各レポート・入力データ・横断点検結果を外部AIへ渡すMarkdownに変換します。

入力例:

```json
{
  "report_ids": ["保存済みレポートID1", "保存済みレポートID2"],
  "dataset_ids": [],
  "include_lineage": true,
  "subject": "7203.T",
  "title": "トヨタ横断分析"
}
```

シグナルは分布として表示し、強気・弱気が併存しても統合・多数決しません。対象の混在やデータ品質の問題を検出しても、比較可能性や内容の正しさを保証するものではありません。最終的な解釈は人間または利用者が選択した外部AIが行います。これは独立した価格分析エンジンではなく、選択された研究資料の管理・比較レイヤーです。

## 統括・情報管理部門（overall）

`overall` は市場の方向性を分析する部門ではなく、システムの運用状況を管理するワークフローです。画面の「システム状況レポートを保存」または `POST /api/v1/system/overview-report` で、次を読み取り集計して履歴保存します。

- データセット種別・品質・状態別の件数、既存ルールによる鮮度判定
- データ提供元カタログの接続・提供状況
- 14部門の実装状態、独立分析/ワークフロー対応、必要データの不足状況
- 部門レポートの蓄積件数・状態別件数
- データスナップショットに記録された警告

結果は `department_id: overall` のレポートとして保存され、入力データのスナップショットIDを参照します。データが存在することは正確性・完全性や対象への適合性を意味しません。鮮度判定は初期目安であり、未接続データを推定・補完しません。市場分析、投資推奨、売買判断、自動発注は行いません。

## 部門レポートと根拠の追跡

- `POST /api/v1/departments/{department_id}/analyze`: 共通DBのデータを使って対応部門の分析を実行し、レポートを保存します。
  - リスク分析は日次価格履歴から年率実現ボラティリティ、下方ボラティリティ、ヒストリカルVaR/CVaR(95%)、最大ドローダウンを算出します。先物・オプション・流動性データが未接続の場合、それらは評価対象外と明記します。\n  - ポートフォリオ分析は `portfolio_input` の保有明細から構成比、上位保有比率、HHI、実効保有銘柄数、資産クラス・業種・地域・通貨別エクスポージャーを集計します。全保有銘柄に同じ期間の `daily_returns` が揃う場合のみ、参考のポートフォリオ変動率・相関も算出します。
- 売買戦略分析は `trade_planning_input` に利用者指定のエントリー・損切り・目標価格、運用資金、許容損失率、最大投資比率、売買単位、手数料・スリッページ率を登録し、コストを考慮した数量と損益シナリオを計算します。価格水準をシステムが推奨したり、発注したりはしません。\n- `POST /api/v1/reports`: 外部ツール・手動分析・AIで作成したレポートを登録します。
- `GET /api/v1/departments/readiness`: 14部門の必要データ、DB内の充足状況、独立分析の実行可否、提供元の接続状態を横断表示します。
- `GET /api/v1/reports/lineage`: レポートから入力データ・上流レポートへたどる参照関係を取得します。上流レポートは再帰的に追跡します。
- `POST /api/v1/research-packages/export-markdown`: 選択したレポートと上流参照・入力データをまとめてMarkdown化します。

参照IDはレポート登録時に明示してください。システムは内容から根拠や依存関係を推測して追加しません。存在しない参照先は未解決として扱います。部門分析では `available` / `partial` のデータだけを入力対象とし、`unavailable` / `failed` は除外してIDを結果に記録します。分析実行後は共通ランナーで入力データの品質・状態を分析手法の確信度と分離して記録します。分析手法の確信度（method_confidence）はアナライザーの出力値を保持し、partial / stale / medium / low などの入力状態を理由に機械的な係数を掛けて減衰させません。入力品質・状態・警告はdata_quality / data_statusとリスク欄に記録し、データの信頼性と分析手法の確信度を混同しない設計です。観測日から算出する鮮度（fresh / stale / unknown）も入力データごとのマニフェストと制約に別途記録します。データ鮮度は種別ごとの初期目安（日足市場データ3日、先物・オプション等1日、フロー系10日、マクロ14日、財務・決算120日など）で表示します。休場日・公表周期・提供元の遅延により適切な閾値は変わるため、鮮度表示は品質保証ではありません。


### ポートフォリオ保有明細の登録

共通データセットとして `dataset_type: "portfolio_input"` を登録し、`payload.records`（または `payload.holdings`）に保有明細を格納します。各明細には `symbol` と、全銘柄共通で `market_value` または `quantity`・`price`、あるいは全銘柄分の `weight` を指定します。分類項目は任意です。

```json
{
  "dataset_type": "portfolio_input",
  "subject": "my_portfolio",
  "provider": "manual",
  "quality": "high",
  "status": "available",
  "unit": "JPY",
  "currency": "JPY",
  "payload": {
    "records": [
      {"symbol": "7203.T", "market_value": 600000, "asset_class": "equity", "sector": "auto", "region": "JP", "currency": "JPY"},
      {"symbol": "AAPL", "market_value": 400000, "asset_class": "equity", "sector": "technology", "region": "US", "currency": "USD"}
    ]
  }
}
```

登録後、部門分析画面で「ポートフォリオ分析」を選び、対象に `my_portfolio` を指定して実行します。評価額が複数通貨にまたがる場合は、登録前に同一基準通貨へ換算してください。換算レートや評価時点は入力データ側で明示してください。分析は構成の可視化であり、最適配分・リバランス・売買推奨ではありません。


### 売買戦略シナリオの登録

売買戦略分析では、利用者が決めたシナリオ条件を `trade_planning_input` として登録します。対象銘柄の市場データ（`market`）も必要です。市場データは入力エントリー価格と最新終値の乖離を確認するために使用し、エントリー価格自体を自動決定しません。

```json
{
  "dataset_type": "trade_planning_input",
  "subject": "7203.T",
  "provider": "manual",
  "quality": "high",
  "status": "available",
  "currency": "JPY",
  "payload": {
    "records": [
      {
        "symbol": "7203.T",
        "side": "long",
        "entry_price": 3000,
        "stop_price": 2850,
        "target_price": 3300,
        "capital": 1000000,
        "risk_budget_pct": 0.01,
        "max_allocation_pct": 0.20,
        "lot_size": 100,
        "fee_rate": 0.001,
        "slippage_rate": 0.0005
      }
    ]
  }
}
```

- `side`: `long` または `short`。longは損切り価格 < エントリー価格 < 目標価格、shortは目標価格 < エントリー価格 < 損切り価格。
- `risk_budget_pct` と `max_allocation_pct` は小数で指定（1%は `0.01`）。
- `fee_rate` と `slippage_rate` は片道率で指定。往復分を概算します。
- `lot_size` は売買単位。日本株の単元株を想定する場合は通常 `100`。
- 複数通貨・信用取引の証拠金・借株料・税金・ギャップリスク等は自動補正しません。入力資金と価格の通貨を揃えてください。

登録後、部門分析画面で「売買戦略分析」を選び、対象銘柄を指定して実行します。出力は入力条件に基づく数量・損益の試算であり、投資推奨・注文指示・自動執行ではありません。\n
## 企業財務データの取得

Yahoo Finance/yfinanceで取得可能な財務・バリュエーション項目を、共通データ基盤へ登録できます。

- API: `POST /api/v1/data/fetch/fundamental`
- 入力: `symbol`（例: `7203.T`）、`market`（例: `JP`）、任意の `provider`（既定値 `yahoo_finance`）
- 保存先: 既存の `fundamental_data` テーブルと `dataset_snapshots` の両方
- 項目: revenue_growth / earnings_growth / roe / pe / pb / debt_to_equity
- 欠損項目は推測せずwarningsに記録し、取得項目が部分的な場合はstatusをpartialにします。
- Yahoo Financeの非公式公開データであり、公式開示・契約データの代替や投資判断の唯一の根拠にはできません。

ダッシュボードの「企業財務データ取得」欄から実行できます。既存の「外部データ・手動データ一括登録」や共通データベースを置き換えるものではありません。

バックテストの年率指標は `periods_per_year`（既定値252）を基準に計算します。API結果の `strategy.periods_per_year` に採用値を記録します。移動平均のウォームアップは指定期間内のデータだけで行い、指定開始日より前の履歴は自動取得しません。開始直後は長期移動平均が形成されるまで売買シグナルが出ない点に注意してください。
