#!/usr/bin/env bash
# Stop hook (developers only, opt-in): Claude may not hand over until the work is verified.
#   1. ruff finds no lint errors
#   2. if code or tests changed since the last commit, the test suite passes
#   3. if product code changed with no test change, Claude must say why (test-first is the rule)
# Exit 2 sends stderr back to Claude and keeps it working. It runs once per stop: when Claude
# stops again right after being blocked (stop_hook_active), it lets the stop through.

input=$(cat)
if printf '%s' "$input" | grep -q '"stop_hook_active"[[:space:]]*:[[:space:]]*true'; then exit 0; fi
cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" 2>/dev/null || exit 0
command -v uv >/dev/null 2>&1 || exit 0

if ! output=$(uv run --quiet ruff check --output-format concise 2>&1); then
  { echo "ruff found lint errors. Fix them (try \`uv run ruff check --fix\` first), then finish:"; echo "$output"; } >&2
  exit 2
fi

changed=$(git status --porcelain -- src tests 2>/dev/null | cut -c4- | sed 's/.* -> //; s/^"//; s/"$//')  # paths may hold spaces
[ -z "$changed" ] && exit 0

if ! output=$(uv run --quiet pytest -q -x 2>&1); then
  { echo "Tests fail. Fix them before handing over (or say plainly that a test is red on purpose, mid-cycle):"; printf '%s\n' "$output" | tail -25; } >&2
  exit 2
fi

product=$(printf '%s\n' "$changed" | grep -E '^src/jobfarming/.*\.py$' | grep -vE '^src/jobfarming/(cli|output|[a-z_]+_commands|[a-z_]+/commands)\.py$')
tests=$(printf '%s\n' "$changed" | grep -E '^tests/')
if [ -n "$product" ] && [ -z "$tests" ]; then
  {
    echo "Product code changed with no test change: $(echo $product)."
    echo "This project is test-first: new behaviour starts with a failing test at an agreed seam (CLAUDE.md > Testing)."
    echo "If this change adds or alters behaviour, write that test now. If it is a pure refactor, say so in your reply and finish."
  } >&2
  exit 2
fi
exit 0
