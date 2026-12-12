# Bounded collections for freestanding Oil

Use [the public signatures](api.txt) to generate a caller. All source
files compile with the [self-hosted Linux seeds](../../README.md) and use
the program's existing workspace. A program needs no allocator, external
library or host adapter.

## Run five examples

From the repository root on Linux x64, use Bash to build all five examples.
On ARM64 choose `oil-linux-arm64` instead.

```bash
cd bootstrap/lib/collections
d=$(mktemp -d)
oil=../../seeds/oil-linux-x64
lib=(arena.oil stack.oil deque.oil heap.oil table.oil bitset.oil
     order.oil fenwick.oil dsu.oil vector.oil)
"$oil" build "${lib[@]}" examples/route.oil -o "$d/route"
"$oil" build "${lib[@]}" examples/frequency.oil -o "$d/frequency"
"$oil" build "${lib[@]}" examples/spanning.oil -o "$d/spanning"
"$oil" build "${lib[@]}" examples/distances.oil -o "$d/distances"
"$oil" build arena.oil vector.oil examples/reverse.oil -o "$d/reverse"
"$d/route"
"$d/spanning"
"$d/distances"
printf 'aaa\000\377\377bc' | "$d/frequency"
printf '\n0123456789' | "$d/reverse"
```

The [tile route](examples/route.oil) uses a queue, two bitsets and a map
to find a shortest path. It unwinds the predecessor chain with a stack.
The [binary histogram](examples/frequency.oil) counts bytes from stdin,
including NUL, and uses a priority queue to print up to five
`byte count` pairs. Equal counts appear in ascending byte order.
The [minimum spanning tree](examples/spanning.oil) sorts paired weight
and edge columns and uses disjoint sets to skip cycles. It prints the
endpoints and weight of each selected edge, then the total weight.
The [weighted shortest paths](examples/distances.oil) example uses an
indexed priority queue to update tentative distances in place. Binary
search over sorted source IDs locates each vertex's outgoing edges.
The [byte reversal](examples/reverse.oil) example starts with room for
eight bytes and doubles vector capacity as needed. It accepts up to one
MiB of binary stdin and emits the bytes in reverse order.

## Allocate and check

1. Call `coll_arena(start, cells)` once for a disjoint region you own.
   Both arguments count **64-bit cells**. The workspace spans
   `[0, 4194304)`. An arena needs at least four cells.
2. Match the returned `result`. The `ok` branch contains a `u64` handle.
   Use it with `stack_new(arena, capacity)`, `deque_new`, `heap_new`,
   `iheap_new`, `set_new`, `map_new`, `bitset_new`, `ordset_new`,
   `fenwick_new`, `dsu_new` or `vec_new(arena, capacity, bits)`. Each returns
   another checked handle. Capacities are positive. Only vectors can grow
   their capacity after construction.
3. Use `coll_len(h)`, `coll_capacity(h)` and `coll_space(h)` for the live,
   total and remaining entries. For an arena these count payload cells.
   Copying a handle shares the same collection.
4. Reserve extra scratch storage with `coll_reserve(arena, cells)`.
   Success returns a **cell index**. Multiply this by eight for a packed
   byte offset. The histogram demonstrates the conversion. A failed
   reservation leaves the cursor unchanged. Reserved cells retain previous
   contents until you overwrite them.

The pure functions below return the number of cells needed, including
each object's three header cells. Combine successful counts with
`sat_add`, add scratch storage and pass the sum to `arena_cells` to include
the arena header. For example, a queue of 7 and a map of 11 use
10 + 25 payload cells. Their arena needs 38 cells.

| Planner | Cells | Meaning of n |
| --- | --- | --- |
| `arena_cells(n)` | 3 + n | Total payload cells |
| `stack_cells(n)`, `deque_cells(n)` | 3 + n | Values |
| `heap_cells(n)` | 3 + 2n | Priority and value pairs |
| `iheap_cells(n)` | 3 + 3n | Priority, ID and inverse position |
| `set_cells(n)`, `ordset_cells(n)` | 3 + n | Distinct keys |
| `map_cells(n)` | 3 + 2n | Distinct keys with values |
| `dsu_cells(n)` | 3 + n | Vertex IDs in [0, n) |
| `fenwick_cells(n)` | 3 + n | Weight buckets |
| `bitset_cells(n)` | 3 + ceil(n / 64) | Possible keys in [0, n) |
| `vec_cells(n, bits)` | 3 + ceil(n × bits / 64) | Unsigned integer elements |

