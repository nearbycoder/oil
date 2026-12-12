"""Verify explicit dialects, capability boundaries and public call shapes."""
import json
import subprocess


def verify(compiler, library, path):
    # The complete API compiles without fs, env, args or any stream effects.
    pure = [
        'path_kind("C:/a", true)', 'path_volume_end("//h/s", true)',
        'path_rooted("/a", false)', 'path_absolute("/a", false)',
        'path_anchor_end("//h/s", true)', 'path_span("abc", 1, 3)',
        'path_basename("a", false)', 'path_parent("a", false)',
        'path_stem("a.b", false)', 'path_extension("a.b", false)',
    ]
    native = [
        'path_copy("ab", 1, 0, 1)', 'path_index("x", true, 0, 1)',
        'path_replace_extension("x.a", ".b", false, 0, 4)',
        'path_normalize("a", false, 0, 9000, 1)',
        'path_join("a", "b", true, 0, 9000, 3)',
        'path_resolve("/", "b", false, 0, 9000, 2)',
        'path_common("/", "/b", false, 0, 9000, 1)',
        'path_relative("/", "/b", false, 0, 9000, 1)',
        'path_equal("/", "/b", false, 0)',
        'path_is_prefix("/", "/b", false, 0)',
    ]
    tests = [(pure, '', None), (pure + native, 'needs { native }', None)]
    tests.extend(([call], '', 'missing effect') for call in native)
    tests.extend(([call], 'needs { native }', 'invalid arguments') for call in [
        'path_kind("C:", 1)', 'path_normalize(1, false, 0, 10, 1)',
        'path_join("x", "y", true, 0, 9000, false)',
        'path_relative("x", true, true, 0, 9000, 4)',
    ])
    for calls, effects, reason in tests:
        body = '\n'.join(f'let value{i} = {call};' for i, call in enumerate(calls))
        path.write_text(f'fn main() -> unit {effects} {{\n{body}\n}}\n')
        p = subprocess.run([*compiler, 'check', '--json', *library, path],
                           capture_output=True, timeout=15)
        result = json.loads(p.stdout)
        if reason is None:
            if p.returncode or not result['ok']:
                raise AssertionError((calls, result))
        elif p.returncode != 2 or result['ok'] or result['diagnostics'][0]['message'] != reason:
            raise AssertionError((calls, reason, result))
    return len(tests)
