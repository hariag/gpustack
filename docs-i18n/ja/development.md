---
translation_status: translated
---

# 開発ガイド { #development-guide }

## 前提条件 { #prerequisites }

Python 3.11 または 3.12、Bash、Make、Helm を用意し、開発専用の PostgreSQL または MySQL データベースを作成します。シークレット管理ツールで、現在のシェルの環境変数 `TOKENFLASH_DATABASE_URL` に接続先の URL を設定してください。接続先の URL はソースコードや不具合報告に含めないでください。

## 環境のセットアップ { #set-up-environment }

バックエンドのリポジトリのルートで次のコマンドを実行します。`TOKENFLASH_UI_DIST` には対応するフロントエンドのビルド先（`index.html` があるディレクトリ）を指定します。バックエンドのみを開発する場合は、`UI_DOWNLOAD=false` を設定し、フロントエンドのパスは省略できます。

```bash
export TOKENFLASH_UI_DIST="$PWD/../tokenflash-ui/dist"
make install
```

## 実行 { #run }

隔離された開発環境でゲートウェイモードを `disabled` にして起動します。データベースの URL は `TOKENFLASH_DATABASE_URL` から読み込まれます。開発用 API は他のネットワークに公開しないでください。

```bash
uv run tokenflash start --gateway-mode disabled --api-port 30080 --data-dir "$HOME/.local/share/tokenflash-dev"
```

## ビルド { #build }

オフライン用のヘルプをビルドしてからパッケージを作成し、`dist/` 内の成果物を確認します。

```bash
bash hack/build-docs.sh --offline
make build
```

## テスト { #test }

```bash
make test
```

## パッケージ化 { #package }

Linux に Docker と [Buildx](https://docs.docker.com/build/install-buildx/) プラグインをインストールします。ビルドを実行するアカウントでプラグインが使用できることを確認してください。

```bash
docker buildx version
make package
```

## 依存関係の更新 { #update-dependencies }

必要に応じて、実行時または開発用の依存関係を追加します。

```bash
uv add <package>
uv add --dev <development-package>
```
