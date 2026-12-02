---
name: php-trivy-fix-next
description: Work through the Trivy "critical open findings" HTML report one package at a time — rank the packages from images built from this repo by fewest CVEs (tie-break - lowest worst-case score), check whether the next one can be easily resolved here (apt candidate, base-image tag, binary release, composer), ask the user whether to fix it, and record declined/conflicting/unfixable packages in a skip list so later runs move on. Use when asked to "fix the next trivy finding", "go through the trivy report", "resolve a trivy CVE", or "check the trivy scan".
---

## Context
The security team exports a Trivy report as HTML (title *Critical open findings — eob*). The user downloads it to
**`var/trivy_report_*.html`** (e.g. `var/trivy_report_eob.html`). `var/` is git-ignored (`.gitignore: /var/`),
so the report and the skip list are never committed.

The report covers ~37 services from the whole `eob` namespace. Only the **`eob/dln-backend-*`** services (except
`eob/dln-backend-redis`, a stock `redis` image) are built from this repo's `Dockerfile`, so those are the only ones
in scope. The helper script does that filtering.

**One package per accepted fix.** The skill walks the ranking: for each candidate it checks whether it's resolvable, then
asks the user. Declined or unfixable candidates are recorded and the walk continues to the next one. It stops after
one fix is applied, when the user says stop, or when it runs out of candidates.

**Commits stay with the human** (repo policy). Leave changes in the working tree; never `git commit`/`push`/`tag`.

### Files
| Path | Purpose |
|---|---|
| `.agents/skills/php-trivy-fix-next/trivy_report.py` | Parses the HTML, ranks, manages the skip list. Run from the repo root. |
| `var/trivy_report_*.html` | Input. Newest by mtime is used if several exist (the script notes this on stderr). |
| `var/trivy_skipped_packages.json` | Skip list (created on first skip). **Edit only via the script.** |

### Service → image → OS (verified 2026-11)
| Report service | Dockerfile target | Base | OS / security tracker |
|---|---|---|---|
| `dln-backend-deployment` | `nginx-dist` | `nginx:${NGINX_VERSION}` (`1.27`) | Debian 12 bookworm → https://security-tracker.debian.org/tracker/<CVE> |
| `dln-backend-php-fpm-site`, `-php-fpm-download`, `-common-cron`, `-db-deploy-*` | `php-fpm-dist` | `docker-repo.nowaera.pl/php:${PHP_VERSION}-fpm` | Ubuntu 24.04 noble → https://ubuntu.com/security/<CVE> |

Local compose images to inspect (built from these targets): `dln-backend-dln-backend:latest` (nginx-dist) and
`dln-backend-dln-backend-php-fpm-site:latest` (php-fpm-dist). If the mapping looks wrong (package not found where
expected), re-verify with `dpkg-query` in both and update this table.

### Known package origins in `php-fpm-dist`
- **Go `stdlib`**: comes from Go binaries copied in by `curl`. At the time of writing that's **`supercronic`** (`SUPERCRONIC_URL`
  / `SUPERCRONIC_SHA1SUM` ARGs; `v0.2.29` is built with Go 1.21.5). The New Relic agent is C, not Go.
- **OS libs** (`libaom3`, `libavif15`, `libabsl*`, `libkrb5*`, `libgnutls30`, `libexpat1`, …): mostly dependencies of the
  `apt-get install` list (ffmpeg, libreoffice, imagick, ghostscript), or already in the base image.
- **Composer packages**: `composer.lock` (installed in `php-fpm-dist` with `--no-dev`).

## Workflow

### 0. Preflight
```sh
git --no-pager status --short && git --no-pager log --oneline -3
ls -la var/trivy_report_*.html
```
If the tree has unrelated changes to `Dockerfile`/`composer.*`, tell the user and ask before continuing. Check how old
the report is (mtime) and mention it in the summary.

### 1. Rank
```sh
python3 .agents/skills/php-trivy-fix-next/trivy_report.py rank
```
This prints the candidate table (skip list excluded), any **skipped packages still in the report** (show these to the
user, especially `fixed` ones, which may point to a fix that didn't deploy or didn't work), and the details of the next candidate.
`show <pkg>` prints the details of any package. `--json` gives machine-readable output.

