import hashlib
import json
import os
import time
from uuid import uuid4

import httpx

mode = os.environ['VMODE']


def short(r):
    return (r.status_code, r.text[:350])


def post(c, path, data):
    r = c.post(path, json=data)
    assert r.status_code == 200, (path, short(r))
    return r.json()


with httpx.Client(base_url='http://127.0.0.1:55662', trust_env=False, timeout=35) as c:
    deadline = time.monotonic() + 155
    while time.monotonic() < deadline:
        try:
            if c.get('/health', timeout=1).status_code == 200:
                break
        except httpx.TransportError:
            pass
        try:
            os.kill(int(os.environ['VNATIVE_PID']), 0)
        except OSError:
            raise SystemExit('vLLM process exited before start')
        time.sleep(0.5)
    else:
        raise SystemExit('vLLM health timeout')
    r = c.get('/version')
    if r.is_success:
        assert r.json()['version'] == '0.33.0', r.text
    for cap in (3, 32):
        chat = dict(
            model='workspace-native-033',
            messages=[
                {
                    'role': 'user',
                    'content': 'Count from one to twenty without commentary.',
                }
            ],
            max_completion_tokens=cap,
            temperature=0,
            stream=False,
            chat_template_kwargs={'enable_thinking': False},
        )
        render = post(c, '/v1/chat/completions/render', chat)
        ids = render.get('token_ids')
        assert type(ids) is list and ids and all(type(x) is int and x >= 0 for x in ids)
        sampling = render.get('sampling_params')
        assert type(sampling) is dict and sampling.get('max_tokens') == cap, (
            render.keys(),
            sampling,
        )
        evidence = dict(
            cap=cap,
            prompt_count=len(ids),
            prompt_sha256=hashlib.sha256(
                json.dumps(ids, separators=(',', ':')).encode()
            ).hexdigest(),
            ids_prefix=ids[:8],
            source='official-render',
        )
        if mode == 'render':
            print('REAL_VLLM033_CPU_RENDER', evidence, flush=True)
            continue
        request = dict(
            render,
            request_id='workspace-review-' + uuid4().hex,
            stream=False,
            output_mode='tokens',
            return_token_ids=True,
        )
        reply = post(c, '/inference/v1/generate', request)
        assert reply['request_id'] == 'generate-tokens-' + request['request_id'], (
            reply.get('request_id'),
            request['request_id'],
        )
        assert reply['output_mode'] == 'tokens'
        echoed = reply['prompt_token_ids']
        generated = reply['choices'][0]['token_ids']
        assert (
            echoed == ids and 0 < len(generated) <= cap and len(reply['choices']) == 1
        )
        usage = reply['usage']
        assert usage['prompt_tokens'] == len(ids) and usage['completion_tokens'] == len(
            generated
        )
        assert usage['total_tokens'] == len(ids) + len(generated)
        original = post(c, '/v1/chat/completions', chat)
        assert original['usage']['prompt_tokens'] == len(ids)
        assert 0 < original['usage']['completion_tokens'] <= cap
        print(
            'REAL_VLLM033_TITO',
            dict(
                evidence,
                usage=usage,
                request_linked=True,
                generated_ids=generated,
                stock_usage=original['usage'],
            ),
            flush=True,
        )