Each function in [api.txt](api.txt) returns a `result` except for
`coll_error(code)`, which returns a message as `bytes`. Planners and
`coll_error` are pure. All other calls require `needs { native }`.
Priorities, sparse keys and ordinary collection values must fit the result
payload, from 0 through 9,223,372,036,854,775,807. Packed vectors accept
the full range of the selected width. A bitset can cover up to 4,194,303 keys.

| Error | Meaning |
| --- | --- |
| 1 | Invalid size, element width, arena bounds, aliased transfer or incompatible input lengths |
| 2 | Invalid handle, wrong collection kind or inconsistent header |
| 3 | Full collection or insufficient workspace |
| 4 | Missing key, empty collection, invalid index or invalid range |
| 5 | Value exceeds its element width or the 63-bit single-read limit |

These codes apply to collection results. I/O results carry Linux errors
separately. Failed collection operations preserve live entries.

## Operations

All indexing starts at zero. Push operations return the new length.
Clear operations return zero. Removing an entry leaves its storage
available for reuse inside the collection.

### Packed unsigned vectors

Use `arena.oil` followed by [vector.oil](vector.oil). The call
`vec_new(arena, capacity, bits)` starts an empty vector of 1, 2, 4, 8, 16,
32 or 64-bit unsigned elements. `vec_bits(h)` returns the width. Elements
occupy consecutive fields from the low bits of each cell upward. A vector
of 17 four-bit values needs two data cells and three header cells.

* `vec_at(h, i)` reads a live element. For values above the 63-bit single-read
  limit it returns error 5. To read any 64-bit value, unpack
  `vec_low32(h, i)` and `vec_high32(h, i)` and combine their payloads with
  `lo | wrap_mul(hi, 4294967296)` before any intervening mutation.
* `vec_set(h, i, value)` overwrites a live element. `vec_insert(h, i, value)`
  shifts the suffix right and accepts any index through the length.
  `vec_push(h, value)` appends. `vec_remove(h, i)` deletes a live element
  and closes the gap. Each returns the resulting length.
* `vec_resize(h, length, fill)` discards a suffix or initializes each new
  element with `fill`. It returns the new length. All supplied values,
  including `fill` when shrinking, must fit the width. A length above
  capacity returns error 3. Use length zero to clear the vector.

Growth is explicit. `vec_reserve(arena, h, capacity)` takes the original
arena and a positive request up to 4,194,303 elements. It returns the
larger of the current and requested capacities. The handle, length and
live elements stay valid. Growth first uses any remaining room in the
last cell. If the vector ends at the arena cursor, only additional cells
are reserved. Otherwise growth beyond that cell needs a new reservation
of `ceil(capacity × bits / 64)` cells and copies the live data. The old
reservation remains occupied until the arena is discarded. Insufficient
space leaves the cursor and vector unchanged.

Reads, writes, pushes and shrinking take constant time. Insertion and
removal move the affected suffix. Expanding the length takes time
proportional to the number of added elements.

### Stack and queue

* `stack_push(h, v)`, `stack_pop(h)` and `stack_top(h)` work at the top.
  `stack_at(h, i)` counts from the bottom. `stack_truncate(h, keep)`
  discards a suffix and returns the retained length. It cannot grow a stack.
* Use `deque_push_back(h, v)` and `deque_pop_front(h)` for FIFO order.
  `deque_push_front` and `deque_pop_back` work at the other ends.
  `deque_front`, `deque_back` and `deque_at(h, i)` inspect without removing.
  `deque_clear(h)` empties the ring.
* `deque_transfer(dest, source, count)` appends exactly that many entries
  from the source front and returns the number moved. Both handles must
  be distinct. The operation checks both sizes before copying. At most
  three contiguous byte copies cover both possible wrap points.

### Stack ordering

* `stack_sort(h)` sorts the live entries in ascending order, so the next
  pop returns the largest value.
* `stack_sort_pairs(keys, values)` sorts two equal-length stacks together,
  first by key, then by value. For example, sort weights and edge IDs to
  process lighter edges first, breaking ties by ID. Equal handles sort
  one stack. Different lengths return error 1 before either stack changes.

