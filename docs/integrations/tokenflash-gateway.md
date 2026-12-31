# TokenFlash Gateway tools

## Install and upgrade

Deploy the matching web UI and apply database migration `a32d619be702` with the normal server migration command. Back up the database first. The migration adds tables for grants, MCP clients, events and versioned gateway policy. Keep the upgraded database and server version together on rollback.

Serve the console and the published endpoint over HTTPS. Configure the reverse proxy to replace incoming forwarding headers and trust only that proxy at the server. Preserve the original Host and scheme. Never log Authorization headers, request bodies or client provisioning responses. Set `TOKENFLASH_MCP_ORIGIN` to the externally visible HTTPS origin, without a path. Keep bearer tokens out of URL parameters. Distribute private CA certificates to the intended client trust stores.

Set `TOKENFLASH_MCP_RESTRICTED` to a comma-separated list of service slugs that must remain unavailable in this installation. Restart after changing either environment variable. There is no automatic fallback to an arbitrary URL or third-party proxy.

## Enroll a workspace

1. Sign in with a console session and select a workspace. A platform administrator with no organization selected operates in the administrator's personal workspace. Check the workspace and user before granting access.
2. Under **MCP → Connections**, choose a reviewed tool, enable it, and select individual members. External access is a separate permission. Catalog-only entries have provider documentation and onboarding guidance, with no execution path.
3. Test the read-only operation. For example, select the inventory tool and enter `1200 80`. The result is 15 days. The six local adapters run on the server with no public network requirement. Offline mode says nothing about the location of the model selected for a subsequent chat. Review the result and the selected model before sending it.
4. For a personal client, allow external access and issue a separate token for each installation. Limit the selection to the needed tools. The lifetime is 1 to 30 days. Copy the token once, store it in the client secret store or environment, then use that client's generated configuration. This credential grants MCP access only. Model API access is configured separately.
5. Verify discovery, call a sample, inspect the receipt, and revoke the client. Existing client bindings are pinned to tool revisions. Re-enabling a tool after an authorization change requires issuing a new client credential.

The public MCP endpoint is `POST /v2/gateway/published/{profile_id}/mcp` using Streamable HTTP with JSON replies. The path is issued by the server. Only the dedicated Bearer credential is accepted. Do not send browser cookies, API keys, organization overrides or query strings. The configuration examples cover [Codex](https://developers.openai.com/codex/mcp/), [Claude Code](https://code.claude.com/docs/en/mcp), [Hermes Agent](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp/) and [WorkBuddy](https://open.workbuddy.cn/docs/connector).

## Scope and operations

- The service catalog is static metadata. Only reviewed adapters can be enabled. Remote search is restricted to the fixed documentation services configured in the transport. Restrict egress in the deployment network as well. The local calculations use bounded decimal input. The NVIDIA library contains reference guides and pointers to upstream material. Opening linked documents, pulling images, training, and inference have their own network and authorization requirements.
- The console, assistant and chat playground use authenticated calls with a caller-selected tool, input review, and explicit confirmation. Loading a result does not submit it to a model. Sending references through the built-in assistant disables its built-in toolset for the restricted conversation. The playground can also request a model suggestion, with approval required before dispatch.
- The gateway stores client token digests and receipt metadata. Receipts omit invocation text and tool output. Messages intentionally sent to a model or saved in chat are subject to the existing chat and inference data policies.
- Plugin settings apply platform-wide. Preview a change before publishing. For a rollback select a historical revision and publish it as a new version. Keep global policies separate from workspace tool grants. Baseline authorization, membership checks and adapter restrictions remain active regardless of optional policies.
- The inference policies cover the server's chat completions, completions, Responses and Messages routes. They do not inspect arbitrary attachments, image contents, direct worker traffic, or independently operated third-party clients.

## Verification

In an isolated development environment with the server's test dependencies installed, run the following command. No live provider credentials are required.

```sh
python -m pytest tests/gateway/test_mcp_transport.py tests/gateway/test_public_search.py tests/gateway/test_tf_permissions.py tests/gateway/test_tf_offline.py tests/gateway/test_tf_inference.py tests/routes/test_published_mcp.py -q
```

Before exposing a deployment, verify that an unauthenticated request is refused, a nonmember cannot use a grant, a stale grant stops working, and a revoked token fails immediately. Run the same local examples with public egress disabled. Test the remote documentation services separately using public technical terms.
