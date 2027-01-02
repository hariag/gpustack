<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img alt="TokenFlash" src="docs/assets/wordmark.svg" width="300">
  </picture>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README_CN.md">简体中文</a> ·
  <a href="README_JP.md">日本語</a>
</p>

## 概要

TokenFlashは、AIモデルサービングとGPUインスタンスプロビジョニングのためのオープンソースのGPUクラスタマネージャーです。推論エンジン（vLLM、SGLang、TensorRT-LLM、またはカスタムエンジン）を構成・オーケストレーションし、オンデマンドでSSHアクセス可能なGPUインスタンスを起動できます。主な機能は以下の通りです：

- **マルチクラスタGPU管理。** オンプレミスサーバー、Kubernetesクラスタ、クラウドプロバイダにわたるGPUクラスタを管理します。モデルデプロイメントとGPUインスタンス向けのGPU分割をサポートし、VRAMと計算リソースの配分を設定できます。
- **プラグ可能な推論エンジン。** vLLM、SGLang、TensorRT-LLMなどの高性能推論エンジンを自動的に設定します。必要に応じてカスタム推論エンジンを追加することもできます。
- **Day 0モデルサポート。** TokenFlashのプラグ可能なエンジンアーキテクチャにより、新しいモデルがリリースされた当日にデプロイできます。
- **パフォーマンス最適化設定。** 低レイテンシまたは高スループット向けの事前調整済みモードを提供します。Prefill/Decode分離をサポートし、各段階のレプリカとリソースを個別に設定できます。プラットフォームが共有KVキャッシュを一元管理し、互換性のあるデプロイメントやレプリカ間でプレフィックスキャッシュを再利用できます。L2ストレージによる容量拡張とノード間での再利用に加え、EAGLE3、MTP、N-gramなどの投機的デコード手法の組み込みサポートも提供します。
- **組み込みベンチマーク。** Auto Tune が同時実行数やリクエストレートを自動的に変化させ、ピークスループット、またはサービスレベル目標（SLO）を満たす最大同時実行数を探索します。
- **GPUインスタンス。** オンデマンドでSSHアクセス可能なGPUインスタンスを起動し、開発、ファインチューニング、対話的なワークロードに対応します。
- **エンタープライズグレードの運用。** 自動化された障害回復、負荷分散、監視、認証、およびアクセス制御のサポートを提供します。

## アーキテクチャ

TokenFlashは、開発チーム、IT組織、およびサービスプロバイダーが大規模なモデルサービスを提供できるようにします。LLM、音声、画像、ビデオモデル向けの業界標準APIをサポートしています。このプラットフォームには、組み込みのユーザー認証とアクセス制御、GPUパフォーマンスと使用率のリアルタイム監視、トークン使用量とAPIリクエストレートの詳細なメータリングが含まれています。

以下の図は、単一のTokenFlashサーバーがオンプレミスとクラウド環境の両方にまたがる複数のGPUクラスタをどのように管理できるかを示しています。TokenFlashスケジューラは、リソース使用率を最大化するためにGPUを割り当て、最適なパフォーマンスを得るために適切な推論エンジンを選択します。管理者は、統合されたGrafanaおよびPrometheusダッシュボードを通じて、システムの健全性とメトリクスに関する完全な可視性も得ます。

![tokenflash-v2-architecture](docs/assets/platform-overview.svg)

## クラスタの全体像を一目で把握

