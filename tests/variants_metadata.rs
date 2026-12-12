use oil_lang::{check::Cache, report};
use serde_json::json;

const SOURCE: &str = "
    record Row(value: u64);
    enum Event { Count(u64), Ready(bool) }
    fn value() -> u64 { 42 }
    fn make() -> Event { Event.Count(value()) }
    fn read(e: Event) -> u64 {
        match e { Event.Count(n) { n } Event.Ready(b) { value() } }
    }
";

#[test]
fn reports_nominal_signatures_and_calls_inside_payloads_and_arms() {
    let mut cache = Cache::new();
    let result = report(SOURCE, &mut cache, false);
    assert_eq!(result["ok"], true, "{result}");
    assert_eq!(
        result["enums"],
        json!([{"name":"Event","variants":[
            {"name":"Count","type":"u64"}, {"name":"Ready","type":"bool"}
        ]}])
    );
    assert_eq!(result["records"][0]["name"], "Row");
    let defs = &result["definitions"];
    assert_eq!(defs[1]["returns"], "Event");
    assert_eq!(defs[2]["params"][0]["type"], "Event");
    assert_eq!(defs[1]["calls"], json!(["value"]));
    assert_eq!(defs[2]["calls"], json!(["value"]));
    let changed = report(&SOURCE.replace("42", "24"), &mut cache, true);
    assert_eq!(changed["reused"], 0);
    assert!(changed.get("enums").is_none());
}

#[test]
fn schema_edits_recheck_construction_and_exhaustiveness() {
    let mut cache = Cache::new();
    assert_eq!(report(SOURCE, &mut cache, true)["reused"], 0);
    for (edit, code) in [
        ("Count(bool), Ready(bool)", "E020"),
        ("Count(u64), Ready(bool), Error(u64)", "E024"),
    ] {
        let src = SOURCE.replace("Count(u64), Ready(bool)", edit);
        let error = report(&src, &mut cache, true);
        assert_eq!(error["diagnostics"][0]["code"], code, "{error}");
    }
    // Neither failed request may replace the previous successful check.
    assert_eq!(report(SOURCE, &mut cache, true)["reused"], 3);
    let moved = SOURCE.replace("Count(u64), Ready(bool)", "Ready(bool), Count(u64)");
    assert_eq!(report(&moved, &mut cache, true)["reused"], 0);
}
