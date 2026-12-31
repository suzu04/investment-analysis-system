# 運用・保守手順

## 1. データベースの保存先

標準設定ではSQLite DBは investment_system_starter/data/investment.db に保存されます。DATABASE_URLを設定した場合はそのSQLiteファイルが対象です。DBファイルはGit管理対象外です。

Colabのランタイム内にだけDBを置くと、ランタイム終了・切断・再作成で消失する可能性があります。継続利用する場合は、Google Drive等の永続ストレージ上にDBを置くか、定期的にバックアップを永続ストレージへコピーしてください。Drive上のDBを複数ランタイム・複数プロセスから同時に直接操作する構成は避け、原則として単一プロセスで利用してください。

## 2. バックアップ

アプリのプロジェクトルート（investment_system_starter）で実行します。

```bash
python scripts/database_ops.py backup
```

既定ではプロジェクト直下の backups/ にUTC時刻付きSQLiteバックアップを作成します。SQLiteのbackup APIを使うため、稼働中のDBファイルを単純コピーする方式ではありません。作成後に PRAGMA integrity_check を実行し、破損があればバックアップを成功扱いにしません。既存ファイルへの上書きもしません。

保存先を指定する場合:

```bash
python scripts/database_ops.py backup --output /path/to/persistent-backups/investment.sqlite3
```

Colabでは、作成したバックアップをGoogle Drive等へコピーしてください。ランタイム内の backups/ だけでは永続バックアップになりません。

## 3. バックアップの検証

```bash
python scripts/database_ops.py verify --path backups/investment-YYYYMMDDTHHMMSSZ.sqlite3
```

SQLite整合性、テーブル一覧、ファイルサイズを表示します。整合性検証はDBファイル構造の検査であり、データの正確性や取得漏れを保証するものではありません。

## 4. 復元

必ずFastAPI/Colab上のアプリを停止してから実行します。復元先DBは置き換えられます。復元前の現行DBが存在する場合は、先に backups/pre-restore-<UTC時刻>.sqlite3 へ退避します。

```bash
python scripts/database_ops.py restore --source /path/to/backup.sqlite3 --confirm-restore
```

--confirm-restore がない場合は復元しません。復元元の整合性を確認してから置き換え、置換後も整合性を検査します。復元後にアプリを再起動し、ダッシュボードの件数・最新データ・レポート参照を確認してください。

## 5. 更新・定期実行

- 現在の自動取得はYahoo Financeの日足市場データのみです。マクロ、財務、決算、資金フロー、先物・オプション等は公式/契約データまたは出典付き手動取込が必要です。
- GitHub Actionsはコードのテストを実行する仕組みであり、市場データを定期取得したり、Colabランタイムを常時起動したりするものではありません。
- Colabは常時稼働・定時実行の基盤ではありません。まずは利用時に取得・分析・バックアップを行う運用とし、定期実行が必要になった段階で永続実行環境と監視を別途用意してください。
- Yahoo Finance/yfinanceは非公式の公開データ経路です。取得成功を完全性・正確性・リアルタイム性の保証として扱わないでください。

## 6. セキュリティと復旧限界

- APIキーや契約データ認証情報はコード・GitHubへ直接書かず、環境変数または実行環境のSecret管理を使用してください。
- 現行ワークスペースは個人利用向けのAPI認証・ユーザー権限・外部公開防御を実装していません。インターネットへ直接公開しないでください。
- バックアップはDBファイルの保全です。外部データの再取得、APIキー、Colabランタイム、GitHub設定、外部AIの会話履歴までは復元しません。
- バックアップは同じ端末・同じランタイム内だけに置かず、別の永続ストレージにも保管してください。重要な変更前と定期的な利用後にバックアップを作成してください。
