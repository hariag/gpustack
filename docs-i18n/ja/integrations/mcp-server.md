---
translation_status: translated
---

# MCP サーバー { #mcp-server }

TokenFlash は、Streamable HTTP 上の `/mcp` で、組み込みのステートレスかつ**読み取り専用**の [Model Context Protocol（MCP）](https://modelcontextprotocol.io/) サーバーを公開しています。外部 AI エージェントや IDE クライアントは `/mcp` に接続することで、組み込みの[アシスタント](../user-guide/assistant.md)とは独立して、クラスターリソースの確認、スタンドアロンまたはプリフィル/デコード（PD）デプロイの計画、設定差分のプレビュー、ログ・メトリクス・リクエストトレースの分析、および TokenFlash 同梱ドキュメントの検索を行えます。

## 概要 { #overview }

- **エンドポイント**：`<tokenflash-server-url>/mcp`
- **トランスポート**：Streamable HTTP（`stateless=True`、JSON レスポンス）
- **読み取り専用のアクセス** — `/mcp` のすべてのツールに `readOnlyHint: true` と `destructiveHint: false` が設定されており、リソースは変更できません。表中の「外部参照」が付いた 10 個のツールは `openWorldHint: true` を返します。デプロイの評価では Hugging Face や ModelScope のモデルメタデータを、診断では設定済みの Prometheus、Loki、Tempo などを参照する場合があります。ほかのツールは `openWorldHint: false` を返します。これらの属性は動作を示すもので、権限を付与するものではありません。承認済みの変更を適用するには、別途権限を持つアカウントで REST API を呼び出します。[エージェントスキル](agent-skills.md)を参照してください。
- **動的な権限フィルタリング**：`tools/list` は、呼び出し元のロールとアクティブな組織に対して認可されたツールのみを公開します。

## 認証とテナントスコープ { #authentication-and-tenant-scope }

`/mcp` へのすべてのリクエストは、MCP トランスポートに入る前に認証されます。

- **対応する認証情報**：
  - `Authorization: Bearer <api-key>`（推奨）
  - `X-API-Key: <api-key>`
  - HTTP Basic 認証、または有効な Web UI セッション Cookie
- **必要な API キースコープ**：`management` または `*`。`inference` 専用キーは拒否されます。通常のワーカーおよびシステムアカウントは `/mcp` にアクセスできません。従来の HTTP Basic 認証で使うプラットフォームのサーバートークンは例外です。外部エージェントにはスコープを限定した API キーを使用してください。詳細は[API キー管理](../user-guide/api-key-management.md)を参照してください。
- **組織の選択**：
  - 組織スコープの API キーは、紐付けられた組織内で自動的に実行されます。
  - 固定の組織を持たないプラットフォーム管理者キーは、`X-Organization-Id: <org-id>` リクエストヘッダーを指定することで特定の組織を対象にできます。

## トランスポートセキュリティ（Host と Origin） { #transport-security-host-and-origin }

TokenFlash は、DNS リバインディングやクロスオリジン悪用を防ぐため、`/mcp` リクエストの `Host` ヘッダーと `Origin` ヘッダーを検証します。

- **Host 検証**：`--trusted-hosts` が未設定（デフォルト `*`）の場合、ネイティブ MCP クライアントは任意のホストで接続できます。`--trusted-hosts`（または `--server-external-url`）が設定されている場合、リクエストの `Host` ヘッダーは設定された信頼済みホストのいずれかに一致する必要があります。
- **ブラウザーの `Origin` 検証**：非ブラウザーのネイティブクライアントは `Origin` ヘッダーを送信しないため、そのまま動作します。ブラウザーベースの MCP クライアントが送信する `Origin` ヘッダーは、以下のいずれかに一致する必要があります。
  - `--trusted-hosts` から導出されたホスト（HTTP または HTTPS）
  - `--trusted-hosts` が `*` の場合のループバック HTTP オリジン（`http://localhost`、`http://127.0.0.1`、`http://[::1]`、任意のポート）
  - `--server-external-url` のオリジン
  - `--enable-cors` が有効な場合の `--allow-origins` 内の非ワイルドカードエントリー

これらのフラグの詳細は、[CLI リファレンス：起動](../cli-reference/start.md#server-options)を参照してください。

## クライアント設定 { #client-configuration }

`https://tokenflash.example.com` をご利用の TokenFlash サーバー URL に、`tokenflash_...` を `management`（または `*`）スコープの API キーに置き換えてください。

### Claude Code { #claude-code }

Claude Code CLI を使用して、TokenFlash を Streamable HTTP MCP サーバーとして登録します。

```bash
claude mcp add --transport http tokenflash https://tokenflash.example.com/mcp \
  --header "Authorization: Bearer tokenflash_your_management_api_key"
```

固定の組織を持たないプラットフォーム管理者キーを使用し、セッションを特定の組織に限定する場合は、`--header "X-Organization-Id: <org-id>"` を追加してください。

### Codex { #codex }

Codex CLI を使用して、TokenFlash を Streamable HTTP MCP サーバーとして登録します（API キーを保持する環境変数の**名前**を指定します）。

```bash
export TOKENFLASH_API_KEY="tokenflash_your_management_api_key"
codex mcp add tokenflash \
  --url https://tokenflash.example.com/mcp \
  --bearer-token-env-var TOKENFLASH_API_KEY
```

または、`~/.codex/config.toml`（プロジェクト単位の場合は `.codex/config.toml`）にサーバーを直接追加します。

```toml
[mcp_servers.tokenflash]
url = "https://tokenflash.example.com/mcp"
bearer_token_env_var = "TOKENFLASH_API_KEY"
```

固定の組織を持たないプラットフォーム管理者キーを特定の組織に限定するには、`[mcp_servers.tokenflash]` の下に `http_headers = { "X-Organization-Id" = "<org-id>" }` を追加してください。

### Antigravity { #antigravity }

`~/.gemini/config/mcp_config.json`（ワークスペース単位の場合は `.agents/mcp_config.json`、または UI の **MCP サーバー** > **Manage MCP サーバー** > **View raw config** や CLI の `/mcp` から設定ファイルを開いて）に TokenFlash を追加します。

```json
{
  "mcpServers": {
    "tokenflash": {
      "serverUrl": "https://tokenflash.example.com/mcp",
      "headers": {
        "Authorization": "Bearer tokenflash_your_management_api_key"
      }
    }
  }
}
```

固定の組織を持たないプラットフォーム管理者キーを使用し、セッションを特定の組織に限定する場合は、`headers` に `"X-Organization-Id": "<org-id>"` を追加してください。

### 汎用 Streamable HTTP MCP クライアント（Cursor、VS Code など） { #generic-streamable-http-mcp-clients-cursor-vs-code-etc }

```json
{
  "mcpServers": {
    "tokenflash": {
      "type": "http",
      "url": "https://tokenflash.example.com/mcp",
      "headers": {
        "Authorization": "Bearer tokenflash_your_management_api_key"
      }
    }
  }
}
```

### `curl` による接続確認 { #verify-connectivity-with-curl }

Streamable HTTP 経由で認証をテストし、認可されたツール一覧を直接取得できます。

```bash
curl -sS https://tokenflash.example.com/mcp \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

## 利用可能なツール { #available-tools }

`/mcp` は、TokenFlash のアシスタントツールセットから抽出された **30** 個の読み取り専用ツールを公開します。Web UI 専用の対話型ツール（`ask_user_questions`、`propose_deployment`、`propose_benchmark`、`enable_capabilities`）は `/mcp` からは除外されています。

### ドキュメントと設定 { #documentation-and-configuration }

| ツール | 必要なロール | 説明 |
| --- | --- | --- |
| `search_docs` | 認証済みユーザー全般 | TokenFlash 同梱のオフラインドキュメント（`/help/`）を検索します。 |
| `read_doc` | 認証済みユーザー全般 | 場所または `/help/` URL を指定してオフラインドキュメントのセクションを読み取ります（1 回の呼び出しあたり最大 6,144 バイト）。 |
| `lookup_runtime_config` | 認証済みユーザー全般 | インストール済みパッケージから静的なランタイム設定フィールド、環境変数、CLI フラグ定義を参照します（シークレットのデフォルト値はマスクされ、稼働中サーバーのシークレットは公開しません）。 |
| `get_deployment_guide` | 認証済みユーザー全般 | トピック別（`standard_deploy`、`pd_disaggregation`、`compatibility_rules`、`backend_parameters`）に組み込みのデプロイプレイブックを読み取ります。 |

### クラスター・リソース・カタログの探索 { #cluster-resource-and-catalog-discovery }

| ツール | 必要なロール | 説明 |
| --- | --- | --- |
| `get_resources` | 認証済みユーザー全般 | 閲覧可能なクラスター、ワーカー、GPU とメモリおよび割り当て詳細を一覧表示します。 |
| `inspect_cluster_context` | 認証済みユーザー全般 | デプロイ可能なクラスター、GPU、バックエンドバージョン、および任意のモデルまたは PD コンテキストを 1 回の呼び出しでまとめて取得します。組織メンバーはカタログを検索し、閲覧可能なクラスターを指定できます。デプロイ可能なクラスターとモデルファイルは返されません。閲覧可能なリソースの確認には `get_resources` を使用してください。 |
| `get_deployments` | 組織オーナー / プラットフォーム管理者 | デプロイ済みモデルとインスタンスの状態を読み取ります。 |
| `get_model_config` | 組織オーナー / プラットフォーム管理者 | モデルデプロイメントの編集可能な設定を読み取ります。 |
| `search_catalog` | 認証済みユーザー全般 | モデル名、タスク/機能キーワード、またはカテゴリーでモデルカタログを検索・閲覧します。 |
| `get_catalog_specs` | 認証済みユーザー全般 | ID を指定してモデルカタログエントリーのデプロイ可能スペックを読み取ります。 |
| `get_inference_backends` | 認証済みユーザー全般 | 利用可能な推論バックエンドとバージョンを一覧表示します。 |
| `resolve_pd_modes` | 認証済みユーザー全般 | クラスターとバックエンドに対してサポートされているプリフィル/デコード分離モードとルーターを確認します。 |
| `get_cluster_topology` | 認証済みユーザー全般 | アクティブなクラスターのトポロジー階層とギャザードメインを読み取ります。 |
| `get_cache_services` | 組織オーナー / プラットフォーム管理者 | 共有 KV キャッシュサービスを一覧表示します。 |
| `get_model_files` | 組織オーナー / プラットフォーム管理者 | キャッシュ済みモデルファイルとその配置場所を一覧表示します。 |

### デプロイ・変更・ベンチマークの計画 { #deployment-change-and-benchmark-planning }

`/mcp` 上のすべての計画ツールはステートレスな読み取り専用モードで動作し、書き込みを実行せずに配置評価、差分計算、パラメーター検証を行います。

| ツール | 必要なロール | 説明 |
| --- | --- | --- |
| `plan_deployment` | 組織オーナー / プラットフォーム管理者 | **外部参照** · スタンドアロンまたは PD デプロイメントを計画・評価し、候補スペックと静的配置プレビューを返します。 |
| `evaluate_deployment` | 組織オーナー / プラットフォーム管理者 | **外部参照** · 対象クラスター上でデプロイ構成の静的互換性およびリソース評価を実行します。 |
| `propose_model_change` | 組織オーナー / プラットフォーム管理者 | **外部参照** · モデルの更新（`config`）、スケーリング（`replicas`）、再起動、削除、またはリビジョンロールバック（`revision`）の実行前に、パラメーターの差分と配置の見込みを確認します。 |
| `get_benchmarks` | 組織オーナー / プラットフォーム管理者 | **外部参照** · ベンチマークを一覧表示するか、実行詳細を確認するか、ベースラインと比較します。 |
| `plan_benchmark` | 組織オーナー / プラットフォーム管理者 | 準備完了の LLM に対するベンチマーク計画を検証するか、ワークロードパラメーターが省略されている場合は条件確認用の質問を返します。 |

### 診断・メトリクス・リクエストトレース { #diagnostics-metrics-and-request-tracing }

| ツール | 必要なロール | 説明 |
| --- | --- | --- |
| `inspect_model_diagnostics` | 組織オーナー / プラットフォーム管理者 | **外部参照** · モデルの状態、インスタンス概要、配置、ログの抜粋、検出された障害パターン、および利用可能なメトリクスを集約します。 |
| `inspect_model_instance` | 組織オーナー / プラットフォーム管理者 | 単一のモデルインスタンス、その配置、親モデル、および直近のログを確認します。 |
| `get_model_instance_logs` | 組織オーナー / プラットフォーム管理者 | モデルインスタンスのログの一部を読み取ります（キーワードまたは再起動試行による絞り込みが可能）。 |
| `get_resource_metrics` | 認証済みユーザー全般 | **外部参照** · ワーカーまたは GPU デバイスの過去のハードウェアメトリクスを要約します。 |
| `get_model_metrics` | 組織オーナー / プラットフォーム管理者 | **外部参照** · モデルの過去の推論ランタイムメトリクス（TTFT、TPOT、レイテンシーパーセンタイル、キュー深度、KV キャッシュ、プリエンプション、プレフィックスキャッシュ）を要約します。 |
| `lookup_request_traces` | 組織オーナー / プラットフォーム管理者 | **外部参照** · リクエスト ID の完全一致、時間範囲（既定は `24h`）、入口の `instance_id`、`http_status` または `min_duration_ms` で、プラットフォームリクエストのサンプルを最大 10 件取得します。最終結果は詳細で確認します。 |
| `inspect_request_trace` | 組織オーナー / プラットフォーム管理者 | **外部参照** · `trace_id`、`request_id`、または Request Tracing URL から単一のリクエストトレースを確認し、ゲートウェイ、プロキシ、PD ルーター、キュー、プリフィル、デコードの各レイテンシー内訳を解析します。 |

インスタンスログを読み取る 3 つのツールでは、`log_round` に `auto`（デフォルト）、`current`、`previous` を指定できます。

### プラットフォーム管理 { #platform-administration }

| ツール | 必要なロール | 説明 |
| --- | --- | --- |
| `inspect_system_health` | プラットフォーム管理者 | コントロールプレーンの健全性（データベースプローブのレイテンシー、Event Bus キューの飽和度、異常なワーカーおよびモデルインスタンス、ログ/トレース機能の設定状態）を確認します。 |
| `query_system_logs` | プラットフォーム管理者 | **外部参照** · `TOKENFLASH_LOG_QUERY_URL` が設定されている場合に、エクスポート済みプラットフォームログ（`tokenflash.server`、`tokenflash.worker`、`higress`、`tokenflash.engine`）を構造化フィルターで検索します。詳細は[可観測性](../user-guide/observability.md#system-health-and-exported-log-queries)を参照してください。 |
| `inspect_tokenflash_source` | プラットフォーム管理者 | トレースバックの箇所を特定するため、場所、エラーテキスト、またはキーワードで許可リスト内の TokenFlash パッケージソースからコードの一部を参照します。任意のホストファイルへのアクセスは許可されません。 |

## 関連ドキュメント { #related-documentation }

- [エージェントスキルの接続プロンプト](agent-skills.md#one-prompt-bootstrap)を使い、`/llms.txt` から `/mcp` を見つけ、同梱スキルを参照またはインストールします。
- [アシスタント](../user-guide/assistant.md) — 対話型の確認カードを備えた組み込み Web UI アシスタントを使用します。
- [可観測性](../user-guide/observability.md) — 診断ツールを支える Prometheus、Tempo、Loki（`TOKENFLASH_LOG_QUERY_URL`）を設定します。
