# Connect Relay across two machines

Run the [Oil service](../) behind one Caddy process on the server.
A browser visits that HTTPS address directly. The Linux desktop connects
to a second Caddy process on its own loopback interface. That process
forwards API calls and WebSocket upgrades to the same HTTPS address.

```text
Browser ─────────────────────── HTTPS + WSS ─┐
                                              ├─ Caddy ─ loopback ─ Oil ─ relay.oilkv
Crude desktop ─ loopback ─ Caddy ─ HTTPS + WSS ┘
```

Both Oil binaries remain self-contained. **TLS ends at the proxies.**
Use machines with trusted local users and a private network. The
service has three provisioned accounts, two teams and a single writer.
It has no signup, access recovery or automatic key rotation. Keep each
user's key file private. Use the [local instructions](../#run-it-locally)
when both apps run on one machine.

## Server

Build Relay and initialize the data directory once as in the local
instructions. These commands assume a working directory containing
`app/`, `data/` and the two Caddyfiles in this directory. Replace the
example authority and address with a lowercase DNS name, an optional
nondefault port and the server's private interface address. Configure
DNS and a certificate for that name. Use absolute paths to the PEM
certificate chain and private key. The examples use Caddy 2 and Bash.

```sh
export RELAY_SITE=relay.example.org:8443
export RELAY_BIND=192.0.2.10
export RELAY_PORT=8787
export RELAY_CERT=/etc/relay/fullchain.pem
export RELAY_KEY=/etc/relay/private.key
(cd data && exec ../app/relay ../app/index.html "$RELAY_PORT" "$RELAY_SITE") &
writer=$!
trap 'kill "$writer" 2>/dev/null || true' EXIT
caddy run --adapter caddyfile --config Server.Caddyfile
```

Open `https://relay.example.org:8443/` and sign in. The browser uses
`wss://relay.example.org:8443/api/live`. For the default HTTPS port,
omit `:443` from `RELAY_SITE`. Omit the scheme and any path. The
[server configuration](Server.Caddyfile) defaults to binding only to
127.0.0.1 when `RELAY_BIND` is unset. The Oil service always listens
on 127.0.0.1. It checks Host against the launch argument and accepts
a browser Origin only if it matches the HTTPS site. It ignores
forwarding headers. Clients connecting through this proxy must use
the configured site even when testing from the server itself.

## Desktop machine

Copy the desktop executable, its licenses and the intended user's key
to the client machine. Use the same `RELAY_SITE` as on the server.
Caddy verifies the server certificate with the local trust store. For
a private CA, point the proxy's `SSL_CERT_FILE` at the CA bundle.

```sh
export RELAY_SITE=relay.example.org:8443
export RELAY_LOCAL_PORT=8788
caddy run --adapter caddyfile --config Desktop.Caddyfile
```

In a second terminal, run `./desktop 8788 ./sam.key`. See the
[X11 launch instructions](../desktop/#build-and-run) if the display
needs a cookie. The [desktop configuration](Desktop.Caddyfile) listens
on loopback only, rejects browser Origin headers and forwards only
`/api/*`. Start this proxy before launching the client. To resume after
a server restart, leave both clients open and reuse the same server
port, keys and data directory.

See Caddy's [reverse proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)
and [TLS](https://caddyserver.com/docs/caddyfile/directives/tls) references
for the settings used here. Certificate provisioning, renewal and service
supervision belong to the operator.

## Verify locally

From the Oil root, set `CADDY` to an absolute path to Caddy and run
`bootstrap/examples/relay/verify.sh`. [check.py](check.py) uses OpenSSL
to generate a one-day test CA and an IP certificate in a temporary
directory. All listeners use 127.0.0.1. The test checks that a change
from the HTTPS client arrives through the desktop proxy, rejects a
stale edit and compares the saved state after restart.

Set `CRUDE_ROOT`, `XVFB`, `PLAYWRIGHT_MODULE` and `CHROMIUM` for the
full paired run. This also needs NSS `certutil` and uses an isolated
browser home with the temporary test CA. A real Crude window moves a
card. The browser sees it, posts a comment and stays open during a
service restart. Both clients reconnect and exchange a second edit.
The test reads the native revision from the rendered pixels and counts
browser board requests to catch polling. It leaves the system trust
store unchanged. The release run used Caddy 2.11.9 on Linux x64.
