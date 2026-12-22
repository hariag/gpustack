"""A real local loopback listener with a synthetic, non-GPU private fixture."""

import asyncio
import logging
import runpy
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from gpustack.utils.model_instance_workers import ModelInstanceEndpoint
from gpustack.worker.workspace_launch_observation import (
    note_workspace_process_observation,
)
from gpustack.worker.workspace_protected_proxy import WorkspaceProtectedProxy
from gpustack.worker.workspace_proxy_fence import (
    WorkspaceProxyFence,
    WorkspaceProxyTarget,
)

_REAL_LOOPBACK_CHILD = """
import socket, sys
with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    print(listener.getsockname()[1], flush=True)
    assert sys.stdin.readline().strip() == 'close'
print('closed', flush=True)
assert sys.stdin.readline().strip() == 'exit'
"""


def _fixture():
    return runpy.run_path(
        str(
            Path(__file__).resolve().parents[2]
            / "verification/org-terminal/protected-launch-observation/fixture_observer_telemetry.py"
        )
    )


def test_fence_results_correlate_with_real_process_and_listener(caplog):
    fixture = _fixture()
    proc = subprocess.Popen(
        [sys.executable, "-c", _REAL_LOOPBACK_CHILD],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        port = int(proc.stdout.readline())
        start = fixture["try_fixture_start_time"](proc)
        assert start is not None
        anchor = start
        target = WorkspaceProxyTarget(9, 7, 2, 0)
        endpoint = ModelInstanceEndpoint(9, 7, 2, port, restart_count=0)
        attempt = uuid4()

        async def observer(current):
            return await fixture["observe_fixture_launch"](
                current,
                expected=target,
                proc=proc,
                port=port,
                expected_start=anchor,
                fault={"after_observations": 0},
            )

        proxy = WorkspaceProtectedProxy(
            fence=WorkspaceProxyFence(target, enabled=True),
            observe=observer,
            trace_launch=True,
        )
        with caplog.at_level(logging.INFO):
            assert asyncio.run(
                proxy.observe_candidate_launch(
                    endpoint, expected=target, attempt_id=attempt
                )
            ) == (proc.pid, start)
            assert (
                asyncio.run(
                    proxy.observe_candidate_launch(
                        replace(endpoint, restart_count=1),
                        expected=target,
                        attempt_id=attempt,
                    )
                )
                is None
            )
            assert (
                asyncio.run(
                    proxy.observe_candidate_launch(
                        replace(endpoint, worker_id=3),
                        expected=target,
                        attempt_id=attempt,
                    )
                )
                is None
            )
            # A changed diagnostic anchor never supplies or revokes permission.
            anchor = start + 1
            assert asyncio.run(
                proxy.observe_candidate_launch(
                    endpoint, expected=target, attempt_id=attempt
                )
            ) == (proc.pid, start)
            anchor = start
            proc.stdin.write("close\n")
            proc.stdin.flush()
            assert proc.stdout.readline().strip() == "closed"
            assert proc.poll() is None
            assert (
                asyncio.run(
                    proxy.observe_candidate_launch(
                        endpoint, expected=target, attempt_id=attempt
                    )
                )
                is None
            )
            proc.stdin.write("exit\n")
            proc.stdin.flush()
            assert proc.wait(timeout=5) == 0
            assert (
                asyncio.run(
                    proxy.observe_candidate_launch(
                        endpoint, expected=target, attempt_id=attempt
                    )
                )
                is None
            )
            # Outside any prepare attempt, the observer helper emits nothing.
            note_workspace_process_observation(
                proc_alive=True, same_start=True, listener_owned=True
            )
        observed = [r.getMessage() for r in caplog.records]
        f = f"workspace_launch_fence attempt={attempt.hex}"
        p = f"workspace_launch_process attempt={attempt.hex}"
        assert observed == [
            f + " pass=yes epoch_match=yes tuple_match=yes",
            p + " proc_alive=yes same_start=yes listener_owned=yes",
            f + " pass=no epoch_match=no tuple_match=yes",
            f + " pass=no epoch_match=yes tuple_match=no",
            f + " pass=yes epoch_match=yes tuple_match=yes",
            p + " proc_alive=yes same_start=no listener_owned=yes",
            f + " pass=yes epoch_match=yes tuple_match=yes",
            p + " proc_alive=yes same_start=yes listener_owned=no",
            f + " pass=yes epoch_match=yes tuple_match=yes",
            p + " proc_alive=no same_start=unknown listener_owned=unknown",
        ]
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_trace_is_off_by_default_and_resets_after_observer_error(caplog):
    target = WorkspaceProxyTarget(9, 7, 2, 0)
    endpoint = ModelInstanceEndpoint(9, 7, 2, 53777, restart_count=0)
    attempt = uuid4()
    sentinel = "fictitious-sensitive-exception"

    async def fail(_):
        note_workspace_process_observation(
            proc_alive=True, same_start=None, listener_owned=None
        )
        raise OSError(sentinel)

    fence = WorkspaceProxyFence(target, enabled=True)
    with caplog.at_level(logging.INFO):
        with pytest.raises(OSError, match=sentinel):
            asyncio.run(
                WorkspaceProtectedProxy(
                    fence=fence, observe=fail
                ).observe_candidate_launch(
                    endpoint, expected=target, attempt_id=attempt
                )
            )
        assert not caplog.records

        async def traced():
            with pytest.raises(OSError, match=sentinel):
                await WorkspaceProtectedProxy(
                    fence=fence, observe=fail, trace_launch=True
                ).observe_candidate_launch(
                    endpoint, expected=target, attempt_id=attempt
                )
            note_workspace_process_observation(
                proc_alive=True, same_start=True, listener_owned=True
            )

        asyncio.run(traced())
    assert len(caplog.records) == 2
    assert sentinel not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)
