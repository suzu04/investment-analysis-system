# データ取込・更新の実務ルール

## 1. 取込の基本単位

データはすべて共通スナップショットとして保存します。APIは受け取った内容を履歴として追加し、既存スナップショットを上書きしません。更新時は同じ dataset_type / subject の新しいスナップショットを登録します。

共通項目:

- dataset_type: データの種類。例: market, fundamental, macro, flows, futures, options_surface, positioning, earnings, news
- subject: データをまとめる対象。単一銘柄なら 7203.T、複数銘柄横断なら JP_UNIVERSE、業種構成なら JP_SECTORS など
- provider: 取得元・資料名・手動取込元。空欄不可
- data_as_of: 元データが示す観測日時・基準日。取得日時ではない
- quality: high / medium / low / unavailable
- status: available / partial / unavailable / failed
- unit / currency / timezone_name: 値の単位・通貨・タイムゾーン
- coverage: 収録件数・期間・対象範囲など
- warnings: 欠損・推計値・変換・遅延・定義差などの注意事項
- payload: 元データを共通形式にしたJSONオブジェクト
- schema_version: データ形式の版。既定値は 1.0

APIはトップレベル項目と quality/status を検証しますが、payload内部のすべての列・単位・意味を自動検証するわけではありません。登録成功は分析に必要なデータが揃っていることを意味しません。部門別の必須列は分析結果・warnings・limitationsで確認してください。

research_packでは、同じ dataset_type・同じ subject のデータセット間で unit / currency / timezone が異なる場合に不整合として警告します。これはメタデータの比較であり、為替換算・単位換算・タイムゾーン変換を自動実行するものではありません。subjectが異なるデータは自動的に比較せず、payload内部の列ごとの単位や銘柄・地域の対象範囲までは完全検証しません。

## 2. 標準の登録例

1銘柄の日足データの例:

```json
{
  "dataset_type": "market",
  "subject": "7203.T",
  "provider": "yahoo_finance",
  "data_as_of": "2026-12-30T00:00:00Z",
  "quality": "medium",
  "status": "available",
  "unit": "JPY",
  "currency": "JPY",
  "timezone_name": "Asia/Tokyo",
  "coverage": {
    "records": 2,
    "start": "2026-12-29",
    "end": "2026-12-30"
  },
  "warnings": [
    "未調整OHLCと調整後終値を分けて保持"
  ],
  "payload": {
    "records": [
      {
        "date": "2026-12-29",
        "open": 3000,
        "high": 3050,
        "low": 2980,
        "close": 3030,
        "adjusted_close": 3030,
        "volume": 1200000
      },
      {
        "date": "2026-12-30",
        "open": 3030,
        "high": 3070,
        "low": 3010,
        "close": 3060,
        "adjusted_close": 3060,
        "volume": 1400000
      }
    ]
  }
}
```

1件は POST /api/v1/datasets、複数件は POST /api/v1/datasets/batch（最大500件）で登録します。バッチは全件を1トランザクションで保存します。1件でも保存時に失敗すれば全件ロールバックされます。

## 3. 部門別のデータ内容

