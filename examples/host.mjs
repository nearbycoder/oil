// Works with ArrayBuffer or Uint8Array in browsers, workers and Node.
export async function loadOil(bytes) {
  const { instance } = await WebAssembly.instantiate(bytes);
  return instance.exports;
}

function u64(value) {
  const x = BigInt(value);
  if (BigInt.asUintN(64, x) !== x) throw new RangeError("Expected u64");
  return x;
}

// The game host owns timing, input and drawing. Oil updates the position.
export function step(game, position, speed) {
  return Number(game.tick(u64(position), u64(speed)));
}

// Fetch-compatible handler. The host supplies a snapshot of trusted counters.
export function handler(policy, counters) {
  return function handle(request) {
    if (new URL(request.url).pathname !== "/load") {
      return new Response("Unknown route", { status: 404 });
    }
    const { active, limit, bytes, requests } = counters();
    if (!policy.admit(u64(active), u64(limit))) {
      return new Response("Busy", { status: 503 });
    }
    const average = policy.average(u64(bytes), u64(requests));
    return Response.json({ averageBytes: BigInt.asUintN(64, average).toString() });
  };
}
