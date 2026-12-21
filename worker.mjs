import { createEngine } from "./engine.mjs?v=8d619073d4ea";
const engine = fetch("./oil.wasm?v=8d619073d4ea")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
let library;
async function loadLibrary() {
  if (!library) {
    const response = await fetch("./float32.oil?v=8d619073d4ea");
    if (!response.ok) throw Error("Could not load float32.oil. Run again to retry.");
    library = await response.text();
  }
  return library;
}
onmessage = async ({ data: { source, action, withEasing, notifyLoaded } }) => {
  try {
    const execute = await engine;
    const run = request => {
      if (notifyLoaded) postMessage({ loaded: true });
      return execute(request);
    };
    const request = { source, action };
    if (!withEasing) return postMessage(run(request));
    const { cameraRequest } = await import("./float32.mjs?v=8d619073d4ea");
    postMessage(await cameraRequest(run, request, loadLibrary));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
