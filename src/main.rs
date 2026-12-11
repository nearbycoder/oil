mod check;
mod emit;
mod eval;
mod format;
mod syntax;

use serde_json::{Value, json};
use std::{
    env, fs,
    io::{self, BufRead, Read, Write},
    path::{Path, PathBuf},
    process::{Command, ExitCode, Stdio},
};
use syntax::{Error, Function, Result};

const HELP: &str = "Oil 0.1  ·  checked systems kernels

  oil check SOURCE [--json]                  validate a module
  oil fmt SOURCE                            format to stdout
  oil eval SOURCE FN [ARGS...]              evaluate a pure function directly
  oil run SOURCE                            build and run a native program
  oil build SOURCE -o FILE [--target wasm]   emit native code or a Wasm module
  oil describe                              print the language contract as JSON
  oil serve                                 check JSON requests, one per line

SOURCE may be - for stdin. Native programs start at fn main() -> unit.";

fn describe() -> Value {
    let ops = check::BUILTINS
        .iter()
        .map(|b| {
            let args = b.args.iter().map(ToString::to_string).collect::<Vec<_>>();
            let needs: &[&str] = if b.name == "blocks512" { &["fs"] } else { &[] };
            json!({"name":b.name, "args":args, "returns":b.result.to_string(), "needs":needs})
        })
        .collect::<Vec<_>>();
    json!({
        "schema":"oil.language.v1", "version":env!("CARGO_PKG_VERSION"),
        "builtins": ops,
        "special":[
            "print(bytes|u64|bool) -> unit needs { stdout }",
            "write(bytes|u64|bool) -> unit needs { stdout }",
            "at(bytes, proven_index) -> u64[0..=255]"
        ],
        "sources":{
            "lines()":"bytes / stdin", "json_lines()":"json / stdin", "walk()":"entry / fs",
            "range(u64)":"u64", "bytes(bytes)":"u64[0..=255]"
        },
        "guide":include_str!("../llms.txt")
    })
}
fn diagnostic(src: &str, err: &Error) -> Value {
    let prefix = &src[..err.at];
    let line = prefix.bytes().filter(|&b| b == b'\n').count() + 1;
    let column = prefix.rsplit('\n').next().unwrap().chars().count() + 1;
    json!({"code":err.code,"message":err.message,"help":err.help,"byte":err.at,"line":line,"column":column})
}
fn report(src: &str, cache: &mut check::Cache, summary: bool) -> Value {
    let result = syntax::parse(src).and_then(|fs| Ok((check::check(&fs, cache)?, fs)));
    match result {
        Ok((checked, fs)) => {
            if summary {
                return json!({"schema":"oil.check.v1","ok":true,"count":fs.len(),
                    "reused":checked.reused,"diagnostics":[]});
            }
            let defs = fs
                .iter()
                .map(|f| {
                    let params = f
                        .params
                        .iter()
                        .map(|(n, t)| json!({"name":n,"type":t.to_string()}))
                        .collect::<Vec<_>>();
                    json!({"name":f.name,"byte":f.at,"export":f.export,"params":params,
                    "returns":f.ret.to_string(),"needs":f.needs,"calls":f.calls,
                    "hash":checked.hashes[&f.name].to_hex().as_str()})
                })
                .collect::<Vec<_>>();
            json!({"schema":"oil.check.v1","ok":true,"reused":checked.reused,"definitions":defs,"diagnostics":[]})
        }
        Err(err) => {
            json!({"schema":"oil.check.v1","ok":false,"diagnostics":[diagnostic(src,&err)]})
        }
    }
}
fn serve() -> io::Result<()> {
    let mut cache = check::Cache::new();
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let req = serde_json::from_str::<Value>(&line?).unwrap_or(Value::Null);
        let mut reply = match req["source"].as_str() {
            Some(src) => report(src, &mut cache, req["summary"] == true),
            None => {
                json!({"schema":"oil.check.v1","ok":false,"diagnostics":[{"code":"E000","message":"expected a JSON object with a source string"}]})
            }
        };
        reply["id"] = req["id"].clone();
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
fn host(err: io::Error) -> Error {
    Error::new(0, "E060", err.to_string())
}

fn build(fs: &[Function], wasm: bool, dest: &Path) -> Result<()> {
    let output = emit::generate(fs, wasm)?;
    let dir = dest
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let temp = tempfile::Builder::new()
        .prefix(".oil-")
        .tempdir_in(dir)
        .map_err(host)?;
    let file = temp.path().join("program");
    let mut cmd = Command::new("clang");
    cmd.args([
        "-O3",
        "-std=gnu11",
        "-Wno-unused-value",
        "-fbracket-depth=2048",
    ]);
    if wasm {
        cmd.args([
            "--target=wasm32",
            "-nostdlib",
            "-Wl,--no-entry",
            "-Wl,--strip-all",
        ]);
    }
    cmd.args(["-x", "c", "-", "-o"]).arg(&file);
    if output.json {
        cmd.arg("-lyyjson");
    }
    let mut child = cmd
        .stdin(Stdio::piped())
        .spawn()
        .map_err(|e| Error::new(0, "E060", format!("could not start clang: {e}")))?;
    let sent = child
        .stdin
        .take()
        .unwrap()
        .write_all(output.source.as_bytes());
    if !child.wait().map_err(host)?.success() {
        let help = if wasm {
            "Check that Clang supports wasm32 and wasm-ld is on PATH."
        } else if output.json {
            "Check Clang and install the yyjson development library."
        } else {
            "Check Clang and the POSIX development headers."
        };
        return Err(Error::new(0, "E061", "native toolchain failed").hint(help));
    }
    sent.map_err(host)?;
    fs::rename(file, dest).map_err(host)
}

fn command(cmd: &str, src: &str, path: &str, args: &[String]) -> Result<u8> {
    let fs = syntax::parse(src)?;
    if cmd == "fmt" && args.is_empty() {
        print!("{}", format::module(src)?);
        return Ok(0);
    }
    check::check(&fs, &mut check::Cache::new())?;
    match cmd {
        "check" if args.is_empty() => println!("checked {} functions", fs.len()),
        "eval" if !args.is_empty() => {
            let bytes = eval::run(&fs, &args[0], &args[1..])?;
            let mut out = io::stdout().lock();
            out.write_all(&bytes).map_err(host)?;
            writeln!(out).map_err(host)?;
        }
        "run" if args.is_empty() => {
            let dir = tempfile::tempdir().map_err(host)?;
            let output = dir.path().join("run");
            build(&fs, false, &output)?;
            let status = Command::new(output).status().map_err(host)?;
            return Ok(status.code().unwrap_or(1) as u8);
        }
        "build" => {
            let mut output = None;
            let mut wasm = false;
            for pair in args.chunks(2) {
                match pair {
                    [k, v] if k == "-o" && output.is_none() => output = Some(PathBuf::from(v)),
                    [k, v] if k == "--target" && v == "wasm" => wasm = true,
                    [k, v] if k == "--target" && v == "native" => wasm = false,
                    _ => return Err(Error::new(0, "E000", HELP)),
                }
            }
            let output =
                output.ok_or_else(|| Error::new(0, "E000", "set the output path with -o FILE"))?;
            if path != "-"
                && let Ok(dest) = output.canonicalize()
                && Some(dest) == Path::new(path).canonicalize().ok()
            {
                return Err(Error::new(
                    0,
                    "E000",
                    "output would overwrite the source file",
                ));
            }
            build(&fs, wasm, &output)?;
        }
        _ => return Err(Error::new(0, "E000", HELP)),
    }
    Ok(0)
}

fn cli() -> io::Result<u8> {
    let args = env::args().skip(1).collect::<Vec<_>>();
    match args.first().map(String::as_str) {
        None | Some("-h" | "--help") => {
            println!("{HELP}");
            return Ok(0);
        }
        Some("--version") => {
            println!("oil {}", env!("CARGO_PKG_VERSION"));
            return Ok(0);
        }
        Some("describe") => {
            println!("{}", describe());
            return Ok(0);
        }
        Some("serve") => {
            serve()?;
            return Ok(0);
        }
        _ => {}
    }
    let [cmd, path, opts @ ..] = args.as_slice() else {
        eprintln!("{HELP}");
        return Ok(2);
    };
    let machine = cmd == "check" && opts == ["--json"];
    let input = if path == "-" {
        let mut s = String::new();
        io::stdin().read_to_string(&mut s).map(|_| s)
    } else {
        fs::read_to_string(path)
    };
    if machine {
        let mut result = match input {
            Ok(src) => report(&src, &mut check::Cache::new(), false),
            Err(e) => {
                json!({"schema":"oil.check.v1","ok":false,"diagnostics":[diagnostic("",&host(e))]})
            }
        };
        result["file"] = json!(path);
        println!("{result}");
        return Ok(if result["ok"] == true { 0 } else { 1 });
    }
    let src = input?;
    match command(cmd, &src, path, opts) {
        Ok(code) => Ok(code),
        Err(err) => {
            let d = diagnostic(&src, &err);
            eprintln!(
                "{path}:{}:{}  {}  {}",
                d["line"], d["column"], err.code, err.message
            );
            if !matches!(err.code, "E000" | "E060" | "E061") {
                let start = src[..err.at].rfind('\n').map_or(0, |i| i + 1);
                let line = src[start..].split('\n').next().unwrap();
                if !line.is_empty() && line.len() <= 180 && !line.chars().any(char::is_control) {
                    let pad = " ".repeat(src[start..err.at].chars().count());
                    eprintln!("  │ {line}\n  │ {pad}^");
                }
            }
            if let Some(help) = err.help {
                eprintln!("  help  {help}")
            }
            Ok(1)
        }
    }
}
fn main() -> ExitCode {
    match cli() {
        Ok(code) => ExitCode::from(code),
        Err(e) => {
            eprintln!("oil: {e}");
            ExitCode::from(2)
        }
    }
}
