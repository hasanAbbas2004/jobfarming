#!/usr/bin/env bash
# PreToolUse guard for Bash/PowerShell: before a `git commit`, `git push` or `gh pr create`, block it if
# it would put private data or secrets into git history. Exit 2 blocks the command and shows stderr to Claude.
#
# It runs before the command, so for a commit it checks everything the command could commit: staged,
# unstaged and new (not ignored) files, which covers `git add -A && git commit`. For a push it checks
# every local commit not on a remote, on any branch. Blocks when:
#   - the private paths are not gitignored (data/, testrepo/, .env, .claude/settings.local.json)
#   - a file is user data, the test ground, an env file, a key or a credentials file
#   - a nested git repository is being added (a "gitlink", like testrepo/ without its ignore rule)
#   - an added line holds something that looks like a secret (API keys, tokens, private keys)
#   - an added line holds the email or phone number from a local profile (data/ or testrepo/data/)
# It guards against accidents; it is not a sandbox (aliases or plumbing commands get past it).

input=$(cat)
# `git`, then only git's own options (-c key=value, -C path, --flag), then the subcommand: so `git stash push`
# and `git log --grep "fix commit"` are not a push or a commit.
git_cmd='(^|[^[:alnum:]_.-])git(\.exe)?(([[:space:]]+-[cC][[:space:]]+[^[:space:]]+)|([[:space:]]+--?[A-Za-z][A-Za-z-]*(=[^[:space:]]+)?))*[[:space:]]+'
end='([[:space:]"\\;&|)]|$)'
gh_pr="gh(\.exe)?[[:space:]]+pr[[:space:]]+create$end"
is_push=$(printf '%s' "$input" | grep -Eq "${git_cmd}push$end|$gh_pr" && echo 1)
is_commit=$(printf '%s' "$input" | grep -Eq "${git_cmd}commit$end" && echo 1)
[ -n "$is_push$is_commit" ] || exit 0

cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" 2>/dev/null || exit 0
# `cd testrepo && git push` or `git -C testrepo push`: check the repository the command works in.
target=$(printf '%s' "$input" | sed -nE 's/.*(^|[^[:alnum:]_-])(cd|git[[:space:]]+-C)[[:space:]]+([^[:space:]"&;|]+).*/\3/p' | head -1)
[ -n "$target" ] && [ -d "$target" ] && cd "$target"
git rev-parse --git-dir >/dev/null 2>&1 || exit 0

problems=()

# 1. The private paths must stay ignored (only checked in a jobfarming checkout).
if grep -q 'name = "jobfarming"' pyproject.toml 2>/dev/null; then
  for path in data/profile/contact.yaml testrepo/README.md .env .claude/settings.local.json; do
    git check-ignore -q --no-index "$path" || problems+=("\`$path\` is not gitignored. Add \`/${path%%/*}/\` (or the file) to .gitignore.")
  done
fi

# 2. What could go into history.
files="" raw="" added=""
if [ -n "$is_commit" ]; then
  untracked=$(git ls-files --others --exclude-standard)
  files+=$(git diff HEAD --name-only 2>/dev/null || git diff --cached --name-only)$'\n'$untracked$'\n'
  raw+=$(git diff --cached --raw)$'\n'
  added+=$(git diff HEAD -U0 2>/dev/null | grep '^+' | grep -v '^+++')$'\n'
  while IFS= read -r f; do
    if [ -d "$f" ] && [ -e "$f/.git" ]; then raw+=":000000 160000 x x A	${f%/}"$'\n'; continue; fi
    [ -f "$f" ] && added+=$(head -c 1000000 "$f" | sed 's/^/+/')$'\n'
  done <<< "$untracked"
fi
if [ -n "$is_push" ]; then
  files+=$(git log --name-only --format= --branches --not --remotes 2>/dev/null)$'\n'
  raw+=$(git log --raw --format= --branches --not --remotes 2>/dev/null)$'\n'
  added+=$(git log -p --format= --branches --not --remotes 2>/dev/null | grep '^+' | grep -v '^+++')$'\n'
fi

private=$(printf '%s\n' "$files" | grep -E '^(data/|data-[^/]*/|testrepo(/|$))|(^|/)\.env(\.|$)|(^|/)\.envrc$|\.(pem|key|p12|pfx)$|(^|/)id_(rsa|ed25519|ecdsa)|(^|/)credentials(\.json)?$|settings\.local\.json$|(^|/)\.pypirc$' | grep -v '\.env\.example$' | sort -u)
[ -n "$private" ] && problems+=("this would put private files into git: $(echo $private). Unstage or move them (\`git rm --cached <path>\`) and check .gitignore.")

gitlinks=$(printf '%s\n' "$raw" | awk '$2 == "160000" { print $NF }' | sort -u)
[ -n "$gitlinks" ] && problems+=("this would add a nested git repository: $(echo $gitlinks). Run \`git rm --cached <path>\` if staged, and add it to .gitignore.")

secrets=$(printf '%s\n' "$added" | grep -Eo 'sk-ant-[A-Za-z0-9_-]{20,}|sk-(proj-)?[A-Za-z0-9_-]{32,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----' | cut -c1-12 | sort -u)
[ -n "$secrets" ] && problems+=("this adds what looks like a secret (starts: $(echo $secrets)...). Remove it and load it from an ignored .env file instead.")

digits_only=$(printf '%s\n' "$added" | tr -d ' ().-')  # a phone number written without its spaces or dashes
for contact in data/profile/contact.yaml testrepo/data/profile/contact.yaml; do
  [ -f "$contact" ] || continue
  while IFS= read -r value; do
    [ ${#value} -ge 6 ] || continue
    compact=$(printf '%s' "$value" | tr -d ' ().-')
    { printf '%s\n' "$added" | grep -Fq -- "$value" || { [[ "$compact" =~ ^\+?[0-9]{8,}$ ]] && printf '%s\n' "$digits_only" | grep -Fq -- "$compact"; }; } && problems+=("this adds the email or phone number from \`$contact\`. Personal data from a profile must not go into the repository: use made-up values like maya@example.com.")
  done < <(sed -nE 's/^[[:space:]]*(email|phone):[[:space:]]*["'"'"']?([^"'"'"'#]*[^"'"'"'#[:space:]]).*/\2/p' "$contact")
done

if [ ${#problems[@]} -gt 0 ]; then
  {
    echo "Blocked by the safety guard (.claude/hooks/guard-git.sh), checking $(pwd):"
    printf -- '- %s\n' "${problems[@]}" | sort -u
    echo "Fix these, then try again. If one is a false alarm, tell the user and let them run the command themselves."
  } >&2
  exit 2
fi
exit 0
