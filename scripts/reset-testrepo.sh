#!/usr/bin/env bash
# For developers: give a test ground a fresh start, so one folder can be reused instead of making new clones.
#
#   bash scripts/reset-testrepo.sh testrepo [testrepo2 ...]        test the local `main`
#   BRANCH=fix/x bash scripts/reset-testrepo.sh testrepo           test another local branch
#
# Moves the folder's `data/` to `testrepo-backups/` (nothing is deleted), checks the branch out as `uat`, runs
# setup, and puts the CVs back in `data/inbox/`. Only works on folders named testrepo, testrepo2, testrepo3, ...

set -euo pipefail
fail() { echo "[FAIL] $*" >&2; exit 1; }

root=$(cd "$(dirname "$0")/.." && pwd)
branch=${BRANCH:-main}
[ $# -gt 0 ] || fail "Name the folder to reset: bash scripts/reset-testrepo.sh testrepo"
git -C "$root" rev-parse -q --verify "refs/heads/$branch" >/dev/null || fail "There is no local branch \`$branch\`. Create it or set BRANCH to another one."

# Check every folder before changing any of them.
for name in "$@"; do
  name=${name%/}
  [[ $name =~ ^testrepo[0-9]*$ ]] || fail "\`$name\` is not a test ground. Use a name like testrepo or testrepo2."
  # Without its own .git, git commands in the folder would act on this repository instead.
  [ -e "$root/$name/.git" ] || fail "\`$name\` is not a clone. Make it first: git clone https://github.com/hasanAbbas2004/jobfarming.git $name"
  [ -z "$(git -C "$root/$name" status --porcelain)" ] || fail "\`$name\` has uncommitted changes. Commit or undo them first: git -C $name status"
done

for name in "$@"; do
  name=${name%/}
  folder=$root/$name
  git -C "$folder" fetch -q "$root" "$branch"
  git -C "$folder" checkout -q -B uat FETCH_HEAD
  backup=""
  if [ -d "$folder/data" ]; then
    backup=$root/testrepo-backups/$name-$(date +%Y%m%d-%H%M%S)
    [ ! -e "$backup" ] || fail "$backup already exists. Run this again in a second."
    mkdir -p "$root/testrepo-backups"
    mv "$folder/data" "$backup"
  fi
  ready=yes
  (cd "$folder" && JOBFARMING_HOME="$folder" uv run -q python -m jobfarming setup >/dev/null) || ready=no
  if [ -n "$backup" ] && [ -d "$backup/inbox" ]; then  # even if a check failed, such as Chromium's download
    mkdir -p "$folder/data/inbox"
    cp -R "$backup/inbox/." "$folder/data/inbox/"
  fi
  [ "$ready" = yes ] || fail "Setup failed in \`$name\`. Its old data is safe in ${backup:-data/}. See why: cd $name && JOBFARMING_HOME=. uv run python -m jobfarming setup"
  echo "$name is fresh, at $(git -C "$folder" log --oneline -1)${backup:+. Old data: ${backup#"$root"/}}"
done
