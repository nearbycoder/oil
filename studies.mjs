export const suites = [
  {
    id: "general",
    label: "CLI · Run 3",
    file: "./commands.json?v=f61f44cf37d7",
    source: "main/tools",
    scope:
      "Oil, Blood and native tools ran on the same inputs. Each output was verified before timing.",
  },
  {
    id: "run2",
    label: "CLI · Run 2",
    file: "./previous-run2.json?v=f61f44cf37d7",
    source: "main/tools",
    scope:
      "Run 2 of 3 with the same binaries and inputs. GNU du led on allocated disk space. Check All runs for the spread.",
  },
  {
    id: "run1",
    label: "CLI · Run 1",
    file: "./previous-run1.json?v=f61f44cf37d7",
    source: "main/tools",
    scope:
      "Run 1 of 3 after the ofd and oawk changes. We repeated all eleven comparisons to check variability in disk usage.",
  },
  {
    id: "prior-cli",
    label: "Prior CLI",
    file: "./previous-cli.json?v=f61f44cf37d7",
    source: "e6f9d87b510134cdc42cda6c3a374f5405d7f860/tools",
    scope:
      "The same commands and inputs before ofd began streaming large searches and oawk began processing rows in blocks.",
  },
  {
    id: "first-cli",
    label: "First CLI",
    file: "./previous-commands.json?v=f61f44cf37d7",
    source: "04c2886b801c80b3d5663218f284dad97fe6b955/tools",
    scope:
      "The first general CLI study used the same commands and inputs, before the changes to the five tools.",
  },
  {
    id: "current",
    label: "Focused · 11",
    file: "./results.json?v=f61f44cf37d7",
    source: "main/bench/programs",
    scope:
      "Focused Oil programs implement only the measured tasks. Other commands run their regular frontends.",
  },
  {
    id: "previous",
    label: "Previous · 11",
    file: "./previous-tools.json?v=f61f44cf37d7",
    source: "main/bench/programs",
    scope:
      "The same eleven tasks before the numbered search optimization. Each suite is a separate run on the same machine.",
  },
  {
    id: "baseline",
    label: "First build · 6",
    file: "./initial-tools.json?v=f61f44cf37d7",
    source: "main/bench/programs",
    scope:
      "The first Oil programs used fixed queries. Each ran on the same input as Blood and the native tools.",
  },
];
