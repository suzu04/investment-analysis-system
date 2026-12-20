# Investment Analysis System — Starter

このZIPは、Colabで開発を始めるための**実ファイル入りスターター**です。
設計方針は「専門モジュールを疎結合にし、共通データ形式・API・DBを介して統合する」ことです。

> 注意：これは完成済みの投資判断システムではありません。土台となる構造、共通スキーマ、DB、API、各部門の最小実装、テストを含みます。実データ取得・売買接続・本番運用には追加実装と検証が必要です。

## 構成
- `app/` : FastAPIアプリとAPIルート
- `investment_system/` : 共通モデル、DB、分析部門、統合判断、リスク、ポートフォリオ
- `tests/` : 最小テスト
- `notebooks/` : Colab用の起動例
- `config/` : 設定例

## Colabでの利用
1. ZIPをColabにアップロード
2. 次のセルを実行

```python
!unzip -o /content/investment_system_starter.zip -d /content/investment-analysis-system
%cd /content/investment-analysis-system
!pip install -r requirements.txt
!pip install -e .
!pytest -q
```

API起動（Colabでは必要に応じてポート公開方法を別途設定）:
```python
!uvicorn app.main:app --host 0.0.0.0 --port 8000
```

ローカル確認:
- `GET /health`
- `GET /api/v1/system/modules`
- `POST /api/v1/analysis/demo`

## GitHubへ保存
リポジトリ内で:
```bash
git add .
git commit -m "Add investment system starter"
git push
```

## 開発原則
1. 各専門部門は共通の `AnalysisResult` を返す。
2. 専門部門同士を直接 import しない。統合層が結果を集約する。
3. データ取得元・取得時刻・単位・欠損を明示する。
4. 判断結果には根拠・不確実性・リスクを含める。
5. 最初は分析・検証専用。自動発注は実装しない。
