---
name: php-composer-audit-fix-next
description: >-
  Work through the `composer audit` report (`make audit`) one item at a time — rank the vulnerable packages by
  the fix-order rule (cheapest safe fix first: in-major patch → major bump → replace abandoned; prod before dev;
  worst severity; most advisories), check whether the next one can be resolved here with a composer dry-run, ask
  the user whether to fix it, apply and verify it (PHPStan, cs, unit + integration tests, re-audit, `make build`, rebuilt live containers + runtime smoke), and record
  declined/conflicting/unfixable packages in a skip list so later runs move on. Use when asked to "fix the next
  composer audit finding", "go through composer audit", "resolve a composer advisory", or "fix a vulnerable
  composer package".
user-invocable: true
---

## Context
`make audit` runs `composer audit` in the dev container. It reports **security advisories** (per package) and
**abandoned packages**, and exits non-zero when it finds either. This skill fixes **one unit per accepted fix**: a single
package, or a group of sibling packages that have to move together (e.g. a split vendor family such as `web-token/jwt-*`).

It walks the ranking. For each candidate it checks whether it's resolvable, then asks the user. Declined or unfixable
candidates are recorded and the walk continues. It stops after one fix is applied, when the user says stop, or when no
candidates are left.

**Commits stay with the human** (repo policy). Leave changes in the working tree; never `git commit`/`push`/`tag`.

### Files
| Path | Purpose |
|---|---|
| `.agents/skills/php-composer-audit-fix-next/composer_audit.py` | Runs/reads the audit, computes the minimal fixed version and tier, ranks, manages the skip list. Run from the repo root. |
| `var/composer_audit_skipped.json` | Skip list (git-ignored `var/`, created on first skip). **Edit only via the script.** |

The script audits **`composer.lock`** (`composer audit --locked`), which is what ships, not a possibly stale `vendor/`.
`--input FILE` reads a saved `composer audit --locked --format=json` output instead (no docker needed).

## Fix-order rule
The ranking is a rule, not a fixed list. It's re-applied to whatever the current report contains.

1. **Effort tier, cheapest first.** The script computes the *minimal fixed version*: the smallest version above the
   installed one that falls outside every advisory's affected ranges.
   - `patch`: the fix is inside the installed major, so usually a lock-only `composer update`.
   - `major`: the fix crosses a major. A root constraint has to be bumped, or a blocking dependency swapped.
   - `replace`: the package is abandoned or no fixed release exists, so it has to be migrated to the replacement.

   *Why:* quick wins clear most advisories in a run each, and a shorter report makes the hard items easier to see.
2. **Production before dev-only** (`packages` vs `packages-dev` in `composer.lock`). Only `--no-dev` packages ship in
   `php-fpm-dist`, so dev-only advisories don't reach production.
3. **Worst severity first:** critical > high > medium > low > unscored.
4. **More advisories first:** one fix clears more of the report.
5. **Package name**, so the order is deterministic.

Then come three more rules:
- **Siblings move as a unit.** Packages with the same vendor, tier, scope and fixed version are offered together at
  the position of their best-ranked member (shown with `+` rows).
- **Abandoned packages without advisories** are listed in a separate, opt-in section after every advisory item.
  Offer them only once the advisory list is empty, or if the user asks.
- **HIGH RISK flag (not a reorder).** A `major`/`replace` unit that is prod **and** high/critical, or auth/crypto-related
  (JWT, tokens, OAuth, TLS, …), is flagged. Point it out every run and suggest a dedicated ticket, so ranking by
  effort never quietly buries a dangerous item.

## Workflow

### 0. Preflight
```sh
git --no-pager status --short && git --no-pager log --oneline -3
docker compose ps --services --status running | grep -x dln-backend-php-fpm-site-dev
```
If `composer.json`/`composer.lock` have unrelated changes, tell the user and ask before continuing. If the dev container
isn't running, ask the user to run `make start`.

