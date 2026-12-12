import { createEngine } from "./engine.mjs?v=58aa8ca89452";
const engine = fetch("./oil.wasm?v=58aa8ca89452")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
