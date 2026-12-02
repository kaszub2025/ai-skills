---
name: php-mmi-major-upgrade
description: Apply a BREAKING major upgrade of an MMI framework package (e.g. mmi/mmi 4→5, mmi/mmi-cms 5→6) IN STAGES — one durable step per run. Stage 0 bumps the coordinated package set (resolver-discovered), gathers BC intel from the milejko/* repos, and writes a categorized break map to the report; each later run fixes ONE break category and re-verifies; the final run proves the whole upgrade green (PHPStan + full unit/integration + cs). Use when asked to "do the mmi major upgrade", "continue the mmi major upgrade", "fix the next mmi break category", or when mmi-update-safe reports the only step left is a major. One major at a time; leaves every change in the working tree for review. Never commits, never bumps the PHP version/CI.
user-invocable: true
---

## Context
This is the **breaking** half of the MMI upgrade tooling — the counterpart to `mmi-update-safe` (patch/minor
only). A framework **major** carries real BC breaks (renamed/moved/removed classes, changed signatures,
config/DI changes) plus a transitive dependency cascade. There is **no transformer** — the fix is: bump →
map the breaks → fix them category-by-category → verify.

**It does apply and fix** (it must produce *working* upgraded code), but **not in one go.** Work is split into
durable stages, one per run, each a small reviewable sub-diff left in the working tree:
- **Stage 0** — bump the coordinated set once, gather intel, and write a categorized **break map** to the report.
- **Stage 1..N** — each run fixes **one** break category and re-verifies.
- **Final** — prove the whole upgrade green.

This is distinct from `mmi-upgrade-readiness` (read-only preview: resolvability + docs + PHPStan + unit in a
throwaway worktree). This skill applies into the **real tree** and runs the deeper gates readiness doesn't —
**integration tests**, **runtime php-di/DI**, and the **previously-excluded files** — and proves fixes actually work.

Stateful: it mutates `composer.*`/`vendor/`/`src/` in the working tree and leaves them for review. **Never**
commits/pushes/tags; **never** bumps the PHP runtime or CI. Container-only (`dln-backend-php-fpm-site-dev`);
host `git`/`curl` only for intel. Treat `.env`/`jwt/*` as secrets. One major at a time.

### Derive everything — never hard-code versions
```sh
RUN="docker compose exec -T dln-backend-php-fpm-site-dev"
REPORT="copilot/findings/mmi-upgrade-readiness.md"
cur_of(){ $RUN composer show "$1" 2>/dev/null | awk '/^versions/{print $4}'; }
# repo map: mmi/mmi->milejko/mmi  mmi/mmi-cms->milejko/mmi-cms  mmi/mmi-sentry->milejko/mmi-sentry
```

## Prerequisites
- Dev stack up (`make start` if needed); host `git` + `curl`.
- For **Stage 0**: `composer.*` and `src/` clean (so the bump is a clean reviewable diff).
- For **Stage 1..N / Final**: the working tree already carries the in-progress upgrade (bump + prior category
  fixes) — that is expected and is *not* "dirty"; the per-run diff is just this run's category.

## Workflow

### Step A. Determine the current stage (state-aware)
```sh
for p in mmi/mmi mmi/mmi-cms mmi/mmi-sentry; do echo "$p = $(cur_of $p)"; done
grep -n '⛔ Blocked\|## Break map' "$REPORT" 2>/dev/null
```
Route:
- Installed versions still **pre-major** (and no break map in `$REPORT`) → **Stage 0** (bump).
- Installed versions **at the target major** and `$REPORT` has a **Break map with PENDING categories** →
  **Stage k** (fix the next category).
- At target major and **no PENDING categories** → **Final** (prove green / excluded-files).
Announce which stage this run is.

---

## Stage 0 — bump the coordinated set + build the break map (once)

### 0.1 PHP-version floor — HARD BLOCK (no confirmation)
A major may *declare* a higher PHP floor than the composer constraint enforces. Take the higher of the two:
```sh
TAG=5.0.0   # lowest target tag of mmi/mmi
curl -s "https://raw.githubusercontent.com/milejko/mmi/$TAG/composer.json" | python3 -c 'import sys,json;print("composer php:",json.load(sys.stdin)["require"].get("php"))'
curl -s "https://raw.githubusercontent.com/milejko/mmi/$TAG/UPGRADE-5.0.md" | grep -iA1 'php version\|minimum\|no longer supported'
CURPHP=$(grep -m1 'ARG PHP_VERSION' Dockerfile | grep -oE '[0-9]+\.[0-9]+'); echo "runtime PHP = $CURPHP"
```
**If the required/recommended floor is above the runtime (e.g. mmi 5 needs ≥8.4 while we run 8.2) → STOP. Hard
block — no confirmation, no "proceed on current PHP", even if composer would install it.** Make no changes,
write a self-contained `## ⛔ Blocked` record (PHP evidence verbatim vs runtime; "run `php-upgrade-*` to reach
≥<floor> first, then re-run"), exit. Continue only when `runtime ≥ floor`.

### 0.2 Pick the target major + discover the coordinated set (resolver-driven)
Target = the chosen package's next major (lowest, e.g. `mmi/mmi:^5.0`); prefer the readiness recommendation.
```sh
$RUN composer require mmi/mmi:^5.0 --dry-run --update-with-all-dependencies --no-interaction 2>&1 \
  | sed -n '/Problem/,/^$/p;/Lock file operations/,/Installing/p'
```
If a sibling conflict appears (e.g. `mmi-cms … requires mmi ^5`), **add that sibling's matching major** and
re-dry-run until it resolves. The resolving set is the **coordinated set**; record the transitive cascade
(e.g. `php-di 6→7`, `symfony/* 6→7`). Never assume coupling — derive it here.

### 0.3 Gather BC intel from milejko/* (asymmetric sources)
- **Core (`mmi/mmi`) — authoritative `UPGRADE-<major>.0.md`:** `curl -s ".../mmi/$TAG/UPGRADE-5.0.md"` — read fully.
- **CMS (`mmi/mmi-cms`) — usually NO guide:** reconstruct from the tag compare + release-note BC lines:
  ```sh
  CUR=$(cur_of mmi/mmi-cms); CTAG=6.0.0
  curl -s "https://api.github.com/repos/milejko/mmi-cms/compare/$CUR...$CTAG" | python3 -c 'import sys,json;d=json.load(sys.stdin);print("commits:",d["total_commits"]);[print(" ",f["filename"]) for f in d.get("files",[])[:80]]'
  curl -s "https://api.github.com/repos/milejko/mmi-cms/releases?per_page=100" | python3 -c '
import sys,json
for r in json.load(sys.stdin):
    b=(r.get("body") or "")
    if any(w in b.lower() for w in ("break","removed","renamed","replaced","no longer","migrat")):
        print(r["tag_name"],"::",b.strip().replace(chr(10)," ")[:200])'
  ```
- **Sentry:** read its target release note. **Map every documented break to our code** (`grep -rn '<Symbol>' src/`).

### 0.4 Apply the coordinated bump (the one stage that touches composer.*)
```sh
$RUN composer require mmi/mmi:^5.0 mmi/mmi-cms:^6.0 --update-with-all-dependencies --no-interaction 2>&1 | tail -8
git --no-pager diff composer.json   # expect: only the intended constraint widenings
```
If the app can't even autoload/parse afterward, make the **minimal** parse-level fix needed so PHPStan can run
(record it as its own category). Do **not** start fixing real fallout yet.

### 0.5 Enumerate the fallout and write the break map
Run the gates to capture every break, then categorize (don't fix yet):
```sh
CURPHP=$(grep -m1 'ARG PHP_VERSION' Dockerfile | grep -oE '[0-9]+\.[0-9]+'); M=${CURPHP%.*}; N=${CURPHP#*.}
PHPID=$((M*10000 + N*100)); mkdir -p .build
printf 'includes:\n    - ../phpstan.dist.neon\nparameters:\n    phpVersion: %s\n' "$PHPID" > .build/mmi-major.phpstan.neon
$RUN vendor/bin/phpstan analyse --configuration=.build/mmi-major.phpstan.neon --error-format=json --no-progress --memory-limit=1G 2>/dev/null > .build/mmi-major.phpstan.json
$RUN vendor/bin/phpunit --no-coverage 2>&1 | tail -15     # unit failures
make test-integration 2>&1 | tail -20                      # integration failures (readiness never ran these)
```
Partition the genuine-new PHPStan errors + test failures into **break categories** — a class rename, a moved
namespace, a changed signature, a DI/php-di-7 change, a config shape, a dropped-dep usage, etc. — cross-referenced
with the §0.3 intel. Write a **`## Break map — mmi major <set>`** section to `$REPORT`: the coordinated set +
cascade, and an **ordered (most-files-first) list of categories**, each marked `PENDING` and containing — so a
later run (or session) needs nothing else — the break description + remediation (from intel, verbatim where
useful) and every affected `file:line` with the pasted source line.

**End of Stage 0:** the bump is in the working tree; the tree is **expected to be red** (fallout not yet fixed).
Report: coordinated set, cascade, N categories PENDING, "re-run to fix category 1". Leave for review. **Don't commit.**

---

## Stage k — fix ONE break category per run

### k.1 Pick the next category
From `$REPORT`'s Break map, take the first **PENDING** category (top = most-files-first). Announce it and list
its files from the map.

### k.2 Apply the documented remediation across that category's files
Edit only that category's files, applying the remediation recorded in the break map / intel (e.g. rename
`OldClass`→`NewClass`, update a changed signature, migrate php-di `@Inject` annotations to attributes). Keep it
to this one category — a small reviewable sub-diff.

### k.3 Verify — intermediate gate (the suite is NOT fully green until the end)
A framework major only goes green at the **Final** stage, so an intermediate run gates on **progress, not zero**:
```sh
$RUN vendor/bin/phpstan analyse --configuration=.build/mmi-major.phpstan.neon --error-format=json --no-progress --memory-limit=1G 2>/dev/null > .build/mmi-major.phpstan.json
python3 - <<'PY'
import json
d=json.load(open(".build/mmi-major.phpstan.json"))
print("remaining genuine errors:", sum(1 for f in d["files"].values() for m in f["messages"] if m.get("identifier")!="ignore.unmatched"))
PY
```
Pass this run iff **(a)** this category's errors are resolved, **and (b)** no **new** error identifier/file
appeared that isn't already a PENDING category in the map (i.e. the remaining-error set strictly shrank and
introduced nothing new). The overall suite may still be red from other PENDING categories — that's fine.
- **Pass** → mark the category `DONE` in the Break map; report the sub-diff (`git diff --stat`), the suggested
  per-category commit, and the next PENDING category. Leave for review.
- **Fail** (can't resolve it, or it introduced genuinely new breaks) → **revert only this run's edits**
  (`git checkout -- <files touched this run>`), write a self-contained `## ⛔ Blocked` record, leave the bump +
  prior DONE categories intact, stop. A re-run can skip this category and offer the next.

---

## Final stage — prove the whole upgrade green

Reached when the Break map has **no PENDING categories**. Run the **full hard gate**:
```sh
$RUN vendor/bin/phpstan analyse --configuration=.build/mmi-major.phpstan.neon --error-format=json --no-progress --memory-limit=1G 2>/dev/null > .build/mmi-major.phpstan.json
python3 - <<'PY'
import json
d=json.load(open(".build/mmi-major.phpstan.json"))
rows=[(p,m.get("identifier","?"),m["message"]) for p,f in d["files"].items() for m in f["messages"]]
unm=[r for r in rows if r[1]=="ignore.unmatched"]; gen=[r for r in rows if r[1]!="ignore.unmatched"]
print("GENUINE:",len(gen),"| removable(ignore.unmatched):",len(unm))
for r in gen[:40]: print("  ",r[0].split('/app/')[-1],f"[{r[1]}]",r[2][:100])
PY
make test-unit
make test-integration
$RUN composer cs-check
```
- **Residual genuine-new errors / test failures** → Stage 0 under-categorized: **add** the new categories to the
  Break map as PENDING and go back to Stage k. (Don't force it green by hand-waving.)
- **PHPStan delta 0** (removing only `ignore.unmatched` entries the upgrade resolved — **shrink baseline only,
  never add**) **+ unit + integration + cs all green** → the upgrade is complete.
- **Optional trailing sub-phase — scar tissue:** try un-excluding the ~26 files `phpstan.dist.neon` excludes from
  the *previous* major; analyse under the new major; fix or re-exclude. Separate sub-diff; optional.

**Finish:** leave the whole upgrade (composer.* + vendor + category fixes + any shrunk baseline) in the working
tree. Report: coordinated set + cascade, categories fixed, `git diff --stat`, suggested final commit
(`chore(deps): upgrade mmi to <set> + adapt BC`), PHP floor confirmed satisfied, deferred items. Update
`$REPORT` current-version lines and mark the Break map resolved. **Never commit.**

## Recording a blocker (must be self-contained — the next session must NOT need the mmi repos)
Append a `## ⛔ Blocked` section to `$REPORT` with everything to resume from the report alone:
- **Where:** the stage + category (or "Stage 0 PHP floor"), the coordinated set `pkg:cur→target …` + cascade, date.
- **PHP floor** (if the block reason): required minimum (composer `php` + UPGRADE doc, verbatim) vs runtime, and
  "run `php-upgrade-*` to reach ≥<floor>, then re-run".
- **BC intel — VERBATIM:** the relevant core `UPGRADE-*.md` parts, the cms `compare/<cur>...<target>` URL + inline
  `Breaking changes:` lines — so nobody re-fetches from GitHub.
- **Break → our code:** each break with **every impacted `file:line` + pasted source line** and the concrete remediation.
- **What failed:** genuine-new PHPStan errors `file:line [identifier] message` (with source lines), failing test
  names/assertions, or cs diff.
- **How to resume:** exact commands — the bump (`composer require <set> --update-with-all-dependencies`) if not
  applied, the per-category fixes, then the gate (PHPStan delta 0 + `make test-unit` + `make test-integration` +
  `composer cs-check`).

## Clean up (always)
```sh
rm -f .build/mmi-major.phpstan.neon .build/mmi-major.phpstan.json
git status --short   # the accumulating upgrade diff (+ report); nothing committed
```

## Guardrails
- **One major at a time; one stage per run.** Stage 0 bumps once; each later run fixes exactly one break category.
- Coordinated set is **resolver-discovered**, never assumed; never batch unrelated majors.
- Container-only; never host PHP. **Never** commit/push/tag. **Never** bump the PHP runtime or CI — a target PHP
  floor above the runtime is a **hard block** (0.1), route the user to `php-upgrade-*` first.
- **`phpstan-baseline.neon` may only SHRINK** — remove entries the upgrade resolved; never add to hide fallout.
- **Intermediate runs gate on progress** (category resolved + nothing new); **only the Final run requires absolute
  green** (PHPStan 0 + unit + **integration** + cs). Integration is decisive for a framework major.
- On a failed category run: revert **only that run's edits** and record a self-contained blocker — keep the bump +
  prior DONE categories. Abandoning the whole upgrade (full composer/vendor/src revert) is a human decision.

## Checklist
- [ ] Stage determined from installed versions + `$REPORT` break map (Stage 0 / Stage k / Final)
- [ ] Stage 0: PHP floor satisfied (else hard-blocked); coordinated set resolver-discovered; intel gathered; bump applied; **break map written** (categories PENDING, each self-contained)
- [ ] Stage k: one PENDING category fixed; intermediate gate = that category resolved + no new breaks; marked DONE (or reverted + blocked)
- [ ] Final: full gate green (PHPStan delta 0 baseline-shrink-only + unit + integration + cs); residuals re-categorized, not hand-waved
- [ ] Every change left in the working tree for review; `$REPORT` updated; nothing committed; `.build/` cleaned
