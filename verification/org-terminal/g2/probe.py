import json
import os
import sys
import time
from pathlib import Path
import httpx


def client():
    return httpx.Client(base_url='http://127.0.0.1:55659', trust_env=False, timeout=15)


def req(c, method, path, ok, **kwargs):
    r = c.request(method, path, **kwargs)
    assert r.status_code in ok, (method, path, r.status_code, r.text[:250])
    return r


def login(c, username, password):
    req(
        c, 'POST', '/auth/login', {200}, data=dict(username=username, password=password)
    )
    assert c.cookies
    me = req(c, 'GET', '/v2/users/me', {200}).json()
    assert me['username'] == username
    return me['id']


def ready(c):
    for _ in range(100):
        try:
            if c.get('/').status_code == 200:
                return
        except httpx.ConnectError:
            pass
        assert Path('/proc/' + os.environ['PAIR_API_PID']).exists()
        time.sleep(1)
    raise AssertionError('app never ready')


def scoped(i):
    return {'X-Organization-Id': str(i)}


def chat(c, name, status, scope=None, legacy=False, **kw):
    path = '/v1-openai/chat/completions' if legacy else '/v1/chat/completions'
    return req(
        c,
        'POST',
        path,
        status,
        headers=scoped(scope) if scope is not None else {},
        json=dict(
            model=name,
            messages=[dict(role='user', content='Count one to twenty.')],
            max_tokens=32,
        ),
        **kw,
    )


p = os.environ['G2_USERS_PASSWORD']
with client() as admin, client() as a, client() as b, client() as anon:
    ready(admin)
    login(admin, 'admin', os.environ['TOKENFLASH_BOOTSTRAP_PASSWORD'])
    if sys.argv[1] == 'catalog':
        memberships = []
        routes = []
        for color, user in [('amber', 'alice'), ('blue', 'bob')]:
            uname = 'route-pilot-' + user
            owner = 'route-pilot-' + color
            uid = req(
                admin,
                'POST',
                '/v2/users',
                {200, 201},
                json=dict(username=uname, password=p),
            ).json()['id']
            oid = req(
                admin,
                'POST',
                '/v2/organizations',
                {200, 201},
                json=dict(name=owner, display_name=owner),
            ).json()['id']
            req(
                admin,
                'POST',
                f'/v2/organizations/{oid}/members',
                {200, 201},
                json=dict(principal_ids=[uid], role='member'),
            )
            r = req(
                admin,
                'POST',
                '/v2/model-routes',
                {200, 201},
                headers=scoped(oid),
                json=dict(name='same-name', categories=['llm']),
            ).json()
            assert r['owner_principal_id'] == oid
            memberships.append(
                dict(
                    name=uname,
                    id=uid,
                    org=oid,
                    route=r['id'],
                    model=owner + '/same-name',
                )
            )
            routes.append(r['id'])
        login(a, memberships[0]['name'], p)
        stock = chat(
            a, memberships[0]['model'], {404, 503}, scope=memberships[0]['org']
        )
        assert 'Workspace review worker is not available' not in stock.text
        assert not Path('/state/canonical-evidence.jsonl').exists()
        Path('/state/fixture-ids.json').write_text(json.dumps(memberships))
        Path('/state/enrolled-route-ids').write_text(json.dumps(routes))
        print('DEFAULT_OFF_STOCK_NATIVE_CHAT', stock.status_code, flush=True)
    else:
        A, B = json.loads(Path('/state/fixture-ids.json').read_text())
        assert login(a, A['name'], p) == A['id']
        assert login(b, B['name'], p) == B['id']
        for c, row in [(a, A), (b, B)]:
            result = chat(c, row['model'], {503}, scope=row['org'])
            assert 'Workspace review worker is not available' in result.text
        legacy = chat(a, A['model'], {503}, scope=A['org'], legacy=True)
        assert 'Workspace review worker is not available' in legacy.text
        assert (
            'Workspace review worker is not available'
            not in chat(a, 'not-enrolled', {404}, scope=A['org']).text
        )
        result = req(
            a,
            'POST',
            '/v1/completions',
            {403},
            headers=scoped(A['org']),
            json=dict(model=A['model'], prompt='One.'),
        )
        assert 'Workspace review supports chat only' in result.text
        chat(anon, A['model'], {401, 403}, scope=A['org'])
        chat(a, A['model'], {400, 403})
        chat(a, B['model'], {403, 404}, scope=A['org'])
        chat(a, A['model'], {403, 404}, scope=B['org'])
        chat(b, A['model'], {403, 404}, scope=B['org'])
        chat(anon, A['model'], {403}, scope=A['org'], auth=(A['name'], p))
        with client() as key_client:
            key = req(
                b,
                'POST',
                '/v2/api-keys',
                {200, 201},
                headers=scoped(B['org']),
                json=dict(name='route-pilot-b-key'),
            ).json()
            assert key['owner_principal_id'] == B['org'] and key['value']
            key_client.headers['Authorization'] = 'Bearer ' + key['value']
            req(
                key_client,
                'GET',
                f"/v2/organizations/{B['org']}/members",
                {200},
                headers=scoped(A['org']),
            )
            req(
                key_client,
                'GET',
                f"/v2/organizations/{A['org']}/members",
                {403, 404},
                headers=scoped(A['org']),
            )
            chat(key_client, B['model'], {403}, scope=B['org'])
            assert (
                'Workspace review worker is not available'
                not in chat(key_client, 'not-enrolled', {404}, scope=B['org']).text
            )
        req(
            admin,
            'DELETE',
            f"/v2/organizations/{A['org']}/members/{A['id']}",
            {200, 204},
        )
        chat(a, A['model'], {403, 404}, scope=A['org'])
        result = chat(b, B['model'], {503}, scope=B['org'])
        assert 'Workspace review worker is not available' in result.text
        renamed = req(
            admin,
            'PUT',
            f"/v2/model-routes/{B['route']}",
            {200},
            headers=scoped(B['org']),
            json=dict(name='renamed-in-review', categories=['llm']),
        ).json()
        assert renamed['id'] == B['route'] and renamed['owner_principal_id'] == B['org']
        assert (
            'Workspace review worker is not available'
            not in chat(b, B['model'], {404}, scope=B['org']).text
        )
        new_name = B['model'].split('/')[0] + '/renamed-in-review'
        assert (
            'Workspace review worker is not available'
            in chat(b, new_name, {503}, scope=B['org']).text
        )
        evidence = [
            json.loads(x)
            for x in Path('/state/canonical-evidence.jsonl').read_text().splitlines()
        ]
        assert len(evidence) == 5, evidence
        assert len({x['operation_id'] for x in evidence}) == 5
        for x, row in zip(evidence, [A, B, A, B, B]):
            assert (x['actor'], x['consumer'], x['route'], x['owner'], x['status']) == (
                row['id'],
                row['org'],
                row['route'],
                row['org'],
                503,
            ), x
        print(
            'NATIVE_CHAT_CANONICAL_IDENTITY routes=2 same_name=yes native_and_legacy=yes denied_emit_none=yes same_cookie_revocation=yes operations_unique=5 verified_key_owner=yes route_rename=yes valid_stopped_before_worker=yes',
            flush=True,
        )
