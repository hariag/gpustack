---
translation_status: translated
---

# 为 TokenFlash 做贡献 { #contributing-to-tokenflash }

感谢你抽出时间为 TokenFlash 做贡献！

请阅读并遵守[行为准则](./code-of-conduct.md)。

如需新增或更新模型启动配置，请参阅`recipes/CONTRIBUTING.md`。

## 提交 issue { #filing-issues }

如果发现错误或遇到问题，请先搜索已有 issue，其他人可能遇到过相同问题，或我们已经在处理。

如果找不到相关内容，请提交 issue 联系我们。为帮助诊断和解决问题，请尽可能提供详细信息，包括：

- 软件：TokenFlash 版本、安装方式、操作系统信息等。
- 硬件：节点信息、GPU 信息等。
- 复现步骤：尽可能详细地说明如何出现所报告的问题。
- 提供相关的服务端或工作节点日志前，请先移除密码、令牌和个人信息。

## 贡献代码 { #contributing-code }

开发环境的配置方法，请参阅[开发指南](./development.md)。

对于小问题，可以直接提交 PR。如果计划提交较大的 PR，以实现新功能或修复较复杂的问题，请先创建 issue，说明改动及其动机。如果处理的是错误，还请说明复现方法。

## 更新文档 { #updating-documentation }

如果需要更新文档，欢迎提交带有 `documentation` 标签的 issue，或直接提交 PR。

以 `docs/` 下的英文文档为准。简体中文、日文和韩文译文按相同的相对路径分别存放在 `docs-i18n/zh/`、`docs-i18n/ja/` 和 `docs-i18n/ko/` 中。图片等资源共用 `docs/` 下的文件。保留英文标题 ID（如 `#installation`），以便切换语言后仍能定位到对应章节。

导航和主题标签分别在 `docs-i18n/mkdocs/zh.yml`、`docs-i18n/mkdocs/ja.yml` 和 `docs-i18n/mkdocs/ko.yml` 中翻译。保持命令、配置键、代码示例、链接和模型名称不变。缺少译文或标记为 `translation_status: pending` 的页面会显示英文原文和提示。

运行 `make build-docs` 构建全部四种语言。使用 `mkdocs serve` 或 `make serve-docs` 实时预览 `docs-i18n/` 下的更改。英文、中文、日文和韩文分别对应 `/`、`/zh/`、`/ja/` 和 `/ko/`。运行 `bash hack/build-docs.sh --offline` 将离线文档生成到 `tokenflash/help/`，由 TokenFlash 在 `/help/` 和 `/help/<language>/` 下提供访问。每种语言都有独立的本地搜索索引。

`mkdocs build` 和 `mike deploy` 也会处理所有语言。各语种译文放在对应的版本目录中，例如 `/latest/ja/` 和 `/2.3/ko/`。本地构建只生成文件，发布完整站点请使用项目的发布流程。
