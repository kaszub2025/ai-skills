---
name: devops-monitoring-cost-rules
description: 'APM monitoring cost-optimization rules for New Relic, Datadog, and other APM agents. Ensures APM agents can be toggled on demand in the service via environment variables and are disabled by default outside production (dev, int, test, qa, staging, preprod, uat) while enabled on production to reduce monitoring costs. Use whenever adding, configuring, reviewing, or troubleshooting APM/monitoring agents in applications, Dockerfiles, entrypoints, Kubernetes/Helm, Terraform, Cloud/ECS, or CI/CD.'
argument-hint: '[service-name] [apm-provider: newrelic | datadog]'
---

# DevOps Monitoring Cost Rules (APM On-Demand Toggle)

This skill enforces the cost-optimization policy for Application Performance Monitoring (APM) agents such as **New Relic**, **Datadog**, and similar tools across any service, runtime, and deployment platform.

## 1. Core Principles

1. **On-Demand Toggle in the Service (No Rebuild Required):**
   - Every service integrating an APM agent (**New Relic**, **Datadog**, etc.) **must** expose an explicit environment variable toggle that enables or disables the agent at container/process startup or runtime without rebuilding the application or container image.
2. **Disabled Outside Production by Default (Cost Reduction):**
   - **Non-production environments** (`local`, `dev`, `int`, `test`, `qa`, `staging`, `preprod`, `uat`): The APM agent must be **disabled by default** (`false` / `0`) to avoid unnecessary host licensing, trace/metric ingestion, and profiling costs outside production.
   - **Production environment** (`prod` / `prd`): The APM agent is **enabled by default** (`true` / `1`).
   - Non-production environments can have the APM agent enabled **on demand** (temporarily) when running load/performance tests, profiling, or diagnosing specific issues.
3. **Explicit Configuration Across Environments:**
   - Keep the toggle variable explicitly defined in environment configurations (e.g., Helm values, Kubernetes ConfigMaps, Terraform variables, ECS task definitions, `.env` templates, or deployment config files) so any engineer can easily enable or disable it on demand.
4. **Secure License / API Keys:**
   - Never hardcode APM license or API keys in plain text in source code or repository files. Always inject them via the platform's secret manager or encrypted configuration store.

---

## 2. Implementation Patterns

### A. Application / Container Runtime Configuration

Configure the service or container entrypoint so the APM agent respects the environment variable toggle and defaults to **disabled** (`false` / `0`) if the variable is not set:

| Provider / Runtime | Standard Environment Variable(s) | Default (Non-Prod) | Default (Prod) |
|---|---|---|---|
| **New Relic (PHP)** | `NEW_RELIC_ENABLED` → `newrelic.enabled` | `false` (`0`) | `true` (`1`) |
| **New Relic (Java / Node.js / Python / .NET / Go)** | `NEW_RELIC_ENABLED` / `NEW_RELIC_AGENT_ENABLED` | `false` | `true` |
| **Datadog Tracer (PHP / Java / Node.js / Python / Go / .NET)** | `DD_TRACE_ENABLED`, `DD_APM_ENABLED` | `false` | `true` |
| **Datadog Profiler / AppSec (optional)** | `DD_PROFILING_ENABLED`, `DD_APPSEC_ENABLED` | `false` | `false` (or per prod need) |

#### Example 1: PHP (`docker-entrypoint.sh` / `newrelic.ini`)
```sh
# Enable New Relic only when NEW_RELIC_ENABLED is explicitly true or 1
if [ "${NEW_RELIC_ENABLED:-false}" = "true" ] || [ "${NEW_RELIC_ENABLED:-0}" = "1" ]; then
  sed -i 's/newrelic.enabled = .*/newrelic.enabled = true/' /usr/local/etc/php/conf.d/newrelic.ini
else
  sed -i 's/newrelic.enabled = .*/newrelic.enabled = false/' /usr/local/etc/php/conf.d/newrelic.ini
fi
```

#### Example 2: JVM / Node.js / Python / .NET
- Use the native agent toggle variable (`NEW_RELIC_AGENT_ENABLED=false` or `DD_TRACE_ENABLED=false`), **or** conditionally attach the agent flag (`-javaagent:...`, `--require ...`, `ddtrace-run`) in the startup script only when the toggle is `true`/`1` (which also avoids CPU/memory overhead on non-production instances).
```sh
if [ "${NEW_RELIC_AGENT_ENABLED:-false}" = "true" ] || [ "${NEW_RELIC_ENABLED:-false}" = "true" ]; then
  JAVA_OPTS="${JAVA_OPTS} -javaagent:/opt/newrelic/newrelic.jar"
fi
exec java ${JAVA_OPTS} -jar app.jar
```

---

### B. Environment Configuration (Kubernetes / Helm / Cloud / Config Files)

#### Non-Production (`dev`, `int`, `test`, `staging`, `preprod`)
```yaml
# Disabled by default to reduce monitoring costs; set to "true" on demand
NEW_RELIC_ENABLED: "false"
NEW_RELIC_AGENT_ENABLED: "false"
# or for Datadog:
DD_TRACE_ENABLED: "false"
DD_APM_ENABLED: "false"
```

#### Production (`prod`)
```yaml
# Enabled by default on production
NEW_RELIC_ENABLED: "true"
NEW_RELIC_AGENT_ENABLED: "true"
# or for Datadog:
DD_TRACE_ENABLED: "true"
DD_APM_ENABLED: "true"
```

---

## 3. On-Demand Activation Workflow (Non-Production)

When a team needs APM telemetry on a non-production environment (e.g., for performance testing, memory profiling, or debugging):
1. Set the toggle variable (`NEW_RELIC_ENABLED=true` or `DD_TRACE_ENABLED=true`) in the target environment's deployment configuration.
2. Restart or redeploy the service.
3. **After testing is complete:** Revert the toggle back to `false` so non-production workloads do not continue generating unnecessary APM costs.

---

## 4. Verification Checklist

- [ ] Can the APM agent (New Relic / Datadog) be enabled and disabled on demand via an environment variable without rebuilding the image/artifact?
- [ ] Is the APM agent **disabled by default** (`false` / `0`) on all non-production environments (`dev`, `int`, `test`, `staging`, `preprod`, `uat`)?
- [ ] Is the APM agent **enabled by default** (`true` / `1`) on `prod`?
- [ ] Are APM license/API keys loaded from a secret manager or encrypted store (never hardcoded in plain text)?
