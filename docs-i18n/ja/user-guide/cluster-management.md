# クラスターとワーカーノード { #cluster-management }

TokenFlash は、クラスター単位のワーカー管理と複数のクラスタータイプをサポートしています。`DigitalOcean` などの **クラウド環境** でクラスターを作成するほか、セルフホストのクラスターを作成して `Docker` の実行コマンドでワーカーを追加できます。また、セルフホストの `Kubernetes` クラスターにあるすべてのノードを TokenFlash ワーカーとして登録することもできます。

## クラスターの作成 { #create-cluster }

1. **リソース管理** の **クラスター** を開き、**クラスターを追加** をクリックします。
2. セルフホスト環境（`Docker` または `Kubernetes`）か、クラウド環境（`DigitalOcean` または `SHUIHUA FUTURE`）を選びます。
3. 組織内で重複しないクラスター名を入力します。**詳細設定** で **TokenFlash サーバー URL** を確認し、必要に応じてノード設定を変更します。
4. 以下の該当する環境の手順に進みます。コンソールで保存しただけでは、ノードにサービスはインストールされません。

### Docker クラスターの作成 { #create-docker-cluster }

1. `Docker` を選択し、**名前** を入力して **保存** をクリックします。説明の入力は任意です。
2. **ノードを追加** で対象ホストの GPU ベンダーを選び、**次へ** をクリックします。試験的にサポートしているハードウェアには、カードにその旨が表示されます。
3. **環境を確認** に表示されるコマンドを対象ホストで実行します。確認に失敗した項目があれば、解決してから次に進みます。
4. **引数を指定** で、サーバーからアクセスできる **ノード IP** を指定するか、**自動検出** を使います。既存のモデルファイルを再利用する場合は **追加ボリュームのマウント** を設定します。
5. **コマンドを実行** のスクリプトをコピーし、対象ホストで実行します。`docker run` コマンドを自分で作成する場合は、`--token` または `TOKENFLASH_TOKEN` で登録トークンを指定します。トークンは第三者に開示しないでください。

後でホストを追加するには、**クラスター** で対象クラスターの操作メニューから **ノードを追加** を選択し、手順 2 ～ 5 を繰り返します。

### Kubernetes クラスターの登録 { #register-kubernetes-cluster }

1. `Kubernetes` を選択します。**設定** で **名前** を入力し、用途に応じて **モデルサービス** または **GPU サービス** を選びます。
2. **詳細設定** を開き、サーバー URL、名前空間、**ボリュームマウント** の先頭の項目を確認します。予約ボリューム名は `tokenflash-data-dir` です。コンテナ内のパスとホストパスの既定値はどちらも `/var/lib/tokenflash` です。既存のクラスターを編集する場合は、各ホストで実際のデータディレクトリを確認してください。予約ボリュームが欠けていた場合は、元のホストパスを絶対パスで入力します。
3. **保存** をクリックし、**クラスターを登録** を選択します。**今はスキップ** を選んで、後でクラスター一覧の操作メニューから登録することもできます。
4. **ハードウェアタイプを選択** で対象の GPU ベンダーをすべて選択します。GPU のないノードにもワーカーをデプロイする場合は **CPU ノード** を選択します。CPU のみのクラスターでは、既定の GPU ベンダーの選択を解除してください。少なくとも 1 項目を選択します。選択した GPU ベンダーごとに DaemonSet が作成され、`nodeSelector` で対象のノードが指定されます。
5. **環境を確認** のコマンドを対象環境で実行します。すべての確認に合格したら **コマンドを実行** を開きます。`kubeconfig` の接続先を確かめてから、生成されたコマンドを `kubectl` で実行します。最後にコンソールで、対象のワーカーが準備完了になったことを確認します。

#### Kubernetes クラスターのオプション { #kubernetes-cluster-options }

`Kubernetes` クラスターの作成時または編集時には、**設定** ステップで、**名前** と **説明** に加えて次のオプションを設定できます。

- **クラスターの種類**（必須）— クラスターの用途を選択します。
    - **モデルサービス** — モデル API やトークンベースのサービスの公開など、LLM 推論と API サービングに使用します。
    - **GPU サービス** — 対話型の開発、学習ジョブ、カスタム環境など、オンデマンドの GPU 計算に使用します。

**詳細設定** 設定では、次の Kubernetes デプロイオプションを設定できます。