Both return the live length. They use in-place heapsort with constant
scratch space, no extra reservation and O(n log n) worst-case time.

### Selecting a rank

Use `stack_select(h, index)` to find the value at a zero-based rank
without requiring a full sort. For example, rank 4 gives the median of
nine samples. The call rearranges the stack in place. Entries before
the rank are at most the returned value and entries after it are at
least that value. Their relative order is unspecified. An index at or
past the live length returns error 4 and leaves the stack untouched.

Three-way partitioning places all copies of the pivot together. After
at most `2 × (1 + floor(log2(n)))` partition rounds, a heapsort
fallback bounds worst-case time to O(n log n). Scratch space is constant.

### Binary search and ordered sets

After sorting a stack, `stack_lower_bound(h, key)` returns the first
index with a value at least `key`, and `stack_upper_bound(h, key)` the
first with a value strictly greater. Both return the length if none
qualify. Their difference counts copies of the key. Both take O(log n)
time. Keep the stack ascending between calls. Unsorted input gives no
meaningful bound and the library does not scan to check that precondition.

For a collection that maintains ascending order, use `ordset_new`.
Each distinct key needs one cell. No scratch reservation is needed.

* `ordset_has`, `ordset_insert`, `ordset_remove` and `ordset_clear`
  follow the hash set conventions. Membership takes O(log n) time.
  Insert and remove may move a suffix, taking O(n) time.
* `ordset_rank(h, key)` counts keys strictly below `key` in O(log n)
  time, even if that key is absent. `ordset_at(h, rank)` reads a key
  by zero-based rank in constant time. Mutations can change ranks.
* `ordset_erase(h, start, stop)` deletes ranks in [start, stop) with
  one suffix move and returns the number removed. To delete keys in
  [a, b), pass their two ranks. Both ranks may equal the length.

### Dynamic weights and prefix sums

A Fenwick tree keeps one nonnegative weight for each index in [0, n).
All start at zero. `coll_len` counts nonzero weights. `coll_space`
counts zero weights. The total must fit 63 bits. An update or build
that would exceed that total returns error 5 before any change.

* `fenwick_at(h, i)` reads one weight. `fenwick_set(h, i, weight)` and
  `fenwick_add(h, i, amount)` return the new weight.
* `fenwick_prefix(h, stop)` sums [0, stop). `fenwick_sum(h, start, stop)`
  sums [start, stop). An empty range has sum zero.
* `fenwick_select(h, rank)` returns the bucket containing that zero-based
  rank in the expanded sequence of weights. For weights [0, 4, 0, 2],
  ranks 0 through 3 map to bucket 1, and 4 and 5 to bucket 3. A rank at
  or past the total returns error 4. This also supports weighted sampling
  by passing a uniformly drawn rank.
* `fenwick_build(h, weights)` replaces the tree from a stack of exactly
  n weights and returns the number of nonzero buckets. It preserves the
  stack. A length mismatch returns error 1. `fenwick_clear(h)` zeroes
  all weights.

Construction, build and clear take O(n) time. Other tree operations
take O(log n) time. None require a scratch reservation.

### Disjoint sets

`dsu_new(arena, n)` puts each vertex in [0, n) in its own component.
`coll_len` counts components. `coll_space` counts successful merges
since construction or reset. All vertices remain available.

* `dsu_union(h, a, b)` joins two components, returning one for a merge
  and zero if the vertices were already connected. The larger component
  keeps its representative. Ties favor the smaller representative.
* `dsu_find(h, vertex)` returns the current representative, which can
  change on a later union. `dsu_connected(h, a, b)` tests connectivity.
  `dsu_size(h, vertex)` counts vertices in that vertex's component.
* `dsu_reset(h)` discards all connections and returns n. Individual
  merges cannot be undone.

Construction and reset take O(n) time. Union by size bounds the path
length by O(log n). Queries halve paths as they walk them, changing the
internal links while preserving the partition. No scratch space is needed.

### Priority queue

* `heap_push(h, priority, value)` inserts an entry. Smaller priorities come
  first. Ties use the smaller value. Exact duplicates are allowed.
* `heap_priority(h)` and `heap_peek(h)` read the first priority and value.
  `heap_pop(h)` removes that entry and returns the value.
