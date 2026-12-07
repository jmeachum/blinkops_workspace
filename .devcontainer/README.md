# Secure Python devcontainer

Python 3.13, uv and Claude Code (CLI and VS Code extension) in a hardened container.

## Use

In VS Code, run **Dev Containers: Reopen in Container**, then sign in to Claude.
Install packages with `uv add`, `uv sync` or `pip install`. They go into
`/home/vscode/.venv`. `apt-get` does not work at runtime, so add system packages
to the `Dockerfile` and rebuild.

## What is hardened

| Control | Setting |
|---|---|
| Non-root user, no `sudo` | `vscode` (UID 1000) |
| No Linux capabilities | `--cap-drop=ALL` |
| No privilege escalation | `no-new-privileges`, setuid/setgid bits removed |
| Syscall filtering | Docker's default seccomp profile |
| Read-only root filesystem | writable: `/workspace`, `/home/vscode`, `/tmp` |
| Resource limits | 4 CPUs, 8 GB memory, 2048 processes, 2 GB `/tmp` |
| No Docker socket or host home mounts | only the project folder is shared |
| Container config is read-only inside | `/workspace/.devcontainer` |
| Host-run config is read-only inside | `.git/config`, `.git/hooks`, `.githooks/`, `.claude/` (except `skills/`), `.vscode/`, `.mcp.json` |
| Pinned base images | by digest |
| Verified Claude Code package | apt signing key fingerprint checked at build |
| Claude Code policy | bypass-permissions mode disabled, common secret files denied |
| Egress allowlist | internal-only network, outbound HTTP(S) only via the `proxy` service (plus CDP to host Chrome via `cdp-relay`, see below) |

## Network egress

The `dev` container is on a Docker network with no route out. Its only path to
the internet is a Squid proxy (the `proxy` service in `docker-compose.yml`),
which allows only the domains listed in
[`proxy/allowed-domains.txt`](proxy/allowed-domains.txt), on ports 80 and 443.
`HTTP_PROXY` and `HTTPS_PROXY` are set in the container, so pip, uv, git,
curl and Claude Code use the proxy automatically. Requests to private,
loopback and link-local addresses are refused even for allowed domains.

**To allow a new domain**, edit `proxy/allowed-domains.txt` on the host. The
file is read-only inside the container. Put one domain per line, with a
leading dot to include subdomains (`.example.com`). The proxy reloads within
about 3 seconds, so no rebuild is needed.

**To see what was blocked**, run this on the host and look for `TCP_DENIED`:

```sh
docker ps --filter name=proxy --format '{{.Names}}'   # find the container
docker logs -f <proxy-container-name>
```

## Chrome DevTools MCP

`.mcp.json` defines a `chrome-devtools` MCP server
([chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp))
that drives a Chrome window on your Mac over the Chrome DevTools Protocol (CDP).

How the connection works:

```
dev ──► cdp-relay 172.29.92.10:9222 ──► host.docker.internal:9222 ──► Chrome on the Mac
```

- `cdp-relay` is a socat sidecar on the `internal` network, with a fixed IP.
  It is also on the `egress` network, so it can reach the host.
- The fixed IP is needed because Chrome rejects CDP requests whose `Host`
  header is a name other than `localhost`, but accepts an IP address.
  `CHROME_CDP_URL` in `docker-compose.yml` passes that IP to `.mcp.json`.
- The server is installed in the image from the lockfile in
  [`chrome-devtools-mcp/`](chrome-devtools-mcp/), and started by
  [`chrome-devtools-mcp/launch.sh`](chrome-devtools-mcp/launch.sh). On the
  host, the same script runs the same version with `npx` and connects to
  `http://127.0.0.1:9222`.
- Usage statistics, CrUX lookups and `file:` navigations are turned off in
  `.mcp.json`.
- To upgrade, change the version in `chrome-devtools-mcp/package.json` and
  `launch.sh`, run `npm install --package-lock-only --ignore-scripts` in that
  folder, then rebuild.

**Start Chrome on the Mac** with a debugging port and a separate profile.
Chrome 136 and later ignore `--remote-debugging-port` when it uses your
default profile:

```sh
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/.chrome-cdp-profile" \
  --no-first-run --no-default-browser-check
```

- This starts a second Chrome instance alongside your normal one.
- Check that the port is open with `curl -s http://127.0.0.1:9222/json/version`.
- Quit that Chrome window when you are done.
- Then, in the container, run `/mcp` in Claude Code to check that
  `chrome-devtools` is connected.

**Limits:**

- While this Chrome is running, code in the container can make it open any URL
  with your Mac's network access, bypassing the egress allowlist. It can also
  read whatever is in that profile.
- Use the dedicated profile only. Do not sign in to accounts you would not
  hand to the container.

## Git hooks

