// Keep the generator in one place. Replace the file CLI, its diagnostics
// and the output writer with the in-memory entry point.
import { readFileSync } from "node:fs";

function select(name, skip) {
  const path = new URL(`../../targets/wasm/${name}.oil`, import.meta.url);
  let text = readFileSync(path, "utf8");
  for (const fn of skip) {
    // Top-level closing braces in these sources start in column one.
    const pattern = new RegExp(`^fn ${fn}\\([^\\n]+\\{\\n[\\s\\S]*?^\\}`, "gm");
    const matches = text.match(pattern);
    if (matches?.length !== 1 || /\nfn /.test(matches[0])) {
      throw new Error(`Check declaration boundaries for ${fn} in ${name}.oil`);
    }
    text = text.replace(pattern, "");
  }
  return text;
}

process.stdout.write([
  select("source", ["location_field", "located", "require", "load_source"]),
  select("binary", ["write_module"]),
  select("compile", ["main"]),
  readFileSync(new URL("entry.oil", import.meta.url), "utf8"),
].join("\n"));
