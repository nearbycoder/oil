"""Report support separately. Neither acceptance nor a particular limit is required."""

BOX = "record Box<T>(key: T, item: option<u64>);\n"
EXAMPLES = {
    "option-parameter": "record Slot<T>(item: option<T>);",
    "nested-option": "record Slot<T>(key: T, item: option<option<bool>>);",
    "option-as-argument": "record Slot<T>(item: T);\nfn test() -> unit { let x = Slot(some(0)); }",
    "record-as-success": BOX + "fn wrap(x: Box<u64>) -> result<Box<u64>, bool> { ok(x) }",
    "record-as-error": BOX + "fn wrap(x: Box<u64>) -> result<bool, Box<u64>> { err(x) }",
    "record-as-variant": BOX + "enum Item { Full(Box<u64>) }",
    "option-as-success": BOX + "fn get(x: Box<u64>) -> result<option<u64>, bool> { ok(x.item) }",
    "inline-result": "record Slot<T>(key: T, item: result<u64, bool>);",
    "inline-record": "record Cell(item: option<u64>);\nrecord Slot<T>(key: T, item: Cell);",
}
