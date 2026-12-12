import { createEngine } from "./engine.mjs?v=dcfa2a7754ee";
const engine = fetch("./oil.wasm?v=dcfa2a7754ee")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
