import asyncio
import json
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock,AsyncMock,patch

from dlrouter.backends.pd.selection import PDPair
from dlrouter.backends.vllm.backend import VLLMBackend
from native_staged_router import ManagedBW150LocalBackend,RequestDrain

async def main():
    pair=PDPair("http://127.0.0.1:19001","http://127.0.0.1:19002")
    request="a"*32
    coordinator=SimpleNamespace(reserve=Mock())
    stopped=Mock(return_value=False)
    drain=RequestDrain(stopped)
    back=ManagedBW150LocalBackend(coordinator=coordinator,pair=pair,model="model",
        layout_sha256="b"*64,model_tree_sha256="c"*64,source_attempt=(1,0),
        sink_attempt=(2,0),drain=drain)
    prompt=list(range(49))
    req={"prompt":prompt,"model":"model"}
    assert back._staged_executor.transport is back
    response={"choices":[{"text":"result"}]}
    with patch.object(VLLMBackend,"forward_staged_request",new_callable=AsyncMock) as fetch:
        async def prefill(url,payload,rid):
            assert coordinator.reserve.call_count==1 and url==pair.prefill_url and rid==request
            admission=coordinator.reserve.call_args.args[1]
            assert admission.attempt==request and admission.tokens==48 and admission.prompt_sha256==sha256(
                json.dumps(prompt[:-1],separators=(",",":")).encode()).hexdigest()
            assert not drain.quiescent(1,0,request)
            return response
        fetch.side_effect=prefill
        assert await back.forward_staged_request(pair.prefill_url,req,request)==response
        assert drain.quiescent(1,0,request)
        fetch.side_effect=TimeoutError("synthetic unavailable model")
        try: await back.forward_staged_request(pair.decode_url,req,request)
        except TimeoutError: pass
        else: raise AssertionError("timeout incorrectly marked complete")
        assert not drain.quiescent(2,0,request)
        stopped.return_value=True
        assert drain.quiescent(2,0,request)
        try: await back.forward_staged_request("http://192.0.2.1:19001",req,request)
        except ValueError: pass
        else: raise AssertionError("unexpected node accepted")
        assert fetch.await_count==2
    print("PASS actual DLRouter backend admission precedes Prefill; failed Decode retains cleanup fence")
asyncio.run(main())