### 1. Rank
```sh
python3 .agents/skills/php-composer-audit-fix-next/composer_audit.py rank
```
This prints the units in fix order (skip list excluded), the HIGH RISK list, the abandoned-only section, skipped packages
still reported (flagging any whose advisories changed since the skip), and the details of the next unit.
`show <pkg>` prints any package's unit. `--json` gives machine-readable output.

> ⚠️ The computed *minimal fixed* version is derived from advisory ranges. It may not be a tagged release, and a newer
> advisory may push it further. Confirm it with composer in step 3.

### 2. Locate
In the dev container (`docker compose exec -T dln-backend-php-fpm-site-dev …`):
```sh
composer show <vendor/pkg>                 # installed version, requires
composer why <vendor/pkg>                  # who pulls it in
composer why-not <vendor/pkg> <fixed>      # what blocks the fixed version
```
For `major`/`replace` units, also size the code impact: `grep -rn '<Namespace>\\' src tests tools`.

### 3. Assess
| Tier | Check | ✅ easy when |
|---|---|---|
| `patch` | `composer update <pkg> --with-dependencies --dry-run --no-scripts` | it upgrades to ≥ the fixed version and removes nothing unexpected |
| `major` (root-required) | `composer require '<pkg>:^<fixed-major.minor>' [<related pkgs>] -W --dry-run --no-scripts` | it resolves; the code impact (step 2) is small and covered by tests |
| `major` (transitive) | `why-not` → bump/swap the blocking dependency, then dry-run as above | the blocker can be updated or swapped within its own major, or is abandoned with a drop-in replacement |
| `replace` | `composer require <replacement> --dry-run` then `composer remove <old pkgs> --dry-run` | the replacement resolves and the API change is contained (few call sites) |

Otherwise classify as:
- **`conflict`**: composer can't resolve, or the change needs another package's major bump (MMI, PHP, sentry, …).
- **`not-easy`**: no fixed release exists, or the migration spans many call sites or modules.

**Gotcha: Composer's advisory blocking** (`policy.advisories.block`, on by default). A failing dry-run that says
*"…were not loaded, because they are affected by security advisories"* means **no fixed version fits the current
constraints**. It's a `major`/`conflict` signal, not a config problem. **Never** add `policy.advisories.ignore-id`,
`audit.ignore`, or turn blocking off to make the audit pass.

Leave PHP-version or MMI framework major bumps to the `php-upgrade-*` / `mmi-*` skills. If the fix needs one, classify
it as `conflict` and name the skill.

### 4. Ask the user
Briefly present the unit: package(s), installed → fixed version, tier, prod/dev, advisories (severity, CVE, title,
link), who requires it, the classification with evidence (dry-run output), and the exact proposed change. Mention the
HIGH RISK flag if set. Then use **`ask_user`** (never plain text):

- If **easy**: options *Apply the fix* / *Skip this unit (remember it)* / *Stop for now*.
- If **conflict / not-easy**: say why, then options *Skip and move to the next unit* (default) / *Try anyway* / *Stop for now*.

Record decisions immediately (list every package of a sibling unit):
```sh
python3 .agents/skills/php-composer-audit-fix-next/composer_audit.py skip <pkg> [<pkg> ...] --reason declined|conflict|not-easy --detail "<one line: why, with evidence>"
```
After a skip, go back to step 1 and continue with the next unit.

### 5. Apply (only after the user accepts)
1. Make the smallest change:
   - `patch`: `composer update <pkg> --with-dependencies` (lock-only, constraints untouched).
   - `major`: bump the constraint in `composer.json` via `composer require '<pkg>:^X.Y' -W` (keep related packages from
     the same family in step), then fix call sites in the code.
   - `replace`: `composer require <replacement>`, migrate the code, then `composer remove <old pkgs>`.
   Follow the repo's code-quality rules for any code you touch (`.github/copilot-instructions.md`).
2. Verify (all must pass, or report exactly what fails):
   ```sh
   make phpstan && make cs-check && make test-unit && make test-integration
   make audit   # the unit's packages must no longer be listed
   ```
   For **auth/crypto** units (e.g. `web-token/*` → `src/Token/Service/JWTokenService.php`), also run the Token tests and
   confirm tokens issued **before** the change still verify after it (key and algorithm compatibility).
