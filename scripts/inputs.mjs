// The captions describe these files exactly. Keep their binary,
// input and output hashes pinned with the samples, outside the site.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

function pinned(study, name, sha256) {
  const raw = readFileSync(new URL("../bench/updates/" + study + "/" + name, import.meta.url));
  assert.equal(createHash("sha256").update(raw).digest("hex"), sha256,
    "Review command input charts for changed " + study + "/" + name);
  return JSON.parse(raw);
}

function compact(study, sha256, interval = "interval_95_ms") {
  const { runs, cases } = pinned(study, "samples.json", sha256);
  const rows = {};
  for (const [name, row] of Object.entries(cases)) {
    rows[name] = { median_ms: row.median_ms };
    // The three-way search has no before/after Oil pair.
    if (interval !== null) rows[name].interval_95_ms = row.after_minus_before[interval];
  }
  // The two 50-case oawk runs have the same keys and round counts.
  return { study, runs, cases: rows };
}

// The new manifests identify the measured source trees and compiler seeds.
// In particular, the lookup report's checkout isn't the baseline revision.
function fromManifest(study, hash, interval) {
  const manifest = pinned(study, "manifest.json", hash);
  if (manifest.csv_pilots_sha256)
    pinned(study, "csv-pilots.json", manifest.csv_pilots_sha256);
  return compact(study, manifest.samples_sha256, interval);
}

export function commandInputs() {
  return {
    grouped: fromManifest("oawk-groups-next", "2fdcf74c2b85cd9e3141f4c8c284836aa1d74eb069229f8e1abb081e27b5615d", "ci_ms"),
    radix: fromManifest("ojq-radix", "e3e56ded6345962160670c85b434548791893f4853fb61cc152a118fbe4c163b"),
    search: compact("ogrep-blood", "b1653d1221dbcfb47384d5bfc66f26912a7298fa0d070dd6a5d2e2d893be6a93", null),
    ojq: compact("ojq-order2", "503c30e935b3639ee4bf9ff69a754d42067253650d5e4182179bb69b68631328"),
    oawk: compact("oawk-groups", "5217c5138e3ef17687eb3884e545268ab88e81f3ea6b46bd8aa7a8822d3e4c52"),
    occurrences: fromManifest("ogrep-occurrences", "4b655a394a8996353e8bbd7728431b71c2c8bc9bcfa3e2fe151126ab8a595bf1"),
    lookup: fromManifest("oawk-lookup", "5da30d149006c65df565d048f9b2025ff3a95d62ce5c4522a979c3f883c5b612", "ci_ms"),
    starts: fromManifest("oawk-starts", "bb975e3ea77e81a74e47438a5b7d99d4d72cfcba43bb12818ef8bdccc7b1686b", "ci_ms"),
    compare: fromManifest("ojq-compare", "ebab52d67936ccddb2cf9df053f4e87f07b7d9aed3bb9577d3fd59f880135f19"),
    literals: fromManifest("oawk-literals", "e18f29cf6e7c8d5cd436952ca22be4ba22fdd8f99cba838a57df68b03b87b2d8", "ci_ms"),
    repeat: fromManifest("oawk-literals/repeat", "dfb17631450902789c1b6fe847a92329c2a4b4d169c0cf4224d421c7bcf177e1", "ci_ms"),
    scan: fromManifest("ojq-scan", "172b8cfb32f6bdb2cd770255d1fd39fd4c616537c11cc9dc1c7382a64f1c9ab0"),
  };
}
