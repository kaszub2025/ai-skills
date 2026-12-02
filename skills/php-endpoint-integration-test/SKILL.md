---
name: php-endpoint-integration-test
description: List API endpoints that have no HTTP integration test, let the user pick one, analyze what it does (route → controller → model → ORM/tables → auth → response shape), and write real HTTP integration tests for it against the throwaway `dln_test` MariaDB harness (`make test-integration`). Use when asked to add missing integration tests, find untested endpoints, cover an endpoint end-to-end, or "write integration tests for an endpoint".
user-invocable: true
---

# endpoint-integration-test

Pick an endpoint that has **no HTTP integration test**, understand it, then write a deterministic
integration test that exercises it over real HTTP (routing → ACL → controller → model → ORM → real
MariaDB) and asserts the JSON contract. The suite runs against a throwaway `dln_test` DB via
`make test-integration` (see `tests/Integration/README.md`).

## When to use
- "Add integration tests for an endpoint" / "which endpoints lack integration coverage?"
- "Cover `GET /api/v1/...` end-to-end."
- After adding/changing an endpoint and you want a real over-the-wire contract test.

Not for pure unit tests (those live in `tests/Unit`, run via `composer test:phpunit`, and mock the DB).

---

## Step 1 — List untested endpoints and let the user choose

Run the bundled lister (pure static analysis — no DB, no container):

```bash
python3 .agents/skills/php-endpoint-integration-test/list-untested-endpoints.py        # untested + summary
python3 .agents/skills/php-endpoint-integration-test/list-untested-endpoints.py --all  # also show covered
```

It parses every `setRoute(...)` in `src/*/Config/RouterConfig.php`, cross-references
`->get()/->post()` calls in `tests/Integration/*.php`, and prints each endpoint as
`METHOD  /path  module:controller:action  [route-name]`. Method is best-effort from `@OA\Get/@OA\Post`
(`?` = confirm in the controller).

Present the untested list and **ask the user which endpoint to cover** (use the `ask_user` tool if
available; otherwise ask in plain text). Prefer a good first candidate: **anonymous (no token),
GET, DB-backed, deterministic** — those are the cleanest to make pass. Flag endpoints that need auth
or hit external services (MNE/LDAP/license) as harder (see Step 4).

---

## Step 2 — Analyze what the endpoint does

Trace it top-down and take notes (route → response). For a route
`['module'=>'api','controller'=>'text','action'=>'getText']` the class is
`src/Api/TextController.php`, method `getTextAction()`.

1. **Controller action** — what it delegates to. API controllers extend `Api\ApiController` (or a
   module base), return via `_sendResponse(ApiResponse)` / `_sendJson(array)` / `_sendJsonError()`.
2. **Auth** — does `init()`/the action require a token? `ApiController::init()` calls
   `_tokenValidate()` but only blocks when the action calls `getUserVerify()` (401) or `_getUser()`
   is required. Anonymous endpoints (like `contact/lists`, `filter`) work with no header. Authed
   endpoints need a Bearer JWT (see Step 4).
3. **Model/Domain/Service** — the fluent call chain (`->setUser(...)->getX()`), and every **DB table**
   it reads (grep for `*QueryFactory` / `*Query` → `$_tableName`). Note ordering (`orderAscName()`),
   filters, and any caching.
4. **Response shape** — the exact keys and types. Remember `_sendJson()` runs
   `json_encode(..., JSON_NUMERIC_CHECK)`, so numeric-looking strings become numbers and numeric
   object keys decode back to **int** array keys in the test.
5. **Determinism hazards** — anything time/random/host-derived (e.g. a per-month `md5` salt). Assert
   those with a shape/regex, not an exact value.

Write down: the tables to seed, whether auth is needed, and the concrete assertions.

---

## Step 3 — Prepare fixtures (only the tables the endpoint reads)

Fixtures are applied incremental-style: the Makefile loads `tests/Integration/fixtures/*.sql` in
**lexical order** with `FOREIGN_KEY_CHECKS=0`, on top of the **live schema** (copied `--no-data`).
Two ranges (see `tests/Integration/README.md`):

- **`00xx_*` — generated dev-DB slice** (`file_category`, closure, files…), owned by
  `fixtures/generate.sh`. Do **not** hand-edit. Regenerate only if you need more of the category tree.
- **`01xx_*` — hand-curated contract data**, never touched by regeneration. **This is where you add
  data for your endpoint.**

To seed a new table, drop a new file `fixtures/01NN_<table>.sql` with plain `INSERT`s (no `CREATE` —
the schema already exists). Make it **deterministic**:

- Use **ASCII values** where ordering is asserted, so the result is collation-independent.
- Pick ids/orders that make the assertion meaningful (e.g. insert ids out of alphabetical order so a
  name-ascending assertion actually proves the `ORDER BY`).
- Keep it **minimal** and **PII-free** (no real emails/user data; null out `cms_auth_id`-style columns).

