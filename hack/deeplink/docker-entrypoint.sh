#!/bin/sh
set -eu

case "${1:-}" in
    ""|--*)
        bindir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
        exec python -u "$bindir/../libexec/deeplink/router.py" "$@"
        ;;
    /bin/sh)
        # GPUStack's inherited image entrypoint receives its managed nofile
        # wrapper before the rendered router invocation. Run it once, rather
        # than passing /bin/sh as a positional argument to the Python router.
        if [ "$#" -ge 5 ] && [ "$2" = "-c" ] &&
            [ "$4" = "gpustack-pd-router" ] && [ "$5" = "$0" ]; then
            exec "$@"
        fi
        ;;
esac

echo "Expected DeepLink router options or the GPUStack managed launch wrapper." >&2
exit 64
