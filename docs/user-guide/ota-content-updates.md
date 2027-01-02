# OTA Content Updates

TokenFlash includes a local catalog, deployment recipes and inference backend definitions. The service can also read updated content from a configured OTA server.

Remote OTA is disabled by default. Set the server option `--ota-server-url` or `TOKENFLASH_OTA_SERVER_URL` to the trusted base URL that hosts your release files. In disconnected installations, use the embedded sources or a local catalog file. The following OTA controls apply only if a source is configured.

Only platform administrators can use **Manage Sources**. Open **Model Service > Catalog** for catalog sources or **Model Service > Backends** for backend and router sources.

## What Updates Over the Air

| Content | What the OTA server publishes |
| --- | --- |
| Model catalog | New and revised catalog entries and a separate `model-recipes.yaml` document |
| Community Backend Marketplace | New and revised community backend definitions |
| Built-in backend versions | New versions, and their images, for built-in backends such as vLLM and SGLang |
| Built-in router versions | Router image versions for deployments with separate prefill and decode roles |

A custom **source** normally replaces the corresponding content. A model catalog can also include platform entries or use the platform’s deployment recipes.

| Source | Serves | Auto-updates |
| --- | --- | --- |
| `URL` | A file the server fetches and stores. | Optional |
| **YAML File** | A file you paste in. Model catalog only. | No |
| **Embedded** | Only what this release was packaged with. No network access. | No |

With an OTA server configured, leaving a source empty follows that server. The UI marks this source as **Official**. For the model catalog, TokenFlash keeps checking the official source if your catalog sets `include_platform_entries: true` or omits `recipes`. The catalog and recipe documents update independently. To replace both, leave `include_platform_entries` off and supply `recipes` (an empty list disables platform recipes). To stop all OTA network requests, select **Embedded** for every content source.

A **Source URL** of your own has to meet these conditions:

- It must be `http(s)`, and it must not carry credentials.
- It must point at the file itself, not at a repository page.
- The file must use UTF-8. TokenFlash limits each download to 16 MiB after HTTP decompression. The same limit applies to official OTA documents.

The file is fetched by the server, so no worker needs access to that address.

## Configure the Catalog Source

1. Navigate to the **Model Service > Catalog** page.
2. Click the **Manage Sources** button.
3. In **Catalog Source**, select how to provide a custom catalog.

    - `URL`: fill in **Source URL**.

        ![Screenshot: the Catalog Source drawer with a URL source](../assets/ota-content-updates/1-catalog-source-url.png)

    - **YAML File**: paste the content into **Content**, or click **Import** to load a file into the editor.

        ![Screenshot: the Catalog Source drawer with the Yaml File editor](../assets/ota-content-updates/2-catalog-source-yaml.png)

4. Click **Save**.

!!! note

    Start with a copy of the current file. If an OTA server is configured, select **YAML File** and click **Official File** to download the published version. In `URL` mode, copy the address from **Source URL** when available. Offline installations can import a local YAML file directly.

## Configure the Backend Sources

The three tabs have independent sources and update schedules.

1. Navigate to the **Model Service > Backends** page.
2. Click the **Manage Sources** button.
3. In **Backend Source**, select the relevant tab.
    - **Built-in Backend** lists versions and images for engines including vLLM, SGLang, MindIE, and VoxBox.
    - **Community Backend** contains the community marketplace definitions.
    - **Built-in Router** provides the PD router version catalog (`router.py.json`). To change where images are pulled from, use the registry settings.
4. To specify a custom source, select `URL` and enter the **Source URL**. All three tabs accept URLs only.
5. Click **Save** on the current tab. Each tab is saved separately.

![Screenshot: the Backend Source drawer with the selected source](../assets/ota-content-updates/3-backend-source.png)

!!! warning

    If an update would remove a backend version that a deployment still uses, the save is refused and the message lists the models. Scale those models to zero first, or move them onto a version the new file still carries, then save again.

!!! note

    A community backend the new file no longer carries is kept as a custom backend when it is enabled or carries a version you added by hand, so the models on it keep running. A source that publishes it again turns it back into a community backend, though you enable it again yourself. One that is disabled and untouched is removed instead, so a `default_env` you had edited on it is not restored when it comes back.

## Control the Update Schedule

Each source has its own update settings:

- **Auto-update**: whether to check for updates automatically at a fixed interval. It is on by default while a kind follows the OTA server. After you switch to a `URL` of your own it is off by default, so select it yourself.
- **Update Interval (hours)**: appears once **Auto-update** is selected. It is the interval between automatic checks, 12 hours by default, and you can change it.
- **Update Now**: check once immediately, without waiting for the interval.

After you change **Source URL**, click **Save**. It stores the new address and fetches it right away. Nothing is downloaded again when the content has not changed.

!!! note

    An OTA server that is temporarily unreachable does not affect service. The content already fetched keeps being served, the error is recorded, and the next attempt follows within the hour. A cluster that has never reached the OTA server serves the embedded content. That content is complete, it just does not include anything published after your current TokenFlash version.

## Stop Updates and Serve Embedded Content

Clearing **Auto-update** only stops the checks, and the content already fetched is still served. To stop serving fetched content altogether, choose **Embedded** and save. That kind then serves only what the release was packaged with, the same as a fresh offline install.

Switch to **Embedded** when, for example, a catalog entry does not suit your cluster, or the images of some backend versions cannot be pulled in your environment.

- **No configuration is lost.** The URL and the content you entered are kept, they are only taken out of service. Choose `URL` or **YAML File** again to restore them.
- **No network is needed.** You can switch to **Embedded** even when the file you want to stop using is already unreachable.
- It affects this one kind of content, takes effect immediately on every server, and needs no restart.
- **Reset to Official Source** clears your entries and restores the default source. Remote checks require a configured OTA server.

!!! warning

    Switching to **Embedded** leaves fewer backend versions available, so it can be refused in the same way. Before switching, check that no deployment still uses a version that only the fetched content carries.
