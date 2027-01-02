---
translation_status: translated
---

# クラスターのデプロイメントのアップグレード { #upgrade-a-cluster-deployment }

`TOKENFLASH_IMAGE` に、ビルドまたは検証したイメージの完全な参照先を指定してください。固定タグかダイジェストを含めます。まずローカルを確認し、イメージがなければ取得します。サーバーとワーカーには同じバージョンを使用します。

TokenFlash はワーカーノードを[クラスター](../user-guide/cluster-management.md)にまとめて管理します。このページでは、TokenFlash サーバーの更新後に、クラスターのワーカーデプロイメントをアップグレードする方法を説明します。

!!! note

    1. 最初に TokenFlash **サーバー**をアップグレードし（[Docker によるアップグレード](docker.md)、[Helm によるアップグレード](helm.md)を参照）、次にクラスターのデプロイメントを更新します。

    2. ワーカーはサーバーと**同じバージョン**に更新します。安定版サーバーに `main`（開発版）やリリース候補（rc）のワーカーイメージを混在させないでください。

アップグレードの方法は、元のデプロイ方法に対応します（[クラスター管理](../user-guide/cluster-management.md)を参照）。Docker クラスターでは新しいイメージでデプロイを再実行し、Kubernetes クラスターでは新しいイメージを指定したマニフェストを再適用します。

## Docker クラスター { #docker-cluster }

Docker クラスターのワーカーは、クラスターの **ノードを追加** ステップで生成される `docker run` コマンドで起動したコンテナーです。新しいイメージを取得し、古いコンテナーを削除して、以前と**同じ引数とボリューム**で再作成し、各ワーカーを更新します。

ワーカーごとに処理の完了を待ち、対象クラスターで新しく生成したコマンドを使って再作成します。ワーカー名とデータボリュームを維持し、登録先のサーバー URL を確認します。無効な登録トークンは再発行してください。次のコマンドはワーカーを停止せずに対象イメージを確認します。

```bash
docker image inspect "${TOKENFLASH_IMAGE:?}" --format "{{.Id}}" || docker pull "${TOKENFLASH_IMAGE:?}"
```

!!! tip

    対象バージョンの最新の `docker run` コマンドは TokenFlash UI から取得できます。**クラスター** ページでクラスターの **ノードを追加** ステップを開き、生成された **起動コマンド** をコピーします。

### 既存の Docker ワーカーでトレースを有効にする { #enable-tracing-on-existing-docker-workers }

サーバーで組み込み Tempo が有効な場合、アップグレード後の Docker ワーカーはポート `4317` を公開せずに、認証が必要なサーバー API 経由でトレースを自動転送します。サーバーと組み込み Tempo の間の通信には相互 TLS が必要です。

外部レシーバーに切り替えるには、まず `TOKENFLASH_TRACE_OTLP_ENDPOINT=<server-reachable-host>:<port>` を設定し、`TOKENFLASH_TRACE_INGEST_URL` を未設定のままにして、サーバーコンテナーを再作成します。次に、`-e TOKENFLASH_TRACE_OTLP_ENDPOINT=<worker-reachable-host>:<port>` を指定して各ワーカーコンテナーを再作成します。ワーカーの識別情報を維持するため、既存のワーカー名とデータボリュームをそのまま使用してください。

アップグレード後に既存のモデルインスタンスを再起動し、インスタンス専用のトレース認証情報を取得してください。

## Kubernetes クラスター { #kubernetes-cluster }

Kubernetes クラスターのワーカーは、クラスター登録時に適用したマニフェストに基づき、TokenFlash Operator が管理する DaemonSet としてデプロイされます。更新するには、新しいバージョン用に生成されたマニフェストを再適用します。

1. **クラスター** ページで更新する Kubernetes クラスターを見つけます。
2. 操作列の三点ボタンをクリックし、**クラスターを登録** を選択します。
3. **起動コマンド** ステップまで進み、生成されたコマンドをコピーします。
4. `kubectl` がインストールされ、対象クラスター用の `kubeconfig` が設定された環境でコマンドを実行します。更新されたマニフェストが再適用され、Operator がワーカーの DaemonSet を新しいバージョンにローリング更新します。

ワーカー Pod が `Ready` になれば、クラスターは新しいバージョンで稼働しています。

ワーカー専用の Helm リリースでは、生成された登録構成を再適用するか、ワーカーと推論コンテナーから到達できる受信先のアドレスを `tracing.endpoint` に指定します。ログのエクスポートは `logging.endpoint` で個別に設定します。[Helm の設定](../user-guide/observability.md#configure-helm)を参照してください。

## クラウドプロバイダーのクラスター { #cloud-provider-cluster }

クラウドでプロビジョニングするクラスター（DigitalOcean など）では、各ワーカーノードを cloud-init で初期化します。設定は `/var/lib/tokenflash/config.yaml` に書き込まれ、`/opt/tokenflash-run-worker.sh` 経由で `tokenflash-worker` コンテナーが起動します。既存ノードを更新するには、SSH で接続し、同じ設定とボリュームを再利用して新しいイメージでコンテナーを再作成します。

```bash
# SSH into the worker node, then:
NEW_IMAGE="${TOKENFLASH_IMAGE:?}"

set -e
docker image inspect "$NEW_IMAGE" >/dev/null || docker pull "$NEW_IMAGE"
docker stop -t 60 tokenflash-worker
docker rm tokenflash-worker

docker run -d --name tokenflash-worker \
  -e "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME=tokenflash-worker" \
  --restart=unless-stopped \
  --privileged \
  --network=host \
  -v /var/lib/tokenflash:/var/lib/tokenflash \
  -v /var/run/docker.sock:/var/run/docker.sock \
  "$NEW_IMAGE" \
  --config-file=/var/lib/tokenflash/config.yaml
```

!!! note

    ワーカープールのスケールアウトなどで**新たにプロビジョニングする**ノードも新しいバージョンで起動するように、UI でクラスターのイメージ設定も更新してください。[クラスター管理](../user-guide/cluster-management.md#operating-worker-pools)をご覧ください。
