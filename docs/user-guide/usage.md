# Usage and billing { #usage }

The **Usage** page reports how your TokenFlash resources are consumed over time — LLM
tokens, GPU/CPU instance runtime, and storage capacity — so you can track adoption,
attribute consumption to users, and reason about cost.

## Accessing the Usage Page

1. Open **Usage & Billing → Usage** and choose the workspace to review.
2. Select **Tokens** or another available tab, then set the date range and filters.

**Tokens** reports input, cache hits and output. Cached input is part of input, so add only input and output for the total. **Media** shows supported operations, with request counts separate from quantities such as images and transcribed seconds.

When the GPU service views are available, **Summary** compares usage trends, **GPU Instances** reports runtime, **Storage** reports allocated capacity over time, and **Resource Events** explains the resource state changes behind the totals.

## What gets metered

| Resource          | Metered while…                                                                                   | Bucket granularity |
| ----------------- | ------------------------------------------------------------------------------------------------ | ------------------ |
| Tokens            | An inference request is served through the gateway.                                              | Daily              |
| GPU/CPU instances | The instance is in a running (metered) phase. A **Stopped** or deleted instance does not accrue. | Hourly             |
| Storage           | From creation to deletion — capacity is metered regardless of whether it is attached.            | Hourly             |

## Visibility

Usage follows the caller’s workspace and role (see [User Management](user-management.md)).

- **Platform administrators** can review all organizations in the platform view. Selecting an organization narrows the scope.
- **Organization owners** can review consumption and filter by user within the selected organization. Owning a personal workspace grants no access to other users’ data.
- **Members** see their own consumption. **My Requests** is for callers without organization-wide usage access. Administrators and owners use **Gateway → Audit** in their permitted scope.

Request details follow the consumer that paid for the request. Sharing a model does not grant its owner access to the consuming organization’s request history. Login and permission changes belong in **Access Control → Audit logs**, separately from inference requests.

## Billing and exchange rates { #billing-and-exchange-rates }

Open **Usage & Billing → Billing → Exchange rates** to check the rate version. The language selects the display currency. Chinese uses CNY (元), English USD, Japanese JPY (円), and Korean KRW (원). The contractual currency still determines settlement and budget debits.

- Rate cards, subscription prices and estimates use the current rate. A charge locks its rate version when it settles. Changing a rate affects later settlements only. Amounts already settled keep their original equivalents.
- The system converts each settled charge at its own rate before summing. A historical amount without a rate snapshot stays in the original currency. Never combine unlike currencies into one numeric total.
- To publish a change, sign in as a platform administrator and select **All organizations**. Enter the CNY value of one unit of each foreign currency you want to change. Provide a reason or source, review the changes, then publish. If another administrator has published a newer version, reload the latest rates and check your entries again.

For example, two CNY 56 charges settled at 7 and 8 CNY per USD display as USD 8 and USD 7. The combined amount remains USD 15 after later rate changes. This example uses illustrative rates.

## Common controls

Available controls vary by tab. Resource Events and My Requests have their own filters.

- **Date range** — the reporting window. Defaults to the last 30 days.
- **Filter by user** — restrict to specific users (platform administrators and organization owners in the selected scope).
  The Tokens tab additionally offers **Filter by model** and **Filter by API key**.
- **Refresh** — re-fetch with the current filters.
- **Metric** — which value the trend chart and KPI sort use (e.g. GPU Hours vs Instance Hours).
- **Group by** — split the trend chart into one series per group (e.g. per instance type).
- **Granularity** — the trend bucket. GPU Instances and Storage support
  **Hour / Day / Week / Month**; Tokens supports **Day / Week / Month** only (token usage is a
  daily rollup, so it has no hourly bucket).
- **Export** (download icon, available on Tokens / GPU Instances / Storage) — opens a preview
  of the current filtered breakdown and lets you download it.

## Metric definitions

| Metric                                                        | Meaning                                                                                                             |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| **Input Tokens**                                              | Prompt tokens. **Input Cached Tokens** is the subset served from the prompt cache.                                  |
| **Output Tokens**                                             | Completion tokens generated.                                                                                        |
| **Total Tokens**                                              | Input + Output.                                                                                                     |
| **Instance Hours**                                            | Wall-clock instance runtime: Σ(uptime) regardless of how many cards the instance holds.                             |
| **GPU Hours**                                                 | Accelerator runtime: Σ(uptime × GPU card count). A 2-GPU instance run for 1 hour = 2 GPU Hours but 1 Instance Hour. |
| **GB-Days**                                                   | Provisioned storage over time: capacity (GB) × days held.                                                           |
| **GB-Hours**                                                  | Same as GB-Days, expressed per hour.                                                                                |
| **Active Instances** / **Active Storages** / **Active Users** | Resources that are still live (not **Deleted**) within the window.                                                  |
| **Last Active**                                               | The most recent bucket in which the resource accrued usage.                                                         |

