import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// Run the same Oil sources and expected output as the native record suite.
// The effects fixtures also check that discarded fields run exactly once.
function fixtures(compile, reject, args) {
  for (const name of [
    "abi/mixed", "abi/projections", "abi/wide",
    "basics/branches", "basics/layout",
    "bounds/high_bit", "bounds/nonzero",
    "effects/arguments", "effects/branches",
    "fold/empty", "fold/forward", "fold/rotate",
  ]) {
    const dir = `../../tests/records/positive/${name}`;
    const paths = [...args, `${dir}/main.oil`];
    // Only the rotation fixture has a runtime-sized iteration count.
    if (name === "fold/rotate" && !args.includes("--runtime")) {
      reject("", /range must be bounded/, paths);
      continue;
    }
    const output = [];
    compile("", (b) => output.push(b), paths).api.main();
    assert.deepEqual(Buffer.from(output), readFileSync(`${dir}/stdout`), name);
  }
}

function labeled(compile, reject, args) {
  // Inner and outer constructors need independent field orders. Even the
  // discarded second fields must run exactly once, in source order.
  const output = [];
  compile(`
record Pair(first:u64, second:u64);
record Row(left:u64, ready:bool, right:u64);
fn main()->unit needs{stdout} {
    let row=build();
    if row.ready { write("="); print(row.left); print(row.right) };
    print(Pair(second:mark(5), first:mark(6),).first)
}
fn build()->Row needs{stdout} {
    Row(right:mark(1),
        left:Pair(second:mark(2), first:mark(3)).first,
        ready:mark(4)==4,)
}
fn mark(n:u64)->u64 needs{stdout} { write(n); n }
`, (b) => output.push(b), args).api.main();
  assert.equal(Buffer.from(output).toString(), "1234=3\n1\n566\n");

  const start = `record Window(lo:u64[1..=3], hi:u64[8..=12], open:bool);
export fn test(x:u64)->u64 { Window(`;
  const end = ").hi }";
  for (const fields of [
    "lo:3, hi:12, open:true", "lo:3, open:true, hi:12",
    "hi:12, lo:3, open:true", "hi:12, open:true, lo:3,",
    "open:true, lo:3, hi:12", "open:true, hi:12, lo:3",
  ]) {
    assert.equal(compile(start + fields + end, undefined, args).api.test(0n), 12n);
  }
  for (const [fields, message] of [
    ["1, @hi:8, open:true", "mixed positional and labeled fields"],
    ["lo:1, @8, open:true", "mixed positional and labeled fields"],
    ["hi:8, @hi:9, open:true", "duplicate field"],
    ["lo:1, hi:8, open:true, @lo:2", "duplicate field"],
    ["open:true, @other:1, hi:8", "unknown field"],
    ["open:true, lo:1,@", "missing field"],
    ["hi:8@", "missing field"],
    ["open:@1, hi:8, lo:2", "argument type mismatch"],
    ["hi:@3, lo:1, open:true", "argument outside declared range"],
    ["hi:8, lo:@9, open:true", "argument outside declared range"],
    ["hi:8, open:true, lo:@x", "argument outside declared range"],
  ]) {
    const source = start + fields + end;
    reject(source.replace("@", ""), new RegExp(`^${message} ${source.indexOf("@")}\\n$`), args);
  }
}

