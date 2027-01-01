# Uninstallation

TokenFlash is typically installed using containerization,
so uninstallation mainly involves removing the container and any associated data volumes.

For example, if TokenFlash is running in a Docker container named `tokenflash`, run:

```bash
docker rm -f tokenflash

```

To optionally remove associated data volumes, use:

```bash
docker volume rm <data_volume_name>

```
