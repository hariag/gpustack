---
translation_status: translated
---

# DigitalOcean を使った GPU クラスターの追加 { #adding-a-gpu-cluster-using-digitalocean }

クラスターの作成時に、TokenFlash は DigitalOcean でワーカーを作成し、クラスターに追加できます。

## 事前準備 { #preparation }

DigitalOcean アカウントを作成し、API ページで Personal Access Token を発行する必要があります。

> 専用のトークンを用意し、利用する API に必要な権限だけを付与します。ワーカーの削除には関連リソースの削除権限も必要です。自動プロビジョニングを有効にする前に [DigitalOcean の API リファレンス](https://docs.digitalocean.com/products/droplets/reference/api/droplets/) を確認してください。

TokenFlash サーバーの起動時に `--server-external-url` を指定します。これは Droplet 作成後のワーカーの `--server-url` に使われます。サーバーがプロキシの背後にある場合は、パブリックネットワーク上の Droplet が起動後に TokenFlash サーバーの API にアクセスできるよう、プロキシのアドレスを指定してください。

## DigitalOcean クラスターの作成 { #create-digitalocean-cluster }

[DigitalOcean クラスターの作成](../user-guide/cluster-management.md#creating-digitalocean-cluster)の手順を参照してください。

### クラウド認証情報の作成 { #create-cloud-credential }

**クラウド認証情報** ページで DigitalOcean のクラウド認証情報を作成します。

### クラウド認証情報によるクラスターの作成 { #create-cluster-with-cloud-credential }

クラスター作成ページで、**クラウド環境** に `DigitalOcean` を選択します。

![クラウドプロバイダー](../assets/tutorials/adding-gpucluster-using-digitalocean/select-cloud-provider.png)

名前を入力し、作成したクラウド認証情報と、GPU Droplet に対応するリージョンを選択します。

![リージョンの選択](../assets/tutorials/adding-gpucluster-using-digitalocean/select-region.png)

**次へ** をクリックして、クラスターのワーカープールを作成します。

### ワーカープールの作成 { #create-worker-pool }

必要に応じて **名前**、**レプリカ数**、**バッチサイズ** を入力し、ワーカープールの **インスタンスタイプ**（DigitalOcean の Droplet サイズ）を選択します。

![インスタンスタイプの選択](../assets/tutorials/adding-gpucluster-using-digitalocean/select-instance-type.png)

次に **OS イメージ** を選択します。

![OS イメージの選択](../assets/tutorials/adding-gpucluster-using-digitalocean/select-os-image.png)

AMD GPU Droplet は利用できないことが多いため、現在は NVIDIA 系 GPU Droplet のみ対応します。OS は Debian 系のみ対応します。

- Nvidia AI/ML Ready（**推奨**）は Ubuntu 22.04 ベースで、ドライバー、CUDA、container-toolkit が導入済みのため、追加パッケージは不要です。
- Debian ディストリビューションでは、cloud-init により `nvidia-open` ドライバー、CUDA 12.8、nvidia-container-toolkit 1.17.8-1 を導入します。
- Ubuntu ディストリビューションでは、cloud-init により `nvidia-driver-570`、CUDA 12.8、nvidia-container-toolkit 1.17.8-1 を導入します。

ワーカープールではラベルとボリュームを設定できます。Droplet に作成・接続したボリュームはワーカーコンテナーへ自動マウントされません。必要に応じて `/opt/tokenflash-run-worker.sh` を変更してマウントします。

設定が完了したら **保存** をクリックします。

## ワーカーのプロビジョニング状況の確認 { #waiting-for-workers-to-be-provisioned }

クラスター保存後、**ワーカーノード** ページで DigitalOcean ワーカーの進行状況を確認します。

プロビジョニングは、次の段階で行われます。

1. SSH キーを作成します。
2. SSH キーを使って Droplet を作成します。
3. Droplet の起動を待ちます。
4. パブリック IP の割り当てを待ちます。
5. ボリュームを作成し、Droplet に接続します。
6. ワーカーが `Initialized` になり、コンテナーの起動とサーバーへの接続を待ちます。

ワーカーが `Ready` になれば、モデルをデプロイできます。

## DigitalOcean ワーカーの安全なスケールダウン { #safely-scale-down-digitalocean-workers }

!!! warning

    管理対象のワーカーを削除すると、対応する Droplet と関連リソースの完全削除が要求されます。あらかじめ DigitalOcean で関連ボリューム、スナップショット、予約済み IP アドレスを確認し、必要なデータを削除対象外の場所に移動またはバックアップしてください。操作後は DigitalOcean で結果を確認します。

DigitalOcean ワーカーが不要になったら、次の手順で安全に Droplet を削除します。

- ワーカープールのレプリカ数に、縮小後に**残すワーカー数**を指定します。例えば 5 台から 3 台に減らす場合は 3 を指定します。この操作だけではワーカーは削除されません。
- 削除するワーカーにモデルインスタンスがデプロイされていないことを確認します。
- 対象のワーカーを削除します。対応する Droplet も削除されます。
