# Uninstallation

Before removing a Docker installation, verify which container and volume are in use. Stop the selected container gracefully. The commands below retain the volume.

```bash
docker inspect tokenflash --format "{{json .Mounts}}"
docker stop -t 60 tokenflash && docker rm tokenflash
```

Inspect the volume before any separate data deletion. Keep it for reinstallation or rollback. Replace `tokenflash-data` with the verified volume name, especially when using Compose.

```bash
docker volume inspect tokenflash-data
```
