#!/usr/bin/env bash
# SessionStart hook (developers only, opt-in): tell Claude where the work stands. CLAUDE.md already
# holds the rules; this adds what changes between sessions. Whatever it prints becomes session context.

cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" 2>/dev/null || exit 0
git rev-parse --git-dir >/dev/null 2>&1 || exit 0

echo "## Where the work stands (from .claude/hooks/session-context.sh)"
echo
echo "Branch: $(git branch --show-current)"
upstream=$(git rev-parse --abbrev-ref '@{u}' 2>/dev/null) && echo "Ahead/behind $upstream: $(git rev-list --left-right --count HEAD..."$upstream" 2>/dev/null | awk '{print $1 " ahead, " $2 " behind"}')"
changes=$(git status --short | grep -v '^?? testrepo/$')
if [ -n "$changes" ]; then
  echo "Uncommitted changes:"
  printf '%s\n' "$changes" | head -20 | sed 's/^/    /'
else
  echo "Working tree clean."
fi
echo
echo "Recent commits:"
git log --oneline -5 | sed 's/^/    /'

gh=$(command -v gh || echo "/c/Program Files/GitHub CLI/gh.exe")
if [ -x "$gh" ] || command -v gh >/dev/null 2>&1; then
  prs=$(timeout 8 "$gh" pr list --state open --json number,title,headRefName,baseRefName \
    --template '{{range .}}    #{{.number}} {{.title}} ({{.headRefName}} -> {{.baseRefName}}){{"\n"}}{{end}}' 2>/dev/null)
  echo
  if [ -n "$prs" ]; then echo "Open pull requests:"; printf '%s\n' "$prs"; else echo "Open pull requests: none, or GitHub was unreachable."; fi
fi

if [ -d testrepo/.git ]; then
  echo
  echo "Test ground: testrepo/ is on $(git -C testrepo branch --show-current) at $(git -C testrepo log --oneline -1)."
fi
echo
echo "Workflow reminder: test-first at agreed seams; after an issue, run the code-reviewer, test-auditor and uat-tester agents; only the user merges."
exit 0
