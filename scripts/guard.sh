#!/bin/bash
# Blocks secrets and personal data from being committed or pushed.
# Usage: guard.sh staged | range <git-range> | tree
# Extra private terms, one fixed string per line, go in .git/info/personal-terms (never committed).
set -uo pipefail
mode="${1:-staged}"; range="${2:-}"
fail=0
report() { echo "guard: $1" >&2; fail=1; }

case "$mode" in
  staged) files=$(git diff --cached --name-only --diff-filter=ACMR) || exit 2
          added=$(git diff --cached -U0 --no-color --no-ext-diff --text) || exit 2 ;;
  range)  # every commit, so something added and later deleted is still caught
          files=$(git log --format= --name-only --diff-filter=ACMR $range) || exit 2
          added=$(git log --format= -p -m -U0 --no-color --no-ext-diff --text $range) || exit 2
          meta=$(git log --format='%ae%n%ce' $range | sort -u) || exit 2
          while IFS= read -r m; do
            case "$m" in ''|*@users.noreply.github.com|noreply@github.com|noreply@anthropic.com) ;;
              *) report "a commit uses a non-noreply email address" ;; esac
          done <<< "$meta"
          added="$added
$(git log --format='+%B' $range)" ;;
  tree)   files=$(git ls-files) || exit 2
          added=$(git grep -hI --no-color -e '' | sed 's/^/+/') || exit 2 ;;
  *) echo "usage: guard.sh staged | range <git-range> | tree" >&2; exit 2 ;;
esac
added=$(grep -E '^\+' <<< "$added" | grep -vE '^\+\+\+ ' || true)

bad=$(grep -iE '(^|/)(\.env(\..*)?|\.netrc|\.npmrc|id_(rsa|dsa|ecdsa|ed25519)[^/]*|credentials(\.json)?|[^/]*recovery-codes[^/]*|\.DS_Store)$|\.(pem|p12|pfx|key|keychain(-db)?|mobileprovision|sqlite|db|log)$' <<< "$files" | grep -vE '(^|/)\.env\.example$' || true)
[ -n "$bad" ] && report "blocked file names: $(tr '\n' ' ' <<< "$bad")"

check() { # label, regex, optional allowlist; never prints the matched text
  local hits
  hits=$(grep -oE -e "$2" <<< "$added" || true)
  [ -n "${3:-}" ] && hits=$(grep -vE -e "$3" <<< "$hits" || true)
  hits=$(grep -c . <<< "$hits" || true)
  [ "$hits" -gt 0 ] && report "$1 ($hits match(es))"
}
check "private key block" '-----BEGIN [A-Z ]*PRIVATE KEY'
check "API token" '(sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIza[A-Za-z0-9_-]{30,}|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|[sr]k_live_[A-Za-z0-9]{10,}|eyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{10,})'
check "home folder path" '/(Users|home)/[A-Za-z0-9._-]+' '/(Users|home)/(Shared|example|user|username|you|me|runner|test|alice)$'
check "email address" '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.(com|net|org|io|dev|md|me|co|eu|app|ai)' '(@users\.noreply\.github\.com|noreply@(github|anthropic)\.com|@([A-Za-z0-9-]+\.)*example\.(com|net|org)|^git@github\.com)$'
check "private network address" '(^|[^0-9.])(10\.[0-9]{1,3}|192\.168|172\.(1[6-9]|2[0-9]|3[01])|100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7]))\.[0-9]{1,3}\.[0-9]{1,3}'

terms="$(git rev-parse --git-common-dir)/info/personal-terms"
if [ -s "$terms" ]; then
  n=$(printf '%s\n%s\n' "$added" "$files" | grep -ciFf <(grep -v '^[[:space:]]*$' "$terms") || true)
  [ "$n" -gt 0 ] && report "private terms ($n line(s))"
fi
[ "$fail" -eq 0 ] || { echo "guard: blocked. Remove the data above; do not bypass this check." >&2; exit 1; }
