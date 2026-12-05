---
name: hermes-droplet-provisioning
description: "Use when provisioning a Hermes droplet and WebUI."
version: 0.1.0
author: "@tj597, Hermes Agent"
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [hermes, droplet, digitalocean, hermes-webui, hermes-conduit, dashboard, headscale, tailscale, provisioning, runbook]
    related_skills: [hermes-webui-remote-access, hermes-droplet-audit, hermes-agent]
---

# Provisioning a Hermes Droplet

Agent-executable runbook: stand up an always-on Hermes agent on a DigitalOcean droplet,
reachable from a browser and the Hermes Conduit iPhone app over a self-hosted Headscale tailnet.
The agent UI is never exposed publicly. This file is the runbook an agent EXECUTES;
`hermes-droplet-setup.md` is the human-readable companion that explains the why, not just
the how. It is **not** installed beside this file — fetch it when needed.
Maintaining or auditing the pair (drift checks, probe map, review workflow):
`references/guide-drift-audit.md`.

```
web_extract("https://raw.githubusercontent.com/tj597/hermes-droplet-setup/main/hermes-droplet-setup.md")
```

## Install (if you are reading this from GitHub)

You cannot load this skill into your own current session — skills load at session start.
Clone, copy, then have the user restart Hermes:

```bash
git clone https://github.com/tj597/hermes-droplet-setup ~/hermes-droplet-setup
mkdir -p ~/.hermes/skills/devops
cp -R ~/hermes-droplet-setup/skills/devops/hermes-droplet-provisioning ~/.hermes/skills/devops/
```

After the restart, `skill_view(name='hermes-droplet-provisioning')` works and the runbook
below is live. Do not attempt the steps in this file before that restart — the intake and
the AGENT/HUMAN/CHECKPOINT tagging only function when the skill is loaded.

## When to Use

- User asks to host Hermes on a server / VPS / droplet / "always-on box"
- User wants Hermes reachable from a phone or browser without exposing it publicly
- User wants hermes-webui on a remote host that does not exist yet

**Don't use for:** hardening or auditing an existing droplet (that's `hermes-droplet-audit`);
installing the web UI on a host that already exists (`hermes-webui-remote-access`).

## Step Tags — obey these, they are the point of this skill

- **AGENT** — the agent acts, then asserts the result before moving on.
- **HUMAN** — stop and ask the user. Never type a secret yourself, never guess a
  username, never act on a value the user has not confirmed.
- **CHECKPOINT** — end your turn. The next step is physically impossible for this
  session; resume in a new one.

## Prerequisites

Two **different** DigitalOcean credentials — never conflate them (an inference key
401s on the account API and vice versa):

- **Model Access Key** — for the inference API. Created by hand in the DO Control
  Panel. **There is no API to create these** (HUMAN).
- **Personal Access Token** (`dop_v1_…`) — for account management via the DO MCP.

MCP servers (agent installs, then a CHECKPOINT — MCP tools load only at session start,
and there is **no `hermes mcp reload`**):

- `digitalocean` — `npx -y @digitalocean/mcp@1.0.70 --services apps,droplets,accounts,networking`
  (pin `@1.0.70`: MCP 1.1.0+ ships malformed networking tools and silently breaks
  `firewall-*` calls)
- `porkbun` — `npx -y @porkbunllc/mcp-server` (only if DNS is on Porkbun)

Secrets live in `~/.hermes/.env` only. Use `scripts/add-env-secret.sh` — never inline a
`NAME=value` literal in a chat message (secret redaction mangles them and breaks quoting).

## Intake — collect ALL of this before step 1

Asking for these one at a time mid-run is how agents strand a half-built droplet. Get
them up front, then confirm them back in one block:

| Input | Notes |
|---|---|
| `DROPLET_NAME` | e.g. `hermes` |
| `REGION` | DO slug nearest the user, e.g. `tor1` |
| `SIZE` | `s-1vcpu-2gb` recommended; `s-1vcpu-1gb` works **only** with step 5 swap |
| `DOMAIN` / `SUBDOMAIN` | root domain + subdomain for the VPN control server |
| `SSH_KEY_PATH` | path to the user's **public** key locally |
| `WEBUI_PASSWORD` | must be URL-safe: no spaces, quotes, or backslashes |
| Account keys | `DIGITALOCEAN_API_TOKEN`, Model Access Key, Porkbun keys (if used) |