| dataset_type | subjectの例 | payload.records の主な列 |
|---|---|---|
| market | 7203.T | date, open, high, low, close, adjusted_close, volume |
| fundamental | 7203.T | revenue_growth, earnings_growth, roe, pe, pb, debt_to_equity（成長率/ROEは小数比率、PER/PBRは倍率、D/Eは比率） |
| earnings | 7203.T | fiscal_period, actual, consensus, surprise_pct, guidance |
| macro | JP_MACRO 等 | date, gdp_growth, inflation, inflation_target, policy_rate_change, unemployment_change, fx_change_pct（macro部門の独立分析用。地域・通貨・観測期間を明示） |
| flows | 7203.T（銘柄別）/ null（共通） | date, net_flow, flow_pct, institutional_net, etf_flow, positioning_change（flow_pctはパーセントポイント、金額系は通貨実額） |
| futures | JP_INDEX_FUTURES | contract, expiry, close または price, open_interest, volume |
| options_surface | NK225_OPTIONS | expiry, call_put, strike, delta, iv, open_interest, volume |
| positioning | JP_POSITIONING | date, participant, net_position または long / short |
| derivatives | 指数・市場単位 | 提供元が定義した vix, put_call_ratio, dealer_gamma, gamma_exposure 等 |
| news | 7203.T / JP_MARKET | title, published_at, source, url, provider_sentiment |
| sector_membership | JP_SECTORS | symbol, sector, 任意で weight, region |
| portfolio_input | my_portfolio | symbol と market_value、quantity/price、または全銘柄の weight（weightは小数比率）、任意でdaily_returns（小数リターン） |
| trade_planning_input | 7203.T | side, entry_price, stop_price, target_price, capital, risk_budget_pct, max_allocation_pct, lot_size, fee_rate, slippage_rate |

列名は分析部門が読む共通キーです。提供元独自の列名をそのまま入れる場合は、登録前に共通キーへ変換し、元の定義・単位・出典を warnings や別のメタデータに残してください。変換できない値を似た名前の列へ無理に割り当てないでください。

macroデータは独立した macro 部門が分析します。地域別マクロ指標を個別銘柄・市場へ自動で割り当てる処理は未実装です。対象地域・通貨・観測期間を明示し、地域との対応をシステムに推測させないでください。

通常の部門分析では、対象銘柄と同じ subject のデータ、または subject=null の共通データが自動選択されます。JP_MACRO のような地域名だけの subject は、7203.T の分析時に自動で選択されません。地域別マクロや市場全体フローを銘柄分析に使う場合は、対象銘柄ごとに登録するか、共通適用してよいデータだけを subject=null で登録してください。国・地域の対応をシステムが推測することはありません。

複数銘柄をまとめる場合は、各レコードに symbol を含め、subjectは共通ユニバース名に統一します。セクター分析は sector_membership / market / fundamental / flows / earnings を同じ subject（例: JP_SECTORS）にまとめます。銘柄発見分析は market / flows / derivatives / news を同じ subject（例: JP_UNIVERSE）にまとめます。
セクター分析の資金フロー横断値は、銘柄別最新レコードの観測日が全て一致する場合だけ項目別中央値を算出します。観測日が異なる場合は集計値を出しません。金額系フローは銘柄間で単純合計せず、中央値として表示します。通貨・倍率・対象期間・列の意味は取込前に統一してください。
市場構造分析では先物の建玉・出来高を限月別に分け、異なる限月を単純合算した総量は出しません。オプションのIVとput/call比率も満期別に分けます。ポジショニングは参加者・契約/銘柄・出典の組合せごとに整理し、異なる市場や提供元の値を同じ系列として比較しません。契約倍率や通貨、建玉の定義は別途確認が必要です。

## 3-B. 市場価格系列の正規化

marketデータを使う市場・テクニカル・クオンツ・リスク分析、およびセクター/銘柄発掘の銘柄別価格系列は、次の共通処理を行います。

- `close` が数値で有限かつ正数の行だけを使用します。
- `date` 列がある場合はUTC日時として解釈できない行を除外し、昇順に並べます。
- 同じ日付が複数ある場合は、入力順で最後の行を採用します。
- 除外件数（不正終値・不正日付・重複日）と正規化後の観測数を分析結果のmetricsに記録します。
- 行を除外した場合、利用可能な分析結果でもデータ状態を partial として明示します。
- 出来高比率は観測日との対応を維持し、必要な直近期間に欠損がある場合は算出しません（欠損行を詰めて別日の値で補完しません）。

同一日の複数レコードが異なる市場セッション・通貨・調整方式を表す場合、この自動重複排除は適切ではありません。取込前に系列の意味を統一してください。日付列がないデータは入力順を維持するため、時系列順で登録してください。

