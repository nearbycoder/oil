import { createEngine } from "./engine.mjs?v=18a3d9bf9269";
const engine = fetch("./oil.wasm?v=18a3d9bf9269")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
