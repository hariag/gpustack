"""Strict wire contract for the vLLM 0.33 TP1, one-group DLSlime RDMA trial."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re

MAX_TRANSFER_BYTES = 128 * (1 << 20)
MAX_BLOCKS = 256
MAX_LAYERS = 128
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
IDENT = re.compile(r"[A-Za-z0-9_.:/+-]{1,128}\Z")

def need(condition, message):
    if not condition:
        raise ValueError(message)

def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def checksum(payload):
    return sha256(payload).hexdigest()

@dataclass(frozen=True)
class Layout:
    model_fingerprint: str
    block_size: int
    kv_heads: int
    head_size: int
    dtype: str
    layer_names: tuple[str, ...]

    def validate(self):
        need(type(self.model_fingerprint) is str and DIGEST.fullmatch(self.model_fingerprint), "bad model fingerprint")
        need(self.dtype in ("float16", "bfloat16"), "unsupported dtype")
        need(type(self.layer_names) is tuple and 0 < len(self.layer_names) <= MAX_LAYERS, "bad layer count")
        need(all(type(name) is str and IDENT.fullmatch(name) for name in self.layer_names), "bad layer name")
        need(len(set(self.layer_names)) == len(self.layer_names), "duplicate layer")
        for name, value, maximum in (("block_size", self.block_size, 256),
                                     ("kv_heads", self.kv_heads, 256),
                                     ("head_size", self.head_size, 4096)):
            need(type(value) is int and 0 < value <= maximum, "invalid " + name)
        need(self.block_bytes * len(self.layer_names) <= MAX_TRANSFER_BYTES, "single block is too large")

    @property
    def block_bytes(self):
        return 2 * self.block_size * self.kv_heads * self.head_size * 2

    @property
    def fingerprint(self):
        self.validate()
        return digest({"protocol": "dlslime-vllm033-staged/1", "wire_axes": "2NHd", **asdict(self)})

def full_prefix(prompt_tokens, block_size):
    need(type(prompt_tokens) is int and type(block_size) is int and prompt_tokens > 0 and block_size > 0, "bad prefix")
    return (prompt_tokens - 1) // block_size * block_size

def pack_blocks(layout, block_count, chunks):
    """Layer-major, then ascending logical block positions. Never sends block IDs."""
    layout.validate()
    need(type(block_count) is int and 0 < block_count <= MAX_BLOCKS, "invalid block count")
    total = block_count * len(layout.layer_names) * layout.block_bytes
    need(total <= MAX_TRANSFER_BYTES, "transfer too large")
    out = bytearray(total)
    i = 0
    for chunk in chunks:
        need(isinstance(chunk, (bytes, memoryview)) and len(chunk) == layout.block_bytes, "wrong block length")
        need(i < total, "extra block")
        out[i:i + layout.block_bytes] = chunk
        i += layout.block_bytes
    need(i == total, "missing block")
    return out

@dataclass(frozen=True)
class Offer:
    version: int
    attempt: str
    tenant: str
    generation: str
    prompt_fingerprint: str
    layout_fingerprint: str
    tokens: int
    nbytes: int
    payload_sha256: str
    expires_ns: int

    def validate(self, layout, *, attempt, tenant, generation, prompt_fingerprint, prompt_tokens, now_ns):
        need(type(self.version) is int and self.version == 1, "wrong wire version")
        for name in ("attempt", "tenant", "generation"):
            field = getattr(self, name)
            need(type(field) is str and IDENT.fullmatch(field), "invalid " + name)
        need((self.attempt, self.tenant, self.generation) == (attempt, tenant, generation), "wrong request ownership")
        need(type(self.prompt_fingerprint) is str and DIGEST.fullmatch(self.prompt_fingerprint)
             and self.prompt_fingerprint == prompt_fingerprint, "wrong prefix")
        need(self.layout_fingerprint == layout.fingerprint, "incompatible layout")
        need(type(self.expires_ns) is int and now_ns < self.expires_ns <= now_ns + 30_000_000_000, "expired or unbounded lease")
        need(type(self.tokens) is int and 0 < self.tokens <= full_prefix(prompt_tokens, layout.block_size)
             and self.tokens % layout.block_size == 0, "invalid remote token count")
        blocks = self.tokens // layout.block_size
        need(0 < blocks <= MAX_BLOCKS, "invalid remote block count")
        size = blocks * len(layout.layer_names) * layout.block_bytes
        need(type(self.nbytes) is int and 0 < self.nbytes == size <= MAX_TRANSFER_BYTES, "invalid payload length")
        need(type(self.payload_sha256) is str and DIGEST.fullmatch(self.payload_sha256), "invalid payload digest")
        return blocks

    def verify_payload(self, payload):
        """Must pass before any destination KV block is made visible."""
        need(len(payload) == self.nbytes and checksum(payload) == self.payload_sha256, "incomplete or corrupted transfer")
