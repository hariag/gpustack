---
translation_status: translated
---

# Claude Code との連携 { #integrate-with-claude-code }

Claude Code は Anthropic のコーディングエージェントです。TokenFlash の Anthropic 互換 API に対応したモデルルートに接続し、オフラインでトークン使用量を計算できるページを作成して連携を確認します。

## 前提条件 { #prerequisites }

- 合計 100 GB 以上の VRAM を持つ 1 基以上の GPU。
- TokenFlash がインストール済みで稼働していること。
- モデルファイルを取得するために Hugging Face または ModelScope にアクセスできること。

!!! note

    このガイドでは、NVIDIA H200 GPU を 1 基使用し、FP8 量子化の `Qwen3-Coder-Next` モデルを提供します。

## モデルのデプロイ { #deploy-the-model }

1. TokenFlash UI の 「モデルサービス → モデルカタログ」に移動します。

2. `Qwen3-Coder-Next` を検索し、デフォルト設定でデプロイします。

3. デプロイ後は、Anthropic 互換 API で推論できます。

## API キーの作成 { #create-an-api-key }

1. 「アクセス制御 → API キー」で「API キーを追加」をクリックします。

2. 名前を入力し、「保存」をクリックします。

3. API キーをコピーし、後で使えるよう保存します。

## Claude Code のインストール { #install-claude-code }

[Claude Code ドキュメント](https://github.com/anthropics/claude-code)に従い、システムにインストールします。

## CC-Switch のインストール（任意） { #install-cc-switch-optional }

異なるモデルプロバイダーを簡単に切り替えるには、CC-Switch などのツールを使用できます。この手順は任意です。Claude Code を手動で設定したり、別のツールを使用したりしてもかまいません。

[CC-Switch](https://github.com/farion1231/cc-switch) のドキュメントに従ってインストールします。

## Claude Code での TokenFlash の設定 { #configure-claude-code-with-tokenflash }

1. CC-Switch を開き、次の設定でカスタムプロバイダーを追加します。

   - **Provider Name**：`TokenFlash`
   - **API Endpoint**：TokenFlash サーバーの URL。
   - **API Key**：先ほど作成した API キー。

2. すべてのモデルで `qwen3-coder-next` を使用するよう設定します。

## 連携のテスト { #test-the-integration }

1. 新しいディレクトリを作成し、Claude Code を起動します。

   ```bash
   mkdir token-usage-demo && cd token-usage-demo
   claude
   ```

2. `/status` コマンドで設定が正しいことを確認します。

3. Claude Code に、単一の HTML ファイルで動作するオフラインのトークン計算ページを作成するよう依頼します。入力、キャッシュヒット、出力の各トークン数を入力し、キャッシュされていない入力、合計、ヒット率を計算します。ヒット数は入力に含まれます。0 以上の整数のみを受け付け、ヒット数が入力を超えた場合はエラーを表示します。入力が 0 の場合はヒット率を 0% とします。

4. 作成された HTML ファイルをブラウザーで開き、次の架空のデータで計算結果を確認します。

| 入力 | キャッシュヒット | 出力 | 未キャッシュ入力 | 合計 | ヒット率 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 400 | 200 | 600 | 1,200 | 40% |
| 0 | 0 | 20 | 0 | 20 | 0% |
| 50 | 80 | 10 | 入力エラー | — | — |

## まとめ { #conclusion }

最初の行では入力 1,000 トークンのうち 400 トークンがキャッシュにヒットするため、未キャッシュ入力は 600 です。入力に出力の 200 を加えると合計は 1,200 トークンです。ヒット率は 400 ÷ 1,000 で求めます。結果が異なる場合は、生成されたコードでヒット数が二重に計上されていないか確認してください。
