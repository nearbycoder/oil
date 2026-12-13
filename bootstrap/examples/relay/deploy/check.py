"""Exercise a real TLS hop on 127.0.0.1 using a temporary, private trust root."""
import contextlib
import http.client
import json
import os
from pathlib import Path
import runpy
import select
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
APP = HERE.parent
SERVER = runpy.run_path(str(APP / "verify.py"))
DESKTOP = runpy.run_path(str(APP / "desktop" / "verify.py"))
HOST = "127.0.0.1"


def free_port():
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def certificates(work, browser):
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=work, check=True, capture_output=True)

    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=Relay test CA", "-keyout", "ca.key", "-out", "ca.pem",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost",
            "-keyout", "server.key", "-out", "server.csr")
    (work / "extensions").write_text("subjectAltName=IP:127.0.0.1\n"
                                     "basicConstraints=critical,CA:FALSE\n"
                                     "extendedKeyUsage=serverAuth\n")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
            "-days", "1", "-CAcreateserial", "-extfile", "extensions", "-out", "server.pem")
    ca = work / "ca.pem"
    if browser:
        for folder in (".pki/nssdb", ".local/share/pki/nssdb"):
            db = work / folder
            db.mkdir(parents=True)
            subprocess.run(["certutil", "-d", f"sql:{db}", "-N", "--empty-password"], check=True)
            subprocess.run(["certutil", "-d", f"sql:{db}", "-A", "-n", "Relay",
                            "-t", "C,,", "-i", ca], check=True)
    return ca


@contextlib.contextmanager
def proxy(name, port, env):
    config = HERE / (name + ".Caddyfile")
    cmd = [env["CADDY"], "run", "--adapter", "caddyfile", "--config", config]
    with subprocess.Popen(cmd, cwd=env["HOME"], env=env, stderr=subprocess.PIPE) as process:
        try:
            deadline = time.monotonic() + 10
            while process.poll() is None:
                try:
                    with socket.create_connection((HOST, port), timeout=0.5):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(name + " did not start")
                    time.sleep(0.025)
            else:
                raise RuntimeError(process.stderr.read().decode())
            yield
            assert process.poll() is None
        finally:
            process.terminate()
            _, errors = process.communicate(timeout=10)
            if sys.exc_info()[0] is not None:
                print(errors.decode()[-2000:], file=sys.stderr)


def paired(xvfb, work, preview, browser_cmd, env, stop, restart):
    """Require live edits in both directions before and after a service restart."""
    until = DESKTOP["until"]
    run = DESKTOP["running"]
    footer = DESKTOP["revision_area"]
    with DESKTOP["private_display"](xvfb, work, []) as (xenv, cookie, peer), \
            run([*preview[:-1], "--cookie"], env=xenv, stdin=subprocess.PIPE) as app, \
            run(browser_cmd, env=dict(env, RELAY_PAIR="1"), stdout=subprocess.PIPE,
                bufsize=0) as browser:
        app.stdin.write(cookie)
        app.stdin.close()

        def expect(line):
            assert select.select([browser.stdout], [], [], 25)[0], line
            actual = browser.stdout.readline().decode().strip()
            assert actual == line, (line, actual)

        def synced():
            expected = footer(DESKTOP["rgb"](DESKTOP["command"](preview)))
            until(app, lambda: footer(peer("pixels")) == expected,
                  "Window missed the pushed revision")
            until(app, lambda: b"Synced" in peer("controls"), "Desktop did not reconnect")

        expect("connected")
        synced()
        peer("drag")
        expect("commented")
        synced()
        stop()
        expect("offline")
        until(app, lambda: b"Offline" in peer("controls"), "Desktop missed disconnect")
        restart()
        expect("recovered")
        synced()
        peer("new")
        expect("received")
        assert browser.wait(timeout=10) == 0
        peer("quit")
        assert app.wait(timeout=5) == 0
    print("Verified live Crude and Chromium edits across an HTTPS/WSS service restart")


