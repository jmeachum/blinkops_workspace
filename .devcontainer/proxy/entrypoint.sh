#!/bin/sh
# Runs Squid and reloads it when squid.conf or allowed-domains.txt changes.
# A change that fails "squid -k parse" is logged and ignored, and the
# previous configuration stays in force.
set -eu

CONF=/etc/squid-config/squid.conf
WATCH="/etc/squid-config/squid.conf /etc/squid-config/allowed-domains.txt"

stamp() { cat $WATCH 2>/dev/null | md5sum; }

squid -k parse -f "$CONF"
squid -N -f "$CONF" &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null; wait "$pid"; exit 0' TERM INT

last=$(stamp)
while kill -0 "$pid" 2>/dev/null; do
  sleep 3
  now=$(stamp)
  [ "$now" = "$last" ] && continue
  last=$now
  if squid -k parse -f "$CONF" >/tmp/parse.log 2>&1; then
    echo "proxy: configuration changed, reloading" >&2
    kill -HUP "$pid"
  else
    echo "proxy: new configuration is invalid, keeping the old one:" >&2
    cat /tmp/parse.log >&2
  fi
done
wait "$pid"
