# Oil development log

The 1,000-iteration campaign starts after [0a98478](https://github.com/nearbycoder/oil/commit/0a98478091296be046f735636c05e8ce297cbc53).
Use a commit with a tested implementation, distinct compatibility contract or
reproducible measurement as the unit of progress. A suite with 1,000 generated
inputs is one investigation. Repeated test runs, deployment commits and
unmodified third-party results contribute no iterations.

## First 100 changes

The [first 100 commits](https://github.com/nearbycoder/oil/compare/0a98478...242dd8b)
include file and stream I/O, indexed diagnostics, component libraries, new
target generators and hosted command repairs. The history records scoped
experiments and their associated code. The [roadmap](roadmap.md) tracks
the older feature backlog separately.

* [Hosted compatibility](../bench/results/conformance.json) now covers 735
  cases after 430 new native contracts. Each comparison checks stdout and
  exit status, with sorting on selected listings. The full matrix passed on
  the Linux x64 build at ef2a8d1. These results apply only to the hosted CLIs.
* All five [freestanding commands](../bootstrap/tools/README.md) run from
  the self-hosted compiler. Use the [separate harness](../bench/freestanding.py)
  to verify their outputs before measuring. None led Blood on median wall
  time in the [first complete run](../bench/results/history/freestanding-first.json)
  at [5982d60](https://github.com/nearbycoder/oil/tree/5982d60). This run used
  31 shuffled rounds on logical CPU 6. Search and JSON have the largest
  gaps. Keep this measurement available as the baseline for compiler work.
* New independent generators cover [integer Wasm](../bootstrap/targets/wasm/README.md),
  [Windows x64](../bootstrap/targets/windows/README.md) and
  [macOS ARM64](../bootstrap/targets/macos/README.md). Each implements a subset.
  Windows tests ran under Wine. Apple signing and execution need an Apple host.
* Compiler verification includes self-compilation, cross-generation, an
  independent reference build, and actual execution on Linux x64 and emulated
  Linux ARM64. Use [the test script](../scripts/verify.sh) with
  `QEMU_AARCH64` set to include emulated execution.

## Following changes

Shorter machine instructions and inlining remove call overhead from cell
access and arithmetic. A separate 64 MiB zero-fill region enables packed
pixels only when a program accesses them. Future runs should compare
identical inputs, flags and reference binaries and retain slow cases.

## First thousand commits

The [campaign history](https://github.com/nearbycoder/oil/compare/0a98478...70e9eb7)
contains 1,050 commits through `70e9eb7`, including examples, tests,
measurements and documentation. Excluding commits that touch only Markdown
or text files leaves 1,027 changes. Under that filter the thousandth change
was [a range-loop optimization](https://github.com/nearbycoder/oil/commit/69a75bf).
These counts describe development activity. The [three-run comparison](../bench/README.md#earlier-disk-batching-study)
and [compatibility reports](../bootstrap/tools/) measure results.

The following checkpoints use the complete commit sequence, including docs.
Each row names the change at that point. To inspect the intervening changes,
run `git log --reverse --oneline 0a98478..cb094fa`.

| Commit number | Revision | Change |
|---:|---|---|
| 100 | `242dd8b` | Project input records directly and batch output |
| 200 | `531a5fe` | Stream CSV with mixed line endings |
| 300 | `23e7df4` | Normalize timestamps and preserve time zone offsets |
| 400 | `5648443` | Count binary input and report frequent values |
| 500 | `af209f9` | Sort and deduplicate arrays with stable merge passes |
| 600 | `07fe329` | Emit decimal and UTF-8 output from Wasm |
| 700 | `1688fcd` | Support lexical filters, recursion and path streams |
| 800 | `5affe49` | Compare compatibility reports across targets |
| 900 | `98fff6c` | Test jq stream round trips and invalid events |
| 1,000 | `cb094fa` | Check signed image sizes in the Darwin generator |

## Verification after the first thousand

* [The three-run study](../bench/README.md#earlier-disk-batching-study)
  at `09eb330` used the same self-hosted binaries throughout. All 11
  workloads had lower median wall time than both peers in each batch.
  The [audit](../bench/series.py) keeps every round and reports executable
  size separately. The [optimization notes](../bench/optimization.md)
  identify remaining uncertainty in search and disk accounting.
* [The compiler study](../bench/selfhost.md) compares complete builds using
  `70e9eb7` and `0d98969`. Self-compilation on Linux x64 took a median
  10.91 ms after the change. The full suite also rebuilds both seeds
  using the independent reference compiler and compares their bytes.
* The [Wasm runtime tests](../bootstrap/targets/wasm/README.md#runtime-checks-and-crude-integration)
  cover dynamic bounds, while loops, effects and immutable text snapshots.
  For a repeatable scene set use [Crude at 2f3c0c2](https://github.com/nearbycoder/crude/tree/2f3c0c27052b239083f84db0d0acd513868f9f2a).
  The host feeds keys, taps and timer values into a persistent instance
  for each scene. Node runs the Wasm modules. Linux x64 and emulated
  ARM64 run the Oil compilers.

## Next 200 tested changes

The [work after 23ca7cf](https://github.com/nearbycoder/oil/compare/23ca7cf...6320590)
includes 199 changes under `bootstrap/` and one new set of independent
byte-level benchmark fixtures. The count excludes merge commits, caption
corrections, publication, repeated tests and later integration work. To
inspect the 200 commit subjects and patches, run the following commands
from a full checkout.

```sh
git rev-list --no-merges --count 23ca7cf..6320590 -- bootstrap bench/streams.py
git log --no-merges --reverse --stat 23ca7cf..6320590 -- bootstrap bench/streams.py
```

| Area | Changes | Examples |
|---|---:|---|
| [Libraries](../bootstrap/lib/) | 84 | Buffered streams, composable retries, JSON, game simulation, QOI and Unicode editing |
| [Existing commands](../bootstrap/tools/) | 31 | Color and regex behavior, jq streams, AWK records, time zones and empty directories |
| [Seven streaming commands](../bootstrap/examples/streams/run.sh) | 42 | Byte and line counts, prefix and suffix selection, columns, grouped lines and translation |
| [Developer tools](../bootstrap/tools/README.md#developer-tools) | 24 | Source edits, dependency paths, effect diagnostics and API comparisons |
| [Target generators](../bootstrap/targets/) | 18 | Checked slices, packed I/O and optional pixel storage |
| [Benchmark fixtures](../bench/streams.py) | 1 | Fourteen pipe workloads with independently generated output |

<details>
<summary>Commits by component</summary>

| Component | Changes | Revisions |
|---|---:|---|
| [bench/streams.py](../bench/streams.py) | 1 | [`33ada65`](https://github.com/nearbycoder/oil/commit/33ada65b850be19a54147c93c0e1077d10aa6f52) |
| [bootstrap/lib/cli](../bootstrap/lib/cli) | 6 | [`ddfe498`](https://github.com/nearbycoder/oil/commit/ddfe498bcc017eee215dca72180abce83264ae29) [`580e84b`](https://github.com/nearbycoder/oil/commit/580e84b0d046c6455d7416b73279e6f4c1573edd) [`8fdf3bb`](https://github.com/nearbycoder/oil/commit/8fdf3bb29d13f7646a52fb11c29f6f6d4b6d1adf) [`4c88559`](https://github.com/nearbycoder/oil/commit/4c88559d3910adf36c62ff3dcadce7e43a3ce548) [`c40a5cb`](https://github.com/nearbycoder/oil/commit/c40a5cbf17892460263a7c22568e1122891131cf) [`566991e`](https://github.com/nearbycoder/oil/commit/566991e4e14b6db2b66876fbdce222f272d2ccdc) |
| [bootstrap/lib/codec](../bootstrap/lib/codec) | 6 | [`d2a32aa`](https://github.com/nearbycoder/oil/commit/d2a32aaaab5ced2a3ec9fb8875787f08d16c0267) [`7396643`](https://github.com/nearbycoder/oil/commit/73966438dbc6e8bfbcbf7f562b50a5eba5da6109) [`7e190ec`](https://github.com/nearbycoder/oil/commit/7e190ec6b53d2123d8f8d6db589813a0c3ca4d92) [`7430ca8`](https://github.com/nearbycoder/oil/commit/7430ca8db0c49431883396abe46b71b412d7de3a) [`6bf4abc`](https://github.com/nearbycoder/oil/commit/6bf4abcfb245f549d4040f585e57fc3853c62da8) [`8662d09`](https://github.com/nearbycoder/oil/commit/8662d096cfa17dd20a7c3bbcc504f295e2ba08fc) |
| [bootstrap/lib/collections](../bootstrap/lib/collections) | 6 | [`bf9640d`](https://github.com/nearbycoder/oil/commit/bf9640d426e08b8e4e11c4ed6eae06bc04dac41c) [`7e37932`](https://github.com/nearbycoder/oil/commit/7e37932860e7ecf704d8abfb6f2c1ae8bb2121cd) [`9cbc50c`](https://github.com/nearbycoder/oil/commit/9cbc50c895518d627010cda7a034cc0e0df69e64) [`a52f5b5`](https://github.com/nearbycoder/oil/commit/a52f5b5068aece3f0dd1a36b6fd44e5cd9bc6e84) [`7087c9e`](https://github.com/nearbycoder/oil/commit/7087c9efa1700a16af3591375681ef3d165629d4) [`ab0458e`](https://github.com/nearbycoder/oil/commit/ab0458ecaf412549c81b5da49c2d84e426ec43bd) |
| [bootstrap/lib/csv](../bootstrap/lib/csv) | 6 | [`b784aed`](https://github.com/nearbycoder/oil/commit/b784aed02be3041c13917cb41682b264edbd78f0) [`9354e96`](https://github.com/nearbycoder/oil/commit/9354e96b8126e4b6158c6d9d7c402e91cac086da) [`028ae4b`](https://github.com/nearbycoder/oil/commit/028ae4b9028ad2389b8d77a2789ccc54ce9c6bb9) [`46bad39`](https://github.com/nearbycoder/oil/commit/46bad3910dcfe5cf8845d6313f8fb80264b63fff) [`6555d6a`](https://github.com/nearbycoder/oil/commit/6555d6aa022a0443972a8d653ac1977e87c4acb6) [`4cd37a6`](https://github.com/nearbycoder/oil/commit/4cd37a63affa0d384ae40f40abcb2ca8e7cd48c1) |
| [bootstrap/lib/effect](../bootstrap/lib/effect) | 6 | [`f222eea`](https://github.com/nearbycoder/oil/commit/f222eeae1d046f179e38f8aba30cdec1c0488b96) [`57437f8`](https://github.com/nearbycoder/oil/commit/57437f88eb6cf7da893eb50ba2424d1e329e9dfc) [`b481a18`](https://github.com/nearbycoder/oil/commit/b481a187ef0330c8400666321e7354b3c087e2ac) [`0370860`](https://github.com/nearbycoder/oil/commit/037086075499e4cc4d53c5aae8d13bad3e317d32) [`b3dfbef`](https://github.com/nearbycoder/oil/commit/b3dfbef7e9aef33f43263cc068d14cfd9bcccde7) [`a6fd764`](https://github.com/nearbycoder/oil/commit/a6fd7640990ff5517bf13c8951b1765c65633cdf) |
| [bootstrap/lib/fixed](../bootstrap/lib/fixed) | 6 | [`a12e597`](https://github.com/nearbycoder/oil/commit/a12e5976d3b74f30c62eaaccc812c3e0ecac1312) [`184de4b`](https://github.com/nearbycoder/oil/commit/184de4b177d95add740550853b5910b2fe3eaa9e) [`b3ff867`](https://github.com/nearbycoder/oil/commit/b3ff867143e1d89a957679ec1e8a322ff9cf7a93) [`76a5a73`](https://github.com/nearbycoder/oil/commit/76a5a73f57615158a9116eeaa9081142190510dc) [`bef6d4b`](https://github.com/nearbycoder/oil/commit/bef6d4bd00ac2e3787eb285e540d8bbffce76be9) [`be26a0b`](https://github.com/nearbycoder/oil/commit/be26a0be1c8d88f9465f6af25b03aff284afca31) |
| [bootstrap/lib/game](../bootstrap/lib/game) | 6 | [`c37687f`](https://github.com/nearbycoder/oil/commit/c37687f621c9ef4f92bd9fb12969026fbf864804) [`125b433`](https://github.com/nearbycoder/oil/commit/125b4339ad6aee70734f641fd0e5d320f9a339a7) [`9cbdccd`](https://github.com/nearbycoder/oil/commit/9cbdccdcc353068326b240cc2106ed527c3a4a94) [`5625a5f`](https://github.com/nearbycoder/oil/commit/5625a5f3548501aef55330a967c0256fc7d65372) [`08c2437`](https://github.com/nearbycoder/oil/commit/08c24375ad54a426f0ee49d6c7546abf6be13a6c) [`1d50dff`](https://github.com/nearbycoder/oil/commit/1d50dffb4fdc3da10774f045f10c5f0e884bb941) |
| [bootstrap/lib/http](../bootstrap/lib/http) | 6 | [`397381e`](https://github.com/nearbycoder/oil/commit/397381eb641f19e497dd5a864ba6452a984062cc) [`66bed62`](https://github.com/nearbycoder/oil/commit/66bed628ea4bd88122d565d8e408ce6cea70dab2) [`b5e884b`](https://github.com/nearbycoder/oil/commit/b5e884b0abe381367d286a0c472d014bc516cbb8) [`f31eabd`](https://github.com/nearbycoder/oil/commit/f31eabd7b8a975b0d19596532c60ace38654c0aa) [`00564dc`](https://github.com/nearbycoder/oil/commit/00564dc45f6dd43d1b7c6bc34a39c8f11377e913) [`c38cda7`](https://github.com/nearbycoder/oil/commit/c38cda77dd40a667729ac046a9bcedf4fb7fa835) |
| [bootstrap/lib/image](../bootstrap/lib/image) | 6 | [`2fbccd8`](https://github.com/nearbycoder/oil/commit/2fbccd8651969fa89e6946f63c5eb0a3a0814150) [`57d506e`](https://github.com/nearbycoder/oil/commit/57d506e9228e56bbeed178a4352d221e43e4f284) [`c4034c8`](https://github.com/nearbycoder/oil/commit/c4034c84efc20ac79484f3c177b450d4e68af933) [`e35e651`](https://github.com/nearbycoder/oil/commit/e35e651b22fbfe0db4492f8e9ea5cd8aa4aa28fa) [`6f9a7f8`](https://github.com/nearbycoder/oil/commit/6f9a7f863bf3c19a9270e22d28e827001f8f4b0d) [`da999df`](https://github.com/nearbycoder/oil/commit/da999df12d14b5dcf26043d0350f76cb20957a84) |
| [bootstrap/lib/json](../bootstrap/lib/json) | 6 | [`9747fd7`](https://github.com/nearbycoder/oil/commit/9747fd7706526e565688b7ed9098e6daa0f02bf5) [`c34fdd7`](https://github.com/nearbycoder/oil/commit/c34fdd7488ddb9051045175106ac12684b9c008e) [`a5d4930`](https://github.com/nearbycoder/oil/commit/a5d493078d1d56e7c44ac2602434f4daa9d775fb) [`e2717a0`](https://github.com/nearbycoder/oil/commit/e2717a0ed4fba84f8cf9a92d93223bb309954a64) [`ef1cf88`](https://github.com/nearbycoder/oil/commit/ef1cf88a02419ff4e4f9e36c9a7423694cf28585) [`b360142`](https://github.com/nearbycoder/oil/commit/b3601422725e839a51dc654fea25476e693d7ef1) |
| [bootstrap/lib/raster](../bootstrap/lib/raster) | 6 | [`92c3e68`](https://github.com/nearbycoder/oil/commit/92c3e685df0173e58bae68bf974bf8d07d2604b9) [`7da61d6`](https://github.com/nearbycoder/oil/commit/7da61d687daeaac4ba3fdc2facb5ffde661ff7eb) [`ede24f2`](https://github.com/nearbycoder/oil/commit/ede24f21e3c341dcf3eef9c861c84a3eed56ac0c) [`934ed63`](https://github.com/nearbycoder/oil/commit/934ed63250c933831e4ee8f6dc08decf4e4e5163) [`58caedf`](https://github.com/nearbycoder/oil/commit/58caedf3b316e0c795a1956513bdbfafc5d5f7a3) [`30aa25b`](https://github.com/nearbycoder/oil/commit/30aa25b6ec10129264d543bb3b86669e867aad6f) |
| [bootstrap/lib/streams](../bootstrap/lib/streams) | 6 | [`9a09d98`](https://github.com/nearbycoder/oil/commit/9a09d98c031436d3b6c4c170e8ef61d88c39a317) [`ea434ea`](https://github.com/nearbycoder/oil/commit/ea434ea80231a565e45b925ef7be4d9f19838db4) [`316c99d`](https://github.com/nearbycoder/oil/commit/316c99d9b1fc99a4b6adc8b068e1ce877440cf0c) [`8a774e2`](https://github.com/nearbycoder/oil/commit/8a774e26c9a1eb1aef4409e2cf8dd1bf7ed6f7e9) [`54a6a0c`](https://github.com/nearbycoder/oil/commit/54a6a0c568c09379e1b1ae7a98d37502be48b27f) [`e8fc1bc`](https://github.com/nearbycoder/oil/commit/e8fc1bc43b4d6c5d732efd6c4c7c57acdb2c8a34) |
| [bootstrap/lib/time](../bootstrap/lib/time) | 6 | [`a3d818b`](https://github.com/nearbycoder/oil/commit/a3d818bcdb59fd55bb8aba0d2cafcc729407372e) [`ca34748`](https://github.com/nearbycoder/oil/commit/ca34748261703cd0d2a0afb6af934c39f9feed79) [`39ee732`](https://github.com/nearbycoder/oil/commit/39ee732d7a9599b0e8873cdffba498bf4da276e9) [`1a6e81b`](https://github.com/nearbycoder/oil/commit/1a6e81b8b53ef14270dc3ab0e9068c582355236b) [`a157090`](https://github.com/nearbycoder/oil/commit/a157090d4a064175fe406fe6db4437d194819d45) [`79980b6`](https://github.com/nearbycoder/oil/commit/79980b6c321e1565cb6d6f82083a50b5d641b7c5) |
| [bootstrap/lib/utf8](../bootstrap/lib/utf8) | 6 | [`8524a92`](https://github.com/nearbycoder/oil/commit/8524a926c929767c955c2f11ac5f7ce0d27edeae) [`7b86156`](https://github.com/nearbycoder/oil/commit/7b86156b68d0ea54c88d2a91a8d179c2962196d0) [`d4f81e9`](https://github.com/nearbycoder/oil/commit/d4f81e9d763535637ab7f6f2deb757ff8d3bcb8b) [`24973ed`](https://github.com/nearbycoder/oil/commit/24973ed8c812daad0ee2155c0be879f7b15d32d7) [`95a5fcf`](https://github.com/nearbycoder/oil/commit/95a5fcf530d99874ac823e4de737176f27901848) [`24f0e30`](https://github.com/nearbycoder/oil/commit/24f0e302284e75b53349108c17a101e9824edccf) |
| [bootstrap/targets/macos](../bootstrap/targets/macos) | 6 | [`27ef5e5`](https://github.com/nearbycoder/oil/commit/27ef5e508142c7b9fc88a084a587f2f128c301c4) [`ecec5e8`](https://github.com/nearbycoder/oil/commit/ecec5e8bb864072017be751064cdc09105713f77) [`b874743`](https://github.com/nearbycoder/oil/commit/b874743fade84386b46bd47bcb9df116723453ef) [`5164d0d`](https://github.com/nearbycoder/oil/commit/5164d0dc68c45d4b77a710a1afb49d3470195a9c) [`c41bec5`](https://github.com/nearbycoder/oil/commit/c41bec58c0c7350a9937395560aaad25d5d0de86) [`318f641`](https://github.com/nearbycoder/oil/commit/318f641e9dbd59209162775470596360b3349df8) |
| [bootstrap/targets/wasm](../bootstrap/targets/wasm) | 6 | [`4144ad0`](https://github.com/nearbycoder/oil/commit/4144ad074e4b0039f7189349c7ec43412099ee67) [`c06c9f0`](https://github.com/nearbycoder/oil/commit/c06c9f0facdb255cac94a6dcb7abac4b45f61b1d) [`bf5bf0a`](https://github.com/nearbycoder/oil/commit/bf5bf0a6a46a22130a1ff4c1d329380d9cd91077) [`12e2d3c`](https://github.com/nearbycoder/oil/commit/12e2d3cdb709d1b501c6a8881de9cfb96aee21e8) [`56b1ff3`](https://github.com/nearbycoder/oil/commit/56b1ff3c3e0d34f9cda7aa6f8998c6c683f5b626) [`6aa1c15`](https://github.com/nearbycoder/oil/commit/6aa1c15dd5b9f0249f937021acc6f34a993b3c58) |
| [bootstrap/targets/windows](../bootstrap/targets/windows) | 6 | [`d908542`](https://github.com/nearbycoder/oil/commit/d908542bf6dab04d6c3596fff38390171839febc) [`f5ef98b`](https://github.com/nearbycoder/oil/commit/f5ef98b3fe598d74f99e71147d7c865cb8942a44) [`9e9f267`](https://github.com/nearbycoder/oil/commit/9e9f267f8cb8b7a7b65134b20c9c861cb5252244) [`08df01f`](https://github.com/nearbycoder/oil/commit/08df01f6d20efc2223d557b60c3a489265f1c09e) [`5ce4b9c`](https://github.com/nearbycoder/oil/commit/5ce4b9c31e9a2d3216edde24aa49bfa43db1e720) [`e50476a`](https://github.com/nearbycoder/oil/commit/e50476ab4f099ddf7db9ad516b75136dcb8d276e) |
| [bootstrap/tools/oawk](../bootstrap/tools/oawk) | 6 | [`bfd8f8f`](https://github.com/nearbycoder/oil/commit/bfd8f8f7e1f6784e980283d6255ce485a85935d1) [`9344ae6`](https://github.com/nearbycoder/oil/commit/9344ae64e4e960c501da0f83e7c597b45cf21ecf) [`582febb`](https://github.com/nearbycoder/oil/commit/582febb85072e173656d50631a68a0f45b3a7a6f) [`95b117d`](https://github.com/nearbycoder/oil/commit/95b117d6265c4469480f40740988e58bd4f203cf) [`ee0283a`](https://github.com/nearbycoder/oil/commit/ee0283a6a44460472ac57d363e7ef086ecbc3f08) [`f8510e0`](https://github.com/nearbycoder/oil/commit/f8510e02f8823cff6f0e430424c35cc140ef008e) |
| [bootstrap/tools/ocut](../bootstrap/tools/ocut) | 6 | [`64f93e1`](https://github.com/nearbycoder/oil/commit/64f93e13cbbee19b3b45ac7f375824b4ac4e2814) [`bc228c2`](https://github.com/nearbycoder/oil/commit/bc228c254629f8b6b60e8e562f802cb5547beea8) [`c27250e`](https://github.com/nearbycoder/oil/commit/c27250ef3b863524fa4b85c87bcaa0114c137f05) [`2156e51`](https://github.com/nearbycoder/oil/commit/2156e51ba7b9759ae80eebff70ef0dbff95a62e1) [`4944fd3`](https://github.com/nearbycoder/oil/commit/4944fd3d9c1d6d5947d82a6ffbbb8ec40f8adeeb) [`50394b0`](https://github.com/nearbycoder/oil/commit/50394b045dce0ca7c2c6cec6bcff662b77f6bdf5) |
| [bootstrap/tools/odoc](../bootstrap/tools/odoc) | 6 | [`f8dd5b8`](https://github.com/nearbycoder/oil/commit/f8dd5b8e61f3fd091592614931136b42e0ac2c46) [`b863184`](https://github.com/nearbycoder/oil/commit/b863184a0ea1ce5251cc9cc2f632da3b4546be88) [`3788cd0`](https://github.com/nearbycoder/oil/commit/3788cd055336f86b113236ee6b4fe5e998bd2426) [`c4a97c1`](https://github.com/nearbycoder/oil/commit/c4a97c12d2aaca63c6c8d2052f2589f81ae44b4c) [`31b57e2`](https://github.com/nearbycoder/oil/commit/31b57e2235bda584182b8b1f57ef6542186c8e5a) [`e797ca3`](https://github.com/nearbycoder/oil/commit/e797ca36ca92c909698e7b2c22a71e54eddb6f84) |
| [bootstrap/tools/odu](../bootstrap/tools/odu) | 7 | [`faa4706`](https://github.com/nearbycoder/oil/commit/faa4706f0f9b3d3383b423d93efa2ea637260ecd) [`ba9005a`](https://github.com/nearbycoder/oil/commit/ba9005ab616c39b62e4ac570f456a06acbedcd83) [`0af5f54`](https://github.com/nearbycoder/oil/commit/0af5f54421bd0013a06d86c54d2069f2e3701ad8) [`1065454`](https://github.com/nearbycoder/oil/commit/10654547d15295c4a23ffb13e330e88b1ebbe924) [`e212700`](https://github.com/nearbycoder/oil/commit/e2127008625f42c44cb472ba31cf5046f4335a55) [`4ecdd51`](https://github.com/nearbycoder/oil/commit/4ecdd5123fdb29334c611bac4b9468daa0948b34) [`9df0c2f`](https://github.com/nearbycoder/oil/commit/9df0c2f80bc55eadefef82cba49ed9153dc13a20) |
| [bootstrap/tools/ofd](../bootstrap/tools/ofd) | 6 | [`76f41fe`](https://github.com/nearbycoder/oil/commit/76f41fe8dfde8cee6dd8a9fb18ad7db37a9204be) [`cb9f1f0`](https://github.com/nearbycoder/oil/commit/cb9f1f0f2f0659069e0e914aec4ca5b85c97ebec) [`0b2c88a`](https://github.com/nearbycoder/oil/commit/0b2c88a520d5239b95470f4662df0546fa498d66) [`d04fccf`](https://github.com/nearbycoder/oil/commit/d04fccf082fc84ce09b852e7b5be98fe03719944) [`44b8735`](https://github.com/nearbycoder/oil/commit/44b873578b6e721e667066eea8d4c930ab7918f6) [`5d8c98d`](https://github.com/nearbycoder/oil/commit/5d8c98d086977d9f2349556fb0a69e75e5cae04b) |
| [bootstrap/tools/ofmt](../bootstrap/tools/ofmt) | 6 | [`e3fc0e4`](https://github.com/nearbycoder/oil/commit/e3fc0e4c3ce59ce22e3e643366cf70109687b715) [`e29ac45`](https://github.com/nearbycoder/oil/commit/e29ac450a186c5aae7ffdf0a20d4065f6e125c77) [`39a4eba`](https://github.com/nearbycoder/oil/commit/39a4eba9227b7f42fbe61e5b4bdcc20600e64dce) [`06570ee`](https://github.com/nearbycoder/oil/commit/06570ee8c2dce5fb7255095eac416ad225c27cc8) [`b057706`](https://github.com/nearbycoder/oil/commit/b05770637c122c59fd9845ed0dd6e94d5aab02d7) [`3cb6764`](https://github.com/nearbycoder/oil/commit/3cb67644da0c6bfa8859673aceab67fab2c75ec6) |
| [bootstrap/tools/ogrep](../bootstrap/tools/ogrep) | 6 | [`5d36474`](https://github.com/nearbycoder/oil/commit/5d36474efa4ec059dc7c28b72ccc29da405fd3c2) [`320d5a3`](https://github.com/nearbycoder/oil/commit/320d5a314befac362dce5dee8b2c5485f4d5ea14) [`1c2a485`](https://github.com/nearbycoder/oil/commit/1c2a485697d3e87e371b06f29010e0e3e0f65307) [`ceeff33`](https://github.com/nearbycoder/oil/commit/ceeff337bf97eda051835b623f23e388d8671464) [`c68b29a`](https://github.com/nearbycoder/oil/commit/c68b29a91ccf3314ac662b00261283cfea9f1a29) [`51b4387`](https://github.com/nearbycoder/oil/commit/51b4387047c387de0bc25dd836d15d3f6699471c) |
| [bootstrap/tools/ohead](../bootstrap/tools/ohead) | 6 | [`69a3104`](https://github.com/nearbycoder/oil/commit/69a3104a2c5d8a397c83ecf42ba9937f241ed368) [`b8ee238`](https://github.com/nearbycoder/oil/commit/b8ee2384ccaab8f0dd4a604a33b9f37f0a6f1bbf) [`4ba9e44`](https://github.com/nearbycoder/oil/commit/4ba9e44d3953f68ae522e975e10f6668e0022177) [`2c0d876`](https://github.com/nearbycoder/oil/commit/2c0d876a26002d6dd30c8c2006d2e44c760d6388) [`30694e1`](https://github.com/nearbycoder/oil/commit/30694e13b45e8c0d2874b2b38873fd7498418d29) [`1aa1a15`](https://github.com/nearbycoder/oil/commit/1aa1a15c42ed4a94b5d40d17f8f8d1c11c9f39e5) |
| [bootstrap/tools/oindex](../bootstrap/tools/oindex) | 6 | [`714c4b7`](https://github.com/nearbycoder/oil/commit/714c4b7722d04f56cb38191cd6924e18da0bff06) [`ca6b4e8`](https://github.com/nearbycoder/oil/commit/ca6b4e8d792d7df3a34b989e4ac425047c1720f2) [`091d7fd`](https://github.com/nearbycoder/oil/commit/091d7fdb60f3a9460dad2155f0b2d6a7ac93a9b9) [`3fea317`](https://github.com/nearbycoder/oil/commit/3fea317b170468b2eee80bf3c7f7318a38ce7c55) [`a3322f3`](https://github.com/nearbycoder/oil/commit/a3322f376d7fefb1e05158e77e7aa587550d7bda) [`46a99bd`](https://github.com/nearbycoder/oil/commit/46a99bd4061e37226523967ac96999d5f7103c12) |
| [bootstrap/tools/ojq](../bootstrap/tools/ojq) | 6 | [`2a5d982`](https://github.com/nearbycoder/oil/commit/2a5d9827150a3b1148d3735698c6db9fb7bd5566) [`7bff674`](https://github.com/nearbycoder/oil/commit/7bff674a32d7be7e43b28c1ef147a134a570f853) [`5f0751f`](https://github.com/nearbycoder/oil/commit/5f0751f5e196fd6146afabe3d437d40e18cb9f9b) [`a0d8c7a`](https://github.com/nearbycoder/oil/commit/a0d8c7a56b0212e4d7c6d0c7ef898d4af9d65bbb) [`99a2cf0`](https://github.com/nearbycoder/oil/commit/99a2cf0b7f48771e2ebfe0d255d8f0ee5c274d8f) [`4c0d96d`](https://github.com/nearbycoder/oil/commit/4c0d96d1670f919a6bf5c51e58afc921552afc5d) |
| [bootstrap/tools/olint](../bootstrap/tools/olint) | 6 | [`54baeae`](https://github.com/nearbycoder/oil/commit/54baeae1008906f233ba34f3784ef57944147ece) [`4a3e8fb`](https://github.com/nearbycoder/oil/commit/4a3e8fb1121f592c45fc41d9c31051061ba998a9) [`d7dd8c4`](https://github.com/nearbycoder/oil/commit/d7dd8c4081685af0665bcc7a493cee9ed4142826) [`e955615`](https://github.com/nearbycoder/oil/commit/e955615ee3a077609af85f858dec31dbb78d4f9f) [`04c833a`](https://github.com/nearbycoder/oil/commit/04c833ac186d6b2970f1e1393d29ee3e9549b956) [`c53017b`](https://github.com/nearbycoder/oil/commit/c53017b8ce7c2262056b6af62ea1b245caa877f5) |
| [bootstrap/tools/opaste](../bootstrap/tools/opaste) | 6 | [`354d5b7`](https://github.com/nearbycoder/oil/commit/354d5b78b1cb026c72c296d292f44e061ca4e5fb) [`5314df8`](https://github.com/nearbycoder/oil/commit/5314df89a8d220d2302805dbe11d929e056279bb) [`7e3d77d`](https://github.com/nearbycoder/oil/commit/7e3d77d6bd67ac0d3af5ec06e198046c8501d8c5) [`798f073`](https://github.com/nearbycoder/oil/commit/798f07355cc256cb15e0b0290485387cfed79437) [`9af8676`](https://github.com/nearbycoder/oil/commit/9af867674aca30d3479a09e919a1cf9b304bd677) [`c67797d`](https://github.com/nearbycoder/oil/commit/c67797da0d6da8b6c84b5346b9de152f7c6548c0) |
| [bootstrap/tools/otail](../bootstrap/tools/otail) | 6 | [`6c32eb8`](https://github.com/nearbycoder/oil/commit/6c32eb8c6d0f309460b90e05e7865dd50e92fd55) [`cc0710c`](https://github.com/nearbycoder/oil/commit/cc0710c36b58101618c9370a5609eabdf4565fb6) [`d388514`](https://github.com/nearbycoder/oil/commit/d388514854ff8a7444ce3291eac5d7db42356a98) [`fd7f5b4`](https://github.com/nearbycoder/oil/commit/fd7f5b4a8e8cfc6bd698c36dcc71598313b739eb) [`36dac0a`](https://github.com/nearbycoder/oil/commit/36dac0ae3af8782242b29631346c269fb076fc10) [`f6bfff7`](https://github.com/nearbycoder/oil/commit/f6bfff7c3e054dc74c7401e3a8fe9c95eeaa3746) |
| [bootstrap/tools/otr](../bootstrap/tools/otr) | 6 | [`55721db`](https://github.com/nearbycoder/oil/commit/55721db7546558f9cd120bcc4c15b9fa2cb5f475) [`e37c895`](https://github.com/nearbycoder/oil/commit/e37c895eef60ef2ad93ba70845325639de7d9e63) [`131226a`](https://github.com/nearbycoder/oil/commit/131226adefc978b1a370ba304719fee0eb32a7fb) [`6200d87`](https://github.com/nearbycoder/oil/commit/6200d87352a91ea8c2f5e5694e19f0ba7a396322) [`6da1fbc`](https://github.com/nearbycoder/oil/commit/6da1fbc705e89bb4aee7516627f729f712551bcf) [`6320590`](https://github.com/nearbycoder/oil/commit/632059018a907e6e75a0f1e5f48774decdc19333) |
| [bootstrap/tools/ouniq](../bootstrap/tools/ouniq) | 6 | [`572b69f`](https://github.com/nearbycoder/oil/commit/572b69fedbf01a79032afc58b0439cfe68497013) [`c9d632f`](https://github.com/nearbycoder/oil/commit/c9d632f44d01da52363646e829b836b091f55602) [`20bde59`](https://github.com/nearbycoder/oil/commit/20bde59ad90e92fa424a9842bfbf46b9298c1487) [`083293e`](https://github.com/nearbycoder/oil/commit/083293ebc36b17c0eed754fac7f88dcc55e8e9e8) [`968d1ff`](https://github.com/nearbycoder/oil/commit/968d1fff34b108f7ee55198d272086bea704d802) [`fffb9fc`](https://github.com/nearbycoder/oil/commit/fffb9fcad464a1e31d6db71a1c7c67be27136657) |
| [bootstrap/tools/owc](../bootstrap/tools/owc) | 6 | [`2f8b70a`](https://github.com/nearbycoder/oil/commit/2f8b70a6acd54118e9b6fa392d768bc35d63bf3b) [`9c1ef83`](https://github.com/nearbycoder/oil/commit/9c1ef83c538d9e66e6caf829199533c72d79a71e) [`6658b87`](https://github.com/nearbycoder/oil/commit/6658b872b4d86d13c8e71975858795d6270c588f) [`d3a21e4`](https://github.com/nearbycoder/oil/commit/d3a21e4bdebcd1be1511d10a14298fd9b867cd6b) [`77276d4`](https://github.com/nearbycoder/oil/commit/77276d41c9294936e60d391a7442a1e82f251184) [`1ba9561`](https://github.com/nearbycoder/oil/commit/1ba95618056fe60bdb86ee9328f695b8b306843c) |

</details>

### Integration and measured gaps

* [The three-way benchmarks](../bench/README.md#before-bulk-input)
  used the same five Oil executables across three runs. Oil led on
  33 of 33 wall medians against Blood and 32 of 33 against native tools.
  The [separate pipe study](../bench/streams.md#earlier-runs) recorded 36 of 42 lower
  wall medians against GNU coreutils after the otail read-error change.
  The [otail guide](../bootstrap/tools/otail/README.md#streaming-and-limits)
  describes a remaining difference for directory operands.
* [The Wasm compiler](../bootstrap/targets/wasm/README.md) now reuses slots
  when a local leaves scope. The original 992 × 736 preferences scene
  produced the same 730,112 pixels and accessibility tree as native Oil.
  [Gallery checks](../bootstrap/targets/wasm/verify-gallery.mjs) compare
  native and Wasm frames and trees before and after replay, including nine
  high-resolution scenes in [Crude at 8185347](https://github.com/nearbycoder/crude/tree/8185347dc9fec5a1ff87149c8cf205be4d7b5e14).
  The older 68-scene manifest at `4bf1701` also passed.
* Linux x64 ran natively and Linux ARM64 ran under QEMU. The Windows
  checks used Wine. The Darwin checks cover code generation, signatures
  and program behavior under the test harness. Native Windows and macOS
  remain to be tested.