def test(build, work):
    browser = bool(os.environ.get("PLAYWRIGHT_MODULE"))
    ca = certificates(work, browser)
    upstream = free_port()
    site = f"{HOST}:{upstream}"
    data = work / "data"
    subprocess.run([build / "init.sh", data], check=True)
    keys = {name: (data / f"{name}.key").read_text().strip() for name in SERVER["USERS"]}
    command = [build / "relay", build / "index.html", "0", site]
    for bad in ("", "https://relay.example.org", "invalid host", "bad:00", "bad:443",
                "bad:65536", "bad:08443", "UPPER", "example.org/path"):
        SERVER["failed_start"]([*command[:-1], bad], data)
    api = SERVER["api"]
    with contextlib.ExitStack() as writer:
        port = writer.enter_context(SERVER["serving"](command, data))

        def restart():
            again = [*command[:2], str(port), site]
            assert writer.enter_context(SERVER["serving"](again, data)) == port

        assert api(port, None, status=None) == 400
        assert api(port, None, status=None, Host=site, Origin="http://" + site) == 400
        assert api(port, None, status=None, Host=site, Origin="https://" + site) == 401
        local = free_port()
        env = dict(os.environ, HOME=str(work), XDG_DATA_HOME=str(work / ".local/share"),
                   XDG_CONFIG_HOME=str(work / ".config"), SSL_CERT_FILE=str(ca),
                   RELAY_SITE=site, RELAY_CERT=str(work / "server.pem"),
                   RELAY_KEY=str(work / "server.key"), RELAY_PORT=str(port),
                   RELAY_BIND=HOST, RELAY_LOCAL_PORT=str(local))
        with proxy("Server", upstream, env), proxy("Desktop", local, env):
            def secure(method, path, value=None, status=200):
                ctx = ssl.create_default_context(cafile=ca)
                with contextlib.closing(http.client.HTTPSConnection(
                        HOST, upstream, timeout=5, context=ctx)) as client:
                    headers = {"Origin": "https://" + site, "Content-Type": "application/json",
                               "Authorization": "Bearer " + keys["sam"]}
                    client.request(method, path, json.dumps(value) if value else None, headers)
                    response = client.getresponse()
                    body = response.read()
                    assert response.status == status, (response.status, body[:80])
                    return json.loads(body)

            assert api(local, None, path="/", status=None) == 404
            assert api(local, None, Origin="https://" + site, status=None) == 403
            avery = keys["avery"]
            initial = secure("GET", "/api/board")
            assert api(local, avery) == dict(initial, me=1)
            assert api(local, keys["ellis"])["cards"] == []
            if (build / "desktop").exists():
                preview = [build / "desktop", str(local), data / "avery.key", "--preview"]
                before = DESKTOP["rgb"](DESKTOP["command"](preview))
            with SERVER["subscribe"](local, avery) as sock:
                assert SERVER["message"](sock) == dict(initial, me=1)
                change = dict(revision=initial["revision"], id=1, lane=2)
                after = secure("POST", "/api/move", change)
                assert SERVER["message"](sock) == dict(after, me=1)
                secure("POST", "/api/move", change, 409)
                assert api(local, avery) == dict(after, me=1)
                if (build / "desktop").exists():
                    assert before != DESKTOP["rgb"](DESKTOP["command"](preview))
            if browser:
                # Restore the lane before exercising the independent browser clients.
                api(local, avery, "POST", "/api/move",
                    dict(revision=after["revision"], id=1, lane=initial["cards"][0]["lane"]))
                browser_cmd = ["node", APP / "web" / "check.mjs", "https://" + site]
                browser_env = dict(env, RELAY_PAIR="0", **{
                    "RELAY_" + k.upper(): v for k, v in keys.items()})
                subprocess.run(browser_cmd, check=True, timeout=120, env=browser_env)
                xvfb = os.environ.get("XVFB") or shutil.which("Xvfb")
                if (build / "desktop").exists() and xvfb:
                    subprocess.run([APP / "desktop" / "build.sh", work / "desktop"],
                                   env=dict(os.environ, RELAY_TEST_PEER=str(work / "peer")),
                                   check=True, stdout=subprocess.DEVNULL)
                    assert (build / "desktop").read_bytes() == (work / "desktop").read_bytes()
                    paired(xvfb, work, preview, browser_cmd, browser_env, writer.close, restart)
            saved = api(local, avery)
    with SERVER["serving"](command, data) as port:
        assert api(port, avery, Host=site) == saved
    print("Verified HTTPS, WSS, desktop proxy, stale writes and restart on loopback")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not os.environ.get("CADDY"):
        raise SystemExit("usage: CADDY=/path/to/caddy python3 -IB check.py BUILD")
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(sys.argv[1]).resolve(), Path(tmp))
