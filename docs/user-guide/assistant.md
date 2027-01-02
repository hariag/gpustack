# TokenFlash Assistant { #assistant }

Open **TokenFlash Assistant** (小闪) at the lower right of the console. Use **Skills** to run a read-only check with live platform data. For an investigation or proposed change, select a model and start a conversation. Review each change on its confirmation card.

## Sessions, memory and skills { #sessions-memory-and-skills }

Select **Flash workspace** in the assistant header. The assistant shows your current role and workspace.

- **Skills** lists only the checks available to you. Choosing one sends the skill name, locale and optional preference revision or temporary flag. These checks use fixed platform endpoints and work without an inference model. Results are excluded from subsequent model history.
- **Session** shows message and attachment counts and the model context limit. Messages, drafts and attachments stay in the current tab's memory. Explicitly opening the conversation in a new tab transfers it once after the receiving tab verifies the same login, workspace and role. Ordinary conversations clear after 30 minutes of assistant inactivity. Closing a browser tab also discards its in-memory conversation.
- **Private session** starts with an empty conversation, omits automatic page context, ignores saved preferences, disables transfer and clears on minimize. The selected model can still receive messages, manually attached material and authorized tool results.
- **Memory** is opt-in. Save a response format, language and up to three favorite skills for 1, 7 or 30 days. The assistant never copies a transcript, file, arbitrary instructions or credentials into this store. Pause without extending expiry, resume or forget the saved settings. Response preferences apply to local deployments and read-only checks. Provider models and restricted turns do not receive them. Device-local model and message-limit settings remain separate.
- **Access** explains the current role. Use an individual account for every person. Two logins with the same account, workspace and role share saved preferences. Anyone using an unlocked browser with the same login can see its current chat. Sign out before handing over a shared workstation.

**Clear this chat** clears drafts, attachments, retries and local cards. **Clear matching tabs** also asks other tabs with the same login, workspace and role in the same browser profile to clear. It relies on browser storage notifications. Neither action cancels submitted operations, erases audit or usage records, or deletes records retained by model providers. The assistant service retains only short-lived tool-domain routing hints for up to 15 minutes in memory, scoped to each conversation. Clearing an active conversation also requests deletion of these hints.

### How do I forget saved preferences? { #forget-preferences }

Open **Flash workspace → Memory → Forget preferences** and confirm removal. This affects your current account, workspace and role. Clear the chat separately if you also want to discard the current conversation.

### How do I start a temporary chat? { #temporary-chat }

Choose **Session → Private session** and confirm that the draft and current chat can be discarded. Close the panel when finished. To avoid losing work, review pending changes before switching.

## Choose and Test an Assistant Model { #supported-models }

1. Open **Assistant settings** and select the model that will answer your questions. You can also switch models below the message box.
2. Click **Test tool calling**. TokenFlash asks the model for a `get_resources` call and validates the reply without executing the tool. If the test fails, check connectivity and tool-calling support or choose another model.
3. Save your settings and ask “Where do I find the model catalog?”

If the list is empty, check that you have access to one of these options.

