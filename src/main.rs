mod project;
use oil_lang::emit::Target;
use oil_lang::{check, describe, diagnostic, emit, eval, format, report, report_parsed, syntax};
use project::Project;
use serde_json::{Value, json};
use std::{
    env, fs,
    io::{self, BufRead, Read, Write},
    path::{Path, PathBuf},
    process::{Command, ExitCode, Stdio},
};
use syntax::{Error, Module, Result};

const HELP: &str = concat!(
    "Oil ",
    env!("CARGO_PKG_VERSION"),
    "  ·  checked systems kernels

  oil check SOURCE [--json]                  validate a module
  oil fmt SOURCE [--check]                   format to stdout or verify formatting
  oil test SOURCE [--json]                  run pure test_* functions
  oil eval SOURCE FN [ARGS...]              evaluate a pure function directly
  oil run SOURCE [-- ARGS...]               build and run a native program
  oil build SOURCE -o FILE [--target KIND]   native executable (default), wasm, object or header
      [--host FILE] [--lib NAME]             link trusted native support into a native executable
      [--gc-sections]                       discard unused sections linking a Linux executable
  oil describe                              print the language contract as JSON
  oil serve                                 check JSON requests, one per line

SOURCE may be - for stdin. Native main() returns unit or a status in u64[0..=255].
Use export fn for wasm, a position-independent C object or its matching C/C++ header.
Use export native fn for the C interface only, including borrowed bytes inputs
and flat records of numbers or booleans returned through caller-owned storage."
);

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

