import { readFileSync, writeFileSync } from "node:fs";
import { compile } from "./host.mjs";

const [compiler, source, flag, output] = process.argv.slice(2);
if (process.argv.length !== 6 || flag !== "-o") {
  console.error("Usage: node cli.mjs compiler.wasm source.oil -o new.wasm");
  process.exit(2);
}
try {
  const module = new WebAssembly.Module(readFileSync(compiler));
  const bytes = compile(module, readFileSync(source));
  writeFileSync(output, bytes, { flag: "wx" });
} catch (error) {
  console.error(error.message);
  process.exitCode = 2;
}
