import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

// Use the native entry point with explicit files. The Wasm subset passes
// callbacks to deferred plans and uses concrete types for the two helpers.
const main = readFileSync("../../tests/private-functions/main.oil", "utf8")
  .replace(/^use \w+;/gm, "");
const left = `
fn private(private:u64)->u64{wrap_add(private,1)}
fn left(x:u64)->u64{unwrap(first(x,true))}
fn unwrap(n:result)->u64{match n{ok(v){v}err(e){0}}}
export fn first(x:u64,b:bool)->result{run(recover(and_then(defer(start,x),next),fallback),b)}
private fn start(x:u64,b:bool)->result{if b {ok(x)}else{err(x)}}
private fn next(x:u64,b:bool)->result{ok(adjust(x))}
private fn fallback(x:u64,b:bool)->result{ok(101)}
private fn adjust(x:u64)->u64{wrap_add(x,1)} // no final newline`;
const right = `
const FACTOR:u64=2;
fn right(x:u64)->u64{unwrap(second(x,true))}
export fn second(x:u64,b:bool)->result{run(recover(and_then(defer(start,x),next),fallback),b)}
private // modifier
fn adjust(x:u64)->u64{wrap_mul(x,FACTOR)}
private fn start(x:u64,b:bool)->result{if b {ok(adjust(x))}else{err(x)}}
private fn next(x:u64,b:bool)->result{ok(x)}
private fn fallback(x:u64,b:bool)->result{ok(102)}`;

export function privateTests(compile, reject, tmp) {
  const expected = readFileSync(join(tmp, "private"));
  const dest = join(tmp, "invalid-private.wasm");
  function files(parts) {
    return parts.map((text, i) => {
      const path = join(tmp, `private-${i}.oil`);
      writeFileSync(path, text);
      return path;
    });
  }

  for (const mode of [[], ["--runtime"]]) {
    for (const order of [[main, right, left], [left, "", right, main]]) {
      for (const wide of [false, true]) {
        const flags = wide ? ["--wide-results", ...mode, "--locations"] : mode;
        const output = [];
        const { api } = compile("", b => output.push(b), [...flags, ...files(order)]);
        assert.deepEqual(Object.keys(api), order[0] === main
          ? ["main", "second", "first"] : ["first", "second", "main"]);
        api.main();
        assert.deepEqual(Buffer.from(output), expected);
        const ok = n => wide ? [0, n] : 2n * n;
        for (const [fn, success, fallback] of [[api.first, 22n, 101n], [api.second, 42n, 102n]]) {
          assert.deepEqual(fn(21n, 1), ok(success));
          assert.deepEqual(fn(21n, 0), ok(fallback));
        }
      }
    }

    // A shared function can span two inputs. Resolve each call at its own
    // token, even when both belong to the same caller. f160 and f209 collide.
    const head = "private fn f160()->u64{1} export fn probe()->u64{f160()+";
    const tail = "f160()} private fn f209()->u64{41} private fn f160()->u64{f209()}";
    const split = compile("", undefined, [...mode, ...files([head, "", tail])]);
    assert.equal(split.api.probe(), 42n);
    const plain = "fn a()->u64{1} export fn probe()->u64{a()+b()} fn c()->u64{41} fn b()->u64{c()}";
    assert.deepEqual(split.bytes, compile(plain, undefined, mode).bytes);

    function invalid(parts, reason) {
      const i = parts.findIndex(s => s.includes("@"));
      const prefix = parts[i].split("@")[0];
      const offset = Buffer.byteLength([...parts.slice(0, i), prefix].join("\n"));
      const lines = prefix.split("\n");
      const where = `${i + 1}:${lines.length}:${Buffer.byteLength(lines.at(-1)) + 1}`;
      const paths = files(parts.map(s => s.replace("@", "")));
      reject("", `input ${where}: ${reason} ${offset}\n`, [...mode, "--locations", ...paths, "-o", dest]);
      assert(!existsSync(dest));
    }

    const helper = "private fn hidden()->u64{42}";
    const owner = helper + " private fn step(x:u64,s:bool)->result{ok(x)} // end";
    const handler = "expected handler with one or two services returning result<u64, E>";
    for (const [expr, reason] of [
      ["@hidden()", "unknown function"], ["@hidden", "unknown binding"],
      ["defer(step@,4)", handler], ["and_then(defer(base,4),step@)", handler],
      ["recover(defer(base,4),step@)", handler],
    ]) {
      const caller = `fn base(x:u64,s:bool)->result{ok(x)}
fn main()->unit{let text="λ"; let x=${expr};}`;
      invalid([owner, "", caller], reason);
      invalid([caller, owner], reason);
    }
    invalid([head, "@f160()}"], "unknown function");
    invalid(["private fn @main()->unit{}"], "private main");
    invalid([helper + " private fn @hidden()->u64{0}"], "duplicate function");
    for (const prefix of ["", "export "]) {
      const shared = prefix + "fn @hidden()->u64{0}";
      invalid([helper, shared], "duplicate function");
      invalid([shared.replace("@", ""), "private fn @hidden()->u64{0}"], "duplicate function");
    }
    for (const [declaration, reason] of [
      ["const @Name:u64=1;", "duplicate constant"],
      ["record @Name(n:u64);", "duplicate record"],
      ["enum @Name{V(u64)}", "duplicate enum"],
    ]) {
      invalid(["private fn Name()->unit{}", declaration], reason);
      invalid([declaration.replace("@", ""), "private fn @Name()->unit{}"],
        reason === "duplicate constant" ? reason : "duplicate function");
    }
    for (const parts of [
      ["private", "fn @h()->unit{}"], ["private fn", "@h()->unit{}"],
      ["private fn @h()->unit needs{stdout}", "{print(1)}"], ["private fn @h()->unit{", "}"],
    ]) invalid(parts, "split private function");

    const cycle = "private fn a()->result{run(defer(step,0),true)} " +
      "private fn step(x:u64,b:bool)->result{@a()}";
    invalid(["fn main()->unit{} private fn a()->result{ok(1)}", cycle], "recursive call cycle");
    reject("private fn h()->unit{}", /missing export/, mode);
    reject("export private fn h()->unit{}", /^fn 7\n$/, mode);
    reject("private export fn h()->unit{}", /^fn 8\n$/, mode);
    const local = "export fn probe()->u64{private(41)} private fn private(private:u64)->u64{wrap_add(private,1)}";
    assert.equal(compile(local, undefined, mode).api.probe(), 42n);
  }
}