## Procedure

### 1. AGENT — install the MCP servers

```bash
hermes config set mcp_servers.digitalocean.command npx
hermes config set mcp_servers.digitalocean.args '["-y","@digitalocean/mcp@1.0.70","--services","apps,droplets,accounts,networking"]'
hermes config set mcp_servers.digitalocean.enabled true
# Porkbun — ONLY if <DOMAIN> is registered at Porkbun; skip all three lines otherwise.
hermes config set mcp_servers.porkbun.command npx
hermes config set mcp_servers.porkbun.args '["-y","@porkbunllc/mcp-server"]'
hermes config set mcp_servers.porkbun.enabled true
```

Then HUMAN: have the user run `scripts/add-env-secret.sh` for each key over a
`terminal` SSH-style session (`-t` so the hidden `read -s` prompt works). Verify with
`hermes mcp list`. **Completion:** every server you enabled is listed and enabled —
DigitalOcean always; Porkbun only if your DNS is on Porkbun.

### 2. CHECKPOINT — end your turn

MCP tools are discovered only at session start. Tell the user to restart Hermes
(relaunch the desktop app) and **end the turn**. Do not attempt steps 3+ now — the
`mcp__digitalocean__*` tools do not exist yet. Resume in the new session.

### 3. AGENT — create the droplet and its firewall

Verify the MCP is live first (`hermes mcp test digitalocean`), then via MCP tools:

1. `key_create` — upload the user's **public** key.
2. `droplet_create` — image `ubuntu-24-04-x64`, size `SIZE`, region `REGION`, the new key,
   backups **on**.
3. `firewall_create` — inbound **TCP 22 only**, outbound all; attach the droplet.

**Completion:** `droplet_get` returns `active` with a public IPv4. Record `DROPLET_IP`.

The SSH-only firewall is deliberate. Everything else opens only when a service needs it,
and the agent UI port (8787) **stays closed forever**. And once the tailnet is up (step 9b),
TCP 22 comes back *out* — the droplet ends with inbound 80/443 only and no public SSH.

### 4. HUMAN-confirmed — first login and hardening

**Gate: do not guess the SSH user.** fail2ban bans four wrong usernames for an hour on
port 22, and a banned agent cannot reach the box to fix itself. Confirm the user
then SSH as `root` (that is what the key is installed for):

```bash
ssh -i ~/.ssh/<key> root@<DROPLET_IP>
```

On the droplet (AGENT):

```bash
adduser --disabled-password --gecos "" deploy
usermod -aG sudo deploy
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
cp ~/.ssh/authorized_keys /home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys
chmod 600 /home/deploy/.ssh/authorized_keys
echo 'deploy ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-deploy
chmod 440 /etc/sudoers.d/90-deploy
printf 'PermitRootLogin no\nPasswordAuthentication no\nPubkeyAuthentication yes\n' \
  > /etc/ssh/sshd_config.d/99-hardening.conf
systemctl restart ssh
```

**Completion gate — verify BEFORE closing the root session** that `deploy` still gets in:

```bash
ssh -i ~/.ssh/<key> deploy@<DROPLET_IP> 'sudo -n whoami'   # → root
```

If that fails, fix it while you still have the root session. Then install fail2ban and
pin the policy this runbook assumes (`maxretry 4 / bantime 1h` on port 22):

```bash
sudo apt-get -y install fail2ban
sudo tee /etc/fail2ban/jail.local >/dev/null <<'EOF'
[sshd]
maxretry = 4
bantime = 1h
EOF
sudo systemctl enable --now fail2ban
sudo systemctl restart fail2ban
```

**Completion:** `sudo fail2ban-client status sshd` names the jail.

### 5. AGENT — swap (MANDATORY on 1 GB)

