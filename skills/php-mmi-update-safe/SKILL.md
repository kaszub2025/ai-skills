---
name: php-mmi-update-safe
description: Advance the MMI framework packages (mmi/mmi, mmi/mmi-cms, mmi/mmi-sentry) by the SMALLEST possible non-breaking step — ONE package, ONE version at a time (e.g. a single patch even if several are ahead), never crossing a major. It bumps the composer lock (keeping the existing caret constraint), verifies with PHPStan + full unit/integration tests + cs-fixer, and leaves the change for review. Use when asked to "update mmi safely", "bump mmi one patch", "do the next safe mmi update", or "catch up mmi within the current major". Patches/minors only — a major step is deferred to the separate mmi-major-upgrade skill. Never commits, never widens a constraint across a major.
user-invocable: true
model: sonnet
---

## Context
This is the **safe/non-breaking** half of the MMI upgrade tooling: it walks the three framework packages
(`mmi/mmi`, `mmi/mmi-cms`, `mmi/mmi-sentry`) forward through **patch and minor** releases, which *should* be BC by
semver — but **MMI does not strictly follow semver**, so each step still checks the target version's changelog
(step 2b) and is backed by a full verify gate. The **breaking** path (any **major**, e.g. `mmi 4→5` /
`mmi-cms 5→6`, with its dependency cascade and
BC fixes) is a **separate skill — `mmi-major-upgrade`** — and is explicitly out of scope here.

Two hard rules from the design:
1. **One package per run.** Never update several packages together. (Coupling is only ever a *major* concern,
   which this skill doesn't touch.)
2. **Smallest step possible.** Step to the *immediately next* available version — a single patch even if three
   are ahead — not the latest. Re-run to take the next step.

Everything runs in the dev container `dln-backend-php-fpm-site-dev` (never host PHP). **Never** commit/push/tag,
**never** edit a constraint to cross a major, **never** touch `Dockerfile`/CI. Leave the bump in the working
tree for the human. If a step lands on a **major boundary**, stop and point at `mmi-major-upgrade`.

### Key mechanic — step the lock by one version, keep the constraint
`composer update <pkg> --with '<pkg>:<next-version>'` moves **only** `<pkg>` to an exact intermediate version
while leaving `composer.json` untouched (the temporary constraint must be a subset of the existing caret, which
it always is for an in-major patch/minor). Example: `composer update mmi/mmi --with 'mmi/mmi:4.2.9'`.
No `composer.json` edits are needed — `^major` already permits every in-major patch/minor.

## Prerequisites
- Dev stack up: `docker compose ps` shows `dln-backend-php-fpm-site-dev` (else `make start`).
- Working tree clean-ish for `composer.*` and `src/` so the step's diff is unambiguous (else show
  `git status --short` and stop).
- Helper: `RUN="docker compose exec -T dln-backend-php-fpm-site-dev"`.

## Workflow

### 1. Derive each package's smallest next step (in-major only)
```sh
RUN="docker compose exec -T dln-backend-php-fpm-site-dev"
for p in mmi/mmi mmi/mmi-cms mmi/mmi-sentry; do
  cur=$($RUN composer show "$p" 2>/dev/null | awk '/^versions/{print $4}')
  $RUN composer show "$p" --all 2>/dev/null | sed -n 's/^versions : //p' | tr ',' '\n' \
      | sed -E 's/^ *//; s/^\* *//; s/^v//' | grep -viE 'dev|rc|beta|alpha' \
      | python3 -c "
import sys
cur='$cur'.lstrip('v')
def key(v): return [int(x) for x in v.split('.') if x.isdigit()]
ck=key(cur); cmaj=ck[0] if ck else 0
cand=sorted({v.strip() for v in sys.stdin if v.strip()}, key=key)
higher=[v for v in cand if key(v)>ck]
in_major=[v for v in higher if key(v)[0]==cmaj]
if in_major:                      # a patch/minor step exists → this skill acts
    print('$p %s -> %s  [STEP]' % (cur, in_major[0]))
elif higher:                      # only bigger versions, and they are a new MAJOR
    print('$p %s -> (no in-major step; next is MAJOR %s → use mmi-major-upgrade)' % (cur, higher[0]))
else:                             # nothing newer at all
    print('$p %s -> (UP TO DATE; no newer version)' % cur)
"
done
```
This classifies each package into exactly one of three states: **`[STEP]`** (a patch/minor is available),
**MAJOR-only** (defer to `mmi-major-upgrade`), or **UP TO DATE** (nothing to do).

### 2. Choose the target — one package, one step
- If the user named a package, use it. Otherwise default to the first package **in dependency order**
  (`mmi/mmi` → `mmi/mmi-cms` → `mmi/mmi-sentry`) that is in the **`[STEP]`** state — update the core before
  dependents.
- **If NO package is in `[STEP]` state → stop here, make no changes, and report the end state**, distinguishing
  the two reasons per package:
  - all remaining packages **UP TO DATE** → "MMI is fully up to date on the safe (patch/minor) track — nothing
    to do."
  - some are **MAJOR-only** → "No safe steps left; the only remaining updates are majors (`<pkg> <cur> → <major>`
    …) — use `mmi-major-upgrade`."
  - a mix → say which packages are up to date and which await a major.
  Either way this is a clean no-op exit (no bump, no verify, nothing parked).
