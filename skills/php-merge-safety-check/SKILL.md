---
name: php-merge-safety-check
description: Assess how safe it is to merge the CURRENT branch into master — a read-only, no-merge audit. Detects conflicts with `git merge-tree` (never merges), then, when dependency/source files changed, syncs vendor to the branch lockfile in the dev container and runs the full gate (PHPStan, php-cs-fixer, deptrac, unit PHPUnit, integration tests) plus a runtime smoke check (MMI CLI boot + HTTP 200), and reports a clear verdict. Use when asked "can this branch be merged safely?", "check merge safety", "is this branch safe to merge to master?", or "run all the pre-merge checks".
user-invocable: true
---

# merge-safety-check

Produce a **go / no-go** merge-safety report for the **current branch** against `master`, without
ever mutating history. The skill is strictly **read-only w.r.t. git**: it never runs
`git merge`, `commit`, `push`, `cherry-pick`, `rebase`, or `tag`. Conflict detection uses
`git merge-tree`, which performs **no merge** (see "Why merge-tree is safe" below). The heavier
checks mirror exactly what CI and a reviewer would run, inside the Docker dev container.

## When to use
- "Can this branch be safely merged to master?" / "check merge safety" / "pre-merge checks".
- Before opening/approving a PR, to confirm the branch is conflict-free **and** green.
- After a dependency bump (e.g. a Renovate lockfile branch) to prove the app still builds and tests pass.

Not for actually merging — this skill only **assesses** and leaves everything in the working tree.

---

## Guardrails (read first)
- **Never** `git merge` / `commit` / `push` / `cherry-pick` / `rebase` / `tag`. Leave the branch untouched.
- Conflict detection is **only** `git merge-tree` (no working-tree/index/HEAD/ref changes). Do **not**
  fall back to `git merge --no-commit` + `--abort` — the user has explicitly rejected merges.
- All PHP/Composer/test work runs **in the container** via `docker compose exec`, never host-native PHP.
- If `git fetch` fails (no SSH/VPN), **say so** — the audit then compares against the last-synced
  `origin/master`, which may be stale. Don't silently present stale results as current.
- Treat `.env` / `jwt/*` as secrets; never echo them.

---

## Step 0 — Preconditions
Confirm the compose stack is up (the checks need the dev container, MariaDB and Redis):
```bash
docker compose ps --status running --format '{{.Service}}' | sort
```
If it's not running, start it (`make start`) or tell the user to.

Define the container service once (matches the Makefile):
```
SVC=dln-backend-php-fpm-site-dev
```

---

## Step 1 — Git mergeability (read-only)
Run the bundled helper from the repo root. It never writes to the branch:
```bash
bash .agents/skills/php-merge-safety-check/merge-safety-git.sh --fetch        # vs origin/master
# bash .agents/skills/php-merge-safety-check/merge-safety-git.sh origin/develop --fetch   # other base
```
It prints: base ref, **ahead/behind**, files changed **by the branch**, files the **base** changed
since you branched, files changed on **both** sides, a **merge-tree conflict verdict**, and signals
for which deeper checks matter.

Interpret the output:
- **Conflicts present** → report them and stop at "NOT cleanly mergeable" unless the user wants a
  resolution plan (the skill does not resolve conflicts).
- **Fetch FAILED** → note the staleness caveat prominently in the final report.
- **No `src/` changes** → deptrac/PHPStan deltas (if any) are pre-existing, not introduced here.
- **composer.json/lock changed** → you **must** do Step 2's install before trusting Step 3–5.

### Why merge-tree is safe
`git merge-tree <base> <ours> <theirs>` (and the newer `--write-tree <ours> <theirs>` form) compute a
hypothetical merge **in memory**. They do **not** create a commit, move `HEAD`, update any ref, or
touch the working tree / index. The new form writes only **unreachable** tree/blob objects into
`.git/objects` (garbage-collected by `git gc`). So nothing about your branch, history, or files changes.

---

## Step 2 — Sync dependencies to the branch lockfile (only if composer files changed)
The container's `vendor/` may still reflect the old base. Install **from the lockfile** so you test
exactly what this branch declares:
```bash
docker compose exec -T $SVC sh -c 'cd /app && composer install --no-interaction --no-progress' 2>&1 | tail -20
```
Expected: updates/removals that match this branch's `composer.lock` diff (e.g. a bumped package).
`post-install-cmd` (`Mmi\App\ComposerInstaller::postInstall`) runs automatically. Abandoned-package
warnings are pre-existing noise — ignore them. If `composer install` errors (platform reqs, unresolved
lock), that's a **merge blocker** — report it.

