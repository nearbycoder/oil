import { createEngine } from "./engine.mjs?v=2fbdd86077aa";
const engine = fetch("./oil.wasm?v=2fbdd86077aa")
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