`hermes update` runs `npm ci` + `vite build`, pinning ~58% of RAM. On 1 GB without swap
it thrashes 15+ minutes and can leave `node_modules` half-written.

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
sudo sysctl -w vm.swappiness=20 && echo 'vm.swappiness=20' | sudo tee -a /etc/sysctl.conf
```

**Completion:** `free -h` shows a non-zero swap row.

### 6. AGENT — install Hermes on the droplet

```bash
sudo apt-get -y install build-essential git python3 python3-venv
ssh -i ~/.ssh/<key> deploy@<DROPLET_IP> \
  'curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash'
```

`build-essential` matters — the installer needs a compiler and silently defers without it.
The launcher is **not** on the non-interactive SSH PATH; prefix remote commands with
`export PATH="$HOME/.local/bin:$HOME/.hermes/bin:$PATH"`.
**Completion:** `hermes --version` prints a version over SSH.

### 7. AGENT — DNS record

Create an **A** record `<SUBDOMAIN>.<DOMAIN>` → `<DROPLET_IP>` (Porkbun MCP or the API).
**Completion:** `dig +short <SUBDOMAIN>.<DOMAIN>` returns the droplet IP — Caddy's TLS
issuance in step 8 depends on it, so wait for propagation.

### 8. AGENT — Headscale (self-hosted Tailscale) + Caddy

```bash
HS_VER=$(curl -s https://api.github.com/repos/juanfont/headscale/releases/latest | \
  python3 -c 'import json,sys;print(json.load(sys.stdin)["tag_name"].lstrip("v"))')
ssh deploy@<DROPLET_IP> "cd /tmp && \
  wget -q https://github.com/juanfont/headscale/releases/download/v${HS_VER}/headscale_${HS_VER}_linux_amd64.deb && \
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y ./headscale_${HS_VER}_linux_amd64.deb && \
  headscale version | head -1"
```

`/etc/headscale/config.yaml`: `server_url: https://<SUBDOMAIN>.<DOMAIN>`,
`listen_addr: 127.0.0.1:8080`, `metrics_listen_addr: 127.0.0.1:9090`.

`sudo apt-get -y install caddy` and `/etc/caddy/Caddyfile`:

```
<SUBDOMAIN>.<DOMAIN> {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8080
}
```

```bash
sudo systemctl restart headscale caddy && sudo systemctl enable headscale caddy
```

Then, via the DO MCP (`firewall_add_rules`), open inbound **TCP 80 and 443** only.
**Confirm 8787 is NOT in the rules** — that is what keeps the agent private.

Create the Headscale user (AGENT) — note `--user` takes the **numeric** ID, not the name
(the name errors `strconv.ParseUint`):

```bash
sudo headscale users create admin && sudo headscale users list
```

**Completion:** `curl -sI https://<SUBDOMAIN>.<DOMAIN>/health` answers through Caddy.

### 9. HUMAN — join devices to the tailnet

Mint a key on the droplet, then the USER joins each device — the Tailscale GUI login is
theirs to do. The capture below does **not** print, so `printf` it and copy the value:

```bash
KEY=$(sudo headscale preauthkeys create --user <ID> --reusable --expiration 24h | tail -1)
printf '%s\n' "$KEY"
```

On a Linux CLI client, set `KEY=<paste>` in that client's shell before running:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --login-server https://<SUBDOMAIN>.<DOMAIN> \
  --auth-key "$KEY" --hostname <name> --accept-dns=false
```

Order: **laptop first** (first admin node), then the **droplet itself**, then the
**iPhone** — the iOS app needs its own "custom coordination server" flow (step 12).
**Completion:** `tailscale ping` between two nodes succeeds from a client, not the server.
Record the droplet's `TAILNET_IP`.

### 9b. AGENT — close public SSH, switch management to the tailnet

```bash
ssh deploy@<DROPLET_IP> 'sudo ufw default deny incoming && \
  sudo ufw allow in on tailscale0 && sudo ufw allow 80,443/tcp && \
  sudo ufw allow 443/udp && sudo ufw allow 41641/udp && sudo ufw allow 8787/tcp && \
  sudo ufw enable && sudo ufw status numbered'
