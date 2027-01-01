import asyncio
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

import aiohttp
from tokenflash.worker.workspace_chat_preparation import (
    DedicatedLlamaWorkspaceCall,
    WorkspacePreparationUnavailable,
)

root = Path('/state/engine-private')
root.mkdir(mode=0o700)
sock = root / 'engine.sock'
engine_alias = 'workspace-local'
env = {
    **os.environ,
    'LD_LIBRARY_PATH': '/engine',
    'OMP_NUM_THREADS': '2',
    'OPENBLAS_NUM_THREADS': '2',
}
argv = [
    '/engine/llama-server',
    '-m',
    '/model.gguf',
    '--host',
    str(sock),
    '--alias',
    engine_alias,
    '-ngl',
    '0',
    '-t',
    '2',
    '-c',
    '1024',
    '-np',
    '1',
    '--no-webui',
    '--offline',
]
messages = (('user', 'Count from one to twenty without commentary.'),)
log = Path('/state/llama.log')
generation = uuid4()


def start():
    with log.open('ab') as fd:
        return subprocess.Popen(
            argv, env=env, stdout=fd, stderr=subprocess.STDOUT, start_new_session=True
        )


def stop(process):
    process.terminate()
    try:
        process.wait(timeout=6)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


async def ready(process):
    async with aiohttp.ClientSession(
        connector=aiohttp.UnixConnector(path=str(sock)),
        trust_env=False,
        timeout=aiohttp.ClientTimeout(total=2),
    ) as client:
        for _ in range(120):
            assert process.poll() is None
            try:
                async with client.get('http://local-engine/health') as r:
                    if r.status == 200:
                        return
            except (aiohttp.ClientError, TimeoutError):
                pass
            await asyncio.sleep(0.20)
    raise AssertionError('CPU worker failed to start')


def make(**kw):
    opts = dict(
        engine_socket=sock,
        model_alias=engine_alias,
        generation=generation,
        operation_id=uuid4(),
        context_limit=1024,
        enabled=True,
    )
    opts.update(kw)
    return DedicatedLlamaWorkspaceCall(**opts)


async def reject(fn):
    try:
        await fn
    except WorkspacePreparationUnavailable:
        return
    raise AssertionError('must reject')


async def proof():
    p = start()
    try:
        await ready(p)
        await reject(make(enabled=False).__aenter__())
        async with make() as call:
            await reject(call.prepare(messages=messages, max_output_tokens=True))
            await reject(
                call.prepare(
                    messages=(('tool', 'not a supported message'),),
                    max_output_tokens=32,
                )
            )
            prepared = await call.prepare(messages=messages, max_output_tokens=32)
            assert prepared.input_tokens == 20 and prepared.max_output_tokens == 32
            assert prepared.worker_generation == generation
            assert len(prepared.payload_digest) == len(prepared.prompt_digest) == 32
            await reject(
                call.invoke(admission=replace(prepared, payload_digest=b'X' * 32))
            )
            await reject(call.invoke(admission=replace(prepared, operation_id=uuid4())))
            both = await asyncio.gather(
                call.invoke(admission=prepared),
                call.invoke(admission=prepared),
                return_exceptions=True,
            )
            assert (
                sum(
                    isinstance(result, WorkspacePreparationUnavailable)
                    for result in both
                )
                == 1
            )
            media, body = next(
                result for result in both if not isinstance(result, Exception)
            )
            answer = json.loads(body)
            assert (
                media.startswith('application/json')
                and answer['choices'][0]['message']['content']
            )
            assert (
                answer['usage']['prompt_tokens'],
                answer['usage']['completion_tokens'],
                answer['usage']['total_tokens'],
            ) == (20, 32, 52)
            print(
                'EXACT_REAL_WORKER_PREPARE_REPLY',
                dict(
                    verified_input=20,
                    cap=32,
                    used=52,
                    replayed_once=True,
                    reply_sha256=hashlib.sha256(body).hexdigest(),
                ),
                flush=True,
            )
        async with make() as call:
            prepared = await call.prepare(messages=messages, max_output_tokens=3)
            _, body = await call.invoke(admission=prepared)
            usage = json.loads(body)['usage']
            assert (
                usage['prompt_tokens'] == 20
                and usage['completion_tokens'] == 3
                and usage['total_tokens'] == 23
            )
            print('ACTUAL_HARD_CAP_3 matched=yes', flush=True)
        async with make() as call:
            prepared = await call.prepare(messages=messages, max_output_tokens=32)
            stop(p)
            if sock.exists():
                sock.unlink()
            p = start()
            await ready(p)
            await reject(call.invoke(admission=prepared))
        print('RESTART_DID_NOT_CONSUME_OLD_PREPARATION', flush=True)
    finally:
        if p.poll() is None:
            stop(p)


asyncio.run(proof())
