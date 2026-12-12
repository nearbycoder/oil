use oil_lang::{check::Cache, report};
use std::{
    io::{BufRead, BufReader, Read, Write},
    net::{SocketAddr, TcpStream},
    path::Path,
    process::{Child, Command, Stdio},
    sync::mpsc,
    time::Duration,
};
use tempfile::tempdir;

const SERVER: &str = include_str!("../examples/http.oil");
const WAIT: Duration = Duration::from_secs(4);

#[test]
fn check_http_signatures_effects_ranges_and_cache() {
    let mut cache = Cache::new();
    let ok = report(SERVER, &mut cache, false);
    assert_eq!(ok["ok"], true, "{ok}");
    let main = ok["definitions"]
        .as_array()
        .unwrap()
        .iter()
        .find(|f| f["name"] == "main")
        .unwrap();
    assert!(
        main["calls"]
            .as_array()
            .unwrap()
            .iter()
            .any(|c| c == "handle")
    );
    assert_eq!(
        report(SERVER, &mut cache, false)["reused"],
        ok["definitions"].as_array().unwrap().len()
    );
    for (source, code) in [
        (
            SERVER.replace("args, network, stdout", "args, stdout"),
            "E030",
        ),
        (
            SERVER.replace("http_serve(port,", "http_serve(65536,"),
            "E020",
        ),
        (SERVER.replace("http_json(200,", "http_json(199,"), "E020"),
        (
            SERVER.replace("http_serve(port, handle)", "http_serve(port, get_page)"),
            "E092",
        ),
        (
            SERVER.replace(
                "fn handle(req: request) -> response {",
                "fn handle(req: request) -> response needs { network } {",
            ),
            "E092",
        ),
        (
            SERVER.replace("let port =", "let handle = 1; let port ="),
            "E092",
        ),
        (
            SERVER.replace("http_serve(port, handle)", "http_serve(port, 0)"),
            "E092",
        ),
        (
            SERVER.replace(
                "http_serve(port, handle)",
                "http_serve(port, handle(http_request(\"GET\", \"/\", \"\")))",
            ),
            "E092",
        ),
        (
            SERVER.replace("http_serve(port, handle)", "http_serve(port, unknown)"),
            "E092",
        ),
    ] {
        let r = report(&source, &mut cache, false);
        assert_eq!(r["diagnostics"][0]["code"], code, "{r}");
    }
}

#[test]
fn handlers_run_without_a_socket_in_the_evaluator_and_wasm() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("main.oil");
    let wasm = dir.path().join("tests.wasm");
    std::fs::write(
        &src,
        format!(
            r#"{SERVER}
        export fn test_query() -> bool {{
            let req = http_request("GET", "/health?x=1?2", "");
            equal(http_query(req), "x=1?2") && response_status(handle(req)) == 200
        }}
    "#
        ),
    )
    .unwrap();
    let oil = env!("CARGO_BIN_EXE_oil");
    assert!(
        Command::new(oil)
            .arg("test")
            .arg(&src)
            .status()
            .unwrap()
            .success()
    );
    assert!(
        Command::new(oil)
            .arg("build")
            .arg(&src)
            .args(["--target", "wasm", "-o"])
            .arg(&wasm)
            .status()
            .unwrap()
            .success()
    );
    let js = r#"const m = new WebAssembly.Module(require("fs").readFileSync(process.argv[1]));
        if (WebAssembly.Module.imports(m).length || !new WebAssembly.Instance(m).exports.test_query()) process.exit(1);"#;
    assert!(
        Command::new("node")
            .args(["-e", js])
            .arg(&wasm)
            .status()
            .unwrap()
            .success()
    );
}

fn build_server(src: &Path, bin: &Path, host: Option<&Path>) {
    let mut command = Command::new(env!("CARGO_BIN_EXE_oil"));
    command.arg("build").arg(src).arg("-o").arg(bin);
    if let Some(header) = host {
        command.arg("--host").arg(header);
    }
    assert!(command.status().unwrap().success());
}