Ordering: fewest distinct CVEs → lowest worst (highest) CVE score → name. Unscored CVEs (GHSA ids without a score)
sort after scored ones with the same count.

> ⚠️ **Don't trust the report's "Fix version".** It's often wrong, e.g. a Go `rc` (`1.26.0-rc.3`) or the same as the
> current version (`libabsl20220623 20220623.1-1`). Always find the real fixed version yourself (step 3).

### 2. Locate the package
Find the image(s) that contain it and their installed version. Use **throwaway containers** (`docker run --rm`) and never
touch the running dev containers:
```sh
for img in dln-backend-dln-backend:latest dln-backend-dln-backend-php-fpm-site:latest; do
  echo "== $img"; docker run --rm --entrypoint sh "$img" -c \
    '. /etc/os-release; echo $PRETTY_NAME; dpkg-query -W -f="\${Package} \${Version}\n" <PKG> 2>&1'
done
```
- If the local version differs from the report's *Current version*, the local image is stale or newer than what's deployed.
  Say so. The deployed version is what counts, so work from the Dockerfile, not just the local image.
- Go `stdlib`: find the Go binaries and their toolchain version, e.g.
  `docker run --rm --entrypoint sh <img> -c 'for f in /usr/local/bin/*; do v=$(grep -aoE "go1\.[0-9]+(\.[0-9]+)?" "$f" | head -1); [ -n "$v" ] && echo "$f $v"; done'`
- Composer: `docker compose exec -T dln-backend-php-fpm-site-dev composer show <vendor/pkg>` and `composer why <vendor/pkg>`.

### 3. Assess whether it's easily resolvable
Find the **real fixed version** for each CVE from the right source (Debian/Ubuntu tracker, `pkg.go.dev/vuln`, GitHub advisory
for composer). Then classify:

| Origin | Easy (✅) when | Fix |
|---|---|---|
| OS package (Debian/Ubuntu) | The distro release has a patched version ≥ the fixed version: `docker run --rm --entrypoint sh <img> -c 'apt-get update -qq >/dev/null 2>&1; apt-cache policy <PKG>'` → *Candidate* ≥ fixed, and `apt-get -s install --only-upgrade <PKG>` removes nothing | Add `apt-get install -y --only-upgrade <PKG(s)>` (or `apt-get upgrade -y`) to the right stage in `Dockerfile`, **or** bump `NGINX_VERSION` to a newer tag of the same Debian release that ships the fix |
| Go `stdlib` | An upstream release of the binary is built with Go ≥ the fixed version (check its release notes, or download it and grep `go1.x`) | Bump `SUPERCRONIC_URL` + `SUPERCRONIC_SHA1SUM` (compute the sha1 from the downloaded file) |
| Composer | `composer update <vendor/pkg> --with-dependencies --dry-run` (in the dev container) reaches the fixed version **within the current constraint** | `composer update <vendor/pkg> --with-dependencies` |

Otherwise it isn't easy:
- **`conflict`**: the upgrade needs removing or downgrading other packages (`apt-get -s` shows `Remv`), composer can't
  resolve, or the fix needs a constraint widened across a major.
- **`not-easy`**: no patched build exists for the distro release (tracker shows *vulnerable*, *no-dsa*, *deferred* or
  *ignored*), or it needs a distro or base-image change owned by another team (`docker-repo.nowaera.pl/php`).
- **`rebuild-only`**: the Dockerfile already pulls the fixed version on a fresh build (e.g. the local image already
  has it). The fix is rebuild and redeploy, not a code change.

Also check whether the package is needed at all. Run `apt-cache rdepends --installed <PKG>`. An unused package
dragged in by something removable can be purged instead, but treat that as **`conflict`** unless nothing depends on it.

