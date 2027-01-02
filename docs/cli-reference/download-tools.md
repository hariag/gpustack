---
hide:
  - toc
---

# tokenflash download-tools

Prepare `gguf-parser` and `fastfetch` for the target platform. TokenFlash uses bundled binaries by default. An archive is specific to its operating system and architecture. Use `--load-archive` on its own, without `--save-archive` or `--tools-download-base-url`.

```bash
tokenflash download-tools [OPTIONS]
```

## Configurations

| <div style="width:180px">Flag</div> | <div style="width:100px">Default</div> | Description                                                                   |
| ----------------------------------- | -------------------------------------- | ----------------------------------------------------------------------------- |
| `--tools-download-base-url` value | (empty) | Optional base URL of a tool mirror. Omit it to use the bundled tools. |
| `--save-archive` value | (empty) | Write the selected tools to this compressed tar archive. |
| `--load-archive` value | (empty) | Install tools from an archive created by this command. |
| `--system` value                    | Default is the current OS.             | Operating system to download tools for. Options: `linux`, `windows`, `darwin`. |
| `--arch` value                      | Default is the current architecture.   | Architecture to download tools for. Options: `amd64`, `arm64`.                |
