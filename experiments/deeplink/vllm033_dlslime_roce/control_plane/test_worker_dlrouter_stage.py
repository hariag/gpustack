"""Actual DLRouter staged executor plus real CPU sidecar subprocess I/O, no vLLM."""
import asyncio
from dataclasses import replace
import json
from hashlib import sha256
from time import time_ns
from types import SimpleNamespace
import unittest

from dlrouter.backends.pd.selection import PDPair
from dlrouter.backends.vllm.dlslime_stage import DLSlimeStageExecutor
from dlrouter.constants import EngineRole

import test_worker_sidecar_supervisor as worker_fixture
from session_ledger import Role,canonical
from worker_dlrouter_stage import AdmittedRequest,SameWorkerStageCoordinator


class NodeFixture:
    def __init__(self,pair):self.pair=pair
    def get_node_url(self,model_name,*,role,request_key):
        assert model_name=="fixture-model" and request_key is None
        return self.pair.prefill_url if role==EngineRole.PREFILL else self.pair.decode_url
    def pre_call(self,url):return 1.0
    def post_call(self,url,started):assert started==1.0


class RouteBridge(unittest.TestCase):
    def setUp(self):
        # Reuse actual managed processes + test CPU native ABI substitute.
        self.fixture=worker_fixture.WorkerLifecycle()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.pair=PDPair("http://127.0.0.1:10001","http://127.0.0.1:10002")
        self.coordinator=SameWorkerStageCoordinator(
            pair=self.pair,source=self.fixture.source,sink=self.fixture.sink)

    def run_case(self, malformed=False, bad_source_write=False, corrupt=False):
        f=self.fixture
        p=self.pair
        coordinator=self.coordinator
        attempts=[]
        decode=[]
        tenant="fixture-tenant"
        layout="b"*64
        output="CPU fixture verified"
        prefix=list(range(48))

        class EngineFixture:
            async def forward_staged_request(self,url,request,attempt):
                if url==p.prefill_url:
                    coordinator.reserve(p,AdmittedRequest(
                        "incoming-1",tenant,attempt,canonical(prefix),48,layout,"b"*64))
                    attempts.append(attempt)
                    (f.stages[Role.SOURCE]/(attempt+".kv")).write_bytes(
                        f.payload[:-1]+bytes((f.payload[-1]^1,)) if corrupt else f.payload)
                    if bad_source_write:
                        raise RuntimeError("Prefill failed after stage materialization")
                    return {"kv_transfer_params":{"dlslime_stage_offer":{
                        "version":1,"attempt":attempt,"tenant":tenant,"generation":"2" if malformed else "1",
                        "prompt_fingerprint":canonical(prefix),"layout_fingerprint":layout,
                        "tokens":48,"nbytes":len(f.payload),"payload_sha256":sha256(f.payload).hexdigest(),
                        "expires_ns":time_ns()+10_000_000_000}}}
                assert url==p.decode_url
                assert request["kv_transfer_params"]["dlslime_attempt"]==attempt
                assert "session_id" not in request
                assert (f.stages[Role.SINK]/(attempt+".kv")).read_bytes()==f.payload
                decode.append(attempt)
                return {"choices":[{"text":output}],"usage":{"prompt_tokens":49}}

        actual=DLSlimeStageExecutor(EngineFixture(),coordinator,tenant=tenant,
            prefill_urls=frozenset([p.prefill_url]),decode_urls=frozenset([p.decode_url]))
        response=asyncio.run(actual.execute(
            {"model":"fixture-model","prompt":prefix+[88],"session_id":-1},"/v1/completions",
            False,SimpleNamespace(node_manager=NodeFixture(p))))
        self.assertEqual(len(attempts),1)
        if malformed or bad_source_write or corrupt:
            self.assertEqual(response.status_code,502)
            self.assertEqual(decode,[])
        else:
            self.assertEqual(response.status_code,200)
            self.assertEqual(json.loads(response.body)["choices"],[{"text":output}])
            self.assertEqual(decode,attempts)
        self.assertEqual(coordinator.reap(),())
        for role in Role:
            self.assertEqual(list(f.stages[role].iterdir()),[])
            self.assertEqual(list(f.roots[role].iterdir()),[])

    def test_actual_dlrouter_execute_with_verified_cpu_transport(self):
        self.run_case()

    def test_actual_dlrouter_refuses_wrong_runtime_generation(self):
        self.run_case(malformed=True)

    def test_actual_dlrouter_finishes_after_prefill_error(self):
        self.run_case(bad_source_write=True)

    def test_actual_dlrouter_refuses_corrupt_packet(self):
        self.run_case(corrupt=True)

    def test_same_worker_pair_requires_distinct_devices_and_same_reviewed_artifact(self):
        source,sink=self.fixture.source,self.fixture.sink
        invalid=(
            replace(sink.runtime,accelerator_id=source.runtime.accelerator_id),
            replace(sink.runtime,assignment=replace(sink.runtime.assignment,artifact_sha256="4"*64)),
            replace(sink.runtime,assignment=replace(sink.runtime.assignment,worker_id="other-worker")),
        )
        for stamp in invalid:
            with self.assertRaisesRegex(ValueError,"same-Worker"):
                SameWorkerStageCoordinator(pair=self.pair,source=source,sink=SimpleNamespace(runtime=stamp))


if __name__=="__main__":
    unittest.main()
