#!/usr/bin/env python3
"""Reset the Hermes dashboard username/password (basic auth).

Prompts for a new password (hidden, twice), stores only its scrypt hash in
config.yaml via `hermes config set`, restarts the dashboard, and verifies a
real login before reporting success.

Nothing secret is printed. Run it on the droplet as the deploy user over an
interactive SSH session (`ssh -t` — getpass needs a TTY):

    DASHBOARD_HOST=<TAILNET_IP> DASHBOARD_USER=<username> python3 reset-dashboard-password.py

DASHBOARD_HOST is the address the dashboard binds (the tailnet IP used in the
hermes-dashboard.service ExecStart); DASHBOARD_USER is the existing
dashboard.basic_auth.username.
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERMES_HOME = os.path.expanduser("~/.hermes")
CONFIG = os.path.join(HERMES_HOME, "config.yaml")
HOST = os.environ.get("DASHBOARD_HOST", "").strip()
PORT = "9119"
SESSION = "dash"
USERNAME = os.environ.get("DASHBOARD_USER", "").strip()

if not HOST or not USERNAME:
    raise SystemExit(
        "Set DASHBOARD_HOST (the dashboard's bind address, e.g. the tailnet IP) "
        "and DASHBOARD_USER (the dashboard basic-auth username) in the environment."
    )

# scrypt parameters must match plugins/dashboard_auth/basic/__init__.py
N, R, P, DKLEN, SALT_BYTES = 2**14, 8, 1, 32, 16


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=N, r=R, p=P, dklen=DKLEN, maxmem=0
    )
    return "scrypt${}${}${}${}${}".format(
        N, R, P, base64.b64encode(salt).decode(), base64.b64encode(dk).decode()
    )


def base_env() -> dict:
    """PATH with the Hermes launchers, plus XDG_RUNTIME_DIR for `systemctl --user`."""
    env = dict(os.environ)
    env["PATH"] = (
        f"{os.path.expanduser('~/.local/bin')}:{os.path.expanduser('~/.hermes/bin')}:"
        + env.get("PATH", "")
    )
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return env


def hermes(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["hermes", *args], capture_output=True, text=True, env=base_env()
    )


def read_password() -> str:
    while True:
        first = getpass.getpass("New dashboard password: ")
        if not first:
            print("  Password cannot be empty.")
            continue
        if any(ch.isspace() for ch in first):
            print("  No spaces — disable them so nothing trims the value.")
            continue
        if len(first) < 12:
            print("  Use at least 12 characters.")
            continue
        second = getpass.getpass("Repeat it: ")
        if first != second:
            print("  They don't match, try again.")
            continue
        return first


def status_url() -> str:
    return f"http://{HOST}:{PORT}/api/status"


def wait_for_dashboard(timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(status_url(), timeout=5) as resp:
                return json.loads(resp.read().decode())
        except Exception as exc:  # noqa: BLE001 - any failure just means "not yet"
            last = f"{type(exc).__name__}: {exc}"
            time.sleep(2)
    raise SystemExit(
        f"Dashboard did not answer at {status_url()} within {timeout:.0f}s ({last})"
    )


def restart_dashboard() -> None:
    """Restart via the systemd unit when present, else the legacy tmux session."""
    env = base_env()
    run = subprocess.run(
        ["systemctl", "--user", "restart", "hermes-dashboard.service"],
        capture_output=True,
        text=True,
        env=env,
    )
    if run.returncode == 0:
        return
    subprocess.run(["tmux", "kill-session", "-t", SESSION], capture_output=True)
    time.sleep(1)
    # tmux runs with the login shell's PATH; use the resolved absolute binary.
    hermes_bin = shutil.which("hermes", path=env["PATH"]) or os.path.expanduser(
        "~/.local/bin/hermes"
    )
    cmd = f"{hermes_bin} dashboard --no-open --host {HOST} --port {PORT}"
    subprocess.run(["tmux", "new-session", "-d", "-s", SESSION, cmd], check=True)


def verify_login(password: str) -> tuple[bool, str]:
    payload = json.dumps(
        {"provider": "basic", "username": USERNAME, "password": password}
    ).encode()
    req = urllib.request.Request(
        f"http://{HOST}:{PORT}/auth/password-login",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode()
            ok = resp.status == 200 and json.loads(body).get("ok") is True
            return ok, f"HTTP {resp.status} {body[:120]}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code} {exc.read().decode()[:120]}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def main() -> int:
    if not os.path.isfile(CONFIG):
        raise SystemExit(
            f"No config at {CONFIG} — run this on the Hermes host as deploy."
        )

    print(f"Dashboard: http://{HOST}:{PORT}")
    print(f"Username:  {USERNAME}  (unchanged)")
    password = read_password()

    backup = f"{CONFIG}.bak.{time.strftime('%Y%m%dT%H%M%SZ')}"
    subprocess.run(["cp", "-p", CONFIG, backup], check=True)
    print(f"Backed up config to {os.path.basename(backup)}")

    hashed = hash_password(password)
    result = hermes("config", "set", "dashboard.basic_auth.password_hash", hashed)
    if result.returncode != 0:
        print(result.stdout.strip())
        print(result.stderr.strip())
        raise SystemExit("hermes config set failed — config left as it was.")

    # Confirm the YAML still parses and holds the new hash, without printing it.
    try:
        import yaml

        cfg = yaml.safe_load(open(CONFIG)) or {}
        stored = ((cfg.get("dashboard") or {}).get("basic_auth") or {}).get(
            "password_hash"
        )
        if stored != hashed:
            subprocess.run(["cp", "-p", backup, CONFIG], check=True)
            raise SystemExit("Hash did not land in config.yaml — restored the backup.")
    except ImportError:
        print("  (pyyaml missing here; skipping the re-parse check)")

    print("Restarting the dashboard…")
    restart_dashboard()
    status = wait_for_dashboard()
    print(
        f"  responding: version {status.get('version')}, "
        f"auth_required={status.get('auth_required')}"
    )

    ok, detail = verify_login(password)
    if ok:
        print("\nDone. Sign in with the password you just set.")
        print(f"  server:   http://{HOST}:{PORT}")
        print(f"  username: {USERNAME}")
        return 0

    print(f"\nPassword stored but the login check failed: {detail}")
    print(f"Restore the previous hash with: cp -p {backup} {CONFIG}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
