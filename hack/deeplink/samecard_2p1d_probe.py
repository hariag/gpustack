"""Bounded direct lab harness: real model KV via the previously pinned DLSlime TCP sidecar."""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path

root = Path(sys.argv[1])
docker = ["docker", "--host", sys.argv[2]]
sdk = sys.argv[3]
script = Path(sys.argv[4])
P = ("bw150-share-p0", "bw150-share-p1")
D = "bw150-share-d"
prompt = {
    "model": "bw150-staged",
    "prompt": [100] * 49,
    "temperature": 0,
    "max_tokens": 2,
    "stream": False,
}
names = ("external_kv_transfer", "local_compute", "local_cache_hit")
rx = re.compile(
    r'^vllm:prompt_tokens_by_source_total\{[^}]*source="([^"]+)"[^}]*\}\s+(\S+)'
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def http(n, path, body=None):
    cmd = docker + [
        "exec",
        n,
        "curl",
        "-sS",
        "--max-time",
        "35",
        "-w",
        "\n%{http_code}",
    ]
    if body is not None:
        cmd += [
            "-H",
            "Content-Type: application/json",
            "-d",
            json.dumps(body, separators=(",", ":")),
        ]
    raw = subprocess.check_output(cmd + ["http://127.0.0.1:18084" + path], timeout=45)
    content, code = raw.rsplit(b"\n", 1)
    return int(code), content


def req(n, p, fn):
    code, content = http(n, "/v1/completions", p)
    (root / fn).write_bytes(content)
    print(fn, "HTTP", code, flush=True)
    return code, json.loads(content)


def metrics():
    code, raw = http(D, "/metrics")
    assert code == 200
    d = {n: 0.0 for n in names}
    seen = set()
    for line in raw.decode().splitlines():
        m = rx.match(line)
        if m and m[1] in d:
            d[m[1]] += float(m[2])
            seen.add(m[1])
    assert seen == set(names), seen
    return d


def write(p, o):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(o, sort_keys=True))
    tmp.chmod(0o644)
    tmp.replace(p)


def waitfile(p, limit=8):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if p.is_file():
            return json.loads(p.read_text())
        time.sleep(0.03)
    raise TimeoutError(str(p))


def delta(before, after):
    return {n: after[n] - before[n] for n in names}


def transport(attempt, offer, ps, ds):
    ctrl = root / ("control-" + attempt)
    ctrl.mkdir(mode=0o700)
    os.chown(ctrl, 1000, 1000)
    dirs = {x: ctrl / x for x in ("source", "sink")}
    procs = []
    streams = []
    try:
        for role, stage in [("source", ps), ("sink", ds)]:
            d = dirs[role]
            d.mkdir(mode=0o700)
            os.chown(d, 1000, 1000)
            stream = (ctrl / (role + "-sidecar.log")).open("wb")
            streams.append(stream)
            procs.append(
                subprocess.Popen(
                    [
                        "runuser",
                        "-u",
                        "ubuntu",
                        "--",
                        "env",
                        "PYTHONPATH=" + sdk,
                        "python3",
                        "-u",
                        str(script),
                        role,
                        "loopback-tcp",
                        str(d),
                        str(stage),
                    ],
                    stdout=stream,
                    stderr=stream,
                )
            )
        source = waitfile(dirs["source"] / "qp.json")
        sink = waitfile(dirs["sink"] / "qp.json")
        write(dirs["source"] / "peer.json", sink)
        write(dirs["sink"] / "peer.json", source)
        sr = waitfile(dirs["source"] / "ready.json")
        dr = waitfile(dirs["sink"] / "ready.json")
        assert sr["pair"] == dr["pair"]
        bound = {
            "attempt": attempt,
            "pair": sr["pair"],
            "nbytes": offer["nbytes"],
            "payload_sha256": offer["payload_sha256"],
        }
        for d in dirs.values():
            write(d / "go.json", bound)
        write(dirs["sink"] / "permit-recv.json", bound)
        assert waitfile(dirs["sink"] / "sink-arm.json") == bound
        write(dirs["source"] / "sink-arm.json", bound)
        for p in procs:
            assert p.wait(timeout=12) == 0
        for role, d in dirs.items():
            receipt = waitfile(d / "receipt.json")
            assert (
                all(receipt[k] == v for k, v in bound.items())
                and receipt["role"] == role
            )
        assert digest((ds / (attempt + ".kv")).read_bytes()) == offer["payload_sha256"]
        print("DLSLIME_TCP_REAL_RECEIPTS", bound, flush=True)
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        for s in streams:
            s.close()


