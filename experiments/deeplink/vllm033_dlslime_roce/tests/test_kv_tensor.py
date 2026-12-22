from unittest import TestCase
import torch
from kv_wire import Layout, Offer, checksum
from kv_tensor import TensorCodec

class TestTensor(TestCase):
    def test_roundtrip_with_explicit_different_axis_order(self):
        l = Layout("a"*64, 4, 2, 3, "float16", ("l0", "l1"))
        a = torch.arange(2 * 5 * 4 * 2 * 3, dtype=torch.float16).reshape(2, 5, 4, 2, 3)
        P = {"l0":a, "l1":a.clone()+100}
        D = {"l0":torch.full((6,2,4,6),-1,dtype=torch.float16), "l1":torch.full((6,2,4,6),-2,dtype=torch.float16)}
        p = TensorCodec(l, P, block_axis=1, allow_cpu_for_tests=True)
        d = TensorCodec(l, D, block_axis=0, allow_cpu_for_tests=True)
        payload = bytes(p.pack([3, 1]))
        offer = Offer(1,"r","t","g","b"*64,l.fingerprint,8,len(payload),checksum(payload),10)
        with self.assertRaises(ValueError):
            d.load(offer, b"x"+payload[1:], [4,2])
        self.assertTrue(torch.all(D["l0"] == -1))
        d.load(offer,payload,[4,2])
        self.assertEqual(bytes(d.pack([4,2])), payload)
        self.assertTrue(torch.all(D["l0"][[0,1,3,5]] == -1))
        self.assertTrue(torch.all(D["l1"][[0,1,3,5]] == -2))
        for ids in [[4,4],[-1,2],[6,2],[True,2],[]]:
            with self.assertRaises(ValueError):
                d.load(offer,payload,ids)
        with self.assertRaises(ValueError):
            TensorCodec(l, P, block_axis=1)
        with self.assertRaises(ValueError):
            TensorCodec(l, P, block_axis=0, allow_cpu_for_tests=True)

    def test_observed_triton_hnd_stride_canonicalizes_kv(self):
        l = Layout("f"*64, 16, 8, 128, "float16", ("l0",))
        h,n,c = 8,16,256
        src = torch.empty_strided((2,h,n,c),(h*n*c,c,h*c,1),dtype=torch.float16)
        canon = (torch.arange(2*n*h*c//2).reshape(2,n,h,c//2)%917).to(torch.float16)
        src[1].copy_(canon.permute(2,1,0,3).reshape(h,n,c))
        dst = torch.empty_strided((2,h,n,c),(h*n*c,c,h*c,1),dtype=torch.float16).fill_(-1)
        p = TensorCodec(l, {"l0":src}, block_axis=0, physical_format="triton_bht2d", allow_cpu_for_tests=True)
        d = TensorCodec(l, {"l0":dst}, block_axis=0, physical_format="triton_bht2d", allow_cpu_for_tests=True)
        payload = bytes(p.pack([1]))
        self.assertEqual(payload, canon.contiguous().view(torch.uint8).numpy().tobytes())
        offer = Offer(1,"r","t","g","b"*64,l.fingerprint,16,len(payload),checksum(payload),10)
        d.load(offer,payload,[0])
        self.assertTrue(torch.equal(dst[0],src[1]))
        self.assertTrue(torch.all(dst[1]==-1))
        with self.assertRaises(ValueError):
            TensorCodec(l, {"l0":src.contiguous()}, block_axis=0, physical_format="triton_bht2d", allow_cpu_for_tests=True)

    def test_alias_and_dtype_reject(self):
        l = Layout("a"*64, 4, 2, 3, "float16", ("l0", "l1"))
        a = torch.zeros((5,2,4,6),dtype=torch.float16)
        with self.assertRaises(ValueError):
            TensorCodec(l, {"l0":a, "l1":a}, block_axis=0, allow_cpu_for_tests=True)
        with self.assertRaises(ValueError):
            TensorCodec(l, {"l0":a, "l1":a.float()}, block_axis=0, allow_cpu_for_tests=True)
        shared = torch.zeros((10,2,4,6),dtype=torch.float16)
        TensorCodec(l, {"l0":shared[:5], "l1":shared[5:]}, block_axis=0, allow_cpu_for_tests=True)
        with self.assertRaises(ValueError):
            TensorCodec(l, {"l0":shared[:5], "l1":shared[4:9]}, block_axis=0, allow_cpu_for_tests=True)
