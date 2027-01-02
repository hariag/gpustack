---
translation_status: translated
---

# Docker によるインストール { #installation-via-docker }

## 前提条件 { #prerequisites }

**TokenFlash サーバー：**

- [Docker](https://docs.docker.com/engine/install/) が必要です。Docker Desktop（Windows、macOS）にも対応しています。

**TokenFlash ワーカー：**

- [Docker](https://docs.docker.com/engine/install/) が必要です。Docker Desktop には**対応していません**。
- TokenFlash ワーカーノードは Linux のみに対応しています。Windows を使用する場合は WSL2 を検討し、Docker Desktop は使用しないでください。macOS は TokenFlash ワーカーノードに対応していません。
- ハードウェアに適した GPU ドライバーとコンテナーツールキットがインストールされていることを確認します。詳細は[インストール要件](./requirements.md)をご覧ください。

## TokenFlash サーバーのインストール { #install-tokenflash-server }

次のコマンドを実行して、Docker で TokenFlash サーバーをインストール・起動します。

ソースからデプロイする場合は、ビルドまたは確認済みのサーバーとワーカーのイメージを使用します。各ホストでタグを含むイメージ名を `TOKENFLASH_IMAGE` に設定してください。

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --stop-timeout 60 \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    "${TOKENFLASH_IMAGE:?}"
```

!!! note

    TokenFlash v2 は、すべての GPU デバイスタイプに共通のコンテナーイメージを使用します。

## 起動 { #startup }

TokenFlash コンテナーのログを確認します。

```bash
sudo docker logs -f tokenflash
```

サーバーが起動したら、ブラウザーで `http://your_host_ip` を開き、TokenFlash UI にアクセスします。

初回ログイン画面のコマンドでは、Docker Compose のコンテナー名 `tokenflash-server` を使用しています。上記の `docker run` の例を使用した場合は、`tokenflash` に置き換えてください。別の名前を指定した場合は、`docker ps` に表示されるサーバーコンテナーの名前または ID を使用してください。

ユーザー名 `admin` とデフォルトのパスワードでログインします。初期パスワードは次のコマンドで取得できます。

```bash
sudo docker exec -it tokenflash \
    cat /var/lib/tokenflash/initial_admin_password
```

## GPU クラスターとワーカーノードの追加 { #add-gpu-clusters-and-worker-nodes }

`Clusters` と `Workers` ページの案内に従って、GPU クラスターとワーカーノードを追加します。

## カスタム設定 { #custom-configuration }

以下では、TokenFlash サーバーコンテナーの起動時に指定できるカスタム設定の例を説明します。使用可能なオプションの一覧は、[CLI リファレンス](../cli-reference/start.md)をご覧ください。

### カスタム証明書による HTTPS の有効化 { #enable-https-with-custom-certificate }


```diff
 sudo docker run -d --name tokenflash \
     ...
     -p 80:80 \
+    -p 443:443 \
     --volume tokenflash-data:/var/lib/tokenflash \
+    --volume /path/to/cert_files:/path/to/cert_files:ro \
+    -e TOKENFLASH_SSL_KEYFILE=/path/to/cert_files/your_domain.key \
+    -e TOKENFLASH_SSL_CERTFILE=/path/to/cert_files/your_domain.crt \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

`TOKENFLASH_SSL_CERTFILE` にはサーバー証明書を格納し、その後に中間証明書を
続けます。サーバー証明書がプライベート CA によって署名されている場合は、
PEM 形式の CA バンドルも追加すると、ワーカーとベンチマークコンテナーが
サーバーを自動的に検証できます。

```diff
 sudo docker run -d --name tokenflash \
     ...
+    -e TOKENFLASH_SSL_CA_CERTFILE=/path/to/cert_files/ca-bundle.crt \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

自己署名サーバー証明書の場合、別の CA バンドルが設定されていなければ
証明書ファイル自体が使用されます。パブリック CA が発行した証明書には、
追加の CA 設定は不要です。

登録コマンドには、ブートストラップ CA バンドルの SHA-256 チェックサムが含まれます。
ワーカーは、TLS 検証を行わずにダウンロードしたバンドルをインストールする前に、
このチェックサムを検証します。これは証明書ピンニングではありません。
サーバーが通常の TLS 検証に成功する場合、ワーカーは既存の信頼ストアを使用し、
ブートストラップバンドルのダウンロードや確認は行いません。

ワーカーは、検証済み CA をまずシステムの信頼ストアにインストールします。
ストアを更新できない場合、またはワーカーの TLS クライアントが別のバンドルを
使用する場合は、一時的に統合したバンドルを `SSL_CERT_FILE` で指定し、
自身と子プロセスで使用します。運用担当者が提供した既存の証明書は保持されます。
注入されたブートストラップ CA を置換する場合、以前に注入したバンドルは保持されません。

ワーカーでサーバー証明書をまったく検証できない場合の最終手段として、
`--insecure-tls`（または `TOKENFLASH_INSECURE_TLS=true`）で起動すると、
サーバーへの接続時の証明書検証を省略できます。通信は暗号化されますが、
傍受に対する保護は失われるため、信頼できるネットワークでのみ使用してください。
詳細は [CLI リファレンス](../cli-reference/start.md)をご覧ください。

### 外部データベースの使用 { #using-an-external-database }

TokenFlash はデフォルトで組み込み PostgreSQL データベースを使用します。PostgreSQL や MySQL などの外部データベースを使用するには、TokenFlash コンテナーの起動時に `TOKENFLASH_DATABASE_URL` 環境変数または `--database-url` 引数を設定します。対応データベースと検証済みバージョンの一覧は、[データベース要件](requirements.md#database-requirements)をご覧ください。

```diff
 sudo docker run -d --name tokenflash \
     ...
     --volume tokenflash-data:/var/lib/tokenflash \
+    -e TOKENFLASH_DATABASE_URL="postgresql://username:password@host:port/dbname" \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

### 外部サーバー URL の設定 { #configure-external-server-url }

クラウドプロバイダーでワーカーをプロビジョニングする場合は、ワーカー登録用の外部サーバー URL を設定し、ワーカーがサーバーに正しく接続できるようにします。

```diff
sudo docker run -d --name tokenflash \
    ...
+   -e TOKENFLASH_SERVER_EXTERNAL_URL="https://your_external_server_url" \
    "${TOKENFLASH_IMAGE:?}"
    ...
```

### 追加の信頼済み CA { #additional-trusted-cas }

TokenFlash がプライベート CA や企業内 CA の発行した証明書を使用するサービス（自己ホストの ID プロバイダー、Hugging Face ミラー、内部 API エンドポイントなど）と通信する場合は、CA 証明書をコンテナーの `/usr/local/share/ca-certificates/` 配下にマウントします。TokenFlash は起動時にマウントされた CA 証明書を自動でインポートし、システムの信頼ストアに追加します。

```diff
 sudo docker run -d --name tokenflash \
     ...
     --volume tokenflash-data:/var/lib/tokenflash \
+    --volume /path/to/custom-root-ca.crt:/usr/local/share/ca-certificates/custom-root-ca.crt:ro \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

!!! note

    CA 証明書は PEM 形式で、拡張子を `.crt` にする必要があります。`--volume` フラグを追加すれば、複数の CA 証明書をマウントできます。

## Docker Compose によるインストール { #installation-via-docker-compose }

### 前提条件 { #prerequisites_1 }

- [Docker Compose](https://docs.docker.com/compose/install/) が必要です。
- [必要なポート](./requirements.md#port-requirements)が使用可能であることを確認します。

### デプロイ { #deployment }

Docker Compose ファイルと設定ファイルは、TokenFlash リポジトリ (`docker-compose/`)で管理されています。

`TOKENFLASH_REPOSITORY` にリポジトリ URL を、`TOKENFLASH_REF` にこの版に対応する検証済みのタグまたはブランチを設定します。

```bash
git clone --branch "$TOKENFLASH_REF" --single-branch "$TOKENFLASH_REPOSITORY" tokenflash
cd tokenflash/docker-compose
```

TokenFlash サーバーを起動します。

```bash
sudo env TOKENFLASH_IMAGE="${TOKENFLASH_IMAGE:?}" docker compose -f docker-compose.server.yaml config --images
sudo env TOKENFLASH_IMAGE="${TOKENFLASH_IMAGE:?}" docker compose -f docker-compose.server.yaml up -d
```

サーバーが起動したら、ブラウザーで `http://your_host_ip` を開き、TokenFlash UI にアクセスします。

ユーザー名 `admin` とデフォルトのパスワードでログインします。初期パスワードは次のコマンドで取得できます。

```bash
sudo docker exec -it tokenflash-server cat /var/lib/tokenflash/initial_admin_password
```

組み込みおよび外部の監視機能については、[可観測性](../user-guide/observability.md)をご覧ください。