## 3-A. 数値列の単位契約（重要）

データセット共通の `unit` だけでは、payload内の列ごとの単位は検証できません。次の初期分析エンジンの前提に合わせ、取込前に値を変換してください。

| データ種別・列 | 入力単位の前提 | 入力例 |
|---|---|---|
| fundamental: revenue_growth / earnings_growth / roe | 小数比率 | 12% は `0.12` |
| fundamental: pe / pb | 倍率 | PER 15倍は `15` |
| fundamental: debt_to_equity | 負債÷自己資本の比率 | 80% は `0.8` |
| flows: net_flow / institutional_net / etf_flow | `unit` に記載した通貨の実額 | 20億円は unit=JPY、値=2000000000 |
| flows: flow_pct | パーセントポイント | 1.2% は `1.2`（0.012ではない） |
| flows: positioning_change | 提供元が定義する数量単位 | 建玉枚数の変化なら枚数。定義を warnings に明記 |

portfolio_input の weight は小数比率（20% は `0.2`）、daily_returns は小数リターン（1% は `0.01`）です。market_value / quantity×price は同一通貨に揃えてください。trade_planning_input の capital・価格は同一通貨、risk_budget_pct / max_allocation_pct / fee_rate / slippage_rate は小数率（1% は `0.01`）です。lot_size は整数の売買単位です。

flow系の金額項目は同一通貨・同一倍率・同一対象期間に揃えてください。positioning_change は取引所・参加者・契約ごとに意味が異なるため、異なる定義の値を混在させないでください。fundamentalは会計期間、連結/単体、会計基準を揃えてください。

資金フロー部門は異なる単位・意味を持つ項目を単純平均した総合スコアや強弱判定を行わず、最新観測レコードの項目別数値を整理します。セクター分析も銘柄別最新レコードの観測日が揃わない場合はフロー横断集計を行いません。単位メタデータの存在だけでpayload内の列単位の正しさが保証されるわけではありません。分析結果のlimitationsにも各部門の前提を表示します。

## 4. 更新手順

1. 元データの出典、利用条件、観測日、取得日時、単位、通貨、対象範囲を確認します。
2. 取込前に列名と値の意味を共通キーへ対応付けます。日付・時刻のタイムゾーンと、金額の通貨・倍率（円/百万円/億円等）を統一します。
3. 欠損や対象範囲の不足がある場合は status=partial または quality=low とし、warningsに具体的な理由を書きます。
4. 新しいスナップショットを登録します。過去のスナップショットは履歴として残します。
5. GET /api/v1/datasets/status で鮮度・品質・状態を確認します。
6. GET /api/v1/departments/readiness?subject=対象 で必要データの不足を確認します。
7. POST /api/v1/departments/analyze-all で12部門を独立実行します。部分レポートや失敗部門を確認します。
8. レポートを選択して research_pack を作成し、Markdownを外部AIへ渡します。

## 5. 最新データの扱い

部門分析は対象 subject の利用可能な最新スナップショットを優先し、対象固有データがなければ subject が未指定の共通データを参照します。status が unavailable / failed のスナップショットは分析入力から除外されます。過去の利用可能スナップショットが残っていれば、それが分析入力に選ばれることがあります。したがって、最新の取得失敗がある場合は、鮮度画面と分析レポートの入力データIDを両方確認してください。

同じ dataset_type / subject で再登録すると履歴が増えます。重複したデータを何度も登録すると履歴が膨らむため、取得・登録の前に対象期間と既存スナップショットを確認してください。データの削除・自動圧縮は現行運用では行いません。

## 6. 取得頻度の初期目安

| データ | 初期鮮度目安 | 実際の更新基準 |
|---|---:|---|
| 日足市場データ | 3日 | 取引日終了後 |
| 先物・オプション・流動性 | 1日 | 取引日・公表タイミング |
| 資金フロー・建玉・信用 | 10日 | 公表周期に合わせる |
| マクロ | 14日 | 指標公表後 |
| 財務・決算・ガイダンス | 120日 | 決算・開示後 |
| セクター構成 | 365日 | 指数・業種分類の改定後 |
| コーポレートアクション | 365日 | 発表・権利日変更後 |

