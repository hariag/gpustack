# Installation via Docker

## Prerequisites

**TokenFlash server:**

- [Docker](https://docs.docker.com/engine/install/) must be installed. Docker Desktop (Windows and macOS) is also supported.

**TokenFlash workers:**

- [Docker](https://docs.docker.com/engine/install/) must be installed. Docker Desktop is **not** supported.
- Only Linux is supported for TokenFlash worker nodes. If you use Windows, consider using WSL2 and avoid using Docker Desktop. macOS is not supported for TokenFlash worker nodes.
- Ensure the appropriate GPU drivers and container toolkits are installed for your hardware. See the [Installation Requirements](./requirements.md) for details.

## Install TokenFlash Server

Run the following command to install and start the TokenFlash server using Docker:

For a source installation, use the versioned server and worker image you built or verified in your registry. Set `TOKENFLASH_IMAGE` to its full image reference on each host before running these examples.

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --stop-timeout 60 \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    "${TOKENFLASH_IMAGE:?}"
```

!!! note

    TokenFlash v2 uses a single unified container image for all GPU device types.

## Startup

Check the TokenFlash container logs:

```bash
sudo docker logs -f tokenflash
```

Once the server is up, open `http://your_host_ip` in a browser to access the TokenFlash UI.

The first-login command uses the Docker Compose container name `tokenflash-server`. For the `docker run` example above, replace it with `tokenflash`. If you chose a different name, use the server container name or ID shown by `docker ps`.

Log in with username `admin` and the default password. Retrieve the initial password with:

```bash
sudo docker exec -it tokenflash \
    cat /var/lib/tokenflash/initial_admin_password
```

## Add GPU Clusters and Worker Nodes

Please follow the UI instructions on the `Clusters` and `Workers` pages to add GPU clusters and worker nodes.

## Custom Configuration

The following sections describe examples of custom configuration options when starting the TokenFlash server container. For a full list of available options, refer to the [CLI Reference](../cli-reference/start.md).

### Enable HTTPS with Custom Certificate


```diff
 sudo docker run -d --name tokenflash \
     ...
     -p 80:80 \
+    -p 443:443 \
     --volume tokenflash-data:/var/lib/tokenflash \
+    --volume /path/to/cert_files:/path/to/cert_files:ro \
+    -e TOKENFLASH_SSL_KEYFILE=/path/to/cert_files/your_domain.key \
+    -e TOKENFLASH_SSL_CERTFILE=/path/to/cert_files/your_domain.crt \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

`TOKENFLASH_SSL_CERTFILE` should contain the server certificate followed by any
intermediate certificates. When the server certificate is signed by a private
CA, also add its PEM CA bundle so worker and benchmark containers can verify
the server automatically:

```diff
 sudo docker run -d --name tokenflash \
     ...
+    -e TOKENFLASH_SSL_CA_CERTFILE=/path/to/cert_files/ca-bundle.crt \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

For a self-signed server certificate, the certificate file itself is used when
no separate CA bundle is configured. Certificates issued by public CAs require
no additional CA configuration.

The registration command includes a SHA-256 checksum of the bootstrap CA bundle.
The worker checks this checksum before installing a bundle downloaded without TLS
verification. This is not certificate pinning: if the server already passes normal
TLS verification, the worker uses the existing trust store without downloading or
checking the bootstrap bundle.

The worker first tries to install the verified CA into the system trust store.
If that store cannot be updated or the worker's TLS client uses a different
bundle, the worker uses a temporary merged bundle via `SSL_CERT_FILE` for its
process and child processes. Existing operator-provided certificates are retained;
replacing an injected bootstrap CA does not retain earlier injected bundles.

As a last resort, when the server certificate cannot be verified on a worker at
all, start that worker with `--insecure-tls` (or `TOKENFLASH_INSECURE_TLS=true`)
to skip certificate verification on its connection to the server. Traffic stays
encrypted but is no longer protected against interception, so use it only on
trusted networks. See [CLI Reference](../cli-reference/start.md).

### Using an External Database

By default, TokenFlash uses an embedded PostgreSQL database. To use an external database such as PostgreSQL or MySQL, set the `TOKENFLASH_DATABASE_URL` environment variable or use the `--database-url` argument when starting the TokenFlash container. See [Database Requirements](requirements.md#database-requirements) for the list of compatible databases and verified versions.

```diff
 sudo docker run -d --name tokenflash \
     ...
     --volume tokenflash-data:/var/lib/tokenflash \
+    -e TOKENFLASH_DATABASE_URL="postgresql://username:password@host:port/dbname" \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

### Configure External Server URL

If you use a cloud provider to provision workers, set the external server URL for worker registration to ensure that workers can connect to the server correctly.

```diff
sudo docker run -d --name tokenflash \
    ...
+   -e TOKENFLASH_SERVER_EXTERNAL_URL="https://your_external_server_url" \
    "${TOKENFLASH_IMAGE:?}"
    ...
```

### Additional Trusted CAs

If TokenFlash needs to communicate with services that use certificates issued by a private or corporate CA (e.g., a self-hosted Identity Provider, a Hugging Face mirror, or an internal API endpoint), mount the CA certificate into the container under `/usr/local/share/ca-certificates/`. TokenFlash will automatically import the mounted CA certificates during startup and add them to the system trust store.

```diff
 sudo docker run -d --name tokenflash \
     ...
     --volume tokenflash-data:/var/lib/tokenflash \
+    --volume /path/to/custom-root-ca.crt:/usr/local/share/ca-certificates/custom-root-ca.crt:ro \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

!!! note

    The CA certificate must be PEM-encoded with a `.crt` extension. You can mount multiple CA certificates by adding additional `--volume` flags.

## Installation via Docker Compose

### Prerequisites

- [Docker Compose](https://docs.docker.com/compose/install/) must be installed.
- [Required ports](./requirements.md#port-requirements) must be available.

### Deployment

The Docker Compose files and configuration files are maintained in the TokenFlash repository (`docker-compose/`).

Set `TOKENFLASH_REPOSITORY` to your repository URL and `TOKENFLASH_REF` to a verified release tag or branch for this version.

```bash
git clone --branch "$TOKENFLASH_REF" --single-branch "$TOKENFLASH_REPOSITORY" tokenflash
cd tokenflash/docker-compose
```

Start the TokenFlash server:

```bash
sudo env TOKENFLASH_IMAGE="${TOKENFLASH_IMAGE:?}" docker compose -f docker-compose.server.yaml config --images
sudo env TOKENFLASH_IMAGE="${TOKENFLASH_IMAGE:?}" docker compose -f docker-compose.server.yaml up -d
```

Once the server is up, open `http://your_host_ip` in a browser to access the TokenFlash UI.

Log in with username `admin` and the default password. Retrieve the initial password with:

```bash
sudo docker exec -it tokenflash-server cat /var/lib/tokenflash/initial_admin_password
```

For built-in and external observability options, see [Observability](../user-guide/observability.md).
