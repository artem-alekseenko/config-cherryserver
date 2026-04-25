# Fresh VPS reinstall: full recovery procedure

## When to use this procedure

Use this procedure when the VPS has been recreated or reinstalled and must be brought back online from scratch with Ansible.

## Prerequisites

On the local machine:

- the `vof-01-server-config` repository
- access to `ansible-vault`
- the SSH key used for initial access to a fresh VPS
- the `ansible-admin` SSH key
- the `deploy-vof` SSH key
- access to the `vof` GitHub repository
- access to the GitHub `production` environment

On the new VPS:

- Ubuntu installed
- the initial SSH key attached during VPS creation
- the new public IP address known
- DNS for `victoryoverfat.help` and `www.victoryoverfat.help` pointed to the new IP

---

## 1. Recreate the VPS

In the provider panel:

- recreate or reinstall the VPS
- attach the SSH key used for initial access
- note the new public IP address

Test initial access.

Run locally as `artem`:

```bash
ssh user@<NEW_SERVER_IP>
```

If the provider uses a different initial user, replace `user` with the correct account.

---

## 2. Update SSH aliases for the fresh VPS

File:

```text
~/.ssh/config
```

Example:

```sshconfig
Host vof-prod-01
  HostName <NEW_SERVER_IP>
  User user
  IdentityFile ~/.ssh/vm_ed25519_vof-prod-01
  IdentitiesOnly yes

Host deploy-vof
  HostName <NEW_SERVER_IP>
  User deploy-vof
  IdentityFile ~/.ssh/deploy-vof_ed25519
  IdentitiesOnly yes

Host ansible-admin
  HostName <NEW_SERVER_IP>
  User ansible-admin
  IdentityFile ~/.ssh/ansible-admin_key
  IdentitiesOnly yes
```

Verify the effective SSH configuration.

Run locally as `artem`:

```bash
ssh -G vof-prod-01 | grep -iE 'hostname|user|identityfile|identitiesonly'
```

Test login:

```bash
ssh vof-prod-01
```

Check passwordless sudo for the initial user:

```bash
ssh vof-prod-01 'sudo -n true && echo SUDO_OK || echo SUDO_NEEDS_PASSWORD'
```

Expected result:

```text
SUDO_OK
```

---

## 3. Start `ssh-agent` and add the local initial-access key

Run locally as `artem`:

```bash
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/vm_ed25519_vof-prod-01
ssh-add -l
```

Expected result: the key is listed by `ssh-add -l`.

---

## 4. Temporarily switch inventory to bootstrap mode

File:

```text
ansible/inventory/production/hosts.yml
```

Create a backup first.

Run locally as `artem`:

```bash
cd ~/projects/my/vof-01-server-config
cp ansible/inventory/production/hosts.yml ansible/inventory/production/hosts.yml.before-bootstrap
```

Temporary `hosts.yml` content:

```yaml
all:
  children:
    web:
      hosts:
        vof_prod_01_vps:
          ansible_host: vof-prod-01
          ansible_user: user
          ansible_port: 22
          ansible_become: true
          ansible_python_interpreter: /usr/bin/python3
          ansible_ssh_private_key_file: /home/artem/.ssh/vm_ed25519_vof-prod-01
```

Verify the file:

```bash
sed -n '1,200p' ansible/inventory/production/hosts.yml
```

---

## 5. Verify DNS before Certbot

Run locally as `artem`:

```bash
dig +short A victoryoverfat.help
dig +short A www.victoryoverfat.help
```

Both commands must return the new server IP.

If DNS still points to the old IP, update DNS first and wait until it resolves correctly before continuing.

---

## 6. Activate the virtual environment and verify Ansible access

Run locally as `artem` in the `vof-01-server-config` repository:

```bash
cd ~/projects/my/vof-01-server-config
source .venv/bin/activate
```

Verify Vault access:

```bash
ansible-vault view ansible/inventory/production/host_vars/vof_prod_01_vps/vault.yml > /dev/null && echo "Vault OK"
```

Verify Ansible without `become`:

```bash
ansible vof_prod_01_vps -m ping -e ansible_become=false
```

Verify Ansible with `become`:

```bash
ansible vof_prod_01_vps -b -m command -a 'id'
```

Expected results:

- `ping` returns `pong`
- `id` returns `uid=0(root)`

---

## 7. Run the bootstrap playbook

Start with a dry run:

```bash
ansible-playbook ansible/playbooks/bootstrap.yml --check --diff --limit vof_prod_01_vps
```

If the dry run fails at `docker : Install Docker packages` with:

```text
No package matching 'containerd.io' is available
```

this is acceptable in check mode after the Docker APT repository has been changed. Continue with the real bootstrap run.

Run the real bootstrap:

```bash
ansible-playbook ansible/playbooks/bootstrap.yml --limit vof_prod_01_vps
```

Then run the full bring-up flow:

```bash
ansible-playbook ansible/playbooks/bootstrap_full.yml --limit vof_prod_01_vps
```

---

## 8. Restore inventory to steady-state mode

After a successful bootstrap, restore `ansible/inventory/production/hosts.yml` to the steady-state configuration:

```yaml
all:
  children:
    web:
      hosts:
        vof_prod_01_vps:
          ansible_host: ansible-admin
          ansible_user: ansible-admin
          ansible_port: 22
          ansible_become: true
          ansible_python_interpreter: /usr/bin/python3
          ansible_common_remote_group: users
```

