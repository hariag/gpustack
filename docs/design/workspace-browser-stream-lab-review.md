# Workspace browser stream lab

This is a separate, default-off experiment. Do not register the lab router in the default or enterprise application. The existing buffered lab route and the production inference gateway are unchanged.

## Gates

- The OSS organization workbench and workspace playground lab must already be enabled and the browser must hold a currently qualified organization session. The frontend requests the stream route only with the additional `ENABLE_OSS_WORKSPACE_PLAYGROUND_STREAM=true` build flag. Without the new flag, the original buffered path is used; a failed streaming request never falls back to it.
- The test backend must explicitly set `LabSettings.streaming_enabled=True` and inject a trusted worker transport already bound to the exact admitted attempt. Require the configured same origin, a signed session, an explicit organization and an approved model. Check the same canonical organization, route and worker using a short fresh database session before each output and before completion.
- Report a tentative answer only. Accept success only after a valid final usage record and clean HTTP EOF. Clears must occur on decode or transport failure, cancellation, scope change, and unmount. New events after authorization is lost are not released. Already-delivered bytes cannot be recalled. The preview does not persist usage, charge, or prove a delivered billing receipt.

## Review

Exercise the real page with a shared model and distinct organization Owner and consumer accounts. Stop the test worker after the first visible text, commit revocation in a separate management request, then release the test hold. Require no later event or completed receipt; the partial browser result disappears and the request is not replayed. Include an unchanged-share control where first text displays before clean completion, and negative checks for disabled flags, wrong scope, bad provenance, broken HTTP framing, and browser cancellation. Treat ASGI send and network receipt as different observations.