fn build(
    fs: &Module,
    target: Target,
    dest: &Path,
    header: Option<&Path>,
    libs: &[&str],
    gc_sections: bool,
) -> Result<()> {
    if gc_sections && (target != Target::Native || !cfg!(target_os = "linux")) {
        return Err(Error::new(
            0,
            "E091",
            "--gc-sections requires a Linux native executable",
        ));
    }
    if target != Target::Native && (header.is_some() || !libs.is_empty()) {
        return Err(Error::new(
            0,
            "E091",
            "--host and --lib require a native executable",
        ));
    }
    let code = header.map(fs::read_to_string).transpose().map_err(host)?;
    let output = emit::generate_target(fs, target, code.as_deref())?;
    if !libs.is_empty() && header.is_none() {
        return Err(Error::new(0, "E091", "--lib requires --host"));
    }
    if let Some(path) = header
        && dest
            .canonicalize()
            .is_ok_and(|dst| path.canonicalize().is_ok_and(|src| src == dst))
    {
        return Err(Error::new(
            0,
            "E000",
            "output would overwrite the host header",
        ));
    }
    let dir = dest
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let temp = tempfile::Builder::new()
        .prefix(".oil-")
        .tempdir_in(dir)
        .map_err(host)?;
    let file = temp.path().join("program");
    if target == Target::Header {
        fs::write(&file, output.source).map_err(host)?;
        return fs::rename(file, dest).map_err(host);
    }
    let mut cmd = Command::new("clang");
    cmd.args([
        "-O3",
        "-std=gnu11",
        "-Wno-unused-value",
        "-fbracket-depth=2048",
    ]);
    if let Some(header) = header {
        cmd.arg("-iquote")
            .arg(header.canonicalize().map_err(host)?.parent().unwrap());
    }
    // A Linux object may feed several different hosts. Let each final link
    // choose which exports to retain. Native executables must explicitly opt in.
    if gc_sections || (target == Target::Object && cfg!(target_os = "linux")) {
        cmd.args(["-ffunction-sections", "-fdata-sections"]);
    }
    if gc_sections {
        cmd.arg("-Wl,--gc-sections");
    }
    if target == Target::Object {
        cmd.args(["-fPIC", "-c"]);
    } else if target == Target::Wasm {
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
    for lib in libs {
        if lib.is_empty()
            || !lib
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-' | b'.' | b'+'))
        {
            return Err(Error::new(0, "E091", "invalid library name"));
        }
        cmd.arg(format!("-l{lib}"));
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
        let help = if target == Target::Wasm {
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

fn suite(project: &Project) -> Result<Value> {
    let module = project.parse()?;
    check::check(&module, &mut check::Cache::new())?;
    let mut tests = vec![];
    for f in module.iter().filter(|f| f.name.starts_with("test_")) {
        let (file, src, at) = project.locate(f.at);
        let mut row = json!({"name":f.name,"file":file,"byte":at,"ok":false});
        let result = if f.params.is_empty() && f.needs.is_empty() && f.ret == syntax::Type::Bool {
            eval::run_in_file(&module, f.file, &f.name, &[])
        } else {
            Err(Error::new(
                f.at,
                "E080",
                "expected a pure test with no parameters returning bool",
            ))
        };
        match result {
            Ok(value) if value == b"true" => row["ok"] = json!(true),
            Ok(_) => {
                row["diagnostic"] = diagnostic(src, &Error::new(at, "E081", "test returned false"))
            }
            Err(mut error) => {
                let (origin, source, pos) = project.locate(error.at);
                error.at = pos;
                row["diagnostic"] = diagnostic(source, &error);
                row["diagnostic"]["file"] = json!(origin);
            }
        }
        tests.push(row);
    }
    if tests.is_empty() {
        return Err(Error::new(0, "E082", "no test_* functions found"));
    }
    let passed = tests.iter().filter(|row| row["ok"] == true).count();
    Ok(
        json!({"schema":"oil.test.v1","ok":passed==tests.len(),"passed":passed,
        "failed":tests.len()-passed,"tests":tests,"diagnostics":[]}),
    )
}

fn command(cmd: &str, project: &Project, args: &[String]) -> Result<u8> {
    let fs = project.parse()?;
    if cmd == "fmt" && (args.is_empty() || args == ["--check"]) {
        let formatted = format::module(project.entry())?;
        if !args.is_empty() {
            if formatted != project.entry() {
                eprintln!("formatting differs");
                return Ok(1);
            }
        } else {
            print!("{formatted}");
        }
        return Ok(0);
    }
    // Code generation runs a fresh check to resolve option constructor types.
    if !matches!(cmd, "run" | "build") {
        check::check(&fs, &mut check::Cache::new())?;
    }
    match cmd {
        "check" if args.is_empty() => println!("checked {} functions", fs.len()),
        "eval" if !args.is_empty() => {
            let bytes = eval::run_in_file(&fs, project.entry_file(), &args[0], &args[1..])?;
            let mut out = io::stdout().lock();
            out.write_all(&bytes).map_err(host)?;
            writeln!(out).map_err(host)?;
        }
        "run" if args.is_empty() || args[0] == "--" => {
            let dir = tempfile::tempdir().map_err(host)?;
            let output = dir.path().join("run");
            build(&fs, Target::Native, &output, None, &[], false)?;
            let status = Command::new(output)
                .args(args.iter().skip(1))
                .status()
                .map_err(host)?;
            return Ok(status.code().unwrap_or(1) as u8);
        }
        "build" => {
            let mut output = None;
            let mut target = None;
            let mut header = None;
            let mut libs = vec![];
            let mut gc_sections = false;
            let mut options = args.iter();
            while let Some(key) = options.next() {
                if key == "--gc-sections" {
                    if gc_sections {
                        return Err(Error::new(0, "E000", "duplicate --gc-sections"));
                    }
                    gc_sections = true;
                    continue;
                }
                let v = options.next().ok_or_else(|| Error::new(0, "E000", HELP))?;
                match key.as_str() {
                    "--host" if header.is_none() => header = Some(Path::new(v)),
                    "--lib" => libs.push(v.as_str()),
                    "-o" if output.is_none() => output = Some(PathBuf::from(v)),
                    "--target" if target.is_none() => {
                        target = Some(match v.as_str() {
                            "native" => Target::Native,
                            "wasm" => Target::Wasm,
                            "object" => Target::Object,
                            "header" => Target::Header,
                            _ => return Err(Error::new(0, "E000", HELP)),
                        })
                    }
                    _ => return Err(Error::new(0, "E000", HELP)),
                }
            }
            let output =
                output.ok_or_else(|| Error::new(0, "E000", "set the output path with -o FILE"))?;
            if project.contains(&output) {
                return Err(Error::new(
                    0,
                    "E000",
                    "output would overwrite the source file",
                ));
            }
            build(
                &fs,
                target.unwrap_or(Target::Native),
                &output,
                header,
                &libs,
                gc_sections,
            )?;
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
    let input = input.and_then(|s| Project::load(path, s));
    if cmd == "test" && (opts.is_empty() || opts == ["--json"]) {
        let result = match input {
            Ok(project) => suite(&project).unwrap_or_else(|mut e| {
                let (file, src, pos) = project.locate(e.at);
                e.at = pos;
                let mut d = diagnostic(src, &e);
                d["file"] = json!(file);
                json!({"schema":"oil.test.v1","ok":false,"tests":[],"diagnostics":[d]})
            }),
            Err(e) => {
                json!({"schema":"oil.test.v1","ok":false,"file":path,"tests":[],"diagnostics":[diagnostic("",&host(e))]})
            }
        };
        if opts.is_empty() {
            for test in result["tests"].as_array().unwrap() {
                let name = test["name"].as_str().unwrap();
                if test["ok"] == true {
                    println!("pass  {name}");
                } else {
                    println!(
                        "FAIL  {name}  {}",
                        test["diagnostic"]["message"].as_str().unwrap()
                    );
                }
            }
            if let Some(d) = result["diagnostics"].get(0) {
                eprintln!(
                    "{}  {}",
                    d["code"].as_str().unwrap(),
                    d["message"].as_str().unwrap()
                );
            }
        } else {
            println!("{result}");
        }
        return Ok(if result["ok"] == true { 0 } else { 1 });
    }
    if machine {
        let mut result = match input {
            Ok(project) => {
                let mut report = report_parsed(
                    &project.source,
                    project.parse(),
                    &mut check::Cache::new(),
                    false,
                );
                for section in ["constants", "definitions", "diagnostics"] {
                    if let Some(list) = report.get_mut(section).and_then(Value::as_array_mut) {
                        for item in list {
                            let (path, text, at) =
                                project.locate(item["byte"].as_u64().unwrap_or_default() as usize);
                            item["file"] = json!(path);
                            item["byte"] = json!(at);
                            if section == "diagnostics" {
                                let d = diagnostic(text, &Error::new(at, "", ""));
                                item["line"] = d["line"].clone();
                                item["column"] = d["column"].clone();
                            }
                        }
                    }
                }
                report
            }
            Err(e) => {
                json!({"schema":"oil.check.v1","ok":false,"diagnostics":[diagnostic("",&host(e))]})
            }
        };
        result["file"] = json!(path);
        println!("{result}");
        return Ok(if result["ok"] == true { 0 } else { 1 });
    }
    let project = input?;
    match command(cmd, &project, opts) {
        Ok(code) => Ok(code),
        Err(mut err) => {
            // An unknown eval target came from the command line. Byte zero
            // of the combined source may belong to an imported helper.
            let (path, src, at) = if cmd == "eval" && err.code == "E014" && err.at == 0 {
                (Path::new(path), project.entry(), 0)
            } else {
                project.locate(err.at)
            };
            err.at = at;
            let path = path.display();
            let d = diagnostic(src, &err);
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
