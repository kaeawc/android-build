#!/usr/bin/env bash
# Commits the working tree's changes to the given files onto a branch through GitHub's GraphQL
# createCommitOnBranch, so GitHub signs the commit (main requires signed commits; a token can't
# sign a `git push`). The commit lands only if the branch is still at EXPECTED_HEAD.
#
# Usage: ci/push_signed_commit.sh OWNER/REPO BRANCH EXPECTED_HEAD MESSAGE FILE...
# Needs GH_TOKEN with contents: write on the repository.

set -euo pipefail

if [[ $# -lt 5 ]]; then
  echo "Usage: $0 OWNER/REPO BRANCH EXPECTED_HEAD MESSAGE FILE..." >&2
  exit 2
fi

repo=$1 branch=$2 expected_head=$3 message=$4
shift 4

additions='[]'
deletions='[]'
for file in "$@"; do
  if [[ -f "$file" ]]; then
    additions=$(jq --arg path "$file" --rawfile contents <(base64 < "$file" | tr -d '\n') \
      '. + [{path: $path, contents: $contents}]' <<<"$additions")
  else
    deletions=$(jq --arg path "$file" '. + [{path: $path}]' <<<"$deletions")
  fi
done

input=$(jq -n \
  --arg repo "$repo" --arg branch "$branch" --arg head "$expected_head" --arg message "$message" \
  --argjson additions "$additions" --argjson deletions "$deletions" \
  '{branch: {repositoryNameWithOwner: $repo, branchName: $branch},
    expectedHeadOid: $head,
    message: {headline: $message},
    fileChanges: {additions: $additions, deletions: $deletions}}')

jq -n --argjson input "$input" '{
  query: "mutation($input: CreateCommitOnBranchInput!) { createCommitOnBranch(input: $input) { commit { oid url } } }",
  variables: {input: $input}
}' | gh api graphql --input - --jq '.data.createCommitOnBranch.commit | "Pushed \(.oid): \(.url)"'
