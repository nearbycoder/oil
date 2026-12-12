# Size a batch job

Implement the pure function
`fn batches(items: u64, capacity: u64) -> result<u64, bytes>`.
Return the minimum number of batches needed if each holds at most
`capacity` items. An empty job needs zero batches. Zero capacity always
returns `err("capacity")`, even for an empty job. Support the full u64
range. For example, 17 items at capacity 8 need 3 batches.
