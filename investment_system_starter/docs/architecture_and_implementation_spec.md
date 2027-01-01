# Investment Intelligence Platform — Architecture & Implementation Specification

## 1. Product definition

This repository is being evolved into an investment data and intelligence preparation platform.

Primary purpose:
- Collect data from external providers and user-supplied files.
- Normalize, timestamp, validate, retain, and expose data with provenance and quality metadata.
- Run specialist calculations and domain analyses independently.
- Preserve cross-department connections through shared datasets and explicit report references.
- Produce reusable reports and AI-ready export packages for user-directed analysis.

Non-goals:
- No automatic final investment verdict or mandatory multi-agent orchestration.
- No automatic order placement or trading.
- No requirement to implement every advanced analytical method internally when a reliable specialist tool already exists.

The user chooses which reports/data to send to ChatGPT or another AI for final synthesis.

## 2. Architecture

1. External sources and tools
   - Market prices, indices, FX, rates, fundamentals, earnings, macro, flows, derivatives, news/events.
   - APIs, file imports, and manual records are all valid input methods.
   - Provider availability, licensing, delay, and coverage must be explicit.

2. Shared data platform
   - Provider adapters, ingestion jobs, normalization, validation, persistence, query services.
   - Every dataset carries source, provider, observed/as-of time, fetched time, units, coverage, quality, status, and warnings.
   - Raw/source payload should be retained where practical; normalized records are the common analytical interface.

3. Specialist departments
   - Each department reads shared datasets and writes a specialist report.
   - Departments may reference reports from other departments but must not duplicate data ingestion.
   - Missing data produces an explicit unavailable/partial result, never fabricated neutral metrics.

4. Shared report store
   - Versioned reports with department, subject, period, generated time, source dataset IDs, methodology, evidence, metrics, caveats, and linked reports.
   - Reports remain readable independently and can be compared across time.

5. User interface and export
   - Market overview, department workspaces, asset pages, report history/search, data health, and export.
   - Exports: Markdown/PDF for narrative, CSV/XLSX for tables, JSON for structured machine-readable context.
   - AI package should include selected reports, key underlying data, source/time/quality metadata, and limitations.

6. Optional external analysis
   - Manual/on-demand use of ChatGPT or other AI.
   - Future orchestration may be added as an optional layer, not a dependency of the core platform.

## 3. Registered departments (14)

1. Overall information management: refresh status, coverage, stale/missing data, report index.
2. Market analysis: security/index price and volume context; broad macro regime is handled by the separate macro department.
3. Macro analysis: economic growth, inflation, rates, employment and currency context by region where data permits.
4. Market structure: futures/options, open interest, IV/skew/term structure, positioning and microstructure where data exists.
5. Flow analysis: investor-category flows, ETF flows, margin/credit, fund flows.
6. Sector analysis: relative strength, sector rotation, industry breadth, earnings-cycle context.
7. Leading indicators and idea discovery: unusual price/volume, momentum, catalysts, screening and candidate lists.
8. Company analysis: financial statements, earnings, guidance, valuation, quality, competitive context.
9. Technical analysis: trend, moving averages, RSI/MACD, volatility bands, levels, volume.
10. AI and quant research: factors, cross-sectional/time-series statistics, correlations, anomaly detection, validated models.
11. Cross-department research pack: organizes linked evidence and disagreements; it does not issue an automated buy/sell verdict.
12. Risk analysis: volatility, drawdown, liquidity, correlation, scenario/stress analysis.
13. Portfolio analysis: allocation, concentration, exposures, diversification and scenario sensitivity.
14. Trade planning: entry/exit scenarios, sizing, costs, liquidity and staged execution plans; no order execution.

## 4. Cross-department connections

Connections are implemented through shared identifiers and references, not a monolithic decision engine.

Examples:
- Market regime -> sector relative strength -> candidate discovery.
- Market structure and flow -> leading-indicator context -> risk caveats.
- Company fundamentals + sector context + technical state -> company research pack.
- Quant factors -> candidate discovery and portfolio exposure analysis.
- Risk metrics -> portfolio analysis and trade planning.
- Every department report links to the exact input dataset snapshots and relevant upstream reports.

A report must distinguish:
- observed facts,
- calculated metrics,
- interpretation,
- assumptions/estimates,
- unavailable information.

## 5. Common data contract

