# Data, Report, and API Contracts

This document translates the platform architecture into implementation-level contracts. It is additive to the existing API; legacy routes remain until replacement behavior is verified.

## 1. Canonical identifiers

- dataset_id: stable ID for one stored dataset snapshot.
- report_id: stable ID for one generated department report.
- source_id: stable ID for one registered provider/source.
- subject_id: canonical instrument/company/index identifier where possible.
- run_id: one ingestion or analysis execution.
- upstream_report_ids: explicit report references; no implicit global score aggregation.

IDs must not be derived from display labels. Store provider-native identifiers separately from canonical identifiers.

## 2. Dataset snapshot fields

Required:
- dataset_id
- dataset_type (market_ohlcv, fundamentals, earnings, macro_series, investor_flows, derivatives, news_events, derived_metrics, portfolio_input, external_analysis_result)
- source_id and provider
- data_as_of and fetched_at (UTC)
- status and quality
- payload/records
- warnings and limitations

Recommended:
- subject_id, symbol, market, exchange
- frequency/timeframe
- coverage_start, coverage_end, observation_count
- currency, unit, timezone
- adjustment_basis (e.g. raw, split_adjusted, total_return_adjusted)
- source_reference and license_label
- raw_payload_reference
- schema_version and content_hash

Data status stored on a snapshot:
- available: usable data is present.
- partial: some expected fields/periods are missing or input quality is degraded.
- unavailable: no usable data.
- failed: acquisition or preparation failed.

`stale` is a separate freshness assessment returned by `GET /api/v1/datasets/status`; it is not a persisted snapshot status.

Quality describes reliability/completeness, not bullishness or usefulness.

## 3. Storage entities

Retain existing data_sources, market_data, fundamental_data, macro_data, flow_data, and analysis_records during migration. Add normalized entities in a backward-compatible sequence:

### data_snapshots
- id (primary key; dataset_id unique)
- dataset_type, subject_id, symbol, market, timeframe
- source_id, provider, source_reference
- data_as_of, fetched_at, coverage_start, coverage_end
- quality, status, currency, unit, timezone
- observation_count, schema_version, content_hash
- payload (JSON), warnings (JSON), limitations (JSON)

### analysis_reports
- id (primary key; report_id unique)
- department_id, subject_id, symbol, title, period_start, period_end
- status, quality, data_as_of, generated_at
- summary, findings (JSON), metrics (JSON), chart_series (JSON)
- evidence (JSON), risks (JSON), assumptions (JSON), limitations (JSON)
- methodology, input_dataset_ids (JSON), upstream_report_ids (JSON)
- export_version

### ingestion_runs
- id/run_id, provider, dataset_type, started_at, finished_at
- requested_count, succeeded_count, failed_count
- status, warnings, error_summary

### department_registry
- department_id, display_name, description, enabled
- input_dataset_types, output_report_types, implementation_status
- configuration (JSON), updated_at

### external_tool_runs
- id, tool_name, tool_version, run_id
- input_reference, assumptions, status
- output_dataset_ids, output_report_ids, warnings

Do not force large historical time-series into one opaque JSON column indefinitely. Keep snapshot metadata relational and allow normalized child rows or parquet/CSV object storage for high-volume observations when scale requires it. Initial SQLite can retain JSON payloads for low-volume development; production database choice is a later deployment decision.

## 4. API conventions

Base path: /api/v1.

### Data
- GET /data/providers: registered providers and coverage/limitations.
- GET /data/sources: registered source metadata.
- POST /data/sources: register/update a source.
- POST /data/ingestion-runs: start or record an ingestion run.
- GET /data/ingestion-runs: inspect ingestion history.
- POST /data/import/{dataset_type}: import CSV/JSON through a documented schema.
- POST /data/fetch/{dataset_type}: fetch supported data through provider adapter.
- GET /data/datasets: query snapshots by type, subject, date range, source and status.
- GET /data/datasets/{dataset_id}: retrieve one exact snapshot.

### Departments and reports
- GET /departments: list all 14 departments, responsibilities and implementation/data coverage.
- GET /departments/{department_id}: department contract and latest status.
- POST /departments/{department_id}/run: create a report from explicit dataset IDs or a validated subject/period query.
- GET /reports: filter report history.
- GET /reports/{report_id}: retrieve one report.
- GET /reports/{report_id}/related: retrieve upstream/downstream report references.

