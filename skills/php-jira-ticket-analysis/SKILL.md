---
name: php-jira-ticket-analysis
description: Analyze a Jira ticket (e.g., EOB-4000), summarize the work, clarify open questions, and produce an implementation plan for this repo.
user-invocable: true
---

## Context
This skill turns a Jira ticket into an actionable, repo-specific implementation plan. It uses the Atlassian MCP server to fetch ticket data, summarizes the requirements, resolves ambiguities with the user, and only then drafts a concrete plan grounded in this codebase (`dln-backend`, MMI framework, modules under `src/*`).

Use this skill whenever the user asks to "analyze", "look at", "plan", or "start work on" a Jira ticket.

## Prerequisites
- The Atlassian MCP tools are **deferred**: before calling any of them you MUST first call the tool search tool (e.g. search for `atlassian`), then invoke the discovered tool with the correct signature. Never guess a deferred tool's arguments.
- Relevant Atlassian MCP tools:
  - `atlassian-getJiraIssue` — fetch a single issue by key.
  - `atlassian-searchJiraIssuesUsingJql` — find issues when the key is unknown.
  - `atlassian-getJiraIssueRemoteIssueLinks` — related links (PRs, docs).
  - `atlassian-getVisibleJiraProjects` / `atlassian-getAccessibleAtlassianResources` — resolve the cloud/site if needed.

## Workflow

### Step 1: Get the ticket code
- If the user already provided a ticket code (pattern like `ABC-1234`, e.g. `EOB-4000`), use it.
- If not, ask for it using the `ask_user` tool. Do NOT proceed without a code.
  - Question: "What is the Jira ticket code? (e.g., EOB-4000)"
- Validate the format loosely: `[A-Z]+-\d+`. If the input doesn't look like a key, ask again or use `atlassian-searchJiraIssuesUsingJql` to search by text.

### Step 2: Fetch the ticket via MCP
1. Call the tool search tool for `atlassian` to surface the deferred Jira tools.
2. If the Atlassian site/cloud id is required, resolve it first with `atlassian-getAccessibleAtlassianResources` or `atlassian-getVisibleJiraProjects`.
3. Fetch the issue with `atlassian-getJiraIssue` using the ticket key. Request fields such as: summary, description, status, issuetype, priority, labels, components, acceptance criteria, subtasks, comments, and linked issues.
4. Optionally call `atlassian-getJiraIssueRemoteIssueLinks` for attached PRs/design docs.
5. If the ticket cannot be found or access is denied, tell the user plainly and ask them to confirm the key or provide details manually.

### Step 3: Summarize what needs to be done
Produce a concise, structured summary (keep it tight):
- **Title & key**: `EOB-4000 — <summary>`
- **Type / status / priority**
- **Goal**: 1–2 sentences on the business/user outcome.
- **Requirements**: bulleted list of concrete requirements extracted from description + acceptance criteria.
- **Acceptance criteria**: explicit, testable conditions (if present).
- **Affected areas (hypothesis)**: which repo modules/files likely change (map to `src/<Module>/...`). Do a quick grep/glob to ground this in the actual codebase.
- **Open questions / risks**: anything ambiguous, missing, or contradictory.

### Step 4: Clarify with the user
- If there are open questions or ambiguities, ask them with the `ask_user` tool — one focused question at a time, prefer multiple-choice.
- Typical clarifications: scope boundaries, expected behavior on edge cases, which module owns the change, API contract changes, data/migration needs, whether docs/OpenAPI annotations must be updated.
- If nothing is ambiguous, state that explicitly and skip to the plan.

### Step 5: Prepare the implementation plan
Only after clarifications, draft a plan grounded in this repo's conventions:
- Respect module boundaries (`src/<Module>/...`) and local sub-structure (`Config`, `Factory`, `Domain`, `Infrastructure`, `Model`, `Orm`, etc.).
- Follow the layering `Controller -> Model/Domain/Service -> Orm/Infrastructure`; keep controllers thin.
- Note route + OpenAPI annotation updates together when an endpoint changes (`AppRouterConfig.php` + controller `@OA\*`).
- Note ACL implications if navigation/routes change (`src/App/AclConfig.php`).
- Note tests to add/update in the covered layers (`phpunit.xml` coverage set), reusing `tests/TestCase.php` helpers.

Plan format:
- **Overview**: 1–2 sentences.
- **Steps**: ordered, each naming concrete files/classes to add or edit and why.
- **Tests**: what to add/update and how to run (`composer test:phpunit` / `vendor/bin/phpunit --filter ...`).
- **Validation**: how to confirm the ticket's acceptance criteria are met.
- **Risks / follow-ups**: anything deferred or needing product sign-off.

### Step 6: Persist the plan to the repo
Always save the finished plan to `copilot/plans/<TICKET-KEY>.md` (e.g. `copilot/plans/EOB-4000.md`) so it survives across sessions if the task spans more than one.
- Create the `copilot/plans/` directory if it doesn't exist (`mkdir -p copilot/plans`).
- Name the file after the ticket key so it's easy to find later.
- Plan files are **disposable working artifacts**, not permanent docs.
- Do NOT commit the plan file (repo policy: leave changes in the working tree).

