"""Black-box fixture trees for the verification plan audit."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from verify import audit


class AuditTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir=HERE)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write("bootstrap/tests/example/verify.sh", "exit 72")
        self.driver("bootstrap/tests/example/verify.sh")

    def write(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n")
        if path.suffix == ".sh":
            path.chmod(0o755)
        return path

    def driver(self, text):
        self.write("scripts/verify.sh", '#!/bin/bash\nset -eu\ncd "$(dirname "$0")/.."\n' + text)

    def check(self, fails=False, **options):
        output = StringIO()
        with redirect_stdout(output):
            failed = audit(self.root, verbose=True, **options)
        self.assertEqual(failed, fails, output.getvalue())
        return output.getvalue()

    def test_new_named_and_standalone_suites(self):
        for path in ("tests/fresh/verify.py", "tools/thing/test_sizes.py", "lib/new/verify-extra.sh",
                     "tests/limits.py", "examples/sample/verify.sh", "models/verify_more.py",
                     "targets/macos/tests/new/verify.py", "targets/wasm/verify-new.mjs"):
            self.write("bootstrap/" + path)
            self.assertIn(f"GAP  bootstrap/{path} (missing)", self.check(True))

    def test_descriptive_oracles_and_private_copies(self):
        path = "bootstrap/lib/new/tests/oracle.py"
        self.write(path, 'if __name__ == "__main__":\n    pass')
        self.write("bootstrap/lib/new/tests/helpers.py", '# if __name__ == "__main__":')
        self.driver(f'bootstrap/tests/example/verify.sh\ncp {path} "$d/copied.py"')
        self.assertIn("GAP  " + path, self.check(True))
        self.driver(f'bootstrap/tests/example/verify.sh\ncp {path} "$d/copied.py"\npython3 "$d/copied.py"')
        self.check()

    def test_direct_invocation_requires_an_executable(self):
        path = "bootstrap/tests/example/verify.sh"
        (self.root / path).chmod(0o644)
        self.assertIn("cannot execute", self.check(True))
        self.driver("bash " + path)
        self.check()

    def test_loop_expansion_and_called_wrappers(self):
        self.write("bootstrap/tests/next/verify.sh", 'exec python3 -IB "$(dirname -- "$0")/verify.py"')
        self.write("bootstrap/tests/next/verify.py", 'raise AssertionError("must never run")')
        self.write("bootstrap/lib/one/verify.sh", 'cd "$(dirname "$0")"\ncheck() { bash tests/verify.sh; }\ncheck')
        self.write("bootstrap/lib/one/tests/verify.sh")
        self.driver('''for suite in example \\
              next; do
            ./bootstrap/tests/"$suite"/verify.sh
        done
        for item in one; do bootstrap/lib/${item}/verify.sh; done''')
        self.check()
        self.write("bootstrap/tests/next/verify.sh", 'echo python3 -IB "$(dirname "$0")/verify.py"')
        self.assertIn("GAP  bootstrap/tests/next/verify.py", self.check(True))

    def test_loop_membership_is_specific_to_body(self):
        self.write("bootstrap/lib/other/verify.sh")
        self.driver('''for suite in example; do bootstrap/tests/"$suite"/verify.sh; done
        for library in other; do echo bootstrap/lib/"$library"/verify.sh; done''')
        self.assertIn("GAP  bootstrap/lib/other/verify.sh", self.check(True))
        self.driver("""for suite in example; do 'bootstrap/tests/$suite/verify.sh'; done""")
        self.assertIn("GAP  bootstrap/tests/example/verify.sh", self.check(True))

    def test_mentions_and_disarmed_commands_do_not_count(self):
        path = "bootstrap/tests/example/verify.sh"
        for command in ("# @", "echo @", "printf '%s' @", "test -x @", "cp @ file", "bash -n @",
                        "env bash -n @", "p=@", "echo 'x; @'", "if false; then @; fi",
                        "false && @", "@ || true", "dead() { @; }", "exit 0\n@", "while false; do @; done",
                        "cat <<'DOC'\n@\nDOC", "trap '@' EXIT", "bash -c 'echo @'"):
            with self.subTest(command=command):
                self.driver(command.replace("@", path))
                self.assertIn("GAP  " + path, self.check(True))

    def test_gated_parent_does_not_cover_default_child(self):
        self.write("bootstrap/tests/example/verify.sh", 'cd "$(dirname "$0")"\npython3 verify.py')
        self.write("bootstrap/tests/example/verify.py")
        self.driver("if [[ -n $EXTRA ]]; then bootstrap/tests/example/verify.sh; fi")
        report = self.check(True)
        self.assertIn("GAP  bootstrap/tests/example/verify.py (only via [[ -n $EXTRA ]])", report)
        self.assertIn("GAP  bootstrap/tests/example/verify.sh", report)

    def test_manual_platform_and_guarded_routes(self):
        self.write("bootstrap/examples/live-stack/verify.py")
        self.write("bootstrap/models/verify_counter.py")
        self.write("bootstrap/targets/macos/verify-ssh.sh")
        self.write("bootstrap/targets/windows/verify-ssh.py")
        self.write("bootstrap/tests/gallery/verify.sh")
        intro = "bootstrap/tests/example/verify.sh\nbash -n bootstrap/targets/macos/verify-ssh.sh\n"
        self.driver(intro + "if [[ -n ${CRUDE_ROOT:-} ]]; then bootstrap/tests/gallery/verify.sh; fi")
        report = self.check()
        self.assertIn("1 conditional, 2 manual, 2 external", report)
        self.assertIn("external  bootstrap/targets/macos/verify-ssh.sh", report)
        self.driver(intro)
        self.assertIn("GAP  bootstrap/tests/gallery/verify.sh", self.check(True))
        self.driver(intro + "bootstrap/tests/gallery/verify.sh")
        self.assertIn("unguarded", self.check(True))

    def test_live_loan_mutations_must_fail_integrated_verification(self):
        calls = "bootstrap/tests/example/verify.sh"
        child = 'exec python3 -IB "$(dirname "$0")/verify.py"'
        for name in ("ownership-probes", "helper-chains", "capture-edge"):
            suite = f"bootstrap/tests/{name}/verify"
            self.write(suite + ".py")
            self.write(suite + ".sh", child + ' "$@"')
            calls += f"\n{suite}.sh"
            self.driver(calls)
            self.assertIn(f"GAP  {suite}.sh --exact", self.check(True))
            calls += " --exact"
            self.driver(calls)
            self.check()
            self.write(suite + ".sh", child)
            self.assertIn(f"GAP  {suite}.py --exact", self.check(True))
            self.write(suite + ".sh", child + ' "$@"')

    def test_expected_flags_must_reach_the_check(self):
        self.write("bootstrap/agent/generate.py")
        self.write("bootstrap/examples/streams/run.sh")
        self.write("bootstrap/tests/obligations/verify.py")
        wrapper = "bootstrap/tests/obligations/verify.sh"
        child = 'exec python3 -IB "$(dirname "$0")/verify.py"'
        self.write(wrapper, child)
        calls = """bootstrap/tests/example/verify.sh
        python3 -IB bootstrap/agent/generate.py --check
        bootstrap/examples/streams/run.sh --check
        bootstrap/tests/obligations/verify.sh --exact"""
        self.driver(calls)
        self.assertIn("GAP  bootstrap/tests/obligations/verify.py --exact", self.check(True))
        self.write(wrapper, child + ' "$@"')
        self.check()
        self.driver(calls.replace(" --check", " # --check").replace(" --exact", ""))
        self.assertIn("GAP  bootstrap/agent/generate.py --check", self.check(True))
        self.assertIn("GAP  bootstrap/examples/streams/run.sh --check", self.check(True))

    def test_checked_python_subprocess(self):
        self.write("bootstrap/agent/profile/generate.py")
        self.driver('bootstrap/tests/example/verify.sh\n'
                    'python3 -IB bootstrap/agent/profile/verify.py "bootstrap/seeds/oil-linux-$host"')
        path = "bootstrap/agent/profile/verify.py"
        call = 'subprocess.run([sys.executable, HERE / "generate.py", "--check"], check=True)'
        self.write(path, 'if __name__ == "__main__":\n    ' + call)
        self.check()
        for bad in (call.replace("True", "False"), "if False:\n    " + call, "def unused():\n    " + call):
            self.write(path, bad)
            self.assertIn("GAP  bootstrap/agent/profile/generate.py --check", self.check(True))

    def test_imported_helpers_are_not_calls(self):
        self.driver("bootstrap/tests/example/verify.sh\npython3 bootstrap/tools/oaddr/verify.py")
        self.write("bootstrap/tools/oaddr/verify_stack.py")
        path = "bootstrap/tools/oaddr/verify.py"
        header = "from verify_stack import verify_frames\n"
        self.write(path, header + "def stale():\n    verify_frames()")
        self.assertIn("GAP  bootstrap/tools/oaddr/verify_stack.py", self.check(True))
        self.write(path, header + "verify_frames()")
        self.check()

    def test_omitted_opt_in_mode_is_visible_but_optional(self):
        path = "bootstrap/lib/bitset/verify.sh"
        self.write(path)
        self.driver(f"bootstrap/tests/example/verify.sh\n{path} # --stress")
        self.assertIn("opt-in flag absent  " + path + " --stress", self.check())
        self.driver(f"bootstrap/tests/example/verify.sh\n{path} --stress")
        self.assertNotIn("opt-in flag absent", self.check())

    def test_wasm_import_needs_a_call(self):
        self.write("bootstrap/targets/wasm/verify-new.mjs", "export function newTests() {}")
        self.write("bootstrap/targets/wasm/verify.sh", 'cd "$(dirname "$0")"\nnode verify.mjs\nnode verify-new.mjs')
        self.driver("bootstrap/tests/example/verify.sh\nbootstrap/targets/wasm/verify.sh")
        main = "bootstrap/targets/wasm/verify.mjs"
        header = 'import { newTests } from "./verify-new.mjs";\n'
        for bad in ("", "// newTests();", "const x = `\nnewTests();\n`", "function dead() {\nnewTests();\n}"):
            self.write(main, header + bad)
            self.assertIn("GAP  bootstrap/targets/wasm/verify-new.mjs", self.check(True))
        self.write(main, header + "newTests(compile, reject);")
        self.check()
        self.write("bootstrap/targets/wasm/verify.sh", 'cd "$(dirname "$0")"\nnode --check verify.mjs')
        self.assertIn("GAP  bootstrap/targets/wasm/verify.mjs", self.check(True))

    def test_reference_requires_matching_build_and_compare_per_target(self):
        self.write("bootstrap/reference/rebuild.sh")
        calls = """bootstrap/tests/example/verify.sh
        bootstrap/reference/rebuild.sh
        for target in linux-x64 linux-arm64; do
            out/reference build bootstrap/oil.oil -o "$dir/$target" --target "$target"
            cmp "$dir/$target" "bootstrap/seeds/oil-$target"
        done"""
        self.driver(calls)
        self.check()
        for bad in (calls.replace(" linux-arm64", ""), calls.replace("cmp ", "echo cmp "),
                    calls.replace('cmp "$dir', 'cmp "$other'), calls.replace("out/reference", "other")):
            self.driver(bad)
            self.assertIn("GAP  scripts/verify.sh reproduce linux-arm64", self.check(True))

    def test_bootstrap_requires_seed_hash_and_two_rebuilds(self):
        self.driver("bootstrap/tests/example/verify.sh\nbootstrap/verify.sh")
        self.write("bootstrap/SHA256SUMS")
        calls = '''cd "$(dirname "$0")"
        sha256sum -c SHA256SUMS
        seed="$PWD/seeds/oil-$host"
        for target in linux-x64 linux-arm64; do
            env -i "$seed" build oil.oil -o "$d/$target" --target "$target"
            cmp "$d/$target" "seeds/oil-$target"
        done'''
        self.write("bootstrap/verify.sh", calls)
        self.check()
        self.write("bootstrap/verify.sh", calls.replace("sha256sum", "echo sha256sum").replace("linux-x64 ", ""))
        report = self.check(True)
        self.assertIn("GAP  bootstrap/SHA256SUMS check", report)
        self.assertIn("GAP  bootstrap/verify.sh reproduce linux-x64", report)

    def test_ci_absence_and_real_invocation(self):
        self.assertIn("no GitHub Actions workflows", self.check())
        self.check(True, require_ci=True)
        self.workflow("uses: actions/checkout@v4\n      - name: full checks\n        run: |\n          bash ./scripts/verify.sh")
        self.assertIn("CI default  bootstrap/tests/example/verify.sh", self.check(require_ci=True))

    def workflow(self, step, trigger="[push, pull_request]", job="runs-on: ubuntu-latest"):
        self.write(".github/workflows/test.yml", f"""name: scripts/verify.sh
