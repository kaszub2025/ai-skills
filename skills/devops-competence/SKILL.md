---
name: devops-competence
description: 'NowaEra DevOps infrastructure competence and operational procedures for devops_public, Kubernetes/ArgoCD (k8s-deploy, web-application-chart), Ansible inventories and group_vars, Ansible Vault security rules, Nginx proxy upstream templates, Graylog GELF inputs/streams, MySQL database provisioning, Sentry maintenance, Jenkins pipelines, and Molecule/ansible-lint verification. Use whenever working on infrastructure configuration, application environment variables, proxy templates, deployment troubleshooting, or DevOps operational tasks.'
argument-hint: '[app-name or operational topic: proxy | vault | graylog | db | k8s-deploy | sentry | lint]'
---

# DevOps Competence (`devops_public` & Kubernetes/ArgoCD)

This skill provides domain knowledge, strict safety rules, architectural conventions, and operational runbooks for the NowaEra DevOps ecosystem (`devops_public`, `web-application-chart`, `argocd-<env>-k8s`, and `Jenkins`).

## 1. Architecture & Deployment Flow

Applications are deployed to **Kubernetes via ArgoCD** using the shared `web-application-ne` (`web-application-chart`) Helm chart and the central Jenkins pipeline `k8s-deploy`.

```text
App Repo (Jenkinsfile + k8s/k8s-{all,int,test,preprod,prod}-values.yaml)
   │  Passes ALL_VALUES, ENV_VALUES, and DEPLOY_* flags
   ▼
Jenkins job "k8s-deploy" (https://jenkins.nowaera.pl/job/k8s-deploy/)
   ├── 1. Security scan (optional: Docker-SecurityScan / Trivy)
   ├── 2. k8s-prepare-support.yml → renders Ansible/group_vars/<ENV>_<app>.yaml + vaults → Ansible/devops-values.yaml
   ├── 3. helm lint & helm template (merges all-values.yaml + devops-values.yaml + env-values.yaml)
   ├── 4. DEPLOY_APP: commits rendered manifest to argocd-{int,tst,pre,prd}-k8s (apps/<namespace>/<app>/) + runs k8s-deploy.yml
   ├── 5. DEPLOY_GRAYLOG: runs graylog-for-app.yml (creates GELF UDP input & stream)
   ├── 6. DEPLOY_PROXY: runs proxy-upstream-add.yml (renders nginx vhost & updates Artifactory)
   └── 7. DEPLOY_DB: runs prepare-db.yml (creates MySQL database, user, and ProxySQL entry)
```

### Environments & ArgoCD URLs

| Environment | Inventory | Short Name | ArgoCD Repo | ArgoCD URL |
|---|---|---|---|---|
| `INT` | `Ansible/INT.hosts` | `int` | `argocd-int-k8s` | `https://argocd.int.nowaera.pl` |
| `TEST` | `Ansible/TEST.hosts` | `tst` | `argocd-tst-k8s` | `https://argocd.tst.nowaera.pl` |
| `PREPROD` | `Ansible/PREPROD.hosts` | `pre` | `argocd-pre-k8s` | `https://argocd.devnowaera.pl` |
| `PROD` | `Ansible/PROD.hosts` | `prd` | `argocd-prd-k8s` | `https://argocd.nowaera.pl` |

---

## 2. Hard Rules & Safety Guardrails

1. **Secrets & Ansible Vaults (`Ansible/secrets/*.vault`):**
   - **Never** read, decrypt, edit, re-encrypt, or diff-interpret `Ansible/secrets/*.vault` as an automated agent unless explicitly generating operator CLI commands for a DevOps engineer to run manually.
   - **Never** look for or commit vault password files (`Ansible/vault-passwords/` is git-ignored and must stay git-ignored).
   - **Never** write plaintext secret values in any file, commit message, PR description, or chat response.
   - In `Ansible/group_vars/<ENV>_<app>.yaml`, always reference secrets using:
     ```yaml
     some_secret: "{{ <ENV>_<app_>_<key>_vaulted }}"
     ```
   - By default, **NE DevOps generates strong random secret values** directly into the vault (for DB passwords, app secrets, internal tokens). Developers only send values over a secure channel when a secret must match an external system (e.g., third-party API keys).

