import asyncio
import copy
import hashlib
from typing import Any, Dict, List, Optional, Tuple

import pytest
from aiohttp import web
from kubernetes_asyncio.client.rest import ApiException

from gpustack.gateway.client import WasmPlugin
from gpustack.gateway.labels_annotations import managed_labels
from gpustack.gateway.plugin_refresh import (
    HttpPluginTarget,
    _RefreshPolicy,
    _UrlRefreshState,
    _apply_sha256_once,
    _handle_probe_outcome,
    probe_http_plugin_sha256,
)


class FakeExtensionsApi:
    """In-memory ExtensionsHigressIoV1Api supporting resourceVersion 409 conflicts."""

    def __init__(self, initial: Optional[List[Dict[str, Any]]] = None):
        self.objects: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.edit_calls: List[str] = []
        self.edit_sha256_history: List[Tuple[str, Optional[str]]] = []
        self.conflict_once: set[str] = set()
        self._rv = 1
        for obj in initial or []:
            meta = obj.setdefault("metadata", {})
            meta.setdefault("resourceVersion", str(self._next_rv()))
            self.objects[(meta["namespace"], meta["name"])] = copy.deepcopy(obj)

    def _next_rv(self) -> int:
        rv = self._rv
        self._rv += 1
        return rv

    def add_cr(self, obj: Dict[str, Any]) -> None:
        meta = obj.setdefault("metadata", {})
        meta.setdefault("resourceVersion", str(self._next_rv()))
        self.objects[(meta["namespace"], meta["name"])] = copy.deepcopy(obj)

    async def list_wasmplugins(
        self, namespace: str, label_selector: Optional[str] = None
    ) -> Dict[str, Any]:
        return {
            "items": [
                copy.deepcopy(obj)
                for (ns, _), obj in self.objects.items()
                if ns == namespace
            ]
        }

    async def get_wasmplugin(self, namespace: str, name: str) -> Dict[str, Any]:
        obj = self.objects.get((namespace, name))
        if obj is None:
            raise ApiException(status=404, reason="Not Found")
        return copy.deepcopy(obj)

    async def create_wasmplugin(
        self, namespace: str, body: WasmPlugin
    ) -> Dict[str, Any]:
        payload = body.model_dump(by_alias=True, exclude_none=True)
        payload.setdefault("metadata", {})["resourceVersion"] = str(self._next_rv())
        self.objects[(namespace, payload["metadata"]["name"])] = copy.deepcopy(payload)
        return copy.deepcopy(payload)

    async def edit_wasmplugin(
        self, namespace: str, name: str, body: WasmPlugin
    ) -> Dict[str, Any]:
        self.edit_calls.append(name)
        if name in self.conflict_once:
            self.conflict_once.remove(name)
            raise ApiException(status=409, reason="Conflict")
        payload = body.model_dump(by_alias=True, exclude_none=True)
        payload.setdefault("metadata", {})["resourceVersion"] = str(self._next_rv())
        self.edit_sha256_history.append((name, payload.get("spec", {}).get("sha256")))
        self.objects[(namespace, name)] = copy.deepcopy(payload)
        return copy.deepcopy(payload)


def _cr_dict(
    name: str,
    url: str,
    *,
    sha256: Optional[str] = None,
    managed: bool = True,
    namespace: str = "higress-system",
) -> Dict[str, Any]:
    spec: Dict[str, Any] = {
        "url": url,
        "phase": "UNSPECIFIED_PHASE",
        "priority": 400,
        "failStrategy": "FAIL_OPEN",
        "defaultConfigDisable": False,
        "defaultConfig": {},
    }
    if sha256 is not None:
        spec["sha256"] = sha256
    return {
        "apiVersion": "extensions.higress.io/v1alpha1",
        "kind": "WasmPlugin",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": dict(managed_labels) if managed else {"custom": "true"},
        },
        "spec": spec,
    }


