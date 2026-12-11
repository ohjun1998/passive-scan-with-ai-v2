#!/usr/bin/env bash
# Restore saved artifacts from this run without visiting the URLs in the report.
set -euo pipefail
umask 077
archive_dir=$1
results_dir=$2
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
mkdir -p "$results_dir"

restore_group() {
  local archive=$1 group=$2
  [[ -s "$archive" ]] || return 1
  # A truncated or unauthenticated archive must not partially populate results.
  local unpacked="$scratch/unpacked"
  rm -rf -- "$unpacked"
  mkdir "$unpacked"
  if ! gpg --quiet --batch --pinentry-mode loopback --passphrase-fd 3 --decrypt "$archive" 3<<<"$REPORT_PASSWORD" 2>/dev/null |
      tar -xzf - --no-same-owner --no-same-permissions -C "$unpacked" 2>/dev/null; then
    return 1
  fi
  [[ -f "$unpacked/screenshot_progress_${group}.json" && -f "$unpacked/screenshot_manifest_${group}.json" ]] || return 1
  [[ -z $(find "$unpacked" ! -type d ! -type f -print -quit) ]] || return 1
  # Invalid JSON in a single group must not prevent the remaining gallery from opening.
  if ! python3 - "$unpacked" "$group" 2>/dev/null <<'PYVALID'
import json
from pathlib import Path
import sys

directory, group = Path(sys.argv[1]), sys.argv[2]
manifest = json.loads((directory / f"screenshot_manifest_{group}.json").read_bytes())
stats = json.loads((directory / f"screenshot_progress_{group}.json").read_bytes())
if not isinstance(manifest, dict) or not isinstance(stats, dict) or stats.get("group") != group:
    sys.exit(1)
PYVALID
  then
    return 1
  fi
  local item
  for item in "screenshot_progress_${group}.json" "screenshot_manifest_${group}.json" \
      "gowitness_console_${group}.log" "screenshot_errors_${group}.txt" \
      "gowitness_failures_${group}.csv" "missing_urls_${group}.txt" screenshots; do
    if [[ -e "$unpacked/$item" ]]; then
      cp -r -- "$unpacked/$item" "$results_dir/" || return 1
    fi
  done
}

complete=0
partial=0
unavailable=0
for group in {00..19}; do
  if restore_group "$archive_dir/strike_results_${group}.tar.gz.gpg" "$group"; then
    complete=$((complete + 1))
    continue
  fi
  # Fetch an encrypted checkpoint only for a group without usable final output.
  fallback="$scratch/checkpoint-$group"
  if gh run download "$GITHUB_RUN_ID" --repo "$GITHUB_REPOSITORY" \
      --name "screenshot-checkpoint-$group" --dir "$fallback" >/dev/null 2>&1 &&
      restore_group "$fallback/screenshot_checkpoint_${group}.tar.gz.gpg" "$group"; then
    partial=$((partial + 1))
  else
    unavailable=$((unavailable + 1))
  fi
done
printf '촬영 작업 20개 중 최종 결과 %d개, 중간 저장본 %d개, 자료 없음 %d개\n' \
  "$complete" "$partial" "$unavailable" | tee -a "$GITHUB_STEP_SUMMARY"