Each dataset snapshot should expose:
- dataset_type, subject/symbol, market, timeframe/frequency
- records (normalized records)
- source_id, provider, source_url/reference when available
- observed_at / data_as_of, fetched_at
- unit, currency, timezone
- quality: high | medium | low | unavailable
- status: available | partial | stale | unavailable
- coverage_start, coverage_end, observation_count
- warnings, limitations, raw_payload_reference

Each record should preserve its observation date/time and relevant unit/currency. Do not silently mix adjusted and unadjusted prices, currencies, timezones, or reporting periods.

## 6. Report contract

A department report should include:
- report_id, department_id, subject, period
- generated_at, data_as_of, input_dataset_ids, upstream_report_ids
- status and data-quality summary
- executive summary and findings
- metrics and chart-ready series
- evidence/source references
- interpretation and risks
- methodology, assumptions, limitations
- follow-up questions or data gaps

Report status: complete | partial | unavailable | stale | failed.
A department can complete with partial data only when the gaps are disclosed.

## 7. Data provider strategy

Provider adapters must be replaceable and must declare:
- supported datasets, markets, symbols, intervals, history depth
- authentication requirements and rate limits
- price delay and update cadence
- licensing/redistribution constraints
- reliability/known limitations

Initial public market price adapter may reuse yfinance as a non-official, best-effort source. It must not be represented as an institutional-grade or guaranteed feed.

Japanese investor flows, derivatives, and detailed positioning are data-access risks. Do not claim coverage until a provider is connected and sample data validated. Support CSV/manual import as a practical fallback.

## 8. External specialist tools

Use external tools where they are materially better or reduce maintenance:
- Backtesting: a basic daily long-only moving-average engine is included for baseline research. More advanced engines may be integrated as specialist tools; this platform stores inputs, assumptions, results, and report links.
- Portfolio optimization: specialist library/tool; this platform stores portfolio inputs and outputs with assumptions.
- Chart rendering: chart library, not bespoke chart engine.
- AI synthesis: user-directed external AI, optional export package.

External tool adapters should be isolated behind service interfaces. Their outputs are stored as reports/datasets and are not allowed to bypass provenance metadata.

## 9. Implementation boundaries and order

Phase A — foundation:
- Align module taxonomy and remove automatic final-decision coupling from the user-facing workflow.
- Finalize dataset/report contracts and IDs.
- Add report storage and dataset provenance/quality coverage.
- Establish provider adapter and import interfaces.

Phase B — initial usable departments:
- Overall information management, market, technical, fundamentals, macro, flow (where data exists), sector, discovery, risk, portfolio, trade planning, quant, cross-department research pack.
- Start with honest coverage and usable basic reports; advanced subfeatures can remain explicitly unavailable.

Phase C — interface and export:
- Department pages, market dashboard, report history, AI-ready export bundle.
- One consolidated end-to-end smoke check.

Phase D — coverage upgrades:
- Add paid/official data sources only after access and licensing are confirmed.
- Extend derivatives, institutional flows, advanced quant, and model validation.

## 10. Completion criteria

The initial release is usable when:
1. At least one real provider can fetch and store supported market data.
2. A user can import additional datasets using a documented common format.
3. Each of the 14 departments is registered, with a clear input contract and report status; implemented departments produce reports, and unavailable ones disclose missing data/features.
4. Reports retain source, timestamps, quality, assumptions, and linked input IDs.
5. Cross-department links can be followed without a central automated verdict.
6. Reports/data can be exported as a coherent AI-ready package.
7. The UI makes stale, partial, unavailable, and estimated data visible.
8. No automated trading is present.

## 11. Validation policy

Do not build a large test suite as the primary development activity. Use:
- static/import checks during implementation,
- a small set of automated checks for shared contracts and critical transformations,
- one consolidated end-to-end smoke run at integration time.

Do not require repeated user-side Colab runs for every small change. User action should normally be limited to credentials/permissions and one consolidated setup/run step where needed. Never claim a live provider integration works without actually verifying it.

## 12. Existing code disposition (initial repository review)

Reusable foundation identified:
- FastAPI application and API routing.
- SQLAlchemy database layer and common dataset records.
- Provider registry and yfinance market data adapter.
- Market data validation and ingestion service.
- Common data schemas and initial market, flow, fundamental, technical, and quant analysis modules.
- Existing backtesting metrics and portfolio allocation utilities are retained as supporting modules; the current baseline also includes a DB-backed daily moving-average simulator, without order execution.

