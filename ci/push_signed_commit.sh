#!/usr/bin/env bash
# Commits files onto a branch through GitHub's GraphQL createCommitOnBranch, so GitHub signs the
# commit (main requires signed commits; a token can't sign a `git push`). Two steps, so file
# contents are read where no token is in the environment:
#
#   ci/push_signed_commit.sh payload OUT FILE...
#       Writes the fileChanges JSON for FILE... to OUT. Refuses anything but regular files (a
#       symlink could point at /proc/self/environ). A missing file becomes a deletion.
#   ci/push_signed_commit.sh send OWNER/REPO BRANCH EXPECTED_HEAD MESSAGE PAYLOAD
#       Commits PAYLOAD; lands only if the branch is still at EXPECTED_HEAD. Needs GH_TOKEN with
#       contents: write.
#
# Contents go through files, never argv: Linux caps one argument at 128 KiB and
# maven_install.json base64-encodes to more.

set -euo pipefail

usage() {
  sed -n '6,11p' "$0" >&2
  exit 2
}

[[ $# -ge 1 ]] || usage
mode=$1
shift

case "$mode" in
  payload)
    [[ $# -ge 2 ]] || usage
    out=$1
    shift
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    echo '[]' > "$work/additions.json"
    echo '[]' > "$work/deletions.json"
    for file in "$@"; do
      if [[ -L "$file" ]]; then
        echo "$file is a symlink; refusing to commit it" >&2
        exit 1
      elif [[ -f "$file" ]]; then
        base64 < "$file" | tr -d '\n' > "$work/contents"
        jq --arg path "$file" --rawfile contents "$work/contents" \
          '. + [{path: $path, contents: $contents}]' "$work/additions.json" > "$work/next.json"
        mv "$work/next.json" "$work/additions.json"
      elif [[ -e "$file" ]]; then
        echo "$file is not a regular file; refusing to commit it" >&2
        exit 1
      else
        jq --arg path "$file" '. + [{path: $path}]' "$work/deletions.json" > "$work/next.json"
        mv "$work/next.json" "$work/deletions.json"
      fi
    done
    jq -n --slurpfile additions "$work/additions.json" --slurpfile deletions "$work/deletions.json" \
      '{additions: $additions[0], deletions: $deletions[0]}' > "$out"
    ;;
  send)
    [[ $# -eq 5 ]] || usage
    repo=$1 branch=$2 expected_head=$3 message=$4 payload=$5
    jq --arg repo "$repo" --arg branch "$branch" --arg head "$expected_head" --arg message "$message" \
      '{
        query: "mutation($input: CreateCommitOnBranchInput!) { createCommitOnBranch(input: $input) { commit { oid url } } }",
        variables: {input: {
          branch: {repositoryNameWithOwner: $repo, branchName: $branch},
          expectedHeadOid: $head,
          message: {headline: $message},
          fileChanges: .
        }}
      }' "$payload" | gh api graphql --input - --jq '.data.createCommitOnBranch.commit | "Pushed \(.oid): \(.url)"'
    ;;
  *)
    usage
    ;;
esac