class TestProbeHttpPluginSha256:
    @pytest.mark.asyncio
    async def test_uses_new_connection_per_probe_and_verifies_exact_body_sha256(self):
        payload = b"wasm-binary-payload-v1"
        expected_sha = hashlib.sha256(payload).hexdigest()
        client_ports: List[int] = []
        connection_headers: List[Optional[str]] = []

        async def handle(request: web.Request) -> web.Response:
            peer = request.transport.get_extra_info("peername")
            client_ports.append(peer[1])
            connection_headers.append(request.headers.get("Connection"))
            if request.path == "/good":
                return web.Response(body=payload)
            if request.path == "/wrong-bytes":
                return web.Response(body=b"stale-old-wasm-bytes")
            return web.Response(status=404, text="not found")

        app = web.Application()
        app.router.add_get("/good", handle)
        app.router.add_get("/wrong-bytes", handle)
        app.router.add_get("/missing", handle)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]

        try:
            for _ in range(4):
                ok, _ = await probe_http_plugin_sha256(
                    f"http://127.0.0.1:{port}/good", expected_sha
                )
                assert ok is True

            # Every probe must open a fresh TCP socket and send Connection: close.
            assert len(set(client_ports)) == 4
            assert all(h == "close" for h in connection_headers)

            # HTTP 200 with different bytes must be rejected.
            ok, detail = await probe_http_plugin_sha256(
                f"http://127.0.0.1:{port}/wrong-bytes", expected_sha
            )
            assert ok is False
            assert "sha256 mismatch" in detail

            # HTTP 404 must be rejected.
            ok, detail = await probe_http_plugin_sha256(
                f"http://127.0.0.1:{port}/missing", expected_sha
            )
            assert ok is False
            assert "HTTP 404" in detail
        finally:
            await runner.cleanup()


@pytest.mark.asyncio
async def test_stamp_is_scoped_and_preserves_other_plugin_settings():
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    managed = _cr_dict("managed", url)
    managed["spec"]["defaultConfig"] = {"synthetic": {"nested": [1, 2]}}
    unmanaged = _cr_dict("unmanaged", url, managed=False)
    different = _cr_dict("other-url", url + "-other")
    current = _cr_dict("already-current", url, sha256=target.sha256)
    api = FakeExtensionsApi([managed, unmanaged, different, current])
    assert await _apply_sha256_once(
        api, "higress-system", target, retrigger=False, retrigger_pause=0
    ) == ["managed"]
    assert api.edit_calls == ["managed"]
    assert (
        api.objects[("higress-system", "managed")]["spec"]["defaultConfig"]
        == managed["spec"]["defaultConfig"]
    )
    assert api.objects[("higress-system", "managed")]["spec"]["sha256"] == target.sha256
    assert "sha256" not in api.objects[("higress-system", "unmanaged")]["spec"]
    assert "sha256" not in api.objects[("higress-system", "other-url")]["spec"]
    assert (
        await _apply_sha256_once(
            api, "higress-system", target, retrigger=False, retrigger_pause=0
        )
        == []
    )
    assert api.edit_calls == ["managed"]


