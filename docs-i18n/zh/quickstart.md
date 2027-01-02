# 快速入门 { #quickstart }

本指南介绍如何在自托管的 GPU 服务器上运行 TokenFlash。如需使用[云 GPU](./tutorials/adding-gpucluster-using-digitalocean.md)或集成[现有 Kubernetes 集群](./tutorials/adding-gpucluster-using-kubernetes.md)，请参阅相应教程。

!!! info "前提条件"

    1. 一个至少配备一块 NVIDIA GPU 的节点。对于其他 GPU 类型，请查看 TokenFlash UI 中添加工作节点时的指引，或参阅[安装文档](./installation/requirements.md)了解详细信息。
    2. 确保工作节点已安装 NVIDIA 驱动、[Docker](https://docs.docker.com/engine/install/) 和 [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html)。
    3. **（可选）** 一个用于运行 TokenFlash 服务端的 CPU 节点。TokenFlash 服务端不需要 GPU，可以在仅有 CPU 的机器上运行。该节点必须安装 [Docker](https://docs.docker.com/engine/install/)，也支持 Docker Desktop（适用于 Windows 和 macOS）。如果没有专用的 CPU 节点，可以将 TokenFlash 服务端安装在 GPU 工作节点所在的机器上。
    4. TokenFlash 工作节点仅支持 Linux。如果使用 Windows，请考虑使用 WSL2，并避免使用 Docker Desktop。TokenFlash 工作节点不支持 macOS。

## 安装 TokenFlash { #install-tokenflash }

运行以下命令，使用 [Docker](https://docs.docker.com/engine/install/) 安装并启动 TokenFlash 服务端：

从源码部署时，请使用已构建或已在镜像仓库核验的服务端和工作节点镜像。在每台主机上将 `TOKENFLASH_IMAGE` 设为含版本号的完整镜像地址，再执行示例。

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --stop-timeout 60 \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    "$TOKENFLASH_IMAGE"
```

查看 TokenFlash 启动日志：

```bash
sudo docker logs -f tokenflash
```

TokenFlash 启动后，运行以下命令获取默认管理员密码：

```bash
sudo docker exec tokenflash cat /var/lib/tokenflash/initial_admin_password
```

在浏览器中访问 `http://your_host_ip`，打开 TokenFlash UI。使用默认用户名 `admin` 和刚获取的密码登录。

## 设置 GPU 集群 { #set-up-a-gpu-cluster }

1. 在 TokenFlash UI 中，进入 **集群** 页面。

2. 单击 **添加集群** 按钮。

3. 选择 `Docker` 作为集群提供方。

4. 填写新集群的 **名称** 和 **描述** 字段，然后单击 **保存** 按钮。

5. 按照 **添加节点** 的步骤配置节点。**启动命令** 中的 Docker 命令已包含用于注册工作节点的集群注册令牌。下方示例用 `your_cluster_registration_token` 作为占位符。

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
      --token your_cluster_registration_token \
      --advertise-address 192.168.1.2
```

6. 在工作节点上执行该命令，将其连接到 TokenFlash 服务端。

7. 工作节点连接成功后，会出现在 TokenFlash UI 的 **工作节点** 页面中。

## 部署模型 { #deploy-a-model }

1. 在 TokenFlash UI 中，进入 **模型目录** 页面。

2. 从可用模型列表中选择 `Qwen3.5-0.8B` 模型。

3. 部署兼容性检查通过后，单击 **保存** 按钮部署模型。

![从模型目录部署 Qwen3](assets/quick-start/quick-start-qwen3.png)

4. TokenFlash 将开始下载模型文件并部署模型。当部署状态显示为 `Running` 时，表示模型已成功部署。

!!! note

    TokenFlash 使用容器运行模型。首次部署模型时，下载模型文件和容器镜像可能需要一些时间。可以在界面中单击 **查看日志**，查看部署进度。

5. 在导航菜单中单击 `Playground - Chat`，确认右上角的 **模型** 下拉框已选中模型 `qwen3.5-0.8b`。现在可以在界面的体验中心中与模型对话。

![快速对话](assets/quick-start/quick-chat.png)

## 通过 API 使用模型 { #use-the-model-via-api }

1. 进入 **访问控制** > **API 密钥** 页面，然后单击 **添加 API 密钥** 按钮。

2. 填写 **名称**，然后单击 **保存** 按钮。

3. 复制生成的 API 密钥，并将其保存在安全的位置。请注意，密钥只会在创建时显示一次。

4. 现在可以使用 API 密钥访问 TokenFlash 提供的 OpenAI 兼容 API 端点。例如，使用以下 curl 命令：

请将 `your_api_key` 和 `your_tokenflash_server_url` 替换为自己的 API 密钥和服务端地址。

```bash
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{
    "model": "qwen3.5-0.8b",
    "messages": [
      {
        "role": "system",
        "content": "You are a helpful assistant."
      },
      {
        "role": "user",
        "content": "Tell me a joke."
      }
    ],
    "stream": true
  }'
```

## 清理 { #cleanup }

使用完已部署的模型后，可以进入 TokenFlash UI 的 **模型部署** 页面删除模型，以释放资源。