on: {trigger}
jobs:
  audit:
    {job}
    steps:
      - {step}""")

    def test_inactive_ci_steps_never_prove_coverage(self):
        for step in ("run: echo scripts/verify.sh", "run: bash -n scripts/verify.sh",
                     "name: scripts/verify.sh\n        uses: actions/checkout@v4",
                     "if: false\n        run: scripts/verify.sh",
                     "run: scripts/verify.sh\n        continue-on-error: true",
                     "run: |\n          # scripts/verify.sh\n          true",
                     "run: scripts/verify.sh\n        working-directory: tools"):
            with self.subTest(step=step):
                self.workflow(step)
                self.assertIn("CI GAP", self.check(True))
        self.workflow("run: scripts/verify.sh", trigger="workflow_dispatch")
        self.check(True)
        self.workflow("run: scripts/verify.sh", job="runs-on: ubuntu-latest\n    if: false")
        self.check(True)

    def test_ci_and_driver_are_independent(self):
        self.write("bootstrap/tools/more/verify.py")
        self.workflow("run: bootstrap/tests/example/verify.sh")
        self.driver("bootstrap/tests/example/verify.sh\npython3 bootstrap/tools/more/verify.py")
        report = self.check(True)
        self.assertIn("CI GAP  bootstrap/tools/more/verify.py", report)
        self.assertNotIn("local GAP", report)
        self.driver("bootstrap/tests/example/verify.sh")
        self.workflow("run: |\n          scripts/verify.sh\n          python3 bootstrap/tools/more/verify.py")
        report = self.check(True)
        self.assertIn("local GAP  bootstrap/tools/more/verify.py", report)
        self.assertNotIn("CI GAP", report)

    def test_deterministic_and_reports_missing_file(self):
        self.driver("bootstrap/tests/example/verify.sh\nbootstrap/tests/missing/verify.sh")
        report = self.check(True)
        self.assertIn("calls absent bootstrap/tests/missing/verify.sh", report)
        self.assertEqual(report, self.check(True))


if __name__ == "__main__":
    unittest.main()
