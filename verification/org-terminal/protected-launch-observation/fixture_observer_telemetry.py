"""Opt-in observation for the isolated CPU fixture, not a production observer."""

import asyncio

import psutil

from gpustack.worker.workspace_launch_observation import (
    note_workspace_process_observation,
)


def try_fixture_start_time(proc):
    """Read a diagnostic-only startup anchor; do not establish admission."""
    try:
        return psutil.Process(proc.pid).create_time()
    except psutil.Error:
        return None


async def observe_fixture_launch(
    target, *, expected, proc, port, expected_start, fault
):
    alive = same_start = owns_listener = None
    try:
        # Keep the existing fixture's observer predicate and return value.
        if target == expected:
            alive = proc.poll() is None
            if alive:
                process = psutil.Process(proc.pid)
                owns_listener = any(
                    conn.status == "LISTEN" and conn.laddr.port == port
                    for conn in process.net_connections(kind="tcp")
                )
                if owns_listener:
                    now = process.create_time()
                    same_start = (
                        None if expected_start is None else now == expected_start
                    )
                    observed = (process.pid, now)
                    if fault["after_observations"]:
                        fault["after_observations"] -= 1
                        if not fault["after_observations"]:
                            proc.terminate()
                            await asyncio.to_thread(proc.wait, 10)
                    return observed
                if expected_start is not None:
                    try:
                        same_start = process.create_time() == expected_start
                    except psutil.Error:
                        pass
        return None
    finally:
        note_workspace_process_observation(
            proc_alive=alive,
            same_start=same_start,
            listener_owned=owns_listener,
        )
