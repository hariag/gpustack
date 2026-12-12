"""In-process HTTP envelope tests with explicitly fake auth/DB/transport."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from gpustack.api import workspace_browser_lab_router as lab
from gpustack.api.exceptions import ForbiddenException
from gpustack.api.workspace_worker_binding import (
    DedicatedLabBinding,
    DedicatedPilotPolicy,
)
from gpustack.schemas.principals import OrgRole, PrincipalType


async def run():
    counts = dict.fromkeys(("sessions", "auth", "routes", "bind", "transport"), 0)
    active_sessions = 0
    behavior = {"scope": 10}
    actor = SimpleNamespace(id=7, name="fake", kind=PrincipalType.USER)
    route = SimpleNamespace(id=99, owner_principal_id=20)
    marker = SimpleNamespace(cookie="a.b.c")

    @asynccontextmanager
    async def open_session():
        nonlocal active_sessions
        counts["sessions"] += 1
        active_sessions += 1
        try:

            async def exec_sql(_):
                return SimpleNamespace(
                    one_or_none=lambda: (
                        actor if not behavior.get("deactivated") else None
                    )
                )

            yield SimpleNamespace(exec=exec_sql)
        finally:
            active_sessions -= 1

    async def authenticate(request, cookie_token=None, session=None):
        counts["auth"] += 1
        assert (
            cookie_token == marker.cookie
            and session
            and not hasattr(request.state, "user")
        )
        return actor

    async def scope(**kw):
        if behavior.get("revoked"):
            raise ForbiddenException(message="synthetic revocation")
        return SimpleNamespace(
            current_principal_id=behavior["scope"],
            current_is_personal_scope=behavior.get("personal", False),
            org_role=None if behavior.get("platform_only") else OrgRole.MEMBER,
        )

    async def resolve(session, model):
        counts["routes"] += 1
        return route if model == "other/private-model" else None

    async def grant(**kw):
        if behavior.get("grant_gone"):
            raise ForbiddenException(message="synthetic grant revoked")
        assert kw["route"] is route
        return SimpleNamespace(route=route, operation=lab.OperationEnum.CHAT_COMPLETION)

    async def target(_session, decision):
        return SimpleNamespace(decision=decision, route_target_id=81, model_id=11)

    async def bind(_session, active, *, policy):
        counts["bind"] += 1
        return SimpleNamespace(
            active_target=active,
            model_instance_id=13,
            worker_id=12,
            worker_principal_id=14,
            cluster_id=15,
        )

    async def transport(attempt, prompt):
        assert active_sessions == 0
        counts["transport"] += 1
        assert attempt.expected_engine_model == "fixture-engine"
        assert attempt.target.active_target.decision.route.id == 99
        assert prompt == "plain fixture text"
        if behavior.get("revoke_on_transport"):
            behavior["revoked"] = True
        if behavior.get("grant_change"):
            behavior["grant_gone"] = True
        if behavior.get("deactivate_on_transport"):
            behavior["deactivated"] = True
        payload = {
            "id": "fixture",
            "object": "chat.completion",
            "model": "fixture-engine",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "synthetic answer"},
                }
            ],
            "usage": {"prompt_tokens": 8, "completion_tokens": 2, "total_tokens": 10},
        }
        if behavior.get("bad_usage"):
            payload["usage"]["total_tokens"] = 11
        return lab.ObservedWorkerReply(
            attempt.attempt_id,
            attempt.target,
            True,
            200,
            "application/json",
            json.dumps(payload).encode(),
        )

    with patch.multiple(
        lab,
        authenticate_request=authenticate,
        resolve_authenticated_workspace=scope,
        resolve_published_workspace_route=resolve,
        authorize_canonical_workspace_route=grant,
        select_workspace_local_target=target,
        bind_dedicated_workspace_worker=bind,
    ):
        policy = DedicatedPilotPolicy(True, DedicatedLabBinding(11, 12, 14, 15))
        item = lab.LabModel(
            10, "other/private-model", "Pilot model", "fixture-engine", policy
        )
        settings = lab.LabSettings(True, "https://lab.local", (item,))
        app = FastAPI(redirect_slashes=False)
        app.include_router(
            lab.create_workspace_browser_lab_router(
                open_session=open_session,
                transport=transport,
                settings=settings,
            )
        )
        off = FastAPI(redirect_slashes=False)
        off.include_router(
            lab.create_workspace_browser_lab_router(
                open_session=open_session,
                transport=transport,
            )
        )
        headers = [
            ("Sec-Fetch-Site", "same-origin"),
            ("Cookie", "gpustack_session=a.b.c"),
            ("Origin", "https://lab.local"),
            ("X-Organization-Id", "10"),
            ("Content-Type", "application/json"),
        ]
        body = json.dumps({"model": item.published_id, "prompt": "plain fixture text"})
        root = "/v2/workspace-playground-lab"
        total = 0
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="https://lab.local"
        ) as on:
            async with AsyncClient(
                transport=ASGITransport(app=off), base_url="https://lab.local"
            ) as disabled:

                async def check(
                    status,
                    *,
                    method="POST",
                    suffix="/chat",
                    h=headers,
                    data=body,
                    client=on,
                    preflight=False,
                ):
                    nonlocal total
                    previous = counts.copy()
                    res = await client.request(
                        method, root + suffix, headers=h, content=data
                    )
                    assert res.status_code == status, (
                        total + 1,
                        res.status_code,
                        res.text,
                    )
                    assert res.headers.get("cache-control") == "no-store"
                    assert "location" not in res.headers
                    if preflight:
                        assert previous == counts
                    elif status != 200:
                        assert "text" not in res.json()
                    total += 1
                    return res

                await check(404, client=disabled, preflight=True)
                await check(
                    404, client=disabled, method="GET", suffix="/models", preflight=True
                )
                await check(
                    403,
                    h=[
                        (k, "https://else.local" if k == "Origin" else v)
                        for k, v in headers
                    ],
                    preflight=True,
                )
                await check(
                    400, h=headers + [("Origin", "https://lab.local")], preflight=True
                )
                await check(
                    400, h=headers + [("X-Organization-Id", "20")], preflight=True
                )
                await check(
                    400,
                    h=[(k, v) for k, v in headers if k != "X-Organization-Id"],
                    preflight=True,
                )
                await check(
                    403, h=[(k, v) for k, v in headers if k != "Origin"], preflight=True
                )
                await check(
                    403,
                    h=[
                        (k, "same-site" if k == "Sec-Fetch-Site" else v)
                        for k, v in headers
                    ],
                    preflight=True,
                )
                await check(
                    401, h=headers + [("Authorization", "Bearer fake")], preflight=True
                )
                await check(401, h=headers + [("X-Api-Key", "fake")], preflight=True)
                await check(
                    400,
                    h=headers + [("Cookie", "gpustack_session=a.b.c")],
                    preflight=True,
                )
                await check(
                    401,
                    h=[
                        (k, v + "; gpustack_session=d.e.f" if k == "Cookie" else v)
                        for k, v in headers
                    ],
                    preflight=True,
                )
                await check(
                    401, h=[(k, v) for k, v in headers if k != "Cookie"], preflight=True
                )
                models = await check(
                    200,
                    method="GET",
                    suffix="/models",
                    h=[(k, v) for k, v in headers if k != "Origin"],
                    data="",
                )
                assert models.json() == {
                    "organization_id": 10,
                    "items": [{"id": item.published_id, "label": item.label}],
                }
                response = await check(200)
                assert response.json() == {
                    "organization_id": 10,
                    "model_id": item.published_id,
                    "text": "synthetic answer",
                    "usage": {"input_tokens": 8, "output_tokens": 2},
                }
                await check(
                    400,
                    data='{"model":"other/private-model","prompt":"a","prompt":"b"}',
                )
                await check(
                    400,
                    data='{"model":"other/private-model","prompt":"a","stream":false}',
                )
                await check(413, data="x" * 17000)
                await check(
                    404,
                    data=json.dumps(
                        {"model": "legacy/fallback", "prompt": "plain fixture text"}
                    ),
                )
                for flag in (
                    "personal",
                    "platform_only",
                    "revoke_on_transport",
                    "grant_change",
                    "deactivate_on_transport",
                    "bad_usage",
                ):
                    behavior[flag] = True
                    want = {"deactivate_on_transport": 401, "bad_usage": 503}.get(
                        flag, 403
                    )
                    await check(want)
                    for key in (flag, "revoked", "grant_gone", "deactivated"):
                        behavior.pop(key, None)

                previous = counts.copy()
                redirect = await on.get(
                    root + "/models/", headers=headers, follow_redirects=False
                )
                assert (
                    redirect.status_code == 404 and "location" not in redirect.headers
                )
                assert previous == counts
                total += 1
        assert active_sessions == 0
        print(
            f"{total} in-process browser-envelope fixtures passed; real auth/DB/browser/transport not tested"
        )


def test_browser_lab_envelope() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    test_browser_lab_envelope()
