# Private two-process recovery acceptance

This fixture starts a new disposable PostgreSQL 17, a CPU llama.cpp worker and
separate TLS application processes in a completely isolated container. Run it
only in an owned fresh Linux test container with no network except loopback,
no GPU devices, a writable temporary area, required GPUStack Python dependencies
and PostgreSQL in the image, and independently verified read-only llama.cpp
binaries and synthetic Qwen3-0.6B GGUF mounts at `/engine` and `/model.gguf`.
Do not run on a user's machine or against a running GPUStack/DB. All identities,
credentials and certificate keys are newly generated fixture data. Product
migrations apply only to a PostgreSQL process created by the fixture itself.

Mount or stage the exact review source on the fixture's Python import path.
Copy both Python files to a fresh test directory along with
`docs/design/workspace-usage-journal-pilot.sql` as `journal.sql` and
`docs/design/workspace-submission-recovery-pilot.sql` as `submission.sql`.
Invoke `python3 restart.py` within that isolated container. Do not replace
the source with a default GPUStack installation. The fixture explicitly uses
the private ingress factory with an isolated journal and synthetic identities.
The fixture records independent SQL row counts and observed native engine jobs,
kills only child test processes at defined barriers, and stops the temporary
worker and PostgreSQL on exit. The runner/host must remove its disposable
container. The expected final test marker is
`FORMAL_HTTPS_TWO_PROCESS_REAL_QWEN_RECOVERY_PASS`. This is not a deploy or a
browser test. Before passing, the fixture also validates the build flags,
legacy refusal, exact allowed paths, abandoned-reference expiry, status without
target selection, and the cross-process prepare cap.