### Export
- POST /exports/ai-package: package selected report IDs and dataset IDs.
- GET /exports/{export_id}: retrieve export metadata/download location.

### Health and overview
- GET /health: service health.
- GET /overview: data freshness, coverage, recent reports, failures and gaps.

Legacy /analysis/*, /portfolio/*, /risk/*, and /backtesting/* endpoints may remain temporarily. They must not be the only route into the new department/report workflow. Any legacy automatic integrated-decision endpoint should be clearly marked legacy and excluded from the default user workflow.

## 5. Department input/output contracts

Every department run receives:
- department_id
- subject and period
- exact input dataset IDs (or query criteria resolved to exact IDs)
- optional upstream report IDs
- configuration and methodology version

Every run returns:
- report_id
- status (complete/partial/unavailable/failed/stale)
- input dataset IDs and upstream report IDs
- data-quality summary and data gaps
- report content and metrics
- warnings/errors safe for user display

Departments must be deterministic for the same data/configuration where feasible. Record method/config version to make results reproducible.

### Confidence and input-data reliability are separate

- `confidence` / `method_confidence`: confidence in the analysis method and available analytical components. It is not the probability that a forecast or trade will be correct.
- `input_data_reliability`: a separate heuristic reference score based on declared input quality, availability status, and genuinely excluded/conflicting-record ratio. Exact duplicate rows that are safely collapsed do not reduce integrity. It does not alter the analysis signal, score, or method confidence.
- Multi-input departments retain `input_data_reliability_by_dataset` and use the minimum input score as a conservative overall reference; they do not average away a weak input.
- Freshness is evaluated separately from `data_as_of` in the report/research-package pipeline. A stale status is recorded but is not double-counted in the reliability score.
- These values are diagnostic metadata, not calibrated probabilities, and must not be interpreted as investment recommendations.


## 6. Target department dependency map

This is the broader target-scope reference graph, not a claim that every listed input is consumed by the current analyzer implementation. The current executable requirements are listed separately below. Missing dependencies do not block unrelated departments.

- Overall information management: all ingestion runs, dataset snapshots, and reports.
- Market analysis: market, macro, rates, FX, breadth.
- Market structure: derivatives, volatility surfaces, positioning, market microstructure.
- Flow analysis: investor flows, ETF flows, credit/margin, derivatives positioning.
- Sector analysis: market, fundamentals, earnings, sector membership, flows.
- Leading indicators/discovery: market, sector, flows, derivatives, news/events.
- Company analysis: fundamentals, earnings, guidance, company/industry metadata.
- Technical analysis: market OHLCV, corporate actions where available.
- AI/quant: market, fundamentals, macro, flows, derivatives, sector datasets.
- Cross-department research pack: reports from any departments selected by the user.
- Risk: market, portfolio inputs, liquidity, correlations, derivatives when available.
- Portfolio: holdings, market, fundamentals, risk outputs, user constraints.
- Trade planning: market, liquidity, technical, risk, portfolio, costs and user constraints.

Missing dependencies do not block unrelated departments. They result in partial/unavailable status and explicit data-gap notes.

## 7. AI package format

A package should include:
- package manifest with creation time and included IDs
- user question/objective if supplied
- concise summary of each selected report
- key metrics and chart-ready series
- relevant underlying data excerpts, not indiscriminate database dumps
- exact source, as-of time, fetched time, quality/status and limitations
- conflicts or contradictory signals between reports
- glossary/units and methodology notes

Default export should be Markdown plus JSON. CSV/XLSX/PDF can be added as presentation formats. Never remove caveats or source metadata from AI exports.

## 8. Freshness policy

Freshness thresholds are dataset-specific and configurable. Examples:
- daily market data: stale when a new expected trading session has passed without an update.
- intraday data: stale according to the provider's declared interval and delay.
- macro and fundamentals: freshness follows release/reporting calendars, not daily thresholds.
- weekly investor flows: stale relative to the expected weekly publication schedule.

Do not apply one universal time threshold to all datasets.

## 9. Security and operational constraints

- API keys belong in environment variables/secrets, never source control.
- Do not log credentials or full private user datasets.
- Respect provider licensing and rate limits.
- Imports must validate file type, schema, row count and date range.
- Store timestamps in UTC; render local time in UI.
- Do not silently overwrite historical snapshots; retain provenance and versions.
- External analysis outputs must retain the exact input and assumption references.

## 10. Initial implementation order

1. Add department registry and report persistence while retaining legacy tables/routes.
2. Add canonical snapshot IDs and provenance metadata to ingestion.
3. Add department run interface and convert existing specialist modules to report producers.
4. Register all 14 departments; mark unavailable capabilities honestly.
5. Add cross-report links and AI package export.
6. Add UI overview, department pages and report history.
7. Add new providers/imports according to actual access and licensing.

## 11. Practical first-release coverage

Expected initial public/basic coverage:
- daily OHLCV for supported symbols via the existing best-effort yfinance adapter.
- basic technical and statistical metrics from stored price history.
- basic company/financial fields only when a provider or import supplies them.
- macro/FX/rates only when a connected provider supplies them.
- flow and derivatives reports may initially be import-driven or unavailable.

A department being registered does not mean its full institutional-grade data coverage is implemented. UI and exports must show implementation status separately from report status and data availability.


## 追加実装：共通データセット・部門レポート保存

### 共通データセット
- `dataset_snapshots` は取得時点ごとの不変スナップショットを保存する。
- 主キー `dataset_id` はUUID文字列。
- `dataset_type`、`subject`、`provider`、`data_as_of`、`fetched_at`、`quality`、`status`、単位・通貨・タイムゾーン、coverage、payload、warnings、schema_versionを保持する。
- 既存の市場データ取得処理は従来テーブルへの保存に加え、共通スナップショットも作成する。既存APIの戻り値に `shared_dataset_id` を追加する。
- 既存の市場・財務・マクロ・フローの保存APIは後方互換のため維持する。今後の新規データ連携は共通スナップショット形式を標準とする。

### 部門レポート
- `department_reports` は部門ごとのレポートを保存する。
- `report_id` はUUID文字列。
- 入力データセットIDと上流レポートIDをJSON配列で保持する。保存時に参照先の存在を確認する。
- 本文、手法、制約、対象期間、生成日時、状態を保持する。

### API
- `POST /api/v1/datasets`：共通データセット保存
- `GET /api/v1/datasets`：データセット検索
- `GET /api/v1/datasets/{dataset_id}`：単一データセット取得
- `POST /api/v1/reports`：部門レポート保存
- `GET /api/v1/reports/summary`：14部門ごとのレポート件数、状態別件数、最新レポート、分析実行可否を一覧化
- `GET /api/v1/reports`：部門・対象別レポート検索
- `GET /api/v1/reports/{report_id}`：単一レポート取得
- `POST /api/v1/research-packages/build`：指定IDのデータ・レポートをAI投入用パッケージに集約

この段階では、全ての既存データ種別が自動的に共通スナップショットへ移行するわけではない。市場データ取得は接続済み。財務・マクロ・フロー等の各取得アダプターは順次この保存形式へ接続する。


## データ鮮度・最新状態の確認

- `GET /api/v1/datasets/status` は、データ種別・対象ごとに最新スナップショットを1件抽出し、鮮度状態を返す。
- 任意の絞り込みとして `dataset_type` と `subject` を指定できる。`flows` は内部種別 `flow` に正規化する。
- 初期の鮮度目安は market=3日、macro=14日、flow=10日、fundamental=120日。
- 判定は `data_as_of` を優先し、未設定時は `fetched_at` を使う。状態は fresh / stale / unknown / unavailable。
- これは更新漏れを見つけるための運用目安であり、各データの公表頻度・休場日・提供元の更新仕様に合わせて調整する。


## 部門別データ参照

- `GET /api/v1/departments/{department_id}/workspace-data` は、部門ごとの必要データ種別と、保存済み共通スナップショットの最新状態を照合する。
- `subject` を指定すると銘柄・対象を絞り込める。未指定時は各データ種別の最新スナップショットを返す。
- 必要データ種別ごとに available / missing を返し、取得率を算出する。
- まだ取得経路がないデータ種別も必要要件として残し、欠損を明示する。別種のデータで代用したり、値を推定して埋めたりしない。
- 用途別の既存データテーブルと共通スナップショットは `shared_dataset_id` で結び、保存時に同一トランザクションで関連付ける。
- 既存DBでは起動時に不足列を追加する後方互換処理を行う。


## AI向け研究資料パッケージの参照追跡

- `POST /api/v1/research-packages/build` は、指定レポートの入力データと上流レポートをたどって資料に含める。
- `include_lineage=false` を指定すると、指定されたレポートとデータだけを含める。
- 上流レポートは循環参照があっても重複収集しない。参照先が削除・欠損している場合はIDを明示する。
- パッケージにはデータ・レポートの件数、生成日時、参照元を含め、後から根拠を追跡できるようにする。

## Current analyzer input coverage (implemented contract)

Readiness must only mark a dataset as required when the current analyzer actually consumes it. Broader target dependencies above remain planned capabilities until wired into the analyzer.

| Department | Current required inputs | Current implemented scope |
|---|---|---|
| overall | none | System, source, dataset, freshness and report operations |
| market | market | Price momentum, realized volatility and volume statistics |
| macro | macro | Supplied economic growth, inflation, rate, employment and FX indicators; region-aware security routing remains planned |
| market_structure | market, derivatives, options_surface, futures, positioning | Explicit futures/options/positioning observations; basis only when comparable market price exists |
| flows | flow (alias: flows) | net_flow, flow_pct, positioning_change, institutional_net, etf_flow |
| sector | sector_membership, market, fundamental, flow, earnings | Cross-sectional sector aggregates from supplied multi-symbol records |
| discovery | market, flow, derivatives, news | Per-symbol price metrics and explicitly supplied flow/derivative/news fields |
| company | fundamental | revenue_growth, earnings_growth, roe, pe, pb, debt_to_equity |
| technical | market | SMA, RSI, MACD and Bollinger metrics from OHLCV |
| quant | market | Return, volatility and momentum descriptive statistics; no trained prediction model |
| research_pack | none | User-selected report/data aggregation and conflict/limitation review |
| risk | market | Realized volatility, downside risk, historical VaR/CVaR and drawdown |
| portfolio | portfolio_input | Weights, concentration, exposures and optional supplied return series |
| trade_planning | trade_planning_input, market | User-defined scenario sizing and cost-aware outcome calculations |

The macro dataset is consumed by the independent `macro` analyzer. Region-aware macro-to-security routing is not yet implemented, so a regional macro snapshot is not automatically assigned to individual securities. Earnings and guidance are retained as available dataset types, but the current company analyzer consumes fundamental only. Corporate actions are not yet incorporated into technical indicators. Liquidity/derivatives are not yet included in the risk analyzer. These gaps must remain visible as planned work, not be represented as currently analyzed inputs.

## Provider capability and data coverage catalog

- `GET /api/v1/data/providers` returns both registered providers and the platform-wide data coverage catalog.
- `available` means an implemented acquisition adapter exists; `partial` means only limited/best-effort fields or coverage; `unavailable` means no acquisition adapter is connected.
- The only currently registered provider is the yfinance-based Yahoo Finance adapter for best-effort daily OHLCV. It is not an official institutional feed and is not treated as real-time data.
- Fundamentals, earnings/guidance, macro/rates/FX, investor flows, derivatives, and news/events are explicitly marked partial or unavailable until a real adapter or documented manual import is implemented.
- Derivatives and institutional flow data must not be inferred from ordinary OHLCV. Paid/official feed contracts and redistribution rights must be checked before enabling those sources.
- Provider coverage is descriptive metadata; it does not claim that credentials, licensing, or live access have been configured.

## External/manual dataset registration

- `POST /api/v1/datasets` stores one externally prepared dataset snapshot.
- `POST /api/v1/datasets/batch` stores 1–500 snapshots in one database transaction.
- This is the initial common intake path for official statistics, paid-provider exports, CSV/JSON prepared outside the application, and outputs from external analysis tools.
- Each submitted snapshot must identify its dataset type, provider/source label, payload, quality/status, and applicable units/currency/timezone. Keep the original source and publication/as-of time in the metadata or warnings.
- Batch registration is atomic: if the database write fails, the batch is rolled back rather than partially stored.
- The API does not parse arbitrary CSV files yet. A file-import adapter must validate each dataset's schema and map it to this contract before registration; raw file uploads must not bypass validation.

## Independent department analysis

- `POST /api/v1/departments/{department_id}/analyze` runs exactly one specialist analyzer and stores its result as a `department_reports` record.
- `POST /api/v1/departments/analyze-all` runs the selected independent analyzers (all 11 by default) for one subject, saving a separate report per department. A failure in one department is reported independently and does not turn the other reports into a combined verdict.
- Request body: `subject` is required; `dataset_ids` is optional. When omitted, the service selects the latest snapshots matching the department's declared dataset requirements, preferring a subject-specific snapshot over a global snapshot.
- When `dataset_ids` is supplied, only those existing snapshots for the requested subject or global scope are used.
- Implemented independent analyzers currently available through this endpoint: `market`, `macro`, `market_structure`, `flows`, `sector`, `discovery`, `company` (mapped to the fundamental analyzer), `technical`, `quant`, `risk`, `portfolio`, and `trade_planning` (12 departments).
- `overall` and `research_pack` are separate management workflows, not independent market analyzers. Other registered departments must not be presented as runnable analyzers unless `analysis_endpoint_available` is true.
- The stored report records the exact input dataset IDs, an input manifest (provider, subject, as-of/fetched timestamps, quality and status), missing required dataset types, input warnings, methodology, and limitations. Missing required inputs or degraded input quality/status produces a partial report.
- The flow dataset names `flow` and `flows` are treated as aliases by department readiness, workspace lookup, execution, and freshness filtering. They both feed the same canonical flow analyzer input.
- This endpoint runs one department at a time. It does not call the integrated decision engine and does not produce an automatic cross-department investment verdict.

- `GET /api/v1/departments` exposes `analysis_endpoint_available`, `workflow_endpoint_available`, and `analysis_execution` per department, distinguishing independent analyzers, management workflows, and report-only workspaces.

## Management workflows

- `POST /api/v1/system/overview-report` creates and saves an `overall` system-status report. It aggregates dataset inventory, historical and latest quality/status counts, freshness, provider coverage, registered sources, department requirements, report inventory, and latest-snapshot warnings.
- The report's overall status is `partial` when current freshness/quality/status issues, latest warnings, or missing department inputs exist. The body includes `status_reasons` so the status is explainable. Historical counts are retained separately from latest-snapshot status to avoid old warnings being treated as current.
- `GET /api/v1/departments/readiness` compares department requirements with snapshots. Departments with no fixed dataset requirements expose `coverage: null` and a workflow readiness state; they are not incorrectly displayed as having 100% data coverage.
- `POST /api/v1/research-packages/analyze-and-save` saves a user-selected report/data package as a `research_pack` report. It preserves disagreements, mixed subjects, duplicates, missing references, data quality, warnings, and limitations; it does not vote or resolve conflicts.
- Both workflows preserve lineage and do not create investment recommendations, final investment decisions, or orders.


## Markdown research package export

- `POST /api/v1/research-packages/export-markdown` accepts the same `dataset_ids`, `report_ids`, and `include_lineage` request as the JSON package builder.
- It resolves report lineage and dataset references through the same package-building logic, then returns a Markdown document in the `content` field with filename `investment_research_package.md`.
- The document includes report content, methodology, limitations, dataset payloads, source/provider, as-of and fetched timestamps, quality/status, units, warnings, and unresolved references.
- The export preserves missing-reference warnings and explicitly instructs downstream AI not to infer missing data or convert unavailable values to zero.
- The endpoint returns content rather than writing a local file; clients can save the returned content as a Markdown file or paste it into an AI conversation.


## JPX weekly investor-type flow import

- POST /api/v1/data/import/jpx/weekly stores already-normalized participant buy/sell values as a **market-wide** weekly flow dataset (symbol: null). It is not a per-stock flow feed.
- Required fields: records, observation_date, and market_segment. Each record must provide either net_flow or both buy_value and sell_value; if both forms are supplied, the values must reconcile.
- source_unit explicitly records the monetary scale: jpy, million_jpy, thousand_jpy, or hundred_million_jpy. The compatibility default is thousand_jpy; callers must set the field to match the original workbook's displayed unit. The service preserves the selected unit in dataset metadata and each normalized record; it does not scale or convert numeric values.
- Optional provenance: period_start, source_url, source_sha256, and warnings. The source URL must use HTTPS on the official jpx.co.jp domain.
- The workbook download/inspection/archive functions preserve the original XLSX and its hash. They intentionally do not infer column mappings or units. Inspect the actual official workbook before normalizing and importing it.
