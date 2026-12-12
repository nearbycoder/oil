use oil_lang::{check::Cache, eval, report, syntax};

fn accept(src: &str) {
    let result = report(src, &mut Cache::new(), true);
    assert_eq!(result["ok"], true, "{src}: {result}");
}

fn reject(marked: &str, code: &str) {
    let result = report(&marked.replace('@', ""), &mut Cache::new(), true);
    let error = &result["diagnostics"][0];
    assert_eq!(error["code"], code, "{marked}: {result}");
    assert_eq!(
        error["byte"],
        marked.find('@').unwrap(),
        "{marked}: {result}"
    );
}

#[test]
fn both_arms_agree_with_unsigned_differences_at_the_word_boundaries() {
    let values = [0u64, 1, 1 << 63, u64::MAX - 1, u64::MAX];
    for guard in ["b>a", "a<b", "b>=a", "a<=b", "!(a>b)", "!(b<=a)"] {
        let src = format!(
            "fn width(a:u64,b:u64)->u64{{if {guard} {{b-a}} else {{0}}}}
             fn distance(a:u64,b:u64)->u64{{if {guard} {{b-a}} else {{a-b}}}}"
        );
        accept(&src);
        let module = syntax::parse(&src).unwrap();
        for a in values {
            for b in values {
                let args = [a.to_string(), b.to_string()];
                for (name, expected) in
                    [("width", b.saturating_sub(a)), ("distance", b.abs_diff(a))]
                {
                    assert_eq!(
                        eval::run(&module, name, &args).unwrap(),
                        expected.to_string().as_bytes(),
                        "{name}({a},{b}) with {guard}"
                    );
                }
            }
        }
    }
}

#[test]
fn only_strict_order_proves_a_positive_difference() {
    for (strict, weak) in [("b>a", "b>=a"), ("a<b", "a<=b")] {
        accept(&format!(
            "fn f(a:u64,b:u64)->u64{{if {strict} {{1/(b-a)}} else {{a-b}}}}
             fn g(a:u64,b:u64)->u64{{if {weak} {{b-a}} else {{1/(a-b)}}}}"
        ));
        for body in [
            format!("if {weak} {{1@/(b-a)}} else {{0}}"),
            format!("if {strict} {{0}} else {{1@/(a-b)}}"),
        ] {
            reject(&format!("fn f(a:u64,b:u64)->u64{{{body}}}"), "E041");
        }
        for guard in [strict, weak] {
            for body in [
                format!("if {guard} {{a@-b}} else {{0}}"),
                format!("if {guard} {{0}} else {{b@-a}}"),
            ] {
                reject(&format!("fn f(a:u64,b:u64)->u64{{{body}}}"), "E040");
            }
        }
    }
}

#[test]
fn differences_intersect_guard_facts_with_operand_ranges() {
    accept(
        "
        fn overlapping(a:u8[10..=30],b:u8[20..=50])->u8[1..=40]{
            if b>a {b-a} else {1}
        }
        fn disjoint(a:u8[1..=5],b:u8[9..=11])->u8[4..=10]{
            if b>a {b-a} else {4}
        }
        fn same(a:u64,b:u64)->u64[0..=0]{if a==b {a-b} else {b-b}}
        fn otherwise_equal(a:u64,b:u64)->u64[0..=0]{if a!=b {0} else {b-a}}
        fn both(a:u64,b:u64)->u64[0..=0]{if a>=b && b>=a {b-a} else {0}}
        fn touching(a:u8[1..=2],b:u8[0..=1])->u8[0..=0]{if a>b {0} else {a-b}}
    ",
    );
    reject(
        "fn @f(a:u8[10..=30],b:u8[20..=50])->u8[0..=39]{if b>a {b-a} else {0}}",
        "E020",
    );
    reject("fn f(a:u64,b:u64)->u64{if b>a {b-a@+1} else {0}}", "E040");
    reject("fn f(a:u64,b:u64)->u64{if b>=a {b-a@-1} else {0}}", "E040");
    reject(
        "fn f(a:u64,b:u64)->u64{if b==a {1@/(b-a)} else {0}}",
        "E041",
    );
    // Impossible arms must still have valid intervals and check their divisors.
    reject(
        "fn f(a:u8[1..=2],b:u8[0..=1])->u64{if b>a {1@/(b-a)} else {0}}",
        "E041",
    );
    reject("fn f(a:u64)->u64{if a>a {1@/(a-a)} else {0}}", "E041");
}

#[test]
fn strict_facts_reach_only_dominated_expressions() {
    accept(
        "
        enum V{N(u64)}
        fn locals(a:u64,b:u64)->u64{
            let x=a; let y=b;
            if x<y && y>=x {let d=y-x; 1/d} else {0}
        }
        fn logic(a:u64,b:u64)->bool{(a>b && 1/(a-b)>0) || (a<=b || 1/(a-b)==0)}
        fn nested(a:u64,b:u64)->u64{if a>=b {if b<a {a-b-1} else {0}} else {0}}
        fn looped(a:u64,b:u64)->unit{while a>b {let d=1/(a-b); break}}
        fn folded(a:u64,b:u64)->u64{fold i in range(3) with n=a {if n>b {n-b-1} else {n}}}
        fn matched(v:V,b:u64)->u64{match v{V.N(a) if b<a {1/(a-b)} _ {0}}}
    ",
    );
    for body in [
        "if a>b {let d=a-b;}; a@-b",
        "if a>b || b>c {a@-b} else {0}",
        "if a>b && b>c {0} else {b@-a}",
        "if a>b || a@-b>0 {1} else {0}",
        "while a>b {break}; a@-b",
        "fold i in range(3) with n=a {if n>b {let d=n-b;}; n@-b}",
        "match V.N(a){V.N(n) if n>b {n-b} V.N(n) {n@-b}}",
        "match V.N(c){V.N(n) if a>b {a-b} _ {a@-b}}",
    ] {
        let src = format!("enum V{{N(u64)}} fn f(a:u64,b:u64,c:u64)->u64{{{body}}}");
        reject(&src, "E040");
    }
    reject(
        "fn f(a:u64,b:u64)->u64{let x=if a>b {a-b} else {0}; 1@/x}",
        "E041",
    );
    reject(
        "fn f(a:u64,b:u64)->u64{if a>=b {if a>b {a-b} else {1@/(a-b)}} else {0}}",
        "E041",
    );
}

#[test]
fn order_is_specific_to_both_unsigned_bindings() {
    for body in [
        "a@-b",
        "if a!=b {a@-b} else {0}",
        "if a>b {a@-c} else {0}",
        "if a>b {c@-b} else {0}",
        "if a>b {a-b@-c} else {0}",
        "if a>b {a@-wrap_add(b,1)} else {0}",
        "if wrap_add(a,1)>b {a@-b} else {0}",
        "if a>b {let x=c; x@-b} else {0}",
    ] {
        reject(&format!("fn f(a:u64,b:u64,c:u64)->u64{{{body}}}"), "E040");
    }
    reject("fn f(a:bool,b:bool)->u64{if a==b {@a-b} else {0}}", "E020");
    reject(
        "fn f(a:u64,b:u64)->u64{if a>b {let a=@b; a-b} else {0}}",
        "E010",
    );
    reject(
        "fn f(a:u64,b:u64)->u64{if a>b {a-b} else {0}} fn g(a:u64,b:u64)->u64{a@-b}",
        "E040",
    );
}
