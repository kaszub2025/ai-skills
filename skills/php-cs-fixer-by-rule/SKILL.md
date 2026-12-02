---
name: php-cs-fixer-by-rule
description: Apply PHP CS Fixer one rule at a time — pick the single PSR-12 rule that affects the most files, fix only that rule, and leave the changes for the user to review and commit. Use when asked to "fix cs-fixer one rule at a time", "apply the biggest style rule", or "clean style incrementally".
user-invocable: true
model: sonnet
---

## Context
This is a legacy codebase with hundreds of PSR-12 style violations across ~590 files. Applying `cs-fix`
wholesale produces an unreviewable diff. This skill fixes **exactly one rule per run** — the rule that
currently affects the **most files** — so each change is a small, self-contained, reviewable commit. Run it
repeatedly (reviewing/committing between runs) to burn down the style debt rule by rule.

Config: `.php-cs-fixer.dist.php` at repo root (`@PSR12`, finder over `src`, `tests`, `tools`). Everything
runs **inside the dev container** `dln-backend-php-fpm-site-dev` — never host PHP.

**Commits stay with the human** (repo policy forbids the agent committing, and per-rule review is the point):
this skill applies one rule and **leaves the changes in the working tree**. It must **not** run
`git commit`/`push`/`tag`.

## Prerequisites
- Dev stack up: `docker compose ps` shows `dln-backend-php-fpm-site-dev` (else `make start`).
- `.php-cs-fixer.dist.php` exists at repo root.
- Working tree is **clean** (or at least has no unstaged style changes) so the resulting diff is exactly one
  rule's worth. If it's dirty, tell the user and stop.
- Helper prefix: `RUN="docker compose exec -T dln-backend-php-fpm-site-dev"`.

## Key mechanic
`--config` and `--rules` **cannot be combined** (php-cs-fixer errors). And php-cs-fixer refuses **multiple
paths** on the CLI unless `--config` is set ("For multiple paths config parameter is required"). So:
- **Rank** rules using the real config in dry-run + verbose JSON (`appliedFixers` is only populated with `-v`).
- **Apply** a single rule with `--rules=<rule>` and **one path at a time**, looping over `src`, `tests`, `tools`
  (single-path invocations are allowed without a config; that trio matches the config finder's scope).

## Workflow

### 1. Rank rules by number of files affected
```sh
$RUN vendor/bin/php-cs-fixer fix --dry-run -v --config=.php-cs-fixer.dist.php --format=json 2>/dev/null \
| python3 -c '
import sys,json,collections
d=json.load(sys.stdin); files=d.get("files",[])
c=collections.Counter()
for f in files: c.update(set(f.get("appliedFixers",[])))
for k,v in c.most_common(15): print(f"{v:5d} files  {k}")
print("--- files needing fixes:", len(files), "| distinct rules:", len(c))
'
```
The **top rule** (most files) is the target for this run. Show the user this ranked table.
- If the list is empty / `cs-check` is already clean → report "nothing to fix" and stop.
- Default to the #1 rule. If the user named a specific rule, use that instead.

### 2. Preview the chosen rule (optional but recommended)
```sh
RULE=<top_rule>
$RUN sh -c 'for p in src tests tools; do vendor/bin/php-cs-fixer fix --rules='"$RULE"' --dry-run --diff "$p" 2>&1 | tail -20; done'
```

### 3. Apply that one rule (one path at a time)
```sh
$RUN sh -c 'for p in src tests tools; do echo "== $p =="; vendor/bin/php-cs-fixer fix --rules='"$RULE"' "$p" 2>&1 | tail -1; done'
```
Loop over the paths individually — php-cs-fixer rejects multiple CLI paths without `--config`, and `--config`
can't be combined with `--rules`. This is the **source of truth** for the diff (the step-1 count is an
estimate; php-cs-fixer applies fixers in priority order, so a rule in isolation can occasionally touch
slightly fewer/more files — that's fine).

### 4. Verify & summarise
- Idempotency — the rule should now be clean (expect "0 of N files"):
  ```sh
  $RUN sh -c 'for p in src tests tools; do vendor/bin/php-cs-fixer fix --rules='"$RULE"' --dry-run "$p" 2>&1 | tail -1; done'
  ```
- Show the review scope:
  ```sh
  git diff --stat
  ```
- If the change touched runtime-adjacent code (rare for style rules), you may run a quick smoke test, but
  PSR-12 whitespace/formatting rules are non-risky.

### 5. Report (leave changes for the human)
Tell the user:
- **Rule applied:** `` `<RULE>` `` and a one-line description of what it does.
- **Files changed:** N (from `git diff --stat`).
- **Suggested commit** (for them to run): `style: apply <RULE> (php-cs-fixer)`.
- **Next rule** waiting in the ranking, so they know what a re-run will target.

Do **not** commit. When the user has reviewed/committed and re-invokes the skill, it targets the next rule.

## Guardrails
- Run everything in the container; never host PHP.
- **One rule per run.** Never fall back to full `@PSR12` / `composer cs-fix`.
- Require a clean-ish working tree first so the diff maps to exactly one rule.
- Never `git commit` / `push` / `tag` — the human owns commits.

## Checklist
- [ ] Dev container up; working tree clean enough for a single-rule diff
- [ ] Rules ranked by files-affected; top rule (or user-named rule) chosen
- [ ] Only that rule applied via `--rules=<rule>`, looping one path at a time (`src`, `tests`, `tools`)
- [ ] Rule re-checked clean (idempotent); `git diff --stat` shown
- [ ] Reported rule + file count + suggested commit + next rule; nothing committed
