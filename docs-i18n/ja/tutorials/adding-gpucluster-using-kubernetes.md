---
translation_status: translated
---

# Kubernetes を使った GPU クラスターの追加 { #adding-a-gpu-cluster-using-kubernetes }

TokenFlash は、Kubernetes クラスターを GPU クラスターとして追加できます。

## 事前準備 { #preparation }

対象の各ノードにコンテナーランタイムを設定し、対応する RuntimeClass を Kubernetes に登録します。ここでは K3s を使用します。

## Kubernetes クラスターの作成 { #create-kubernetes-cluster }

[Kubernetes クラスターの登録](../user-guide/cluster-management.md#register-kubernetes-cluster)の手順を参照してください。

詳細オプションを開き、保存する前に次の設定を確認します。

| 設定項目 | 確認する内容 |
| --- | --- |
| 名前空間 | 空欄の場合は `tokenflash-system` が使用されます。 |
| データボリューム | 先頭のボリューム名は `tokenflash-data-dir` で固定です。コンテナー内の `/var/lib/tokenflash` に読み書き可能な状態でマウントされます。このマウント先は変更できません。 |
| ホストパス | 各ワーカーの既定値は `/var/lib/tokenflash` です。既存のデータが別の場所にある場合は、実際の保存先を指定します。空のディレクトリを作成してもデータは移行されません。 |
| イメージレジストリ | プライベートイメージには取得用の認証情報を追加します。既定のレジストリを指定する場合は、各ノードからアクセスできることを確認します。 |
| ノードセレクター | ワーカーを配置するノードのラベルを指定します。一致するノードがない場合、ワーカーをスケジュールできません。 |

**保存** をクリックしてクラスターを作成します。

`Kubernetes` クラスターの作成後、**ハードウェアタイプを選択** でハードウェアの種類を 1 つ以上選択します。CPU のみのクラスターでは `CPU Node` を選択します。

![NVIDIA GPU ベンダー](../assets/tutorials/adding-gpucluster-using-kubernetes/nvidia-gpu-vendor.png)

**次へ** をクリックすると、登録の準備状態を確認する環境チェックスクリプトが表示されます。K3s をインストールしたホストで実行します。

![環境チェック](../assets/tutorials/adding-gpucluster-using-kubernetes/check-environment.png)

Kubernetes の `runtimeclass` リソースは情報のレコードにすぎず、各ノードのコンテナーランタイムが正しく設定されていることを保証しません。対象 GPU ベンダーのランタイムが設定済みでないと、ワーカーは起動できません。

**コマンドを実行** ステップのスクリプトをコピーし、K3s をインストールしたホストで実行します。

![実行コマンド](../assets/tutorials/adding-gpucluster-using-kubernetes/run-command.png)

## ワーカーのプロビジョニングの待機 { #waiting-for-workers-to-be-provisioned }

Kubernetes クラスターにマニフェストを適用したら、**ワーカーノード** ページにワーカーノードが表示されるまで待ちます。

ワーカーが `Ready` になれば、モデルをデプロイできます。
