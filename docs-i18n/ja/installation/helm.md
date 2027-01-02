---
translation_status: translated
---

# Helm によるインストール { #installation-via-helm }

v2.2.0 以降、公式 Helm チャートを使用し、クラスター内の [Higress](https://higress.io/) API ゲートウェイとともに Kubernetes 上へ TokenFlash をデプロイできます。

!!! note

    Higress を使用した Kubernetes 上での TokenFlash のデプロイは、現在**実験的機能**です。実行前に[制限事項](#limitations)を確認してください。

## 前提条件 { #prerequisites }

| コンポーネント | バージョン |
| ---------- | ---------- |
| Helm       | >= v3.18.4 |
| Kubernetes | >= v1.30.0 |
| TokenFlash   | >= v2.2.0  |

さらに、次の条件が必要です。

- サーバーのデータボリューム用に、クラスターでデフォルトの `StorageClass` を設定します（k3s のデフォルトは `local-path`）。または、`server.dataVolume.hostPath` を指定し、PVC の代わりにホストパスボリュームを使用します。
- GPU ワーカー用のノードに、適切な GPU ドライバーとコンテナーツールキットがあることを確認します（[インストール要件](./requirements.md)を参照）。GPU ノードにラベルを付けるため、[Node Feature Discovery（NFD）](https://kubernetes-sigs.github.io/node-feature-discovery/) も必要です。

## 制限事項 { #limitations }

- サーバーは既定でレプリカ 1 つの `StatefulSet` として動作します。`server.replicas` を 2 以上にするには、先に `server.externalDatabaseURL` を設定してください。すべてのレプリカが同一の外部データベースを使用します。既定のアンチアフィニティ規則により、各レプリカには異なるノードが必要です。
- サーバーの `tokenflash-data-dir` ボリュームには既定で PVC を使います。ワーカーではホストパスの既定値が `/var/lib/tokenflash`、コンテナー内のマウント先が `/var/lib/tokenflash` です。アップグレード前に移行先に既存のデータがあるか確認します。空のディレクトリが作成されても元のファイルは移行されません。
- デフォルトでは、同梱の組み込み `PostgreSQL` データベースを使用します。本番環境では、`server.externalDatabaseURL` で外部データベースを指定することを推奨します。
- Higress プラグインは、TokenFlash とともにインストールされる専用 Deployment から配信されます。デフォルトでは TokenFlash サーバーイメージ上で動作し、プラグインモジュールのバージョンはサーバーと一致します。Higress ゲートウェイは再起動時にこのサービスからプラグインを取得します。サービスを利用できない場合は、取得できるまでゲートウェイの起動がブロックされます。各ゲートウェイレプリカは起動時に、参照する各プラグインモジュールをこのサービスから同時にダウンロードします。そのためこのサービスのリソース（`higressPlugins.resources`）はこの突発負荷に耐えられる必要があります。ゲートウェイエージェントのタイムアウト内にダウンロードを完了できないと、そのゲートウェイ Pod は再起動されるまで Ready になりません。
- 同梱の `higress-core` サブチャートは、Higress をクラスターの Ingress コントローラーとしてデプロイします。別の Ingress コントローラーが稼働している場合は、`higress-core.enabled=false` とし、`gateway.ingressClassname` に既存の Higress インスタンスを指定します。

## k3s のインストール（任意） { #install-k3s-optional }

以下では Kubernetes ディストリビューションとして k3s を例に使用します。上記のバージョン要件を満たすほかの CNCF 準拠ディストリビューション（RKE2、kubeadm ベースのクラスター、マネージドクラウド Kubernetes）でも動作します。

Higress を Ingress コントローラーとして使うため、Traefik を無効にして k3s をインストールします。k3s の高可用性構成は、[k3s ドキュメント](https://docs.k3s.io/datastore/ha)をご覧ください。

```bash
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.30.11+k3s1 INSTALL_K3S_EXEC="--disable=traefik" sh -
```

セットアップを確認します。

```bash
kubectl version
```

## Helm による TokenFlash のインストール { #install-tokenflash-with-helm }

配布物に含まれるチャートを使用します。リポジトリの `charts/` に移動し、`TOKENFLASH_REGISTRY` にレジストリホスト、`TOKENFLASH_IMAGE_TAG` に検証済みのタグを指定します。例では `tokenflash` 名前空間を使います。

既存の Higress を使う場合は `HIGRESS_INGRESS_CLASS` に実際の IngressClass 名を設定してください。インストール例は環境に合うものを 1 つだけ選びます。アップグレード時は現在の設定を確認してください。外部データベースの接続文字列は末尾に改行のない 1 行のファイルに保存し、`TOKENFLASH_DB_URL_FILE` にパスを指定します。レジストリの認証情報が必要な場合は、`TOKENFLASH_PULL_VALUES` に設定ファイルのパスを指定します。どちらのファイルも読み取り権限を制限してください。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

!!! note

    リリース名は意図的に `tokenflash` ではなく `tokenflash-server` としています。「クラスターを登録」 でサーバー自身のクラスターをワーカーとして登録すると、同じ `tokenflash-system` 名前空間に `tokenflash` という固定名のワーカー専用 Helm リリースがインストールされます。サーバーリリースに別の名前を使うことでこの競合を回避でき、同一名前空間へのクラスター登録やワーカーのアップグレードにリリース名の競合リスクはありません。既存の `tokenflash` という名前のリリースはそのまま動作します。上記の名前でインストールした場合のみ `helm upgrade tokenflash-server …` を実行してください。

    これはデフォルトの `worker.enabled=false` を前提とします。サーバーリリースでチャート管理のワーカーを有効にした場合（`worker.enabled=true`）、サーバーリリースも固定名のオブジェクト（`worker-config` ConfigMap、`worker` Service、`registration-token` Secret）をレンダリングし、同じ名前空間への登録は初期化時の事前チェックで拒否されます（その前に登録マニフェストが、サーバー Pod が読み取る `registration-token` Secret を置き換えてしまいます）。この場合は、クラスターを別の名前空間に登録してください。

別のバージョンを使うには、対応するソース、依存イメージ、タグを揃えてください。

デフォルトでは `higress-core` サブチャートが有効で、TokenFlash とともにデプロイされます。既存の Higress を使用する場合は、同梱の Higress を無効にし、既存インスタンスを TokenFlash に指定します。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set higress-core.enabled=false \
  --set-string gateway.ingressClassname="${HIGRESS_INGRESS_CLASS:?}"
```

パラメーターの変更には、インストール時に `--set key=value` または `-f your-values.yaml` を使用します。下の[チャートパラメーター](#chart-parameters)をご覧ください。

### クローンしたリポジトリからのインストール { #installing-from-a-cloned-repository }

`TOKENFLASH_REPOSITORY` にリポジトリ URL を、`TOKENFLASH_REF` にこの版に対応する検証済みのタグまたはブランチを設定します。

```bash
git clone --branch "$TOKENFLASH_REF" --single-branch "$TOKENFLASH_REPOSITORY" tokenflash
cd tokenflash/charts
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

### Higress の個別インストール { #installing-higress-separately }

`higress-core.enabled=false` にする場合は、TokenFlash のデプロイ前に互換性のある Higress をインストールします。

```bash
# Add the Higress Helm repository
helm repo add higress.io https://higress.io/helm-charts

# Install higress-core (match the version pinned by the TokenFlash chart)
helm install higress higress.io/higress-core \
  --namespace higress-system --create-namespace \
  --version 2.2.8
```

IngressClass が使用可能で、名前が `gateway.ingressClassname` と一致することを確認します。

```bash
kubectl get ingressclass higress
# NAME      CONTROLLER                      PARAMETERS   AGE
# higress   higress.io/higress-controller   <none>       3m46s
```

Higress のカスタマイズについては、[Higress ドキュメント](https://higress.cn/en/docs/latest/ops/deploy-by-helm)をご覧ください。

## TokenFlash へのアクセス { #accessing-tokenflash }

サーバー Pod が Ready になるまで待ちます。

```bash
kubectl get pods -n tokenflash-system -w
```

初期管理者パスワードを取得します。サーバー Pod の名前は `<release-name>-server-0` で、デフォルトの `tokenflash-server` リリースでは `tokenflash-server-server-0` です。

```bash
kubectl exec -it -n tokenflash-system tokenflash-server-server-0 -- \
  cat /var/lib/tokenflash/initial_admin_password
```

`server.ingress.hostname` を設定していない場合は、Ingress から TokenFlash UI のアドレスを取得します。Ingress 名はリリース名と同じです（デフォルトは `tokenflash-server`）。

```bash
kubectl get ingress -n tokenflash-system tokenflash-server \
  -o jsonpath="{.status.loadBalancer.ingress[0].ip}"
```

ブラウザーでアドレスを開き、ユーザー名 `admin` と取得したパスワードでログインします。

## よく使う設定 { #common-configuration }

### ワーカー DaemonSet の有効化 { #enabling-worker-daemonsets }

ワーカー DaemonSet はデフォルトで無効です（`worker.enabled=false`）。有効にすると、CPU ワーカーの DaemonSet（`<release>-worker`）と、`worker.gpuVendors` に指定した各 GPU ベンダーの DaemonSet（`<release>-worker-<vendor>`）が生成されます。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set worker.enabled=true \
  --set 'worker.gpuVendors={nvidia}'
```

`worker.gpuVendors` の対応値：`nvidia`、`mthreads`、`amd`、`ascend`、`hygon`、`metax`、`iluvatar`、`cambricon`、`denglin`、`thead`、`intel`。それ以外の名前（スペルミスなど）を指定するとレンダリングが失敗し、対応値が表示されます。

!!! note

    たとえば NVIDIA の既定の `nodeSelector` は `feature.node.kubernetes.io/pci-10de.present: "true"` を要求します。NFD が付与したノードラベルを確認してください。一致するノードがない場合、DaemonSet の希望 Pod 数が 0 になることがあります。`Pending` の Pod だけを確認すると、この状態を見落とします。

    `intel` ベンダーは例外です。Intel の PCI ベンダー ID（`8086`）は NIC や統合 GPU と共有されているため、チャートは Intel のディスプレイクラス（`03xx`）デバイス向けに `feature.node.kubernetes.io/pci-03_8086.present` を公開する NFD `NodeFeatureRule` をインストールし、`feature.tokenflash.ai/acceleratable=true` と合わせて選択します。これには NFD の `NodeFeatureRule` CRD が必要です。代わりに独自のラベルを使用する場合（同梱のルールもスキップされます）は、`worker.intel.nodeSelector` を設定します（例：`--set-string 'worker.intel.nodeSelector.intel\.feature\.node\.kubernetes\.io/gpu=true'`）。統合 GPU のみを搭載したノードはオペレーターにより `acceleratable=false` とマークされ、代わりに CPU ワーカーが動作します。ただし、Intel 統合 GPU と他ベンダーのディスクリート GPU（例：NVIDIA）を併載するワークステーションノードは他ベンダー側で `acceleratable=true` となるため、複数ベンダー有効時（例：`worker.gpuVendors={nvidia,intel}`）に両方の DaemonSet に一致しホスト名アンチアフィニティで競合します。`worker.intel.nodeSelector` で Intel ディスクリート GPU ノードに固定してください。モデル Pod は `worker.intel.injectionPolicy`（デフォルトは空で、ランタイムの `Auto` に委任：オペレーターが Intel カードを管理している場合は KDP、それ以外は `Env` にフォールバック）を通じて Intel カードを取得します。詳細は [Intel GPU 要件](requirements.md#intel-gpu) を参照してください。

GPU ベンダーを 1 つ以上指定すると（`worker.gpuVendors` が空でない場合）、すべてのワーカー Pod に必須の `podAntiAffinity`（topologyKey=hostname）が追加されます。2 つのワーカーが同じノードを共有しないため、`hostNetwork: true` のポート競合を防止できます。

CPU ワーカーの DaemonSet は、`nodeSelector` の `feature.tokenflash.ai/acceleratable: "false"` により、どの GPU ベンダーにも選択されないノードを対象にします。これらのノードにワーカーを配置しない場合は `worker.cpuEnabled=false` にします。たとえば、GPU ノードと同じクラスターのコントロールプレーンにワーカーを追加したくない場合です。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set worker.enabled=true \
  --set worker.cpuEnabled=false \
  --set 'worker.gpuVendors={nvidia}'
```

この場合、`worker.gpuVendors` には対応ベンダーを 1 つ以上指定する必要があります。指定がないとワーカー DaemonSet が 1 つも生成されないため、インストールは拒否されます。GPU DaemonSet には常に `-<vendor>` 接尾辞が付き、CPU ワーカーを無効にしても `<release>-worker` に改名されることはありません。

または、インストール後に UI の 「クラスター」と「ワーカーノード」 ページから GPU クラスターとワーカーノードを追加できます。

### 外部データベースの使用 { #using-an-external-database }

TokenFlash はデフォルトで組み込み PostgreSQL を使用します。外部 PostgreSQL または MySQL を使用するには、`server.externalDatabaseURL` を設定します。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set-file server.externalDatabaseURL="${TOKENFLASH_DB_URL_FILE:?}"
```

### カスタム証明書による HTTPS の有効化 { #enabling-https-with-a-custom-certificate }

`server.ingress.hostname` を設定し、`server.ingress.tls` に PEM 形式の証明書と秘密鍵を指定します。ホスト名がない場合や証明書と秘密鍵の片方しかない場合、Helm はインストールを拒否します。秘密鍵を含む設定ファイルは、リポジトリの外で読み取り権限を制限して保管します。

```yaml
# values.yaml
server:
  ingress:
    hostname: tokenflash.example.com
    tls:
      cert: |-
        -----BEGIN CERTIFICATE-----
        MIID...
        -----END CERTIFICATE-----
      key: |-
        -----BEGIN PRIVATE KEY-----
        MIIE...
        -----END PRIVATE KEY-----
```

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  -f values.yaml
```

### Higress ゲートウェイのリソースの見積もり { #sizing-the-higress-gateway }

Higress ゲートウェイ（Envoy）はすべてのクライアント推論トラフィックを処理します。そのメモリ使用量はルート/設定の変更頻度と同時接続数に比例して増加し、LLM ワークロードはストリーミング応答のため接続を長時間維持するので、継続的な負荷の下でメモリは上昇し続けます。同梱の `higress-core` サブチャートのデフォルトは requests・limits ともに `2` CPU / `2Gi` で、継続運用には不十分です。そのため TokenFlash チャートはゲートウェイの **limits** を `4` CPU / `4096Mi` に引き上げています（requests はサブチャートのデフォルト `2` CPU / `2048Mi` のまま）。

!!! warning

    ゲートウェイの OOMKill は推論の中断だけにとどまりません。ゲートウェイ経由の処理中のリクエストはすべて切断され、さらにワーカーがゲートウェイのアドレス経由でサーバーに接続している場合、すべてのワーカー接続も同時に切断され、クラスター全体の一斉再接続が発生してモデルサービスが利用不能になることがあります。下記の[ワーカーをサーバーに直接接続する](#connecting-workers-directly-to-the-server)を参照してください。

チューニングのルール:

- **上限に達する前にメモリを監視する。** 同梱の Prometheus はゲートウェイの Envoy 統計を収集するため、`envoy_server_memory_allocated` と `envoy_server_memory_heap_size` にアラートを設定してください（Higress が別の名前空間にある場合は `gateway.namespace` を参照）。`container_memory_working_set_bytes` は kubelet/cAdvisor の指標で、クラスター単位の Prometheus でのみ取得できます。通常運用でメモリが上限に近づき続けるなら、`higress-core.gateway.resources.limits.memory` を引き上げてください。最初の OOMKill を待ってはいけません。
- **ゲートウェイの可用性。** レプリカ数の既定値は `2`（`higress-core.gateway.replicas`）です。各レプリカはすべてのルート設定を保持し、並行するリクエストを分担します。`higress-core.gateway.service.externalTrafficPolicy` が `Local` の場合、ノード内に利用可能なゲートウェイのエンドポイントがある場合にのみ転送します。LoadBalancer では `healthCheckNodePort` で確認できます。NodePort では外部ロードバランサーに別途ヘルスチェックを設定します。
- **OOM 対策の手段はメモリ上限です。** サブチャートには CPU 使用率ベースの HPA が付属しています。リクエスト負荷の平滑化には役立ちますが、OOM は**防げません**。ゲートウェイのメモリは CPU ではなく接続数とリクエストサイズに依存するためです。オートスケーリングを有効にしても、メモリ上限には必ず余裕を持たせてください。
- **HPA は `replicas` を上書きします。** `higress-core.gateway.autoscaling.enabled=true` にすると Deployment は `replicas` を使わなくなり、サブチャートの `autoscaling.minReplicas` のデフォルトは `1` なので、HPA を有効にするだけではゲートウェイが 1 Pod まで縮小されます。HPA を有効にするなら `autoscaling.minReplicas` を必ず `2` 以上に設定してください。

```yaml
# values.yaml
higress-core:
  gateway:
    replicas: 2
    resources:
      requests:
        cpu: 2000m
        memory: 4096Mi
      limits:
        cpu: 4000m
        memory: 8192Mi   # raise further if memory keeps climbing
    autoscaling:
      enabled: true
      minReplicas: 2    # the HPA ignores `replicas`; keep this >= 2
      maxReplicas: 5
      targetCPUUtilizationPercentage: 80
```

#### 画像リクエストのメモリ見積もり { #sizing-for-image-requests }

通常のメモリ使用量はルートや接続数で決まりますが、リクエストサイズによっては急増します。リクエストを検査・書き換えるゲートウェイプラグインはそれぞれリクエストボディ全体をバッファするため、メモリは処理中のリクエストバイト（同時リクエスト数 × ボディサイズ）に比例して増えます。典型的な例は Base64 でエンコードされた画像を含むリクエストです。JSON 内では画像 1 枚がファイルサイズの 1.33 倍を占めます。

下表は、TokenFlash のデフォルトプラグインチェーンと模擬の上流サーバーを使い、1 つのゲートウェイ Pod（2 CPU / 4Gi）で各ケース 60 秒間のストリーミング負荷を、それぞれ新しい Pod から開始して測定したものです。容量の計算式ではなく、桁を判断するための参考値です:

| 画像数 | リクエストボディ | 同時リクエスト数 | 処理中 | アイドル時からの増分 |
|---|---|---|---|---|
| 1 | 1.3 MB | 64 | 85 MB | 約 0.1 GiB |
| 8 | 10.7 MB | 4 | 43 MB | 約 0.2 GiB |
| 32 | 42.7 MB | 4 | 171 MB | 約 1.8 GiB |
| 32 | 42.7 MB | 16 | 683 MB | **OOMKilled** |

リクエストあたりのコストはボディサイズより速く増加し、負荷が終わってもメモリはすぐには戻りません。そのためリクエスト数ではなく処理中のバイト数で予算を立ててください。4Gi の Pod では処理中のリクエストボディを合計 200 MB 程度に抑えるか、`higress-core.gateway.resources.limits.memory` を引き上げてください（複数画像のトラフィックでは 8Gi が出発点として妥当です）。レプリカを増やすことも有効です。リクエストが分散されるためです。

その他の Higress カスタマイズについては、[Higress Helm ドキュメント](https://higress.cn/en/docs/latest/ops/deploy-by-helm)を参照してください。

### ワーカーをサーバーに直接接続する { #connecting-workers-directly-to-the-server }

ワーカーとサーバー間の登録、ハートビート、モデル/インスタンスの watch（および `tunnel` プロキシモードの常設 WebSocket）は制御プレーントラフィックであり、クライアントの推論トラフィックとは独立しています。Higress ゲートウェイを**経由すべきではありません**。経由すると、ゲートウェイの再起動や OOMKill ですべてのワーカー接続が同時に切断されます。

Chart 管理のワーカーは正しく構成されています。`worker.enabled=true` で `worker.serverURL` が未設定の場合、ワーカーはクラスター内 Service（`http://<release>-server.<namespace>.svc:<server.apiPort>`）に登録し、ゲートウェイを完全にバイパスします。アドレスを自分で指定する場合は、この headless Service ではなく ClusterIP Service（`<release>-server-cluster-ip`）を優先してください。headless 名は Pod IP に解決され、サーバーのフェイルオーバー後に古くなる可能性があります。

確認すべきパスは 「クラスターを登録」 で登録されたクラスター（または `--server-url` で起動したワーカー）です。登録マニフェストの `worker.serverURL` はサーバーが生成し、クラスター固有の 「サーバー URL」、`server_external_url`、リクエスト Host の順に解決されます。クラスターに上書きがなければ、サーバーの*外部* URL になります。Helm デプロイでは通常、これが ingress アドレス、つまり Higress ゲートウェイです。この構成では、ゲートウェイ OOM の影響範囲はリクエストの中断にとどまりません:

- すべてのワーカーがサーバーへの接続を同時に失います。`tunnel` モードではトンネル経由で中継される処理中の推論ストリームがすべて切断され、トンネルクライアントは指数バックオフ（1 秒から最大 60 秒、ジッター付き）で再接続します。`direct`/`worker` モードにトンネルはありませんが、モデルとインスタンスの watch は長時間維持される HTTP ストリームであり、同じく切断されて一斉再接続と再取得が発生します。ハートビートは周期的な呼び出しで、失敗しても次の周期で再試行するだけです。

- 障害がハートビートの猶予期間（`TOKENFLASH_WORKER_HEARTBEAT_GRACE_PERIOD`、デフォルト 150 秒）を超えると、ワーカーはオフラインと判定されモデルルートが取り下げられます。推論プロセスが動作し続けていても、モデルサービスは利用不能になります。

制御プレーンのパスをゲートウェイから分離するには、ワーカーがサーバーに直接届くアドレスを指すようにします:

- **Register Cluster のクラスター:** クラスターの 「サーバー URL」 を直接到達できるアドレス（ワーカーがサーバーと同じクラスターにあればクラスター内 Service、そうでなければサーバー Service 専用の NodePort/LoadBalancer）に設定し、登録マニフェストを再取得して再適用します。これはクラスター側で行い、`helm upgrade --set worker.serverURL=…` では行わないでください。次に manifest が適用されるとき、bootstrap Job がサーバー描画の values で worker リリースを再インストールし、ゲートウェイの URL が戻ってきます。manifest 管理のリリースの横に 2 つ目の worker-only リリースを追加しないでください。worker DaemonSet が重複し（その Pod は `hostNetwork` のポート反 affinity で Pending のまま）、2 つ目の operator も立ち上がります。

- **Kubernetes 外のワーカー:** `--server-url` に直接到達できるアドレスを指定して起動します。

- **ワーカー専用の Helm リリース。** 同じ名前空間に手動でインストールする場合、イメージ取得用の Secret がすでにあれば `imagePullSecret.create: false` を設定します。`registrationTokenSecretName` に対象クラスター用の Secret 名（例：`registration-token`）を指定します。この Secret には `TOKENFLASH_TOKEN` が必要です。サーバーだけをインストールした場合、この Secret は作成されません。ワーカー側ではサーバーとゲートウェイを無効にします。登録マニフェストで管理している場合、この手順は不要です。

```yaml
# values.yaml for a worker-only release in the server's cluster
server:
  enabled: false
higress-core:
  enabled: false
imagePullSecret:
  create: false
registrationTokenSecretName: registration-token
worker:
  enabled: true
  serverURL: http://tokenflash-server-server-cluster-ip.tokenflash-system.svc:30080
```

これによりゲートウェイはクライアントの推論トラフィックのみを扱い、ゲートウェイの再起動はワーカーの登録、ハートビート、watch に影響しなくなります。プロキシモード自体は [ワーカー接続モード](../user-guide/cluster-management.md#worker-connection-modes) を参照してください。

### Higress で Watch リクエストを分離する { #isolating-watch-requests-in-higress }

サーバーの `/v2` API への長時間接続する Watch ストリームは、これまでゲートウェイの `/` ルートを利用していました。このルートでは、リクエストごとに各推論用 Wasm フィルター内でコンテキストが作成されます。コンテキストは作成された Wasm VM 世代を保持するため、ストリームが開いている間は Higress が古い VM を解放できませんでした。サーバーは既定で `/v2` プレフィックスへの `GET` リクエストをこれらのフィルターから分離するようになりました。メインの Ingress の隣に `<release>-api` Ingress（`/v2`、`pathType: Prefix`）と、そのルートで推論用 Wasm フィルターを無効化する EnvoyFilter を作成します。認証とリクエストヘッダーのクリーンアップは引き続き有効で、既存のストリームは再接続まで元のルートを使います。

サーバーの `gateway_watch_isolation` 設定（`--gateway-watch-isolation`、`TOKENFLASH_GATEWAY_WATCH_ISOLATION`）で制御します。

- `auto`（既定）: ゲートウェイが Higress 2.2.8 以降のときに有効です。バージョンは、ゲートウェイの名前空間にある `higress-config` ConfigMap、次に `higress-gateway` Deployment の `app.kubernetes.io/version` ラベルから読み取ります。組み込みゲートウェイは同梱バージョンを使います。バージョンを判定できない場合は分離は無効になり、サーバーがその理由をログに出力します。
- `on`: ゲートウェイのバージョンにかかわらず有効にします。ルート単位の `FilterConfig.disabled` が機能することが分かっているゲートウェイでのみ使用してください。古い Envoy はルート設定全体を拒否します。
- `off`: リソースを作成せず、以前に作成されたものは削除します。

これより前のバージョンのサーバーでは、サーバーリリースの `gateway.watchIsolation.enabled=true` が手動スイッチとして引き続き使えます。`higress-core.global.enableIstioAPI=true` が必要で、`/v2/models`、`/v2/model-instances`、`/v2/model-files`、`/v2/inference-backends`、`/v2/benchmarks`、`/v2/cache-service-instances` の完全一致パスへの `watch=true` 付きの新しい `GET` リクエストのみに一致する `<release>-watch` Ingress と、10 個の推論用 Wasm フィルターをスキップする `<release>-watch-disable-ai-wasm` EnvoyFilter を作成します。有効にする前に、これらのリソースを手動で作成したことがある場合は Helm の所有権を確認してください。

### プライベートレジストリからのイメージ取得 { #pulling-images-from-a-private-registry }

TokenFlash サーバー・ワーカー、higress-plugins、同梱の higress-core の gateway/controller/pilot のイメージをミラーリングされたプライベートレジストリから取得するには、`global.hub` を上書きします。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

`global.hub` は `TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY` としてサーバーにも渡され、推論エンジンのイメージ（vLLM、llama.cpp など）も同じレジストリから取得されます。

Promtail または Higress 内蔵の Plugin サーバーを有効にする場合は、[それらのプライベートイメージリポジトリを個別に設定](./air-gapped.md#optional-higress-images-for-helm)してください。

TokenFlash のワークロードの取得用認証情報を指定すると、チャートは `tokenflash-image-pull-secret` という `docker-registry` Secret を作成できます。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  -f "${TOKENFLASH_PULL_VALUES:?}"
```

既存の Secret を使用するには、`global.imagePullSecrets` を置き換えます。

```yaml
global:
  imagePullSecrets:
    - name: my-existing-secret
```

## チャートパラメーター { #chart-parameters }

よく使うパラメーターを以下に示します。完全かつ正式な一覧は、チャートの `charts/tokenflash-chart/values.yaml` と `charts/tokenflash-chart/README.md` をご覧ください。

| パラメーター | デフォルト | 説明 |
| -------------------------------------- | ------------------------ | -------------------------------------------------------------------------- |
| `debug`                                | `false`                  | デバッグモードを有効化。 |
| `registrationToken`                    | `null`                   | ワーカー登録トークン。`null` の場合はランダムに生成して再利用。 |
| `clusterDomain`                        | `cluster.local`          | Kubernetes クラスターサービスのドメイン接尾辞。 |
| `global.hub`                           | `docker.io`              | コンテナーレジストリのホスト。プライベートレジストリでは上書き。 |
| `global.imagePullSecrets`              | `[tokenflash-image-pull-secret]` | 全 Pod に付与しサブチャートにも伝播するイメージ取得用 Secret。 |
| `global.nodeSelector`                  | `{}`                     | 全コンポーネントのデフォルト nodeSelector。コンポーネント側の値で置換。 |
| `image.repository`                     | `tokenflash/tokenflash`      | 名前空間を含むイメージリポジトリ。最終参照は `{global.hub}/{repository}:{tag}`。 |
| `image.tag`                            | `null`                   | イメージタグ。デフォルトはチャートの `appVersion`。 |
| `image.pullPolicy`                     | `IfNotPresent`           | イメージ取得ポリシー。 |
| `imagePullSecret.credentials.registry` | `docker.io`              | チャートが取得用 Secret を作る際のレジストリホスト。 |
| `imagePullSecret.credentials.username` | `null`                   | レジストリのユーザー名。パスワードとともに指定すると Secret を作成。 |
| `imagePullSecret.credentials.password` | `null`                   | レジストリのパスワード。ユーザー名とともに指定すると Secret を作成。 |
| `server.ingress.hostname`              | `null`                   | サーバーの Ingress ホスト名。 |
| `server.ingress.tls.cert`              | `null`                   | Ingress の TLS 証明書（PEM）。秘密鍵とともに設定すると HTTPS を有効化。 |
| `server.ingress.tls.key`               | `null`                   | Ingress の TLS 秘密鍵（PEM）。 |
| `server.externalDatabaseURL`           | `null`                   | 外部データベースの接続文字列（PostgreSQL または MySQL）。 |
| `server.dataVolume.hostPath`           | `null`                   | サーバーデータボリュームのホストパス。PVC の代わりに hostPath を使用。 |
| `server.dataVolume.size`               | `100Gi`                  | サーバーデータボリュームのサイズ（PVC）。 |
| `server.apiPort`                       | `30080`                  | API サービスポート。 |
| `server.metricsPort`                   | `10161`                  | サーバーメトリクスポート。 |
| `server.environmentConfig`             | `{}`                     | TokenFlash サーバーに渡す追加の環境変数。 |
| `server.nodeSelector`                  | `{}`                     | サーバー Pod の nodeSelector。空でなければ `global.nodeSelector` を置換。 |
| `gateway.ingressClassname`             | `higress`                | Higress IngressClass の名前。見つかるとクラスター内ゲートウェイモードを有効化。 |
| `gateway.watchIsolation.enabled`       | `false`                  | `/v2` ルートを自ら分離しない旧バージョンのサーバー向けの手動 Watch 分離。[Higress で Watch リクエストを分離する](#isolating-watch-requests-in-higress) を参照してください。 |
| `higress-core.enabled`                 | `true`                   | 同梱の Higress ゲートウェイをデプロイ。すでに導入済みなら無効化。 |
| `higress-core.gateway.replicas`        | `2`                      | Higress ゲートウェイのレプリカ数。可用性のため 2 以上を維持。 |
| `higress-core.gateway.resources`       | limits `4` CPU / `4096Mi` | ゲートウェイのリソース。limits はサブチャートのデフォルトより引き上げ済み。[Higress ゲートウェイのリソースの見積もり](#sizing-the-higress-gateway)を参照。 |
| `higress-core.gateway.autoscaling.enabled` | `false`              | ゲートウェイの CPU ベース HPA。OOM は防げないため、メモリ上限は別途適正に設定すること。 |
| `higress-core.gateway.autoscaling.minReplicas` | `1`                      | HPA 有効時の最小レプリカ数。HPA は `replicas` を上書きするため、2 以上に設定してください。 |
| `worker.serverURL`                     | `""`                     | ワーカーが登録するサーバーアドレス。空ならクラスター内サーバー Service を使用。ゲートウェイ経由のルーティングは避ける。 |
| `worker.enabled`                       | `false`                  | ワーカー DaemonSet を生成。 |
| `worker.gpuVendors`                    | `[nvidia]`               | GPU ベンダー。各ベンダーの DaemonSet に加えて CPU DaemonSet を作成。 |
| `worker.cpuEnabled`                    | `true`                   | CPU ワーカー DaemonSet を生成。`false` の場合は GPU ベンダーが必要。 |
| `worker.nodeSelector`                  | `{}`                     | 基本のワーカー nodeSelector。空でなければ `global.nodeSelector` を置換。 |
| `worker.port`                          | `10150`                  | ワーカーのサービスポート。 |
| `worker.metricsPort`                   | `10151`                  | ワーカーメトリクスポート。 |
| `worker.dataDir`                       | `/var/lib/tokenflash`      | 各ワーカー Pod の `/var/lib/tokenflash` にマウントするホストパス。 |
| `worker.environmentConfig`             | `{}`                     | TokenFlash ワーカーに渡す追加の環境変数。 |

## アンインストール { #uninstallation }

削除前に現在のコンテキスト、名前空間、リリース名、リソースの所有者、バックアップを確認します。次のコマンドは情報の表示のみを行います。未導入のリソースの確認は省略してください。

```bash
kubectl config current-context
helm list -A
kubectl get pvc -n tokenflash-system
kubectl get instances.worker.tokenflash.ai -A
kubectl get workloads.kueue.x-k8s.io -A
```

1. コントローラーの稼働中に新規ジョブの受け付けを止め、対象のワークロードだけを順次停止します。各テナントの名前空間で、このリリースの `Instance` と `Workload` が残っていないか確認します。

2. オペレーターを削除する場合、ワークロードの終了後に専用のワーカーおよびデバイス用コントローラーを停止します。Kueue は引き続き稼働させます。このリリース専用のリソースを `LocalQueue`、`ClusterQueue`、`AdmissionCheck`、`ResourceFlavor` の順に削除し、各段階でファイナライザーの完了を待ちます。処理が止まった場合は該当するコントローラーを復旧し、イベントを調べます。

3. リリースごとに確認します。ワーカー用の `tokenflash` とサーバー用の `tokenflash-server` は名前空間が異なる場合があります。例の名前を実際の名前に置き換え、予行実行で削除対象を確認してから、対象を指定して `helm uninstall` を実行します。

```bash
helm uninstall tokenflash -n tokenflash-system --dry-run
helm uninstall tokenflash-server -n tokenflash-system --dry-run
```

共有の Kueue、NFD、Higress リソースは残します。Webhook や APIService の利用状況も確認してください。CRD を削除すると、クラスター全体でその種類のオブジェクトが削除されます。再インストールする場合は、名前空間とサーバー用 PVC（例：`tokenflash-data-dir-tokenflash-server-server-0`）を残します。回収ポリシーが `Delete` の場合、PVC の削除に伴い保存データも失われることがあります。
