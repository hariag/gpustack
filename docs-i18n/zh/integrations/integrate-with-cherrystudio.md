---
translation_status: translated
---

# 与 Cherry Studio 集成 { #integrate-with-cherry-studio }

Cherry Studio 可接入 TokenFlash，使用本地部署的 LLM、向量嵌入和重排序能力。

## 部署模型 { #deploying-models }

1. 在 TokenFlash 界面中打开 `Deployments` 页面，点击 `Deploy Model` 部署所需模型，例如：

    - qwen3-instruct-2507
    - qwen2.5-vl-7b
    - bge-m3
    - bge-reranker-v2-m3

2. 在模型的操作菜单中打开 `API Access Info`，查看接入信息：

## 创建 API 密钥 { #create-an-api-key }

1. 打开 `Access Control` > `API Keys` 页面，点击 `Add API Key`。
2. 填写名称，点击 `Save`。
3. 复制 API 密钥并保存，供后续使用。

## 在 Cherry Studio 中接入 TokenFlash { #integrating-tokenflash-into-cherry-studio }

1. 在 Cherry Studio 中打开 `Settings` → `Model Provider`。添加兼容 OpenAI 的服务商，将名称设为 `TokenFlash` 并启用。

    - `API Key`：填写前面复制的 API 密钥。
    - `API Host`：填写 `API Access Info` 面板中的 `Access URL`。

2. 在 TokenFlash 提供商配置中点击“Manage”，启用所需模型：

3. 可选：测试 API：

配置完成后，返回 Cherry Studio 首页，即可开始使用模型。

## 使用 LLM { #using-llms }

新建会话，在 TokenFlash 服务商下选择对话模型路由，发送一条简短消息。若模型列表为空，检查部署是否运行，以及 API 密钥是否有权调用该路由。

## 使用多模态模型 { #using-multimodal-models }

1. 选择多模态模型：

2. 提出多模态问题：

## 使用向量嵌入和重排序改进知识库问答 { #use-embeddings-and-reranking-to-improve-knowledge-base-qa }

1. 打开知识库配置页面：

   ![知识库设置](../assets/integrations/integration-cherrystudio-06.png)

2. 添加知识库：

3. 向知识库添加内容，下面以“Notes”为例：

   ![添加知识库内容](../assets/integrations/integration-cherrystudio-09.png)

4. 返回首页，使用知识库问答：