function updates(compile, reject, args) {
  // Nested overrides and bases have independent field orders. Even when
  // every field is replaced or the result is projected, the base runs last.
  const output = [];
  compile(`
record Row(left:u64, ready:bool, right:u64);
fn main()->unit needs{stdout} {
    let p=Row(8,false,9);
    let r=Row(right:mark(1), left:Row(left:mark(2), ..p).left,
              ..Row(ready:mark(3)==3, ..base(4)),);
    if r.ready { write("="); write(r.left); print(r.right) };
    print(Row(right:mark(5), ready:mark(6)==6, left:mark(7), ..base(8)).left);
    print(Row(..base(9)).right)
}
fn base(n:u64)->Row needs{stdout} {
    write("[");
    let r=Row(mark(n),false,mark(0));
    write("]");
    r
}
fn mark(n:u64)->u64 needs{stdout} { write(n); n }
`, (b) => output.push(b), args).api.main();
  assert.equal(Buffer.from(output).toString(), "123[40]=21\n567[80]7\n[90]0\n");

  const types = `record Window(lo:u64[1..=3], hi:u64[8..=12], open:bool);
record Other(lo:u64[1..=3], hi:u64[8..=12], open:bool);`;
  const { api } = compile(types + `
export fn test(first:bool)->u64 {
    let w=Window(1,9,true);
    let updated=Window(hi:12, . // two dot tokens
                             . if first {w} else {Window(3,8,false)},);
    let copy=Window(..updated);
    if copy.open { w.hi + copy.hi / copy.lo } else { copy.hi / copy.lo }
}`, undefined, args);
  assert.equal(api.test(1), 21n);
  assert.equal(api.test(0), 4n);

  const start = types + `
fn effect()->Window needs{stdout}{write("!");Window(1,8,true)}
fn take(w:Window)->Window{w}
fn test(w:Window,x:u64)->Window{`;
  for (const [expr, message] of [
    ["Window(1, @..w)", "mixed record arguments"],
    ["Window(lo:1, @8, ..w)", "mixed positional and labeled fields"],
    ["Window(lo:1, @lo:2, ..w)", "duplicate field"],
    ["Window(@other:1, ..w)", "unknown field"],
    ["Window(open:@1, ..w)", "argument type mismatch"],
    ["Window(hi:@3, ..w)", "argument outside declared range"],
    ["Window(lo:@x, ..w)", "argument outside declared range"],
    ["Window(..@)", "expected record update base"],
    ["Window(hi:8, ..@,)", "expected record update base"],
    ["Window(..@w.lo)", "record update base type mismatch"],
    ["Window(lo:1, hi:8, open:true, ..@Other(1,8,true))", "record update base type mismatch"],
    ["Window(..w, @..w)", "record update base must be last"],
    ["Window(..w, @lo:1)", "record update base must be last"],
    ["Window(..w, @2)", "record update base must be last"],
    ["Window(lo:1, hi:8, open:true, ..@effect())", "missing effect"],
    ["take(@..w)", "expected record constructor"],
    ["Window(hi:wrap_add(8, @..w), ..w)", "expected record constructor"],
  ]) {
    const source = start + expr + "}fn main()->unit{}";
    reject(source.replace("@", ""), new RegExp(`^${message} ${source.indexOf("@")}\\n$`), args);
  }
}

function capacity(compile, reject, args) {
  const declarations = Array.from({ length: 256 }, (_, i) =>
    `record Tag${i}(value:u64);`,
  ).join("\n");
  const use = "export fn last()->u64{Tag255(42).value}";
  assert.equal(compile(declarations + use, undefined, args).api.last(), 42n);
  reject(declarations + "record Extra(v:bool);" + use, /too many records/, args);

  // At 64 parameter slots, one bit per slot leaves no space for the
  // return type. Distinguish both the first parameter and the result.
  const tail = "b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64";
  const params = Array.from("bcdefgh", (x) => `${x}:Words`).join(",");
  const words = "Words(1,2,3,4,5,6,7,8)";
  const rest = `,${words}`.repeat(7);
  const full = `
record Words(a:u64,${tail});
record Flags(a:bool,${tail});
fn first(a:Words,${params})->u64{a.a}
fn last(a:Flags,${params})->u64{h.h}
fn flag(a:Flags,${params})->bool{a.a}
export fn probe()->u64 {
    let w=Words(34,0,0,0,0,0,0,0);
    let f=Flags(true,0,0,0,0,0,0,0);
    if flag(f${rest}) {wrap_add(first(w${rest}),last(f${rest}))} else {0}
}`;
  const positional = compile(full, undefined, args);
  assert.equal(positional.api.probe(), 42n);
  const ordered = full.replaceAll(words, "Words(a:1,b:2,c:3,d:4,e:5,f:6,g:7,h:8)");
  assert.deepEqual(compile(ordered, undefined, args).bytes, positional.bytes);
  // Repeated permutations of all eight fields must recycle their locals.
  const reversed = full.replaceAll(words, "Words(h:8,g:7,f:6,e:5,d:4,c:3,b:2,a:1)");
  assert.equal(compile(reversed, undefined, args).api.probe(), 42n);
  const updated = full.replaceAll(words,
    "Words(h:8,g:7,f:6,e:5,d:4,c:3,b:2,a:1,..Words(0,0,0,0,0,0,0,0))");
  assert.equal(compile(updated, undefined, args).api.probe(), 42n);
  // Copying uses no temporaries, even at the 64-slot limit.
  const copy = full + `fn copy(a:Words,${params})->Words{Words(..a)}`;
  assert.equal(compile(copy, undefined, args).api.probe(), 42n);
  reject(copy.replace("..a", "h:1,..a"), /too many local slots/, args);
  reject(full + `fn extra(a:Words,${params},x:bool)->unit{}`, /too many local slots/, args);
}

