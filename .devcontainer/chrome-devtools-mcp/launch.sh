#!/bin/sh
# Starts chrome-devtools-mcp for .mcp.json, inside the devcontainer or on the host.
#   devcontainer: the copy installed in the image from package-lock.json.
#   host:         the same version, fetched by npx (needs Node.js 20.19+).
# Keep VERSION in step with package.json. Arguments are passed through.
set -eu
VERSION=1.15.0
if [ -x /usr/local/bin/chrome-devtools-mcp ]; then
  exec /usr/local/bin/chrome-devtools-mcp "$@"
fi
exec npx --yes "chrome-devtools-mcp@$VERSION" "$@"
