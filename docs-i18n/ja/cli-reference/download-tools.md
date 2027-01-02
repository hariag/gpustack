---
hide:
  - toc
---

# tokenflash download-tools

対象の環境に合わせて `gguf-parser` と `fastfetch` を準備します。デフォルトでは同梱のバイナリを使用します。書き出したアーカイブは指定した OS とアーキテクチャ専用です。`--load-archive` は `--save-archive` や `--tools-download-base-url` と併用できません。

```bash
tokenflash download-tools [OPTIONS]
```

## 構成 { #configurations }

| <div style="width:180px">フラグ</div> | <div style="width:100px">既定値</div> | 説明 |
| ----------------------------------- | -------------------------------------- | ----------------------------------------------------------------------------- |
| `--tools-download-base-url` 値 | （空） | ツールのミラーのベース URL です。省略すると同梱のツールを使用します。 |
| `--save-archive` 値 | （空） | 選択したツールを圧縮 tar アーカイブに書き出します。 |
| `--load-archive` 値 | （空） | このコマンドで作成したアーカイブからツールをインストールします。 |
| `--system` 値 | 現在の OS。 | ツールのダウンロード対象の OS。選択肢は `linux`、`windows`、`darwin` です。 |
| `--arch` 値 | 現在のアーキテクチャ。 | ツールのダウンロード対象のアーキテクチャ。選択肢は `amd64`、`arm64` です。 |