3. **Build the shipped images, then smoke-test the live containers.** The dev containers (`*-dev`) bind-mount the repo,
   so they pick up `vendor/` right away. The prod-like containers (`dln-backend`, `dln-backend-php-fpm-site`,
   `-php-fpm-download`, `dln-backend-cron`) run **baked** `nginx-dist`/`php-fpm-dist` images and keep the old
   dependencies until they're rebuilt.
   ```sh
   # 3a. prove the release images build with the new lock (php-fpm-dist runs `composer install --no-dev`)
   make build            # linux/amd64; slow on arm64 Macs (emulation). Writes git-ignored version.txt/json.
   # 3b. rebuild + recreate the prod-like compose services from the same targets
   docker compose up -d --build dln-backend dln-backend-php-fpm-site dln-backend-php-fpm-download dln-backend-cron
   # 3c. the new version is loaded in dev and prod-like containers
   for c in dln-backend-php-fpm-site-dev dln-backend-php-fpm-site dln-backend-cron; do
     printf '%-32s ' $c; docker compose exec -T $c composer show <pkg> 2>/dev/null | grep -E '^versions' \
       || docker compose exec -T $c sh -c "grep -A2 '\"name\": \"<pkg>\"' /app/vendor/composer/installed.json | grep version"
   done
   # 3d. runtime smoke
   docker compose exec -T dln-backend-php-fpm-site-dev sh -c 'cd /app && php bin/mmi' 2>&1 | head -1   # "mmi 4.x"
   curl -s -o /dev/null -w 'prod :8001 HTTP %{http_code}\n' http://localhost:8001/
   curl -s -o /dev/null -w 'dev  :8082 HTTP %{http_code}\n' http://localhost:8082/
   curl -s -o /dev/null -w 'docs :8082 HTTP %{http_code}\n' http://localhost:8082/api/v1/documentation/json
   docker compose logs --since 15m dln-backend-php-fpm-site dln-backend-php-fpm-site-dev dln-backend-cron 2>&1 | grep -iE 'fatal|uncaught'
   ```
   Expect a successful build, the fixed version in every container, the CLI banner, HTTP 200 on all three URLs, and no
   fatal errors. Also exercise the code path that uses the package (find it with `composer why` + grep). For example, the
   OpenAPI endpoint runs `zircote/swagger-php` → `symfony/yaml`, and JWT login/refresh runs `web-token/*`.
   **Known baseline:** `/healthcheck` returns 500 when you're off VPN, because `HealthModel` pings external services.
   Compare it with the result from before the change; don't treat it as a regression on its own.
   If the user doesn't want to wait for the amd64 build, ask (`ask_user`) before skipping 3a, and say in the summary that it was skipped.
4. Record it so the next run moves on (and `rank` flags it if a later audit still lists it):
   `composer_audit.py skip <pkg> [...] --reason fixed --detail "<change>; verified phpstan/cs/unit/integration/audit/build/smoke"`.

### 6. Summary
Report: the unit fixed (or that none was fixed), the files changed (`composer.json`, `composer.lock`, code) and how it
was verified (including build + live-container smoke, or why a step was skipped), units skipped this run with reasons, how many units remain (and any HIGH RISK ones), and a reminder that
nothing is committed.

## Skip list maintenance
- `composer_audit.py skipped` lists entries. `composer_audit.py unskip <pkg> [...]` re-enables packages (e.g. a fixed
  release appeared, or a `fixed` package still shows up).
- Entries store the advisory ids from when they were skipped. If `rank` shows *advisories changed since skip*,
  suggest reconsidering.

## Guardrails
- Never commit, push or tag. Never print `.env` or `jwt/*` contents.
- Never silence the audit (`ignore-id`, `audit.ignore`, `--no-audit` in scripts, `policy.advisories.block: false`).
- Don't widen constraints across a PHP or MMI major here. Don't skip without recording, and don't edit
  `var/composer_audit_skipped.json` by hand.
