"""Check generated documents, compile the generated Oil and exercise the wire."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import select
import socket
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
EXAMPLES = TOOL / "examples"
BOOT = TOOL.parents[1]
HTTP = BOOT / "lib/http"
MODELS = EXAMPLES / "models.oil"
ROUTES = EXAMPLES / "routes.json"
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for cpu, var in [("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")]:
    if cpu != HOST and os.environ.get(var):
        RUNNERS[cpu] = [os.environ[var]]


def invoke(*command, check=True, data=b""):
    proc = subprocess.run(command, input=data, capture_output=True, timeout=90)
    if check:
        assert proc.returncode == 0 and not proc.stderr, proc
    else:
        assert proc.returncode == 2 and b"error:" in proc.stderr and b"Traceback" not in proc.stderr, proc
    return proc.stdout


def generate(out, models=MODELS, routes=ROUTES, check=True):
    invoke(TOOL / "oapi", models, routes, "-o", out, check=check)


def documents(work):
    api = work / "api"
    generate(api)
    generate(api, check=False)
    generate(work / "again")
    assert {p.name for p in api.iterdir()} == {"client.oil", "server.oil", "codec.oil", "openapi.json"}
    for product in api.iterdir():
        assert product.read_bytes() == (work / "again" / product.name).read_bytes()
    doc = json.loads((api / "openapi.json").read_text())
    assert doc["openapi"] == "3.1.0"
    endpoint = doc["paths"]["/readings"]
    assert endpoint["post"]["operationId"] == "submit"
    assert "requestBody" not in endpoint["get"]
    assert endpoint["post"]["requestBody"]["required"]
    for content, model in [(endpoint["post"]["requestBody"], "Reading"),
                           (endpoint["post"]["responses"]["201"], "Receipt"),
                           (endpoint["post"]["responses"]["400"], "ApiProblem"),
                           (endpoint["get"]["responses"]["200"], "Reading")]:
        assert content["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/" + model}
    reading = doc["components"]["schemas"]["Reading"]
    assert reading["required"] == ["source", "total", "valid"] and not reading["additionalProperties"]
    fields = reading["properties"]
    assert fields["retry"]["type"] == ["integer", "null"]
    assert fields["total"]["maximum"] == 2**64 - 1
    assert fields["cached"]["type"] == ["boolean", "null"]
    assert fields["source"]["x-max-utf8-bytes"] == 4096

    bad = work / "bad"
    for model in ["record A(a: u64, a: bool);", "record A(a: i64);",
                  "record A(a: bytes);", "record A(a: u8[0..=256]);",
                  "record A(a: option<bool>, b: option<u64>, c: option<u64>, d: option<u64>);",
                  "record A(a: bool); fn main() -> unit { }"]:
        bad.write_text(MODELS.read_text() + model)
        generate(work / "absent", models=bad, check=False)
        assert not (work / "absent").exists()
    for change in [{"path": "/a\r\n"}, {"path": "/:number"}, {"name": "latest"},
                   {"name": "stream_latest"}, {"method": "GET"}, {"status": 201.0},
                   {"request": "Missing"}, {"response": None}, {"body": "unknown"}]:
        spec = json.loads(ROUTES.read_text())
        spec["routes"][0].update(change)
        bad.write_text(json.dumps(spec))
        generate(work / "absent", routes=bad, check=False)
        assert not (work / "absent").exists()
    bad.write_text(ROUTES.read_text().replace('"title":', '"title":"duplicate", "title":'))
    generate(work / "absent", routes=bad, check=False)

    extra = work / "gauge.oil"
    extra.write_text(MODELS.read_text() + """