struct Server {
    child: Child,
    log: mpsc::Receiver<String>,
}
impl Server {
    fn start(bin: &Path, args: &[&str]) -> (Self, SocketAddr) {
        let mut child = Command::new(bin)
            .args(args)
            .stdin(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let stderr = child.stderr.take().unwrap();
        let (tx, log) = mpsc::channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                if tx.send(line).is_err() {
                    break;
                }
            }
        });
        let server = Self { child, log };
        let ready = server.log.recv_timeout(WAIT).unwrap();
        let addr: SocketAddr = ready
            .strip_prefix("Oil listening on http://")
            .unwrap()
            .parse()
            .unwrap();
        assert!(addr.ip().is_loopback());
        (server, addr)
    }
}
impl Drop for Server {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn connect(addr: SocketAddr) -> TcpStream {
    let s = TcpStream::connect_timeout(&addr, WAIT).unwrap();
    s.set_read_timeout(Some(WAIT)).unwrap();
    s.set_write_timeout(Some(WAIT)).unwrap();
    s
}

fn finish(mut stream: TcpStream, request: &[u8]) -> (String, Vec<u8>) {
    stream.write_all(request).unwrap();
    let mut bytes = vec![];
    stream.read_to_end(&mut bytes).unwrap();
    let split = bytes.windows(4).position(|p| p == b"\r\n\r\n").unwrap() + 4;
    (
        String::from_utf8(bytes[..split].to_vec()).unwrap(),
        bytes[split..].to_vec(),
    )
}

#[test]
fn native_requests_are_isolated_and_bounded() {
    let dir = tempdir().unwrap();
    let bin = dir.path().join("server");
    build_server(Path::new("examples/http.oil"), &bin, None);
    let (_server, addr) = Server::start(&bin, &["0"]);
    let occupied = Command::new(&bin)
        .arg(addr.port().to_string())
        .output()
        .unwrap();
    assert_eq!(occupied.status.code(), Some(1));
    assert_eq!(occupied.stdout, b"HTTP listener error 9\n");

    // Hold a partial request over the boundary of the final CRLF.
    let mut partial = connect(addr);
    partial
        .write_all(b"GET /health?probe=1 HTTP/1.1\r\nHost: local\r\n\r")
        .unwrap();
    let (headers, body) = finish(connect(addr), b"GET / HTTP/1.1\r\nHost: local\r\n\r\n");
    assert!(headers.starts_with("HTTP/1.1 200 OK\r\n"));
    assert!(headers.contains("Content-Type: application/json\r\n"));
    assert_eq!(body, br#"{"message":"Hello from Oil!"}"#);
    assert_eq!(finish(partial, b"\n").1, b"ok");

    let (headers, body) = finish(
        connect(addr),
        b"HEAD /health HTTP/1.1\r\nHost: local\r\n\r\n",
    );
    assert!(headers.contains("Content-Length: 2\r\n"));
    assert!(body.is_empty());
    let mut echo = connect(addr);
    echo.write_all(b"POST /echo HTTP/1.1\r\nhOst: local\r\ncontent-length: 65536\r\n\r\n")
        .unwrap();
    let bytes: Vec<_> = (0..=255u8).cycle().take(65536).collect();
    assert_eq!(finish(echo, &bytes).1, bytes);

    for (message, status) in [
        ("GET /missing HTTP/1.1\r\nHost: local\r\n\r\n", 404),
        ("GET / HTTP/1.1\r\n\r\n", 400),
        ("GET / HTTP/1.1\r\nHost: a\r\nHost: b\r\n\r\n", 400),
        (
            "POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: -1\r\n\r\n",
            400,
        ),
        (
            "POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: 0\r\nContent-Length: 0\r\n\r\n",
            400,
        ),
        (
            "POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: 65537\r\n\r\n",
            413,
        ),
        (
            "POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n",
            400,
        ),
        (
            "POST /echo HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n\r\n",
            417,
        ),
    ] {
        let (headers, _) = finish(connect(addr), message.as_bytes());
        assert!(
            headers.starts_with(&format!("HTTP/1.1 {status} ")),
            "{headers}"
        );
    }
    assert!(
        finish(connect(addr), &[b'x'; 8192])
            .0
            .starts_with("HTTP/1.1 431 ")
    );
    assert_eq!(
        finish(connect(addr), b"GET /health HTTP/1.0\r\n\r\n").1,
        b"ok"
    );
}

#[test]
fn pure_handler_can_send_a_large_conflict_reply_without_a_snapshot() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("server.oil");
    let bin = dir.path().join("server");
    let body = "x".repeat(65537);
    std::fs::write(
        &src,
        format!(
            r#"
        fn handle(req:request)->response {{ http_text(409, "{body}") }}
        fn main()->unit needs {{network}} {{
            let result = http_serve(0,handle);
        }}
    "#
        ),
    )
    .unwrap();
    build_server(&src, &bin, None);
    let (_server, addr) = Server::start(&bin, &["0"]);
    let (headers, received) = finish(connect(addr), b"GET / HTTP/1.0\r\n\r\n");
    assert!(headers.starts_with("HTTP/1.1 409 Conflict\r\n"));
    assert!(headers.contains("Content-Length: 65537\r\n"));
    assert_eq!(received, body.as_bytes());
    let (headers, received) = finish(connect(addr), b"HEAD / HTTP/1.0\r\n\r\n");
    assert!(headers.contains("Content-Length: 65537\r\n"));
    assert!(received.is_empty());
}

#[test]
fn callback_effects_are_required_at_each_listener_and_invalidate_cached_callers() {
    let src = r#"
        fn listen()->result needs {network,stdout} {http_serve(0,handle)}
        fn handle(req:request)->response {http_text(200,"ok")}
        fn other()->bool {true}
    "#;
    let mut cache = Cache::new();
    let pure = report(src, &mut cache, false);
    assert_eq!(pure["ok"], true, "{pure}");
    let logged = src.replace(
        "response {",
        "response needs {stdout} {print(http_method(req)); ",
    );
    let ok = report(&logged, &mut cache, false);
    assert_eq!(ok["ok"], true, "{ok}");
    assert_eq!(
        ok["reused"], 1,
        "only the unrelated definition can be reused"
    );
    assert_eq!(report(&logged, &mut cache, false)["reused"], 3);

    for effect in ["args", "fs", "native", "stdin"] {
        let changed = logged.replace("{stdout}", &format!("{{stdout,{effect}}}"));
        let failed = report(&changed, &mut cache, false);
        let err = &failed["diagnostics"][0];
        assert_eq!(err["code"], "E030", "{failed}");
        assert_eq!(err["byte"], changed.find("http_serve").unwrap());
        assert_eq!(err["message"], format!("undeclared effect '{effect}'"));
        assert_eq!(report(&logged, &mut cache, false)["reused"], 3);
        let granted = changed.replace("{network,stdout}", &format!("{{network,stdout,{effect}}}"));
        assert_eq!(report(&granted, &mut Cache::new(), false)["ok"], true);
    }

    let two = format!("{logged} fn again()->result needs {{network}} {{http_serve(1,handle)}}");
    let error = &report(&two, &mut cache, false)["diagnostics"][0];
    assert_eq!(error["code"], "E030");
    assert_eq!(error["byte"], two.rfind("http_serve").unwrap());
    assert_eq!(error["message"], "undeclared effect 'stdout'");
}

#[test]
fn listener_rejects_nested_network_and_reentrant_stdin_effects() {
    let mut cache = Cache::new();
    for (src, code) in [
        (
            r#"
            fn inner(req:request)->response {http_text(200,"ok")}
            fn outer(req:request)->response needs {network} {
                let result = http_serve(0,inner);
                http_text(200,"ok")
            }
            fn listen()->result needs {network} {http_serve(0,outer)}
        "#,
            "E092",
        ),
        (
            r#"
            fn handle(req:request)->response needs {stdin} {http_text(200,"ok")}
            fn listen()->unit needs {network,stdin} {
                for line in lines() {let result = http_serve(0,handle);}
            }
        "#,
            "E031",
        ),
        (
            r#"
            fn handle(req:request)->response needs {network} {
                let result = listen();
                http_text(200,"ok")
            }
            fn listen()->result needs {network} {http_serve(0,handle)}
        "#,
            "E013",
        ),
        (
            r#"
            fn handle(req:request)->bytes needs {args} {arg(0)}
            fn listen()->result needs {network,args} {http_serve(0,handle)}
        "#,
            "E092",
        ),
        (
            r#"
            fn handle(req:request)->response needs {stdout} {http_text(200,arg(0))}
            fn listen()->result needs {network,stdout,args} {http_serve(0,handle)}
        "#,
            "E030",
        ),
    ] {
        let r = report(src, &mut cache, false);
        assert_eq!(r["diagnostics"][0]["code"], code, "{r}");
    }
}

#[test]
fn imported_native_handler_snapshots_reused_buffers_before_another_peer_runs() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("server.oil");
    let routes = dir.path().join("routes.oil");
    let host = dir.path().join("host.h");
    let bin = dir.path().join("server");
    std::fs::write(
        &src,
        r#"use routes;
        fn main()->unit needs {network,native,stdin} {
            let result = http_serve(0, handle);
        }"#,
    )
    .unwrap();
    std::fs::write(
        routes,
        r#"extern fn render(path:bytes)->bytes needs {native,stdin};
        fn handle(req:request)->response needs {native,stdin} {
            let path = http_path(req);
            if equal(path,"/echo") {
                http_text(200,http_body(req))
            } else {
                let body = render(path);
                if equal(path,"/empty") {
                    http_text(204,body)
                } else {
                    http_text(200,body)
                }
            }
        }"#,
    )
    .unwrap();
    std::fs::write(
        &host,
        r#"static o_bytes o_render(o_bytes path) {
            static unsigned char shared[65537];
            if (o_equal(path, O_BYTES("/gate"))) {
                fputs("waiting\n", stderr);
                fflush(stderr);
                if (getc(stdin) != '1') abort();
                return O_BYTES("ready");
            }
            if (o_equal(path, O_BYTES("/large")) || o_equal(path, O_BYTES("/empty")))
                return (o_bytes){shared, sizeof shared};
            if (o_equal(path, O_BYTES("/full")))
                return (o_bytes){shared, sizeof shared - 1};
            memcpy(shared, path.p, path.n);
            return (o_bytes){shared, path.n};
        }"#,
    )
    .unwrap();

    let missing = Command::new(env!("CARGO_BIN_EXE_oil"))
        .arg("build")
        .arg(&src)
        .arg("-o")
        .arg(&bin)
        .output()
        .unwrap();
    assert!(!missing.status.success());
    assert!(String::from_utf8_lossy(&missing.stderr).contains("E091"));
    build_server(&src, &bin, Some(&host));
    let (mut server, addr) = Server::start(&bin, &["0"]);

    // The gate callback runs after both idle peers have been accepted.
    // Both inputs are ready for the next poll before either reply is sent.
    let mut first = connect(addr);
    let mut second = connect(addr);
    let mut gate = connect(addr);
    gate.write_all(b"GET /gate HTTP/1.0\r\n\r\n").unwrap();
    assert_eq!(server.log.recv_timeout(WAIT).unwrap(), "waiting");
    first.write_all(b"GET /first HTTP/1.0\r\n\r\n").unwrap();
    second.write_all(b"GET /other HTTP/1.0\r\n\r\n").unwrap();
    server.child.stdin.take().unwrap().write_all(b"1").unwrap();
    assert_eq!(finish(gate, b"").1, b"ready");
    assert_eq!(finish(first, b"").1, b"/first");
    assert_eq!(finish(second, b"").1, b"/other");

    let (headers, body) = finish(connect(addr), b"GET /large HTTP/1.0\r\n\r\n");
    assert!(headers.starts_with("HTTP/1.1 500 Internal Server Error\r\n"));
    assert_eq!(body, b"Internal Server Error");
    let (headers, body) = finish(connect(addr), b"HEAD /large HTTP/1.0\r\n\r\n");
    assert!(headers.starts_with("HTTP/1.1 200 OK\r\n"));
    assert!(headers.contains("Content-Length: 65537\r\n"));
    assert!(body.is_empty());
    let (headers, body) = finish(connect(addr), b"GET /empty HTTP/1.0\r\n\r\n");
    assert!(headers.starts_with("HTTP/1.1 204 No Content\r\n"));
    assert!(!headers.contains("Content-Length:"));
    assert!(body.is_empty());
    let (headers, body) = finish(connect(addr), b"GET /full HTTP/1.0\r\n\r\n");
    assert!(headers.contains("Content-Length: 65536\r\n"));
    assert_eq!(body.len(), 65536);

    // The input and its response snapshot overlap in a peer's workspace.
    let mut echo = connect(addr);
    echo.write_all(b"POST /echo HTTP/1.0\r\nContent-Length: 65536\r\n\r\n")
        .unwrap();
    let bytes: Vec<_> = (0..=255u8).cycle().take(65536).collect();
    assert_eq!(finish(echo, &bytes).1, bytes);
}

