---
translation_status: translated
---

# 意思決定モデルの利用 { #using-decision-models }

**意思決定モデル（Decision Models）** は、指定された形式で質問ごとに判定結果を返します。判断の前提となる状況（*state*）と質問の一覧（*questions*）を渡すと、質問の種類に応じて選択肢、段階評価のスコア、はい・いいえのいずれかが返ります。多くの場合、信頼度も示されます。モデルの選択やルーティング、分類、簡易評価など、長い文章を生成する必要のない処理に適しています。

TokenFlash では、System One（Jev）の判定 API 仕様に従って、意思決定モデルを `/v1/systemone` エンドポイントで提供します。このガイドでは、TokenFlash での意思決定モデルのデプロイと利用を説明します。

## 前提条件 { #prerequisites }

始める前に、以下を確認してください。

- TokenFlash がインストールされ稼働していること。未インストールの場合は[クイックスタートガイド](../quickstart.md)を参照してください。
- モデルファイルのダウンロードのため Hugging Face にアクセスできること。

## 手順 1: モデルをデプロイする { #step-1-deploy-the-model }

TokenFlash は現在、判定 API を提供する 2 種類のデプロイをサポートしています。

### vLLM: テキスト生成モデルを転用する { #vllm-repurpose-a-text-generation-model }

vLLM `0.32.0` 以降は、通常の推論用ポートで System One の判定 API を利用できます。任意のテキスト生成モデルをいつも通り `vLLM` バックエンドでデプロイし、その後モデルのカテゴリーを **意思決定モデル** に変更します。TokenFlash はこのカテゴリーを基に、デプロイを判定サービスとして識別します。

1. `vLLM` バックエンド（バージョン `0.32.0` 以上）でテキスト生成モデルをデプロイします。[モデルデプロイ管理](../user-guide/model-deployment-management.md)を参照してください。
2. モデルを編集し、モデル設定で `Category` を **意思決定モデル** に設定します。

![モデルカテゴリー](../assets/using-models/using-decision-models/model-category.png)

### llama.cpp: Laya 判定 GGUF を提供する { #llamacpp-serve-a-laya-decision-gguf }

Laya 判定 GGUF ファイルは、汎用バックボーン（modern-bert、qwen、llama）の上に判定メタデータキーを保持しています。他の GGUF モデルと同じようにデプロイすると llama.cpp で提供されます。TokenFlash はデプロイ時に判定メタデータを検出し、モデルを自動的に `decision` カテゴリーに分類します。このキーがなければ、同じファイルはリランカーや埋め込みモデルと誤認されます。

![モデル一覧](../assets/using-models/using-decision-models/model-list.png)

どちらの方法でも、デプロイが起動すると **モデルのデプロイ** ページの `Category` 列に **意思決定モデル** と表示されます。カテゴリーは手動でも変更できます。値は保存前に検証され、無効なカテゴリーは拒否されます。

## 手順 2: 判定を依頼する { #step-2-ask-a-decision }

判定の依頼は UI でも API でも行えます。

### UI で行う { #via-the-ui }

1. **体験センター** > **意思決定モデル** に移動するか、**モデルのデプロイ** ページのモデル行にある **体験センターで開く** をクリックします。
2. モデルセレクターで意思決定モデルを選択します。リストに表示されるのは `decision` カテゴリーのモデルだけであり、モデルが判定の唯一のパラメーターです。
3. `State` エディターに判定の対象となる状況を入力します（チャットメッセージのサンプルが初期値で、プレーンテキストも構造化 JSON も入力できます）。**質問** エディターには質問を入力します（`choice` 質問が初期値で、`+ choice`、`+ score`、`+ noul` ボタンで追加できます）。
4. **実行** をクリック（または `Ctrl`/`Cmd` + `Enter` を押す）し、質問の種類に応じた回答を確認します。

エディターと回答カードの詳細は[体験センターの意思決定モデル](../user-guide/playground/decision.md)を参照してください。

### API で行う { #via-the-api }

`POST /v1/systemone` でモデルに state と questions を送ります（**API キー** ページで作成した API キーで認証します）。`model` フィールドは必須で、OpenAI 互換エンドポイントと同様に、デプロイ済みモデルの名前（またはモデルルート名）を指定します。

以下は `curl` を使ったスクリプトの例です。

```bash
export SERVER_URL=<your-server-url>
export TOKENFLASH_API_KEY=<your-api-key>
curl $SERVER_URL/v1/systemone \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
    -d '{
        "model": "qwen3-decision-8b",
        "state": {
            "messages": [
                { "role": "user", "content": "Write a 200-word poem in Hungarian." }
            ]
        },
        "questions": {
            "model_selection": {
                "type": "choice",
                "instructions": "Pick the model best suited.",
                "criteria": {
                    "qwen3-8b": "Strong multilingual generation.",
                    "llama3-8b": "Faster, weaker multilingual."
                }
            }
        }
    }' | jq
```

`<your-server-url>` を TokenFlash サーバーの URL に、`<your-api-key>` を **API キー** ページで作成した API キーに置き換えてください。

応答の例:

```json
{
  "model": "qwen3-decision-8b",
  "usage": {
    "input_tokens": 189,
    "output_tokens": 12
  },
  "answers": {
    "model_selection": {
      "type": "choice",
      "choice": "qwen3-8b",
      "confidence": 0.93,
      "probabilities": {
        "qwen3-8b": 0.93,
        "llama3-8b": 0.07
      }
    }
  }
}
```

`questions` の各エントリは質問 ID を質問定義に対応付けるもので、次の 3 種類が一般的です。質問への回答は同じ ID で `answers` に返ります。

| 型 | 意味 | `criteria` | 回答フィールド |
| --- | --- | --- | --- |
| `choice` | 選択肢から 1 つ選ぶ | 選択肢名 → 説明 | `choice`：選ばれた選択肢名 |
| `score` | 順序付きレベルで state を評価する | レベル説明の順序付きリスト | `score`：レベルのインデックス |
| `noul` | 二値（はい/いいえ）の質問 | `true` / `false` 両側の任意の説明 | `noul`：真偽値 |

TokenFlash は `model` フィールドから転送先を特定し、リクエスト本文の残りをそのまま判定エンジンに渡します。エンジンからの応答も変更せずに呼び出し元へ返します。API 仕様では質問の定義を拡張できるため、エンジンによっては追加のフィールドを指定できます。

## 次のステップ { #next-steps }

- デプロイ済みの意思決定モデルは、ルートの[判定サービスルーティング](../user-guide/model-route-management.md#decision-service-routing)ポリシーの判定サービスとして、リクエストごとにルートターゲットを評価できます。
- エンドポイントの完全なリファレンスは[推論 API](../integrations/inference-apis.md)を参照してください。
