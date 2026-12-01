# DevOps Operational Commands Reference (`devops_public`)

> **Important:** The commands below require NE DevOps credentials (`vault-passwords/`, SSH access, Jenkins/Artifactory tokens) and must only be executed by authorized DevOps engineers.

---

## 1. Ansible Vault Operations

### Vault IDs and Password Files

Each environment and domain has its own Vault ID used by `k8s-deploy`:

| Scope | INT | TEST | PREPROD | PROD |
|---|---|---|---|---|
| Global (`ALL.vault`) | `all-vault@vault-passwords/all-password.txt` | same | same | same |
| Standard (`<ENV>.vault`) | `int-vault@vault-passwords/int-password.txt` | `test-vault@...` | `preprod-vault@...` | `prod-vault@...` |
| ESB (`<ENV>_esb.vault`) | `esb-int-vault@vault-passwords/esb-int-password.txt` | `esb-test-vault@...` | `esb-preprod-vault@...` | `esb-prod-vault@...` |
| Webshop (`<ENV>_webshop.vault`) | `webshop-int-vault@vault-passwords/webshop-int-password.txt` | `webshop-test-vault@...` | `webshop-preprod-vault@...` | `webshop-prod-vault@...` |
| Java (`<ENV>_java.vault`) | `java-int-vault@vault-passwords/java-int-password.txt` | `java-test-vault@...` | `java-preprod-vault@...` | `java-prod-vault@...` |

### View / Edit Vaults

```bash
# View a vault
ansible-vault view ./Ansible/secrets/INT.vault --vault-id int-vault@./Ansible/vault-passwords/int-password.txt
ansible-vault view ./Ansible/secrets/PROD.vault --vault-id prod-vault@./Ansible/vault-passwords/prod-password.txt

# Edit a vault
ansible-vault edit ./Ansible/secrets/ALL.vault --vault-id all-vault@./Ansible/vault-passwords/all-password.txt
ansible-vault edit ./Ansible/secrets/INT.vault --vault-id int-vault@./Ansible/vault-passwords/int-password.txt
ansible-vault edit ./Ansible/secrets/TEST.vault --vault-id test-vault@./Ansible/vault-passwords/test-password.txt
ansible-vault edit ./Ansible/secrets/PREPROD.vault --vault-id preprod-vault@./Ansible/vault-passwords/preprod-password.txt
ansible-vault edit ./Ansible/secrets/PROD.vault --vault-id prod-vault@./Ansible/vault-passwords/prod-password.txt
```

### Encrypt a Single Inline String

```bash
ansible-vault encrypt_string "<secret_value>" \
  --encrypt-vault-id int-vault \
  --vault-password-file ./Ansible/vault-passwords/int-password.txt
```

### Debug Resolved Variable Value Locally

```bash
cd Ansible
ansible localhost -m debug \
  -a "msg='Resolved value: {{ application_config.db_password }}'" \
  -i INT.hosts \
  -e @secrets/ALL.vault \
  -e @secrets/INT.vault \
  -e @group_vars/all.yaml \
  -e @group_vars/INT_<app>.yaml \
  --vault-id all-vault@vault-passwords/all-password.txt \
  --vault-id int-vault@vault-passwords/int-password.txt
```

### Rekey Vaults

```bash
ansible-vault rekey \
  --vault-id int-vault@./vault-passwords/int-password.txt \
  --new-vault-id int-vault@./vault-passwords/new/int-password.txt \
  ./secrets/INT.vault
```

---

## 2. Kubernetes & Helm Support Playbooks

### Render `Ansible/devops-values.yaml` (`k8s-prepare-support`)

Generates `Ansible/devops-values.yaml` used by the `web-application-ne` Helm chart:

```bash
cd Ansible
ansible-playbook -i INT.hosts \
  --extra-vars=tag=1.0.0 \
  --extra-vars=application_name=<app> \
  --vault-id all-vault@vault-passwords/all-password.txt \
  --vault-id int-vault@vault-passwords/int-password.txt \
  k8s-prepare-support.yml
```

### Lint & Template Helm Chart Locally

