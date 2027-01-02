---
translation_status: translated
---

# 开发指南 { #development-guide }

## 前置条件 { #prerequisites }

准备 Python 3.11 或 3.12、Bash、Make 和 Helm。为开发环境单独创建 PostgreSQL 或 MySQL 数据库。通过本地密钥管理工具将数据库连接地址注入当前终端的 `TOKENFLASH_DATABASE_URL` 环境变量。请勿把连接地址提交到源码或问题报告中。

## 配置环境 { #set-up-environment }

在后端仓库根目录执行以下命令。将 `TOKENFLASH_UI_DIST` 指向含 `index.html` 的配套前端构建目录。仅开发后端时，可设置 `UI_DOWNLOAD=false` 并省略前端路径。

```bash
export TOKENFLASH_UI_DIST="$PWD/../tokenflash-ui/dist"
make install
```

## 运行 { #run }

在隔离的开发环境中运行，网关模式设为 `disabled`。程序从 `TOKENFLASH_DATABASE_URL` 读取数据库地址。请勿将开发 API 暴露到其他网络。

```bash
uv run tokenflash start --gateway-mode disabled --api-port 30080 --data-dir "$HOME/.local/share/tokenflash-dev"
```

## 构建 { #build }

先构建离线帮助，再打包并检查 `dist/` 下的产物。

```bash
bash hack/build-docs.sh --offline
make build
```

## 测试 { #test }

```bash
make test
```

## 打包 { #package }

在 Linux 上安装 Docker 和 [Buildx](https://docs.docker.com/build/install-buildx/) 插件。使用实际构建镜像的账号确认插件可用。

```bash
docker buildx version
make package
```

## 更新依赖 { #update-dependencies }

按需添加运行时依赖或开发依赖。

```bash
uv add <package>
uv add --dev <development-package>
```
