---
translation_status: translated
---

# よくある質問 { #faq }

## サポート状況 { #support-matrix }

### 異種混在クラスターへの対応 { #hybrid-cluster-support }

TokenFlash は NVIDIA、AMD、Ascend NPU、Hygon DCU、T-Head PPU、MetaX、Moore Threads、Iluvatar、Cambricon、Intel GPU、Denglin GPU が混在するクラスターに対応し、AMD64 と ARM64 の両アーキテクチャで動作します。

### 分散推論への対応 { #distributed-inference-support }

**単一ノード・複数 GPU**

- [x] vLLM
- [x] SGLang
- [x] MindIE

**複数ノード・複数 GPU**

- [x] vLLM
- [x] SGLang
- [x] MindIE

!!! tip

    関連ドキュメント：

    **vLLM**：[分散推論とサービング](https://docs.vllm.ai/en/latest/serving/parallelism_scaling/)

    **SGLang**：[複数ノードへのデプロイ](https://docs.sglang.io/references/multi_node_deployment/multi_node_index.html)

    **MindIE**：[複数ノード推論](https://www.hiascend.com/document/detail/zh/mindie/20RC2/envdeployment/instg/mindie_instg_0027.html)

## インストール { #installation }

### 登録済みワーカーの名前を変更するには？ { #how-can-i-change-the-registered-worker-name }

ワーカーの起動引数 `--worker-name` または[設定ファイル](cli-reference/start.md#config-file)の `worker_name` に一意の名前を指定します。既存のデータボリュームと登録設定は保持し、再接続後に表示名を確認してください。

```yaml
worker_name: inference-worker-01
```

### 登録済みワーカーの IP を変更するには？ { #how-can-i-change-the-registered-worker-ip }

デフォルトでは IP アドレスを自動検出します。指定する場合は `--worker-ip` または次の設定項目を使用します。例のアドレスをホストに割り当てられた IP アドレスに置き換え、変更後に接続を確認してください。

```yaml
worker_ip: 192.0.2.15
```

### TokenFlash のデータはどこに保存されますか？ { #where-are-tokenflashs-data-stored }

コンテナー内のデフォルトのデータディレクトリは `/var/lib/tokenflash` です。ホスト側の保存場所はマウント設定によって異なります。Docker では次のコマンドでマウント先を確認できます。`tokenflash-server` を実際のコンテナー名に置き換えてください。

```bash
docker inspect --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}' tokenflash-server
```

[Kubernetes クラスターを登録](user-guide/cluster-management.md)すると、予約済みボリューム `tokenflash-data-dir` がコンテナー内の `/var/lib/tokenflash` にマウントされます。ホスト側のデフォルトも `/var/lib/tokenflash` です。ホスト側のパスを変更したり、既存ノードを移行したりする前に、ノードごとにデータをバックアップし、コピーして内容を検証してください。空のディレクトリを指定してもデータは移行されません。

### モデルファイルはどこに保存されますか？ { #where-are-model-files-stored }

ダウンロードしたモデルはワーカーのキャッシュに保存されます。デフォルトのデータディレクトリを使用する場合、コンテナー内のパスは `/var/lib/tokenflash/cache` です。ワーカーのマウントと `--cache-dir` を確認してください。ローカルパスからデプロイしたモデルは指定したファイルを直接使用します。マウントの変更前に既存のキャッシュをバックアップし、内容を検証してください。

### 同じホスト上で複数の TokenFlash ワーカーを実行できますか？ { #can-i-run-multiple-tokenflash-workers-on-the-same-host }

いいえ。TokenFlash は 1 ホストにつき 1 つのワーカーのみをサポートします（Docker daemon または Kubernetes ノードごとに 1 つ）。同じホスト上で複数のワーカーを実行すること（`--enable-worker` を指定して起動したサーバーと同じホストでスタンドアロンワーカーを実行することを含む）はサポートされておらず、競合を引き起こします。

- **孤立ワークロードのクリーンアップ**: 各ワーカーはホスト上で自身に割り当てられていないランタイムワークロードをクリーンアップするため、別のワーカーの実行中モデルコンテナーを削除する可能性があります。
- **リソースの二重計上**: 各ワーカーがホストの GPU、CPU、メモリ、ディスクを報告するため、スケジューラーが共有ハードウェアを過剰割り当てします。
- **ポートの競合**: ポート予約は単一のワーカープロセス内でのみ追跡されるため、ホストネットワークを共有するワーカー間でサービスポート、Ray ポート、エンジンポートが競合する可能性があります。

同じマシン上でサーバーとスタンドアロンワーカーを実行するには、`--enable-worker` なしでサーバーを起動し、スタンドアロンワーカーを 1 つだけ実行してください。ホスト上の特定の GPU を指定するには、1 つのワーカーを実行し、モデルデプロイ時に手動で GPU を選択してください。

!!! note

    テスト目的のみ：各ワーカーで十分に大きな `TOKENFLASH_WORKER_ORPHAN_WORKLOAD_CLEANUP_GRACE_PERIOD`（例：`99999`）を設定すると自動の孤立クリーンアップを遅延させることができ、併せて個別のデータディレクトリ、ポート、`TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME` を設定する必要があります。猶予期間を超えたワークロードは引き続き削除され、この構成は本番環境ではサポートされていません。

---

## モデルの管理 { #managing-models }

### Hugging Face からモデルをデプロイするには？ { #how-can-i-deploy-the-model-from-hugging-face }

サーバーとデプロイ先の各ワーカーからモデルの取得元に接続できる必要があります。信頼できるミラーを使用する場合は両方に `HF_ENDPOINT` を設定します。隔離されたネットワークにファイルがある場合は、ローカルパスからデプロイできます。

```bash
export HF_ENDPOINT=https://models.example.org
```

---

### ローカルパスからモデルをデプロイするには？ { #how-can-i-deploy-the-model-from-local-path }

ローカルパスからデプロイする場合、対象のワーカーからモデルパスにアクセスできることを確認します。

モデルが特定のワーカーにある場合、ワーカーセレクターでそのワーカーにモデルをデプロイできます。

複数ノードに共有ストレージをマウントする方法もあります。

モデルファイルをコンテナー内にもマウントし、ホストのディレクトリとコンテナー内のマウントパスを同一にする必要があります。

Safetensors モデルをローカルパスからデプロイする場合、パスは **`*.safetensors`、`config.json` などのファイルが含まれるモデルディレクトリの絶対パス**でなければなりません。

GGUF モデルをローカルパスからデプロイする場合、パスは **`.gguf` ファイルの絶対パス**でなければなりません。分割ファイルの場合は、最初の `.gguf` ファイル（00001）の絶対パスを使用します。

---

### モデルが `Pending` のままになる場合は？ { #what-should-i-do-if-the-model-is-stuck-in-pending-state }

1. `Pending` に表示される理由を確認します。ワーカーが Ready で、選択条件を満たし、必要な数の互換 GPU を備えていることを確認します。ダウンロード中のインスタンスも含め、他のデプロイによるリソースの予約を確認してください。
2. **選択した GPU ごとに**空きメモリと予約する割合を比較します。たとえば、TokenFlash の vLLM 用スケジューラーは、特に指定しない限り `--gpu-memory-utilization` を 90% として計算します。空きメモリが十分でも他の条件で配置できない場合があります。
3. オフロードやアダプターを使用しない一般的な大規模言語モデルでは、重みのサイズ（GiB）を 1.2 倍して 2 GiB を加えた値が目安です。実際の構成はデプロイのプレビューとエンジンログで確認してください。

予約量を減らしてもモデルが動作することを確認してから、**詳細設定 > バックエンドパラメーター**で `--gpu-memory-utilization` を調整します。`CUDA: out of memory` が記録された場合は、空きメモリを増やす、より小さいモデルを選ぶ、コンテキスト長を短くするなどの対策を検討してください。コンテキスト長は vLLM では `--max-model-len`、SGLang では `--context-length` で指定し、入力と出力の両方が上限に含まれます。vLLM の `--enforce-eager` は計算グラフのメモリ使用量を抑えられる一方、性能が低下する場合があります。[組み込み推論バックエンド](user-guide/built-in-inference-backends.md)もご覧ください。

---

### モデルが `Scheduled` のままになる場合は？ { #what-should-i-do-if-the-model-is-stuck-in-scheduled-state }

[ワーカーログ](troubleshooting.md#view-tokenflash-logs)で配置先のワーカー、イメージの取得状況、モデルのマウントを確認します。ワーカーの再起動を検討する前に、他のデプロイへの影響を確認してください。

### モデルが `Error` のままになる場合は？ { #what-should-i-do-if-the-model-is-stuck-in-error-state }

`Error` 状態にポインターを合わせて理由を確認します。**さらに表示** ボタンがある場合はクリックし、モデルログ内のエラーメッセージから原因を調べます。

### 公式 vLLM イメージを基にしたカスタムバックエンドで `PYPI_PACKAGES_INSTALL` を使うと、なぜモデルが起動しないのですか？ { #why-does-the-model-fail-to-start-when-using-a-custom-backend-version-based-on-the-official-vllm-image-with-pypi_packages_install }

公式 vLLM イメージを基にしたカスタム vLLM バックエンドバージョンで、`PYPI_PACKAGES_INSTALL` によって Python パッケージを追加すると、モデルが起動しない場合があります。

次のようなエラーが表示される場合があります。

```bash
/tokenflash-command-xxxxxxxx: 40: /path/to/your_model: Permission denied
```

これは、イメージのデフォルトのエントリーポイントではなく、カスタムコマンドでコンテナーを起動することが原因です。

`Inference Backends` → `vLLM` → **編集** → **バージョン設定** で対象のバージョンを編集し、Override Image Entrypoint を次のように設定します。

```bash
vllm serve
```

### モデルを削除してもディスク容量が空かないのはなぜですか？ { #why-doesnt-deleting-a-model-free-up-disk-space }

再デプロイ時のモデル再ダウンロードを避けるためです。**モデルファイル** で手動で削除する必要があります。

---

## モデルの利用 { #using-models }

### 「At most 1 image(s) may be provided in one request」というエラーを解消するには？ { #how-can-i-resolve-the-error-at-most-1-images-may-be-provided-in-one-request }

これは vLLM の制限です。必要に応じて `Edit Model → Advanced → Backend Parameters` で `--limit-mm-per-prompt` を調整できます。たとえば `--limit-mm-per-prompt={"image": 4}` は、1 回の推論リクエストで最大 4 枚の画像をサポートする設定です。詳細は[こちら](https://docs.vllm.ai/en/latest/configuration/engine_args/#-limit-mm-per-prompt)をご覧ください。

---

## TokenFlash の管理 { #managing-tokenflash }

### プロキシ経由で TokenFlash を使用するには？ { #how-do-i-use-tokenflash-behind-a-proxy }

必要なサーバーとワーカーでプロキシの環境変数を設定してください。例のホスト名を置き換え、環境に応じて内部サービス、クラスターのドメイン、ローカルのエンドポイントを `NO_PROXY` に追加します。プロキシ認証が必要な場合は、シークレット管理ツールから接続先を設定してください。

```bash
export HTTPS_PROXY=http://proxy.example.org:3128
export HTTP_PROXY=http://proxy.example.org:3128
export NO_PROXY=localhost,127.0.0.1,::1,.svc,.cluster.local
```