export function recordTests(compile, reject) {
  for (const args of [[], ["--runtime"]]) {
    fixtures(compile, reject, args);
    labeled(compile, reject, args);
    updates(compile, reject, args);
    capacity(compile, reject, args);

    // These guards prove the bounds used by the frames example. "record"
    // remains a valid local name, as in existing Wasm applications.
    const checked = compile(`
record Header(channel:u64[1..=15], size:u64[0..=255]);
export fn check(channel:u64, size:u64)->u64 {
    if channel == 0 {0} else {
        if channel > 15 {0} else {
            if size > 255 {0} else {
                let record = Header(channel, size);
                record.size / record.channel
            }
        }
    }
}`, undefined, args).api;
    assert.equal(checked.check(15n, 255n), 17n);
    assert.equal(checked.check(0n, 3n), 0n);
    assert.equal(checked.check(16n, 32n), 0n);
    assert.equal(checked.check(1n, 256n), 0n);

    // Entry and result share a Wasm layout. The private signature mixes
    // both with a restricted scalar positioned after two records.
    const source = `
record Header(channel: u64[1..=15], size: u64[0..=255]);
record Entry(ready:bool, value:u64);
export fn dispatch(r:result, keep:bool)->result {
    let p:Entry=pick(Header(3,120),r,Header(15,255),keep,2);
    if p.ready {ok(p.value)} else {err(p.value)}
}
fn pick(a:Header, r:result, b:Header, keep:bool, n:u64[1..=2],)->Entry {
    let h=if keep {a} else {b};
    let scale=h.size/h.channel+n;
    match r {
        ok(v){Entry(true,wrap_add(scale,v))}
        err(e){Entry(false,e)}
    }
}`;
    const { api } = compile(source, undefined, args);
    assert.deepEqual(Object.keys(api), ["dispatch"]);
    assert.equal(api.dispatch(0n, 1), 84n);
    assert.equal(api.dispatch(2n, 0), 40n);
    assert.equal(api.dispatch(85n, 0), 85n);
    const wide = [...args, "--wide-results"];
    const { dispatch } = compile(source, undefined, wide).api;
    assert.deepEqual(dispatch(0, 0n, 1), [0, 42n]);
    assert.deepEqual(dispatch(1, -1n, 0), [1, -1n]);
    reject(source.replace("keep,2", "keep,3"), /argument outside declared range/, args);
    reject(source.replace("ok(p.value)", "ok(p)"), /argument type mismatch/, args);
    reject(source.replace("match r", "match Entry(true,1)"), /expected result/, args);

    const types = "record A(v:u64[1..=8]);record B(v:u64[1..=8]);";
    for (const flags of [args, wide]) {
      reject(types + "export fn f(x:A)->u64{x.v}", /cannot export record/, flags);
      reject(types + "export fn f()->A{A(1)}", /cannot export record/, flags);
    }
    for (const [bad, message] of [
      ["record A(x:bool);", /duplicate record/],
      ["record small(x:u64);", /expected uppercase record name/],
      ["record C();", /empty record/],
      ["record C(x:u64,x:bool);", /duplicate field/],
      ["record C(x:u64)", /;/],
      ["record C(x:u64[8..=1]);", /empty integer range/],
      ["record C(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64,i:u64);", /too many record fields/],
      ["fn A()->bool{true}", /duplicate function/],
      ["fn f(x:Unknown)->unit{}", /unknown type/],
      ["fn f()->A{A()}", /wrong argument count/],
      ["fn f()->A{A(1,2)}", /wrong argument count/],
      ["fn f()->A{A(true)}", /argument type mismatch/],
      ["fn f()->A{A(0)}", /argument outside declared range/],
      ["fn f()->A{A(9)}", /argument outside declared range/],
      ["fn f(x:u64)->A{A(x)}", /argument outside declared range/],
      ["fn f(a:A)->u64[1..=7]{a.v}", /return outside declared range/],
      ["fn f(a:A)->u64{a.x}", /unknown field/],
      ["fn f(a:A)->unit{a.v=2;}", /record fields are immutable/],
      ["fn f(a:u64)->u64{a.v}", /expected record/],
      ["fn f(a:A)->u64{a}", /return type mismatch/],
      ["fn f()->A{B(1)}", /return type mismatch/],
      ["fn f()->unit{let a:A=B(1);}", /binding type mismatch/],
      ["fn f(a:A)->A{a} fn g()->A{f(B(1))}", /argument type mismatch/],
      ["fn f(a:A)->A{a} fn g()->A{f(1)}", /argument type mismatch/],
      ["fn f()->A{if true{A(1)}else{B(1)}}", /branch type mismatch/],
      ["fn f()->A{fold i in range(1) with x=A(1){B(1)}}", /fold type changed/],
      ["fn f(a:A)->bool{a==a}", /expected u64 operands/],
      ["fn f(n:u64,s:A)->result{ok(n)} fn g()->result{run(defer(f,1),A(1))}", /expected handler/],
    ]) reject(types + bad + "fn main()->unit{}", message, args);
    for (const type of ["A", "bytes", "slice", "result", "unit"]) {
      reject(types + `record C(x:${type});fn main()->unit{}`, /expected scalar field/, args);
    }
  }
}
