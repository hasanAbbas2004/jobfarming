#!/usr/bin/env bash
# Stop hook (development only): when Claude finishes a response, lint the code with ruff.
# Lint errors are sent back to Claude (exit 2) so it fixes them before handing over.
# Enabled per developer in .claude/settings.local.json, never in the shared settings:
# people run Claude Code in this repo to use jobfarming, and must not get a lint step.

input=$(cat)
# Already continuing because of this hook: don't block again (avoids a loop).
if printf '%s' "$input" | grep -q '"stop_hook_active"[[:space:]]*:[[:space:]]*true'; then
  exit 0
fi

cd "$(dirname "$0")/../.." || exit 0
command -v uv >/dev/null 2>&1 || exit 0

if ! output=$(uv run --quiet ruff check --output-format concise 2>&1); then
  {
    echo "ruff found lint errors. Fix them (try \`uv run ruff check --fix\` first), then finish:"
    echo "$output"
  } >&2
  exit 2
fi
exit 0
