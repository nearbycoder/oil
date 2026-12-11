// The worker owns one instance. Only offsets into the input and output buffers
// cross the ABI. No host calls, JS code evaluation or server are required.
use crate::{check, diagnostic, eval, format, report, syntax};
use serde_json::{Value, json};
use std::cell::RefCell;

#[derive(Default)]
struct Session {
    input: Vec<u8>,
    output: Vec<u8>,
    cache: check::Cache,
}
thread_local!(static SESSION: RefCell<Session> = RefCell::default());

#[unsafe(no_mangle)]
pub extern "C" fn prepare(len: usize) -> *mut u8 {
    SESSION.with_borrow_mut(|s| {
        if len > 131072 {
            return std::ptr::null_mut();
        }
        s.input.resize(len, 0);
        s.input.as_mut_ptr()
    })
}

fn request(s: &mut Session) -> Value {
    let req: Value = serde_json::from_slice(&s.input).unwrap_or_default();
    let src = req["source"].as_str().unwrap_or("");
    let mut res = report(src, &mut s.cache, false);
    if res["ok"] != true {
        return res;
    }
    let response = match req["action"].as_str() {
        Some("format") => format::module(src),
        Some("eval") => {
            let name = req["name"].as_str().unwrap_or("demo");
            let args: Vec<String> = serde_json::from_value(req["args"].clone()).unwrap_or_default();
            syntax::parse(src)
                .and_then(|fs| eval::run(&fs, name, &args))
                .map(|b| String::from_utf8_lossy(&b).into_owned())
        }
        _ => return res,
    };
    match response {
        Ok(value) => res["output"] = json!(value),
        Err(err) => {
            res["ok"] = json!(false);
            res["diagnostics"] = json!([diagnostic(src, &err)]);
        }
    }
    res
}

#[unsafe(no_mangle)]
pub extern "C" fn execute() -> *const u8 {
    SESSION.with_borrow_mut(|s| {
        s.output = request(s).to_string().into_bytes();
        s.output.as_ptr()
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn output_len() -> usize {
    SESSION.with_borrow(|s| s.output.len())
}
