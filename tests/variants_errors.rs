use oil_lang::{check::Cache, report};
use serde_json::Value;

const CHOICE: &str = "enum Choice { Count(u64), Ready(bool) }";

fn reject(src: &str, code: &str) -> Value {
    let mut result = report(src, &mut Cache::new(), false);
    assert_eq!(result["ok"], false, "{src}: {result}");
    assert_eq!(result["diagnostics"][0]["code"], code, "{src}: {result}");
    result["diagnostics"][0].take()
}

#[test]
fn enum_declarations_require_distinct_names_and_one_scalar_payload() {
    for decl in [
        "enum Empty {}",
        "enum lower { Value(u64) }",
        "enum Bad { lower(u64) }",
        "enum Bad { Value(u64), Value(bool) }",
        "enum Bad { Value() }",
        "enum Bad { Value(u64, bool) }",
        "enum Bad { Value(bytes) }",
        "enum Bad { Value(u64[1..=3]) }",
        "enum Bad { Value(result) }",
        "enum Bad { Value(Choice) }",
        "enum Choice { More(u64) }",
        "record Choice(x:u64);",
        "record R(x:u64); enum R { Value(u64) }",
    ] {
        reject(&format!("{CHOICE} {decl} fn f()->unit{{}}"), "E002");
    }
    reject(&format!("{CHOICE} fn Choice()->unit{{}}"), "E010");
}

#[test]
fn constructors_and_matches_respect_nominal_types() {
    let types = format!("{CHOICE} enum Other {{ Count(u64), Ready(bool) }}");
    for (body, code) in [
        ("fn f()->Choice{Missing.Count(1)}", "E002"),
        ("fn f()->Choice{Choice.Count()}", "E002"),
        ("fn f()->Choice{Choice.Count(1,2)}", "E002"),
        ("fn f()->Choice{Choice.Count(false)}", "E020"),
        ("fn f()->Choice{Choice.Ready(1)}", "E020"),
        ("fn f(c:Choice)->u64{c.Count}", "E023"),
        ("fn f(c:Choice)->result{let n=try c;ok(n)}", "E020"),
        ("fn f(c:Choice)->u64{match c{ok(x){x}err(y){y}}}", "E020"),
        (
            "fn f()->u64{match ok(1){Choice.Count(n){n}Choice.Ready(b){0}}}",
            "E020",
        ),
        (
            "fn f(c:Choice)->u64{match c{Choice.Count(n){n}Other.Ready(b){0}}}",
            "E020",
        ),
        (
            "fn f(c:Choice)->Choice{fold i in range(2) with x=c{Other.Count(i)}}",
            "E020",
        ),
    ] {
        reject(&format!("{types} {body}"), code);
    }
    let err = reject(&format!("{types} fn f()->Choice{{Other.Count(0)}}"), "E020");
    assert_eq!(err["message"], "expected Choice, found Other");
}

#[test]
fn unknown_duplicate_and_missing_variants_are_named() {
    for (body, variant, at) in [
        ("Choice.Gone(0)", "Gone", "Gone"),
        (
            "match c{Choice.Count(n){n}Choice.Gone(b){0}}",
            "Gone",
            "Gone",
        ),
        (
            "match c{Choice.Count(n){n}Choice.Count(m){m}}",
            "Count",
            "Choice.Count(m)",
        ),
        ("match c{Choice.Count(n){n}}", "Ready", "match"),
    ] {
        let src = format!("{CHOICE} // λ\nfn f(c:Choice)->u64{{{body}}}");
        let err = reject(&src, "E024");
        let msg = err["message"].as_str().unwrap();
        assert!(msg.contains("Choice") && msg.contains(variant), "{err}");
        assert_eq!(err["byte"], src.find(at).unwrap(), "{err}");
        assert_eq!(err["line"], 2, "{err}");
    }
    let src = "enum Step { Idle(bool), Run(u64), Fail(u64) }
               fn f(s:Step)->u64{match s{Step.Run(n){n}}}";
    let err = reject(src, "E024");
    let msg = err["message"].as_str().unwrap();
    assert!(
        msg.contains("Step.Idle") && msg.contains("Step.Fail"),
        "{err}"
    );
    assert!(!msg.contains("Step.Run"), "{err}");
}

#[test]
fn each_arm_checks_its_own_binding_result_and_effects() {
    for (expr, code) in [
        ("match c{}", "E002"),
        ("match c{Choice.Count(){0}Choice.Ready(b){0}}", "E002"),
        ("match c{Choice.Count(c){c}Choice.Ready(b){0}}", "E010"),
        ("match c{Choice.Count(n){n}Choice.Ready(b){n}}", "E014"),
        ("match c{Choice.Count(n){n}Choice.Ready(b){b}}", "E020"),
        ("match c{Choice.Count(n){1/n}Choice.Ready(b){0}}", "E041"),
        (
            "match Choice.Count(argc()){Choice.Count(n){n}Choice.Ready(b){0}}",
            "E030",
        ),
        (
            "match Choice.Count(1){Choice.Count(n){n}Choice.Ready(b){argc()}}",
            "E030",
        ),
        ("match c{Choice.Count(n){n}Choice.Ready(b){f(c)}}", "E013"),
    ] {
        reject(&format!("{CHOICE} fn f(c:Choice)->u64{{{expr}}}"), code);
    }
}

#[test]
fn enum_values_cannot_cross_host_interfaces() {
    for (func, code) in [
        ("fn main()->Choice{Choice.Count(0)}", "E011"),
        ("export fn f(c:Choice)->bool{true}", "E012"),
        ("export fn f()->Choice{Choice.Count(0)}", "E012"),
        ("extern fn f(c:Choice)->u64 needs{native};", "E090"),
        ("extern fn f()->Choice needs{native};", "E090"),
        (
            r#"fn handle(c:Choice)->response{http_text(200,"ok")}
            fn f()->result needs{network}{http_serve(0,handle)}"#,
            "E092",
        ),
    ] {
        reject(&format!("{CHOICE} {func}"), code);
    }
}
