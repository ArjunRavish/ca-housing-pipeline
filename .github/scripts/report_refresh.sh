#!/usr/bin/env bash
# Keep one open issue while the daily refresh is failing, and close it once it works again.
#
# Usage: report_refresh.sh <result of the refresh job> <link to the run>
# The issue has the link and not the error itself, which could name the database host.
set -euo pipefail

result=$1
run_url=$2
title="Data refresh is failing"

# Only issues opened by this workflow count, so nobody else's can be closed by mistake.
open_issue=$(gh issue list --state open --app github-actions --limit 100 \
  --json number,title --jq "map(select(.title == \"$title\"))[0].number // empty")

if [ "$result" = "success" ]; then
  if [ -n "$open_issue" ]; then
    gh issue close "$open_issue" --comment "Working again: $run_url"
  fi
elif [ -n "$open_issue" ]; then
  gh issue comment "$open_issue" --body "Failed again: $run_url"
else
  gh issue create --title "$title" --body "The dashboard is still up, but its data is no longer \
being updated. The log says why: $run_url

This issue closes by itself after the next run that works."
fi
