# 卸载 { #uninstallation }

移除 Docker 部署前，请核实目标容器和实际挂载的卷，再正常停止指定容器。以下操作保留数据卷。

```bash
docker inspect tokenflash --format "{{json .Mounts}}"
docker stop -t 60 tokenflash && docker rm tokenflash
```

如需另行删除数据，先检查卷的实际用途。重新安装或回滚时请保留该卷。将 `tokenflash-data` 换为实际卷名，尤其是使用 Compose 安装时。

```bash
docker volume inspect tokenflash-data
```
