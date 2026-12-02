# AI Skills Repository (`kaszub2025/ai-skills`)

Central repository of reusable AI agent skills managed and installed via [`Skills CLI`](https://skills.sh/) (`npx skills`).

## Available Skills

### DevOps (`devops-*`)

| Skill | Path | Description |
|---|---|---|
| `devops-competence` | [`skills/devops-competence/`](skills/devops-competence/SKILL.md) | Comprehensive DevOps competence skill for NowaEra infrastructure (`devops_public`), covering Ansible, Vault operations, Kubernetes/ArgoCD (`k8s-deploy`), Nginx proxy, Graylog, DB preparation, Sentry, Jenkins, and security/linting workflows. |
| `devops-monitoring-cost-rules` | [`skills/devops-monitoring-cost-rules/`](skills/devops-monitoring-cost-rules/SKILL.md) | APM monitoring cost-optimization rules (New Relic / Datadog): on-demand toggle in the service via env vars, disabled by default outside production (`INT`, `TEST`, `PREPROD`) and enabled on `PROD`. |
| `devops-onboard-application-ne` | [`skills/devops-onboard-application-ne/`](skills/devops-onboard-application-ne/SKILL.md) | Step-by-step workflow to onboard a new application or microservice to `devops_public` for Kubernetes/ArgoCD deployment across `INT`, `TEST`, `PREPROD`, and `PROD`. |

### PHP & MMI (`php-*` / `php-mmi-*`)

| Skill | Path | Description |
|---|---|---|
| `php-composer-audit-fix-next` | [`skills/php-composer-audit-fix-next/`](skills/php-composer-audit-fix-next/SKILL.md) | Work through `composer audit` findings one package at a time (ranked by fix cost, severity, and advisory count) with verification and skip-list tracking. |
| `php-cs-fixer-by-rule` | [`skills/php-cs-fixer-by-rule/`](skills/php-cs-fixer-by-rule/SKILL.md) | Apply PHP CS Fixer one PSR-12 rule at a time (most affected files first) for small, reviewable diffs. |
| `php-endpoint-integration-test` | [`skills/php-endpoint-integration-test/`](skills/php-endpoint-integration-test/SKILL.md) | Discover API endpoints lacking HTTP integration tests and write end-to-end integration tests against the test MariaDB harness. |
| `php-graph-create` | [`skills/php-graph-create/`](skills/php-graph-create/SKILL.md) | Create a new interactive time-series trend graph under `docs/graphs/` (or refresh data for an existing graph). |
| `php-graph-labels` | [`skills/php-graph-labels/`](skills/php-graph-labels/SKILL.md) | Edit, add, or remove event marker labels (`annotations`) on an existing trend graph under `docs/graphs/`. |
| `php-jira-ticket-analysis` | [`skills/php-jira-ticket-analysis/`](skills/php-jira-ticket-analysis/SKILL.md) | Analyze a Jira ticket via Atlassian MCP, clarify open questions, and produce a codebase-specific implementation plan. |
| `php-menu-acl` | [`skills/php-menu-acl/`](skills/php-menu-acl/SKILL.md) | Configure role-based access control (ACL) rules for navigation menu items and routes in `AclConfig`. |
| `php-merge-safety-check` | [`skills/php-merge-safety-check/`](skills/php-merge-safety-check/SKILL.md) | Read-only pre-merge audit against `master` using `git merge-tree`, full static/test gates, and runtime smoke checks. |
| `php-mmi-major-upgrade` | [`skills/php-mmi-major-upgrade/`](skills/php-mmi-major-upgrade/SKILL.md) | Apply a breaking major upgrade of MMI framework packages (`mmi/mmi`, `mmi/mmi-cms`) in durable, verifiable stages. |
| `php-mmi-update-safe` | [`skills/php-mmi-update-safe/`](skills/php-mmi-update-safe/SKILL.md) | Advance MMI framework packages (`mmi/mmi`, `mmi/mmi-cms`, `mmi/mmi-sentry`) by the smallest non-breaking patch/minor step. |
| `php-mmi-upgrade-readiness` | [`skills/php-mmi-upgrade-readiness/`](skills/php-mmi-upgrade-readiness/SKILL.md) | Produce a read-only readiness report for upgrading MMI framework packages by the smallest resolvable increment. |
| `php-phpstan-baseline-cleanup` | [`skills/php-phpstan-baseline-cleanup/`](skills/php-phpstan-baseline-cleanup/SKILL.md) | Fix 5 grandfathered errors from `phpstan-baseline.neon` (lowest PHPStan level first) and shrink the baseline. |
| `php-trivy-fix-next` | [`skills/php-trivy-fix-next/`](skills/php-trivy-fix-next/SKILL.md) | Work through Trivy critical open findings HTML reports one package at a time with verification and skip-list tracking. |
| `php-upgrade-fix` | [`skills/php-upgrade-fix/`](skills/php-upgrade-fix/SKILL.md) | Incrementally apply PHP version upgrade modernizations one Rector / PHP-CS-Fixer migration rule per run. |
| `php-upgrade-readiness` | [`skills/php-upgrade-readiness/`](skills/php-upgrade-readiness/SKILL.md) | Generate a prioritized, read-only compatibility report for upgrading to the next PHP minor version. |

## Usage with `skills-lock.json`

Configure `.github/skills-lock.json` in the target repository:

```json
{
  "version": 1,
  "repository": "kaszub2025/ai-skills",
  "ref": "v1.0.0",
  "commit": "v1.0.0",
  "skills": [
    "devops-competence",
    "devops-monitoring-cost-rules",
    "devops-onboard-application-ne"
  ]
}
```

### Installing via `npx skills`

```bash
npx --yes skills add "kaszub2025/ai-skills@v1.0.0" --skill "devops-competence" --agent github-copilot --yes
npx --yes skills add "kaszub2025/ai-skills@v1.0.0" --skill "devops-monitoring-cost-rules" --agent github-copilot --yes
npx --yes skills add "kaszub2025/ai-skills@v1.0.0" --skill "devops-onboard-application-ne" --agent github-copilot --yes
```

Or run the repository sync script:

```bash
bash scripts/skills.sh
```
