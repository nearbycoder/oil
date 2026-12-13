"""Run the same in-memory modules in V8 on Node and a local Chromium file page."""
import base64
import html
import json
import os
import re
import shutil
import subprocess


def exercise(root, images, expected, chrome):
    files = {name: base64.b64encode(images[name]).decode() for name in expected}
    source = "const files = " + json.dumps(files) + ";\n" + """
const results = {};
for (const [name, encoded] of Object.entries(files)) {
    const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
    const module = new WebAssembly.Module(bytes);
    const output = [];
    const instance = new WebAssembly.Instance(module, {oil: {emit_byte: b => output.push(b)}});
    instance.exports.main();
    results[name] = {imports: WebAssembly.Module.imports(module), stdout: String.fromCharCode(...output)};
}
"""
    env = dict(PATH=os.defpath, HOME=str(root / "home"), TMPDIR=str(root), LC_ALL="C")
    node = subprocess.run([shutil.which("node"), "--input-type=module", "-"], cwd=root, env=env,
                          input=source + "console.log(JSON.stringify(results));", text=True,
                          check=True, capture_output=True, timeout=30)
    result = json.loads(node.stdout)
    imports = [dict(module="oil", kind="function", name="emit_byte")]
    assert result == {name: dict(stdout=stdout, imports=imports) for name, stdout in expected.items()}
    if chrome:
        page = root / "modules.html"
        page.write_text('<!doctype html><pre id="proof"></pre><script>\n' + source +
                        'document.getElementById("proof").textContent = JSON.stringify(results);</script>')
        args = [chrome, "--headless", "--disable-gpu", "--disable-background-networking", "--no-first-run",
                "--disable-sync", "--host-resolver-rules=MAP * ~NOTFOUND", "--dump-dom",
                f"--user-data-dir={root / 'profile'}", page.as_uri()]
        browser = subprocess.run(args, cwd=root, env=env, text=True, capture_output=True, timeout=60)
        match = re.search(r'<pre id="proof">(.+?)</pre>', browser.stdout)
        assert browser.returncode == 0 and match, browser.stderr[-2000:]
        assert json.loads(html.unescape(match[1])) == result
    return result
