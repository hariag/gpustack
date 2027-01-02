# 与 Dify 集成 { #integrate-with-dify }

通过 OpenAI 兼容 API 将 Dify 接入 TokenFlash 的对话路由。如需检索文档，请另行添加嵌入路由。

## 部署模型 { #deploying-models }

1. 在**模型服务 → 模型部署**中部署对话模型并启用模型路由。例如，对话使用 `qwen3-8b`，嵌入使用 `bge-m3`。等待副本就绪。也可以直接使用已有路由。

2. 打开**智能网关 → 模型路由**，在目标路由的**API 接入信息**中复制访问地址和调用时使用的模型 ID。路由名可能与部署名不同。先在**体验中心**验证模型可用。

## 创建 API 密钥 { #create-an-api-key }

在**访问控制 → API 密钥**中创建专用密钥，授予模型访问权限。仅选择要使用的路由并设置有效期。保存时复制密钥，交由应用的凭据管理功能保管。

## 在 Dify 中接入 TokenFlash { #integrating-tokenflash-into-dify }

1. 在 Dify 插件市场安装 [OpenAI-API-compatible](https://marketplace.dify.ai/plugin/langgenius/openai_api_compatible)。在**设置 → 模型供应商**中打开该供应商，逐个添加模型。对话模型的类型选 **LLM**，模式选 **Chat**。

2. 模型 ID 填路由名，API 密钥填专用密钥，API 基础地址示例为 `https://inference.example.com/v1`。路径中只保留一个 `/v1`，无需附加 `/chat/completions` 或 `/embeddings`。请将示例域名换成应用能访问的地址和端口。容器中的 `localhost` 指向容器自身。

3. 保存并用一句不含敏感信息的短问题测试。保存配置时可能触发计费请求。遇到 401 或 403，请检查有效期、组织和路由权限。遇到 404，请检查模型 ID 和地址前缀。

在**工作室**中选择对话模型。如需检索，在**知识库**中新建知识库，选择嵌入模型并导入测试文档。将知识库关联到应用，提问并核对原文。路由支持图像输入时才开启视觉能力。
