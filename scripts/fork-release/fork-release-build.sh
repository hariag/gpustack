#!/usr/bin/env bash
# Release draft. Run on the authorized amd64 builder only after both main branches pass acceptance.
set -euo pipefail
tag=docker.io/hariag/gpustack:dynamo_1.7.1
script_dir="$(cd -- "$(dirname -- "$0")" && pwd -P)"
proof="$script_dir/ui-asset-proof.py"
: "${BACKEND_MAIN_SHA:?}" "${UI_MAIN_SHA:?}" "${GPUSTACK_UI_SRC:?}"
[[ "$BACKEND_MAIN_SHA" =~ ^[0-9a-f]{40}$ && "$UI_MAIN_SHA" =~ ^[0-9a-f]{40}$ ]]
test "$(git rev-parse HEAD)" = "$BACKEND_MAIN_SHA"
test "$(git -C "$GPUSTACK_UI_SRC" rev-parse HEAD)" = "$UI_MAIN_SHA"
test -z "$(git status --porcelain)"
test -z "$(git -C "$GPUSTACK_UI_SRC" status --porcelain)"
test "$(node -p 'process.versions.node.split(".")[0]')" = 22
test "$(pnpm --version)" = 9.3.0
(
  pnpm --dir "$GPUSTACK_UI_SRC" install --frozen-lockfile
  export GPUSTACK_UI_COMMIT_ID="${UI_MAIN_SHA:0:7}"
  pnpm --dir "$GPUSTACK_UI_SRC" run build
)
test -s "$GPUSTACK_UI_SRC/dist/index.html"
test ! -e gpustack/ui/index.html
mkdir -p gpustack/ui
cp -a "$GPUSTACK_UI_SRC/dist/." gpustack/ui/
receipt="$(mktemp)"
trap 'rm -f -- "$receipt"' EXIT
python3 "$proof" record "$GPUSTACK_UI_SRC/dist" > "$receipt"
python3 "$proof" files "$receipt" gpustack/ui
docker buildx build --load --platform linux/amd64 \
  --build-arg UI_DOWNLOAD=false --build-arg "GIT_COMMIT=$BACKEND_MAIN_SHA" \
  --label org.opencontainers.image.source=https://github.com/hariag/gpustack \
  --label "org.opencontainers.image.revision=$BACKEND_MAIN_SHA" \
  --label "io.gpustack.ui.revision=$UI_MAIN_SHA" \
  --label io.gpustack.dynamo.version=1.7.1 \
  --ulimit nofile=65536:65536 --shm-size 16G -f pack/Dockerfile -t "$tag" .
# Check the installed HTML and every JS entry it actually references.
docker run -i --rm --network none --entrypoint python3 "$tag" - installed "$(cat "$receipt")" < "$proof"
# Keep the manifest outside the context; use it again against live ingress.
if [[ -n "${UI_ASSET_RECEIPT:-}" ]]; then
  target="$(realpath -m -- "$UI_ASSET_RECEIPT")"
  case "$target" in "$PWD"|"$PWD"/*)
    echo 'Set UI_ASSET_RECEIPT outside the clean build context' >&2; exit 1 ;;
  esac
  (set -o noclobber; cat "$receipt" > "$target")
fi
docker image inspect "$tag" --format '{{.Id}} {{.Architecture}} {{json .Config.Labels}}'
printf 'BUILT_ONLY %s %s %s\n' "$tag" "$BACKEND_MAIN_SHA" "$UI_MAIN_SHA"
# Separate gated steps: smoke-test the loaded binary. Log in securely using an already-authorized
# hariag builder or an Actions secret HARIAG_DOCKERHUB_TOKEN (never a chat message). Check any
# existing tag, then publish only the verified image and re-pull by registry manifest digest.