If composer files did **not** change, skip this step.

---

## Step 3 — Static analysis gate
Run each and capture the tail. These use the committed configs
(`phpstan.dist.neon`, `.php-cs-fixer.dist.php`, `deptrac.dist.yaml`):
```bash
docker compose exec -T $SVC sh -c 'cd /app && composer phpstan'   2>&1 | tail -15   # expect: [OK] No errors
docker compose exec -T $SVC sh -c 'cd /app && composer cs-check'  2>&1 | tail -8    # expect: 0 files to fix
docker compose exec -T $SVC sh -c 'cd /app && composer deptrac'   2>&1 | tail -15   # see note
```
**Deptrac note:** it reports a running baseline and may exit non-zero on **pre-existing** violations.
It is **not** part of CI's `composer test:all`. If this branch changes **no `src/`**, any deptrac
violations are inherited from master, not caused by the merge — say so. Only treat deptrac as a
blocker if the branch touches `src/` and **adds** violations (compare the count to master if unsure).

---

## Step 4 — Unit tests (this is CI's `test:all`)
```bash
docker compose exec -T $SVC sh -c 'cd /app && composer test:phpunit' 2>&1 | tail -15
```
Expect `OK` (skipped tests are fine). Any failure/error is a **blocker**.

---

## Step 5 — Integration tests (real HTTP against a throwaway DB)
```bash
make test-integration 2>&1 | tail -20
```
This creates `dln_test` (live schema copy + `tests/Integration/fixtures/*.sql`), serves the app over
real HTTP on that DB, runs `phpunit-integration.xml`, then drops `dln_test`. Expect `OK (NN tests ...)`.
Requires the stack up. Any failure is a **blocker**. (If a stale `php -S` on port 8099 lingers, see
`endpoint-integration-test`'s gotchas.)

---

## Step 6 — Runtime smoke (does the app actually boot with this branch's deps?)
```bash
docker compose exec -T $SVC sh -c 'cd /app && php bin/mmi' 2>&1 | head -3        # MMI CLI boots -> "mmi 4.x"
curl -s -o /dev/null -w 'prod :8001 HTTP %{http_code}\n' http://localhost:8001/
curl -s -o /dev/null -w 'dev  :8082 HTTP %{http_code}\n' http://localhost:8082/
```
Expect the CLI banner and HTTP `200` from both nginx fronts (prod `dln-backend` → `:8001`,
dev `dln-backend-dev` → `:8082`). Confirm the ports first with `docker compose ps` if they differ.

---

## Step 7 — Report the verdict
Summarise as a table and a clear **SAFE / NOT SAFE** call. Template:

```
Branch <name> → master merge-safety

| Check               | Result                                   |
|---------------------|------------------------------------------|
| Fetch base          | OK / FAILED (stale caveat)               |
| Ahead / behind      | N ahead / M behind                       |
| Conflicts (merge-tree) | none / <files>                        |
| composer install    | clean / n packages changed / ERROR       |
| PHPStan             | No errors / N errors                     |
| php-cs-fixer        | clean / N files                          |
| Deptrac             | N violations (pre-existing? yes/no)      |
| Unit PHPUnit        | OK (T tests) / FAIL                       |
| Integration tests   | OK (T tests) / FAIL                       |
| Runtime smoke       | CLI boots; HTTP 200/200                   |

Verdict: SAFE TO MERGE / NOT SAFE — <one-line reason>.
Caveats: <stale base / deptrac baseline / behind master / etc.>
```

**Verdict rules:**
- **NOT SAFE** if: merge-tree reports conflicts, `composer install` fails, PHPStan/cs-fixer/unit/
  integration fail, the app doesn't boot, or deptrac **adds** violations from this branch's `src/`.
- **SAFE** only when conflicts are absent **and** every applicable gate is green.
- Always surface the **stale-base** caveat when the fetch failed, and recommend a real `git fetch` +
  re-run before merging.

---

## Checklist
- [ ] Stack running; `SVC` set
- [ ] Step 1 helper run; conflicts + ahead/behind + changed-file overlap captured
- [ ] (if composer changed) `composer install` synced vendor to the branch lockfile
- [ ] PHPStan / cs-check / deptrac run; deptrac interpreted vs baseline
- [ ] Unit `composer test:phpunit` green
- [ ] `make test-integration` green; no leftover `php -S`
- [ ] Runtime smoke: MMI CLI boots + HTTP 200
- [ ] Verdict table with SAFE/NOT-SAFE + caveats (stale base, behind master)
- [ ] No git mutation performed (no merge/commit/push/tag)