def produce(idx, body, barrier):
    attempt = uuid.uuid4().hex
    ps = root / f"p{idx}-stage"
    ds = root / "d-stage"
    barrier.wait(timeout=10)
    t0 = time.monotonic()
    code, _ = req(
        P[idx],
        {
            **body,
            "max_tokens": 1,
            "kv_transfer_params": {
                "do_remote_decode": True,
                "dlslime_attempt": attempt,
            },
        },
        f"{attempt}-p{idx}-offer.json",
    )
    assert code == 200, code
    offer = waitfile(ps / (attempt + ".json"), 5)
    t1 = time.monotonic()
    n = len(body["prompt"]) - 1
    assert (
        offer["attempt"] == attempt
        and offer["tokens"] == n
        and offer["nbytes"] == n * 114688
    )
    assert offer["expires_ns"] > time.time_ns()
    assert digest((ps / (attempt + ".kv")).read_bytes()) == offer["payload_sha256"]
    assert not (root / f"p{1 - idx}-stage" / (attempt + ".json")).exists()
    print("PREFILL_EXPORT", idx, n, offer["nbytes"], flush=True)
    return dict(
        idx=idx, body=body, attempt=attempt, offer=offer, ps=ps, ds=ds, start=t0, end=t1
    )


totals = dict(external_kv_transfer=0, local_compute=0, local_cache_hit=0)
last = None
for wave in range(2):
    bodies = [
        {**prompt, "prompt": [100 + wave * 4 + idx] * (49 + 16 * (idx ^ wave))}
        for idx in range(2)
    ]
    base = []
    for idx, body in enumerate(bodies):
        code, result = req(D, body, f"{wave}-p{idx}-baseline.json")
        assert code == 200 and result["usage"]["prompt_tokens"] == len(body["prompt"])
        base.append(result["choices"][0]["text"])
    before = metrics()
    barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fs = [
            pool.submit(produce, idx, body, barrier) for idx, body in enumerate(bodies)
        ]
        pairs = [f.result() for f in fs]
    assert max(p["start"] for p in pairs) < min(
        p["end"] for p in pairs
    ), "prefill request windows did not overlap"
    assert len({p["offer"]["payload_sha256"] for p in pairs}) == 2
    for p in pairs[:: 1 if wave == 0 else -1]:
        idx, body, attempt, offer, ps, ds = (
            p[k] for k in ("idx", "body", "attempt", "offer", "ps", "ds")
        )
        transport(attempt, offer, ps, ds)
        assert time.time_ns() < offer["expires_ns"]
        code, result = req(
            D,
            {
                **body,
                "kv_transfer_params": {
                    "do_remote_prefill": True,
                    "dlslime_attempt": attempt,
                    "dlslime_stage_offer": offer,
                },
            },
            f"{wave}-p{idx}-decode.json",
        )
        assert code == 200 and result["choices"][0]["text"] == base[idx], (
            idx,
            code,
            result,
        )
        after = metrics()
        diff = delta(before, after)
        before = after
        assert diff == dict(
            external_kv_transfer=offer["tokens"], local_compute=1, local_cache_hit=0
        ), diff
        for k, v in diff.items():
            totals[k] += int(v)
        print(
            "ROUTED_DECODE_PASS",
            json.dumps(
                {
                    "wave": wave,
                    "prefill": idx,
                    "tokens": offer["tokens"],
                    "nbytes": offer["nbytes"],
                    "counters": diff,
                    "baseline_equal": True,
                }
            ),
            flush=True,
        )
        last = (body, offer, base[idx])
body, offer, baseline = last
before = metrics()
bad_id = uuid.uuid4().hex
bad = {
    **offer,
    "attempt": bad_id,
    "payload_sha256": "0" * 64,
    "expires_ns": time.time_ns() + 15_000_000_000,
}
code, _ = req(
    D,
    {
        **body,
        "kv_transfer_params": {
            "do_remote_prefill": True,
            "dlslime_attempt": bad_id,
            "dlslime_stage_offer": bad,
        },
    },
    "negative.json",
)
assert code == 500 and metrics() == before
assert req(D, body, "recovery.json")[1]["choices"][0]["text"] == baseline
print(
    "ISOLATED_2P1D_REAL_PASS",
    json.dumps(
        {
            "routed": 4,
            "distinct_prefills": 2,
            "request_windows_overlap": True,
            "decode_token_totals": totals,
            "negative_fail_closed": True,
            "recovered": True,
        }
    ),
    flush=True,
)
