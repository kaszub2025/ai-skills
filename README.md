# AI Skills Repository (`kaszub2025/ai-skills`)

Central repository of reusable AI agent skills managed and installed via [`Skills CLI`](https://skills.sh/) (`npx skills`).

## Available Skills

| Skill | Path | Description |
|---|---|---|
| `devops-competence` | [`skills/devops-competence/`](skills/devops-competence/SKILL.md) | Comprehensive DevOps competence skill for NowaEra infrastructure (`devops_public`), covering Ansible, Vault operations, Kubernetes/ArgoCD (`k8s-deploy`), Nginx proxy, Graylog, DB preparation, Sentry, Jenkins, and security/linting workflows. |
| `devops-monitoring-cost-rules` | [`skills/devops-monitoring-cost-rules/`](skills/devops-monitoring-cost-rules/SKILL.md) | APM monitoring cost-optimization rules (New Relic / Datadog): on-demand toggle in the service via env vars, disabled by default outside production (`INT`, `TEST`, `PREPROD`) and enabled on `PROD`. |
| `devops-onboard-application-ne` | [`skills/devops-onboard-application-ne/`](skills/devops-onboard-application-ne/SKILL.md) | Step-by-step workflow to onboard a new application or microservice to `devops_public` for Kubernetes/ArgoCD deployment across `INT`, `TEST`, `PREPROD`, and `PROD`. |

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
