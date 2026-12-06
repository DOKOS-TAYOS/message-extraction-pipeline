#!/usr/bin/env bash
# Exercise the shipped Caddyfile with a synthetic upstream and locally trusted TLS.
set -euo pipefail

caddy_image=${1:?Supply the Caddy image}
app_image=${2:?Supply the Python application image}
tmp=$(mktemp -d)
prefix="message-caddy-smoke-${GITHUB_RUN_ID:-$$}-${GITHUB_RUN_ATTEMPT:-1}"
network="$prefix-net"
upstream="$prefix-app"
proxy="$prefix-proxy"

cleanup() {
  docker rm -f "$proxy" "$upstream" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT

# Automatic HTTPS uses a local CA for localhost; no public certificate is requested.
cp Caddyfile "$tmp/Caddyfile"
docker network create "$network" >/dev/null
docker run -d --name "$upstream" --network "$network" --network-alias app \
  --entrypoint python "$app_image" -c '
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"proxy-ok")

    def do_POST(self):
        self.connection.settimeout(5)
        length = int(self.headers.get("Content-Length", "0"))
        data = self.rfile.read(length)
        if len(data) != length:
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"post-ok")

ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
' >/dev/null
docker run -d --name "$proxy" --network "$network" \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,nodev --tmpfs /data --tmpfs /config \
  --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges:true \
  --env DOMAIN=localhost --publish 127.0.0.1::443 \
  --mount "type=bind,source=$tmp/Caddyfile,target=/etc/caddy/Caddyfile,readonly" \
  "$caddy_image" >/dev/null

port=$(docker port "$proxy" 443/tcp | cut -d: -f2)
url="https://localhost:$port"
ready=0
for _ in $(seq 1 30); do
  if docker cp "$proxy:/data/caddy/pki/authorities/local/root.crt" "$tmp/root.crt" 2>/dev/null \
      && curl --silent --fail --max-time 3 --cacert "$tmp/root.crt" \
          -D "$tmp/headers" "$url/health" -o "$tmp/response"; then
    ready=1
    break
  fi
  sleep 1
done
if [[ "$ready" != 1 ]]; then
  docker logs "$proxy" >&2
  docker logs "$upstream" >&2
  exit 1
fi
test "$(cat "$tmp/response")" = proxy-ok
grep -iq '^strict-transport-security: max-age=31536000' "$tmp/headers"
test "$(curl --silent --show-error --fail --max-time 10 --cacert "$tmp/root.crt" \
    --data-binary 'synthetic' "$url/ingest")" = post-ok
dd if=/dev/zero of="$tmp/oversized" bs=1048576 count=2 status=none
status=$(curl --silent --show-error --max-time 15 --cacert "$tmp/root.crt" \
    --data-binary "@$tmp/oversized" -o "$tmp/rejected" -w '%{http_code}' "$url/ingest")
test "$status" = 413
echo "Caddy HTTPS, HSTS, reverse proxy, POST and oversized-request checks passed."