* `heap_replace(h, priority, value)` returns the old first value and inserts
  its replacement in one downward repair. An empty heap returns error 4.
* `heap_build(h, priorities, values)` replaces the heap in linear time from
  two equally sized stacks, pairing entries by index. It leaves the stacks
  intact and returns the length. Use empty stacks to clear a heap.

### Indexed priority queue

Use `iheap_new(arena, n)` for dense IDs in [0, n), with one pending
priority per ID. Lower priorities come first. Ties prefer smaller IDs.
The queue stores an extra cell per ID to locate it after each heap swap.

* `iheap_set(h, id, priority)` inserts or replaces a priority in either
  direction. It returns one on insertion and zero on replacement.
* `iheap_relax(h, id, priority)` inserts a missing ID or lowers its
  priority. It returns one if the queue changed and zero otherwise.
  A popped ID can be reinserted. In Dijkstra's algorithm, track settled
  vertices separately as shown in the shortest paths example.
* `iheap_has(h, id)` tests membership. `iheap_priority(h, id)` reads
  the priority and `iheap_remove(h, id)` removes that ID and returns
  its old priority. An absent ID returns error 4 for these last two calls.
* `iheap_peek(h)` and `iheap_pop(h)` return the first ID, with pop
  removing it. Both return error 4 for an empty queue.

Construction and `iheap_clear(h)` take O(n) time. Lookups are constant
time. Other updates take O(log n) time and require no scratch reservation.

### Sparse keys and counts

* `set_has(h, key)` and `map_has(h, key)` return one for presence and zero
  for absence. `set_insert` and `set_remove` return one for a change and
  zero otherwise. `set_clear` and `map_clear` empty their tables.
* `map_put(h, key, value)` returns one on insertion and zero on replacement.
  `map_get` reads the value. `map_take` returns it and removes the key.
  `map_add(h, key, amount)` starts a missing count at zero and returns the
  new sum. Overflow leaves the old count intact.
* `table_next(h, start)` returns the first occupied slot at or after
  `start`, or the capacity when exhausted. Read `table_key_at(h, slot)`
  and, for maps, `map_value_at(h, slot)`. Resume at `slot + 1`. Mutations
  may relocate entries. Restart traversal after a mutation.

Hashing is deterministic. Probes stop within one lap. The tables support
every slot, but lookups and deletion may scan the whole capacity in a
cluster. Reserve spare capacity for frequent insertions and misses.

### Dense integer keys

* `bitset_has`, `bitset_insert`, `bitset_remove` and `bitset_clear`
  follow the set conventions. Out-of-universe keys return error 4.
* `bitset_next(h, start)` returns the next **key** at or after start.
  The capacity signals exhaustion. Empty words are skipped.
* `bitset_insert_range(h, start, stop)` and
  `bitset_remove_range(h, start, stop)` operate on [start, stop).
  Empty ranges are valid. Both return the new cardinality.
* `bitset_union`, `bitset_intersect`, `bitset_subtract` and `bitset_xor`
  update the left operand and return its new cardinality. Both operands
  must cover the same universe. Passing one handle twice is valid.

## Ownership and limits

Allocation advances one cursor. Individual collections retain their
reservations until the arena is discarded. Keep arena regions disjoint
and stop using every old handle before reusing a region. Handles encode
the base, capacity and kind without a generation number. A vector handle
stores the owner base in place of capacity and keeps its current payload
location and capacity in the header. Public calls
check the handle against the live header before accessing data. A raw
workspace write, an overlapping packed buffer or a forged handle can
violate those invariants. Clearing removes logical entries and leaves
old bytes in memory. Use one caller at a time because some traversals use
a private cursor. The bootstrap shares one namespace, so leading
underscores mark internal helpers by convention.

## Verify

Run [verify.sh](verify.sh) in this directory. It builds x64 and ARM64
binaries and runs the host version. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to execute both and compare each target's bytes
across compilers. The tests cover exact workspace fits, overflow, every
gap position in a full wrapped collision cluster and 116,224 deterministic
steps against independent reference models. They also check all ranks of
a duplicate-heavy stack, adversarial selection pivots, all seven vector
widths, in-place and relocated growth, the five examples, invalid calls
and drift in the public signature list.
