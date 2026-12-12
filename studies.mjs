// Every chart is one recorded run. Retain exact source revisions when
// the current tree has moved on, including the freestanding compiler.
export const suites = [
  {
    id: "pure",
    label: "Pure Oil · 3",
    file: "./freestanding.json?v=dcfa2a7754ee",
    source: "5d8c98d086977d9f2349556fb0a69e75e5cae04b/bootstrap/tools",
    scope:
      "Self-hosted Oil, Blood and native tools on the same inputs. Oil matched 735 cases on x64 and emulated ARM64. Run 3 of 3.",
  },
  ...["./freestanding-parity200-2.json?v=dcfa2a7754ee", "./freestanding-parity200-1.json?v=dcfa2a7754ee"].map((file, i) => ({
    id: "pure-run-" + (2 - i),
    label: "Pure Oil · " + (2 - i),
    file,
    source: "5d8c98d086977d9f2349556fb0a69e75e5cae04b/bootstrap/tools",
    scope:
      i === 0
        ? "Run 2 of 3. GNU du led on allocated space by 0.050 ms. Oil finished sooner in 28 of 31 paired rounds on that task."
        : "Run 1 of 3. Same self-hosted binaries, inputs and reference tools. Outputs checked before timing.",
  })),
  ...["./streams.json?v=dcfa2a7754ee", "./streams-2.json?v=dcfa2a7754ee", "./streams-1.json?v=dcfa2a7754ee"].map((file, i) => ({
    id: i === 0 ? "streams" : "streams-run-" + (3 - i),
    label: "GNU pipes · " + (3 - i),
    file,
    source: "37f42ecbf1193598c1c53f3f8ec2e7fcc92429d0/bootstrap/tools",
    scope:
      "Seven Oil commands and GNU coreutils on 65,537 lines of piped input. The pinned Blood tools cover other commands. Run " + (3 - i) + " of 3.",
  })),
  {
    id: "streams-initial",
    label: "First pipe run",
    file: "./streams-initial.json?v=dcfa2a7754ee",
    source: "632059018a907e6e75a0f1e5f48774decdc19333/bootstrap/tools",
    scope:
      "The first pipe run, before otail changed recovery after read errors. All 14 workloads use the same input as the later runs.",
  },
  ...["./freestanding-batched3.json?v=dcfa2a7754ee", "./freestanding-batched2.json?v=dcfa2a7754ee", "./freestanding-batched1.json?v=dcfa2a7754ee"].map((file, i) => ({
    id: "pure-before-cli-" + (3 - i),
    label: "Before CLI updates · " + (3 - i),
    file,
    source: "09eb330bc74c8712749ab3202ccea12e31f75da4/bootstrap/tools",
    scope:
      "After sibling batching in odu, before the CLI updates. All three implementations slowed down in run 2. Run " + (3 - i) + " of 3.",
  })),
  {
    id: "general",
    label: "Hosted · 3",
    file: "./commands.json?v=dcfa2a7754ee",
    source: "41df4156468023c581f8259612546b48bfacd3b8/tools",
    scope:
      "Oil frontends with C engines, Blood and native commands. All outputs checked before timing. Run 3 of 3.",
  },
  ...["./freestanding-series3.json?v=dcfa2a7754ee", "./freestanding-series2.json?v=dcfa2a7754ee", "./freestanding-series1.json?v=dcfa2a7754ee"]
    .map((file, i) => ({
      id: "pure-before-batch-" + (3 - i),
      label: "Before batching · " + (3 - i),
      file,
      source: "3f00865c66978f7cb2999bf232327e1351ba1a71/bootstrap/tools",
      scope:
        "Before odu batched disk usage for files in the same directory. GNU du led by 0.057 ms on apparent bytes in run 3. Run " + (3 - i) + " of 3.",
    })),
  ...["./freestanding-tuned3.json?v=dcfa2a7754ee", "./freestanding-tuned2.json?v=dcfa2a7754ee", "./freestanding-tuned1.json?v=dcfa2a7754ee"]
    .map((file, i) => ({
      id: "pure-before-vector-" + (3 - i),
      label: "Before AVX2 · " + (3 - i),
      file,
      source: "41df4156468023c581f8259612546b48bfacd3b8/bootstrap/tools",
      scope:
        "Before wider byte searches, sparse memory allocation and directory-relative lookups. Run " + (3 - i) + " of 3.",
    })),
  {
    id: "pure-parity",
    label: "Pure Oil · 735",
    file: "./freestanding-parity.json?v=dcfa2a7754ee",
    source: "869e4fa1e0d7ec3244d4c51509c232ebed72d1d3/bootstrap/tools",
    scope:
      "The first self-hosted build that matched all 735 selected cases. Before the later search, disk and field scanning changes.",
  },
  {
    id: "pure-integrated",
    label: "Pure Oil · Integrated",
    file: "./freestanding-integrated.json?v=dcfa2a7754ee",
    source: "c46c575e084c328e8af7d5939beb3513dbd1af45/bootstrap/tools",
    scope:
      "Self-hosted Oil tools using direct Linux calls, with Blood and native commands on the same inputs. Partial CLI coverage.",
  },
  {
    id: "run2",
    label: "Hosted · 2",
    file: "./previous-run2.json?v=dcfa2a7754ee",
    source: "41df4156468023c581f8259612546b48bfacd3b8/tools",
    scope:
      "Run 2 of 3 with identical binaries and inputs. Compare the full sample spread on both disk usage tasks.",
  },
  {
    id: "run1",
    label: "Hosted · 1",
    file: "./previous-run1.json?v=dcfa2a7754ee",
    source: "41df4156468023c581f8259612546b48bfacd3b8/tools",
    scope:
      "Run 1 of 3 for the hosted Oil frontends and C engines. Each workload includes both reference commands.",
  },
  ...["./previous-885cfcf-3.json?v=dcfa2a7754ee", "./previous-885cfcf-2.json?v=dcfa2a7754ee", "./previous-885cfcf-1.json?v=dcfa2a7754ee"]
    .map((file, i) => ({
      id: "prior-hosted-" + (3 - i),
      label: "Before exec · " + (3 - i),
      file,
      source: "885cfcf9e5320f17eaae9a1f38fe9dcb3b1fa8dd/tools",
      scope:
        "Before hosted ofd supported command execution. Same inputs and reference tools. Run " + (3 - i) + " of 3.",
    })),
  {
    id: "pure-packed",
    label: "Pure · Packed",
    file: "./freestanding-packed.json?v=dcfa2a7754ee",
    source: "0eac3ecdf1c806232ca7ca337e50a7ee8d570f24/bootstrap/tools",
    scope:
      "The first packed-byte version of the freestanding tools. Search, JSON and field scans operate on blocks of bytes.",
  },
  {
    id: "pure-first",
    label: "Pure · First",
    file: "./freestanding-first.json?v=dcfa2a7754ee",
    source: "5982d60d0ece8e6d16f1df2615a45b88deac81ed/bootstrap/tools",
    scope:
      "The first freestanding build to pass every workload’s output check. Blood led on all eleven wall-time medians.",
  },
  ...["./previous-dec11-3.json?v=dcfa2a7754ee", "./previous-dec11-2.json?v=dcfa2a7754ee", "./previous-dec11-1.json?v=dcfa2a7754ee"]
    .map((file, i) => ({
      id: "archive-" + (3 - i),
      label: "Earlier · " + (3 - i),
      file,
      source: "0a98478091296be046f735636c05e8ce297cbc53/tools",
      scope:
        "Earlier hosted Oil build after batching AWK updates and file listings. Run " + (3 - i) + " of 3.",
    })),
  {
    id: "prior-cli",
    label: "Prior CLI",
    file: "./previous-cli.json?v=dcfa2a7754ee",
    source: "e6f9d87b510134cdc42cda6c3a374f5405d7f860/tools",
    scope:
      "The same commands and inputs before ofd began streaming large searches and oawk began processing rows in blocks.",
  },
  {
    id: "first-cli",
    label: "First CLI",
    file: "./previous-commands.json?v=dcfa2a7754ee",
    source: "04c2886b801c80b3d5663218f284dad97fe6b955/tools",
    scope:
      "The first general CLI study used the same commands and inputs, before the changes to the five tools.",
  },
  {
    id: "current",
    label: "Focused · 11",
    file: "./results.json?v=dcfa2a7754ee",
    source: "main/bench/programs",
    scope:
      "Focused Oil programs implement only the measured tasks. Other commands run their regular frontends.",
  },
  {
    id: "previous",
    label: "Previous · 11",
    file: "./previous-tools.json?v=dcfa2a7754ee",
    source: "main/bench/programs",
    scope:
      "The same eleven tasks before the numbered search optimization. Each suite is a separate run on the same machine.",
  },
  {
    id: "baseline",
    label: "First build · 6",
    file: "./initial-tools.json?v=dcfa2a7754ee",
    source: "main/bench/programs",
    scope:
      "The first Oil programs used fixed queries. Each ran on the same input as Blood and the native tools.",
  },
];

// Resolve only known datasets. No user-supplied URL is ever fetched.
export function requestedStudy(search) {
  const id = new URLSearchParams(search).get("suite");
  return Math.max(0, suites.findIndex((suite) => suite.id === id));
}