```bash
helm lint web-application-ne \
  --set app.name=<app> \
  --values all-values.yaml \
  --values Ansible/devops-values.yaml \
  --values env-values.yaml

helm template <app> web-application-ne \
  --set app.name=<app> \
  --values all-values.yaml \
  --values Ansible/devops-values.yaml \
  --values env-values.yaml > <app>_rendered.yaml
```

### Developer Kubernetes Access (`k8s-dev-access-create`)

Creates K8s user, token, RBAC role bindings, and kubeconfig, and uploads to Artifactory:

```bash
cd Ansible
ansible-playbook -i INT.hosts k8s-dev-access-create.yml
```

### Fluentd Deployment (`k8s-fluentd-deploy`)

```bash
cd Ansible
ansible-playbook -i INT.hosts --extra-vars=application_name=fluentd graylog-for-app.yml
ansible-playbook -i INT.hosts --extra-vars=application_name=fluentd k8s-fluentd-deploy.yml
```

---

## 3. Proxy Automation (`proxy-upstream`)

### Deploy Proxy Config for One App

```bash
cd Ansible
ansible-playbook -i PROD.hosts \
  --extra-vars=application_name=<app> \
  --vault-id prod-vault@vault-passwords/prod-password.txt \
  --vault-id all-vault@vault-passwords/all-password.txt \
  proxy-upstream-add.yml
```

### Local Dry-Run Render (No Remote Changes)

```bash
cd Ansible
ansible-playbook -i PROD.hosts \
  --limit '!proxy' \
  --tags dummy \
  --extra-vars=application_name=<app> \
  proxy-upstream-add.yml
```

### Reference Apps for Proxy Testing

| Case | Reference App |
|---|---|
| Standard proxy | `cms-backend` |
| Custom template | `oauth`, `sp-portal`, `cf-gateway` |
| Default container template | `student-progress` |
| Default VM template | `mt-backend` |
| App without proxy entry | `bb-analytics` |

---

## 4. Database & Graylog Provisioning

### Prepare MySQL DB & ProxySQL User (`prepare-db.yml`)

```bash
cd Ansible
ansible-playbook -i INT.hosts \
  --extra-vars=application_name=<app> \
  --vault-id all-vault@vault-passwords/all-password.txt \
  --vault-id int-vault@vault-passwords/int-password.txt \
  prepare-db.yml
```

### Create or Remove Graylog Input & Stream (`graylog-for-app.yml`)

```bash
cd Ansible
# Create/update stream & GELF input
ansible-playbook -i INT.hosts --extra-vars=application_name=<app> graylog-for-app.yml

# Remove stream & input
ansible-playbook -i INT.hosts --tags=remove --extra-vars=application_name=<app> graylog-for-app.yml
```

---

## 5. Linting & Smoke Tests

### Run Molecule & Ansible Lint via Docker

```bash
docker run -it \
  -v ${PWD}/Ansible:/deploy/Ansible \
  -u jenkins \
  -w /deploy/Ansible \
  $(docker build -q Jenkins_jobs/ansible_smoke_tests/) \
  molecule lint
```

### Proxy Scenario Lint

```bash
cd Ansible
molecule lint --scenario-name proxy-upstream
```

---

## 6. Sentry & Jenkins Maintenance

### Sentry Self-Hosted Upgrade & Troubleshooting
- Playbook: `ansible-playbook -i devops.hosts sentry-install.yml`
- Version variable: `Ansible/roles/sentry-install/vars/main.yml`
- Check hard stops before upgrading: `https://develop.sentry.dev/self-hosted/releases/#hard-stops`
- Follow install logs on host (`10.172.79.205`):
  ```bash
  tail -f /etc/sentry/self-hosted/latest/sentry_install
  journalctl -xef -u sentry
  ```
- Kafka consumer lag & offset reset: stop `nginx` and consumer containers first, inspect lag with `kafka-consumer-groups --describe`, and reset with `--reset-offsets --to-latest`.

### Version Table & Application Map
```bash
cd Ansible
ansible-playbook --vault-id all-vault@./vault-passwords/all-password.txt \
  -i INT.hosts -i TEST.hosts -i PREPROD.hosts -i PROD.hosts \
  generate-version-table.yml

ansible-playbook --vault-id all-vault@./vault-passwords/all-password.txt \
  upload-app-map.yml
```
