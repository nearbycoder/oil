import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const max = (1n << 64n) - 1n;

// A width is a compile-time bound. Expanding it to a u64 interval must
// produce exactly the same Wasm, including exported return signatures.
function narrow(compile, reject, args, rejectAt) {
  for (const bits of [8, 16, 32]) {
    const t = `u${bits}`;
    const limit = (1n << BigInt(bits)) - 1n;
    const past = limit + 1n;
    const source = `
      record Sample(active:bool, value:${t});
      export fn next(x:u64)->${t}{
        let s=Sample(value:low(x), active:true);
        let updated=Sample(value:step(s.value), ..s);
        updated.value
      }
      export fn square(x:u64)->u${2 * bits}{let v=low(x);v*v}
      export fn quotient(x:u64)->${t}{
        let d:${t}=7;
        divide(low(x),d)
      }
      export fn checked(x:u64)->${t}{if x<=${limit}{x}else{0}}
      fn divide(v:${t},d:${t}[1..=${limit}])->${t}{v/d}
      fn step(x:${t})->${t}{if x<${limit}{x+1}else{0}}
      fn low(x:u64)->${t}{x&${limit}}
    `;
    const expanded = source.replace(/\bu(8|16|32)\b(\[)?/g, (_, width, open) =>
      open ? "u64[" : `u64[0..=${(1n << BigInt(width)) - 1n}]`);
    const { api, bytes } = compile(source, undefined, args);
    assert.deepEqual(bytes, compile(expanded, undefined, args).bytes);
    for (const n of [0n, 1n, limit - 1n, limit, past, max]) {
      const low = n & limit;
      assert.equal(api.next(n), (low + 1n) & limit);
      assert.equal(BigInt.asUintN(64, api.square(n)), low * low);
      assert.equal(api.quotient(n), low / 7n);
      assert.equal(api.checked(n), n <= limit ? n : 0n);
    }

    for (const [marked, reason] of [
      [`fn f(x:${t}[@${past}..=${past}])->unit{}`, "integer bound exceeds type"],
      [`fn f()->${t}[0..=@${past}]{0}`, "integer bound exceeds type"],
      [`fn f(x:${t}[1..=@0])->unit{}`, "empty integer range"],
      [`fn f()->unit{let @v:${t}=${past};}`, "binding outside declared range"],
      [`fn @f(x:${t})->${t}{x+1}`, "return outside declared range"],
      [`fn @f()->${t}{if true{0}else{${past}}}`, "return outside declared range"],
      [`fn f()->unit{g(@${past})}fn g(x:${t})->unit{}`, "argument outside declared range"],
      [`record A(x:${t});fn f(a:A)->A{A(x:@${past}, ..a)}`, "argument outside declared range"],
      [`export fn f(x:${t})->u64@{x}`, "export requires unrestricted parameters"],
      [`fn h(x:${t},y:bool)->result{ok(x)}fn f()->unit{let p=defer(h@,1);}`,
        "handler requires unrestricted parameters"],
    ]) rejectAt(marked, reason);
    for (const pair of [`${t},bool`, `u64,${t}`, `${t}[0..=1],u64`]) {
      reject(`fn f(r:result<${pair}>)->unit{}`, /invalid result payload type/, args);
    }
  }
  rejectAt("fn @f()->u8{wide()}fn wide()->u16{1}", "return outside declared range");
}

// Enumerate both branches of each comparison near the unsigned endpoints.
// Each reachable arm must prove the smallest interval enclosing its values.
function guards(compile, reject, args) {
  const comparisons = {
    "<": (a, b) => a < b,
    ">": (a, b) => a > b,
    "<=": (a, b) => a <= b,
    ">=": (a, b) => a >= b,
    "==": (a, b) => a === b,
    "!=": (a, b) => a !== b,
  };
  const functions = [];
  const constants = [];
  const calls = [];
  const expected = [];
  for (const lo of [0n, max - 2n]) {
    const values = [lo, lo + 1n, lo + 2n];
    for (const n of values) {
      constants.push(`const K${n}:u64=${lo}+${n - lo};`);
      for (const [symbol, compare] of Object.entries(comparisons)) {
        for (const reverse of [false, true]) {
          const name = `g${functions.length}`;
          const test = reverse ? `K${n}${symbol}x` : `x${symbol}K${n}`;
          const result = (x) => (reverse ? compare(n, x) : compare(x, n));
          const arm = (yes) => {
            const xs = values.filter((x) => result(x) === yes);
            const check = xs.length
              ? `let y:u64[${xs[0]}..=${xs.at(-1)}]=x;`
              : "";
            return `{${check}${Number(yes)}}`;
          };
          functions.push(`fn ${name}(x:u64[${lo}..=${lo + 2n}])->u64{
            if ${test} ${arm(true)} else ${arm(false)}
          }`);
          for (const x of values) {
            calls.push(`print(${name}(${x}));`);
            expected.push(Number(result(x)));
          }
        }
      }
    }
  }
  const output = [];
  const main = `fn main()->unit needs{stdout}{${calls.join("")}}`;
  const body = functions.join("\n") + main;
  const named = compile(constants.join("\n") + body, b => output.push(b), args);
  const literal = compile(body.replace(/K(\d+)/g, "$1"), () => {}, args);
  assert.deepEqual(named.bytes, literal.bytes);
  named.api.main();
  assert.equal(Buffer.from(output).toString(), expected.join("\n") + "\n");

  // A proof that is too narrow also passes the positive cases above.
  // Exclude each reachable endpoint in turn and require rejection.
  for (const [symbol, compare] of Object.entries(comparisons)) {
    for (const reverse of [false, true]) {
      const test = reverse ? `4${symbol}x` : `x${symbol}4`;
      for (const yes of [true, false]) {
        const xs = [2, 3, 4, 5, 6].filter((x) =>
          (reverse ? compare(4, x) : compare(x, 4)) === yes,
        );
        for (const bounds of [`${xs[0] + 1}..=6`, `0..=${xs.at(-1) - 1}`]) {
          const check = `let y:u64[${bounds}]=x;`;
          reject(`fn f(x:u64[2..=6])->unit{
            if ${test} {${yes ? check : ""}} else {${yes ? "" : check}}
          } fn main()->unit{}`, /binding outside declared range/, args);
        }
      }
    }
  }
}

// Each spelling computes max(b - a, 0). Check both arms of every order
// comparison, including equality, and reject the reverse subtraction.
function differences(compile, args, rejectAt) {
  const forms = [
    "if b>a {b-a} else {0}", "if a<b {b-a} else {0}",
    "if b>=a {b-a} else {0}", "if a<=b {b-a} else {0}",
    "if b<a {0} else {b-a}", "if a>b {0} else {b-a}",
    "if b<=a {0} else {b-a}", "if a>=b {0} else {b-a}",
  ];
  const source = `enum N{V(u64)}
    ${forms.map((body, i) => `export fn width${i || ""}(a:u64,b:u64)->u64{${body}}`).join("\n")}
    export fn locals(x:u64,y:u64)->u64{
      let a=x; let b=y;
      if a<=b {if a==0 {b-a} else {b-a}} else {0}
    }
    export fn guarded(a:u64,x:u64)->u64{
      match N.V(x) {N.V(b) if b>=a {b-a} N.V(b) {0}}
    }`;
  const { api, bytes } = compile(source, undefined, args);
  assert.deepEqual(bytes, compile(source.replaceAll("b-a", "wrap_sub(b,a)"), undefined, args).bytes);
  const values = [0n, 1n, (1n << 63n) - 1n, 1n << 63n, max - 1n, max];
  for (const a of values) for (const b of values) {
    for (const [name, width] of Object.entries(api)) {
      assert.equal(BigInt.asUintN(64, width(a, b)), b > a ? b - a : 0n, name);
    }
  }

  const underflow = "possible subtraction underflow";
  for (const body of [
    ...forms.map(body => body.replace("b-a", "a@-b")),
    // Equality permits neither an initial nor a subsequent decrement.
    "if b>=a {b@-1} else {0}",
    "if b>0 {if b<a {0} else {b-1@-a}} else {0}",
    "if b>=a {b-a@-1} else {0}",
    "if b!=a {b@-a} else {0}",
    "if b>=a || true {b@-a} else {0}",
    "if b>=a {b@-c} else {0}",
    "if b>=a {let n=b; n@-a} else {0}",
    "if b>=a {(if true {c} else {b})@-a} else {0}",
    "if b>=a {b@-wrap_add(a,1)} else {0}",
    "let d=if b>=a {b-a} else {0}; b@-a",
    // A later block can reuse both the name and the released local slot.
    "if true {let n=b; if n>=a {let d=n-a;};}; let n=c; n@-a",
  ]) rejectAt(`export fn f(a:u64,b:u64,c:u64)->u64{${body}}`, underflow);
  rejectAt(source.replace("N.V(b) {0}", "N.V(b) {b@-a}"), underflow);
  if (args.includes("--runtime")) {
    const loop = "export fn f(a:u64,b:u64)->unit{while a<=b {let d=b-a; break};";
    compile(loop + "}", undefined, args).api.f(1n, 1n);
    rejectAt(loop + "let d=b@-a;}", underflow);
  }
}

function strictDifferences(compile, args, rejectAt, corpus) {
  // The native matrix divides and takes remainders across all eight
  // orientations. Its narrow cases check both endpoints of the result.
  for (const { path, output } of corpus.programs) {
    const bytes = [];
    compile("", b => bytes.push(b), [...args, path]).api.main();
    assert.equal(Buffer.from(bytes).toString(), output, path);
  }
  for (const { marked, message } of corpus.rejected) {
    if (marked.includes("while ") && !args.includes("--runtime")) {
      rejectAt(marked.replace("@", "").replace("while ", "while @"), "while requires --runtime");
    } else rejectAt(marked, message);
  }

  const source = `
    export fn direct(a:u64,b:u64)->u64 {
      if a>b {42/(a-b)} else {0}
    }
    export fn reversed(a:u64,b:u64)->u64 {
      if a<=b {0} else {42/(a-b)}
    }`;
  const { api } = compile(source, undefined, args);
  for (const f of Object.values(api)) {
    assert.equal(f(9n, 2n), 6n);
    assert.equal(f(2n, 9n), 0n);
    assert.equal(f(7n, 7n), 0n);
    assert.equal(f(max, max - 1n), 42n);
  }

  // A strict guard can justify the decrement without proving that
  // anything remains afterwards. The proof belongs to this pair alone.
  const zero = "possible division by zero";
  for (const body of [
    "if a>b {42@/(a-1-b)} else {0}",
    "if a>b {42@/(a-1)} else {0}",
    "if a>b {42@/(a-c)} else {0}",
    "if a>b {42@/wrap_sub(a,b)} else {0}",
    "if a>b {if b>a {42@/(a-b)} else {0}} else {0}",
    "if a>b {let d=a-b;}; if a>=b {42@/(a-b)} else {0}",
  ]) rejectAt(`fn f(a:u64,b:u64,c:u8[0..=1])->u64{${body}} fn main()->unit{}`, zero);
  rejectAt(`enum N{V(u64)}
    export fn f(a:u64,b:u64)->u64{match N.V(a){N.V(n) if n>b {42@/(n-b)} _{0}}}`, zero);
}

// Fill all 16 parameter slots and the return slot of the last descriptor.
// Annotations must leave the normal function and parameter limits intact.
function capacity(compile, reject, args, count) {
  const params = Array.from("abcdefghijklmnop", (name, i) =>
    `${name}:u64[${i}..=${i}]`,
  ).join(",");
  const rows = Array.from({ length: count - 1 }, (_, i) =>
    `fn f${i}(${params})->u64[15..=15]{p}`,
  ).join("\n");
  const source = (last) => `export fn test()->u64[15..=15]{
    f${count - 2}(0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,${last})
  }${rows}`;
  assert.equal(compile(source(15), undefined, args).api.test(), 15n);
  reject(source(14), /argument outside declared range/, args);
  reject(`fn f(${params},q:u64[0..=1])->unit{}`, /too many parameters/, args);
}

// A proved index can omit the runtime trap. The same index used after
// the guard still needs a check, before narrowing to a Wasm i32.
function workspace(compile, reject) {
  const start = `fn read(i:u64[0..=4194303])->u64 needs{native}{cell(i)}
    fn main()->unit needs{native}{
      let i=cell(0);
      if i<4194304 { let saved=put_cell(1,read(i)); };
  `;
  const runtime = ["--runtime"];
  const checked = compile(start + "}");
  assert.deepEqual(compile(start + "}", undefined, runtime).bytes, checked.bytes);
  const after = start + "let n=cell(i);}";
  reject(after, /unproved workspace index/);
  const dynamic = compile(after, undefined, runtime);
  for (const { api } of [checked, dynamic]) {
    const cells = new BigUint64Array(api.memory.buffer, 131072);
    cells[4194303] = 123n;
    cells[0] = 4194303n;
    api.main();
    assert.equal(cells[1], 123n);
    for (const index of [4194304n, 1n << 32n, max]) {
      cells[0] = index;
      cells[1] = 42n;
      if (api === dynamic.api) assert.throws(() => api.main(), WebAssembly.RuntimeError);
      else api.main();
      assert.equal(cells[1], 42n);
    }
  }
}

export function rangeTests(compile, reject, tmp) {
  workspace(compile, reject);
  const expected = readFileSync(join(tmp, "timing"));
  const order = JSON.parse(readFileSync(join(tmp, "order.json")));
  const take = "fn take(x:u64[2..=4])->u64[2..=4]{x}";
  for (const [args, count] of [[[], 256], [["--runtime"], 1024]]) {
    const output = [];
    compile("", (b) => output.push(b), [
      ...args,
      "../../tests/ranges/timing.oil",
    ]).api.main();
    assert.deepEqual(Buffer.from(output), expected);
    guards(compile, reject, args);
    capacity(compile, reject, args, count);

    const { api } = compile(`
export fn guarded(x:u64[0..=${max}])->u64[0..=4] {
  if 2<=x { if x<5 { take(x) } else { 0 } } else { 0 }
}
export fn high(x:u64)->u64 {
  if x==${max} { top(x) } else { 0 }
}
fn top(x:u64 [ ${max} ..= // inclusive
  ${max} ])->u64[${max}..=${max}]{x}
export fn task()->result{run(defer(handler,2),3)}
fn handler(x:u64[0..=${max}],s:u64[0..=${max}])->result{ok((x&255)+(s&255))}
${take}`, undefined, args);
    for (const n of [0n, 1n, 2n, 3n, 4n, 5n, 1n << 63n, max]) {
      assert.equal(api.guarded(n), n >= 2n && n <= 4n ? n : 0n);
      assert.equal(BigInt.asUintN(64, api.high(n)), n === max ? max : 0n);
    }
    assert.equal(api.task(), 10n);

    // The marker denotes the byte at which the diagnostic belongs.
    const rejectAt = (marked, message) => reject(
      marked.replace("@", ""),
      new RegExp(`^${message} ${marked.indexOf("@")}\\n$`),
      args,
    );
    narrow(compile, reject, args, rejectAt);
    differences(compile, args, rejectAt);
    strictDifferences(compile, args, rejectAt, order);
    for (const [source, message] of [
      ["fn f(n:u64[9..=@8])->unit{}", "empty integer range"],
      [`fn f()->u64[0..=@${max + 1n}]{0}`, "integer overflow"],
      ["fn f()->u64[@x..=1]{0}", "expected integer bound"],
      ["fn f()->u64[0..=@]{0}", "expected integer bound"],
      ["fn f()->u64[0..@1]{0}", "expected \\.\\.="],
      ["fn f()->u64[0. . =@1]{0}", "expected \\.\\.="],
      ["fn @f(x:bool)->u64[2..=4]{if x{1}else{4}}", "return outside declared range"],
      ["fn f()->unit{let @b:u64[1..=4]=0;}", "binding outside declared range"],
      ["fn f()->unit{let @b:u64[1..=4]=if true{let y:u64[0..=9]=5;y}else{2};}",
        "binding outside declared range"],
      [`${take}fn declared()->u64[1..=4]{3} fn f()->u64{take(@declared())}`,
        "argument outside declared range"],
      [`fn mix(a:u64[1..=1],b:bool,c:u64[2..=3])->u64{a+c}
        fn f()->u64{mix(1,true,@(1+3))}`, "argument outside declared range"],
      ["export fn f(x:u64[1..=4])->u64@{x}", "export requires unrestricted parameters"],
      ["fn h(x:u64[0..=3],s:bool)->result{ok(x)} fn f()->unit{let p=defer(h@,1);}",
        "handler requires unrestricted parameters"],
      ["fn h(x:u64,s:u64[1..=3])->result{ok(s)} fn f()->unit{let p=defer(h@,1);}",
        "handler requires unrestricted parameters"],
    ]) rejectAt(source, message);
    for (const op of ["and_then", "recover"]) {
      rejectAt(`fn h(x:u64,s:bool)->result{ok(3)}
        fn k(x:u64[2..=4],s:bool)->result{ok(x)}
        fn f()->unit{let plan=${op}(defer(h,1),k@);}`,
        "handler requires unrestricted parameters");
    }
    for (const body of [
      "take(@1)", "take(@5)", "take(@x)", "take(@if x>0{2}else{5})",
      "take(@take(2)+1)", "if x>=2{take(@x)}else{0}",
      "if x>1{if x<=4{take(x)}else{take(@x)}}else{0}",
      "if x>=2{if x<=4{let n=take(x);};take(@x)}else{0}",
      "if x==2||true{take(@x)}else{0}",
      "if x!=3{take(@x)}else{0}",
      "if 1<=x{if x<=4{take(@x)}else{0}}else{0}",
      "if x<2{0}else{if 5<x{0}else{take(@x)}}",
    ]) rejectAt(`${take}export fn f(x:u64)->u64{${body}}`, "argument outside declared range");

    reject(`${take}fn main()->unit{let n=take(true);}`, /argument type mismatch/, args);
    reject("fn main()->unit{let x:u64[0..=9]=true;}", /binding type mismatch/, args);
    reject("fn main()->unit{emit(3)} fn emit(n:u64[1..=5])->unit needs{stdout}{print(n)}",
      /missing effect/, args);
    reject("fn f(x:u64[0..=5])->u64{if x>0{let y=1/x;};1/x}", /division by zero/, args);
  }

  // A direct guard on an immutable variable would loop forever. Exit via
  // fault after recording the first iteration, then verify scope restoration.
  const runtime = ["--runtime"];
  const loop = `fn main()->unit needs{native}{
    let x=cell(0);
    while x<5{let y=put_cell(1,small(x));let stop=fault("done",0);};
  `;
  const small = "fn small(n:u64[0..=4])->u64{n}";
  const { api } = compile(loop + "}" + small, undefined, runtime);
  const cells = new BigUint64Array(api.memory.buffer, 131072, 2);
  cells[0] = 5n;
  api.main();
  cells[0] = 4n;
  assert.throws(() => api.main(), WebAssembly.RuntimeError);
  assert.equal(cells[1], 4n);
  reject(loop + "let y=small(x);}" + small, /argument outside declared range/, runtime);
}
