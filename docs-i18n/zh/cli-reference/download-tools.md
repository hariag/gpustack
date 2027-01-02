---
translation_status: translated
hide:
  - toc
---

# tokenflash download-tools

为目标平台准备 `gguf-parser` 和 `fastfetch`。默认使用随包二进制文件。导出的归档对应指定的操作系统和架构。使用 `--load-archive` 导入时，请勿同时指定 `--save-archive` 或 `--tools-download-base-url`。

```bash
tokenflash download-tools [OPTIONS]
```

## 配置 { #configurations }

| <div style="width:180px">参数</div> | <div style="width:100px">默认值</div> | 说明                                                                   |
| ----------------------------------- | -------------------------------------- | ----------------------------------------------------------------------------- |
| `--tools-download-base-url` 值 | （空） | 可选的工具镜像站根地址。留空时使用随包工具。 |
| `--save-archive` 值 | （空） | 将所选工具导出为压缩的 tar 归档文件。 |
| `--load-archive` 值 | （空） | 从本命令生成的归档安装工具。 |
| `--system` value                    | Default is the current OS.             | 下载工具的目标操作系统。可选值：`linux`、`windows`、`darwin`。 |
| `--arch` value                      | Default is the current architecture.   | 下载工具的目标架构。可选值：`amd64`、`arm64`。                |
