---
translation_status: translated
---

# TokenFlash への貢献 { #contributing-to-tokenflash }

TokenFlash への貢献に時間を割いていただき、ありがとうございます。

[行動規範](./code-of-conduct.md)を確認し、遵守してください。

モデルの起動設定を追加または更新するには、`recipes/CONTRIBUTING.md`をご覧ください。

## Issue の報告 { #filing-issues }

不具合や問題が見つかった場合は、まず既存の Issue を検索してください。同じ問題の報告や、対応中の解決策があるかもしれません。

関連する Issue がない場合は、新しい Issue を作成してください。診断と解決に役立つよう、次の情報をできるだけ詳しく記載してください。

- ソフトウェア：TokenFlash のバージョン、インストール方法、OS 情報など。
- ハードウェア：ノード情報、GPU 情報など。
- 再現手順：報告した状況に至るまでの操作をできるだけ詳しく記載してください。
- サーバーやワーカーの関連ログを添付する前に、パスワード、トークン、個人情報を削除してください。

## コードの貢献 { #contributing-code }

開発環境のセットアップは、[開発ガイド](./development.md)をご覧ください。

小さな問題の修正は、そのまま PR を提出できます。新機能や比較的複雑な不具合修正など、大きな PR を予定している場合は、変更内容と動機を説明する Issue を先に作成してください。不具合の場合は、再現方法も説明してください。

## ドキュメントの更新 { #updating-documentation }

ドキュメントを更新する場合は、`documentation` ラベル付きの Issue またはプルリクエストを作成してください。

`docs/` にある英語の文書を原本とします。簡体字中国語、日本語、韓国語の翻訳は、それぞれ `docs-i18n/zh/`、`docs-i18n/ja/`、`docs-i18n/ko/` の下に同じ相対パスで保存します。画像などの共通ファイルは `docs/` から読み込みます。言語を切り替えても同じ節に移動できるように、`#installation` などの英語の見出し ID は変更しないでください。

ナビゲーションとテーマのラベルは `docs-i18n/mkdocs/zh.yml`、`docs-i18n/mkdocs/ja.yml`、`docs-i18n/mkdocs/ko.yml` で翻訳します。コマンド、設定キー、コード例、リンク、モデル名は変更しないでください。翻訳がないページや `translation_status: pending` が指定されたページでは、案内とともに英語の原文が表示されます。

`make build-docs` で 4 言語の文書をビルドします。`mkdocs serve` または `make serve-docs` を実行すると、`docs-i18n/` 内の変更を `/`、`/zh/`、`/ja/`、`/ko/` でプレビューできます。`bash hack/build-docs.sh --offline` で `tokenflash/help/` にオフライン用の文書を生成します。TokenFlash は `/help/` と `/help/<language>/` で文書を配信します。ローカルの検索インデックスは言語ごとに作成されます。

`mkdocs build` と `mike deploy` でも全言語を処理します。翻訳は `/latest/ja/` や `/2.3/ko/` のようにバージョンごとのディレクトリに置きます。ローカルのビルドで生成したサイト全体を、リリース手順に従って公開してください。
