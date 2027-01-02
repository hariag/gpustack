# プロバイダー { #model-provider-management }

TokenFlash は Higress を介して外部のモデルサービスに接続します。プロバイダーは **インテリジェントゲートウェイ > プロバイダー** で管理します。

**テキストチャットで外部モデルを使うには**、モデルを追加した後、**インテリジェントゲートウェイ > モデルルート** でルーティング先にそのモデルを指定します。**体験センター > テキストチャット** で利用権限のあるルートを選択してください。たとえば、プロバイダー名が DS、ルート名が DeepSeek-V4 の場合、表示名が重複しなければ **DS · DeepSeek** と表示されます。リクエストには常に完全なルート ID が使われ、表示名が重複する場合は一覧にも完全な ID が表示されます。外部のルーティング先を含む場合は、リクエストが外部に送信され、プロバイダーの利用料が発生する可能性があります。

現在、次のプロバイダーに対応しています。

- AI360
- Microsoft Azure
- Baichuan Intelligent Technology
- Baidu AI Cloud
- Amazon Bedrock
- Anthropic Claude
- Cloudflare AI
- Cohere
- Coze
- DeepL
- DeepSeek
- Dify
- Doubao
- Fireworks AI
- Galadriel
- Google Gemini
- 汎用プロバイダー
- GitHub Copilot
- xAI Grok
- Groq
- Tencent Hunyuan
- LongCat AI
- MiniMax
- Mistral AI
- Moonshot AI
- Ollama
- OpenAI
- OpenRouter
- Alibaba Qwen
- iFLYTEK SparkDesk
- StepFun
- Together AI
- NVIDIA Triton Inference Server
- 01 AI
- Zhipu AI

## プロバイダーの作成 { #create-provider }

1. **プロバイダー** ページに移動します。
2. **プロバイダーを追加** をクリックします。
3. **名前**、`Type`、**API キー** などの必須項目を入力します。
4. **モデルを追加** をクリックし、このプロバイダーのモデルを 1 つ以上設定します。
5. **保存** ボタンをクリックします。

## Anthropic 互換エンドポイントの使用 { #use-an-anthropic-compatible-endpoint }

`Anthropic Claude` プロバイダーは、既定で `api.anthropic.com` に接続します。同じ API を提供するセルフホストまたはプロキシ経由のサービスを指定するには、`claudeCustomUrl` にポートとパスプレフィックスを含む絶対 `http(s)` URL を設定します。たとえば `http://192.168.50.14:8080` または `https://gateway.example.com/anthropic` です。

API のベース URL ではなく、サービスがマウントされているオリジンとプレフィックスを指定してください。Anthropic のパスは設定値に追加されるため、多くの Anthropic 互換サービスが `/v1` 付きのベース URL を案内していても、`claudeCustomUrl` の末尾にそれを付けないでください。`http://192.168.50.14:8080/v1` を設定すると、TokenFlash は `/v1/v1/models` と `/v1/v1/messages` を参照します。この場合、推論からは接続できるエンドポイントに対して `Test Model` が失敗する形で問題が現れることがよくあります。これは、`/v1` を含む API の完全なベース URL を指定する `openaiCustomUrl` とは逆です。認証情報、クエリー、フラグメントを含む URL は拒否されます。API キーはプロバイダー専用のキー欄に入力してください。

このようなプロバイダーも、既定では OpenAI API を通じて公開されます。エンドポイントへ送る際にリクエストを Anthropic プロトコルへ変換し、返された応答を再変換します。変換せずに転送するには、プロバイダー構成に `protocol: original` を追加します。パススルーでは、プロンプトキャッシュ、thinking ブロック、tool-use ブロックなど、OpenAI スキーマでは表現できない要素を保持できます。ただし、そのプロバイダーは **Anthropic プロトコルのみ**を提供するようになります。`/v1/chat/completions` への OpenAI 形式のリクエストは変換されなくなるため、Anthropic のパス（`/v1/messages`）を使用してください。

## プロバイダー経由で Qwen モデルを利用する { #use-qwen-models-through-a-provider }

`Alibaba Qwen` プロバイダーは既定で `dashscope.aliyuncs.com` に接続し、以下を提供します:

- **LLM** — `/v1/chat/completions`
- **テキスト埋め込み** — `/v1/embeddings`
- **テキストの再ランキング** — `/v1/rerank`
- **画像生成** — `/v1/images/generations`（例: qwen-image 系モデル）

画像生成がデフォルトドメインでの唯一の例外です: DashScope はこの API を**ワークスペースごとの `maas.aliyuncs.com` ドメインでのみ**提供しており、`dashscope.aliyuncs.com` は 404 を返します。画像モデルを使うには、`qwenDomain` をワークスペースのドメインに設定してください（DashScope、すなわち百炼のワークスペースページで確認できます）。他のカテゴリは同じエントリで引き続き利用できます。セルフホストまたはプロキシ経由の Qwen 互換サービスも同じ方法で設定します。

`qwenDomain` にはホスト名を指定します（443 以外のポートの場合はポートも含む、例: `maas.aliyuncs.com`）。TokenFlash の接続先と、上流へ送信する Host ヘッダーの両方になります。スキームは常に https です。

画像のレスポンスには `data[].url` として 24 時間有効な署名付き OSS リンクが含まれます。画像データは Base64 で埋め込まれていないため、期限内にダウンロードまたは転送してください。`usage` オブジェクトは DashScope 固有の形式（`width`、`height`、`image_count`）であり、OpenAI のトークン使用量ではありません。

## プロバイダーへのルートの追加 { #add-route-for-provider }

1. **プロバイダー** ページに移動します。
2. ルートを作成するプロバイダーを探します。
3. そのプロバイダーの **操作** にある **ルートを追加** をクリックします。
4. 必要に応じて、プロバイダー用のルートの **名前** と **ルーティング先** を変更します。
5. **保存** ボタンをクリックします。

## 上流の認可エラーを調べる { #diagnose-upstream-authorization-errors }

モデルプロバイダーを利用するルートが HTTP `502 Bad Gateway` を返した場合、原因は TokenFlash ではなく上流のモデルプロバイダーにあることがあります。たとえば、インテリジェントゲートウェイは上流の HTTP `403` を、レスポンス本文を保持したまま `502` として返すことがあります。

再試行するかどうかを判断する前に、ゲートウェイログで `upstream_auth_error_remapped` とその `original_status` フィールドを確認してください。元のステータスが上流での認可拒否を示す場合は、プロバイダーの認証情報、設定したモデルへのアクセス権限、プロバイダー側のアクセス制限を確認してください。接続テストが成功しても、個別の推論リクエストが拒否されることはあります。

## プロバイダーの編集 { #edit-provider }

1. **プロバイダー** ページに移動します。
2. 編集するプロバイダーを探します。
3. 必要に応じて名前、種類、API キーを変更し、モデル一覧でモデルを追加または削除します。
4. **保存** ボタンをクリックします。

## プロバイダーの削除 { #delete-provider }

1. **プロバイダー** ページに移動します。
2. 削除するプロバイダーを探します。
3. **操作** 列の **削除** ボタンをクリックします。
4. 削除を確認します。