record Gauge<T>(
    sensor: u8, count: u32[1..=100], limit: u16,
    label: option<T>, owner: T
);
""")
    generate(work / "gauge", models=extra)
    gauge = json.loads((work / "gauge/openapi.json").read_text())["components"]["schemas"]["Gauge"]
    assert gauge["properties"]["sensor"]["maximum"] == 255
    assert gauge["properties"]["count"] == {"type": "integer", "minimum": 1, "maximum": 100}


def build(work, name, sources):
    sums = {Path(file).name: digest for digest, file in
            (line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines())}
    images, programs = {}, {}
    for host, prefix in RUNNERS.items():
        seed = BOOT / "seeds" / f"oil-linux-{host}"
        assert hashlib.sha256(seed.read_bytes()).hexdigest() == sums[seed.name]
        compiler = [*prefix, seed]
        report = invoke(*compiler, "check", "--json", "--all", "--checked", *sources)
        assert json.loads(report)["ok"], report
        for cpu in ("x64", "arm64"):
            image = work / f"{name}-{host}-{cpu}"
            invoke(*compiler, "build", "--checked", *sources, "-o", image, "--target", "linux-" + cpu)
            data = image.read_bytes()
            assert images.setdefault(cpu, data) == data, (name, host, cpu)
            if host == cpu:
                programs[cpu] = [*prefix, image]
    return programs


def gauges(probe):
    sample = dict(sensor=255, count=100, limit=65535, owner="a")
    for label in ["", "hélio", None]:
        payload = dict(sample, label=label)
        assert json.loads(invoke(*probe, data=json.dumps(payload).encode())) == payload
    data = json.dumps(dict(sample, label="")).encode()
    assert json.loads(invoke(*probe, "limited", data=data)) == {"field": "$", "error": "text arena exhausted"}
    for name, value in [("count", 0), ("count", 101), ("sensor", 256), ("limit", 65536)]:
        body = json.dumps({**sample, name: value}).encode()
        assert json.loads(invoke(*probe, data=body)) == {"field": name, "error": "out of range"}


def request(path, method, body=b"", target="/readings"):
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    header = (f"{method} {target} HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
              f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()
    with socket.socket(socket.AF_UNIX) as stream:
        stream.settimeout(10)
        stream.connect(str(path))
        stream.sendall(header + body)
        with http.client.HTTPResponse(stream, method=method) as response:
            response.begin()
            payload = response.read()
            if response.status == 405:
                assert response.getheader("Allow") == "GET, HEAD, POST"
            if payload:
                assert response.getheader("Content-Type") == "application/json"
            return response.status, json.loads(payload) if payload else None


def service(work, server, client):
    baseline = dict(source="", total=0, valid=False)
    cases = [
        (b'{"source":', "$", "invalid JSON"),
        (b'{}{}', "$", "invalid JSON"),
        (b'[]', "$", "expected object"),
        (b'{"source":"\\ud800"}', "$", "invalid JSON"),
        (b'{"source":"\xff"}', "$", "invalid JSON"),
        (b'{"source":"s","sourc\\u0065":"s"}', "source", "duplicate"),
        ({}, "source", "required"),
        (dict(source="meter"), "total", "required"),
        (dict(source="", total=0), "valid", "required"),
        (dict(baseline, total=None), "total", "expected u64"),
        (dict(baseline, total=True), "total", "expected u64"),
        (dict(baseline, total=-1), "total", "expected u64"),
        (dict(baseline, total=1.5), "total", "expected u64"),
        (dict(baseline, total=2**64), "total", "expected u64"),
        (dict(baseline, valid=0), "valid", "expected boolean"),
        (dict(baseline, cached="false"), "cached", "expected boolean"),
        (dict(baseline, retry="0"), "retry", "expected u64"),
        (dict(baseline, source=None), "source", "expected string"),
        (dict(baseline, source="\x00"), "source", "embedded NUL"),
        (dict(baseline, source="x" * 4097), "source", "string too long"),
        ({**baseline, 'extra"☃': [1]}, 'extra"☃', "unknown"),
    ]
    good = [baseline, dict(baseline, retry=None, cached=None),
            dict(source="雪 ⛅\n\\\"", total=2**64 - 1, valid=True, retry=2**64 - 1, cached=True),
            dict(baseline, source="é" * 2048)]
    path = work / "readings"
    with subprocess.Popen([*server, path, str(2 + len(cases) + 4 + 2 * len(good))],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            assert select.select([process.stdout], [], [], 10)[0]
            assert process.stdout.readline() == b"ready\n"
            assert invoke(*client, path) == b"reading verified\n"
            for payload, field, reason in cases:
                status, reply = request(path, "POST", payload)
                assert (status, reply) == (400, {"field": field, "error": reason}), (status, reply, field, reason)
            assert request(path, "GET") == (200, dict(baseline, source='meter "A"\n', retry=0, cached=False))
            assert request(path, "HEAD") == (200, None)
            assert request(path, "PATCH") == (405, None)
            assert request(path, "GET", target="/absent") == (404, None)
            for payload in good:
                assert request(path, "POST", payload) == (201, dict(total=payload["total"], message=payload["source"]))
                assert request(path, "GET") == (200, {"retry": None, "cached": None, **payload})
            output = process.communicate(timeout=10)
            assert process.returncode == 0 and output == (b"", b""), output
        finally:
            if process.poll() is None:
                process.kill()


def replies(work, command):
    # Test the generated client's error, cleanup and borrowed-stream paths
    # independently of the generated server and response writer.
    path = work / "fixture"
    body = b'{"source":"s","total":42,"valid":true}'
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        listener.settimeout(10)
        listener.listen()
        with subprocess.Popen([*command, path]) as proc:
            try:
                for reply in [b"409 Conflict\r\nContent-Length: 0\r\n\r\n",
                              b"200 OK\r\nContent-Length: 2\r\n\r\n{}",
                              b"200 OK\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n%s\r\n0\r\n\r\n" % (len(body), body)]:
                    with listener.accept()[0] as stream:
                        stream.settimeout(10)
                        request_bytes = b""
                        while b"\r\n\r\n" not in request_bytes:
                            piece = stream.recv(4096)
                            assert piece
                            request_bytes += piece
                        assert request_bytes.startswith(b"GET /readings HTTP/1.1\r\n")
                        stream.sendall(b"HTTP/1.1 " + reply)
                assert proc.wait(timeout=10) == 0
            finally:
                if proc.poll() is None:
                    proc.kill()


def verify(work):
    documents(work)
    api = work / "api"
    json_lib = [BOOT / "lib/json" / (name + ".oil") for name in
                ("strings", "parse", "navigation", "values", "quote", "builder")]
    http_lib = [HTTP / (name + ".oil") for name in
                ("core", "request", "headers", "trailers", "framing", "chunks", "parser", "local")]
    common = [*http_lib, *json_lib, MODELS, api / "codec.oil"]
    client = build(work, "client", [*common, api / "client.oil", EXAMPLES / "client.oil"])
    server = build(work, "server", [*common, HTTP / "response.oil", HTTP / "emit.oil",
                                    BOOT / "lib/web/router.oil", api / "server.oil", EXAMPLES / "server.oil"])
    probe = build(work, "probe", [HTTP / "core.oil", *json_lib, work / "gauge.oil",
                                  work / "gauge/codec.oil", HERE / "probe.oil"])
    check = build(work, "replies", [*common, api / "client.oil", HERE / "replies.oil"])
    for cpu in RUNNERS:
        folder = work / cpu
        folder.mkdir()
        gauges(probe[cpu])
        service(folder, server[cpu], client[cpu])
        replies(folder, check[cpu])
        print(f"oapi passed on linux-{cpu} with --checked")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="oil-api-", dir="/tmp") as folder:
        verify(Path(folder))