```

Completion gates, in this order:

1. From the laptop: `ssh deploy@<TAILNET_IP> 'echo tailnet-ssh-ok'` → `tailnet-ssh-ok`.
   If it fails, **STOP** — fix the tailnet before touching the cloud firewall, or the
   box becomes unreachable to fix.
2. Via the DO MCP (`firewall_remove_rules`), remove the inbound TCP 22 rule. Keep
   80/443 only; confirm 8787 is NOT present (`firewall_get` shows inbound = 80/443).
3. All later steps SSH to `deploy@<TAILNET_IP>` instead of the public IP.

### 10. AGENT — install hermes-webui

The web UI is a separate third-party project driving the agent already installed here.

```bash
git clone https://github.com/nesquena/hermes-webui.git ~/hermes-webui
cd ~/hermes-webui && python3 bootstrap.py 8787 --host 0.0.0.0 --no-browser --skip-agent-install
```

Before first start, install the store-python deps — their absence is the Pitfalls
crash loop below, and doing it upfront is cheaper:

```bash
sudo apt-get -y install python3.12-venv
UV=$(ls -1d ~/.hermes/tools/uv-*/uv | head -1)
PY=$(ls -1d ~/.hermes/tools/python-3.14*/bin/python3 | tail -1)
"$UV" pip install --system --python "$PY" pyyaml cryptography mcp
```

Write `~/.hermes/webui.env` (chmod 600): `HERMES_WEBUI_HOST=0.0.0.0`,
`HERMES_WEBUI_PORT=8787`, `HERMES_WEBUI_PASSWORD=<from intake>`,
`HERMES_WEBUI_AGENT_CACHE_MAX=2`, and `HERMES_WEBUI_PYTHON=<the literal $PY path>` —
spelled ending in exactly `python3` (`python3.14` or a symlink alias re-execs under `-I`,
losing `PYTHONPATH` → the `ModuleNotFoundError: No module named 'api'` loop). The path
must be literal: it is a systemd `EnvironmentFile`, which does not expand `$PY`.

The cache cap is the dominant memory lever — default is **25** warm agents, each pinning
a full transcript; on 1 GB set it to **2**.

Systemd user unit `~/.config/systemd/user/hermes-webui.service` — **`--foreground` is
mandatory** (without it `bootstrap.py` detaches a child and exits; systemd sees its PID
die, respawns into a port held by the orphan, and loops forever):

```ini
[Unit]
Description=Hermes Web UI
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=%h/hermes-webui
EnvironmentFile=%h/.hermes/webui.env
Environment=HOME=%h
Environment=PATH=%h/.local/bin:%h/.hermes/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=/bin/bash %h/hermes-webui/start.sh --foreground
Restart=on-failure
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
```

```bash
# bootstrap.py's first run detached a server on 8787; kill it or the unit loops on the port
PID=$(sudo ss -tlnp | grep ':8787' | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2)
[ -n "$PID" ] && sudo kill "$PID"

export XDG_RUNTIME_DIR=/run/user/$(id -u)
systemctl --user daemon-reload && systemctl --user enable --now hermes-webui.service
sudo loginctl enable-linger deploy   # REQUIRED — else it dies at logout, never starts at boot
```

Over SSH, `export XDG_RUNTIME_DIR=/run/user/$(id -u)` first or `systemctl --user` fails
with "Failed to connect to user scope bus".

**Completion:** `curl http://127.0.0.1:8787/health` → `"status":"ok"`.

### 11. AGENT — wire the inference credential (droplet gets ONLY this key)

HUMAN enters the Model Access Key via `scripts/add-env-secret.sh` into the droplet's
`~/.hermes/.env` as `HERMES_CUSTOM_INFERENCE_DO_AI_RUN_API_KEY`. Do **not** copy the DO
PAT or Porkbun keys to the droplet — it is the exposed box and gets the least privilege.