[TokenFlash Enterprise](https://www.fanttec.com/)のGPUクラスタトポロジービューは、クラスタ全体のライブな鳥瞰図を提供します。すべてのワーカー、GPU、モデルデプロイメントを一箇所で確認でき、使用率、割り当て状況、健全性ステータスをリアルタイムに表示します。

## 最適化された推論パフォーマンス

TokenFlashの自動化されたエンジン選択とパラメータ最適化により、すぐに使える強力な推論パフォーマンスを提供します。以下の図は、デフォルトのvLLM設定と比較したスループットの向上を示しています：

![DeepSeek-V3.2 · 8 × NVIDIA H200](docs/assets/performance-lab/deepseek-v3.2-h200.svg)

詳細なベンチマーク方法と結果については、[推論パフォーマンスラボ](docs/performance-lab/overview.md)をご覧ください。

TokenFlash の組み込みベンチマークで、デプロイメントが処理できる負荷を把握できます。**Auto Tune** が負荷を適応的に調整し、ピークスループット、またはサービスレベル目標（SLO）を満たす最大同時実行数を自動的に探索します。詳細なスループットとレイテンシのグラフがキャパシティプランニングを支援します。

![tokenflash-benchmark](docs/assets/benchmark.png)

## サポートされているアクセラレータ

TokenFlash は AI 推論用の幅広いアクセラレータをサポートしています：

- **NVIDIA GPU**
- **AMD GPU**
- **Ascend NPU**
- **Hygon DCU**
- **T-Head PPU**
- **MetaX GPU**
- **MThreads GPU**
- **Iluvatar GPU**
- **Cambricon MLU**
- **Intel GPU**
- **Denglin GPU**

詳細な要件とセットアップ手順については、[インストール要件](docs/installation/requirements.md)ドキュメントを参照してください。

## クイックスタート

### 前提条件

1.  少なくとも1つの NVIDIA GPU を搭載したノード。他の GPU タイプについては、TokenFlash UI で worker を追加する際のガイドラインを参照するか、詳細については[インストールドキュメント](docs/installation/requirements.md)を参照してください。
2.  worker ノードに NVIDIA ドライバー、[Docker](https://docs.docker.com/engine/install/)、[NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html) がインストールされていることを確認してください。
3.  （オプション）TokenFlash server をホストするための CPU ノード。TokenFlash server は GPU を必要とせず、CPU のみのマシンで実行できます。[Docker](https://docs.docker.com/engine/install/) がインストールされている必要があります。Docker Desktop（Windows および macOS 用）もサポートされています。専用の CPU ノードがない場合は、GPU worker ノードと同じマシンに TokenFlash server をインストールできます。
4.  TokenFlash worker ノードは Linux のみをサポートしています。Windows を使用する場合は、WSL2 の使用を検討し、Docker Desktop の使用は避けてください。macOS は TokenFlash worker ノードとしてサポートされていません。

### TokenFlash のインストール

以下のコマンドを実行して、Docker を使用して TokenFlash server をインストールし起動します：

ソースからデプロイする場合は、ビルドまたは確認済みのサーバーとワーカーのイメージを使用します。各ホストでタグを含むイメージ名を `TOKENFLASH_IMAGE` に設定してください。

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --stop-timeout 60 \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    "$TOKENFLASH_IMAGE"
```

TokenFlash の起動ログを確認します：

```bash
sudo docker logs -f tokenflash
```

TokenFlash が起動したら、以下のコマンドを実行してデフォルトの管理者パスワードを取得します：

```bash
sudo docker exec tokenflash cat /var/lib/tokenflash/initial_admin_password
```

ブラウザを開き、`http://あなたのホストIP` にアクセスして TokenFlash UI にアクセスします。デフォルトのユーザー名 `admin` と上記で取得したパスワードを使用してログインします。

### GPU クラスターのセットアップ

1.  TokenFlash UI で、`Clusters` ページに移動します。
2.  `Add Cluster` ボタンをクリックします。
3.  クラスタープロバイダーとして `Docker` を選択します。
4.  新しいクラスターの `Name` と `Description` フィールドに入力し、`Save` ボタンをクリックします。
5.  UI のガイドラインに従って新しい worker ノードを設定します。worker ノードを TokenFlash server に接続するには、worker ノードで Docker コマンドを実行する必要があります。コマンドは以下のようになります：
    ```bash
    sudo docker run -d --name tokenflash-worker \
          --restart=unless-stopped \
          --privileged \
          --network=host \
          --volume /var/run/docker.sock:/var/run/docker.sock \
          --volume tokenflash-data:/var/lib/tokenflash \
          --runtime nvidia \
          "$TOKENFLASH_IMAGE" \
          --server-url http://your_tokenflash_server_url \
          --token your_worker_token \
          --advertise-address 192.168.1.2
    ```
6.  worker ノードでこのコマンドを実行して TokenFlash server に接続します。
7.  worker ノードが正常に接続されると、TokenFlash UI の `Workers` ページに表示されます。

### モデルのデプロイ

1. TokenFlash UIの`Catalog`ページに移動します。

2. 利用可能なモデルのリストから`Qwen3.5-0.8B`モデルを選択します。

![カタログからqwen3をデプロイ](docs/assets/quick-start/quick-start-qwen3.png)

3. デプロイ互換性チェックが通過した後、`Save`ボタンをクリックしてモデルをデプロイします。

4. TokenFlashはモデルファイルのダウンロードとモデルのデプロイを開始します。デプロイステータスが`Running`と表示されたら、モデルは正常にデプロイされています。

5. ナビゲーションメニューで`Playground - Chat`をクリックし、右上の`Model`ドロップダウンからモデル`qwen3.5-0.8b`が選択されていることを確認します。これでUIプレイグラウンドでモデルとチャットできるようになります。

![クイックチャット](docs/assets/quick-start/quick-chat.png)

### API経由でモデルを使用

1. `Access Control` > `API Keys`ページに移動し、`Add API Key`ボタンをクリックします。

2. `Name`を入力し、`Save`ボタンをクリックします。

3. 生成されたAPIキーをコピーし、安全な場所に保存します。このキーは作成時に一度しか確認できないことに注意してください。

4. これで、このAPIキーを使用して、TokenFlashが提供するOpenAI互換のAPIエンドポイントにアクセスできます。例えば、以下のようにcurlを使用します：

```bash
# `your_api_key` と `your_tokenflash_server_url` を
# 実際のAPIキーとTokenFlashサーバーのURLに置き換えてください。
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{
    "model": "qwen3.5-0.8b",
    "messages": [
      {
        "role": "system",
        "content": "あなたは役立つアシスタントです。"
      },
      {
        "role": "user",
        "content": "ジョークを教えてください。"
      }
    ],
    "stream": true
  }'
```

## ドキュメント

完全なドキュメントについては、[公式ドキュメントサイト](docs/overview.md)を参照してください。

## ビルド

[ソースからのビルドとアップグレード](pack/UPGRADE.md)

## 貢献

TokenFlashへの貢献に興味がある場合は、[貢献ガイド](docs/contributing.md)をお読みください。

モデルの対応ハードウェアを追加するには、[デプロイレシピの貢献ガイド](recipes/CONTRIBUTING.md)をご覧ください。

TokenFlash に貢献してくださったすべての皆様に感謝します！

## ライセンス

See the contributors and attribution in [LICENSE](LICENSE).

Apache License, Version 2.0（「ライセンス」）に基づいてライセンスされます。
ライセンスに準拠しない限り、このファイルを使用することはできません。
ライセンスのコピーは[LICENSE](LICENSE)ファイルで入手できます。

適用される法律で要求されない限り、または書面で合意されない限り、本ライセンスに基づいて配布されるソフトウェアは、明示黙示を問わず、いかなる保証も条件もなしに「現状のまま」配布されます。
ライセンスの権利と制限を規定する特定の言語については、ライセンスを参照してください。