2. **Kubernetes/ArgoCD Only:**
   - Docker Swarm and VM deployments (`deploy-swarm*.yml`, `swarm-*.yml`, `Application-deploy*.yml`, `docker-*` / `app-*` roles) are legacy and scheduled for removal.
   - Do **not** add new apps to Swarm/VM configs or copy legacy VM keys (such as `application_framework`) into Kubernetes app configs.

3. **Four-Environment Symmetry (`INT`, `TEST`, `PREPROD`, `PROD`):**
   - Every application-level configuration change must be applied across all four environments (`INT`, `TEST`, `PREPROD`, `PROD`) unless the user explicitly restricts the scope.
   - Keep all four `Ansible/group_vars/<ENV>_<app>.yaml` files structurally identical (same keys and order, differing only in environment-specific values).

4. **No Direct Production Execution by Agent:**
   - Do not execute `ansible-playbook`, `helm`, `kubectl`, or Jenkins jobs against live infrastructure from the agent session unless explicitly instructed by a DevOps operator with local credentials. Configuration changes are delivered via Pull Requests targeting the `pipeline` branch.

5. **Copy, Don't Invent:**
   - Always inspect a similar existing application in the same `namespace_name` or framework before introducing new configuration patterns.

---

## 3. Repository Conventions (`devops_public`)

### Naming Conventions
- **`<app>` (dashes):** Used in filenames (`Ansible/group_vars/INT_symfony-payment.yaml`), `project_name`, `app.name`, and inventory group names (`[symfony-payment]`, `[symfony-payment_lb]`).
- **`<app_>` (underscores):** Used in Ansible/Jinja variable names (`symfony_payment_lb`, `symfony_payment_port_default`, `INT_symfony_payment_db_password_vaulted`).
- Note: `k8s-deploy` strips underscores from `APPLICATION_NAME` (`APPLICATION_NAME.replace('_', '')`) when naming Helm releases and ArgoCD directories, so `<app>` must always use dashes.

### Variable Precedence & Mapping to Kubernetes
- Variable resolution order: `all.yaml` < `<ENV>.yaml` < `<ENV>_<app>.yaml`.
- **`namespace_name`**: Mandatory in every K8s app's `group_vars`. Determines the Kubernetes namespace and ArgoCD project folder (`apps/<namespace_name>/<app>/`).
- **`application_config`**: Rendered by `k8s-prepare-support` into container environment variables (keys are upper-cased: `db_host` → `DB_HOST`):
  - Vault-backed values (`*_vaulted`) are placed into a Kubernetes `Secret`.
  - Plain values are placed into a Kubernetes `ConfigMap`.
- **Cross-service URLs**: Always reference other internal/external NowaEra services via `{{ <other_app_>_lb }}` from `all.yaml` (never hardcode environment domains).

### Ports
- **`<app_>_port_default`** in `Ansible/group_vars/all.yaml`: Must be unique across the entire `all.yaml` file. (Omitted for internal-only services without an `_lb` domain).
- **`graylog_settings.all.port`** in `Ansible/group_vars/<ENV>_<app>.yaml`: Must be unique within each environment (`gelf_udp`). Using the same free port across all 4 environments is recommended.
  - Check for port collisions before assigning:
    ```bash
    grep -rn "port: <candidate>" Ansible/group_vars/
    ```

### Inventories (`Ansible/{INT,TEST,PREPROD,PROD}.hosts`)
- Keep `[<app>]` and `[<app>_lb]` sections in **alphabetical order**.
- For Kubernetes apps, `[<app>]` is always empty.
- `[<app>_lb]` contains the public domain for that environment.
- Internal-only apps (no ingress/domain) only have `[<app>]` and omit `[<app>_lb]` as well as `_lb` / `_port_default` in `all.yaml`.