この日数は鮮度表示の初期ルールであり、休場日・公表周期・提供元の遅延を考慮した品質保証ではありません。提供元ごとの実際の公表タイミングに合わせて見直してください。

## 7. 現在の自動取得範囲

自動取得はYahoo Finance/yfinanceの日足市場データ・取得可能な企業財務/バリュエーション項目、および日本銀行の時系列統計APIによる指定マクロ系列です。

- 日足市場データ: `POST /api/v1/data/fetch/market` または `/market/batch`。複数銘柄は最大50銘柄で、銘柄ごとに成功・失敗を分けます。
- 財務データ: `POST /api/v1/data/fetch/fundamental`。銘柄ごとに1件の共通スナップショットを保存し、revenue_growth / earnings_growth / roe / pe / pb / debt_to_equity のうち取得できた項目だけを登録します。欠損項目は推測せずwarningsに記録し、データ状態をpartialにします。
- Yahoo Financeの `debtToEquity` はパーセント値として返るため、共通契約の比率（80% = 0.8）へ変換します。成長率・ROEは小数比率、PER/PBRは倍率として保存します。
- 財務スナップショットの `data_as_of` は取得できる場合は直近四半期末、なければ直近年度末です。バリュエーションの市場観測日はpayload内の `valuation_as_of` に分けて保持します。両者の時点が一致するとは限りません。

日本銀行以外のマクロ統計、決算詳細・会社ガイダンス、資金フロー、先物、オプション、ポジショニング、ニュース等は自動取得されません。公式・契約データの導入、または出典を明記した手動取込が必要です。

Yahoo Financeは非公式の公開データ経路です。取得できたことを、完全性・正確性・遅延の不存在の保証として扱わないでください。財務項目の欠損・定義・更新時点を確認し、公式開示や契約データの代替、投資判断の唯一の根拠として扱わないでください。データの利用条件と再配布権限は利用者側で確認してください。


## research_packの市場データ整合性チェック

research_packは市場データ（dataset_type=`market`）のpayload.recordsについて、観測日が重複していないか、OHLC（open/high/low/close）が数値として有限かつ正の値か、high/lowがOHLCの大小関係を満たすかを確認します。検出結果はresearch_packのissuesとdataset_integrity_issuesに記録します。

このチェックは明白な形式異常の検出であり、取引所の営業日カレンダー、株式分割・配当調整、出来高の妥当性、価格の統計的外れ値、異なるデータ提供元間の正確性までは保証しません。異常がないことはデータの正確性を保証しません。元データと提供元の仕様を確認してください。

## 銘柄発掘の補助データ

- 銘柄発掘はニュースをURL、または日付・出典・見出しの組合せで重複排除します。記事は最大10件を表示し、重複件数・鮮度別件数も出力します。
- ニュースは公表日から3日以内を `fresh`、3日超を `stale`、日付不明または解釈不能を `unknown` として表示します。古い記事を削除せず履歴として残すため、最新材料と過去材料を区別して確認してください。
- フローは10日、デリバティブは1日を初期目安として、銘柄別の最新観測行・観測日・鮮度を併記します。正式な判定はデータセット種別ごとの鮮度基準を優先します。
- ニュース・フロー・デリバティブは、レコードの銘柄コードが価格データの銘柄コードと一致する場合だけ紐付けます。コード体系や市場接尾辞の違いを自動推測しないため、取込前に銘柄コードを統一してください。

## research_packの参照範囲と鮮度

