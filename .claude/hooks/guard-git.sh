#!/usr/bin/env bash
# PreToolUse guard for Bash/PowerShell: before a `git commit` or `git push`, block it if it would
# put private data or secrets into git history. Exit 2 blocks the command and shows stderr to Claude.
#
# Blocks when:
#   - the private paths are not gitignored (data/, testrepo/, .env, .claude/settings.local.json)
#   - a file to be committed or pushed is user data, the test ground, an env file, a key or a credentials file
#   - a nested git repository is being added (a "gitlink", like testrepo/ without its ignore rule)
#   - an added line holds something that looks like a secret (API keys, tokens, private keys)
#   - an added line holds the email or phone number from a local profile (data/ or testrepo/data/)

input=$(cat)
printf '%s' "$input" | grep -Eq 'git([^"|;&]|\\")*[[:space:]](commit|push)([[:space:]]|\\|"|$)' || exit 0

cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" 2>/dev/null || exit 0
git rev-parse --git-dir >/dev/null 2>&1 || exit 0

problems=()

# 1. The private paths must stay ignored.
for path in data/profile/contact.yaml testrepo/README.md .env .claude/settings.local.json; do
  git check-ignore -q --no-index "$path" || problems+=("\`$path\` is not gitignored. Add \`/${path%%/*}/\` (or the file) to .gitignore.")
done

# 2. What would go into history: staged changes for a commit, unpushed commits for a push.
if printf '%s' "$input" | grep -Eq 'git([^"|;&]|\\")*[[:space:]]push'; then
  files=$(git log --name-only --format= HEAD --not --remotes 2>/dev/null)
  raw=$(git log --raw --format= HEAD --not --remotes 2>/dev/null)
  added=$(git log -p --format= HEAD --not --remotes 2>/dev/null | grep '^+' | grep -v '^+++')
  what="the commits to be pushed"
else
  files=$(git diff --cached --name-only)
  raw=$(git diff --cached --raw)
  added=$(git diff --cached -U0 | grep '^+' | grep -v '^+++')
  if printf '%s' "$input" | grep -Eq 'commit[^|;&]*[[:space:]](-a|--all|-[a-zA-Z]*a[a-zA-Z]*)([[:space:]]|"|$)'; then
    files+=$'\n'$(git diff --name-only)
    added+=$'\n'$(git diff -U0 | grep '^+' | grep -v '^+++')
  fi
  what="the commit"
fi

private=$(printf '%s\n' "$files" | grep -E '^(data/|testrepo(/|$))|(^|/)\.env(\.|$)|(^|/)\.envrc$|\.(pem|key|p12|pfx)$|(^|/)id_(rsa|ed25519|ecdsa)|(^|/)credentials(\.json)?$|settings\.local\.json$|(^|/)\.pypirc$' | grep -v '\.env\.example$' | sort -u)
[ -n "$private" ] && problems+=("$what would include private files: $(echo $private). Unstage them (\`git rm --cached <path>\`) and check .gitignore.")

gitlinks=$(printf '%s\n' "$raw" | awk '$2 == "160000" { print $NF }' | sort -u)
[ -n "$gitlinks" ] && problems+=("$what would add a nested git repository: $(echo $gitlinks). Run \`git rm --cached <path>\` and add it to .gitignore.")

secrets=$(printf '%s\n' "$added" | grep -Eo 'sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{32,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----' | cut -c1-12 | sort -u)
[ -n "$secrets" ] && problems+=("$what adds what looks like a secret (starts: $(echo $secrets)...). Remove it and load it from an ignored .env file instead.")

for contact in data/profile/contact.yaml testrepo/data/profile/contact.yaml; do
  [ -f "$contact" ] || continue
  while IFS= read -r value; do
    [ ${#value} -ge 6 ] || continue
    printf '%s\n' "$added" | grep -Fq -- "$value" && problems+=("$what adds the email or phone number from \`$contact\`. Personal data from a profile must not go into the repository: use made-up values like maya@example.com.")
  done < <(sed -nE 's/^[[:space:]]*(email|phone):[[:space:]]*["'"'"']?([^"'"'"'#]*[^"'"'"'#[:space:]]).*/\2/p' "$contact")
done

if [ ${#problems[@]} -gt 0 ]; then
  {
    echo "Blocked by the safety guard (.claude/hooks/guard-git.sh):"
    printf -- '- %s\n' "${problems[@]}" | sort -u
    echo "Fix these, then try again. If one is a false alarm, tell the user and let them run the command themselves."
  } >&2
  exit 2
fi
exit 0