!!! note

    Deleted resources keep their historical usage — a deleted model, instance, or storage
    still appears in the tables (flagged **Deleted**) and contributes to the totals, but it is
    no longer counted as **Active**.

## Summary

![Usage Summary](../assets/usage/usage-summary.png)

The Summary tab compares token consumption, media usage, compute and storage over the selected period. Sections depend on the available services and records.

## Tokens

![Usage Tokens](../assets/usage/usage-tokens.png)

Token consumption from LLM inference. KPIs across the top: **Input / Output / Total Tokens**,
**API Requests**, and **Models Used**.

The bottom section groups the detail table three ways:

- **Models** — per model: Input Tokens / Input Cached Tokens / Output Tokens / Total Tokens, API Requests, Last Active.
- **Users** — per user (platform administrators and organization owners in the selected scope).
- **API Keys** — per API key.

## Media

Filter by model, user or API key to compare generated images, generated videos, synthesized characters and transcribed seconds. API request count is reported separately from output quantity.

![Media](../assets/usage/usage-media.png)

## GPU Instances

![Usage GPU Instances](../assets/usage/usage-gpu-instances.png)

GPU and CPU instance runtime. KPIs: **GPU Hours**, **Instance Hours**, **Active Instances**,
**Active Users**. Choose **GPU Hours** or **Instance Hours** as the chart metric, and group the
trend by **instance type**, **instance**, or **user**.

The detail table groups by:

- **Instance Types** — per instance type: GPU Hours, Instance Hours, Active Instances, Last Active.
- **Instances** — per individual instance.
- **Users** — per user (platform administrators and organization owners in the selected scope).

!!! note

    CPU instances have no accelerator, so they contribute to **Instance Hours** but
    not to **GPU Hours**.

## Storage

![Usage Storage](../assets/usage/usage-storage.png)

Storage capacity usage. KPIs: **GB-Days**, **GB-Hours**, **Active Storages**,
**Active Users**. Choose **GB-Days** or **GB-Hours** as the chart metric and group by **storage**
or **user**.

The detail table groups by:

- **Storage** — per volume: Type, Capacity, GB-Days, GB-Hours, Last Active.
- **Users** — per user (platform administrators and organization owners in the selected scope).

!!! note

    Because storage is metered from creation to deletion regardless of attachment, storage that
    exists but is idle still accrues GB-Days/GB-Hours.

## Resource Events

![Usage Resource Events](../assets/usage/usage-resource-events.png)

The lifecycle audit log behind the compute and storage numbers — one row per metering-relevant
transition. Useful for explaining why a number looks the way it does.

Filters: **date range**, **resource type** (GPU Instance / Storage), **event type**, and a fuzzy
**resource name** search.

## Timezone

All dates and times on the Usage page — trend buckets, **Last Active**, and resource-event
times — are shown in a single configurable **rollup timezone**, so every tab lines up on the same
calendar boundaries. It is controlled by the `TOKENFLASH_TIMEZONE` server environment
variable (the legacy `TOKENFLASH_USAGE_ROLLUP_TIMEZONE` still works as a deprecated alias) and
defaults to the server's OS local timezone. See
[Environment Variables](../environment-variables.md#usage-tracking-configuration) for details,
including the note on Daylight Saving Time.

## Data retention

Token, compute, and storage rollups are retained for about 13 months, after which they are moved
to archive tables by a background job. Retention windows and archive schedules are configurable
via the `TOKENFLASH_*_RETENTION_MONTHS` and `TOKENFLASH_*_ARCHIVE_CRON` environment variables.

## Asynchronous video quantity sources

The Gateway Audit and My Requests views show the source of settled clip counts,
total duration (seconds), and resolution (pixels). The upstream-reported source
means that a completion report supplied the quantity, not that TokenFlash inspected
the video bytes. Request fallback includes the creation-time parameters or
protocol defaults; a mixed duration combines reported per-clip duration with
requested count, or requested duration with reported count. An unknown duration
or resolution is not a known zero. Older or synchronous usage without a
provenance record is shown as source not recorded, rather than inferred from
the numbers. Source and storage-limit indicators are also appended to audit and
own-request exports; they do not alter usage quantities, prices, or rollups.

If a quantity reaches the storage limit, its raw value may have been larger.
Very large numbers can be approximate in the browser or numeric XLSX cells;
use the raw CSV for exact stored integer counts, and the source and limit fields
for interpretation.

!!! warning "Server upgrade and rollback"

    The audit archive copies the columns known to the running Server. Before
    allowing any new Server to settle video jobs with provenance, stop all
    earlier Server processes (including the archive leader), migrate both
    audit tables, and start only the upgraded Server replicas. Do not run an
    older archive process against a database containing provenance, since it
    may omit the new column while moving rows. A rollback must retain the
    recorded provenance and use a compatible archive process; merely rolling
    back the schema revision keeps the column but does not make old archive
    code compatible. If that cannot be ensured, keep archival stopped and
    prepare a reviewed forward repair before resuming. Preserve existing
    audit data and verify hot/archive readback during the maintenance window.
