---
translation_status: translated
---

# エアギャップ環境へのインストール { #air-gapped-installation }

TokenFlash は、インターネットに接続できないエアギャップ（オフライン）環境にインストールできます。

起動後はサーバー自体がこのドキュメントを配信します。下の[ドキュメント](#documentation)をご覧ください。

## 前提条件 { #prerequisites }

### ドライバー { #driver }

ハードウェアに適した GPU ドライバーがシステムにインストールされていることを確認します。

ドライバーの互換性については、[インストール要件](./requirements.md)をご覧ください。

### コンテナー実行環境 { #container-running-environment }

[Docker](https://docs.docker.com/engine/install/) が必要です。

システムがコンテナーツールキットに対応している場合は、必要に応じてインストール・設定します（NVIDIA Container Toolkit、AMD ROCm Container Toolkit など）。

### コンテナーイメージ { #container-images }

配布元のレジストリにアクセスできるマシンで TokenFlash CLI を使い、デプロイに必要なイメージを一覧表示してダウンロードします。作成したアーカイブをオフライン環境に転送し、インポートしてください。

- `tokenflash copy-images`：レジストリ間でイメージを同期します。
- `tokenflash save-images`：イメージをダウンロードしてローカルに保存します。
- `tokenflash load-images`：ローカルパッケージからイメージをインポートします。
- `tokenflash list-images`：現在のバージョンのイメージマニフェストを表示します。

以下では、これらの CLI コマンドの使い方を説明します。

- **イメージのコピー**

検証済みのサーバー、ワーカー、推論バックエンドのイメージを用意してください。[Docker Hub](https://hub.docker.com/) や [Quay.io](https://quay.io/) を使用する場合は、コピーする前に配布元、イメージ名、バージョンタグを確認します。

インターネットに接続できるマシンから必要なコンテナーイメージを内部レジストリに転送するには、TokenFlash の `copy-images` コマンドを使用します。

ネットワークに接続したホストで、`TOKENFLASH_IMAGE` に検証済みのアプリイメージを、`TOKENFLASH_REGISTRY` に内部レジストリを指定します。認証が必要な場合は `TOKENFLASH_REGISTRY_ENV` に、`DESTINATION_USERNAME` と `DESTINATION_PASSWORD` を記載してアクセス権を制限した環境変数ファイルのパスを指定します。認証が不要な場合は環境変数ファイルの指定を省略できます。`save-images` の出力に加え、アプリのイメージ自体もオフライン環境に転送してください。

```bash
sudo docker run --rm -it --entrypoint "" --env-file "${TOKENFLASH_REGISTRY_ENV:?}" "${TOKENFLASH_IMAGE:?}" \
    tokenflash copy-images \
    --destination "${TOKENFLASH_REGISTRY:?}"
```

`Docker Hub` への接続が遅い場合は、配布元が `Quay.io` に同じバージョンを公開していることを確認し、ソースレジストリに `quay.io` を指定します。

```bash hl_lines="3"
sudo docker run --rm -it --entrypoint "" --env-file "${TOKENFLASH_REGISTRY_ENV:?}" "${TOKENFLASH_IMAGE:?}" \
    tokenflash copy-images \
    --source quay.io \
    --destination "${TOKENFLASH_REGISTRY:?}"
```

!!! note

    イメージパッケージの一覧表示、保存、読み込みには同じバージョンを使用します。読み込み前に、オフラインホストの `TOKENFLASH_IMAGE` にインポート済みのアプリイメージを指定してください。

`copy-images` の詳細は、[CLI リファレンス](../cli-reference/copy-images.md)をご覧ください。

- **イメージ一覧の表示**

内部レジストリに直接アクセスできない場合は、まず `TOKENFLASH_IMAGE` イメージを取得し、`list-images` コマンドでダウンロードが必要なイメージを確認できます。

```bash
sudo docker run --rm -it --entrypoint "" \
    "${TOKENFLASH_IMAGE:?}" \
    tokenflash list-images
```

!!! note

    イメージパッケージの一覧表示、保存、読み込みには同じバージョンを使用します。読み込み前に、オフラインホストの `TOKENFLASH_IMAGE` にインポート済みのアプリイメージを指定してください。

表示される一覧には、対応するすべてのアクセラレーター、推論バックエンド、バージョン、アーキテクチャが含まれます。一部のみ必要な場合は、[CLI リファレンス](../cli-reference/list-images.md)でフィルタリングのオプションを確認してください。

- **イメージのコピーと読み込み**

対象がエアギャップ環境、またはインターネットに接続できない環境の場合は、接続可能なマシンで必要なイメージをダウンロードし、オフライン環境へ転送して読み込みます。

この手順には、TokenFlash の `save-images` と `load-images` コマンドを使用します。

**イメージのコピー**

インターネットに接続できるマシンで次のコマンドを実行し、必要なイメージをダウンロードしてパッケージ化します。

```bash
sudo docker run --rm -it --entrypoint "" \
 -v ./tokenflash-air-gapped:/tokenflash-air-gapped \
 --workdir /tokenflash-air-gapped \
 "${TOKENFLASH_IMAGE:?}" \
 tokenflash save-images \
 --platform linux/amd64 \
 --backend cuda \
 --backend-version 12.9 \
 --service vllm \
 --service-version 0.15.1 \
 --max-workers 3 \
 --max-retries 3
```

このコマンドは、指定したプラットフォーム、バックエンド、サービス構成に基づいて必要なコンテナーイメージを取得し、`tokenflash-air-gapped` ディレクトリにローカルパッケージとして保存します。この例では、フィルターで一部のイメージだけをダウンロードする方法を示しています。

!!! note

    イメージパッケージの一覧表示、保存、読み込みには同じバージョンを使用します。読み込み前に、オフラインホストの `TOKENFLASH_IMAGE` にインポート済みのアプリイメージを指定してください。

フィルターを調整して、必要なイメージだけをダウンロードできます。すべてのオプションは、[CLI リファレンス](../cli-reference/save-images.md)をご覧ください。

ダウンロードが完了したら、USB ドライブや内部のファイル転送など、任意の方法で生成されたディレクトリをエアギャップ環境に移します。

**イメージの読み込み**

対象のマシンで、保存済みのイメージをローカルのコンテナーランタイムに読み込みます。

```bash
sudo docker run --rm -it --entrypoint "" \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume ./tokenflash-air-gapped:/tokenflash-air-gapped \
    --workdir /tokenflash-air-gapped \
    "${TOKENFLASH_IMAGE:?}" \
    tokenflash load-images \
    --platform linux/amd64 \
    --max-workers 3 \
    --max-retries 3 \
    /tokenflash-air-gapped
```

このコマンドは、指定したディレクトリ内のすべてのイメージパッケージをローカル Docker デーモンにインポートし、TokenFlash から利用できるようにします。

!!! note

    イメージパッケージの一覧表示、保存、読み込みには同じバージョンを使用します。読み込み前に、オフラインホストの `TOKENFLASH_IMAGE` にインポート済みのアプリイメージを指定してください。

`load-images` の詳細は、[CLI リファレンス](../cli-reference/load-images.md)をご覧ください。

### Helm 向けのオプションの Higress イメージ { #optional-higress-images-for-helm }

Promtail と Higress 内蔵の Plugin サーバーはデフォルトで無効です。同梱の Higress チャートでどちらかを有効にする場合は、そのイメージを個別にミラーリングしてください。TokenFlash の `copy-images` と `save-images` コマンドにはこれらのイメージが含まれず、`global.hub` を設定するだけでは公開の Higress レジストリから取得されます。

- `higress-registry.cn-hangzhou.cr.aliyuncs.com/higress/promtail:2.9.4` を
  `myregistry.example.com/higress/promtail:2.9.4` へミラーリングします。
- `higress-registry.cn-hangzhou.cr.aliyuncs.com/higress/plugin-server:2.2.8` を
  `myregistry.example.com/higress/plugin-server:2.2.8` へミラーリングします。

使用するコンポーネントの設定を Helm の values ファイルに追加します。以下の例では両方を有効にしています。

```yaml
global:
  hub: myregistry.example.com
higress-core:
  global:
    o11y:
      enabled: true
      promtail:
        image:
          repository: myregistry.example.com/higress/promtail
          tag: "2.9.4"
    enablePluginServer: true
  pluginServer:
    hub: myregistry.example.com
    tag: "2.2.8"
```

Promtail の `repository` にはリポジトリの完全パスを指定し、タグは別に指定します。Plugin サーバーでは、デフォルトのイメージ名を使用する場合、チャートは `pluginServer.hub` の後に `/higress/plugin-server` を付加します。レジストリに認証が必要な場合は、Promtail には `higress-core.gateway.imagePullSecrets`、Plugin サーバーには `higress-core.pluginServer.imagePullSecrets` に取得用 Secret を追加します。

## インストール { #installation }

必要なイメージを内部コンテナーレジストリに用意したら、エアギャップ環境に TokenFlash をインストールできます。

```diff
 sudo docker run -d --name tokenflash \
     --restart unless-stopped \
     --stop-timeout 60 \
     -p 80:80 \
     --volume tokenflash-data:/var/lib/tokenflash \
     "${TOKENFLASH_IMAGE:?}" \
+    --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"

```

### 認証が必要なレジストリからの推論バックエンドイメージの取得 { #pulling-inference-backend-images-from-a-secure-registry }

内部コンテナーレジストリで認証が必要な場合は、  
TokenFlash ワーカーの起動時に次の環境変数を設定し、ランナーイメージを取得できるようにします。

レジストリで認証が必要な場合は、読み取り権限を制限した環境変数ファイルを `TOKENFLASH_WORKER_ENV` で指定します。ファイルに `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_USERNAME` と `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_PASSWORD` を設定し、ワーカーのコンテナーに渡します。

```diff
 sudo docker run -d --name tokenflash \
     ...
+    --env-file "${TOKENFLASH_WORKER_ENV:?}" \
     "${TOKENFLASH_IMAGE:?}" \
     --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"

```

### デフォルト以外の名前空間からの推論バックエンドイメージの取得 { #pulling-inference-backend-images-from-non-default-namespace }

内部コンテナーレジストリでデフォルトの `tokenflash` 以外の名前空間を使用する場合は、\
TokenFlash ワーカーの起動時に次の環境変数を設定し、ランナーイメージを取得できるようにします。

```diff
 sudo docker run -d --name tokenflash \
     ...
+    --env TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE="${TOKENFLASH_NAMESPACE:?}" \
     "${TOKENFLASH_IMAGE:?}" \
     --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"
```

TokenFlash クラスターで管理するワーカーでは、代わりにクラスターの [ワーカー Configuration YAML](../user-guide/cluster-management.md#worker-configuration-yaml) で `container_namespace` を設定できます。この設定はデフォルトのワーカー、ランナー、ランタイムイメージに適用されるため、ワーカーイメージに個別のリポジトリー上書きが必要な場合を除き、`image_repo` を別途設定する必要はありません。

`container_namespace` を設定すると、ワーカーが解決する他のデフォルト `tokenflash/*` イメージにも適用されます。これには `benchmark-runner` とキャッシュサービスイメージが含まれます。使用するワークロードに必要なすべてのイメージをミラーしてください。

## ドキュメント { #documentation }

サーバーにはこのドキュメントが同梱され、`/help/` で配信されるため、エアギャップ環境からオンラインサイトに接続する必要はありません。

```
http://<your_tokenflash_server>/help/
```

内容はサーバーイメージのビルド元バージョンのオンラインドキュメントと同じで、検索もオフラインで動作します。