- Announce exactly which single `pkg: cur -> next` this run will apply.

### 2b. Check the target version's changelog/release note (semver is NOT reliable here)
**MMI does not strictly follow semver** — breaking changes have shipped in *minor* releases (e.g. `mmi-cms
5.8.1`: "`->getUrl()` replaced with `->getThumbUrl()`/`->getDownloadUrl()`"). So before applying, read the
upstream note for the **exact target tag** (repo map: `mmi/mmi`→`milejko/mmi`, `mmi/mmi-cms`→`milejko/mmi-cms`,
`mmi/mmi-sentry`→`milejko/mmi-sentry`):
```sh
REPO=milejko/mmi-cms; NEXT=5.8.34                 # from step 2
note=$(curl -s "https://api.github.com/repos/$REPO/releases/tags/$NEXT" | python3 -c 'import sys,json;print((json.load(sys.stdin).get("body") or "").strip())')
echo "--- release note for $NEXT ---"; echo "${note:-(empty / auto-generated)}"
echo "$note" | grep -iE 'break|removed|renamed|replaced|no longer|deprecat|migrat' && echo ">> BREAKING-CHANGE SIGNAL" || echo ">> no breaking keywords"
```
(Also note the `compare/<cur>...<next>` link in the note for the exact diff if you need detail.)

**Decision — let the grep impact drive the outcome (don't just "ask and proceed"):**
- **No breaking signal** (empty / auto-generated / no keywords) → **proceed** to step 3 (verify gate backstops).
- **Breaking signal that names a symbol** (method/class/config key) → grep our code for it:
  ```sh
  grep -rn 'getUrl(' src/        # the symbol from the note
  ```
  - **Not used in `src/`** → the break can't affect us → **proceed** to step 3 (note it in the report; verify
    confirms).
  - **Used in `src/`** → this step **would break us**, and adapting the call sites is *fix work beyond the "safe"
    skill's remit* → **do NOT apply.** Park the step as **blocked** — record it per **"Recording a blocker"**
    below (self-contained: verbatim release note + every impacted `file:line` with code + remediation + the
    resume command), tell the user the safe step is held until the code is adapted, and **move on to the next
    package** in dependency order (or stop if none left). No composer change this run.
- **Breaking signal that is behavioral / not greppable to a symbol** (e.g. "changed default of X") → PHPStan and
  unit tests may not catch it → surface the note and **require explicit user confirmation** to proceed; if they
  confirm, continue to step 3 and lean hard on `make test-integration` + their review. If they decline, park as
  blocked per **"Recording a blocker"** below.

Do **not** auto-apply a documented breaking change that affects our code.

### 3. Apply the single-version step (lock only, constraint untouched)
```sh
PKG=mmi/mmi; NEXT=4.2.9     # from step 2 (a [STEP] candidate)
$RUN composer update "$PKG" --with "$PKG:$NEXT" 2>&1 | grep -iE 'Upgrading|Nothing|Problem' | head
```
Confirm the diff is exactly this one package (no constraint change):
```sh
git diff composer.json    # expect: EMPTY (no constraint edit)
git --no-pager diff composer.lock | grep -iE '"name": "mmi|"version"' | head
```
If `composer.json` changed, or any package other than `$PKG` moved in the lock → something's off; revert
(step 5-fail) and stop.

### 4. Verify (hard gate — all must pass)
```sh
# 1) PHPStan delta must end at 0 (baseline kept + target phpVersion)
CUR=$(grep -m1 'ARG PHP_VERSION' Dockerfile | grep -oE '[0-9]+\.[0-9]+'); TMAJ=${CUR%.*}; TMIN=${CUR#*.}
PHPID=$((TMAJ*10000 + TMIN*100))   # current runtime; this skill doesn't change PHP
mkdir -p .build
printf 'includes:\n    - ../phpstan.dist.neon\nparameters:\n    phpVersion: %s\n' "$PHPID" > .build/mmi-safe.phpstan.neon
$RUN vendor/bin/phpstan analyse --configuration=.build/mmi-safe.phpstan.neon \
  --error-format=json --no-progress --memory-limit=1G 2>/dev/null > .build/mmi-safe.phpstan.json
python3 - <<'PY'
import json
d=json.load(open(".build/mmi-safe.phpstan.json"))
rows=[(p,m.get("identifier","?"),m["message"]) for p,f in d["files"].items() for m in f["messages"]]
unm=[r for r in rows if r[1]=="ignore.unmatched"]; gen=[r for r in rows if r[1]!="ignore.unmatched"]
print("total:",d["totals"]["file_errors"],"| removable(ignore.unmatched):",len(unm),"| GENUINE:",len(gen))
for r in gen[:40]: print("  GENUINE",r[0].split('/app/')[-1],f"[{r[1]}]",r[2][:100])
PY

# 2) Full unit + integration tests   3) style
make test-unit
make test-integration
$RUN composer cs-check
```
PHPStan is a **hard blocking gate (delta must end at 0)** — same rules as the other upgrade skills:
- Only `ignore.unmatched` reports, each a baseline entry this bump **resolved** → remove just those entries from
  `phpstan-baseline.neon` (**shrink only, never add**), re-run, confirm 0. The shrunk baseline is part of the
  run's diff.
