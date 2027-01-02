# LiteLLM との連携 { #integrate-with-litellm }

OpenAI 互換 API を使って LiteLLM を TokenFlash のチャット用モデルルートに接続します。文書を検索する場合は、埋め込み用のルートも別途登録します。

## TokenFlash でのモデルのデプロイ { #deploying-models-in-tokenflash }

1. 「モデルサービス → モデルのデプロイ」でチャットモデルをデプロイし、モデルルートを有効にします。ここではチャットに `qwen3-8b`、埋め込みに `bge-m3` を使います。各レプリカの準備が整うまで待ちます。既存のルートも利用できます。

2. 「インテリジェントゲートウェイ → モデルルート」で対象ルートの「API 接続情報」を開き、接続先 URL と呼び出しに使うモデル ID をコピーします。ルート名はデプロイ名と異なる場合があります。「体験センター」で動作を確認します。

## TokenFlash での API キーの作成 { #create-an-api-key-in-tokenflash }

「アクセス制御 → API キー」でモデルへのアクセス権を持つ専用のキーを作成します。利用するルートだけを選択し、有効期限を設定します。保存時にキーをコピーし、アプリの認証情報として安全に保管してください。

## LiteLLM への TokenFlash の統合 { #integrating-tokenflash-into-litellm }

LiteLLM プロキシの管理画面で **Models + Endpoints → Add Model** を開き、[OpenAI 互換プロバイダー](https://docs.litellm.ai/docs/providers/openai_compatible) を選びます。ルート名が `qwen3-8b` なら `model` に `openai/qwen3-8b` を、`api_base` に `/v1` を含む実際のベース URL を指定します。TokenFlash のキーは `api_key` に設定し、クライアント用には別の LiteLLM キーを発行します。

![LiteLLM ダッシュボード](../assets/integrations/litellm-1.png)

![LiteLLM のモデル設定](../assets/integrations/litellm-3.png)

LiteLLM の体験センターで公開用のモデル別名を選び、短いメッセージを送信します。TokenFlash のリクエスト監査画面で実際に使われたルートを確認します。

![LiteLLM のチャット](../assets/integrations/litellm-4.png)
