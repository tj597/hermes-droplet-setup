# Auditing this guide/runbook against the live droplet

Use when the user asks whether the published guide or this skill has drifted from the
actual droplet, or before editing either artifact. The live box is the only source of
truth: memory and the repo both go stale, the droplet does not.

## Three copies drift together — know which one is canonical

| Copy | Path | Role |
|---|---|---|
| Repo clone | `~/hermes-droplet-guide` (origin `tj597/hermes-droplet-setup`) | canonical — edit here |
| Installed skill | `~/.hermes/skills/devops/hermes-droplet-provisioning` | a `cp -R` copy, loads at session start |
| `~/Documents/hermes-droplet-handoff` | old snapshot, not a clone | ignore unless asked |

Order: verify live state → edit the repo clone → `cp -R` into `~/.hermes/skills/devops/` →
`diff -r <repo>/skills/... <installed>` must print nothing (`SKILL-IN-SYNC`) → one commit
per logical change → push after the user has seen the result.

- Never edit the installed skill alone: the next `cp -R` reverts it, and the repo (what
  future sessions and other readers fetch) silently keeps the stale text.
- `cp -R` overwrites same-named files but does **not** delete extras, so a local-only
  `references/*.md` (like this file) survives a reinstall — SKILL.md edits do not.
- The current session never picks up a reinstalled SKILL.md; tell the user to restart Hermes.

## Probe first, edit second

One read-only SSH batch covers most claims (works with public SSH closed — use the tailnet IP):

```bash
ssh -i ~/.ssh/<key> deploy@<TAILNET_IP> 'export PATH="$HOME/.local/bin:$HOME/.hermes/bin:$PATH"; \
  export XDG_RUNTIME_DIR=/run/user/$(id -u); \
  headscale version | head -1; sudo headscale users list; sudo ufw status numbered; \
  systemctl --user list-units "hermes*" --no-legend; grep -oE "^[A-Z_]+" ~/.hermes/webui.env; \
  free -h | grep -i swap; sudo cat /etc/caddy/Caddyfile'
```

The host cannot see the cloud side — get that from the Mac with
`mcp__digitalocean__firewall_list`, then filter `inbound_rules` for the droplet id.

## Claim → probe map (what actually drifts)

| Guide claim | Probe | Edit if different |
|---|---|---|
| Hardcoded tool versions (Headscale deb, MCP package) | `headscale version`; `grep -rn "@digitalocean/mcp"` | replace with a fetch-latest snippet, or update the pin (`@1.0.70` — 1.1.0+ ships malformed networking tools) |
| Firewall end state | DO `firewall_list` **and** `sudo ufw status numbered` | the firewall step plus any "stays closed forever" prose |
| "webui needs X" prerequisites | `grep -oE "^[A-Z_]+" ~/.hermes/webui.env` | move them into the install step; leave the failure appendix as the symptom table |
| Phone client + port | `systemctl --user list-units "hermes*"` and the vendor's current page (web search) | rewrite the phone part wholesale rather than patching words |
| systemd units | same `list-units` call | add/remove unit sections |
| Config file bodies | `cat /etc/caddy/Caddyfile`, headscale `config.yaml` | mirror the exact snippet |

Rules this produced:

- **Two firewall layers disagree by design.** ufw allowing a port does not make it public;
  the DO cloud firewall is the perimeter. Check both before writing "exposed" or "closed".
- **A user-facing client can change under the repo's feet** (Hermex → Hermes Conduit,
  webui :8787 → dashboard :9119). Confirm the current client on the vendor page before
  documenting it; the repo will still describe the old pairing.
- **Human guide and SKILL.md move in lockstep** — same step numbers, same AGENT/HUMAN tags,
  both edited in the same commit. A fix in one only is a new inconsistency.
- Keep a one-line fallback pointer when retiring a client/path (e.g. "Hermex 1.x paired
  with hermes-webui at :8787 — still supported, not the current path"); delete nothing
  readers may still be running.

## Editing the ASCII diagram

A fenced ASCII box is column layout. Inserting or deleting one row mid-box shifts the
column every edge sits at, and replacing a row with a shorter cell breaks the right edge.
Do not line-patch it — rebuild the whole block in python from cell strings with fixed
interior widths (the control-plane diagram: left 27, gutter 15, right 34), assert all
lines are the same length, write it back between the fences, then `sed -n` the block and
look at it. Two wrong diagrams (line in the left box, duplicate row, missing `DO PAT` row)
came from incremental patching before this rule.

## External review pass (OpenCode, read-only)

A second reviewer catches what a self-read misses — but feed it the ground truth up front
or half its findings are noise:

```bash
opencode run --agent plan '<five lenses: shell correctness / guide-skill consistency /
systemd units / security model / factual drift; then the intentional-pattern list>' \
  -f hermes-droplet-setup.md -f skills/devops/hermes-droplet-provisioning/SKILL.md \
  -f skills/devops/hermes-droplet-provisioning/scripts/add-env-secret.sh -f README.md \
  2>&1 | tee ~/.hermes/cache/scratch/opencode-review-$(date +%Y%m%d-%H%M).md
```

- **Pre-declare what is intentional** (placeholder tokens, guide/skill duplication,
  plain `http://` on a tailnet, ufw allowing a port the cloud firewall blocks, example
  usernames). Undeclared, each is reported as a defect.
- **A reviewer can invert the fix direction.** It flagged the SKILL's underscored MCP
  tool names (`key_create`, `firewall_add_rules`) as wrong and the guide's hyphenated
  names as right — the live tool list says the opposite. Accept the finding, then verify
  its direction against the real surface (`tool_search` for tool names, the host for
  behavior) before editing; the fix may land in the other file.
- Triage every finding into accept / reject / verify-against-host, with a stated reason.
  Nothing is silently dropped. Findings that would need droplet changes are notes to the
  user, not repo commits.
- Confirm which model served it: `opencode session export <sid>` → assistant `.model`. A
  silent free-model fallback yields a shallow review that still looks successful.

## Publishing: a cited script must ship

If the guide tells the reader to run a script (password reset, secret writer), the repo
must contain it — a pointer to a local skill's `scripts/` is a 404 for every other reader.
Copy it in and **scrub deployment values first** (`HOST=100.64.0.x`, real usernames):
read them from the environment in the published copy, keep the hardcoded convenience only
in the installed skill. The public-repo leak grep below catches what you forget.

## Verify before committing

```bash
# Scope to the artifacts — a repo-wide grep trips on this file and on the
# documented 100.64.0.x placeholders. Each line must match its stated count.
GUIDE=hermes-droplet-setup.md; SKILL=skills/devops/hermes-droplet-provisioning/SKILL.md
grep -c "@digitalocean/mcp@" "$GUIDE" "$SKILL"        # 1 + 2
grep -n "Hermex" "$GUIDE" "$SKILL"                    # exactly one fallback line in each
grep -nE 'takchung|143\.198\.[0-9]+\.[0-9]+|100\.64\.0\.[0-9]+' \
  "$GUIDE" "$SKILL" README.md                         # EMPTY — no real hosts/domains in a public repo
```

Then read both files end to end. Greps cannot catch broken cross-references — one shipped
("Part 4 disables password auth" pointing at the swap step) that only the full read found.