- **Any genuine-new PHPStan error, or a test/cs failure → HARD FAIL** (step 5-fail). A patch/minor shouldn't
  break anything; if it does, that's a real signal — stop, don't paper over it, never grow the baseline.

### 5. Finish
**On green (5-ok):** leave the change for the human. Report:
- `Stepped <pkg>: <cur> -> <next>` (patch/minor), `git diff --stat`.
- Suggested commit: `chore(deps): update <pkg> to <next>`.
- **Next step** this skill would take on re-run (next version of this pkg, or switch to the next package, or
  "major boundary → mmi-major-upgrade").
- If `mmi-upgrade-readiness.md` exists, update its current-version line(s) for `<pkg>`.

**On hard fail (5-fail):** restore state and record the blocker:
```sh
git checkout -- composer.json composer.lock
$RUN composer install --no-interaction 2>&1 | tail -3
```
Then append a **self-contained** `## ⛔ Blocked` note to `copilot/findings/mmi-upgrade-readiness.md` per
**"Recording a blocker"** below. Leave that package parked (a re-run should offer the next package or wait for
the human). **Never** commit.

## Recording a blocker (must be self-contained — the next session must NOT need the mmi repos)
Whenever you park a step (a **2b changelog break that affects our code**, a **2b declined behavioral break**, or
a **step-5 verify failure**), append a `## ⛔ Blocked` section to `copilot/findings/mmi-upgrade-readiness.md`
that contains **everything needed to fix/apply it later without re-fetching anything**:

- **Step:** `<pkg> <cur> -> <next>` and the **date**; note "composer NOT changed — step parked".
- **Why blocked:** `changelog breaking change (affects our code)` / `behavioral break (user declined)` /
  `verify failure (phpstan/tests/cs)`.
- **Upstream note — VERBATIM:** paste the **full release-note body** for `<next>` (not a summary) so nobody has
  to hit GitHub again, plus the `compare/<cur>...<next>` URL for reference.
- **Affected API:** the exact symbol(s)/config/behavior that changed, and the **required remediation** read from
  the note (e.g. "`->getUrl()` → use `->getThumbUrl()` for thumbnails or `->getDownloadUrl()` for downloads").
- **Our impacted call sites:** every `file:line` from the `grep`, **each with the surrounding code line** pasted
  in, so the fix can be written straight from the report. (For a verify failure: paste the genuine-new PHPStan
  errors `file:line [identifier] message`, or the failing test names / cs diff.)
- **How to resume:** the precise steps — "adapt the N sites above, then
  `composer update <pkg> --with '<pkg>:<next>'`, then verify (PHPStan delta 0 + `make test-unit` +
  `make test-integration` + `composer cs-check`)". Include the exact apply command.

Capture it richly enough that a fresh session can act on the `## ⛔ Blocked` section alone. Do not mark the step
done; leave the package parked.

## Clean up (always)
```sh
rm -f .build/mmi-safe.phpstan.neon .build/mmi-safe.phpstan.json
git status --short   # expect: only composer.lock (+ maybe a shrunk phpstan-baseline.neon / the report) changed
```

## Guardrails
- **One package, one version, per run. Smallest step** (immediately next, not latest). Never batch packages.
- **Patches/minors only** — never cross a major; defer any major to `mmi-major-upgrade`.
- **Never edit a constraint** — `--with` steps the lock within the existing caret; `composer.json` must stay
  unchanged. (If an in-major step were ever blocked by a too-tight constraint, surface it — don't silently widen.)
- Container-only; never host PHP. Never commit/push/tag; never touch `Dockerfile`/CI.
- Verify is a hard gate: PHPStan delta 0 (baseline **shrink-only**) + unit + integration + cs-check. On fail,
  revert composer.* and record the blocker; never grow the baseline.

## Checklist
- [ ] Per-package state computed: `[STEP]` / MAJOR-only / UP-TO-DATE; one `[STEP]` target chosen (user-named or dependency-order default)
- [ ] If no package has a `[STEP]` → clean no-op exit reporting up-to-date vs major-only (no bump, nothing parked)
- [ ] Target tag's release note checked; breaking signal → grep `src/`: unused→proceed, used→park as blocked (no apply), behavioral→confirm
- [ ] Applied via `composer update <pkg> --with '<pkg>:<next>'`; `composer.json` unchanged; only `<pkg>` moved
- [ ] PHPStan delta 0 (removing only resolved baseline entries) + `make test-unit` + `make test-integration` + cs-check pass
- [ ] Green: reported step + diff stat + suggested commit + next step; readiness report current-version updated
- [ ] Fail/blocked: composer.* reverted, **self-contained `## ⛔ Blocked`** recorded (verbatim release note + impacted `file:line`+code + remediation + resume command), package parked, nothing committed; `.build/` cleaned
