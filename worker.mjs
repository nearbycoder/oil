import { createEngine } from "./engine.mjs?v=ef0ffef565c5";
const engine = fetch("./oil.wasm?v=ef0ffef565c5")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