@pytest.mark.asyncio
async def test_stability_requires_consecutive_verified_probes():
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "b" * 64)
    api = FakeExtensionsApi([_cr_dict("managed", url)])
    policy = _RefreshPolicy(
        required_successes=3,
        stability_interval=1,
        initial_backoff=1,
        max_backoff=4,
        persistent_max_backoff=8,
        warn_after=60,
        max_warn_interval=120,
        post_write_watch_duration=0,
        post_write_probe_interval=1,
        retrigger_pause=0,
        max_retriggers=1,
        relist_interval=1,
        discovery_window=1,
        probe_timeout=1,
    )
    state = _UrlRefreshState(backoff=1)
    for now, ok in enumerate([True, True, False, True, True]):
        assert (
            await _handle_probe_outcome(
                api,
                "higress-system",
                state,
                target,
                ok,
                "fixture",
                now=now,
                policy=policy,
            )
            == []
        )
        assert api.edit_calls == []
    assert await _handle_probe_outcome(
        api, "higress-system", state, target, True, "fixture", now=5, policy=policy
    ) == ["managed"]
    assert state.phase == "done"
    assert api.edit_sha256_history == [("managed", target.sha256)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "original", [None, "UNSPECIFIED_POLICY", "IfNotPresent", "Always"]
)
async def test_retrigger_never_unpins_digest_and_restores_pull_policy(original):
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    cr = _cr_dict("managed", url, sha256=target.sha256)
    if original is not None:
        cr["spec"]["imagePullPolicy"] = original
    api = FakeExtensionsApi([cr])
    policies = []
    original_edit = api.edit_wasmplugin

    async def edit(namespace, name, body):
        result = await original_edit(namespace, name, body)
        policies.append(result["spec"].get("imagePullPolicy"))
        assert result["spec"]["sha256"] == target.sha256
        return result

    api.edit_wasmplugin = edit
    assert await _apply_sha256_once(
        api, "higress-system", target, retrigger=True, retrigger_pause=0
    ) == ["managed"]
    assert policies == ["IfNotPresent" if original == "Always" else "Always", original]
    assert api.edit_sha256_history == [("managed", target.sha256)] * 2
    assert (await api.get_wasmplugin("higress-system", "managed"))["spec"].get(
        "imagePullPolicy"
    ) == original


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operator_change", [None, "new-digest", "new-url", "unmanaged", "new-policy"]
)
async def test_cancelled_refresh_preserves_digest_and_respects_concurrent_changes(
    operator_change,
):
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    api = FakeExtensionsApi([_cr_dict("managed", url, sha256=target.sha256)])
    pulsed = asyncio.Event()
    original_edit = api.edit_wasmplugin

    async def edit(namespace, name, body):
        result = await original_edit(namespace, name, body)
        assert result["spec"]["sha256"] == target.sha256
        if result["spec"].get("imagePullPolicy") == "Always":
            pulsed.set()
        return result

    api.edit_wasmplugin = edit
    task = asyncio.create_task(
        _apply_sha256_once(
            api, "higress-system", target, retrigger=True, retrigger_pause=10
        )
    )
    await asyncio.wait_for(pulsed.wait(), timeout=2)
    stored = api.objects[("higress-system", "managed")]
    if operator_change == "new-digest":
        stored["spec"]["sha256"] = "b" * 64
    elif operator_change == "new-url":
        stored["spec"]["url"] = url + "-new"
    elif operator_change == "unmanaged":
        stored["metadata"]["labels"] = {"custom": "true"}
    elif operator_change == "new-policy":
        stored["spec"]["imagePullPolicy"] = "IfNotPresent"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    stored = await api.get_wasmplugin("higress-system", "managed")
    assert stored["spec"]["sha256"] == (
        "b" * 64 if operator_change == "new-digest" else target.sha256
    )
    expected_policy = (
        None
        if operator_change is None
        else "IfNotPresent" if operator_change == "new-policy" else "Always"
    )
    assert stored["spec"].get("imagePullPolicy") == expected_policy
    assert api.edit_sha256_history == [("managed", target.sha256)] * (
        2 if operator_change is None else 1
    )


@pytest.mark.asyncio
async def test_cancelled_edit_after_commit_preserves_pin_without_guessing_ownership():
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "c" * 64)
    api = FakeExtensionsApi([_cr_dict("managed", url, sha256=target.sha256)])
    original_edit = api.edit_wasmplugin

    async def edit(namespace, name, body):
        result = await original_edit(namespace, name, body)
        assert result["spec"]["sha256"] == target.sha256
        if result["spec"].get("imagePullPolicy") == "Always":
            raise asyncio.CancelledError
        return result

    api.edit_wasmplugin = edit
    with pytest.raises(asyncio.CancelledError):
        await _apply_sha256_once(
            api, "higress-system", target, retrigger=True, retrigger_pause=0
        )
    stored = await api.get_wasmplugin("higress-system", "managed")
    assert stored["spec"]["sha256"] == target.sha256
    assert stored["spec"].get("imagePullPolicy") == "Always"
    assert stored["metadata"]["annotations"]["gpustack.ai/http-plugin-refresh"]
    assert api.edit_sha256_history == [("managed", target.sha256)]