- **名前空間** — クラスターのマニフェストの生成先となる Kubernetes 名前空間です。空の場合は `tokenflash-system` を使用します。
- **ボリュームマウント** — すべてのワーカーポッドにマウントするボリュームです。先頭の項目は TokenFlash のデータディレクトリ専用で、サーバーが管理します。それ以外のエントリーはユーザー側で設定でき、それぞれに **ボリューム名**、**コンテナ内のパス**、**読み取り専用** フラグを指定して **ストレージの提供元** を選択します。
    - **ホストパス** — ノード上のパスです。**パスの種類**（例: `Directory`、**ディレクトリ（存在しない場合は作成）**、`File`、`Socket`、`Character Device`、`Block Device`）を指定します。
    - **永続ボリューム要求（PVC）** — 既存の **PVC 名** です。読み取り専用に設定することもできます。
    - `ConfigMap` — **ConfigMap 名** です。存在を任意とする設定もできます。

    先頭の項目は `tokenflash-data-dir` です。`/var/lib/tokenflash` に読み書き可能な状態でマウントされ、ソースは **ホストパス** に固定されています。UI はこれらの項目をロックし、編集できるのはノード上のパスだけです。サーバーは保存のたびにこれらを書き換えます。削除、並べ替え、別のソース種別の指定はできません。API で `k8s_options` を送信する場合も、先頭にこの項目がないとリクエストは拒否されます。`k8s_options` は既存の設定全体を置き換えるため、先頭の項目が欠落したリクエストを受け付けると、**名前空間** や **GPU サービス** の設定まで失われるおそれがあります。設定を変更しない場合は、更新リクエストで `k8s_options` を省略してください。保存済みの設定にこのエントリーがないクラスターは、[Kubernetes クラスターの設定を保存できない](../troubleshooting.md#kubernetes-cluster-settings-cannot-be-saved) の手順で修復します。
- **レジストリの認証情報** — プライベートレジストリーから TokenFlash イメージを取得する際に使うイメージプルシークレットです。エントリーごとに **レジストリのアドレス**、**ユーザー名**、**パスワード** を指定します。
- **ノードセレクター** — このクラスターの TokenFlash ワークロードを、ラベルが一致するノードに限定します。チャートの `global.nodeSelector` として渡され、各コンポーネントがフォールバック先として参照するため、ワーカー DaemonSet とオペレーターに適用されます。また、この設定に対応するオペレーターリリースでは、オペレーターがデプロイするコンポーネント（Kueue、Node Feature Discovery のコントロールプレーン、CSI コントローラー）にも適用されます。意図的に対象外となるワークロードが 2 種類あります。1 つは、対象ノード全体をカバーする必要がある Node Feature Discovery のラベラーと CSI ノードプラグインです。これらを限定すると、ほかのすべてのノードにラベルが付かなくなり、ワーカー自身が選択条件に使うラベルも失われます。もう 1 つはチャートのインストールフックです。リリースが存在する前に実行されるため、リリース自身が付けるラベルを待つことはできません。ワーカー DaemonSet は、これらのラベルに加えて GPU ベンダーラベルも保持します。ノードは両方に一致する必要があります。
- **デフォルトのコンテナレジストリ** — このクラスターの TokenFlash イメージを解決する際に使うデフォルトのレジストリーです。未設定の場合はサーバーのデフォルトにフォールバックします（プレースホルダーは `docker.io`）。
- **Operator イメージ** — TokenFlash Operator のコンテナーイメージを上書きします。空の場合はサーバーのデフォルトを使用します。
- **GPU サービスの固定アクセスアドレス** — **クラスターの種類** が **GPU サービス** の場合のみ表示されます。このクラスターの GPU インスタンスにアクセスするためにオペレーターが使用する静的アドレス（例: LoadBalancer の VIP）です。省略できます。
- **ノード設定 YAML** — 以下の[ワーカー設定 YAML](#worker-configuration-yaml) を参照してください。

    **ホストパスを変更する前に**、各ワーカーで現在のデータの保存先を確認してください。新規クラスターではホスト側も既定で `/var/lib/tokenflash` を使用します。既存のデータが別のパスにある場合は、そのパスを引き続き使用できます。設定を保存してもファイルはコピーされません。パスを変更する場合は、データを移行し、マウント先を確認してからワークロードを再開してください。

#### 名前空間と Pod Security Admission { #namespaces-and-pod-security-admission }

TokenFlash は、自身が管理する名前空間として `tokenflash-system`（または **名前空間** の設定値）と、クラスターを使用する組織ごとの `tokenflash-<org>` を作成し、それぞれに [Pod Security Admission](https://kubernetes.io/docs/concepts/security/pod-security-admission/) の `privileged` レベルのラベルを付けます。

```yaml
pod-security.kubernetes.io/enforce: privileged
pod-security.kubernetes.io/audit: privileged
pod-security.kubernetes.io/warn: privileged
```

**必要な理由。** Pod Security Admission は Kubernetes に組み込まれており、Pod の*作成時*に適用されます。レベルに適合しない Pod は Pending のまま残るのではなく、即座に拒否されます。モデル、キャッシュサービス、ベンチマークの Pod には、`baseline` と `restricted` レベルで禁止されている次の機能が必要です。

| 要件 | 必要となる理由 |
| --- | --- |
| ホストネットワーク | RDMA が GID を NIC アドレスにバインドするため |
| hostPort | 分離されたペアが相手に渡すサイドチャネルのため |
| ホスト IPC | KV キャッシュバッファーを CUDA-IPC で共有するため |
| デバイスのマウント | アクセラレーターそのものを利用するため |

プリフィルとデコードを分離したデプロイでは 4 つの機能をすべて使用するため、このラベルがない場合に特に大きな影響を受けます。

**3 つのキーをすべて設定する理由。** `warn` と `audit` をクラスターのデフォルトのままにすると、Pod を作成するたびに警告が返され、監査アノテーションが記録されます。例外を適用することが想定された名前空間ではノイズとなり、ほかの場所で重要な警告が埋もれてしまいます。

**影響範囲。** `privileged` は、その名前空間内のすべての Pod が Pod Security Admission の適用を免除されることを意味します。このため、ユーザー自身のワークロードと共有する名前空間ではなく、TokenFlash が作成して管理する名前空間を使用しています。これらの名前空間には、ほかのワークロードをスケジュールしないでください。また、これらのラベルは Kyverno、Gatekeeper、OPA には影響しません。これらは別の Admission Webhook であり、ホストネットワークやデバイスマウントを禁止するポリシーがあれば、引き続き Pod は拒否されます。クラスターでこれらを使用している場合は、そちらでも TokenFlash の名前空間を許可してください。

**より厳しいレベルで拒否される内容の確認。** 実行中のワークロードに対して、何も変更せずに確認できます。

```bash
kubectl label --dry-run=server --overwrite ns <namespace> \
  pod-security.kubernetes.io/enforce=baseline
```

API サーバーは、名前空間内の既存の Pod を指定したレベルで評価し、拒否される各 Pod と、違反する制御項目を警告します。

#### Helm チャートの値 { #chart-values }

`Kubernetes` クラスターの **詳細設定** を開き、**Helm チャートの値（YAML）** に入力します。最上位には TokenFlash チャートのキーを使い、Operator の設定は `tokenflash-operator` の下に記述します。次の例では S3 CSI ドライバーのインストールを省略します。適切なドライバーがクラスターに導入済みの場合にのみ使用してください。

```yaml
tokenflash-operator:
  csi-driver-s3:
    enabled: false
```

API のフィールドは `k8s_options.helmValues` です。`PUT` に `k8s_options` を含めると、そのオブジェクト全体が置き換わります。`volumeMounts` の先頭の項目を含め、既存の設定はすべて保持してください。次の例では、現在の設定を取得し、名前と変更後のオブジェクトだけを送信します。まず環境変数 `TOKENFLASH_SERVER_URL`、`TOKENFLASH_API_KEY`、`CLUSTER_ID` を設定し、対象クラスターへの書き込み権限を確認します。対象と変更内容を確認してから保存し、マニフェストを再適用してください。

```bash
set -euo pipefail
url="$TOKENFLASH_SERVER_URL/v2/clusters/$CLUSTER_ID"
auth="Authorization: Bearer $TOKENFLASH_API_KEY"
payload=$(curl -fsS -H "$auth" "$url" | jq -ce '
  select(.k8s_options.volumeMounts[0].name == "tokenflash-data-dir")
  | {name, k8s_options}
  | .k8s_options.helmValues["tokenflash-operator"]["csi-driver-s3"].enabled = false
')
curl -fsS -X PUT -H "$auth" -H "Content-Type: application/json" \
  --data-binary @- "$url" <<< "$payload" | jq '{id, name}'
```

値は、クラスターから導出された値に対して、キーごとに深さ優先でマージされます。リストは Helm 自体と同様に、追加ではなく置き換えとなります。キーの説明は各チャートにあります。TokenFlash チャートの `values.yaml`、および `tokenflash-operator` 配下の設定については TokenFlash Operator チャートを参照してください。

一部のパスはマージされず、拒否されます。これらは、このクラスターの登録情報からサーバーが導出する設定で、リリースが発行先のクラスターと一致することを保証します。具体的には、ワーカーの報告先、実行するイメージ、そのイメージの取得元レジストリー、トークンを保持する Secret などです。API は拒否したパスを返し、`helmValues` フィールドの説明には現在の一覧が記載されています。このページで重複して記載しないことで、情報の不一致を防いでいます。

!!! note

    クラスターを保存するだけでは、Kubernetes 側は変更されません。**クラスターを登録** を再実行して、生成されたマニフェストを適用してください。クラスター内の Job が、マニフェストの要求とリリースのインストール元設定を比較し、異なる場合にのみアップグレードします。

!!! note

    リリースがデプロイする構成を変えるアップグレードでは、生成対象から外れたワーカー DaemonSet が自動的に削除されます。たとえば、CPU 専用ノードがコントロールプレーンを担うクラスターで CPU ワーカー DaemonSet を無効にする場合（`helmValues` で `worker.cpuEnabled=false` を指定）、またはクラスターが選択しなくなった GPU ベンダーを削除する場合です。`kubectl apply` はマニフェストから除外されたオブジェクトを削除しないため、アップグレード Job が、リリースで生成されなくなったすべての `<release>-worker[-<vendor>]` DaemonSet を削除します。過去の Helm リビジョンがそれを管理していたかどうかは問いません。

    このクリーンアップ機能が導入される前から残っているものも、同じ方法で削除されます。現在のマニフェストを一度適用すると、前回から設定が変わっていなくても Job が削除します。Job を実行できないクラスターに限り、次の手動操作が必要です。

    ```bash
    kubectl delete daemonset/tokenflash-worker -n tokenflash-system
    kubectl delete daemonset/tokenflash-worker-<vendor> -n tokenflash-system
    ```

    バージョンだけをアップグレードする場合は、**クラスターを登録** のパラメーター（GPU ベンダー、オプション）を、最後に適用したマニフェストと同じにしてください。それ以外の変更は、バージョンアップグレードではなく構成変更です。

!!! warning

    Kueue と Node Feature Discovery は必須です。オペレーターはこれらに基づいてスケジューリングの仕組みを構成し、起動時に CRD を待つため、クラスターに既存のものがない状態で無効にすると、オペレーターが起動できなくなります。このリリースがインストールしたものを無効にすると、それ自体が削除されます。Kueue の CRD はそのチャートに含まれ、すべての `Workload` と `ClusterQueue` も一緒に削除されます。

#### Kubernetes クラスターのアンインストール { #uninstalling-a-kubernetes-cluster }

アンインストールでは、登録時にインストールされたリリースの `helm uninstall` に加えて、Helm が管理していないオブジェクトを削除します。正常に完了するかは、事前準備によって決まります。オペレーターの配下（Kueue、Node Feature Discovery、CSI ドライバー、デバイスマネージャー）には、カスタムリソースにファイナライザーを付けるコントローラーがあります。アンインストールするとそのコントローラーが削除されるため、先にリソースを削除しなければ、リソースがある名前空間（`tokenflash-system`、`tokenflash-default`）が `Terminating` のままになります。次の順に実行してください。

1. まず、このクラスターで実行するものをサーバーから削除します。デプロイ済みのモデルを削除（または移行）してから、クラスターのレコードを削除し、消失するワーカーへのスケジューリングをサーバーが停止するようにします。
2. **コントローラーがまだ動作している間に**カスタムリソースを削除し、削除の完了を待ちます。推測せず、このクラスターのリリースが管理するものを調べてください。

    ```bash
    kubectl get crd -o json | jq -r '.items[]
      | select(((.metadata.annotations // {})["meta.helm.sh/release-name"] // "")
        | . == "tokenflash" or . == "tokenflash-kueue"
          or . == "tokenflash-node-feature-discovery"
          or . == "tokenflash-csi-driver-nfs" or . == "tokenflash-csi-driver-s3"
          or . == "tokenflash-operator-device-manager")
      | .metadata.name'
    ```

    表示されたすべての CRD について、すべてのオブジェクトを削除し、残りがなくなるまで待ちます。

    ```bash
    kubectl delete <crd-name> --all -A          # e.g. clusterqueues.kueue.x-k8s.io
    kubectl get <crd-name> -A                   # empty before you move on
    ```

3. リリースをアンインストールします。メインのリリースは `tokenflash` です。5 つの `tokenflash-*` アプリケーションリリースは、チャートがそれらのオブジェクトを引き継ぐ前に登録されたクラスターに存在します。存在しないリリースに `helm uninstall` を実行するとエラーになるため、先に確認します。

    ```bash
    for release in tokenflash tokenflash-kueue tokenflash-node-feature-discovery \
                   tokenflash-csi-driver-nfs tokenflash-csi-driver-s3 \
                   tokenflash-operator-device-manager; do
      kubectl get secret -n tokenflash-system \
        --selector "owner=helm,name=${release}" >/dev/null 2>&1 || continue
      helm uninstall "${release}" -n tokenflash-system --timeout 10m
    done
    ```

    ここでは `--wait` を渡さないでください。`--wait` を指定すると、アンインストールは Node Feature Discovery の **post-delete prune フック**まで進み、フックの `node-feature-discovery-prune` ServiceAccount と ClusterRole を作成した後、削除待ちで停止します。この待機は `--timeout` を超えて継続します（`helm --debug` で確認すると、タイムアウト後も数分間 `waiting for resources to be deleted count=1` に留まり、作成された ServiceAccount が残っています）。抜け出すために Helm を終了すると prune RBAC が所有者のない状態で残るため、ステップ 4 でこれらを手動削除する必要があります。`--wait` を指定しなければアンインストールは速やかに戻り、フックのリソースもほかと一緒にクリーンアップされ、オブジェクトは同様に削除されます。ステップ 4 では、Helm が管理していなかった残存物を削除します。

4. `helm uninstall` で削除されないものを削除します。Helm は CRD を削除しません。また、オペレーターは、どのリリースにも管理されない 3 種類のクラスター単位のオブジェクトを登録します。

    - **オペレーター自身の CRD** — `worker.tokenflash.ai` 配下の `devices`、`instances`、`instancetypes` です。チャートではなくオペレーターが起動時に作成するため、`meta.helm.sh/release-name` アノテーションがなく、ステップ 2 の検出クエリーにも表示されません。`instancetype` オブジェクトには `tokenflash.ai/controlled` ファイナライザーが残ります。CRD の削除前または削除中にこれを除去しないと（下記参照）、CRD が削除中のままになり、グループの API が消えません。
    - **オペレーターの Admission Webhook** — `tokenflash-worker-mutation`（Mutating）と `tokenflash-worker-validation`（Validating）です。オペレーターの Service に転送し、失敗時には拒否するため、削除するまで `worker.tokenflash.ai` オブジェクトへのすべての書き込み（下記のファイナライザー除去も含む）が `service "tokenflash-operator-worker" not found` で拒否されます。
    - **オペレーターの APIServices** — `v1.tokenflash.ai` と `v1.worker.tokenflash.ai` です。これらもオペレーターの Service を参照します。削除するまで、削除中の名前空間はこれらのグループについて `stale GroupVersion discovery` を報告し、完了しません。

    ```bash
    kubectl delete mutatingwebhookconfiguration tokenflash-worker-mutation --ignore-not-found
    kubectl delete validatingwebhookconfiguration tokenflash-worker-validation --ignore-not-found
    kubectl delete apiservice v1.tokenflash.ai v1.worker.tokenflash.ai --ignore-not-found
    kubectl delete crd devices.worker.tokenflash.ai instances.worker.tokenflash.ai \
      instancetypes.worker.tokenflash.ai --ignore-not-found
    ```

    Node Feature Discovery の prune RBAC も、`helm uninstall` の後に残ることがあります。`ClusterRole/node-feature-discovery-prune` とそのバインディングは post-delete prune フックのリソースで（上記の `--wait` に関する注意を参照）、フック実行中に Helm を終了すると所有者のない状態で残ります。その後の登録では引き継がれず、インストールが拒否されるため、ほかと一緒に削除してください。

    ```bash
    kubectl delete clusterrole node-feature-discovery-prune --ignore-not-found
    kubectl delete clusterrolebinding node-feature-discovery-prune --ignore-not-found
    ```

    次にクラスター単位のブートストラップ RBAC、その後に名前空間を削除します。`tokenflash-system` にはブートストラップの ConfigMap、ServiceAccount、登録トークンの Secret も含まれ、名前空間の削除とともに削除されます。

    ```bash
    kubectl delete clusterrolebinding tokenflash-bootstrap --ignore-not-found
    kubectl delete namespace tokenflash-default tokenflash-system
    ```

5. *（任意）* 各ノードに残るデータを削除します。ワーカーポッドはホストの `/var/lib/tokenflash` をマウントしており、上記の手順ではこのディレクトリーを変更しません。ここにはダウンロード済みのモデルの重みやキャッシュが保存されています。再インストール時に問題になることはありません。同じノードにクラスターを再登録すると、このディレクトリーが再利用され、既存のファイルの再ダウンロードを省略できます。ストレージをほかの用途に必要とする場合にのみ削除してください。

    ```bash
    rm -rf /var/lib/tokenflash
    ```

`kubectl get all -n tokenflash-system`（`NotFound` になること）、`kubectl get clusterrolebinding | grep tokenflash`、`kubectl get ds -A | grep -E 'tokenflash|csi'` で確認します。ステップ 4 でのみ削除するオブジェクトについては、`kubectl get apiservice,mutatingwebhookconfiguration,validatingwebhookconfiguration 2>/dev/null | grep tokenflash` と `kubectl get crd | grep -E 'tokenflash|worker\.tokenflash'` でも確認します（どちらも何も表示されないこと）。

名前空間がすでに `Terminating` のままの場合は、コントローラーが消えたオブジェクトにファイナライザーが残っています。対象を特定してから、ファイナライザーを手動で除去してください。この操作が安全なのは、削除するクラスターだけです。先に Admission Webhook を削除してください（ステップ 4）。そうしないと、Service が存在しなくなった Webhook がパッチ自体を捕捉します。

```bash
kubectl api-resources --verbs=list --namespaced -o name |
  xargs -n1 -I{} sh -c 'kubectl get {} -n tokenflash-default -o name 2>/dev/null'
kubectl patch <kind>/<name> -n tokenflash-default \
  -p '{"metadata":{"finalizers":null}}' --type=merge
```

クラスター単位の残存物も同じように除去します。`tokenflash.ai/controlled` ファイナライザーを保持する `instancetype.worker.tokenflash.ai` オブジェクトは、その CRD（および `worker.tokenflash.ai` グループ全体）を削除中の状態に留めます。`kubectl patch instancetypes.worker.tokenflash.ai <name> -p '{"metadata":{"finalizers":null}}' --type=merge` を実行してください。

### DigitalOcean クラスターの作成 { #creating-digitalocean-cluster }

1. **設定** ステップでは、**名前** は必須、**説明** は任意です。DigitalOcean API との通信に使用するクラウド認証情報を作成または選択します。GPU Droplet をサポートするリージョンを選択します。新しく作成する DigitalOcean Droplet からアクセス可能な **TokenFlash サーバー URL** も設定する必要があります。
2. **次へ** をクリックします。
3. 1 つ以上の **ノードプール** を追加します。プールごとに **名前**、**インスタンスタイプ**、**OS イメージ**、**レプリカ数**、**バッチサイズ**、**ラベル**、**ボリューム** を指定できます。
4. ワーカープールの設定後に **保存** をクリックします。

クラスター作成後にワーカープールを追加することもできます。

1. **クラスター** ページに移動します。
2. ワーカープールを追加する `DigitalOcean` クラスターを探します。
3. 操作列の省略記号ボタンをクリックし、**ノードプールを追加** を選択します。
4. 上記のステップ 3 のオプションを設定して、新しいワーカープールを追加します。

### SHUIHUA FUTURE クラスターの作成 { #creating-shuihua-future-cluster }

1. **設定** ステップでは、**名前** は必須、**説明** は任意です。Shuihua API との通信に使用するクラウド認証情報を作成または選択します。Shuihua にはリージョンがないため、選択は不要です。新しく作成するインスタンスからアクセス可能な **TokenFlash サーバー URL** も設定する必要があります。
2. このプロバイダーでは **デフォルトのコンテナレジストリ** が必須です。Shuihua インスタンスは Docker Hub にアクセスできないため、Docker Hub に解決されるレジストリーは拒否されます。入力欄には `quay.io` と `swr.cn-south-1.myhuaweicloud.com` が候補として表示されます。独自の Harbor やミラーなど、アクセス可能なほかのレジストリーも指定できます。
3. **次へ** をクリックします。
4. 1 つ以上の **ノードプール** を追加します。プールごとに **名前**、**インスタンスタイプ**、**OS イメージ**、**レプリカ数**、**バッチサイズ**、**ラベル** を指定できます。**インスタンスタイプ** は Shuihua の仕様テンプレートで、GPU モデル、時間単価、残り在庫とともに表示されます。売り切れのテンプレートは選択できません。Shuihua にはブロックストレージ API がないため、ボリュームは提供されません。
5. ワーカープールの設定後に **保存** をクリックします。

クラスター作成後も、DigitalOcean クラスターと同じ方法でワーカープールを追加できます。

Shuihua インスタンスは NAT 配下にあり、ポート 22 と 80 だけがマッピングされています。そのため、クラスターはデフォルトで `tunnel` プロキシモードを使用し、ワーカーはサーバーの WebSocket トンネルを通じて推論を提供します。表示される IP はインスタンスのプライベートアドレスです。実際にアクセスできる接続先は、ワーカーの **SSH 接続情報を表示** で確認してください。手順全体は [Shuihua を使用した GPU クラスターの追加](../tutorials/adding-gpucluster-using-shuihua.md)を参照してください。

### ワーカープールの操作 { #operating-worker-pools }

クラウドプロバイダーのクラスターでは、**クラスター** ページでワーカープールを管理できます。

1. **クラスター** ページに移動します。
2. 管理するクラウドプロバイダーのクラスターを探し、展開してワーカープールを表示します。
3. ワーカーのレプリカ数を変更するには、ワーカー列で直接編集します。
4. ワーカープールを編集するには、**編集** ボタンをクリックし、必要に応じて **名前**、`Replica`、**バッチサイズ**、**ラベル** を更新します。
5. ワーカープールを削除するには、そのワーカープールの操作列にある省略記号ボタンをクリックし、**削除** を選択します。

## クラスターの更新 { #update-cluster }

1. **クラスター** ページに移動します。
2. 編集するクラスターを探します。
3. **編集** ボタンをクリックします。
4. 必要に応じて **名前**、**説明**、**ノード設定 YAML** を更新します。
5. **保存** ボタンをクリックします。

## クラスターの削除 { #delete-cluster }

1. **クラスター** ページに移動します。
2. 削除するクラスターを探します。
3. 操作列の省略記号ボタンをクリックし、**削除** を選択します。
4. 削除を確認します。
5. モデルまたはワーカーが残っているクラスターは削除できません。

## ワーカー設定 YAML { #worker-configuration-yaml }

クラスターの作成時または更新時には、次の YAML の例を使ってワーカー設定を事前定義できます。

```yaml
debug: false
cache_dir: "/var/lib/tokenflash/cache"
log_dir: "/var/lib/tokenflash/log"
worker_port: 10150
worker_metrics_port: 10151
disable_worker_metrics: false
service_port_range: "40000-40063"
ray_port_range: "41000-41999"
system_reserved:
  ram: 0
  vram: 0
insecure_tls: false
```

ワーカーのサービスには `worker_port`（既定値 10150）、メトリクスには `worker_metrics_port`（既定値 10151）を使います。1 ～ 65535 の範囲で異なる整数を指定してください。Kubernetes では Helm の `worker.port` と `worker.metricsPort` も確認します。メトリクス収集を無効にしても Service には両方のポートが定義されます。

`kv_transfer_ifname` は、組み込みの vLLM NIXL と SGLang NIXL のデプロイが KV 転送に使用するクラスターの既定のデバイスを設定します。インターフェース名がノードごとに異なる場合は、**ワーカーノードを編集**で各ノードのローカルデバイスを指定してください。[KV 転送のインターフェース](pd-disaggregation.md#the-kv-transfer-interface)を参照してください。

上記の YAML は、**ノード設定 YAML** の主な項目を示しています。各オプションの意味は、TokenFlash の[設定ファイルのドキュメント](../cli-reference/start.md#config-file)を参照してください。`proxy_mode` オプションは、サーバーからワーカーへの接続方法を制御します。[ワーカー接続モード](#worker-connection-modes)を参照してください。

`container_namespace` は、TokenFlash のデフォルトのワーカー、ランナー、ランタイムイメージが使用する `tokenflash` 名前空間を置き換えます。例えば、クラスターの **デフォルトのコンテナレジストリ** を `registry.example.com` に、`container_namespace: tokenflash-ai` を設定すると、デフォルトのワーカーイメージは `registry.example.com/tokenflash-ai/tokenflash:<version>` に解決され、ランナーとランタイムイメージはそれぞれ `registry.example.com/tokenflash-ai/runner` と `registry.example.com/tokenflash-ai/runtime` 以下に解決されます。明示的な `image_name_override` はこの設定より優先されます。明示的なクラスターの `image_repo` はワーカーイメージだけを上書きし、ランナーとランタイムイメージは引き続き `container_namespace` を使用します。

`Docker` と `Kubernetes` のどちらのクラスターでも、デフォルトのコンテナーレジストリーはこの YAML では設定しません。代わりに、**詳細設定** 設定にあるクラスター単位の **デフォルトのコンテナレジストリ** オプションで設定してください。`Kubernetes` クラスターの **名前空間** オプションは、コンテナーイメージの名前空間ではなく Kubernetes リソースの名前空間を制御します（[Kubernetes クラスターのオプション](#kubernetes-cluster-options)を参照）。

## ワーカー接続モード { #worker-connection-modes }

ワーカー上のモデルインスタンスに推論リクエストを転送するには、サーバーと API ゲートウェイからそのワーカーへのネットワーク経路が必要です。ワーカーの `proxy_mode` オプションを、[ワーカー設定 YAML](#worker-configuration-yaml) または `--proxy-mode` フラグで設定すると、次の経路を選択できます。

- `direct` — サーバーとゲートウェイが、ワーカーの通知したアドレスとポートに直接接続します。オーバーヘッドが最も少ない方式ですが、サーバーからワーカーに直接到達できる必要があります。
- `worker` — リクエストは、ワーカー内蔵の HTTP リバースプロキシを経由し、ローカルの推論プロセスに転送されます。引き続きサーバーからワーカーに到達できる必要がありますが、公開するのはワーカーポートだけで済みます。
- `tunnel` — ワーカーはサーバーへの 1 本の**アウトバウンド** WebSocket 接続を維持し、サーバーはこのトンネルだけを通じてワーカーにアクセスします。ワーカーがサーバーからのインバウンド接続を受け付けられない場合に使用します。

デフォルトは、サーバー内の組み込みワーカーでは `direct`、スタンドアロンワーカーでは `worker` です。

!!! note

    どのプロキシモードでも、Kubernetes デプロイではワーカーの `--server-url`（登録、ハートビート、watch、tunnel WebSocket）が Higress ゲートウェイを**経由せず**サーバーに直接届くようにしてください。ゲートウェイの ingress アドレスを指していると、ゲートウェイの再起動や OOMKill ですべてのワーカーが同時に切断されます。その影響は [ワーカーをサーバーに直接接続する](../installation/helm.md#connecting-workers-directly-to-the-server) を参照してください。サーバーのクラスター内 Service アドレスを優先してください。Docker や埋め込み構成は事情が異なります。そこではサーバーの `port`（デフォルト 80）が埋め込み Higress のリスナーそのもので、API は `api_port`（デフォルト 30080）で待ち受けます。そのためリクエスト Host を使う「ワーカーノードを追加」で表示される既定のコマンドでは、ワーカーはゲートウェイ経由で接続します。`--server-url` に API ポートを指定するのは、ワーカーからそのポートに到達できる場合のみにしてください。

### トンネルモード（ファイアウォールまたは NAT 配下のワーカー） { #tunnel-mode-worker-behind-a-firewall-or-nat }

`direct` と `worker` モードではサーバーが接続を開始するため、サーバーからワーカーに到達できる必要があります。しかし、ワーカーがファイアウォールや NAT の背後にある場合、別のネットワークにある場合、アウトバウンド通信のみ許可するプライベートサブネットにある場合など、到達できないことがあります。

`tunnel` モードでは向きが逆になり、ワーカーからサーバーへの**一方向**に接続を確立します。

1. ワーカーが、登録にも使う同じ `--server-url` エンドポイントに対して、永続的なアウトバウンド WebSocket 接続を開きます。トークンで認証し、切断された場合は自動的に再接続します。
2. サーバーは、プロキシポート（デフォルトは `30079`、`--proxy-port` で設定）で HTTP/HTTPS プロキシを実行します。
3. ゲートウェイがトンネルモードのワーカー上のモデルインスタンスにアクセスする際は、リクエストをサーバーのプロキシポートに送り、既存のトンネルを通じてワーカーに中継します。

ワーカーは外向きの接続だけを行うため、ワーカー側でインバウンドポートを開く必要はありません。サーバーの API ポートに到達できればよく、サーバーのプロキシポートにはゲートウェイから到達できる必要があります。

有効にするには、ワーカーの `proxy_mode` を `tunnel` に設定します。

```yaml
proxy_mode: tunnel
```

ワーカーが HTTP フォワードプロキシを必要とする場合は、`--server-url` に TokenFlash サーバーのアドレス（例：`https://tokenflash.example.com`）を指定したまま、ワーカーの環境変数に `HTTPS_PROXY=http://proxy.example.com:3128` を設定します。プロキシでは、サーバーの HTTPS ポートへの `CONNECT` を許可してください。

`wss://` と `ws://` のどちらのトンネルも、ワーカーの環境変数で設定した HTTP または HTTPS プロキシを使用できます。`wss://` では `WSS_PROXY`、`HTTPS_PROXY` の順に、`ws://` では `WS_PROXY`、`HTTPS_PROXY`、`HTTP_PROXY` の順に確認します。システムのプロキシ設定、`SOCKS_PROXY`、SOCKS URL は無視されます。

ダウンロード時にのみプロキシが必要な場合は、トンネルの直接接続を維持するため、**アップグレード前に**サーバーのホスト名または IP アドレスを `NO_PROXY` に追加してください。`10.0.0.0/8` などの IPv4 CIDR は、`--server-url` に IP アドレスを直接指定した場合にのみ適用されます。
