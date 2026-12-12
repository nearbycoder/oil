"""Each optional @ marks the offending token in a generated source."""

BOX = "record Box<T>(item:option<T>);\n"
CELL = "record Cell<T>(owner:T,value:option<T>);\n"
WIDE = "record Wide<T>(a:option<T>,b:option<T>,c:option<T>,d:option<T>);\n"
MAIN = "\nfn main()->unit{}"
PAYLOAD = "invalid option payload type"
INFER = "cannot infer option payload"


def rejections():
    for name, source, message in [
        ("ambiguous", "fn f()->unit{let x=@Box(none);}", INFER),
        ("partial", "record Duo<T,U>(a:option<T>,b:option<U>);"
                    "fn f()->unit{let x=@Duo(some(1),none);}", INFER),
        ("fresh", "fn f()->unit{let x=Box(some(true));let y=@Box(item:none);}", INFER),
        ("other-context", "record Other<T>(item:option<T>);fn f()->Other<bool>{@Box(none)}", INFER),
        ("both-absent", "fn f()->unit{let x=@Box(if true{none}else{none});}", INFER),
        ("wrong-field", "fn f()->unit{let x=Box(item:@false);}", "record field type mismatch"),
        ("wrong-binding", "fn f()->unit{let x:Box<bool>=Box(some(0));}", "binding type mismatch"),
        ("wrong-return", "fn f()->Box<u64>{Box(some(false))}", "return type mismatch"),
        ("wrong-projection", "fn f(x:Box<bool>)->option<u64>{x.item}", "return type mismatch"),
        ("call", 'fn take(x:Box<bool>)->unit{}fn f()->unit{take(Box(some("no")))}',
         "record argument mismatch"),
        ("projected-call", "fn take(x:option<bytes>)->unit{}fn f(x:Box<u64>)->unit{take(x.item)}",
         "option argument mismatch"),
        ("wrong-update", 'fn f(x:Box<bool>)->Box<bool>{Box(item:some("no"),..@x)}',
         "record update base type mismatch"),
        ("wrong-base", "record Other<T>(item:option<T>);"
                       "fn f(x:Other<bool>)->Box<bool>{Box(item:none,..@x)}", "record update base type mismatch"),
        ("bad-override", "fn f(x:Box<bool>)->Box<bool>{Box(item:@1,..x)}", "record field type mismatch"),
        ("result-field", "fn f()->unit{let x=Box(@ok(1));}", "record field type mismatch"),
        ("repeated", "record Pair<T>(x:option<T>,y:option<T>);"
                     "fn f()->unit{let p=Pair(some(0),@some(false));}", "type argument mismatch"),
        ("two-arms", "fn f()->unit{let x=Box(if true{some(1)}else{some(false)});}",
         "branches have different types"),
        ("three-arms", "enum Event{A(u64),B(u64),C(u64)}fn f(e:Event)->unit{"
                       "let x=Box(match e{Event.A(n){none}Event.B(n){some(n)}Event.C(n){some(false)}});}",
         "match branches have different types"),
        ("slice", "fn f(x:Box<@slice>)->unit{}", PAYLOAD),
        ("abstract", "fn f<T>(x:Box<@T>)->unit{}", PAYLOAD),
        ("standalone", "fn f<T>(x:T)->option<@T>{some(x)}", PAYLOAD),
        ("narrow", "fn f(x:Box<@u8>)->unit{}", "invalid type argument"),
        ("range", "fn f(x:Box<@u64[0..=1]>)->unit{}", "invalid type argument"),
        ("nested-argument", "fn f(x:Box<@option<bool>>)->unit{}", "invalid type argument"),
        ("nested-option", "record Nested<T>(x:option<@option<T>>);", PAYLOAD),
        ("some-option", "fn f()->unit{let x=Box(some(@some(false)));}", PAYLOAD),
        ("some-borrow", "fn f(borrow s:slice)->unit{let x=Box(some(@s));}", PAYLOAD),
        ("unused", "record Unused<T,@U>(x:option<T>);", "unused type parameter"),
        ("result", "fn f()->result<@Box<bool>,u64>{ok(Box(some(true)))}", "invalid result payload type"),
        ("variant", "enum Event{Value(@Box<bytes>)}", "invalid variant payload type"),
        ("projection-range", "fn f(x:Box<u64>)->u64{match x.item{some(n){1/n}none{0}}}",
         "possible division by zero"),
        ("ninth-word", "record TooWide<T>(a:option<T>,b:option<T>,c:option<T>,d:option<T>,@x:T);",
         "too many record words"),
    ]:
        yield name, BOX + source + MAIN, message, ()

    # Plain occurrences share the option restriction, in either order.
    for name, source, message in [
        ("alias-slice", "fn f(s:slice)->unit{let x=Cell(@s,none);}", PAYLOAD),
        ("alias-late", "fn f(s:slice)->unit{let x=Cell(value:none,owner:@s);}", PAYLOAD),
        ("alias-abstract", "fn f<T>(t:T)->unit{let x=Cell(@t,none);}", PAYLOAD),
        ("alias-conflict", "fn f()->unit{let x=Cell(true,@some(1));}", "type argument mismatch"),
        ("alias-reverse", "fn f()->unit{let x=Cell(value:some(1),owner:@true);}", "type argument mismatch"),
    ]:
        yield name, CELL + source + MAIN, message, ()

    params = "fn f(x:Wide<bool>,y:Wide<bool>"
    yield "arguments", WIDE + params + ",n:u64)->unit{}" + MAIN, "too many argument slots", ()
    copies = "".join(f"let a{i}=x;" for i in range(6))
    yield ("locals", WIDE + params + ")->unit{" + copies + "let @extra=1;}" + MAIN,
           "too many local slots (limit 64)", ())
    yield ("loan", "record View<K,V>(key:K,item:option<V>);"
           "fn main()->unit needs{native}{let s=packed_slice(0,1);let v=View(s,some(false));"
           "let x=View(item:none,..v);borrow ref=s;let _discard_write=@slice_put(x.key,0,7);}",
           "cannot write to slice while borrowed", ("--strict-borrows",))
    yield ("unread", BOX + "fn f(@r:result)->unit{let old=Box(some(1));let x=Box(item:none,..old);"
           "match x.item{some(n){let _discard_ok=r;}none{}}}" + MAIN, "_discard_REASON", ("--must-use",))
