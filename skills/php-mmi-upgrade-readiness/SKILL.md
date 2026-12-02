---
name: php-mmi-upgrade-readiness
description: Produce a read-only readiness report for upgrading the MMI framework packages (mmi/mmi, mmi/mmi-cms, mmi/mmi-sentry) by the SMALLEST resolvable increment. It builds a tiered increment ladder (in-constraint catch-up first, then the next version/major), runs composer resolvability dry-runs to surface dependency blockers (e.g. sentry pinning the old major, php-di cascades), fetches the upstream UPGRADE/CHANGELOG intel from the milejko/* GitHub repos, maps documented BC breaks to this codebase, and — only when a target actually resolves — empirically enumerates class/method breaks in a throwaway git worktree. Use when asked to "check the mmi upgrade", "plan the mmi/mmi-cms upgrade", "mmi upgrade readiness", or "what breaks if we bump mmi". Report-only — changes no code, no composer files, no versions.
user-invocable: true
---

## Context
The framework is three coupled packages — `mmi/mmi` (core), `mmi/mmi-cms` (CMS), `mmi/mmi-sentry` (Sentry
plugin) — vendored from **public GitHub** repos `milejko/mmi`, `milejko/mmi-cms`, `milejko/mmi-sentry`.
Unlike a PHP-runtime bump, a framework upgrade means **hard BC breaks** (renamed/moved/removed classes, changed
config/signatures) and there is **no automated transformer** (no Rector set). Upgrade intel comes from the
framework's own `UPGRADE-*.md` / changelog / tag-to-tag diffs, plus empirical `class.notFound` analysis.

This skill is the **readiness/report** half (a fix skill is designed separately). It is strictly **report-only**:
it must **not** edit code, **not** modify `composer.json`/`composer.lock` persistently, **not** change versions,
and **not** commit. Analysis runs in the dev container `dln-backend-php-fpm-site-dev` (never host PHP), except
cheap host-side `git`/`curl` for reading upstream tags/docs. Treat `.env`/`jwt/*` as secrets.

### Smallest-increment philosophy
Always recommend the **smallest actionable step**, not the biggest leap. `composer outdated --direct` is
misleading here — it reports only the absolute-latest (major) and hides in-constraint minors. Build an
**increment ladder** and recommend the lowest rung that isn't already satisfied:
- **Tier 0 — in-constraint catch-up:** what a plain `composer update mmi/*` would move *within the existing
  constraints* (resolves now, usually trivial). Do this before anything else.
- **Tier 1 — next version step:** the smallest constraint-widening bump above Tier 0 (next minor, or the next
  major if already at the minor ceiling), with its resolvability + blockers.

### Derive everything — never hard-code versions
```sh
RUN="docker compose exec -T dln-backend-php-fpm-site-dev"
PKGS="mmi/mmi mmi/mmi-cms mmi/mmi-sentry"
# current installed versions + current constraints
for p in $PKGS; do
  cur=$($RUN composer show "$p" 2>/dev/null | awk '/^versions/{print $4}')
  con=$(python3 -c "import json;print(json.load(open('composer.json'))['require'].get('$p','—'))")
  echo "$p installed=$cur constraint=$con"
done
REPORT="copilot/findings/mmi-upgrade-readiness.md"
```

## Prerequisites
- Dev stack up: `docker compose ps` shows `dln-backend-php-fpm-site-dev` (else `make start`).
- Host `git` + `curl` available (for upstream tags/docs).
- Working tree clean-ish (so any accidental composer churn is obvious). This skill restores `composer.*` if it
  ever touches them.

## Workflow

### 1. Tier 0 — in-constraint catch-up (what resolves right now)
```sh
$RUN composer update 'mmi/*' --dry-run 2>&1 | grep -iE 'Upgrading|Downgrading|Nothing to (install|update)'
```
Any `Upgrading mmi/… (a => b)` lines are the **Tier-0 increment** — safe, already allowed by current
constraints, resolves with no conflicts. Record them as the recommended first step. (`--dry-run` writes nothing.)

### 2. Enumerate versions and pick the Tier-1 target (smallest next step)
List composer-visible versions (this is the source of truth for what's installable, which can lag the Git tags):
```sh
for p in $PKGS; do echo "== $p =="; $RUN composer show "$p" --all 2>/dev/null | sed -n 's/^versions : //p' | tr ',' '\n' | grep -vi 'dev' | head -40; done
```
Pick the **smallest** target above the Tier-0 ceiling for each package:
- If a newer **minor** exists within reach of a small constraint widen → that's Tier 1.
- Else the **next major** (e.g. `mmi/mmi` 4.x→5.0.0, `mmi/mmi-cms` 5.x→6.0.0). Because the CMS major pins the
  core major (`mmi-cms 6` requires `mmi ^5`), majors are **coordinated** — target the lowest versions of the
  coupled set (e.g. `mmi/mmi:5.0.0 mmi/mmi-cms:6.0.0`), not `^5`/`^6`.

### 3. Resolvability gate + dependency blockers (first-class finding)
Test whether the Tier-1 set even resolves, pulling the whole transitive delta:
```sh
$RUN composer require mmi/mmi:<t> mmi/mmi-cms:<t> mmi/mmi-sentry:<t-or-*> \
  --dry-run --update-with-all-dependencies --no-interaction 2>&1 | sed -n '/Problem/,/^$/p;/Lock file operations/,/^$/p'
```
- **Resolves** → capture the full upgrade/downgrade/transitive list (e.g. `php-di 6→7`) as the "dependency
  delta" and proceed to step 4 (empirical).
- **Fails to resolve** → capture each `Problem N` as a **blocker** with the offending package + constraint. Known
  shapes to call out explicitly:
  - a plugin pinning the **old** major (e.g. `mmi/mmi-sentry … requires mmi/mmi 4.*`) — blocks the core major
    until an upstream-compatible release exists or the plugin is dropped/replaced.
  - **transitive cascades** the core major forces (e.g. `mmi/mmi 5 requires php-di ^7` while `php-di 6.x` is
    installed) — a separate sub-upgrade with its own BC surface.
  `composer require --dry-run` auto-reverts `composer.json`/`composer.lock` on failure; verify with
  `git status --short composer.*` and restore if anything lingers.

### 4. Upstream BC-break intel (fetch from milejko/*)
For each package stepping a minor/major, read the framework's own upgrade docs **between current→target tags**.
Discover and fetch them from the target tag (they're public; `UPGRADE-*.md` is the usual form — e.g.
`UPGRADE-5.0.md` exists for `mmi/mmi` 5.0):
```sh
# list candidate upgrade/changelog docs at the target tag
for f in UPGRADE-5.0.md UPGRADE.md CHANGELOG.md; do
  curl -s -o /dev/null -w "$f: %{http_code}\n" "https://raw.githubusercontent.com/milejko/mmi/<target-tag>/$f"
done
# fetch the ones that return 200 and summarize the documented breaks
curl -s "https://raw.githubusercontent.com/milejko/mmi/<target-tag>/UPGRADE-5.0.md"
```
(Also enumerate intermediate majors' `UPGRADE-*.md` already vendored under `vendor/mmi/mmi/` for context.)
Summarize documented BC breaks: **renamed/moved classes**, **removed APIs**, **changed method signatures**,
**config/DI changes**. Then **map them to this codebase** — grep for each removed/renamed symbol:
```sh
grep -rned 'OldClassName\|old_config_key\|removedMethod(' src/ | head
```

### 5. Empirical break list — ONLY if the Tier-1 target resolved (throwaway worktree)
Do this only when step 3 resolved (otherwise mark it "pending — blocked by resolution"). Isolate the trial in a
git **worktree inside `.build/`** (git-ignored, and bind-mounted into the container at `/app/.build/...` so
container PHP can see it) so the **main working tree is never disturbed**:
```sh
git worktree add --detach .build/mmi-trial HEAD
$RUN sh -c 'cd .build/mmi-trial && composer require mmi/mmi:<t> mmi/mmi-cms:<t> mmi/mmi-sentry:<t> \
    --update-with-all-dependencies --no-interaction 2>&1 | tail -5'
# analyse the upgraded tree: enumerate framework-caused breaks
$RUN sh -c 'cd .build/mmi-trial && cp ../../phpstan.dist.neon . 2>/dev/null; \
    vendor/bin/phpstan analyse src --level=0 --error-format=json --no-progress --memory-limit=1G 2>/dev/null' \
| python3 -c '
import sys,json
from collections import Counter
d=json.load(sys.stdin)
rows=[(p,m.get("identifier","?"),m["message"]) for p,f in d["files"].items() for m in f["messages"]]
c=Counter(r[1] for r in rows)
print("empirical breaks:",len(rows))
for k,v in c.most_common(): print(f"  {v:4}  {k}")
for r in rows[:60]: print(r[0].split("/mmi-trial/")[-1], f"[{r[1]}]", r[2][:90])
'
```
Focus on `class.notFound` / `method.notFound` / `staticMethod.notFound` / signature identifiers — those are the
upgrade's real breakage. **Always tear the worktree down:**
```sh
git worktree remove --force .build/mmi-trial
```

### 6. Scar-tissue inventory (debt from the last major)
List the files `phpstan.dist.neon` currently excludes because of the *previous* major (renamed parent classes,
etc.) — a major upgrade should finally resolve or re-home these:
```sh
awk '/excludePaths:/{f=1} f&&/^\s*- src\//{print}' phpstan.dist.neon
```

### 7. Write the report
Write `$REPORT`. Suggested structure:
```markdown
# MMI upgrade readiness (report-only, no code/composer changes)

## Summary
- Packages & current: mmi/mmi <v>, mmi/mmi-cms <v>, mmi/mmi-sentry <v>
- Recommended next increment: <Tier 0 set, or Tier 1 target if Tier 0 is empty>
- Resolvability of Tier 1: <resolves | BLOCKED by …>

## 1. Increment ladder (smallest-first)
- **Tier 0 — in-constraint (do first):** <composer update mmi/* diff, or "none">
- **Tier 1 — next step:** <coupled target set + why (coupling/ceiling)>

## 2. Dependency resolution blockers (Tier 1)
<each composer Problem: package → constraint; call out sentry old-major pin, php-di cascade, etc. — or "none">

## 3. Documented BC breaks (from milejko/* UPGRADE/CHANGELOG)
<renamed/removed/changed, each mapped to affected src/ files via grep, grouped by module>

## 4. Empirical breaks (worktree trial)
<class.notFound/method.notFound by module + file — or "PENDING: Tier 1 doesn't resolve yet (see §2)">

## 5. Scar tissue from the previous major
<the phpstan excludePaths list — to be resolved by this upgrade>

## 6. Recommendation
<the single smallest actionable step, and what blocks the step after it>
```
Group by module; order **Tier 0 → blockers → documented → empirical**. If Tier 1 is blocked, make clear the
only actionable step today is Tier 0 (and/or resolving the named blocker upstream).

## Clean up (always)
```sh
git worktree remove --force .build/mmi-trial 2>/dev/null || true
git worktree prune
git checkout -- composer.json composer.lock 2>/dev/null || true   # only if a dry-run ever lingered
git status --short   # expect: only $REPORT added; composer.* and src/ untouched
```

## Guardrails
- Report-only: never edit `src/`, never persist `composer.json`/`composer.lock` changes, never bump versions,
  never commit/push/tag.
- Container for PHP/composer; host only for `git`/`curl`. Treat `.env`/`jwt/*` as secrets.
- Recommend the **smallest** resolvable increment; never jump straight to the biggest major if a smaller rung
  (Tier 0, or an intermediate minor) exists.
- Always remove the `.build/mmi-trial` worktree and restore `composer.*`; the main tree must end untouched.

## Checklist
- [ ] Current versions + constraints derived (no hard-coded versions)
- [ ] Tier 0 (in-constraint `composer update mmi/*`) captured
- [ ] Tier 1 target picked as the smallest coupled step; `--dry-run` resolvability tested
- [ ] Resolution blockers (sentry old-major pin, php-di cascade, …) recorded, or "resolves"
- [ ] Upstream UPGRADE/CHANGELOG fetched from milejko/* and mapped to `src/` via grep
- [ ] Empirical worktree trial run (if Tier 1 resolves) or marked PENDING; worktree removed
- [ ] Scar-tissue excludePaths listed; report written to `$REPORT`; composer.* + src/ untouched