- `include_lineage=true`では、選択した部門レポートから上流レポートと入力データセットをたどって収集します。
- `include_lineage=false`では、指定されたレポート・データセットだけを収集します。部門レポート内の入力データID・上流レポートIDは記録として残りますが、参照先の実データはパッケージに含まれない場合があります。その場合、research_packの制約事項に「指定により省略」と件数を記載します。これはデータ消失や参照切れとは区別してください。
- 外部AIへ渡す場合、原則として `include_lineage=true` を使い、全入力データを含めてください。資料サイズを小さくする目的で省略する場合は、別途元データを確認できる状態にしてください。
- `GET /api/v1/datasets/status` は dataset_type / subject ごとの最新スナップショットを返し、鮮度を `fresh / stale / unknown / unavailable` で示します。`flow` と `flows` は同じ論理データ種別として扱い、最新の観測データを一つ表示します。
- 鮮度は `data_as_of`（元データの観測日）がある場合に限り `fresh / stale` を判定します。`data_as_of` がなく `fetched_at` しかない場合、取得日時は参考表示しますが、元データの観測時点を保証できないため `unknown` とします。APIの `freshness_reference_field` と `observation_date_verified` で判定根拠も確認できます。取得日時 `fetched_at` が新しくても、観測日が古ければ新しいデータとはみなしません。インポート時は可能な限り `data_as_of` を指定してください。閾値は初期目安であり、休場日や各提供元の公表周期に応じて解釈してください。

## 研究資料に含まれるデータ鮮度

research_packは、含まれる各データセットについて `/api/v1/datasets/status` と共通の初期目安を使い、観測日 `data_as_of` がある場合に鮮度を判定します。観測日がなく取得日時 `fetched_at` だけの場合は `unknown` とし、取得日時だけで鮮度を保証しません。結果は `review.dataset_freshness` に記録され、`stale` / `unknown` / `unavailable` は `review.unverified_items` にも表示されます。取得日時が新しくても観測日が古ければ、古いデータとして扱います。

この判定は機械的な日数目安です。取引所休場日、週次・月次公表、提供元の遅延、対象市場の違いを完全には考慮しません。`fresh` は内容の正確性・完全性・投資判断への適合性を保証するものではありません。 単一部門の分析レポートにも入力ごとの鮮度情報を記録し、鮮度目安を超えた入力や鮮度を判定できない入力が含まれる場合はレポートを `partial` として扱います。古いデータを自動除外するのではなく、分析結果と一緒に確認できるよう残します。

分析APIに `dataset_ids` を明示して渡す場合、存在しないIDはエラーになります。対象subjectが異なるデータや `available` / `partial` 以外のデータは入力から除外し、レポートの `excluded_dataset_details` に除外理由（`subject_mismatch` / `unusable_status`）を残します。指定したIDがすべて除外された場合も、入力が空であることを確認してから分析結果を解釈してください。

## 分析入力の正規化と実際の使用データ

分析エンジンへ渡す際、`payload.records`（または対応する`holdings`）のうちオブジェクト形式でない行は分析対象から除外します。除外が発生した場合は警告・件数を入力マニフェストに残し、その分析レポートを `partial` として扱います。レポートの `input_dataset_ids` と `used_dataset_ids` は、同じ論理データ種別の重複・別名を整理した後、分析リクエストに実際に渡したスナップショットを示します。より新しいスナップショットに置き換えられたIDは `excluded_dataset_details` に理由を記録します。

部門一覧の `/api/v1/departments/readiness` でも、必要データの有無に加えて各入力の鮮度を確認できます。`available_count` はデータの存在数、`fresh_count` / `stale_count` / `unknown_freshness_count` / `unavailable_freshness_count` は鮮度判定の内訳です。`departments_with_complete_data` は種別の充足数であり鮮度を保証しません。鮮度まで確認できた部門数は `departments_with_fresh_data` で確認してください。`readiness_state` が `stale_data_present` または `freshness_unknown` の場合は、データが存在していても更新時点を確認してから分析してください。


## research_packの対象銘柄整合性