- A running LLM with at least one ready replica and a visible, dedicated route created for that deployment. The route must have one active target and no model name override.
- An LLM configured on a supported [Model Provider](model-provider-management.md), such as Claude, Gemini, or OpenAI. Check [what the provider receives](#permissions-and-multi-tenancy) before using an external service.

!!! note

    - Organization owners and platform administrators outside personal workspaces may select a Model Provider directly. Members and personal workspaces can use visible deployed LLMs.
    - A model-restricted API key (`allowed_model_names` set) cannot invoke a Model Provider directly.
    - Provider connections honor `TOKENFLASH_PROVIDER_TEST_EGRESS_ALLOWLIST`. See [Environment Variables](../environment-variables.md#authentication-security).

## Try a Deployment, Diagnosis, or Benchmark { #capabilities-and-modes }

The examples below require an organization owner or platform administrator outside a personal workspace. For a personal check, open **Skills** and review your permissions or usage.

By default, `auto` selects tools from your message and the current page. Try these examples with your own cluster and model names. If the Assistant asks for a preference, select an answer or type your own.

| Task | Example prompt |
| --- | --- |
| Deploy (`deploy`) | “Find Qwen3-8B in the [Model Catalog](model-catalog.md). Can I run one replica on a single GPU in cluster lab? Show the backend, memory estimate and proposed placement.” |
| Diagnose (`troubleshoot`) | “This instance failed after a restart. Compare its current and previous startup logs. Which error explains the failure and what is the smallest change I can try?” |
| Benchmark (`optimize`) | “Plan a baseline for this model with concurrency 4, 512 input tokens and 128 output tokens. After the run, compare p95 time to first token and output tokens per second with the previous run under the same load.” |

During a reply, adjacent tool calls share one progress line. Expand it to see the result and tool name for each step. Log reads identify the instance and serving attempt when available. Unresolved errors appear on the progress line. After a successful retry, expand the group to see the retry count and initial error.

## Context, Mentions, and Attachments { #context-mentions-and-attachments }

Owners and platform administrators can open a relevant deployment, instance, worker, benchmark or Playground page before asking a question. Type `/` to mention up to **3** authorized resources per request. Members and personal workspaces can reference catalog entries. Resource and log lookups require operator permissions. Text files and links can be added to a message.

With a vision-capable model, each user message accepts up to **4** images (`png`, `jpeg`, `webp` or `gif`). Each base64 data URI can contain up to **2,800,000 characters**. The combined limit is **11,200,000 characters** across all image data URIs in the request, including messages outside the active context window.

Both `/v2/assistant/chat` and `/v2/assistant/chat/stream` accept up to **100 messages** and a request body of at most **32 MiB**.

## Review and Apply a Proposal { #confirmation-cards-and-safety }

A chat reply can propose a deployment, update, scale, restart, deletion, rollback or benchmark. Typing “yes” in chat does not submit the change.

1. **Review the card.** Check the organization, target, configuration changes and possible service interruption. A placement preview estimates memory use and GPU placement without reserving resources. Benchmarks send real requests and can slow down live traffic.
2. **Revise the proposal.** On editable cards, change the proposed JSON and select **Apply and check** to recheck resources and compatibility. This updates the preview only. If a field is locked or the model has changed, ask for a new proposal.
3. **Confirm on the card.** Review the final diff and any Prefill/Decode (PD) launch plan before submitting. Saving launch settings may leave existing instances on the old configuration. Choose **Save and restart** when available only if you can tolerate an interruption.
4. **Verify the outcome.** Check startup logs and readiness for every replica or PD role, then send a small inference request in Playground. For a benchmark, wait for completion and compare equivalent workloads. If submission times out, inspect the resource before retrying.

## Permissions and Data Sharing { #permissions-and-multi-tenancy }

The server derives the caller's identity, workspace and grants from the authenticated request. It checks them when loading a workspace, running a skill, constructing and dispatching model tools and submitting an operation. A change in login, organization, role or cluster grants invalidates the previous workspace stamp. The server checks the stamp on the next request. While open, the assistant refreshes on focus and about every 30 seconds. On detecting a change it clears the conversation and draft.

| Role | What the Assistant Can Do |
| --- | --- |
| **Organization Member or non-admin personal workspace** | Five checks cover permissions, visible models, personal usage, media and billing. Chat can search documentation and the catalog. No infrastructure lookups, service logs, provider selection or change proposals. |
| **Organization Owner** | Nineteen checks include organization usage, billing, compute and services. Owners can investigate authorized resources in their own organization and prepare deployment, model-change, rollback and benchmark proposals. |
| **Platform Administrator, all workspaces** | Twenty checks include platform health. Model tools can query configured platform logs and inspect allowlisted source snippets. Personal memory remains private to its owner. |
| **Platform Administrator, organization selected** | Seventeen checks. Platform diagnostics, aggregate usage and billing summaries are withheld. Operations are scoped to the selected organization and its authorized resources. |
| **Platform Administrator, personal workspace** | Four checks cover permissions, visible models, personal usage and media. Billing summaries, operational diagnostics and change proposals are disabled. |

!!! warning "What the selected model receives"

    A provider model may receive messages, recent history, attachments, page context, mentions and authorized tool results, including diagnostic data. Tool calls within model chat can send information before you confirm an operation. Dedicated skill checks do not use the model.

    TokenFlash masks some recognizable secrets in diagnostic output and configuration defaults. Other sensitive information can remain. Remove credentials and private data before sending anything, and choose a model approved for the data involved.

### Can multiple people share an assistant login? { #multiple-users-and-roles }

Give each person a separate account. An open page still displays the conversation to the next person at the keyboard. After an owner becomes a member, the server rejects requests with the old scope. Reload the workspace to see the five member checks.

### Can administrators see billing in a personal workspace? { #personal-workspace-billing }

No. The assistant withholds billing in both personal and organization views for a platform administrator because the underlying summary can include other workspaces. In the platform view the bill covers the platform. Organization owners see their organization’s bill. Members see their own bill in the current space.

## External AI Agents { #external-ai-agents }

If you want to connect external coding or operations agents (such as Claude Code, Cursor, or OpenClaw) directly to TokenFlash without using the built-in Web UI Assistant, see:

- [MCP Server](../integrations/mcp-server.md) for TokenFlash's read-only Streamable HTTP `/mcp` endpoint.
- Use [Agent Skills](../integrations/agent-skills.md#one-prompt-bootstrap) to connect an external agent through `/llms.txt` and read or install `tokenflash-model-management`.

## Advanced API Reference { #api-endpoints }

The browser first requests `GET /v2/assistant/workspace` using its authenticated session and the active organization header. Include the returned `scope` as `X-TokenFlash-Assistant-Scope` on subsequent assistant requests and assistant confirmation writes. Both chat endpoints also require the same `workspace_scope` in the body for browser sessions. A scope stamp is a freshness check. It grants no permissions. On a workspace conflict, discard the old conversation and reload the workspace. On a preference revision conflict, read the current settings before editing again.

Programmatic model clients may use an API key with management scope for model endpoints. Deployed model access also needs inference scope. Keys do not inherit personal preferences or browser-only skills. The separate MCP integration uses its own authorized read-only tool list.

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/v2/assistant/workspace` | Return the current scope, role, space, check list and proposal capability. |
| `GET`, `PUT`, `DELETE` | `/v2/assistant/memory` | Read or change the caller's preferences. Send the current revision on update, or as a query parameter for deletion. New preferences require a retention period. |
| `POST` | `/v2/assistant/inspect` | Run one authorized read-only check without model inference, messages or attachments. |
| `DELETE` | `/v2/assistant/conversations/{conversation_id}` | Discard the current login's routing hints for this conversation. |
| `GET` | `/v2/assistant/models` | List available deployed LLMs and eligible Model Provider LLMs for the caller. |
| `GET` | `/v2/assistant/mentions` | Search mentionable deployments, workers, and catalog entries (optional `q` query parameter). |
| `POST` | `/v2/assistant/test` | Validate connectivity and a tool call without executing the tool. Returns `204 No Content` on success. |
| `POST` | `/v2/assistant/chat` | Send a non-streaming conversation turn and receive the message, sources, questions, and any prepared action cards. |
| `POST` | `/v2/assistant/chat/stream` | Send a streaming conversation turn over Server-Sent Events (`text/event-stream`), emitting incremental `text`, tool progress, `done`, and `error` events. |

Key request controls on `/v2/assistant/chat` and `/v2/assistant/chat/stream`:

- `selection`: Target model (`{"source": "deployment", "model_id": <id>, "model": "<route-name>"}` or `{"source": "provider", "provider_id": <id>, "model": "<model-name>"}`).
- `mode`: Optional routing mode (`auto`, `deploy`, `troubleshoot`, or `optimize`).
- `locale`: Optional reply language hint (for example `en-US`, `zh-CN`, `ja-JP`, `ko-KR`).
- `context_messages`: Number of recent messages kept in the conversation window (default `10`, range `1`–`100`).
- `max_tool_rounds`: Maximum tool-calling iterations per turn (default `30`, range `1`–`50`).
