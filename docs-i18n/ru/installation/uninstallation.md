---
translation_status: translated
---

# Удаление { #uninstallation }

TokenFlash обычно устанавливается с использованием контейнеризации, поэтому удаление в основном включает в себя удаление контейнера и всех связанных с ним томов данных.

Например, если TokenFlash работает в контейнере Docker с именем `tokenflash`, запустите:

```bash
docker rm -f tokenflash

```

Чтобы при необходимости удалить связанные тома данных, используйте:

```bash
docker volume rm <data_volume_name>

```