Verify access:

```bash
ansible vof_prod_01_vps -m ping
```

---

## 9. Run the final idempotency check

Run locally as `artem`:

```bash
ansible-playbook ansible/playbooks/site.yml --check --diff --limit vof_prod_01_vps
```

Expected result:

- `failed=0`
- `changed=0`

---

## 10. Update the GitHub `production` environment

After recreating the VPS, update the GitHub `production` environment.

### Secrets

- `VPS_HOST` = new public server IP
- `VPS_KNOWN_HOSTS` = new SSH host key for the server
- `GHCR_READ_TOKEN` = token used to read from GHCR
- `VPS_SSH_KEY` = private key for `deploy-vof` only if the secret must be replaced

Notes:

- `VPS_KNOWN_HOSTS` must be updated after every VPS recreation
- `VPS_SSH_KEY` usually does not need to be changed if the same `deploy-vof` key pair is still in use
- replace `VPS_SSH_KEY` only if a new key pair was created or if GitHub Actions cannot connect over SSH and the stored secret is suspected to be wrong
- `VPS_SSH_KEY` must contain the full private key from `~/.ssh/deploy-vof_ed25519`, not the `.pub` file

To print the private key content:

```bash
cat ~/.ssh/deploy-vof_ed25519
```

To generate the new `VPS_KNOWN_HOSTS` value, run locally as `artem`:

```bash
ssh-keyscan -H <NEW_SERVER_IP>
```

Copy the command output into the `VPS_KNOWN_HOSTS` secret.

### Variables

- `VPS_PORT=22`
- `VPS_USER=deploy-vof`
- `APP_DIR=/srv/apps/vof`
- `GHCR_USERNAME=<github username>`

---

## 11. Verify SSH access for `deploy-vof`

Run locally as `artem`:

```bash
ssh -vvv deploy-vof true
```

Expected result:

- the server accepts the `deploy-vof` key
- authentication succeeds using `publickey`
- `Exit status 0`

---

## 12. Deploy the application

In the `vof` GitHub repository:

- open **Actions**
- select the **Deploy to production** workflow
- click **Run workflow**
- choose branch `main`
- enter `image_tag`

`image_tag` must be the commit SHA for which the container image has already been built and published to GHCR.

---

## 13. Verify that the application is running

Check containers.

Run locally as `artem`:

```bash
ssh vof-prod-01 'sudo docker ps -a --format "table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}"'
```

Check that the backend is listening on port `4000`:

```bash
ssh vof-prod-01 'sudo ss -ltnp | grep :4000 || true'
```

Check the site:

```bash
curl -I https://victoryoverfat.help
curl -I https://www.victoryoverfat.help
```

Expected result:

- the `vof-web` container is running
- there is a listener on `127.0.0.1:4000`
- the site opens over HTTPS

---

## 14. Re-run the recovery test if needed

The repeat test flow is the same:

1. recreate the VPS
2. update the IP in `~/.ssh/config`
3. temporarily switch `hosts.yml` to bootstrap mode
4. verify DNS
5. run `bootstrap.yml`
6. run `bootstrap_full.yml`
7. restore `hosts.yml` to steady-state mode
8. update the GitHub `production` environment
9. run the deploy workflow
10. perform the final verification

## Ansible CI/CD workflows

This repository uses three GitHub Actions workflows for safe Ansible operations.

### `ansible-lint.yml`

Purpose:
- validate Ansible code in pull requests before merge
- catch common mistakes early

When to run:
- automatically on pull requests that change Ansible-related files
- manually when needed

This workflow does not connect to the server.

### `ansible-drift-check.yml`

Purpose:
- detect configuration drift between the real server and the desired Ansible state
- verify that `site.yml` would not change anything

What it runs:
- `ansible-playbook ansible/playbooks/site.yml --check --diff --limit vof_prod_01_vps`

When to run:
- automatically on a schedule
- manually after emergency server-side changes
- manually after a fresh VPS recovery

Important:
- this workflow must not change production
- a failed run with drift means the server differs from the desired state
- review the uploaded log artifact to see the diff

### `ansible-apply.yml`

Purpose:
- apply the desired Ansible state to the production server

What it runs:
- `ansible-playbook ansible/playbooks/site.yml --limit vof_prod_01_vps`

When to run:
- manually only
- after reviewed changes are merged
- when production should actually be updated

Important:
- this workflow changes the production server
- it should stay manual-only

### Required GitHub environment

These workflows use the `production` environment.

Required secrets:

- `ANSIBLE_VAULT_PASSWORD`
- `ANSIBLE_ADMIN_SSH_KEY`
- `VPS_HOST`
- `VPS_KNOWN_HOSTS`

Notes:

- `VPS_KNOWN_HOSTS` must be updated after every VPS recreation
- `ANSIBLE_ADMIN_SSH_KEY` must contain the private key used by `ansible-admin`
- `ANSIBLE_VAULT_PASSWORD` must match the vault password used by local Ansible

### Recommended operating flow

1. Open a pull request with Ansible changes.
2. Let `ansible-lint.yml` validate the changes.
3. Merge the pull request.
4. Run `ansible-drift-check.yml` to confirm expected drift or clean state.
5. Run `ansible-apply.yml` manually to apply the change.
6. Run `ansible-drift-check.yml` again to confirm `changed=0`.