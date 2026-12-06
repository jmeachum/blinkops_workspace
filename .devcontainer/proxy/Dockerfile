# syntax=docker/dockerfile:1
# Base image is pinned by digest. See README.md to update it.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends squid-openssl; \
    rm -rf /var/lib/apt/lists/*; \
    find / -xdev -perm /6000 -type f -exec chmod a-s {} +

COPY --chmod=0755 entrypoint.sh /usr/local/bin/proxy-entrypoint

# Squid runs as the unprivileged "proxy" user and never needs root.
USER proxy
EXPOSE 3128
ENTRYPOINT ["/usr/local/bin/proxy-entrypoint"]
