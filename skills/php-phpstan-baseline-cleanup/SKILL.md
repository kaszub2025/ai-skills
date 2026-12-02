---
name: php-phpstan-baseline-cleanup
description: Take 5 grandfathered errors from the PHPStan baseline (lowest PHPStan level first) and fix them in code, then shrink the baseline. Use when asked to "clean the baseline", "reduce phpstan baseline", or "fix baseline errors".
user-invocable: true
---

## Context
This repo runs PHPStan with a **baseline** so legacy errors are grandfathered while new code must pass
(see `docs/architecture/static-analysis.md`). This skill chips away at that debt: it picks **5** errors
that are currently hidden by `phpstan-baseline.neon`, **prefers the lowest PHPStan level first**, fixes them
for real in the code, and regenerates the baseline so it monotonically **shrinks**.

Key files (repo root): `phpstan.dist.neon` (config, `level: 5`, includes the baseline + `excludePaths`),
`phpstan-baseline.neon` (grandfathered errors). Everything runs **inside the dev container**
`dln-backend-php-fpm-site-dev` — never host-native PHP. Do **not** commit (repo policy).

## Why "lowest level first" is easy
PHPStan levels are **cumulative**: every error visible at level N is also visible at N+1. So the errors
reported when analysing at `--level=0` are exactly the lowest-level ones. To surface baselined errors you
must analyse **without** the baseline (with the baseline applied they all report as fixed). Strategy:
analyse at the **lowest `--level` that still reports errors**, and take candidates from there.

## Prerequisites
- Dev stack up: `docker compose ps` shows `dln-backend-php-fpm-site-dev` running (else `make start`).
- `phpstan.dist.neon` and `phpstan-baseline.neon` exist at repo root.
- Helper prefix used below: `RUN="docker compose exec -T dln-backend-php-fpm-site-dev"`.

## Workflow

