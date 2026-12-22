#!/usr/bin/env bash
set -euo pipefail
u=${1:?Specify one approved physical A10 UUID}
[[ "$u" =~ ^GPU-[0-9a-f-]{36}$ ]]
IFS=', ' read -r pci minor < <(nvidia-smi -i "$u" --query-gpu=pci.bus_id,minor_number --format=csv,noheader)
[[ "$minor" =~ ^[0-9]+$ ]]
img=sha256:26a0b9eeec3868f7084e94a4075483340046a311f246868405bbe4882876bdff
name=dot-a10-abi-$(date +%s)-$$
d(){ sudo -n docker "$@"; }
space(){ df -Pm / /data | awk 'NR==2{a=$4} NR==3{print a,$4}'; }
read -r root data < <(space)
[ "$root" -ge 4900 ] && [ "$data" -ge 7500 ]
[ -z "$(nvidia-smi --query-compute-apps=gpu_uuid,pid --format=csv,noheader)" ]

cid=
cleanup(){
 rc=$?
 trap - EXIT
 if [ -n "$cid" ]; then
   [ "$(d inspect --format '{{index .Config.Labels "dev.hariag.test.owner"}}' "$cid")" = "$name" ] && d rm -f "$cid" >/dev/null
   if d inspect "$cid" >/dev/null 2>&1; then echo CLEANUP_FAILED; rc=1; else echo OWNED_CONTAINER_ABSENT; fi
 fi
 echo "SPACE_AFTER $(space)"

 echo "GPU_PROCS_AFTER $(nvidia-smi --query-compute-apps=gpu_uuid,pid --format=csv,noheader)"
 exit "$rc"
}
trap cleanup EXIT
py=$(cat <<'PY'
import ctypes, glob, importlib.metadata, os, subprocess
import torch
u=os.environ["DOT_EXPECTED_GPU"]; pci=os.environ["DOT_EXPECTED_PCI"]
lines=subprocess.check_output(["nvidia-smi","--query-gpu=uuid,pci.bus_id,driver_version","--format=csv,noheader"],text=True).strip().splitlines()
assert len(lines)==1 and lines[0].split(", ")[:2]==[u,pci], lines
dev=glob.glob("/dev/nvidia[0-9]*")
assert dev==["/dev/nvidia"+os.environ["DOT_EXPECTED_MINOR"]] and not any(glob.glob(p) for p in ("/dev/infiniband/*","/dev/kfd","/dev/dri/*")),dev
assert torch.cuda.device_count()==1
p=torch.cuda.get_device_properties(0)
assert "A10" in p.name and p.major==8 and p.minor==6
drv=ctypes.CDLL("libcuda.so.1")
v=ctypes.c_int(); assert drv.cuDriverGetVersion(ctypes.byref(v))==0
assert v.value>=13000,v.value
x=torch.arange(16,device="cuda",dtype=torch.float32)
assert (x.square()+2*x).sum().item()==1480.0
torch.cuda.synchronize()
libs=sorted({l.split()[-1] for l in open("/proc/self/maps") if "/libcuda.so" in l or "/libcudart.so" in l})
print("SINGLE_A10_ABI_PASS",p.name,p.major,p.minor,p.total_memory,"physical_driver",lines[0].split(", ")[-1],"driver_api",v.value,"torch",torch.__version__,"torch_cuda",torch.version.cuda,"vllm",importlib.metadata.version("vllm"),"loaded_libs",libs,"tensor_sum",1480.0,flush=True)
PY
)
cid=$(d create --pull=never --name "$name" --label "dev.hariag.test.owner=$name" --runtime runc --gpus "driver=nvidia,device=$u,\"capabilities=compute,utility\"" --network none --read-only --cap-drop ALL --security-opt no-new-privileges --ipc private --memory 3g --cpus 2 --pids-limit 160 --log-driver none --tmpfs /tmp:rw,nosuid,nodev,size=64m -e DOT_EXPECTED_MINOR="$minor" -e DOT_EXPECTED_GPU="$u" -e DOT_EXPECTED_PCI="$pci" -e NVIDIA_DRIVER_CAPABILITIES=compute,utility -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 --entrypoint python "$img" -c "$py")
d inspect "$cid" | EXPECT_GPU="$u" EXPECT_IMG="$img" python3 -c 'import json,os,sys;x,=json.load(sys.stdin); h=x["HostConfig"]; r,=h["DeviceRequests"]; assert x["Image"]==os.environ["EXPECT_IMG"] and x["State"]["Pid"]==0; assert h["Runtime"]=="runc" and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] and not h["Privileged"] and h["CapDrop"]==["ALL"] and not h["Binds"] and not h["PortBindings"] and not h["Devices"]; assert r["DeviceIDs"]==[os.environ["EXPECT_GPU"]] and r["Count"]==0 and r["Driver"]=="nvidia" and {item for group in r["Capabilities"] for item in group}=={"gpu","compute","utility"},r; print("PRESTART_SINGLE_UUID_GUARD_PASS")'
read -r root data < <(space)
[ "$root" -ge 4400 ] && [ "$data" -ge 7500 ]
[ -z "$(nvidia-smi --query-compute-apps=gpu_uuid,pid --format=csv,noheader)" ]
timeout --kill-after=8s 60s sudo -n docker start -a "$cid"
d inspect "$cid" --format '{{.State.ExitCode}}' | grep -x 0
