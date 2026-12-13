// Every chart is one recorded run. Retain exact source revisions when
// the current tree has moved on, including the freestanding compiler.
export const suites = [
  ...[2, 1].map(run => ({
    id: run === 2 ? "pure" : "pure-spans-1",
    label: "Pure Oil · " + run,
    file: run === 2 ? "./freestanding.json?v=a15497e62a59" : "./freestanding-spans-1.json?v=a15497e62a59",
    source: "7dd04cad7318c5789fb9fa8763a666827aab6c29/bootstrap/tools",
    scope:
      "Run " + run + " of 2 at 7dd04cad. Each workload ran for 31 shuffled rounds on shared Linux x64 after two warmups. Sparse count, file listing and disk usage took more than twice as long in the second run. Peers slowed too.",
  })),
  ...["./freestanding-arrays-3.json?v=a15497e62a59", "./freestanding-arrays-2.json?v=a15497e62a59", "./freestanding-arrays-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "pure-arrays-" + (3 - i),
    label: "First native arrays · " + (3 - i),
    file,
    source: "caa5c3639a8efce0195747da5e53b15411227d4c/bootstrap/tools",
    scope:
      "Self-hosted Oil, Blood and native commands on shared Linux x64. Each task ran for 31 shuffled rounds after two warmups. Run " + (3 - i) + " of 3.",
  })),
  ...["./freestanding-recovery-3.json?v=a15497e62a59", "./freestanding-recovery-2.json?v=a15497e62a59", "./freestanding-recovery-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "pure-recovery-" + (3 - i),
    label: "Before native arrays · " + (3 - i),
    file,
    source: "e3054759d8b0ba52b401adb38fde8b24b86e8359/bootstrap/tools",
    scope:
      "Self-hosted Oil with the updated directory walker, Blood and native commands. All tools used identical workloads. Run " + (3 - i) + " of 3.",
  })),
  ...["./freestanding-generics-3.json?v=a15497e62a59", "./freestanding-generics-2.json?v=a15497e62a59", "./freestanding-generics-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "pure-generics-" + (3 - i),
    label: "Earlier disk walk · " + (3 - i),
    file,
    source: "9ca126df3940f48675dc3bd4aa0db324a538d126/bootstrap/tools",
    scope:
      "Self-hosted Oil, Blood and native tools on the same inputs. Oil matched 735 cases on x64 and emulated ARM64. Run " + (3 - i) + " of 3.",
  })),
  ...["./freestanding-values-3.json?v=a15497e62a59", "./freestanding-values-2.json?v=a15497e62a59", "./freestanding-values-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "pure-run-" + (3 - i),
    label: "Before generics · " + (3 - i),
    file,
    source: "7d582fcc47c9f3654b26102ba0b86a703953107e/bootstrap/tools",
    scope:
      "Oil after records and enums, before generic functions and the latest disk walker. Run " + (3 - i) + " of 3.",
  })),
  ...["./streams.json?v=a15497e62a59", "./streams-values-2.json?v=a15497e62a59", "./streams-values-1.json?v=a15497e62a59"].map((file, i) => ({
    id: i === 0 ? "streams" : "streams-run-" + (3 - i),
    label: "GNU pipes · " + (3 - i),
    file,
    source: "7d582fcc47c9f3654b26102ba0b86a703953107e/bootstrap/tools",
    scope:
      "Seven Oil commands and GNU coreutils on 65,537 lines of piped input. The pinned Blood tools cover other commands. Run " + (3 - i) + " of 3.",
  })),
  ...["./freestanding-language-3.json?v=a15497e62a59", "./freestanding-language-2.json?v=a15497e62a59", "./freestanding-language-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "pure-language-" + (3 - i),
    label: "Before records · " + (3 - i),
    file,
    source: "0a601d12e49d5dbe08aec7f9464b38ed13d37e15/bootstrap/tools",
    scope:
      "Self-hosted Oil, Blood and native tools on the same inputs. Oil matched 735 cases on x64 and emulated ARM64. Run " + (3 - i) + " of 3.",
  })),
  ...["./streams-language-3.json?v=a15497e62a59", "./streams-language-2.json?v=a15497e62a59", "./streams-language-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "streams-language-" + (3 - i),
    label: "Pipes before records · " + (3 - i),
    file,
    source: "0a601d12e49d5dbe08aec7f9464b38ed13d37e15/bootstrap/tools",
    scope:
      "Seven Oil commands and GNU coreutils on 65,537 lines of piped input. The pinned Blood tools cover other commands. Run " + (3 - i) + " of 3.",
  })),
  ...["./freestanding-seek-3.json?v=a15497e62a59", "./freestanding-seek-2.json?v=a15497e62a59", "./freestanding-seek-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "pure-seek-" + (3 - i),
    label: "Before language changes · " + (3 - i),
    file,
    source: "7f9f3da90a5c30565fbdd03814a6da274a0c41b7/bootstrap/tools",
    scope:
      "Self-hosted Oil, Blood and native tools on the same inputs. Oil matched 735 cases on x64 and emulated ARM64. Run " + (3 - i) + " of 3.",
  })),
  ...["./streams-seek-3.json?v=a15497e62a59", "./streams-seek-2.json?v=a15497e62a59", "./streams-seek-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "streams-seek-" + (3 - i),
    label: "Earlier GNU pipes · " + (3 - i),
    file,
    source: "7f9f3da90a5c30565fbdd03814a6da274a0c41b7/bootstrap/tools",
    scope:
      "Seven Oil commands and GNU coreutils on 65,537 lines of piped input. The pinned Blood tools cover other commands. Run " + (3 - i) + " of 3.",
  })),
  ...["./freestanding-flow-3.json?v=a15497e62a59", "./freestanding-flow-2.json?v=a15497e62a59", "./freestanding-flow-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "pure-flow-" + (3 - i),
    label: "Before stdin seek · " + (3 - i),
    file,
    source: "dd9bb740f4b1d35c7783ce6e2ebdc9bb54f993d4/bootstrap/tools",
    scope:
      "First run series with shorter directory metadata and packed byte scans. The later compiler adds seek support for regular files. Run " + (3 - i) + " of 3.",
  })),
  ...["./streams-flow-3.json?v=a15497e62a59", "./streams-flow-2.json?v=a15497e62a59", "./streams-flow-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "streams-flow-" + (3 - i),
    label: "Pipes before stdin seek · " + (3 - i),
    file,
    source: "dd9bb740f4b1d35c7783ce6e2ebdc9bb54f993d4/bootstrap/tools",
    scope:
      "Seven commands with short-read backoff, before the regular file shortcut in owc. The input here is a pipe. Run " + (3 - i) + " of 3.",
  })),
  ...["./freestanding-parity200-3.json?v=a15497e62a59", "./freestanding-parity200-2.json?v=a15497e62a59", "./freestanding-parity200-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "pure-parity200-" + (3 - i),
    label: "Before bulk reads · " + (3 - i),
    file,
    source: "5d8c98d086977d9f2349556fb0a69e75e5cae04b/bootstrap/tools",
    scope:
      "Earlier self-hosted tools. GNU du led on allocated space by 0.050 ms in run 2. Run " + (3 - i) + " of 3.",
  })),
  ...["./streams-3.json?v=a15497e62a59", "./streams-2.json?v=a15497e62a59", "./streams-1.json?v=a15497e62a59"].map((file, i) => ({
    id: "streams-parity200-" + (3 - i),
    label: "Pipes before bulk reads · " + (3 - i),
    file,
    source: "37f42ecbf1193598c1c53f3f8ec2e7fcc92429d0/bootstrap/tools",
    scope:
      "Before the short-read and byte compaction changes. GNU wc led all three line counts. Run " + (3 - i) + " of 3.",
  })),
  {
    id: "streams-initial",
    label: "First pipe run",
    file: "./streams-initial.json?v=a15497e62a59",
    source: "632059018a907e6e75a0f1e5f48774decdc19333/bootstrap/tools",
    scope:
      "The first pipe run, before otail changed recovery after read errors. All 14 workloads use the same input as the later runs.",
  },
  ...["./freestanding-batched3.json?v=a15497e62a59", "./freestanding-batched2.json?v=a15497e62a59", "./freestanding-batched1.json?v=a15497e62a59"].map((file, i) => ({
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
    file: "./commands.json?v=a15497e62a59",
    source: "d3b55c5d41b32c88ec952212bc3390188cb479b9/tools",
    scope:
      "Oil frontends with C engines, Blood and native commands. The host was busy. GNU du led by 0.0035 ms on allocated space, with an inconclusive paired interval. Run 3 of 3.",
  },
  ...["./freestanding-series3.json?v=a15497e62a59", "./freestanding-series2.json?v=a15497e62a59", "./freestanding-series1.json?v=a15497e62a59"]
    .map((file, i) => ({
      id: "pure-before-batch-" + (3 - i),
      label: "Before batching · " + (3 - i),
      file,
      source: "3f00865c66978f7cb2999bf232327e1351ba1a71/bootstrap/tools",
      scope:
        "Before odu batched disk usage for files in the same directory. GNU du led by 0.057 ms on apparent bytes in run 3. Run " + (3 - i) + " of 3.",
    })),
  ...["./freestanding-tuned3.json?v=a15497e62a59", "./freestanding-tuned2.json?v=a15497e62a59", "./freestanding-tuned1.json?v=a15497e62a59"]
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
    file: "./freestanding-parity.json?v=a15497e62a59",
    source: "869e4fa1e0d7ec3244d4c51509c232ebed72d1d3/bootstrap/tools",
    scope:
      "The first self-hosted build that matched all 735 selected cases. Before the later search, disk and field scanning changes.",
  },
  {
    id: "pure-integrated",
    label: "Pure Oil · Integrated",
    file: "./freestanding-integrated.json?v=a15497e62a59",
    source: "c46c575e084c328e8af7d5939beb3513dbd1af45/bootstrap/tools",
    scope:
      "Self-hosted Oil tools using direct Linux calls, with Blood and native commands on the same inputs. Partial CLI coverage.",
  },
  {
    id: "run2",
    label: "Hosted · 2",
    file: "./previous-run2.json?v=a15497e62a59",
    source: "d3b55c5d41b32c88ec952212bc3390188cb479b9/tools",
    scope:
      "Run 2 of 3 with identical binaries and inputs. Compare the full sample spread on both disk usage tasks.",
  },
  {
    id: "run1",
    label: "Hosted · 1",
    file: "./previous-run1.json?v=a15497e62a59",
    source: "d3b55c5d41b32c88ec952212bc3390188cb479b9/tools",
    scope:
      "Run 1 of 3 for the hosted Oil frontends and C engines. Each workload includes both reference commands.",
  },
  ...["./previous-41df415-3.json?v=a15497e62a59", "./previous-41df415-2.json?v=a15497e62a59", "./previous-41df415-1.json?v=a15497e62a59"]
    .map((file, i) => ({
      id: "hosted-serial-" + (3 - i),
      label: "Before parallel ofd · " + (3 - i),
      file,
      source: "41df4156468023c581f8259612546b48bfacd3b8/tools",
      scope:
        "Earlier hosted Oil commands, Blood and native tools on the same inputs. Run " + (3 - i) + " of 3.",
    })),
  ...["./previous-885cfcf-3.json?v=a15497e62a59", "./previous-885cfcf-2.json?v=a15497e62a59", "./previous-885cfcf-1.json?v=a15497e62a59"]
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
    file: "./freestanding-packed.json?v=a15497e62a59",
    source: "0eac3ecdf1c806232ca7ca337e50a7ee8d570f24/bootstrap/tools",
    scope:
      "The first packed-byte version of the freestanding tools. Search, JSON and field scans operate on blocks of bytes.",
  },
  {
    id: "pure-first",
    label: "Pure · First",
    file: "./freestanding-first.json?v=a15497e62a59",
    source: "5982d60d0ece8e6d16f1df2615a45b88deac81ed/bootstrap/tools",
    scope:
      "The first freestanding build to pass every workload’s output check. Blood led on all eleven wall-time medians.",
  },
  ...["./previous-dec11-3.json?v=a15497e62a59", "./previous-dec11-2.json?v=a15497e62a59", "./previous-dec11-1.json?v=a15497e62a59"]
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
    file: "./previous-cli.json?v=a15497e62a59",
    source: "e6f9d87b510134cdc42cda6c3a374f5405d7f860/tools",
    scope:
      "The same commands and inputs before ofd began streaming large searches and oawk began processing rows in blocks.",
  },
  {
    id: "first-cli",
    label: "First CLI",
    file: "./previous-commands.json?v=a15497e62a59",
    source: "04c2886b801c80b3d5663218f284dad97fe6b955/tools",
    scope:
      "The first general CLI study used the same commands and inputs, before the changes to the five tools.",
  },
  {
    id: "current",
    label: "Focused · 11",
    file: "./results.json?v=a15497e62a59",
    source: "main/bench/programs",
    scope:
      "Focused Oil programs implement only the measured tasks. Other commands run their regular frontends.",
  },
  {
    id: "previous",
    label: "Previous · 11",
    file: "./previous-tools.json?v=a15497e62a59",
    source: "main/bench/programs",
    scope:
      "The same eleven tasks before the numbered search optimization. Each suite is a separate run on the same machine.",
  },
  {
    id: "baseline",
    label: "First build · 6",
    file: "./initial-tools.json?v=a15497e62a59",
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
