# 与 LiteLLM 集成 { #integrate-with-litellm }

通过 OpenAI 兼容 API 将 LiteLLM 接入 TokenFlash 的对话路由。如需检索文档，请另行添加嵌入路由。

## 在 TokenFlash 中部署模型 { #deploying-models-in-tokenflash }

1. 在**模型服务 → 模型部署**中部署对话模型并启用模型路由。例如，对话使用 `qwen3-8b`，嵌入使用 `bge-m3`。等待副本就绪。也可以直接使用已有路由。

2. 打开**智能网关 → 模型路由**，在目标路由的**API 接入信息**中复制访问地址和调用时使用的模型 ID。路由名可能与部署名不同。先在**体验中心**验证模型可用。

## 在 TokenFlash 中创建 API 密钥 { #create-an-api-key-in-tokenflash }

在**访问控制 → API 密钥**中创建专用密钥，授予模型访问权限。仅选择要使用的路由并设置有效期。保存时复制密钥，交由应用的凭据管理功能保管。

## 在 LiteLLM 中接入 TokenFlash { #integrating-tokenflash-into-litellm }

进入 LiteLLM 代理管理界面的 **Models + Endpoints → Add Model**，使用 [OpenAI 兼容提供商](https://docs.litellm.ai/docs/providers/openai_compatible)。路由名为 `qwen3-8b` 时，`model` 填 `openai/qwen3-8b`，`api_base` 填含 `/v1` 的实际地址。将 TokenFlash 凭据保存在 `api_key` 中，为客户端单独签发 LiteLLM 密钥。

![LiteLLM 管理界面](../assets/integrations/litellm-1.png)

![LiteLLM 模型配置](../assets/integrations/litellm-3.png)

在 LiteLLM 的体验中心中选择对外提供的模型别名，发送一条简短消息。到 TokenFlash 请求审计中核对实际路由。

![在 LiteLLM 中与模型对话](../assets/integrations/litellm-4.png)