@pytest.mark.asyncio
async def test_operator_configured_policy_is_not_changed_but_missing_pin_is_stamped():
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64, allow_policy_refresh=False)
    cr = _cr_dict("managed", url)
    cr["spec"]["imagePullPolicy"] = "Always"
    api = FakeExtensionsApi([cr])
    assert await _apply_sha256_once(
        api, "higress-system", target, retrigger=True, retrigger_pause=0
    ) == ["managed"]
    assert (
        await _apply_sha256_once(
            api, "higress-system", target, retrigger=True, retrigger_pause=0
        )
        == []
    )
    stored = await api.get_wasmplugin("higress-system", "managed")
    assert stored["spec"]["sha256"] == target.sha256
    assert stored["spec"]["imagePullPolicy"] == "Always"
    assert api.edit_sha256_history == [("managed", target.sha256)]


def test_classification_preserves_explicit_operator_pull_policy(monkeypatch):
    from gpustack.config.config import GatewayPluginEntry
    from gpustack.gateway import plugin_refresh
    from gpustack.schemas.config import GatewayModeEnum
    from types import SimpleNamespace

    url = "http://127.0.0.1:12345/plugin.wasm"
    cfg = SimpleNamespace(gateway_mode=GatewayModeEnum.external)
    plugin = SimpleNamespace(
        name="fixture", get_path=lambda _cfg: url, get_local_sha256=lambda: "d" * 64
    )
    monkeypatch.setattr(plugin_refresh, "supported_plugins", [plugin])
    monkeypatch.setattr(plugin_refresh, "use_local_plugin_modules", lambda _cfg: False)
    monkeypatch.setattr(
        plugin_refresh,
        "plugin_entry",
        lambda _name, _cfg: GatewayPluginEntry(image_pull_policy="Always"),
    )
    target = plugin_refresh.http_refresh_targets(cfg)[url]
    assert target.sha256 == "d" * 64
    assert target.allow_policy_refresh is False


@pytest.mark.asyncio
async def test_operator_policy_changed_after_listing_is_never_restored():
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    api = FakeExtensionsApi([_cr_dict("managed", url, sha256=target.sha256)])
    get = api.get_wasmplugin

    async def race(namespace, name):
        api.objects[(namespace, name)]["spec"]["imagePullPolicy"] = "Always"
        return await get(namespace, name)

    api.get_wasmplugin = race
    assert (
        await _apply_sha256_once(
            api, "higress-system", target, retrigger=True, retrigger_pause=0
        )
        == []
    )
    assert not api.edit_calls
    assert (await get("higress-system", "managed"))["spec"][
        "imagePullPolicy"
    ] == "Always"


@pytest.mark.asyncio
async def test_confirmed_pulse_does_not_restore_after_new_resource_version():
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    api = FakeExtensionsApi([_cr_dict("managed", url, sha256=target.sha256)])
    edit = api.edit_wasmplugin

    async def race(namespace, name, body):
        result = await edit(namespace, name, body)
        api.objects[(namespace, name)]["metadata"][
            "resourceVersion"
        ] = "new-operator-rv"
        return result

    api.edit_wasmplugin = race
    assert await _apply_sha256_once(
        api, "higress-system", target, retrigger=True, retrigger_pause=0
    ) == ["managed"]
    assert len(api.edit_calls) == 1
    assert (await api.get_wasmplugin("higress-system", "managed"))["spec"][
        "imagePullPolicy"
    ] == "Always"


