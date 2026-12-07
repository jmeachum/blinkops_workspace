# syntax=docker/dockerfile:1
# Forwards Chrome DevTools Protocol (CDP) traffic from the "dev" container to
# Chrome on the host. See "Chrome DevTools MCP" in README.md.
# Base image is pinned by digest. See README.md to update it.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends socat; \
    rm -rf /var/lib/apt/lists/*; \
    find / -xdev -perm /6000 -type f -exec chmod a-s {} +

# Port 9222 is above 1024, so socat runs unprivileged.
USER nobody
EXPOSE 9222
# CDP_TARGET is host:port of Chrome's debugging port, as seen from here.
ENV CDP_TARGET=host.docker.internal:9222
ENTRYPOINT ["/bin/sh", "-c", "exec socat -d TCP-LISTEN:9222,fork,reuseaddr TCP:\"$CDP_TARGET\""]
