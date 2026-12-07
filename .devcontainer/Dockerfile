# syntax=docker/dockerfile:1
# Base images are pinned by digest. See README.md to update them.
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM python:3.13-slim-trixie@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50

# Public fingerprint of Anthropic's release signing key.
ARG CLAUDE_SIGNING_FPR=31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE

# The build fails if the apt key is not Anthropic's published signing key.
# The last step strips setuid/setgid bits, which nothing needs at runtime.
COPY agentshield/package.json agentshield/package-lock.json /opt/agentshield/
COPY chrome-devtools-mcp/package.json chrome-devtools-mcp/package-lock.json /opt/chrome-devtools-mcp/

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl git gnupg less procps; \
    install -d -m 0755 /etc/apt/keyrings; \
    curl -fsSL https://downloads.claude.ai/keys/claude-code.asc -o /etc/apt/keyrings/claude-code.asc; \
    actual="$(gpg --show-keys --with-colons /etc/apt/keyrings/claude-code.asc | awk -F: '$1=="fpr"{print $10; exit}')"; \
    test "$actual" = "$CLAUDE_SIGNING_FPR"; \
    echo "deb [signed-by=/etc/apt/keyrings/claude-code.asc] https://downloads.claude.ai/claude-code/apt/stable stable main" \
      > /etc/apt/sources.list.d/claude-code.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends claude-code; \
    # AgentShield for the git pre-commit hook, installed from the lockfile in
    # agentshield/ so every dependency is pinned and hash-checked. npm is only
    # needed to install it, so it is removed afterwards. The scan runs offline.
    apt-get install -y --no-install-recommends nodejs npm; \
    npm ci --prefix /opt/agentshield --omit=dev --ignore-scripts --no-audit --no-fund; \
    ln -s /opt/agentshield/node_modules/.bin/agentshield /usr/local/bin/agentshield; \
    # chrome-devtools-mcp for .mcp.json, pinned the same way. It connects to
    # Chrome on the host through the cdp-relay service; see README.md.
    npm ci --prefix /opt/chrome-devtools-mcp --omit=dev --ignore-scripts --no-audit --no-fund; \
    ln -s /opt/chrome-devtools-mcp/node_modules/.bin/chrome-devtools-mcp /usr/local/bin/chrome-devtools-mcp; \
    apt-get purge -y --auto-remove npm; \
    rm -rf /root/.npm; \
    rm -rf /var/lib/apt/lists/*; \
    find / -xdev -perm /6000 -type f -exec chmod a-s {} +

COPY --from=uv /uv /uvx /usr/local/bin/

# 755, not 644: a directory needs the execute bit for non-root users
# to open the files inside it.
RUN mkdir -p /etc/claude-code \
    && chmod 755 /etc/claude-code

# Root-owned policy that user and project settings cannot override.
COPY --chmod=0644 claude-managed-settings.json /etc/claude-code/managed-settings.json

RUN groupadd --gid 1000 vscode \
 && useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash vscode \
 && install -d -o vscode -g vscode /home/vscode/.claude /workspace

ENV VIRTUAL_ENV=/home/vscode/.venv \
    UV_PROJECT_ENVIRONMENT=/home/vscode/.venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PIP_REQUIRE_VIRTUALENV=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CLAUDE_CONFIG_DIR=/home/vscode/.claude \
    DISABLE_AUTOUPDATER=1 \
    PATH=/home/vscode/.venv/bin:$PATH

# Login shells reset PATH in /etc/profile, so put the venv back in front.
RUN echo 'export PATH="/home/vscode/.venv/bin:$PATH"' > /etc/profile.d/venv.sh

USER vscode
RUN uv venv --seed /home/vscode/.venv
WORKDIR /workspace