@pytest.mark.asyncio
async def test_conflict_without_confirmed_write_does_not_restore():
    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    api = FakeExtensionsApi([_cr_dict("managed", url, sha256=target.sha256)])
    api.conflict_once.add("managed")
    assert (
        await _apply_sha256_once(
            api, "higress-system", target, retrigger=True, retrigger_pause=0
        )
        == []
    )
    assert len(api.edit_calls) == 1
    assert (
        "imagePullPolicy"
        not in (await api.get_wasmplugin("higress-system", "managed"))["spec"]
    )


@pytest.mark.asyncio
async def test_bounded_early_and_final_replays_only_for_new_default_pin():
    from gpustack.gateway import plugin_refresh

    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    api = FakeExtensionsApi(
        [_cr_dict("new", url), _cr_dict("old", url, sha256=target.sha256)]
    )
    policy = _RefreshPolicy(
        required_successes=1,
        stability_interval=1,
        initial_backoff=1,
        max_backoff=4,
        persistent_max_backoff=8,
        warn_after=60,
        max_warn_interval=120,
        post_write_watch_duration=30,
        post_write_probe_interval=1,
        retrigger_pause=0,
        max_retriggers=2,
        relist_interval=1,
        discovery_window=1,
        probe_timeout=1,
    )
    state = _UrlRefreshState(backoff=1)
    now = plugin_refresh.time.monotonic()
    assert await _handle_probe_outcome(
        api, "higress-system", state, target, True, "ok", now=now, policy=policy
    ) == ["new"]
    assert state.replay_names == ("new",)
    assert await _handle_probe_outcome(
        api, "higress-system", state, target, True, "ok", now=now + 1, policy=policy
    ) == ["new"]
    assert state.retrigger_count == 1
    assert api.edit_calls == ["new", "new", "new"]
    assert (
        await _handle_probe_outcome(
            api, "higress-system", state, target, True, "ok", now=now + 2, policy=policy
        )
        == []
    )
    assert api.edit_calls == ["new", "new", "new"]
    assert await _handle_probe_outcome(
        api,
        "higress-system",
        state,
        target,
        True,
        "ok",
        now=state.watch_until,
        policy=policy,
    ) == ["new"]
    assert state.phase == "done"
    assert state.retrigger_count == 2
    assert api.edit_calls == ["new"] * 5
    assert all(sha == target.sha256 for _, sha in api.edit_sha256_history)


def test_unspecified_pull_policy_and_omission_compare_equal():
    from gpustack.gateway.utils import _comparable_wasm_plugin_spec
    from gpustack.gateway.client import WasmPluginSpec

    assert _comparable_wasm_plugin_spec(
        WasmPluginSpec(imagePullPolicy="UNSPECIFIED_POLICY")
    ) == _comparable_wasm_plugin_spec(WasmPluginSpec())


@pytest.mark.asyncio
async def test_normal_reconcile_supersedes_owned_or_interrupted_pulse():
    from gpustack.gateway.utils import ensure_wasm_plugin

    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    cr = _cr_dict("managed", url, sha256=target.sha256)
    cr["spec"]["imagePullPolicy"] = "Always"
    cr["metadata"]["annotations"] = {
        "gpustack.ai/http-plugin-refresh": "prior-opaque-token",
        "operator": "keep",
    }
    api = FakeExtensionsApi([cr])

    def desired(spec):
        spec.imagePullPolicy = "UNSPECIFIED_POLICY"
        return spec

    assert await ensure_wasm_plugin(api, "managed", "higress-system", desired)
    stored = await api.get_wasmplugin("higress-system", "managed")
    assert stored["spec"]["sha256"] == target.sha256
    assert stored["metadata"]["annotations"] == {"operator": "keep"}
    assert not await ensure_wasm_plugin(api, "managed", "higress-system", desired)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["cap", "operator", "one-good", "failed-probe"])