#[test]
fn effectful_example_serves_the_requested_version_and_keeps_its_policy_pure() {
    let dir = tempdir().unwrap();
    let bin = dir.path().join("server");
    let src = Path::new("examples/http-effects.oil");
    assert!(
        Command::new(env!("CARGO_BIN_EXE_oil"))
            .arg("test")
            .arg(src)
            .status()
            .unwrap()
            .success()
    );
    build_server(src, &bin, None);
    let (_server, addr) = Server::start(&bin, &["0", "v2"]);
    for (method, path, status, body) in [
        ("GET", "/version", "200 OK", "v2"),
        ("GET", "/version?v2", "200 OK", "v2"),
        ("GET", "/version?v1", "409 Conflict", "v2"),
        ("HEAD", "/version?v1", "409 Conflict", ""),
        (
            "POST",
            "/version",
            "405 Method Not Allowed",
            "use GET or HEAD",
        ),
        ("GET", "/missing", "404 Not Found", "not found"),
    ] {
        let request = format!("{method} {path} HTTP/1.0\r\n\r\n");
        let (headers, received) = finish(connect(addr), request.as_bytes());
        assert!(
            headers.starts_with(&format!("HTTP/1.1 {status}\r\n")),
            "{headers}"
        );
        assert_eq!(received, body.as_bytes());
        if method == "HEAD" {
            assert!(headers.contains("Content-Length: 2\r\n"));
        }
    }
}
