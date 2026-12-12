use oil_lang::{check::Cache, eval, report, syntax};
use std::{fs, process::Command};
use tempfile::tempdir;

fn reject(marked: &str, code: &str) {
    let result = report(&marked.replace('@', ""), &mut Cache::new(), true);
    let error = &result["diagnostics"][0];
    assert_eq!(error["code"], code, "{marked}: {result}");
    assert_eq!(
        error["byte"],
        marked.find('@').unwrap(),
        "{marked}: {result}"
    );
    if code == "E041" {
        assert_eq!(error["message"], "divisor may be zero");
        assert_eq!(error["help"], "Guard the divisor with 'if d != 0'.");
    }
}

#[test]
fn unsigned_results_agree_with_checked_arithmetic_at_both_ends_of_u64() {
    let values = [
        0u64,
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        1 << 32,
        1 << 63,
        u64::MAX - 1,
        u64::MAX,
    ];
    for a in values {
        for b in values {
            for (op, answer) in [
                ('+', a.checked_add(b)),
                ('-', a.checked_sub(b)),
                ('*', a.checked_mul(b)),
                ('/', a.checked_div(b)),
                ('%', a.checked_rem(b)),
                ('&', Some(a & b)),
                ('^', Some(a ^ b)),
                ('|', Some(a | b)),
            ] {
                let Some(n) = answer else {
                    let code = if matches!(op, '/' | '%') {
                        "E041"
                    } else {
                        "E040"
                    };
                    reject(&format!("fn f()->u64{{{a}@{op}{b}}}"), code);
                    continue;
                };
                let source = format!("fn f()->u64[{n}..={n}]{{{a}{op}{b}}}");
                let result = report(&source, &mut Cache::new(), true);
                assert_eq!(result["ok"], true, "{source}: {result}");
                let module = syntax::parse(&source).unwrap();
                assert_eq!(
                    eval::run(&module, "f", &[]).unwrap(),
                    n.to_string().as_bytes()
                );
            }
        }
    }
}

#[test]
fn exact_divisors_flow_through_parameters_and_branch_guards() {
    let source = "
        fn inline()->u64[1..=1]{1/(3%2)}
        fn low(a:u64[7..=7])->u64[1..=1]{a&1}
        fn q(x:u64)->u64[1..=1]{
            if x==7 {let d=x&1; low(x)/d} else {inline()}
        }";
    let result = report(source, &mut Cache::new(), true);
    assert_eq!(result["ok"], true, "{result}");
    let module = syntax::parse(source).unwrap();
    for arg in ["7", "0"] {
        assert_eq!(eval::run(&module, "q", &[arg.into()]).unwrap(), b"1");
    }
    reject("fn f(x:u64)->u64{if x==7{let n=1/(x&1);};1@/(x&1)}", "E041");
}

#[test]
fn wider_operands_and_zero_results_still_require_proofs() {
    for (op, left, right) in [('%', 1, 0), ('&', 0, 0), ('^', 3, 3), ('|', 3, 3)] {
        for (expr, n) in [(format!("x{op}2"), left), (format!("2{op}x"), right)] {
            reject(
                &format!("fn @f(x:u8[1..=3])->u64[{n}..={n}]{{{expr}}}"),
                "E020",
            );
        }
    }
    for expr in ["2%2", "1&2", "3^3", "0|0"] {
        reject(&format!("fn @f()->u64[1..=1]{{{expr}}}"), "E020");
        for op in ['/', '%'] {
            reject(&format!("fn f()->u64{{1@{op}({expr})}}"), "E041");
        }
    }
    for expr in ["x%2", "1&x", "x^2", "x|0"] {
        reject(&format!("fn f(x:u8[0..=3])->u64{{1@/({expr})}}"), "E041");
    }
    // Grouped expressions retain the opening parenthesis as their location.
    reject("fn f()->u64{@((18446744073709551614|1)+1)&0}", "E040");
    reject("fn f()->u64{@(0-(3%2))*0}", "E040");
    reject("fn f()->u64{@((9223372036854775808^1)*2)%1}", "E040");
}

#[test]
fn singleton_calls_still_run_once_in_source_order() {
    let source = "
        const Full:u64=18446744073709551615;
        const Top:u64=9223372036854775808;
        fn left()->u64[Full..=Full] needs{stdout}{print(11); Full}
        fn right()->u64[Top..=Top] needs{stdout}{print(22); Top}
        fn mix(x:u64[Full..=Full])->u64[Full..=Full] needs{stdout}{
            let low:u64=left()%right();
            print(low);
            (x & low) | (x ^ low)
        }
        fn main()->unit needs{stdout}{print(mix(Full))}";
    let dir = tempdir().unwrap();
    let path = dir.path().join("main.oil");
    fs::write(&path, source).unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_oil"))
        .arg("run")
        .arg(path)
        .output()
        .unwrap();
    assert!(out.status.success(), "{out:?}");
    assert_eq!(
        out.stdout,
        b"11\n22\n9223372036854775807\n18446744073709551615\n"
    );
}
