"""Strict dense MHA KV packing for an explicitly identified physical block axis."""
import sys
import torch

from kv_wire import MAX_BLOCKS, need, pack_blocks

class TensorCodec:
    def __init__(self, layout, tensors, *, block_axis, physical_format="explicit_2thd", allow_cpu_for_tests=False):
        layout.validate()
        need(sys.byteorder == "little", "unsupported endianness")
        need(block_axis in (0, 1), "block axis must be explicit")
        need(physical_format in ("explicit_2thd", "triton_bht2d"), "unsupported physical format")
        self._is_triton = physical_format == "triton_bht2d"
        self._triton_page = (layout.kv_heads, layout.block_size, 2 * layout.head_size)
        if self._is_triton:
            need(block_axis == 0, "TRITON_ATTN block axis must be zero")
        need(set(tensors) == set(layout.layer_names), "unexpected layer set")
        self._tensors = []
        dtype = getattr(torch, layout.dtype)
        page_shapes = {(2, layout.block_size, layout.kv_heads, layout.head_size),
                       (2, layout.block_size, layout.kv_heads * layout.head_size)}
        storage_ranges = {}
        blocks = None
        for name in layout.layer_names:
            t = tensors[name]
            need(isinstance(t, torch.Tensor) and t.dtype == dtype, "wrong cache dtype")
            need(t.is_cuda or allow_cpu_for_tests, "GPU cache required")
            need(t.ndim in (4, 5), "unsupported cache rank")
            page = tuple(t.shape[:block_axis]) + tuple(t.shape[block_axis+1:])
            if self._is_triton:
                h, n, c = self._triton_page
                need(page == self._triton_page and tuple(t.stride()) == (h*n*c, c, h*c, 1),
                     "unexpected TRITON_ATTN shape/strides")
            else:
                need(page in page_shapes, "unexpected per-block axes")
            count = t.shape[block_axis]
            need(1 <= count and (blocks is None or blocks == count), "inconsistent slot count")
            blocks = count
            storage = t.untyped_storage()
            ptr = storage.data_ptr()
            need(ptr and all(x >= 0 for x in t.stride()), "invalid storage range")
            byte_size = t.element_size()
            low = t.storage_offset()*byte_size
            high = low + (1 + sum((d-1)*stride for d,stride in zip(t.shape,t.stride())))*byte_size
            need(0 <= low < high <= storage.nbytes(), "cache spans outside storage")
            key = (t.device, ptr)
            occupied = storage_ranges.setdefault(key, [])
            need(all(high <= x or y <= low for x,y in occupied), "overlapping layer KV storage")
            occupied.append((low,high))
            self._tensors.append((t, page))
        self._blocks = blocks
        self._axis = block_axis
        self._layout = layout
        self._dtype = dtype

    def _ids(self, ids):
        need(type(ids) in (tuple, list) and 0 < len(ids) <= MAX_BLOCKS, "invalid slot count")
        need(all(type(i) is int and 0 <= i < self._blocks for i in ids), "slot out of range")
        need(len(set(ids)) == len(ids), "duplicate slot")

    def pack(self, ids):
        self._ids(ids)
        def chunks():
            for tensor, _ in self._tensors:
                for i in ids:
                    block = tensor.select(self._axis, i).detach()
                    if self._is_triton:
                        h, n, c = self._triton_page
                        block = block.reshape(h,n,2,c//2).permute(2,1,0,3)
                    block = block.contiguous()
                    yield block.view(torch.uint8).cpu().numpy().tobytes()
        return pack_blocks(self._layout, len(ids), chunks())

    @torch.no_grad()
    def load(self, offer, payload, ids):
        self._ids(ids)
        need(offer.layout_fingerprint == self._layout.fingerprint, "wrong packet layout")
        need(offer.tokens == len(ids) * self._layout.block_size, "wrong slot count for offer")
        need(offer.nbytes == len(self._tensors) * len(ids) * self._layout.block_bytes, "wrong packet length")
        need(type(payload) is bytes, "commit requires an immutable packet")
        offer.verify_payload(payload)
        x = torch.frombuffer(bytearray(payload), dtype=torch.uint8).view(self._dtype)
        step = self._layout.block_bytes // x.element_size()
        at = 0
        for tensor, shape in self._tensors:
            for i in ids:
                target = tensor.select(self._axis, i)
                chunk = x[at:at+step]
                if self._is_triton:
                    h,n,c = self._triton_page
                    chunk = chunk.reshape(2,n,h,c//2).permute(2,1,0,3)
                target.copy_(chunk.reshape(shape), non_blocking=False)
                at += step
        for device in {t.device for t, _ in self._tensors if t.is_cuda}:
            torch.cuda.synchronize(device)
