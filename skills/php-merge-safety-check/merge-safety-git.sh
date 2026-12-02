#!/usr/bin/env bash
# Read-only mergeability analysis of the current branch against a base (default: origin/master).
# NEVER mutates the branch, HEAD, index, working tree or any ref. No commit / merge / push / tag.
# Conflict detection uses `git merge-tree` (purely informational — form 1, or the --write-tree form
# which only writes unreachable objects that git gc collects).
#
# Usage:
#   merge-safety-git.sh [base-ref] [--fetch]
#     base-ref   base to compare against (default: origin/master, or origin/HEAD's target)
#     --fetch    attempt `git fetch` of the base first (best-effort; ignored on failure)
set -u

BASE=""
DO_FETCH=0
for a in "$@"; do
  case "$a" in
    --fetch) DO_FETCH=1 ;;
    *) BASE="$a" ;;
  esac
done

say() { printf '%s\n' "$*"; }
hr()  { printf -- '----------------------------------------\n'; }

# --- Resolve base ref ----------------------------------------------------------
if [ -z "$BASE" ]; then
  BASE="$(git symbolic-ref --quiet refs/remotes/origin/HEAD 2>/dev/null | sed 's|refs/remotes/||')"
  [ -z "$BASE" ] && BASE="origin/master"
fi

CUR="$(git rev-parse --abbrev-ref HEAD 2>/dev/null)"
say "Current branch : $CUR"
say "Base ref       : $BASE"

# --- Optional best-effort fetch ------------------------------------------------
if [ "$DO_FETCH" -eq 1 ]; then
  REMOTE="${BASE%%/*}"
  BR="${BASE#*/}"
  if git fetch "$REMOTE" "$BR" >/dev/null 2>&1; then
    say "Fetch          : OK (base is up to date with remote)"
  else
    say "Fetch          : FAILED — comparing against LAST-SYNCED $BASE (may be stale)"
  fi
else
  say "Fetch          : skipped — comparing against LAST-SYNCED $BASE (may be stale)"
fi

if ! git rev-parse --verify --quiet "$BASE^{commit}" >/dev/null; then
  say "ERROR: base ref '$BASE' not found."
  exit 2
fi

MB="$(git merge-base "$BASE" HEAD)"
say "Merge base     : $MB"
hr

# --- Ahead / behind ------------------------------------------------------------
read -r BEHIND AHEAD < <(git rev-list --left-right --count "$BASE"...HEAD)
say "Commits behind $BASE : $BEHIND"
say "Commits ahead  of $BASE : $AHEAD"
hr

# --- What THIS branch changes (base..HEAD) ------------------------------------
say "Files changed by this branch (vs merge-base):"
git --no-pager diff --stat "$MB" HEAD | sed 's/^/  /'
hr

# --- What the base changed since we branched (divergence) ----------------------
if [ "$BEHIND" -gt 0 ]; then
  say "Files $BASE changed since we branched (overlap = merge risk):"
  git --no-pager diff --name-only "$MB" "$BASE" | sed 's/^/  /'
  hr
  say "Files changed on BOTH sides (potential conflicts):"
  comm -12 \
    <(git diff --name-only "$MB" HEAD  | sort -u) \
    <(git diff --name-only "$MB" "$BASE" | sort -u) | sed 's/^/  (both) /'
  hr
fi

# --- Non-destructive conflict detection via merge-tree -------------------------
say "Conflict check (read-only merge-tree — no merge performed):"
CONFLICTS=""
git merge-tree --write-tree --name-only "$BASE" HEAD >/tmp/_mt.out 2>/tmp/_mt.err
MT_RC=$?
if grep -qi 'usage\|unknown option\|not a valid' /tmp/_mt.err 2>/dev/null; then
  # New form unavailable -> fall back to the old informational form.
  OUT="$(git merge-tree "$MB" "$BASE" HEAD 2>/dev/null)"
  if printf '%s' "$OUT" | grep -q '^+<<<<<<<'; then
    say "  RESULT: CONFLICTS detected (old merge-tree form)."
    CONFLICTS="yes"
  else
    say "  RESULT: CLEAN — no conflict markers (old merge-tree form)."
  fi
else
  # New form: exit 0 = clean, 1 = conflicts; line 1 is the resulting tree oid.
  if [ "$MT_RC" -eq 0 ]; then
    say "  RESULT: CLEAN — merges with no conflicts."
  else
    say "  RESULT: CONFLICTS in:"
    tail -n +2 /tmp/_mt.out | sed 's/^/    /'
    CONFLICTS="yes"
  fi
fi
rm -f /tmp/_mt.out /tmp/_mt.err
hr

# --- Dependency / migration heuristics ----------------------------------------
CHANGED="$(git diff --name-only "$MB" HEAD)"
say "Signals for deeper checks:"
printf '%s\n' "$CHANGED" | grep -qE '(^|/)composer\.(json|lock)$' \
  && say "  * composer.json/lock changed  -> run composer install + full static/test suite" \
  || say "  * composer files unchanged"
printf '%s\n' "$CHANGED" | grep -qiE 'DbDeploy|changelog|\.sql$|migration' \
  && say "  * possible DB/schema change   -> review Mmi:DbDeploy / integration fixtures"
printf '%s\n' "$CHANGED" | grep -qE '^src/' \
  && say "  * src/ changed                -> phpstan + cs-fixer + deptrac + unit + integration all relevant" \
  || say "  * no src/ changes             -> deptrac/phpstan deltas are pre-existing, not from this branch"
hr

if [ "$BEHIND" -gt 0 ]; then
  say "NOTE: branch is BEHIND $BASE by $BEHIND commit(s) — merge/rebase will combine changes."
fi
[ -n "$CONFLICTS" ] && say "VERDICT HINT: conflicts present — NOT cleanly mergeable as-is." \
                    || say "VERDICT HINT: no textual conflicts — proceed to build/test verification."
