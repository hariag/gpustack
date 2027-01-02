---
translation_status: translated
---

# 与 Claude Code 集成 { #integrate-with-claude-code }

Claude Code 是 Anthropic 的编程助手。将它接入 TokenFlash 的 Anthropic 兼容模型路由后，可以用一个离线词元用量计算器验证集成效果。

## 前提条件 { #prerequisites }

- 一张或多张 GPU，总显存至少 100 GB。
- TokenFlash 已安装并运行。
- 可以访问 Hugging Face 或 ModelScope，以下载模型文件。

!!! note

    本指南使用一张 NVIDIA H200 GPU，以 FP8 量化运行 `Qwen3-Coder-Next` 模型。

## 部署模型 { #deploy-the-model }

1. 在 TokenFlash 界面中打开 **模型服务 → 模型目录** 页面。
2. 搜索 `Qwen3-Coder-Next`，使用默认配置部署。

3. 部署完成后，即可通过 Anthropic 兼容 API 进行推理。

## 创建 API 密钥 { #create-an-api-key }

1. 打开 **访问控制 → API 密钥** 页面，点击 **添加 API 密钥**。
2. 输入名称，点击 **保存**。
3. 复制 API 密钥并保存，供后续使用。

## 安装 Claude Code { #install-claude-code }

按照 [Claude Code 文档](https://github.com/anthropics/claude-code)在系统中安装 Claude Code。

## 安装 CC-Switch（可选） { #install-cc-switch-optional }

可使用 CC-Switch 或类似工具，在不同模型提供商之间切换。此步骤可选，也可以手动配置 Claude Code 或使用其他工具。

按照 [CC-Switch 文档](https://github.com/farion1231/cc-switch)完成安装。

## 为 Claude Code 配置 TokenFlash { #configure-claude-code-with-tokenflash }

1. 打开 CC-Switch，添加自定义提供商，填写：

   - **Provider Name**：`TokenFlash`
   - **API Endpoint**：TokenFlash 服务端的 URL
   - **API Key**：前面创建的 API 密钥

2. 将所有模型配置为使用 `qwen3-coder-next`。

## 测试集成 { #test-the-integration }

1. 创建新目录并启动 Claude Code：

   ```bash
   mkdir token-usage-demo && cd token-usage-demo
   claude
   ```

2. 使用 `/status` 命令验证配置。

3. 请 Claude Code 创建单个 HTML 文件作为离线词元用量计算器。填写输入量、缓存命中量和输出量，计算未缓存输入、总用量和缓存命中率。缓存命中包含在输入中。只接受非负整数，命中量超过输入量时给出错误提示。输入量为零时命中率显示 0%。

4. 用浏览器打开生成的 HTML 文件，按下表逐项核对。全部使用模拟数据。

| 输入 | 缓存命中 | 输出 | 未缓存输入 | 总用量 | 命中率 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 400 | 200 | 600 | 1,200 | 40% |
| 0 | 0 | 20 | 0 | 20 | 0% |
| 50 | 80 | 10 | 拒绝输入 | — | — |

## 总结 { #conclusion }

第一行中，1,000 个输入词元有 400 个命中缓存，未缓存输入为 600。输入加 200 个输出，总用量为 1,200，命中率为 400 ÷ 1,000。若结果不同，请检查生成的代码是否重复计入了缓存命中量。
