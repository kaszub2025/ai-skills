---
name: php-upgrade-readiness
description: Produce a prioritized, read-only report of what must change before bumping this repo to the next PHP minor (8.2 → 8.3). Runs PHPStan (at the target phpVersion), Rector, and php-cs-fixer in dry-run inside the dev container, plus a dependency-compatibility check, and writes a categorized report. Use when asked to "check PHP 8.3 compatibility", "prepare code for the next PHP version", "PHP upgrade readiness", or "what breaks on 8.3". This skill only reports — it changes no application code and does not bump the version.
user-invocable: true
model: sonnet
---

## Context
This repo currently targets **PHP 8.2** — pinned as `ARG PHP_VERSION=8.2` in the repo-root `Dockerfile`
(there is no `require.php` or `config.platform` in `composer.json`). "Next version" therefore means **8.3**.

This skill answers one question: **what in `src/` would break, deprecate, or should be modernized when we
move to 8.3?** It is **report-only**. It:
- **never edits application code**, and
- **never bumps** `Dockerfile` / CI (the human owns the actual cutover).

Fixing the findings is a *separate* skill. This one just surfaces and prioritizes the work.

Everything runs **inside the dev container** `dln-backend-php-fpm-site-dev` — never host-native PHP.
Do **not** commit (repo policy).

## Prerequisites
- Dev stack up: `docker compose ps` shows `dln-backend-php-fpm-site-dev` running (else `make start`).
- Dev tools present in the container (all already in `require-dev`): `phpstan/phpstan` (+ `phpstan-deprecation-rules`),
  `rector/rector`, `friendsofphp/php-cs-fixer`.
  Verify once: `docker compose exec -T dln-backend-php-fpm-site-dev sh -c 'vendor/bin/rector --version && vendor/bin/phpstan --version'`.
- Helper prefix used below: `RUN="docker compose exec -T dln-backend-php-fpm-site-dev"`.

All config files this skill creates live under **`.build/`** (the repo's tooling/analysis output dir, already
git-ignored via `/.build/` — so no new `.gitignore` entries are needed). Create it if missing (`mkdir -p .build`)
and **delete the `.build/php-readiness.*` files at the end**. Paths inside these configs are written relative to
`.build/`: the PHPStan config `includes: ../phpstan.dist.neon`, and the Rector / cs-fixer configs resolve the repo
root with `$root = dirname(__DIR__);`.

## Workflow

### 0. Confirm source and target versions
Read the current pin and compute the target (next minor):
```sh
grep -m1 'ARG PHP_VERSION' Dockerfile   # expect: ARG PHP_VERSION=8.2  → target 8.3 → phpVersion id 80300
```
If the pin is already higher than 8.2, treat the target as *its* next minor and adjust the `phpVersion` id
(8.3 → `80300`, 8.4 → `80400`) and the Rector / cs-fixer set names (`php83`/`@PHP83Migration`, etc.) accordingly.
The rest of this doc assumes **8.2 → 8.3**.

### 1. Dependency / platform compatibility
Flag any installed package whose constraints block the target runtime:
```sh
$RUN composer why-not php 8.3
```
"There is no installed package depending on 'php' in versions not matching 8.3" = clean. Anything else is a
**blocker** — list each offending package + constraint in the report; those must be upgraded/replaced before the bump.

### 2. PHPStan — authoritative "what newly breaks at 8.3" (low-noise delta)
The key trick: **keep the existing baseline** and only override `phpVersion`. Because `phpstan-baseline.neon`
was generated at 8.2, anything the analysis reports now is something that **passes at 8.2 but newly fails at 8.3** —
i.e. exactly the version-regression signal, without drowning in pre-existing baseline debt.

Create the throwaway config under `.build/` (includes the real `phpstan.dist.neon`, which already pulls in the
baseline, `level`, `paths`, and `excludePaths`):
```sh
mkdir -p .build
cat > .build/php-readiness.phpstan.neon <<'NEON'
includes:
    - ../phpstan.dist.neon
parameters:
    phpVersion: 80300
NEON
```
Run and summarize by identifier:
```sh
$RUN vendor/bin/phpstan analyse --configuration=.build/php-readiness.phpstan.neon \
  --error-format=json --no-progress --memory-limit=1G 2>/dev/null \
| python3 -c '
import sys,json
from collections import Counter
d=json.load(sys.stdin)
print("NEW errors at 8.3:", d["totals"]["file_errors"])
rows=[(p,m["line"],m.get("identifier","?"),m["message"]) for p,f in d["files"].items() for m in f["messages"]]
c=Counter(r[2] for r in rows)
for k,v in c.most_common(): print(f"  {k}: {v}")
print("---")
for r in rows[:60]: print(f"{r[0]}:{r[1]}  [{r[2]}]  {r[3]}")
'
```
Interpretation:
- **0 errors** ⇒ PHPStan sees no 8.3 regressions at the current level (a genuinely common, good result here).
- Typical real hits at this boundary: `parameter.implicitlyNullable` (implicit `?T` params — a *deprecation* that
  becomes fatal later), deprecated-function usage, assumptions about removed/changed signatures.
- **Sanity check** that the delta mechanism is live (not silently misconfigured): temporarily swap `80300`→`80400`;
  this repo surfaces ~23 `parameter.implicitlyNullable` at 8.4. Revert to `80300` before reporting.

Each PHPStan error here is a **manual / breaking** item (categorize under "Must-fix (breaking)" or
"Deprecations") — do **not** try to auto-fix in this skill.

