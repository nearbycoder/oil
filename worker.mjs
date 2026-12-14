import { createEngine } from "./engine.mjs?v=19422db59d86";
const engine = fetch("./oil.wasm?v=19422db59d86")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data: { source, action, notifyLoaded } }) => {
  try {
    const execute = await engine;
    if (notifyLoaded) postMessage({ loaded: true });
    postMessage(execute({ source, action }));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
