---
name: php-upgrade-fix
description: Incrementally APPLY the modernizations found by the php-upgrade-readiness report, one Rector rule per run (most-files-first, with risky rules gated behind confirmation), verifying with PHPStan + the full unit/integration test suite + cs-fixer after each run, then ticking the work off the report. When no Rector rules remain, it switches to the php-cs-fixer migration set. Use when asked to "fix the PHP upgrade findings", "apply the next PHP migration rule", "start modernizing for the next PHP version", or "burn down the upgrade readiness report". Leaves changes in the working tree for review — never commits, never bumps the version.
user-invocable: true
---

## Context
This is the **apply** counterpart to `php-upgrade-readiness` (which only reports). It works through the
modernization backlog recorded in the readiness report **one Rector rule per run**, so each change stays a
small, self-contained, reviewable diff — the same philosophy as `cs-fixer-by-rule`.

Two phases:
- **Phase A — Rector** (the bulk of the backlog), until no Rector rule has any pending files.
- **Phase B — php-cs-fixer migration set** (`@PHP<tag>Migration`), handled with the `cs-fixer-by-rule` mechanics.

Everything runs **inside the dev container** `dln-backend-php-fpm-site-dev` — never host-native PHP. The skill
**never** commits/pushes/tags and **never** bumps `Dockerfile`/CI (the human owns both the commits and the
actual version cutover).

### Version-agnostic — never hard-code "8.3"
Always **derive** the target from the repo. Do **not** bake a concrete version anywhere. At the start of every
run compute these shell vars and reuse them:
```sh
RUN="docker compose exec -T dln-backend-php-fpm-site-dev"
CUR=$(grep -m1 'ARG PHP_VERSION' Dockerfile | grep -oE '[0-9]+\.[0-9]+')   # current pin, e.g. 8.2
CMAJ=${CUR%.*}; CMIN=${CUR#*.}                                             # 8 / 2
TMAJ=$CMAJ; TMIN=$((CMIN + 1)); TGT="$TMAJ.$TMIN"                          # target next minor, e.g. 8.3
TAG="${TMAJ}${TMIN}"                                                       # e.g. 83  (Rector php83 / @PHP83Migration)
PHPID=$((TMAJ * 10000 + TMIN * 100))                                      # PHPStan phpVersion id, e.g. 80300
REPORT="copilot/findings/php-${TAG}-readiness.md"
echo "current=$CUR target=$TGT tag=$TAG phpid=$PHPID report=$REPORT"
```
(If the pin crosses a major, this still works: `CMAJ.CMIN+1`. For a major rollover you'd adjust by hand — call
it out rather than guessing.)