A pre-commit hook in [`.githooks/pre-commit`](../.githooks/pre-commit) scans
the repository with [AgentShield](https://github.com/affaan-m/agentshield),
which checks agent configuration (`.claude/`, `CLAUDE.md`, MCP configs) for
secrets, broad permissions and risky hooks.

- AgentShield and all its dependencies are pinned, with integrity hashes, by
  the lockfile in [`agentshield/`](agentshield/). To upgrade, change the
  version in `agentshield/package.json`, run
  `npm install --package-lock-only --ignore-scripts` in that folder, then
  rebuild the container.
- It works inside the devcontainer and on a plain local clone:
  - **In the devcontainer**, AgentShield is installed in the image and runs
    offline.
  - **On a local machine**, the hook installs it from the lockfile with
    `npm ci` into `~/.cache/agentshield-hook/`, outside the repository. This
    needs Node.js 20 or later and happens once per lockfile version.
- The hook runs AgentShield by its full path, so another program named
  `agentshield` on your `PATH` cannot stand in for it.
- A commit is blocked when AgentShield finds a critical issue, fails to run,
  or cannot be installed. Other findings are shown but do not block.
- Bypass it once with `git commit --no-verify`.
- It is enabled per clone with `git config core.hooksPath .githooks`. Run
  that once after cloning.

## Limits

- **Allowed domains can still receive data.** The proxy filters by host name
  and does not decrypt HTTPS. Code in the container can send anything it can
  read, including the project and your Claude login, to any allowed domain
  (for example, a gist or repository on `github.com`). Keep the list short.
- **Only HTTP(S) leaves the container.** SSH (`git@github.com:`), other ports
  and raw TCP/UDP do not work. Use HTTPS remotes for git.
- **Git config and hooks are read-only in the container.** Git on the host
  runs commands named in `.git/config` (such as `core.fsmonitor`) and in
  hooks, so `.git/config`, `.git/hooks` and `.githooks/` are mounted
  read-only. Commits and fetches work inside the container. Run commands that
  write git config (`git config`, `git remote add`, `git push -u`) on the
  host, then restart the container to see the change. The project must be a
  git repository, or the container will not start.
- **Agent and editor config is read-only in the container.** Claude Code on
  the host runs hooks from `.claude/settings*.json` and servers from
  `.mcp.json`, and VS Code reads `.vscode/`, so these are mounted read-only.
  Edit them on the host. `.claude/skills/` stays writable. Claude Code in the
  container cannot save "always allow" rules to `.claude/settings.local.json`;
  put them in user settings instead.
- **The pre-commit hook does not load the project.** It runs Ruff with
  `uvx --no-config --isolated`, not `uv run`, because `pyproject.toml` and
  `uv.lock` are writable here and `uv run` would build the project on the
  host. Keep `ruff_version` in the hook in step with `uv.lock`.
- **The rest of the project folder is writable.** Review changes to other
  files that your host may run, such as `.claude/skills/`, `pyproject.toml`,
  `Makefile` and scripts, before running them on the host.
- **`/home/vscode` persists and is writable.** Something planted there survives
  a rebuild. To reset it, remove the containers, then delete the
  `*_devcontainer_home` volume. This also signs you out of Claude.
- **Claude deny rules are guardrails, not isolation.** They do not stop a script
  from reading those files. Do not keep real secrets in the project.
- **A devcontainer is not a boundary against hostile code** while VS Code is
  attached. Use a separate VM for code you do not trust.

## Host settings

VS Code can share host credentials with containers, which would let code in
the container use your GitHub login. To prevent this, add these to your
**user** `settings.json` on the host:

```json
"dev.containers.copyGitConfig": false,
"dev.containers.gitCredentialHelperConfigLocation": "none"
```

Your global git identity is then not copied in. Set it for this repository
on the host, so commits made inside the container have an author:

```sh
git config user.name "Your Name"
git config user.email "you@example.com"
```

VS Code also forwards your SSH agent. `devcontainer.json` blanks
`SSH_AUTH_SOCK`, but a process could still find the forwarded socket. To prevent
forwarding, start VS Code from a shell without the agent, after quitting any
running VS Code:

```sh
env -u SSH_AUTH_SOCK code .
```

## Updating

- **Base images:** get the new digest with
  `docker buildx imagetools inspect python:3.13-slim-trixie`, then edit the
  `Dockerfile`. Do the same for `ghcr.io/astral-sh/uv:<version>`, and for
  `debian:trixie-slim` in `proxy/Dockerfile` and `cdp-relay/Dockerfile`.
- **Claude Code CLI:** auto-update is off. It comes from the `stable` apt channel
  at build time. To update it, run this on the host, then **Rebuild Container**:

  ```sh
  docker compose -f .devcontainer/docker-compose.yml \
    -f .devcontainer/docker-compose.build.yml build --no-cache dev
  ```

  The dev image is built by `initializeCommand`, not by Dev Containers, so
  **Rebuild Container Without Cache** does not rebuild it from scratch. This
  works around Docker Compose's bake builder refusing the Dockerfile that Dev
  Containers generates outside the build context.
- **Extensions:** VS Code installs the latest versions. They are not pinned.