Then AGENT — **set `key_env` on BOTH the `model` and the provider entry.** Omitting it on
the provider yields a silent 401 with `Authorization: Bearer no-key-required`, which
looks like a bad key when the key is fine:

```bash
export PATH="$HOME/.local/bin:$HOME/.hermes/bin:$PATH"
MODEL=deepseek-v4.1-flash
hermes config set model.provider inference-do-ai-run
hermes config set model.default "$MODEL"
hermes config set model.base_url https://inference.do-ai.run/v1
hermes config set model.api_mode chat_completions
hermes config set model.key_env HERMES_CUSTOM_INFERENCE_DO_AI_RUN_API_KEY
hermes config set providers.inference-do-ai-run.name Inference.do-ai.run
hermes config set providers.inference-do-ai-run.base_url https://inference.do-ai.run/v1
hermes config set providers.inference-do-ai-run.model "$MODEL"
hermes config set providers.inference-do-ai-run.discover_models true
hermes config set providers.inference-do-ai-run.key_env HERMES_CUSTOM_INFERENCE_DO_AI_RUN_API_KEY
```

**Model-specific trap:** DO's `deepseek-v4.1-flash` rejects the default
`agent.reasoning_effort` value `medium` with HTTP 400 (valid: `low high xhigh max`).
Set `hermes config set agent.reasoning_effort high` for that model.

### 12. AGENT + HUMAN — hook up the phone (Hermes Conduit)

The phone client is **Hermes Conduit** (App Store id 6790977764, `https://hermesconduit.app`,
MIT, independent — not affiliated with Nous Research or Apple) and it signs in to the
**built-in Hermes dashboard** (`hermes dashboard`, port 9119) — **not hermes-webui**.
Keep the webui from step 10 for browser use. Requires Hermes Agent ≥ 0.22.3.

AGENT — dashboard config (never hand-edit `config.yaml`):

```bash
hermes config set dashboard.public_url http://<TAILNET_IP>:9119   # EXACTLY what the phone types
hermes config set dashboard.basic_auth.username <username>
hermes config set dashboard.basic_auth.secret <32+ random bytes>
hermes plugins install kaishi00/hermes-conduit-notifier --enable   # encrypted push notifications
```

AGENT — systemd user unit `~/.config/systemd/user/hermes-dashboard.service` (the
absolute `ExecStart` path matters — a non-interactive SSH login has no `~/.local/bin`
on PATH):

```ini
[Unit]
Description=Hermes dashboard (phone access)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
Environment=HOME=%h
Environment=PATH=%h/.local/bin:%h/.hermes/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=%h/.local/bin/hermes dashboard --no-open --host <TAILNET_IP> --port 9119
Restart=on-failure
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
```

```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u)
systemctl --user daemon-reload
systemctl --user enable hermes-dashboard.service    # enable, NOT --now: no auth provider yet
```

The unit refuses a non-loopback bind without a working auth provider, so `--now` before
the password hash exists would crash-loop; the password step's restart starts it.

HUMAN — the password. Run this **after the unit exists** (the script restarts the unit;
with no unit present it would start a tmux copy that races the unit for port 9119).
It is stored only as a `scrypt$n$r$p$salt$dk` hash: copy
`scripts/reset-dashboard-password.py` (shipped in this skill) to the host and run it
over `ssh -t` with `DASHBOARD_HOST=<TAILNET_IP> DASHBOARD_USER=<username>` in the
environment — the user types the password into the hidden prompt, the script writes
`dashboard.basic_auth.password_hash` via `hermes config set`, restarts the dashboard,
and proves itself with a real login POST. Never type or accept a password in chat.

**Completion:** poll the binding address — don't sleep a fixed 6s, startup takes ~10s —
`curl -s http://<TAILNET_IP>:9119/api/status` → JSON with `"auth_required": true` and
`"auth_providers": ["basic"]` (`127.0.0.1:9119` refuses: the service is not listening there).