### Step 7: Populate findings continuously DURING work
As soon as implementation starts, keep a throwaway scratch file `copilot/findings/<TICKET-KEY>.md` and **append to it as you go** — the moment you discover anything non-obvious about how the project actually works (a gotcha, a required command, a hidden mechanism, a surprising convention). Do not wait until the end; capture findings in real time while they're fresh.
- Create `copilot/findings/` if missing (`mkdir -p copilot/findings`).
- Keep entries raw and concise: what you learned + the command/snippet that proves or applies it.
- Do NOT commit these files.

### Step 8: Verify with static analysis & tests (before asking the user to confirm)
When implementation is done, **run the project's static-analysis tools and test suite yourself and fix any failures your change introduced — before handing back to the user to confirm.** Don't ask the user to verify code that you haven't put through the gate.
- Run (in the dev container, see `docs/architecture/static-analysis.md`): `make phpstan` (level 5 + baseline → a clean run is `[OK] No errors`, so any output is a **new** violation you added — fix it), `make cs-check` (then `make cs-fix` to autofix PSR-12), and `make deptrac` (module boundaries).
- Also run the relevant tests: targeted `vendor/bin/phpunit --filter …` for the units you touched, plus `make test-integration` when an endpoint/DB path changed.
- **Fix only what your change caused.** PHPStan/CS must be clean for your diff. Deptrac is non-blocking and may already have pre-existing drift — baseline **only** the new cross-module edges your change legitimately introduces (add the exact class-pair to `deptrac-baseline.yaml`), and leave unrelated pre-existing violations alone.
- If a precise type you added surfaces latent strict-rules issues (e.g. `empty()`, non-boolean `if`, useless casts, foreach value-overwrite), fix them in your code rather than baselining. When your fix removes a previously-baselined error, drop that now-stale baseline entry too.
- Only once this is green do you move on to Step 9 (asking the user to confirm it works).

### Step 9: Finish up (only after the user confirms it works)
Before offering to delete anything, **always ask the user to confirm the implementation actually works** (verified/tested on their side). Do NOT rely only on your own checks. Once confirmed, do these in order:
1. **Migrate findings → `docs/architecture/`.** Fold each useful finding from `copilot/findings/<TICKET-KEY>.md` into the relevant topic file (e.g. `templates-and-caching.md`, `database.md`, `orm.md`, `forms.md`, `routing.md`, `auth-and-acl.md`, `dev-environment.md`). Update in place and dedupe — this is a knowledge base, not a per-task log. Create a new topic file only when a finding doesn't fit an existing one, and link it from `docs/architecture/README.md`. **Write entries as the END STATE — describe how the system works *now that the task is done*, as timeless facts. Do NOT describe the change itself, the before/after, or what used to be true** (no "now returns…", "no longer…", "changed to…", "was X, is now Y"). Just state current behavior + the proving snippet. **Capture only the interesting, non-obvious discoveries — gotchas, surprising couplings, footguns, and hard-won facts that will save someone time later. Skip the obvious/self-evident (things any reader would infer from the code) and don't try to exhaustively document how everything works.**
2. **Delete the scratch findings** file `copilot/findings/<TICKET-KEY>.md` (keep `copilot/findings/README.md`).
3. **Then** ask the user (via `ask_user`) whether to delete the plan `copilot/plans/<TICKET-KEY>.md`.

Order matters: consolidate findings into `docs/architecture/` **before** deleting the plan, so nothing learned is lost. Do NOT commit any of these files.

## Guardrails
- Never commit, push, cherry-pick, or tag (repo policy).
- Treat any credentials, `.env` values, or `jwt/*` material referenced in tickets as secrets — never echo them.
- Don't start editing code as part of *analysis*. This skill ends at a plan; implementation is a separate, explicit step the user requests.
- **Ticket numbers belong only in todos and the plan/findings filenames** (`copilot/plans/<TICKET>.md`, `copilot/findings/<TICKET>.md`). Do **not** put ticket numbers in code comments, log messages, test comments/docblocks, `docs/architecture/` entries, or any prose — those should just state the fact / current behavior.

## Implementation Checklist
- [ ] Obtained a valid ticket code (asked via `ask_user` if missing)
- [ ] Searched for and fetched the ticket via Atlassian MCP
- [ ] Produced a structured summary of the work
- [ ] Grounded affected-areas hypothesis in the actual codebase (grep/glob)
- [ ] Asked clarifying questions for every ambiguity
- [ ] Delivered a repo-specific implementation plan (with tests & validation)
- [ ] Saved the plan to `copilot/plans/<TICKET-KEY>.md`
- [ ] Populated `copilot/findings/<TICKET-KEY>.md` continuously during implementation
- [ ] Ran static analysis (`make phpstan`/`cs-check`/`deptrac`) + relevant tests and fixed every failure the change introduced — before asking the user to confirm
- [ ] Confirmed with the user that the implementation works before finishing up
- [ ] Migrated findings into `docs/architecture/` topic files, then deleted the scratch `copilot/findings/<TICKET-KEY>.md`
- [ ] After findings were migrated, asked the user whether to delete the plan file
