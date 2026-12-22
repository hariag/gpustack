# Real official Scheduler 2P1D placement probe

This is an opt-in, standalone validation against the official model API. It
must run on an approved host using cached images and a cached model. It
starts a separate no-device Server/PG and a standard inventory-only Worker on
a newly owned internal network without any published ports, Docker socket or
model execution interface. One Worker physically sees three distinct
operator-approved NVIDIA UUIDs, with utility capabilities only. The real
Server inventory must report all and only the same devices.

The ordinary isolated org owner first sends the normal
`/v2/pd-deployments/resolve` request. It may only commit a model if the Server
returns the actual preview token and commit context. The model is a 2P1D
Qwen3-0.6B configuration, with approved read-only local model contents and no
generated public route. A positive result needs real Server-created P/D
members, a common server-issued group, a revision, the registered owner and
Worker, and three distinct actually enumerated device slots. Delete the
disposable model through the normal API, then remove only this run's objects
and credentials.

## 227 observations

1. A genuine three-device inventory and normal PD preview/commit initially
   produced Server-owned PD member rows and a revision. Placement did not
   succeed: the filesystem check was attempted before the Worker tunnel
   connected; the Worker transiently became unreachable and the Scheduler
   reported zero placements for three required. The isolated model DELETE
   was accepted and the scope was removed.
2. Using the existing normal direct Worker path on the same private network,
   and explicitly avoiding inherited external HTTP proxy environment for the
   test health request, the standard Worker API returned HTTP 200 and its
   three-device inventory matched. The official preview withheld the commit
   token: router catalog image unavailable, engine version unconfirmed and
   connector dependency unconfirmed. The fixture refused creation and removed
   the run's objects. No model or GPU computation was started.

These checkpoints do not prove a Scheduler placement, model readiness,
protected native Worker model cleanup or 2P1D. To proceed, provide the
official Router artifact and verified engine build/version/dependency evidence
to the ordinary Server catalog/recipe mechanism. Do not forge an authority
token, revision or placement, or substitute the experimental DLRouter image
for the vLLM Router without an explicit supported recipe.
