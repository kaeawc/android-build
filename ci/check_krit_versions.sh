#!/usr/bin/env bash
# Fails when Krit's version differs between the places that pin it:
#
#   settings.gradle.kts            the dev.jasonpearson.krit.settings plugin (Dependabot, gradle)
#   .github/workflows/commit.yml   the kaeawc/krit action (Dependabot, github-actions)
#   ci/install_krit.sh             KRIT_VERSION, and the per-platform checksums, by hand
#
# Dependabot can't group across ecosystems, so the plugin and the action arrive in separate PRs;
# this check keeps them in step. It doesn't verify the checksums.
#
#   ci/check_krit_versions.sh                  check this repository
#   KRIT_VERSIONS_ROOT=<dir> ci/check_krit_versions.sh   check a tree laid out the same way

set -euo pipefail

root=${KRIT_VERSIONS_ROOT:-$(git rev-parse --show-toplevel)}

settings_file="settings.gradle.kts"
workflow_file=".github/workflows/commit.yml"
install_file="ci/install_krit.sh"

# extract <file> <sed expression>: the first capture group of the first matching line.
extract() {
  local file="$root/$1" version
  if [[ ! -f "$file" ]]; then
    echo "check_krit_versions: $1 not found" >&2
    exit 2
  fi
  version=$(sed -n -E "$2" "$file" | head -n 1)
  if [[ -z "$version" ]]; then
    echo "check_krit_versions: no Krit version found in $1" >&2
    exit 2
  fi
  echo "$version"
}

plugin=$(extract "$settings_file" 's/.*dev\.jasonpearson\.krit\.settings"\)? +version +"([^"]+)".*/\1/p')
action=$(extract "$workflow_file" 's/.*uses: *kaeawc\/krit@v([0-9][^ #]*).*/\1/p')
install=$(extract "$install_file" 's/^KRIT_VERSION="([^"]+)".*/\1/p')

if [[ "$plugin" == "$action" && "$action" == "$install" ]]; then
  echo "Krit $plugin is pinned consistently (settings.gradle.kts, commit.yml, install_krit.sh)."
  exit 0
fi

echo "Krit's version differs between the places that pin it:" >&2
echo "  $settings_file: $plugin" >&2
echo "  $workflow_file: $action" >&2
echo "  $install_file: $install" >&2
echo "Bump them together; ci/install_krit.sh also needs the release's checksums." >&2
exit 1
