#!/usr/bin/env bash
# Pass the format that matches your installed compositor.
set -euo pipefail
cd "$(dirname "$0")/.."
case ${1:-} in
  lua|conf) format=$1 ;;
  *) echo 'Usage: tests/verify.sh lua|conf' >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
for profile in frost mist ink; do
  echo "Checking $profile"
  ./frost print --format "$format" --profile "$profile" > "$tmp/test.$format"
  Hyprland --verify-config -c "$tmp/test.$format"
done
