# Development Guide

## Prerequisites

Use Python 3.11 or 3.12, Bash, Make and Helm. Create an isolated PostgreSQL or MySQL database for development. Use your local secret manager to inject its connection URL as `TOKENFLASH_DATABASE_URL` in the current shell. Keep the value out of the source tree and issue reports.

## Set Up Environment

Point `TOKENFLASH_UI_DIST` at a matching local frontend build containing `index.html`. Run these commands from the backend repository. To develop the backend only, set `UI_DOWNLOAD=false` and omit the UI path.

```bash
export TOKENFLASH_UI_DIST="$PWD/../tokenflash-ui/dist"
make install
```

## Run

Run in an isolated development environment with gateway mode set to `disabled`. The process reads its database URL from `TOKENFLASH_DATABASE_URL`. Do not expose the development API to other networks.

```bash
uv run tokenflash start --gateway-mode disabled --api-port 30080 --data-dir "$HOME/.local/share/tokenflash-dev"
```

## Build

Build the offline help first, then check the packages in `dist/`.

```bash
bash hack/build-docs.sh --offline
make build
```

## Test

```bash
make test
```

## Package

Install Docker with the [Buildx](https://docs.docker.com/build/install-buildx/) plugin on Linux. Verify the plugin with the same user account that will run the build.

```bash
docker buildx version
make package
```

## Update Dependencies

Add a runtime dependency or a development dependency as needed.

```bash
uv add <package>
uv add --dev <development-package>
```
