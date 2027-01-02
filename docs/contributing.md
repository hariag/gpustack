# Contributing to TokenFlash

Thanks for taking the time to contribute to TokenFlash!

Please review and follow the [Code of Conduct](./code-of-conduct.md).

To add or update a model launch configuration, follow the `recipes/CONTRIBUTING.md`.

## Filing Issues

If you find any bugs or are having any trouble, please search the reported issue as someone may have experienced the same issue, or we are actively working on a solution.

If you can't find anything related to your issue, contact us by filing an issue. To help us diagnose and resolve, please include as much information as possible, including:

- Software: TokenFlash version, installation method, operating system info, etc.
- Hardware: Node info, GPU info, etc.
- Steps to reproduce: Provide as much detail on how you got into the reported situation.
- Remove passwords, tokens and personal information before attaching relevant server or worker logs.

## Contributing Code

For setting up development environment, please refer to [Development Guide](./development.md).

If you're fixing a small issue, you can simply submit a PR. However, if you're planning to submit a bigger PR to implement a new feature or fix a relatively complex bug, please open an issue that explains the change and the motivation for it. If you're addressing a bug, please explain how to reproduce it.

## Updating Documentation

If you have any updates to our documentation, feel free to file an issue with the `documentation` label or make a pull request.

Use the English files in `docs/` as the source. Put Simplified Chinese, Japanese and Korean pages at matching relative paths under `docs-i18n/zh/`, `docs-i18n/ja/` and `docs-i18n/ko/`. Assets are shared from `docs/`. Preserve the English heading ID, such as `#installation`, so section links work across languages.

Translate navigation and theme labels in `docs-i18n/mkdocs/zh.yml`, `docs-i18n/mkdocs/ja.yml` and `docs-i18n/mkdocs/ko.yml`. Preserve commands, configuration keys, code examples, links and model names. Missing pages and pages marked `translation_status: pending` display the English source with a notice.

Build all four languages with `make build-docs`. Use `mkdocs serve` or `make serve-docs` to preview edits to `docs-i18n/` at `/`, `/zh/`, `/ja/` and `/ko/`. Run `bash hack/build-docs.sh --offline` to generate the bundled documentation in `tokenflash/help/`. TokenFlash serves the pages at `/help/` and `/help/<language>/`. Each language has its own local search index.

`mkdocs build` and `mike deploy` also process all languages. Translations share the version directory, as in `/latest/ja/` and `/2.3/ko/`. Publish the complete site through the release process. A local build only generates files.
