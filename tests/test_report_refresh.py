"""The failure report, run with a stand-in for the GitHub command line tool."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / ".github" / "scripts" / "report_refresh.sh"

# Applies the script's real --jq filter to $ISSUES, and writes down every other command.
FAKE_GH = """#!/usr/bin/env bash
if [ "$2" = "list" ]; then
  while [ "$1" != "--jq" ]; do shift; done
  echo "$ISSUES" | jq -r "$2"
else
  echo "$1 $2 $3" >> "$CALLS"
fi
"""
OURS = (
    '[{"number": 3, "title": "Another problem"}, {"number": 7, "title": "Data refresh is failing"}]'
)
UNRELATED = '[{"number": 3, "title": "Another problem"}]'


@pytest.mark.parametrize(
    ("result", "issues", "expected"),
    [
        ("failure", UNRELATED, "issue create --title"),
        ("failure", OURS, "issue comment 7"),
        ("cancelled", "[]", "issue create --title"),
        ("success", OURS, "issue close 7"),
        ("success", UNRELATED, ""),
    ],
    ids=["first failure", "still failing", "stopped early", "fixed", "all is well"],
)
def test_issue_follows_the_refresh(tmp_path, result, issues, expected):
    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    calls = tmp_path / "calls"
    calls.touch()
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "ISSUES": issues,
        "CALLS": str(calls),
    }
    subprocess.run([SCRIPT, result, "https://example.test/run/1"], env=env, check=True)
    assert calls.read_text().strip() == expected