Example (`fixtures/0100_cms_contact_option.sql`):
```sql
INSERT INTO `cms_contact_option` (`id`, `sendTo`, `name`) VALUES (102, 'kontakt-test@example.com', 'Awaria techniczna');
INSERT INTO `cms_contact_option` (`id`, `sendTo`, `name`) VALUES (103, 'kontakt-test@example.com', 'Kontakt handlowy');
INSERT INTO `cms_contact_option` (`id`, `sendTo`, `name`) VALUES (101, 'kontakt-test@example.com', 'Zapytanie ogolne');
```

Check the real column set first (some columns differ from the ORM record, e.g. NOT NULL columns added
by later incrementals):
```bash
docker compose exec -T dln-backend-mysql sh -c 'mariadb -uroot -p"$MYSQL_ROOT_PASSWORD" -e "SHOW COLUMNS FROM <table>" dln-backend'
```

If the endpoint reads a table already in the `00xx` slice (categories/files), you may not need any new
fixture — assert against the values in the committed slice instead.

---

## Step 4 — Write the test

Add `tests/Integration/<Name>EndpointIntegrationTest.php` extending `HttpIntegrationTestCase`
(gives `get()/post()` returning `['status'=>int,'json'=>array]`, and auto-skips when the harness isn't
running). Use `FilterEndpointIntegrationTest` / `ContactListsEndpointIntegrationTest` as templates.

```php
<?php
declare(strict_types=1);

namespace App\Tests\Integration;

class ContactListsEndpointIntegrationTest extends HttpIntegrationTestCase
{
    public function testReturnsFixtureContactOptionsInNameOrder(): void
    {
        ['status' => $status, 'json' => $json] = $this->get('/api/v1/contact/lists');

        $this->assertSame(200, $status);
        $this->assertSame(
            [102 => 'Awaria techniczna', 103 => 'Kontakt handlowy', 101 => 'Zapytanie ogolne'],
            $json['formOptions'] ?? []                       // numeric object keys decode to int keys
        );
        $this->assertMatchesRegularExpression('/^[a-f0-9]{32}$/', (string) ($json['salt'] ?? ''));
    }
}
```

Assertion tips:
- Assert **status + exact JSON** for deterministic data; assert **shape/regex** for volatile fields.
- For ordering, assert `array_keys($json[...])` equals the expected order.
- For error paths, assert the error key is **absent** / status is non-200 (see `FilterEndpoint`’s
  unknown-category test).

**Authenticated endpoints:** the app is served anonymously. If the action calls `getUserVerify()` it
returns 401 without a valid Bearer JWT — either (a) test the 401 path, or (b) mint a dev JWT and pass
`['Authorization' => 'Bearer <token>']` (see the JWT forge script in `docs/architecture/auth-and-acl.md`).
**External-service endpoints** (MNE/LDAP/license) can’t be exercised offline — prefer a different
candidate, or assert only the validation/error branch that doesn’t reach the integration.

---

## Step 5 — Run and iterate

```bash
make test-integration
```

This creates `dln_test`, copies the live schema (`--no-data`), loads `fixtures/*.sql`, serves the app
on `dln_test` over real HTTP, runs `phpunit-integration.xml`, and drops `dln_test`. Requires the compose
stack up (`make start`).

Iterate until green. Run a single test while iterating:
```bash
# inside the served run the whole file is picked up; to filter, edit phpunit-integration.xml or use --filter
vendor/bin/phpunit -c phpunit-integration.xml --filter <TestMethod>
```

### Gotchas the harness already handles (don't reintroduce)
- The serve step uses **`php -d variables_order=EGPCS`** so the app's `Dotenv` doesn't override
  `-e DB_NAME=dln_test` back to the dev DB. Without it, the served app silently reads the **dev DB**.
- **No `PHP_CLI_SERVER_WORKERS`** — pre-forked workers don't get `$_ENV` per request (re-breaks the
  above) and orphan past `kill`, hijacking the port on later runs.
- If results look impossibly stale (e.g. dev data despite a fresh fixture), check for a **leftover
  `php -S` on port 8099** and kill it by PID:
  ```bash
  docker compose exec -T dln-backend-php-fpm-site-dev sh -c 'ps -eo pid,args | grep "[p]hp -S"'
  ```

---

## Guardrails
- **Never commit/push/tag** — leave all changes in the working tree for the human.
- Keep fixtures **minimal, deterministic, PII-free**. Never put real user data or secrets in `01xx_*`.
- Only touch `01xx_*` fixtures by hand; regenerate `00xx_*` via `fixtures/generate.sh`.
- Update the OpenAPI annotation + route config too if you change the endpoint itself (this skill only
  adds tests).

## Checklist
- [ ] Ran the lister, presented untested endpoints, user picked one
- [ ] Traced route → controller → model → tables → auth → response shape
- [ ] Confirmed auth need (anonymous / Bearer JWT / external service)
- [ ] Added minimal deterministic `01xx_<table>.sql` fixtures (or reused the `00xx` slice)
- [ ] Wrote `<Name>EndpointIntegrationTest` extending `HttpIntegrationTestCase`
- [ ] Exact-JSON asserts for deterministic data; shape/regex for volatile fields
- [ ] `make test-integration` green; no leftover `php -S` process