### 3. Rector — modernization opportunities up to 8.3 (dry-run, writes nothing)
Rector's supported API applies all rules **up to** the chosen ceiling, so this is broader than "8.3-only": it also
flags un-adopted 8.0–8.2 modernizations (null-coalescing, first-class callables, readonly, `#[\Override]`, typed
constants, etc.). Treat it as the **auto-fixable modernization** backlog, not strictly breaking changes.
```sh
cat > .build/php-readiness.rector.php <<'PHP'
<?php
declare(strict_types=1);
use Rector\Config\RectorConfig;
$root = dirname(__DIR__);
return RectorConfig::configure()
    ->withPaths([$root . '/src'])
    ->withPhpSets(php83: true);
PHP
$RUN vendor/bin/rector process src --config=.build/php-readiness.rector.php --dry-run --clear-cache --no-progress-bar 2>/dev/null | tail -40
```
For a machine-countable summary (files + which rules would fire), use JSON output:
```sh
$RUN vendor/bin/rector process src --config=.build/php-readiness.rector.php --dry-run --clear-cache \
  --output-format=json --no-progress-bar 2>/dev/null \
| python3 -c '
import sys,json
from collections import Counter
d=json.load(sys.stdin)
diffs=d.get("file_diffs",[])
print("files with modernizations:", len(diffs))
c=Counter(r for fd in diffs for r in fd.get("applied_rectors",[]))
for k,v in c.most_common(): print(f"  {k}: {v}")
'
```
Notes:
- Do **not** use the per-version `SetList::PHP_83` single set — it is deprecated in Rector 2 and loads no rules here.
- Always pass `--clear-cache`: Rector caches dry-run results, so a prior run will otherwise report 0 changes.
- `--dry-run` never writes. Report rule names + file counts; the fixing skill decides what to apply.

### 4. php-cs-fixer — @PHP83Migration syntax modernizations (dry-run)
Mechanical, style-level migrations (safe, non-risky set):
```sh
cat > .build/php-readiness.cs-fixer.php <<'PHP'
<?php
$root = dirname(__DIR__);
$finder = (new PhpCsFixer\Finder())->in([$root . '/src']);
return (new PhpCsFixer\Config())
    ->setRiskyAllowed(false)
    ->setRules(['@PHP83Migration' => true])
    ->setFinder($finder);
PHP
$RUN sh -c 'vendor/bin/php-cs-fixer fix --config=.build/php-readiness.cs-fixer.php \
  --dry-run --format=json --show-progress=none 2>/dev/null' \
| python3 -c 'import sys,json;d=json.load(sys.stdin);print("files with @PHP83Migration changes:",len(d.get("files",[])));[print("  "+f["name"]) for f in d.get("files",[])[:60]]'
```
Notes:
- Only `@PHP80Migration` has a `:risky` variant (`list-sets` to confirm). For 8.3 use the non-risky
  `@PHP83Migration`; do **not** append `:risky` to it (that set name does not exist and errors out).
- Overlap with Rector is expected — de-duplicate in the report (prefer attributing a change to one tool).

### 5. Write the categorized report
Write to `copilot/findings/php-83-readiness.md` (throwaway scratch convention — user reviews, then it gets
folded into `docs/architecture/` or deleted). Structure:

```markdown
# PHP 8.2 → 8.3 upgrade readiness (report-only, no code changed)

## Summary
- Source: 8.2 (Dockerfile ARG). Target: 8.3.
- Dependency blockers: <N> (composer why-not)
- PHPStan NEW errors at 8.3: <N>
- Rector modernizations: <N files>
- cs-fixer @PHP83Migration: <N files>

## 1. Blockers — dependencies (must resolve before any bump)
<package → constraint, or "none">

## 2. Must-fix (breaking) — manual
<PHPStan errors that are hard breaks, grouped by module, file:line + identifier + message>

## 3. Deprecations — manual, fix recommended
<e.g. parameter.implicitlyNullable and deprecated-symbol usage, grouped by module>

## 4. Auto-fixable modernizations (for the later fixing skill)
### Rector (rules up to 8.3)
<rule → count table, AND the complete per-file list grouped by module: every affected
`src/...` file with the rules that would change it — list all files, not just examples,
so the fixing skill never has to re-scan>
### php-cs-fixer (@PHP83Migration)
<complete file list (all affected files)>

## 5. Out of scope / notes
<vendor-only findings, excluded legacy files from phpstan.dist.neon, version-cutover reminder>
```

Group everything **by module** (`src/<Module>/...`) so the work can be parcelled out module-locally.
Prioritize: **Blockers → Must-fix → Deprecations → Modernizations**.

### 6. Clean up (always)
```sh
rm -f .build/php-readiness.phpstan.neon .build/php-readiness.rector.php .build/php-readiness.cs-fixer.php
docker compose exec -T dln-backend-php-fpm-site-dev rm -f /tmp/out /tmp/err 2>/dev/null || true
```
Leave only `copilot/findings/php-83-readiness.md`. Confirm `git status --short` shows no stray configs
and **no changes to application code, `Dockerfile`, or CI** (report-only). (`.build/` is git-ignored, so the
temp configs never show up there anyway — but delete them to keep the dir tidy.)

## Guardrails recap
- Report-only: never edit `src/`, never bump the PHP version, never commit.
- Run inside the container; never host-native PHP.
- Keep the PHPStan **baseline applied** — that is what makes the output a clean 8.3 *delta* rather than the full
  level-5 debt (~2600 errors with the baseline stripped vs. the handful that are actually 8.3-specific).