### 1. Build a baseline-free config
The baseline is applied via an `includes:` line. Strip it into a temp config so grandfathered errors surface:
```sh
grep -v -e '^includes:' -e 'phpstan-baseline.neon' phpstan.dist.neon > .phpstan-nobaseline.neon
```
This keeps the same `level`, `paths`, and `excludePaths`, just without the baseline. (It's git-ignored; delete it at the end.)

### 2. Find the lowest level that still has errors, and collect 5 candidates
Analyse at ascending levels, stopping at the first that reports errors; pull candidates as JSON:
```sh
for L in 0 1 2 3 4 5; do
  n=$($RUN vendor/bin/phpstan analyse --configuration=.phpstan-nobaseline.neon \
        --level=$L --error-format=json --no-progress --memory-limit=1G 2>/dev/null \
      | python3 -c 'import sys,json;print(json.load(sys.stdin)["totals"]["file_errors"])')
  echo "level $L: $n errors"; [ "$n" -gt 0 ] && { echo "USE LEVEL $L"; break; }
done
```
Then dump the candidate list at that level (file, line, identifier, message):
```sh
$RUN vendor/bin/phpstan analyse --configuration=.phpstan-nobaseline.neon --level=$L \
  --error-format=json --no-progress --memory-limit=1G 2>/dev/null \
| python3 -c '
import sys,json
d=json.load(sys.stdin)
rows=[(p,m["line"],m.get("identifier","?"),m["message"]) for p,f in d["files"].items() for m in f["messages"]]
for r in rows[:40]: print(f"{r[0]}:{r[1]}  [{r[2]}]  {r[3]}")
'
```
Pick **5** to fix. Selection guidance:
- Prefer **mechanically fixable** identifiers (e.g. `variable.undefined`, `return.missing`,
  `arguments.count`, `property.notFound` from an obvious typo/rename, `nullCoalesce.*`, `isset.*`).
- **De-prioritise** `class.notFound` unless the cause is an obvious renamed/moved class you can correct
  (recall the mmi 4.0 rename `Mmi\Console\CommandAbstract` → `Mmi\Command\CommandAbstract`); genuinely
  missing symbols are not worth chasing here.
- Prefer errors in **different files** to avoid edit conflicts and keep each fix small.

### 3. Fix each candidate in code (real fixes only)
For each of the 5:
1. `view` the file around the reported line and understand the actual bug.
2. Apply the **smallest correct change** that resolves the root cause (add the missing return, fix the
   undefined variable, correct the type/argument, fix the class/namespace reference, etc.).
3. **Never suppress**: do not add `@phpstan-ignore`, do not add `ignoreErrors`, and do not widen
   `excludePaths`. Those hide debt instead of removing it.
4. Keep edits **module-local** and behaviour-preserving. If a candidate needs risky or broad changes,
   **skip it** and pick the next one from the list — quality over hitting exactly 5.

### 4. Verify the specific fixes
Re-run just the affected files (fast) to confirm those errors are gone and no new ones appeared:
```sh
$RUN vendor/bin/phpstan analyse <fixed/file/A.php> <fixed/file/B.php> \
  --configuration=.phpstan-nobaseline.neon --level=$L --no-progress --memory-limit=1G
```
If a fix touches runtime logic, run the relevant tests:
`$RUN vendor/bin/phpunit --filter <Name> tests/<Path>`.

### 5. Regenerate the baseline (it must shrink)
Record the current size, regenerate against the **real** config, and confirm it got smaller and the run is clean.
Count **total grandfathered errors** (sum of `count:`), not just entry lines — entries with `count > 1` collapse duplicates:
```sh
sumcount() { grep -oE 'count: [0-9]+' "$1" | awk '{s+=$2} END{print s+0}'; }
before=$(sumcount phpstan-baseline.neon)
$RUN vendor/bin/phpstan analyse --configuration=phpstan.dist.neon \
  --generate-baseline=phpstan-baseline.neon --no-progress --memory-limit=1G
after=$(sumcount phpstan-baseline.neon)
echo "grandfathered errors: $before -> $after"
$RUN vendor/bin/phpstan analyse --configuration=phpstan.dist.neon --no-progress --memory-limit=1G  # expect [OK] No errors
```
`after` **must be < `before`** (by the number you actually fixed). If it isn't, a "fix" didn't remove the
error — investigate. `--generate-baseline` recomputes from scratch, so it also drops any now-stale entries.

### 6. Clean up & report
```sh
rm -f .phpstan-nobaseline.neon
```
Produce a **final report** to the user with these exact parts (use the `$before`/`$after` numbers from step 5):

1. **Baseline size:** `Baseline items: <before> → <after>  (−<fixed> errors)`.
2. **Fixed error types** — a short breakdown grouped by PHPStan identifier, e.g.:

   | PHPStan error type (identifier) | Fixed |
   |---|---|
   | `return.missing` | 2 |
   | `variable.undefined` | 2 |
   | `arguments.count` | 1 |

   Build the counts from the identifiers of the errors you actually fixed. One-line gloss per type helps
   (e.g. `return.missing — added the missing return value`).
3. **Per-fix detail:** one line each — `file:line [identifier] — what changed`.
4. **Skipped:** any candidates you dropped and the reason (e.g. "missing class, not a rename").
5. Note the level the errors came from and that nothing was committed.

Leave changes in the working tree (do **not** commit).

## Guardrails
- Run everything in the container; never host PHP.
- Fix, don't suppress — no `@phpstan-ignore`, `ignoreErrors`, or new `excludePaths`.
- Small, module-local, behaviour-preserving edits; skip anything risky.
- The baseline must only ever get **smaller**. Never regenerate it in a way that adds entries.
- Never commit/push/tag.

## Checklist
- [ ] Dev container up; baseline-free temp config created
- [ ] Lowest level with errors identified; 5 candidates chosen (lowest level, most fixable)
- [ ] Each fixed at the root cause (no suppression) or explicitly skipped with a reason
- [ ] Affected files re-analysed clean; relevant tests pass
- [ ] Baseline regenerated and total error count decreased; full run `[OK] No errors`
- [ ] Temp file removed; nothing committed
- [ ] Report shows baseline items **before → after** and a **breakdown of fixed error types** (by identifier)
