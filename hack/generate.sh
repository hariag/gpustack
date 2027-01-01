#!/usr/bin/env bash

set -o errexit
set -o nounset
set -o pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
source "${ROOT_DIR}/hack/lib/init.sh"

function generate() {
  uv run python -m tokenflash.codegen.generate
}

#
# main
#

tokenflash::log::info "+++ GENERATE +++"
generate
tokenflash::log::info "--- GENERATE ---"
