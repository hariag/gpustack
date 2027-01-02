---
translation_status: translated
---

# Cherry Studio との連携 { #integrate-with-cherry-studio }

Cherry Studio を TokenFlash と連携させると、ローカルでホストする LLM、埋め込み、リランキングを利用できます。

## モデルのデプロイ { #deploying-models }

1. TokenFlash UI の `Deployments` ページで `Deploy Model` をクリックし、必要なモデルをデプロイします。モデルの例：

    - qwen3-instruct-2507
    - qwen2.5-vl-7b
    - bge-m3
    - bge-reranker-v2-m3

2. モデルの操作メニューで `API Access Info` を開き、連携方法を確認します。

## API キーの作成 { #create-an-api-key }

1. `Access Control` > `API Keys` ページで `Add API Key` をクリックします。

2. 名前を入力し、`Save` をクリックします。

3. API キーをコピーし、後で使えるよう保存します。

## Cherry Studio への TokenFlash の統合 { #integrating-tokenflash-into-cherry-studio }

1. Cherry Studio の `Settings` → `Model Provider` で OpenAI 互換プロバイダーを追加し、名前を `TokenFlash` にして有効にします。

    - `API Key`：前の手順でコピーした API キーを入力します。

    - `API Host`：`API Access Info` パネルの `Access URL` を指定します。

2. TokenFlash プロバイダー設定で「Manage」をクリックし、必要なモデルを有効にします。

3. （任意）API をテストします。

設定後、Cherry Studio のホームページに戻ってモデルを使い始めます。

## LLM の利用 { #using-llms }

新しい会話で TokenFlash のチャットモデルを選択し、短いメッセージを送信します。一覧が空の場合は、デプロイの状態と API キーのルート権限を確認します。

## マルチモーダルモデルの利用 { #using-multimodal-models }

1. マルチモーダルモデルを選択します。

2. マルチモーダルの質問をします。

## 埋め込みとリランキングによるナレッジベースの質問応答の改善 { #use-embeddings-and-reranking-to-improve-knowledge-base-qa }

1. ナレッジベースの設定ページを開きます。

   ![ナレッジベースの設定](../assets/integrations/integration-cherrystudio-06.png)

2. ナレッジベースを追加します。

3. コンテンツをナレッジベースに追加します（ここでは「Notes」を例に使用）。

   ![ナレッジベースへのコンテンツ追加](../assets/integrations/integration-cherrystudio-09.png)

4. ホームページに戻り、ナレッジベースの質問応答を使用します。
