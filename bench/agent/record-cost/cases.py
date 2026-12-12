"""Common-input workloads for both pinned compilers."""
from bench.language.workloads import Case


def programs():
    def program(name, header, body, main, expected):
        functions = "\n".join(body(i) for i in range(768))
        source = f"{header}\n{functions}\nfn main()->unit needs{{stdout}}{{{main}}}\n"
        return Case(name, {"main.oil": source.encode()}, expected)

    checked = program(
        "checked", "record Row(a:u8,b:u16,c:u32,d:u64[1..=9],e:bool);",
        lambda i: f"fn row{i}(x:u8)->Row{{if x==0{{Row({i%256},{i},4294967295,1,false)}}"
                  f"else{{Row(c:{i},d:9,b:65535,e:true,a:x)}}}}",
        "print(row767(0).a);print(row767(255).b);print(row767(255).c)", b"255\n65535\n767\n",
    )
    updates = program(
        "updates", "record Entry<T>(id:u16,key:T,count:u8,dirty:bool);",
        lambda i: f"fn edit{i}<T>(r:Entry<T>)->Entry<T>{{"
                  f"Entry(dirty:true,key:r.key,id:{i},..Entry(count:{i%256},..r))}}",
        'let r=edit766(Entry(0,"key",0,false));print(r.key);print(r.count);print(r.id)',
        b"key\n254\n766\n",
    )
    guards = program(
        "guards", "record Point(x:u16,y:u8,z:u32);",
        lambda i: f"fn test{i}(r:Point)->u8{{if r.x<256{{if 0<r.y{{r.x/r.y}}else{{r.x}}}}"
                  f"else{{if r.z<=255{{r.z}}else{{{i%256}}}}}}}",
        "print(test0(Point(128,4,0)));print(test767(Point(256,0,9)));print(test766(Point(256,0,256)))",
        b"32\n9\n254\n",
    )
    return {case.name: case for case in (checked, updates, guards)}
