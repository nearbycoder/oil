# Freestanding DEFLATE and zlib

Compile `../codec/common.oil`, `../codec/checksum.oil`, then
[inflate.oil](inflate.oil). All positions and sizes are `u64` byte counts
in the same 32 MiB packed workspace. Use a source slice `(src, n)`,
a destination slice `(dst, cap)` and an eight-byte-aligned scratch region
starting at `work`. The three declared ranges must be disjoint.
`inflate_work_size()` returns 32,768 scratch bytes.

* `inflate_raw(src, n, dst, cap, work)` decodes one DEFLATE stream.
* `inflate_zlib(src, n, dst, cap, work)` additionally validates the window
  header, rejects preset dictionaries and verifies the Adler-32 trailer.

Both operations return `result` and need `native`. Success gives
`ok(bytes_written)`. Discard the destination on error because a valid
prefix may have been produced. The input is never modified.

| Error | Meaning |
| --- | --- |
| 1 | Invalid span or scratch alignment |
| 2 | Output capacity exceeded |
| 3 | Overlapping buffers |
| 4 | Invalid stream or unsupported block type |
| 5 | Checksum mismatch |
| 6 | Preset dictionary required |
| 7 | Truncated input |
| 8 | Unexpected trailing bytes |
| 9 | Invalid Huffman tree or branch |
| 10 | Distance outside available history or window |

The decoder supports stored, fixed and dynamic Huffman blocks. Run
`./verify.sh` and set
`QEMU_AARCH64` on x64 to compare the two seeds and execute both targets.

## Embedded streams

`inflate_raw_prefix(src, n, dst, cap, work)` accepts bytes after the end
of one raw stream. On `ok(info)`, use `inflate_consumed(info)` to advance
the source by complete bytes, including the last partially used byte.
`inflate_written(info)` gives the output length. No decoder state remains
live between calls. Each stream must fit the supplied input slice and
destination capacity. The [prefix example](tests/prefix.oil) walks
consecutive independent streams at an unaligned input offset.

## Gzip members

Add [gzip.oil](gzip.oil) after the decoder sources.
`inflate_gzip(src, n, dst, cap, work)` accepts one member and returns its
uncompressed length. `inflate_gzip_prefix` accepts the same arguments and
uses the embedded-stream result described above. Both verify CRC-32 and
the uncompressed size, handle optional header CRC, extra fields, names
and comments, and reject reserved flags. Names are never used as paths.

Use `inflate_gzip_all(src, n, dst, cap, work)` for one or more adjacent
members without extra padding. It returns the total uncompressed length
and starts each member with empty history. A later failure invalidates
the entire result. No member may reuse another's output as a dictionary.

## Performance checks

Run `python3 -B tests/timing.py` here for a local comparison of stored
blocks, Huffman-only literals, indexed records and repeated matches. Each workload emits
1 MiB. The script discards one warmup, shuffles eleven rounds and
verifies the bytes from every timed process. Timings include launch,
file input and piped output.

## Unpack a file

The [unpack example](examples/unpack.oil) reads up to 8 MiB of compressed
input and accepts up to 16 MiB of output. It verifies the complete stream
before its first write. From this directory on Linux x64, run

```sh
../../seeds/oil-linux-x64 build ../codec/common.oil ../codec/checksum.oil \
  inflate.oil gzip.oil examples/unpack.oil -o ./unpack
./unpack gzip < input.gz > output.bin
```

Other supported modes are `raw` and `zlib`. The command returns 2 with
a diagnostic on malformed input or a capacity failure. It treats every
gzip member as part of the same output. Decompression and integrity
checks run entirely in the Oil executable.

## Preset dictionaries

Compile [dictionary.oil](dictionary.oil) after [inflate.oil](inflate.oil)
for `inflate_zlib_dict(src, n, dst, cap, work, dict, size)` and
`inflate_raw_dict(src, n, dst, cap, work, dict, size)`. The dictionary is
a packed read-only range that must be separate from scratch and output.
The zlib variant validates DICTID over the complete dictionary if the
stream requests one, and ignores dictionary bytes otherwise. A mismatched
ID returns code 5. Raw DEFLATE has no dictionary identifier. Both modes
limit history to the active window and exclude the dictionary from the
returned byte count.


## Validation

`./verify.sh` checks both compilation directions and runs each binary on
its matching CPU or emulator. The suite uses zlib as a test oracle, including
5,704 mutated and truncated inputs, checks hand-constructed malformed trees
and exercises lookahead at the last workspace byte. `./verify.sh --stress`
also checks exact and one-byte-over limits for the unpack command, including
a compressed payload that would expand past 16 MiB. Tests use Python 3.10
or newer. The decoder itself uses no host libraries.
