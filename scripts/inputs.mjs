// The captions describe these two files exactly. Keep their binary,
// input and output hashes pinned with the samples, outside the site.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

function compact(study, sha256) {
  const file = new URL("../bench/updates/" + study + "/samples.json", import.meta.url);
  const raw = readFileSync(file);
  assert.equal(createHash("sha256").update(raw).digest("hex"), sha256,
    "Review command input charts for changed " + study);
  const { runs, cases } = JSON.parse(raw);
  const rows = {};
  for (const [name, row] of Object.entries(cases)) {
    rows[name] = {
      median_ms: row.median_ms,
      interval_95_ms: row.after_minus_before.interval_95_ms,
    };
  }
  return { runs, cases: rows };
}

export function commandInputs() {
  return {
    ojq: compact("ojq-order2", "503c30e935b3639ee4bf9ff69a754d42067253650d5e4182179bb69b68631328"),
    oawk: compact("oawk-groups", "5217c5138e3ef17687eb3884e545268ab88e81f3ea6b46bd8aa7a8822d3e4c52"),
  };
}
