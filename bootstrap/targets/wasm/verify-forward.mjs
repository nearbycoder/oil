import assert from "node:assert/strict";

export function forwardTests(compile, reject) {
  for (const args of [[], ["--runtime"]]) {
    // A shared leaf supplies both the lower and upper bounds. The loop
    // syntax, a shadowing binding, comments and literals cannot add cycles.
    const output = [];
    const { api } = compile(`
export fn probe(flag:bool)->u64 {
    let probe=if flag {1} else {2};
    pair(range(),probe) + 42 / divisor(flag)
}
fn main()->unit needs{stdout}{show(probe(false))}
fn pair(a:u64,b:u64)->u64{(a&15)+(b&15)}
fn range()->u64{fold i in range(4) with n=0 { wrap_add(n,1) }}
fn divisor(flag:bool)->u64{if flag {base()} else {twice()}}
fn twice()->u64{base()+base()}
export fn base()->u64{len(label())}
fn label()->bytes{"abc"} // probe() fn bogus(){}
fn show(n:u64)->unit needs{stdout}{write("main()=");print(n)}
`, (b) => output.push(b), args);
    assert.deepEqual(Object.keys(api), ["probe", "main", "base"]);
    assert.equal(api.probe(1), 19n);
    assert.equal(api.probe(0), 13n);
    api.main();
    assert.equal(Buffer.from(output).toString(), "main()=13\n");

    const deferred = compile(`
export fn task(b:bool)->result {
    run(recover(and_then(defer(first,42),next),fallback),b)
}
fn first(n:u64,b:bool)->result{if b {ok(n&255)} else {err(1)}}
fn next(n:u64,b:bool)->result{ok((n&255)+1)}
fn fallback(n:u64,b:bool)->result{ok(100)}
`, undefined, args).api;
    assert.equal(deferred.task(1), 86n);
    assert.equal(deferred.task(0), 200n);

    // f160 and f209 start in the same lookup slot.
    const collision = "export fn f160()->u64{f209()+1} fn f209()->u64{41}";
    assert.equal(compile(collision, undefined, args).api.f160(), 42n);
    reject(collision + " fn f209()->u64{0}", /duplicate function/, args);

    for (const source of [
      "export fn f()->u64{f()}",
      "export fn f()->u64{g()} fn g()->u64{f()}",
      "fn main()->unit{} fn f()->unit{g()} fn g()->unit{h()} fn h()->unit{f()}",
      `export fn f()->result{run(defer(step,0),true)}
       fn step(n:u64,b:bool)->result{f()}`,
    ]) {
      const closingCall = source.lastIndexOf("f()");
      reject(source, new RegExp(`^recursive call cycle ${closingCall}\\n$`), args);
    }
    for (const [source, message] of [
      ["export fn f()->u64{missing()}", /unknown function 19/],
      ["export fn f()->u64{g()} fn g(x:u64)->u64{x}", /wrong argument count/],
      ["export fn f()->u64{g(1)} fn g()->u64{0}", /wrong argument count/],
      ["export fn f()->u64{g(1)} fn g(x:bytes)->u64{len(x)}", /argument type mismatch/],
      ["export fn f()->u64{g()} fn g()->bool{true}", /return type mismatch/],
      ["export fn f()->u64{1/g()} fn g()->u64{0}", /division by zero/],
      ["export fn f()->u64{g()+1} fn g()->u64{18446744073709551615}", /addition overflow/],
      ["fn main()->unit{g()} fn g()->unit needs{stdout}{print(1)}", /missing effect/],
      ["fn main()->unit{g()} fn g()->unit needs{native}{}", /missing effect/],
      [`export fn f()->result{run(defer(step,0),true)}
        fn step(n:u64,b:bool)->result needs{native}{ok(0)}`, /missing effect for run/],
      [`export fn f()->result{run(defer(step,0),true)}
        fn step(n:u64,b:bool)->u64{0}`, /expected handler/],
    ]) reject(source, message, args);
  }
}
