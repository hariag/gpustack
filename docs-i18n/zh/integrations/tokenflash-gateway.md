---
translation_status: translated
---

# TokenFlash 智能网关工具 { #tokenflash-gateway-tools }

## 安装与升级 { #install-and-upgrade }

先备份数据库，部署与服务端匹配的前端，再通过常规数据库迁移命令应用 `a32d619be702` 及后续版本。该版本增加工具授权、MCP 客户端、事件和网关策略版本表。回滚时同步恢复服务端和数据库。

控制台和发布端点均使用 HTTPS。仅信任指定反向代理设置的转发头，保留原始主机和协议。不要记录授权头、请求正文或客户端签发结果，也不要在网址中传递令牌。把 `TOKENFLASH_MCP_ORIGIN` 设为不带路径的外部 HTTPS 源站地址。使用私有证书时，把根证书分发到指定客户端的信任库。

通过 `TOKENFLASH_MCP_RESTRICTED` 指定禁止使用的服务标识，以逗号分隔。修改这两个变量后重启服务。系统不会自动转发到其他网址或第三方代理。

## 接入工作区 { #enroll-a-workspace }

1. 登录控制台并切换到目标工作区。平台管理员未选择组织时使用自己的个人工作区。授权前核对当前身份和工作区。
2. 打开 **MCP → 连接**，启用已审核的工具并逐个选择成员。外部访问需要单独授权。仅供浏览的目录项只提供文档和接入指引。
3. 试用只读库存工具，输入 `1200 80`，预期结果为 15 天。六个本地适配器运行在服务器上，无需公网。后续对话的模型可能部署在外部，发送结果前应确认目标模型和内容。
4. 接入个人客户端时，先允许外部访问，再为每个客户端单独签发有效期 1 至 30 天的令牌，只勾选需要的工具。令牌仅显示一次，保存到客户端的密钥存储或环境变量中，使用该客户端生成的配置。模型接口须另行授权。
5. 检查工具发现、示例调用和回执，然后撤销客户端。客户端绑定工具版本，授权变更后重新启用工具需要重新签发令牌。

外部 MCP 端点由服务器签发，使用 `POST /v2/gateway/published/{profile_id}/mcp`、Streamable HTTP 和 JSON 响应。仅接受专用 Bearer 令牌。请勿附带浏览器 Cookie、API 密钥、组织覆盖参数或查询字符串。客户端配置示例见 [Codex](https://developers.openai.com/codex/mcp/), [Claude Code](https://code.claude.com/docs/en/mcp), [Hermes Agent](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp/), [WorkBuddy](https://open.workbuddy.cn/docs/connector)。

## 权限范围与运行管理 { #scope-and-operations }

- 目录只保存元数据。远程搜索限于已配置的文档服务，部署网络也应限制出站访问。本地计算限制数值范围。NVIDIA 资料库提供参考指南，打开外链、拉取镜像、训练和推理各有独立的网络与授权要求。
- 控制台、小闪和文本对话均需登录。选择工具后核对输入并确认调用。加载结果不会自动发送给模型。将引用交给小闪后，此受限会话停用内置工具。文本对话可以让模型推荐工具，仍需确认后执行。
- 网关只保存客户端令牌摘要及回执元数据，回执不含调用正文和输出。主动发送给模型或保存的内容沿用现有对话和推理数据策略。
- 插件作用于全平台。先预览后发布，回滚时将历史版本作为新版本发布。全局策略与工作区授权分开管理，身份、成员和适配器限制始终生效。
- 推理策略覆盖服务端的聊天补全、文本补全、Responses 和 Messages 接口。附件、图片内容、直连工作节点流量和独立运行的第三方客户端不在检查范围内。

## 验证 { #verification }

在已安装测试依赖的隔离环境执行以下命令，无需真实服务商凭据。

```sh
python -m pytest tests/gateway/test_mcp_transport.py tests/gateway/test_public_search.py tests/gateway/test_tf_permissions.py tests/gateway/test_tf_offline.py tests/gateway/test_tf_inference.py tests/routes/test_published_mcp.py -q
```

发布前核验未登录、非成员、过期授权及已撤销令牌均被拒绝。关闭公网出口后重测本地示例。仅使用公开技术术语单独测试远程文档服务。