Needs redesign or extension:
- Existing /analysis/run and IntegratedDecisionEngine coupling should not define the new product workflow.
- Existing module registry has a different/incomplete taxonomy.
- Dataset storage currently uses a small set of broad tables and JSON payloads; add stable dataset/report identifiers, provenance, coverage and versioning before broad expansion.
- Current yfinance-only provider registry is insufficient for derivatives, institutional flows, macro and comprehensive fundamentals.
- Existing specialist implementations are starter-level rule-based analyses; document limitations and avoid presenting them as institutional-grade conclusions.

This document is the baseline implementation contract. Any deviation should be recorded here before it creates cross-module inconsistency.


## 13. Current implementation snapshot (2027-01-02)

The repository currently implements the initial usable workflow in code. This is not a claim that every data source or advanced institutional analysis is available.

| Department | Current execution type | Implemented scope |
|---|---|---|
| overall | Platform overview workflow | Data/source/report inventory, freshness and quality summaries, department data gaps, saved system-status report |
| market | Independent analyzer | Price/volume statistics from registered market snapshots |
| macro | Independent analyzer | Supplied macroeconomic indicators; no automatic region-to-security mapping |
| market_structure | Independent analyzer | Explicit futures/options/positioning metrics when supplied; no inference from OHLCV |
| flows | Independent analyzer | Flow metrics when supplied; unavailable/partial when missing |
| sector | Independent analyzer | Sector membership, relative strength and supplied fundamentals/flows/earnings |
| discovery | Independent analyzer | Multi-symbol momentum, volume/range metrics and explicitly supplied flow/derivatives/news fields |
| company | Independent analyzer | Fundamental metrics from supplied company data |
| technical | Independent analyzer | Price/volume-based technical indicators |
| quant | Independent analyzer | Initial statistical/factor calculations; not a validated predictive model |
| research_pack | Report aggregation workflow | Selected reports and upstream evidence, conflicts, limitations and unverified items; no final verdict |
| risk | Independent analyzer | Initial risk metrics and flags |
| portfolio | Independent analyzer | Weights, concentration, exposures and optional return/risk calculations |
| trade_planning | Independent analyzer | User-specified scenario sizing and cost estimates; no orders |

### Implemented shared workflow

- Common dataset snapshots and department reports are persisted in the same database.
- Reports retain input dataset IDs and upstream report IDs; research packages can recursively include upstream evidence.
- Dataset freshness, status, quality, warnings and provider coverage are exposed through API and dashboard.
- Manual JSON dataset registration and batch registration are available; market-data retrieval currently uses the Yahoo Finance daily adapter.
- A baseline backtesting API reads daily OHLCV snapshots, merges history with latest-overlap precedence, rejects inconsistent OHLCV rows, and simulates close-signal / next-session-open execution with fees, slippage, and board-lot sizing. It reports performance/risk metrics and a cost-aware buy-and-hold reference; dividends, taxes, financing, market impact, independent corporate-action adjustment, and automated orders are out of scope.
- The consolidated Colab smoke test exercises data ingestion, backtesting, all 12 independent analyzers, research-package assembly, report lineage, and the 14-department overview in one run.
- A saved `overall` report inventories all 14 departments and their report/data readiness.
- A saved `research_pack` report preserves differences and unknowns rather than forcing a central conclusion.
- Research-package review derives date coverage from dated input records and flags different coverage ranges for the same dataset type across reports; undated records remain unclassified rather than being assigned guessed periods.
- Markdown export includes per-report dataset coverage, so an external AI can distinguish reports based on different observation windows. This is a consistency warning, not a claim that different periods are inherently invalid.
- Markdown export is the current AI handoff format. External AI invocation is user-directed.

### Explicitly incomplete / operational dependencies

