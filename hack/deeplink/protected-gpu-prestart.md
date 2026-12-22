# Single physical GPU pre-start (create/readback/remove only)

Run only on a specifically approved idle validation accelerator, with the
existing reviewed vLLM image pinned in the probe. This creates one specially
labeled Docker object without starting it. The real physical UUID is obtained
from the device inventory without printing it. The pre-start inspect requires
non-root/nonprivileged runc, one NVIDIA UUID, Count=0, no broader device
mapping, and no port publication, and confirms PID=0. The exact object is
deleted; no model, new image, GPU compute process, network bridge or public
endpoint is created by this probe.

On 227 this pre-start gate passed for one idle A10, with no GPU process before
or after. This is **not** verification of actual device-node visibility, Worker
registration, scheduler-assigned P/D membership, model inference or release.

The Server/Worker full verification must use the real scheduler: the normal
PD RoleSpec requires replicas >=1 for each role. Do not set the Decode count
to zero or build assignment rows by hand. An isolated, properly assigned
single role can validate device visibility/engine health before a separate
cohort is permitted to serve P/D traffic. Other roles must not start until
they independently pass the same pre-start gate and private-network controls.
