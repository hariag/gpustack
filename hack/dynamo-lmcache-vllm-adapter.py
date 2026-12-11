"""Compatibility import for the built-in vLLM 0.33 LMCache connector."""

from lmcache.inprocess.integration.vllm.vllm_v1_adapter import LMCacheConnectorV1Impl

__all__ = ["LMCacheConnectorV1Impl"]