1. **Provider coverage:** only Yahoo Finance daily market data is connected as an automatic provider. It is unofficial, best-effort data. Macro, fundamentals beyond supplied data, earnings, guidance, sector membership, news, futures, options, institutional positioning and fund flows need separately connected official/paid sources or user imports.
2. **Refresh automation:** the current workflow supports on-demand market fetch and manual imports. A production scheduler, retry policy, alert delivery and provider-specific refresh calendar are not yet implemented.
3. **Advanced analysis:** current department analyzers are initial calculations, not institutional-grade research. The included backtest is a simple long-only moving-average baseline, not a general-purpose portfolio simulator or validated strategy-selection system. More advanced backtesting/optimization may remain specialist tools; this platform can store their results as linked reports rather than duplicating every engine.
4. **Data governance:** units, currencies, periods, subject scope and provider licensing must be checked at import. A snapshot's existence does not prove its correctness or suitability.
5. **Deployment:** the current UI is a single FastAPI-served research workspace. Production authentication, multi-user authorization, secret management, backups, monitoring and deployment hardening remain separate release work.
6. **Validation:** GitHub Actions checks code behavior, not the truth or completeness of external market data. Live-provider validation requires credentials/network access and should be performed separately.

The current code-level department inventory is therefore **12 independent analysis runners + 2 management/research workflows**. All 14 roles are registered, but their data coverage and analytical depth remain partial by design until sources and specialist methods are added.

分析手法の確信度（`confidence` / `method_confidence`）と入力データの信頼性（`input_data_reliability`）は分離する。共通runnerは、使用した入力のうち最も低い品質・状態をレポートの `data_quality` / `data_status` と警告へ反映するが、分析手法の確信度・シグナル・スコアを品質係数で乗算・変更しない。データ鮮度は `data_as_of` を用いて別途評価する。入力信頼性は品質・状態・実際に除外されたレコード率から算出する診断用参考値であり、予測確率ではない。


### 部門レポートの分析期間整合性
Research Pack は、同一対象について期間開始日・終了日が明示された部門レポートを比較し、異なる期間が混在する場合は `inconsistent_report_periods` として各レポートID・部門・期間・状態を提示する。期間の異なるレポートを同一時点の分析として単純比較しないための注意喚起であり、期間を自動的に揃えたり、レポートを除外したりはしない。開始日が終了日より後の不正な期間は `invalid_report_period` として未確認事項に記録する。期間未設定のレポートはこの比較の対象外とし、存在しない期間を推定しない。



資金フロー簡易分析は単一の最新レコードを前提とする。同じ最新観測日に複数レコードがある場合、参加者・商品・市場などの区分を識別できないまま末尾レコードを採用しない。分析を `unavailable` とし、区分ごとの分離を求める。複数レコードを自動合算・平均しない。

### 個別企業の財務データ選択
企業分析は財務スナップショット内の `date` / `as_of` / `period_end` を使って最新レコードを選択する。最新日付に内容の異なる複数レコードがある場合は、入力順で選択せず分析不可とする。日付がない複数レコードも新旧を判定できないため分析不可とする。完全一致する重複レコードは許容する。出力には観測日と `period_end` / `fiscal_period` があれば記録し、異なる会計期間・連結/単体等のデータを暗黙に混在させない。

### セクター分析の比較条件
セクター分析では、財務・決算・資金フローについて銘柄ごとの最新レコードを採用する。ただし、同一銘柄・同一最新日付に内容の異なる複数レコードがある場合は、どれかを入力順で選ばず、その銘柄を当該データの集計から除外して警告する。完全に同一の重複レコードは同一データとして扱う。財務・決算の業種横断中央値は、`period_end` / `fiscal_period` / `period` / `date` の比較キーが揃う場合のみ算出し、期間不一致または未設定なら中央値を出さない。資金フローは従来どおり観測日が一致する場合のみ集計する。これらは自動換算や期間推定を行わないための保守的な制御である。

### 部門間の入力データ整合性
Research Pack は、同じデータ種別・同じ対象について、部門レポートが異なる `data_as_of` のスナップショットを参照している場合に `inconsistent_dataset_observation_dates` を提示する。詳細には各データセットID、観測時点、参照レポートID・部門を残す。タイムゾーン付き時刻はUTCに正規化して比較する。異なる観測時点が常に誤りとは限らないため、データを自動で置換・除外せず、比較時の確認事項として扱う。単位・通貨・タイムゾーンの不一致は既存の `inconsistent_data_metadata` で別途検出する。

マクロデータセットは、簡易スコアが成長率・インフレ率等をパーセントポイントとして扱うため、`unit` が未登録の場合に `missing_dataset_metadata` として未確認事項へ追加する。単位の自動推定・換算は行わない。 同じ最新観測日に複数の `region` / `country` / `geography` が含まれる場合、対象地域を特定できないためマクロ分析を `unavailable` とし、地域を分けた入力を求める。
