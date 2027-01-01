---
translation_status: translated
---

# アンインストール { #uninstallation }

TokenFlash は通常コンテナーとしてインストールするため、
アンインストールでは主にコンテナーと関連するデータボリュームを削除します。

たとえば、`tokenflash` という名前の Docker コンテナーで TokenFlash を実行している場合は、次を実行します。

```bash
docker rm -f tokenflash

```

必要に応じて、次のコマンドで関連するデータボリュームも削除できます。

```bash
docker volume rm <data_volume_name>

```
