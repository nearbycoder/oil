import assert from "node:assert/strict";
import { onDemand } from "../site/requests.mjs";

const started = [],
  events = [];
const loader = onDemand(
  (index) =>
    new Promise((resolve, reject) => {
      started.push({ index, resolve, reject });
    }),
  {
    pending(index) {
      events.push(["pending", index]);
    },
    display(index, data) {
      if (data === null) throw Error("Malformed plot");
      events.push(["display", index, data]);
    },
    failed(index) {
      events.push(["failed", index]);
    },
  },
);
assert.deepEqual(started, []);
const initial = loader(0);
await Promise.resolve();
assert.deepEqual(
  started.map(({ index }) => index),
  [0],
);
started[0].resolve("current");
await initial;
assert.deepEqual(events.pop(), ["display", 0, "current"]);

// Out-of-order completion, a duplicated fetch, and a failed unrelated archive.
const a = loader(1),
  b = loader(2),
  c = loader(1),
  d = loader(3);
await Promise.resolve();
assert.deepEqual(
  started.map(({ index }) => index),
  [0, 1, 2, 3],
);
started[3].resolve("chosen");
await d;
const count = events.length;
started[1].resolve("late");
started[2].reject(Error("offline"));
await Promise.all([a, b, c]);
assert.equal(events.length, count);
assert.deepEqual(events.at(-1), ["display", 3, "chosen"]);
await loader(1);
assert.deepEqual(events.at(-1), ["display", 1, "late"]);
assert.equal(started.length, 4);

// Failed responses and rendering failures can both be retried.
for (const response of ["offline", null, "loaded"]) {
  const next = loader(2);
  await Promise.resolve();
  const request = started.at(-1);
  assert.equal(request.index, 2);
  if (response === "offline") request.reject(Error("offline"));
  else request.resolve(response);
  await next;
  assert.deepEqual(
    events.at(-1),
    response === "loaded" ? ["display", 2, "loaded"] : ["failed", 2],
  );
}
assert.equal(started.length, 7);
