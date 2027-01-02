#!/usr/bin/env bash

set -o errexit
set -o nounset
set -o pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
source "${ROOT_DIR}/hack/lib/init.sh"

function check_help() {
  local help_dir="${ROOT_DIR}/tokenflash/help"
  [[ -d "${help_dir}" ]] || return 0

  # Reject stale multilingual output before packaging a prebuilt help site.
  local language index
  for language in . zh ja ko; do
    if [[ ! -s "${help_dir}/${language}/index.html" || ! -s "${help_dir}/${language}/search/search_index.json" ]]; then
      echo "Incomplete offline help. Rebuild with bash hack/build-docs.sh --offline" >&2
      return 1
    fi
  done
  for index in "${help_dir}"/*/search/search_index.json; do
    case "${index}" in
      "${help_dir}"/zh/* | "${help_dir}"/ja/* | "${help_dir}"/ko/*) ;;
      *)
        echo "Unexpected help language. Rebuild with bash hack/build-docs.sh --offline" >&2
        return 1
        ;;
    esac
  done
}

function build() {
  uv build
}

function prepare_dependencies() {
  if [[ "${SKIP_PREPARE_DEPENDENCIES:-false}" == "true" ]]; then
    tokenflash::log::info "skipping dependency preparation"
    return
  fi
  DEPS_ONLY=true bash "${ROOT_DIR}/hack/install.sh"
}

function set_version() {
  local version_file="${ROOT_DIR}/tokenflash/__init__.py"
  local pyproject_file="${ROOT_DIR}/pyproject.toml"
  local git_commit="${GIT_COMMIT:-HEAD}"
  local git_commit_short="${git_commit:0:7}"

  tokenflash::log::info "setting version to $GIT_VERSION"
  tokenflash::log::info "setting git commit to $git_commit_short"

  # Replace the __version__ variable in the __init__.py file
  tokenflash::util::sed "s/__version__ = .*/__version__ = '${GIT_VERSION}'/" "${version_file}"
  tokenflash::util::sed "s/__git_commit__ = .*/__git_commit__ = '${git_commit_short}'/" "${version_file}"

  # Update the version in pyproject.toml
  tokenflash::util::sed "s/^version = .*/version = \"${GIT_VERSION}\"/" "${pyproject_file}"
}

function restore_version_file() {
  local version_file="${ROOT_DIR}/tokenflash/__init__.py"
  local pyproject_file="${ROOT_DIR}/pyproject.toml"
  git checkout -- "${version_file}" "${pyproject_file}"
}

#
# main
#

tokenflash::log::info "+++ BUILD +++"
prepare_dependencies
check_help
set_version
build
restore_version_file
tokenflash::log::info "--- BUILD ---"
