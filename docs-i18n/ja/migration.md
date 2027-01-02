---
translation_status: translated
---

# v0.7 以前から v2 への移行 { #migrating-from-v07-and-earlier-versions-to-v2 }

!!! note

    このページは v0.7 以前が対象です。`rc1` で PostgreSQL を使用中の場合は、配布ソースの `pack/UPGRADE.md` に従ってください。バックアップを隔離したデータベースに復元し、接続先を `TOKENFLASH_DATABASE_URL` に設定します。`SOURCE_NAMESPACE` に旧製品のプレフィックスを小文字で指定し、次の読み取り専用コマンドを実行します。JSON レポートが出力され、終了コードが 1 の場合は該当箇所が残っています。エラーが出た場合は先に原因を調べてください。

```bash
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --check
```

Kubernetes では、ボリューム名 `tokenflash-data-dir` とコンテナーパス `/var/lib/tokenflash`、各ノードの実際のマウント先を確認します。旧既定ディレクトリからデータをコピーし、全ノードで検証してから移行コマンドに `--k8s-data-ready` を付けてください。このオプションにはデータをコピーする機能はありません。独自に設定したホストパスは維持します。

## 移行前の準備 { #before-migration }

### 破壊的変更 { #breaking-changes }

#### 1. Ollama モデルソースの削除（v0.7.x 以降） { #1-removal-of-ollama-model-source-since-v07x }

- **変更：** バージョン 0.7 以降、TokenFlash はモデルソースとして `ollama` をサポートしていません。
- **影響：** ソースが `ollama` のモデル、モデルファイル、モデルインスタンスは、アップグレード時に保持されません。
- **必要な対応：** v0.7 より前のバージョンから更新し、現在 `ollama` ソースからデプロイしたモデルがある場合は、アップグレード前に手動で移行する必要があります。  
  影響を受けるモデルは、次の対応ソースのいずれかを使用して再デプロイすることを推奨します。
    - Hugging Face
    - ModelScope
    - ローカルパス

    アップグレードを開始する前に、**TokenFlash UI** からモデルを再デプロイして移行できます。

### データのバックアップ { #backup-your-data }

書き込みを停止し、データベース、データボリューム、設定、モデルファイルをバックアップします。復元を事前に検証し、切り戻しに備えて旧データベース、イメージ、ボリュームを一式で保管します。[インストール要件](./installation/requirements.md)を確認し、各ホストで必要な Docker とアクセラレーターランタイムが利用できることを確認します。

## 移行手順 { #migration-steps }

### 既存のデータディレクトリの確認 { #identify-your-legacy-data-directory }

