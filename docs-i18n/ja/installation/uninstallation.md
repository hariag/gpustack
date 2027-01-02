---
translation_status: translated
---

# アンインストール { #uninstallation }

Docker 環境でアンインストールする前に対象のコンテナーとボリュームを確認し、コンテナーを正常に停止します。次のコマンドはデータボリュームを保持します。

```bash
docker inspect tokenflash --format "{{json .Mounts}}"
docker stop -t 60 tokenflash && docker rm tokenflash
```

データを別途削除する場合は、ボリュームの用途を確認してください。再インストールやロールバックを予定している場合は残します。特に Compose を使用している場合は、`tokenflash-data` を実際のボリューム名に置き換えてください。

```bash
docker volume inspect tokenflash-data
```