research_packは、各部門レポートの `subject` と、そのレポートが参照する入力データセットの `subject` を照合します。両方が指定されていて異なる場合は `report_dataset_subject_mismatch` としてissuesに記録します。レポート対象が銘柄別でも、`subject` が未指定の共通データ（例：市場全体の金利・マクロ系列）は対象不一致として扱いません。対象銘柄が異なるデータを共通データとして登録することは避け、銘柄別データには正しい `subject` を必ず設定してください。


research_packレポートの `subject` は、含まれる部門レポートの対象が1銘柄に揃う場合に限り、その銘柄を設定します。複数銘柄が混在する資料では、APIリクエストに単一銘柄が指定されていても `subject` は未指定にし、`mixed_subjects` の警告を残します。複数銘柄資料を特定銘柄の分析レポートとして誤認しないための扱いです。


research_packは入力データセットだけでなく、収集された上流レポートについても対象銘柄を照合します。子レポートと上流レポートの双方にsubjectが設定されていて不一致の場合は `upstream_report_subject_mismatch` を記録します。subjectが未指定のグローバルな上流レポートは、銘柄固有レポートとの不一致とは判定しません。


Markdown形式でresearch_packを外部AIへ渡す際は、整合性チェックの概要だけでなく、検出した問題の `details` も出力します。対象銘柄の不一致などについて、どのレポート・データセット間で問題が発生したかをIDとともに追跡できます。 同一部門の複数レポートが含まれる場合も、各レポートのID・対象銘柄・対象期間・生成時刻・状態を詳細に出力します。古いレポートを自動で捨てたり最新だけに置き換えたりせず、履歴を残したうえで外部AIと利用者が採用対象を確認できる設計です。 また、同じレポート内で上流レポートIDまたは入力データセットIDが重複している場合は、research_packの未検証項目として重複IDを明示します。参照関係の収集は既に訪問したレポートIDを再処理しないため、循環参照がDB内に存在しても無限にたどり続けません。


## 8. 日本銀行のマクロ時系列API

日本銀行は時系列統計データ検索サイトのAPIを提供しており、JSON/CSVで取得できます。利用者登録やAPIキーは不要ですが、高頻度アクセスを避けてください。API仕様では1回のコードAPI取得は最大250系列・6万観測です。

- 系列メタデータ検索: `GET /api/v1/data/providers/bank-of-japan/series?db_name=FM01&q=検索語`
- 指定系列の取得: `POST /api/v1/data/fetch/macro`
- DB名の例: `FM01`（無担保コールO/N物レート）、`FM08`（外国為替市況）、`MD01`（マネタリーベース）、`MD02`（マネーストック）、`PR01`（企業物価指数）。DB名は統計カテゴリを示すもので、系列コードとは別です。
- 系列コードは必ずメタデータ検索で確認してください。DB名を系列コードとして送信しないでください。
- 月次/週次/日次の開始・終了期はYYYYMM、四半期はYYYYQQ、年次はYYYY、半期はYYYYHHです。日次/週次の観測日そのものはAPI応答に含まれるYYYYMMDDを保持します。
- 保存先は共通 `dataset_snapshots` の `macro` です。subjectは共通マクロ系列としてnull、marketはJP、timezoneはAsia/Tokyoとし、部門間で再利用できる形にします。
- 複数系列はpayload内でseries_code/name/unit/frequencyを保持します。単位や頻度の違う系列を無条件に横比較・合算しないでください。
- APIのSTATUSが200以外、観測値なし、またはNEXTPOSITIONによる上限超過の場合は保存しません。上限超過時は期間または系列数を絞ります。

現時点ではBOJ系列をmacroスナップショットとして保存する基盤まで対応しています。既存macroアナライザーが期待するGDP成長率・インフレ率・政策金利変化等への意味付けは、系列コードごとの定義・単位・頻度を確認したうえで別途マッピングする必要があります。任意のBOJ系列が保存できたことだけで、macro部門の指標が全て充足したとは扱いません。