以前のマウントと起動設定を確認します。[データの保存場所](faq.md#where-are-tokenflashs-data-stored)も参照してください。`MIGRATION_COPY` にホスト上の書き込み可能な検証用コピーの絶対パスを設定します。必要なサービスアカウントにだけコピーへのアクセス権を付与し、親ディレクトリの権限は広げないでください。

### Docker によるサーバーの移行 { #migrate-server-using-docker }

`TOKENFLASH_IMAGE` に、検証済みのローカルイメージの完全な参照を固定タグまたはダイジェスト付きで設定します。サーバーとワーカーは同じリリースにそろえます。

#### 組み込みデータベースの移行（SQLite → PostgreSQL） { #embedded-database-migration-sqlite-postgresql }

この手順は書き込みを停止した SQLite のスナップショット専用です。`database.db` と対応する WAL ファイルを一緒に保管します。次のコマンドは隔離環境でサーバーを起動し、新しい PostgreSQL データベースを初期化します。検証用コピーに既存の PostgreSQL データディレクトリや移行完了マーカーがないことを確認してください。

```bash
(
  set -eu
  test -s "$MIGRATION_COPY/database.db"
  for path in postgresql/data postgres/data run/state_migration_done run/migration_done; do
    test ! -e "$MIGRATION_COPY/$path" || exit 1
  done
  docker run -d --name tokenflash-migration-preview --network none --pull=never \
    --mount "type=bind,src=$MIGRATION_COPY,dst=/var/lib/tokenflash" \
    --env TOKENFLASH_DATA_MIGRATION=true \
    "$TOKENFLASH_IMAGE" --disable-worker --gateway-mode disabled \
    --disable-builtin-observability
)
```

コンテナーログとコピー内の `run/state_migration_done` を確認し、アカウント、デプロイ、使用量を元のデータと照合します。次回の起動からは `TOKENFLASH_DATA_MIGRATION` を外します。失敗した場合は原因を調べ、改めて作成したコピーで再試行します。再試行のために既存のデータベースやマーカーを削除しないでください。

#### 外部データベースの移行 { #external-database-migration }

バックアップを別のデータベースに復元し、接続先を `TOKENFLASH_DATABASE_URL` で渡します。`TOKENFLASH_DATA_MIGRATION` は設定しません。隔離したサーバーの接続先は検証用データベースに限定します。スキーマのリビジョンと各テーブルの行数を確認してから切り替えを計画してください。

### Docker によるワーカーの移行 { #migrate-workers-using-docker }

まず Linux の検証用ワーカーを 1 台移行します。更新後のコンソールで対象クラスターの登録コマンドを生成し、サーバー URL、登録用認証情報、マウント先、ランタイムを確認します。ワーカーデータには別のコピーを使用します。ワーカーがオンラインになり、テストモデルを読み込めることを確認してから残りのワーカーを移行します。

### ほかの GPU アーキテクチャ { #other-gpu-architectures }

ホストごとに[アクセラレーターランタイムの要件](./installation/requirements.md#accelerator-runtime-requirements)を確認し、搭載したアクセラレーターとドライバーに合うデバイスマッピングとコンテナーランタイムを使用してください。

### モデルインスタンスの再作成 { #recreating-model-instances }

インスタンスが `Starting` のまま進まない場合、ワーカーのログ、モデルパス、イメージの取得可否、空きメモリを確認します。原因を解消したら、対象のインスタンスを 1 つ再作成し、テストリクエストで動作を確認してから残りの作業に進みます。

### llama-box からの移行 { #migration-from-llama-box }

以前のバージョンで llama-box を推論バックエンドとして使用していた場合、v2.0.0 以降ではサポートされないことに注意してください。代わりにカスタム推論バックエンドで llama.cpp を使用します。

1. Inference Backend ページで `llama.cpp` カスタムバックエンドを作成します。llama.cpp の設定については、[こちら](./user-guide/inference-backend-management.md#enable-community-inference-backend)をご覧ください。
2. Deployment ページで、元々 llama-box で起動したモデルを編集し、バックエンドを llama.cpp に変更します。
3. 保存後にモデルインスタンスを再作成します。

!!! Note

    現在、カスタム推論バックエンドでは複数ワーカー間の分散推論に対応していません。

### カスタムバックエンドバージョンからの移行 { #migration-from-custom-backend-versions }

TokenFlash v2.0.0 より前にカスタムバックエンドバージョンを使用していた場合、それらは Python 仮想環境に依存しており、v2.0.0 以降では**サポートされない**ことに注意してください。現在、すべての推論バックエンドはコンテナー環境で動作します。

モデルを引き続き使用するには、次のいずれかの方法で**再作成する**必要があります。

**方法 1 - 組み込みバックエンドバージョンを使用：**

TokenFlash v2.0.0 以降は、組み込み推論バックエンドに事前設定された複数のバージョンを提供します。モデルのデプロイメントを再作成し、モデルの要件に最も合う組み込みバージョンを選択してください。

**方法 2 - 組み込みバックエンドにカスタムバージョンを追加：**

組み込みバージョンが要件に合わない場合は、カスタムバージョンを追加して組み込み推論バックエンドを拡張できます。詳しい手順は、[組み込み vLLM 推論バックエンドへのカスタムバージョンの追加](user-guide/inference-backend-management.md#example-add-a-custom-version-to-the-built-in-vllm-inference-backend)をご覧ください。