HUMAN — the phone. Install **Tailscale** and **Hermes Conduit** from the App Store.
Join the tailnet (custom coordination server = `https://<SUBDOMAIN>.<DOMAIN>`, after
step 9 so Headscale is live; confirm the phone in `sudo headscale nodes list`). Then in
Conduit sign in with `http://<TAILNET_IP>:9119` + username + password. Plain `http://`
is correct on the tailnet (`https://` against the plain-HTTP 9119 listener fails with
`SSL: WRONG_VERSION_NUMBER`); `dashboard.public_url` must match the typed address
scheme + host exactly or the dashboard answers `400 Invalid Host header`.

If Conduit says "…isn't a Hermes dashboard", that error fires **before** credentials
are checked and also covers transport failures: `tailscale status` on the host (is the
phone's node online?) → open `http://<TAILNET_IP>:9119/api/status` in iPhone Safari →
only then suspect the address or the app. Never reset the password in response to it.

*(Hermex 1.x paired directly with hermes-webui at `http://<TAILNET_IP>:8787` — still
supported by that project, but Conduit + the dashboard is the current path.)*

## Pitfalls

- **Never hand-edit `config.yaml`** — use `hermes config set`; a stray indent corrupts the
  file and breaks the live agent.
- **Never inline `NAME=value` secrets in chat** — redaction replaces the value with `***`,
  producing an unbalanced quote that fails under `set -e`.
- **Never pipe a long remote command through `tail`** — it buffers until exit, so you get
  zero visibility and cannot tell a slow job from a hung one. Detach and tail a log file:
  `ssh host 'setsid nohup bash -c "exec <cmd>" > /tmp/run.log 2>&1 < /dev/null &'`.
- **Never wrap a multi-stage installer in `timeout`** — you kill a working step. On macOS,
  `timeout` is not even present.
- **`pkill -f "server.py"` over SSH kills your own shell** (it matches the remote `bash -c`
  command line, exit 255). Kill by port:
  `PID=$(sudo ss -tlnp | grep ':8787' | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2); kill "$PID"`.
- **Port 8787 refusing instantly (RST) with the unit `active` and `NRestarts` climbing** —
  `bootstrap.py` silently fell back to a `.venv` with no pip; the ~6s restart cycle is
  slower than systemd's start-limit window, so it loops silently. Fix by installing
  `pyyaml` + `cryptography` into the store python and pointing `HERMES_WEBUI_PYTHON` at
  `~/.hermes/tools/python-3.14*/bin/python3` (spelled exactly `python3`). Full detail in
  `hermes-webui-remote-access`. Step 10 installs these upfront, so a fresh build skips
  this; it can still **recur after every `hermes update`** that re-extracts
  `~/.hermes/tools/` — re-run the install if it does.

## Verification

Whatever the agent claims is unverified until this passes:

- `curl http://127.0.0.1:8787/health` on the droplet → `"status":"ok"`
- `curl http://<TAILNET_IP>:8787/health` **from a client** → 200
- `curl -o /dev/null -w '%{http_code}' http://<TAILNET_IP>:8787/` → 302 to `/login` (auth enforced)
- `systemctl --user is-active hermes-webui` → `active`; `loginctl show-user deploy | grep Linger` → `yes`
- Dashboard from a client over the tailnet: `curl -s http://<TAILNET_IP>:9119/api/status` →
  JSON with `"auth_required": true` and `"auth_providers": ["basic"]`
- Real dashboard login POST (the only credential proof):
  `curl -o /dev/null -w '%{http_code}' -X POST http://<TAILNET_IP>:9119/auth/password-login -H 'Content-Type: application/json' -d '{"provider":"basic","username":"<user>","password":"<pw>","next":""}'`
  → 200 (401 = bad credentials; 422 = missing `provider` field). This puts the password
  in shell history — the reset script already proves the login, so only run it if the
  hash was set another way.
- Management path: `ssh deploy@<TAILNET_IP> 'echo tailnet-ssh-ok'` → `tailnet-ssh-ok`
  (public SSH is closed after step 9b)
- **An actual agent turn:** `hermes -z "what host are you on and which model?"` → a real
  answer. An up WebUI with no credentials replies "not connected to any AI provider yet";
  `/health` alone proves nothing.