async def test_final_replay_is_bounded_scoped_and_requires_sustained_good_origin(mode):
    from gpustack.gateway import plugin_refresh

    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64)
    api = FakeExtensionsApi([_cr_dict("new", url)])
    policy = _RefreshPolicy(
        required_successes=1,
        stability_interval=1,
        initial_backoff=1,
        max_backoff=4,
        persistent_max_backoff=8,
        warn_after=60,
        max_warn_interval=120,
        post_write_watch_duration=30,
        post_write_probe_interval=1,
        retrigger_pause=0,
        max_retriggers=1 if mode == "cap" else 2,
        relist_interval=1,
        discovery_window=1,
        probe_timeout=1,
    )
    state = _UrlRefreshState(backoff=1)
    now = plugin_refresh.time.monotonic()
    await _handle_probe_outcome(
        api, "higress-system", state, target, True, "ok", now=now, policy=policy
    )
    await _handle_probe_outcome(
        api, "higress-system", state, target, True, "ok", now=now + 1, policy=policy
    )
    assert len(api.edit_calls) == 3
    if mode != "one-good":
        await _handle_probe_outcome(
            api, "higress-system", state, target, True, "ok", now=now + 2, policy=policy
        )
    if mode == "operator":
        api.objects[("higress-system", "new")]["spec"]["imagePullPolicy"] = "Always"
    if mode == "failed-probe":
        await _handle_probe_outcome(
            api,
            "higress-system",
            state,
            target,
            False,
            "stale",
            now=now + 3,
            policy=policy,
        )
        assert state.final_replay_names == ()
        assert state.phase == "waiting"
    else:
        await _handle_probe_outcome(
            api,
            "higress-system",
            state,
            target,
            True,
            "ok",
            now=state.watch_until,
            policy=policy,
        )
        assert len(api.edit_calls) == 3
        assert state.phase == "done"
    assert all(sha == target.sha256 for _, sha in api.edit_sha256_history)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode, expected_probes, expected_edits",
    [
        ("deadline", [0, 1, 2, 3], 5),
        ("overslept", [0, 1, 2, 3.25], 5),
        ("last-probe-failed", [0, 1, 2, 3], 3),
        ("cap", [0, 1, 2], 3),
        ("short", [0, 1], 3),
        ("operator", [0, 1, 2], 1),
    ],
)
async def test_refresh_loop_dispatches_due_final_probe(
    monkeypatch, mode, expected_probes, expected_edits
):
    """Drive the coordinator's real scheduling loop, not just its outcome handler."""
    from types import SimpleNamespace

    from gpustack.gateway import plugin_refresh

    url = "http://127.0.0.1:12345/plugin.wasm"
    target = HttpPluginTarget("fixture", url, "a" * 64, mode != "operator")
    api = FakeExtensionsApi(
        [_cr_dict("new", url), _cr_dict("current", url, sha256=target.sha256)]
    )
    now = 0.0
    probes = []

    async def sleep(delay):
        nonlocal now
        assert delay > 0
        now += delay
        if mode == "overslept" and now == 3:
            now += 0.25
        assert now < 4, "the deadline must not start another watch"

    async def probe(*args):
        probes.append(now)
        return not (mode == "last-probe-failed" and now == 3), "fixture"

    monkeypatch.setattr(plugin_refresh, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(
        plugin_refresh,
        "asyncio",
        SimpleNamespace(
            sleep=sleep, gather=asyncio.gather, CancelledError=asyncio.CancelledError
        ),
    )
    monkeypatch.setattr(
        plugin_refresh,
        "_classify_http_refresh_targets",
        lambda cfg: ({url: target}, []),
    )
    result = await plugin_refresh.refresh_http_wasm_plugins(
        SimpleNamespace(gateway_namespace="higress-system"),
        api=api,
        required_successes=1,
        post_write_watch_duration=2 if mode == "short" else 3,
        post_write_probe_interval=1,
        retrigger_pause=0,
        max_retriggers=1 if mode == "cap" else 2,
        relist_interval=1,
        discovery_window=0,
        probe_fn=probe,
    )
    assert result == ["new"]
    assert probes == expected_probes
    assert api.edit_sha256_history == [("new", target.sha256)] * expected_edits
