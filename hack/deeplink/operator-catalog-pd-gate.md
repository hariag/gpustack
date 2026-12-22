# Default-off operator evidence intake for the native PD preview

The ordinary Server `load_pd_deployment_resolution` is now the only assembly
point for this experiment. It already obtains the caller's authorized tenant,
cluster, candidate Workers, and official catalog. No Model or Role request
schema gains authority fields, no public write route loads this policy, and
the upstream Runner catalog is untouched.

A service operator can set `GPUSTACK_PD_OPERATOR_ENGINE_EVIDENCE_FILE` in the
Server process to a bounded JSON file in controlled directories. The loader
rejects symlinks, group/other-writable paths, invalid owner, duplicate/unknown
fields, changing bytes and invalid schema. No configured file means off.
A new operator entry is used only for an **exact** explicit immutable image
reference in built-in vLLM/NIXL Prefill or Decode, after actual tenant/cluster,
role, Worker compatibility and genuine registered AMD64/ARM64 CUDA eligibility
are checked. A matching normal official Runner entry wins.

The private row is an in-request adapter, not a saved official catalog or
CI dependency probe. It carries the independently approved measured package
versions plus receipt/config digests. A salted digest of the matched facts and
the original catalog feeds the existing native preview/commit context.
Changing the relevant policy or allowing it to expire changes the recomputed
plan. The existing Worker capability must be accompanied by the new explicit
operator-evidence capability to select a marked artifact; no Worker advertises
it in this candidate. The GPU startup gate remains closed until the protected
runtime checks the config digest/readback, scope, and device invariants.

227 isolated CPU test: real frozen product resolver and locked public Runner
wheel selected the official Router with a typed test 2P1D deployment. An
operator-approved **fixture** allowed the exact vLLM 0.33/NIXL evidence and
preserved its artifact markers. Wrong tenant/cluster/digest, mutable tags,
expiration or lack of the Worker capability received no operator facts.
Normal artifact output remains unchanged for the newly optional fields.
This is the real resolution algorithm but not live Server authorization or
measured acceptance of any real custom image; the public catalog remains
unchanged and GPU activation is not part of this candidate.
