use std::{
    io::Write,
    process::{Command, Stdio},
};

fn oil(source: &str, args: &[&str]) -> String {
    let mut child = Command::new(env!("CARGO_BIN_EXE_oil"))
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(source.as_bytes())
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    String::from_utf8(out.stdout).unwrap()
}

#[test]
fn eval_and_native_agree_on_reordered_arms_and_nested_results() {
    let source = r#"
        enum Event { Count(u64), Flag(bool), Failure(u64) }
        record Reading(value: u64);

        fn enum(n: u64) -> Event {
            match checked_sub(n, 1) {
                ok(m) { if m < 2 { Event.Flag(m == 1) } else { Event.Count(n) } }
                err(code) { Event.Failure(code) }
            }
        }
        fn decode(event: Event) -> u64 {
            match event {
                Event.Flag(x) { if x { 7 } else { 8 } }
                Event.Failure(x) {
                    match checked_div(100, x) { ok(value) { value } err(code) { 0 } }
                }
                Event.Count(x) { Reading(x).value }
            }
        }
        fn score(n: u64) -> u64 {
            let enum: Event = enum(n);
            decode(enum)
        }
        fn main() -> unit needs {stdout} {
            for i in range(4) { print(score(i)) };
            print(score(18446744073709551615))
        }
    "#;
    let mut expected = String::new();
    for (input, value) in [(0, 100), (1, 8), (2, 7), (3, 3), (u64::MAX, u64::MAX)] {
        let result = oil(source, &["eval", "-", "score", &input.to_string()]);
        assert_eq!(result, format!("{value}\n"));
        expected.push_str(&result);
    }
    assert_eq!(oil(source, &["run", "-"]), expected);
}

#[test]
fn fold_changes_variant_and_preserves_the_payload_type() {
    let source = r#"
        enum Step { Count(u64), Active(bool) }
        fn pulse(n: u64) -> Step {
            fold i in range(n) with state = Step.Count(0) {
                match state {
                    Step.Count(x) { Step.Active(x == 0) }
                    Step.Active(x) { Step.Count(if x { i } else { 0 }) }
                }
            }
        }
        fn main() -> unit needs {stdout} {
            for i in range(5) {
                match pulse(i) {
                    Step.Active(v) { print(v) }
                    Step.Count(v) { print(v) }
                }
            }
        }
    "#;
    for (input, value) in [
        ("0", "Count(0)"),
        ("1", "Active(true)"),
        ("2", "Count(1)"),
        ("3", "Active(false)"),
        ("4", "Count(0)"),
    ] {
        assert_eq!(
            oil(source, &["eval", "-", "pulse", input]),
            format!("Step.{value}\n")
        );
    }
    assert_eq!(oil(source, &["run", "-"]), "0\ntrue\n1\nfalse\n0\n");
}

#[test]
fn match_joins_ranges_but_only_evaluates_the_selected_arm() {
    let source = r#"
        enum Switch { Value(bool) }
        enum Input { Value(u64), UseDefault(bool) }
        fn divide() -> u64[2..=6] {
            let input = match Switch.Value(false) {
                Switch.Value(on) { Input.UseDefault(on) }
            };
            let divisor = match input {
                Input.Value(n) { while true {}; 3 }
                Input.UseDefault(b) { if b { 1 } else { 2 } }
            };
            6 / divisor
        }
    "#;
    // The evaluator's fuel limit would reject eager evaluation of the unused arm.
    assert_eq!(oil(source, &["eval", "-", "divide"]), "3\n");
}

#[test]
fn native_runs_the_scrutinee_payload_and_selected_arm_once_in_order() {
    let source = r#"
        enum Trace { Skip(bool), Emit(u64) }
        fn tick() -> u64 needs {stdout} { write("payload "); 42 }
        fn choose() -> Trace needs {stdout} { write("choose "); Trace.Emit(tick()) }
        fn main() -> unit needs {stdout} {
            match choose() {
                Trace.Skip(b) { print(b) }
                Trace.Emit(n) { write("emit "); print(n) }
            }
        }
    "#;
    assert_eq!(oil(source, &["run", "-"]), "choose payload emit 42\n");
}
