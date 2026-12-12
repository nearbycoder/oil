import assert from "node:assert/strict";

const workloads = [
  ["fares/mostly", "Fares · mostly hits"],
  ["fares/mixed", "Fares · mixed"],
  ["fares/miss", "Fares · misses"],
  ["shifts/mostly", "Shifts · mostly hits"],
  ["shifts/mixed", "Shifts · mixed"],
  ["shifts/miss", "Shifts · misses"],
];

// L is the lowered Oil control. Order records which program ran first.
export function pairedRead(report, key) {
  const { pairs, warmups, host } = report.plan;
  assert.equal(host, "linux-x64");
  assert.equal(report.rounds.length, pairs + warmups);
  const rank = { 64: 24, 32: 10 }[pairs]; // 95% sign interval, one-based
  assert.ok(rank);
  let controlFirst = 0;
  const changes = report.rounds.slice(warmups).map((round) => {
    const rows = round.filter(([job]) => job === key);
    assert.equal(rows.length, 1, key);
    const [, order, a, b] = rows[0];
    assert.ok(a > 0 && b > 0 && Number.isSafeInteger(a) && Number.isSafeInteger(b));
    const pair = key.slice(0, 2);
    assert.ok(order === pair || order === pair[1] + pair[0]);
    if (order === pair) controlFirst++;
    const [base, candidate] = order === pair ? [a, b] : [b, a];
    return 100 * (candidate - base) / base;
  }).sort((a, b) => a - b);
  assert.equal(controlFirst, pairs / 2);
  return {
    median: (changes[pairs / 2 - 1] + changes[pairs / 2]) / 2,
    low: changes[rank - 1],
    high: changes[pairs - rank],
  };
}

const percent = n => (n < 0 ? "−" : "+") + Math.abs(n).toFixed(2) + "%";
const position = n => (100 * (n + 25) / 30).toFixed(4) + "%";

function point(report, workload, variant) {
  const direct = variant === "direct";
  const { median, low, high } = pairedRead(report, (direct ? "LN" : "LP") + "/run/" + workload);
  assert.ok(low >= -25 && high <= 5, "Update the shared range of the array plot");
  const label = (direct ? "Direct" : "Previous") + " " + percent(median)
    + ", 95% interval " + percent(low) + " to " + percent(high);
  return {
    marker: `<span class="${variant}" style="--lo:${position(low)};--hi:${position(high)};--at:${position(median)}"></span>`,
    value: `<span class="${variant}" role="img" aria-label="${label}" title="${label}">${percent(median)}</span>`,
  };
}

function plot(report) {
  const rows = workloads.map(([key, name]) => {
    const old = point(report, key, "previous");
    const now = point(report, key, "direct");
    return `<li><span>${name}</span>
      <div class="read-track" aria-hidden="true">${old.marker}${now.marker}</div>
      ${old.value}${now.value}</li>`;
  });
  return `<div class="read-head">
    <span>${report.plan.pairs} pairs</span>
    <div aria-hidden="true"><span>−25%</span><span>0</span><span>+5%</span></div>
    <span class="previous">Previous</span><span class="direct">Direct</span>
  </div><ul>${rows.join("")}</ul>`;
}

export function arrayPlots(first, repeat) {
  assert.equal(first.plan.pairs, 64);
  assert.equal(repeat.plan.pairs, 32);
  return plot(first) + `<details><summary>Repeat with 32 fresh pairs</summary>${plot(repeat)}</details>`;
}
