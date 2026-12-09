#!/usr/bin/env bash
set -euo pipefail

git fetch --tags

latest_tag="$(git tag --list 'release-*' --sort=-refname | head -n 1)"

echo "Switching to latest tag: ${latest_tag}"
git switch --detach "${latest_tag}"
