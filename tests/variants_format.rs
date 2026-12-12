use oil_lang::{check, format, syntax};

fn roundtrip(src: &str) -> String {
    let formatted = format::module(src).unwrap();
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let hashes = |text: &str| {
        let module = syntax::parse(text).unwrap();
        check::check(&module, &mut check::Cache::new())
            .unwrap()
            .hashes
    };
    assert_eq!(hashes(src), hashes(&formatted));
    formatted
}

#[test]
fn enum_declarations_and_arms_keep_comments_and_literal_spelling() {
    let src = "enum Choice{Count(u64),// count\nReady(bool),}fn f()->bool{\
               match Choice . Count (007){Choice.Ready(b){b}\n// check count\n\
               Choice . Count (n){n>0}}}";
    assert_eq!(
        roundtrip(src),
        "enum Choice {
    Count(u64), // count
    Ready(bool),
}

fn f() -> bool {
    match Choice.Count(007) {
        Choice.Ready(b) {
            b
        }
        // check count
        Choice.Count(n) {
            n > 0
        }
    }
}
"
    );
}

#[test]
fn enum_is_contextual_and_nested_result_arms_stay_separate() {
    let src = "enum Flag{Set(bool),Code(u64)}record Pair(enum:bool,b:bool);\
               fn enum(a:Flag,p:Pair)->bool{match a{Flag.Set(b){b}Flag.Code(n){\
               match checked_add(n,1){ok(x){x>0}err(e){p.enum}}}}}";
    let formatted = roundtrip(src);
    assert!(
        formatted.contains("}\n\nrecord Pair(enum: bool, b: bool);\nfn enum(a: Flag, p: Pair)")
    );
    assert!(formatted.contains("}\n        Flag.Code(n) {\n            match checked_add(n, 1) {"));
    assert!(formatted.contains("}\n                err(e) {\n                    p.enum"));
}