**Prefer a base-image tag bump over apt layers.** Sibling repos (`gt-backend`, `ldap-sso`) fix base-image packages by
bumping `NGINX_VERSION`; none of them run `apt-get upgrade`/`--only-upgrade`. Compare tags with
`docker run --rm --entrypoint sh nginx:<tag> -c '. /etc/os-release; echo $PRETTY_NAME; dpkg-query -W ... <PKG>'`.
Known (2026-11): `1.27` = Debian 12, frozen at 1.27.5 (no newer rebuilds), and doesn't fix `libxml2`/`libbrotli1`;
`1.28`+ = Debian 13 (distro change, so out of scope). Offer an apt layer only when no same-distro tag has the fix.

### 4. Ask the user
Briefly present: package, CVEs + scores, affected services, where it comes from, real fixed version, classification
with evidence, and the exact proposed change (diff-sized). Then use **`ask_user`** (never plain text):

- If **easy**: options *Apply the fix* / *Skip this package (remember it)* / *Stop for now*.
- If **conflict / not-easy / rebuild-only**: say why, then options *Skip and move to the next package* (default) /
  *Try anyway* / *Stop for now*.

Record decisions immediately:
```sh
python3 .agents/skills/php-trivy-fix-next/trivy_report.py skip <PKG> --reason declined|conflict|not-easy|rebuild-only --detail "<one line: why, with evidence>"
```
After a skip, go back to step 1 and continue with the next candidate (`rank` excludes it now). Stop when the user says so or there are no candidates left.

Packages with identical CVE sets usually come from the same source package (e.g. `libssl3`+`openssl`,
`libkrb5-3`+`libk5crypto3`+`libgssapi-krb5-2`+`libkrb5support0`). Mention the siblings and offer to handle them
together; record each one in the skip list separately.

### 5. Apply (only after the user accepts)
1. Make the minimal edit (`Dockerfile` / `composer.*`). Follow the Dockerfile's existing style (`set -eux;` blocks,
   `rm -rf /var/lib/apt/lists` at the end of apt layers).
2. Build the affected target into a throwaway tag and verify the version inside it:
   ```sh
   docker build --target <nginx-dist|php-fpm-dist> --tag trivy-fix-check:tmp .
   docker run --rm --entrypoint sh trivy-fix-check:tmp -c 'dpkg-query -W -f="\${Package} \${Version}\n" <PKG>'
   ```
   For Go binaries, check the toolchain version (step 2 command) and that the binary still runs (`supercronic -version`).
   For composer, run `composer test:phpunit` in the dev container.
3. Optional, if the user wants a scanner check: `docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:latest image --scanners vuln -q trivy-fix-check:tmp | grep -E '<PKG>|<CVE>'`
   (first run downloads the Trivy DB, and `php-fpm-dist` is ~2 GB, so it's slow).
4. Clean up: `docker rmi trivy-fix-check:tmp`.
5. Record it so the next run moves on (and `rank` will flag it if a later report still lists it):
   `trivy_report.py skip <PKG> --reason fixed --detail "<change>; verified <version> in <target>"`.

### 6. Summary
Report: the package fixed (or that none was fixed), the change made (files) and how it was verified, packages skipped this run with
reasons, how many candidates remain, and a reminder that a **rebuild + redeploy** is needed before the next Trivy
scan reflects it. Leave everything uncommitted.

## Skip list maintenance
- `trivy_report.py skipped` lists entries. `trivy_report.py unskip <PKG>` re-enables a package (e.g. a distro fix is
  now available, or a `fixed` package still shows in a newer report).
- Entries are keyed by package name and store the CVE ids from when they were skipped. If a newer report shows a skipped package
  with **different CVEs**, mention it to the user as a reason to reconsider.

## Guardrails
- Never commit, push or tag. Never print `.env` or `jwt/*` contents (the image build copies them, so don't `cat` inside images).
- Inspect with `docker run --rm` throwaway containers. Don't `apt-get` inside the running compose containers.
- Don't widen composer constraints across a major or change `PHP_VERSION` / the distro here. Those are `conflict` / `not-easy`
  (see `mmi-major-upgrade` / `php-upgrade-*` skills).
- Don't skip without recording, and don't edit `var/trivy_skipped_packages.json` by hand.
