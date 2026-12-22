# Read-only static fixture preflight for the private Runtime review

This is **not a private Docker run**. No image was built, imported or
removed; no daemon, Worker, model, container or network was started.
Snapshot on 227: 4921 MiB root free, 7800 MiB data free; the prior
private Runtime scope and its probe container were absent.

## Measured existing source

The local image inventory did not contain an Alpine/BusyBox/pause/
Distroless base. Do not retry the 22.1 MB nginx graph/import that hit
the earlier guard. Ubuntu's locally verified `busybox-static`
`1:1.30.1-4ubuntu6.5` amd64 package is already installed; APT policy
identifies Ubuntu focal-updates and focal-security main, and
`dpkg -V busybox-static` returned no differences. `/bin/busybox` is
a 2,172,376-byte stripped x86-64 ELF with no interpreter and no NEEDED
shared objects. Applets sleep, sh/ash, grep and id are available.
Binary SHA-256
`bd8c35cdab9516d57ec336278142deec289911ad4a2d14e7abaf82c169403cef`.

A deterministic read-only archive stream containing just
`bin/busybox` is 2,181,120 bytes (SHA-256
`3890e6b9e4102127522e9d5f7421cf74073b46640fd15e836e7e692ff2461077`);
the deterministic compressed stream is 1,074,953 bytes. Measured by
the following stream, with no file or image written:

```sh
tar --format=ustar --mtime='@0' --owner=0 --group=0 --numeric-owner -C / -cf - bin/busybox
```

## Next admission rules, not claimed passes

A separate authorized attempt could import that exact one-file rootfs
as an experimental **local** image with explicit non-root UID:GID
65534:65534 and fixed BusyBox sleep entrypoint. It is not an official
container image or a supported product GPU model. Keep the private runc
daemon, auth/identity scope, real PostgreSQL and ordinary Worker gate
unrelated. Record full runtime IDs for the actual upstream pause,
init and run object sites; require all exact-ID create/inspect/start,
freeze-before-start, and stop/remove/typed NotFound results. Independently
exercise the native rejection of autonomous restart/health helper before
any mutation. An ordinary single container does not meet this bar.

Retain the hard 120 MiB own-scope limit; mandatory free-space gates
stay root at least 4800 MiB before start, at least 4400 during (the prior
attempt used the more conservative 4920 startup check) and data at
least 7500 throughout. Proposed cumulative admission gates in the
same measurements are **48 MiB** after both idle private daemons,
**64 MiB** after full import and **104 MiB** after native three-container
peak, leaving spare within the 120 MiB hard stop. Four known VFS
rootfs copies budget about 8.4 MiB before filesystem/metadata overhead.
Stop if any stage exceeds its measured cap; report which guard failed,
restore clean private state, and never lower safety limits. Runtime
graph, daemon metadata and live VFS copy sizes are unmeasured; these
are stage limits, not a claim that storage is available. No scope
was started for this preflight.

## Version continuity and maintenance

Official Runtime tag `v0.2.13.post2` resolves to upstream commit
`88f5f2283cc9137d9c058842b52492a0aaba64d9` and official Docker source blob
`9dcdbeeecad8650cb181bcd8205d2ce8b25c83c9`. GPUStack cumulative source
`0e3a22f9dd70cdc9f5c60796b6c429a8e80c34b2` keeps exact release requirement
`gpustack-runtime==0.2.13.post2` with uv.lock blob
`45b67cf0fb037f950692d0f2637dfa54ac124874`. The patch-review branch
adds only review docs/patch/probe, not an actual dependency change.
Prefer an official release with this capability. If the owner
authorizes maintaining a temporary fork, pin an immutable upstream
commit, child patch commit, uniquely named PEP 440 local build
(for example `0.2.13.post2+hariag.1`), exact wheel SHA-256 and explicit
private index/source in a separate opt-in image lock. Check resolver
cannot substitute the wheel into the default branch build, and retain
the official default lock until actual Worker/daemon gates and fork
maintenance are separately agreed. Neither a fork nor a wheel is
requested or produced in this preflight.