---

## 4. Operational Runbooks & Playbooks

Detailed CLI commands for DevOps operators are in [references/operational-commands.md](./references/operational-commands.md). Summary of key workflows:

### A. Modifying Application Environment Variables / Secrets
1. Edit `Ansible/group_vars/{INT,TEST,PREPROD,PROD}_<app>.yaml`.
2. If adding a secret:
   - Add `<key>: "{{ <ENV>_<app_>_<key>_vaulted }}"` in all 4 `group_vars` files.
   - Add the encrypted secret to the corresponding vault (`secrets/<ENV>.vault`, or domain-specific vault `secrets/<ENV>_{esb,webshop,java}.vault`).
3. Ensure the application's Helm values (`<app-repo>/k8s/k8s-all-values.yaml`) mount or pass the environment variables if customized, or rely on `devops-values.yaml` generated by `k8s-prepare-support`.

### B. Custom Nginx Proxy Configuration (`proxy-upstream`)
- Default template: `Ansible/roles/proxy-upstream/templates/default_container_template.conf.j2` (handles HTTP→HTTPS redirect, `www.` alias, TLS, and proxy_pass to K8s ingress).
- Custom template: `Ansible/roles/proxy-upstream/templates/application_templates/<app>.conf.j2` (or `<app>_http.conf.j2`, `<app>_stream.conf.j2`).
- Use a custom template when the app has:
  - A custom domain outside `nowaera.pl` with specific `www.` redirects
  - CloudFront / external CDN IP filtering (`cloudfront-sync-ips.sh`)
  - Custom `location` blocks, headers, timeouts, or `client_max_body_size`
- Test locally (dry render on localhost) or with Molecule:
  ```bash
  ansible-playbook -i PROD.hosts --limit '!proxy' --tags dummy --extra-vars=application_name=<app> proxy-upstream-add.yml
  molecule lint --scenario-name proxy-upstream
  ```

### C. Database Provisioning (`prepare-db.yml`)
- `DEPLOY_DB` (`prepare-db.yml`) provisions **MySQL** databases, users, and ProxySQL users when `database_engine: mysql` and `db_name` / `db_user` / `db_password` are defined in `group_vars`.
- Non-MySQL databases (PostgreSQL, MongoDB, Redis, etc.) require manual DevOps setup outside `DEPLOY_DB`.

### D. Graylog Streams & Inputs (`graylog-for-app.yml`)
- `DEPLOY_GRAYLOG` configures GELF UDP inputs and streams in Graylog using custom modules in `Ansible/library/graylog_*.py`.
- Requires `graylog_settings.all.port` and `graylog_settings.all.type: gelf_udp` in `group_vars`.

---

## 5. Pre-PR Validation Checklist

Before completing any task in `devops_public`, verify:

- [ ] **Symmetry:** All 4 environment files (`INT_`, `TEST_`, `PREPROD_`, `PROD_`) exist and have identical keys.
- [ ] **Uniqueness:** Any new `*_port_default` in `all.yaml` and `graylog_settings.all.port` in `group_vars` has zero collisions.
- [ ] **References:** Every `{{ *_lb }}` variable used in `group_vars` is defined in `Ansible/group_vars/all.yaml`.
- [ ] **Vault naming:** Every `{{ <ENV>_*_vaulted }}` variable prefix matches its filename's `<ENV>_` prefix.
- [ ] **No leaked secrets:** `git status` and `git diff` show no plaintext secrets, no untracked `*password*.txt` files, and no unintended `.vault` modifications.
- [ ] **Formatting:** YAML files start with `---`, UTF-8 encoding is preserved, and shell scripts use `LF` line endings.
- [ ] **Linting:** If touching playbooks, roles, or proxy templates, validate with `ansible-lint` / `yamllint` (see `.ansible-lint` and `molecule/default/linters_wrapper.sh`).
