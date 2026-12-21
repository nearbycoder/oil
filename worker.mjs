import { createEngine } from "./engine.mjs?v=ce828869e7f1";
const engine = fetch("./oil.wasm?v=ce828869e7f1")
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