## Prerequisites
- Dev stack up: `docker compose ps` shows `dln-backend-php-fpm-site-dev` (else `make start`).
- The readiness report exists at `$REPORT`. If not, tell the user to run `php-upgrade-readiness` first and stop.
- **Working tree clean-ish** for `src/` (no unstaged changes in the files you're about to touch) so the resulting
  diff maps to exactly this run. If dirty, show `git status --short` and stop.
- Throwaway analysis configs live under `.build/` (git-ignored via `/.build/`); created here, deleted at the end.

## Phase A — Rector

### A1. (Re)generate the Rector config and a fresh dry-run
The config is version-agnostic — `$TAG` is interpolated into the `withPhpSets()` flag (unquoted heredoc).
It also carries a **permanent skip list** (`withSkip`) for rules that are **fundamentally incompatible with this
repo's own quality gates** — not fixable debt, but rules whose output this project's tooling rejects by policy, so
they must never be applied or even re-surfaced in a dry-run. **Current permanent skips:**
- `TernaryToElvisRector` — rewrites `$x ? $x : $y` → `$x ?: $y`, but `phpstan/phpstan-strict-rules`
  (auto-enabled via `phpstan/extension-installer`) bans the short ternary (`ternary.shortNotAllowed`). See the
  `## ⛔ Blocked (permanent — policy conflict)` section in `$REPORT` for the full trace.

(This is distinct from report-**parked** rules in A2: those are blocked by *fixable* debt and can be unblocked by a
human; a `withSkip` entry here is a settled policy decision. Add a rule here only when its output provably
violates a repo-enforced linter rule — strict-rules, cs-fixer, deptrac — not merely because a run failed.)
```sh
mkdir -p .build
cat > .build/php-readiness.rector.php <<PHP
<?php
declare(strict_types=1);
use Rector\Config\RectorConfig;
return RectorConfig::configure()
    ->withPaths([dirname(__DIR__) . '/src'])
    ->withPhpSets(php${TAG}: true)
    // Permanent skips — output rejected by this repo's own gates (phpstan-strict-rules etc.); never re-surface.
    ->withSkip([
        Rector\Php53\Rector\Ternary\TernaryToElvisRector::class, // ?: banned by phpstan-strict-rules (ternary.shortNotAllowed)
    ]);
PHP
$RUN vendor/bin/rector process src --config=.build/php-readiness.rector.php \
  --dry-run --clear-cache --output-format=json --no-progress-bar 2>/dev/null > .build/rector-out.json
```
> Always pass `--clear-cache` — Rector caches dry-run results and would otherwise report 0 changes on re-runs.

Parse pending rules (count + FQCN, needed for `--only`):
```sh
python3 - <<'PY'
import json
from collections import Counter
d=json.load(open(".build/rector-out.json"))
diffs=d.get("file_diffs",[])
cnt=Counter()
for fd in diffs:
    for r in fd.get("applied_rectors",[]):
        cnt[r]+=1
print("pending Rector files:", len(diffs))
for r,c in cnt.most_common(): print(f"{c:4}  {r}")
PY
```
- **If `len(diffs) == 0`** → Phase A is complete. Go to **Phase B**.

### A2. Pick this run's target set (most-files-first, with tail-batching)

**First, build the skip-set of parked rules and exclude them from the candidates.** A rule that previously
hard-failed — and that the user chose to park (A5-triage) — is recorded under a `## ⛔ Blocked` section in
`$REPORT` (see A5-blocked). These are **parked**: the skill must **not** re-select them until a human clears the
blocker — otherwise every run keeps retrying the same failing rule and never makes progress. Harvest the parked
rule short-names from the report and drop them from the pending set:
```sh
python3 - <<'PY'
import re, os
report=os.environ.get("REPORT")
txt=open(report).read() if report and os.path.exists(report) else ""
# collect everything under any "## ⛔ Blocked" section until the next "## " heading
blocks=re.findall(r'##\s*⛔\s*Blocked.*?(?=\n##\s|\Z)', txt, re.S)
parked=set(re.findall(r'[A-Za-z0-9_]+Rector', "\n".join(blocks)))
print("PARKED (skipped this run):", sorted(parked) or "none")
PY
```
Treat any rule whose short-name is in **PARKED** as if it had 0 pending files for the selection below. (If a
parked rule's section has since been resolved/removed from the report by a human, it naturally re-enters the
candidate set.)

Then, over the **remaining (non-parked)** pending rules, let **M** = the highest pending file-count among them.
- **If M ≥ 4:** target = the **single** top rule (one rule this run). Ties: prefer a *safe* rule (see A3),
  else alphabetical — still just one rule.
- **If M ≤ 3:** target = **all** pending rules whose count **== M**. (So one run does every 3-file rule, the
  next every 2-file rule, the next every 1-file rule.)
- **If every pending rule is parked** (no candidates left) → report that only blocked rules remain, list them
  with a pointer to their `## ⛔ Blocked` sections, and stop. Phase A's *applyable* backlog is done; the
  remaining rules need their blockers cleared by a human first.

Show the user the ranked list, which rule(s) are **parked/skipped** this run, and which rule(s) this run will target.

### A3. Risk split — safe auto-applies, everything else needs confirmation
Classify each targeted rule by its **short name**:

**SAFE allowlist (apply automatically — semantically equivalent):**
`TernaryToNullCoalescingRector`, `TernaryToElvisRector`, `IfToNullCoalescingAssignRector`,
`NullCoalescingOperatorRector`, `StrContainsRector`, `StrStartsWithRector`, `ClosureToArrowFunctionRector`,
`ClassOnObjectRector`, `ListToArrayDestructRector`, `RemoveUnusedVariableInCatchRector`,
`ConsistentImplodeRector`, `CurlyToSquareBracketArrayStringRector`, `PowToExpRector`,
`StringifyStrNeedlesRector`, `FunctionFirstClassCallableRector`.

**RISKY — behavior-sensitive (apply only after explicit per-rule confirmation; state the caveat):**
- `ChangeSwitchToMatchRector` — `match` uses strict `===` (vs `switch` loose `==`) **and throws
  `UnhandledMatchError`** when nothing matches. Verify every converted switch had a `default`/total coverage.
- `RandomFunctionRector` — `rand`/`mt_rand` → `random_int` (CSPRNG; **throws** on failure; slower). Fine for
  tokens/security, scrutinize hot loops.
- `ReadOnlyPropertyRector` — ⚠️ **MMI ORM `*Record`s and many models are hydrated by reflection/magic**;
  marking a property `readonly` can break hydration or any legitimate late write. Only for genuinely
  construct-once properties; confirm the class isn't ORM/reflection-populated.
- `ClassPropertyAssignToConstructorPromotionRector` — restructures the constructor; interacts with DI
  factories, reflection, and property order. Review promoted classes individually.
- `RestoreDefaultNullToNullableTypePropertyRector` — turns an uninitialized nullable typed property into
  `= null`; changes `isset()`/"uninitialized vs null" semantics.
- `RemoveExtraParametersRector` — removes "extra" call args; **breaks callees that read them via
  `func_get_args()`**/variadics. Confirm the target signature.
- `OptionalParametersAfterRequiredRector` — reorders parameters; affects positional/named call sites.
- `AddParamBasedOnParentClassMethodRector` — widens a child signature to match the parent; review overrides/callers.
- `ReturnNeverTypeRector` — adds `: never`; breaks if the method can actually return or a child overrides it.
- `StringableForToStringRector` — adds `implements Stringable`; usually safe but changes the type contract.
- `ThisCallOnStaticMethodToStaticCallRector` — `$this->m()` → `self::m()` for static `m`; watch late static binding.

**Any rule not in either list → treat as RISKY/unclassified:** apply only after confirmation, with the note
"unclassified rule — review the diff carefully" (keeps the skill safe for other target versions).

Procedure:
1. Apply all **SAFE** targeted rules now (A4).
2. For **RISKY/unclassified** targeted rules, present each with its caveat and use the `ask_user` tool to get an
   explicit yes/no per rule. Apply only the confirmed ones.
3. **If M ≥ 4 and the single top rule is risky and the user declines**, drop to the next rule down the ranking
   and re-evaluate A2/A3 for this run, so the run still makes progress (don't force a risky change).

### A4. Apply the chosen rule(s) — one `--only` invocation per rule
`--only` takes the **full FQCN** (from the parse in A1):
```sh
FQCN='Rector\Php70\Rector\Ternary\TernaryToNullCoalescingRector'   # example
$RUN vendor/bin/rector process src --config=.build/php-readiness.rector.php \
  --only="$FQCN" --clear-cache --no-progress-bar 2>/dev/null | tail -5
```
Loop over each confirmed rule in the target set. This is the source of truth for the diff.

### A5. Verify (all must pass before you tick anything off)
```sh
# 1) PHPStan delta must stay green (baseline kept + target phpVersion → expect 0)
cat > .build/php-readiness.phpstan.neon <<NEON
includes:
    - ../phpstan.dist.neon
parameters:
    phpVersion: ${PHPID}
NEON
$RUN vendor/bin/phpstan analyse --configuration=.build/php-readiness.phpstan.neon \
  --error-format=json --no-progress --memory-limit=1G 2>/dev/null > .build/phpstan-after.json
python3 - <<'PY'
import json
d=json.load(open(".build/phpstan-after.json"))
rows=[(p, m.get("identifier","?"), m["message"]) for p,f in d["files"].items() for m in f["messages"]]
unmatched=[r for r in rows if r[1]=="ignore.unmatched"]
genuine=[r for r in rows if r[1]!="ignore.unmatched"]
print("total new:", d["totals"]["file_errors"],
      "| ignore.unmatched (fixed→removable):", len(unmatched),
      "| genuine new:", len(genuine))
for r in genuine[:40]: print("  GENUINE", r[0].split('/app/')[-1], f"[{r[1]}]", r[2][:110])
PY

# 2) Full unit + integration tests
make test-unit
make test-integration

# 3) Style still clean
$RUN composer cs-check
```
**PHPStan is a HARD BLOCKING gate — the delta must end at 0.** But a modernization legitimately *resolves* some
previously-baselined errors, which PHPStan then reports as `ignore.unmatched` (the old baseline pattern no longer
matches because the error is gone). Split the output:

- **Only `ignore.unmatched` reports, and each corresponds to a baseline entry the fix resolved** → this is the
  normal, expected case. Go to **A6-baseline (shrink)**: *remove* those now-obsolete entries from
  `phpstan-baseline.neon`, then re-run PHPStan and confirm it's back to **0**.
- **Any `genuine new` error** (e.g. `nullCoalesce.*`, re-exposed `property.notFound`, type/method errors) →
  **STOP AND ASK — do not revert yet** (see **A5-triage** below). The delta is still a hard gate and the baseline
  still may never grow, but the *decision* between "fix the findings" and "revert and park" belongs to the user.
- **Tests or `cs-check` fail** → same handling: diagnose first, then **A5-triage** (ask before reverting).
  `match`/readonly/promotion are the usual behavioral culprits — exactly why they're gated.

### A5-triage. Diagnose, then let the user choose (never auto-revert)
A genuine-new error is **not** automatically the rule's fault. Most often the rule merely **unmasks pre-existing
debt** that a line-sensitive baseline entry was hiding — and that debt is frequently a **real latent bug** worth
fixing on its own merits. Reverting on sight throws that discovery away.

So when the gate fails, **keep the working tree as-is** and first **classify every genuine-new finding** into:

- **(a) False positive / not safely fixable** — the code is correct and the *annotation* is wrong (e.g. generated
  ORM `@var`/`@method` claiming non-nullable, vendor types you cannot edit). ⚠️ "Simplifying" these to satisfy
  PHPStan would introduce a real bug. These genuinely block the rule.
- **(b) Genuinely fixable debt** — undeclared magic properties, dead code, wrong/missing class references,
  line-sensitive baseline entries whose underlying error is real.

**Verify the classification before presenting it** — read each site, and where behaviour is in question prove it
in the container (`$RUN php -r '…'`) rather than trusting the analyser. State what you actually confirmed.

Then present the split to the user with `ask_user` and offer, at minimum:
1. **Fix the (b) findings now**, then re-verify and continue with the rule.
2. **Fix only (b), standalone, without the rule** — the (a) blockers stay, the rule is parked, but the real bugs
   still get fixed and the baseline still shrinks. Usually the best outcome when (a) is non-empty: the (b) items
   are pre-existing debt, so they stand on their own and need no Rector change at all.
3. **Revert everything and park the rule** (the old default).
4. Where relevant: fix the *root cause* that makes (a) false-positive (e.g. teach the DAO generator to emit
   nullable annotations), which unblocks the rule properly.

Only after the user picks do you act. If they choose revert, proceed exactly as before: `git checkout --
<paths from git diff --name-only>`, then **A5-blocked**. If they choose a fix path, apply it and re-run the full
A5 gate; a rule only counts as applied when the delta is back to 0.

**Non-negotiable regardless of the choice:** never silence a genuine-new error by **adding** a baseline entry —
the baseline may only shrink. Fixing (b) in code and *deleting* its now-obsolete entries is the shrink path and is
always allowed, even when the rule itself ends up reverted.

### A5-blocked. Persist the blocker to the report (when the user chooses to park the rule)
Reached from **A5-triage** once the user opts to revert/park. Append (or update) a **`## ⛔ Blocked — fix before
continuing`** section near the top of `$REPORT`. It must be **self-contained** — a fresh session has to be able to
fix/apply it from the report alone, **without re-running the analysis**:
- **Rule attempted** (short name + FQCN) and **date**; note "code reverted — rule parked".
- **What failed**: PHPStan genuine-new / test / cs-check, with counts.
- **The A5-triage (a)/(b) split**, so the next session doesn't re-derive it. For each **(a)** item say explicitly
  *why it is a false positive* and warn that "simplifying" it would introduce a bug. Mark any **(b)** items the
  user already had you fix as ✅ done (with the commit/date), so only the real blockers remain open.
- **Each genuine-new PHPStan error** (from `.build/phpstan-after.json`): `file:line  [identifier]  message`, **and
  paste the offending source line(s)** at that location so the fix can be written straight from the report. (For
  a test failure: the failing test name(s) + assertion message; for cs: the `cs-check` diff.)
- **Removable baseline entries** the fix *would* have resolved (the `ignore.unmatched` list) — paste each, with
  its `phpstan-baseline.neon` block, so the shrink can be applied later without re-deriving it.
- ⚠️ **Do not write any other rule's full `…Rector` class name into a `## ⛔ Blocked` section** — A2 harvests
  *every* `…Rector` token found there, so merely mentioning a sibling rule silently parks it too. Refer to it
  without the `Rector` suffix and say why.
- **Likely root cause & concrete remediation per site**, e.g. "real latent bug masked by a line-sensitive
  baseline ignore → declare the `$fileCategoryId` property on `FileAdmin\IndexController` (don't baseline)" or
  "redundant `isset()` ternary exposed as dead code → drop the `?? …`". Be specific enough to edit from.
- **How to resume** (exact commands): "fix the sites above, then re-apply the rule
  `$RUN vendor/bin/rector process src --config=.build/php-readiness.rector.php --only=<FQCN> --clear-cache`, then
  verify (PHPStan delta 0 + `make test-unit` + `make test-integration` + `composer cs-check`)".

Capture it richly enough that the `## ⛔ Blocked` section stands alone. Do not mark the rule done; leave it
pending. Recording it under `## ⛔ Blocked` **parks** the rule: A2 harvests these sections and excludes the rule
from candidate selection on every subsequent run, so the skill automatically moves on to the next applyable rule
down the ranking and the blocked ones accumulate as the only leftover. Never retry a parked rule automatically —
it re-enters the candidate set only when a human clears (removes/resolves) its `## ⛔ Blocked` section.

### A6-baseline. Shrink the baseline (removal only — never add)
Only when the sole PHPStan reports are `ignore.unmatched` for entries the fix genuinely resolved: delete those
specific entries from `phpstan-baseline.neon` (match each unmatched message/path to its block and remove it),
then confirm:
```sh
$RUN vendor/bin/phpstan analyse --configuration=.build/php-readiness.phpstan.neon \
  --no-progress --memory-limit=1G 2>/dev/null | tail -3   # expect: [OK] No errors
```
If removing them drops the delta to 0 → proceed. The shrunk `phpstan-baseline.neon` is part of this run's diff
(left for the human to review/commit alongside the code). If removal does **not** reach 0, you have genuine new
errors → go to **A5-triage** (diagnose and ask; do not auto-revert).

### A6. Track progress in the report
Edit `$REPORT`: remove the applied rule(s) and their now-fixed files from the §4 Rector list, and update the
counts in the Summary + the rule table. Re-running A1 regenerates the true pending set, so the report stays an
accurate human-facing ledger of what's left.

### A7. Report (leave changes for the human)
Tell the user:
- **Rule(s) applied** + one-line description each; **files changed** (`git diff --stat`).
- **Suggested commit** (for them): `refactor: apply <Rule> for PHP $TGT (rector)`.
- **Next run's target** per A2 (so they know what re-invoking will do).
Do **not** commit. Re-invoke after they review/commit to take the next rule.

## Phase B — php-cs-fixer `@PHP<tag>Migration`
Reached when A1 reports 0 pending Rector files. Mechanics mirror the `cs-fixer-by-rule` skill (`--config` and
`--rules` can't be combined; multiple CLI paths need `--config`; `appliedFixers` only populated with `-v`):

1. **Rank** the migration set's sub-rules by files affected:
   ```sh
   cat > .build/php-readiness.cs-fixer.php <<PHP
   <?php
   \$finder = (new PhpCsFixer\Finder())->in([dirname(__DIR__) . '/src']);
   return (new PhpCsFixer\Config())
       ->setRiskyAllowed(false)
       ->setRules(['@PHP${TAG}Migration' => true])
       ->setFinder(\$finder);
   PHP
   $RUN sh -c 'vendor/bin/php-cs-fixer fix --dry-run -v --config=.build/php-readiness.cs-fixer.php --format=json 2>/dev/null' \
   | python3 -c '
import sys,json,collections
d=json.load(sys.stdin); c=collections.Counter()
for f in d.get("files",[]): c.update(set(f.get("appliedFixers",[])))
for k,v in c.most_common(): print(f"{v:4}  {k}")
print("files:",len(d.get("files",[])))'
   ```
   - Empty / `composer cs-check` already clean → **report upgrade-ready** and stop (see below).
2. **Apply the top sub-rule**, one path at a time (single-path invocations don't need `--config`):
   ```sh
   RULE=<top_fixer>
   $RUN sh -c 'for p in src tests tools; do vendor/bin/php-cs-fixer fix --rules='"$RULE"' "$p" 2>&1 | tail -1; done'
   ```
3. **Verify** exactly as A5 (PHPStan delta + `make test-unit` + `make test-integration` + `composer cs-check`).
4. **Track** in `$REPORT` (shrink the §4 cs-fixer list) and **report** (rule, `git diff --stat`, suggested
   `style: apply <rule> for PHP $TGT (php-cs-fixer)`, next sub-rule). One sub-rule per run.

### Completion
When both phases are exhausted (no Rector diffs, cs-fixer clean), report:
> All modernizations for PHP $TGT are applied and verified. The only remaining step is the version cutover —
> bump `ARG PHP_VERSION` to $TGT (and CI) **and rebuild the image** — which is intentionally left to you.

## Clean up (always)
```sh
rm -f .build/php-readiness.rector.php .build/php-readiness.phpstan.neon \
      .build/php-readiness.cs-fixer.php .build/rector-out.json .build/phpstan-after.json
```
Confirm `git status --short` shows only the intended `src/` diff (+ the `$REPORT` tick-off) and **no changes to
`Dockerfile`/CI**.

## Guardrails
- Container-only; never host PHP. Never `git commit`/`push`/`tag`. Never bump the PHP version or touch CI.
- **Never hard-code the target version** — always derive `$TGT`/`$TAG`/`$PHPID` from the `Dockerfile` pin.
- One Rector rule per run while any rule has ≥4 files; then batch per file-count (3s, then 2s, then 1s).
- **Parked rules are skipped:** rules recorded under `## ⛔ Blocked` in `$REPORT` are excluded from selection
  (A2) until a human clears their section — the skill never auto-retries a blocked rule, it moves to the next
  applyable one so only genuinely problematic rules are left behind.
- Safe rules auto-apply; risky/unclassified rules need explicit confirmation.
- **PHPStan is a hard blocking gate (delta must end at 0), alongside full unit+integration tests and cs-check.**
  The gate itself never loosens — but **never auto-revert on failure**. Diagnose first, split the findings into
  false positives vs genuinely fixable debt, and let the user choose (A5-triage). A rule's output often just
  *unmasks* pre-existing bugs that are worth fixing on their own, even if the rule itself ends up parked.
- **`phpstan-baseline.neon` may only SHRINK** — remove entries a fix resolved (surfaced as `ignore.unmatched`);
  **never add** an entry to silence a new error.
- Keep the PHPStan **baseline applied** so the check is the target-version *delta*, not the full level-5 debt.

## Checklist
- [ ] Target derived from `Dockerfile` (no hard-coded version); `$REPORT` exists; working tree clean-ish
- [ ] Parked rules (under `## ⛔ Blocked` in `$REPORT`) harvested and **excluded** from selection; if only parked rules remain, report & stop
- [ ] Fresh Rector dry-run (`--clear-cache`); pending rules ranked
- [ ] Target set chosen per the ≥4 / batch-by-count rule; risk-split; risky ones confirmed
- [ ] Rule(s) applied via `--only=<FQCN>`
- [ ] PHPStan delta ends at 0 (removing only resolved baseline entries) + `make test-unit` + `make test-integration` + `composer cs-check` all pass
- [ ] Any gate failure → **A5-triage**: diagnosed and split (a) false positives / (b) fixable debt, verified in the container, presented via `ask_user`; **no auto-revert**
- [ ] If parked → reverted, **blocker recorded in `$REPORT`** (incl. the (a)/(b) split, no sibling `…Rector` names), baseline untouched (never grown), rule skipped next run
- [ ] If (b) fixed standalone → those bugs fixed, their baseline entries **deleted**, gates re-run to 0
- [ ] `$REPORT` updated; applied rules + diff stat + suggested commit + next target reported; nothing committed
- [ ] Phase B (cs-fixer) only after all Rector rules done; `.build/` temp configs removed
