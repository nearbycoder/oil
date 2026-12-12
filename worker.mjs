import { createEngine } from "./engine.mjs?v=8a8e14486321";
const engine = fetch("./oil.wasm?v=8a8e14486321")
  .then((r) => r.arrayBuffer())
  .then(createEngine);
onmessage = async ({ data }) => {
  try {
    postMessage((await engine)(data));
  } catch (error) {
    postMessage({ failure: error.message });
  }
};
